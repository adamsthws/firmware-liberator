#!/usr/bin/env python3
"""The Beken fault suite: every direction, every step that writes to or waits
on the device, every fault - on emulated Beken devices side by side (beken-emu.sh
device, from the public S61s dump), as tools/espressif/emulator/fault_suite.py
does for the Espressif devices.

    fault_suite.py prep [--first-instance N]
                                        the starting devices: one on the installer,
                                        one on OpenBeken, one on ESPHome, converted by
                                        the tool from the dump
    fault_suite.py prep-update [--first-instance N]
                                        the update scenarios' starting devices: on OpenBeken
                                        and on ESPHome as an earlier release converts them
    fault_suite.py starts [FILE] [--first-instance N] [--again] [--check]
                                        the starting devices FILE's scenarios begin from
                                        (every scenario's without), those not made or
                                        made with other firmware made now, by prep and
                                        prep-update; --again makes them all anew,
                                        --check only says what is not ready
    fault_suite.py check [--instances N,M]
                                        the final firmware, with no faults: each installed
                                        from Sonoff's, then each device taken to the other
                                        and back to Sonoff's (one the tool only reads out:
                                        read out, and a conversion of it turned down), one
                                        read out first, with
                                        inching set in Sonoff's as it begins (CARRIED),
                                        on the two emulators numbered, else on two free ones
                                        (tools/repo/emulator_check.py)
    fault_suite.py list                 every scenario
    fault_suite.py list quick           those of a routine run (QUICK_OUTAGES)
    fault_suite.py list openbeken       those a new OpenBeken build is checked with
                                        (docs/updating-firmware.md)
    fault_suite.py list gate [small]    those the parity gate runs (tools/repo/fault_gate.py):
                                        a routine run's and a cover of the rest; small, a
                                        cover of every scenario
    fault_suite.py batch [FILE] [--first-instance N] [--no-prep]
                                        the scenarios in FILE (one id a line; every
                                        scenario without), skipping those done,
                                        and those its skip.txt names as it runs; the
                                        starting devices they begin from made first
                                        where not ready (`starts`), unless --no-prep,
                                        which refuses, naming the command that makes them
    fault_suite.py report               the latest result of each
    fault_suite.py status [PATH ...] [--ids FILE]
                                        where a batch has got to, from results files (one a
                                        machine): verdicts, those not passed, and how many are
                                        left, with about how long (tools/repo/fault_status.py)
    fault_suite.py found                what each fault and length has found, in the
                                        results here and kept (tools/repo/fault_yield.py)
    fault_suite.py share FILE N...      FILE's scenarios shared out between machines
                                        running N emulators each, to end together:
                                        FILE.1, FILE.2, ... (--times-from DIR: another
                                        machine's suite folders, for their times)

Each scenario: a run of the tool from a starting device (a fresh dump for
Sonoff's firmware, a saved one otherwise); at a point of the step under test,
found by the run's own events - a share of the step's data moved (40%, and
10% and 90% at the steps that write), or the step begun where it moves none:
point, tools/repo/fault_points.py - the fault; then the tool run again, as a
person would - switching the device off and on where the run says to - until
the device is converted, or four runs fail. A point that never came in its
step is NOT-REACHED. Every scenario also checks that the converting run's report says its
end-of-run checks passed, on a device with a meter (the S61) the emulated
meter confirming the relay switched (FAIL-CHECKS if not:
tools/repo/fault_verdicts.py),
that each run left one line a stage on its screen, none of a try that
failed (FAIL-SCREEN if not), that a device converted to OpenBeken or ESPHome
runs this checkout's release of it (FAIL-NOT-LATEST if not), and that no run
met an error the tool did not see coming, though the next converted
(FAIL-UNEXPECTED if one did, as the Espressif suite has it), and that the
device's TLS handshakes with the stub keep their margin of the 20 s its
firmware allows (FAIL-HANDSHAKE-SLOW if not: fault_verdicts.handshake_margin).

The faults: the device switched off for 1 or 30 s (deviceoff), the network
gone - the router off - for 5, 15, 30, 120 or 180 s (outage), as the
Espressif suite's, the tool killed and run again after 1 or 180 s (crash), and
Ctrl-C (ctrlc); where ESPHome raises its own network (K2), the router alone
off for 150 s (fallback), the person joining that network as the run says to
(Person); at N1, the router off until the run gives the installer the Wi-Fi on
its own network (ownnet-given); the installer's writes cut before,
during and after each part (WRITE_PARTS: write_point); at the steps that write, a power cut and
another in the same run as the step's data moves again (double: second_cut),
and the router giving the device
a new address once the step is done (readdress); and at each route's
"apply", the device switched off 10, 50 or 90% of the way through its
bootloader writing the new firmware in - timed off the device's own output.
And at the steps that write, the Espressif suite's tries of the tool's own
handling and of the network spoilt (OWN_HANDLING, NETWORK): Ctrl-C twice, then
the run carried on, started afresh or to the other firmware (cancel);
Ctrl-C twice apart, and at its countdown (ctrlc); the window closed (hangup);
a second run beside it (second); the computer asleep (sleep) or off the
network (pcoff); packets lost (weak) or changed (corrupt); an outage
twice running (double). At B2 the account signed in to
again beside the run (token), and at B4 the disk filling as the backup is
written (diskfull). The readout's read has them too.
And at each step that sends an image the stock bootloader installs - Sonoff's
firmware's (B2), the installer's writes (N2, N3, N4) and OpenBeken's fetch of
ESPHome (O1) - an image it refuses (badimage): the tool sends it spoilt once
(--simulate-bad-image STEP) - fetched whole but failing the bootloader's CRC
check, or from the installer, every CRC good but its firmware not its
header's hash, which only the bootloader checks - so the device starts the
firmware it had again; the scenario passes when the tool sends it again by
itself and the device is converted. Where the device refusing it is on
OpenBeken or the installer, it is also spoilt once more than the run sends it
again (badimage-restart): the run must restart the device itself and go on.

And the network gone inside the end-of-run check, once the device has
answered its first ask (fault_points.end_check, its END_CHECK_ROUTES): the check
must wait for it and pass; one that waited for nobody is NOT-FIRED.

And a stale record of a run planted through the installer on a device on it
(STALE_SAID), which a fresh run from a computer with no records of the device
must neither carry on nor merge into its own (stale_problem).

And the read of Sonoff's settings a conversion carries across, at B4, cut off
(fault_points.settings_scenarios): from a device read out, then given another
setting in the app, which it must end with (settings_scenario:
FAIL-OLD-SETTINGS where it has its backup's, or none).

And readouts (readout_scenarios): of a device fresh from Sonoff's firmware,
with a fault in the read and as Sonoff's firmware is put back, then what a
person does until a whole readout.tar is kept and the device works on Sonoff's
firmware; and of a device on OpenBeken, which must read its first stage alone.

The routes from the installer start from a device a run to ESPHome left
there, found by a new run. At the end of every scenario, as in the
Espressif suite (fault_verdicts.names_judged), the names the device asked
DHCP for and the networks it put out as its station heard them
(access_point.NetworksPutOut) are kept and judged, BAD-NAME where nothing
else failed: never a name not made from its MAC; a converted device's
firmware's own at the end; and where a run went through the installer, as
the run recorded its route, autoflash-recovery-CDEF there.

Each emulator is a device of its own (beken-emu.sh --instance N: autoflash-beken-emu-N),
AUTOFLASH_BEKEN_EMU_WORKERS of them at once (default 2: each takes a core, and the
tool's runs share what is left; one on a computer of one core, as
cpu_load.EMULATOR_CORES counts them), numbered from --first-instance (default 1), as
the Espressif suite's and the attended suite's are, so a batch keeps clear of
another one's emulators on the same computer: one asked to start on an instance
already running refuses (tools/repo/emulator_instances.py), as starting it
afresh would stop the other run's device. Sonoff's firmware restarts by itself once
it has an update, in the emulator as on a real device
(tools/beken/emulator/README.md).

Results: captures/emulation/beken/suite/results.jsonl (another kind's in
suite-<its key>/, AUTOFLASH_BEKEN_EMU_SUITE_DIR for another folder), and each scenario's run
logs and the device's serial output beside it, with what a failure leaves (its
run records, in evidence/), as the Espressif suite's; a scenario run again keeps its
earlier attempts' beside them, numbered (logs/<scenario>.1 the first). A fault that never happened is
NOT-FIRED, not a pass, said last so that it hides no failure
(fault_verdicts.untried), and one that came only once its step was over
MISTIMED (bring). A device converted by an image spoilt on its way that nothing
refused is FAIL-SPOILT-FIRMWARE (a suite's spoilt_firmware). Each result's
notes say how short of memory the computer was; a failure while it was starved
prints "memory-starved", as the device's connections can then fail with nothing
wrong.

This runner runs another emulator's fault suite too, whose devices run on
bekensim: a module of the same names (suite_of lists them), its scenarios,
starts, folders and results its own, judged as these are. Such a suite may
cut the device's power at one of its flash writes (a scenario with a `part`:
write_cut_scenario), armed at the write by bekensim, where it landed read
from the device's serial output: MISTIMED elsewhere, EXPECTED-BRICK only in a
brick window (window_of, bricked), BRICK anywhere else.
"""
from __future__ import annotations

import functools
import json
import os
import queue
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Iterable
from pathlib import Path
from typing import IO, Callable

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO))
from tools.autoflash import account, output  # noqa: E402
from tools.autoflash.output import CTRL_C_LOGGED  # noqa: E402
from tools.autoflash import esphome, esphome_ota, helper_protocol, inching, kinds, openbeken, plans, records  # noqa: E402
from tools.autoflash import run_record  # noqa: E402
from tools.autoflash.routes.helper_steps import facts  # noqa: E402
from tools.autoflash.routes import beken  # noqa: E402
from tools.autoflash.routes.beken import images as beken_images  # noqa: E402
from tools.beken import backup, layouts  # noqa: E402
from tools.beken.emulator import folders  # noqa: E402
from tools.ewelink.stub_cloud import accounts  # noqa: E402
from tools.repo import access_point, batch_workers, cpu_load, disk_space, emulator_cap, emulator_harness, emulator_instances, emulator_stats, emulator_stops, fault_gate, fault_points, fault_status, fault_verdicts, fault_yield, own_build, process_group, prune_captures, saved_starts, scenario_times  # noqa: E402
from tools.repo.earlier_attempts import keep_earlier  # noqa: E402
from tools.repo.memory_pressure import MemoryWatch  # noqa: E402

BK_EMU = REPO / "tools/beken/emulator/beken-emu.sh"
# The kind of device the suite emulates: an S61, from its public dump. Another
# Beken device's flash (AUTOFLASH_BEKEN_EMU_FLASH) is said by
# AUTOFLASH_BEKEN_EMU_FLASH_DEVICE, its key, which its emulator stats are of.
DEVICE = kinds.SONOFF_S61


THIS = sys.modules[__name__]


def suite_of(instance) -> object:
    """The suite `instance` runs in: the one its class names (Instance.suite),
    this module for anything else that stands in for a device.

    A suite is this module, or another emulator's module of the same names
    whose devices run on bekensim, which this module's runner runs: its
    entry points (scenarios' use, batch, starts, needs, record, all_passed,
    report, main, check, check_way) take it as `suite`, this module by
    default, and its Instance names it (Instance.suite), so a scenario's
    body, and save, read it from the device it runs on. What a suite
    provides, each as this module has it:

        Instance        a device, its Wi-Fi and its computer (this module's
                        Instance, with its own `suite`, kind, script and state)
        DEVICE          the family's device, whose family and chip claim the
                        emulators and name the engine and image a result ran on
        STATS_DEVICE    the device it runs, by kind
        OUT, RESULTS    where its logs and its results go
        SAVED, saved, whose, STARTS, needed_starts, start_of,
        recipe_of, start_problem, prep_command, cannot_make, dump_absent,
        keep_for_saving, and a function for each maker STARTS names (prep)
                        its saved starts, what makes them and how they are
                        kept (needs)
        scenarios(quick=False), ROUTES, STILL_STEPS, scenario_point(sc),
        OTHER           its scenarios, their routes and steps, where each
                        fault lands, a firmware's other (cancel-switch)
        BUILT_HERE, latest(firmware), release_of(instance, firmware),
        meter_demand(state, firmware)
                        what a converted device must end on and check
        identity_problem, board_inputs, inputs_problem, copy_problem,
        CHECK_WAYS      its check (check_way)
        CARRIED, STUB_TRUST
                        what is set in Sonoff's firmware, and what the stub's
                        clients trust it by, there and in settings_scenario
        AGAIN_AT        a double's second moment at a step that moves no
                        data, by (route, step, arg) (second_cut)
        sent_again(instance, sc, runs)
                        whether a bad image's run sent it again
                        (bad_image_scenario)
        start_held(instance, sc)
                        why a scenario's start was not what its route means,
                        once its runs are done (NOT-FIRED), or None
        spoilt_firmware(instance, target, sc)
                        why the firmware a converted device holds is not, byte
                        for byte, the one the run was to put on it, or that
                        one spoilt on its way was not refused
                        (FAIL-SPOILT-FIRMWARE), or None
        OWN_SCENARIOS   where it has any, what runs the scenarios of its own,
                        by fault: called as bad_image_scenario is
        NOT_YET         its scenarios left out of every list, each with why
        backup_whole(instance)
                        whether the backup a run took is whole, by its
                        family's manifest (backup_held)
        bricked(instance)
                        whether the device cannot start, after any fault
                        (bricked_now: BRICK)
        cut_of(instance, sc), window_of(sc)
                        a write cut's (a scenario with a `part`): what it
                        cuts on the device as it is, and its brick window
                        (write_cut_scenario)
        HANDSHAKES_JUDGED
                        whether the device's TLS handshakes with its stub
                        are judged (FAIL-HANDSHAKE-SLOW) or only noted
        report(suite)   `report`: its latest results, and what else it says
        GATE, NAMED_LISTS, suite_roots(), migrate(), WORKERS, RUN_LIMIT,
        __doc__         its gate, `list NAME`'s lists, its folders, the
                        setting of how many emulators a batch runs, how long
                        a run may take, its usage

    What stays this module's for every suite: RECOVERY_RUNS, converted,
    inject, cut_power, Person, at_point, recover, the batch's workers, and
    every judge in fault_verdicts."""
    return getattr(type(instance), "suite", None) or THIS


def suite_device() -> kinds.Kind:
    """The kind of the device the suite runs: the one AUTOFLASH_BEKEN_EMU_FLASH_DEVICE
    names, refused where it names none (saved_starts.device_kind), or the S61
    of the public dump the flash is without AUTOFLASH_BEKEN_EMU_FLASH."""
    return saved_starts.device_kind(key=os.environ.get("AUTOFLASH_BEKEN_EMU_FLASH_DEVICE") or DEVICE.key)


STATS_DEVICE = suite_device()
SAVED = folders.SAVED
# Another device's results and prep logs beside the S61's, as the Espressif suite's are.
OUT = Path(os.environ.get("AUTOFLASH_BEKEN_EMU_SUITE_DIR") or saved_starts.results(folders.SUITE, STATS_DEVICE, DEVICE))
RESULTS = OUT / "results.jsonl"
# A made-up eWeLink account: the device's eWeLink is the local stub, which takes any.
# And the emulated home Wi-Fi's details (home_wifi.py's), for a run sending
# them to ESPHome through its own network: given in advance, as for a run nobody
# sits through.
ACCOUNT = ("EWELINK_EMAIL=someone@example.invalid\nEWELINK_PASSWORD=made-up-password\n"
           "AUTOFLASH_WIFI_SSID=AutoflashNet\nAUTOFLASH_WIFI_PASSWORD=autoflash1234\n")

# Each direction's steps that write to or wait on the device, in order. A fault
# lands at a point in its step, found by what the run and the device say
# (point), as the Espressif suite's do: never by how long a step usually takes.
ROUTES = {
    "sonoff>openbeken": ("B2", "N1", "B4", "N3", "K1"),
    "sonoff>esphome": ("B2", "N1", "B4", "N2", "K2"),
    "openbeken>esphome": ("B4", "O1", "K2"),
    "openbeken>sonoff": ("O2", "K3"),
    "esphome>openbeken": ("E1", "K1", "B4"),
    "esphome>sonoff": ("E2", "K3"),
    # A device a run to ESPHome left on the installer, found by a new run.
    "installer>esphome": ("N1", "B4", "N2", "K2"),
    "installer>openbeken": ("N1", "B4", "N3", "K1"),
    "installer>sonoff": ("N1", "B4", "N4", "K3"),
    # A device on the firmware of the release before, updated (prep_update).
    "outdated>openbeken": ("U3", "U4"),
    "outdated>esphome": ("U1", "U2"),
}
# The end-of-run check, after a route's last step: the network gone part way
# through it (fault_points.end_check), on fault_points.END_CHECK_ROUTES' and
# END_CHECK_FAULTS', as the Espressif suite's. The check must wait the device
# out and pass.
END_CHECK_STEP = fault_points.END_CHECK_STEP
# The steps that move no data - waits for a firmware to start and join -
# faulted as they start; every other at `at`% of its data moved
# (output.MovedShare), before it is done, or NOT-REACHED.
STILL_STEPS = {"N1", "K1", "K2", "K3", "U2", "U4"}


# ESPHome starting, in its serial output.
ESPHOME_STARTS = r"\[app:\d+\]: Running through setup\(\)"
# The installer starting, in its serial output (helper_core.c): before it has
# tried the home network.
INSTALLER_STARTS = r"joining the home network; own network only if that fails"
# Where a fault lands but at its step's point (point): the home network
# gone where ESPHome raises its own (fallback) as ESPHome starts, so that it
# cannot join, as a share of K2's wait would be no point at all; and at N1,
# as the installer starts, so that it raises its own network.
FAULT_POINTS = {("K2", "fallback"): [{"serial": ESPHOME_STARTS}],
                ("N1", "ownnet"): [{"serial": INSTALLER_STARTS}]}
# The installer's writes, by the firmware each writes (helper.TITLES' keys),
# each cut before, during and after each of its parts, as the Espressif
# suite's helper writes are (HELPER_WRITES): the download slot's header
# cleared (thc), the body (tap), the header written last (thd), by the
# event each part begins with (helper_steps.phase), and the restart after it.
# A cut anywhere before the header is whole must start the installer again,
# and one after it the new firmware, the run carrying on to it.
WRITE_STEPS = {"N2": "esphome", "N3": "openbeken", "N4": "sonoff"}
WRITE_PARTS = ("thc", "tap", "thd")
# Each part's faults: a power cut before, during and after it, and a kill
# during it - none during the clearing, an erase of one sector the helper
# says nothing of as it goes.
WRITE_FAULTS = (("before", "deviceoff", 1), ("during", "deviceoff", 1), ("after", "deviceoff", 1),
                ("during", "crash", 1))


def write_point(step: str, part: str, when: str) -> tuple[list, list]:
    """Where a cut `when` the installer's `part` of `step` lands (WRITE_PARTS):
    (marks, unless) for fault_points.Watch. During the body, half way through
    its data; during the header, as the helper says it writes it (helper_core.c's
    "writing 0x..+0x..")."""
    plan = WRITE_STEPS[step]
    begins = {"thc": f"{plan}-erase", "tap": f"{plan}-{plan}", "thd": f"{plan}-{plan}_head"}
    after = {"thc": begins["tap"], "tap": begins["thd"], "thd": f"{plan}-restart"}
    began = {"event": "began", "step": step}
    if when == "before":
        marks = [began, {"event": "phase", "phase": begins[part]}]
    elif when == "during":
        marks = [began, {"event": "phase", "phase": begins[part]},
                 {"moved": 50} if part == "tap" else {"serial": r"writing 0x286000\+"}]
    else:
        marks = [began, {"event": "phase", "phase": after[part]}]
    return marks, [{"event": "done", "step": step}]


def scenario_point(sc: dict) -> tuple[list, list]:
    """Where a scenario's fault lands: at one of the installer's writes
    (write_point); carried on elsewhere from N1, once the run's record is on
    the device (RECORD_HELD); at N1 of a route begun on the installer, as it
    begins (ALREADY_STARTED); or at its step's point (point)."""
    if sc.get("write"):
        return write_point(sc["step"], sc["write"], sc["at"])
    if sc["at"] in fault_points.SETTINGS_POINTS:
        return fault_points.settings_point(sc["step"], sc["at"])
    if sc.get("then") == ELSEWHERE and sc["step"] in RECORD_HELD:
        return [{"event": "began", "step": sc["step"]}, *RECORD_HELD[sc["step"]]], [{"event": "done", "step": sc["step"]}]
    if (sc["step"], sc["fault"]) in ALREADY_STARTED and start_of(sc["route"]) == beken_images.INSTALLER:
        return [{"event": "began", "step": sc["step"]}], [{"event": "done", "step": sc["step"]}]
    return point(sc["step"], sc["at"], sc["fault"])


# The points timed by the installer's start-up line (FAULT_POINTS) that a route
# begun on the installer never reaches: its saved device has the installer
# running already, its start said before the run, which then finds it
# answering. There the fault lands as the step begins, before it has found
# it: the router going then, the installer, joined, loses the home network
# and raises its own, as one starting would.
ALREADY_STARTED = {("N1", "ownnet")}


def point(step: str, at, fault: str | None = None) -> tuple[list, list]:
    """Where a fault at `at` of `step`, or of a readout's phase, lands:
    (marks, unless) for fault_points.Watch."""
    if step == END_CHECK_STEP:
        return fault_points.end_check()
    if (step, fault) in FAULT_POINTS:
        return [{"event": "began", "step": step}, *FAULT_POINTS[(step, fault)]], [{"event": "done", "step": step}]
    if step in READOUT_PHASES:
        begins, ends = READOUT_PHASES[step]
        return ([{"event": "phase", "phase": begins}, {"moved": at}], [{"event": "phase", "phase": ends}])
    began, done = {"event": "began", "step": step}, {"event": "done", "step": step}
    return ([began] if step in STILL_STEPS else [began, {"moved": at}]), [done]
# The firmwares built here, whose release a converted device must end on: this
# checkout's (latest; FAIL-NOT-LATEST) - after an update from an earlier
# release's, too.
BUILT_HERE = ("openbeken", "esphome")


def latest(firmware: str) -> str | None:
    """This checkout's release of `firmware` for the device the suite runs (STATS_DEVICE)."""
    return beken.published_version(STATS_DEVICE, firmware)


# The release whose firmware an update's device is on: any before this checkout's.
EARLIER_RELEASE = "v2.3.0"
# Where its tree keeps the dumps and the devices its prep saves.
EARLIER_FIRMWARES = "captures/emulation/beken-firmwares"
EARLIER_SAVED = "captures/emulation/s61/saved"
# Where its prep chooses its instance: always 1, as it takes no --first-instance.
EARLIER_PREP_INSTANCE = "instance = Instance(1)"
# The emulator image its own bk-emu.sh builds or tags, named for it
# (AUTOFLASH_BEKEN_IMAGE, that script's setting): left to its default, the
# shared autoflash-beken-emu, it moves that tag to its own older image under
# every other suite on the machine (seen on a test machine).
EARLIER_IMAGE = f"autoflash-beken-emu-{EARLIER_RELEASE}"
# The Docker network its emulator makes for instance N, which its prep leaves
# behind (seen twice on a test machine): removed once it is done.
EARLIER_NETWORK = "autoflash-beken-{n}"
# The containers its emulator runs for instance N (its Instance's names), which
# a batch told to stop while its prep runs stops with its own.
EARLIER_CONTAINERS = ("autoflash-s61-{n}", "autoflash-s61-computer-{n}")
# How long its --rm containers may take to go once stopped.
EARLIER_NETWORK_EMPTY_WITHIN = 10
# The outages as the Espressif suite's, each length where it can lead somewhere
# the others do not: within the tool's shortest timeouts, past them, and long
# enough for ESPHome to raise its own network (a minute or two).
OUTAGES = (5, 15, 30, 120, 180)
# A routine run's outages (list quick), as the Espressif suite's: the shortest
# and the longest.
QUICK_OUTAGES = (OUTAGES[0], OUTAGES[-1])
CORE = ([("deviceoff", 1), ("deviceoff", 30)] + [("outage", s) for s in OUTAGES]
        + [("crash", 1), ("crash", 180), ("ctrlc", "once")])
# Where a firmware raises its own network when it cannot join the home one:
# ESPHome, at K2. There the router stays off 150 s (fallback), the run sets it
# up through its own network, the person joining it when the run says to. The
# installer, at N1, has the router off until the run gives it the Wi-Fi on its
# own network (ownnet-given, as the Espressif suite's at C3), the router back as
# it does: 150 s alone ended before N1's wait for it on the home network, and
# the installer, back on it, was never looked for on its own (NOT-FIRED).
FALLBACK_STEPS = {"K2"}
OWNNET_STEPS = {"N1"}
# How long the router stays off at most for ownnet-given, waiting for the run
# to give the Wi-Fi: its waits for the installer, then a person's to join.
OWNNET_WAIT = 900
# At the steps that write, the riskiest moments too: just begun, nearly done.
TIMING = [("deviceoff", 1), ("crash", 1)]
# The tool's own handling, the same at every step, as the Espressif suite's
# (its cancel, hangup, sleep, pcoff and OWN_HANDLING): tried where it matters
# most, at the steps that write. Ctrl-C twice, then the run carried on
# (continue), started again (new, --new) or to the other firmware (switch);
# Ctrl-C twice apart, which must not stop it (FAIL-STOPPED), and at the
# countdown it asks after one, which must (FAIL-NOT-STOPPED); the window
# closed, which must stop it and be said by the next run (FAIL-NO-NOTE); a
# second run beside it, which must be refused (FAIL-NOT-REFUSED) and leave it
# be (FAIL-DISTURBED); the computer asleep for 10 minutes, or off the network
# for 30 s or 2 minutes.
OWN_HANDLING = [("cancel", "continue"), ("cancel", "new"), ("ctrlc", "apart"), ("ctrlc", "countdown"),
                ("hangup", "continue"), ("second", "run"), ("sleep", 600), ("pcoff", 30), ("pcoff", 120)]
