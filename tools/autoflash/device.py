"""Minimal Tasmota HTTP client used to drive a device without console pasting.

Only stdlib.  Every method is deliberately explicit about timeouts, because
Berry, hashing a region of the flash say, holds the HTTP request open until it
finishes and a timeout is an expected outcome rather than an error.  A request that times out is not
closed, though: see HOLD_SECONDS.
"""

from __future__ import annotations

import base64
import http.client
import io
import json
import os
import mimetypes
import re
import secrets
import socket
import threading
import time
import urllib.error
import urllib.parse
from typing import Any, Callable, Iterator

from . import errors, output


class DeviceError(RuntimeError):
    pass


# Tasmota's web user: always this one; a web password is all that is set.
TASMOTA_USER = "admin"
PASSWORD_HINT = errors.WEB_PASSWORD_HINT


class NeedsPassword(DeviceError, errors.Locked):
    """Tasmota refused a command for want of its web password: none was
    given, or not the right one."""

    def __init__(self, host: str, given: bool) -> None:
        errors.Locked.__init__(self, errors.TASMOTA_WEB_PASSWORD, host, given)


def _wants_password(exc: urllib.error.HTTPError) -> bool:
    """Whether `exc` is Tasmota's own refusal of a command for want of its web
    password: a 401 naming the query that would carry the user and password
    it wants (_says_password)."""
    return exc.code == 401 and _says_password(exc.read())


def _says_password(data: bytes) -> bool:
    """Whether a 401's body is the one Tasmota's command interface gives for
    want of its web password (_wants_password), and nothing else's:
    {"WARNING": "Need user=<username>&password=<password>"}, its one key.
    The key is never translated, its text is (D_NEED_USER_AND_PASSWORD in
    Tasmota's language files: "Nécessite utilisateur=<username>&mot-de-passe=
    <password>" in French), so the text is only required to be there. Its
    callers ask this only of a 401; ESPHome's and OpenBeken's never say it."""
    try:
        body = json.loads(data or b"null")
    except ValueError:
        return False
    said = body.get("WARNING") if isinstance(body, dict) and len(body) == 1 else None
    return isinstance(said, str) and bool(said.strip())


# The realm Tasmota's pages name asking for its web password (its web
# server's requestAuthentication) - and ESPHome's web login (web_server's
# auth:) asks in the same words, so a challenge in it alone never has the
# password sent (Device._asks_password).
REALM = "Login Required"
# The addresses whose last request without the web password was refused for
# want of it, as Tasmota refuses (Device._asks_password): an upload is sent at
# once with it (Device._request's `refused`), the page fetched just before in
# the same upload having been refused so, and its image not sent twice.  Any
# other answer there takes the address off.
_ASKING: set[str] = set()


def same_host(netloc: str, host: str) -> bool:
    """Whether `netloc` (a URL's, a redirect's) names the address `host` does
    ("192.0.2.7", "192.0.2.7:8080"): its name and port, an absent port being
    HTTP's 80 - "192.0.2.7:80" is "192.0.2.7"."""
    def place(text: str) -> tuple[str, int] | None:
        split = urllib.parse.urlsplit("//" + text)
        try:
            port = split.port
        except ValueError:
            return None
        return (split.hostname or "", port or 80) if split.hostname else None
    found = place(host)
    return found is not None and place(netloc) == found


class UploadRefused(DeviceError):
    """Tasmota (or its safeboot) took a whole upload and refused it -
    a damaged image, or one too big for its slot. Its page says which, and
    nothing was written: it carries on as it was."""

    def __init__(self, reason: str) -> None:
        super().__init__(f"the device refused the upload: {reason}")
        self.reason = reason


def upload_refusal(page: str) -> str | None:
    """Why Tasmota's page after an upload says it failed, or None if it does
    not: "Upload Failed" in red, then the reason ("Not enough space", say)."""
    found = re.search(r"Upload\s*<font[^>]*>\s*Failed\s*</font>\s*</b>(.*?)</div>", page, re.S | re.I)
    if not found:
        return None
    return " ".join(re.sub(r"<[^>]+>", " ", found.group(1)).split()) or "no reason given"


# A device is on the LAN, so requests go straight to it: never through a proxy
# from http_proxy/HTTPS_PROXY in the environment, which cannot route to
# 192.168.x.x and fails exactly as if the device were absent.

# How long a request the device has not answered is kept open after its caller
# has stopped waiting.  Tasmota answers nothing while Berry runs, and a request
# it then finds given up on - closed, or forgotten by this computer (Linux
# forgets a closed one after a minute) - leaves its web server stuck for good:
# the device answers ping and nothing else until it is switched off and on.  One
# such request was enough, on a real device with Tasmota 15.6.0.  So a request
# that reached the device is never closed unanswered: it is held open here, and
# the device's late answer read and dropped.  Longer than any Berry runs.
HOLD_SECONDS = 20 * 60
# A held request to a device that has since restarted, cutting off the reply,
# will never be answered.  Keepalive tells the two apart: a busy device's network answers it,
# as it answers ping, and a restarted one refuses the old connection, which
# ends the hold within seconds.  Checked every 10s, given up after 5 minutes
# of no answer at all (the device off the network for that long).
KEEPALIVE_IDLE, KEEPALIVE_INTERVAL, KEEPALIVE_COUNT = 10, 10, 30
# A device that has not answered this many requests will not answer another one
# sooner: it is not sent, only added to the device's queue, and fails at once.
MOST_HELD = 3
_held: list[tuple[str, threading.Thread]] = []


