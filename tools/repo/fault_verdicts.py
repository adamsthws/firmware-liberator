"""What both fault suites, and the attended suite, judge a run by beyond its
steps being done: the end-of-run checks the report of a converting run gives,
the readout.tar a readout keeps, what the API beside the emulator was asked
and kept of a readout sent to it, and the screen each run left. A run whose steps all passed can
still end with a relay that did not switch, or a check that never got to run,
and say so only there; or leave a stage's failed try on the screen
(docs/testing.md#the-fault-suites)."""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import lzma
import os
import re
import shutil
import tarfile
import threading
import time
import traceback
from collections.abc import Callable, Collection, Iterable, Iterator
from pathlib import Path
from types import ModuleType

from tools.autoflash import hostsys, interrupt, kinds, output, prompts, report, report_upload
from tools.autoflash import names as device_names
from tools.autoflash.routes.esp8266 import images
from tools.espressif.emulator import board as espressif_board
from tools.ewelink.stub_cloud import handshake_log
from tools.repo import emulator_cap, emulator_harness, emulator_stats, fault_points, unattended_run
from tools.repo.fault_points import END_CHECK_STEP


def run_outcomes(captures: Path, since: float) -> list[dict]:
    """How each run of the tool under `captures` (an emulator's captures/)
    ended since `since` (seconds, the epoch's), oldest first: each run's line in
    its folder's report_upload.OUTCOMES, which the run itself wrote as it
    ended. A run killed outright wrote none."""
    found = []
    for path in Path(captures).glob(f"*/*/runs/*/{report_upload.OUTCOMES}"):
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for line in lines:
            try:
                said = json.loads(line)
            except ValueError:
                continue
            if isinstance(said, dict) and isinstance(said.get("at"), (int, float)) and said["at"] >= since:
                found.append(said)
    return sorted(found, key=lambda said: said["at"])

# As the run's log has them: the report's answer (tools/autoflash/report.py,
# checks_passed), up to the gap after it, in either column; and the lines its
# check said of the relay and the meter.
CHECKS_PASSED = re.compile(r"^\[[\d:]+\] .*?\b(?:Checks passed|Checks): +(\S.*?)(?: {2,}| *$)", re.M)
RELAY = re.compile(r"^\[[\d:]+\] +Relay: +(.+?) *$", re.M)
POWER_METER = re.compile(r"^\[[\d:]+\] +Power meter: +(.+?) *$", re.M)

# The answers a run ending on each firmware may give in the emulator: "Pass",
# or as a release before 3.0.0 said it, "True". On Tasmota, ESPHome and
# OpenBeken the check needs only the firmware, which the emulator runs: it
# switches the relay, so anything but a pass is a failure - "Not run" there is
# a check never tried. Back on Sonoff's it switches the relay through eWeLink,
# the stub's or the real one, by the device id the device's record keeps: "Not
# run" is a device with none (one converted before it was kept), which the
# emulator cannot change, and whose meter was never read either. "Fail"
# ("False") is a failure everywhere: the relay did not switch, or could not be
# checked, as when eWeLink had not shown the device online yet.
PASSED = {"Pass", "True"}
PASSING = {"tasmota": PASSED, "esphome": PASSED, "openbeken": PASSED, "sonoff": {*PASSED, "Not run"}}

# What the end-of-run check must find of an emulated device's meter, beyond
# its relay switching (meter_demand). Each family's emulated board draws a
# load through the relay while it is on (tools/espressif/emulator/board.py,
# tools/beken/emulator/board.py), so a meter in the relay's line shows the
# switch: CONFIRMS. A clamp reads the load whatever the relay does, so its
# readings must be there but cannot show the switch: READS. Without this, a
# meter that read nothing passed every suite: the S60's went unwired in the
# Espressif emulator that way.
CONFIRMS, READS = "confirms the switch", "has readings"


# The kinds whose meter the check leaves out of a run back to Sonoff's
# firmware, where it reads the meter through the stub's eWeLink: the Dual R3,
# whose Sonoff firmware answers the request for its readings
# (relay.ask_readings) with 400 on every run back to it (esphome>sonoff and
# tasmota>sonoff at R2, 1 December 2026), so the check says its meter "not
# checked" - the firmware's answer, not the emulated meter's. Every other
# kind is held to its meter demand there too.
#
# The S60 was left out from 1 December 2026 for two real-cloud runs of 19
# November (tasmota>sonoff at R2) whose meter read "On: 0 V, 0 W; off: 0 V,
# 0 W". Those were eWeLink's numbers, not the device's: a working tree trying
# the check out before relay.ask_readings landed took eWeLink's own answer for
# the device's, and eWeLink's record of the device and its answer to a query,
# recorded that evening, both hold 0 V and 0 W. The next run, asking over the
# API, read 230.08 V and 99.99 W. Of the 699 stub-suite runs of the emulated
# S60 back to Sonoff's firmware kept from 23 November to 2 December 2026, the
# meter confirmed the switch in 695 and never read 0 V with the relay on; the
# other 4 (an outage at R2, 24-25 November) read nothing, the stub answering
# the request 504 as the device answered late, which the check now asks again
# (relay.once_back, docs/cloud-stub.md). An S60 reading 0 V with the relay on
# through the stub would reopen it.
SONOFF_METER_LEFT_OUT = frozenset({kinds.SONOFF_DUALR3.key})
# What the check of a device whose emulator is no meter to it (meter_emulated)
# says of its meter, on every firmware, in place of a verdict.
METER_NOT_EMULATED = "not asked: the emulator gives this device's firmware no meter to read"


def meter_emulated(kind: kinds.Kind) -> bool:
    """Whether `kind`'s emulator is a meter to its firmware. The ESP8266's is
    not: bekensim's control port has no command that feeds a serial line, which
    a CSE7766 sends on."""
    return kind.family != "esp8266"


def meter_demand(kind: kinds.Kind | None, firmware: str) -> str | None:
    """What a run's check of a device of `kind` on `firmware` must find of its
    meter (CONFIRMS or READS); None for a kind with no meter, or none known,
    or one its emulator is no meter to (meter_emulated), or whose meter is left
    out on Sonoff's firmware (SONOFF_METER_LEFT_OUT).

    A Dual R3 with a BL0930 reads nothing on a real device, but the emulator
    gives it the CSE7761 its template wires, so it is held to confirming the
    switch as any other."""
    if (kind is None or not kind.has_meter or not meter_emulated(kind)
            or firmware == "sonoff" and kind.key in SONOFF_METER_LEFT_OUT):
        return None
    # The POWCT's clamp is on the cable it measures, not behind its relay.
    return READS if kind.key in espressif_board.CLAMPS else CONFIRMS


# A failure of the emulator's, not the firmware's: Tasmota looks for a CSE7761
# once, about three seconds after it starts, with a timeout of the wall's
# clock, and gives up on it until it next starts when an emulator under load
# misses all three tries of that first read. Its serial log then has the
# energy driver started (CSE7761_INIT) but no chip found after it, and the
# meter reads nothing. Said beside the meter's failure, which stays one, to lead
# back to the findings.
CSE7761_INIT, CSE7761_FOUND = "NRG: Init driver 19", "C61: CSE7761 found"
CSE7761_MISSED = ("known emulator miss: Tasmota's CSE7761 probe timed out under host load - "
                  "tools/espressif/emulator/README.md#when-tasmota-misses-the-cse7761")


def known_miss(kind: kinds.Kind | None, firmware: str, serial: str) -> str | None:
    """The line to add to a meter's failure (checks_problem's `miss`) on a
    device of `kind` on `firmware` whose serial output since its run began is
    `serial`, where it is a miss the emulator is known for (CSE7761_MISSED);
    None otherwise."""
    wiring = espressif_board.Wiring.of(kind) if kind is not None else None
    if firmware != "tasmota" or wiring is None or wiring.chip != "cse7761" or CSE7761_INIT not in serial:
        return None
    return CSE7761_MISSED if CSE7761_FOUND not in serial[serial.rfind(CSE7761_INIT):] else None


def has_readings(meter: str | None) -> bool:
    """Whether a check's Power meter line (`meter`, as kept or as said) holds a
    reading with the relay on and one with it off."""
    said = (meter or "").lower()
    return said.startswith("on: ") and report.NO_READING not in said


def last_run(log: str) -> str:
    """The last run in a run log: one log holds every run carried on in it."""
    return log[log.rfind("=== run started"):] if "=== run started" in log else log


def last_run_events(events: list[dict]) -> list[dict]:
    """The last run's events (output.EVENTS) of a run folder's: from its start."""
    starts = [at for at, item in enumerate(events) if item["event"] == "run"]
    return events[starts[-1]:] if starts else events


# A double's note that its second fault came (both fault suites' second_cut,
# or the run after's).
SECOND_CUT = "second_cut"


def one_fault_of_two(fault: str, notes: dict) -> bool:
    """Whether a double ("double": a power cut or an outage, then another as
    the step goes on) had its first fault alone, the second never come: it
    tried what a one-off fault does, so it proves nothing of two (NOT-FIRED,
    in both fault suites) - asked only where nothing else failed, as a first
    that bricked the device or lost a readout says so. Seen: 173 of 210
    Espressif doubles passed in one run, their second, kept for the run
    after, never brought."""
    return fault == "double" and not notes.get(SECOND_CUT)


def doubled(arg: str) -> tuple[str, int]:
    """A double's fault, each time, from its arg (both fault suites):
    "deviceoff-1" a 1 s power cut, "outage-30" a 30 s outage."""
    fault, length = arg.rsplit("-", 1)
    return fault, int(length)


def switch_offered(family: ModuleType, route: str, step: str, other: dict[str, str],
                   source: str | None = None) -> bool:
    """Whether Ctrl-C twice at `step` of `route` (SOURCE>TARGET), then a run to
    TARGET's other firmware (`other`, a suite's OTHER), can convert
    (cancel-switch), by the family's routes' own tables (`family`, a routes
    module): whether they have a route that writes from what the device runs
    then. Up to its POINT_OF_NO_RETURN, the start's firmware; past it, on a
    route through the installer (routes.through_installer), the installer,
    up to the route's first write of its own - one the route to the other
    firmware from the same start does not take; past that, TARGET's. A
    family may build no route from either (the ESP8266 none between Tasmota
    and ESPHome: MOVE_NOT_BUILT, which writes nothing); a device still on
    the firmware switched to (a move's start)
    is on it already. `source`: the routes' name for the start, where the suite's
    differs (the ESP8266's `unprobed`, a device on Sonoff's firmware). Where
    the routes have no such route or step (a suite's own start or step), as
    every suite had it: offered."""
    from tools.autoflash import routes
    start, target = route.split(">")
    if target not in other:
        return False
    source, switched = source or start, other[target]

    def writes(firmware: str, start: str) -> list[str]:
        try:
            return [name for name, _, _ in family.steps_for(firmware, start) if name in family.DESTRUCTIVE_STEPS]
        except ValueError:
            return []

    try:
        names = [name for name, _, _ in family.steps_for(target, source)]
    except ValueError:
        return True
    if step not in names:
        return True
    at = names.index(step)
    own = [name for name in writes(target, source) if name not in writes(switched, source)]
    if own and at > names.index(own[0]):
        running = target
    elif (family.POINT_OF_NO_RETURN in names and at > names.index(family.POINT_OF_NO_RETURN)
          and routes.through_installer(target, source, family)):
        running = "installer"
    else:
        running = source
    # Still on the switched-to firmware (a move's start, before it writes): it ends there.
    return running == switched or bool(writes(switched, running))


def advised_to_switch(events: list[dict]) -> bool:
    """Whether a run's events (output.EVENTS) end with advice to switch the
    device off and on: since its last step began - as it stopped, not in a step
    it went on from - and not an ask to do it then, which it waited on."""
    began = max((at for at, item in enumerate(events) if item["event"] == "began"), default=-1)
    return any(item["event"] == "switch" and not item.get("now") for item in events[began + 1:])


def switches_asked(events: list[dict]) -> dict[str, int]:
    """How often a run's events (output.EVENTS) asked the person to switch the
    device off and on while it waited (output.asking_to_switch_now): during a
    conversion ("switch_now"), and a readout, which waits for a key once it is
    done ("readout_switch")."""
    def count(**fields: object) -> int:
        return sum(all(item.get(k) == v for k, v in fields.items()) for item in events)
    return {"switch_now": count(event="switch", now=True) - count(event="switch", now=True, key=True),
            "readout_switch": count(event="switch", now=True, key=True)}


# How long a person takes to switch the device off and on once a run asks
# (switches_asked): a conversion's ask they read, and get up for; a readout's
# says what to do and waits until it is done.
SWITCH_TAKES = {"switch_now": 30.0, "readout_switch": 5.0}
SWITCH_ASKED_BY = {"switch_now": "run", "readout_switch": "readout"}


