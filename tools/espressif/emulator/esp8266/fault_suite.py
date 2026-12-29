#!/usr/bin/env python3
"""The ESP8266 fault suite: every direction, every step that writes to or
waits on the device, every fault, and a power cut at each flash write a
conversion makes - on emulated S20s side by side (esp8266-emu.sh, built from
files others publish), run by the Beken fault suite's runner
(tools/beken/emulator/fault_suite.py), whose scenarios, faults and verdicts
these are; this module holds only the ESP8266's tables and what differs.

    fault_suite.py prep [--first-instance N]
                                        the starting devices: on Tasmota, on ESPHome, and
                                        on Tasmota from Sonoff's firmware in user2, each
                                        converted by the tool from a fresh test flash; on
                                        the installer where a run stopped part way leaves
                                        it (STOPPED); and each other route run once with no
                                        fault; every whole run's flash journal held to the
                                        write table (walk), stopping where it is stale
    fault_suite.py starts [FILE] [--first-instance N] [--again] [--check]
                                        the starting devices FILE's scenarios begin from
                                        (every scenario's without), those not made, made
                                        with other firmware, or whose runs' journals the
                                        write table no longer holds, made now by prep;
                                        --again makes them all anew, --check only says
                                        what is not ready
    fault_suite.py check [--instances N,M]
                                        the emulator check (check.py): no faults
    fault_suite.py list                 every scenario
    fault_suite.py list quick           those of a routine run: the outages only at
                                        QUICK_OUTAGES, the write cuts only at commits and
                                        brick windows' edges
    fault_suite.py list gate [small]    those the parity gate runs (tools/repo/fault_gate.py)
    fault_suite.py batch [FILE] [--first-instance N] [--no-prep]
                                        the scenarios in FILE (one id a line; every
                                        scenario without), skipping those done; the
                                        starting devices made first where not ready
    fault_suite.py report               the latest result of each, and each brick
                                        window's cuts (window_report)
    fault_suite.py status [PATH ...] [--ids FILE]
    fault_suite.py found
    fault_suite.py share FILE N...      as the Beken suite's

Each scenario is a Beken one's (its runner's docstring): a run of the tool
from a starting device - a fresh test flash for Sonoff's firmware (FRESH:
Sonoff's app in user1 under a boot.bin the probe was run on, `sonoff`; the
same with boot.bin one the probe has not seen, `unprobed`, which goes by
option A and Tasmota lite; and both with Sonoff's firmware in user2, as
after its own update, `sonoff2` and `unprobed2`), a saved one otherwise -
among them the installer where a stopped conversion left it (STOPPED) - or
made live as each scenario begins, the installer running on (LIVE) -
the fault at a point of the step under test, then the tool run again as a
person would until the device is converted or RECOVERY_RUNS runs fail. The
routes are ROUTES; the faults are the Beken suite's core, timing, handling,
network, token, disk, own-network, bad-image and end-of-run check ones, at
the ESP8266's steps, and one of its own: Tasmota's own update given up
(own_update_scenario).

And a power cut at each flash write (WRITES, the write table): each write a
conversion makes, from the routes' own plans and the pinned images' sizes
(never a typed address), cut where the outcome can differ - erased, half
programmed, its first bytes last - by bekensim's cut-at, armed in the
emulator at the write's own event (cut_of). Each sequence of writes is cut
once, on the first route that makes it. A cut must end converted, as after
any deviceoff; inside a brick window (WINDOWS: sector 0 from its erase to its
first bytes, and eboot's copy of a staged update) a device that cannot start
(bricked) is EXPECTED-BRICK, and the window's size is said by report. The
staged uploads at L2 and W2 are cut kept off too (deviceoff-600), the run to
ask for the device to be switched off and on (the revive). After each commit,
the new firmware about to start, the power is cut as the restart begins
(AFTER_COMMIT), judged by the device where the step is over by then
(after_commit_scenario).

A start whose premise is the route's (the via-lite route from `unprobed`,
Sonoff's firmware in user2) is held to it once the runs are done
(start_held): a run that went another way is NOT-FIRED. The device's TLS
handshakes with its stub are noted, never judged (HANDSHAKES_JUDGED).

Results: captures/emulation/esp8266/suite/results.jsonl (another kind's in
suite-<key>/, AUTOFLASH_ESP8266_EMU_SUITE_DIR for another folder), each
scenario's logs beside it, as the Beken suite's. Its instances are one chip
(CHIP), so a saved device starts on any of them.
"""
from __future__ import annotations

import dataclasses
import functools
import gzip
import hashlib
import json
import os
import re
import shutil
import sys
import threading
import time
from collections.abc import Iterable
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))

from tools.autoflash import device as tasmota_device, esphome as esphome_api, firewall, helper_protocol, kinds, plans, records, run_record  # noqa: E402
from tools.autoflash.routes import esp8266 as routes  # noqa: E402
from tools.autoflash.routes.esp8266 import esphome, helper, images, own_update, sonoff, tasmota  # noqa: E402
from tools.autoflash.routes.espressif import images as espressif_images  # noqa: E402
from tools.beken.emulator import fault_suite as runner  # noqa: E402
from tools.checks.waits import wait_until  # noqa: E402
from tools.espressif import esp8266_boot, esp8266_tasmota, tasmota_release  # noqa: E402
from tools.espressif.emulator import public_dump  # noqa: E402
from tools.espressif.emulator.esp8266 import check, flash  # noqa: E402
from tools.repo import emulator_cap, emulator_harness, fault_gate, fault_points, fault_verdicts, saved_starts, scenario_times  # noqa: E402

THIS = sys.modules[__name__]
# The family's device, whose family and chip claim the emulators, and whose
# list is the gate's wide one: the S20, gated in the emulator only - no
# ESP8266 kind is a device the tool converts for people yet (kinds.READY).
DEVICE = kinds.SONOFF_S20
# The device emulated, whose write table (sequences) and saved starts these are:
# the S20, or the ESP8266 kind DEVICE_SETTING names (check.suite_device).
STATS_DEVICE = check.STATS_DEVICE
DEVICE_SETTING = check.DEVICE_SETTING
CARRIED, STUB_TRUST = check.CARRIED, check.STUB_TRUST
EMU = check.EMU
OUT = Path(os.environ.get("AUTOFLASH_ESP8266_EMU_SUITE_DIR") or saved_starts.results(EMU / "suite", STATS_DEVICE, DEVICE))
RESULTS = OUT / "results.jsonl"
SAVED = EMU / "saved"
# The setting that makes several instances one chip (esp8266-emu.sh), and the
# chip the suite's instances all are: a saved device's backup is held to its
# chip (sonoff.seal_refusal), so it starts on any instance only so.
CHIP_SETTING, CHIP = "AUTOFLASH_ESP8266_EMU_CHIP", 0
LAYOUT = images.LAYOUTS[STATS_DEVICE.layout]
SECTOR = plans.SECTOR
RUN_LIMIT = runner.RUN_LIMIT
WORKERS = "AUTOFLASH_ESP8266_EMU_WORKERS"

# -- routes and steps ----------------------------------------------------------
# Each direction's steps that write to or wait on the device, as
# routes/esp8266 runs them (steps_for, less READ_ONLY_STEPS: a unit test holds
# them so). From `unprobed`, only the steps that differ from the probed
# route's: L1 writes nothing (option A), W1 writes Tasmota lite from user2 and
# W2 has it update itself; I1 writes ESPHome from user2.
ROUTES = {
    "sonoff>tasmota": ("B2", "N1", "B4", "L1", "W1", "W2", "F4"),
    "sonoff>esphome": ("B2", "N1", "B4", "L1", "I1", "I2"),
    "unprobed>tasmota": ("L1", "W1", "W2"),
    "unprobed>esphome": ("L1", "I1"),
    "tasmota>sonoff": ("L2", "R1", "R2"),
    "esphome>sonoff": ("X3", "R1", "R2"),
}
# The routes only a device with Sonoff's firmware in user2 has (4.5 of the
# plan): their write cuts alone, at the steps whose writes differ there - B2
# into user1 and L1's flag the other way; W1's move into user2 on a boot.bin
# not probed; R1 in one stage, boot.bin last.
CUT_ROUTES = {
    "sonoff2>tasmota": ("B2", "N1", "B4", "L1"),
    "unprobed2>tasmota": ("W1",),
    "tasmota2>sonoff": ("R1",),
    # Back to Sonoff's firmware from where a stopped conversion left the
    # installer (STOPPED), a run begun anew there (routes/esp8266's
    # "installer" source: A5, B4, R1, R2): R1's writes alone.
    **{f"{start}>sonoff": ("R1",) for start in ("stopped-user1", "stopped-high", "stopped2-user1", "stopped2-high",
                                                 "stopped-user2", "stopped2-user2", "written-high", "written-user2")},
}
# The steps that move no data - waits, and on a route by option A, L1 - by
# route: a fault there lands as the step begins (point), as a fault at 40% of
# no data would never come.
STILL_STEPS = {"N1", "F4", "I2", "R2"}
STILL_ON = {"sonoff>tasmota": {"W2"}, "unprobed>tasmota": {"L1"}, "unprobed>esphome": {"L1"}}
# Where Ctrl-C twice can switch to the other firmware (cancel-switch), by the
# routes' own tables (fault_verdicts.switch_offered): while the device runs
# Sonoff's firmware (B2), and past it the installer, from which a run begun
# anew goes on to either (routes/esp8266's "installer" source), up to the
# route's own first write of its firmware (W1, I1). Past that it runs
# Tasmota or ESPHome, between which no move is built (move-not-built).
OTHER = {"tasmota": "esphome", "esphome": "tasmota"}

# -- the faults ----------------------------------------------------------------
# The Beken suite's, as it has them (its runner's lists), at the ESP8266's steps.
CORE, OUTAGES, QUICK_OUTAGES, TIMING = runner.CORE, runner.OUTAGES, runner.QUICK_OUTAGES, runner.TIMING
OWN_HANDLING, NETWORK = runner.OWN_HANDLING, runner.NETWORK
# Sonoff's update through eWeLink, and the backup's writing.
TOKEN_STEPS = {"B2"}
DISKFULL = ("sonoff>tasmota", "B4")
# The installer on its own network, the Wi-Fi given there (ownnet-given), as
# the Beken suite's at N1: the router off as it starts.
OWNNET_STEPS = {"N1"}
# The installer starting, in its serial output (firmware/helper/esp8266's
# helper_core.c), before it has tried the home network.
INSTALLER_STARTS = r"joining the home network; own network only if that fails"
FAULT_POINTS = {("N1", "ownnet"): [{"serial": INSTALLER_STARTS}]}
# The steps whose image the device refuses where it is spoilt
# (--simulate-bad-image STEP): Sonoff's updater's digest at B2, the
# installer's checked blocks at W1, I1 and R1, and at L2 and W2 the MD5 that
# goes with what Tasmota fetches as its own update (own_update.py). Not X3:
# ESPHome on an ESP8266 takes a spoilt installer, checking only the upload's
# MD5 and first byte (devices/sonoff-s20/research.md); bytes spoilt in
# transit are corrupt-once's.
BAD_IMAGE_STEPS = {"B2", *helper.SPOILT_WRITES, *own_update.STEPS}
# The installer refusing a write whose bytes are not its SHA-256
# (firmware/helper/core/helper_core.c's write handler): nothing of it
# written, and the run's Helper.write sends it again at once, which it then
# writes, in the same step - no "again" event, which only a step sent back
# to tells.
SPOILT_REFUSED = re.compile(rb"The bytes arrived as [0-9a-f]{64}, not [0-9a-f]{64}\. Nothing was written\."
                            rb".*?autoflash_bridge: writing 0x", re.S)


def sent_again(instance, sc: dict, runs: int) -> bool:
    """Whether a bad image's runs sent it again (the runner's
    bad_image_scenario): at B2 as the Beken suite judges it; at the
    installer's writes (helper.SPOILT_WRITES), the installer refused the
    spoilt block in its serial output since the device was started for the
    scenario and wrote one after, and the run that spoilt it converted the
    device itself (runs == 1), its step begun once: sent again by the write,
    not by the step done again (seen: one refusal each at W1,
    I1 and R1, the same address written next, converted - judged FAIL by the
    Beken rule, which looks only for an "again" event). At L2 and W2
    (own_update.STEPS), the one run saw Tasmota refuse a send and served the
    image again: never by the device living, which one that took a spoilt
    installer may (seen)."""
    if sc["step"] in own_update.STEPS:
        return runs == 1 and own_updates(instance, sc["step"], "refused") > 0 and served(instance, sc["step"]) > 1
    if sc["step"] not in helper.SPOILT_WRITES:
        return runner.sent_again(instance, sc, runs)
    begun = [item for item in instance.all_events() if item["event"] == "began" and item.get("step") == sc["step"]]
    return runs == 1 and len(begun) == 1 and bool(
        SPOILT_REFUSED.search(serial_since(instance, instance.serial_from)))


def own_updates(instance, step: str, how: str) -> int:
    """How many sends of `step` went as `how` (own_update.COUNTS), as the scenario's runs recorded them."""
    kept = [((state.get("inputs") or {}).get(own_update.UPDATES) or {}) for state in run_states(instance)]
    return sum(found.get(how, 0) for found in kept if found.get("step") == step)