def held_requests(host: str | None = None) -> int:
    """How many requests a device has not answered yet, held open for it."""
    return sum(1 for to, worker in _held if worker.is_alive() and host in (None, to))


def _keep_alive(sock: socket.socket) -> None:
    """Turn on keepalive, at the pace above where the system allows it."""
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
    for name, value in (("TCP_KEEPIDLE", KEEPALIVE_IDLE), ("TCP_KEEPALIVE", KEEPALIVE_IDLE),
                        ("TCP_KEEPINTVL", KEEPALIVE_INTERVAL), ("TCP_KEEPCNT", KEEPALIVE_COUNT)):
        option = getattr(socket, name, None)
        if option is not None:
            try:
                sock.setsockopt(socket.IPPROTO_TCP, option, value)
            except OSError:
                pass  # not settable here: the system's own pace, then
    if hasattr(socket, "SIO_KEEPALIVE_VALS") and not hasattr(socket, "TCP_KEEPIDLE"):
        try:  # older Windows: on, idle and interval in milliseconds
            sock.ioctl(socket.SIO_KEEPALIVE_VALS, (1, KEEPALIVE_IDLE * 1000, KEEPALIVE_INTERVAL * 1000))
        except OSError:
            pass


class ToldBody:
    """An upload's body, its share told as each piece goes (output.MovedShare),
    by which the fault suites bring a fault part way through it."""

    PIECE = 16 * 1024

    def __init__(self, data: bytes, what: str) -> None:
        self.data, self.moved = data, output.MovedShare(what)

    def __len__(self) -> int:
        return len(self.data)

    def pieces(self) -> Iterator[bytes]:
        for at in range(0, len(self.data), self.PIECE):
            yield self.data[at:at + self.PIECE]
            self.moved(min(at + self.PIECE, len(self.data)), len(self.data))


def _exchange(host: str, method: str, target: str, headers: dict[str, str],
              body: bytes | ToldBody | None, timeout: float) -> tuple[int, str, Any, bytes]:
    """One HTTP request and its (status, reason, headers, body).

    Connecting is given `timeout`, and a failure raises URLError, as urllib
    does.  A request that reached the device and is not answered within the rest
    of `timeout` raises socket.timeout, as urllib's does - and is held open.
    """
    if held_requests(host) >= MOST_HELD:
        raise socket.timeout(f"{host} has not answered {MOST_HELD} requests yet")
    name, _, port = host.partition(":")
    connection = http.client.HTTPConnection(name, int(port) if port else 80, timeout=timeout)
    started = time.monotonic()
    try:
        connection.connect()
    except OSError as exc:
        connection.close()
        raise urllib.error.URLError(exc) from exc
    outcome: dict[str, Any] = {}
    answered = threading.Event()

    def converse() -> None:
        try:
            connection.sock.settimeout(HOLD_SECONDS)
            _keep_alive(connection.sock)
            try:
                if isinstance(body, ToldBody):
                    connection.request(method, target, body=body.pieces(),
                                       headers={**headers, "Content-Length": str(len(body))})
                else:
                    connection.request(method, target, body=body, headers=headers)
            except OSError as exc:
                raise urllib.error.URLError(exc) from exc
            response = connection.getresponse()
            outcome["reply"] = (response.status, response.reason, response.headers, response.read())
        except BaseException as exc:  # noqa: BLE001 - the caller's, if it is still waiting
            outcome["error"] = exc
        finally:
            connection.close()
            answered.set()

    worker = threading.Thread(target=converse, daemon=True)
    worker.start()
    if not answered.wait(max(0.0, timeout - (time.monotonic() - started))):
        _held[:] = [held for held in _held if held[1].is_alive()] + [(host, worker)]
        raise socket.timeout(f"{host} did not answer within {timeout:g}s")
    if "error" in outcome:
        raise outcome["error"]
    return outcome["reply"]


# Tasmota counts a boot when it has been up 10 s (BOOT_LOOP_TIME), at the turn
# of that second; a second more, so a count read then is this boot's.
BOOT_COUNTED_AFTER = 11


def uptime_of(text: Any) -> int | None:
    """Seconds in Tasmota's uptime as Status 1 gives it, "1T02:03:04"."""
    found = re.fullmatch(r"(\d+)T(\d+):(\d+):(\d+)", text) if isinstance(text, str) else None
    if not found:
        return None
    days, hours, minutes, seconds = (int(part) for part in found.groups())
    return ((days * 24 + hours) * 60 + minutes) * 60 + seconds


# How many looks in a row a device must miss to have gone: one answer lost is
# as often the network as a restart.
GONE_AFTER = 2


class Gone:
    """Whether a device that was answering has gone, from each look at it in
    turn (seen): once it has missed GONE_AFTER in a row, and from then on. A
    look it answered between two misses starts the count again."""

    def __init__(self, after: int = GONE_AFTER) -> None:
        self.after, self.missed, self.gone = after, 0, False

    def seen(self, answered: bool) -> bool:
        """Whether it has gone, now that it `answered` this look or not."""
        self.missed = 0 if answered else self.missed + 1
        self.gone = self.gone or self.missed >= self.after
        return self.gone


