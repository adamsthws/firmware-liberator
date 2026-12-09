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
                                        converted by the tool from a fresh test flash, and
                                        each other route run once with no fault; every
                                        run's flash journal held to the write table
                                        (walk), stopping where it is stale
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
the fault at a point of the step under test, then the tool run again as a
person would until the device is converted or RECOVERY_RUNS runs fail. The
routes are ROUTES; the faults are the Beken suite's core, timing, handling,
network, token, disk, own-network, bad-image and end-of-run check ones, at
the ESP8266's steps.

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
(AFTER_COMMIT).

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
import json
import os
import re
import shutil
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))

from tools.autoflash import esphome as esphome_api, helper_protocol, kinds, plans, records, run_record  # noqa: E402
from tools.autoflash.routes import esp8266 as routes  # noqa: E402
from tools.autoflash.routes.esp8266 import esphome, helper, images, sonoff, tasmota  # noqa: E402
from tools.autoflash.routes.espressif import images as espressif_images  # noqa: E402
from tools.beken.emulator import fault_suite as runner  # noqa: E402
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
# (--simulate-bad-image STEP): Sonoff's updater's digest at B2, and the
# installer's checked blocks at W1, I1 and R1. Not X3: ESPHome on an ESP8266
# takes a spoilt installer, checking only the upload's MD5 and first byte
# (devices/sonoff-s20/research.md); bytes spoilt in transit are corrupt-once's.
# Not L2 or W2: what Tasmota checks of an upload there is not known yet
# (fw-liberator-tem).
BAD_IMAGE_STEPS = {"B2", *helper.SPOILT_WRITES}
# A double's second fault comes as its step's data moves again after the
# first (the runner's second_cut, fault_points.moving_again); at a step that
# moves none (STILL_STEPS, STILL_ON), as the step goes on to this, by
# (route, step, arg). F4, as the Espressif suite's: the template sent by
# commands, after its settings' reset (the step's events, seen). L1 on an
# unprobed route, after a power cut: Sonoff's firmware back, the installer
# sent again (seen: "firmware" moved at L1, its first never left the device
# on the installer).
AGAIN_AT = {("sonoff>tasmota", "F4", "deviceoff-1"): {"event": "phase", "phase": "template", "by": "commands"},
            ("sonoff>tasmota", "F4", "outage-30"): {"event": "phase", "phase": "template", "by": "commands"},
            **{(route, "L1", "deviceoff-1"): {"moved": 0, "what": "firmware"}
               for route in ("unprobed>tasmota", "unprobed>esphome")}}
# Where a readdress (the router giving the device another address once the
# step is done, which it takes as it next asks) cannot come, and why.
READDRESS_NOT_AT = {("sonoff>tasmota", "F4"): "F4 is the route's last step: only the end-of-run check's commands "
                                              "follow it, Tasmota running on, which asks its router nothing (seen: "
                                              "the pool changed as F4 ended, no DHCP request after, NOT-FIRED)"}
# The doubles at a still step with no second moment, left out, and why.
DOUBLE_NOT_AT = {
    ("sonoff>tasmota", "W2", "deviceoff-1"): "W2 there only waits for the full Tasmota W1 wrote to answer: a first "
                                             "fault leaves nothing of the step to go on for a second to land in",
    ("sonoff>tasmota", "W2", "outage-30"): "as its deviceoff-1",
    **{(route, "L1", "outage-30"): "L1 there only asks the installer where it runs and keeps the run's record, "
                                   "as it ends (seen: the record 4 ms before its end): an outage leaves the "
                                   "installer as it was, nothing for a second to land in"
       for route in ("unprobed>tasmota", "unprobed>esphome")},
}
# Scenarios that cannot pass yet, each for its issue's reason, left out until
# it is fixed, which puts them back, by id.
BEKENSIM_REJOIN = ("fw-liberator-f41: in the emulator, a Tasmota or ESPHome joined and running never joins the "
                   "Wi-Fi again once the access point was off (a device restarting through the outage does)")
