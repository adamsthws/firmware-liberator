"""What every chip's helper checks share: the helper reached over HTTP, the
checks of its protocol that hold on every chip, whatever its layout, and of
its tries of the home network from its own; and how a check is recorded and
said, and the groups of checks run in an emulator's instance
(tools/espressif/emulator/helper_check.py, tools/beken/emulator/helper_check.py,
tools/espressif/emulator/esp8266/helper_check.py). Each family's own checks -
where its layout lets a write go - stay beside its emulator."""

from __future__ import annotations

import argparse
import hashlib
import math
import re
import socket
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Callable, Protocol

from tools.autoflash import helper_protocol, plans
from tools.repo import access_point, emulator_cap, emulator_stops

# How long a request to the helper may take (Device.ask).
ASK_WITHIN = 60
# What the helper says as it starts, on its serial port, of the network it is
# on: its own raised, with no Wi-Fi details; or the home network joined.
OWN_NETWORK, JOINING = b"AP ready", b"joining the home network"
# The helper's first line as it starts, what started the chip after it
# (app_main on ESP-IDF, setup on LibreTiny): a restart nobody asked for says
# what it was.
STARTED_BY = b"started by "
# The helper's line as details given do not join (helper_core.c's try_given).
NOT_JOINED = b"the Wi-Fi details given did not join"
# What the helper answers POST /restart?again=1 with, the restart a power
# cycle would make (helper_core.c's restart_handler).
AGAIN = b"Restarting, as switching the device off and on would.\n"
# Wi-Fi details no network has (POST /wifi).
NO_SUCH_NETWORK = {"ssid": "autoflash-no-such-network", "password": "a made-up password"}

# How often the helper tries the home network again from its own, while nobody
# is joined to it, in seconds: helper_core.c's HOME_RETRY_EVERY_MS
# (tests/repo/test_helper_checks.py holds it to it).
HOME_RETRY_EVERY = 180.0
# How far from a whole HOME_RETRY_EVERY of the chip's time a try may come:
# its sleeps of half a second and their own time (seen: 539.0 s for three).
TRY_SLACK = 3.0
# What it says as it does: its own raised, a try begun, a try that found the
# home network still gone, one back on it; and each access point of a network
# surveyed before a try, where the platform surveys (the ESP8266's).
RAISED = b"no address on the home network; raising the bridge's own"
RETRYING = b"nobody on the bridge's own network; trying the home network again"
STILL_GONE = b"still no home network; the bridge's own again"
BACK_HOME = b"back on the home network; the bridge's own is down"
SURVEYED = b"an access point of the network asks "
# An ESP-IDF log line's time, the milliseconds since the chip started that the
# helper's own sleeps count (I (66880) autoflash_bridge: ...).
LOG_TIME = re.compile(rb"[IWE] \((\d+)\) autoflash_bridge: ")

# A check's name, whether it passed, and what was said of it (bytes or text).
Check = Callable[[str, bool, "bytes | str"], None]
# A group's checks, as recorded (recorder): name, passed, what was said.
Found = list[tuple[str, bool, str]]


class Clock(Protocol):
    """This computer's time, as the time module gives it: a check's waits,
    and a test's own clock in its place."""

    def time(self) -> float: ...

    def sleep(self, seconds: float) -> None: ...