# A look missed within this long of asking Tasmota to restart is taken for
# its restart where it says nothing else of it (Device.wait_for_reboot). It
# answers, then restarts, saving its settings first where they changed
# (Reset 4, a template): seen in the emulator, back 11-15 s after it was
# asked, so its looks are missed inside that. That a miss so soon is its
# restart more often than the network is inferred, not measured.
MISSED_AS_RESTART_WITHIN = 15.0


# How much shorter than the time since a device was asked to restart its
# uptime must be to say it started again (younger): its uptime against this
# computer's clock, whole seconds cut down and counted by its own loop.
RESTART_MARGIN = 2.0
# The same, in Booted.wait_for_reboot only, once it has missed a look since
# it was asked, its boot from before unknown: the miss says it went, which
# one that never went shows only from the network. Smaller for a case seen
# in the emulator - Tasmota restarted at once, a look missed, then up 10 s
# 12 s in - which RESTART_MARGIN misses. restart.back_after_going keeps to
# RESTART_MARGIN: a device just started when asked, its count falling
# behind, would otherwise be taken for one restarted after a blip.
MISSED_MARGIN = 1.0


def younger(since: float, asked: float, now: int | None, margin: float) -> bool:
    """Whether a Tasmota saying the uptime `now`, read after `asked`, has been
    up for less than the time since `since` (time.monotonic()s) by more than
    `margin` seconds: it has started again since.  The margin is for its
    uptime against this computer's clock: whole seconds, cut down, counted
    by Tasmota's own once-a-second loop, which falls behind while it is busy
    - one that never went reads up to a second under the time passed, and
    more where its loop was held up."""
    return now is not None and now + margin < asked - since


def restarted_since(since: float, asked: float, started_at: str | None, before: int | None,
                    current: str | None, now: int | None) -> bool:
    """Whether a Tasmota on the boot `started_at` with the uptime `before`
    when `since` (a time.monotonic()), saying the boot `current` and the
    uptime `now` when `asked`, has started again since: another boot, an
    uptime gone backwards, or one shorter than the time since by more than
    its loop falling behind could leave it (younger, by RESTART_MARGIN).  Each None
    where it did not say."""
    if started_at is not None and current is not None and current != started_at:
        return True
    # Up for less time than has passed since: it has started again since.
    # The uptime alone misses that on a device with no clock when a settings
    # reset brought its boot count back to the same number and it first
    # answers with its uptime already past `before` - held up by the request
    # the restart cut off, say.
    return younger(since, asked, now, RESTART_MARGIN) or (before is not None and now is not None and now < before)


def restarted_once_gone(since: float, asked: float, now: int | None) -> bool:
    """Whether a device that has missed looks since `since` (a
    time.monotonic()), answering when `asked` with the uptime `now`, has
    started again since: an uptime shorter than the time since by more
    than RESTART_MARGIN, as restarted_since has it, or, where it says no
    uptime, its answering at all. Its boot from before unknown:
    restart.back_after_going's rule once the device has gone
    (Booted.wait_for_reboot's, once a look was missed, takes MISSED_MARGIN
    instead)."""
    return now is None or younger(since, asked, now, RESTART_MARGIN)


# What one look at a device waited for to restart found
# (Booted.look_for_restart): its boot, an answer saying none, or no answer.
ANSWERED, SAID_NOTHING, MISSED = "answered", "said nothing", "missed"


# Which boot a firmware is on, as Booted.boot says it: its boot (Tasmota's
# started_at, the helper's boot id) and its uptime in seconds, each None where
# it does not say.
Boot = tuple[str | None, int | None]


def answering_within(answers: Callable[[], bool], timeout: float, poll: float = 3.0,
                     followed: Callable[[], bool] = lambda: False) -> float | None:
    """Seconds until a device answered (`answers`, asked every `poll` seconds,
    and again at once where `followed` says it answered at another address):
    None where it did not within `timeout`."""
    started = time.monotonic()
    deadline = started + timeout
    while time.monotonic() < deadline:
        if answers():
            return time.monotonic() - started
        if followed():
            continue
        time.sleep(poll)
    return None