NOT_YET = {
    **{f"sonoff>{firmware}:end:outage-{seconds}": BEKENSIM_REJOIN
       for firmware in ("tasmota", "esphome") for seconds in (30, 120)},
    "sonoff>tasmota:F4:outage-5": BEKENSIM_REJOIN,
    "tasmota>sonoff:L2:corrupt-once": "fw-liberator-0cj: Tasmota on an ESP8266 takes an upload spoilt on its way, "
                                      "checking no digest of it, and eboot copies it",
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


def middle(start: int, end: int) -> int:
    """One sector of a span, its middle one: where a cut of a multi-sector part is."""
    return start + (end - start) // SECTOR // 2 * SECTOR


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


def link_parts(name: str, link: images.Link, end: int, wifi: bool = True, pin: bool = False) -> list[Part]:
    """A move of the installer to `link` (helper.link_plan): its Wi-Fi
    sector - `wifi`: cut, as it is written; else left as it is, the same
    (the helper writes only what is not right yet) - then where `pin` the
    helper's pin of its own link before writing over what is not its own
    (pin_parts), its first sector cleared, its body, and its first sector,
    the commit."""
    plan = helper.link_plan(name, link, end, wifi_sector(), "", LAYOUT)
    parts = plan_parts(plan, {"wifi": ("during",) if wifi else (), "erase": ("erased",), name: ("during",),
                              f"{name}_head": ("erased", "during")},
                       {f"{name}_head": ("erased", "during")},
                       {"wifi": "wifi", "erase": "clear", name: "link-body", f"{name}_head": "link-head"},
                       optional=() if wifi else ("wifi",))
    return [parts[0], *(pin_parts(name, f"{name}-erase", parameters=False) if pin else []), *parts[1:]]


def start_parts(name: str, parameters: bool = True) -> list[Part]:
    """A boot parameter made live (helper.link_start_plan, and
    sonoff.sonoff_start_plan's alike): the copy the flag does not name -
    `parameters`: cut, as it is written; else the same as the parameter
    already, and left - then the flag, its first word last, the commit.
    Which copy is read off the device's flash as the cut is armed
    (fault_points.chosen_cut)."""
    plan = helper.link_start_plan(name, b"\xff" * 3 * SECTOR, b"\xff" * SECTOR, "", LAYOUT)
    copy, flag = plan_parts(plan, {"parameters": ("during",) if parameters else (),
                                   "parameter_flag": ("erased", "during", "last")},
                            {"parameter_flag": ("erased", "last")},
                            {"parameters": "parameters", "parameter_flag": "flag"},
                            optional=() if parameters else ("parameters",))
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
                             event=event))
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
    (esp8266_tasmota.upload_span, esphome.update_span): no address typed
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

    def restore(stock: int, keep: tuple[int, int]) -> list[Part]:
        """The backup back over everything but `keep` (sonoff.restore_plan): its
        ranges each a write, only the first - Sonoff's app - cut, half way."""
        parts = plan_parts(sonoff.restore_plan(bytes(backup), keep, stock, "", LAYOUT),
                           {"erase": ("erased",), "sonoff_head": ("erased", "during")},
                           {"sonoff_head": ("erased", "during")},
                           {"erase": "clear", "backup": "backup", "sonoff_head": "app-head"},
                           optional=("backup",))
        first = next(index for index, part in enumerate(parts) if part.name == "sonoff-backup")
        parts[first] = dataclasses.replace(parts[first], kinds=("during",), optional=False)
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
        "lite-stage": ("W2", [staged(esp8266_tasmota.upload_span(pins["lite"]["size"], pins["update"]["size"])),
                              *eboot_copy(0, padded(pins["app"]["size"]))]),
        # I1: ESPHome from the high link, or from user2.
        "esphome-from-high": ("I1", i1(high.at)),
        "esphome-from-user2": ("I1", i1(LAYOUT.user2)),
        # L2: Tasmota stages the installer, which eboot copies in from 0x0;
        # X3: ESPHome stages it compressed, eboot copying it in from its app's sector.
        "tasmota-stage": ("L2", [staged(esp8266_tasmota.upload_span(pins["app"]["size"], len(upload))),
                                 *eboot_copy(0, padded(len(upload)))]),
        "esphome-stage": ("X3", [staged(esphome.update_span(LAYOUT.size, len(gzip.compress(upload, 9)))),
                                 *eboot_copy(SECTOR, padded(len(upload)))]),
        # R1 in two stages (Sonoff's firmware in user1, the installer there
        # under eboot): the installer to user2, its Wi-Fi cleared as it last
        # restarted, and boot.bin back; then the backup and its parameter.
        "back-user2-under-eboot": ("R1", [*link_parts("user2", user2, user2_end), *start_parts("user2"),
                                          *boot_bin_parts(sonoff.boot_bin_plan(bytes(backup), "", LAYOUT))]),
        "back-sonoff-user1": ("R1", [*restore(esp8266_boot.USER1, (LAYOUT.user2, user2_end)),
                                     *start_parts("sonoff")]),
        # R1 in one stage (Sonoff's firmware in user2, the installer in user1
        # under eboot): the backup, its parameter, boot.bin last.
        "back-sonoff-user2": ("R1", [*restore(LAYOUT.user2, under_eboot), *start_parts("sonoff"),
                                     *boot_bin_parts(sonoff.boot_bin_plan(bytes(backup), "", LAYOUT))]),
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
}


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
    for key, route in sequence_routes().items():
        step, parts = table[key]
        for part in parts:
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
# restart begins (the restart's own event), as any timed cut.
AFTER_COMMIT = {"sonoff>tasmota": {"L1": ("user1-restart", "high-restart"), "W1": ("tasmota-restart",)},
                "sonoff>esphome": {"I1": ("esphome-restart",)},
                "tasmota>sonoff": {"R1": ("user2-restart", "sonoff-restart")}}