class Switching:
    """Each fault suite's person switching the device off and on as a run asks
    it to (switches_asked), each ask once, SWITCH_TAKES after it: `switch` does
    it on the emulator, `say` writes it in the scenario's log, and `notes`
    counts it ("switched")."""

    def __init__(self, switch: Callable[[], object], say: Callable[[str], object], notes: dict):
        self.switch, self.say, self.notes = switch, say, notes
        self.acted: dict[object, dict[str, int]] = {}   # each run log's asks acted on, or there before

    def there_before(self, log: object, asked: dict[str, int]) -> None:
        """`log`'s asks so far are history, from before the person looked: never acted on."""
        self.acted[log] = {what: asked[what] for what in SWITCH_TAKES}

    def act(self, log: object, asked: dict[str, int], stop: threading.Event) -> None:
        """Switch the device off and on for each of `log`'s asks not yet acted on."""
        done = self.acted.setdefault(log, dict.fromkeys(SWITCH_TAKES, 0))
        for what, takes in SWITCH_TAKES.items():
            if asked[what] > done[what]:
                done[what] = asked[what]
                stop.wait(takes)
                if not stop.is_set():
                    self.switch()
                    self.say(f"PERSON: switched the device off and on, as the {SWITCH_ASKED_BY[what]} said")
                    self.notes["switched"] = self.notes.get("switched", 0) + 1


def waits(events: Iterable[dict], since: float) -> list[str]:
    """The explained waits (output.working's "wait" events) runs went through
    from `since` (seconds since the epoch) on, each once: which a scenario
    reached, kept in its notes, as a wait seldom met shows which do."""
    return sorted({str(item.get("wait")) for item in events
                   if item["event"] == "wait" and item.get("at", 0) >= since})


# What a run says of an error the tool did not see coming (runner.unexpected).
UNEXPECTED = "something unexpected went wrong"


def unexpected(logs: Iterable[str], outcomes: Iterable[dict]) -> bool:
    """Whether a run of this checkout's tool met an error it did not see
    coming - a bug, whatever the fault, though the next run may convert the
    device (FAIL-UNEXPECTED): said in its log (`logs`, the words of this
    checkout's runs), or its own outcome classing its stop a crash, as a run
    does whatever its words (fault_verdicts.run_outcomes). A run the suite
    killed, as its crash fault does, says neither."""
    return (any(UNEXPECTED in text for text in logs)
            or any((said.get("stopped") or {}).get("error") == "crash" for said in outcomes))


# The report's Checks answer as each run's outcome has it (report_data.checks_word),
# and as the run log's report says it.
SAID = {"passed": "Pass", "failed": "Fail", "not-run": "Not run"}


def checks_problem(log: str, firmware: str, meter: str | None = None, outcome: dict | None = None,
                   miss: str | None = None) -> str | None:
    """What the end-of-run checks of the last run in `log` said, when they did
    not pass for a device on `firmware`: "Checks passed: Fail; Relay: did not
    switch". None when they passed, or the run gave no report (a device already
    on the firmware asked for has nothing to check). `meter`: what the check
    must also find of the emulated device's meter (meter_demand), where it
    reads one.

    Read from the run's own outcome (`outcome`, its last line of
    fault_verdicts.run_outcomes, which a run that reported wrote as it did),
    as the run judged its checks; from the report's words in the log only for
    a run that kept no checks there - an earlier release's - and for the
    meter's line, where an earlier release kept none. `miss`: a line said
    on a line of its own after the meter's failure alone (known_miss)."""
    run = last_run(log)
    checks = (outcome or {}).get("checks")
    lines = POWER_METER.findall(run)
    if isinstance(checks, dict) and unattended_run.LOGGED_RESULT.search(run):
        answer = SAID.get(checks.get("answer"), str(checks.get("answer")))
        relay, confirms = checks.get("relay"), bool(checks.get("meter_confirms"))
        read = checks["meter"] if "meter" in checks else lines[-1] if lines else None
    else:
        answers = CHECKS_PASSED.findall(run)
        if not answers:
            return None
        relays = RELAY.findall(run)
        answer, relay = answers[-1], relays[-1] if relays else None
        confirms = bool(relay) and relay.lower() == report.METER_CONFIRMS
        read = lines[-1] if lines else None
    said = f"Relay: {relay or 'not said'}"
    if answer not in PASSING.get(firmware, {*PASSED, "Not run"}):
        return f"Checks passed: {answer}; {said}"
    # Checks never run (back on Sonoff's with no eWeLink device id kept)
    # never read the meter either: nothing of it to hold them to.
    if answer == "Not run":
        return None
    # A device that drives a motor is not switched (report.check_motor), so
    # its meter has no switch to show.
    if meter is None or (relay or "").lower() == report.MOTOR_MODE:
        return None
    said += f"; Power meter: {read or 'not said'}" + (f"\n    {miss}" if miss else "")
    if meter == CONFIRMS and not confirms:
        return f"the meter did not confirm the switch; {said}"
    if meter == READS and not has_readings(read):
        return f"the meter had no readings; {said}"
    return None


# An emulated device's TLS handshakes with the stub against the 20 s Sonoff's
# S61 firmware gives its websocket to connect, handshake included (its connect
# timer, 20,000 ms): past HANDSHAKE_WARN, 60 % of it, the notes say so; past
# HANDSHAKE_FAIL, 80 %, the run fails (FAIL-HANDSHAKE-SLOW), naming the margin
# a device that never comes online would otherwise leave unsaid. 60 % leaves
# room for a loaded host; 80 % too little for the next slowdown to keep the
# connection inside the 20 s. In the device's own time (the stub's log,
# handshake_log.HANDSHAKE), and by its shortest finished handshake in the run:
# the emulated CPU's speed slows every one alike, where a fault (an outage,
# packets dropped, the device switched off) slows only those it falls on.
# Where none finished, by its shortest ended one (handshake_margin).
HANDSHAKE_WARN, HANDSHAKE_FAIL = 12.0, 16.0
HANDSHAKE_SLOW = "FAIL-HANDSHAKE-SLOW"
# The device's own requests in a stub's log: its dispatch, which the tool
# never asks, so its address is the device's. The S61 GETs it, an ESP8266
# POSTs it.
DISPATCHED = re.compile(r"^\S+ (?P<peer>[\d.]+):\d+ -> (?:GET|POST) /dispatch/device ", re.M)


def handshakes(stub_log: str) -> dict | None:
    """The emulated device's TLS handshakes in a stub's log (`stub_log`, a
    scenario's): how many finished and ended, the shortest and longest of the
    finished ones timed by the device's clock, the shortest of those it ended
    unfinished (`shortest_ended`), how many of those past HANDSHAKE_FAIL
    (`slow_ended`, the longest `slowest_ended`), and `wall`, how many were
    timed by the wall's clock instead (the stub could not read the
    device's): those are noted but never judged, the wall's seconds on a
    loaded host being longer than the device's. None for none finished or
    ended. The device is whatever asked for its dispatch."""
    device = set(DISPATCHED.findall(stub_log))
    said = [found for found in handshake_log.HANDSHAKE_LINE.finditer(stub_log) if found["peer"] in device]
    if not said:
        return None
    timed = [found for found in said if found["clock"] == "device"]
    finished = [float(found["seconds"]) for found in timed if not found["ended"]]
    ended = [float(found["seconds"]) for found in timed if found["ended"]]
    slow_ended = [seconds for seconds in ended if seconds >= HANDSHAKE_FAIL]
    seen = {"finished": sum(1 for found in said if not found["ended"]),
            "ended": sum(1 for found in said if found["ended"]),
            "clock": "device" if len(timed) == len(said) else "wall"}
    if finished:
        seen.update(shortest=min(finished), longest=max(finished))
    if ended:
        seen.update(shortest_ended=min(ended))
    if slow_ended:
        seen.update(slow_ended=len(slow_ended), slowest_ended=max(slow_ended))
    if len(timed) < len(said):
        seen["wall"] = len(said) - len(timed)
    return seen


# The faults that hold up the device's network while it stays on, so can
# stall a handshake until the stub gives up on it (stub_server.REQUEST_TIMEOUT,
# longer than HANDSHAKE_FAIL): a handshake they ended says nothing of the CPU.
# A power cut is not one: the device's time starts again with it, so the stub
# times a handshake it cut by the wall's clock (stub_server.handshake_said),
# never judged.
NETWORK_STALLS = frozenset({"outage", "weak", "corrupt"})


def network_stall(fault: str, arg: object) -> str | None:
    """The scenario's fault (`fault`, `arg`) where it is one that holds up the
    network (NETWORK_STALLS), a double's by its fault each time; else None."""
    if fault == "double":
        fault = doubled(str(arg))[0]
    return fault if fault in NETWORK_STALLS else None


def handshake_margin(seen: dict | None, stall: str | None = None) -> tuple[str | None, str | None]:
    """What `seen` (handshakes) says of the margin: a warning, a failure, each
    None where there is none. By the quickest finished handshake: a warning
    past HANDSHAKE_WARN, a failure past HANDSHAKE_FAIL. Where none finished,
    every ended one past HANDSHAKE_FAIL is a failure (the device never came
    online, and a CPU too slow is why) - but a warning where `stall`, the
    scenario's fault that holds up the network (network_stall), could have
    ended them instead. A handshake ended past HANDSHAKE_FAIL is otherwise a
    warning. Only the device's own clock judges."""
    seen = seen or {}
    shortest, slow = seen.get("shortest"), seen.get("slow_ended")
    ended = (f"{slow} TLS handshake{'s' * (slow > 1)} ended after {seen['slowest_ended']:.1f} s at most of the "
             f"device's time, of the 20 s Sonoff's firmware allows") if slow else None
    if shortest is None:
        if not ended or seen["shortest_ended"] < HANDSHAKE_FAIL:
            return ended, None
        if stall:
            return f"{ended}: the scenario's {stall} could have ended them, so no CPU is blamed", None
        return None, ended
    if shortest <= HANDSHAKE_WARN:
        return ended, None
    said = (f"the device's quickest TLS handshake took {shortest:.1f} s of the device's time, "
            f"of the 20 s Sonoff's firmware allows")
    if shortest <= HANDSHAKE_FAIL:
        return "; ".join(filter(None, (said, ended))), None
    return ended, said


def handshake_wall_note(seen: dict | None) -> str | None:
    """A note of the handshakes `seen` (handshakes) could only time by the
    wall's clock and left out of the verdict; None for none."""
    wall = (seen or {}).get("wall")
    return (f"{wall} handshake{'s' * (wall > 1)} timed by the wall's clock (the device's time could not be read), "
            f"left out of the verdict") if wall else None


# How each suite's log of a scenario (its tool.log) starts each run of the
# tool in it: a line of this, then the words that ran it.
RUN_MARK = "--- "
# A run's result as its report gives it (report.run_result): the line the
# harness prints from the run's own log (unattended_run.logged_result), as the
# screen says it above the report instead; an earlier release's report has it
# on the screen too.
REPORT_RESULT = re.compile(r"Result:\s+(\S.*?)(?:\s{2,}|$)", re.M)
# What a run says, with no report, of a device already on the firmware asked for.
NOTHING_TO_CONVERT = "there is nothing to convert"
# What the run carrying on one stopped by its window being closed says of it
# (cli.py's note on a run stopped with a step still to do).
WINDOW_CLOSED = "when its window was closed"
# What a run that has done its last step says, above its report (runner.py).
RUN_DONE = re.compile(r"\b(?:Conversion|Update) complete!")


def window_note_missing(texts: list[str]) -> bool:
    """hangup: whether the runs after the window was closed (`texts`, each
    run's words, oldest first) never said why the last one stopped
    (FAIL-NO-NOTE). Not where it closed once the run had ended - after
    "Update complete!", say: the tool says it only of a run with a step
    still to do, and the last run, finding nothing to convert, carried
    nothing on. Only where the run before it shows it had ended, though: a
    run stopped part way, then taken for nothing to convert, has dropped
    what it had still to do, and says nothing of it either."""
    if len(texts) > 1 and NOTHING_TO_CONVERT in re.sub(r"\s+", " ", texts[-1]) and ended(texts[-2]):
        return False
    return WINDOW_CLOSED not in re.sub(r"\s+", " ", "".join(texts))


def ended(text: str) -> bool:
    """Whether a run (`text`, its words) ended before it was stopped: it said
    it was done ("Update complete!") or its report said Converted."""
    clean = re.sub(r"\x1b\[[0-9;]*m", "", text)
    found = REPORT_RESULT.findall(clean)
    return RUN_DONE.search(clean) is not None or bool(found) and converted(found[-1].strip())


def run_result(log: str) -> str:
    """How the last run in a suite's log of a scenario (`log`, its runs each
    after a RUN_MARK line) ended, as its report said it, the screen and the
    harness's lines after it included: "Converted", "Converted (updated)" for
    an update, "Converted (already: nothing to convert)" for a device already
    on the firmware asked for, the result a run that stopped gave, or "no
    report" and where it stopped.

    Both suites judge a device converted by this (converted), as a person
    would by the run's own word, not by the steps its record has done: the run
    says Converted only once every step of its route is, so the suite need not
    know the route's steps, nor put together the records of runs that each did
    some of them (a run started anew part way, one switched to the other
    firmware, an update's), nor tell what an earlier release recorded; and a
    run that found nothing to convert says so. Where the device ended is
    judged apart, by asking it (its firmware's release, its name)."""
    clean = re.sub(r"\x1b\[[0-9;]*m", "", log.split(RUN_MARK)[-1])
    if NOTHING_TO_CONVERT in clean:
        return "Converted (already: nothing to convert)"
    found = REPORT_RESULT.findall(clean)
    if found and found[-1].strip() == "Updated":
        return "Converted (updated)"   # an update's report says so, and it counts the same
    if found:
        return found[-1].strip()
    why = why_no_report(clean)
    return f"no report ({why})" if why else "no report"