# The network between this computer and the device spoilt, as the Espressif
# suite's: one packet in ten lost for a minute (weak); a packet changed, its
# checksum made good, so only the tool's and the device's own checks can tell
# (corrupt, NO-TRAFFIC where none was); a power cut, or an outage, then
# another as the step's data moves again after it (double: second_cut).
NETWORK = [("weak", 60), ("corrupt", "once"), ("double", "deviceoff-1"), ("double", "outage-30")]
# Where Ctrl-C twice can switch to the other firmware (cancel-switch, where a
# route converts from there: fault_verdicts.switch_offered); and what a run
# says, refusing to switch part way, to start again with --new.
OTHER = {"openbeken": "esphome", "esphome": "openbeken"}
SWITCH_REFUSED = "cannot switch to"
# The scenarios that cannot pass yet, each with why, its issue first, left out
# of every list until it is fixed (fault_gate.left_out): none here.
NOT_YET: dict[str, str] = {}
# How long the countdown after one Ctrl-C waits in the emulator, for the
# second to land in it (ctrlc-countdown; prompts.countdown_carry_on).
COUNTDOWN = 30
# Ctrl-C twice apart: past the countdown's own wait, as the Espressif suite's.
APART = 11
# Where the run sends through eWeLink, and the account is signed in to again
# beside it, each sign-in ending the one before (token-login): Sonoff's update.
TOKEN_STEPS = {"B2"}
# Where the backup is written (B4), and the disk fills as it is: the run must
# never go on without all of it (diskfull, FAIL-BAD-BACKUP).
DISKFULL = ("sonoff>openbeken", "B4")
RUN_LIMIT = 1500       # seconds one run of the tool may take
# How long a watch inside the device's container (Instance.in_emulator) may
# take past its own limit to say where it found its point, before its docker
# exec is taken for one Docker never ran; and the limit of one with no point
# to wait for, a cut armed at once (cut_at).
IN_EMULATOR_MARGIN = 120
CUT_AT_LIMIT = 30
# The device's TLS handshakes with its stub judged against its firmware's 20 s
# (judged: FAIL-HANDSHAKE-SLOW), as a Beken device's limit is known.
HANDSHAKES_JUDGED = True
# The setting that says how many emulators a batch runs at once.
WORKERS = "AUTOFLASH_BEKEN_EMU_WORKERS"
# Seconds EARLIER_RELEASE's prep may take (prep_update): its three runs of the tool, and the starts between;
# a batch waits for a making longer (saved_starts.MAKER_WAIT).
EARLIER_PREP_LIMIT = 4 * RUN_LIMIT
RECOVERY_RUNS = 4      # runs after the fault before a scenario fails
ONLINE_WITHIN = 300    # seconds a device has to be online once started or back, on Sonoff's firmware or another
# The steps whose image the stock bootloader installs, and the tool can send
# spoilt (--simulate-bad-image STEP): Sonoff's firmware's, the installer's
# writes, and OpenBeken's fetch of ESPHome.
BAD_IMAGE_STEPS = {"B2", "N2", "N3", "N4", "O1"}
# Those of them where the device, refusing the image, is on firmware the tool
# can restart - OpenBeken, or the installer (POST /restart?again=1): there the
# image is spoilt once more than the run sends it again (runner.GO_BACK_LIMIT,
# 2), so the run restarts the device - as a person switching it off and on
# would - and sends it afresh (badimage-restart). Restarted, the installer's
# bootloader tries the image in the slot again, refuses it again, and starts
# the installer, which is sent it whole. Not B2's: refused, the device is on
# Sonoff's firmware, which has no restart (docs/espressif-research.md, "No
# restart command").
RESTART_IMAGE_STEPS = {"N2", "N3", "N4", "O1"}
SPOILT_PAST_LIMIT = 3
# ESPHome in safe mode (safemode-ten), as the Espressif suite has it: a device
# on ESPHome switched off within a minute of starting until it takes that for
# a boot loop - ten starts in a row - and starts its update service alone, on
# LibreTiny's port; then the tool to each other firmware.
SAFE_MODE_ROUTES = ("esphome>openbeken", "esphome>sonoff")
SAFE_MODE_CUTS = 12          # cuts before the scenario gives up on safe mode
SAFE_MODE_ANSWERS = 55.0     # seconds its update service has to answer after a start
# A build of its own (ownbuild-replaced), as the Espressif suite has it: a
# device on ESPHome given one as an ESPHome builder that adopted it installs it
# (tools/repo/own_build.py); then the tool to ESPHome, which must leave it be,
# and with --replace-own-build put the published build back - an update, from
# "your own build" (routes/update.replace_own_build), so judged on its steps.
OWN_BUILD_ROUTE = "esphome>esphome"
OWN_BUILD_JUDGED_AS = "outdated>esphome"
OWN_BUILD_STARTS = 400.0     # seconds for the device to start its build of its own, the bootloader writing it in
# A new OpenBeken build's check: each thing this project's driver and patches
# do on it, once - its Wi-Fi and settings taken from Sonoff's on its first
# start (K1 after N3), fetching ESPHome (O1), and Sonoff's firmware through
# its driver's command (O2), and installed from ESPHome (K1).
OPENBEKEN_CHECK = ["sonoff>openbeken:K1:crash-1", "openbeken>esphome:O1:badimage-once", "openbeken>sonoff:O2:crash-1",
                   "esphome>openbeken:K1:crash-1"]

# Readouts (cli.py readout, unattended, docs/readouts.md) of a device fresh from
# Sonoff's firmware: each phase where the fault matters most, the run's events
# (output.PHASES) as it starts and ends.
# The read is 256 paced chunks of 16 KB. Putting Sonoff's firmware back is the
# readout OpenBeken fetching it, then the bootloader writing it in and
# Sonoff's firmware starting: its faults land at 10% of the fetch, the part
# only the readout has - the bootloader's write is the conversions' own, cut
# in their apply scenarios.
READOUT_PHASES = {"read": ("read", "read-done"), "back": ("back", "back-done")}
READOUT_FAULTS = [("read", "deviceoff", 1, 40), ("read", "outage", 30, 40), ("read", "crash", 1, 40),
                  ("back", "deviceoff", 1, 10), ("back", "outage", 30, 10)]
# And in the read, the longest phase, what a conversion's steps that write
# have (OWN_HANDLING, NETWORK): the tool's own handling, the network spoilt,
# Ctrl-C once, the account signed in to again beside it; the device at a new
# address as the read ends; and the disk filling as the readout is written,
# at its end. Not Ctrl-C at the countdown: a readout asks after a Ctrl-C only
# at its next question (readout.py), so an unattended one counts down to none
# (tools/repo/fault_coverage.py NOT_EVERYWHERE).
READOUT_HANDLING = [fault for fault in OWN_HANDLING if fault != ("ctrlc", "countdown")]
READOUT_FAULTS += [("read", fault, arg, 40) for fault, arg in
                   READOUT_HANDLING + NETWORK + [("ctrlc", "once"), ("token", "login"), ("readdress", "new")]]
READOUT_FAULTS += [("read", "diskfull", "once", 40)]
READOUT = "readout.tar"
# A readout of every device in the account (readout --all) the stub lists
# beside the S61, made up (stub_cloud.accounts), each sent to the API beside the
# device and judged by what it was asked and kept, as the Espressif suite's
# are: in each account, and in the mixed one with a fault in the S61's read.
READOUT_ALL = "sonoff>readout-all"
# A route's target that is a readout, not a conversion: no conversion's checks after it.
READOUTS = ("readout", "readout-all")
# A conversion cut off at each step the installer runs, the tool crashed,
# then carried on with this computer's records of the device's runs taken
# away, as on another computer (fault_verdicts.go_elsewhere), and with no
# firmware given: the device's own record of its run, which N1 writes as the
# installer first answers, says which (run_record.py). As the Espressif
# suite's ELSEWHERE_STEPS; timed as any crash at 40% of its step. The moves
# between converted firmwares have no installer, so no record to carry them on.
ELSEWHERE_STEPS = {"sonoff>esphome": ("N1", "B4", "N2"), "sonoff>openbeken": ("N1", "B4", "N3")}
ELSEWHERE = "elsewhere"
# At N1, where the record is first written (keep_record), cut once it is: as
# N1 begins there is none yet, as on an Espressif device before C3's, and a run
# carried on then is rightly asked which firmware.
RECORD_HELD = {"N1": [{"event": "phase", "phase": "run-record"}]}
# How long a run carried on elsewhere waits for the installer to be up first,
# at most: N1's own wait for it (helper.STARTS_WITHIN).
ELSEWHERE_WAIT = 180.0
# The installer up, as its serial output says (fault_points marks): on the
# home network. The serial log begins afresh with each scenario
# (Instance.reset), on Sonoff's firmware, which says nothing of the kind.
INSTALLER_UP = [{"serial": r"joined the home network"}]
# A stale record of a run on a device on the installer, planted through its
# POST /write in the record's place (/info's "run record") - where Sonoff's
# updater keeps the slot's end for a later run's installer to find - then a
# fresh run to ESPHome (STALE_ROUTE), given --firmware but not --new, which
# would leave any record out by itself, on a computer with no records of the
# device (fault_verdicts.go_elsewhere), so that the device's record is what
# it goes by (source.installer_left_by). Of an earlier run of this device,
# over ("complete": a run's history, as each run's helper leaves it), to the
# firmware the run is given, so that only its being over keeps it from being
# carried on; and of another run under way ("running"), to the other firmware,
# saying a backup was taken and Sonoff's firmware written over, left out as
# --firmware names another (run_record.to_carry_on: the same firmware would
# carry it on, rightly, as the elsewhere scenarios do). Neither may be carried
# on, its run say why (STALE_SAID), the device end with the run's own record,
# nothing of the planted one merged in (run_record.Record.merged), the run take
# its own backup, and convert (stale_problem).
STALE_ROUTE = "installer>esphome"
STALE = "stale"
STALE_SAID = {run_record.COMPLETE: run_record.OVER, run_record.RUNNING: run_record.LEFT_OUT}
# The planted record's run, made up: no run here has it.
STALE_RUN, STALE_BEGUN = "0123456789ab", "2026-01-01"
# What a run says as it sends the installer again, the device back on
# Sonoff's firmware (installer.resend_if_gone_back), as the Espressif suite
# follows it (SAID["installer_again"]).
INSTALLER_AGAIN = "sending the installer again"
READOUT_ALL_FAULTS = [("read", "deviceoff", 1), ("read", "crash", 1)]


def sid(route: str, step: str, fault: str, arg, at: int = 40) -> str:
    return f"{route}:{step}{'' if at == 40 else f'@{at}'}:{fault}-{arg}"


def scenarios(quick: bool = False) -> list[dict]:
    """Every scenario; `quick`, a routine run's: the outages only at QUICK_OUTAGES."""
    found = []
    for route, steps in ROUTES.items():
        for step in steps:
            for fault, arg in CORE:
                if quick and fault == "outage" and arg not in QUICK_OUTAGES:
                    continue
                found.append(dict(id=sid(route, step, fault, arg), route=route, step=step,
                                  fault=fault, arg=arg, at=40))
            if step in beken.DESTRUCTIVE_STEPS:
                for at in (10, 90):
                    for fault, arg in TIMING:
                        found.append(dict(id=sid(route, step, fault, arg, at), route=route, step=step,
                                          fault=fault, arg=arg, at=at))
                # The tool's own handling and the network spoilt (OWN_HANDLING,
                # NETWORK); and the device at a new address once it is sent, as a
                # router may give it.
                switch = fault_verdicts.switch_offered(beken, route, step, OTHER)
                for fault, arg in (OWN_HANDLING + NETWORK + [("readdress", "new")]
                                   + ([("cancel", "switch")] if switch else [])):
                    found.append(dict(id=sid(route, step, fault, arg), route=route, step=step,
                                      fault=fault, arg=arg, at=40))
            if step in TOKEN_STEPS and route.startswith("sonoff>"):
                found.append(dict(id=sid(route, step, "token", "login"), route=route, step=step,
                                  fault="token", arg="login", at=40))
            if (route, step) == DISKFULL:
                found.append(dict(id=sid(route, step, "diskfull", "once"), route=route, step=step,
                                  fault="diskfull", arg="once", at=40))
            if step in FALLBACK_STEPS:
                found.append(dict(id=sid(route, step, "fallback", 150), route=route, step=step,
                                  fault="fallback", arg=150, at=40))
            if step in OWNNET_STEPS:
                found.append(dict(id=sid(route, step, "ownnet", "given"), route=route, step=step,
                                  fault="ownnet", arg="given", at=40))
            for part in WRITE_PARTS if step in WRITE_STEPS else ():
                for when, fault, arg in WRITE_FAULTS:
                    if part == "thc" and when == "during":
                        continue
                    found.append(dict(id=sid(route, f"{step}{part}", fault, arg, when), route=route, step=step,
                                      write=part, fault=fault, arg=arg, at=when))
        # An image the bootloader refuses, sent again: in the route's order,
        # never a set's, which changes from one run of Python to the next.
        for step in [step for step in steps if step in BAD_IMAGE_STEPS]:
            found.append(dict(id=sid(route, step, "badimage", "once"), route=route, step=step,
                              fault="badimage", arg="once", at=40))
        for step in [step for step in steps if step in RESTART_IMAGE_STEPS]:
            found.append(dict(id=sid(route, step, "badimage", "restart"), route=route, step=step,
                              fault="badimage", arg="restart", at=40))
        # The device switched off while its bootloader writes the new firmware in:
        # timed off the device's own output, a share of the way through the write.
        for at in (10, 50, 90) if set(steps) & beken.DESTRUCTIVE_STEPS else ():
            found.append(dict(id=sid(route, "apply", "deviceoff", 1, at), route=route, step="apply",
                              fault="deviceoff", arg=1, at=at))
        if route in SAFE_MODE_ROUTES:
            found.append(dict(id=sid(route, "start", "safemode", "ten"), route=route, step="start",
                              fault="safemode", arg="ten", at=40))
    found += fault_points.end_check_scenarios("beken", sid, quick, QUICK_OUTAGES, STATS_DEVICE.has_relay)
    found += fault_points.settings_scenarios("beken", sid, quick, QUICK_OUTAGES, bool(STATS_DEVICE.inching))
    found.append(dict(id=sid(OWN_BUILD_ROUTE, "start", "ownbuild", "replaced"), route=OWN_BUILD_ROUTE,
                      step="start", fault="ownbuild", arg="replaced", at=40))
    for route, steps in ELSEWHERE_STEPS.items():
        for step in steps:
            found.append(dict(id=sid(route, step, "crash", 1) + f"-then-{ELSEWHERE}", route=route, step=step,
                              fault="crash", arg=1, at=40, then=ELSEWHERE))
    for status in STALE_SAID:
        found.append(dict(id=sid(STALE_ROUTE, "start", STALE, status), route=STALE_ROUTE, step="start",
                          fault=STALE, arg=status, at=40))
    return found + readout_scenarios()


def readout_scenarios() -> list[dict]:
    """A readout of a device fresh from Sonoff's firmware, unattended; the same
    with a fault in each phase where it matters most (READOUT_FAULTS); and one
    started on a device on OpenBeken, which must read its first stage alone."""
    def one(route: str, step: str, fault: str, arg, at: int = 40) -> dict:
        return dict(id=sid(route, step, fault, arg, at), route=route, step=step, fault=fault, arg=arg, at=at)
    return [one("sonoff>readout", "start", "none", "unattended"),
            *(one("sonoff>readout", step, fault, arg, at) for step, fault, arg, at in READOUT_FAULTS),
            # Its reading firmware sent spoilt: refused by the bootloader, the
            # device back on Sonoff's, and read whole by the next run.
            one("sonoff>readout", "start", "badimage", "once"),
            one("openbeken>readout", "start", "none", "first-stage"),
            *(one(READOUT_ALL, "start", "none", account) | {"account": account} for account in accounts.ACCOUNTS),
            *(one(READOUT_ALL, step, fault, arg) | {"account": "mixed"} for step, fault, arg in READOUT_ALL_FAULTS)]


def converted(log: Path) -> bool:
    """Whether the last run in a scenario's log (tool.log, each run after a
    fault_verdicts.RUN_MARK line) ended with the device converted, as the
    Espressif suite judges it: by the run's own word
    (fault_verdicts.run_result, which says why that and not the steps its
    record has done)."""
    try:
        return fault_verdicts.converted(fault_verdicts.run_result(log.read_text(encoding="utf-8", errors="replace")))
    except OSError:
        return False


def route_after(route: str, switched: bool, other: dict[str, str] | None = None) -> str:
    """The route a scenario's device is judged on - its firmware's release, its
    names: `route`, or after a switch
    to the other firmware (cancel-switch, `other`'s: a suite's OTHER, this
    module's unless given) a conversion to that one - from the
    firmware an update's device ran (outdated>esphome's ESPHome), which takes
    no update's steps but a conversion's."""
    source, target = route.split(">")
    if not switched:
        return route
    return f"{target if source == 'outdated' else source}>{(OTHER if other is None else other)[target]}"


def meter_demand(state: dict, firmware: str) -> str | None:
    """What the end-of-run checks of a run to `firmware` must find of the meter
    (fault_verdicts.run_meter_demand), the suite's device's where the run's
    record gives no kind."""
    return fault_verdicts.run_meter_demand(state, firmware, STATS_DEVICE)


def identity_problem(state: dict, firmware: str) -> str | None:
    """What is wrong with how a run to `firmware` kept the device's Sonoff
    identity, by its report: nothing, as the Beken route keeps none in the
    firmware it installs (the ESP8266's check judges its own, check.py)."""
    return None


# The firmwares whose fan the check sets at each of its speeds (check_way):
# none, as no Beken kind has a fan (Kind.fan_speeds), so this suite has no
# fan_problem. The ESP8266's check has its own (check.py).
FAN_FIRMWARES: tuple[str, ...] = ()
# What the check sets in Sonoff's firmware as a way begins (set_in_app), to be
# on every firmware after (carried_problem): inching, which every Beken kind the
# tool converts has carried across (Kind.inching). None has interlock.
CARRIED = "inching" if STATS_DEVICE.inching else ""
# Whether going back to Sonoff's firmware writes the backup's settings with it:
# not here, where no step writes the device's own data, so it has what was last
# set there. The ESP8266's does (its check.py).
BACK_AS_BACKED_UP = False
# What the stub's clients in the device's container trust it by: its CA.
STUB_TRUST = {"SSL_CERT_FILE": "/state/ca.crt"}
# The firmwares the check asks to learn a radio code: none, as no Beken kind
# has a radio chip on its serial line (Kind.serial_radio), so this suite has
# no radio_problem. The ESP8266's check has its own too.
RADIO_FIRMWARES: tuple[str, ...] = ()
# The firmwares the check switches a light on: none, as no Beken kind has a
# chip that drives one on its serial line (Kind.serial_light), so this suite
# has no light_problem. The ESP8266's check has its own too.
LIGHT_FIRMWARES: tuple[str, ...] = ()


