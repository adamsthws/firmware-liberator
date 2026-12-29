#!/usr/bin/env python3
"""Where a fault lands: a point in a run, found by what the run and the device
say as they go, never by the time since a step began - so a slower or busier
computer, or a faster emulator, moves nothing (docs/testing.md, "Where a fault
lands"). Both fault suites bring every fault on a point.

A point is a list of marks, each looked for after the one before it:

    {"event": NAME, FIELD: VALUE, ...}  one of the run's events (output.EVENTS)
                                        with those fields
    {"moved": PERCENT}                  a "moved" event (output.MovedShare) at
                                        PERCENT or more: that share of a
                                        transfer gone ("what": WHAT, of that
                                        transfer only)
    {"said": REGEX}                     the run's log: a release that writes no
                                        events, or words no event marks
    {"serial": REGEX}                   the device's serial output
    {"serial_moved": REGEX, "percent": N}
                                        a serial line whose two groups are done
                                        and total, at N% or more
    {"any": [MARK, ...]}                whichever of these comes first

An event mark, or a moved one, with "after": EPOCH matches only an event told
later than that (moving_again).

and `unless`, marks that, seen before the point is reached, mean it never
came where it was looked for (the step ended first): the fault is then
not brought at all, and the scenario says what it waited for (NOT-REACHED),
as a finding of its own.

A point is followed in the suite (Watch), or - where the moment is too short
for the suite to act on in time, a power cut inside a write of a few
milliseconds, or a cut armed at a flash write that follows its mark at once -
inside the emulator, this file run there by its own Python
(`python3 -I - SPEC < fault_points.py`), which acts at the point itself before
saying where it found it, and when what it did took hold (in_emulator, ACTIONS).
So does the first moment of every fault that can be brought from there
(FIRST_MOMENT).
It uses Python's standard library only, for that.
"""

from __future__ import annotations

import glob
import json
import os
import re
import signal
import socket
import subprocess
import sys
import time

# How often a watch looks: once the suite has a point, how long until it acts.
POLL = 0.02
# How often a watch looks for a new run's files (a run filed under its device
# once it knows it), which costs more than reading what they added.
RESCAN = 1.0
# The emulator's power, as its `device off` switches it (container/bin/device):
# switched here at once, not through a command that takes a moment to start.
POWER_DIR = "/run/autoflash-emu"


def run_files(captures: str, name: str) -> list[str]:
    """Every run's `name` file (run.log, events.jsonl) under an emulated
    computer's captures/: devices/, or plugs/ before 3.0.0."""
    return sorted(glob.glob(os.path.join(captures, "*", "*", "runs", "*", name)))


class Stream:
    """What a set of files has added since the watch began: text, or (events)
    JSON lines, each kept once even where a run is filed again elsewhere.
    Text is read as `encoding`: the device's serial output as Latin-1, one
    character a byte, so a place in it is the place in its file (Watch's
    serial_offset), whatever bytes that are not UTF-8 it holds."""

    def __init__(self, paths, events: bool = False, since: float = 0.0, start: dict | None = None,
                 source=None, encoding: str = "utf-8"):
        self.paths = paths            # a callable listing the files
        self.source = source          # or one giving the events themselves, as they grow
        self.events = events
        self.encoding = encoding
        self.since = since
        self.offsets = dict(start or {})
        self.seen: set[str] = set()
        self.items: list = []         # events, or one string of text
        self.text = ""
        self.scanned = 0.0
        self.known: list[str] = []

    def size(self) -> int:
        return len(self.items) if self.events else len(self.text)

    def read(self) -> None:
        if self.source is not None:
            # The newest run's, from its start: since the watch began, as a
            # run just started may not be the newest yet (seen: the run
            # before's marks taken for the next's).
            self.items = [item for item in self.source() if item.get("at", self.since) >= self.since]
            return
        now = time.monotonic()
        if now - self.scanned >= RESCAN or not self.known:
            self.known, self.scanned = self.paths(), now
        for path in self.known:
            try:
                with open(path, "rb") as f:
                    f.seek(self.offsets.get(path, 0))
                    data = f.read()
            except OSError:
                continue
            if self.events:
                whole = data[:data.rfind(b"\n") + 1]   # a line still being written waits
                self.offsets[path] = self.offsets.get(path, 0) + len(whole)
                for line in whole.decode("utf-8", "replace").splitlines():
                    if line in self.seen:
                        continue
                    self.seen.add(line)
                    try:
                        item = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(item, dict) and item.get("at", 0) >= self.since:
                        self.items.append(item)
            else:
                self.offsets[path] = self.offsets.get(path, 0) + len(data)
                self.text += data.decode(self.encoding, "replace")