def converted(result: str) -> bool:
    """Whether a run's result (run_result, or a report's Result) says the
    device was converted - or put back on the firmware it came from, where
    Sonoff's could not be put together (report.run_result's "put back on"):
    a run that ends there is done too, the firmware it ends on held to the
    scenario's as any."""
    return result.startswith(("Converted", "Put back on"))


def why_no_report(screen: str) -> str:
    """Where a run that wrote no report stopped, and what it said there: a stage
    stopped at a question an unattended run cannot answer says so only on screen."""
    code = re.findall(r"Exit code (-?\d+)", screen)
    stops = list(re.finditer(r"^ *Stage +(\d+)(?: of \d+)? - (.+?) +- Stopped *$", screen, re.M))
    if not stops:
        return f"exit {code[-1]}" if code else ""
    stop = stops[-1]
    before = screen[:stop.start()]
    began = list(re.finditer(rf"^ *Stage +{stop[1]}(?: of \d+)? - .+- Underway.*$", before, re.M))
    said = before[began[-1].end():] if began else ""
    lines = [line.strip(" -!") for line in said.splitlines()
             if line.strip() and not re.match(r" *\d+\. ", line) and "unattended run cannot" not in line]
    detail = " ".join(lines)
    detail = detail if len(detail) <= 200 else detail[:197] + "..."
    return (f"stopped at stage {stop[1]}, {stop[2]}" + (f": {detail}" if detail else "")
            + (f"; exit {code[-1]}" if code else ""))


# What a readout keeps (docs/readouts.md, "What is in one"), by chip family:
# each .bin in it xz-compressed, and the firmware eWeLink offers under offered/.
READOUT_FILES = {"espressif": ("manifest.json", "flash.bin.xz", "efuse.bin.xz", "info.txt", "report.json"),
                 "beken": ("manifest.json", "flash.bin.xz", "info.txt"),
                 "esp8266": ("manifest.json", "flash.bin.xz", "info.txt")}
# The flash of every device each family's emulator runs, 4 MB; an ESP8266's is
# its layout's (whole_flash).
WHOLE_FLASH = {"espressif": 0x400000, "beken": 0x400000}
# The families whose readout checks the flash read against the device's own
# hash of it (readout_device.Read.matches_device): an ESP32's bridge and an
# ESP8266's installer give one; OpenBeken gives none.
CHECKS_OWN_HASH = ("espressif", "esp8266")


def readout_files(data: bytes) -> dict[str, bytes]:
    """Each file a readout.tar holds, by name, in its order; tarfile.TarError
    or OSError where it is not a tar."""
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        return {member.name: tar.extractfile(member).read() for member in tar.getmembers() if member.isfile()}


def readout_flash(files: dict[str, bytes]) -> bytes:
    """The flash a readout keeps, of its files (readout_files): its
    flash.bin.xz, decompressed. KeyError where it has none, lzma.LZMAError
    where that is not xz."""
    return lzma.decompress(files["flash.bin.xz"])


def whole_flash(family: str, layout: str | None) -> int:
    """The size of a `family` device's whole flash, its readout's manifest
    naming its `layout`: an ESP8266's by that (images.LAYOUTS), 0 for one
    the tool has none of; any other's its family's (WHOLE_FLASH)."""
    if family == "esp8266":
        return images.LAYOUTS[layout].size if layout in images.LAYOUTS else 0
    return WHOLE_FLASH[family]


def readout_problems(data: bytes, family: str) -> list[str]:
    """What a readout.tar lacks of a whole readout of a `family` device, as
    docs/readouts.md lists it, unsent from an unattended run: [] for none."""
    try:
        files = readout_files(data)
    except (tarfile.TarError, OSError) as exc:
        return [f"not a tar: {exc}"]
    problems = [f"no {name}" for name in READOUT_FILES[family] if name not in files]
    if list(files)[:1] != ["manifest.json"]:
        problems.append("manifest.json is not first")
    try:
        manifest = json.loads(files.get("manifest.json") or b"")
    except ValueError:
        return problems + ["manifest.json is not JSON"]
    # The firmware eWeLink offers: each file under offered/, or where the API
    # asked for links, named in the manifest by its link, or as held already.
    named = [item for item in manifest.get("offered") or [] if isinstance(item, dict)]
    if not any(name.startswith("offered/") for name in files) \
            and not any(item.get("link") or item.get("held") for item in named):
        problems.append("no offered firmware")
    problems += [f"{item['file']} named, not in it" for item in named if item.get("file") and item["file"] not in files]
    if manifest.get("read") is not True:
        problems.append("the manifest says the memory was not read")
    if "contact" in manifest:
        problems.append("a contact in it, from an unattended run")
    flash = manifest.get("flash") or {}
    if family in CHECKS_OWN_HASH and flash.get("matches_device") is not True:
        problems.append("the flash read does not match the device's own hash")
    try:
        size = len(readout_flash(files)) if "flash.bin.xz" in files else None
    except lzma.LZMAError:
        return problems + ["flash.bin.xz is not xz"]
    whole = whole_flash(family, manifest.get("layout"))
    if size is not None and (size != whole or flash.get("size") != size):
        problems.append(f"flash.bin is {size:,} bytes, the manifest says {flash.get('size')}: "
                        f"not the whole {whole:,}")
    return problems



# A line of the API's requests.log (website/api/local.mjs): when, the method,
# the path, the body's length, and the answer's status and body.
API_REQUEST = re.compile(r"^\S+ (\w+) (\S+) \d+ -> (\d+) (.*)$")
# What the readout of every device says as it starts on each one (readout.py).
READING_OUT = re.compile(r"Reading out (.*) \((\d+) of (\d+)\)\.\.\.")


def api_asks(requests: str) -> tuple[list[list], list[tuple[int, str]]]:
    """The API's requests.log as the tool's readouts made it: a /wanted for
    each device, then each /readout of it sent, a 429 sent again. Each
    device's [wanted, why not, [(status, id) of each send]] - wanted as the
    tool takes it: one it could not read goes ahead - and the sends no
    /wanted came before."""
    asks: list[list] = []
    unasked: list[tuple[int, str]] = []
    for line in requests.splitlines():
        found = API_REQUEST.match(line)
        if not found:
            continue
        _, path, status, body = found.groups()
        try:
            answer = json.loads(body)
        except ValueError:
            answer = {}
        answer = answer if isinstance(answer, dict) else {}
        if path == "/v1/wanted":
            asks.append([not (status == "200" and answer.get("wanted") is False), str(answer.get("why") or ""), []])
        elif path == "/v1/readout":
            (asks[-1][2] if asks else unasked).append((int(status), str(answer.get("id") or "")))
    return asks, unasked


def readout_api_problems(run: str, finished: bool, api: Path, account: int, device: str, family: str,
                         kept: Iterable[str] = (), runs: str | None = None) -> tuple[list[tuple[str, str]], dict]:
    """What one run of a readout sent to the API beside the emulator did
    wrong, from its log (`run`), whether it finished, and what the API was
    asked and kept (`api`, its folder): [(verdict, why)], [] for nothing; and
    a summary. A readout of every device (readout --all) says each device's
    name as it starts on it; one of the device alone does not. `account` is
    how many devices the account holds - or, of the device alone, how many
    times it was read out in the sitting ("What next": read out another), `device` the emulated device's
    product model, of chip family `family`; `kept` the readouts the run kept
    unsent; `runs`, for a device on another firmware than Sonoff's (detect.NAMES'
    key), whose readout is its first stage alone (first_stage_problems). Judged by the API's own answers, never its rules: every device
    asked /wanted once, all of them in a finished run (FAIL-NOT-ASKED); every
    one wanted sent until taken - 201, after nothing but 429s - but the one a
    stopped run stopped on (FAIL-NOT-SENT); none not wanted sent
    (FAIL-SENT-UNWANTED); each taken in the API's store (FAIL-NOT-STORED),
    the emulated device's whole (FAIL-READOUT); and none kept unsent
    (FAIL-KEPT-UNSENT)."""
    problems = []
    devices = [(who, int(total)) for who, _, total in READING_OUT.findall(run)]
    every = bool(devices)
    if not every:
        devices = [(f"the device ({device})", account)] * account
    requests = api / "requests.log"
    asks, unasked = api_asks(requests.read_text(encoding="utf-8", errors="replace") if requests.exists() else "")
    if finished and (len(devices) != account or any(total != account for _, total in devices)):
        problems.append(("FAIL-NOT-ASKED", f"{len(devices)} devices read out, of the account's {account}"))
    if len(asks) != len(devices) and (finished or len(asks) != len(devices) - 1):
        problems.append(("FAIL-NOT-ASKED", f"{len(asks)} asked /wanted, of {len(devices)} devices read out"))
    stored = sorted(path.name for path in api.glob("readouts__*.tar")) if api.is_dir() else []
    whole = False
    for number, (wanted, why, sent) in enumerate(asks):
        who = devices[number][0] if number < len(devices) else f"device {number + 1}"
        statuses = [status for status, _ in sent]
        if not wanted:
            if sent:
                problems.append(("FAIL-SENT-UNWANTED", f"{who}: not wanted ({why}), sent all the same"))
            continue
        if not sent:
            if finished or number != len(asks) - 1:   # else the device the run stopped on
                problems.append(("FAIL-NOT-SENT", f"{who}: wanted, never sent"))
            continue
        if statuses[-1] != 201 or any(status != 429 for status in statuses[:-1]):
            problems.append(("FAIL-NOT-SENT", f"{who}: wanted, answered {', '.join(map(str, statuses))}"))
            continue
        # The API's id is <day>-<the readout's SHA-256, its first 12 digits>;
        # its key readouts/<day>/<the first 24>.tar.
        day, _, digest = sent[-1][1].rpartition("-")
        kept_as = [name for name in stored if day and digest and name.startswith(f"readouts__{day}__{digest}")]
        if not kept_as:
            problems.append(("FAIL-NOT-STORED", f"{who}: taken as {sent[-1][1]!r}, not in the API's store"))
        elif not every or who.endswith(f"({device})"):
            whole = True
            data = (api / kept_as[0]).read_bytes()
            missing = first_stage_problems(data, runs) if runs else readout_problems(data, family)
            if missing:
                problems.append(("FAIL-READOUT", f"{who}: {'; '.join(missing)}"))
    if unasked:
        problems.append(("FAIL-SENT-UNWANTED", f"{len(unasked)} sent before any /wanted"))
    problems += [("FAIL-KEPT-UNSENT", f"{name} kept unsent, though the API was there") for name in kept]
    summary = {"devices": len(devices), "asked": len(asks), "wanted": sum(1 for ask in asks if ask[0]),
               "taken": sum(1 for ask in asks if ask[2] and ask[2][-1][0] == 201),
               "429": sum(1 for ask in asks for status, _ in ask[2] if status == 429), "device_whole": whole}
    return problems, summary