def switch_offered(route: str, step: str) -> bool:
    """Whether a cancel-switch at `step` of `route` can convert (OTHER)."""
    source = route.split(">")[0]
    return fault_verdicts.switch_offered(routes, route, step, OTHER, FIRMWARE_OF.get(source, source))


def sid(route: str, step: str, fault: str, arg, at=40) -> str:
    return runner.sid(route, step, fault, arg, at)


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
        for step in [step for step in steps if step in BAD_IMAGE_STEPS]:
            found.append(dict(id=sid(route, step, "badimage", "once"), route=route, step=step, fault="badimage",
                              arg="once", at=40))
        for step, events in AFTER_COMMIT.get(route, {}).items():
            for event in events:
                found.append(dict(id=sid(route, f"{step}@{event}", "deviceoff", 5), route=route, step=step,
                                  fault="deviceoff", arg=5, at=event))
    found += fault_points.end_check_scenarios(DEVICE.family, sid, quick, QUICK_OUTAGES)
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
    return [sc for sc in found if sc["id"] not in NOT_YET]


def part_of(sc: dict) -> tuple[str, Part]:
    """A write cut's sequence and part."""
    found = next(write for write in writes() if write["route"] == sc["route"] and write["step"] == sc["step"]
                 and write["part"] == sc["part"])
    return found["sequence"], next(part for part in sequences()[found["sequence"]][1] if part.name == sc["part"])


def point(route: str, step: str, at, fault: str | None = None) -> tuple[list, list]:
    """Where a fault at `at` of `step` on `route` lands: (marks, unless), as
    the Beken suite's point - the steps still on the route (STILL_STEPS,
    STILL_ON) as they begin - and an after-commit cut (`at` an event) as
    that event comes in the step."""
    if step == fault_points.END_CHECK_STEP:
        return fault_points.end_check()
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