def matches(mark: dict, item: dict) -> bool:
    """Whether an event matches an event mark, or a moved one."""
    if "after" in mark and item.get("at", 0) <= mark["after"]:
        return False
    if "moved" in mark:
        return (item.get("event") == "moved" and item.get("percent", -1) >= mark["moved"]
                and mark.get("what", item.get("what")) == item.get("what"))
    return item.get("event") == mark["event"] and all(
        item.get(key) == value for key, value in mark.items() if key not in ("event", "after"))


def moving_again(events: list[dict], before: float, back: float) -> dict:
    """A mark for a step's data moving again once a fault is over (a double's
    second fault, in both fault suites): the transfer that had moved last by
    `before`, when the fault came - the one a fault at a share of a step's
    data landed in, not another (seen: a readout's reader's own download,
    past the share, taking the second at once, the device still off) - told
    as moving after `back`, when the fault was over, by more than
    output.MOVED_POLL and as long again besides for a busy computer: a share
    counted by looking is told at the next look, so one told sooner may be of
    data that moved before the fault (seen: the second power cut 0.3 s into
    OpenBeken's start, at an O1 whose device had fetched nothing again).
    Both suites take the same wait, though an Espressif transfer is told as
    it goes: one rule for both, and the second lands at most that much later
    in the transfer. The suites' own, never the emulator's: it needs the
    tool's code."""
    from tools.autoflash.output import MOVED_POLL
    moved = [item for item in events if item.get("event") == "moved" and item.get("at", 0) <= before]
    what = moved[-1].get("what") if moved else None
    return {"moved": 0, **({"what": what} if what else {}), "after": round(back + 2 * MOVED_POLL, 3)}


def moved_in_step(events: list[dict]) -> dict | None:
    """The last "moved" event of the step a run's `events` are in, which says
    the transfer under way; None where the step has moved nothing."""
    for item in reversed(events):
        if item.get("event") == "moved":
            return item
        if item.get("event") == "began":
            return None
    return None


def told(events: list[dict], mark: dict) -> int | None:
    """Where in a run's `events` the first is that `mark` matches (an event
    mark, or an "any" of them); None for none."""
    marks = mark.get("any", [mark])
    return next((at for at, item in enumerate(events) if any(matches(each, item) for each in marks)), None)


# The faults done to the run itself, which may end it before the time they
# took hold is taken; none is applied to a run that had ended.
OF_THE_RUN = frozenset({"crash", "cancel", "ctrlc", "hangup"})


def over_by(events: list[dict], end: dict, at: float, fault: str | None = None) -> bool:
    """Whether a run's `events` told `end`, its step's end, by the epoch's
    `at`, or the run's own (but for a `fault` OF_THE_RUN): what a fault did
    then, it did after its step."""
    ends = end.get("any", [end])
    over = told(events, {"any": ends if fault in OF_THE_RUN else [*ends, {"event": "ended"}]})
    return over is not None and events[over].get("at", 0) <= at


class Landing:
    """When a fault took hold, and whether that was in the step it was brought
    at: the one judge of it, every suite's. Called as the fault takes hold
    (`held`, in the suites), it keeps the time, on the clock the run's events
    are told by; the first alone, as what comes after is the fault going on."""

    def __init__(self) -> None:
        self.at: float | None = None

    def __call__(self) -> None:
        self.took(time.time())

    def took(self, at: float) -> None:
        """It took hold at the epoch's `at`."""
        if self.at is None:
            self.at = at

    def note(self, notes: dict, events: list[dict], end: dict, fault: str | None = None) -> None:
        """What it comes to, in a scenario's `notes`: `took_hold`, the time of
        each of its faults, in turn; and `mistimed` where the run's `events`
        had told `end`, the step's end, or the run's, by then (over_by).
        Nothing for one that says no time."""
        if self.at is None:
            return
        notes.setdefault("took_hold", []).append(round(self.at, 3))
        if over_by(events, end, self.at, fault):
            notes["mistimed"] = f"{fault} took hold only once its step was over"


