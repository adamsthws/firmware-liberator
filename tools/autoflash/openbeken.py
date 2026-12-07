"""OpenBeken on a converted device: what the tool asks of it over HTTP.

OpenBeken answers on port 80: GET /api/info says what it is (its chipset,
build, name and MAC); POST /api/cmnd runs one of its console commands and
answers with a JSON envelope; GET /api/flash/<start>-<length>, both in hex,
reads flash as raw bytes (the S61 build reads the whole 4 MB), and POST
/api/flash/<start> writes whole sectors from the download slot's start on
(write_flash, which checks them).  Every
address and command goes to a device that has already answered as OpenBeken.

An OpenBeken with a web password (its Config > WiFi page's "Enable web
authentication", user admin) refuses every /api/ request without it: a 401
with its own realm (REALM), which no other firmware's says. Each request is
then sent again with the password use_password gave for its address - only
then, so it goes to nothing else that answers there - and raises
NeedsPassword where none was given or not the right one, so nothing waits on
a device that will never answer.
"""

from __future__ import annotations

import base64
import http.client
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from . import device, errors, kinds

PORT = 80
# One request per 16 KiB, paced: the device's HTTP server is single-threaded and
# its TCP stack keeps each closed connection a while, so few, larger, spaced
# requests are what it copes with (tools/beken/backup.py found the pace).
FLASH_CHUNK = 0x4000
FLASH_PAUSE = 1.0
FLASH_TRIES = 4


class CommandError(RuntimeError):
    """OpenBeken refused a command, or did not know it (`unknown`)."""

    def __init__(self, message: str, unknown: bool = False, empty: bool = False):
        super().__init__(message)
        self.unknown = unknown
        self.empty = empty   # its words did not reach it: nothing was run (EMPTY)


# What a request asked of a device that does not answer as OpenBeken raises:
# no connection, or an answer cut short or not HTTP at all
# (http.client.HTTPException), which other devices on the network give - one
# echoing the request back, one sending a page with no status line. Each
# probe takes it as no answer, as esphome's pages do: it once crashed the
# network search.
NO_ANSWER = (OSError, http.client.HTTPException)


def _url(host: str, path: str) -> str:
    return f"http://{host}:{PORT}{path}" if ":" not in host else f"http://{host}{path}"


# What OpenBeken's refusal for want of its web password names itself
# (http_basic_auth.c): Tasmota's and ESPHome's say "Login Required".
REALM = "OpenBeken HTTP Server"
# Its web user: always this one, as Tasmota's; a web password is all that is set.
USER = "admin"
# The web password given for each address (use_password): sent only to what
# refuses a request there as OpenBeken (_open).
_PASSWORDS: dict[str, str] = {}
# The addresses whose last request without it was refused as OpenBeken's: a
# flash write sent at once with it (_open's `refused`), its read just before
# having been refused so. Any other answer there takes the address off.
_REFUSING: set[str] = set()


def use_password(host: str, password: str | None) -> None:
    """Give OpenBeken at `host` this web password, sent with a request there
    only where OpenBeken refuses it without (_open); None, none."""
    if password:
        _PASSWORDS[host] = password
    else:
        _PASSWORDS.pop(host, None)
        _REFUSING.discard(host)


class NeedsPassword(errors.Locked):
    """OpenBeken refused a request for want of its web password: none was
    given (use_password), or not the right one."""

    def __init__(self, host: str, given: bool) -> None:
        super().__init__(errors.OPENBEKEN_WEB_PASSWORD, host, given)


def wants_password(exc: urllib.error.HTTPError) -> bool:
    """Whether `exc` is OpenBeken's refusal for want of its web password."""
    return exc.code == 401 and REALM in (exc.headers.get("WWW-Authenticate") or "")