def own_offer_problems(api: Path, product: str) -> list[tuple[str, str]]:
    """What the API beside the emulator (`api`, its folder) made of a readout
    of the `product` device sent after the offer of it the run sent beside it,
    the API taking links (the attended suite's `api_links`), from its own
    answers and store: an offer sent and taken, and in the store; each file
    it and the readout name fetched on first sight, with no approval or night
    between, and held as the file its SHA-256 names (FAIL-OFFER); and the
    readout, after its sender's own offer, wanted (FAIL-NOT-WANTED), as the
    API's THEIRS once refused it. An offer sent only after the readout asked
    /v1/wanted - the run outran the sender beside it - has not tried the case:
    NOT-FIRED, as a fault suite's fault that never happened, the offer's own
    checks left out. That the readout was then taken whole is
    readout_api_problems'. [] for nothing wrong."""
    requests = api / "requests.log"
    asked = [found.groups() for line in (requests.read_text(encoding="utf-8", errors="replace")
                                         if requests.exists() else "").splitlines()
             if (found := API_REQUEST.match(line))]

    def answer_of(body: str) -> dict:
        try:
            said = json.loads(body)
        except ValueError:
            return {}
        return said if isinstance(said, dict) else {}
    offered = [(at, answer_of(body)) for at, (_, path, _, body) in enumerate(asked) if path == "/v1/offers"]
    # The question whether to send links is an /offers with none in it, answered with none.
    sent = [(at, said) for at, said in offered if said.get("offers")]
    taken = [at for at, said in sent
             if any(isinstance(item, dict) and item.get("result") == "taken" for item in said["offers"])]
    wanted = [(at, status, body) for at, (_, path, status, body) in enumerate(asked) if path == "/v1/wanted"]
    problems = []
    # The offer that counts: the first taken, else the first sent.
    first = taken[0] if taken else sent[0][0] if sent else None
    fired = not (wanted and first is not None and first > wanted[0][0])
    if not sent:
        problems.append(("FAIL-OFFER", "none sent to /v1/offers"))
    elif not fired:
        problems.append(("NOT-FIRED", "the offer was sent only after the readout asked /v1/wanted: "
                                      "the case is not tried"))
    elif not taken:
        problems.append(("FAIL-OFFER", f"none taken: /v1/offers answered {json.dumps(sent[-1][1])[:120]}"))
    if wanted:
        _, status, body = wanted[0]
        if status != "200" or answer_of(body).get("wanted") is not True:
            problems.append(("FAIL-NOT-WANTED", f"after its own offer, /v1/wanted answered {status} {body[:120]}"))
    # Each offer kept as a first stage's manifest alone, beside what the store says of it (.meta.json).
    stored = sorted(path for path in api.glob("readouts__*.json") if not path.name.endswith(".meta.json"))
    offers = [manifest for manifest in (answer_of(path.read_text(encoding="utf-8", errors="replace"))
                                        for path in stored)
              if fired and manifest.get("read") is False
              and str(manifest.get("model") or "").upper() == product.upper()]
    if fired and taken and not offers:
        problems.append(("FAIL-OFFER", f"taken, but no offer of {product} in the API's store"))
    shas = {str(item.get("sha256")) for manifest in offers for item in manifest.get("offered") or []
            if isinstance(item, dict)}
    if offers and not shas:
        problems.append(("FAIL-OFFER", "the offer named no file: the stub offered the device nothing"))
    for path in sorted(api.glob("readouts__*.tar")) if api.is_dir() else []:
        shas |= {str(item.get("sha256")) for item in readout_manifest(path.read_bytes()).get("offered") or []
                 if isinstance(item, dict)}
    for sha in sorted(shas):
        held = api / f"readouts__firmware__{sha}"
        if not held.is_file():
            problems.append(("FAIL-OFFER", f"{sha[:12]}... not fetched: not held in the API's store"))
        elif hashlib.sha256(held.read_bytes()).hexdigest() != sha:
            problems.append(("FAIL-OFFER", f"{sha[:12]}... held, but not the file its SHA-256 names"))
    return problems


def readout_manifest(data: bytes) -> dict:
    """A readout.tar's manifest.json, {} where it has none to read."""
    try:
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            member = tar.extractfile("manifest.json")
            manifest = json.loads(member.read()) if member else {}
    except (tarfile.TarError, OSError, KeyError, ValueError):
        return {}
    return manifest if isinstance(manifest, dict) else {}


def first_stage_problems(data: bytes, runs: str) -> list[str]:
    """What a readout.tar lacks of the first stage alone of a device that runs
    `runs` now (detect.NAMES' key) - the firmware eWeLink offers it, its
    memory not read - unsent from an unattended run: [] for none."""
    try:
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            files = {member.name: tar.extractfile(member).read() for member in tar.getmembers() if member.isfile()}
    except (tarfile.TarError, OSError) as exc:
        return [f"not a tar: {exc}"]
    if list(files)[:1] != ["manifest.json"]:
        return ["manifest.json is not first"]
    problems = [] if any(name.startswith("offered/") for name in files) else ["no offered firmware"]
    problems += [f"{name} in it, from a device not on Sonoff's firmware" for name in files
                 if name != "manifest.json" and not name.startswith("offered/")]
    try:
        manifest = json.loads(files["manifest.json"])
    except ValueError:
        return problems + ["manifest.json is not JSON"]
    if manifest.get("read") is not False:
        problems.append("the manifest does not say the memory was not read")
    if manifest.get("runs") != runs:
        problems.append(f"the manifest says it runs {manifest.get('runs')}, not {runs}")
    if "contact" in manifest:
        problems.append("a contact in it, from an unattended run")
    return problems


# As tools/repo/unattended_run.py prints the screen a run ended on, in the
# output the fault suites keep of each run.
SCREEN = re.compile(r"^The screen at the end of the run \(\d+x\d+\):\n=+\n(?P<screen>.*?)^=+$", re.M | re.S)


def screen_problems(output: str) -> list[str]:
    """What is wrong with the screen each run in `output` - every recorded
    run of a scenario, as its log keeps them - ended on, as every suite
    judges a screen (unattended_run.screen_problems): [] for nothing, or no
    screen. What a run put on the clipboard is not in its log: not judged."""
    plain = re.sub(r"\x1b\[[0-9;]*m", "", output)  # printed in colour unless NO_COLOR is set
    problems: list[str] = []
    for found in SCREEN.finditer(plain):
        problems += [problem for problem in unattended_run.screen_problems(found["screen"])
                     if problem not in problems]
    return problems


# Where a results row keeps its verdict: both suites' rows since 2026-11-19;
# the Beken suite's before then kept it as OLD_VERDICT, which is still read.
VERDICT = "verdict"
OLD_VERDICT = "result"


def verdict(row: dict) -> str:
    """A results row's verdict, however old the row: HARNESS-ERROR for one
    with none."""
    return row.get(VERDICT) or row.get(OLD_VERDICT) or "HARNESS-ERROR"


# The verdict of a scenario whose emulator was started again by anything but
# the suite: the router's DHCP record (dnsmasq.log, in the container's /run)
# went with it, so the names the device asked for are only partly known, and
# the fault may have met the restart. A batch runs it again.
EMULATOR_RESTARTED = "EMULATOR-RESTARTED"
# The same a second time in a row: more likely the emulator's own (a Beken
# device's supervisor crashing ends its container) than another stop from
# outside, and a batch that ran it again every time would never end. Done, as
# OOM-CAP-TOO-LOW is, and no verdict on the device.
EMULATOR_LOST_AGAIN = "EMULATOR-LOST-AGAIN"
# The verdict of a scenario whose emulator stopped by itself on the way
# (tools/repo/emulator_stops.py) and was started again, which its device and
# its run take for a power cut nobody made. The line it stopped with does not
# say whose doing it was: an access to no memory is as much what the emulator
# lacks as a fault of the firmware's, this project's image among them. So it
# is no failure of the tool's, and never done either, however often it comes: a
# batch runs it again and says the line each time, until its cause is found.
EMULATOR_STOPPED = "EMULATOR-STOPPED"

# The verdicts a batch takes as done, and does not run again: a pass, a
# packet to change in a step that moves no data and sent none that could be
# (NO-TRAFFIC), which a run again would find the same, and a device left
# unable to start by a cut its flash shows landed inside the bootloader's or
# the table's write (EXPECTED-BRICK); and an Espressif emulator killed for its
# memory cap a second time (OOM-CAP-TOO-LOW), which a batch would only run into
# its cap again: it waits for someone to raise the cap; and an emulator lost a
# second time in a row (EMULATOR-LOST-AGAIN, above), for the same reason.
DONE = frozenset({"PASS", "NO-TRAFFIC", "EXPECTED-BRICK", "OOM-CAP-TOO-LOW", EMULATOR_LOST_AGAIN})
# A row's mark that its fault was brought at a point of its run
# (tools/repo/fault_points.py): a row without, from before, had it timed by a
# share of the step's usual length, and is not taken as done (done).
POINTS = "points"


def done(row: dict) -> bool:
    """Whether a batch takes a results row's scenario as done (DONE), its
    fault brought at its point (POINTS) - but for an emulator lost twice, which
    is done by itself: no fault was brought, and none is to be."""
    return verdict(row) in DONE and (bool(row.get(POINTS)) or verdict(row) == EMULATOR_LOST_AGAIN)


def lost_last_time(results: Path, scenario_id: str) -> bool:
    """Whether the scenario's newest result in `results` is EMULATOR-RESTARTED:
    its emulator was lost the last time too (restarted_verdict's `again`)."""
    row = latest(results).get(scenario_id)
    return row is not None and verdict(row) == EMULATOR_RESTARTED


# How many retired scenarios a batch names, before it says how many more.
LOST_AGAIN_NAMED = 8


def lost_again_line(results: Path, wanted: Iterable[str]) -> str | None:
    """A line naming the scenarios of `wanted` that `results` has retired as
    EMULATOR-LOST-AGAIN (done, so a batch does not run them) and how to run
    them again - delete their rows from the file - or None where there are
    none. Both suites alike, so a batch never skips a scenario unsaid."""
    latest_rows = latest(results)
    retired = [i for i in wanted if i in latest_rows and verdict(latest_rows[i]) == EMULATOR_LOST_AGAIN]
    if not retired:
        return None
    named = ", ".join(retired[:LOST_AGAIN_NAMED])
    more = len(retired) - LOST_AGAIN_NAMED
    return (f"batch: {len(retired)} scenario(s) retired as {EMULATOR_LOST_AGAIN}, not run again: {named}"
            f"{f' and {more} more' if more > 0 else ''}. Find why their emulator was lost, then delete their "
            f"rows from {results} to run them again.")


def say_lost_again(results: Path, wanted: Iterable[str]) -> None:
    """lost_again_line() printed, once, as a batch starts."""
    if line := lost_again_line(results, wanted):
        print(line)


def restarted_verdict(starts: emulator_harness.EmulatorStarts, ended: str, notes: dict, again: bool,
                      own_error: bool = False) -> str:
    """A scenario's verdict, by both suites alike, given what `starts` (an
    EmulatorStarts already looked at, seen(), and its router's log read: this
    does no I/O) says of its emulator; `ended` is the verdict its runs came
    to, `own_error` that it ended on an error that is not Docker's (the
    suite's own bug). What it finds goes in `notes`, with `ended` as
    verdict_before_restart. A memory-cap kill (OOM-KILLED, the Espressif
    suite's) is judged before this, as it restarts QEMU too. In this order:
    - `own_error` with no emulator ever up: `ended` stands, that bug's
      verdict, whatever else was seen; Docker not answering the look at the
      end is only noted (`emulator_end_unseen`);
    - HARNESS-ERROR where a stop of the suite's own was not confirmed
      (`emulator_stop_unconfirmed`, stopped_by_suite): the emulator may be
      gone, or never have come up, because of it, so this comes before all
      that reads that;
    - HARNESS-ERROR where no container ever came up (`emulator_never_up`): a
      scenario that tested nothing - where the look at the end was answered,
      else nothing is known (`emulator_end_unseen`, below). A run that was to
      start the emulator and started none is this: its tool refusing and its
      start failing are not told apart;
    - HARNESS-ERROR where a start the suite said it was making (starting())
      was never seen (`emulator_start_unseen`), or its tool refused before
      its own stop, the container standing as it was
      (`emulator_run_never_started`): the harness's failure, never taken for
      a restart from outside, which would be EMULATOR-RESTARTED and the next
      time EMULATOR-LOST-AGAIN, done and never run again;
    - EMULATOR-RESTARTED where anything but the suite started the emulator
      again or it is gone (`emulator_restarted`); EMULATOR-LOST-AGAIN where
      `again`, it was the last time too;
    - HARNESS-ERROR where the router's log could not be read
      (`dhcp_log_unread`: no empty record to judge names on), the poll that
      watched a run died (`emulator_watch_failed`: restarts in it unknown),
      or Docker did not answer the look at the end (`emulator_end_unseen`:
      whether the emulator is as it was is unknown);
    - else `ended`."""
    if own_error and not starts.ever_up:
        if starts.end_unseen:
            notes["emulator_end_unseen"] = True
        return ended
    for failed, note in ((starts.stop_unconfirmed, "emulator_stop_unconfirmed"),
                         (not starts.ever_up and not starts.end_unseen, "emulator_never_up"),
                         (starts.start_unseen, "emulator_start_unseen"),
                         (starts.run_never_started, "emulator_run_never_started")):
        if failed:
            notes[note] = True
            notes["verdict_before_restart"] = ended
            return "HARNESS-ERROR"
    if starts.outside:
        notes["emulator_restarted"] = True
        notes["verdict_before_restart"] = ended
        return EMULATOR_LOST_AGAIN if again else EMULATOR_RESTARTED
    if starts.log_unread or starts.watch_failed or starts.end_unseen:
        if starts.log_unread:
            notes["dhcp_log_unread"] = True
        if starts.watch_failed:
            notes["emulator_watch_failed"] = repr(starts.watch_failed)
        if starts.end_unseen:
            notes["emulator_end_unseen"] = True
        notes["verdict_before_restart"] = ended
        return "HARNESS-ERROR"
    return ended


def stopped_verdict(ended: str, stops: Collection[str], notes: dict) -> str:
    """A scenario's verdict, by every suite alike, given why its emulator
    stopped by itself each time it did (`stops`, emulator_stops.unplanned),
    kept in `notes`: EMULATOR-STOPPED, with `ended`, the verdict its runs came
    to, as verdict_before_stop. A verdict never accepted stands
    (NEVER_ACCEPTED), and so does one that says the harness failed besides
    (HARNESS_FAILED): neither is a pass, and each says more."""
    if not stops:
        return ended
    notes["emulator_stops"] = list(stops)
    if verdict_in(ended, NEVER_ACCEPTED | HARNESS_FAILED):
        return ended
    notes["verdict_before_stop"] = ended
    return EMULATOR_STOPPED