def again_mark(mark: dict, back: float) -> dict:
    """`mark`, a double's second moment at a step that moves no data (a
    suite's AGAIN_AT), told after `back`, when the first fault was over: a
    moved mark as moving_again waits for one, as a share is told at the
    next look; an event at once."""
    from tools.autoflash.output import MOVED_POLL
    return {**mark, "after": round(back + (2 * MOVED_POLL if "moved" in mark else 0), 3)}


# The end-of-run check, as both fault suites name it: a pseudo-step after a
# route's last step, which the check follows in the same run (end_check).
END_CHECK_STEP = "end"
# On each firmware whose check asks the device itself, on the routes that end
# on it from the other, each family's: Tasmota's commands, which OpenBeken's
# share, and ESPHome's web API. A run back to Sonoff's firmware checks through
# eWeLink, its own wait for the device online at the start.
END_CHECK_ROUTES = {"espressif": ("tasmota>esphome", "esphome>tasmota"),
                    "beken": ("openbeken>esphome", "esphome>openbeken"),
                    # No move between Tasmota and ESPHome is built on an
                    # ESP8266: their checks at the end of each conversion to them.
                    "esp8266": ("sonoff>tasmota", "sonoff>esphome")}
# 30 s outlasts a few tries at a command, 120 s a check's own tries at a
# switch and a reading (switched_to, read_again), which ride out 30 s on
# ESPHome's check (seen: a check that never waited passed it); 120 s is the
# length that first found a check giving up (U6 on a BASICR4). A routine run
# (quick) takes only the lengths it brings everywhere (QUICK_OUTAGES), which
# neither is: these are a full run's.
END_CHECK_FAULTS = [("outage", 30), ("outage", 120)]
# And of one family alone: the device itself off for 30 s, which the check
# must wait out too. On the ESP8266 it is what tries that wait until its
# outages can (its suite's NOT_YET): a device that starts again joins again.
# On the others the outages do, the device off still to come
# (fault_coverage.NOT_YET, fw-liberator-er0).
END_CHECK_FAMILY_FAULTS = {"esp8266": [("deviceoff", 30)]}
# What each fault begins with, for the watch inside the emulator to bring as the
# point comes (in_emulator), and the suite to keep on for its length: from
# outside, a fault takes hold up to a second and a half after its point, and a
# short step is over by then (a check of a device with no meter in 0.2 s: seen
# on every family's, a PASS, or NOT-FIRED, the device gone only after its run
# had ended). Named for what happens, not for how an emulator does it, which its
# suite says: the device's power, the home router, a signal to the run
# (SIGNALS), the computer off the network, its network weak. The computer's two
# are for a suite whose emulator holds the computer too. A fault in none needs
# something of the run or the suite first.
FIRST_MOMENT = {
    "deviceoff": ("power-off",),
    **dict.fromkeys(("outage", "fallback", "ownnet", "blips"), ("router-off",)),
    **dict.fromkeys(("crash", "cancel", "ctrlc", "hangup"), ("signal",)),
    "pcoff": ("computer-off",), "sleep": ("computer-off", "signal"),
    **dict.fromkeys(("weak", "lossy"), ("weak",)),
}
SIGNALS = {"crash": "KILL", "cancel": "INT", "ctrlc": "INT", "hangup": "HUP", "sleep": "STOP"}


def end_check() -> tuple[list, list]:
    """Where a fault lands in a run's end-of-run check of the relay: once the
    device has answered its first ask, before the switches (output.END_CHECK),
    on every firmware's check alike - Tasmota's and OpenBeken's commands,
    ESPHome's web API, eWeLink's - so a device gone there is waited for
    (report.answer_wait). (marks, unless) for Watch, as both fault suites'
    points: the run's end, which a Watch within it looks for, misses it.
    The suites' alone: never run inside an emulator, it reads the tool's
    output module, where the phase is named beside the run's other events."""
    from tools.autoflash.output import END_CHECK
    return [{"event": "phase", "phase": END_CHECK}], []


def end_check_scenarios(family: str, sid, quick: bool, quick_outages, switches: bool = True) -> list[dict]:
    """`family`'s scenarios of a fault inside the end-of-run check
    (END_CHECK_ROUTES, END_CHECK_FAULTS, END_CHECK_FAMILY_FAULTS), each named
    by its suite's `sid`; `quick`, a routine run's: the outages among
    `quick_outages` alone. None for a device whose check switches no relay
    (`switches`): one with none, or that drives a motor (report.check_motor):
    its check never comes to the point."""
    if not switches:
        return []
    return [dict(id=sid(route, END_CHECK_STEP, fault, arg), route=route, step=END_CHECK_STEP, fault=fault,
                 arg=arg, at=40)
            for route in END_CHECK_ROUTES[family]
            for fault, arg in END_CHECK_FAULTS + END_CHECK_FAMILY_FAULTS.get(family, [])
            if not quick or fault == "outage" and arg in quick_outages]