def served(instance, step: str) -> int:
    """How many times the scenario's runs offered `step`'s image to Tasmota (own_update's "serving")."""
    at, times = None, 0
    for item in instance.all_events():
        if item["event"] == "began":
            at = item.get("step")
        times += at == step and item["event"] == "phase" and item.get("phase") == "serving"
    return times


# A double's second fault comes as its step's data moves again after the
# first (the runner's second_cut, fault_points.moving_again); at a step that
# moves none (STILL_STEPS, STILL_ON), as the step goes on to this, by
# (route, step, arg). F4, as the Espressif suite's: the template sent by
# commands, after its settings' reset (the step's events, seen). L1 on an
# unprobed route, after a power cut: Sonoff's firmware back, the installer
# sent again (seen: "firmware" moved at L1, its first never left the device
# on the installer). W2 on the direct route only waits for the full Tasmota,
# which joins the Wi-Fi meanwhile with the settings W1 wrote: as it tries to,
# by its serial output.
TASMOTA_JOINS = r"WIF: Connecting to AP"
AGAIN_AT = {("sonoff>tasmota", "F4", "deviceoff-1"): {"event": "phase", "phase": "template", "by": "commands"},
            ("sonoff>tasmota", "F4", "outage-30"): {"event": "phase", "phase": "template", "by": "commands"},
            **{("sonoff>tasmota", "W2", arg): {"serial": TASMOTA_JOINS} for arg in ("deviceoff-1", "outage-30")},
            **{(route, "L1", "deviceoff-1"): {"moved": 0, "what": "firmware"}
               for route in ("unprobed>tasmota", "unprobed>esphome")}}
# Where a readdress (the router giving the device another address once the
# step is done, which it takes as it next asks) cannot come, and why.
READDRESS_NOT_AT = {("sonoff>tasmota", "F4"): "F4 is the route's last step: only the end-of-run check's commands "
                                              "follow it, Tasmota running on, which asks its router nothing (seen: "
                                              "the pool changed as F4 ended, no DHCP request after, NOT-FIRED)"}
# The doubles at a still step with no second moment, left out, and why.
DOUBLE_NOT_AT = {
    **{(route, "L1", "outage-30"): "L1 there only asks the installer where it runs and keeps the run's record, "
                                   "as it ends (seen: the record 4 ms before its end): an outage leaves the "
                                   "installer as it was, nothing for a second to land in"
       for route in ("unprobed>tasmota", "unprobed>esphome")},
}
# Tasmota's own update given up (own_update_scenario), at own_update.STEPS: the
# image spoilt every time it is sent, or the device kept from this computer;
# and that, the run stopped with Ctrl-C twice while Tasmota still tries, on a
# device with an update address of the person's own to be fetched from.
OWN_UPDATE, STOPPED_TRYING = "ownupdate", "stopped"
GIVEN_UP = ("spoilt", "unreachable", STOPPED_TRYING)
# Scenarios that cannot pass yet, each for its issue's reason, left out until
# it is fixed, which puts them back, by id.
BEKENSIM_REJOIN = ("fw-liberator-f41: in the emulator, a joined device, whatever firmware it runs, never joins the "
                   "Wi-Fi again once the access point was off (one restarting through the outage does)")
NOT_YET = {
    **{f"sonoff>{firmware}:end:outage-{seconds}": BEKENSIM_REJOIN
       for firmware in ("tasmota", "esphome") for seconds in (30, 120) if STATS_DEVICE.has_relay},
    "sonoff>tasmota:F4:outage-5": BEKENSIM_REJOIN,
}
# Not tried here, each for its reason (fault_coverage holds the cells): the
# Beken suite's badimage-restart and apply are its bootloader's; the update
# routes are fw-liberator-jve's, and no release has converted an ESP8266 to
# leave a run to take up (legacy); blips, lossy-phase, seven-times,
# safemode-ten, ownbuild-replaced, ownnet-cut and ownnet-dropupload are
# fw-liberator-yvi's, and so are ESPHome's own network at I2 (fallback), seen
# on the emulated ESP8266 since (the attended s20-to-esphome-own-network), and
# a stale record of a run, which an ESP8266's can be as a Beken device's (the
# way back keeps it: sonoff.restore_ranges); faults inside a readout and the
# boot choice fw-liberator-5z2's; the way back with no backup on the computer
# fw-liberator-5aj's.

# -- the write table -------------------------------------------------------------
# A cut's kinds: once its erase is done, the sector all 0xFF (erased); half way
# through a program, its first half written (during: a sector's middle, or a
# write's start where it is one program); and the program that writes a
# sector's first bytes last, the helper's commit (last: plat_write_last).
KINDS = ("erased", "during", "last")
# The brick windows: where no order of writes makes a cut safe. Sector 0 from
# its erase to its first bytes - eboot over boot.bin (W1, I1), boot.bin back
# over eboot (R1) - and eboot's copy of a staged update over everything from
# 0x0, its command in RTC memory, lost with the power (L2, W2, X3).
SECTOR0, COPY = "sector0", "eboot-copy"
WINDOWS = {SECTOR0: "sector 0 from its erase to its first bytes", COPY: "eboot's copy of a staged update"}


@dataclasses.dataclass(frozen=True)
class Part:
    """One write of a conversion: `name` as its scenario's id says it (a
    plan's `<plan>-<blob>`, as its event; else the write's own), its class
    (`cls`: what the gate samples by), where it is, the cuts tried at it
    (`kinds`, of KINDS; none for a write the walk knows but no cut tries,
    as it decides nothing the cut before it does not), the event its write
    begins with (`event`: the run's phase; None for one with none of its
    own, then armed and landed by its step), the brick window it is in, and
    which of its cuts a routine run has (`quick`). `optional`: a write that
    may not come (the helper writes only what is not right yet, and pins
    its link only where the parameters do not say so already)."""
    name: str
    cls: str
    span: tuple[int, int]
    kinds: tuple[str, ...] = ()
    event: str | None = None
    window: str | None = None
    quick: tuple[str, ...] = ()
    optional: bool = False


