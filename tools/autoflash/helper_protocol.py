"""The helper's HTTP protocol, this computer's side: what the installer (the
bridge, from 5.0.0 the helper: firmware/helper, its core the same C for every
chip) does once it runs on a device.

The protocol knows addresses, lengths and SHA-256 hashes, nothing of any chip
or firmware, so a helper for any chip serves it, and every family's routes
use this one module. This computer plans every byte (tools/autoflash/plans.py);
the helper writes it, reads it back and refuses what is unsafe:

- GET /flash?at=&len= and /flash-sha256?at=&len=: a range read, or hashed on
  the device; without a range, the whole chip, as before 5.0.0.
- POST /write?at=&sha256=&table=[&whole=1]: up to the helper's write limit
  (/info's "write limit", at most plans.WHOLE_LIMIT), checked against
  `sha256` as they arrive. Sectors already right are left alone, so a write
  done again rewrites nothing it finished. `whole` keeps the old bytes and
  puts them back if the new ones do not read back right.
- POST /erase?at=&len=&table=: a range cleared and checked clear.
- POST /wifi: Wi-Fi details (ssid=, password=, form-encoded, as the helper's
  own page sends them), tried at once on the radio its own network is on, and
  kept in memory only if they join; /status then says what came of them
  (GIVEN).
- GET /info, /efuse, /status and POST /restart, as before, with
  /restart?again=1 a restart as a power cycle would make, whatever starts
  next, and /restart?into= one into a link of the helper's own, which it
  checks it starts; and POST /update, a
  whole app image into the other slot, as the bridge always took. /info also
  says, on every chip, the most a write may hold ("write limit", which the
  chip's memory sets), where the run's record goes ("run record"), and
  which start the helper is on ("boot id") and how long it has been up
  ("uptime"), by which its restart is told (Helper.boot).
- POST /layout?map=, on an ESP8266 alone: which size map its flash is laid out
  by, which only this computer can say once Sonoff's boot loader is gone;
  until then /info says it is "not told", and every write is refused.

Every write names the partition table it was planned for (`table`, the
SHA-256 of the table's sector), and the helper refuses it where the device
has another, where it would reach the helper's own image or past the flash,
and below the partition table's end unless it is the bootloader or the
table, whole. What each answer means is its status alone (below).
"""

from __future__ import annotations

import hashlib
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Callable

from tools.autoflash import plans
from tools.autoflash.device import Boot, Booted, DeviceError
from tools.autoflash.errors import NETWORK_ERRORS

# The first helper with the writes, by the version /status and /info begin with.
FIRST_VERSION = (5, 0, 0)
# Tries at a request: each is safe to send again, a write rewriting only the
# sectors not right yet, and asked first whether they are right already.
TRIES = 3
TRY_AGAIN_AFTER = 5.0
# A block spoilt on the way is sent again sooner: the network answered.
SPOILT_AGAIN_AFTER = 1.0

# The helper's answers, one meaning each (STATUS_* in firmware/helper/core/helper_core.h;
# a test keeps both alike): refused, and the same again would be too - a
# request badly formed, one unsafe, a range outside the flash; the body cut
# off or spoilt on the way, nothing written; the device's own failure (the
# flash, a read-back, a restart not begun), worth another go.
MALFORMED, UNSAFE, OUTSIDE = 400, 409, 416
CUT_OFF, SPOILT = 408, 422
FAILED, UNAVAILABLE = 500, 503
# Wi-Fi details taken (POST /wifi), tried once the answer has gone.
TRYING = 202
REFUSALS = (MALFORMED, UNSAFE, OUTSIDE)
# What /status says the last Wi-Fi details given (POST /wifi) came to, after
# GIVEN: being tried, joined, or not joined and why (given_text in helper_core.c; a
# test keeps both alike).
GIVEN = "wifi given: "
GIVEN_TRYING, GIVEN_JOINED, GIVEN_NOT_JOINED = "trying", "joined", "not joined"
# Not joined as the network offers WPA3 alone, which the helper's own Wi-Fi
# does not join: said only by a helper built so (HELPER_JOINS_WPA3 0).
GIVEN_WPA3_ONLY = "not joined: it offers WPA3 alone, which this helper cannot join"
# Not joined as the network requires protected management frames, which the
# helper's own Wi-Fi does not join: said only by a helper built so
# (HELPER_JOINS_PMF 0).
GIVEN_PMF_REQUIRED = "not joined: it requires protected management frames, which this helper cannot join"
# What a network asks to join, as the helper's scan found it
# (core_security_text in helper_core.c; a test keeps both alike), least first
# (its security_rank): after the home network's address, and after what
# details given came to, in brackets; nothing where the helper cannot tell.
# WPA2_PMF and WPA3_ONLY are those some firmware cannot join
# (tools/autoflash/wifi_security.py).
SECURITIES = ("open", "wep", "wpa", "wpa2", "wpa2/wpa3", "wpa2-pmf", "wpa3-only")
WPA2_PMF, WPA3_ONLY = "wpa2-pmf", "wpa3-only"
HOME = "home network: "
# The helper is on the device's network, not the internet: no proxy set on
# this computer may take its requests (as setup_network's).
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class HelperError(OSError):
    """The helper did not do what it was asked, nothing refused: the device's
    own failure, or a write that did not read back right. Worth another go."""