# The points of a conversion's read of Sonoff's settings off the device, at its
# backup step (sonoff_kept.hold): as it is read (output.SETTINGS_READ), a second
# or less, or three at the longest; and once read, as the device's own record of
# the run, which then has them, is written. In every suite's `at`.
SETTINGS_READ, SETTINGS_KEPT = SETTINGS_POINTS = ("settings-read", "settings-kept")
# What is done after a run cut off at SETTINGS_KEPT (a scenario's `then`): the
# power cut, which brings Sonoff's firmware back, and another setting made there
# before the run is carried on.
CHANGED = "changed"
# Where each family reads them, the route its faults are tried on - the read is
# one step's, whichever firmware follows - and those that the settings are
# changed on, each firmware given them in a way of its own: none on a Beken
# device, whose Sonoff firmware the installer replaced (fault_coverage.NOT_IN).
SETTINGS_ROUTES = {"espressif": ("C3", "sonoff>tasmota", ("sonoff>tasmota", "sonoff>esphome")),
                   "esp8266": ("B4", "sonoff>tasmota", ("sonoff>tasmota", "sonoff>esphome")),
                   "beken": ("B4", "sonoff>esphome", ())}
# The faults at the read: those every suite tries at each of its steps, its read
# of the backup among them (a test holds them to the suites' CORE).
SETTINGS_FAULTS = [("deviceoff", 1), ("deviceoff", 30), *(("outage", seconds) for seconds in (5, 15, 30, 120, 180)),
                   ("crash", 1), ("crash", 180), ("ctrlc", "once")]


def settings_point(step: str, at: str) -> tuple[list, list]:
    """Where a fault at one of SETTINGS_POINTS lands, `step` the family's
    backup step: (marks, unless) for Watch, as every suite's points."""
    kept = [{"event": "phase", "phase": "run-record"}] if at == SETTINGS_KEPT else []
    return ([{"event": "began", "step": step}, {"event": "phase", "phase": SETTINGS_READ}, *kept],
            [{"event": "done", "step": step}])


def settings_end(step: str, at: str) -> dict:
    """The event a fault at one of SETTINGS_POINTS must take hold before: the
    step's end as they are read; once kept, the run's, as the step ends at
    once - whether it came before Sonoff's firmware was written over is shown
    by that firmware back on the device, without which no setting is changed."""
    return {"event": "ended"} if at == SETTINGS_KEPT else {"event": "done", "step": step}


def settings_scenarios(family: str, sid, quick: bool, quick_outages, carries: bool) -> list[dict]:
    """`family`'s scenarios of a fault at the read of Sonoff's settings
    (SETTINGS_ROUTES, SETTINGS_FAULTS), and of a setting changed once it is
    read (CHANGED), each named by its suite's `sid`; `quick`, a routine run's:
    the outages among `quick_outages` alone. None for a device whose Sonoff
    firmware has no setting the suites set (`carries`: inching). Each begins
    from Sonoff's firmware read out, so with a backup from before, and a
    setting made since."""
    if not carries:
        return []
    step, route, changed = SETTINGS_ROUTES[family]
    return [*(dict(id=sid(route, step, fault, arg, SETTINGS_READ), route=route, step=step, fault=fault, arg=arg,
                   at=SETTINGS_READ)
              for fault, arg in SETTINGS_FAULTS if not quick or fault != "outage" or arg in quick_outages),
            *(dict(id=sid(each, step, "crash", 1, SETTINGS_KEPT) + f"-then-{CHANGED}", route=each, step=step,
                   fault="crash", arg=1, at=SETTINGS_KEPT, then=CHANGED) for each in changed)]