def judged_after_restarts(starts: emulator_harness.EmulatorStarts, scenario_id: str, ended: str, notes: dict,
                          results: Path, own_error: bool = False, stops: Collection[str] = ()) -> tuple[str, str]:
    """A scenario's verdict (restarted_verdict, then stopped_verdict of its
    emulator's own `stops`) and the router's log to keep with it, however the scenario ended - its runs coming to `ended`, or an
    error, or not being ready - by both suites alike: the log read once, whole,
    before anything is decided of it, the emulator looked at last. `own_error`
    as in restarted_verdict."""
    dhcp = starts.dhcp_log()
    starts.seen()
    verdict = restarted_verdict(starts, ended, notes, lost_last_time(results, scenario_id), own_error)
    return stopped_verdict(verdict, stops, notes), dhcp


def fault_stats(folder: Path, *, family: str, device: str, sc: dict, row: dict, started: float, captures: Path,
                cloud: str, workers: int | None, rerun: bool) -> None:
    """The emulator stats of a scenario that has its row, by both suites alike:
    its runs' outcomes read from `captures`, its error and whether memory
    starved it as its row has them. Said where they cannot be made, never in
    the way of the next scenario."""
    notes = row.get("notes", {})
    emulator_harness.cleaned_up(print, lambda: emulator_stats.fault_run(
        folder, family=family, device=device, scenario=sc, verdict=row["verdict"], tries=row.get("runs"),
        seconds=round(time.time() - started), cloud=cloud, workers=workers, rerun=rerun,
        outcomes=run_outcomes(captures, started), error=row.get("error") or notes.get("error"),
        starved=notes.get("memory", {}).get("starved")))


def judged_error(starts: emulator_harness.EmulatorStarts, scenario_id: str, error: BaseException, notes: dict,
                 results: Path, as_verdict: str, stops: Collection[str] = ()) -> str:
    """The verdict of a scenario that raised `error` (called in the except): the
    suite's `as_verdict` - or HARNESS-ERROR where Docker would not say (DockerSilent,
    or a `docker` call of the suite's own that timed out) - judged as any scenario
    is (judged_after_restarts), with the error and its trace in `notes`: its
    emulator started again, never up, or stopped by itself (`stops`) is what
    ended it. By both suites' catch-alls alike."""
    _noted(error, notes)
    silent = emulator_harness.docker_failure(error)
    if later := getattr(error, "helper_later_error", None):   # a helper's Docker failure after its first error
        notes.setdefault("helper_later_error", later)
    if silent:
        notes["docker_failure"] = True
    return judged_after_restarts(starts, scenario_id, "HARNESS-ERROR" if silent else as_verdict, notes, results,
                                 own_error=not silent, stops=stops)[0]


def lost_verdict(error: emulator_harness.EmulatorLost, notes: dict) -> str:
    """The verdict a scenario ended before a run at its emulator lost from
    outside (EmulatorStarts.before_run raised `error`, called in the except)
    goes on to its end with, by both suites alike: HARNESS-ERROR, no bug of the
    suite's, with the error and its trace in `notes`. Its end judges it as any
    scenario's (judged_after_restarts: EMULATOR-RESTARTED, or EMULATOR-LOST-AGAIN)
    and keeps its logs, which say why the emulator was lost."""
    _noted(error, notes)
    return "HARNESS-ERROR"


def _noted(error: BaseException, notes: dict) -> None:
    """`error` and its trace kept in a scenario's `notes` (called in the except)."""
    notes.setdefault("error", repr(error))
    notes.setdefault("trace", traceback.format_exc())


@contextlib.contextmanager
def admitted(crew, family: str, instance: int, chip: str, scenario_id: str, lock: threading.Lock,
             write: Callable[[dict], object]) -> Iterator[object | None]:
    """A slot for a scenario of a batch (emulator_cap.admitted, given up where
    the batch's `crew`, its batch_workers.Workers, is stopping), held for the
    block, by both suites' workers alike. None where the batch was stopped
    while it waited, or where Docker stayed silent (DockerSilent): no emulator
    was started, so nothing is judged, and the scenario is a HARNESS-ERROR
    row, `write(notes)` - the suite's own row, the error and its trace in
    `notes` - unless the batch was told to stop (crew.record); its line is
    said under `lock`, the batch's lines' lock, and the batch stopped, saying
    why, as every later admission would wait as long and fail the same."""
    with contextlib.ExitStack() as slots:
        try:
            slot = slots.enter_context(emulator_cap.admitted(family, instance, chip, crew.stopping))
        except emulator_harness.DockerSilent as exc:
            notes = {"error": repr(exc), "trace": traceback.format_exc(),
                     "admission": "no slot was taken: Docker did not answer"}
            with lock:
                if crew.record(write, notes):
                    print(batch_line(instance, "HARNESS-ERROR", scenario_id, notes), flush=True)
                    crew.stop(f"{exc}")
            slot = None
        yield slot


# Every suite's verdicts from best to worst, a rank of equals each, for
# comparing one scenario's verdicts on two runs of a suite (fault_compare.py,
# a parity gate's): a pass; a scenario a batch takes as done without one
# (NO-TRAFFIC, and EXPECTED-BRICK, a cut inside the bootloader's write); the
# tool failing; failing in a way it did not foresee; the device left unable to
# start. Worst of all, a scenario that tested nothing: its fault never
# brought; or the suite's own error, with which an emulator killed for its
# memory cap (OOM-KILLED, and OOM-CAP-TOO-LOW a second time) or started again
# from outside (EMULATOR-RESTARTED, and EMULATOR-LOST-AGAIN a second time), or
# that stopped by itself (EMULATOR-STOPPED), ranks - what followed was the
# cap's, the restart's or the stop's doing as much as the fault's, so the run
# says nothing of the tool.
# A change of emulator that stops a fault landing hides whatever it would have
# found, so it never passes for better than a failure. A verdict not named
# here (a new FAIL-..., LEFTOVER, BAD-NAME) ranks as a failure.
VERDICT_ORDER = (
    ("PASS",),
    ("NO-TRAFFIC", "EXPECTED-BRICK"),
    ("FAIL", HANDSHAKE_SLOW),
    ("FAIL-UNEXPECTED",),
    ("BRICK",),
    ("NOT-REACHED", "MISTIMED", "NOT-FIRED", "NO-STEP", "NO-INTERNET", "NOT-READY"),
    ("HARNESS-ERROR", "ERROR", "OOM-KILLED", "OOM-CAP-TOO-LOW", EMULATOR_RESTARTED, EMULATOR_LOST_AGAIN,
     EMULATOR_STOPPED),
)
_RANKS = {name: rank for rank, names in enumerate(VERDICT_ORDER) for name in names}

# What a parity gate never lets pass unexplained, whatever the order says of
# the change: a FAIL-UNEXPECTED or a bricked device on the new run, even one
# the reference run had too (a brick is never acceptable); and a scenario that
# tested nothing on either run - its fault never brought, the suite's own
# error, or its emulator killed for its memory cap (OOM-KILLED, and
# OOM-CAP-TOO-LOW, which a batch takes as done only because running it again
# would have it killed again), or stopped by itself - for there is then
# nothing to compare (fault_compare.py).
NEVER_ACCEPTED = frozenset({"FAIL-UNEXPECTED", "BRICK"})
TESTED_NOTHING = frozenset({"NOT-REACHED", "MISTIMED", "NOT-FIRED", "NO-STEP", "NO-INTERNET", "NOT-READY",
                            "HARNESS-ERROR", "ERROR", "OOM-KILLED", "OOM-CAP-TOO-LOW", EMULATOR_RESTARTED,
                            EMULATOR_LOST_AGAIN, EMULATOR_STOPPED})
# Those of a harness that failed, or an emulator lost to something else than
# its own stop, which a stop besides does not replace (stopped_verdict).
HARNESS_FAILED = frozenset({"HARNESS-ERROR", "ERROR", "OOM-KILLED", "OOM-CAP-TOO-LOW", EMULATOR_RESTARTED,
                            EMULATOR_LOST_AGAIN})
# What a scenario that ended so says nothing of what the cloud allows at once
# (the Espressif suite's tuner counts the others by whether they were done).
# Not OOM-KILLED and OOM-CAP-TOO-LOW: a machine short of memory fails all sorts
# of ways, the cloud's among them, so the tuner counts them as any failure.
NO_INFORMATION = frozenset({EMULATOR_RESTARTED, EMULATOR_LOST_AGAIN, EMULATOR_STOPPED})
# The notes that say a HARNESS-ERROR row is Docker's or the emulator's doing,
# not the scenario's or the cloud's (restarted_verdict, judged_error,
# admitted set them): no container or no answer from Docker, so
# nothing was learned of the device or the cloud.
HARNESS_CAUSES = ("docker_failure", "admission", "emulator_never_up", "emulator_start_unseen",
                  "emulator_run_never_started", "emulator_stop_unconfirmed", "dhcp_log_unread",
                  "emulator_watch_failed", "emulator_end_unseen", "emulator_not_ready")


def brick_verdict(inside: bool) -> str:
    """The verdict of a device left unable to start, by every suite alike,
    whatever its fault: EXPECTED-BRICK where it was a power cut that landed
    `inside` a brick window, and was meant to - a write no order of writes
    makes safe (the bootloader's or the table's; an ESP8266's sector 0, or
    eboot's copy) - done; BRICK anywhere else, or where it was meant for
    another moment, never accepted (NEVER_ACCEPTED)."""
    return "EXPECTED-BRICK" if inside else "BRICK"


def no_information(row: dict) -> bool:
    """Whether a result row says nothing of what the cloud allows at once (the
    Espressif suite's tuner takes it as neither a pass nor trouble): a
    verdict of NO_INFORMATION, or a HARNESS-ERROR whose notes name a cause in
    Docker or the emulator (HARNESS_CAUSES). A HARNESS-ERROR from a bug of
    the suite's own has no such note and is judged as any failure is."""
    said = verdict(row)
    if said in NO_INFORMATION:
        return True
    notes = row.get("notes") or {}
    return said == "HARNESS-ERROR" and any(notes.get(cause) for cause in HARNESS_CAUSES)


def _head(said: str) -> str:
    return str(said).split(":", 1)[0].strip().upper()


def verdict_rank(said: str) -> int:
    """Where a verdict stands in VERDICT_ORDER (0 best), by its first word
    ("FAIL-SCREEN: shown twice" ranks as FAIL-SCREEN); one not named there
    ranks as FAIL."""
    return _RANKS.get(_head(said), _RANKS["FAIL"])


def verdict_in(said: str | None, names: frozenset[str]) -> bool:
    """Whether a verdict, by its first word, is one of `names`
    (NEVER_ACCEPTED, TESTED_NOTHING); None is in none."""
    return said is not None and _head(said) in names


def rows(results: Path) -> list[dict]:
    """A suite's results file's rows (JSON lines), in the order written, each
    with its verdict under VERDICT however old the row (verdict); none for a
    file not there. A line that is not a whole row - one cut short by a full
    disk before append_row took it back, or one being written - is passed
    over, not every row after it lost."""
    try:
        lines = results.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    found: list[dict] = []
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and isinstance(row.get("id"), str):
            found.append({**row, VERDICT: verdict(row)})
    return found


def latest(results: Path) -> dict[str, dict]:
    """Each scenario's newest row in a suite's results file, by id (rows)."""
    return {row["id"]: row for row in rows(results)}


# One row written at a time: a row taken back must not take another's with it.
ROW_LOCK = threading.Lock()


def append_row(results: Path, row: dict) -> None:
    """`row` added to a suite's results file (JSON lines) whole or not at all:
    the line written in full and flushed to disk, or - the write failing part
    way, as on a full disk - the file cut back to how it was, so no half row is
    left for the next to run on into. A line an earlier writer left unended is
    ended first. The error is raised as it was."""
    line = (json.dumps(row) + "\n").encode("utf-8")
    results.parent.mkdir(parents=True, exist_ok=True)
    with ROW_LOCK, open(results, "a+b", buffering=0) as file:
        end = file.seek(0, os.SEEK_END)
        if end:
            file.seek(end - 1)
            if file.read(1) != b"\n":
                line = b"\n" + line
        try:
            written = 0
            while written < len(line):
                written += file.write(line[written:])
            os.fsync(file.fileno())
        except OSError:
            try:
                file.truncate(end)
            except OSError:
                pass   # latest() passes over what is left
            raise


def starved_label(verdict: str | None, notes: dict) -> str:
    """Said beside a scenario's verdict where it failed with the computer short
    of memory (memory_pressure): a failure that may be the computer's."""
    starved = verdict != "PASS" and notes.get("memory", {}).get("starved")
    return "  (memory-starved)" if starved else ""


def batch_line(instance: int, verdict: str, scenario_id: str, notes: dict, at: float | None = None) -> str:
    """What a batch prints as a scenario ends, both suites alike: the time
    (`at`, now unless given), the emulator instance, the verdict and the
    scenario, the starved label (starved_label), and what its emulator
    stopped by itself with (stopped_verdict)."""
    stops = "".join(f"  ({why})" for why in notes.get("emulator_stops", ()))
    return (f"{time.strftime('%T', time.localtime(at))} [{instance}] {verdict:16} {scenario_id}"
            f"{starved_label(verdict, notes)}{stops}")