class NoAnswer(HelperError):
    """A request, or its answer, lost on the way: the network, a power cut, or
    the helper saying the body stopped coming (CUT_OFF)."""


class Spoilt(HelperError):
    """The bytes of a write arrived other than they were sent (SPOILT):
    nothing written, and sent again."""


class NotHelper(DeviceError):
    """What answers at the helper's address answers /info as no helper does:
    refusing it (any 4xx), or with lines naming no version. Which firmware it
    is, if any, is not said: restart.Installer asks."""


class Refused(ValueError):
    """The helper refused a request (REFUSALS, or any other 4xx, as an
    endpoint an earlier bridge does not have): not worth another go as it is.
    `written`, from Helper.run: the plan's blocks written before it."""
    written = 0


def classified(code: int, said: str) -> Exception:
    """The error an answer's status is (the table above)."""
    if code == SPOILT:
        return Spoilt(said)
    if code == CUT_OFF:
        return NoAnswer(said)
    if 400 <= code < 500:
        return Refused(said)
    return HelperError(said)


def with_security(said: str) -> tuple[str, str | None]:
    """A /status line's words after its name, and the security in brackets
    after them (SECURITIES), None where it says none."""
    words, bracket, rest = said.rpartition(" (")
    if bracket and rest.endswith(")") and rest[:-1] in SECURITIES:
        return words, rest[:-1]
    return said, None


def status_line(status: str, name: str) -> tuple[str, str | None] | None:
    """The line of /status beginning `name` (HOME, GIVEN): its words and its
    security (with_security); None where there is none."""
    for line in status.splitlines():
        if line.startswith(name):
            return with_security(line[len(name):].strip())
    return None


def version_of(first_line: str) -> tuple[int, ...] | None:
    """The version a bridge's or helper's first line names ("bridge 5.0.0")."""
    word = first_line.strip().split(" ")[-1]
    try:
        return tuple(int(part) for part in word.split("."))
    except ValueError:
        return None


def parse_info(body: str) -> dict[str, str]:
    """/info's `name: value` lines, the first (the helper's name) as "name"."""
    lines = body.splitlines()
    found = {"name": lines[0].strip()} if lines else {}
    for line in lines[1:]:
        name, _, value = line.partition(": ")
        if value:
            found[name.strip()] = value.strip()
    return found


def slot_address(info: dict[str, str]) -> int | None:
    """Where the slot the helper runs from begins, from /info's "running slot"
    ("ota_1 at 0x210000, 0x1f0000 bytes")."""
    return _slot(info)[0]


def slot_name(info: dict[str, str], line: str = "running slot") -> str | None:
    """The name of the slot the helper runs from, from /info's "running slot"
    ("ota_1" or an ESP8266's "user2"), or with `line` "fallback slot", the
    one it would restart into; None where it does not say."""
    return info.get(line, "").partition(" at ")[0] or None


def fallback_address(info: dict[str, str]) -> int | None:
    """Where the slot the helper would restart into begins, from /info's
    "fallback slot" ("ota_0 at 0x20000, 0x1f0000 bytes"); None for "none"."""
    return _slot(info, "fallback slot")[0]


def own_image(info: dict[str, str]) -> tuple[int | None, int | None]:
    """Where the helper's own image begins and ends, from /info's "own image"
    ("0x210000 to 0x2b8000")."""
    words = info.get("own image", "").split()
    try:
        return int(words[0], 16), int(words[2], 16)
    except (ValueError, IndexError):
        return None, None