def find(mark: dict, streams: dict, cursors: dict):
    """Where `mark` is first, at or past the cursors: (stream, its end there),
    or None."""
    if "any" in mark:
        found = [hit for hit in (find(each, streams, cursors) for each in mark["any"]) if hit]
        return min(found, key=lambda hit: hit[2]) if found else None
    if "event" in mark or "moved" in mark:
        events = streams["events"].items
        for at in range(cursors["events"], len(events)):
            if matches(mark, events[at]):
                return "events", at + 1, events[at].get("at", 0)
        return None
    stream = "serial" if "serial" in mark or "serial_moved" in mark else "said"
    text = streams[stream].text
    if "serial_moved" in mark:
        for found in re.finditer(mark["serial_moved"], text[cursors[stream]:]):
            done, total = int(found.group(1)), int(found.group(2))
            if total and 100 * done >= mark["percent"] * total:
                return stream, cursors[stream] + found.end(), time.time()
        return None
    found = re.search(mark.get("serial") or mark.get("said"), text[cursors[stream]:])
    return (stream, cursors[stream] + found.end(), time.time()) if found else None


def describe(marks: list) -> str:
    """A point's marks, in words for a result's notes."""
    def one(mark):
        if "any" in mark:
            return " or ".join(one(each) for each in mark["any"])
        later = (f" after {time.strftime('%H:%M:%S', time.localtime(mark['after']))}" if "after" in mark
                 else "")
        if "moved" in mark:
            moved = f"{mark['moved']}% of {mark['what']} moved" if "what" in mark else f"{mark['moved']}% moved"
            return moved + later
        if "event" in mark:
            fields = ", ".join(f"{key} {value}" for key, value in mark.items() if key not in ("event", "after"))
            return f"event {mark['event']}" + (f" ({fields})" if fields else "") + later
        if "serial_moved" in mark:
            return f"serial {mark['serial_moved']!r} at {mark['percent']}%"
        return f"{'serial' if 'serial' in mark else 'log'} {mark.get('serial') or mark.get('said')!r}"
    return " then ".join(one(mark) for mark in marks)


class Watch:
    """A point followed through a run's events and log under `captures`, and
    the device's serial output in `serial` from byte `serial_from`, from the
    epoch's `since` on - or through the events `events_of()` gives, the
    newest run's from its start. poll() says "waiting", "reached" or "missed".
    With `within_run`, the run ending (its "ended" event) misses the point too."""

    def __init__(self, marks: list, captures: str | None, serial: str | None = None, since: float = 0.0,
                 unless: list | None = None, within_run: bool = True, serial_from: int | None = None,
                 events_of=None):
        self.marks, self.unless, self.within_run = list(marks), list(unless or []), within_run
        said_start = {path: os.path.getsize(path) for path in run_files(captures, "run.log")
                      if os.path.exists(path)} if captures else {}
        if serial and serial_from is None:
            serial_from = os.path.getsize(serial) if os.path.exists(serial) else 0
        self.streams = {
            "events": Stream(lambda: run_files(captures, "events.jsonl") if captures else [], events=True,
                             since=since, source=events_of),
            "said": Stream(lambda: run_files(captures, "run.log") if captures else [], start=said_start),
            # Not UTF-8 alone: seen, ESPHome's commands to a CSE7761 meter on
            # UART0 of a DualR3 or POWCT, each byte not UTF-8 counted as the
            # three of its replacement, which put the point past the write it
            # began at (MISTIMED, "before").
            "serial": Stream(lambda: [serial] if serial else [], start={serial: serial_from} if serial else {},
                             encoding="latin-1"),
        }
        self.serial_from = serial_from or 0
        self.cursors = {name: 0 for name in self.streams}
        self.next = 0
        self.found: list[str] = []
        self.serial_at_first = None    # the device's serial output as the first mark came (bytes in)

    def lag(self) -> float | None:
        """How long after the run's last event the point was reached: how late
        a fault lands on an event, the suite's own delay."""
        events = [item.get("at") for item in self.streams["events"].items[:self.cursors["events"]]]
        return round(time.time() - events[-1], 3) if events and events[-1] else None

    def serial_offset(self, chars: int) -> int:
        """The serial log's byte offset `chars` characters into what was read
        (Latin-1: a character a byte)."""
        return self.serial_from + chars

    def poll(self) -> str:
        before = {name: stream.size() for name, stream in self.streams.items()}
        for stream in self.streams.values():
            stream.read()
        while self.next < len(self.marks):
            hit = find(self.marks[self.next], self.streams, self.cursors)
            if not hit:
                break
            stream, end, _ = hit
            if self.unless:
                ended = [miss for miss in (find(mark, self.streams, self.cursors) for mark in self.unless)
                         if miss and miss[0] == stream and miss[1] < end]
                if ended:
                    return "missed"
            self.found.append(describe([self.marks[self.next]]))
            # What came in the same look as this mark may have come just after
            # it: the other streams carry on from where they were before it.
            for name in self.streams:
                self.cursors[name] = end if name == stream else max(self.cursors[name], before[name])
            if self.next == 0:
                self.serial_at_first = self.serial_offset(self.cursors["serial"])
            self.next += 1
        if self.next == len(self.marks):
            return "reached"
        if any(find(mark, self.streams, self.cursors) for mark in self.unless):
            return "missed"
        if self.within_run and any(item.get("event") == "ended" for item in self.streams["events"].items):
            return "missed"
        return "waiting"