def records_under(work: Path) -> Path:
    """The tool's records in an emulator's checkout `work` (its captures/):
    devices/, or plugs/ where a release before 3.0.0 keeps them - a legacy
    run's until this checkout's tool carries it on and renames them, or a
    device saved by one."""
    captures = Path(work) / "captures"
    earlier = captures / "plugs"
    return earlier if earlier.is_dir() and not (captures / "devices").is_dir() else captures / "devices"


def filed_as(log: Path) -> Path:
    """A run's file by its device and run (<mac>/runs/<when>/run.log): the
    same before and after the records' folder is renamed around it."""
    return log.relative_to(log.parents[3])


def scenario_folder(logs: Path, scenario_id: str) -> Path:
    """Where either suite keeps a scenario's logs: a folder of its own under
    `logs`, named from its id (sonoff>esphome:J2@10:crash-1 in
    sonoff-esphome_J2@10_crash-1)."""
    return logs / scenario_id.replace(":", "_").replace(">", "-")


def keep_dhcp_log(text: str, folder: Path) -> None:
    """Every address the emulator's router gave the device, and any it gave
    back (its lease), as its dnsmasq logged them: kept in `folder` as
    dhcp.log, whatever the verdict, by both families' suites alike."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "dhcp.log").write_text(text, encoding="utf-8")


# A line of the router's dnsmasq log giving an address: the address, then the MAC.
DHCP_GIVEN = re.compile(r"DHCPACK\(\S+\) (\S+) (\S+)")


def known_mac(mac: str | None) -> str | None:
    """`mac` as aa:bb:cc:dd:ee:ff (hostsys.normalise_mac), whatever separators
    it was given with or none; None where it is no MAC."""
    mac = hostsys.normalise_mac(mac or "")
    return mac if re.fullmatch(r"([0-9a-f]{2}:){5}[0-9a-f]{2}", mac) else None


def dhcp_addresses(dhcp_log: str, mac: str | None = None) -> list[str]:
    """Each address the emulator's router gave the device, oldest first, from
    its dnsmasq log: by its MAC, as a readdress moves it part way; any device's
    without one (each emulator has one device)."""
    return [address for address, given_to in DHCP_GIVEN.findall(dhcp_log)
            if not mac or given_to.lower() == mac.lower()]


# A line of the router's dnsmasq log giving an address to a device that named
# itself: the MAC, then the name it asked for.
DHCP_NAMED = re.compile(r"DHCPACK\(\S+\) \S+ (\S+) ([^\s:]+)$", re.M)


def dhcp_names(dhcp_log: str, mac: str | None) -> list[str]:
    """The names the device whose MAC is `mac` asked the emulator's router's
    DHCP for, in order, repeats folded. None without its MAC: another
    device's - the computer's, say - would be taken for its own."""
    mac = known_mac(mac)
    return folded(name for given_to, name in DHCP_NAMED.findall(dhcp_log) if mac and known_mac(given_to) == mac)


def folded(names: Iterable[str]) -> list[str]:
    """`names` in order, each repeat in a row folded into one: the names a
    device asked DHCP for, and the networks it put out, as name_problems
    takes them."""
    out: list[str] = []
    for name in names:
        if not out or out[-1] != name:
            out.append(name)
    return out


def names_judged(notes: dict, mac: str | None, kind: kinds.Kind, names: list[str], networks: list[str],
                 target: str, runs: Iterable[Path] = (), own_network: bool = False,
                 sonoffs: Collection[str] = ()) -> list[str]:
    """The step both families' suites take at the end of every scenario,
    whatever its outcome: the device's names and networks kept in its
    `notes`, and what is wrong of them (name_problems). Each suite then gives
    BAD-NAME where nothing else failed and the device was converted, or read
    out."""
    notes["names"], notes["networks"] = names, networks
    return name_problems(mac, kind, names, networks, target, runs, own_network, sonoffs)


def reached_installer(run: Path, family: ModuleType) -> bool:
    """Whether a run (its folder, where its autoflash-state.json and
    events.jsonl are) took a route through the installer
    (routes.run_through_installer, on `family`) and has shown the device
    ran it: it began from the installer (its source), or the step that sends
    it is done (the family's INSTALLER_SENDERS), or a step whose transfers go
    through it (OWN_NETWORK_STEPS, which every one of them, a read-only one
    too, begins with a "began" event) was begun.

    A deliberate under-approximation: a send the run was stopped in, or failed
    after writing, is not shown to have put the installer on the device - the
    runner marks a step that writes attempted before it writes, and no
    record tells whether the device then booted it - so such a run is not
    taken to have run it, and the interim name is not asked of it. The blind
    spot: a send that did boot the installer, then stopped, and no step of
    any run after it begun on it."""
    from tools.autoflash import routes, runs
    from tools.autoflash.state import RunState
    state = RunState(Path(run) / "autoflash-state.json")
    if not routes.run_through_installer(state, family):
        return False
    if runs.run_source(state) == "installer":
        return True
    began = {event.get("step") for event in output.events(Path(run)) if event["event"] == "began"}
    for step, _, handler in family.steps_for(state.input("firmware"), routes.route_source(state)):
        if handler in family.INSTALLER_SENDERS and state.is_done(step):
            return True
        if handler in family.OWN_NETWORK_STEPS and step in began:
            return True
    return False


def ran_installer(runs: Iterable[Path], kind: kinds.Kind) -> bool:
    """Whether any of a scenario's runs (each its run folder) took a route
    through the installer and got to where the device ran it
    (reached_installer): from what the run recorded - an update a newer
    bootloader sent through the helper, a move put back or handed back, the
    steps begun - not from the scenario's name. A run whose record is gone or
    unread took none."""
    from tools.autoflash import routes   # the routes build on much this module stands apart from
    family = routes.FAMILIES[kind.family]
    for run in runs:
        try:
            if reached_installer(run, family):
                return True
        except (OSError, ValueError):
            continue
    return False


def given_joined(runs: Iterable[Path]) -> bool:
    """Whether the installer joined the home network on any of a scenario's
    `runs` (each its run folder) once it was given the Wi-Fi on its own
    (installer.give_installer_wifi's "given-joined" phase): from then on it
    asks DHCP by its interim name, as anywhere."""
    from tools.autoflash import output   # the tool's, as reached_installer reads its events
    for run in runs:
        try:
            if any(event.get("event") == "phase" and event.get("phase") == "given-joined"
                   for event in output.events(Path(run))):
                return True
        except (OSError, ValueError):
            continue
    return False


def name_problems(mac: str | None, kind: kinds.Kind, names: list[str], networks: list[str],
                  target: str, runs: Iterable[Path] = (), own_network: bool = False,
                  sonoffs: Collection[str] = ()) -> list[str]:
    """What is wrong of a device's names, by both families' suites alike
    (BAD-NAME): of those a device of `kind` asked DHCP for (`names`, in
    order) and the networks it put out (`networks`, in order: the record
    its emulator's access point side keeps), each it should never have;
    where any of the scenario's `runs` took a route through this project's
    installer (ran_installer), not ever by its name there; and at the end
    not by that of the firmware the run is judged on (`target`), or by no
    name at all. A
    device's names are made from its MAC (docs/device-names.md,
    tools/autoflash/names.py): the interim firmware's, each firmware of its
    family's at the end of a conversion, Sonoff's own, and those of earlier
    releases, for a device saved by one. Without its MAC none can be judged,
    which is a problem of its own. With `own_network`, the scenario began on
    the installer up on its own network, its Wi-Fi unread (the ESP8266
    suite's stopped-user2): until a run gives it the Wi-Fi and it joins the
    home network (given_joined), it asks DHCP for no name, and its
    network's name is its interim one instead. `sonoffs` are the networks its
    suite saw put out by Sonoff's firmware alone, each time (Instance's
    sonoffs_networks): right as a network, never as a hostname."""
    from tools.autoflash import routes   # the routes build on much this module stands apart from
    runs = list(runs)
    mac = known_mac(mac)
    if not mac:
        return ["its MAC unknown, so none of its names judged"]
    family = routes.FAMILIES[kind.family].FIRMWARES
    own = {firmware: device_names.firmware_name(mac, firmware, kind) for firmware in family}
    interim_name = device_names.interim_name(mac)
    allowed = {interim_name, *filter(None, own.values()), *device_names.legacy_names(mac, kind)}
    tasmota = "tasmota" in family
    # Until arendst/Tasmota#25169 is in the pinned tasmota: tools/repo/upstream_integration/tasmota_25169_default_network_name.py
    # The radio's default network name, which official Tasmota's setup
    # network goes out under for a moment as it starts (Tasmota #25169, not
    # in the release the tool installs): a network, never a hostname, and
    # only where the device ran Tasmota - nothing else this project installs
    # names its network after turning it on (seen: never on the helper).
    default = device_names.default_network(mac, kind.chip) if tasmota else None

    def numbered(name: str) -> bool:
        # Tasmota's own (its settings erased, or set up by 1.2.0), and 1.2.0's
        # Safeboot's: four decimal digits of no fixed rule.
        return tasmota and device_names.is_numbered(name, mac)

    ran_tasmota = any(n == own.get("tasmota") or numbered(n) for n in names + networks)
    problems = [f"a name it should never have: {n}" for n in dict.fromkeys(names + networks)
                if n not in allowed and not numbered(n) and not (n == default and n not in names and ran_tasmota)
                and not (n in sonoffs and n not in names)]
    own_network = own_network and not given_joined(runs)
    if interim_name not in names and not (own_network and interim_name in networks) and ran_installer(runs, kind):
        problems.append(f"never asked DHCP as {interim_name}, the interim firmware's name")
    converted = own.get(target)
    if converted and (not names or names[-1] != converted):
        problems.append(f"its last name was {names[-1] if names else 'none'}, not {target}'s ({converted})")
    return problems


def device_address(leases: str, dhcp_log: str, mac: str | None = None) -> str | None:
    """The device's address now, by both families' suites alike: its newest
    lease in the router's dnsmasq lease file; or, with none - the router
    forgot it (a readdress), or the device gave it back and goes on using it,
    as ESPHome does on rejoining - the last the router gave it. None if the
    router never gave it one."""
    held = [line.split() for line in leases.splitlines()]
    held = [fields for fields in held if len(fields) > 2 and fields[0].isdigit()
            and (not mac or fields[1].lower() == mac.lower())]
    if held:
        return max(held, key=lambda fields: int(fields[0]))[2]
    given = dhcp_addresses(dhcp_log, mac)
    return given[-1] if given else None


def keep_log(source: Path, kept: Path, start: int = 0, most: int | None = None) -> None:
    """A log its emulator adds to across scenarios - the device's serial
    output, the eWeLink stub's log - kept in the scenario's folder as `kept`,
    by both families' suites alike: from `start` bytes in, where the scenario
    began (all of it where the log is shorter now, begun again), and at most
    the last `most` bytes of that. Nothing for a log not there."""
    try:
        with open(source, "rb") as log:
            size = log.seek(0, os.SEEK_END)
            begin = start if size >= start else 0
            if most is not None:
                begin = max(begin, size - most)
            log.seek(begin)
            text = log.read()
    except OSError:
        return
    kept.parent.mkdir(parents=True, exist_ok=True)
    kept.write_bytes(text)


def keep_runs(runs: Iterable[Path], folder: Path, before: Callable[[Path], int] = lambda path: 0) -> None:
    """Each of a scenario's run logs (`runs`, oldest first) and the events
    beside it copied into `folder` as run-1.log and run-1.events.jsonl, ...,
    whatever the verdict: the emulator's own go when its next scenario
    begins.  `before(path)`: how much of the file was there before the
    scenario began - a saved device's conversion it carries on - left out."""
    for number, log in enumerate(runs, 1):
        for source, kept in ((log, f"run-{number}.log"), (log.parent / output.EVENTS, f"run-{number}.{output.EVENTS}")):
            try:
                text = source.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue   # no events (a release before them), or filed away as it was read
            folder.mkdir(parents=True, exist_ok=True)
            (folder / kept).write_text(text[before(source):], encoding="utf-8")


# What a run says as it carries a conversion on by the device's record of it
# (run_record.take): run elsewhere, with this computer's records of the
# device's runs taken away, every run must.
CARRIED_BY_RECORD = "The device's own record of its run"
REPORT_FIRMWARE = re.compile(r"\bFirmware:\s+(\S.*?)(?:\s{2,}|$)", re.M)
# What a run asks, or says unattended, when it has to be told the firmware.
FIRMWARE_ASKED = re.compile(r"Which firmware should the device have|needs to be told which firmware")
# Where a backup a run took is kept, whole or of what was still Sonoff's
# (records.BACKUP, records.PARTIAL).
BACKUP_FOLDERS = ("sonoff-backup", "partial-backup-*")
WHOLE_BACKUP = "sonoff-backup"
# What else of a device the computer that began its run keeps: the device's
# record (records.DEVICE_FILE, records.EARLIER_FILE before 3.0.0), its
# eWeLink identity, model and stock version among it.
DEVICE_FILES = ("device.json", "plug.json")
# The steps before any of Sonoff's firmware is written over: cut off there, a
# run carried on elsewhere can take a whole backup.
BEFORE_SONOFF_WRITTEN = ("C3",)


def open_firewall_rules(records: Path) -> list:
    """The firewall rules the runs under `records` (the tool's devices/
    folder) recorded as still open (each run's firewall_rules): a run cut
    off closes them at its next."""
    from tools.autoflash.hostsys import FirewallRule
    found = []
    for path in records.glob("*/runs/*/autoflash-state.json"):
        try:
            inputs = json.loads(path.read_text(encoding="utf-8")).get("inputs", {})
        except (OSError, ValueError):
            continue
        found += [FirewallRule.from_json(item) for item in inputs.get("firewall_rules") or []]
    return found


def backup_files(records: Path) -> dict[str, str]:
    """Each file of every device's Sonoff backup in `records` (records_under),
    by its SHA-256."""
    return {str(path.relative_to(records)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(records.glob(f"*/{WHOLE_BACKUP}/**/*")) if path.is_file()}


def backup_changed(records: Path, taken: dict[str, str]) -> str | None:
    """What of the Sonoff backup in `records` is not as it was once `taken`
    (backup_files): a device's first is its original, never written again.
    None where nothing; no backup taken is no backup kept."""
    if not taken:
        return "no Sonoff backup was kept"
    now = backup_files(records)
    changed = sorted({Path(name).name for name in taken.keys() | now.keys() if taken.get(name) != now.get(name)})
    return f"its Sonoff backup is not as it was taken: {', '.join(changed)}" if changed else None


# A device converted with another setting than the one last made in Sonoff's
# firmware - its backup's, or none - whatever its fault came to: every suite's.
OLD_SETTINGS = "FAIL-OLD-SETTINGS"


def settings_verdict(problem: str | None, records: Path, taken: dict[str, str], notes: dict) -> str | None:
    """What a conversion that reads Sonoff's settings off the device is a
    failure of, once converted, whatever became of its fault (OLD_SETTINGS,
    or FAIL-BAD-BACKUP); None for neither. `problem`: what is wrong with the
    setting the firmware has (emulator_check.setting_problem); `taken`: the
    backup's files in `records` as the readout before it left them
    (backup_files). Why is in `notes`."""
    for name, why, verdict in (("settings", problem, OLD_SETTINGS),
                               ("backup", backup_changed(records, taken), "FAIL-BAD-BACKUP")):
        if why:
            notes[name] = why
            return verdict
    return None


def _first_computers(device: Path) -> list[Path]:
    """What of `device`'s folder the computer that began its run keeps."""
    return [*(device / name for name in ("runs", *DEVICE_FILES)),
            *(path for pattern in BACKUP_FOLDERS for path in device.glob(pattern))]


def _same(source: Path, copy: Path) -> bool:
    return hashlib.sha256(source.read_bytes()).hexdigest() == hashlib.sha256(copy.read_bytes()).hexdigest()


def as_on_another_computer(records: Path, kept: Path) -> list[str]:
    """This computer's records of the devices' runs taken away, as on another
    computer (`records`, the tool's devices/ folder): each device's runs, its
    record (DEVICE_FILES) and each backup a run took (BACKUP_FOLDERS), as the
    computer that began a run keeps them. Each is copied into `kept` first -
    every file checked against its SHA-256 there - and only then removed: a
    backup is never lost. What was taken away, as paths under `records`;
    OSError where any of it is left. Both families' suites take a device
    "elsewhere" so (go_elsewhere), a readout's and a conversion's alike."""
    taken = []
    for device in sorted(path for path in records.glob("*") if path.is_dir()):
        for path in _first_computers(device):
            copy = kept / device.name / path.name
            if path.is_dir():
                shutil.copytree(path, copy, dirs_exist_ok=True)
                pairs = [(source, copy / source.relative_to(path)) for source in path.rglob("*") if source.is_file()]
            elif path.is_file() and path.name in DEVICE_FILES:
                copy.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, copy)
                pairs = [(path, copy)]
            else:
                continue
            for source, copied in pairs:
                if not _same(source, copied):
                    raise OSError(f"{source} was not copied whole: nothing was taken away")
            taken.append(str(path.relative_to(records)))
    for name in taken:
        path = records / name
        if path.is_dir():
            shutil.rmtree(path)   # its files read-only, its folders not: removed all the same
        else:
            path.unlink()
    left = [str(path.relative_to(records)) for device in records.glob("*") if device.is_dir()
            for path in _first_computers(device) if path.is_dir() or (path.name in DEVICE_FILES and path.is_file())]
    if left:
        raise OSError(f"the first computer's records are still there: {', '.join(left)}")
    return taken


def go_elsewhere(records: Path, kept: Path, close: Callable[[list[str]], object] | None) -> list[str]:
    """A device's run taken on as on another computer, by both families'
    suites alike: the firewall rules the runs here left open (a run cut off
    keeps its delivery port's) closed as their own computer's next run would,
    each by its command given to `close` - left open, the run carrying on
    would be taken for their leftovers (LEFTOVER, seen at sonoff>tasmota:C3);
    `close` None where the first computer and its rules went with its run.
    Then the records taken away (as_on_another_computer)."""
    from tools.autoflash import hostsys
    rules = open_firewall_rules(records)
    if rules and close is None:
        raise OSError("the runs here left firewall rules open, and nothing to close them with")
    for rule in rules:
        close(hostsys.firewall_commands(rule.kind, rule.device_ip, rule.ports, rule.detail.get("program"),
                                        name=hostsys.rule_name(rule))[1])
    return as_on_another_computer(records, kept)


def elsewhere_problem(text: str, target: str, records: Path, step: str | None = None) -> str | None:
    """What went wrong with a conversion carried on as on another computer
    (as_on_another_computer), from the runs' output after (`text`: the
    screens and the runs' own logs, where what is not on screen is) and the
    tool's records (`records`): asked which firmware (FAIL-ASKED-FIRMWARE),
    not carried on by the device's record (FAIL-NOT-CARRIED), ending on
    another firmware than the run began for (FAIL-WRONG-FIRMWARE, `target` by
    its key), or with no backup taken here (FAIL-NO-BACKUP): a whole one
    (WHOLE_BACKUP) where Sonoff's firmware was still whole at the cut - cut
    off at `step` before any of it is written over (BEFORE_SONOFF_WRITTEN),
    or the device's record saying so (run_record.WHOLE_HERE) - else one
    of what was still Sonoff's will do. None for none."""
    from tools.autoflash import routes, run_record   # the routes build on much this module stands apart from
    clean = re.sub(r"\x1b\[[0-9;]*m", "", text)
    if FIRMWARE_ASKED.search(clean):
        return "FAIL-ASKED-FIRMWARE"
    if CARRIED_BY_RECORD not in clean:
        return "FAIL-NOT-CARRIED"
    said = REPORT_FIRMWARE.findall(clean)
    if said and said[-1].strip() != routes.FIRMWARES[target]:
        return "FAIL-WRONG-FIRMWARE"
    whole = step in BEFORE_SONOFF_WRITTEN or run_record.WHOLE_HERE in clean
    if not any(any(records.glob(f"*/{pattern}")) for pattern in ((WHOLE_BACKUP,) if whole else BACKUP_FOLDERS)):
        return "FAIL-NO-BACKUP"
    return None


def keep_evidence(records: Path, folder: Path) -> None:
    """A failed scenario's run records whole (`records`, the tool's devices/
    folder) copied into `folder`/evidence: each run's state, outcomes and
    report, and the device's own record, which say where a failure stood
    beyond what the runs' logs do.  Firmware images (the backup's .bin and
    .rbl) are left out: a megabyte or more each, and nothing a run decided."""
    if records.is_dir():
        shutil.copytree(records, folder / "evidence", dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("*.bin", "*.rbl"))


# As tools/repo/unattended_run.py says where it kept a run's recording.
RECORDING = re.compile(r"^Kept in (?P<folder>\S+?)/?: screen\.ansi", re.M)


def keep_recordings(output: str, work: Path, folder: Path) -> list[Path]:
    """Each run's recording in `output` - every run of a scenario, as its log
    keeps them - copied from the emulated computer's tree `work` into `folder`,
    run-1.raw, run-2.raw...: every byte each run drew, to replay (cat it, or
    feed it to unattended_run.Screen), where the log keeps only the screen it
    ended on.  The emulator's own copies go when its next scenario begins."""
    kept = []
    for number, found in enumerate(RECORDING.finditer(output), 1):
        where = Path(found["folder"])   # relative to the tree, or /work/... inside the emulator
        source = work / (where.relative_to("/work") if where.is_absolute() else where) / "screen.raw"
        if source.is_file():
            folder.mkdir(parents=True, exist_ok=True)
            kept.append(Path(shutil.copy(source, folder / f"run-{number}.raw")))
    return kept


# -- faults the two suites judge alike --------------------------------------------
# What each family's suite (tools/espressif/emulator/fault_suite.py,
# tools/beken/emulator/fault_suite.py) shares of how a fault is carried out and
# judged; what differs stays with each, as its table or its extra checks.

# What corrupt does to packets (LENGTHS, CORRUPT_AT_MOST, corrupt_filters,
# corrupted_packets, corrupted_note) is a fault's injection, not a verdict: it moves to the
# fault core the two suites are to share (the harness's Phase C, plan section
# 7), and is here only until then, so the two suites share one copy.
# One TCP packet in 20 of 128 bytes or more (one in 2 in a short step, whose
# few packets may be small: a final check's answers), a byte of its data
# changed - at 64, past any header - and its checksum made good again, so only
# the receiver's own checks can tell. By length band (u32 matches masks, not
# ranges): a tap passes uploads as segments of up to 64 KB (GSO), not only
# packets of one frame.
LENGTHS = [("0x0080", "0xff80"), ("0x0100", "0xff00"), ("0x0200", "0xfe00"), ("0x0400", "0xfc00"),
           ("0x0800", "0xf800"), ("0x1000", "0xf000"), ("0x2000", "0xe000"), ("0x4000", "0xc000"),
           ("0x8000", "0x8000")]
# Those of a transfer's own packets, 512 bytes or more: a request for one, or a
# small answer beside it, is shorter.
TRANSFER_LENGTHS = LENGTHS[2:]
# The transfers (output.MovedShare's "what") that come from the device; any
# other goes to it.
FROM_DEVICE = {"backup", "read"}
# The longest a corrupt fault stays on, waiting for a packet to change, the
# step under way: a limit only, the step ending first.
CORRUPT_AT_MOST = 1800


def corrupt_filters(chosen: dict | None, every: int = 20) -> list[tuple[str, str, str]]:
    """The tc filters that change one packet in `every`, each as its way as
    this computer sees it (egress, to the device; ingress, from it), its
    pref, and its words: the packets of the transfer `chosen` (its "moved"
    event), its own way alone, and from the port the device fetches it from
    where that is told, so that what is changed is the transfer and not an
    answer beside it (seen at W2: one packet changed while the tool still
    asked Tasmota its uptime, the upload untouched, PASS); in a step that
    moves nothing (None), any packet long enough, both ways."""
    ways, port = [("egress", 10), ("ingress", 20)], None
    if chosen is not None:
        ways = [way for way in ways if (way[0] == "ingress") == (chosen["what"] in FROM_DEVICE)]
        port = chosen.get("port")
    return [(way, str(base + i), " ".join(corrupt_filter(value, mask, every, port))) for way, base in ways
            for i, (value, mask) in enumerate(LENGTHS if chosen is None else TRANSFER_LENGTHS)]


def corrupt_filter(value: str, mask: str, every: int = 20, port: int | None = None) -> list[str]:
    """The words of one tc filter that changes a packet of the length band
    (`value` under `mask`) in `every`, those sent from `port` alone where given."""
    return (f"protocol ip u32 match ip protocol 6 0xff match u16 {value} {mask} at 2 "
            f"{f'match ip sport {port} 0xffff ' if port else ''}"
            f"action gact ok random determ pipe {every} "
            "action pedit ex munge offset 64 u8 set 0x5a pipe action csum ip4h tcp").split()


def weak_network(device: str, ingress: str) -> list[str]:
    """The commands that make this computer's network on the interface `device`
    weak, both suites' alike (`weak`, `lossy`): one packet in ten lost each way,
    and the rest it sends delayed - netem on the way out, a drop on the way in,
    on the qdisc `ingress` names as tc does."""
    return [f"tc qdisc add dev {device} root netem delay 150ms 100ms loss 10%",
            f"tc filter add dev {device} {ingress} protocol ip u32 match u32 0 0 "
            "action gact ok random netrand drop 10"]


# What `tc -s filter show` says of the packets the corrupt filters changed.
CORRUPTED = re.compile(r"pedit.*?Sent \d+ bytes (\d+) pkt", re.S)


def corrupted_packets(shown: str) -> int:
    """How many packets the corrupt filters changed, by what `tc -s filter
    show` printed (`shown`, both ways, as the suites read it)."""
    return sum(int(n) for n in CORRUPTED.findall(shown))


# The same, each with its bytes, and before them the filter's pref (corrupt_filters: 1x to the device, 2x from it).
CORRUPTED_WAY = re.compile(r"\bpref ([12])\d\b|pedit.*?Sent (\d+) bytes (\d+) pkt", re.S)


def corrupted_note(shown: str, chosen: dict | None, last: dict | None = None) -> str:
    """What the corrupt filters changed, for a scenario's notes, by what `tc
    -s filter show` printed (`shown`): how many packets and bytes, which way,
    and what they were chosen from (corrupt_filters): the transfer `chosen`,
    its port where told, and the share of it told by the end (`last`, the
    step's last "moved" event, where it is of the same one); None, any packet
    the step sent, whatever moved meanwhile (seen: packets from the device
    said to be of a bootloader sent to it)."""
    found, way = [], ""
    for each in CORRUPTED_WAY.finditer(shown):
        if each[1]:
            way = {"1": "to the device", "2": "from the device"}[each[1]]
        elif int(each[3]):
            found.append(f"{each[3]} packet(s), {each[2]} bytes, {way}")
    if not found:
        return "nothing"
    of = ", of any the step sent"
    if chosen:
        share = last if last and last["what"] == chosen["what"] else chosen
        port = f" from port {chosen['port']}" if chosen.get("port") else ""
        of = f", of {chosen['what']}{port}, {share['percent']}% of it told as moved"
    return "; ".join(found) + of


# A look at the corrupt filters inside the emulator (corrupt_look): when it
# was, by its clock, which is this computer's.
LOOKED = re.compile(r"^looked ([\d.]+)$", re.M)


def corrupt_look(device: str, off: str) -> str:
    """The shell script that looks at the corrupt filters on the interface
    `device` every few hundredths of a second, half a second or so, until one
    has changed a packet, and takes them off then at once (`off`): prints
    what they last showed, and when (LOOKED). From outside, a look is a
    quarter of a second, in which a short step ends and the next one's packet
    is changed."""
    return (f"for _ in $(seq 12); do shown=$(tc -s filter show dev {device} egress; "
            f"tc -s filter show dev {device} ingress); at=$(date +%s.%N); "
            "changed=$(printf '%s\\n' \"$shown\" | awk '/pedit/ {p = 1} p && /Sent/ {n += $4; p = 0} END {print n + 0}'); "
            f"if [ \"$changed\" -gt 0 ]; then {off}; break; fi; sleep 0.02; done; "
            "printf '%s\\nlooked %s\\n' \"$shown\" \"$at\"")


def corrupt_until_changed(look: Callable[[], str], ended: Callable[[], bool]) -> str:
    """What the corrupt filters showed last, looked at (`look`, corrupt_look's
    output) until one has changed a packet, or the step is `ended`."""
    deadline = time.monotonic() + CORRUPT_AT_MOST
    while True:
        shown = look()
        if corrupted_packets(shown) or ended() or time.monotonic() >= deadline:
            return shown


def note_corrupted(notes: dict, shown: str, chosen: dict | None, events: list[dict], end: dict) -> None:
    """What a corrupt fault did, in a scenario's `notes`, as every suite says
    it: `shown`, what its filters showed last; `chosen`, the transfer they were
    chosen for; `events`, its run's since; `end`, the mark its step ends with.
    A packet found changed only once the step was over may be the next one's:
    `mistimed`. None changed of a step that moved data: `too_late`."""
    over = fault_points.told(events, end)
    last = fault_points.moved_in_step(events[:over])
    notes["corrupted_packets"] = corrupted_packets(shown)
    notes["corrupted"] = corrupted_note(shown, chosen, last)
    looked = LOOKED.search(shown)
    if notes["corrupted_packets"]:
        if fault_points.over_by(events, end, float(looked[1]) if looked else time.time()):
            notes["mistimed"] = True
    elif chosen or last:
        notes["too_late"] = True


# The disk filling (diskfull): the bytes a run's file may grow to while it
# lasts, less than what is written then on any device (a Beken backup's largest
# file, 928 KB, fitted in the 1 MB this was, so the scenario passed with
# nothing refused); the longest it lasts (a Beken readout is written only once
# Sonoff's firmware is back); and what the run says of a file with no room
# (EFBIG).
DISKFULL_LIMIT, DISKFULL_WAIT, NO_ROOM = 100_000, 600, "File too large"


def until_refused(said: Callable[[], str], over: Callable[[], bool]) -> bool:
    """Whether the run, whose log is `said`, says the filled disk refused a
    file: looked for until it does, it is `over`, or DISKFULL_WAIT is up."""
    deadline = time.monotonic() + DISKFULL_WAIT
    while True:
        last = over() or time.monotonic() >= deadline   # asked first: what it said as it ended counts
        if NO_ROOM in said():
            return True
        if last:
            return False
        time.sleep(1)


def not_fired(fault: str, arg: object, notes: dict, fired_notes: dict) -> bool:
    """A device converted though its fault never happened proves nothing: the
    fault was not applied, or it waits for a moment in the run that never came.
    `fired_notes` maps a fault (or a (fault, arg)) to the note the suite leaves
    once it has happened - each suite's own, as they name their notes
    differently and leave them for different faults. A readdress happened only
    once the device asked again and was given another address than it had.
    A failure stands whatever happened: it may be a real one, or a brick."""
    if fault == "readdress":
        return bool(notes.get("not_applied")
                    or not (notes.get("moved_from") and notes.get("moved_to")
                            and notes["moved_from"] != notes["moved_to"]))
    note = fired_notes.get((fault, arg)) or fired_notes.get(fault)
    return bool(notes.get("not_applied") or (note and not notes.get(note)))


def end_check_missed(events: Iterable[dict]) -> bool:
    """Whether a fault inside the end-of-run check (END_CHECK_STEP) missed it:
    the check passed, yet in none of the runs (`events`, theirs, in order)
    did it wait for the device once under way (output.END_CHECK, the moment
    the fault comes by), as it must that finds it gone - it was over before
    the fault came, which proves nothing. A wait before that is of a device
    slow to answer the check's first ask (seen: 1 s)."""
    checking = False
    for item in events:
        if item["event"] in ("run", "ended"):
            checking = False
        elif item["event"] == "phase" and item.get("phase") == output.END_CHECK:
            checking = True
        elif item["event"] == "answered" and checking:
            return False
    return True


# What a scenario comes to that proves nothing of its fault, whatever its
# device ended on (untried).
UNTRIED = frozenset({"NOT-REACHED", "NOT-FIRED", "MISTIMED", "NO-TRAFFIC"})
# The faults that end the run they come in: the tool killed, or Ctrl-C twice.
# A device converted by that run had none (seen: E1:cancel-continue on an
# Espressif device, passed in one run) - Ctrl-C twice, where a stage ended
# between the two: the run answered the first there, and took the second for a
# first. One that answered neither is a failure (note_ctrl_c_ignored).
ENDS_THE_RUN = {"crash", "cancel"}
# A Ctrl-C as the run's log has it, and what a run says that a second stopped,
# or whose report, or way out, it cut short, the conversion done.
CTRL_C_AT = re.compile(rf"^\[(\d\d):(\d\d):(\d\d)\] {output.CTRL_C_LOGGED}$", re.M)
CTRL_C_TAKEN = re.compile(rf"Stopped with Ctrl-C|Ctrl-C again as the report|{re.escape(prompts.STOPPED_AS_ASKED)}"
                          r"|was not removed \(Ctrl-C\)")   # the firewall rule, on the way out (firewall.py)


def note_ctrl_c_ignored(fault: str, notes: dict, logs: Iterable[str]) -> None:
    """Notes (`ctrl_c_ignored`) that the run a `cancel` came in, of those whose
    logs are `logs` (one log may hold several), obeyed neither Ctrl-C: both
    logged in it, near enough together that the second must stop it
    (interrupt.GRACE; the log has whole seconds), the first not yet answered
    between them - not yet forgotten, which its heading follows at once
    (prompts.ask_after_ctrl_c) - and nothing after saying the second was
    taken. Whatever became of that run, and of those after it."""
    if fault != "cancel":
        return
    for run in (run for log in logs for run in log.split("=== run started")):
        pressed = list(CTRL_C_AT.finditer(run))[:2]
        if len(pressed) < 2:
            continue
        first, second = pressed
        began, again = (3600 * int(at[1]) + 60 * int(at[2]) + int(at[3]) for at in pressed)
        if ((again - began) % 86400 < interrupt.GRACE and not CTRL_C_TAKEN.search(run, second.end())
                and prompts.AFTER_CTRL_C not in run[first.end():second.start()]):
            notes["ctrl_c_ignored"] = True


def untried(sc: dict, notes: dict, fired_notes: dict, events: Callable[[], Iterable[dict]],
            runs: int | None = None) -> str | None:
    """Why a scenario whose device got to its end proves nothing of its fault
    (of UNTRIED; None where it was tried), as every suite asks it last, of
    one nothing failed, so that it hides no failure: its point never came, it
    landed after its step, it never happened (not_fired, one_fault_of_two,
    end_check_missed; `events` gives its runs'), a run it must end went on to
    convert (ENDS_THE_RUN; `runs`, those from the fault on, where told), or it
    changed no packet - done, NO-TRAFFIC, only where the step moved no data and
    sent none that could be changed: where it did move some, the fault came too
    late for it, by timing alone, and a run again may land it. A run that
    obeyed neither Ctrl-C of two was tried, wherever they came
    (handling_problem)."""
    fault, arg = sc["fault"], sc["arg"]
    if notes.get("ctrl_c_ignored"):
        return None
    if notes.get("not_reached"):
        return "NOT-REACHED"
    if notes.get("mistimed"):
        return "MISTIMED"
    if (not_fired(fault, arg, notes, fired_notes) or one_fault_of_two(fault, notes)
            or fault == "ctrlc" and arg == "countdown" and not notes.get("countdown_pressed")
            or fault in ENDS_THE_RUN and runs == 1
            or sc["step"] == END_CHECK_STEP and end_check_missed(events())):
        return "NOT-FIRED"
    if fault == "corrupt" and not notes.get("corrupted_packets"):
        return "NOT-FIRED" if notes.get("too_late") else "NO-TRAFFIC"
    return None


def handling_problem(fault: str, arg: object, notes: dict, done: bool, runs: int, readout: bool,
                     texts: Callable[[], list[str]]) -> str | None:
    """What the tool's own handling of a fault, or the network spoilt, got
    wrong, as both suites judge it (None for nothing): `done`, whether the
    scenario got to its end (a device converted, a readout kept); `runs`, the
    runs of the tool from the fault on; `readout`, whether the route is a
    readout; `texts`, each run's words, asked for where they are needed. The
    Espressif suite judges two faults besides (badimage and deviceoff at some
    steps): its steps have a second run's resending or reviving to check. Not
    asked where the fault was never tried (untried): there is no handling of
    it to judge."""
    if fault == "ctrlc" and arg in ("once", "apart") and done and runs > 1:
        return "FAIL-STOPPED"     # one Ctrl-C, or two apart, must not stop the run
    if (fault == "hangup" or (fault == "ctrlc" and arg == "countdown")) and runs == 1:
        return "FAIL-NOT-STOPPED"  # the window closed, or Ctrl-C at the countdown, stops it
    if done and notes.get("ctrl_c_ignored"):
        return "FAIL-NOT-STOPPED"  # and Ctrl-C twice, near together, though it stopped later of itself
    # The next run must say why the last one stopped, carrying it on: a
    # readout is never carried on, so says nothing of it.
    if fault == "hangup" and not readout and window_note_missing(texts()):
        return "FAIL-NO-NOTE"
    if fault == "second" and not notes.get("second_refused"):
        return "FAIL-NOT-REFUSED"
    if fault == "second" and done and runs > 1:
        return "FAIL-DISTURBED"    # the run refused must not disturb the first
    return None


# How long a device cut off part way is kept off, at most, waiting for its run
# to ask for it to be switched off and on - a revive: the Espressif suite's at
# its REVIVE_STEPS, a write cut's kept off in the Beken suite's runner (its
# deviceoff argument) - then switched on unasked, for the runs after.
UNSEEN_OFF = 600


def revive_problem(notes: dict, done: bool, runs: int) -> str | None:
    """What a revive got wrong, as every suite judges one (None for nothing):
    a device cut off part way, answering as nothing and kept off, must be
    asked for by its run to be switched off and on (`notes["revive_asked"]`,
    the ask seen) and converted by that same run (`done`, converted; `runs`,
    the runs from the fault on). Switched on unasked, or converted only by a
    later run: FAIL-NOT-REVIVED."""
    if not notes.get("revive_asked") or done and runs > 1:
        return "FAIL-NOT-REVIVED"
    return None


def run_meter_demand(state: dict, firmware: str, suite_kind: kinds.Kind) -> str | None:
    """meter_demand by the kind a run's record (autoflash-state.json) says it
    converted: one with a meter (the S61) must confirm the switch, one without
    (the S20, the Basic Gen5) has nothing to. A run that stopped before it
    knew the kind is held to `suite_kind`, the device the suite runs."""
    kind = kinds.find((state.get("inputs") or {}).get("device_kind"))
    return meter_demand(kind or suite_kind, firmware)