# /info's lines every helper gives, whatever its chip (info_handler in
# firmware/helper/core/helper_core.c; a test keeps them alike): the most one
# write holds, in bytes, and where the run's record goes ("0x2b2000", or
# "none" where the helper has no room for one).
WRITE_LIMIT_LINE, RECORD_LINE = "write limit", "run record"


# /info's lines on which start the helper is on (boot_id in helper_core.c; a
# test keeps them alike): another id at each start, and its uptime in whole
# seconds. A helper built before says neither.
BOOT_LINE, UPTIME_LINE = "boot id", "uptime"


def boot_of(info: dict[str, str]) -> Boot:
    """Which start the helper is on and its uptime, from its /info lines,
    each None where it does not say."""
    uptime = info.get(UPTIME_LINE, "")
    return info.get(BOOT_LINE) or None, int(uptime) if uptime.isdigit() else None


# /info's lines on an ESP8266's flash (layout_info in
# firmware/helper/esp8266/main/layout_esp8266.c, whose C tests hold its words):
# the size map it is laid out by, or that it is not told yet, or "N, not
# served"; where the SDK's parameters begin; and the helper's own links.
SIZE_MAP_LINE, PARAMETERS_LINE, LINKS_LINE = "size map", "parameters", "links"
NOT_TOLD = "not told"


def layout_not_told(info: dict[str, str]) -> bool:
    """Whether an ESP8266's helper says it is not told how its flash is laid
    out (Helper.tell_layout): not yet, or it has restarted since. It then
    refuses every write. False on every other chip, which says nothing of it."""
    return info.get(SIZE_MAP_LINE) == NOT_TOLD


def write_limit(info: dict[str, str]) -> int:
    """The most one write to the helper may hold: /info's "write limit", never
    more than plans.WHOLE_LIMIT; plans.WHOLE_LIMIT where it says none."""
    said = info.get(WRITE_LIMIT_LINE, "")
    return min(int(said), plans.WHOLE_LIMIT) if said.isdigit() and int(said) > 0 else plans.WHOLE_LIMIT


def record_place(info: dict[str, str]) -> int | None:
    """Where the helper says the run's record goes (run_record.SIZE bytes),
    from /info's "run record"; None where it has no room for one, or says
    nothing."""
    try:
        return int(info.get(RECORD_LINE, ""), 16)
    except ValueError:
        return None

# The Wi-Fi sector (WIFI_* and read_wifi_sector in helper_core.c; a test keeps both
# alike): WIFI_MAGIC, the name's and the password's lengths, each NUL-padded
# to its field, then the SHA-256 of all before it; 0xff to the sector's end.
WIFI_MAGIC = b"AFWIFIDT"
WIFI_SSID_AT, WIFI_PASSWORD_AT, WIFI_DIGEST_AT = 10, 42, 106
WIFI_SSID_MOST, WIFI_PASSWORD_MOST = WIFI_PASSWORD_AT - WIFI_SSID_AT, WIFI_DIGEST_AT - WIFI_PASSWORD_AT


def wifi_sector(ssid: str, password: str) -> bytes:
    """The helper's Wi-Fi sector holding these details. Never written to disk:
    it holds the password."""
    name, secret = ssid.encode("utf-8"), password.encode("utf-8")
    if not 1 <= len(name) <= WIFI_SSID_MOST:
        raise ValueError(f"a Wi-Fi name is 1 to {WIFI_SSID_MOST} bytes")
    if len(secret) > WIFI_PASSWORD_MOST:
        raise ValueError(f"a Wi-Fi password is at most {WIFI_PASSWORD_MOST} bytes")
    body = (WIFI_MAGIC + bytes([len(name), len(secret)]) + name.ljust(WIFI_SSID_MOST, b"\0")
            + secret.ljust(WIFI_PASSWORD_MOST, b"\0"))
    return plans.padded(body + hashlib.sha256(body).digest())


def with_wifi(image: bytes, ssid: str, password: str) -> bytes:
    """The helper's `image` as a move sends it, its Wi-Fi sector trailing it
    in the same upload: the image padded to a whole sector, so the sector
    lands where the helper reads it, the first past its image."""
    return plans.padded(image) + wifi_sector(ssid, password)


def _slot(info: dict[str, str], line: str = "running slot") -> tuple[int | None, int | None]:
    words = info.get(line, "").replace(",", "").split()
    try:
        at = int(words[words.index("at") + 1], 16)
    except (ValueError, IndexError):
        return None, None
    try:
        return at, int(words[words.index("bytes") - 1], 16)
    except (ValueError, IndexError):
        return at, None