# What a watch run inside the emulator does the moment it reaches its point
# (ACTIONS), each from its spec, its answer "ok" once it is done, or "error: WHY".
def power_off(_spec: dict) -> str:
    """The device's power cut as `device off` cuts it."""
    with open(os.path.join(POWER_DIR, "power"), "w", encoding="utf-8") as power:
        power.write("off\n")
    open(os.path.join(POWER_DIR, "power-cut"), "a", encoding="utf-8").close()
    try:
        with open(os.path.join(POWER_DIR, "qemu.pid"), encoding="utf-8") as pid:
            os.kill(int(pid.read().strip()), signal.SIGKILL)
    except (OSError, ValueError):
        pass
    return "ok"


def send_signal(spec: dict) -> str:
    """`spec["signal"]`, by its name, to every process whose command line one of
    `spec["patterns"]` matches (as pkill -f would) - but this watch, whose own
    command line names them: seen, pkill took the watch for the tool and
    killed it first. An error where it reached none."""
    reached, number = 0, signal.Signals["SIG" + spec["signal"]]
    for entry in os.listdir("/proc"):
        if not entry.isdigit() or int(entry) == os.getpid():
            continue
        try:
            with open(f"/proc/{entry}/cmdline", "rb") as cmdline:
                command = cmdline.read().replace(b"\0", b" ").decode("utf-8", "replace")
        except OSError:
            continue
        if any(re.search(pattern, command) for pattern in spec["patterns"]):
            try:
                os.kill(int(entry), number)
                reached += 1
            except OSError:
                pass
    return "ok" if reached else "error: %s to a run not running" % spec["signal"]


def told_to_stop(spec: dict) -> bool:
    """Whether the suite wants no more of this watch: its stop file is there.
    Looked at before each thing it does too, not only while it waits: the
    suite, its answer lost, undoes what it did, and what it did after that
    nothing would undo."""
    return "stop" in spec and os.path.exists(spec["stop"])


TOLD_TO_STOP = "error: told to stop"


# How long a watch's commands may take, all of them: less than the suite waits
# for its answer, so that one that hangs is said, not lost.
COMMANDS_WITHIN = 30


def leased(where: dict) -> str:
    """The device's address by its router's lease file (`where`: "leases", its
    dnsmasq's; "mac"; "else", the address where it holds none): the newest."""
    with open(where["leases"], encoding="utf-8") as leases:
        held = [line.split() for line in leases]
    held = [fields for fields in held if len(fields) > 2 and fields[1].lower() == where["mac"].lower()]
    return max(held, key=lambda fields: int(fields[0]))[2] if held else where["else"]


def run_commands(commands: list, device: dict | None = None, spec: dict | None = None) -> str:
    """`commands`, each a list of its words, run in turn until one fails, which
    the answer names, or the watch they are of (`spec`) is told to stop;
    "{device}" in one is the device's address now (leased)."""
    deadline = time.monotonic() + COMMANDS_WITHIN
    try:
        address = leased(device) if device else ""
        for command in commands:
            if told_to_stop(spec or {}):
                return TOLD_TO_STOP
            words = [word.replace("{device}", address) for word in command]
            done = subprocess.run(words, capture_output=True, text=True, check=False,
                                  timeout=max(0.1, deadline - time.monotonic()))
            if done.returncode:
                return "error: %s: %s" % (" ".join(words), done.stderr.strip())
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        return "error: %s" % exc
    return "ok"


# Where a bekensim device's control port is named in its state folder, inside
# its container (device_state.CONTROL_PORT), where the container's
# DEVICE_CONTROL_PORT does not name it.
CONTROL_PORT_FILE = "/state/control-port"