class Booted:
    """A firmware that says which boot it is on (boot), so its restart is told
    by its boot changing (wait_for_reboot), not by looks missed alone: one
    back within seconds can answer at every look, and looks lost to a Wi-Fi
    blip are no restart. Tasmota (Device), this project's helper
    (helper_protocol.Helper) and OpenBeken (openbeken.OpenBeken, by its
    uptime alone) are told so alike, by this one way
    (restart.until_restarted). A subclass gives `host`, boot and reachable."""

    host: str
    # Whether its uptime starts again at each start, so one shorter than the
    # time since it was asked to restart says it did, its boot from before
    # unread (restart.back_after_going).
    uptime_starts_again = True

    def boot(self, timeout: float | None = None) -> Boot:
        """Which boot it is on and its uptime in seconds, from one request,
        each None where it does not say. Raises DeviceError where it answers
        without saying, OSError where it does not answer."""
        raise NotImplementedError

    def started(self) -> Boot:
        """Its boot and uptime as wait_for_reboot compares with them, read
        before it is asked to restart: boot's where nothing more is needed."""
        return self.boot()

    def reachable(self, timeout: float = 3.0) -> bool:
        """Whether it answered at all."""
        raise NotImplementedError

    def _followed(self) -> bool:
        """Whether it answered at another address, now `host`: never, where
        nothing says where it went."""
        return False

    def look_for_restart(self, timeout: float = 2.0) -> tuple[str, Boot, float]:
        """One look at it while its restart is waited for: what it found
        (ANSWERED with its boot, SAID_NOTHING where it answered without
        saying - restarting as it was asked, say - or MISSED, then followed
        to where it says it went, asked there next), its boot ((None, None)
        but where ANSWERED), and the time.monotonic() read before asking, so
        a slow answer cannot make it look younger than it is. Raises
        NeedsPassword at once: waiting brings no password."""
        asked = time.monotonic()
        try:
            return ANSWERED, self.boot(timeout=timeout), asked
        except NeedsPassword:
            raise
        except (DeviceError, urllib.error.HTTPError, http.client.HTTPException):
            return SAID_NOTHING, (None, None), asked
        except (urllib.error.URLError, OSError):
            self._followed()   # back on another address: asked there next
            return MISSED, (None, None), asked

    def wait_reachable(self, timeout: float = 180.0, poll: float = 3.0) -> float:
        """Block until the device answers.  Returns seconds waited."""
        waited = answering_within(self.reachable, timeout, poll, self._followed)
        if waited is None:
            raise DeviceError(f"{self.host} did not answer within {timeout:.0f}s")
        return waited

    def boot_changed(self, since: float, started_at: str | None = None,
                     before: int | None = None, timeout: float | None = None) -> bool:
        """Whether the device, answering, has started again since `since` (a
        time.monotonic()), when it was on the boot `started_at` (as
        started_at read it) with the uptime `before` - either None where it
        did not say: another boot, an uptime gone backwards, or one shorter
        than the time since.  One request, never waited on (boot).  Raises
        DeviceError or OSError where it does not answer."""
        asked = time.monotonic()
        return restarted_since(since, asked, started_at, before, *self.boot(timeout))

    def wait_for_reboot(
        self,
        timeout: float = 240.0,
        settle: float = 5.0,
        before: int | None = None,
        started_at: str | None = None,
        within: float | None = None,
        since: float | None = None,
    ) -> float:
        """Wait for the device to restart.  Returns seconds waited.

        A restart is confirmed by its boot or uptime (restarted_since), not by
        catching the device offline between two pings - a reboot can easily
        complete inside one polling gap, and then nothing looks like it
        happened.  One request a look (boot), which tells it offline too.
        With `within`, given up once that long has passed with every look
        answered on the same boot, none missed: it never went.  `since`:
        when it was asked to restart (a time.monotonic()), answering then;
        the wait's start where not given.

        With no boot nor uptime from before (`started_at`, `before`), a
        restart is told from `since`: an uptime shorter than the time since
        by more than RESTART_MARGIN (restarted_since); a look missed, then
        one shorter by more than MISSED_MARGIN; or, where it says no
        uptime, its going (Gone: GONE_AFTER looks missed in a row) and
        answering again, or one look missed within MISSED_AS_RESTART_WITHIN
        of `since`, when Tasmota restarts, then an answer.  Never a look lost alone
        after that, as often the network, nor a low uptime alone, as a
        device started a moment before has.  Its limit: one that restarted
        within a second or so of `since`, missing no look, reads as one
        that never went - so a caller reads the boot first (started),
        which tells it.  Raises NeedsPassword at once: waiting brings no
        password.
        """
        started = time.monotonic()
        since = started if since is None else since
        deadline = started + timeout
        nothing_before = before is None and started_at is None
        gone = Gone()
        stayed = True   # every look answered, on the same boot
        missed_at = None   # when a look was first missed
        while time.monotonic() < deadline:
            time.sleep(3.0)
            found, (current, now), asked = self.look_for_restart()
            gone.seen(found != MISSED)
            if found != ANSWERED:
                stayed = False
                if found == MISSED and missed_at is None:
                    missed_at = asked
                continue
            if restarted_since(since, asked, started_at, before, current, now) or (
                    nothing_before and missed_at is not None
                    and (younger(since, asked, now, MISSED_MARGIN) if now is not None
                         else gone.gone or missed_at - since <= MISSED_AS_RESTART_WITHIN)):
                time.sleep(settle)
                return time.monotonic() - started
            if within is not None and stayed and time.monotonic() - started >= within:
                raise DeviceError(f"{self.host} did not restart: it answered on the same boot at every look "
                                  f"for {within:.0f}s")
        if gone.missed >= gone.after:   # gone at the end, not back since
            raise DeviceError(f"{self.host} went, and did not answer again within {timeout:.0f}s")
        raise DeviceError(
            f"{self.host} did not restart within {timeout:.0f}s "
            + (f"(uptime never reset below {before}s)" if before is not None
               else "(still on the boot it was on)" if started_at is not None
               else "(nothing it said showed a restart)")
        )


# The commands that restart Tasmota, alone or in a Backlog, of those this tool
# gives: a template restarts one that runs on its template already.
RESTARTS = re.compile(r"(?:^(?:Backlog\s)?|;)\s*(?:Restart|Reset|Module|Template)\s+\S", re.IGNORECASE)