# The most read from the helper at once, where a range is checked against the
# helper's own hash of it: one that fails is read again, costing no more than
# this. Reads of 0x40000 come whole in the emulator, on an ESP8266 too.
READ_RANGE = 0x8000


def read_span(helper: Helper, at: int, length: int, progress: Callable[[int, int], None] | None = None) -> bytes:
    """`length` bytes from `at` through the installer, READ_RANGE at a time,
    each as the device's own hash of it says (Helper.read_checked):
    `progress(done, of)` as each is there. HelperError, saying where, for one
    that never is."""
    found = b""
    for part in range(at, at + length, READ_RANGE):
        try:
            found += helper.read_checked(part, min(READ_RANGE, at + length - part))
        except HelperError as exc:
            raise HelperError(f"the read stopped at 0x{part:x}: {exc}") from exc
        if progress:
            progress(len(found), length)
    return found


class Helper(Booted):
    """The helper at `host`. `as_sent`, for --simulate-bad-image
    (images.as_sent): each write's bytes as they go, its hash still that of
    the bytes meant. A restart of it is told by its boot, as Tasmota's
    (Booted)."""

    # Its uptime went on across a restart in the ESP32-C3 emulator and
    # started again from 0 in the classic ESP32's (firmware/helper/README.md),
    # so only its boot id tells one, on every chip alike.
    uptime_starts_again = False

    def __init__(self, host: str, timeout: float = 60.0,
                 as_sent: Callable[[bytes], bytes] | None = None) -> None:
        self.host = host
        self.timeout = timeout
        self.as_sent = as_sent
        self._limit: int | None = None

    # ------------------------------------------------------------- requests
    def _request(self, path: str, data: bytes | None = None, tries: int = TRIES,
                 timeout: float | None = None) -> bytes:
        request = urllib.request.Request(f"http://{self.host}{path}", data=data)   # POST with data
        for attempt in range(1, tries + 1):
            try:
                with _OPENER.open(request, timeout=self.timeout if timeout is None else timeout) as response:
                    return response.read()
            except urllib.error.HTTPError as exc:
                try:
                    said = exc.read().decode("utf-8", "replace").strip()
                except NETWORK_ERRORS:
                    said = ""
                error = classified(exc.code, said or f"HTTP {exc.code}")
                if isinstance(error, (Refused, Spoilt)):
                    raise error from None   # a spoilt write is sent again afresh, by write()
            except NETWORK_ERRORS as exc:
                error = NoAnswer(f"the helper at {self.host} did not answer: {type(exc).__name__}: {exc}")
            if attempt == tries:
                raise error
            time.sleep(TRY_AGAIN_AFTER)
        raise AssertionError("unreachable")

    def _text(self, path: str, data: bytes | None = None, tries: int = TRIES) -> str:
        return self._request(path, data, tries).decode("utf-8", "replace")

    def info(self) -> dict[str, str]:
        return parse_info(self._text("/info"))

    def boot(self, timeout: float | None = None) -> Boot:
        """Which start the helper is on and its uptime (boot_of), from one
        /info, never sent again. Raises NoAnswer where nothing answers,
        NotHelper where what answers is no helper, and DeviceError where the
        helper answers with a failure of its own.

        A 4xx is no helper's: the helper answers /info whatever its state.
        But it says only that something else answers there - another
        firmware started, or as well another device given the address while
        the helper's Wi-Fi is down - so it is not taken for the restart
        here: restart.Installer asks what answers."""
        try:
            said = self._request("/info", tries=1, timeout=timeout).decode("utf-8", "replace")
        except Refused as exc:
            raise NotHelper(f"{self.host} refused /info, as no helper does: {exc}") from None
        except NoAnswer:
            raise
        except HelperError as exc:
            raise DeviceError(f"the helper at {self.host} did not answer with its boot: {exc}") from None
        info = parse_info(said)
        if version_of(info.get("name", "")) is None:
            raise NotHelper(f"{self.host} answered /info as no helper does")
        return boot_of(info)

    def reachable(self, timeout: float = 3.0) -> bool:
        """Whether the helper answered at its address, failing or not: not
        where what answers is no helper (NotHelper), as another device given
        the address may answer so."""
        try:
            self.boot(timeout)
        except NotHelper:
            return False
        except DeviceError:
            return True
        except OSError:
            return False
        return True

    def efuse(self) -> bytes:
        """The chip's eFuses, as the backup keeps them: its MAC among them."""
        return self._request("/efuse")

    def version(self) -> tuple[int, ...] | None:
        lines = self._text("/status").splitlines()
        return version_of(lines[0]) if lines else None

    def given(self, tries: int = TRIES) -> str | None:
        """What the last Wi-Fi details given came to (GIVEN_*, a reason after
        GIVEN_NOT_JOINED), from /status, without the network's security;
        None where none were given."""
        found = status_line(self._text("/status", tries=tries), GIVEN)
        return found[0] if found else None

    def securities(self, tries: int = TRIES) -> tuple[str | None, str | None]:
        """What the network the helper is joined to asks, and - where it is
        joined to none - what the last network given asked, joined or not,
        from /status (SECURITIES); None for each it cannot tell. Joined, the
        network it is on is the one the firmware to come is given, whatever
        an earlier try of other details found."""
        status = self._text("/status", tries=tries)
        home, given = status_line(status, HOME), status_line(status, GIVEN)
        joined = bool(home and home[0].startswith("joined"))
        return (home[1] if joined else None,
                given[1] if given and given[0] != GIVEN_TRYING and not joined else None)

    def give_wifi(self, ssid: str, password: str) -> str:
        """Wi-Fi details for the helper to join, sent once: it answers before it
        tries them, its own network going meanwhile, and only given() says
        what came of them. Refused for details no network can have."""
        body = urllib.parse.urlencode({"ssid": ssid, "password": password}).encode("ascii")
        return self._text("/wifi", body, tries=1)

    def limit(self) -> int:
        """The most one write may hold on this helper (write_limit), asked once."""
        if self._limit is None:
            self._limit = write_limit(self.info())
        return self._limit

    def writes(self) -> bool:
        """Whether this is a helper that takes writes (FIRST_VERSION on), not an
        earlier bridge."""
        version = self.version()
        return version is not None and version >= FIRST_VERSION

    def read(self, at: int, length: int) -> bytes:
        data = self._request(f"/flash?at={at:#x}&len={length:#x}")
        if len(data) != length:
            raise NoAnswer(f"0x{at:x}: {len(data)} bytes came of {length}")
        return data

    def sha256(self, at: int, length: int) -> str:
        return self._text(f"/flash-sha256?at={at:#x}&len={length:#x}").strip()

    def read_checked(self, at: int, length: int, tries: int = 2) -> bytes:
        """`length` bytes from `at`, as the device's own hash of them says
        they are: read again where they arrived otherwise, `tries` times in
        all (each request tried TRIES times as it is), then HelperError,
        saying why."""
        problem = ""
        for _ in range(tries):
            try:
                data = self.read(at, length)
                if plans.sha256(data) == self.sha256(at, length):
                    return data
                problem = "it arrived other than the device has it"
            except (HelperError, Refused) as exc:
                problem = str(exc)
        raise HelperError(problem)

    def write(self, at: int, data: bytes, table: str, whole: bool = False) -> str:
        """`data` written at `at`, unless the device has it there already: asked
        before each send, so a write carried on, or sent again, sends only what
        is not there yet. Sent again, as each try is safe, where its bytes were
        spoilt on the way, its answer lost or the device failed to write it."""
        if not data or len(data) > self.limit():
            raise ValueError(f"a write is 1 to {self.limit()} bytes")
        digest, there = plans.sha256(data), plans.padded(data)
        path = f"/write?at={at:#x}&sha256={digest}&table={table}&whole={int(whole)}"
        for attempt in range(1, TRIES + 1):
            if self.sha256(at, len(there)) == plans.sha256(there):
                return "already there\n"
            try:
                return self._text(path, self.as_sent(data) if self.as_sent else data, tries=1)
            except HelperError as exc:
                if attempt == TRIES:
                    raise
                time.sleep(SPOILT_AGAIN_AFTER if isinstance(exc, Spoilt) else TRY_AGAIN_AFTER)
        raise AssertionError("unreachable")

    def erase(self, at: int, length: int, table: str) -> str:
        """`length` bytes from `at` cleared, unless they are clear already:
        asked first, as a write is, so a plan carried on after its last
        steps - a new table among them, which the helper would refuse an
        erase planned for the old one by - sends nothing it finished."""
        if self.sha256(at, length) == plans.erased_sha256(length):
            return "already clear\n"
        return self._text(f"/erase?at={at:#x}&len={length:#x}&table={table}", b"")

    def tell_layout(self, size_map: int) -> str:
        """An ESP8266's helper told the size map its flash is laid out by
        (POST /layout), which it keeps in memory alone: a restart forgets it.
        Refused for one it does not serve on its flash chip, another than its
        boot loader's header names, or another than it has written by."""
        return self._text(f"/layout?map={size_map}", b"")

    def restart(self) -> str:
        """Sent once: an answer lost may be the helper restarting already
        (NoAnswer), which only what starts next can tell."""
        return self._text("/restart", b"", tries=1)

    def restart_again(self) -> str:
        """A restart as switching the device off and on would make, whatever
        starts next: never the helper leaving for what the run wrote, so the
        caller writes nothing of the run's record. Its Wi-Fi sector is kept
        where the helper starts next, as a power cut keeps it, and cleared
        first only where another link or firmware starts next or the
        partition table is not the one it started on (`away` in
        helper_core.c) - on an ESP8266 before the helper has written
        anything, as Sonoff's firmware starts next. Sent once, as
        restart()."""
        return self._text("/restart?again=1", b"", tries=1)

    def restart_into_link(self, at: int) -> str:
        """A restart into the helper's own link that begins at `at`, which it
        refuses where that is not what would start: its Wi-Fi sector kept, as
        the restart is not away from it, so the caller writes nothing of the
        run's record. Sent once, as restart()."""
        return self._text(f"/restart?into={at:#x}", b"", tries=1)

    # ----------------------------------------------------------------- plans
    def run(self, plan: plans.Plan, *, progress: Callable[[int, int], None] | None = None,
            before: Callable[[object], None] | None = None) -> dict[str, object]:
        """Carry out `plan`, step by step: each write in blocks of at most the
        helper's write limit (limit; a whole one in one), each step's region
        then hashed on the device and compared with the plan's.
        `progress(done, of)` counts sectors written; `before(step)` is called
        as each step begins. A refusal part way says how many were written
        before it (Refused.written); a plan with a whole write larger than the
        helper takes is refused before anything is written. The restart is
        left to the caller.

        The write that makes the device start what the plan wrote, written
        last (plan.commits_at: on Espressif the partition table), is written
        only once every step before it still reads back as planned, all of
        them hashed again: a step checked earlier may have been written over
        since (seen in the emulator: a boot selection written over Safeboot's
        bytes, before the helper wrote none where nothing else would start)."""
        table = plan.table_sha256
        done, total = 0, plan.blocks()
        checked: list[tuple[int, int, str]] = []
        limit = self.limit()
        for step in plan.steps:
            if isinstance(step, plans.Write) and step.whole and plan.span(step)[1] > limit:
                raise Refused(f"{plan.name}: 0x{step.address:x} is written whole, and is more than the "
                              f"{limit} bytes the helper writes at once")
        try:
            for step in plan.steps:
                if before:
                    before(step)
                if isinstance(step, plans.Write) and step.address == plan.commits_at:
                    for at, length, expected in checked:
                        found = self.sha256(at, length)
                        if found != expected:
                            raise HelperError(f"{plan.name}: 0x{at:x}+0x{length:x} no longer reads back as "
                                              f"planned, so 0x{plan.commits_at:x} is not written")
                if isinstance(step, plans.Write):
                    start, length = plan.span(step)
                    data = plans.padded(plan.blobs[step.blob][start:start + length])
                    # A whole write is one block: held to the limit above.
                    for offset in range(0, len(data), limit):
                        block = data[offset:offset + limit]
                        self.write(step.address + offset, block, table, step.whole)
                        done += len(block) // plans.SECTOR
                        if progress:
                            progress(done, total)
                    expected = plans.sha256(data)
                    if step.address == plan.new_table_at:
                        table = plans.sha256(data[:plans.SECTOR])
                else:
                    self.erase(step.address, step.length, table)
                    data, expected = b"", plans.erased_sha256(step.length)
                length = len(data) or step.length
                found = self.sha256(step.address, length)
                if found != expected:
                    raise HelperError(f"{plan.name}: 0x{step.address:x}+0x{length:x} reads back as {found}, "
                                      f"not {expected}")
                # An app's first sector, cleared first and written last
                # (plans.app_steps): what the clearing checked is written over.
                checked = [entry for entry in checked
                           if entry[0] + entry[1] <= step.address or step.address + length <= entry[0]]
                checked.append((step.address, length, expected))
        except Refused as exc:
            exc.written = done
            raise
        return {"plan": plan.name, "steps": len(plan.steps), "sectors": total}