def chosen_cut(spec: dict) -> str:
    """`spec["cut"]`, its "{at}" the address `spec["choose"]` says where it
    has one: an ESP8266's SDK parameter copy that its flag sector's first
    byte does not name now (0 names the first copy, "copies"), read from the
    device's flash file ("flash", "flag") - the copy a selecting write goes
    to, known only once every write before it is done.
    OSError where the flash cannot be read."""
    choose = spec.get("choose")
    if not choose:
        return spec["cut"]
    with open(choose["flash"], "rb") as flash:
        flash.seek(choose["flag"])
        first_named = flash.read(1) == b"\x00"
    at = choose["copies"][1 if first_named else 0]
    return spec["cut"].replace("{at}", "0x%06x" % at)


def cut_at(spec: dict) -> str:
    """A power cut armed at a flash write of a device on bekensim
    (`cut-at KIND:ADDRESS[:N]` on its control port, its FlashStore's: an
    erase cut once done, a program half way, at the Nth change covering
    ADDRESS from now; one armed at a time, a second replacing the first), as
    `spec["cut"]` says, its address chosen now where it is to be
    (chosen_cut): the port the container's DEVICE_CONTROL_PORT names, else
    the one its state names (CONTROL_PORT_FILE).
    Its answer ("ok" where armed), or "error: WHY" where none came; the cut
    armed is kept in `spec["armed_cut"]`."""
    try:
        spec["armed_cut"] = chosen_cut(spec)
    except OSError as exc:
        return "error: %s" % exc
    return control("cut-at %s" % spec["armed_cut"])


def control(command: str) -> str:
    """`command` given to the bekensim device whose container this runs in, on
    the control port the container's DEVICE_CONTROL_PORT names, else the one
    its state does (CONTROL_PORT_FILE): its answer, or "error: WHY"."""
    try:
        port = os.environ.get("DEVICE_CONTROL_PORT")
        if not port:
            with open(CONTROL_PORT_FILE, encoding="utf-8") as named:
                port = named.read().strip()
        with socket.create_connection(("127.0.0.1", int(port)), timeout=10) as device:
            device.sendall(("%s\n" % command).encode("utf-8"))
            answer = device.makefile("r", encoding="utf-8").readline().strip()
    except (OSError, ValueError) as exc:
        return "error: %s" % exc
    return answer or "error: no answer"


def router_off(command: list | None) -> str:
    """The home router off, for the suite to keep off: by `command` in an
    emulator that has one for it (the Espressif emulator's), else a bekensim
    device's, on its control port. "ok" where it is."""
    return run_commands([command]) if command else control("router off")


ACTIONS = {
    "power-off": power_off,
    "signal": send_signal,
    "commands": lambda spec: run_commands(spec["commands"], spec.get("device"), spec),
    "cut-at": cut_at,
    "switch-off": lambda spec: control("power off"),   # a bekensim device's boot ended as its power goes
    "router-off": lambda spec: router_off(spec.get("router")),
}


def act(spec: dict) -> str | None:
    """`spec["action"]`, one of ACTIONS or a list of them, done in turn until
    one fails, or it is told to stop: the last one's answer. None for no action."""
    action, armed = spec.get("action") or [], None
    for each in [action] if isinstance(action, str) else action:
        if told_to_stop(spec):
            return TOLD_TO_STOP
        armed = ACTIONS[each](spec)
        if armed != "ok":
            break
    return armed