class Device:
    def __init__(self, host: str) -> None:
        self.base = f"http://{host}"

    def ask(self, path: str, data: bytes | None = None) -> tuple[int, bytes]:
        request = urllib.request.Request(self.base + path, data=data, method="POST" if data is not None else "GET")
        try:
            with urllib.request.urlopen(request, timeout=ASK_WITHIN) as answer:
                return answer.status, answer.read()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read()

    def write(self, at: int, data: bytes, table: str, whole: bool = False, sha: str | None = None):
        sha = sha or hashlib.sha256(data).hexdigest()
        return self.ask(f"/write?at={at:#x}&sha256={sha}&table={table}&whole={int(whole)}", data)

    def erase(self, at: int, length: int, table: str) -> tuple[int, bytes]:
        return self.ask(f"/erase?at={at:#x}&len={length:#x}&table={table}", b"")

    def cut_off_write(self, at: int, data: bytes, table: str) -> tuple[int, bytes]:
        """A write whose body stops half way, this side closing its end: the
        helper's answer, by its status."""
        host, _, port = self.base.removeprefix("http://").partition(":")
        sha = hashlib.sha256(data).hexdigest()
        with socket.create_connection((host, int(port or 80)), timeout=ASK_WITHIN) as sock:
            sock.sendall(f"POST /write?at={at:#x}&sha256={sha}&table={table}&whole=0 HTTP/1.1\r\n"
                         f"Host: {host}\r\nContent-Length: {len(data)}\r\n\r\n".encode() + data[:len(data) // 2])
            sock.shutdown(socket.SHUT_WR)
            answer = b""
            while chunk := sock.recv(4096):
                answer += chunk
        status = answer.split(b" ", 2)[1] if answer.startswith(b"HTTP/") else b"0"
        return int(status), answer.partition(b"\r\n\r\n")[2]

    def info(self) -> dict[str, str]:
        _, info = self.ask("/info")
        return dict(line.split(": ", 1) for line in info.decode().splitlines()[1:] if ": " in line)


def protocol_checks(device: Device, check: Check, *, table_at: int, free_at: int, own_start: int) -> str:
    """The checks every chip's helper passes, whatever its layout: reads, the
    refusals of a write badly formed or planned for another table, its bytes
    checked, written once and read back, erased, and of a restart into what is
    no link of its own; `free_at`, two sectors
    any write may reach, and the table's sector where the layout says.  The
    table's SHA-256, as a write names it."""
    code, page = device.ask("/")
    check("its page says it is UTF-8, as its form sends a Wi-Fi name", code == 200 and b"<meta charset=utf-8>" in page,
          b"")
    lines = device.info()
    table = lines.get("partition table sha256", "")
    check("/info says the flash size", lines.get("flash size") == str(0x400000), lines.get("flash size", "").encode())
    helper = helper_protocol.Helper(device.base.removeprefix("http://"))
    (boot, uptime), (again, later) = helper.boot(), helper.boot()
    check("/info says which start it is, the same at every look, and its uptime, by which its restart is told",
          re.fullmatch(r"[0-9a-f]{16}", boot or "") is not None and again == boot
          and uptime is not None and later is not None and later >= uptime, f"{boot} {uptime}; {again} {later}")
    code, body = device.ask(f"/flash?at={table_at:#x}&len={plans.SECTOR:#x}")
    check("a ranged read", code == 200 and hashlib.sha256(body).hexdigest() == table, b"")
    code, body = device.ask(f"/flash-sha256?at={table_at:#x}&len={plans.SECTOR:#x}")
    check("a ranged hash", body.decode().strip() == table, body)
    check("a read past the flash refused", device.ask("/flash?at=0x3ff000&len=0x2000")[0] == helper_protocol.OUTSIDE,
          b"")
    check("a read beyond the flash refused", device.ask("/flash?at=0x800000&len=0x10")[0] == helper_protocol.OUTSIDE,
          b"")
    check("a range badly formed refused", device.ask("/flash?at=0x1000")[0] == helper_protocol.MALFORMED, b"")
    data = bytes(range(256)) * 16 + b"tail"
    limit = helper_protocol.write_limit(device.info())
    code, said = device.write(own_start + plans.SECTOR, data, table)
    check("a write over its own image refused", code == helper_protocol.UNSAFE, said)
    code, said = device.write(own_start + plans.SECTOR, b"\0" * limit, table)
    check("a refusal before the body is read arrives whole", code == helper_protocol.UNSAFE and said.startswith(b"0x"),
          said)
    code, said = device.write(free_at, data, "0" * 64)
    check("a write for another table refused", code == helper_protocol.UNSAFE, said)
    code, said = device.write(free_at, data, table, sha="1" * 64)
    check("bytes spoilt on the way refused", code == helper_protocol.SPOILT, said)
    code, said = device.cut_off_write(free_at, data, table)
    check("a write cut off part way said so", code == helper_protocol.CUT_OFF, said)
    code, said = device.write(free_at, data, table, sha="x" * 64)
    check("a write badly formed refused", code == helper_protocol.MALFORMED, said)
    code, said = device.write(0x3FF000, data + data, table)
    check("a write past the flash refused", code == helper_protocol.UNSAFE, said)
    code, said = device.write(0x800000, data, table)
    check("a write beyond the flash refused", code == helper_protocol.UNSAFE, said)
    code, said = device.write(free_at + 0x800, data, table)
    check("a write off a sector's start refused", code == helper_protocol.UNSAFE, said)
    code, said = device.write(free_at, b"\0" * (limit + 1), table)
    check("a write over the limit refused", code == helper_protocol.MALFORMED, said)
    code, said = device.write(free_at, data, table)
    check("a write", code == 200 and b"written: 2 of 2" in said, said)
    code, said = device.write(free_at, data, table)
    check("the same write again rewrites nothing", code == 200 and b"written: 0 of 2" in said, said)
    padded = plans.padded(data)
    _, body = device.ask(f"/flash-sha256?at={free_at:#x}&len={len(padded):#x}")
    check("it reads back, its last sector cleared", body.decode().strip() == hashlib.sha256(padded).hexdigest(), body)
    code, said = device.erase(free_at, 0x2000, table)
    check("an erase", code == 200 and b"erased: 2 of 2" in said, said)
    _, body = device.ask(f"/flash-sha256?at={free_at:#x}&len=0x2000")
    check("it is clear", body.decode().strip() == plans.erased_sha256(0x2000), body)
    check("an erase of nothing refused", device.erase(free_at, 0, table)[0] == helper_protocol.UNSAFE, b"")
    check("an erase not whole sectors refused", device.erase(free_at, 0x800, table)[0] == helper_protocol.UNSAFE, b"")
    check("an erase badly formed refused",
          device.ask(f"/erase?at={free_at:#x}&table={table}", b"")[0] == helper_protocol.MALFORMED, b"")
    _, status = device.ask("/status")
    home = helper_protocol.status_line(status.decode("utf-8", "replace"), helper_protocol.HOME)
    check(f"/status says what the network it is on asks, where it can tell ({home[1] if home else 'no line'})",
          home is not None and home[0].startswith("joined "), status)
    code, said = device.ask(f"/restart?into={own_start + plans.SECTOR:#x}", b"")
    check("a restart into what is no link of its own refused", code == helper_protocol.UNSAFE, said)
    code, said = device.ask("/restart?into=ota_0", b"")
    check("a restart into a link badly named refused", code == helper_protocol.MALFORMED, said)
    return table


def status_when(device: Device, *wanted: bytes, within: float) -> bytes:
    """/status once it says each of `wanted` at once, or the last it said
    within `within` s: the helper is away while it tries Wi-Fi details, or on
    its own network, and says what came of details given before it is back on
    the home network (helper_core.c's try_given)."""
    deadline, said = time.time() + within, b""
    while time.time() < deadline:
        try:
            code, said = device.ask("/status")
            if code == 200 and all(each in said for each in wanted):
                return said
        except OSError:
            pass
        time.sleep(3)
    return said


def logged(log: bytes, secret: str) -> bool:
    """Whether `secret` is in `log` as given or as a form sent it (POST
    /wifi's form encoding, or quoted in a URL)."""
    return any(form.encode() in log for form in
               {secret, urllib.parse.quote_plus(secret), urllib.parse.quote(secret)})


def raised_after(log: bytes, said: bytes, line: bytes = OWN_NETWORK) -> bool:
    """Whether `line` is in `log` after the first `said`: the helper's own
    network raised once something happened, not as it first started."""
    at = log.find(said)
    return at >= 0 and line in log[at + len(said):]


def logged_at(log: bytes, line: bytes, start: int = 0) -> tuple[int, float | None]:
    """Where `line` is in `log` from `start` (-1 if not), and the time its log
    line says, in the chip's seconds (LOG_TIME), where it says one."""
    at = log.find(line, start)
    if at < 0:
        return -1, None
    stamp = LOG_TIME.search(log, log.rfind(b"\n", 0, at) + 1, at)
    return at, int(stamp.group(1)) / 1000 if stamp else None


def wait_logged(log: Callable[[], bytes], line: bytes, start: int, within: float,
                clock: Clock = time) -> tuple[int, float | None]:
    """logged_at once `line` is in the log, or (-1, None) after `within` s."""
    deadline = clock.time() + within
    while True:
        found = logged_at(log(), line, start)
        if found[0] >= 0 or clock.time() > deadline:
            return found
        clock.sleep(2)


def own_network_retry_checks(log: Callable[[], bytes], air: access_point.AccessPoint, check: Check, *,
                             joined_for: float = 2.5 * HOME_RETRY_EVERY, clock: Clock = time) -> None:
    """The helper's tries of the home network from its own, the home network's
    router off (helper_core.c's station_watch): none while a station - a
    person's computer, going on through the helper there - is joined to its
    own network, held there until `joined_for` s of this computer's time
    after its own network was seen raised - half way between two tries, so
    one made as it leaves is told from one made on time; once it has left,
    the next try, on a whole HOME_RETRY_EVERY from its own network raised,
    finding the home network still gone and raising its own again;
    and with the router back, the try after joining it, surveying the
    network `air.surveys` times first, where the platform surveys. `log()`:
    the device's serial output so far; `air`, the engine's access points.

    The tries are judged by the chip's own time, its log's stamps, as its
    sleeps count it: an emulator may run its chip slower than this
    computer's clock. Where the station left is put on the chip's clock by
    the rate it ran at from its own network raised to the try. The station
    joins again, and the router comes back, at the end, as they began."""
    start = len(log())
    air.station_join()
    air.router(False)
    try:
        raised, raised_at = wait_logged(log, RAISED, start, within=2 * HOME_RETRY_EVERY, clock=clock)
        raised_seen = clock.time()
        check("the home network gone, its own raised, saying when", raised >= 0 and raised_at is not None,
              log()[start:][-300:])
        if raised < 0 or raised_at is None:
            return
        deadline = clock.time() + 60
        while not air.station_heard() and clock.time() < deadline:
            clock.sleep(2)
        check("the station hears its own network", bool(air.station_heard()), b"")
        clock.sleep(max(0.0, raised_seen + joined_for - clock.time()))
        check("no try of the home network while the station is joined", RETRYING not in log()[raised:],
              log()[raised:][-300:])
        left_seen = clock.time()
        air.station_leave()
        tried, tried_at = wait_logged(log, RETRYING, raised, within=3 * HOME_RETRY_EVERY, clock=clock)
        check("the station gone, the home network tried", tried >= 0 and tried_at is not None,
              log()[raised:][-300:])
        if tried < 0 or tried_at is None:
            return
        tried_seen = clock.time()
        rate = min(1.0, (tried_at - raised_at) / max(tried_seen - raised_seen, 1.0))
        left_at = raised_at + (left_seen - raised_seen) * rate
        check("the station joined over a whole retry period of the chip's time",
              left_at - raised_at >= HOME_RETRY_EVERY + TRY_SLACK,
              f"own raised at {raised_at} s, left at about {left_at:.1f} s, the chip at {rate:.2f} of this "
              "computer's speed".encode())
        # The first retry once it had left, or the one after where it left as
        # that one came: on a whole HOME_RETRY_EVERY, never before it left.
        periods = (tried_at - raised_at) / HOME_RETRY_EVERY
        first = math.ceil((left_at - raised_at - TRY_SLACK) / HOME_RETRY_EVERY)
        check("the try at the first retry once the station left, none before",
              abs(periods - round(periods)) * HOME_RETRY_EVERY <= TRY_SLACK and first <= round(periods) <= first + 1,
              f"own raised at {raised_at} s, the station left at about {left_at:.1f} s, tried at {tried_at} s".encode())
        still, _ = wait_logged(log, STILL_GONE, tried, within=HOME_RETRY_EVERY, clock=clock)
        check("the home network still gone, said so", still >= 0, log()[tried:][-300:])
        if still < 0:
            return
        check("its own raised again", wait_logged(log, OWN_NETWORK, still, within=60, clock=clock)[0] >= 0,
              log()[still:][-300:])
        air.router(True)
        back, _ = wait_logged(log, BACK_HOME, still, within=2 * HOME_RETRY_EVERY, clock=clock)
        check("the router back, the next try joins it", back >= 0, log()[still:][-300:])
        if back >= 0 and air.surveys is not None:
            final = log()[log().rfind(RETRYING, 0, back):back]
            check(f"the try that joined surveyed the network {air.surveys} time(s)",
                  final.count(SURVEYED) == air.surveys, final[-300:])
    finally:
        air.router(True)
        air.station_join()


def said_text(said: bytes | str) -> str:
    """What a check said, as recorded and shown: text, at most 300 characters."""
    return (said.decode("utf-8", "replace") if isinstance(said, bytes) else str(said)).strip()[:300]


def recorder(found: Found) -> Check:
    """A Check that records each check in `found`."""
    def check(name: str, passed: bool, said: bytes | str = b"") -> None:
        found.append((name, passed, said_text(said)))
    return check


def report(label: str, found: list[tuple[str, bool, bytes | str]]) -> bool:
    """Each check of `found` said, under `label`: PASS, or FAIL and what was
    said of it. Whether every one passed."""
    for name, passed, said in found:
        print(f"{label}: {'PASS' if passed else 'FAIL'}  {name}"
              + ("" if passed or not said_text(said) else f": {said_text(said)}"), flush=True)
    return all(passed for _, passed, _ in found)


def stop_container(name: str, grace: int = 10) -> None:
    """`docker stop` of the container `name`, given `grace` seconds to stop and
    as many again before it is given up on, saying so (its slot against the
    emulator limit is let go with it, so it must be stopped by hand then)."""
    try:
        subprocess.run(["docker", "stop", "-t", str(grace), name], capture_output=True, timeout=2 * grace + 30)
    except subprocess.TimeoutExpired:
        print(f"docker stop {name} did not finish: stop it by hand, as it uses the CPU still", flush=True)


class Emulated:
    """Instance `n` of an emulator, driven through its script (SCRIPT
    --instance N ...), stopped between groups (stop)."""

    SCRIPT: Path
    state: Path   # its state folder, set by the family's

    def __init__(self, n: int) -> None:
        self.n = n
        # Whether it stopped by itself, a device made anew within a group or not.
        self.stops = emulator_stops.Stops(lambda: self.state / "serial.log")

    def run(self, *args: str, timeout: float = 120) -> subprocess.CompletedProcess:
        return subprocess.run([str(self.SCRIPT), "--instance", str(self.n), *args], capture_output=True, text=True,
                              timeout=timeout)

    def stop(self) -> None:
        raise NotImplementedError


def run_groups(label: str, groups: dict[str, Callable[[Emulated], Found]], chosen: list[str], emulated: Emulated,
               errors: tuple[type[BaseException], ...], admission: Callable[[], AbstractContextManager]) -> bool:
    """Each chosen group of checks on `emulated`, stopped after each: one that
    raises one of `errors` is a failed check saying so. Each group runs inside
    `admission()`, the slot its emulator takes against the host's cap while it
    runs. An emulator that stopped by itself in a group (emulator_stops) is a
    failed check too. Every check said, and how long each group took. Whether every one
    passed."""
    passed = True
    for group in chosen:
        started = time.time()
        with admission():
            emulated.stops.begin()
            try:
                found = groups[group](emulated)
            except errors as exc:
                found = [(f"{group}: {exc}", False, "")]
            finally:
                emulated.stop()
        found += [(f"the emulator stopped by itself: {why}", False, "") for why in emulated.stops.look()]
        passed &= report(f"{label} {group}", found)
        print(f"{label} {group}: {time.time() - started:.0f} s", flush=True)
    return passed


def group_main(argv: list[str] | None, *, doc: str, family: str, chip: str, label: str,
               groups: dict[str, Callable[[Emulated], Found]], emulated: Callable[[int], Emulated],
               errors: tuple[type[BaseException], ...], prepare: Callable[[], None] | None = None) -> int:
    """A helper check's command line: --instance N (81 unless given), claimed
    for this process (emulator_cap.take) and refused where another runs
    it, and --only GROUP...; each group takes a slot for `chip`'s emulator
    against the host's cap while it runs (emulator_cap.admitted); `prepare` done first. 0 only if every check
    passed."""
    parser = argparse.ArgumentParser(description=doc.splitlines()[0])
    parser.add_argument("--instance", type=int, default=81, help="the emulator instance (default 81)")
    parser.add_argument("--only", nargs="+", choices=list(groups), help="these groups alone")
    args = parser.parse_args(argv)
    emulator_cap.take(family, args.instance, option="--instance")
    if prepare is not None:
        prepare()
    return 0 if run_groups(label, groups, args.only or list(groups), emulated(args.instance), errors,
                           lambda: emulator_cap.admitted(family, args.instance, chip)) else 1