def padded(size: int) -> int:
    return -(-size // SECTOR) * SECTOR


def stand_in(size: int) -> bytes:
    """An image eboot would start (eboot's sector, then an app at 0x1000) of
    `size` bytes, as official Tasmota's published files are: its bytes are
    nothing, its length all the plans read of it. The pinned files are
    fetched by a run, never by `list`."""
    import struct
    eboot = bytes([0xE9, 1, 0, 0]) + struct.pack("<III", 0x40108000, 0x40108000, 8) + bytes(8)
    app_length = size - SECTOR
    segment = app_length - 32
    app = bytes([0xE9, 1, 0, 0]) + struct.pack("<III", 0x40100000, 0x40100000, segment)
    return eboot.ljust(SECTOR, b"\xff") + (app + bytes(segment)).ljust(app_length, b"\0")


def plan_parts(plan: plans.Plan, step_kinds: dict[str, tuple[str, ...]], quick: dict[str, tuple[str, ...]],
               classes: dict[str, str], optional: tuple[str, ...] = ()) -> list[Part]:
    """`plan`'s steps (Plan.regions) as parts, each named as the event it
    begins with (helper_steps.phase): its kinds and class by what it writes
    (`step_kinds`, `classes`, by blob, "erase" for an erase)."""
    found = []
    for start, end, step in plan.regions():
        what = step.blob if isinstance(step, plans.Write) else "erase"
        name = f"{plan.name}-{what}"
        found.append(Part(name, classes.get(what, what), (start, end), step_kinds.get(what, ()), event=name,
                          quick=quick.get(what, ()), optional=what in optional))
    return found


@functools.lru_cache(maxsize=None)
def build() -> images.Build:
    """The installer's build a run sends: the one published in artifacts/."""
    return images.published(LAYOUT)


def wifi_sector() -> tuple[int, bytes]:
    """The installer's Wi-Fi sector, past the run's record (helper.wifi_sector_at)."""
    return images.RECORD_AT + run_record.SIZE, helper_protocol.wifi_sector(*public_dump.HOME_WIFI)


def link_parts(name: str, link: images.Link, end: int, wifi: bool = True, pin: bool = False,
               pin_parameters: bool = False, body: bool = True) -> list[Part]:
    """A move of the installer to `link` (helper.link_plan): its Wi-Fi
    sector - `wifi`: cut, as it is written; else left as it is, the same
    (the helper writes only what is not right yet) - then where `pin` the
    helper's pin of its own link before writing over what is not its own
    (pin_parts; `pin_parameters`, with a parameter copy, as from the high
    link), its first sector cleared, its body - `body`: cut, as it is
    written; else the same already, the link Sonoff's updater put there at
    B2, and left - and its first sector, the commit."""
    plan = helper.link_plan(name, link, end, wifi_sector(), "", LAYOUT)
    parts = plan_parts(plan, {"wifi": ("during",) if wifi else (), "erase": ("erased",),
                              name: ("during",) if body else (), f"{name}_head": ("erased", "during")},
                       {f"{name}_head": ("erased", "during")},
                       {"wifi": "wifi", "erase": "clear", name: "link-body", f"{name}_head": "link-head"},
                       optional=(*(() if wifi else ("wifi",)), *(() if body else (name,))))
    return [parts[0], *(pin_parts(name, f"{name}-erase", parameters=pin_parameters) if pin else []), *parts[1:]]


def start_parts(name: str, parameters: bool = True, maybe: bool = False) -> list[Part]:
    """A boot parameter made live (helper.link_start_plan, and
    sonoff.sonoff_start_plan's alike): the copy the flag does not name -
    `parameters`: cut, as it is written; else the same as the parameter
    already, and left; `maybe`: cut, but on one route written and on
    another the same already (the copy's history is the route's) - then
    the flag, its first word last, the commit. Which copy is read off the
    device's flash as the cut is armed (fault_points.chosen_cut)."""
    plan = helper.link_start_plan(name, b"\xff" * 3 * SECTOR, b"\xff" * SECTOR, "", LAYOUT)
    copy, flag = plan_parts(plan, {"parameters": ("during",) if parameters else (),
                                   "parameter_flag": ("erased", "during", "last")},
                            {"parameter_flag": ("erased", "last")},
                            {"parameters": "parameters", "parameter_flag": "flag"},
                            optional=("parameters",) if maybe or not parameters else ())
    return [dataclasses.replace(copy, span=(LAYOUT.params[0], LAYOUT.params[1] + SECTOR)), flag]


def pin_parts(name: str, event: str | None, parameters: bool, optional: bool = False) -> list[Part]:
    """The helper's pin of its own link (plat_before_write: before it writes
    over what is not its own, or as it starts): where the parameters do not
    name its link already, the copy that will - `parameters` - and the flag
    sector, whole, its first word last. `optional`: a pin one route's run
    makes and another's not (cut on the first that makes it)."""
    flag = LAYOUT.flag
    found = [Part(f"{name}_pin-flag", "pin", (flag, flag + SECTOR), ("erased", "last"), event=event,
                  quick=("erased", "last"), optional=optional)]
    if parameters:
        first = LAYOUT.params[0]
        found.insert(0, Part(f"{name}_pin-parameters", "parameters", (first, first + 2 * SECTOR), ("during",),
                             event=event, optional=optional))
    return found


def eboot_parts(plan: plans.Plan, body: str) -> list[Part]:
    """An image eboot runs, written raw by the installer
    (plans.esp8266_eboot_image): 0x1000 cleared, its body, its settings,
    0x1000, and sector 0 last - the brick window from its erase to its
    first bytes."""
    parts = plan_parts(plan, {"erase": ("erased",), body: ("during",), "settings": ("during",),
                              f"{body}_head": ("erased", "during")},
                       {f"{body}_head": ("erased", "during")},
                       {"erase": "clear", body: "app-body", "settings": "settings", f"{body}_head": "app-head"})
    return [*parts[:-1], dataclasses.replace(parts[-1], cls=SECTOR0, kinds=("erased", "during", "last"),
                                              window=SECTOR0, quick=("erased", "last"))]


def boot_bin_parts(plan: plans.Plan) -> list[Part]:
    """Sonoff's boot.bin back over eboot (sonoff.boot_bin_plan), whole, its
    first bytes last: the brick window."""
    (start, end, _), = plan.regions()
    name = f"{plan.name}-{plan.name}"
    return [Part(name, SECTOR0, (start, end), ("erased", "during", "last"), event=name, window=SECTOR0,
                 quick=("erased", "last"))]


def record_part(cut: bool = True) -> Part:
    """The run's record, the first a step writes (helper_steps.keep_record):
    whole, in the place not holding the latest as the step begins, then its
    event - so armed at the step's start, cut half written. Not `cut`: one
    a fault-free run may or may not write there (W1's, written only where
    B4 kept none, as after a readout), which the walk lets come or not."""
    return Part("record", "record", (images.RECORD_AT, images.RECORD_AT + run_record.SIZE),
                ("during",) if cut else (), optional=not cut)


def staged(span: tuple[int, int]) -> Part:
    """An upload a firmware stages for its own update (Tasmota's, ESPHome's):
    one cut half way through its middle sector."""
    return Part("stage", "stage", span, ("during",), quick=("during",))


def eboot_copy(start: int, end: int) -> list[Part]:
    """eboot copying a staged update over the flash from `start` to `end` as
    the firmware restarts into it - from 0x0 where the update holds an eboot
    sector of its own (Tasmota's, and the installer as L2 sends it), else
    from 0x1000 - a sector at a time: its first sector erased and half
    written, 0x1000 where that is not the first, and its last sector; the
    brick window, the copy's command in RTC memory."""
    last = end - SECTOR
    if start == 0:
        first = [Part("copy-sector0", COPY, (0, SECTOR), ("erased", "during"), window=COPY, quick=("erased",)),
                 Part("copy-app", COPY, (SECTOR, 2 * SECTOR), ("during",), window=COPY)]
    else:
        first = [Part("copy-app", COPY, (SECTOR, 2 * SECTOR), ("erased", "during"), window=COPY, quick=("erased",))]
    return [*first, Part("copy-body", COPY, (2 * SECTOR, last), window=COPY),
            Part("copy-last", COPY, (last, end), ("during",), window=COPY, quick=("during",))]


def updater_parts(into: int, size: int) -> list[Part]:
    """Sonoff's own updater at B2, no plan of the tool's: the installer's
    link written into the slot Sonoff's firmware is not in, a sector at a
    time; then the SDK's parameter copy naming it, in the copy its flag
    does not name; the flag sector erased and its first word written; then
    the installer, as it starts, writes the flag sector again whole, its
    first word last (pin_parts)."""
    first, flag = LAYOUT.params[0], LAYOUT.flag
    return [Part("updater-body", "updater-body", (into, into + padded(size)), ("during",)),
            Part("updater-parameters", "parameters", (first, first + 2 * SECTOR), ("during",)),
            Part("updater-flag", "flag", (flag, flag + SECTOR), ("erased", "during"), quick=("erased", "during")),
            *pin_parts("start", None, parameters=False)]


@functools.lru_cache(maxsize=None)
def sequences() -> dict[str, tuple[str, list[Part]]]:
    """Each distinct sequence of writes, by its key, with the step it is
    written in, its parts in the order a run writes them. A key says what
    decides the sequence's outcome: the plan, the link it is written from,
    the loader in sector 0. Made from the routes' own plan makers
    (helper.link_plan and link_start_plan, tasmota.tasmota_plan,
    esphome.esphome_plan, sonoff.restore_plan and boot_bin_plan), the pinned
    images and their sizes (images.published, firmware.json's official
    Tasmota, espressif_images.published_image), the test flash's layout
    (images.LAYOUTS) and the staged uploads' spans
    (esp8266_tasmota.upgrade_span, esphome.update_span): no address typed
    here. What the routes write besides their plans - Sonoff's updater,
    the helper's pins, the run's record, the staged uploads and eboot's
    copies - was seen in the flash journals of fault-free runs, which the
    walk holds every route to (prep)."""
    found = build()
    user1, user2, high = (found.links[name] for name in (images.USER1, images.USER2, images.HIGH))
    pins = tasmota_release.tasmota_pin(tasmota.CHIP)["files"]
    full, lite = stand_in(pins["app"]["size"]), stand_in(pins["lite"]["size"])
    settings = b"\0" * SECTOR
    esp = espressif_images.published_image(STATS_DEVICE)
    # L2 and X3 send the installer behind an eboot sector, its Wi-Fi past it
    # (sonoff.installer_upload); ESPHome takes it compressed (esphome_ota.send).
    upload = sonoff.installer_upload(esp[:SECTOR], sonoff.installer_e9(found), *public_dump.HOME_WIFI)
    backup = bytearray(b"\xff" * LAYOUT.size)
    backup[0] = plans.E9
    user1_end, user2_end = esp8266_boot.USER1 + images.LINK_MOST, LAYOUT.user2 + images.LINK_MOST
    # The installer as eboot starts it at user1 (L2, X3) runs from its e9 image's sectors alone.
    under_eboot = (esp8266_boot.USER1, esp8266_boot.USER1 + padded(len(sonoff.installer_e9(found))))
    # What of Sonoff's slot in user1 its installer's user1 link wrote over, past
    # the app's first sector (L1's first move from user2): what a way back
    # from the high link surely writes again.
    over_user1 = (esp8266_boot.USER1 + SECTOR, user1.at + padded(len(user1.data)))

    # The installer's pin before W1 or I1 writes over what is not its own: from
    # the high link, which the probe's parameter names with user1 to fall back
    # to, a parameter copy naming it alone and the flag; from user2, named
    # already, the flag sector alone (seen in fault-free runs' journals).
    # From user2 it pins itself after a boot.bin not probed left it there
    # (unprobed), not once W1 moved it there itself (unprobed2).
    def w1(route: str, image: bytes, link: int) -> list[Part]:
        return [record_part(cut=False), *pin_parts("tasmota", "tasmota-erase", parameters=link == high.at,
                                                   optional=link != high.at),
                *eboot_parts(tasmota.tasmota_plan(route, image, settings, link, "", LAYOUT), "tasmota")]

    def i1(link: int) -> list[Part]:
        return [*pin_parts("esphome", "esphome-erase", parameters=link == high.at, optional=link != high.at),
                *eboot_parts(esphome.esphome_plan(esp, public_dump.HOME_WIFI, settings, link, "", LAYOUT), "esphome")]

    def restore(stock: int, keep: tuple[int, int], written: tuple[int, int] | None = None) -> list[Part]:
        """The backup back over everything but `keep` (sonoff.restore_plan): its
        ranges each a write, one cut half way: the first, or where `written`
        is given, the one holding it: what the run surely writes again, the
        rest maybe right already (the helper writes only what is not)."""
        parts = plan_parts(sonoff.restore_plan(bytes(backup), keep, stock, "", LAYOUT),
                           {"erase": ("erased",), "sonoff_head": ("erased", "during")},
                           {"sonoff_head": ("erased", "during")},
                           {"erase": "clear", "backup": "backup", "sonoff_head": "app-head"},
                           # Sonoff's app's first sector is cleared first where it is not
                           # already: by option A, W1 cleared it before it was stopped.
                           optional=("backup", "erase"))
        cut = next(index for index, part in enumerate(parts) if part.name == "sonoff-backup"
                   and (written is None or part.span[0] <= written[0] and written[1] <= part.span[1]))
        parts[cut] = dataclasses.replace(parts[cut], kinds=("during",), optional=False)
        return parts

    return {
        # B2: Sonoff's updater into user2 (its firmware in user1), or into user1.
        "updater-user2": ("B2", updater_parts(LAYOUT.user2, len(user2.data))),
        "updater-user1": ("B2", updater_parts(esp8266_boot.USER1, len(user1.data))),
        # N1: the run's record, kept as the installer first answers.
        "record-N1": ("N1", [record_part()]),
        # L1 from user2: the user1 link, pinned as it writes over Sonoff's
        # firmware; the parameter naming it, which the copy holds already
        # (Sonoff's own, from before its update); then the high link, its
        # Wi-Fi there already, and the probe's parameter.
        "user1-from-user2": ("L1", link_parts("user1", user1, user1_end, pin=True)),
        "user1_start": ("L1", start_parts("user1", parameters=False)),
        "high-from-user1": ("L1", link_parts("high", high, found.links_end, wifi=False)),
        "high_start": ("L1", start_parts("high")),
        # L1 from user1 (Sonoff's firmware in user2): the high link pinned
        # as it writes over Sonoff's firmware, then the probe's parameter.
        "high-over-sonoff": ("L1", link_parts("high", high, found.links_end, pin=True)),
        "high_start-other": ("L1", start_parts("high")),
        # W1: Tasmota from the high link, or lite from user2; the helper's
        # pin first, as it writes over its fallback.
        "tasmota-direct-from-high": ("W1", w1("direct", full, high.at)),
        "tasmota-lite-from-user2": ("W1", w1("via-lite", lite, LAYOUT.user2)),
        # W1 on a boot.bin not probed, the installer in user1: into user2 first.
        # Its parameter, as user1's at L1, is the copy Sonoff's own update left there.
        "user2-from-user1": ("W1", [*link_parts("user2", user2, user2_end, pin=True),
                                    *start_parts("user2", parameters=False)]),
        # W2: lite stages the full build, compressed, which eboot copies in from 0x0.
        "lite-stage": ("W2", [staged(esp8266_tasmota.upgrade_span(pins["update"]["size"])),
                              *eboot_copy(0, padded(pins["app"]["size"]))]),
        # I1: ESPHome from the high link, or from user2.
        "esphome-from-high": ("I1", i1(high.at)),
        "esphome-from-user2": ("I1", i1(LAYOUT.user2)),
        # L2: Tasmota stages the installer, which eboot copies in from 0x0;
        # X3: ESPHome stages it compressed, eboot copying it in from its app's sector.
        "tasmota-stage": ("L2", [staged(esp8266_tasmota.upgrade_span(len(upload))),
                                 *eboot_copy(0, padded(len(upload)))]),
        "esphome-stage": ("X3", [staged(esphome.update_span(len(gzip.compress(upload, 9)))),
                                 *eboot_copy(SECTOR, padded(len(upload)))]),
        # R1 in two stages (Sonoff's firmware in user1, the installer there
        # under eboot): the installer to user2, its Wi-Fi cleared as it last
        # restarted, and boot.bin back; then the backup and its parameter.
        "back-user2-under-eboot": ("R1", [*link_parts("user2", user2, user2_end), *start_parts("user2"),
                                          *boot_bin_parts(sonoff.boot_bin_plan(bytes(backup), "", LAYOUT))]),
        "back-sonoff-user1": ("R1", [*restore(esp8266_boot.USER1, (LAYOUT.user2, user2_end)),
                                     *start_parts("sonoff", maybe=True)]),
        # R1 in one stage (Sonoff's firmware in user2, the installer in user1
        # under eboot): the backup, its parameter, boot.bin last.
        "back-sonoff-user2": ("R1", [*restore(LAYOUT.user2, under_eboot), *start_parts("sonoff"),
                                     *boot_bin_parts(sonoff.boot_bin_plan(bytes(backup), "", LAYOUT))]),
        # R1 from where a stopped conversion left the installer, under
        # boot.bin (sonoff.back_stages): sector 0 never written. A move off
        # Sonoff's slot first - to user2 from user1, to user1 from user2 or
        # the high link, its Wi-Fi sector the same already, and its body the
        # link Sonoff's updater put in that slot at B2, only its first
        # sector cleared and written again; its parameter, as user1's at
        # L1, the copy there already, only the flag written (seen in prep's
        # journals) - then the backup from where it runs and its parameter;
        # from the high link the installer first pins itself, its probe's
        # parameter falling back to user1 (as W1's from there), which a run
        # that wrote W1's pin already does not. Sonoff's parameter copy may
        # be the one there already: written on tasmota>sonoff, not on
        # stopped-user1>sonoff (prep's journals), so cut where it comes.
        "back-user2-from-user1": ("R1", [*link_parts("user2", user2, user2_end, wifi=False, body=False),
                                         *start_parts("user2", parameters=False)]),
        "back-sonoff-user1-from-high": ("R1", [*pin_parts("sonoff", "sonoff-erase", parameters=True, optional=True),
                                               *restore(esp8266_boot.USER1, (high.at, images.RECORD_AT),
                                                        written=over_user1),
                                               *start_parts("sonoff", maybe=True)]),
        "back-sonoff-user2-from-user1": ("R1", [*restore(LAYOUT.user2, (esp8266_boot.USER1, user1_end),
                                                         written=(high.at, found.links_end)),
                                                *start_parts("sonoff", maybe=True)]),
        "back-user1-from-high": ("R1", [*link_parts("user1", user1, user1_end, wifi=False, pin=True,
                                                    pin_parameters=True, body=False), *start_parts("user1")]),
        "back-user1-from-user2": ("R1", [*link_parts("user1", user1, user1_end, wifi=False, body=False),
                                         *start_parts("user1", parameters=False)]),
        # Under eboot, W1 written whole and never restarted: boot.bin back
        # first, the one brick window, from the high link or from user2.
        "back-boot-bin-from-high": ("R1", boot_bin_parts(sonoff.boot_bin_plan(bytes(backup), "", LAYOUT))),
        "back-boot-bin-from-user2": ("R1", boot_bin_parts(sonoff.boot_bin_plan(bytes(backup), "", LAYOUT))),
    }


# Each route's sequences of writes, in the order a fault-free run makes them,
# by step (the journal walk holds a run to it); a route's cuts are those of
# its sequences no earlier route has (sequence_routes).
ROUTE_WRITES = {
    "sonoff>tasmota": ("updater-user2", "record-N1", "user1-from-user2", "user1_start", "high-from-user1",
                       "high_start", "tasmota-direct-from-high"),
    "sonoff>esphome": ("updater-user2", "record-N1", "user1-from-user2", "user1_start", "high-from-user1",
                       "high_start", "esphome-from-high"),
    "unprobed>tasmota": ("updater-user2", "record-N1", "tasmota-lite-from-user2", "lite-stage"),
    "unprobed>esphome": ("updater-user2", "record-N1", "esphome-from-user2"),
    "tasmota>sonoff": ("tasmota-stage", "back-user2-under-eboot", "back-sonoff-user1"),
    "esphome>sonoff": ("esphome-stage", "back-user2-under-eboot", "back-sonoff-user1"),
    "sonoff2>tasmota": ("updater-user1", "record-N1", "high-over-sonoff", "high_start-other",
                        "tasmota-direct-from-high"),
    "unprobed2>tasmota": ("updater-user1", "record-N1", "user2-from-user1", "tasmota-lite-from-user2", "lite-stage"),
    "tasmota2>sonoff": ("tasmota-stage", "back-sonoff-user2"),
    "stopped-user1>sonoff": ("back-user2-from-user1", "back-sonoff-user1"),
    "stopped-high>sonoff": ("back-sonoff-user1-from-high",),
    "written-high>sonoff": ("back-boot-bin-from-high", "back-sonoff-user1-from-high"),
    "stopped2-user1>sonoff": ("back-sonoff-user2-from-user1",),
    "stopped2-high>sonoff": ("back-user1-from-high", "back-sonoff-user2-from-user1"),
    "stopped-user2>sonoff": ("back-sonoff-user1",),
    "written-user2>sonoff": ("back-boot-bin-from-user2", "back-sonoff-user1"),
    "stopped2-user2>sonoff": ("back-user1-from-user2", "back-sonoff-user2-from-user1"),
}


# A part one route's run writes and another's finds right already
# (Part.optional), cut on a later route than its sequence's first, where its
# write comes (prep's journals): Sonoff's parameter copy after R1's restore
# from user1 is the one there already on stopped2-user1>sonoff - the copy
# Sonoff's update left as B2 put the installer in user1, naming Sonoff's
# firmware in user2 - so only the flag is written; on stopped2-high>sonoff,
# whose R1 first moved the installer to user1 with a copy of its own, it is
# written. The walk holds a part cut on a route to be written there.
CUT_ON = {("back-sonoff-user2-from-user1", "sonoff_start-parameters"): "stopped2-high>sonoff"}


def sequence_routes() -> dict[str, str]:
    """Each sequence's route: the first in ROUTE_WRITES' order that makes it
    at a step it is faulted at (ROUTES, CUT_ROUTES), where it is cut, never
    again."""
    found: dict[str, str] = {}
    every = {**ROUTES, **CUT_ROUTES}
    for route, keys in ROUTE_WRITES.items():
        for key in keys:
            if sequences()[key][0] in every[route]:
                found.setdefault(key, route)
    return found


def route_parts(route: str) -> list[tuple[str, str, Part]]:
    """What a fault-free run of `route` writes, in order: (step, sequence, part)."""
    table = sequences()
    return [(table[key][0], key, part) for key in ROUTE_WRITES[route] for part in table[key][1]]


@functools.lru_cache(maxsize=None)
def writes() -> tuple[dict, ...]:
    """The write cuts: each kind of each part of each sequence, on the route
    that cuts it (sequence_routes), as a scenario, with its sequence and
    whether a routine run has it (`quick`)."""
    found = []
    table = sequences()
    for key, first in sequence_routes().items():
        step, parts = table[key]
        for part in parts:
            route = CUT_ON.get((key, part.name), first)
            for kind in part.kinds:
                found.append(dict(id=f"{route}:{step}{part.name}@{kind}:deviceoff-5", route=route, step=step,
                                  fault="deviceoff", arg=5, at=kind, write=part.cls, part=part.name,
                                  sequence=key, quick=kind in part.quick))
    return tuple(found)


# The staged uploads cut kept off (deviceoff-UNSEEN_OFF): the revive, where the
# run must ask for the device to be switched off and on (resend.Taker.restart,
# Tasmota's alone), at L2 and W2.
REVIVE_STEPS = {"L2", "W2"}
# After each commit, the new firmware about to start: a power cut as its
# restart begins (the restart's own event), as any timed cut, but judged by the
# device where its step was over by then (after_commit_scenario).
AFTER_COMMIT = {"sonoff>tasmota": {"L1": ("user1-restart", "high-restart"), "W1": ("tasmota-restart",)},
                "sonoff>esphome": {"I1": ("esphome-restart",)},
                "tasmota>sonoff": {"R1": ("user2-restart", "sonoff-restart")},
                "stopped-user1>sonoff": {"R1": ("user2-restart", "sonoff-restart")},
                "stopped2-high>sonoff": {"R1": ("user1-restart", "sonoff-restart")}}


def switch_offered(route: str, step: str) -> bool:
    """Whether a cancel-switch at `step` of `route` can convert (OTHER)."""
    source = route.split(">")[0]
    return fault_verdicts.switch_offered(routes, route, step, OTHER, FIRMWARE_OF.get(source, source))


def sid(route: str, step: str, fault: str, arg, at=40) -> str:
    return runner.sid(route, step, fault, arg, at)


def after_commit(route: str) -> list[dict]:
    """`route`'s cuts after each commit (AFTER_COMMIT), as its restart begins."""
    return [dict(id=sid(route, f"{step}@{event}", "deviceoff", 5), route=route, step=step, fault="deviceoff", arg=5,
                 at=event) for step, events in AFTER_COMMIT.get(route, {}).items() for event in events]


def scenarios(quick: bool = False) -> list[dict]:
    """Every scenario; `quick`, a routine run's: the outages only at
    QUICK_OUTAGES, and of the write cuts only those at commits and the brick
    windows' edges (Part.quick)."""
    found = []
    for route, steps in ROUTES.items():
        for step in steps:
            for fault, arg in CORE:
                if quick and fault == "outage" and arg not in QUICK_OUTAGES:
                    continue
                found.append(dict(id=sid(route, step, fault, arg), route=route, step=step, fault=fault, arg=arg, at=40))
            if step in routes.DESTRUCTIVE_STEPS:
                for at in (10, 90):
                    for fault, arg in TIMING:
                        found.append(dict(id=sid(route, step, fault, arg, at), route=route, step=step,
                                          fault=fault, arg=arg, at=at))
                for fault, arg in (OWN_HANDLING + NETWORK + [("readdress", "new")]
                                   + ([("cancel", "switch")] if switch_offered(route, step) else [])):
                    if (fault == "double" and (route, step, arg) in DOUBLE_NOT_AT
                            or fault == "readdress" and (route, step) in READDRESS_NOT_AT):
                        continue
                    found.append(dict(id=sid(route, step, fault, arg), route=route, step=step, fault=fault,
                                      arg=arg, at=40))
            if step in TOKEN_STEPS:
                found.append(dict(id=sid(route, step, "token", "login"), route=route, step=step, fault="token",
                                  arg="login", at=40))
            if (route, step) == DISKFULL:
                found.append(dict(id=sid(route, step, "diskfull", "once"), route=route, step=step,
                                  fault="diskfull", arg="once", at=40))
            if step in OWNNET_STEPS:
                found.append(dict(id=sid(route, step, "ownnet", "given"), route=route, step=step, fault="ownnet",
                                  arg="given", at=40))
        # Not where the step sends nothing: W2 on the direct route.
        sending = [step for step in steps if step not in STILL_ON.get(route, set())]
        for step in [step for step in sending if step in BAD_IMAGE_STEPS]:
            found.append(dict(id=sid(route, step, "badimage", "once"), route=route, step=step, fault="badimage",
                              arg="once", at=40))
        for step in [step for step in sending if step in own_update.STEPS]:
            for arg in GIVEN_UP:
                if arg == STOPPED_TRYING and start_of(route) != "tasmota":
                    continue
                found.append(dict(id=sid(route, step, OWN_UPDATE, arg), route=route, step=step, fault=OWN_UPDATE,
                                  arg=arg, at=40))
        found += after_commit(route)
    for route in CUT_ROUTES:
        found += after_commit(route)
    found += fault_points.end_check_scenarios(DEVICE.family, sid, quick, QUICK_OUTAGES, STATS_DEVICE.has_relay)
    found += fault_points.settings_scenarios(DEVICE.family, sid, quick, QUICK_OUTAGES, bool(STATS_DEVICE.inching))
    for sc in writes():
        if sc["quick"] or not quick:
            found.append({key: value for key, value in sc.items() if key not in ("quick", "sequence")})
    for sc in writes():
        if sc["part"] == "stage" and sc["step"] in REVIVE_STEPS:
            off = fault_verdicts.UNSEEN_OFF
            found.append(dict(sc, id=sc["id"].replace(":deviceoff-5", f":deviceoff-{off}"), arg=off))
            found[-1].pop("quick"), found[-1].pop("sequence")
    found.append(dict(id=sid("sonoff>readout", "start", "none", "unattended"), route="sonoff>readout",
                      step="start", fault="none", arg="unattended", at=40))
    # A scenario that starts where the installer is up on its own network
    # names the device: none does today, as stopped-user2's writes are cut on
    # another route (CUT_ROUTES), so only UNNAMED_ROUTE's below starts there.
    for sc in found:
        if start_of(sc["route"]) in NAMED_STARTS:
            sc["named"] = True
    # And once as a person's usually is, naming none: it stops, then named converts.
    found.append(dict(id=sid(UNNAMED_ROUTE, "start", runner.UNNAMED, "stop"), route=UNNAMED_ROUTE, step="start",
                      fault=runner.UNNAMED, arg="stop", at=40))
    return [sc for sc in found if sc["id"] not in NOT_YET]


def part_of(sc: dict) -> tuple[str, Part]:
    """A write cut's sequence and part: of the parts its name may name - a
    restore's ranges are each `sonoff-backup` - the one cut (Part.kinds)."""
    found = next(write for write in writes() if write["route"] == sc["route"] and write["step"] == sc["step"]
                 and write["part"] == sc["part"])
    return found["sequence"], next(part for part in sequences()[found["sequence"]][1]
                                   if part.name == sc["part"] and part.kinds)


def point(route: str, step: str, at, fault: str | None = None) -> tuple[list, list]:
    """Where a fault at `at` of `step` on `route` lands: (marks, unless), as
    the Beken suite's point - the steps still on the route (STILL_STEPS,
    STILL_ON) as they begin - and an after-commit cut (`at` an event) as
    that event comes in the step."""
    if step == fault_points.END_CHECK_STEP:
        return fault_points.end_check()
    if at in fault_points.SETTINGS_POINTS:
        return fault_points.settings_point(step, at)
    began, done = {"event": "began", "step": step}, {"event": "done", "step": step}
    if (step, fault) in FAULT_POINTS:
        return [began, *FAULT_POINTS[(step, fault)]], [done]
    if isinstance(at, str):
        return [began, {"event": "phase", "phase": at}], [done]
    if step in STILL_STEPS | STILL_ON.get(route, set()):
        return [began], [done]
    return [began, {"moved": at}], [done]


def scenario_point(sc: dict) -> tuple[list, list]:
    """Where a scenario's fault lands (point); a write cut's, where its cut
    is armed: its write's own event (Part.event), else its step's start."""
    if sc.get("part"):
        _, part = part_of(sc)
        began = {"event": "began", "step": sc["step"]}
        return ([began, {"event": "phase", "phase": part.event}] if part.event else [began]), \
            [{"event": "done", "step": sc["step"]}]
    return point(sc["route"], sc["step"], sc["at"], sc["fault"])


# Where an armed cut that has not come is moved once its step is done: a
# sector of the radio's init data, below the SDK's parameters, which no run
# changes. No sector is outside every part's span, and this one is only in
# R1's restore of Sonoff's backup (`sonoff-backup`, which runs up to the
# parameters); but the installer writes only a sector not already right
# (helper_core.c's core_put_sectors), and no firmware writes this one
# (OWN_WRITES), so it stays as the backup has it.
KEEP_OFF = f"program:0x{LAYOUT.init_data + SECTOR // 2:06x}:1"


def flash_now(instance) -> bytes:
    try:
        return (instance.state / "flash.bin").read_bytes()
    except OSError:
        return b""


def change_of(kind: str) -> str:
    """The flash change a cut of `kind` (KINDS) comes at, as bekensim's cut-at and its journal name it."""
    return "erase" if kind == "erased" else "program"


def cut_address(part: Part, kind: str, flash_bytes: bytes, written: list[tuple[str, int, int]]) -> int | None:
    """Where a cut of `kind` at `part` is: a part's first byte for an erase,
    and for `last` (its first bytes, written last); else half way into the
    middle one of the sectors its route's fault-free run programs in it, by
    its changes then (`written`, of followed): never its span's, as the
    installer leaves a sector already right, which what ran before decides.
    Or its first byte where the part is one short program (the SDK's flag
    word). The run's record is in the place not holding the latest as its
    step begins, read off `flash_bytes`; a parameter copy is None here,
    chosen as the cut is armed, at its first byte (cut_of)."""
    start = part.span[0]
    if part.cls == "parameters":
        return None
    if part.cls == "record" and len(flash_bytes) == LAYOUT.size:
        latest = run_record.latest(flash_bytes[images.RECORD_AT:images.RECORD_AT + run_record.SIZE])
        start = images.RECORD_AT + (0 if latest is None else (latest[0] + 1) % run_record.PLACES * SECTOR)
        written = []
    if kind in ("erased", "last") or part.cls == "flag" and part.event is None:
        return start
    sectors = sorted({address - address % SECTOR for change, address, _ in written if change == "program"}) or [start]
    return sectors[len(sectors) // 2] + SECTOR // 2


def n_of(sequence: str, part: Part, address: int | None) -> int:
    """Which change covering the address the cut is at, counted from its
    mark: the first, but for a part with no event of its own, armed at its
    step's start, one more for each part before it in its sequence with no
    event either whose span holds the address (the updater's flag sector,
    erased and written once by the SDK, then again by the installer's pin)."""
    if part.event or address is None:
        return 1
    earlier = []
    for other in sequences()[sequence][1]:
        if other is part:
            break
        if other.event is None and other.span[0] <= address < other.span[1]:
            earlier.append(other)
    return 1 + len(earlier)


def cut_of(instance, sc: dict) -> dict | None:
    """What a write cut cuts on `instance` as it is when its step begins (the
    runner's write_cut_scenario): the change of its kind at its part's
    address (cut_address), the one n_of counts from its mark
    (scenario_point), landed by its part's event, or its step's. A
    parameter copy is chosen as the cut is armed, as the device has its
    flag then (fault_points.chosen_cut): the one it does not name. None
    where its route's kept journal has no write of its part."""
    sequence, part = part_of(sc)
    kind, change = sc["at"], change_of(sc["at"])
    written = followed(sc["route"], kept_journal(sc["route"]))[1].get((sequence, part))
    if not written:
        return None
    address = cut_address(part, kind, flash_now(instance), written)
    found = {"event": part.event, "keep_off": KEEP_OFF}
    if address is None:
        # At the copy's first byte, either kind: every write of it covers that.
        # Sonoff's SDK programs only its parameters' own length there, 1180
        # bytes in one program (B2's journal), so a cut half way into the
        # sector never came (NOT-FIRED); the installer writes it whole.
        return {**found, "cut": f"{change}:{{at}}:1", "span": part.span,
                "choose": {"flash": "/state/flash.bin", "flag": LAYOUT.flag, "copies": list(LAYOUT.params)}}
    sector = address - address % SECTOR
    span = (sector, sector + SECTOR) if part.cls == "record" else part.span
    return {**found, "cut": f"{change}:0x{address:06x}:{n_of(sequence, part, address)}", "span": span}


def window_of(sc: dict) -> str | None:
    """The brick window a write cut's part is in (WINDOWS), by its name."""
    return part_of(sc)[1].window if sc.get("part") else None


# What a device that cannot start shows after it last lost its power - a
# cut, or switched off - in its serial output: with sector 0 erased,
# bekensim's loader refuses the flash outright and the supervisor stops
# (`invalid ESP image magic`, then `[device] bekensim refused how it was
# started`: seen as W1's sector 0 was cut erased, December 2026); otherwise
# no loader's line (boot.bin's) and no app's over its supervisor's next boots
# (BOOTS_SEEN), or BRICK_WAIT seconds - eboot, its copy's command gone, prints
# only its own error over and over (`~ld`, seen as X3's copy was cut erasing
# 0x1000). The loader's line alone is a refused flash: the supervisor's says
# so of any option bekensim refuses, a harness's misstart too.
REFUSED = re.compile(rb"invalid ESP image magic")
STARTED = re.compile(rb"2nd boot version|jump to run|SDK ver|\[app:|Project tasmota|autoflash_bridge")
BOOTS_SEEN = 3
BOOT_ENDS = re.compile(rb"\[device\] (halted|restarted|switched off)")
BRICK_WAIT = 120.0
# Where the device last lost its power: a write cut's line, or its switch off.
POWER_LOST = re.compile(runner.CUT_LINE.pattern + rb"|" + re.escape(runner.SWITCHED_OFF))


def bricked(instance, within: float | None = None) -> bool:
    """Whether the device cannot start, after any fault (the runner's
    bricked_now), by its serial output since it last lost its power
    (SerialLook): its loader refusing the flash (REFUSED), or nothing
    starting - no loader's line, no app (STARTED) - over the supervisor's
    boots since (BOOTS_SEEN of them, or BRICK_WAIT seconds). A device that
    never lost it is bricked only by a refused flash, the one exception to
    "never lost power, never bricked": a software brick, its own firmware
    having written a sector 0 the loader refuses as it restarted; anything
    else that started it before is still there. Looked for `within` seconds
    at most, where its caller has no more (end_if_bricked's RUN_LIMIT): not
    known by then is not bricked."""
    now = time.monotonic()
    deadline = now + BRICK_WAIT
    give_up = deadline if within is None else min(deadline, now + max(within, 0.0))
    while True:
        look = serial_look(instance)
        if look.lost is None:
            return look.refused is not None
        if look.refused is not None and look.refused > look.lost:
            return True
        if look.started is not None and look.started > look.lost:
            return False
        if sum(end > look.lost for end in look.ends) >= BOOTS_SEEN or time.monotonic() >= deadline:
            return True
        if time.monotonic() >= give_up:
            return False
        time.sleep(5)


# How much of the serial output a look reads again before where the last one
# stopped: more than any line it looks for, so none split between two is missed.
SERIAL_OVERLAP = 512


class SerialLook:
    """What the device's serial output (`inode`) has shown so far, each by
    where its line ends: the last power lost (POWER_LOST), flash refused
    (REFUSED) and start (STARTED), and every boot's end (BOOT_ENDS). Read on
    from where the last look stopped (serial_look), as a brick is looked for
    every BRICK_LOOK seconds and eboot's error over and over grows the file
    fast (a kept X3 scenario's, 27 MB)."""

    def __init__(self, inode: int | None):
        self.inode, self.read = inode, 0
        self.lost: int | None = None
        self.refused: int | None = None
        self.started: int | None = None
        self.ends: list[int] = []

    def take(self, chunk: bytes, at: int) -> None:
        """`chunk`, read from `at`: what it holds that ends past what was read before."""
        def new(pattern: re.Pattern) -> list[int]:
            return [at + found.end() for found in pattern.finditer(chunk) if at + found.end() > self.read]
        for name, pattern in (("lost", POWER_LOST), ("refused", REFUSED), ("started", STARTED)):
            found = new(pattern)
            if found:
                setattr(self, name, found[-1])
        self.ends += new(BOOT_ENDS)
        self.read = at + len(chunk)


_LOOKS: dict[str, SerialLook] = {}
_LOOKS_LOCK = threading.Lock()


def serial_look(instance) -> SerialLook:
    """The device's serial output looked at again, from where the last look at
    it stopped (SERIAL_OVERLAP before): afresh where it is another file, or
    shorter, than that look's - a scenario's state started again. Nothing
    seen where it cannot be read."""
    path = instance.state / "serial.log"
    try:
        with open(path, "rb") as serial:
            status = os.fstat(serial.fileno())
            with _LOOKS_LOCK:
                look = _LOOKS.get(str(path))
            if look is None or look.inode != status.st_ino or status.st_size < look.read:
                look = SerialLook(status.st_ino)
            at = max(0, look.read - SERIAL_OVERLAP)
            serial.seek(at)
            look.take(serial.read(), at)
    except OSError:
        return SerialLook(None)
    with _LOOKS_LOCK:
        _LOOKS[str(path)] = look
    return look


def start_held(instance, sc: dict) -> str | None:
    """Why `sc`'s runs did not go as its start means, once they are done
    (the runner's run_scenario: a done verdict then NOT-FIRED), else None. From
    `unprobed` and `unprobed2`, L1 must have chosen option A (helper.BOOT's
    plan) and a run to Tasmota gone by way of lite (tasmota.ROUTE); with
    Sonoff's firmware in user2 (`sonoff2`, `unprobed2`), Sonoff's updater
    put the installer in user1, so no run moved it there (no `user1-user1`
    write), and from `unprobed2` W1 moved it into user2 first; and back from
    `tasmota2`, R1 wrote Sonoff's firmware into user2 (its stock_in). Only
    what the runs say is judged: a run that never got so far says nothing."""
    source = sc["route"].split(">")[0]
    if source not in FIRMWARE_OF or source == "tasmota2" and not sc["route"].endswith(">sonoff"):
        return None
    states = [state for state in run_states(instance) if state]
    inputs = {key: value for state in states for key, value in (state.get("inputs") or {}).items()}
    results = {step: (done or {}).get("result") for state in states
               for step, done in (state.get("steps") or {}).items() if isinstance((done or {}).get("result"), dict)}
    phases = {item.get("phase") for item in instance.all_events() if item.get("event") == "phase"}
    if source in ("unprobed", "unprobed2"):
        plan = (inputs.get(helper.BOOT) or {}).get("plan")
        if plan not in (None, "option-a"):
            return f"L1 chose {plan}, not option A: its boot.bin was one the probe was run on"
        route = (inputs.get(tasmota.ROUTE) or {}).get("route")
        if sc["route"].endswith(">tasmota") and route not in (None, "via-lite"):
            return f"W1 went {route}, not by way of lite"
    if source in ("sonoff2", "unprobed2") and "user1-user1" in phases:
        return "the installer was moved into user1: Sonoff's firmware was not in user2"
    if source == "unprobed2" and "W1" in results and "user2-user2" not in phases:
        return "W1 did not move the installer into user2"
    if source == "tasmota2":
        stock = (results.get("R1") or {}).get("stock_in")
        if stock is not None and stock != f"0x{LAYOUT.user2:x}":
            return f"R1 wrote Sonoff's firmware back into {stock}, not user2"
    if source in LEFT_BY:
        read = (results.get("R1") or {}).get("read")
        found = read and (read.get("loader"), read.get("installer"), read.get("sonoff_into"),
                          tuple(results["R1"].get("stages") or ()))
        if found and found not in LEFT_BY[source]:
            return (f"R1 read the installer at {read.get('installer')} under {read.get('loader')}, Sonoff's firmware "
                    f"into {read.get('sonoff_into')}, and ran {', '.join(found[3])}: not the layout {source} leaves")
    return None


# The layouts R1 reads from where a stopped conversion left the installer
# (its result's `read` and `stages`), by start: the one the start leaves,
# and each a stage of R1's own leaves it in for an R1 done again after a cut.
# Any other is a start that was not what it means (start_held). Where R1
# found Sonoff's firmware whole and next to start (into_whole_sonoff), it
# read nothing to judge.
BOOT_BIN, EBOOT = helper.BOOT_BIN, helper.EBOOT
TO_USER1, TO_USER2 = f"0x{esp8266_boot.USER1:x}", f"0x{LAYOUT.user2:x}"
WRITE = (sonoff.RESTORE, sonoff.PARAMETER)
LEFT_BY = {
    "stopped-user1": ((BOOT_BIN, "user1", TO_USER1, (sonoff.MOVE_USER2, *WRITE)), (BOOT_BIN, "user2", TO_USER1, WRITE)),
    "stopped-high": ((BOOT_BIN, "high", TO_USER1, WRITE),),
    "stopped-user2": ((BOOT_BIN, "user2", TO_USER1, WRITE),),
    "stopped2-user1": ((BOOT_BIN, "user1", TO_USER2, WRITE),),
    "stopped2-high": ((BOOT_BIN, "high", TO_USER2, (sonoff.MOVE_USER1, *WRITE)), (BOOT_BIN, "user1", TO_USER2, WRITE)),
    "stopped2-user2": ((BOOT_BIN, "user2", TO_USER2, (sonoff.MOVE_USER1, *WRITE)),
                       (BOOT_BIN, "user1", TO_USER2, WRITE)),
    "written-high": ((EBOOT, "high", TO_USER1, (sonoff.BOOT_BIN, *WRITE)), (BOOT_BIN, "high", TO_USER1, WRITE)),
    "written-user2": ((EBOOT, "user2", TO_USER1, (sonoff.BOOT_BIN, *WRITE)), (BOOT_BIN, "user2", TO_USER1, WRITE)),
}


def backup_whole(instance) -> bool:
    """Whether the device's backup a run took is there whole, as its manifest
    says (records.save_esp8266_backup): its flash.bin the manifest's size
    and SHA-256 - the ESP8266's manifest holds no regions, as a Beken
    device's does (the runner's backup_held asks the suite). False where
    none was taken, or one is not so."""
    import hashlib
    found = list((instance.state / "work/captures/devices").glob(f"*/sonoff-backup/{records.ESP8266_MANIFEST}"))
    for manifest in found:
        try:
            said = json.loads(manifest.read_text(encoding="utf-8"))
            flash_bin = (manifest.parent / "flash.bin").read_bytes()
            if len(flash_bin) != int(said["size"]) or hashlib.sha256(flash_bin).hexdigest() != said["sha256"]:
                return False
        except (OSError, ValueError, KeyError, TypeError):
            return False
    return bool(found)


def run_states(instance) -> list[dict]:
    found = []
    for log in instance.runs():
        try:
            found.append(json.loads((log.parent / "autoflash-state.json").read_text(encoding="utf-8")))
        except (OSError, ValueError):
            found.append({})
    return found


# -- the journal walk ------------------------------------------------------------
# What each firmware writes of its own as it runs, not a write of the
# conversion's, landing at no fixed moment: Sonoff's firmware's stores below
# user2 and its SDK's parameters; Tasmota's settings and its SDK's; ESPHome's
# preferences. The walk passes over them wherever they come, and no cut is at
# them - the timed deviceoff scenarios at the steps they come in cover them.
# The other Wi-Fi sector the installer keeps: under eboot, the one past its e9
# image (sonoff.installer_upload), cleared as it restarts away (seen at the end of
# R1 in one stage).
INSTALLER_WIFI_UNDER_EBOOT = (esp8266_boot.USER1 + padded(len(sonoff.installer_e9(build()))),
                              esp8266_boot.USER1 + padded(len(sonoff.installer_e9(build()))) + SECTOR)
OWN_WRITES = {
    "sonoff": ((0x78000, 0x80000), (LAYOUT.params[0], LAYOUT.size)),
    "tasmota": ((tasmota_release.ESP8266_SETTINGS_AT - 8 * SECTOR, tasmota_release.ESP8266_SETTINGS_AT + SECTOR),
                (LAYOUT.params[0], LAYOUT.size)),
    "esphome": ((tasmota_release.ESP8266_SETTINGS_AT, tasmota_release.ESP8266_SETTINGS_AT + SECTOR),
                (LAYOUT.params[0], LAYOUT.size)),
    # The installer's tail: the run's record, kept after each step that
    # changes it, and its Wi-Fi sector, cleared as it restarts. The record's
    # first write at N1 and at W1 is cut (record_part), the rest not: each
    # leaves the record before it whole (run_record).
    "installer": ((images.RECORD_AT, images.TAIL_END), INSTALLER_WIFI_UNDER_EBOOT),
}
# The starts on the installer where a stopped conversion left it, saved
# (STOPPED) or made live (LIVE), whose firmware is the installer's.
STOPPED_STARTS = ("stopped-user1", "stopped-high", "stopped-user2", "stopped2-user1", "stopped2-high", "stopped2-user2")
# The starts whose installer is up on its own network, its Wi-Fi unread: a run
# unattended begun anew there carries on only where it names the device
# (--device-mac, source.installer_on_its_network), so prep's run from there
# does, and any scenario's from there would (the runner's `named`). The one
# scenario there is UNNAMED_ROUTE's: its first run names none, as a person's
# usually does, and must stop; its second, named, converts. Until a run
# gives its installer the Wi-Fi and it joins the home network, it asks DHCP
# for no name: its network's name is judged as its interim one then (the
# runner's own_network_start, fault_verdicts.name_problems).
NAMED_STARTS = {"stopped-user2"}
UNNAMED_ROUTE = "stopped-user2>sonoff"
LIVE_STARTS = ("written-high", "written-user2")
# The firmware a start runs, where its name is not that.
FIRMWARE_OF = {"unprobed": "sonoff", "sonoff2": "sonoff", "unprobed2": "sonoff", "tasmota2": "tasmota",
               **{start: "installer" for start in (*STOPPED_STARTS, *LIVE_STARTS)}}
JOURNAL_LINE = re.compile(r"#(\d+) (erase|program) 0x([0-9a-fA-F]+) (\d+)")


def changes(journal: str) -> list[tuple[int, str, int, int]]:
    """A flash journal's changes (bekensim's --flash-journal), each (its
    number, erase or program, where, how long), empty programs left out."""
    found = []
    for line in journal.splitlines():
        matched = JOURNAL_LINE.match(line)
        if matched and int(matched[4]):
            found.append((int(matched[1]), matched[2], int(matched[3], 16), int(matched[4])))
    return found


def walk(route: str, journal: str) -> list[str]:
    """What is wrong of the write table by the journal of a fault-free run of `route` (followed)."""
    return followed(route, journal)[0]


def followed(route: str, journal: str) -> tuple[list[str], dict[tuple[str, Part], list[tuple[str, int, int]]]]:
    """What is wrong of the write table (route_parts) by the journal of a
    fault-free run of `route`: each change must be of the part being
    written, or of the next in the table's order (past those that may not
    come: Part.optional) - the next, where it erases a sector the part being
    written has erased already, as a part written again is another write -
    or of what the firmware the device runs then writes of its own
    (OWN_WRITES); and every part that is not optional must have been
    written, and every part cut on this route (writes(), CUT_ON) too, by a
    change of each cut's kind where that cut is (cut_address). The first
    change that is none of these is named, with where the walk was: the
    table is stale there. Empty where it holds. And each part's changes
    (erase or program, where, how long), by its sequence and itself."""
    expected = route_parts(route)
    source, target = route.split(">")
    own = [span for firmware in ("installer", FIRMWARE_OF.get(source, source), target)
           for span in OWN_WRITES.get(firmware, ())]
    at, written, erased, problems = -1, {}, set(), []

    def covers(index: int, address: int, length: int) -> bool:
        start, end = expected[index][2].span
        return address < end and start < address + length

    def next_covering(address: int, length: int) -> int | None:
        for index in range(at + 1, len(expected)):
            if covers(index, address, length):
                return index
            if not expected[index][2].optional:
                return None
        return None

    for number, change, address, length in changes(journal):
        again = change == "erase" and address in erased
        ahead = next_covering(address, length) if at < 0 or again or not covers(at, address, length) else None
        if ahead is not None:
            at, erased = ahead, set()
        elif at < 0 or not covers(at, address, length):
            if any(start <= address < end for start, end in own):
                continue
            later = next((index for index in range(at + 1, len(expected)) if covers(index, address, length)), None)
            skipped = [] if later is None else [index for index in range(at + 1, later)
                                                 if not expected[index][2].optional]
            if skipped:
                step, _, part = expected[skipped[0]]
                problems.append(f"{step} {part.name} (0x{part.span[0]:06x}-0x{part.span[1]:06x}) never written "
                                f"before change #{number}: the table lists a write the run does not make")
                break
            where = f"after {expected[at][0]} {expected[at][2].name}" if at >= 0 else "before the first write"
            problems.append(f"change #{number}, {change} at 0x{address:06x} ({length} bytes), {where}: "
                            "a write the table does not list")
            break
        written.setdefault(expected[at][1:], []).append((change, address, length))
        if change == "erase":
            erased.add(address)
    cuts: dict[tuple[str, str], list[str]] = {}
    for write in writes():
        if write["route"] == route:
            cuts.setdefault((write["sequence"], write["part"]), []).append(write["at"])
    for step, key, part in expected if not problems else ():
        found, kinds = written.get((key, part), []), cuts.get((key, part.name), []) if part.kinds else []
        what = f"{step} {part.name} (0x{part.span[0]:06x}-0x{part.span[1]:06x})"
        if not found and not part.optional:
            problems.append(f"{what} never written: the table lists a write the run does not make")
        elif not found and kinds:
            problems.append(f"{what} never written, though its cut is on this route: its cut would never come (CUT_ON)")
        elif part.cls != "record":   # in the place its step finds free, known only then
            for kind in kinds:
                cut = cut_address(part, kind, b"", found)
                if cut is not None and not any(change == change_of(kind) and address <= cut < address + length
                                               for change, address, length in found):
                    problems.append(f"{what} written without the {change_of(kind)} at 0x{cut:06x} its cut @{kind} "
                                    "waits for: its cut would never come")
        if problems:
            break
    return problems, written


def journal_of(route: str) -> Path:
    """Where prep keeps a route's fault-free run's journal."""
    return OUT / "journals" / f"{route.replace('>', '-')}.journal"


def kept_journal(route: str) -> str:
    """`route`'s kept journal (journal_of, where saved_starts.at says: a copy
    being checked where it is), empty where there is none."""
    try:
        return saved_starts.at(journal_of(route)).read_text(encoding="utf-8")
    except OSError:
        return ""


def walk_problem(route: str) -> str | None:
    """Why `route`'s kept journal (kept_journal) does not hold the write table now, else None."""
    text = kept_journal(route)
    if not text:
        return f"no fault-free journal of {route} kept: prep runs one"
    problems = walk(route, text)
    return f"{route}'s write table is stale: {problems[0]}" if problems else None


# -- starts ----------------------------------------------------------------------
# The devices fresh from Sonoff's firmware each scenario builds anew (its test
# flash, esp8266-emu.sh flash's options): Sonoff's app in user1 or user2, under
# a boot.bin the probe was or was not run on.
FRESH = {"sonoff": (), "unprobed": ("--unprobed",), "sonoff2": ("--user2",), "unprobed2": ("--user2", "--unprobed")}
STARTS = {"tasmota": "prep", "esphome": "prep", "tasmota2": "prep", **{start: "prep" for start in STOPPED_STARTS}}
# Where a run to Tasmota is stopped (its computer killed, the device saved)
# to leave the installer where a stopped conversion leaves it (STOPPED), as
# the Beken suite's `installer` start is made: the point it is stopped at,
# as fault_points marks it, and the layout it leaves (loader; the
# installer's link, the slot Sonoff's firmware goes back into).
STOPPED = {
    # From Sonoff's firmware in user1: L1 moved the installer into user1 and
    # its high link's plan begins (boot.bin; user1, user1); or L1 done
    # (boot.bin; high, user1).
    "stopped-user1": [{"event": "began", "step": "L1"}, {"event": "phase", "phase": "high-wifi"}],
    "stopped-high": [{"event": "done", "step": "L1"}],
    # From `unprobed`, by option A: W1 with lite's body written (boot.bin;
    # user2, user1). Started again, the installer in user2 can read no Wi-Fi
    # from Sonoff's settings, whose firmware's key W1 wrote over, and raises
    # its own network (the suite's start waits for that too, Instance.ready),
    # where a run begun anew finds it, naming the device (Instance.tool,
    # source.installer_on_its_network).
    "stopped-user2": [{"event": "began", "step": "W1"}, {"event": "phase", "phase": "tasmota-tasmota_head"}],
    # From Sonoff's firmware in user2: L1's high link written, its
    # parameter not yet (boot.bin; user1, user2); L1 done (boot.bin; high,
    # user2); by option A, W1's move into user2 done, its restart begun
    # (boot.bin; user2, user2) - stopped as it restarts, not as lite's plan
    # begins, whose first write, 0x1000 cleared, a kill may or may not come
    # before (seen: the way back's move to user1 then erased it once, not
    # twice).
    "stopped2-user1": [{"event": "began", "step": "L1"}, {"event": "phase", "phase": "high-high_head"}],
    "stopped2-high": [{"event": "done", "step": "L1"}],
    "stopped2-user2": [{"event": "began", "step": "W1"}, {"event": "phase", "phase": "user2-restart"}],
}
# The starts made live as each scenario begins (Instance.start), never
# saved: a run to Tasmota begun anew from a start, stopped once it reaches
# its point, its computer killed, the installer running on - begun anew,
# found as any run finds it: a saved run carried on looks for the device
# where it last was, and a saved device started again may be given another
# address (seen: its W1 found no installer). Each start, what its run is
# given, and where it is stopped.
#
# W1 written whole and never restarted (eboot; the high link or user2):
# saved, started again, the device would start what W1 wrote - eboot, its
# copy's command gone, starts 0x1000 - so the layout lasts only while the
# installer runs on; made with the restart at W1 never sent
# (--simulate-lost-restart W1), stopped once W2 begins.
MADE_LIVE = [{"event": "began", "step": "W2"}]
LIVE = {"written-high": ("stopped-high", ("--simulate-lost-restart", "W1"), MADE_LIVE),
        "written-user2": ("unprobed", ("--simulate-lost-restart", "W1"), MADE_LIVE)}
# What prep runs for each saved start: chains, each from a fresh device -
# or a start made already, saved or live - taken by the tool to each target
# in turn, saved as a start where named; every run with no fault, its
# journal kept and walked, but a run stopped (STOPPED) at its point. The
# routes no start needs (from unprobed, unprobed2, written-*) are run
# beside the start they go from or end on.
PREP = {
    "tasmota": (("sonoff", (("tasmota", "tasmota"), ("sonoff", None))),
                ("unprobed", (("tasmota", None),)), ("unprobed2", (("tasmota", None),)),
                ("written-user2", (("sonoff", None),))),
    "esphome": (("sonoff", (("esphome", "esphome"), ("sonoff", None))), ("unprobed", (("esphome", None),))),
    "tasmota2": (("sonoff2", (("tasmota", "tasmota2"), ("sonoff", None))),),
    "stopped-user1": (("sonoff", (("tasmota", "stopped-user1"), ("sonoff", None))),),
    "stopped-high": (("sonoff", (("tasmota", "stopped-high"), ("sonoff", None))), ("written-high", (("sonoff", None),))),
    "stopped-user2": (("unprobed", (("tasmota", "stopped-user2"), ("sonoff", None))),),
    "stopped2-user1": (("sonoff2", (("tasmota", "stopped2-user1"), ("sonoff", None))),),
    "stopped2-high": (("sonoff2", (("tasmota", "stopped2-high"), ("sonoff", None))),),
    "stopped2-user2": (("unprobed2", (("tasmota", "stopped2-user2"), ("sonoff", None))),),
}


def chain_routes(start: str) -> list[str]:
    """The routes prep runs for `start` whose journals it walks: every run of
    its chains but one stopped part way (STOPPED)."""
    found = []
    for fresh, steps in PREP[start]:
        source = fresh
        for target, saved_as in steps:
            if saved_as not in STOPPED:
                found.append(f"{source}>{target}")
            source = saved_as or target
    return found


def start_of(route: str) -> str:
    return route.split(">")[0]


def saved(start: str) -> Path:
    return SAVED / saved_starts.name(start, STATS_DEVICE, flash.otp_mac(CHIP))


def base_of(start: str) -> str:
    """The start a live one (LIVE) is made from; any other, itself."""
    return LIVE[start][0] if start in LIVE else start


def whose() -> str:
    return saved_starts.device(STATS_DEVICE, flash.otp_mac(CHIP))


# The CA the test flash's Sonoff firmware trusts in place of eWeLink's, made
# once a computer (esp8266-emu.sh's STUB_CA).
STUB_CA = EMU / "stub-cloud/ca.crt"


def stub_ca() -> str | None:
    """The SHA-256 of the CA the test flash trusts here (STUB_CA); None where
    there is none yet."""
    try:
        return hashlib.sha256(STUB_CA.read_bytes()).hexdigest()
    except OSError:
        return None


def recipe_of(start: str) -> object:
    """What a saved device was made with (saved_starts.write_recipe): the
    pinned Tasmota's version; this checkout's ESPHome's and the installer's,
    and the SHA-256 firmware.json pins of each of their files, as a build made
    again under one version is another; the Sonoff release and the slot its app is
    in, and the CA its Sonoff firmware - in its backup, which the way back
    writes - trusts (stub_ca): a start made on another computer, or here
    before the CA was made again, trusts another, and its way back would end
    on a Sonoff firmware this stub cannot serve."""
    bridge, esphome_pin = tasmota.CHIP.pin("bridge"), espressif_images.image_pin(STATS_DEVICE)
    user2 = start.endswith("2") or start.startswith("stopped2")
    return {"tasmota": latest("tasmota"), "esphome": {key: esphome_pin[key] for key in ("version", "sha256")},
            "bridge": {"version": bridge["version"],
                       "sha256": {name: link["sha256"] for name, link in bridge["files"].items()}},
            "sonoff": flash.release(STATS_DEVICE).version, "slot": "user2" if user2 else "user1", "ca": stub_ca()}


def start_problem(start: str) -> str | None:
    """Why the saved device `start` is not ready as this checkout makes it:
    its recipe (saved_starts.recipe_problem), or its prep's runs' journals
    no longer held by the write table (walk_problem); each looked at where
    saved_starts.at says (a copy from another tree where it is)."""
    return saved_starts.recipe_problem(saved_starts.at(saved(start)), recipe_of(start)) or next(
        (why for route in chain_routes(start) if (why := walk_problem(route))), None)


def walked_by(route: str) -> str | None:
    """The saved start whose prep runs `route` and walks its journal (chain_routes)."""
    return next((start for start in PREP if route in chain_routes(start)), None)


def needed_starts(todo: list[dict]) -> dict[str, str]:
    """The saved starts the scenarios of `todo` begin from, and for each
    write cut (one with a `part`) the one whose prep walks its route
    (walked_by): a cut from a fresh device needs no saved start, but its
    table is held to its route's journal all the same (start_problem)."""
    wanted = {base_of(start_of(sc["route"])) for sc in todo} & set(STARTS)
    wanted |= {walked_by(sc["route"]) for sc in todo if sc.get("part")} - {None}
    return {start: STARTS[start] for start in sorted(wanted)}


def prep_command(maker: str) -> str:
    device = "" if STATS_DEVICE is DEVICE else f"{DEVICE_SETTING}={STATS_DEVICE.key} "
    return f"{device}tools/espressif/emulator/esp8266/fault_suite.py {maker}"


def dump_absent() -> str | None:
    """Nothing: the test flash is built from published files each time."""
    return None


def cannot_make(start: str, maker: str) -> str | None:
    """Why a start cannot be made here: the test flash's files and Tasmota's
    are fetched where they are published, which AUTOFLASH_EMU_NO_CLOUD=1 says
    this computer cannot reach."""
    if os.environ.get("AUTOFLASH_EMU_NO_CLOUD") == "1":
        return "the test flash's files are fetched where they are published, which AUTOFLASH_EMU_NO_CLOUD=1 says this computer cannot reach"
    return None


def keep_for_saving(folder: str, names: list[str]) -> list[str]:
    """What a saved device leaves out: its logs and journal, power switch,
    buttons, control port, joins and air (each instance's own), and of its
    computer's copy of the checkout all but the captures its runs left - the
    backup the way back writes among them."""
    if Path(folder).name == "work":
        return [name for name in names if name != "captures"]
    return [name for name in names if name.endswith((".log", ".journal"))
            or name in ("power", "buttons", "control-port", "joins", "air", "router")]


# Each start's chains make it alone (saved_starts.Needs.together).
MADE_TOGETHER: tuple[set[str], ...] = ()


def kept_with(start: str) -> list[Path]:
    """The journals of the runs `start`'s prep walks (chain_routes): it is
    not ready without them (start_problem), so they go where it goes
    (saved_starts.write)."""
    return [journal_of(route) for route in chain_routes(start)]


def prep_at_once(only: Iterable[str] = ()) -> int:
    """The most emulators its `starts` runs at once: one a chain that makes
    a start of `only` (every one without: prep_chains)."""
    return len(prep_chains(set(only) or None))


def chain_name(start: str, fresh: str, steps) -> str:
    """How prep names a chain of PREP[start] (saved_starts.Chain): its start,
    and the way the chain goes."""
    return f"{start}: {'>'.join([fresh, *(target for target, _ in steps)])}"


def prep_chains(only: set[str] | None = None) -> list[tuple[str, str, tuple, tuple[str, ...]]]:
    """The chains of the saved starts of `only` (every one without), as PREP
    has them: each its name (chain_name), start, steps and the chains it is
    made after - the one that saves the start a live one is made from
    (written-high, from stopped-high). Every other begins from a fresh device,
    so needs none."""
    saving = {saved_as: chain_name(start, fresh, steps)
              for start in PREP for fresh, steps in PREP[start] for _, saved_as in steps if saved_as}
    return [(chain_name(start, fresh, steps), fresh, steps,
             (saving[base_of(fresh)],) if base_of(fresh) in saving else ())
            for start in PREP if only is None or start in only for fresh, steps in PREP[start]]


def prep(first: int = 1, slot=saved_starts.admitted, crew=None, only: set[str] | None = None,
         count: int | None = None) -> None:
    """The saved starts of `only` (every one without), made as PREP says,
    each chain (prep_chains) on an instance of its own from `first` on,
    `count` at once at most, never more than its chains (as many as the
    computer holds without: at_once) - each
    in `slot` while it runs - in the order PREP gives, a chain from a start
    another saves once that one is made (saved_starts.make_chains). Each
    run is with no fault and its flash journal kept (journal_of) and walked
    against the write table (walk): one it does not hold fails its chain,
    naming the change. Held and stopped as the Beken suite's prep is."""
    crew = crew or runner.prep_crew()
    chains = prep_chains(only)
    numbers = emulator_cap.take(DEVICE.family, first, min(count, len(chains)) if count
                                else saved_starts.at_once(WORKERS, DEVICE.chip, len(chains)))
    OUT.mkdir(parents=True, exist_ok=True)
    journal_of("x>y").parent.mkdir(parents=True, exist_ok=True)

    def made(fresh: str, steps):
        return lambda n: run_chain(Instance(n, crew), slot, fresh, steps)
    with runner.making_lock(THIS), crew.guard():
        saved_starts.make_chains([saved_starts.Chain(name, made(fresh, steps), after)
                                  for name, fresh, steps, after in chains], numbers, crew)


def run_chain(instance, slot, fresh: str, steps) -> None:
    """One chain of PREP on `instance`, in `slot` while it runs: the device
    on `fresh`, taken to each target of `steps` in turn and saved where they
    name a start (prep)."""
    with slot(DEVICE.family, [instance.n], DEVICE.chip):
        try:
            instance.stops.begin()
            instance.reset(fresh)
            if not instance.start(fresh):
                raise SystemExit(f"the device on {fresh} did not come online")
            source = fresh
            for target, saved_as in steps:
                route = f"{source}>{target}"
                log = OUT / f"prep-{(saved_as if saved_as in STOPPED else route).replace('>', '-')}.log"
                journal = instance.state / "flash.journal"
                before = journal.stat().st_size if journal.exists() else 0
                instance.before = {fault_verdicts.filed_as(path) for path in instance.all_runs()}
                # A person at the computer, as in a scenario: the run from a start on the
                # installer's own network (stopped-user2) asks this computer to join it.
                person = runner.Person(instance, {}, log)
                with person.silence.helping(person, person.done, say=person.say):
                    run = instance.tool(target, log, new=True, named=source in NAMED_STARTS)
                    if saved_as in STOPPED:
                        stop_at(instance, run, STOPPED[saved_as], log)
                    else:
                        run.wait(timeout=RUN_LIMIT)
                runner.no_stops(instance, f"{saved_as or route}")
                if saved_as not in STOPPED:
                    if not runner.converted(log):
                        raise SystemExit(f"the run of {route} did not convert the device with no fault: "
                                         f"see {log}")
                    time.sleep(5)   # the firmware's own first writes, as it starts
                    with open(journal, "rb") as whole:
                        whole.seek(before)
                        journal_of(route).write_bytes(whole.read())
                    problems = walk(route, journal_of(route).read_text(encoding="utf-8"))
                    if problems:
                        raise SystemExit(f"{route}'s write table is stale: {problems[0]} "
                                         f"(the run's journal: {journal_of(route)})")
                    print(f"{route}: its journal holds the write table", flush=True)
                if saved_as:
                    instance.starts.starting()
                    runner.save(instance, saved_as)
                    if not instance.start(saved_as):
                        raise SystemExit(f"the device saved as {saved_as} did not come up on "
                                         f"{FIRMWARE_OF.get(saved_as, saved_as)}")
                source = saved_as or target
        finally:
            emulator_harness.cleaned_up(print, instance.finish)


def stop_at(instance, run, marks: list, log: Path) -> None:
    """The run `run` stopped once it reaches `marks` (the runner's at_point):
    its computer killed, as the Beken suite's prep stops its run on the
    installer, the device left as the run left it. SystemExit where the run
    ends or goes past them first: the start is not what it is meant to be."""
    reached = runner.at_point(instance, marks, [], run, time.time())
    emulator_harness.answered("kill", instance.computer)
    run.wait(timeout=60)
    if reached != "reached":
        raise SystemExit(f"the run never reached {fault_points.describe(marks)}, where it is stopped: see {log}")


def serial_size(instance) -> int:
    """How long the device's serial output is now, 0 where there is none."""
    try:
        return (instance.state / "serial.log").stat().st_size
    except OSError:
        return 0


def serial_since(instance, at: int) -> bytes:
    """The device's serial output from `at` on, empty where there is none."""
    try:
        with open(instance.state / "serial.log", "rb") as serial:
            serial.seek(at)
            return serial.read()
    except OSError:
        return b""


# The installer's own network up, in its serial output (helper_core.c's
# own_network): where it could not join the home Wi-Fi.
OWN_NETWORK_UP = re.compile(rb"AP ready")


# -- the device ------------------------------------------------------------------
class Instance(check.Instance):
    """An emulated S20 as the check's (check.Instance), in this suite, on
    its one chip (CHIP), starting from any of FRESH or a saved start."""

    suite = THIS
    FRESH = FRESH

    def __init__(self, n: int, crew=None):
        super().__init__(n, crew)
        self.env[CHIP_SETTING] = str(CHIP)
        self.serial_from = 0   # where its serial output was as it last started (ready)

    def identity(self) -> flash.Identity:
        return flash.made_up(CHIP)

    def start(self, firmware: str, wait: float = runner.ONLINE_WITHIN) -> bool:
        """The device started and waited for on the firmware a start runs
        (FIRMWARE_OF: Sonoff's on `unprobed`, `sonoff2`, `unprobed2`; the
        installer on a stopped one), as a route's source names its start;
        a live start (LIVE) then made from it (make_live)."""
        if firmware in LIVE:
            return self.start(base_of(firmware), wait) and self.make_live(firmware)
        self.serial_from = serial_size(self)
        return super().start(FIRMWARE_OF.get(firmware, firmware), wait)

    def ready(self, firmware: str, wait: float = runner.ONLINE_WITHIN) -> bool:
        """As the runner's, but the installer is ready on its own network
        too (OWN_NETWORK_UP since this start): one by option A whose Sonoff
        firmware W1 wrote over can read no Wi-Fi from its settings, as a
        person's then raises its network, and the run finds it there."""
        if firmware != "installer":
            return super().ready(firmware, wait)
        deadline = time.monotonic() + wait
        while time.monotonic() < deadline:
            if self.answering() or OWN_NETWORK_UP.search(serial_since(self, self.serial_from)):
                return True
            time.sleep(3)
        return False

    def make_live(self, start: str) -> bool:
        """The live start `start` (LIVE) made from the device on the start it
        is made from: a run to Tasmota begun anew, given what LIVE gives it,
        its computer killed once it reaches LIVE's point, the installer
        running on. That run is none of the scenario's (before). Whether it
        got there."""
        _, given, marks = LIVE[start]
        log = self.state / f"{start}.log"
        run = self.tool("tasmota", log, new=True, more=given)
        reached = runner.at_point(self, marks, [], run, time.time())
        emulator_harness.answered("kill", self.computer)
        run.wait(timeout=60)
        self.before = {fault_verdicts.filed_as(path) for path in self.all_runs()}
        return reached == "reached"

    def reset(self, start: str) -> None:
        """As check.Instance's, a live start (LIVE) reset to the start it is
        made from, as each scenario on it begins (start then makes it)."""
        super().reset(base_of(start))

    def place(self, start: str, dry: bool = False) -> None:
        if start in self.FRESH:
            return
        if start not in STARTS:
            raise ValueError(f"no start {start} in the ESP8266 fault suite")
        if not dry:
            shutil.copytree(saved(start), self.state)


# -- Tasmota's own update given up -------------------------------------------------
# An update address of the person's, answered inside the emulator: what asks
# there is written down, and refused. Tasmota reads its address afresh for each
# of its tries, so an address put back while it still tries is fetched from,
# and what is there installed with no MD5 (seen in the emulator).
OWNERS_PORT = 8199
OWNERS_PATH = "/theirs/tasmota.bin.gz"
OWNERS_ASKED = "owners-update.log"
OWNERS_SERVER = """
import http.server, sys
class Asked(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        with open(sys.argv[2], "a") as asked:
            asked.write(self.path + "\\n")
        self.send_error(404)
    def log_message(self, *said):
        pass
http.server.HTTPServer(("", int(sys.argv[1])), Asked).serve_forever()
"""
PROBE = "/probe"
# How long after a run gave up it is watched for being asked: past Tasmota's
# tries, which end within own_update.FETCH_WITHIN where nothing answers.
OWNERS_WATCH = own_update.FETCH_WITHIN + 20.0
# How long Tasmota is asked for an answer: one just restarted, or still held.
ASKED_WITHIN = 120.0


def tasmota_says(instance, command: str) -> dict:
    """Tasmota's answer to `command`, {} where it gives none within ASKED_WITHIN."""
    def asked(_waited: float) -> dict | None:
        address = instance.lease()
        try:
            said = tasmota_device.Device(address, timeout=15.0).command(command) if address else None
        except (tasmota_device.DeviceError, OSError):
            return None
        return said if isinstance(said, dict) else None
    return wait_until(asked, ASKED_WITHIN, 5.0) or {}


def owners_asked(instance) -> list[str]:
    """What asked at the person's own update address (OWNERS_SERVER), in order."""
    try:
        return (instance.state / OWNERS_ASKED).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []


def owners_address(instance, notes: dict) -> str | None:
    """The device's Tasmota given an update address of the person's own,
    answered inside the emulator at its router's address, and seen to reach
    it: the address, or None where either did not happen (`not_applied`)."""
    router = f"{str(instance.lease() or '').rpartition('.')[0]}.1"
    runner.must(notes, "exec", "-d", instance.device, "python3", "-I", "-c", OWNERS_SERVER, str(OWNERS_PORT),
                f"/state/{OWNERS_ASKED}")
    time.sleep(2)
    url = f"http://{router}:{OWNERS_PORT}{OWNERS_PATH}"
    said = tasmota_says(instance, f"OtaUrl {url}")
    tasmota_says(instance, f"WebSend [{router}:{OWNERS_PORT}] {PROBE}")
    if said.get("OtaUrl") != url or not owners_asked(instance):
        runner.not_applied(notes, f"the person's own update address: {said}, asked there {owners_asked(instance)}")
        return None
    return url


def keep_from_computer(instance, notes: dict) -> None:
    """What the device sends this run's computer at the ports it is sent firmware from, dropped."""
    first, last = firewall.DELIVERY_PORTS[1], firewall.DELIVERY_PORTS[-1]
    done = runner.as_root(instance, f"iptables -I INPUT -p tcp -s {instance.lease()} -m multiport --dports "
                                    f"{firewall.DELIVERY_PORTS[0]},{first}:{last} -j DROP")
    if done.returncode:
        runner.not_applied(notes, f"the device kept from this computer: {done.stderr.strip()[-120:]}")


# How long after Tasmota is told to fetch from a computer it cannot reach the
# run is stopped: into its tries, which go on for a minute and a half.
TRYING = 10.0


def own_update_scenario(instance, sc: dict, target: str, log: Path, notes: dict) -> dict:
    """Tasmota's own update given up (GIVEN_UP): spoilt every time it is
    sent, or the device kept from this computer, the run left to give up or
    stopped with Ctrl-C twice while Tasmota still tries. The run must stop
    (FAIL-NOT-STOPPED), Tasmota answering as before and its update address the
    one it had, never asked for anything meanwhile (FAIL-OTA-URL): one put back
    before Tasmota was restarted is fetched from. On a device on Tasmota,
    that address is one of the person's own that writes down what asks
    (owners_address); lite, which the run itself wrote, begins with official
    Tasmota's (sonoff.OFFICIAL_OTA_URL, seen). Then the tool run again as a person would, nothing in its
    way, converts it (a plain FAIL)."""
    owners = None
    if start_of(sc["route"]) == "tasmota":
        owners = owners_address(instance, notes)
        if owners is None:
            return dict(verdict="NOT-FIRED", runs=0)
    asked_before = len(owners_asked(instance))
    spoilt = sc["arg"] == "spoilt"
    since = time.time()
    run = instance.tool(target, log, new=True,
                        more=("--simulate-bad-image", f"{sc['step']}:{runner.SPOILT_PAST_LIMIT}") if spoilt else ())
    began = {"event": "began", "step": sc["step"]}
    if not spoilt and runner.at_point(instance, [began], [], run, since) == "reached":
        keep_from_computer(instance, notes)
    if sc["arg"] == STOPPED_TRYING and runner.at_point(
            instance, [began, {"event": "phase", "phase": "serving"}], [], run, since) == "reached":
        time.sleep(TRYING)
        runner.inject(instance, "cancel", "new", notes)
    runner.finish(run, instance)
    # Stopped, it had been told to fetch it (served), and is not counted as never having come.
    notes["given_up"] = (served(instance, sc["step"]) if sc["arg"] == STOPPED_TRYING else
                         own_updates(instance, sc["step"], "refused" if spoilt else "never_fetched"))
    if runner.converted(log):
        return dict(verdict="FAIL-NOT-STOPPED", runs=1)
    if notes.get("not_applied") or not notes["given_up"]:
        return dict(verdict="NOT-FIRED", runs=1)
    if owners:
        time.sleep(OWNERS_WATCH)
    notes["ota_url"] = tasmota_says(instance, "OtaUrl").get("OtaUrl")
    notes["asked_there"] = owners_asked(instance)[asked_before:]
    if notes["ota_url"] != (owners or sonoff.OFFICIAL_OTA_URL) or notes["asked_there"]:
        return dict(verdict="FAIL-OTA-URL", runs=1)
    runs = 1
    while not runner.converted(log) and runs <= runner.RECOVERY_RUNS:
        runner.recover(instance, target, notes)
        runner.finish(instance.tool(target, log), instance)
        runs += 1
    return dict(verdict="PASS" if runner.converted(log) else "FAIL", runs=runs)


# -- a power cut after a commit ---------------------------------------------------
# The installer restarting into what was just written, in its serial output
# (helper_core.c's restart_handler).
INSTALLER_RESTARTS = re.compile(rb"autoflash_bridge: Restarting (?:on|into) ")


def cut_before_start(serial: bytes) -> bool:
    """Whether the device first lost its power in `serial` once the installer
    had said it was restarting (the last time before it, whatever into) and
    before anything started: STARTED, or eboot's `~ld`, said as it hands over
    to an app, which says other lines before its name. (Where an app cannot
    start eboot says it too, so to `bricked` it is no start.)"""
    lost = POWER_LOST.search(serial)
    restarts = list(INSTALLER_RESTARTS.finditer(serial, 0, lost.start())) if lost else []
    if not restarts:
        return False
    between = serial[restarts[-1].end():lost.start()]
    return b"~ld" not in between and not STARTED.search(between)


def after_commit_scenario(instance, sc: dict, target: str, log: Path, notes: dict) -> dict:
    """A deviceoff, as the runner tries any (step_scenario), but for a cut
    after a commit (AFTER_COMMIT) come once its step was over: W1 and I1 are
    done some 0.13 s after the restart's event, sooner than a power cut takes
    hold, while the installer takes 1.5 s to restart. What the cut is for is
    the new firmware not started yet, which the device's serial output tells:
    where it shows so (cut_before_start), the cut counts, and the notes say it
    (`landed`). Else it stays MISTIMED. A cut that came within its step is
    judged by the step alone."""
    outcome = runner.step_scenario(instance, sc, target, log, notes)
    if (outcome["verdict"] != "MISTIMED" or sc["at"] not in AFTER_COMMIT.get(sc["route"], {}).get(sc["step"], ())
            or not cut_before_start(serial_since(instance, instance.serial_from))):
        return outcome
    del notes["mistimed"]
    notes["landed"] = "after its step's end, but before what the installer restarted into had started"
    return dict(outcome, verdict=runner.untried(instance, sc, notes, outcome["runs"]) or "PASS")


# The scenarios of this suite's own, by fault (the runner's run_scenario).
OWN_SCENARIOS = {OWN_UPDATE: own_update_scenario, "deviceoff": after_commit_scenario}


# -- what a converted device must end on ------------------------------------------
BUILT_HERE = ("esphome",)
# The device's TLS handshakes with its stub are noted, not judged: the Beken
# suite's margin is its firmware's 20 s, and what an ESP8266's firmware allows
# is not known (the Espressif suite's, too, gives none).
HANDSHAKES_JUDGED = False


def latest(firmware: str) -> str | None:
    return routes.published_version(STATS_DEVICE, firmware)


def release_of(instance, firmware: str) -> str | None:
    """The release of this project's ESPHome the device runs, as its API says;
    None where it does not answer as this project's."""
    for _ in range(3):
        address = instance.lease()
        if address and firmware == "esphome":
            info = esphome_api.api_device_info(address)
            if info:
                return str(info["project_version"]) if info["project_name"] == STATS_DEVICE.esphome_project else None
        time.sleep(5)
    return None


def spoilt_firmware(instance, target: str, sc: dict) -> str | None:
    """Why the Tasmota a converted device runs is not the pinned one byte for
    byte, or cannot be told, by its flash: one spoilt may run all the same
    (seen, sent through Tasmota's upload page, which checks none of its
    bytes: a packet of tasmota.bin.gz changed, one byte of the app wrong for
    it, and every other check passed). Or, of a packet changed in what
    Tasmota fetched as its own update (`sc`, corrupt at own_update.STEPS),
    that it refused no send: an installer with a byte wrong may start too,
    and nothing of it is left to look at. None otherwise, or for any other
    firmware, whose bytes the installer hashes as it writes them."""
    if (sc["fault"] == "corrupt" and sc["step"] in own_update.STEPS
            and sc["step"] not in STILL_ON.get(sc["route"], set()) and not own_updates(instance, sc["step"], "refused")):
        return "Tasmota refused no send of the image a packet was changed in"
    if target != "tasmota":
        return None
    app = tasmota_release.tasmota_pin(tasmota.CHIP)["files"]["app"]
    flash_bytes = flash_now(instance)
    if not flash_bytes:
        return f"its flash could not be read, to hold it to the pinned {app['name']}"
    if hashlib.sha256(flash_bytes[:app["size"]]).hexdigest() == app["sha256"]:
        return None
    return f"the first {app['size']} bytes of its flash are not the pinned {app['name']}"


meter_demand = check.meter_demand
identity_problem = check.identity_problem
board_inputs = check.board_inputs
inputs_problem = check.inputs_problem
copy_problem = check.copy_problem
CHECK_WAYS = check.CHECK_WAYS


# -- report ----------------------------------------------------------------------
def window_report() -> list[str]:
    """Each brick window's cuts, with each verdict, and the verdicts of the
    write before it and after: a cut in the window that converted says the
    window is smaller than the table says."""
    found = fault_verdicts.latest(RESULTS)
    lines = []
    for window, what in WINDOWS.items():
        lines.append(f"{window}: {what}")
        for route in ROUTE_WRITES:
            ordered = [(step, key, part) for step, key, part in route_parts(route)
                       if sequence_routes()[key] == route and part.kinds]
            for index, (step, _, part) in enumerate(ordered):
                if part.window != window:
                    continue
                for kind in part.kinds:
                    i = f"{route}:{step}{part.name}@{kind}:deviceoff-5"
                    lines.append(f"  {found.get(i, {}).get('verdict', '-'):15} {i} "
                                 f"(0x{part.span[0]:06x}-0x{part.span[1]:06x}, {part.span[1] - part.span[0]} bytes)")
                for neighbour in (ordered[index - 1] if index else None,
                                  ordered[index + 1] if index + 1 < len(ordered) else None):
                    if neighbour and neighbour[2].window != window:
                        for kind in neighbour[2].kinds:
                            i = f"{route}:{neighbour[0]}{neighbour[2].name}@{kind}:deviceoff-5"
                            lines.append(f"    beside it {found.get(i, {}).get('verdict', '-'):15} {i}")
    return lines


def report(suite=None) -> None:
    """The runner's report of `suite` (this one's), then each brick window's (window_report)."""
    runner.report(suite or THIS)
    for line in window_report():
        print(line)


# -- the gate --------------------------------------------------------------------
def gate_run(kind: kinds.Kind) -> fault_gate.Run:
    """How this suite is asked for the gate device `kind`: the S20 by
    default, any other ESP8266 kind by its key (check.suite_device)."""
    return (), ({} if kind is DEVICE else {DEVICE_SETTING: kind.key})


# The S20 is gated in the emulator only: no ESP8266 kind is ready, a device the
# tool converts for people (devices/status.json), and the gate's test holds a
# family with none to kinds of its own (tests/repo/test_fault_gate.py). The
# family's other kinds are the same chip, so no sample.
GATE = fault_gate.Declared(family=DEVICE.family, wide=DEVICE, run=gate_run)
NAMED_LISTS: dict[str, list[str]] = {}


def suite_roots() -> list[Path]:
    """This suite's folders here, and those kept from other machines."""
    return [EMU, *scenario_times.kept(EMU.parent, EMU.name)]


def migrate() -> list[str]:
    return []


def main(argv: list[str]) -> int:
    return runner.main(argv, THIS)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