def cut_address(part: Part, kind: str, flash_bytes: bytes) -> int | None:
    """Where a cut of `kind` at `part` is: a part's first byte for an erase,
    and for `last` (its first bytes, written last); else half way into its
    middle sector, or its first byte where the part is one short program
    (the SDK's flag word). The run's record is in the place not holding the
    latest as its step begins, read off `flash_bytes`; a parameter copy is
    None here, chosen as the cut is armed, at its first byte (cut_of)."""
    start, end = part.span
    if part.cls == "parameters":
        return None
    if part.cls == "record" and len(flash_bytes) == LAYOUT.size:
        latest = run_record.latest(flash_bytes[images.RECORD_AT:images.RECORD_AT + run_record.SIZE])
        start = images.RECORD_AT + (0 if latest is None else (latest[0] + 1) % run_record.PLACES * SECTOR)
        end = start + SECTOR
    if kind in ("erased", "last") or part.cls == "flag" and part.event is None:
        return start
    return middle(start, end) + SECTOR // 2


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
    flag then (fault_points.chosen_cut): the one it does not name."""
    sequence, part = part_of(sc)
    kind = sc["at"]
    change = "erase" if kind == "erased" else "program"
    address = cut_address(part, kind, flash_now(instance))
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
STARTED = re.compile(rb"2nd boot version|jump to run|SDK ver|\[app:|Tasmota|autoflash_bridge")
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
    return None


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
# The firmware a start runs, where its name is not that.
FIRMWARE_OF = {"unprobed": "sonoff", "sonoff2": "sonoff", "unprobed2": "sonoff", "tasmota2": "tasmota"}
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
    """What is wrong of the write table (route_parts) by the journal of a
    fault-free run of `route`: each change must be of the part being
    written, or of the next in the table's order (past those that may not
    come: Part.optional) - the next, where it erases a sector the part being
    written has erased already, as a part written again is another write -
    or of what the firmware the device runs then writes of its own
    (OWN_WRITES); and every part that is not optional must have been
    written. The first change that is none of these is named, with where
    the walk was: the table is stale there. Empty where it holds."""
    expected = route_parts(route)
    source, target = route.split(">")
    own = [span for firmware in ("installer", FIRMWARE_OF.get(source, source), target)
           for span in OWN_WRITES.get(firmware, ())]
    at, seen, erased, problems = -1, set(), set(), []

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
            seen.add(at)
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
        if change == "erase":
            erased.add(address)
    for index, (step, _, part) in enumerate(expected):
        if index not in seen and not part.optional and not problems:
            problems.append(f"{step} {part.name} (0x{part.span[0]:06x}-0x{part.span[1]:06x}) never written: "
                            "the table lists a write the run does not make")
    return problems


def journal_of(route: str) -> Path:
    """Where prep keeps a route's fault-free run's journal."""
    return OUT / "journals" / f"{route.replace('>', '-')}.journal"


def walk_problem(route: str) -> str | None:
    """Why `route`'s kept journal (journal_of) does not hold the write table now, else None."""
    try:
        text = journal_of(route).read_text(encoding="utf-8")
    except OSError:
        return f"no fault-free journal of {route} kept: prep runs one"
    problems = walk(route, text)
    return f"{route}'s write table is stale: {problems[0]}" if problems else None


# -- starts ----------------------------------------------------------------------
# The devices fresh from Sonoff's firmware each scenario builds anew (its test
# flash, esp8266-emu.sh flash's options): Sonoff's app in user1 or user2, under
# a boot.bin the probe was or was not run on.
FRESH = {"sonoff": (), "unprobed": ("--unprobed",), "sonoff2": ("--user2",), "unprobed2": ("--user2", "--unprobed")}
STARTS = {"tasmota": "prep", "esphome": "prep", "tasmota2": "prep"}
# What prep runs for each saved start: chains, each from a fresh device taken
# by the tool to each target in turn, saved as a start where named; every run
# with no fault, its journal kept and walked. The routes no start needs (from
# unprobed, unprobed2) are run beside the start whose firmware they end on.
PREP = {
    "tasmota": (("sonoff", (("tasmota", "tasmota"), ("sonoff", None))),
                ("unprobed", (("tasmota", None),)), ("unprobed2", (("tasmota", None),))),
    "esphome": (("sonoff", (("esphome", "esphome"), ("sonoff", None))), ("unprobed", (("esphome", None),))),
    "tasmota2": (("sonoff2", (("tasmota", "tasmota2"), ("sonoff", None))),),
}


def chain_routes(start: str) -> list[str]:
    """The routes prep runs for `start`."""
    found = []
    for fresh, steps in PREP[start]:
        source = fresh
        for target, saved_as in steps:
            found.append(f"{source}>{target}")
            source = saved_as or target
    return found


def start_of(route: str) -> str:
    return route.split(">")[0]


def saved(start: str) -> Path:
    return SAVED / saved_starts.name(start, STATS_DEVICE, flash.otp_mac(CHIP))


def whose() -> str:
    return saved_starts.device(STATS_DEVICE, flash.otp_mac(CHIP))