class _Redirects(urllib.request.HTTPRedirectHandler):
    """Redirects followed as urllib follows them, but its web password not
    taken along to another address: urllib's own copies every header."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        followed = super().redirect_request(req, fp, code, msg, headers, newurl)
        if followed is not None and not device.same_host(urllib.parse.urlsplit(newurl).netloc,
                                                         urllib.parse.urlsplit(req.full_url).netloc):
            followed.remove_header("Authorization")
        return followed


# urlopen's own opener but for its redirects (_Redirects).
_OPENER = urllib.request.build_opener(_Redirects)


def _open(host: str, request: urllib.request.Request | str, timeout: float, *, refused: bool = False):
    """urlopen(request); where OpenBeken at `host` refuses it for want of its
    web password, sent again with the one given for `host` (use_password) -
    so the password goes only to what refuses as OpenBeken, not to whatever
    answers at an address once OpenBeken's - and NeedsPassword where none was
    given, or that one is refused too.  `refused`: sent with it at once where
    the address's last request without it was refused so (_REFUSING) - a
    flash write, whose read just before was, and whose sectors are not sent
    twice."""
    if isinstance(request, str):
        request = urllib.request.Request(request)
    password = _PASSWORDS.get(host)
    if not (refused and password and host in _REFUSING):
        try:
            reply = _OPENER.open(request, timeout=timeout)
        except urllib.error.HTTPError as exc:
            if not wants_password(exc):
                _REFUSING.discard(host)
                raise
            exc.close()
            _REFUSING.add(host)
            if not password:
                raise NeedsPassword(host, False) from None
        else:
            _REFUSING.discard(host)
            return reply
    token = base64.b64encode(f"{USER}:{password}".encode("utf-8")).decode("ascii")
    request.add_header("Authorization", f"Basic {token}")
    try:
        return _OPENER.open(request, timeout=timeout)
    except urllib.error.HTTPError as exc:
        if wants_password(exc):
            exc.close()
            raise NeedsPassword(host, True) from None
        raise


def _get(host: str, path: str, timeout: float) -> bytes:
    with _open(host, _url(host, path), timeout) as reply:
        return reply.read()


def info(host: str, timeout: float = 4.0) -> dict[str, Any] | None:
    """What /api/info says, or None where OpenBeken does not answer there."""
    try:
        found = json.loads(_get(host, "/api/info", timeout))
    except (ValueError, *NO_ANSWER):
        return None
    return found if isinstance(found, dict) and "chipset" in found and "build" in found else None


def uptime_in(found: dict[str, Any]) -> int | None:
    """The seconds an OpenBeken has been up, as its /api/info `found` says
    them (uptime_s, a JSON number): None where it does not say. Neither
    Tasmota's ("1T02:03:04", device.uptime_of) nor the helper's (a line of
    text, helper_protocol.boot_of) is written alike, so each reads its own."""
    said = found.get("uptime_s")
    return said if isinstance(said, int) and not isinstance(said, bool) and said >= 0 else None


def uptime(host: str, timeout: float = 4.0) -> int | None:
    """The seconds OpenBeken at `host` has been up (uptime_in): None where it
    does not answer, or does not say."""
    return uptime_in(info(host, timeout) or {})


def kind(host: str, found: dict[str, Any], timeout: float = 4.0) -> kinds.Kind | None:
    """The kind of device the OpenBeken at `host` (its /api/info `found`) is
    on, when the tool installed it: its driver answers AutoflashKind
    for its own kind alone - its name says nothing, being alike on every
    firmware and the user's to change.  None for an OpenBeken the tool did
    not install, which knows no such command, or one that cannot say."""
    for candidate in kinds.on_chip(str(found.get("chipset") or "")):
        try:
            command(host, f"AutoflashKind {candidate.key}", timeout)
        except (CommandError, *NO_ANSWER):
            continue
        return candidate
    return None


def is_interim(host: str, timeout: float = 4.0) -> bool | None:
    """Whether the OpenBeken at `host` - one the tool installed (kind) - is
    the interim firmware an earlier release ran part way: that release's
    driver answers AutoflashInterim for it alone (one whose driver predates
    the command, or is 4.0.0's on, which has none, does not know it).  None
    where it does not answer."""
    try:
        command(host, "AutoflashInterim", timeout)
    except CommandError:
        return False
    except NO_ANSWER:
        return None
    return True


def is_readout(host: str, timeout: float = 4.0) -> bool:
    """Whether the OpenBeken at `host` is the readout build (readout_beken), a
    readout's for a few minutes: its driver answers AutoflashKind for
    "readout" alone, as each build does for its own kind."""
    try:
        command(host, "AutoflashKind readout", timeout)
    except (CommandError, *NO_ANSWER):
        return False
    return True


# Where the meter's calibration came from, in the words our ESPHome's
# Calibration sensor uses (esphome.calibration_state), by what the driver's
# AutoflashCalibration is asked.
CALIBRATION_STATES = {"stock": "stock store", "missing": "missing"}
CALIBRATION_CHANGED = "not the stock store's"


def calibration_state(host: str, timeout: float = 4.0) -> str | None:
    """Where the meter's calibration on the OpenBeken at `host` - one the tool
    installed (kind) - came from, as its driver says (AutoflashCalibration):
    the stock store's, missing from it, or neither (CALIBRATION_CHANGED: not
    applied, or calibrated by the device's owner since).  None from an OpenBeken
    whose driver predates the command, or that does not answer."""
    for asked, state in CALIBRATION_STATES.items():
        try:
            command(host, f"AutoflashCalibration {asked}", timeout)
        except CommandError as exc:
            if exc.unknown:
                return None
            continue
        except NO_ANSWER:
            return None
        return state
    return CALIBRATION_CHANGED


def is_openbeken(host: str, timeout: float = 4.0) -> bool:
    """Whether OpenBeken answers at `host`: one that wants its web password
    too, which only OpenBeken asks for as it does."""
    try:
        return info(host, timeout) is not None
    except NeedsPassword:
        return True


def version(found: dict[str, Any]) -> str:
    """The version in the build string OpenBeken reports ("... version 1.18.320")."""
    build = str(found.get("build", ""))
    return build.rsplit("version ", 1)[1].strip() if "version " in build else build


# Until openshwprojects/OpenBK7231T_App#2310 is in the pinned openbeken: tools/repo/upstream_integration/openbeken_2310_late_body.py
# What OpenBeken answers a command that came empty (CMD_GetResultString's
# CMD_RES_EMPTY_STRING): its web server takes the first read of a request for
# all of it, so a body that arrives a moment after the headers is never read
# and nothing is run (new_tcp_server.c; seen in the Beken emulator, a second
# ota_http). The tool sends no empty command, so it sends this one again,
# up to EMPTY_TRIES times in all, a moment apart.
EMPTY = "No command entered"
EMPTY_TRIES, EMPTY_PAUSE = 3, 1.0


def command(host: str, text: str, timeout: float = 10.0) -> str:
    """Run a console command, and give what it answered (the envelope's
    `msg`): sent again where its words did not reach the command (EMPTY)."""
    for attempt in range(1, EMPTY_TRIES + 1):
        try:
            return _command(host, text, timeout)
        except CommandError as exc:
            if not exc.empty or attempt == EMPTY_TRIES:
                raise
        time.sleep(EMPTY_PAUSE)
    raise AssertionError("unreachable")


def _command(host: str, text: str, timeout: float) -> str:
    request = urllib.request.Request(_url(host, "/api/cmnd"), data=text.encode("utf-8"), method="POST",
                                     headers={"Content-Type": "text/plain"})
    try:
        with _open(host, request, timeout) as reply:
            body = reply.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
    try:
        envelope = json.loads(body)
    except ValueError:
        return body.strip()
    if not isinstance(envelope, dict):
        return body.strip()
    if "error" in envelope:
        unknown = envelope["error"] == 501
        raise CommandError(f"{text.split()[0]}: {envelope.get('msg') or envelope['error']}"
                           + (" (not a command this OpenBeken knows)" if unknown else ""), unknown,
                           empty=envelope.get("msg") == EMPTY)
    return str(envelope.get("msg", ""))


def channels(host: str, timeout: float = 4.0) -> dict[str, int]:
    """Each channel's value, by number, as /api/channels gives them."""
    found = json.loads(_get(host, "/api/channels", timeout))
    return {str(k): int(v) for k, v in found.items()} if isinstance(found, dict) else {}


def read_flash(host: str, start: int, length: int, *, timeout: float = 30.0,
               progress=None) -> bytes:
    """`length` bytes of flash from `start`, in paced chunks, each tried again
    on a short or failed read."""
    out = bytearray()
    for address in range(start, start + length, FLASH_CHUNK):
        wanted = min(FLASH_CHUNK, start + length - address)
        data = b""
        for attempt in range(FLASH_TRIES):
            try:
                data = _get(host, f"/api/flash/{address:x}-{wanted:x}", timeout)
            except (OSError, urllib.error.URLError):
                data = b""
            if len(data) == wanted:
                break
            time.sleep(FLASH_PAUSE * (attempt + 1))
        if len(data) != wanted:
            raise OSError(f"short read of the device's flash at 0x{address:x}: {len(data)} of {wanted} bytes")
        out += data
        if progress:
            progress(len(out), length)
        if address + wanted < start + length:
            time.sleep(FLASH_PAUSE)
    return bytes(out)


def write_flash(host: str, start: int, data: bytes, *, timeout: float = 30.0) -> bool:
    """`data`, whole sectors, written at `start` (from the download slot's
    start on: OpenBeken refuses below it), each sector erased first, as its
    POST /api/flash does: unless the device has it there already, read and
    compared first, so a write done again sends nothing it finished; and read
    back after, tried again where it does not read back as sent. Whether it
    was written now. OSError where it would not read back right."""
    if not data or len(data) % 0x1000 or start % 0x1000:
        raise ValueError("a flash write is whole sectors")
    for attempt in range(FLASH_TRIES):
        if read_flash(host, start, len(data), timeout=timeout) == data:
            return attempt > 0
        request = urllib.request.Request(_url(host, f"/api/flash/{start:x}"), data=data, method="POST",
                                         headers={"Content-Type": "application/octet-stream"})
        try:
            # Sent with the web password at once where the read just above was
            # refused for want of it (_open's `refused`): that read is what
            # tells, so it must stay just before - its sectors not sent twice.
            with _open(host, request, timeout, refused=True) as reply:
                reply.read()
        except NO_ANSWER:
            pass   # read back, and tried again
        time.sleep(FLASH_PAUSE * (attempt + 1))
    if read_flash(host, start, len(data), timeout=timeout) == data:
        return True
    raise OSError(f"0x{start:x} did not read back as written")


class OpenBeken(device.Booted):
    """OpenBeken at `host`, as its restart is waited for
    (restart.restart_openbeken), alike with Tasmota's and the helper's: its
    boot is its uptime alone, as /api/info says nothing else of which start
    it is on (uptime_s, the seconds since its scheduler started; no boot
    count nor start time: http_rest_get_info in OpenBeken's
    rest_interface.c). So it has restarted where its uptime has gone back,
    or is shorter than the time since it was asked
    (device.restarted_since): a look missed on the same start is no
    restart. Its uptime alone, compared with the one before, once missed a
    device that had only just restarted - its bootloader refusing an image -
    and had been up for less time than it takes to start and join the Wi-Fi
    again (seen in the emulator); the time since it was asked tells that one
    too, as OpenBeken restarts some seconds after `reboot` answers
    (CMD_Restart's 3 s), so its new uptime is that much shorter. Each look
    raises NeedsPassword where it wants its web password: waiting brings
    none."""

    def __init__(self, host: str, timeout: float = 4.0) -> None:
        self.host = host
        self.timeout = timeout

    def boot(self, timeout: float | None = None) -> device.Boot:
        """No boot, and its uptime (None where it does not say), from one
        /api/info. OSError where OpenBeken does not answer there."""
        found = info(self.host, self.timeout if timeout is None else timeout)
        if found is None:
            raise OSError(f"no OpenBeken answered at {self.host}")
        return None, uptime_in(found)

    def reachable(self, timeout: float = 3.0) -> bool:
        """Whether OpenBeken answered /api/info."""
        return info(self.host, timeout) is not None


def ota_http(host: str, url: str, timeout: float = 15.0) -> str:
    """Have OpenBeken download the rt_ota image at `url` into its OTA slot - the
    stock bootloader's download slot, on the 4 MB-table build - and restart to
    apply it.  The reply comes before the download."""
    return command(host, f"ota_http {urllib.parse.quote(url, safe=':/')}", timeout)