def in_emulator(spec: dict) -> dict:
    """A watch inside the emulator (the module's own command line): until its
    point, the stop file `spec["stop"]` appearing (told_to_stop), or
    `spec["limit"]` seconds; then the action, at once (act), its answer said as
    "armed". What it switched off is the suite's to keep off, and on again. When
    the action took hold - a cut armed (`cut-at`), when it was armed, not when
    it came - is said as "acted_at", an epoch by the emulator's clock, the one
    the run's events are told by; none where it did not. No marks is a point
    reached at once."""
    watch = Watch(spec["marks"], spec["captures"], spec.get("serial"), spec.get("since", 0.0),
                  spec.get("unless"), spec.get("within_run", True), spec.get("serial_from"))
    deadline = time.monotonic() + spec.get("limit", 7200)
    state, flash_first, lag = "waiting", None, None
    slow = Slowed() if spec.get("slow") else None
    try:
        while state == "waiting":
            if told_to_stop(spec) or time.monotonic() > deadline:
                state = "stopped"
                break
            state = watch.poll()
            if spec.get("flash") and watch.next and flash_first is None:
                flash_first = flash_region(spec["flash"])
            if state == "waiting":
                if slow is not None and watch.next:
                    slow.step()   # the device let run a moment, then held while it is looked at
                else:
                    time.sleep(POLL)
        serial_at = flash_cut = armed = acted_at = None
        if state == "reached" and told_to_stop(spec):
            state = "stopped"   # as it came: nothing done yet
        if state == "reached":
            armed = act(spec)   # a power cut's SIGKILL takes a QEMU held too
            if armed == "ok":
                acted_at = time.time()
            serial = spec.get("serial")   # what the device had said by then: before a held one goes on
            serial_at = os.path.getsize(serial) if serial and os.path.exists(serial) else None
    finally:
        if slow is not None:
            slow.end()
    if state == "reached":
        lag = watch.lag()
        if spec.get("flash") and acted_at:
            flash_cut = flash_region(spec["flash"], settled=True)
    return {"state": state, "found": watch.found, "serial_at_first": watch.serial_at_first,
            "serial_at": serial_at, "lag": lag, "flash_first": flash_first, "flash_cut": flash_cut, "armed": armed,
            "armed_cut": spec.get("armed_cut"), "acted_at": acted_at}


class Slowed:
    """The emulated device run in moments, held between them while the watch
    looks (`slow` in a spec): a write of one sector is over in less time than
    a look takes, so a cut on its first line comes after its last unless the
    device waits for the watch. SIGSTOP and SIGCONT to its QEMU."""

    RUN = 0.001   # how long it runs between looks, at most

    def __init__(self) -> None:
        self.pid: int | None = None

    def qemu(self) -> int | None:
        try:
            with open(os.path.join(POWER_DIR, "qemu.pid"), encoding="utf-8") as pid:
                return int(pid.read().strip())
        except (OSError, ValueError):
            return None

    def step(self) -> None:
        self.pid = self.qemu()
        if self.pid is None:
            time.sleep(POLL)
            return
        try:
            os.kill(self.pid, signal.SIGCONT)
            time.sleep(self.RUN)
            os.kill(self.pid, signal.SIGSTOP)
        except OSError:
            self.pid = None

    def end(self) -> None:
        if self.pid is not None:
            try:
                os.kill(self.pid, signal.SIGCONT)
            except OSError:
                pass


def flash_region(where: dict, settled: bool = False) -> str | None:
    """The emulated device's flash at `where` ({"path", "at", "length"}), in
    hex: as the point's first mark came, and once its power is cut
    (`settled`: once its emulator has let go of it, a moment at most)."""
    if settled:
        pid = os.path.join(POWER_DIR, "qemu.pid")
        for _ in range(250):   # 5 s at most: QEMU gone, its last writes in the file
            if not os.path.exists(pid):
                break
            time.sleep(POLL)
    try:
        with open(where["path"], "rb") as flash:
            flash.seek(where["at"])
            return flash.read(where["length"]).hex()
    except OSError:
        return None


# -- where a cut in one of the helper's writes landed ---------------------------
# The helper's own lines as it writes (firmware/helper/core/helper_core.c, and
# the upload's in firmware/helper/espidf/main/platform_espidf.c): a write
# received and about to change the flash, each sector of the bootloader or
# the partition table erased (either is broken from then until the write is
# done), and the write done and read back; an upload into its other slot
# begun and done.
HELPER_LINE = re.compile(r"autoflash_bridge: (writing|erased|wrote|uploading|uploaded) ")
POWERED_OFF = "===== device powered off"


def where_cut(serial: str) -> str:
    """Where a power cut landed in the helper's writes, from the device's serial
    output from the point's first mark to the cut: "before" any write began,
    "inside" the bootloader or table (a sector of it erased, the write not
    done), "during" another write (begun, not done), or "after" the last
    write begun (done). A write's end said before the first begins is an
    earlier write's, which came in the same look as the first mark (Watch)."""
    cut = serial.find(POWERED_OFF)
    lines = HELPER_LINE.findall(serial if cut < 0 else serial[:cut])
    begins = [at for at, line in enumerate(lines) if line in ("writing", "uploading")]
    if not begins:
        return "before"
    lines = lines[begins[-1]:]   # the last write begun
    if lines[-1] in ("wrote", "uploaded"):
        return "after"
    return "inside" if "erased" in lines else "during"


if __name__ == "__main__":
    print(json.dumps(in_emulator(json.loads(sys.argv[1]))), flush=True)