class Instance:
    """One emulated device, its Wi-Fi and its computer."""

    kind = STATS_DEVICE   # the device emulated, which its names are judged as (name_problems)
    CONTAINER_STEM = "autoflash-beken-emu"   # its containers' and network's names, as beken-emu.sh --instance N's
    suite = THIS          # the suite it runs in, whose tables its scenarios read (suite_of; check_way)

    def __init__(self, n: int, crew: batch_workers.Workers | None = None):
        self.n = n
        # The batch's workers, which keep what it has started, for a batch told to stop.
        self.crew = crew or batch_workers.printing()
        self.device = self.network = f"{self.CONTAINER_STEM}-{n}"
        self.computer = f"{self.CONTAINER_STEM}-computer-{n}"
        self.state = folders.state(n)
        self.before: set[Path] = set()   # runs the starting device came with, not this scenario's
        self._mac: str | None = None     # its MAC, once read (mac)
        self.start_failed: str | None = None   # why the last start() could not bring the device up
        # Whether its runs name the device (--device-mac): a scenario's that says so (run_scenario).
        self.named = False
        # Whether its scenario's start is the installer up on its own network (the suite's NAMED_STARTS).
        self.own_network_start = False
        self.since = 0   # how long the stub's log was as the device last started
        self.env = {key: value for key, value in os.environ.items() if key != "AUTOFLASH_BEKEN_EMU_NETWORK"}
        self.env["AUTOFLASH_BEKEN_EMU_COMPUTER"] = self.computer
        self.starts = self.new_starts()
        # Whether its emulator stopped by itself, in what runs on it (begin(), by what does).
        self.stops = emulator_stops.Stops(lambda: self.state / "serial.log")

    def new_starts(self) -> emulator_harness.EmulatorStarts:
        """Whether anything but the suite starts the device's container again,
        as the Espressif suite's scenario does (emulator_harness): a scenario's
        own, begun by reset(). The suite starts the container once, there; no
        scenario of it restarts it."""
        return emulator_harness.starts_of(self.device, "/run/autoflash-beken-emu/dnsmasq.log")

    def command(self, *args) -> list[str]:
        return [str(BK_EMU), "--instance", str(self.n), *args]

    def sh(self, *args, timeout=None, check=False):
        return subprocess.run(self.command(*args), env=self.env, capture_output=True, text=True,
                              timeout=timeout, check=check)

    def stop(self) -> None:
        """The computer's container and the device's stopped, and gone before one
        of the same name is started again; raises where that cannot be told
        (emulator_harness.stop): the next is never started over a live one."""
        # Long enough for the device to keep its flash as it stops (device_bekensim.py).
        self.crew.stop_containers(self.computer, self.device)
        # The API beside it (beken-emu.sh computer) goes too: its watcher would
        # take it away only after the device has gone, and the next scenario's
        # computer could find it still there, keeping what it is sent in the
        # state reset() is about to clear.
        emulator_harness.remove(f"{self.device}-api")
        self.crew.release(f"{self.device}-api")

    def finish(self) -> None:
        """stop() for good: the device's Docker network removed too, once nothing
        is on it (beken-emu.sh stop, which names it exactly)."""
        emulator_harness.cleaned_up(print, self.stop, lambda: self.sh("stop", timeout=120))

    def reset(self, start: str) -> None:
        """The device as `start` (sonoff: the dump, untouched; else saved by prep)."""
        self.starts = self.new_starts()   # a scenario of its own, which a stop that fails is the first thing of
        # Whether the device is still there is unknown where the stop fails, and it may have taken it: the
        # harness's error (restarted_verdict), as the Espressif suite's LOSTAPP stop is.
        self.starts.stopped_by_suite(self.stop)
        self.stops.replaced()   # its serial log goes with its state
        folders.clear(self.state)
        self._mac = None
        if start != "sonoff":
            shutil.copytree(self.suite.saved(start), self.state)
        (self.state / "work/captures").mkdir(parents=True, exist_ok=True)
        (self.state / "work/captures/tool.env").write_text(ACCOUNT, encoding="utf-8")
        self.before = {fault_verdicts.filed_as(path) for path in self.all_runs()}

    def dhcp_log(self) -> str:
        """Every address the router gave the device and any it gave back, as
        its dnsmasq logged them: gone with the container, so empty where none
        is running (emulator_harness.EmulatorStarts)."""
        return self.starts.dhcp_log()

    def mac(self) -> str | None:
        """The device's Wi-Fi MAC, which its names are made from: its factory
        record's, in its flash (backup.mac_from), read once a scenario (reset).
        None where unread."""
        if self._mac is None:
            def read(start: int, size: int) -> bytes:
                with open(self.state / "flash.bin", "rb") as flash:
                    flash.seek(start)
                    return flash.read(size)
            try:
                self._mac = backup.mac_from(read)
            except (OSError, ValueError):
                return None
        return self._mac

    def deviceid(self) -> str:
        """The device's id, as it told its stub (cloud_stub.remember)."""
        (deviceid,) = json.loads((self.state / "stub-reported.json").read_text(encoding="utf-8"))
        return deviceid

    def dhcp_names(self) -> list[str]:
        """The names the device asked its router's DHCP for, in order, repeats
        folded (fault_verdicts.dhcp_names): none where its MAC is unread."""
        return fault_verdicts.dhcp_names(self.dhcp_log(), self.mac())

    def networks(self) -> list[str]:
        """The networks the device put out since its emulator started, as its
        station heard them, in order, repeats folded
        (access_point.NetworksPutOut, kept by device_state.py)."""
        return fault_verdicts.folded(access_point.NetworksPutOut.for_state(self.state).read())

    def sonoffs_networks(self) -> frozenset[str]:
        """The names of its own Sonoff's firmware put its network out under,
        each time while that ran: none here, as no Beken device's was seen
        to put one out unasked; an ESP8266's does (esp8266/check.py)."""
        return frozenset()

    def name_problems(self, target: str, notes: dict | None = None) -> list[str]:
        """What is wrong of the names the device asked DHCP for and the
        networks it put out, kept in `notes`, as every suite judges them at a
        scenario's end (fault_verdicts.names_judged): at the end `target`'s,
        and where one of this scenario's runs went through the installer, as
        the run recorded its route, by its interim name too: by its network's,
        on a start whose installer is up on its own network, its Wi-Fi unread
        (own_network_start), which never asks DHCP."""
        return fault_verdicts.names_judged({} if notes is None else notes, self.mac(), self.kind,
                                           self.dhcp_names(), self.networks(), target,
                                           [log.parent for log in self.runs()], self.own_network_start,
                                           self.sonoffs_networks())

    def lease(self) -> str | None:
        """The device's address: its lease, or - released while it goes on
        using the address, as ESPHome does on rejoining after its network was
        gone - the last its router gave it."""
        leases = emulator_harness.container_file(self.device, "/run/autoflash-beken-emu/leases")
        # Docker did not say where it is: not none (a device that is not there), as the Espressif suite's
        # address(), and no second read of what it would not say.
        log = None if leases is None else self.dhcp_log()
        if leases is None or self.starts.log_unread:
            raise emulator_harness.DockerSilent(f"Docker did not say where the device in {self.device} is")
        return fault_verdicts.device_address(leases, log)

    def answering(self) -> bool:
        address = self.lease()
        if not address:
            return False
        try:
            with socket.create_connection((address, 80), timeout=3):
                return True
        except OSError:
            return False

    def stub_said(self) -> bytes:
        try:
            return (self.state / "stub.log").read_bytes()
        except OSError:
            return b""

    def online(self, since: int | None = None) -> bool:
        """Sonoff's firmware in its eWeLink: the time zone it asks once there -
        since the stub's log was `since` bytes long, else since the device last
        started (start): the log goes on from one start to the next."""
        return b'"TZ":{' in self.stub_said()[self.since if since is None else since:]

    def account(self, sc: dict, folder: Path) -> None:
        """The scenario's account, as the stub lists it and the API beside the
        device holds it - the device alone, unless a readout of every device
        names one (stub_cloud.accounts), as the Espressif suite's run_tool
        sets them: its other devices (AUTOFLASH_EMU_STUB_OTHERS, listed in
        `folder`), in the enough account the products the API has enough of
        (AUTOFLASH_API_ENOUGH), and in the many account the API taking one
        readout a minute, so its limit is reached however slowly they come."""
        for setting in ("AUTOFLASH_EMU_STUB_OTHERS", "AUTOFLASH_API_ENOUGH", "AUTOFLASH_LOCAL_READOUT_LIMIT",
                        "AUTOFLASH_EMULATOR_COUNTDOWN"):
            self.env.pop(setting, None)
        # The countdown after one Ctrl-C long enough for a second to land in it.
        if (sc.get("fault"), sc.get("arg")) == ("ctrlc", "countdown"):
            self.env["AUTOFLASH_EMULATOR_COUNTDOWN"] = str(COUNTDOWN)
        name = sc.get("account")
        if not name:
            return
        listed = folder / "others.json"
        listed.write_text(json.dumps(accounts.ACCOUNTS[name], indent=1) + "\n", encoding="utf-8")
        self.env["AUTOFLASH_EMU_STUB_OTHERS"] = str(listed)
        if name == "enough":
            self.env["AUTOFLASH_API_ENOUGH"] = ",".join(
                [self.suite.STATS_DEVICE.example_product_model, accounts.ACCOUNTS["enough"][0]["productModel"]])
        if name == "many":
            self.env["AUTOFLASH_LOCAL_READOUT_LIMIT"] = "1"

    def start(self, firmware: str, wait: float = ONLINE_WITHIN) -> bool:
        self.crew.register(self.device, self.computer)   # no API beside the device: tool() starts one
        started = True
        self.start_failed = None
        self.since = len(self.stub_said())
        try:
            self.sh("device", timeout=600, check=True)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
            # No device: why is kept (start_failed), for the scenario to raise: the harness's error, never
            # a verdict on the device, and never lost with the reason (run_scenario).
            started = False
            said = exc.stderr[-300:] if isinstance(exc, subprocess.CalledProcessError) and exc.stderr else ""
            self.start_failed = f"beken-emu.sh device failed: {exc!r} {said}".strip()
        # The container as it came up, before it is waited for: a restart then is seen. (Two starts
        # with no starting() between look like a restart from outside: the suite's own say it first.)
        self.starts.seen()
        return started and self.ready(firmware, wait)

    def ready(self, firmware: str, wait: float = ONLINE_WITHIN) -> bool:
        deadline = time.monotonic() + wait
        while time.monotonic() < deadline:
            if (self.online() if firmware == "sonoff" else self.answering()):
                return True
            time.sleep(3)
        return False

    def power(self, how: str) -> None:
        self.sh("power", how, timeout=60, check=True)

    def router(self, how: str) -> None:
        """The home Wi-Fi's router "off" or "on" (beken-emu.sh router)."""
        self.sh("router", how, timeout=60, check=True)

    def in_emulator(self, spec: dict, run: subprocess.Popen | None = None) -> dict:
        """A point followed inside the device's container, its action brought
        there the moment it comes (fault_points.in_emulator: this checkout's
        fault_points.py on the stdin of the container's own Python), on
        `spec` with the device's state as the container has it (/state: its
        serial log, its computer's captures in /state/work/captures). Told
        to stop once `run` has ended. What the watch said, or {"state":
        "failed", "error": ...} where it said nothing: its stop file then left
        there, so that a watch still going brings nothing later, which nothing
        would end. Raises DockerSilent
        where Docker does not start it, or its exec has not ended
        IN_EMULATOR_MARGIN past the watch's own limit - with no run to end
        it (a cut armed, cut_at), nothing else would."""
        stop = f"point-stop-{os.getpid()}-{threading.get_ident()}-{time.time_ns()}"
        spec = {"captures": "/state/work/captures", "serial": "/state/serial.log", "stop": f"/state/{stop}",
                "limit": suite_of(self).RUN_LIMIT, **spec}
        deadline = time.monotonic() + spec["limit"] + IN_EMULATOR_MARGIN
        try:
            with open(fault_points.__file__, "rb") as source:
                watching = subprocess.Popen(["docker", "exec", "-i", self.device, "python3", "-I", "-",
                                             json.dumps(spec)], stdin=source, stdout=subprocess.PIPE,
                                            stderr=subprocess.PIPE, text=True)
        except OSError as exc:
            raise emulator_harness.DockerSilent(f"docker exec in {self.device}: {exc}") from exc
        try:
            while watching.poll() is None:
                if run is not None and run.poll() is not None:
                    (self.state / stop).touch()   # the watch's own state folder: it sees it at its next look
                    break
                if time.monotonic() > deadline:
                    (self.state / stop).touch()   # a watch that did start ends at its next look
                    watching.kill()
                    try:
                        watching.communicate(timeout=10)
                    except (OSError, subprocess.TimeoutExpired):
                        pass
                    raise emulator_harness.DockerSilent(
                        f"docker exec in {self.device}: no end {spec['limit'] + IN_EMULATOR_MARGIN} s on")
                time.sleep(0.2)
            out, err = watching.communicate(timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            watching.kill()
            out, err = watching.communicate()
        try:
            found = json.loads(out.strip().splitlines()[-1])
        except (IndexError, ValueError):
            (self.state / stop).touch()
            return {"state": "failed", "error": (err or out).strip()[-300:]}
        (self.state / stop).unlink(missing_ok=True)
        return found

    def cut_at(self, spec: str) -> str:
        """A power cut armed now at a flash write (bekensim's `cut-at
        KIND:ADDRESS[:N]` on the device's control port, fault_points.cut_at:
        an erase cut once done, a program half way, at the Nth change covering
        ADDRESS from now; one armed at a time, this one replacing any before,
        and none once the boot has ended). Its answer: "ok" where armed."""
        found = self.in_emulator({"marks": [], "action": "cut-at", "cut": spec, "limit": CUT_AT_LIMIT})
        return found.get("armed") or f"error: {found.get('error') or found['state']}"

    def tool(self, target: str, log: Path, new: bool = False, more: tuple[str, ...] = (),
             api: bool = False, firmware: bool = True, named: bool | None = None) -> subprocess.Popen:
        """A run of the tool to `target`, or a readout (target "readout"), on a
        terminal of its own as a person's (tools/repo/unattended_run.py): the
        screen it ends on is printed after it, for FAIL-SCREEN. A readout is
        kept unsent (--no-api), for readout_problems to judge; with `api`, sent
        to the API beside the emulator, for api_problems to judge. One carried
        on elsewhere (`firmware` false) is not given the firmware. A run
        `named` (the instance's `named` where not given) names the device it
        is for (--device-mac), as a person's unattended run must to carry on
        from the installer up on its own network
        (source.installer_on_its_network); others name none, as a person's
        usually does. A readout never does: it takes no --device-mac."""
        named = self.named if named is None else named
        if named and target != "readout":
            mac = self.mac()
            if not mac:
                raise RuntimeError(f"{self.device}'s MAC is unread, so a run cannot name it")
            more = (*more, "--device-mac", mac)
        args = ([*([] if api else ["--no-api"]), "computer", "tools/repo/unattended_run.py", "--command",
                 "readout", "--", "--env-file", "captures/tool.env"] + (["--new"] if new else [])
                if target == "readout" else
                ["--no-api", "computer", "tools/repo/unattended_run.py", "--", "--env-file", "captures/tool.env",
                 *(["--firmware", target] if firmware else [])] + (["--new"] if new else [])) + list(more)
        # Not once the batch is told to stop (BatchStopping), before a log is opened for it.
        self.crew.register(self.computer, *([f"{self.device}-api"] if api and target == "readout" else []))
        # Nor at a device lost from outside, or one that cannot start: the scenario ends here, its tries
        # left untried.
        look_before_run(self)
        out = open(log, "a", encoding="utf-8")
        # Where the run starts in the scenario's log, as the Espressif suite marks it.
        out.write(f"{fault_verdicts.RUN_MARK}{' '.join(args)}\n")
        out.flush()
        return subprocess.Popen(self.command(*args), env=self.env, stdout=out, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL)

    def records(self) -> Path:
        """The tool's records in the instance (fault_verdicts.records_under)."""
        return fault_verdicts.records_under(self.state / "work")

    def all_runs(self) -> list[Path]:
        """Every run's log in the instance (records)."""
        found = []
        for log in self.records().glob("*/runs/*/run.log"):
            try:  # the tool files a run under its device once it knows the device
                found.append((log.stat().st_mtime, log))
            except FileNotFoundError:
                pass
        return [log for _, log in sorted(found)]

    def runs(self) -> list[Path]:
        """This scenario's runs, oldest first."""
        return [path for path in self.all_runs() if fault_verdicts.filed_as(path) not in self.before]

    def run_texts(self) -> list[str]:
        """The words of each of this scenario's runs, oldest first."""
        found = []
        for path in self.runs():
            try:
                found.append(path.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                pass   # filed away as it was read
        return found

    def last_outcome(self, since: float) -> dict | None:
        """How the newest run since `since` ended, as it said itself
        (fault_verdicts.run_outcomes): None for none."""
        found = fault_verdicts.run_outcomes(self.state / "work/captures", since)
        return found[-1] if found else None

    def last_state(self) -> dict:
        logs = self.runs()
        try:
            return json.loads((logs[-1].parent / "autoflash-state.json").read_text(encoding="utf-8"))
        except (IndexError, OSError, ValueError):
            return {}

    def last_events(self) -> list[dict]:
        """What the newest run did (output.EVENTS), from its start."""
        logs = self.runs()
        return fault_verdicts.last_run_events(output.events(logs[-1].parent) if logs else [])

    def all_events(self) -> list[dict]:
        """What each of this scenario's runs did, oldest first."""
        return [item for path in self.runs() for item in output.events(path.parent)]

    def last_log(self) -> str:
        logs = self.runs()
        try:
            return logs[-1].read_text(encoding="utf-8", errors="replace") if logs else ""
        except FileNotFoundError:
            return ""   # filed away just now: looked at again next time


# Often enough that a fault timed from a step's start lands where it should: an
# update's send takes about 7 s, so 90% of it leaves under a second.
STEP_POLL = 0.1


def happened(instance: Instance, event: str, **fields) -> bool:
    """Whether the newest run has had `event`, with `fields` (output.EVENTS)."""
    return any(item["event"] == event and all(item.get(k) == v for k, v in fields.items())
               for item in instance.last_events())


def wait_for_step(instance: Instance, step: str, run: subprocess.Popen, limit: float | None = None) -> bool:
    """Until the run starts `step`; False if it ends, or takes too long (its
    suite's RUN_LIMIT unless `limit`), first."""
    deadline = time.monotonic() + (suite_of(instance).RUN_LIMIT if limit is None else limit)
    while time.monotonic() < deadline and run.poll() is None:
        if happened(instance, "began", step=step):
            return True
        time.sleep(STEP_POLL)
    return False


def at_point(instance: Instance, marks: list, unless: list, run: subprocess.Popen | None, since: float,
             limit: float | None = None) -> str:
    """Until the run and the device reach `marks` (fault_points.Watch) from the
    epoch's `since`: "reached", or "missed" where `unless` comes first, or the
    run ends or takes too long (its suite's RUN_LIMIT unless `limit`). Followed
    here, through the newest run's events. A step may yet be over before a
    fault brought from here takes hold, which bring says (seen: at 90% of a
    Beken update, done half a second later, three power cuts in ten)."""
    watch = fault_points.Watch(marks, None, str(instance.state / "serial.log"), since=since, unless=unless,
                               events_of=instance.last_events)
    deadline = time.monotonic() + (suite_of(instance).RUN_LIMIT if limit is None else limit)
    while time.monotonic() < deadline:
        state = watch.poll()
        if state != "waiting":
            return state
        if run is not None and run.poll() is not None:
            return "reached" if watch.poll() == "reached" else "missed"
        time.sleep(STEP_POLL)
    return "missed"


def asked_to_switch(instance: Instance) -> bool:
    """Whether the newest run's last words told the person to switch the device
    off and on (fault_verdicts.advised_to_switch)."""
    return fault_verdicts.advised_to_switch(instance.last_events())


def not_applied(notes: dict, what: str) -> None:
    notes.setdefault("not_applied", []).append(what)


def running(container: str) -> bool:
    """Whether `container` is running. Raises DockerSilent where Docker does not
    answer: not running is not known then, and a fault is never taken for
    unapplied (not_applied) on it."""
    found = emulator_harness.answered(*emulator_harness.INSPECT_CONTAINER, "-f", "{{.State.Running}}", container)
    return found.stdout.strip() == "true"


def must(notes: dict, *docker: str, timeout: float = emulator_harness.DOCKER_TIMEOUT) -> subprocess.CompletedProcess:
    """`docker ARGS`, a command that starts a fault, or ends one the run needs
    ended. Raises DockerSilent (a HARNESS-ERROR, the scenario's own step) where
    Docker does not answer in `timeout` seconds."""
    done = emulator_harness.answered(*docker, timeout=timeout)
    if done.returncode:
        not_applied(notes, " ".join(("docker", *docker[:2])))
    return done


# What the device says once it has really stopped (device_bekensim.py): the switch itself is
# only a file written, which says nothing of whether the device saw it.
SWITCHED_OFF = b"[device] switched off"


def cut_power(instance: Instance, seconds: float, wait: float = 30, held: Callable[[], object] = lambda: None) -> bool:
    """The device off for `seconds`, and on again; False if it never went off.
    `held`: called once it is off."""
    serial = instance.state / "serial.log"
    try:
        offset = serial.stat().st_size
    except OSError:
        offset = 0
    instance.power("off")
    went_off, deadline = False, time.monotonic() + wait
    while not went_off and time.monotonic() < deadline:
        time.sleep(0.2)
        try:
            with open(serial, "rb") as output:
                output.seek(offset)
                went_off = SWITCHED_OFF in output.read()
        except OSError:
            pass
    if went_off:
        held()
    time.sleep(seconds)
    instance.power("on")
    return went_off


def computer_address(instance: Instance, notes: dict) -> str:
    """The computer's address on the Wi-Fi, to bring it back on at: "" (noted)
    where it has none."""
    address = emulator_harness.answered(
        *emulator_harness.INSPECT_CONTAINER, "-f",
        "{{(index .NetworkSettings.Networks \"%s\").IPAddress}}" % instance.network,
        instance.computer).stdout.strip()
    notes["outage_address"] = address
    if not address:
        not_applied(notes, "the computer's address on the Wi-Fi")
    return address


def computer_back(instance: Instance, address: str, notes: dict) -> None:
    """The computer back on the Wi-Fi. A run may end while it is off: then
    there is no computer to bring back, and the fault still happened."""
    back = emulator_harness.answered("network", "connect", "--ip", address, instance.network, instance.computer)
    if back.returncode and running(instance.computer):
        not_applied(notes, "docker network connect")


# The tool's own process on the computer, under the recorder: signalled
# itself, so a second Ctrl-C, or a window closed, reaches it as a terminal's
# would, not the recorder (unattended_run.py) around it.
TOOL = "tools/autoflash/cli.py"


def signal_tool(instance: Instance, sig: str, notes: dict, required: bool = True) -> None:
    """`sig` to the run; `required` false for one it may have ended already
    (the second Ctrl-C of two)."""
    done = emulator_harness.answered("exec", instance.computer, "pkill", f"-{sig}", "-f", TOOL)
    if done.returncode and required:
        not_applied(notes, f"{sig} to the run")


def as_you(instance: Instance, *command: str, timeout: float = 60) -> subprocess.CompletedProcess:
    """`command` on the computer as your user, in its copy of the checkout, as
    the run there is (computer.sh): the stub's CA trusted. Raises DockerSilent
    where Docker does not answer in `timeout` seconds."""
    return emulator_harness.answered("exec", "-u", f"{os.getuid()}:{os.getgid()}", "-w", "/work",
                                     "-e", "HOME=/tmp", "-e", "SSL_CERT_FILE=/tmp/ca-bundle.pem", instance.computer,
                                     *command, timeout=timeout)


def as_root(instance: Instance, script: str, timeout: float = 60) -> subprocess.CompletedProcess:
    """A shell `script` on the computer as its root, who may change its network.
    Raises DockerSilent where Docker does not answer in `timeout` seconds."""
    return emulator_harness.answered("exec", "-u", "0", instance.computer, "sh", "-c", script, timeout=timeout)


# A weak network on the computer's Wi-Fi (fault_verdicts.weak_network), which
# has no ingress qdisc of its own.
WEAK_ON = " && tc qdisc add dev eth0 handle ffff: ingress && ".join(
    fault_verdicts.weak_network("eth0", "parent ffff:"))
WEAK_OFF = "tc qdisc del dev eth0 root; tc qdisc del dev eth0 ingress"
# One TCP packet in 20 of what the step moves (`chosen`, its "moved" event), or
# in 2 of the few a step that moves nothing sends (None; one in 20 never came
# at an ESP8266's W2 and L1: NO-TRAFFIC), a byte of its data changed past any
# header and its checksum made good, on the computer's Wi-Fi: the Espressif
# suite's filters (fault_verdicts.corrupt_filters).
def corrupt_on(chosen: dict | None) -> str:
    return "; ".join(["tc qdisc add dev eth0 clsact"] + [
        f"tc filter add dev eth0 {way} pref {pref} {words}"
        for way, pref, words in fault_verdicts.corrupt_filters(chosen, 20 if chosen else 2)])


CORRUPT_OFF = "tc qdisc del dev eth0 clsact"


def corrupt(instance: Instance, notes: dict, end: dict, ended: Callable[[], bool] = lambda: False) -> None:
    """Packets of the transfer the step has under way (moved_in_step)
    changed until one has been, or the step is `ended` (the event `end`, or
    its run), as the Espressif suite's; what was changed is noted, and
    whether in the step (fault_verdicts.note_corrupted)."""
    chosen = fault_points.moved_in_step(instance.last_events())
    done = as_root(instance, corrupt_on(chosen))
    if done.returncode:
        not_applied(notes, f"the packet changer: {done.stderr.strip()[-120:]}")
        as_root(instance, CORRUPT_OFF)
        return
    look = fault_verdicts.corrupt_look("eth0", CORRUPT_OFF)
    shown = fault_verdicts.corrupt_until_changed(lambda: as_root(instance, look).stdout, ended)
    as_root(instance, CORRUPT_OFF)
    fault_verdicts.note_corrupted(notes, shown, chosen, instance.last_events(), end)


def second_run(instance: Instance, target: str, notes: dict) -> None:
    """A second window, the same command, while the run works: it must be
    refused (runs.py), the first left be."""
    command = (["readout"] if target in READOUTS else ["run", "--firmware", target])
    done = as_you(instance, "timeout", "150", "python", TOOL, *command, "--unattended",
                  "--env-file", "captures/tool.env", timeout=200)   # the run's own `timeout` ends first
    said = re.sub(r"\s+", " ", re.sub(r"\x1b\[[0-9;]*m", "", done.stdout + done.stderr))
    notes["second_refused"] = "another run is converting this device" in said
    notes["second_said"] = said[-300:]


def countdown(instance: Instance, notes: dict, held: Callable[[], object] = lambda: None) -> None:
    """Ctrl-C, then Ctrl-C again as the run counts down to carrying on:
    it must stop at once. `held`: called once the first is given."""
    signal_tool(instance, "INT", notes)
    held()
    deadline = time.monotonic() + 900
    while time.monotonic() < deadline:
        if "You pressed Ctrl-C" in instance.last_log():
            time.sleep(3)
            signal_tool(instance, "INT", notes, required=False)
            notes["countdown_pressed"] = True
            return
        time.sleep(0.5)


def fill_disk(instance: Instance, notes: dict, held: Callable[[], object] = lambda: None) -> None:
    """The run's files held to DISKFULL_LIMIT bytes, as a disk filling, until
    the run says one did not fit (fault_verdicts.until_refused): as your user,
    whose soft limit it is, so it can be lifted. `held`: called once they are."""
    pid = emulator_harness.answered("exec", instance.computer, "pgrep", "-o", "-f", TOOL).stdout.strip()
    if not pid or as_you(instance, "prlimit", f"--pid={pid}", f"--fsize={fault_verdicts.DISKFULL_LIMIT}:").returncode:
        not_applied(notes, "the run's file size limited")
        return
    notes["diskfull_pid"] = pid
    held()
    fault_verdicts.until_refused(instance.last_log, lambda: not running(instance.computer))
    as_you(instance, "prlimit", f"--pid={pid}", "--fsize=unlimited:")


def sign_in_again(instance: Instance, notes: dict) -> None:
    """The account signed in to beside the run, as the app on a phone does:
    eWeLink keeps one sign-in, so the run's ends."""
    done = as_you(instance, "sh", "-c", "set -a && . captures/tool.env && exec python -c 'import os; "
                  "from tools.ewelink.get_device_key import login; "
                  "login(os.environ[\"EWELINK_EMAIL\"], os.environ[\"EWELINK_PASSWORD\"], \"+44\", \"eu\"); "
                  "print(\"signed in again\")'")
    notes["token"] = (done.stdout + done.stderr).strip()[-200:]
    if done.returncode:
        not_applied(notes, "the sign-in beside the run")


# How the watch inside a device's container brings a fault's first moment
# (fault_points.FIRST_MOMENT), as this runner has it do in the end-of-run check;
# at any other point it brings them from outside (inject). Not the computer's,
# a container of its own.
IN_EMULATOR = {"router-off": "router-off", "power-off": "switch-off"}


def bring(instance: Instance, fault: str, arg, notes: dict, run: subprocess.Popen, end: dict,
          target: str = "") -> None:
    """The fault, now (inject), in the step of `run` that the event `end`
    ends: one that took hold only once that was told, or the run had ended,
    landed after its step, and is noted so (fault_points.Landing). But a second run
    (`second`) is started then, and is refused some seconds later: at a step
    shorter than that, in the next, which nothing says."""
    landing = fault_points.Landing()
    inject(instance, fault, arg, notes, target=target, end=end, held=landing,
           ended=lambda: fault_points.told(instance.last_events(), end) is not None or run.poll() is not None)
    landing.note(notes, instance.last_events(), end, fault)


def inject(instance: Instance, fault: str, arg, notes: dict, target: str = "", end: dict | None = None,
           ended: Callable[[], bool] = lambda: False, held: Callable[[], object] = lambda: None) -> None:
    """The fault, now: `target`, what the run is to (for a second run beside
    it); `end`, the event its step ends with, and `ended`, whether it is over
    (a changed packet waits for one until then); `held`, called as the fault
    takes hold (bring) - one that says so itself (a changed packet, a
    readdress) but by what it notes."""
    if fault == "deviceoff":
        if not cut_power(instance, arg, held=held):
            not_applied(notes, "the device switched off")
    elif fault == "outage":
        # The network gone, as the Espressif suite's outage is, the router off:
        # the device's access point off the air, and this computer off it too.
        address = computer_address(instance, notes)
        if not address:
            instance.router("on")   # off already, in the end-of-run check (IN_EMULATOR)
            return
        try:
            instance.router("off")
        except subprocess.CalledProcessError:
            not_applied(notes, "the router switched off")
        must(notes, "network", "disconnect", instance.network, instance.computer)
        held()
        time.sleep(arg)
        try:
            instance.router("on")
        except subprocess.CalledProcessError:
            not_applied(notes, "the router switched on again")
        computer_back(instance, address, notes)
    elif fault in ("pcoff", "sleep"):
        # This computer off the network - and asleep, everything of it
        # stopped - the device's Wi-Fi left as it is, then all back at once.
        address = computer_address(instance, notes)
        if not address:
            return
        must(notes, "network", "disconnect", instance.network, instance.computer)
        held()
        if fault == "sleep":
            must(notes, "pause", instance.computer)
        time.sleep(arg)
        if fault == "sleep":
            must(notes, "unpause", instance.computer)
        computer_back(instance, address, notes)
    elif fault == "weak":
        if as_root(instance, WEAK_ON).returncode:
            not_applied(notes, "the weak network")
        held()
        time.sleep(arg)
        as_root(instance, WEAK_OFF)
    elif fault == "corrupt":
        corrupt(instance, notes, end or {"event": "ended"}, ended)
    elif fault == "cancel":
        signal_tool(instance, "INT", notes)
        held()
        time.sleep(1)
        signal_tool(instance, "INT", notes, required=False)
    elif fault == "ctrlc" and arg == "apart":
        signal_tool(instance, "INT", notes)
        held()
        time.sleep(APART)
        signal_tool(instance, "INT", notes, required=False)
    elif fault == "ctrlc" and arg == "countdown":
        countdown(instance, notes, held)
    elif fault == "hangup":
        signal_tool(instance, "HUP", notes)
        held()
    elif fault == "second":
        held()   # refused only while the first run works (handling_problem)
        second_run(instance, target, notes)
    elif fault == "diskfull":
        fill_disk(instance, notes, held)
    elif fault == "token":
        sign_in_again(instance, notes)
        held()
    elif fault == "fallback":
        # The router alone off, long enough for ESPHome to raise its own network.
        try:
            instance.router("off")
            held()
            time.sleep(arg)
            instance.router("on")
        except subprocess.CalledProcessError:
            not_applied(notes, "the router switched off and on")
    elif fault == "ownnet":
        # The router off until the run gives the installer the Wi-Fi on its
        # own network (installer.give_installer_wifi's "give-wifi"), then on:
        # the installer joins with the details given.
        try:
            instance.router("off")
            held()
            deadline = time.monotonic() + OWNNET_WAIT
            while time.monotonic() < deadline and not happened(instance, "phase", phase="give-wifi"):
                time.sleep(STEP_POLL)
            notes["wifi_given"] = happened(instance, "phase", phase="give-wifi")
            instance.router("on")
        except subprocess.CalledProcessError:
            not_applied(notes, "the router switched off and on")
    elif fault == "crash":
        must(notes, "kill", instance.computer)
        held()
    elif fault == "ctrlc":
        # To the tool itself, as every other Ctrl-C here: the computer's own
        # process, its shell (computer.sh), waits for the tool's connections
        # to close, and passes on no Ctrl-C a terminal already gave the tool.
        signal_tool(instance, "INT", notes)
        held()


class DeviceBricked(Exception):
    """The device cannot start (bricked_now): nothing a person does recovers
    it, so no run is made at it again, and the scenario is BRICK
    (run_scenario), whatever its fault."""


def bricked_now(instance: Instance, within: float | None = None) -> bool:
    """Whether the device cannot start, as its suite judges it (bricked),
    asked until it is found so, then no more: its container gone from then
    on is its own end, not an outside one (ended_by_device), so neither the
    look before a run nor the one at the scenario's end takes it for an
    emulator lost from outside. Any scenario's, not only a write cut's: the
    Espressif suite judges BRICK whatever the fault. Looked for `within`
    seconds at most, where given (end_if_bricked)."""
    if instance.starts.device_ended:
        return True
    if suite_of(instance).bricked(instance, within):
        instance.starts.ended_by_device()
        return True
    return False


def look_before_run(instance: Instance) -> None:
    """The look at the device before a run of the tool, the first and every
    one again: DeviceBricked where it cannot start (bricked_now), before
    EmulatorStarts.before_run, which a brick's container gone would
    otherwise make EmulatorLost."""
    if bricked_now(instance):
        raise DeviceBricked("the device cannot start: no run is made at it")
    instance.starts.before_run()


def recover(instance: Instance, target: str, notes: dict) -> None:
    """What a person does before running the tool again: switch the device off
    and on, where the last run said to, as the Espressif suite's recover. A
    look at the device first, as before a run (look_before_run): one lost
    from outside, or one that cannot start, ends the scenario here, no switch
    or wait spent on it."""
    look_before_run(instance)
    if asked_to_switch(instance):
        instance.power("cycle")
        instance.ready(target, wait=ONLINE_WITHIN)
        notes["power_cycles"] = notes.get("power_cycles", 0) + 1


# The bootloader's own lines as it writes an image in (rt_ota), and as it is done.
APPLY_BEGINS = re.compile(rb"OTA firmware\(app\) upgrade\(")
APPLY_PROGRESS = re.compile(rb"OTA Write: \[[=> ]*\] (\d+)%")
APPLY_ENDS = re.compile(rb"ota_erase_dl_rbl erase")


class ApplyCut(threading.Thread):
    """Switch the device off for a second when its bootloader is `at`% of the
    way through writing an image in, whichever run, or restart, that is in."""

    def __init__(self, instance: Instance, at: int):
        super().__init__(daemon=True)
        self.instance, self.at = instance, at
        self.fired: int | None = None
        self.done = threading.Event()

    def run(self) -> None:
        offset, seen, begun = 0, b"", False
        while not self.done.is_set():
            try:
                with open(self.instance.state / "serial.log", "rb") as serial:
                    serial.seek(offset)
                    new = serial.read()
            except OSError:
                new = b""
            offset += len(new)
            seen = seen[-4096:] + new
            # One read may hold an apply's end and the next one's start, and more.
            while True:
                if not begun:
                    start = APPLY_BEGINS.search(seen)
                    if not start:
                        break
                    begun, seen = True, seen[start.end():]
                end = APPLY_ENDS.search(seen)
                for found in APPLY_PROGRESS.finditer(seen[:end.start()] if end else seen):
                    if int(found.group(1)) >= self.at:
                        if cut_power(self.instance, 1):
                            self.fired = int(found.group(1))
                        return
                if not end:
                    break
                begun, seen = False, seen[end.end():]   # over before its moment: the next apply, if any
            time.sleep(0.2)


def new_pool(address: str) -> tuple[str, str]:
    """The router's pool once it forgets `address` (device-net.sh's router,
    FIRST and LAST of .50 to .59): the half of it without that address.
    dnsmasq gives a device the address its MAC hashes to in the pool, so a
    pool that still held it gave it back (seen: an emulated S20 at .57, the
    pool from .50 on, every readdress NOT-FIRED)."""
    last = int(address.rsplit(".", 1)[1]) if address else 50
    return ("55", "59") if last < 55 else ("50", "54")


def readdress(instance: Instance, notes: dict) -> None:
    """The router forgets the device's address and gives it another when it next asks."""
    address = instance.lease() or ""
    must(notes, "exec", instance.device, "/run/autoflash-beken-emu/router", *new_pool(address), timeout=60)
    notes["moved_from"] = address


# The note each fault leaves once it has happened (fault_verdicts.not_fired).
FIRED_NOTE = {"fallback": "joined_own_network", "ownnet": "wifi_given", "ctrlc": "ctrlc_seen", "cancel": "ctrlc_seen",
              "diskfull": "disk_filled"}
# The words each fault leaves in the log of a run it reached, by its note:
# the Ctrl-C, and a file the filled disk had no room for.
SAID_IN_RUN = {"ctrlc_seen": CTRL_C_LOGGED, "disk_filled": fault_verdicts.NO_ROOM}


def note_said(instance: Instance, sc: dict, notes: dict) -> None:
    """Whether the runs say the fault reached them, each time it came (two
    Ctrl-C apart), noted for those that say so (SAID_IN_RUN); and that the
    one it came in obeyed neither Ctrl-C of two."""
    note = FIRED_NOTE.get(sc["fault"])
    if note in SAID_IN_RUN:
        texts = instance.run_texts()
        said = sum(text.count(SAID_IN_RUN[note]) for text in texts)
        notes[note] = said >= (2 if sc["arg"] == "apart" else 1)
        fault_verdicts.note_ctrl_c_ignored(sc["fault"], notes, texts)


def untried(instance: Instance, sc: dict, notes: dict, runs: int) -> str | None:
    """Why the scenario proves nothing of its fault (fault_verdicts.untried),
    asked last. A bad image never spoilt is a fault that never happened too:
    this suite notes it (`spoilt`) where it spoils one."""
    if sc["fault"] == "badimage" and notes.get("spoilt") is False:
        return "NOT-FIRED"
    return fault_verdicts.untried(sc, notes, FIRED_NOTE, lambda: instance.all_events(), runs)


def handling_verdict(sc: dict, notes: dict, ok: bool, runs: int, texts: Callable[[], list[str]]) -> str | None:
    """What the tool's own handling, or the network spoilt, did wrong, as the
    Espressif suite judges it (None for nothing): `ok`, whether the scenario
    got to its end; `runs`, the runs of the tool from the fault on; `texts`,
    each run's words, asked for where they are needed
    (fault_verdicts.handling_problem)."""
    readout = sc.get("route", "").split(">")[-1] in READOUTS
    return fault_verdicts.handling_problem(sc["fault"], sc["arg"], notes, ok, runs, readout, texts)


def finish(run: subprocess.Popen, instance: Instance, started: float | None = None) -> None:
    """The run waited for; one over its suite's RUN_LIMIT - from now, or
    from `started` (time.time()) where given - has its computer killed.
    Raises DockerSilent where Docker does not answer the kill: a run left
    alive is never judged."""
    limit = suite_of(instance).RUN_LIMIT
    try:
        run.wait(timeout=limit if started is None else max(0.0, started + limit - time.time()))
    except subprocess.TimeoutExpired:
        emulator_harness.answered("kill", instance.computer)


# Every saved device prep and prep-update make (start_of's), before saved() keys
# them, each with the command that makes it: a batch makes those its scenarios
# begin from that are missing, in this order (prep-update's are made with an earlier
# release's suite, which needs nothing prep made).
STARTS = {"installer": "prep", "openbeken": "prep", "esphome": "prep",
          "outdated-openbeken": "prep-update", "outdated-esphome": "prep-update"}


def saved(start: str) -> Path:
    """Where a saved device is kept: the device's own, by its kind and MAC
    (saved_starts.name), as the Espressif suite's are."""
    return SAVED / saved_starts.name(start, STATS_DEVICE, device_mac())


def whose() -> str:
    """Whose saved starts the suite's are, as their lock and an earlier release's tree name it: the device's
    (saved_starts.device)."""
    return saved_starts.device(STATS_DEVICE, device_mac())


@functools.lru_cache(maxsize=None)
def device_mac() -> str:
    """The MAC of the device the suite runs, from the factory data of the flash
    it starts from (AUTOFLASH_BEKEN_EMU_FLASH, else the public dump): what
    tells two flashes of one kind apart, as an Espressif device's own MAC
    does. Read once, as it never changes while the suite runs. The public dump
    is fetched first (`beken-emu.sh dump`, from upstream's repository, within
    FETCH_LIMIT seconds) where it is not there yet: a tree with no starts has
    none of it either, and a batch makes the starts; a fetch that fails or
    takes longer stops the run, saying so."""
    given = os.environ.get("AUTOFLASH_BEKEN_EMU_FLASH")
    flash = start_flash()
    if not given and not flash.exists():
        try:
            fetched = subprocess.run([str(BK_EMU), "dump"], capture_output=True, text=True, timeout=FETCH_LIMIT)
        except subprocess.TimeoutExpired:
            raise SystemExit(f"beken-emu.sh dump did not finish in {FETCH_LIMIT} s: the public dump is not there") from None
        if fetched.returncode:
            raise SystemExit(f"beken-emu.sh dump failed ({fetched.returncode}): {fetched.stderr.strip()}")
    try:
        with open(flash, "rb") as data:
            data.seek(records.BEKEN_REGION[0])
            return backup.factory_mac(data.read(plans.SECTOR))
    except (OSError, ValueError) as exc:
        raise SystemExit(f"No MAC to name the device's saved starts by, in {flash}: {exc}. "
                         "beken-emu.sh dump fetches the public dump.") from exc


# Seconds the public dump's fetch may take (4 MB).
FETCH_LIMIT = 300


def start_flash() -> Path:
    """The flash the suite's device starts from: AUTOFLASH_BEKEN_EMU_FLASH, else
    the public dump (which device_mac fetches where it is not there)."""
    from tools.repo import emulator_check
    given = os.environ.get("AUTOFLASH_BEKEN_EMU_FLASH")
    return Path(given) if given else folders.FIRMWARES / emulator_check.S61_DUMP[0]


def start_of(route: str) -> str:
    """The saved device a route starts from: an update's is for its firmware."""
    source, target = route.split(">")
    return f"outdated-{target}" if source == "outdated" else source


def recipe_of(start: str) -> object:
    """What a saved device was made with, kept in it (saved_starts.write_recipe):
    the firmware the tool installed in a converted one, the release whose suite
    made an update's, the helper's pin in the one on the installer (as the
    Espressif suite's stock devices record it)."""
    if start.startswith("outdated-"):
        return {"release": EARLIER_RELEASE}
    if start == beken_images.INSTALLER:
        pinned = beken_images.PINS[DEVICE.chip]["bridge"]
        return {"bridge": {key: pinned[key] for key in ("version", "sha256")}}
    return {start: latest(start)}


def start_problem(start: str) -> str | None:
    """Why the saved device `start` was not made as this checkout makes it
    (saved_starts.recipe_problem), else None: looked at where saved_starts.at
    says (a copy from another tree where it is)."""
    return saved_starts.recipe_problem(saved_starts.at(saved(start)), recipe_of(start))


def needed_starts(todo: list[dict]) -> dict[str, str]:
    """The saved devices the scenarios of `todo` begin from, each with the
    command that makes it (STARTS): a device fresh from Sonoff's firmware is
    the dump itself, saved by none."""
    return {start: STARTS[start] for start in sorted({start_of(sc["route"]) for sc in todo} - {"sonoff"})}


def prep_command(maker: str) -> str:
    """The command that runs `maker` for the device the suite runs."""
    device = "" if STATS_DEVICE is DEVICE else f"AUTOFLASH_BEKEN_EMU_FLASH_DEVICE={STATS_DEVICE.key} "
    return f"{device}tools/beken/emulator/fault_suite.py {maker}"


def dump_absent() -> str | None:
    """Why no saved start can be ready yet: the flash they are named for (its MAC) is
    not here. A refusal (--no-prep) says so without fetching it (device_mac would,
    and a refusal must not wait for it); a batch without --no-prep fetches it."""
    flash = start_flash()
    return None if flash.exists() else (f"the public dump they are named for is not in {flash.parent}: "
                                        "a batch without --no-prep fetches it")


def cannot_make(start: str, maker: str) -> str | None:
    """Why `start` cannot be made on this computer: the public dump is fetched
    from GitHub, which AUTOFLASH_EMU_NO_CLOUD=1 says it cannot reach."""
    if os.environ.get("AUTOFLASH_EMU_NO_CLOUD") == "1" and dump_absent():
        return "the public dump is fetched from GitHub, which AUTOFLASH_EMU_NO_CLOUD=1 says this computer cannot reach"
    return None


def needs(n: int, crew: batch_workers.Workers | None = None, suite=None, count: int = 1) -> saved_starts.Needs:
    """What `suite` (this module by default) says of its saved starts
    (saved_starts.Needs), made on emulator instance `n` and its slot, which the
    batch's workers take after it (`crew`: the batch's, which stops the
    making's emulator when it is told to stop; none given, one is made, once,
    for whichever makers run). Its makers are those its STARTS name, in that order, each the
    suite's function of that name (prep-update: prep_update), given (n, slot,
    crew, starts); `prep` runs its chains on `count` instances from `n` on
    (the batch's, claimed already) at once. Nothing here reads the flash,
    which may have to be fetched, until a start is to be looked at."""
    suite = suite or THIS
    shared = [crew]

    def together() -> batch_workers.Workers:
        if shared[0] is None:
            shared[0] = prep_crew()
        return shared[0]

    def maker(name: str) -> Callable[[set[str]], None]:
        more = {"count": count} if name == "prep" else {}
        return lambda starts: getattr(suite, name.replace("-", "_"))(n, saved_starts.admitted, together(), starts,
                                                                       **more)
    return saved_starts.Needs(
        saved=suite.SAVED, whose=suite.whose, needed=suite.needed_starts,
        name=lambda start: suite.saved(start).name,
        makers={name: maker(name) for name in dict.fromkeys(suite.STARTS.values())},   # in STARTS' order
        command=suite.prep_command, cannot=suite.cannot_make, absent=suite.dump_absent,
        problems=lambda starts: {start: why for start in starts if (why := suite.start_problem(start))},
        together=lambda: suite.MADE_TOGETHER, kept=suite.kept_with)


def starts(ids_file: str | None, first: int, again: bool, check: bool, suite=None, **given) -> None:
    """The saved devices the scenarios of `ids_file` (every one of `suite`'s
    without, this module's by default) begin from, made where missing, on as
    many instances from `first` on as its prep runs at once for the starts
    asked for (prep_at_once: an --only share claims no more) (`check`: only
    said, by refusing where one is, and claiming no instance; nor does what
    else saved_starts.starts is `given` to do but make them)."""
    suite = suite or THIS
    none = check or any(given.get(option) for option in ("groups", "pack", "unpack"))
    count = 1 if none else saved_starts.at_once(suite.WORKERS, suite.DEVICE.chip,
                                                suite.prep_at_once(given.get("only") or ()))
    n = first if none else emulator_cap.take(suite.DEVICE.family, first, count)[0]
    saved_starts.starts(needs(n, suite=suite, count=count), suite.scenarios(), ids_file, again, check, **given)


JOIN_AGAIN_EVERY = 15.0   # seconds between tries of a join that has not taken, while the run asks


class Person(threading.Thread):
    """As a person at the computer: joins the device's own network when a run
    says to - again while the run still waits, should a try not take - and goes
    back to the home network when it says that, from the computer's Wi-Fi
    menu (computer/bin/wifi); and switches the device off and on when a run
    asks as it waits, as the Espressif suite's person does
    (fault_verdicts.Switching). What it did goes in `notes`, and its switching
    in the scenario's `log`. What the run asks it reads from the run's events
    (output.EVENTS: join, joined, home, switch)."""

    def __init__(self, instance: Instance, notes: dict, log: Path):
        super().__init__(daemon=True)
        self.instance, self.notes, self.log = instance, notes, log
        self.done = threading.Event()
        self.silence = emulator_harness.Silence()   # an error of the person's, raised at the scenario's end
        self.acted: dict[Path, tuple[int, int]] = {}   # each run's joins asked and homes told, done
        self.tried = -JOIN_AGAIN_EVERY                  # when a join was last tried
        self.switching = fault_verdicts.Switching(lambda: self.instance.power("cycle"), self.say, notes)

    def say(self, text: str) -> None:
        say_in(self.log, text)

    def wifi(self, *args: str) -> bool:
        """`wifi ARGS` on the computer, as your user with its Wi-Fi's rights. Raises
        DockerSilent where Docker does not answer."""
        script = ('exec setpriv --reuid="$HOST_UID" --regid="$HOST_GID" --clear-groups '
                  '--inh-caps +net_admin,+net_raw --ambient-caps +net_admin,+net_raw '
                  '/work/tools/beken/emulator/computer/bin/wifi "$@"')
        # Docker not answering raises DockerSilent, which ends the person (run): never taken for a
        # join not asked for, so the scenario is no judge of the device.
        done = emulator_harness.answered("exec", self.instance.computer, "sh", "-c", script, "wifi", *args,
                                         timeout=120)
        return done.returncode == 0

    def run(self) -> None:
        # An error (a Docker failure at a join, a home, the device switched) ends the person, kept for the
        # scenario to raise at its end: no judge of a device that was not served.
        while not self.done.wait(2):
            if not self.silence.watching(self.look, also=(subprocess.TimeoutExpired, subprocess.CalledProcessError)):
                return

    def look(self) -> None:
        """One look at what the newest run asks, done."""
        logs = self.instance.runs()
        if not logs:
            return
        events = output.events(logs[-1].parent)
        self.switching.act(logs[-1], fault_verdicts.switches_asked(events), self.done)
        found = [item["event"] for item in events]
        asked, told = found.count("join"), found.count("home")
        joined, homed = self.acted.get(logs[-1], (0, 0))
        if told > homed:
            self.wifi("home")
            self.acted[logs[-1]] = (asked, told)
        elif asked > joined:
            if "joined" in found[len(found) - found[::-1].index("join"):]:
                self.acted[logs[-1]] = (asked, homed)
            elif time.monotonic() - self.tried >= JOIN_AGAIN_EVERY:
                self.tried = time.monotonic()
                if self.wifi("join"):
                    self.notes["joined_own_network"] = self.notes.get("joined_own_network", 0) + 1


def run_scenario(instance: Instance, sc: dict) -> dict:
    """One scenario on `instance`, in the suite it runs in (suite_of): its
    results' folder, starts and tables that suite's."""
    suite = suite_of(instance)
    source, target = sc["route"].split(">")
    folder = fault_verdicts.scenario_folder(suite.OUT / "logs", sc["id"])
    keep_earlier(folder)
    folder.mkdir(parents=True)
    log = folder / "tool.log"
    started, began = time.monotonic(), time.time()
    notes: dict = {}
    memory = MemoryWatch()
    memory.start()
    instance.stops.begin()
    instance.reset(suite.start_of(sc["route"]))
    instance.named = bool(sc.get("named"))
    instance.own_network_start = suite.start_of(sc["route"]) in getattr(suite, "NAMED_STARTS", ())
    instance.account(sc, folder)
    if not instance.start(source):
        notes["memory"] = memory.note()
        if instance.start_failed:
            # The device script failed or ran out of time: a failure of the harness's, as a Docker call's is
            # (rule a), HARNESS-ERROR through the catch-all's judged_error, with the reason in its notes.
            raise emulator_harness.DockerSilent(instance.start_failed)
        # Not ready, as another container may be that came up and went (a restart, or none ever up).
        verdict, _ = fault_verdicts.judged_after_restarts(instance.starts, sc["id"], "NOT-READY", notes,
                                                          suite.RESULTS, stops=instance.stops.look())
        return dict(verdict=verdict, notes=notes)
    instance.starts.seen()
    person = Person(instance, notes, log)
    try:
        # The person is started here and, however the work ends, told it is over and waited for: one left
        # running would act in the next scenario on this emulator. Where nothing raised, a join Docker never
        # delivered is raised after (the device was not asked, so is no judge's).
        with person.silence.helping(person, person.done, notes, person.say):
            if target == "readout":
                outcome = readout_scenario(instance, sc, log, notes)
            elif target == "readout-all":
                outcome = readout_all_scenario(instance, sc, log, notes)
            elif sc.get("part"):
                outcome = write_cut_scenario(instance, sc, target, log, notes)
            elif sc["step"] == "apply":
                outcome = apply_scenario(instance, sc, target, log, notes)
            elif sc.get("at") in fault_points.SETTINGS_POINTS:
                outcome = settings_scenario(instance, sc, target, log, notes)
            elif sc["fault"] in getattr(suite, "OWN_SCENARIOS", {}):
                outcome = suite.OWN_SCENARIOS[sc["fault"]](instance, sc, target, log, notes)
            elif sc["fault"] == "badimage":
                outcome = bad_image_scenario(instance, sc, target, log, notes)
            elif sc["fault"] == "safemode":
                outcome = safe_mode_scenario(instance, sc, target, log, notes)
            elif sc["fault"] == "ownbuild":
                outcome = own_build_scenario(instance, log, notes)
            elif sc["fault"] == STALE:
                outcome = stale_scenario(instance, sc, target, log, notes)
            elif sc["fault"] == UNNAMED:
                outcome = unnamed_scenario(instance, target, log, notes)
            else:
                outcome = step_scenario(instance, sc, target, log, notes)
            # The route the runs went: another firmware's, where the person switched to
            # it after Ctrl-C twice (cancel-switch), the device then judged on that.
            route = outcome.pop("route", sc["route"])
            target = route.split(">")[1]
    except emulator_harness.EmulatorLost as lost:
        # Ended before a run, its device lost from outside: nothing more is asked of the device, and the
        # scenario ends as any does, judged at its end and its logs kept, as the Espressif suite's.
        outcome = dict(verdict=fault_verdicts.lost_verdict(lost, notes))
    except DeviceBricked:
        # Found unable to start before a run (look_before_run): no run more is made at it.
        notes["bricked"] = True
        outcome = dict(verdict=fault_verdicts.brick_verdict(False))
    else:
        # A device its fault left unable to start, whatever the fault, as the Espressif suite judges
        # it: never done. A write cut that came judges its own (write_cut_verdict: EXPECTED-BRICK in a
        # window); one that never came cut nothing.
        if (not (sc.get("part") and notes.get("cut")) and outcome["verdict"] not in ("PASS", "BRICK", "EXPECTED-BRICK")
                and bricked_now(instance)):
            notes["bricked"] = True
            outcome = dict(outcome, verdict=fault_verdicts.brick_verdict(False))
        outcome = judged(instance, sc, outcome, target, log, notes, began)
        # A start that was not what its route means tested something else: a
        # done verdict (a pass, or a brick in its window) proves nothing of it,
        # and a failure stands.
        held = suite.start_held(instance, sc)
        if held:
            notes["start_not_held"] = held
            if outcome["verdict"] in fault_verdicts.DONE:
                outcome = dict(outcome, verdict="NOT-FIRED")
    # As the Espressif suite, last, with every read of the router's log made.
    verdict, dhcp = fault_verdicts.judged_after_restarts(instance.starts, sc["id"], outcome["verdict"], notes,
                                                         suite.RESULTS, stops=instance.stops.look())
    outcome = dict(outcome, verdict=verdict)
    # What is kept of it, each as a clean-up: a file that cannot be written is said, and never
    # replaces the verdict the scenario came to with an error.
    emulator_harness.cleaned_up(
        print,
        lambda: fault_verdicts.keep_runs(instance.runs(), folder),
        lambda: fault_verdicts.keep_dhcp_log(dhcp, folder),
        # Every run's recording: what each stage showed on the way.
        lambda: log.exists() and fault_verdicts.keep_recordings(log.read_text(encoding="utf-8", errors="replace"),
                                                                instance.state / "work", folder),
        # Its serial output and the stub's log, each begun afresh with the scenario (reset).
        lambda: fault_verdicts.keep_log(instance.state / "serial.log", folder / "serial.log"),
        lambda: fault_verdicts.keep_log(instance.state / "stub.log", folder / "stub.log"),
        lambda: outcome["verdict"] == "PASS" or fault_verdicts.keep_evidence(instance.records(), folder))
    notes["memory"] = memory.note()
    notes["waits"] = fault_verdicts.waits(instance.all_events(), began)
    return dict(**outcome, notes=notes, seconds=round(time.monotonic() - started))


def judged(instance: Instance, sc: dict, outcome: dict, target: str, log: Path, notes: dict, began: float) -> dict:
    """The outcome of a scenario whose runs came to `outcome`, judged by what
    every scenario's end checks, its device on `target`: its runs' errors, its
    names, its end-of-run checks, its release, its screen and its handshakes;
    what each found kept in `notes`. Its emulator is judged after
    (run_scenario). That its fault was never tried (fault_verdicts.UNTRIED) is
    said of a converted device only once all of these are passed, so that it
    hides no failure; one no run converted is FAIL."""
    nothing = (outcome["verdict"] if outcome["verdict"] in fault_verdicts.UNTRIED
               and (target in READOUTS or converted(log)) else None)
    if nothing:
        outcome = dict(outcome, verdict="PASS")
    elif (outcome["verdict"] in fault_verdicts.UNTRIED and log.exists()
          and fault_verdicts.RUN_MARK in log.read_text(encoding="utf-8", errors="replace")):
        outcome = dict(outcome, verdict="FAIL")   # a scenario that made no run has nothing to hide
    if outcome["verdict"].startswith(("PASS", "FAIL", "EXPECTED-BRICK")) and fault_verdicts.unexpected(
            instance.run_texts(), fault_verdicts.run_outcomes(instance.state / "work/captures", began)):
        # As the Espressif suite: a run stopped by an error the tool did not see
        # coming is a bug, whatever the fault, though the next run converts.
        # Said before what else its scenario found wrong.
        outcome = dict(outcome, verdict="FAIL-UNEXPECTED")
    suite = suite_of(instance)
    release = (suite.release_of(instance, target) if outcome["verdict"] == "PASS" and target in suite.BUILT_HERE
               else None)
    # As the Espressif suite, at the end of every scenario, kept in its notes;
    # BAD-NAME where nothing else failed - a device converted, or read out: a
    # name it should never have, or not its converted one at the end
    # (docs/device-names.md).
    problems = instance.name_problems(target, notes)
    if outcome["verdict"] == "PASS" and problems:
        outcome = dict(outcome, verdict="BAD-NAME")
        notes["bad_names"] = problems
    if outcome["verdict"] in ("PASS", "BAD-NAME") and target not in READOUTS:
        checks = fault_verdicts.checks_problem(instance.last_log(), target,
                                               suite.meter_demand(instance.last_state(), target),
                                               instance.last_outcome(began))
        if checks and outcome["verdict"] == "PASS":
            outcome = dict(outcome, verdict="FAIL-CHECKS")
            notes["checks"] = checks
        if target in suite.BUILT_HERE and release != suite.latest(target) and outcome["verdict"] == "PASS":
            # Converted, but not on this checkout's release: an update from an
            # earlier one, or a conversion that release began, left behind.
            outcome = dict(outcome, verdict="FAIL-NOT-LATEST")
            notes["release"] = f"{target} {release}"
        if outcome["verdict"] == "PASS" and (spoilt := suite.spoilt_firmware(instance, target, sc)):
            # Converted, but by an image spoilt on its way that nothing refused.
            outcome = dict(outcome, verdict="FAIL-SPOILT-FIRMWARE")
            notes["spoilt_firmware"] = spoilt
    if outcome["verdict"] == "PASS" and log.exists():
        screen = fault_verdicts.screen_problems(log.read_text(encoding="utf-8", errors="replace"))
        if screen:
            outcome = dict(outcome, verdict="FAIL-SCREEN")
            notes["screen"] = screen
    # The device's TLS handshakes with the stub against its firmware's 20 s:
    # those it ended past the margin count too, and a warning where a later
    # try finished.
    # The Espressif suite has no such check: its devices' handshakes run on
    # QEMU, timed by the wall, and their firmware's limit is not known.
    handshakes = fault_verdicts.handshakes(instance.stub_said().decode("utf-8", "replace"))
    if handshakes:
        notes["handshakes"] = handshakes
    # Noted only, for a suite whose firmware's limit is not known (HANDSHAKES_JUDGED).
    if handshakes and suite.HANDSHAKES_JUDGED:
        warning, failure = fault_verdicts.handshake_margin(
            handshakes, fault_verdicts.network_stall(sc["fault"], sc["arg"]))
        if warning:
            notes["handshake_warning"] = warning
        # A device never online (a plain FAIL) with every handshake ended past
        # the margin is a CPU too slow, unless the scenario's fault held up its
        # network: say so; another class of failure stands.
        if failure and outcome["verdict"] in ("PASS", "FAIL"):
            outcome = dict(outcome, verdict=fault_verdicts.HANDSHAKE_SLOW)
            notes["handshake_slow"] = failure
        wall = fault_verdicts.handshake_wall_note(handshakes)
        if wall:
            notes["handshake_wall"] = wall
    if nothing and outcome["verdict"] == "PASS":
        outcome = dict(outcome, verdict=nothing)
    return outcome


def release_of(instance: Instance, firmware: str) -> str | None:
    """The release of this project's `firmware` the device runs: OpenBeken's, as
    its build string says (openbeken.version); ESPHome's, as its API says
    (project_version).  None where it does not answer as that.  A few tries:
    it may be starting."""
    for _ in range(3):
        address = instance.lease()
        if address and firmware == "openbeken":
            found = openbeken.info(address)
            if found:
                return openbeken.version(found)
        elif address:
            info = esphome.api_device_info(address)
            if info:
                if info["project_name"] != STATS_DEVICE.esphome_project:
                    return None   # not this project's ESPHome
                return str(info["project_version"])
        time.sleep(5)
    return None


def apply_scenario(instance: Instance, sc: dict, target: str, log: Path, notes: dict) -> dict:
    cut = ApplyCut(instance, sc["at"])
    cut.start()
    try:
        runs = 0
        while not converted(log) and runs <= RECOVERY_RUNS + 1:
            if runs:
                recover(instance, target, notes)
            finish(instance.tool(target, log, new=not runs), instance)
            runs += 1
    finally:
        cut.done.set()
        cut.join(5)
    notes["cut_at"] = cut.fired
    if cut.fired is None and converted(log):
        return dict(verdict="NOT-FIRED", runs=runs)
    return dict(verdict="PASS" if converted(log) else "FAIL", runs=runs)


# A run unattended begun anew on a device left on this tool's installer, up on
# its own network, that names no device (unnamed_scenario).
UNNAMED = "unnamed"
# What it says as it stops (source.UNNAMED_INSTALLER), as the screen may wrap it.
UNNAMED_STOP = re.compile(r"this\s+run\s+may\s+be\s+for\s+another\s+device")


def unnamed_scenario(instance: Instance, target: str, log: Path, notes: dict) -> dict:
    """A run unattended begun anew on a device left on this tool's
    installer, up on its own network, naming no device (--device-mac), as a
    person's usually names none: it must stop, no run filed under the
    device's own folder (one that never knew its device is filed as
    unidentified), saying the run may be for another device (FAIL-NOT-STOPPED) -
    and the run then named, as that stop says, convert it (a plain FAIL)."""
    finish(instance.tool(target, log, new=True, named=False), instance)
    clean = re.sub(r"\x1b\[[0-9;]*m", "", log.read_text(encoding="utf-8", errors="replace"))
    notes["stopped_unnamed"] = bool(UNNAMED_STOP.search(clean))
    # Under the device's own folder: a run that never knew its device files itself as unidentified.
    folder = str(instance.mac() or "").replace(":", "-")
    notes["filed_unnamed"] = len([path for path in instance.runs() if folder and folder in path.parts])
    if not notes["stopped_unnamed"] or notes["filed_unnamed"]:
        return dict(verdict="FAIL-NOT-STOPPED", runs=1)
    finish(instance.tool(target, log, new=True, named=True), instance)
    return dict(verdict="PASS" if converted(log) else "FAIL", runs=2)


def sent_again(instance: Instance, sc: dict, runs: int) -> bool:
    """Whether a bad image's runs sent it again (bad_image_scenario): found
    not installed and sent again (errors.GoBack, its "again" event); at B2,
    the installer sent again from where the run waits for it, back on
    Sonoff's firmware (installer.resend_if_gone_back), which the run says."""
    again = [item for item in instance.all_events() if item["event"] == "again" and item.get("step") == sc["step"]]
    return bool(again) or (sc["step"] == "B2" and any(INSTALLER_AGAIN in text.lower()
                                                      for text in instance.run_texts()))


# A double's second moment at a step that moves no data, by (route, step,
# arg): none here, as no Beken step a double is tried at is still.
AGAIN_AT: dict[tuple[str, str, str], dict] = {}


def bad_image_scenario(instance: Instance, sc: dict, target: str, log: Path, notes: dict) -> dict:
    """The step's image sent spoilt, once - each run is asked, as a route may
    reach the step only after a restart, and the tool spoils it once a run's
    record - and runs again, as a person would, until the device is converted:
    which must come from a run that saw the image was not installed and sent
    it again."""
    spoil = ("--simulate-bad-image",
             f"{sc['step']}:{SPOILT_PAST_LIMIT}" if sc["arg"] == "restart" else sc["step"])
    finish(instance.tool(target, log, new=True, more=spoil), instance)
    runs = 1
    while not converted(log) and runs <= RECOVERY_RUNS:
        recover(instance, target, notes)
        finish(instance.tool(target, log, more=spoil), instance)
        runs += 1
    # Sent again, as the suite tells it was (sent_again).
    notes["sent_again"] = suite_of(instance).sent_again(instance, sc, runs)
    ok = converted(log) and notes["sent_again"]
    if sc["arg"] == "restart":
        # Converted by the run that restarted the device, not by a person's run after.
        again = [item for item in instance.all_events() if item["event"] == "again" and item.get("step") == sc["step"]]
        notes["restarted"] = any(item.get("restarted") for item in again)
        ok = ok and notes["restarted"] and runs == 1
    return dict(verdict="PASS" if ok else "FAIL", runs=runs)


def ports_open(host: str | None, *ports: int) -> set[int]:
    """Those of `ports` the device at `host` takes a connection on."""
    found = set()
    for port in ports if host else ():
        try:
            with socket.create_connection((host, port), timeout=1.5):
                found.add(port)
        except OSError:
            pass
    return found


def safe_mode_scenario(instance: Instance, sc: dict, target: str, log: Path, notes: dict) -> dict:
    """safemode-ten: the device on ESPHome switched off and on as soon as its
    update service answers after each start, before its page is up, until
    ESPHome takes the starts for a boot loop and starts in safe mode - its
    update service alone, on LibreTiny's port, and no page
    (docs/beken-research.md#esphome-in-safe-mode); then the tool, as a person
    would run it, until the device is converted. That must have known it for
    ESPHome in safe mode and waited it out (routes/source.esphome_safe_mode),
    never taken it for a device on Sonoff's firmware (FAIL-TAKEN-FOR-SONOFF).
    Safe mode lasts five minutes, the device's time held to the wall's
    (device.hold_to_wall): a run that found ESPHome itself again came too late
    (MISTIMED)."""
    service = esphome_ota.port_for("beken")
    for cuts in range(1, SAFE_MODE_CUTS + 1):
        instance.power("cycle")
        deadline = time.monotonic() + SAFE_MODE_ANSWERS
        while service not in ports_open(instance.lease(), service):
            if time.monotonic() > deadline:
                notes["safemode_cuts"] = cuts
                return dict(verdict="NOT-FIRED", runs=0)   # its update service never came up
            time.sleep(0.5)
        time.sleep(3)   # a normal start has its page up by now (seen: 3 s after)
        if 80 in ports_open(instance.lease(), 80):
            continue
        time.sleep(5)
        if 80 not in ports_open(instance.lease(), 80):
            break
    else:
        notes["safemode_cuts"] = SAFE_MODE_CUTS
        return dict(verdict="NOT-FIRED", runs=0)
    notes["safemode_cuts"] = cuts
    finish(instance.tool(target, log, new=True), instance)
    runs = 1
    while not converted(log) and runs <= RECOVERY_RUNS:
        recover(instance, target, notes)
        finish(instance.tool(target, log), instance)
        runs += 1
    texts = instance.run_texts()
    notes["waited_out"] = any("ESPHome in safe mode" in text for text in texts)
    if not converted(log):
        return dict(verdict="FAIL", runs=runs)
    if notes["waited_out"]:
        return dict(verdict="PASS", runs=runs)
    found_itself = texts and re.search(r"This run is for the device at \S+.*, running ESPHome", texts[0])
    return dict(verdict="MISTIMED" if found_itself else "FAIL-TAKEN-FOR-SONOFF", runs=runs)


def esphome_now(instance: Instance) -> tuple[str | None, str | None]:
    """When the device's ESPHome says it was built, and what its Calibration
    sensor says, as the tool asks them (esphome.api_device_info,
    calibration_state): Nones where it does not answer."""
    address = instance.lease()
    if not address:
        return None, None
    info = esphome.api_device_info(address)
    return (info and info["built"]) or None, esphome.calibration_state(address)


def own_build_scenario(instance: Instance, log: Path, notes: dict) -> dict:
    """ownbuild-replaced: the device on ESPHome given a build of its own, as an
    ESPHome builder that adopted it installs one (tools/repo/own_build.py); the
    tool to ESPHome must say it is the device's own and leave it be, then with
    --replace-own-build put the published build back, its calibration kept
    (own_build.problem). Judged after as an update (OWN_BUILD_JUDGED_AS)."""
    pin = beken_images.pin(STATS_DEVICE, "esphome")
    built, notes["calibration"] = esphome_now(instance)
    image, own = own_build.beken((REPO / pin["file"]).read_bytes(), pin["built"], f"esphome-{STATS_DEVICE.key}")
    try:
        esphome_ota.upload(instance.lease(), image, port=esphome_ota.port_for("beken"), timeout=30)
    except (OSError, esphome_ota.OTAError) as exc:
        notes["own_not_sent"] = str(exc)
        return dict(verdict="NOT-FIRED", runs=0)
    deadline = time.monotonic() + OWN_BUILD_STARTS
    while built != own and time.monotonic() < deadline:
        time.sleep(5)
        built = esphome_now(instance)[0]
    if built != own:
        notes["own_not_started"] = built
        return dict(verdict="NOT-FIRED", runs=0)
    notes["own"] = own
    before = log.stat().st_size if log.exists() else 0
    finish(instance.tool("esphome", log, new=True), instance)
    with open(log, encoding="utf-8", errors="replace") as said:
        said.seek(before)
        notes["refused"] = "It is a build of its own" in re.sub(r"\s+", " ", said.read())
    notes["refused_built"] = esphome_now(instance)[0]
    finish(instance.tool("esphome", log, more=("--replace-own-build",)), instance)
    runs = 2
    while not converted(log) and runs <= RECOVERY_RUNS + 1:
        recover(instance, "esphome", notes)
        finish(instance.tool("esphome", log), instance)
        runs += 1
    if not converted(log):
        return dict(verdict="FAIL", runs=runs, route=OWN_BUILD_JUDGED_AS)
    notes["built_now"], notes["calibration_now"] = esphome_now(instance)
    return dict(verdict=own_build.problem(notes, pin["built"]) or "PASS", runs=runs, route=OWN_BUILD_JUDGED_AS)


def second_cut(instance: Instance, run: subprocess.Popen, sc: dict, notes: dict, cut_at: float, ends: dict) -> bool:
    """A double's second fault, in the run under way, as its step goes on
    after the first: once the transfer the first landed in moves again
    (fault_points.moving_again), looked for from the moment the first fault
    is over - the device back and written to again, or fetching what the run
    sent it again, or fetching on once the network is back. Not a resend
    waited for, nor a time: a step riding the first out may send nothing
    again (the installer's writes, N2 to N4, never do), and its data then
    moves on regardless (seen: a step over within a minute, nothing sent
    again, the second never brought, NOT-FIRED). `cut_at` is when the first
    came; `ends`, the event the step ends with. Where the step or the run
    ends first, nothing of it moving again, the next run gets the second at
    the scenario's point. Whether it was brought."""
    back = time.time()
    suite = suite_of(instance)
    if "moved" in suite.scenario_point(sc)[0][-1]:
        mark = fault_points.moving_again(instance.last_events(), cut_at, back)
    elif (again := suite.AGAIN_AT.get((sc["route"], sc["step"], sc["arg"]))) is not None:
        # A step that moves no data: its own next work after the first (AGAIN_AT),
        # never the last transfer before it, another step's (seen: B4's backup
        # waited for at a still L1, the second never brought).
        mark = fault_points.again_mark(again, back)
    else:
        return False
    marks = [mark]
    # The step's end looked for from the first fault on: one told as it lasted
    # ends the step too. The mark itself only after it (`after`). The run's
    # end as well, in the order told: the watch's own look for it comes only
    # once the mark is not there, so a mark told after it would be taken.
    if (at_point(instance, marks, [ends, {"event": "ended"}], run, cut_at) != "reached"
            or run.poll() is not None):
        # Not once the run has ended (seen: its computer gone, the fault not applied).
        return False
    notes[fault_verdicts.SECOND_CUT] = True
    bring(instance, *fault_verdicts.doubled(sc["arg"]), notes, run, ends)
    return True


def backup_held(instance) -> bool:
    """Whether the device's backup a run took is whole, as the suite
    `instance` runs in (suite_of) judges its family's backups: each family
    files its own manifest (backup_whole)."""
    return suite_of(instance).backup_whole(instance)


def backup_whole(instance: Instance) -> bool:
    """Whether the device's backup this run took is there, every file of it as
    its manifest says (records.save_beken_backup)."""
    import hashlib
    found = list((instance.state / "work/captures/devices").glob("*/sonoff-backup/backup.json"))
    for manifest in found:
        try:
            regions = json.loads(manifest.read_text(encoding="utf-8"))["regions"]
            if any(hashlib.sha256((manifest.parent / name).read_bytes()).hexdigest() != region["sha256"]
                   for name, region in regions.items()):
                return False
        except (OSError, ValueError, KeyError):
            return False
    return bool(found)


def stale_record(sc: dict, info: dict[str, str], mac: str) -> run_record.Record:
    """The record a stale scenario plants (STALE_SAID's status, its `arg`):
    this device's, by what its installer says of itself (`info`, as
    helper.record_of checks it) and its MAC; to the firmware the run is given
    where it is over, else to the other, its claims what a merge would take."""
    chip, size, table = facts(info)
    target = sc["route"].split(">")[1]
    over = sc["arg"] == run_record.COMPLETE
    return run_record.Record(kind=STATS_DEVICE.key, firmware=target if over else OTHER[target], chip=chip,
                             flash_size=size or layouts.of(STATS_DEVICE.layout).flash_size,
                             mac_sha256=run_record.mac_sha256(mac), run=STALE_RUN, begun=STALE_BEGUN,
                             table_sha256=table, backup_taken=True, sonoff_whole=over, status=sc["arg"])


def plant_record(host: str, sc: dict) -> tuple[int, run_record.Record]:
    """The scenario's stale record (stale_record) written over both places of
    the installer's record at `host`, through its POST /write, and read back:
    where it went, and the record. OSError, or the helper's refusal, where it
    is not there."""
    helper = helper_protocol.Helper(host)
    info = helper.info()
    at = helper_protocol.record_place(info)
    if at is None:
        raise OSError("the installer names no place for the run's record")
    planted = stale_record(sc, info, backup.mac_from(helper.read))
    helper.write(at, run_record.encode(planted, 1).ljust(run_record.SIZE, b"\xff"), facts(info)[2])
    found = run_record.latest(helper.read(at, run_record.SIZE))
    if found is None or found[2] != planted:
        raise OSError(f"the record read back at 0x{at:x} is not the one written")
    return at, planted


def device_record(instance: Instance, at: int) -> run_record.Record | None:
    """The run's record the device's flash holds at `at`, as it was left at
    its last start (bekensim keeps it as the firmware writes it): None for none."""
    try:
        with open(instance.state / "flash.bin", "rb") as flash:
            flash.seek(at)
            found = run_record.latest(flash.read(run_record.SIZE))
    except (OSError, run_record.LaterFormat):
        return None
    return found[2] if found else None


def run_ids(instance: Instance) -> set[str]:
    """The run id of each of this scenario's runs, as its state keeps it."""
    found = set()
    for log in instance.runs():
        try:
            found.add(json.loads((log.parent / "autoflash-state.json").read_text(encoding="utf-8"))["run_id"])
        except (OSError, ValueError, KeyError):
            pass
    return found


def stale_problem(planted: run_record.Record, text: str, after: run_record.Record | None, ids: set[str],
                  target: str, backed_up: bool) -> str | None:
    """What a converted stale scenario shows wrong, from its runs' words
    (`text`), the device's record after them (`after`), their run ids and
    whether a whole backup was taken here: the planted record carried on
    (FAIL-STALE-CARRIED), or left out without saying why (FAIL-STALE-UNSAID);
    the device's record not the run's own, whole and complete, with nothing of
    the planted one's in it (FAIL-STALE-MERGED); no backup (FAIL-NO-BACKUP)."""
    clean = re.sub(r"\x1b\[[0-9;]*m", "", text)
    if fault_verdicts.CARRIED_BY_RECORD in clean:
        return "FAIL-STALE-CARRIED"
    if STALE_SAID[planted.status] not in clean:
        return "FAIL-STALE-UNSAID"
    if (after is None or after.run == planted.run or after.run not in ids or after.status != run_record.COMPLETE
            or after.firmware != target or not after.backup_taken or not after.sonoff_whole):
        return "FAIL-STALE-MERGED"
    if not backed_up:
        return "FAIL-NO-BACKUP"
    return None


def stale_scenario(instance: Instance, sc: dict, target: str, log: Path, notes: dict) -> dict:
    """A stale record planted on the device on the installer (plant_record),
    this computer's records of the device taken away first, as on another
    computer; then the tool to `target`, given it, run again as a person
    would until it converts; judged by stale_problem. NOT-FIRED where the
    record could not be planted."""
    notes["elsewhere"] = fault_verdicts.go_elsewhere(instance.records(), log.parent / "first-computer", close=None)
    try:
        at, planted = plant_record(instance.lease() or "", sc)
    except (OSError, ValueError) as exc:   # the helper's errors and refusals among them
        notes["planted"] = f"not planted: {exc}"
        return dict(verdict="NOT-FIRED")
    notes["planted"] = f"0x{at:x}: {planted.status}, to {planted.firmware}, run {planted.run}"
    runs = 0
    while not converted(log) and runs <= RECOVERY_RUNS:
        if runs:
            recover(instance, target, notes)
        finish(instance.tool(target, log), instance)
        runs += 1
    if not converted(log):
        return dict(verdict="FAIL", runs=runs)
    after = device_record(instance, at)
    notes["record_after"] = None if after is None else f"{after.status}, to {after.firmware}, run {after.run}"
    wrong = stale_problem(planted, "".join(instance.run_texts()), after, run_ids(instance), target,
                          backup_held(instance))
    return dict(verdict=wrong or "PASS", runs=runs)


def run_to_step(instance: Instance, sc: dict, step: str, target: str, log: Path,
                notes: dict) -> tuple[subprocess.Popen, float] | None:
    """A run of the tool to `target` from the scenario's start, until it
    begins `step`: the run, and when it was started. A run a fault ended
    reaches its later steps only through runs again, with the switch off and
    on the tool asks for, as a person would. None where no run began it
    within RECOVERY_RUNS more, or one converted the device first, which is
    noted (not_reached)."""
    started = time.time()
    run = instance.tool(target, log, new=True)
    reruns = 0
    while not wait_for_step(instance, step, run):
        run.wait(timeout=60)
        reruns += 1
        if reruns > RECOVERY_RUNS or converted(log):
            notes["not_reached"] = f"{sc['step']}: never begun"
            return None
        recover(instance, target, notes)
        started = time.time()
        run = instance.tool(target, log)
    return run, started


def step_scenario(instance: Instance, sc: dict, target: str, log: Path, notes: dict) -> dict:
    # A fault in the end-of-run check waits for the route's last step: the
    # check follows it, in the same run.
    suite = suite_of(instance)
    step = suite.ROUTES[sc["route"]][-1] if sc["step"] == END_CHECK_STEP else sc["step"]
    reached = run_to_step(instance, sc, step, target, log, notes)
    if reached is None:
        return dict(verdict="NOT-REACHED")
    run, started = reached
    marks, unless = suite.scenario_point(sc)
    settings = sc["at"] in fault_points.SETTINGS_POINTS
    # The end-of-run check has none of its own: the run's end is its end.
    end = fault_points.settings_end(step, sc["at"]) if settings else {"event": "done", "step": sc["step"]}
    if sc["fault"] == "readdress":
        # Once the step is done: the device takes its new address as it next asks.
        marks, unless = [marks[0], *unless], []
    elif sc["fault"] == "corrupt":
        marks, unless = suite.scenario_point({**sc, "at": 0})   # as its data begins to move: what is changed is of it
    action = IN_EMULATOR.get(fault_points.FIRST_MOMENT.get(sc["fault"], ("",))[0])
    if sc["step"] == END_CHECK_STEP or settings and action:
        # Brought where its point is followed, inside the emulator, then kept on (inject).
        found = instance.in_emulator({"marks": marks, "unless": unless, "since": started, "action": action}, run)
        point_found = found["state"]
        if point_found == "failed" or found.get("armed") not in (None, "ok"):
            not_applied(notes, f"{action} at the point: {found.get('armed') or found.get('error')}")
    else:
        point_found = at_point(instance, marks, unless, run, started)
    if point_found == "failed":
        # Whether it was switched off is not known, and nothing after switches it on again.
        (instance.router if sc["fault"] == "outage" else instance.power)("on")
    elif point_found != "reached":
        notes["not_reached"] = f"{sc['step']} at {sc['at']}: {fault_points.describe(marks)}"
    elif sc["fault"] == "readdress":
        readdress(instance, notes)
    else:
        notes["point"] = fault_points.describe(marks)
        fault, arg = fault_verdicts.doubled(sc["arg"]) if sc["fault"] == "double" else (sc["fault"], sc["arg"])
        cut_at = time.time()
        bring(instance, fault, arg, notes, run, end, target=target)
        if fault == "crash":
            run.wait(timeout=60)
            time.sleep(arg)
        if sc["fault"] == "double":
            second_cut(instance, run, sc, notes, cut_at, end)
    finish(run, instance)
    if sc.get("then") == fault_points.CHANGED and point_found == "reached":
        changed_between(instance, log, notes)
    elsewhere = sc.get("then") == ELSEWHERE
    if elsewhere:
        # Each run's computer is a container of its own (beken-emu.sh
        # computer), gone with the run, and any firewall rule with it.
        notes["elsewhere"] = fault_verdicts.go_elsewhere(instance.records(), log.parent / "first-computer", close=None)
        elsewhere_from = log.stat().st_size
        look_before_run(instance)   # no wait for the installer of a device lost from outside, or bricked
        # Carried on from another computer, later: once the installer is up,
        # as its serial output says (INSTALLER_UP). Cut off in N1, the device
        # may not have started it yet, and a run then finds Sonoff's firmware,
        # to be told the firmware as any run from it is (seen on the interim
        # firmware before it: FAIL-ASKED-FIRMWARE, its run 2 s after the cut).
        up = fault_points.Watch(INSTALLER_UP, None, str(instance.state / "serial.log"), serial_from=0)
        deadline = time.monotonic() + ELSEWHERE_WAIT
        while up.poll() != "reached" and time.monotonic() < deadline:
            time.sleep(1)
    # After Ctrl-C twice, the person runs it to the other firmware (switch) or
    # afresh (new), as the Espressif suite's cancel does; else as it was.
    route = route_after(sc["route"], (sc["fault"], sc["arg"]) == ("cancel", "switch"), suite.OTHER)
    target = route.split(">")[1]
    afresh = (sc["fault"], sc["arg"]) == ("cancel", "new")
    second = sc["fault"] == "double" and not notes.get(fault_verdicts.SECOND_CUT)
    runs = 1
    while not converted(log) and runs <= RECOVERY_RUNS:
        recover(instance, target, notes)
        again_since = time.time()
        run = instance.tool(target, log, new=afresh, firmware=not elsewhere)
        if second and at_point(instance, *suite.scenario_point(sc), run, again_since) == "reached":
            # The second fault, as the tool sends the step again.
            notes[fault_verdicts.SECOND_CUT], second = True, False
            bring(instance, *fault_verdicts.doubled(sc["arg"]), notes, run, end)
        finish(run, instance)
        runs += 1
        # A switch to the other firmware part way is refused, the run saying to
        # start again with --new: as the person told, as the Espressif suite does.
        afresh = (sc["fault"], sc["arg"]) == ("cancel", "switch") and SWITCH_REFUSED in instance.last_log()
        if afresh:
            notes["switch_refused"] = True
    if sc["fault"] == "readdress":
        notes["moved_to"] = instance.lease()
    note_said(instance, sc, notes)
    ok = converted(log)
    nothing = untried(instance, sc, notes, runs) if ok else None
    # No handling of a fault never tried to judge - but of a double's first, which was.
    wrong = (None if nothing and sc["fault"] != "double"
             else handling_verdict(sc, notes, ok, runs, instance.run_texts))
    if sc["fault"] == "diskfull" and not backup_held(instance):
        wrong = "FAIL-BAD-BACKUP"   # never on without the whole backup
    if elsewhere and not wrong:
        # Asked, not carried on by its record, another firmware, or no backup.
        # The screens since, and the runs' own logs: every run here is one since.
        wrong = fault_verdicts.elsewhere_problem(log.read_bytes()[elsewhere_from:].decode("utf-8", "replace")
                                                 + "".join(instance.run_texts()), target, instance.records(),
                                                 sc["step"])
    if wrong:
        return dict(verdict=wrong, runs=runs, route=route)
    return dict(verdict=(nothing or "PASS") if ok else "FAIL", runs=runs, route=route)


# -- the read of Sonoff's settings a conversion carries across --------------------


def settings_scenario(instance: Instance, sc: dict, target: str, log: Path, notes: dict) -> dict:
    """A conversion with its fault at the read of Sonoff's settings
    (fault_points.settings_scenarios), of a device read out before and given a
    setting since (read_out_first): then the steps' own way of trying it
    (step_scenario), and, once converted, whatever became of the fault, the
    device must have the setting last made, and its backup be as the readout
    left it (fault_verdicts.settings_verdict)."""
    from tools.repo import emulator_check
    problem = read_out_first(instance, sc, log.parent)
    if problem:
        notes["set_up"] = problem
        return dict(verdict="NOT-FIRED")   # nothing of it was tried
    taken = fault_verdicts.backup_files(instance.records())
    outcome = step_scenario(instance, sc, target, log, notes)
    if outcome["verdict"] not in ("PASS", *fault_verdicts.UNTRIED) or not converted(log):
        return outcome
    address = instance.lease()
    problem = emulator_check.setting_problem(suite_of(instance).STATS_DEVICE, address, target,
                                             log.parent / "settings.log") if address else "the device has no address"
    wrong = fault_verdicts.settings_verdict(problem, instance.records(), taken, notes)
    return dict(outcome, verdict=wrong) if wrong else outcome


def read_out_first(instance: Instance, sc: dict, folder: Path) -> str | None:
    """The device, on Sonoff's firmware, read out, so with a backup of its
    settings as they were, then switched off and on, and given a setting
    since: the one it must end with, or, where that is made later
    (changed_between), another. What is wrong where a part of it fails. The
    readout's run is none of the scenario's (Instance.runs), and its names go
    with its container."""
    from tools.repo import emulator_check
    run = instance.tool("readout", folder / "readout.log", new=True)
    finish(run, instance)
    if run.returncode or not fault_verdicts.backup_files(instance.records()):
        return f"the readout before it ended with exit status {run.returncode}, or kept no backup"
    instance.before = {fault_verdicts.filed_as(path) for path in instance.all_runs()}
    instance.starts.starting()   # its own restart, as the check's are
    instance.stop()
    if not instance.start("sonoff"):
        return "the device did not start again on Sonoff's firmware after the readout"
    return given_in_app(instance, folder, emulator_check.MOVED_INCHING if sc.get("then") == fault_points.CHANGED
                        else emulator_check.GOES_OFF)


def given_in_app(instance: Instance, folder: Path, width: int) -> str | None:
    """Inching of `width` ms set on Sonoff's firmware (params_in_app), and
    saved there; what is wrong where it is not taken."""
    from tools.repo import emulator_check
    suite = suite_of(instance)
    with open(folder / "app.log", "a", encoding="utf-8") as out:
        problem = params_in_app(instance, suite, out, emulator_check.inching_params(suite.STATS_DEVICE, width))
    time.sleep(SAVED_AFTER)
    return problem


def changed_between(instance: Instance, log: Path, notes: dict) -> None:
    """A run cut off once it has read Sonoff's settings: the device switched
    off and on, which starts Sonoff's firmware while nothing is written over
    it, and the setting it must end with made there, before the run is carried
    on. Noted as not applied where the device is not back on that firmware."""
    from tools.repo import emulator_check
    look_before_run(instance)
    instance.since = len(instance.stub_said())
    if not cut_power(instance, OFF_FOR):
        not_applied(notes, "the power cut after the read")
    elif not instance.ready("sonoff"):
        not_applied(notes, "Sonoff's firmware back after the read")
    elif problem := given_in_app(instance, log.parent, emulator_check.GOES_OFF):
        not_applied(notes, f"the setting changed after the read: {problem}")


# -- a power cut at a flash write (a write cut) --------------------------------
# A scenario with a `part` (its suite's: cut_of) cuts the device's power at one
# of its flash writes, as bekensim's FlashStore cuts it: an erase once done,
# the sector all 0xFF, a program half way; the device then started again by
# its supervisor 5 s later (device_bekensim.run_once, "halted"), unless its
# state's power says off - a deviceoff-5. Its line as the cut comes, in the
# device's serial output: the change's kind, where it began, its number.
CUT_LINE = re.compile(rb"power cut at (erase|program) 0x([0-9a-fA-F]+) \(change #(\d+)\)")
# How often the serial output is looked at for it.
CUT_POLL = 0.05


def say_in(log: Path, text: str) -> None:
    """A line of the scenario's own in its log, as the person's are (Person.say)."""
    with open(log, "a", encoding="utf-8") as out:
        out.write(f"{time.strftime('%T')} {text}\n")


def cut_landing(fired: dict, cut: dict, step: str) -> str | None:
    """Why a write cut that came (`fired`: its line's "kind" and "address",
    and the newest run's "events" as it came) did not land in the part
    `cut` names (cut_of: its "span", and its write's "event") in `step`: its
    address not the part's, or the run's last phase then not the part's own -
    for a write with no event of its own, the step not begun, or done. None
    where it landed."""
    start, end = cut["span"]
    if not start <= fired["address"] < end:
        return f"at {fired['kind']} 0x{fired['address']:06x}, not in its part's 0x{start:06x}-0x{end:06x}"
    events = fired["events"]
    if cut.get("event"):
        phases = [item.get("phase") for item in events if item.get("event") == "phase"]
        if not phases or phases[-1] != cut["event"]:
            return f"in phase {phases[-1] if phases else 'none'}, not {cut['event']}"
        return None
    begun = [at for at, item in enumerate(events) if item.get("event") == "began" and item.get("step") == step]
    if not begun:
        return f"before {step} began"
    if any(item.get("event") == "done" and item.get("step") == step for item in events[begun[-1]:]):
        return f"after {step} was done"
    return None


def write_cut_verdict(fired: bool, mistimed: str | None, done: bool, window: str | None,
                      bricked: Callable[[], bool], revive: bool, notes: dict, runs: int) -> str:
    """A write cut's verdict: NOT-FIRED where the cut never came and the
    device converted all the same (FAIL where it did not); `done`, the device
    converted, is MISTIMED where it came elsewhere (`mistimed`, why), else
    PASS - noted where its part is in a brick window (`window`) as recovered,
    which says the window is smaller - unless a revive was not
    (fault_verdicts.revive_problem); not converted, a device that cannot start
    (`bricked`, asked only then) is EXPECTED-BRICK in a window and BRICK
    anywhere else, a cut that came elsewhere included, never accepted; else
    FAIL, or FAIL-NOT-REVIVED."""
    if not fired:
        return "NOT-FIRED" if done else "FAIL"
    if mistimed:
        notes["mistimed"] = mistimed
    if done and mistimed:
        return "MISTIMED"
    if done:
        if revive and (problem := fault_verdicts.revive_problem(notes, done, runs)):
            return problem
        if window:
            notes["window"] = f"{window}: in the window, recovered"
        return "PASS"
    if bricked():
        notes["bricked"] = True
        return fault_verdicts.brick_verdict(bool(window) and not mistimed)
    return (revive and fault_verdicts.revive_problem(notes, done, runs)) or "FAIL"


def off_until_asked(instance: Instance, fired: float, stop: threading.Event, notes: dict, log: Path) -> None:
    """The device kept off, from its cut at `fired`, until a run asks for it
    to be switched off and on (a "switch" event, now, since the cut), noted
    ("revive_asked") and left to the person, who does as asked
    (fault_verdicts.Switching) - switched on here too once they have had the
    time, which is nothing to one on - as the Espressif suite's revive. Not
    asked within fault_verdicts.UNSEEN_OFF seconds, or by the run's end
    (`stop`), switched on unasked, for the runs after."""
    deadline = time.time() + fault_verdicts.UNSEEN_OFF
    while time.time() < deadline and not stop.is_set():
        if any(item["event"] == "switch" and item.get("now") and item.get("at", 0) >= fired
               for item in instance.all_events()):
            notes["revive_asked"] = True
            say_in(log, "FAULT: the run asked for the device to be switched off and on")
            stop.wait(fault_verdicts.SWITCH_TAKES["switch_now"] + 30)
            break
        stop.wait(2)
    else:
        say_in(log, "FAULT: never asked for; switched on unasked")
    instance.power("on")


class CutWatch(threading.Thread):
    """A write cut followed through the device's serial output from where it
    is now: bekensim's line as the armed cut comes (CUT_LINE), kept as
    `fired` with the newest run's events then, which cut_landing judges.
    With `revive`, the device is switched off at once, inside the 5 s its
    supervisor waits before starting it again, and kept off until its run
    asks for it (off_until_asked), `run_ended` ending the wait. `settled` is
    set once it has done all it will; an error of it is kept (`error`), for
    the scenario to raise."""

    def __init__(self, instance: Instance, notes: dict, log: Path, revive: bool):
        super().__init__(daemon=True)
        self.instance, self.notes, self.log, self.revive = instance, notes, log, revive
        self.fired: dict | None = None
        self.error: BaseException | None = None
        self.done, self.run_ended, self.settled = threading.Event(), threading.Event(), threading.Event()
        try:
            self.offset = (instance.state / "serial.log").stat().st_size
        except OSError:
            self.offset = 0

    def run(self) -> None:
        try:
            self.follow()
        except Exception as exc:  # noqa: BLE001 - kept, and raised by the scenario
            self.error = exc
        finally:
            self.settled.set()

    def follow(self) -> None:
        seen = b""
        while not self.done.is_set():
            try:
                with open(self.instance.state / "serial.log", "rb") as serial:
                    serial.seek(self.offset)
                    new = serial.read()
            except OSError:
                new = b""
            self.offset += len(new)
            seen = seen[-512:] + new
            found = CUT_LINE.search(seen)
            if found:
                at = time.time()
                if self.revive:
                    self.instance.power("off")
                self.fired = {"kind": found.group(1).decode(), "address": int(found.group(2), 16),
                              "change": int(found.group(3)), "at": at, "events": self.instance.last_events()}
                if self.revive:
                    say_in(self.log, "FAULT: the device kept off after its cut")
                    off_until_asked(self.instance, at, self.run_ended, self.notes, self.log)
                return
            self.done.wait(CUT_POLL)


def arm_cut(instance: Instance, cut: dict, marks: list, unless: list, run: subprocess.Popen, since: float,
            notes: dict) -> str:
    """The cut armed at its mark (the suite's scenario_point), inside the
    device's container the moment the mark comes (Instance.in_emulator,
    fault_points' cut-at action), in time for a write that follows its mark
    within milliseconds: "armed", "missed" where the mark never came in its
    step (noted: not_reached), or "failed" where the device did not take it
    (noted)."""
    # Its address chosen as it is armed, from the device's flash there, where its suite says so
    # (fault_points.chosen_cut).
    choose = {"choose": cut["choose"]} if cut.get("choose") else {}
    found = instance.in_emulator({"marks": marks, "unless": unless, "since": since, "action": "cut-at",
                                  "cut": cut["cut"], **choose}, run)
    answer = None if found["state"] in ("missed", "stopped") else (
        found.get("armed") or f"error: {found.get('error') or found['state']}")
    armed = found.get("armed_cut") or cut["cut"]
    if answer is None:
        notes["not_reached"] = f"{fault_points.describe(marks)}, to arm {cut['cut']}"
        return "missed"
    notes["armed"] = answer
    notes["cut_at"] = armed
    if answer != "ok":
        not_applied(notes, f"the cut armed at {cut['cut']}: {answer}")
        return "failed"
    notes["point"] = fault_points.describe(marks)
    return "armed"


def keep_cut_off(instance: Instance, sc: dict, cut: dict, run: subprocess.Popen, watch: CutWatch,
                 notes: dict, started: float) -> None:
    """The armed cut kept off the steps after its own: once the step is done
    and the cut has not come, armed again at an address nothing later
    writes (the cut's "keep_off"), replacing it, as bekensim takes no
    disarm. A cut that comes late all the same is MISTIMED (cut_landing).
    Looked for no longer than the run, `started` then, may take (its
    suite's RUN_LIMIT): finish() then ends it."""
    deadline = started + suite_of(instance).RUN_LIMIT
    while watch.fired is None and run.poll() is None and time.time() < deadline:
        if happened(instance, "done", step=sc["step"]):
            if cut.get("keep_off") and watch.fired is None:
                notes["kept_off"] = f"{cut['keep_off']}: {instance.cut_at(cut['keep_off'])}"
            return
        time.sleep(STEP_POLL)


# How often a run whose cut came is looked at for the device bricked: nothing
# the run waits for then comes, so it is ended, not let run out its RUN_LIMIT
# (seen: 25 minutes, after W1's sector 0 cut erased).
BRICK_LOOK = 5.0


def end_if_bricked(instance: Instance, run: subprocess.Popen, watch: CutWatch, bricked: Callable[..., bool],
                   notes: dict, started: float) -> None:
    """Until the run ends, or has taken as long as it may from `started` (its
    suite's RUN_LIMIT, when finish() ends it): once the cut has come and the
    device cannot start (`bricked`), the run is ended, its computer killed,
    as a person would give up on a device that shows nothing. Not before
    the watch has done all it will (`settled`): a revive's device, kept
    off, starts nothing until it is switched on again. Each look for a brick
    takes no longer than the time left."""
    deadline = started + suite_of(instance).RUN_LIMIT
    while run.poll() is None and time.time() < deadline:
        if watch.fired and watch.settled.is_set() and bricked(deadline - time.time()):
            emulator_harness.answered("kill", instance.computer)
            notes["run_ended_bricked"] = True
            return
        time.sleep(BRICK_LOOK)


def write_cut_scenario(instance: Instance, sc: dict, target: str, log: Path, notes: dict) -> dict:
    """A power cut at a flash write: the run to `target` taken to the step,
    the cut armed at its mark (arm_cut) as its suite says (cut_of), and
    kept off the steps after (keep_cut_off); where it landed judged as it
    comes (CutWatch, cut_landing). Then, as after any deviceoff, the tool run
    again as a person would until the device is converted or RECOVERY_RUNS
    more have failed - none after the first where the cut came and the
    device cannot start (bricked_now), in a brick window or not: nothing
    recovers it, and its container may have gone with it (ended_by_device).
    A revive (deviceoff-UNSEEN_OFF) keeps the device off until its run asks.
    The device's flash journal is kept beside its log. write_cut_verdict
    judges it."""
    suite = suite_of(instance)
    reached = run_to_step(instance, sc, sc["step"], target, log, notes)
    if reached is None:
        return dict(verdict="NOT-REACHED")
    run, started = reached
    cut = suite.cut_of(instance, sc)
    if not cut:
        not_applied(notes, "its suite names no write to cut")
        finish(run, instance)
        return dict(verdict="NOT-FIRED", runs=1)
    notes["cut_at"] = cut["cut"]
    revive = sc["arg"] == fault_verdicts.UNSEEN_OFF
    watch = CutWatch(instance, notes, log, revive)
    watch.start()
    runs, window = 1, suite.window_of(sc)

    def bricked(within: float | None = None) -> bool:   # its container gone with it is no outside restart
        return bricked_now(instance, within)
    try:
        armed = arm_cut(instance, cut, *suite.scenario_point(sc), run, started, notes)
        if armed == "armed":
            keep_cut_off(instance, sc, cut, run, watch, notes, started)
            end_if_bricked(instance, run, watch, bricked, notes, started)
        finish(run, instance, started)
        watch.run_ended.set()
        if watch.fired:
            watch.settled.wait(fault_verdicts.UNSEEN_OFF + 120)   # a revive's device switched on first
        while not converted(log) and runs <= RECOVERY_RUNS and not (watch.fired and bricked()):
            recover(instance, target, notes)
            watch.run_ended.clear()
            finish(instance.tool(target, log), instance)
            watch.run_ended.set()
            runs += 1
    finally:
        watch.done.set()
        watch.run_ended.set()
        watch.join(30)
        emulator_harness.cleaned_up(print, lambda: fault_verdicts.keep_log(instance.state / "flash.journal",
                                                                           log.parent / "flash.journal"))
    if watch.error is not None:
        raise watch.error
    if armed == "missed":
        return dict(verdict="NOT-REACHED", runs=runs)
    fired = watch.fired
    if fired:
        notes["cut"] = f"{fired['kind']} 0x{fired['address']:06x} (change #{fired['change']})"
    mistimed = cut_landing(fired, cut, sc["step"]) if fired else None
    return dict(verdict=write_cut_verdict(bool(fired), mistimed, converted(log), window, bricked, revive, notes,
                                          runs), runs=runs)


def to_api(sc: dict) -> bool:
    """Whether the scenario's readout goes to the API beside the emulator: the
    one fresh from Sonoff's firmware with no fault, so both sides of a readout
    are seen as a person's goes; each other is kept unsent, for what a fault
    left of it."""
    return sc["route"] == "sonoff>readout" and sc["fault"] == "none"


def api_problems(instance: Instance, log: Path) -> list[str] | None:
    """What the API beside the emulator was asked and kept of this scenario's
    newest readout (fault_verdicts.readout_api_problems), as "VERDICT: why";
    [] for nothing wrong, None with no run. What it was asked and kept is kept
    beside the scenario's log."""
    runs = instance.runs()
    if not runs:
        return None
    api = log.with_name(f"{log.stem}-api")
    shutil.rmtree(api, ignore_errors=True)
    if (instance.state / "api").is_dir():
        shutil.copytree(instance.state / "api", api)
    else:
        api.mkdir()
    kept = sorted(path.name for path in runs[-1].parent.glob("readout*.tar"))
    run = fault_verdicts.last_run(runs[-1].read_text(encoding="utf-8", errors="replace"))
    suite = suite_of(instance)
    problems, _ = fault_verdicts.readout_api_problems(run, True, api, 1, suite.STATS_DEVICE.example_product_model,
                                                      suite.DEVICE.family, kept)
    return [f"{verdict}: {why}" for verdict, why in problems]


def kept_readout(instance: Instance) -> Path | None:
    """The newest readout.tar this scenario's runs kept, or None."""
    kept = [path.parent / READOUT for path in instance.runs() if (path.parent / READOUT).is_file()]
    return kept[-1] if kept else None


def readout_problems(instance: Instance) -> list[str] | None:
    """What the newest readout.tar this scenario's runs kept (kept_readout)
    lacks (fault_verdicts.readout_problems), judged as its device's family's
    (Instance.kind: a Beken one's, or another emulator's device on bekensim,
    an ESP8266's), or None when none kept one."""
    kept = kept_readout(instance)
    if kept is None:
        return None
    return fault_verdicts.readout_problems(kept.read_bytes(), instance.kind.family)


def cut_of(instance: Instance, sc: dict) -> dict | None:
    """What a write cut's scenario (one with a `part`) cuts, on `instance`
    as it is now (write_cut_scenario): {"cut": KIND:ADDRESS[:N] to arm,
    "span": (start, end), the part's addresses, "event": the phase its write
    begins with (None where it has none of its own: the step begun and not
    done), "keep_off": KIND:ADDRESS to arm once the step is done, where
    nothing later writes}. None here: the Beken suite has no write cuts."""
    return None


def window_of(sc: dict) -> str | None:
    """The brick window a write cut's part is in - where no order of writes
    makes a cut safe, so a device that cannot start after it is
    EXPECTED-BRICK - by its name; None for none, as every Beken part."""
    return None


def bricked(instance: Instance, within: float | None = None) -> bool:
    """Whether the device cannot start, as its serial output shows after its
    fault (bricked_now), looked for `within` seconds at most: False here, as
    the Beken suite has always had it."""
    return False


def spoilt_firmware(instance: Instance, target: str, sc: dict) -> str | None:
    """Why the firmware the converted device on `instance` holds is not the
    one the run was to put on it: None, as what takes each on a Beken device
    (the installer, the stock bootloader, ESPHome's update) checks the whole
    of it first."""
    return None


def start_held(instance: Instance, sc: dict) -> str | None:
    """Why the scenario `sc`'s runs on `instance` did not go as its start
    means (a start whose premise its route needs), once they are done: None,
    as every Beken start is the device it says."""
    return None


def copy_problem(instance: Instance) -> str | None:
    """What is wrong with the readout's kept copy, judged with the device
    off (check_way): nothing for a Beken device. Only Sonoff's ESP8266
    firmware is known to bind its flash to its chip, so only an ESP8266
    copy is started to be judged (tools/espressif/emulator/esp8266/check.py)."""
    return None


def settle(instance: Instance, since: int, wait: float = 120) -> None:
    """Until the device has started on Sonoff's firmware (in eWeLink since the
    stub's log was `since` long) or on OpenBeken (answering), or `wait` runs out."""
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline and not (instance.online(since) or instance.answering()):
        time.sleep(3)


def sonoff_works(instance: Instance, wait: float = ONLINE_WITHIN) -> bool:
    """Whether the device, switched off and on, starts Sonoff's firmware and is
    back in eWeLink: on its Sonoff firmware, and working."""
    since = len(instance.stub_said())
    instance.power("cycle")
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        if instance.online(since):
            return not instance.answering()
        time.sleep(3)
    return False


def readout_scenario(instance: Instance, sc: dict, log: Path, notes: dict) -> dict:
    """A readout of the device, with the fault in the phase under test; then
    what a person does, up to RECOVERY_RUNS times: switch the device off and on
    where the run said to, put Sonoff's firmware back with the tool where the
    device was left on OpenBeken, else read it out again - until a whole readout
    is kept. It passes when one is, and the device works on Sonoff's firmware."""
    if sc["route"].split(">")[0] != "sonoff":
        return converted_readout(instance, log, notes)
    sent = to_api(sc)

    def problems_now() -> list[str] | None:
        return api_problems(instance, log) if sent else readout_problems(instance)
    spoil = ("--simulate-bad-image", "readout") if sc["fault"] == "badimage" else ()
    started = time.time()
    run = instance.tool("readout", log, api=sent, **({"more": spoil} if spoil else {}))
    second = sc["fault"] == "double"
    if sc["fault"] not in ("none", "badimage"):
        marks, unless = point(sc["step"], sc["at"])
        if sc["fault"] in ("readdress", "diskfull"):
            # As the read ends: the device then asked for at the address it had,
            # or the readout written as the disk fills.
            marks, unless = [marks[0], *unless], []
        elif sc["fault"] == "corrupt":
            marks, unless = point(sc["step"], 0)
        if at_point(instance, marks, unless, run, started) != "reached":
            notes["not_reached"] = f"{sc['step']} at {sc['at']}: {fault_points.describe(marks)}"
        else:
            notes["point"] = fault_points.describe(marks)
        end = {"event": "phase", "phase": READOUT_PHASES[sc["step"]][1]}
        if notes.get("not_reached"):
            second = False   # no fault is brought, and the readout is judged all the same
        elif sc["fault"] == "readdress":
            readdress(instance, notes)
        elif sc["fault"] == "diskfull":
            inject(instance, "diskfull", sc["arg"], notes)
        else:
            fault, arg = fault_verdicts.doubled(sc["arg"]) if second else (sc["fault"], sc["arg"])
            cut_at = time.time()
            bring(instance, fault, arg, notes, run, end, target="readout")
            if fault == "crash":
                run.wait(timeout=60)
                time.sleep(arg)
            if second and second_cut(instance, run, sc, notes, cut_at, end):
                second = False   # ridden out, the read going on: the second, twice running
    finish(run, instance)
    if spoil:   # the reading firmware sent spoilt, as asked (images.as_sent)
        notes["spoilt"] = bool((instance.last_state().get("captures") or {}).get("readout.spoilt"))
    afresh = (sc["fault"], sc["arg"]) == ("cancel", "new")
    runs = 1
    while problems_now() != [] and runs <= RECOVERY_RUNS:
        since = len(instance.stub_said())
        recover(instance, "sonoff", notes)
        settle(instance, since)
        again = "sonoff" if instance.answering() else "readout"
        notes.setdefault("then", []).append(again)
        again_since = time.time()
        run = instance.tool(again, log, new=afresh and again == "readout", api=sent and again == "readout")
        afresh = afresh and again != "readout"   # --new the first time it is read out again
        if second and again == "readout" and at_point(instance, *point("read", sc["at"]), run,
                                                      again_since) == "reached":
            # A double's second fault: as the next readout reads again.
            notes[fault_verdicts.SECOND_CUT], second = True, False
            bring(instance, *fault_verdicts.doubled(sc["arg"]), notes, run,
                  {"event": "phase", "phase": READOUT_PHASES["read"][1]})
        finish(run, instance)
        runs += 1
    if sc["fault"] == "readdress":
        notes["moved_to"] = instance.lease()
    note_said(instance, sc, notes)
    problems = problems_now()
    notes["readout"] = problems if problems is not None else ["none kept"]
    nothing = untried(instance, sc, notes, runs)   # a fault never tried: no handling of it to judge
    wrong = None if nothing else handling_verdict(sc, notes, problems == [], runs, instance.run_texts)
    if wrong:
        return dict(verdict=wrong, runs=runs)
    if problems != []:
        # No whole readout kept; or sent, the API's verdict (api_problems).
        first = notes["readout"][0].split(":")[0]
        return dict(verdict=first if sent and first.startswith("FAIL-") else "FAIL-READOUT", runs=runs)
    if not sonoff_works(instance):
        return dict(verdict="FAIL-NOT-SONOFF", runs=runs)
    return dict(verdict=nothing or "PASS", runs=runs)


def api_run(instance: Instance, log: Path, number: int, since: int, code: int, sc: dict) -> dict:
    """One run of a readout of every device, judged by what the API beside the
    device was asked and kept (fault_verdicts.readout_api_problems): the API
    goes on as the device does, so its requests.log from `since` bytes, this
    run's alone, kept beside the scenario's log with what it holds."""
    api = log.with_name(f"{log.stem}-api-{number}")
    folders.clear(api)
    if (instance.state / "api").is_dir():
        shutil.copytree(instance.state / "api", api)
        requests = api / "requests.log"
        if requests.exists():
            requests.write_bytes(requests.read_bytes()[since:])
    else:
        api.mkdir()
    runs = instance.runs()
    run = fault_verdicts.last_run(runs[-1].read_text(encoding="utf-8", errors="replace")) if runs else ""
    kept = sorted(path.name for path in runs[-1].parent.glob("readout*.tar")) if runs else []
    problems, summary = fault_verdicts.readout_api_problems(
        run, code == 0, api, len(accounts.ACCOUNTS[sc["account"]]) + 1,
        suite_of(instance).STATS_DEVICE.example_product_model, suite_of(instance).DEVICE.family, kept)
    return {"code": code, "problems": problems, **summary}


def readout_all_scenario(instance: Instance, sc: dict, log: Path, notes: dict) -> dict:
    """A readout of every device in the account (readout --all) the stub lists
    beside the S61 fresh from Sonoff's firmware, each readout sent to the API
    beside it - with the fault, where there is one, in the S61's read. Then, as
    a person would, the readout of every device run again until one finishes,
    switching the device off and on where the run said to, up to RECOVERY_RUNS
    times. It passes when every run is as the API says it should be, the last
    finished, and the device works on Sonoff's firmware (FAIL-NOT-SONOFF); in
    the many account, NOT-FIRED where the API never answered 429."""
    requests = instance.state / "api/requests.log"

    def sent_so_far() -> int:
        return requests.stat().st_size if requests.exists() else 0

    judged = []
    since, started = sent_so_far(), time.time()
    run = instance.tool("readout", log, api=True, more=("--all",))
    if sc["fault"] != "none":
        marks, unless = point(sc["step"], sc["at"])
        if at_point(instance, marks, unless, run, started) != "reached":
            notes["not_reached"] = f"{sc['step']} at {sc['at']}: {fault_points.describe(marks)}"
        else:
            notes["point"] = fault_points.describe(marks)
            bring(instance, sc["fault"], sc["arg"], notes, run,
                  {"event": "phase", "phase": READOUT_PHASES[sc["step"]][1]})
            if sc["fault"] == "crash":
                run.wait(timeout=60)
                time.sleep(sc["arg"])
    finish(run, instance)
    judged.append(api_run(instance, log, 1, since, run.returncode, sc))
    while judged[-1]["code"] != 0 and len(judged) <= RECOVERY_RUNS:
        recover(instance, "sonoff", notes)
        since = sent_so_far()
        again = instance.tool("readout", log, api=True, more=("--all",))
        finish(again, instance)
        judged.append(api_run(instance, log, len(judged) + 1, since, again.returncode, sc))
    notes["runs"] = judged
    problems = [problem for one in judged for problem in one["problems"]]
    if problems:
        return dict(verdict=problems[0][0], runs=len(judged))
    if judged[-1]["code"] != 0:
        return dict(verdict="FAIL-NOT-FINISHED", runs=len(judged))
    if sc["account"] == "many" and not any(one["429"] for one in judged):
        not_applied(notes, "the API's limit, never reached")   # proves nothing
    return dict(verdict=(untried(instance, sc, notes, len(judged)) or "PASS") if sonoff_works(instance) else "FAIL-NOT-SONOFF",
                runs=len(judged))


def converted_readout(instance: Instance, log: Path, notes: dict) -> dict:
    """A readout started on a device on OpenBeken: its first stage alone
    (FAIL-READOUT), ending with no failure (FAIL-EXIT), nothing served to the
    device (FAIL-SENT), which is left answering on its firmware (FAIL-DISTURBED)."""
    run = instance.tool("readout", log)
    finish(run, instance)
    said = instance.last_log()
    notes["said"] = (re.findall(r"FAILED: (.*)", said) or ["nothing"])[-1]
    kept = [path.parent / READOUT for path in instance.runs() if (path.parent / READOUT).is_file()]
    problems = fault_verdicts.first_stage_problems(kept[-1].read_bytes(), "openbeken") if kept else None
    notes["readout"] = problems if problems is not None else ["none kept"]
    if happened(instance, "phase", phase="serving"):   # the readout firmware, or Sonoff's
        return dict(verdict="FAIL-SENT", runs=1)
    if run.returncode != 0:
        return dict(verdict="FAIL-EXIT", runs=1)
    if notes["readout"]:
        return dict(verdict="FAIL-READOUT", runs=1)
    return dict(verdict="PASS" if instance.answering() else "FAIL-DISTURBED", runs=1)


def all_passed(ids_file: str | None = None, suite=None) -> bool:
    """Whether every scenario of `ids_file` (else every one of `suite`'s, this
    module's by default) is done (fault_verdicts.done) by its latest result."""
    suite = suite or THIS
    wanted = scenario_times.read_ids(ids_file) if ids_file else [sc["id"] for sc in suite.scenarios()]
    passed = {i for i, entry in fault_verdicts.latest(suite.RESULTS).items() if fault_verdicts.done(entry)}
    return all(i in passed for i in wanted)


def record(sc: dict, outcome: dict, suite=None) -> None:
    """A scenario's result, in its suite's results (this module's by default).
    With the engine and image it ran on, its device's family's, which a
    comparison of two batches says (tools/repo/fault_compare.py): a batch kept
    from before bekensim says python."""
    suite = suite or THIS
    family = suite.DEVICE.family
    fault_verdicts.append_row(suite.RESULTS, {"id": sc["id"], "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                                              "engine": emulator_stats.engine(family),
                                              "image": emulator_stats.image(family),
                                              fault_verdicts.POINTS: True, **outcome})


def batch(ids_file: str | None = None, first: int = 1, prep_missing: bool = True, suite=None) -> None:
    """`suite`'s scenarios of `ids_file` (every one without), this module's by
    default, those not done, on its emulators side by side (main's `batch`)."""
    suite = suite or THIS
    OUT = suite.OUT   # where its logs and stats go, as every suite's batch says it (test_emulator_stats)
    every = {sc["id"]: sc for sc in suite.scenarios()}
    wanted = scenario_times.read_ids(ids_file) if ids_file else list(every)
    earlier = fault_verdicts.latest(suite.RESULTS)   # those run here before: a re-run's pass rate is apart (emulator_stats)
    passed = {i for i, entry in earlier.items() if fault_verdicts.done(entry)}
    todo: queue.Queue = queue.Queue()
    # The longest first, so the batch does not end on one started last (scenario_times).
    remaining = scenario_times.longest_first([every[i] for i in wanted if i in every and i not in passed],
                                             scenario_times.times(*suite.suite_roots()))
    device = suite.DEVICE
    count = int(os.environ.get(suite.WORKERS, cpu_load.emulators_at_once(device.chip, 2)))
    short = cpu_load.cores_short([device.chip] * count)
    if short:
        print(f"batch: {short}", flush=True)
    workers = batch_workers.printing()
    # Told to stop (remote_tree.py's `stop`), the batch ends the containers it has started: from
    # here, before the instances are taken (nothing is running before it).
    workers.stop_on_signals()
    numbers = emulator_cap.take(device.family, first, count)
    # Before any scenario runs: one begun from a device not made would be an error.
    with workers.guard():   # told to stop while the starts are made: the stopper exits
        saved_starts.ensure(needs(numbers[0], workers, suite, len(numbers)), remaining, prep_missing)
    # Said once the batch is sure to start: not before a refusal, which would have it said and no batch.
    fault_verdicts.say_lost_again(suite.RESULTS, [i for i in wanted if i in every])
    for sc in remaining:
        todo.put(sc)
    lock = threading.Lock()
    instances = {n: suite.Instance(n, workers) for n in numbers}

    def work(n: int) -> None:
        instance = instances[n]
        try:
            while workers.going():
                try:
                    sc = todo.get_nowait()
                except queue.Empty:
                    return
                if scenario_times.skipped(OUT, sc["id"]):
                    continue
                if not disk_space.wait_for_room(OUT, lambda line: print(line, flush=True), workers.stopping):
                    if workers.going():
                        workers.stop(disk_space.stop_reason(OUT))
                    return
                cpu_load.wait_for_room(lambda line: print(line, flush=True), workers.stopping)
                # A slot for as long as the scenario's device runs, its restarts included:
                # what the computer's emulator limit counts (emulator_cap). The device is
                # stopped inside it, before the slot goes: left up, it would use the CPU
                # of a slot another scenario then takes. A stop that fails stops the batch
                # (Workers.stopped_in_slot): the instance's device may be up yet, and the
                # next scenario on it would collide with it. None: the batch was stopped while
                # it waited, or Docker never answered (a HARNESS-ERROR row, the batch stopped).
                with fault_verdicts.admitted(workers, device.family, n, device.chip, sc["id"], lock,
                                             lambda notes, sc=sc: record(sc, dict(verdict="HARNESS-ERROR",
                                                                                  notes=notes), suite)) as slot:
                    if slot is None:
                        return
                    try:
                        started = time.time()
                        try:
                            outcome = run_scenario(instance, sc)
                        except Exception as exc:  # noqa: BLE001 - one scenario's failure is recorded, not the batch's
                            # Where it was raised too, as the Espressif suite keeps it: the error alone
                            # (a FileNotFoundError, say) does not tell which file. Docker not saying a container
                            # was stopped or gone (the last scenario's, before this one began) is the
                            # harness's, as the Espressif suite's is.
                            outcome = dict(verdict="ERROR", notes={})
                            # Its emulator started again, or never up, is what ended it, and judged as any scenario is.
                            outcome["verdict"] = fault_verdicts.judged_error(instance.starts, sc["id"], exc,
                                                                             outcome["notes"], suite.RESULTS, "ERROR",
                                                                             instance.stops.look())
                        with lock:
                            # Not once told to stop: what ended the scenario is no result of it.
                            if not workers.record(record, sc, outcome, suite):
                                return
                            print(fault_verdicts.batch_line(n, outcome["verdict"], sc["id"], outcome.get("notes", {})),
                                  flush=True)
                        # The device's eWeLink is always the local stub (ACCOUNT).
                        fault_verdicts.fault_stats(OUT, family=suite.STATS_DEVICE.family,
                                                   device=suite.STATS_DEVICE.key, sc=sc,
                                                   row=outcome, started=started,
                                                   captures=instance.state / "work/captures", cloud="stub",
                                                   workers=count, rerun=sc["id"] in earlier)
                    finally:   # a clean-up, said where it fails
                        workers.stopped_in_slot(f"instance {n}", instance.stop)
        finally:   # an emulator never left running: a clean-up, said where it fails
            emulator_harness.cleaned_up(print, instance.finish)

    with workers.guard():   # told to stop (TERM, Ctrl-C), nothing is reported and it is the stopper that exits
        emulator_stats.began(OUT, family=suite.STATS_DEVICE.family, suite="fault",
                             device=suite.STATS_DEVICE.key, total=len(every), planned=todo.qsize(), cloud="stub",
                             workers=count,
                             tier=emulator_stats.tier(wanted, every, (sc["id"] for sc in suite.scenarios(quick=True))))
        for n in numbers:
            workers.add(work, n).start()
        workers.join()
        workers.defer_if_cut_off()   # told to stop: nothing is reported, the stopper exits once it has stopped
        # Sending is after every result: said where it fails, and end() (which waits for the stopper
        # of a batch told to stop while it went) reports nothing then.
        emulator_harness.cleaned_up(print, lambda: print(emulator_stats.send(OUT), flush=True))
        workers.end()


def making_lock(suite=None):
    """The exclusive lock on the saved starts of `suite`'s device (this
    module's by default), for a making (saved_starts.exclusive): a batch's own
    is not taken again."""
    suite = suite or THIS
    return saved_starts.exclusive(suite.SAVED, suite.whose())


# The starts prep makes, each chain's (prep_chain): a run to ESPHome stopped
# on the installer, and a device converted to OpenBeken, then ESPHome.
PREP_CHAINS = {"installer": ("installer",), "converted": ("openbeken", "esphome")}


def prep_at_once(only: Iterable[str] = ()) -> int:
    """The most emulators its `starts` runs at once: one a chain of
    PREP_CHAINS that makes a start of `only` (every one without)."""
    return len([name for name, starts in PREP_CHAINS.items() if not only or set(starts) & set(only)])


# The starts one run makes together (saved_starts.Needs.together): a chain's, and the earlier release's prep's.
MADE_TOGETHER = (set(PREP_CHAINS["converted"]), {"outdated-openbeken", "outdated-esphome"})


def kept_with(start: str) -> list[Path]:
    """The files kept beside a saved start that it is not ready without: none."""
    return []


def prep(first: int = 1, slot=saved_starts.admitted, crew: batch_workers.Workers | None = None,
         only: set[str] | None = None, count: int | None = None) -> None:
    """The starting devices, converted by the tool from the dump, each chain
    of PREP_CHAINS on an instance of its own from `first` on, `count` at once
    at most, never more than its chains (as many as the computer holds
    without: saved_starts.at_once): on the
    installer (a run to ESPHome stopped once its backup has begun), and on
    OpenBeken, then on ESPHome, each saved with the captures its runs left.
    Each chain takes its emulator's `slot` while it runs (bounded, by
    default: saved_starts.admitted), and a chain that fails is said and
    leaves the other to finish (saved_starts.make_chains). Run on its own it
    stops on a signal as a batch does; a batch's making of it gives its own
    `crew`, which stops this one's emulators with the batch's. Only the
    chains that make a start of `only` (every one without) run, and only
    those starts are put in place: a ready one is never lost to it. The lock
    on the starts is taken before any slot, as the Espressif suite's prep
    does: a making waits for room under it."""
    crew = crew or prep_crew()
    chains = [name for name, starts in PREP_CHAINS.items() if only is None or set(starts) & only]
    numbers = emulator_cap.take("beken", first, min(count, len(chains)) if count
                                else saved_starts.at_once(WORKERS, DEVICE.chip, len(chains)))
    OUT.mkdir(parents=True, exist_ok=True)

    def made(name: str):
        return lambda n: prep_chain(name, Instance(n, crew), slot, only)
    # Told to stop (TERM, Ctrl-C), it is the stopper that exits, after this one's clean-up.
    with making_lock(), crew.guard():
        saved_starts.make_chains([saved_starts.Chain(name, made(name)) for name in chains], numbers, crew)
    prune_captures.suggest()


def prep_chain(name: str, instance: Instance, slot, only: set[str] | None) -> None:
    """The chain `name` of PREP_CHAINS on `instance`, in its `slot`: its
    starts made from a fresh device on the dump, those of `only` saved."""
    with slot(DEVICE.family, [instance.n], DEVICE.chip):
        try:
            instance.stops.begin()
            instance.reset("sonoff")
            if not instance.start("sonoff"):
                raise SystemExit("the device did not come online")
            if name == "installer":
                log = OUT / "prep-installer.log"
                run = instance.tool("esphome", log, new=True)
                if not wait_for_step(instance, "B4", run):
                    raise SystemExit(f"the device did not start the installer: see {log}")
                emulator_harness.answered("kill", instance.computer)   # no answer: the run lives on, never saved
                save(instance, "installer", only)
                return
            for target in PREP_CHAINS[name]:
                log = OUT / f"prep-{target}.log"
                for attempt in range(RECOVERY_RUNS):
                    instance.tool(target, log, new=attempt == 0).wait(timeout=RUN_LIMIT)
                    if converted(log):
                        break
                    if asked_to_switch(instance):
                        instance.power("cycle")
                        instance.ready(target)
                else:
                    raise SystemExit(f"the device was not converted to {target}: see {log}")
                instance.starts.starting()   # its own restart, as the scenarios' are
                save(instance, target, only)
                instance.start(target)
        finally:   # a clean-up, once: said where it fails, never in the way of what raised
            emulator_harness.cleaned_up(print, instance.finish)


def prep_crew() -> batch_workers.Workers:
    """The workers a prep or prep-update run on its own runs under, which end
    its emulators when it is told to stop (remote_tree.py's `stop`), as a
    batch's do."""
    crew = batch_workers.printing()
    crew.stop_on_signals()
    return crew


def save(instance: Instance, firmware: str, only: set[str] | None = None) -> None:
    """The device as it is kept as the start `firmware`, put in place whole
    (saved_starts.replace) where `only` (starts; every one without) has it,
    as its suite (suite_of) keeps its starts."""
    suite = suite_of(instance)
    instance.stop()
    no_stops(instance, f"the start {firmware}")
    if only is None or firmware in only:
        saved_starts.replace(suite.saved(firmware),
                             lambda path: shutil.copytree(instance.state, path, ignore=suite.keep_for_saving),
                             suite.recipe_of(firmware))
        print(f"saved the device on {firmware} in {suite.saved(firmware)}", flush=True)


def no_stops(instance: Instance, what: str) -> None:
    """SystemExit where the device's emulator stopped by itself as `what` was
    made (emulator_stops): a start is a device no fault came to."""
    if stops := instance.stops.look():
        raise SystemExit(f"the emulator stopped by itself as {what} was made: {'; '.join(stops)} "
                         f"(see {instance.state / 'serial.log'})")


def prep_update(first: int = 1, slot=saved_starts.admitted, crew: batch_workers.Workers | None = None,
                only: set[str] | None = None) -> None:
    """The update scenarios' starting devices: on OpenBeken and on ESPHome as
    EARLIER_RELEASE converts them, which no run of this checkout can make. That
    release's own suite makes them, from its tagged files, on instance `first`:
    in a tree of the device's own (two devices' side by side would clear each
    other's), its folders named as that release names them (v2.3.0's after
    the S61), and its emulator image of its own (EARLIER_IMAGE). `slot` and
    `crew` as prep's: its run is in the crew's process groups, within
    EARLIER_PREP_LIMIT, and its emulator's containers (EARLIER_CONTAINERS) are
    stopped with the crew's, and after it. Of `only` (starts, every one
    without) are the ones put in place."""
    numbers = emulator_cap.take(DEVICE.family, first)
    crew = crew or prep_crew()
    with making_lock(), slot(DEVICE.family, numbers, DEVICE.chip), crew.guard():
        tree = folders.LEGACY / f"{EARLIER_RELEASE}-{whose()}"
        folders.clear(tree)
        (tree / "captures/emulation").mkdir(parents=True)
        archive = subprocess.run(["git", "-C", str(REPO), "archive", EARLIER_RELEASE], capture_output=True,
                                 check=True).stdout
        subprocess.run(["tar", "-x", "-C", str(tree)], input=archive, check=True)
        shutil.copytree(folders.FIRMWARES, tree / EARLIER_FIRMWARES)
        earlier_on(tree / "tools/beken/emulator/fault_suite.py", first)
        containers = [name.format(n=first) for name in EARLIER_CONTAINERS]
        try:
            crew.register(*containers)
            log = OUT / "prep-update.log"
            OUT.mkdir(parents=True, exist_ok=True)
            try:
                with open(log, "w", encoding="utf-8") as out:
                    code = crew.run_group([str(tree / "tools/beken/emulator/fault_suite.py"), "prep"],
                                          EARLIER_PREP_LIMIT, stdout=out, stderr=subprocess.STDOUT,
                                          env={**os.environ, "AUTOFLASH_BEKEN_IMAGE": EARLIER_IMAGE})
            except process_group.OverLimit as over:
                raise SystemExit(f"{EARLIER_RELEASE}'s prep did not finish: {over.line()} - see {log}") from None
            finally:
                emulator_harness.cleaned_up(print, lambda: crew.stop_containers(*containers),
                                            lambda: remove_earlier_network(first))
            crew.defer_if_cut_off()   # told to stop: what it cut off is not saved
            if code:
                raise SystemExit(f"{EARLIER_RELEASE}'s prep failed ({code}): see {log}")
            for firmware in ("openbeken", "esphome"):
                start = f"outdated-{firmware}"
                if only is not None and start not in only:
                    continue
                saved_starts.replace(saved(start), lambda path, firmware=firmware: shutil.copytree(
                    tree / EARLIER_SAVED / firmware, path), recipe_of(start))
                print(f"saved the device on {EARLIER_RELEASE}'s {firmware} in {saved(start)}", flush=True)
        finally:
            folders.clear(tree)


def remove_earlier_network(n: int) -> None:
    """EARLIER_RELEASE's Docker network for instance `n`, which its prep
    leaves behind, removed by its exact name - once nothing is attached to
    it, as this checkout's own is (emulator-room.sh home_network_stop): one
    still in use is left as it is."""
    network = EARLIER_NETWORK.format(n=n)
    for look in range(EARLIER_NETWORK_EMPTY_WITHIN + 1):
        attached = emulator_harness.docker("network", "inspect", "-f", "{{len .Containers}}", network)
        if attached is None or attached.returncode:
            return   # not there, or Docker does not say: a clean-up, left as it is
        if attached.stdout.strip() == "0":
            emulator_harness.docker("network", "rm", network)   # best-effort
            return
        if look < EARLIER_NETWORK_EMPTY_WITHIN:
            time.sleep(1)   # its --rm containers take a moment to go


def earlier_on(suite: Path, first: int) -> None:
    """EARLIER_RELEASE's suite, in its tree, made to prep on instance `first`:
    it takes no --first-instance, its prep always on instance 1
    (EARLIER_PREP_INSTANCE)."""
    code = suite.read_text(encoding="utf-8")
    if EARLIER_PREP_INSTANCE not in code:
        raise SystemExit(f"{EARLIER_RELEASE}'s suite does not start its prep as expected: "
                         f"no {EARLIER_PREP_INSTANCE!r} in {suite}")
    suite.write_text(code.replace(EARLIER_PREP_INSTANCE, f"instance = Instance({first})"), encoding="utf-8")


# The check: two ways, each a final firmware installed, then that device taken to
# the other, as tools/espressif/emulator/public_devices.py's for the S60, and
# back to Sonoff's firmware. The first is read out before that, as a person's is.
CONVERTED_WAYS = (("sonoff>readout", "sonoff>openbeken", "openbeken>esphome", "esphome>sonoff"),
                  ("sonoff>esphome", "esphome>openbeken", "openbeken>sonoff"))
# A device the tool reads out but does not convert (Status.READOUT_WANTED):
# read out, and a conversion of it turned down.
READ_OUT_WAYS = (("sonoff>readout",), ("sonoff>refused",))
# The step a conversion finds its device in the account at, sending it nothing.
ACCOUNT_STEP = "A1"
CHECK_WAYS = CONVERTED_WAYS if STATS_DEVICE.ready else READ_OUT_WAYS


def check_way(n: int, routes: tuple[str, ...], suite=None) -> int:
    """One way of the check (check): on emulator `n`, the device from
    Sonoff's firmware taken along `routes` in turn, each converted with no
    fault, judged by its names and its end-of-run checks, and on OpenBeken by
    what its driver set up (set_up_problem), or read out
    ("sonoff>readout", readout_way_problems) or turned down
    ("sonoff>refused", refused_way_problems), then started again on what it
    ended on and its button pressed. A relay two pins work is held to Sonoff's
    steps on them (pull_in_problem), before the first route too. `suite` is what the device
    is, this module by default, or another emulator's module of the same
    names (suite_of lists them), which a check of a device on bekensim runs
    through this one: its Instance (whose name_problems judges the names by
    its kind), OUT (where its logs go), STATS_DEVICE (its kind), meter_demand,
    identity_problem, board_inputs and inputs_problem
    (tools/espressif/emulator/esp8266/check.py, the ESP8266's), FAN_FIRMWARES
    and fan_problem, which set a fan (Kind.fan_speeds) to each speed on the
    firmwares that have them, RADIO_FIRMWARES and radio_problem, which ask a
    device with a radio chip on its serial line (Kind.serial_radio) to learn a
    code, LIGHT_FIRMWARES and light_problem, which switch a light a chip on its
    serial line drives (Kind.serial_light), CARRIED, what set_in_app sets in
    Sonoff's firmware as the way begins and carried_problem looks for on each
    firmware after (which say what else they take from it), BACK_AS_BACKED_UP,
    which says what Sonoff's has once back, and copy_problem,
    which judges the readout's kept copy with the device off. A button is
    pressed for its relay to switch, so on a kind with no relay
    (Kind.has_relay) it is not pressed: started again on Sonoff's firmware,
    such a device is held to coming online alone.
    What a run is given and how it is judged stay this module's, for every
    suite alike: RUN_LIMIT, RECOVERY_RUNS, converted and fault_verdicts.
    A way that begins with a readout and converts after it has another setting
    as it is read out, so in its Sonoff backup, than the one set after, which
    each firmware must have; and that backup must be at the way's end as the
    readout left it (fault_verdicts.backup_changed).
    The way fails too where the device's emulator stopped by itself at any
    moment of it (emulator_stops), looked for once all of it is stopped."""
    suite = suite or sys.modules[__name__]
    instance = suite.Instance(n)
    instance.stops.begin()
    try:
        failed = way_checked(n, instance, routes, suite)
    finally:   # of a way that raised too, as what may have ended it
        for why in instance.stops.new():   # those no route's line has said
            print(f"FAIL  {' then '.join(routes)}: the emulator stopped by itself: {why}", flush=True)
    return 1 if instance.stops.look() else failed


def way_checked(n: int, instance: Instance, routes: tuple[str, ...], suite) -> int:
    """check_way's way, on `instance` (emulator `n`), stopped as it ends."""
    suite.OUT.mkdir(parents=True, exist_ok=True)
    try:
        instance.reset("sonoff")
        if not instance.start("sonoff"):
            print(f"FAIL  {routes[0]}: the device did not come online", flush=True)
            return 1
        # Read out first, it has one setting as it is, which the backup then has, and is given another after.
        reads_out = bool(suite.CARRIED) and routes[0] == "sonoff>readout" and len(routes) > 1
        taken: dict[str, str] = {}   # the backup's files, as the readout left them
        problem = set_in_app(instance, suite, reads_out) if suite.CARRIED else None
        if problem:
            print(f"FAIL  {routes[0]}, its {suite.CARRIED} set in Sonoff's firmware: {problem}", flush=True)
            return 1

        def two_pins(what: str, log: str) -> bool:
            """Whether a relay two pins drive is worked as Sonoff's firmware works it, said; so too where none is."""
            if pull_in_pins(suite.STATS_DEVICE) is None:
                return True
            problem = pull_in_problem(instance, log)
            print(f"{'FAIL' if problem else 'PASS'}  {what}, its relay's two pins: {problem or PULLED_IN}", flush=True)
            return not problem
        # Sonoff's firmware first, whose steps they are.
        if not two_pins(f"{routes[0]}, before it", f"{n}-sonoff"):
            return 1
        for route, then in zip(routes, (*routes[1:], "")):
            started = time.time()
            target = route.split(">")[1]
            log = suite.OUT / f"check-{route.replace('>', '-')}.log"
            instance.before = {fault_verdicts.filed_as(path) for path in instance.all_runs()}
            # Left on Sonoff's firmware, not converted.
            stays = target in ("readout", "refused")
            ends_on = "sonoff" if stays else target
            if target == "readout":
                problems = readout_way_problems(instance, log)
            elif target == "refused":
                problems = refused_way_problems(instance, log)
            else:
                for attempt in range(RECOVERY_RUNS):
                    instance.tool(target, log, new=attempt == 0).wait(timeout=RUN_LIMIT)
                    if converted(log):
                        break
                    if asked_to_switch(instance):
                        instance.power("cycle")
                        instance.ready(target)
                problems = [] if converted(log) else ["not converted"]
            problems += instance.name_problems("sonoff" if target == "refused" else target)
            checks = None if stays else fault_verdicts.checks_problem(
                instance.last_log(), target, suite.meter_demand(instance.last_state(), target),
                instance.last_outcome(started))
            if checks:
                problems.append(checks)
            kept = None if stays else suite.identity_problem(instance.last_state(), target)
            if kept:
                problems.append(kept)
            problems += [f"the emulator stopped by itself: {why}" for why in instance.stops.new()]
            print(f"{'FAIL' if problems else 'PASS'}  {route}{': ' + ', '.join(problems) if problems else ''}", flush=True)
            emulator_stats.check_run(suite.OUT, family=suite.STATS_DEVICE.family, device=suite.STATS_DEVICE.key,
                                     route=route, passed=not problems, seconds=round(time.time() - started),
                                     cloud="stub")
            if problems:
                return 1
            if suite.STATS_DEVICE.has_meter and not stays and not fault_verdicts.meter_emulated(suite.STATS_DEVICE):
                print(f"NOTE  {route}, its meter: {fault_verdicts.METER_NOT_EMULATED}", flush=True)
            # Switched off and on: on what the run left it.
            instance.starts.starting()   # its own restart, as the scenarios' are
            instance.stop()
            if target == "readout":
                # The readout's copy, judged while the device is off: its emulator is free for it.
                problem = suite.copy_problem(instance)
                if problem:
                    print(f"FAIL  {route}, its kept copy: {problem}", flush=True)
                    return 1
            if not instance.start(ends_on):
                print(f"FAIL  {route}: the device did not start again on {ends_on}", flush=True)
                return 1
            if suite.STATS_DEVICE.has_relay and suite.board_inputs(suite.STATS_DEVICE)["buttons"]:
                problem = suite.inputs_problem(instance, ends_on)
                print(f"{'FAIL' if problem else 'PASS'}  {route}, its button: "
                      f"{problem or 'each press switched its relay'}", flush=True)
                if problem:
                    return 1
            if not two_pins(route, f"{route.split('>')[0]}-{ends_on}"):
                return 1
            if ends_on == "openbeken":
                problem = set_up_problem(instance)
                print(f"{'FAIL' if problem else 'PASS'}  {route}, set up by its driver: "
                      f"{problem or SET_UP}", flush=True)
                if problem:
                    return 1
            if suite.CARRIED:
                backed_up = reads_out and (target == "readout" or target == "sonoff" and suite.BACK_AS_BACKED_UP)
                problem = carried_problem(instance, route, then, suite, backed_up)
                print(f"{'FAIL' if problem else 'PASS'}  {route}, its {suite.CARRIED}: "
                      f"{problem or CARRIED_DONE[suite.CARRIED, ends_on == 'sonoff']}", flush=True)
                if problem:
                    return 1
            if reads_out and target == "readout":
                taken = fault_verdicts.backup_files(instance.records())
                problem = set_in_app(instance, suite)
                print(f"{'FAIL' if problem else 'PASS'}  {route}, then its {suite.CARRIED} set anew in Sonoff's firmware"
                      f"{': ' + problem if problem else ''}", flush=True)
                if problem:
                    return 1
            if suite.STATS_DEVICE.fan_speeds and ends_on in suite.FAN_FIRMWARES:
                problem = suite.fan_problem(instance, ends_on)
                print(f"{'FAIL' if problem else 'PASS'}  {route}, its fan: "
                      f"{problem or 'each speed switched its relays'}", flush=True)
                if problem:
                    return 1
            if suite.STATS_DEVICE.serial_radio and ends_on in suite.RADIO_FIRMWARES:
                problem = suite.radio_problem(instance, ends_on)
                print(f"{'FAIL' if problem else 'PASS'}  {route}, its radio chip: "
                      f"{problem or 'asked on its serial line to learn a code'}", flush=True)
                if problem:
                    return 1
            if suite.STATS_DEVICE.serial_light and ends_on in suite.LIGHT_FIRMWARES:
                problem = suite.light_problem(instance, ends_on)
                print(f"{'FAIL' if problem else 'PASS'}  {route}, its light: "
                      f"{problem or 'its chip told on its serial line of each switch'}", flush=True)
                if problem:
                    return 1
        if reads_out:
            problem = fault_verdicts.backup_changed(instance.records(), taken)
            print(f"{'FAIL' if problem else 'PASS'}  {' then '.join(routes)}: "
                  f"{problem or 'its Sonoff backup is as the readout left it'}", flush=True)
            return 1 if problem else 0
        return 0
    finally:
        instance.finish()


def readout_way_problems(instance: Instance, log: Path) -> list[str]:
    """What is wrong with a check's readout (a way's "sonoff>readout"): one
    run, with no fault, kept unsent (Instance.tool), must end with no
    failure (its exit status: a readout keeps no outcome, as a conversion
    does), keep a whole readout of the device (readout_problems), recorded
    as the kind the device is (Instance.kind), and leave the device online
    on Sonoff's firmware by itself (Instance.online since the run began,
    within ONLINE_WITHIN, as a start's): the check then switches it off and on and
    presses its button there (check_way)."""
    since = len(instance.stub_said())
    run = instance.tool("readout", log, new=True)
    run.wait(timeout=RUN_LIMIT)
    problems = [f"the readout ended with exit status {run.returncode}"] if run.returncode else []
    kept = readout_problems(instance)
    problems += ["no readout kept"] if kept is None else kept
    inputs = instance.last_state().get("inputs") or {}
    read_as = inputs.get("device_kind")
    if read_as is None and instance.kind.family == "beken":
        # A Beken device's reader needs no kind and records none: the product model read out tells it.
        by_product = kinds.for_account(inputs.get("product_model"), None, kinds.EVERY)
        read_as = by_product.key if by_product else None
    if read_as != instance.kind.key:
        problems.append(f"read out as {read_as or 'no kind'}, not {instance.kind.key}")
    deadline = time.monotonic() + ONLINE_WITHIN
    while not instance.online(since):
        if time.monotonic() >= deadline:
            problems.append("not back online on Sonoff's firmware after the readout")
            break
        time.sleep(3)
    return problems


def refused_way_problems(instance: Instance, log: Path) -> list[str]:
    """What is wrong with how a conversion of a device the tool only reads out
    was turned down (a way's "sonoff>refused"): one run, as a person would
    start it, must end with a failure at the account's devices
    (ACCOUNT_STEP), the last step it began, so before any that sends the
    device anything: the device listed there, by its product model, and none
    the tool converts (account.NO_SUPPORTED_DEVICE), which an empty account
    is told too. The check then judges its names, switches it off and on and
    presses its button there (check_way)."""
    run = instance.tool("openbeken", log, new=True)
    run.wait(timeout=RUN_LIMIT)
    problems = [] if run.returncode else ["the run ended with no failure"]
    said, last = instance.last_log(), [item["step"] for item in instance.last_events() if item["event"] == "began"][-1:]
    if account.NO_SUPPORTED_DEVICE not in said or last != [ACCOUNT_STEP]:
        problems.append("not turned down at the account's devices")
    elif f"({instance.kind.example_product_model})" not in said:
        problems.append(f"no {instance.kind.example_product_model} among the account's devices")
    return problems


# How long a device started again is given to answer its check (s).
ANSWERS_WITHIN = 60


def inputs_problem(instance: Instance, firmware: str, pins: dict[str, tuple[int, ...]] | None = None) -> str | None:
    """What is wrong with how the device, running `firmware`, follows its
    button as its board presses it (emulator_check.Device.inputs_problem),
    on Sonoff's firmware by what it tells its stub (SonoffDevice);
    None if nothing. `pins`, its buttons and wall switches: the board's of
    the device the suite runs (board_inputs) unless given, as another
    emulator's device on bekensim gives its own."""
    from tools.beken.emulator import board
    from tools.repo import emulator_check
    address = instance.lease()
    if not address:
        return "the device has no address"
    device = (emulator_check.SonoffDevice(instance.state / "stub-reported.json") if firmware == "sonoff"
              else emulator_check.Device(address, firmware))
    if not device.answers(ANSWERS_WITHIN):
        return "the device did not answer"
    return device.inputs_problem(board.buttons(instance.state), pins or board_inputs(STATS_DEVICE))


# OpenBeken's settings on the device, and where in them the value each channel
# starts at is, two bytes each (mainConfig_t.startChannelValues in OpenBeken
# 1.18.320, seen): the driver has the relay's come back as it was, -1
# (tools/beken/openbeken/README.md). And that relay's channel, the one it has.
OPENBEKEN_SETTINGS, START_VALUES, AS_IT_WAS, RELAY_CHANNEL = 0x3E1000, 0x3DE, -1, 1
# What set_up_problem finds right, as the check's line says it.
SET_UP = "any meter calibrated as the stock store has it, its relay to come back as it was"


def set_up_problem(instance: Instance) -> str | None:
    """What is wrong with how OpenBeken's driver set the device up, whatever
    settings an OpenBeken before it, a readout's among them, left: its meter's
    calibration, on a device with one, and its relay's start value; None if
    nothing. Its pins are the button's and the relay's looks to judge, its meter
    reading the end-of-run check's."""
    address = instance.lease()
    if not address:
        return "the device has no address"
    if STATS_DEVICE.has_meter:
        calibration = openbeken.calibration_state(address)
        if calibration != openbeken.CALIBRATION_STATES["stock"]:
            return f"its meter's calibration is {calibration or 'not said'}, not the stock store's"
    try:
        settings = openbeken.read_flash(address, OPENBEKEN_SETTINGS, plans.SECTOR)
    except openbeken.NO_ANSWER as exc:
        return f"its settings could not be read: {exc}"
    at = START_VALUES + 2 * RELAY_CHANNEL
    start = int.from_bytes(settings[at:at + 2], "little", signed=True)
    return None if start == AS_IT_WAS else f"its relay starts at {start}, not as it was ({AS_IT_WAS})"


def output_levels(instance: Instance) -> int | None:
    """Which of the device's output pins are high, a bit for each GPIO, read
    on bekensim's control port (outputs); None where it cannot be read."""
    said = instance.sh("control", "outputs", timeout=60).stdout.split()
    high = next((word.split("=", 1)[1] for word in said if word.startswith("high=")), None)
    return None if high is None else int(high, 16)


class PinLooks(threading.Thread):
    """The device's output pins, looked at over and over while it is entered:
    `seen`, each look that could be made (output_levels), with when it began
    (s, monotonic). A look takes about 0.15 s, more on a busy computer, and
    what a pin does between two is not seen."""

    def __init__(self, instance: Instance) -> None:
        super().__init__(daemon=True)
        self.instance, self.ended = instance, threading.Event()
        self.looks: list[tuple[float, int]] = []

    def run(self) -> None:
        while not self.ended.is_set():
            at = time.monotonic()
            try:
                levels = output_levels(self.instance)
            except subprocess.TimeoutExpired:
                continue
            if levels is not None:
                self.looks.append((at, levels))

    def seen(self) -> list[tuple[float, int]]:
        return list(self.looks)

    def apart(self) -> str:
        """How far apart the looks began, for the log: over a power cut or a
        restart, as long as it lasted."""
        gaps = sorted(after - at for (at, _), (after, _) in zip(self.looks, self.looks[1:]))
        return f"{len(self.looks)} looks at the pins, " + (
            f"half of them within {gaps[len(gaps) // 2]:.2f} s of the last, the longest {gaps[-1]:.2f} s" if gaps else
            "none after another")

    def __enter__(self) -> PinLooks:
        self.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        self.ended.set()
        self.join()


# What pull_in_problem finds right, as the check's line says it.
PULLED_IN = "pulled in by one and held by the other in Sonoff's steps, each time it came on"
# The relay as it was before a power cut, as the eWeLink app sets it: what
# OpenBeken and ESPHome are given here do too.
KEEPS_ITS_STATE = {"configure": [{"outlet": 0, "startup": "stay", "enableDelay": 0, "width": 35000}]}


def pull_in_pins(kind: kinds.Kind) -> tuple[int, int] | None:
    """The pull-in pin and the hold pin of `kind`'s relay, where two drive it on
    its emulated board; None where not."""
    from tools.beken.emulator import board
    wiring = board.WIRING.get(kind.key)
    return (wiring.pull_in, wiring.relay) if wiring and wiring.pull_in is not None else None


def pull_in_problem(instance: Instance, log: str) -> str | None:
    """What is wrong with how the firmware on the device, the last word of
    `log`, works its relay's two pins (emulator_check.PullInDevice); None if
    nothing. Each change seen is in `log`'s file in OUT. The relay is left on
    and the device answering, its power cut and back meanwhile."""
    from tools.beken.emulator import board, pin_trace
    from tools.repo import emulator_check
    firmware, address = log.split("-")[-1], instance.lease()
    if not address:
        return "the device has no address"
    with open(OUT / f"check-{log}-pins.log", "w", encoding="utf-8") as out, \
            pin_trace.Trace(instance.device) as trace:
        began = time.monotonic()

        def note(text: str) -> None:
            out.write(f"{time.monotonic() - began:7.1f} s  {text}\n")
            out.flush()

        def in_app(*states: bool) -> None:
            params_in_app(instance, THIS, out, *({"switches": [{"switch": "on" if on else "off", "outlet": 0}]}
                                                  for on in states))

        def cut() -> None:
            instance.since = len(instance.stub_said())   # online again once it says so after this
            cut_power(instance, OFF_FOR)
        sonoff = emulator_check.SonoffDevice(instance.state / "stub-reported.json") if firmware == "sonoff" else None
        device = emulator_check.PullInDevice(address, firmware, note, pull_in_pins(STATS_DEVICE), trace,
                                             *((in_app, sonoff.relay) if sonoff else ()))
        if sonoff:
            problem = params_in_app(instance, THIS, out, KEEPS_ITS_STATE)
            if problem:
                return f"its power-on state set: {problem}"
        elif not device.answers(ANSWERS_WITHIN):
            return "the device did not answer"
        buttons, button = board.buttons(instance.state), board.inputs(STATS_DEVICE.key)["buttons"][0]
        problem = device.problem(lambda: device.press(buttons, button), cut)
    if not problem and not instance.ready(firmware):
        return "the device did not come back after a power cut"
    return problem


# What carried_problem finds right, by what is CARRIED and whether the device is
# back on Sonoff's firmware, as the check's line says it.
CARRIED_DONE = {
    ("inching", False): "each relay's time as the firmware before had it, and given a short one, off by itself, seen on "
                        "its pin",
    ("interlock", False): "no two relays seen on together on their pins, one with a time set off by itself, and every "
                          "one off after a power cut",
    ("inching", True): "reported as it was set there",
    ("interlock", True): "reported as it was set there",
}
# How long after its params are taken Sonoff's firmware has saved them (s): an
# ESP8266's one-relay build saves inching and its time one after the other.
SAVED_AFTER = 2.0
# How long Sonoff's firmware is given to report its settings (s), and how often
# it is looked at: it does as it starts, a second or so after it is online.
REPORTS_WITHIN, REPORTS_LOOK = 10.0, 0.25
OFF_FOR = 3.0   # how long a power cut lasts (s)


def carried_params(suite, backed_up: bool = False) -> dict:
    """The params that set what is CARRIED, which the firmware reports so too;
    `backed_up`, those of a device about to be read out, which its Sonoff
    backup then has and no conversion after may carry."""
    from tools.repo import emulator_check
    if suite.CARRIED == "interlock":
        return emulator_check.NO_INTERLOCK_PARAMS if backed_up else emulator_check.INTERLOCK_PARAMS
    return emulator_check.inching_params(suite.STATS_DEVICE,
                                         emulator_check.BEFORE_READOUT if backed_up else emulator_check.GOES_OFF)


def params_in_app(instance: Instance, suite, out: IO[str], *params: dict) -> str | None:
    """`params`, one after another, set on Sonoff's firmware as the eWeLink app
    sets them (emulator_check.taken_in_app), at the device's stub, trusted as
    `suite`'s STUB_TRUST says; what is wrong where one is not taken."""
    from tools.repo import emulator_check
    address = instance.lease()
    if not address:
        return "the device has no address"
    # Its router's address, where its stub is.
    return emulator_check.taken_in_app(
        instance.device, "/work",
        {**suite.STUB_TRUST, "AUTOFLASH_EWELINK_API_BASE": f"https://{address.rpartition('.')[0]}.1"},
        instance.deviceid(), params, out)


def set_in_app(instance: Instance, suite, backed_up: bool = False) -> str | None:
    """What is CARRIED set on Sonoff's firmware (params_in_app); `backed_up`,
    as it is to be read out (carried_params)."""
    name = f"check-sonoff-{instance.n}-{suite.CARRIED}{'-before' * backed_up}.log"
    with open(suite.OUT / name, "w", encoding="utf-8") as out:
        problem = params_in_app(instance, suite, out, carried_params(suite, backed_up))
    time.sleep(SAVED_AFTER)
    return problem


def reported(instance: Instance) -> dict:
    """The params Sonoff's firmware has told its stub since the device last
    started, each as it last did: not what the stub keeps from before."""
    found: dict = {}
    for line in instance.stub_said()[instance.since:].decode(errors="replace").splitlines():
        try:
            message = json.loads(line.partition(" ws <- ")[2])
        except ValueError:
            continue
        if isinstance(message, dict) and message.get("userAgent") == "device" and message.get("action") == "update":
            found.update(message.get("params") or {})
    return found


def reported_problem(instance: Instance, suite, backed_up: bool = False) -> str | None:
    """What is wrong with what Sonoff's firmware, back on the device, reports
    of what was set there, or, `backed_up`, was as the device was read out;
    None if nothing."""
    wanted, deadline = carried_params(suite, backed_up), time.monotonic() + REPORTS_WITHIN
    while (found := {name: value for name, value in reported(instance).items() if name in wanted}) != wanted:
        if time.monotonic() > deadline:
            return f"it reports {json.dumps(found)}, not {json.dumps(wanted)}"
        time.sleep(REPORTS_LOOK)
    return None


def carried_problem(instance: Instance, route: str, then: str, suite, backed_up: bool = False) -> str | None:
    """What is wrong with what the firmware `route` ended on has of what was
    set in Sonoff's (CARRIED); None if nothing: on Sonoff's again by what it
    reports (reported_problem), on any other as emulator_check's InchingDevice
    or InterlockDevice judges it, its relays read at their pins (PinLooks) by
    `suite`'s relay_pins, a Tasmota once its tasmota_settled has it so. A device
    that came from Sonoff's firmware has the time set there, and one that `then`,
    the way's next route, moves to another is left another (MOVED_INCHING),
    which that must have: its owner's latest, not the backup's. `backed_up`:
    Sonoff's has what it had as the device was read out. What was seen is
    in the suite's OUT, in the route's log's name with what is CARRIED added."""
    from tools.repo import emulator_check
    source, target = route.split(">")
    if target in ("sonoff", "readout", "refused"):
        return reported_problem(instance, suite, backed_up)
    address = instance.lease()
    if not address:
        return "the device has no address"
    if target == "tasmota":
        suite.tasmota_settled(address)
    relays, pins = inching.relays(suite.STATS_DEVICE), suite.relay_pins(suite.STATS_DEVICE)
    with open(suite.OUT / f"check-{source}-{target}-{suite.CARRIED}.log", "w", encoding="utf-8") as out, \
            PinLooks(instance) as looks:
        began = time.monotonic()

        def note(text: str) -> None:
            out.write(f"{time.monotonic() - began:7.1f} s  {text}\n")
            out.flush()
        device = (emulator_check.InterlockDevice if suite.CARRIED == "interlock" else emulator_check.InchingDevice)(
            address, target, note, {str(relay): pins[relay] for relay in relays}, looks.seen,
            inching.has_way(suite.STATS_DEVICE))
        if not device.answers(ANSWERS_WITHIN):
            return "the device did not answer"
        if isinstance(device, emulator_check.InterlockDevice):
            problem = device.interlock_problem(relays, lambda: cut_power(instance, OFF_FOR))
        else:
            width = emulator_check.GOES_OFF if source == "sonoff" else emulator_check.MOVED_INCHING
            moves = then and then.split(">")[1] != "sonoff"
            problem = device.problem(relays, min(width, emulator_check.INCHING_LONGEST.get(target, width)), timed=True,
                                     left=emulator_check.MOVED_INCHING if moves else 0)
        note(looks.apart())
        return problem


def relay_pins(kind: kinds.Kind) -> dict[int, int]:
    """The GPIO that is high while `kind`'s one relay is on, on its emulated
    board, by its number."""
    from tools.beken.emulator import board
    return {1: board.WIRING[kind.key].relay}


def board_inputs(kind: kinds.Kind) -> dict[str, tuple[int, ...]]:
    """The buttons and wall switches on `kind`'s emulated board (board.py,
    which device_bekensim.py gives bekensim): none for a kind with no board there."""
    from tools.beken.emulator import board
    return board.inputs(kind.key)


def check(instances: list[int], suite=None) -> int:
    """The final firmware of every way, side by side, each on its emulator of
    `instances` (claimed: emulator_cap.chosen): no faults, no account. A
    way passes only by getting to its end: one whose thread raised has failed.
    `suite`: as check_way's, its ways its CHECK_WAYS."""
    suite = suite or sys.modules[__name__]
    ways = suite.CHECK_WAYS
    failed = [1] * len(ways)
    emulator_stats.began(suite.OUT, family=suite.STATS_DEVICE.family, suite="check", device=suite.STATS_DEVICE.key,
                         total=sum(map(len, ways)), planned=sum(map(len, ways)), cloud="stub", workers=len(ways))

    def way(index: int) -> None:
        try:
            failed[index] = check_way(instances[index], ways[index], suite=suite)
        except Exception as exc:  # noqa: BLE001 - said, and the way failed
            print(f"FAIL  {' then '.join(ways[index])}: {exc!r}", flush=True)
    threads = [threading.Thread(target=way, args=(index,)) for index in range(len(ways))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    print(emulator_stats.send(suite.OUT), flush=True)
    return 1 if any(failed) else 0


def keep_for_saving(folder: str, names: list[str]) -> list[str]:
    """What a saved device leaves out: its logs, power switch and buttons, the
    control port its last boot named (device_state.CONTROL_PORT: left behind
    by a supervisor killed outright, it would name a port gone, or another
    emulator's), its stub's certificates (for its own network's router: each
    instance makes its own), the backup B4 made (so a route that takes B4 has
    it to do), and of its computer's copy of the checkout all but the captures
    its runs left."""
    if Path(folder).name == "work":
        return [name for name in names if name != "captures"]
    return [name for name in names if name.endswith(".log")
            or name in ("power", "buttons", "control-port", "certs.part", "certs-for", "ca.crt", "leaf.crt",
                        "leaf.key", "sonoff-backup")]


def suite_roots() -> list[Path]:
    """This suite's folders here, and those kept from other machines."""
    return [folders.BEKEN, *scenario_times.kept(folders.EMU, folders.BEKEN.name)]


def report(suite=None) -> None:
    """The latest result of each of `suite`'s scenarios (this module's by default)."""
    suite = suite or THIS
    found = fault_verdicts.latest(suite.RESULTS)
    for sc in suite.scenarios():
        entry = found.get(sc["id"], {})
        label = fault_verdicts.starved_label(entry.get("verdict"), entry.get("notes", {}))
        print(f"{entry.get('verdict', '-'):9} {sc['id']}{label}")


def gate_run(kind: kinds.Kind) -> fault_gate.Run:
    """How this suite is asked for the gate device `kind`: the S61 by default,
    any other Beken device by its kind's key (suite_device)."""
    return (), ({} if kind is DEVICE else {"AUTOFLASH_BEKEN_EMU_FLASH_DEVICE": kind.key})


# The devices the parity gate runs (tools/repo/fault_gate.py): the S61, whose
# list is the wide one. The Basic Gen5 has the same chip, so needs no sample.
GATE = fault_gate.Declared(family=DEVICE.family, wide=DEVICE, run=gate_run)


def migrate() -> list[str]:
    """The folders an earlier checkout named after the S61 moved to this
    suite's, once (folders.migrate): what main says of it."""
    return folders.migrate()


# The lists `list NAME` gives besides every scenario, a routine run's and the
# gate's: each a suite's own, where it has one.
NAMED_LISTS = {"openbeken": OPENBEKEN_CHECK}


def main(argv: list[str], suite=None) -> int:
    command = argv[0] if argv else ""
    emulator_stats.mark("check" if command == "check" else "fault")   # its runs not taken for ones by hand
    # The command line of `suite`: this module's by default, or another
    # emulator's module of the same names, whose main is this with itself. Its
    # __doc__ is its usage; `prep-update` is there where its STARTS name it,
    # `list NAME` for each of its NAMED_LISTS.
    suite = suite or THIS
    own = {} if suite is THIS else {"suite": suite}   # each entry point's default otherwise
    for line in suite.migrate():
        print(line, file=sys.stderr)
    makers = set(suite.STARTS.values())
    if command in ("list", "batch") and (out := fault_gate.left_out(suite.NOT_YET)):
        print(out, file=sys.stderr)   # never among the ids, which a list is read for
    if command in ("prep", "starts", "batch") or command == "prep-update" and command in makers:
        import argparse
        parser = argparse.ArgumentParser(prog=f"fault_suite.py {command}")
        if command in ("starts", "batch"):
            parser.add_argument("file", nargs="?")
        emulator_instances.add_first_instance(parser)
        saved_starts.add_options(parser, command)
        args = parser.parse_args(argv[1:])
        saved_starts.check_options(parser, args)
        if command == "prep":
            suite.prep(args.first_instance)
        elif command == "prep-update":
            suite.prep_update(args.first_instance)
        elif command == "starts":
            starts(args.file, args.first_instance, args.again, args.check, **own, **saved_starts.given(args))
        else:
            batch(args.file, args.first_instance, args.prep, **own)
            return 0 if all_passed(args.file, **own) else 1
    elif command == "check":
        import argparse
        ways = suite.CHECK_WAYS
        parser = argparse.ArgumentParser(prog="fault_suite.py check")
        parser.add_argument("--instances", help="the two emulators to use (default: two free ones)")
        given = parser.parse_args(argv[1:]).instances
        numbers = given.split(",") if given else None
        if numbers is not None and (len(numbers) != len(ways) or not all(n.isdigit() for n in numbers)):
            parser.error(f"--instances needs {len(ways)} numbers, such as 3,4")
        return check(emulator_cap.chosen(suite.DEVICE.family, None if numbers is None else [int(n) for n in numbers],
                                         len(ways), chip=suite.DEVICE.chip), **own)
    elif command == "list":
        named = suite.NAMED_LISTS
        if argv[1:] not in ([], ["quick"], *([name] for name in named)) and argv[1:2] != ["gate"]:
            print(f"list takes {', '.join([*named, 'quick'])} or gate", file=sys.stderr)
            return 2
        if argv[1:2] == ["gate"]:
            ids = [sc["id"] for sc in fault_gate.listed(suite.GATE, suite.STATS_DEVICE, suite.scenarios, argv[1:])]
        elif argv[1:2] and argv[1] in named:
            ids = named[argv[1]]
        else:
            ids = [sc["id"] for sc in suite.scenarios(quick=argv[1:] == ["quick"])]
        for i in ids:
            print(i)
    elif command == "report":
        suite.report(**own)
    elif command == "status":
        return fault_status.main(argv[1:], suite.scenarios(), suite.suite_roots()[0], "fault_suite.py status")
    elif command == "found":
        for line in fault_yield.found(fault_yield.rows(*suite.suite_roots())):
            print(line)
    elif command == "share":
        # share IDS WORKERS... [--times-from DIR]..., as the Espressif suite's
        import argparse
        parser = argparse.ArgumentParser(prog="fault_suite.py share")
        parser.add_argument("file")
        parser.add_argument("workers", nargs="+", type=int)
        parser.add_argument("--times-from", action="append", default=[], type=Path, metavar="DIR")
        args = parser.parse_args(argv[1:])
        try:
            for line in scenario_times.write_shares(args.file, args.workers, suite.scenarios(),
                                                    scenario_times.times(*suite.suite_roots(), *args.times_from)):
                print(line)
        except ValueError as exc:
            parser.error(str(exc))
    else:
        print(suite.__doc__)
        return 2
    return 0

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