def recipe_of(start: str) -> object:
    """What a saved device was made with (saved_starts.write_recipe): the
    pinned Tasmota, this checkout's ESPHome, the installer's pin, the Sonoff
    release and the slot its app is in."""
    pin = images.published(LAYOUT)
    return {"tasmota": latest("tasmota"), "esphome": latest("esphome"), "bridge": pin.version,
            "sonoff": flash.release(STATS_DEVICE).version, "slot": "user2" if start.endswith("2") else "user1"}


def start_problem(start: str) -> str | None:
    """Why the saved device `start` is not ready as this checkout makes it:
    its recipe (saved_starts.recipe_problem), or its prep's runs' journals
    no longer held by the write table (walk_problem)."""
    return saved_starts.recipe_problem(saved(start), recipe_of(start)) or next(
        (why for route in chain_routes(start) if (why := walk_problem(route))), None)


def walked_by(route: str) -> str | None:
    """The saved start whose prep runs `route` and walks its journal (chain_routes)."""
    return next((start for start in PREP if route in chain_routes(start)), None)


def needed_starts(todo: list[dict]) -> dict[str, str]:
    """The saved starts the scenarios of `todo` begin from, and for each
    write cut (one with a `part`) the one whose prep walks its route
    (walked_by): a cut from a fresh device needs no saved start, but its
    table is held to its route's journal all the same (start_problem)."""
    wanted = {start_of(sc["route"]) for sc in todo} & set(STARTS)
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


def prep(first: int = 1, slot=emulator_cap.holding, crew=None, only: set[str] | None = None) -> None:
    """The saved starts of `only` (every one without), made on instance
    `first` as PREP says, each run with no fault and its flash journal kept
    (journal_of) and walked against the write table (walk): one it does not
    hold stops prep, naming the change. Held and stopped as the Beken
    suite's prep is."""
    crew = crew or runner.prep_crew()
    instance = Instance(emulator_cap.take(DEVICE.family, first)[0], crew)
    wanted = [start for start in PREP if only is None or start in only]
    OUT.mkdir(parents=True, exist_ok=True)
    journal_of("x>y").parent.mkdir(parents=True, exist_ok=True)
    with runner.making_lock(THIS), slot(DEVICE.family, [instance.n], DEVICE.chip), crew.guard():
        try:
            for start in wanted:
                for fresh, steps in PREP[start]:
                    instance.reset(fresh)
                    if not instance.start("sonoff"):
                        raise SystemExit(f"the device on {fresh} did not come online")
                    source = fresh
                    for target, saved_as in steps:
                        route = f"{source}>{target}"
                        log = OUT / f"prep-{route.replace('>', '-')}.log"
                        journal = instance.state / "flash.journal"
                        before = journal.stat().st_size if journal.exists() else 0
                        instance.before = {fault_verdicts.filed_as(path) for path in instance.all_runs()}
                        instance.tool(target, log, new=True).wait(timeout=RUN_LIMIT)
                        if not runner.converted(log):
                            raise SystemExit(f"the run of {route} did not convert the device with no fault: see {log}")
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
                            instance.start(target)
                        source = saved_as or target
        finally:
            emulator_harness.cleaned_up(print, instance.finish)


# -- the device ------------------------------------------------------------------
class Instance(check.Instance):
    """An emulated S20 as the check's (check.Instance), in this suite, on
    its one chip (CHIP), starting from any of FRESH or a saved start."""

    suite = THIS
    FRESH = FRESH

    def __init__(self, n: int, crew=None):
        super().__init__(n, crew)
        self.env[CHIP_SETTING] = str(CHIP)

    def mac(self) -> str | None:
        return flash.otp_mac(CHIP)

    def start(self, firmware: str, wait: float = runner.ONLINE_WITHIN) -> bool:
        """The device started and waited for on the firmware a start runs
        (FIRMWARE_OF: Sonoff's on `unprobed`, `sonoff2`, `unprobed2`), as a
        route's source names its start."""
        return super().start(FIRMWARE_OF.get(firmware, firmware), wait)

    def place(self, start: str, dry: bool = False) -> None:
        if start in self.FRESH:
            return
        if start not in STARTS:
            raise ValueError(f"no start {start} in the ESP8266 fault suite")
        if not dry:
            shutil.copytree(saved(start), self.state)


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