class Device(Booted):
    def __init__(
        self,
        host: str,
        user: str | None = None,
        password: str | None = None,
        timeout: float = 10.0,
        follow: Callable[[], str | None] | None = None,
        before_restart: Callable[[Device], None] | None = None,
    ) -> None:
        self.host = host
        self.user = user
        self.password = password
        self.timeout = timeout
        # Where the device is now, found by its hardware address (a run's
        # join.DeviceFinder.poll): asked while it does not answer at `host`,
        # as a restart can bring it back on another address - a router may
        # give a new firmware another, which nobody had reserved.
        self.follow = follow
        # Called with this Device before a command that restarts it (RESTARTS):
        # a motor it drives is stopped first (motor.before_restart).
        self.before_restart = before_restart

    def _followed(self) -> bool:
        """Whether the device answered `follow` at another address, now `host`."""
        found = self.follow() if self.follow else None
        if found and found != self.host:
            self.host = found
            return True
        return False

    # -- plumbing -----------------------------------------------------------

    @property
    def base_url(self) -> str:
        return f"http://{self.host}"

    def _auth_params(self) -> dict[str, str]:
        if self.password:
            return {"user": self.user or TASMOTA_USER, "password": self.password}
        return {}

    def _request(self, method: str, path: str, params: dict[str, str], timeout: float,
                 body: bytes | ToldBody | None = None, headers: dict[str, str] | None = None,
                 refused: bool = False) -> bytes:
        """The reply's body; an error status raises HTTPError, and a redirect
        is followed, as urllib does.

        The web password goes only to Tasmota that asks for it: a request is
        sent without it, and sent again with it where Tasmota refuses it for
        want of it (_asks_password) - so a device without one, or a firmware
        other than Tasmota, ESPHome behind its web login among them, is never
        sent it.  `refused`: sent with it at once where the address's last
        request without it was refused so (_ASKING) - an upload, whose page
        fetched just before was, and whose image is not sent twice."""
        deadline = time.monotonic() + timeout
        with_it = bool(refused and self.password and self.host in _ASKING)
        status, reason, replied, data, target = self._send(method, path, params, deadline, body, headers, with_it)
        if not with_it:
            if self._asks_password(path, status, replied, data, deadline):
                _ASKING.add(self.host)
                if self.password:
                    status, reason, replied, data, target = self._send(
                        method, path, params, deadline, body, headers, True)
            else:
                _ASKING.discard(self.host)
        if status >= 400:
            raise urllib.error.HTTPError(
                f"{self.base_url}{target}", status, reason, replied, io.BytesIO(data))
        return data

    def _asks_password(self, path: str, status: int, replied: Any, data: bytes, deadline: float) -> bool:
        """Whether a reply without the web password is Tasmota asking for it:
        its command interface's own refusal (_says_password), or another
        page's challenge for HTTP Basic in Tasmota's realm where its command
        interface, asked at once, refuses so too (_tasmota_refuses).  ESPHome's
        web login asks in the same realm, and its command interface is not
        Tasmota's: the realm alone never has the password sent."""
        if status != 401:
            return False
        if path == "/cm":
            return _says_password(data)
        challenge = (replied.get("WWW-Authenticate") or "").strip()
        return (bool(self.password) and challenge.lower().startswith("basic ") and REALM in challenge
                and self._tasmota_refuses(deadline))

    def _tasmota_refuses(self, deadline: float) -> bool:
        """Whether the device's command interface, asked nothing and sent no
        password, refuses as Tasmota's does for want of one (_says_password):
        nothing runs, and nothing goes into its console log."""
        try:
            status, _, _, data, _ = self._send("GET", "/cm", {}, deadline, None, None, False)
        except (DeviceError, urllib.error.URLError, OSError, http.client.HTTPException):
            return False
        return status == 401 and _says_password(data)

    def _send(self, method: str, path: str, params: dict[str, str], deadline: float,
              body: bytes | ToldBody | None, headers: dict[str, str] | None,
              with_password: bool) -> tuple[int, str, Any, bytes, str]:
        """One request, its redirects within the device followed: its reply's
        (status, reason, headers, body) and the target that gave it.  With its
        web password where `with_password`."""
        # A web password goes as every Tasmota page wants it, HTTP Basic; the
        # command interface takes it in the query as well, as older Tasmota
        # wanted it, and is the only page that reads it there.
        auth = self._auth_params() if with_password else {}
        query = urllib.parse.urlencode({**(auth if path == "/cm" else {}), **params})
        target = f"{path}?{query}" if query else path
        # Tasmota refuses /cm requests with no Referer as CSRF protection and
        # answers by closing the connection, which looks exactly like the device
        # being absent.  Presenting the device's own page satisfies the check
        # without asking the operator to set SetOption128.
        sent = {"User-Agent": "Autoflash/1", "Referer": f"{self.base_url}/",
                "Connection": "close", **(headers or {})}
        if auth:
            token = base64.b64encode(f"{auth['user']}:{auth['password']}".encode()).decode("ascii")
            sent["Authorization"] = f"Basic {token}"
        for _ in range(4):
            status, reason, replied, data = _exchange(
                self.host, method, target, sent, body, max(0.1, deadline - time.monotonic()))
            location = urllib.parse.urlsplit(replied.get("Location") or "")
            # Only within the device: its password never goes elsewhere.
            if (status in (301, 302, 303, 307, 308) and location.path
                    and (not location.netloc or same_host(location.netloc, self.host))
                    and (method == "GET" or status in (301, 302, 303))):
                target = urllib.parse.urlunsplit(("", "", location.path, location.query, ""))
                method, body = "GET", None
                sent = {name: value for name, value in sent.items() if name != "Content-Type"}
                continue
            return status, reason, replied, data, target
        raise DeviceError(f"{self.host} redirected {path} too many times")

    def _get(self, path: str, params: dict[str, str], timeout: float) -> str:
        try:
            return self._request("GET", path, params, timeout).decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            if path == "/cm" and _wants_password(exc):
                raise NeedsPassword(self.host, bool(self.password)) from exc
            if exc.code in (401, 403):
                raise DeviceError(
                    f"{self.host} refused the request (HTTP {exc.code}); "
                    f"the web UI has a password - {PASSWORD_HINT}"
                ) from exc
            raise

    def wants_password(self, timeout: float = 5.0) -> bool | None:
        """Whether this is a Tasmota that wants a web password this Device
        does not have, none or another: True when it says so, False when it
        answers otherwise, None when it does not answer.  Its command
        interface is asked nothing, so it runs nothing, and nothing goes into
        the device's console log."""
        try:
            self._get("/cm", {}, timeout)
        except NeedsPassword:
            return True
        except (DeviceError, urllib.error.HTTPError):
            return False  # an answer, and not that one
        except (urllib.error.URLError, OSError, http.client.HTTPException):
            return None
        return False

    # -- commands -----------------------------------------------------------

    def console_log(self, timeout: float | None = None) -> list[str]:
        """The lines in Tasmota's web console log, oldest first.

        The page answers only requests with a Referer, which _get sends.
        """
        body = self._get("/cs", {"c2": "0"}, timeout or self.timeout)
        # Framed as "<index>}1<reset>}1<lines>}1": only the lines are the log.
        parts = body.split("}1", 2)
        if len(parts) == 3:
            body = parts[2].removesuffix("}1")
        return [line.strip() for line in re.split(r"[\x1e\n]", body) if line.strip()]

    def command(self, command: str, timeout: float | None = None) -> Any:
        """Run one Tasmota console command and return parsed JSON when possible."""
        if self.before_restart and RESTARTS.search(command):
            self.before_restart(self)
        body = self._get("/cm", {"cmnd": command}, timeout or self.timeout)
        try:
            return json.loads(body)
        except json.JSONDecodeError:
            return body.strip()

    @staticmethod
    def _reject_unknown_command(result: Any) -> Any:
        if isinstance(result, dict):
            for value in result.values():
                if isinstance(value, str) and value.strip().lower() == "unknown":
                    raise DeviceError(
                        "this firmware has no Berry console - Safeboot and other "
                        "minimal builds cannot run these checks"
                    )
        return result

    def berry(self, code: str, timeout: float | None = None) -> Any:
        """Run one Berry statement or expression through the ordinary console.

        `Br` is the console prefix for Berry; the Berry scripting console is not
        involved and nothing is pasted by hand.
        """
        return self._reject_unknown_command(self.command(f"Br {code}", timeout=timeout))

    # The driver's class, by which Tasmota says it has it.
    AT_NEXT_SAVE_CLASS = "AutoflashAtSave"

    def at_next_save(self, commands: list[str], timeout: float | None = None) -> bool:
        """Have Tasmota run `commands` at its next restart, as it saves its
        settings: a Berry driver for save_before_restart, which every restart
        calls just before the save (settings.ino SettingsSaveAll).  So a name
        or template goes in with a restart the device makes anyway - after
        Reset 4 has rebuilt the defaults, or once the Wi-Fi given through its
        setup page has connected - and costs none of its own.  Kept in memory
        only: gone with that restart, and one given again replaces it.

        It runs once: a command that saves the settings itself (SaveData
        does, SettingsSaveAll) would call it again, and again - in the
        emulator, until Tasmota's stack overflowed and it restarted before
        the save, its settings lost.  No such command is given it either.

        True once Tasmota took the driver; False from a firmware without
        Berry (a safeboot) or one that refused it."""
        if os.environ.get("AUTOFLASH_EMULATOR_NO_AT_SAVE"):
            return False  # the emulator's tests: as a Tasmota that would not take it
        if any("'" in c or "\\" in c for c in commands):
            raise ValueError("a command for at_next_save cannot hold a quote or backslash")
        if any(c.split()[0].lower() in ("savedata", "backlog", "restart", "reset") for c in commands):
            raise ValueError("a command for at_next_save cannot save, queue or restart")
        listed = ",".join(f"'{c}'" for c in commands)
        code = (
            "import global "
            f"class {self.AT_NEXT_SAVE_CLASS} var c, done def init(c) self.c=c end "
            "def save_before_restart() if self.done return end self.done=true "
            "for x:self.c tasmota.cmd(x) end end end "
            "if global.contains('autoflash_at_save') tasmota.remove_driver(global.autoflash_at_save) end "
            f"global.autoflash_at_save={self.AT_NEXT_SAVE_CLASS}([{listed}]) "
            "tasmota.add_driver(global.autoflash_at_save)"
        )
        try:
            # Statements answer nothing (Berry's strict mode refuses a value
            # after them): whether the driver is in is asked after.
            self.berry(code, timeout=timeout)
            result = self.berry("classname(autoflash_at_save)", timeout=timeout)
        except (DeviceError, OSError, http.client.HTTPException):
            return False  # the restart then goes as without it
        return isinstance(result, dict) and result.get("Br") == self.AT_NEXT_SAVE_CLASS

    def berry_value(self, code: str, name: str, timeout: float = 120.0) -> str:
        """Run `code` (which must assign the global `name`), then read it back."""
        self.berry(code, timeout=timeout)
        result = self.berry(name, timeout=self.timeout)
        if isinstance(result, dict):
            for key in ("Br", "BrResult", "berry"):
                if key in result:
                    return str(result[key]).strip()
            if len(result) == 1:
                return str(next(iter(result.values()))).strip()
        return str(result).strip()

    def sha_region(self, address: int, length: int, timeout: float = 180.0) -> str:
        """SHA-256 of a flash region, computed on the device in 4 KiB reads."""
        code = (
            "import flash import crypto var _h=crypto.SHA256() var _o=0 "
            f"while _o<{length} var _c={length}-_o if _c>4096 _c=4096 end "
            f"_h.update(flash.read({address}+_o,_c)) _o+=_c tasmota.yield() end "
            "_s=_h.out().tohex()"
        )
        digest = self.berry_value(code, "_s", timeout=timeout).lower().strip('"')
        if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
            raise DeviceError(
                f"expected a SHA-256 from the device, got {digest[:40]!r} - the "
                "running firmware probably cannot execute Berry"
            )
        return digest

    # Bytes of flash a read asks for at a time: Tasmota answers a command in
    # one buffer, and this, as hex, sits well inside it.
    READ_CHUNK = 512

    def read_region(self, address: int, length: int, timeout: float = 30.0) -> bytes:
        """`length` bytes of flash from `address`, read on the device as hex."""
        out = bytearray()
        while len(out) < length:
            size = min(self.READ_CHUNK, length - len(out))
            text = self.berry_value(f"import flash _r=flash.read({address + len(out)},{size}).tohex()",
                                    "_r", timeout=timeout).strip('"')
            try:
                chunk = bytes.fromhex(text)
            except ValueError:
                chunk = b""
            if len(chunk) != size:
                raise DeviceError(f"expected {size} bytes of flash from the device, got {text[:40]!r} - "
                                  "the running firmware probably cannot execute Berry")
            out += chunk
        return bytes(out)

    # -- state --------------------------------------------------------------

    def firmware_version(self) -> str:
        """Version string, from the command endpoint or failing that the UI.

        Minimal builds such as Safeboot do not serve /cm, so a version read that
        only knows about /cm reports nothing and the caller sees silence rather
        than an answer.  NeedsPassword where it refuses for want of its web
        password: its page would only say nothing, and a wait for a version
        would wait it out.
        """
        try:
            status = self.command("Status 2")
        except NeedsPassword:
            raise
        except (DeviceError, urllib.error.URLError, OSError):
            status = None
        if isinstance(status, dict):
            version = str(status.get("StatusFWR", {}).get("Version", ""))
            if version:
                return version
        return self.version_from_page()

    def version_from_page(self) -> str:
        """Whatever the web UI says about itself, including 'safeboot'."""
        try:
            page = self._get("/", {}, self.timeout)
        except (DeviceError, urllib.error.URLError, OSError):
            return ""
        # Its footer: "Tasmota 15.6.0 (release-safeboot) by Theo Arends" - the
        # build's name too, which tells Tasmota's own from this tool's.
        found = re.search(r"(\d+\.\d+\.\d+[^<\s]*)(\s*\([\w.-]+\))?", page)
        version = "".join(part for part in found.groups() if part) if found else ""
        if "safeboot" in page.lower() and "safeboot" not in version.lower():
            version = (version + " (safeboot)").strip()
        return version

    def status_sts(self) -> dict[str, Any]:
        """Tasmota's state now (Status 11's StatusSTS) - its uptime and its
        Wi-Fi among it - or {} where it does not say."""
        status = self.command("Status 11")
        sts = status.get("StatusSTS") if isinstance(status, dict) else None
        return sts if isinstance(sts, dict) else {}

    def wifi_status(self) -> dict[str, Any]:
        """The Wi-Fi Tasmota is on as it says it (StatusSTS's Wifi: its SSId,
        Signal and so on), or {} where it does not say."""
        wifi = self.status_sts().get("Wifi")
        return wifi if isinstance(wifi, dict) else {}

    def uptime_seconds(self) -> int | None:
        value = self.status_sts().get("UptimeSec")
        return value if isinstance(value, int) else None

    def started_at(self) -> str | None:
        """Which boot this is: the device's own boot time and boot count.

        A restart changes it whatever the uptime happened to be before, so it
        catches a restart that follows closely on another, which an uptime
        comparison misses.  The count covers a device with no clock, whose boot
        time would read the same every time.

        Tasmota counts a boot only once it has been up BOOT_COUNTED_AFTER: read
        before then, the count goes up by one later in the same boot, which
        looked like a restart (seen in the emulator: an upload cut off taken
        for one the device took and booted).  So that long is waited for first.
        """
        for _ in range(2):
            boot, uptime = self.boot()
            if uptime is None or uptime >= BOOT_COUNTED_AFTER:
                break
            time.sleep(BOOT_COUNTED_AFTER - uptime)
        return boot

    def started(self) -> Boot:
        """Its boot (started_at, once Tasmota has counted it) and uptime."""
        return self.started_at(), self.uptime_seconds()

    def boot(self, timeout: float | None = None) -> Boot:
        """Which boot this is, as started_at says it, and the uptime, from one
        Status 1, read at once: a boot not counted yet reads as the one before
        it (started_at waits for that), so it is only compared with one read
        by started_at, as boot_changed does.  Each None where it does not
        say."""
        status = self.command("Status 1", timeout=timeout)
        prm = status.get("StatusPRM") if isinstance(status, dict) else None
        if not isinstance(prm, dict):
            return None, None
        boot = (f"{prm.get('StartupUTC')}#{prm.get('BootCount')}"
                if prm.get("StartupUTC") or prm.get("BootCount") is not None else None)
        return boot, uptime_of(prm.get("Uptime"))

    def is_safeboot(self) -> bool:
        if "safeboot" in self.firmware_version().lower():
            return True
        try:
            return "safeboot" in self._get("/", {}, self.timeout).lower()
        except (DeviceError, urllib.error.URLError, OSError):
            return False

    def start_app(self) -> str:
        """Ask Tasmota's safeboot to start the Tasmota it holds, as its own
        page's switch does: that set to start, and a restart.  One that cannot
        start leaves the device on the safeboot again."""
        return self._get("/u4", {"u4": "ota", "api": ""}, self.timeout)

    def reachable(self, timeout: float = 3.0) -> bool:
        """True when the device answered at all, including refusing us.

        HTTPError is a subclass of URLError, so a password-protected device
        answering 401 must be treated as present rather than absent.
        """
        try:
            self._get("/cm", {"cmnd": "Status 0"}, timeout)
            return True
        except urllib.error.HTTPError:
            return True
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError):
            return False

    def answers(self, timeout: float = 3.0) -> bool:
        """True when the device's web page answers - without a trace on the device.

        Not a console command, as reachable() sends: its output goes into the
        device's console log, which keeps only the last few kilobytes, and would
        push out what the device said there when a step stopped.
        """
        try:
            self._get("/", {}, timeout)
            return True
        except urllib.error.HTTPError:
            return True
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError,
                http.client.HTTPException):
            return False

    # -- firmware upload ----------------------------------------------------

    def upload_image(self, name: str, image: bytes, timeout: float = 600.0) -> str:
        """POST the application `image`, as a file called `name`, to Tasmota's
        or Safeboot's upgrade endpoint: one held in memory, never written to
        disk (the helper, its Wi-Fi sector trailing it)."""
        # Mirror what the browser does: fetch the upgrade page first, then post
        # to u2 with the file size in the query.  Tasmota's own form action is
        # "u2?fsz=" and its JavaScript fills the size in; without it the upload
        # is accepted, the device restarts, and nothing is ever committed.
        return self._upload("/up", name, image, timeout)

    def download_settings(self, timeout: float = 30.0) -> bytes:
        """Tasmota's configuration backup (the .dmp file the web UI offers)."""
        return self._request("GET", "/dl", {}, timeout)

    def restore_settings(self, backup: bytes, timeout: float = 60.0) -> str:
        """Restore a configuration backup; Tasmota checks it, saves it and restarts."""
        # Visiting the restore page is what marks the next upload as settings.
        return self._upload("/rs", "Config.dmp", backup, timeout)

    def _upload(self, page: str, filename: str, payload: bytes, timeout: float) -> str:
        boundary = "----autoflash" + secrets.token_hex(8)
        content_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        body = b"".join(
            [
                f"--{boundary}\r\n".encode(),
                f'Content-Disposition: form-data; name="u2"; filename="{filename}"\r\n'.encode(),
                f"Content-Type: {content_type}\r\n\r\n".encode(),
                payload,
                f"\r\n--{boundary}--\r\n".encode(),
            ]
        )
        # "refused" below is said of this upload's own page fetch: never of an
        # earlier request, which may have failed and left the address noted.
        _ASKING.discard(self.host)
        try:
            self._get(page, {}, self.timeout)
        except (DeviceError, urllib.error.URLError, OSError):
            if page != "/up":
                raise  # a restore must arm the restore page, or the file is taken as firmware
            # Its command interface asked instead, so a Tasmota wanting its
            # password is sent the image once, with it.  Where that fails too,
            # the image goes without it, and again with it if refused so.
            if self.password and self._tasmota_refuses(time.monotonic() + self.timeout):
                _ASKING.add(self.host)
        # Its web password at once where Tasmota just refused this upload's page for want of it.
        reply = self._request("POST", "/u2", {"fsz": str(len(payload))}, timeout, body=ToldBody(body, filename),
                              headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
                              refused=True)
        page = reply.decode("utf-8", errors="replace")
        # A refusal comes back as an ordinary page: seen in the fault matrix,
        # an image damaged on the way taken for a good one, and the run waiting
        # on a restart that never came.
        why = upload_refusal(page)
        if why is not None:
            raise UploadRefused(why)
        return page
