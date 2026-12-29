#!/usr/bin/env python3
"""The fault suite: every direction, every step that writes to or waits on the
device, every fault - on emulators side by side, on one machine or several
(docs/testing.md).

    fault_suite.py --device MAC prep        the starting devices (needs the cloud)
    fault_suite.py --device MAC starts [FILE]
                                          the starting devices FILE's scenarios begin from
                                          (every scenario's without), those not made, made
                                          with other firmware, or no longer trusting the
                                          stub's CA made now, by prep and prep-update;
                                          --again makes them all anew, --check only says
                                          what is not ready
    fault_suite.py list                   every scenario, and whether it needs the cloud
    fault_suite.py list quick             those of a routine run (QUICK_OUTAGES)
    fault_suite.py [--kind KEY] list gate [small]
                                          those the parity gate runs (tools/repo/fault_gate.py):
                                          the S60's a routine run's and a cover of the rest, a
                                          classic ESP32's a cover of its every scenario; small,
                                          a cover of every scenario of any
    fault_suite.py spread [quick] --devices MAC MAC ... [--times-from DIR ...]
                                          each device's list, written here as
                                          <its results folder>.txt, every scenario
                                          the devices share (share_key) in one alone,
                                          by how long each took here and in each DIR
    fault_suite.py --device MAC batch [FILE] [--no-prep]
                                          the scenarios in FILE (one id a line; every
                                          scenario without), skipping those passed,
                                          and those its skip.txt names as it runs; the
                                          starting devices they begin from made first
                                          where not ready (`starts`), unless --no-prep,
                                          which refuses, naming the command that makes them
    fault_suite.py report                 the latest result of each
    fault_suite.py status [PATH ...] [--ids FILE]
                                          where a batch has got to, from results files (one a
                                          machine): verdicts, those not passed, and how many are
                                          left, with about how long (tools/repo/fault_status.py)
    fault_suite.py found                  what each fault and length has found, in the
                                          results here and kept (tools/repo/fault_yield.py)

Add --stub-cloud to prep/batch to run against a local eWeLink stub per emulator
(emu.sh --stub-cloud): fully offline, no cloud lock, every scenario in parallel
on AUTOFLASH_EMU_STUB_WORKERS emulators (three, or as many as the computer's
cores hold: cpu_load.EMULATOR_CORES). Without it the real cloud is used and
the cloud scenarios take turns, as below. --first-instance N (default 1) numbers
a batch's emulators from N, and prep's and prep-update's from N too, as the
attended suite's and the Beken suite's (emulator_instances.add_first_instance): one asked to start on an instance already running refuses
(tools/repo/emulator_instances.py).

Each scenario: a conversion from a saved device; at a point of the step under
test, found by what the run and the device say - a share of the step's data
moved (40%, or 10% and 90% at the riskiest steps), or what marks a moment in
a step that moves none (NAMED_POINTS, point; tools/repo/fault_points.py) - the
fault; then the tool run again, as a person would - switching the device off
and on, or joining its own network, where the run says to - until the device
is converted, or four runs fail. A point that never came in its step is
NOT-REACHED, and one that took hold only once its step was over MISTIMED
(note_landed; NOT_HELD says which are not held so, and why), as is a cut in one
of the helper's writes that landed elsewhere than its point, by the device's
serial output, or a changed packet found only then. Every scenario also checks that
the run left no firewall rule and no helper behind, and that the converting
run's report says its end-of-run checks passed (FAIL-CHECKS if not:
tools/repo/fault_verdicts.py), and that each run of this checkout's tool left
one line a stage on its screen, none of a try that failed (FAIL-SCREEN if not).
And readouts (readout_scenarios, go_readout): of a device fresh from Sonoff's
firmware, faulted in the read and as Sonoff's firmware is put back, until a
whole readout.tar is kept and the device is back on Sonoff's; of a device on
Tasmota, which must read its first stage alone; and of every device in an account
(readout_all_scenarios, go_readout_all), on the stub, each sent to the API's
own code (in a container beside the emulator) and judged by what it
answered and kept.

How many at once, from the environment:
    AUTOFLASH_EMU_CLOUD_WORKERS     emulators for the scenarios that need eWeLink (from
                                    instance 1); each run and its device use the cloud only
                                    in its turn, and are side by side otherwise. Six
                                    unless set, or as many as the computer's cores hold
                                    (cpu_load.EMULATOR_CORES)
    AUTOFLASH_EMU_CLOUD_MOST        try up to this many, one more at a time while they
                                    pass
    AUTOFLASH_EMU_CLOUD_BACK_OFF=1  start at AUTOFLASH_EMU_CLOUD_WORKERS and drop one at a
                                    time whenever two of the last four fail
    AUTOFLASH_EMU_CLOUD_PAUSE_UP=1  start at AUTOFLASH_EMU_CLOUD_COOL_DOWN and add 5 s
                                    whenever two of the last four fail with the cloud to
                                    blame
    AUTOFLASH_EMU_CLOUD_COOL_DOWN   seconds between two devices' turns at the cloud (5)
    AUTOFLASH_EMU_ANY_WORKERS       emulators for the rest, after those
    AUTOFLASH_EMU_CONNECTION_LOG    seconds between looks at every device's connections,
                                    logged to connections.log on the real cloud (2; 0 for
                                    none)
    AUTOFLASH_EMU_MOST_WORKERS      start up to this many of those instead, of which the
                                    number in <AUTOFLASH_EMU_SUITE_DIR>/workers take
                                    scenarios when that file is there: a batch scaled
                                    while it runs
    AUTOFLASH_EMU_NO_CLOUD=1        a machine whose devices never reach the internet: only
                                    the scenarios that do not need it
    AUTOFLASH_EMU_SUITE_DIR         where results go (captures/emulation/suite; with
                                    --stub-cloud, captures/emulation/suite-stub)

Results: results.jsonl, and a folder per scenario, laid out as the Beken suite's
(fault_verdicts.scenario_folder): its log, each run's log, events and recording,
the device's serial output, and what a failure leaves (its run records, in
evidence/); a scenario run again keeps its earlier attempts' beside them,
numbered (logs/<scenario>.1 the first). A fault that never happened is
NOT-FIRED, not a pass; NO-INTERNET when it never happened because this computer
could not reach eWeLink, which says nothing of the tool or the device, and is run
again. Each row's notes say how short of memory the computer
was; a failure while it was starved prints "memory-starved", as the device's
connections can then fail with nothing wrong.
"""
import contextlib
import functools
import hashlib
import heapq
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO))
from tools.autoflash import esphome_ota, kinds, motor, output, records  # noqa: E402
from tools.autoflash.output import CTRL_C_LOGGED  # noqa: E402
from tools.autoflash.report import SONOFF_IDENTITY  # noqa: E402
from tools.repo import batch_workers, cpu_load, disk_space, emulator_cap, emulator_harness, emulator_instances, emulator_stats, emulator_stops, fault_gate, fault_points, fault_status, fault_verdicts, fault_yield, own_build, process_group, prune_captures, saved_starts, scenario_times  # noqa: E402
from tools.repo.earlier_attempts import keep_earlier  # noqa: E402
from tools.ewelink.stub_cloud.accounts import ACCOUNTS  # noqa: E402
from tools.repo.memory_pressure import LOW_MEMORY_KB, MemoryWatch, memory_now  # noqa: E402
from tools.espressif import app_desc, chips, layouts  # noqa: E402
from tools.espressif.emulator.patch_stock import holds_rsa_ca, trusts  # noqa: E402
from tools.espressif.tasmota_release import OFFICIAL_TASMOTA_VERSION  # noqa: E402
from tools.autoflash.routes import espressif as espressif_routes  # noqa: E402
from tools.autoflash.routes.espressif import images as espressif_images  # noqa: E402
from tools.autoflash.routes.espressif import identity as espressif_identity  # noqa: E402
from tools.autoflash.routes.espressif.helper import EARLIER_RUN  # noqa: E402
EMU = REPO / "captures/emulation"
OUT = Path(os.environ.get("AUTOFLASH_EMU_SUITE_DIR", EMU / "suite"))
RESULTS = OUT / "results.jsonl"
LOGS = OUT / "logs"
# The most of a scenario's serial output kept beside its logs: an emulator that
# runs for hours writes megabytes, and a failure is read from its end.
SERIAL_KEPT = 300_000
# A machine whose devices never get a turn at the cloud.
NO_CLOUD = os.environ.get("AUTOFLASH_EMU_NO_CLOUD") == "1"


def cloud_workers():
    """How many emulators take the scenarios that need eWeLink: six, as their
    turns at eWeLink come one at a time and 8 went no faster, and
    no more than the computer's cores hold (cpu_load.EMULATOR_CORES), or they
    fail falsely. A computer whose memory is mostly taken holds fewer
    (docs/testing.md)."""
    default = 0 if NO_CLOUD else cpu_load.emulators_at_once(DEVICE.chip, 6)
    return int(os.environ.get("AUTOFLASH_EMU_CLOUD_WORKERS", default))


def stub_workers():
    """How many emulators a --stub-cloud batch runs its scenarios on: three,
    or as many as the computer's cores hold (cpu_load.EMULATOR_CORES)."""
    default = cpu_load.emulators_at_once(DEVICE.chip, 3)
    return int(os.environ.get("AUTOFLASH_EMU_STUB_WORKERS", os.environ.get("AUTOFLASH_EMU_ANY_WORKERS", default)))


# Each emulator serves its own local eWeLink stub (emu.sh --stub-cloud): the
# devices never share a cloud, so nothing is serialised and every scenario can run
# in parallel. Set by --stub-cloud; see docs/cloud-stub.md.
STUB_CLOUD = os.environ.get("AUTOFLASH_EMU_STUB_CLOUD") == "1"
# The first emulator instance this run uses (--first-instance).
FIRST = 1


def saved(name):
    """A saved starting device's name: the device's own, by its kind and MAC
    (saved_starts.name), as the Beken suite's are. A stub run's
    are kept apart from the real cloud's: their flash is the other kind
    (emu.sh), so each would be refused, or replaced, by a batch of the other."""
    return saved_starts.name(f"stub-{name}" if STUB_CLOUD else name, DEVICE, MAC)


# The routes whose start `prep-update` makes (prep_update): the rest are made by `prep`.
UPDATE_ROUTES = {"update>tasmota", "update>esphome"}
# The starts a fault takes whatever its route (the go_* of Scenario that name
# one), where the route does not say: a converted device of the firmware it
# acts on.
FAULT_STARTS = {"lostapp": "suite-tasmota", "notemplate": "suite-tasmota",
                "safemode": "suite-esphome", "ownbuild": "suite-esphome"}


def start_makers():
    """Every saved starting device of the device's routes, as prep and
    prep-update name it before saved() keys it, with the command that makes
    it: a route's own, and the ones past the cloud (AFTER_CLOUD)."""
    makers = {AFTER_CLOUD[route][0]: "prep" for route in AFTER_CLOUD}
    makers.update({route_of[0]: "prep-update" if route in UPDATE_ROUTES else "prep"
                   for route, route_of in ROUTES.items()})
    return makers


def start_of(sc):
    """The saved start a scenario begins from, as the names of ROUTES and
    AFTER_CLOUD give it: None where it begins from Sonoff's firmware fresh, or
    from an earlier release's own tree (legacy), which no start holds. Follows
    Scenario.go_watched."""
    route, step, fault = sc["route"], sc["step"], sc["fault"]
    if route == READOUT_ALL or fault == "legacy" or step == "C2" or sc.get("at") in fault_points.SETTINGS_POINTS:
        return None
    if is_readout(route):
        return ROUTES["tasmota>sonoff"][0] if route == "tasmota>readout" else None
    if fault in FAULT_STARTS:
        return FAULT_STARTS[fault]
    if fault == "bootloop" and route in AFTER_CLOUD:
        return AFTER_CLOUD[route][0]
    return saved_after_cloud(route, step) or ROUTES[route][0]


# The routes whose saved start is a copy of another route's, made on this computer and through no cloud: the
# one with no backup (no_backup_start) and the update's Tasmota one (prep_update).
COPIED_ROUTES = {"nobackup>sonoff": "tasmota>sonoff", "update>tasmota": "tasmota>sonoff"}


def start_sources():
    """Which saved start each is made from (their names in the suite): the one past
    D5 from the stock one it carries on (prep), the one with no backup and the
    update's Tasmota one from the one converted to Tasmota (no_backup_start,
    prep_update). One made from another is made again where that is."""
    sources = {AFTER_CLOUD[route][0]: ROUTES[route][0] for route in AFTER_CLOUD}
    for route, source in COPIED_ROUTES.items():
        if route in ROUTES:
            sources[ROUTES[route][0]] = ROUTES[source][0]
    return sources


def copied_starts():
    """The saved starts copied here from another (COPIED_ROUTES), which reach no cloud as they are made."""
    return {ROUTES[route][0] for route in COPIED_ROUTES if route in ROUTES}


def needed_starts(todo):
    """The saved starting devices the scenarios of `todo` begin from, and every
    one they are made from (start_sources), each with the command that makes it
    (start_makers)."""
    makers, sources = start_makers(), start_sources()
    wanted = {start_of(sc) for sc in todo} - {None}
    while more := {sources[start] for start in wanted if start in sources} - wanted:
        wanted |= more
    return {start: makers[start] for start in sorted(wanted)}


MAC = None  # --device: the backed-up device the emulators run copies of
NET = "192.168.60"   # the emulator's home Wi-Fi (container/bin/wifi-root)
# The device's address there as it starts (wifi-root): a readdress moves it,
# so where it is now is the suite's address() or device_addresses().
DEVICE_IP = f"{NET}.50"
# What the emulator's router (wifi-root, as root) keeps: its DHCP log and
# leases, where the device is to be given next, this computer's gateway on the
# device's own network.
ROUTER = "/run/autoflash-emu-root"
# An MQTT host for a device set up by its owner (notemplate): nobody's (RFC 5737).
NOTEMPLATE_MQTT_HOST = "192.0.2.10"
APP0_OFFSET = 0xE0000  # Tasmota's own firmware, on its layout (tools/espressif/tasmota_release.py)
DEVICE_CMD = "/opt/autoflash-emu/bin/device"
# What a run of the tool beside the scenario's - a second window's, a sign-in
# again - needs to reach the stub, as unattended-test.sh gives the run itself:
# without the stub's OpenSSL settings its certificate is not trusted.
STUB_ENV = {"AUTOFLASH_EWELINK_API_BASE": "https://apia.autoflash-stub.test",
            "SSL_CERT_FILE": "/run/autoflash-emu/stub-ca-bundle.pem", "OPENSSL_CONF": "/stub-cloud/openssl.cnf"}
MAX_RUNS = 4
# What unattended-test.sh says as it gives up on an emulator whose container is
# up but not ready, the tool never run (Scenario.never_started).
NOT_READY = "The emulator did not start within"
# What stands of a scenario though the tool of a later run of it never started:
# a device left unable to start, and what the tool itself did wrong in the runs
# before, as they show. Any other failure the run lost may have caused.
SHOWN = frozenset({"BRICK", "EXPECTED-BRICK", "FAIL-UNEXPECTED", "FAIL-NOT-STOPPED", "FAIL-WROTE-FIRST", "FAIL-NOT-REFUSED",
                   "FAIL-NOT-REVIVED", "FAIL-ASKED-AGAIN", "FAIL-BACKUP-RESTARTED", "FAIL-ASKED-FIRMWARE",
                   "FAIL-SENT-UNWANTED", "FAIL-NOT-STORED", "FAIL-TAKEN-FOR-CONVERSION"})
RUN_LIMIT = 3600   # seconds one run of the tool may take (a scenario's, a prep's); its group is then stopped
TOOL = "tools/autoflash/cli.py"
HELPERS = ("serve_tasmota_ota.py",)
# What a run's log says where the suite follows a run by its words - its
# turns at the cloud, and a release that writes no events - as the tool words
# it: a unit test holds each to the tool's code.
SAID = {# Matched whatever its capitals: a release before 3.0.0 began it "Sending".
        "installer_again": "sending the installer again",
        "switch_now": "No answer from the device: switch it off and on - it is safe now"}
# Where the own-network faults act (fault_points marks): the helper's writes
# beginning, by its plan's first step's event (helper.phase), to each
# firmware; and the installer given the Wi-Fi on its own network, once this
# computer has joined it as asked, and found on the home network after
# (installer.give_installer_wifi).
WRITES_BEGIN = {"esphome": [{"any": [{"event": "phase", "phase": "esphome-identity"},
                                     {"event": "phase", "phase": "esphome-erase"}]}],
                "tasmota": [{"any": [{"event": "phase", "phase": "tasmota-identity"},
                                     {"event": "phase", "phase": "tasmota-safeboot"}]}]}
GIVING_WIFI = [{"event": "phase", "phase": "give-wifi"}]
GIVEN_JOINED = [{"event": "phase", "phase": "given-joined"}]
# Where this computer goes back to the home network during the writes
# (ownnet-dropupload): once this much of them has gone.
DROPPED_AT = 30

# Each direction: the saved device it starts from, its target, and the steps that
# write to or wait on the device, in order. A fault lands at a point in its
# step, found by what the run and the device say (POINTS), never by how long a
# step usually takes.
ROUTES = {
    # The moves: the helper sent to the firmware the device runs - uploaded to
    # Tasmota's safeboot (L2), or sent to ESPHome as an update (X3) - which
    # then writes ESPHome's bootloader and the next firmware, as from Sonoff's.
    "tasmota>esphome": ("suite-tasmota", "esphome", ("L2", "D5", "I1", "I2")),
    "tasmota>sonoff": ("suite-tasmota", "sonoff", ("L2", "D5", "R1", "R2")),
    "esphome>tasmota": ("suite-esphome", "tasmota", ("X3", "D5", "S1", "F2", "F4", "H1")),
    "esphome>sonoff": ("suite-esphome", "sonoff", ("X3", "D5", "R1", "R2")),
    # The helper writes Tasmota's Safeboot, settings and layout from Sonoff's
    # firmware (S1), and Safeboot takes official Tasmota (F2): no Tasmota part way.
    "sonoff>tasmota": ("suite-stockC2-tasmota", "tasmota", ("C3", "C3fb", "D5", "S1", "F2", "F4", "H1")),
    # The helper writes ESPHome from Sonoff's firmware, no Tasmota part way.
    "sonoff>esphome": ("suite-stockC2-esphome", "esphome", ("C3", "C3fb", "D5", "I1", "I2")),
    # Back to Sonoff's firmware from the installer, a conversion to Tasmota
    # stopped once S1 wrote over Sonoff's settings (BACK_FROM): the helper
    # writes it back from the backup (helper.step_sonoff_back), from the
    # saved device past D5 the Tasmota route's scenarios start from.
    "installer>sonoff": ("suite-afterD5-tasmota", "sonoff", ("R1", "R2")),
    # Back to Sonoff with no backup on this computer: from a copy of the device on
    # Tasmota without one (prep), R1 putting Sonoff's firmware, fetched first,
    # together with the identity the device kept.
    "nobackup>sonoff": ("suite-tasmota-nobackup", "sonoff", ("R1", "R2")),
    # A device on the Tasmota release before this one, updated (prep_update).
    "update>tasmota": ("suite-tasmota-earlier", "tasmota", ("U5", "U6")),
    # A device on this project's ESPHome of an earlier release of the tool, updated (prep_update).
    "update>esphome": ("suite-esphome-earlier", "esphome", ("U1", "U2")),
}
# The release whose ESPHome update>esphome starts on: any before this checkout's.
EARLIER_RELEASE = "v2.3.0"
# A route's name says what its device starts on, but for these.
STARTS_ON = {"nobackup": "tasmota"}

# The releases legacy and update>esphome runs come from knew only the S60.
S60_ONLY_ROUTES = {"update>esphome"}
# Starts on the Tasmota release firmware.json pins before this one for the chip,
# which it has only once its pin has moved (update_firmware.py).
EARLIER_TASMOTA_ROUTES = {"update>tasmota"}
# Back to Sonoff's firmware with no backup on this computer, which the tool
# refuses before anything is written on a device whose identity only its
# backup holds (Kind.ais_sdk: sonoff.sonoff_without_backup), so R1 never comes.
NO_BACKUP_ROUTES = {"nobackup>sonoff"}


def device_kind(mac):
    """The kind of the device the emulators run copies of, by its record's
    product model; refused where that names none (saved_starts.device_kind).
    Of a public dump's test copy not made yet (public_dump.of_mac), the kind
    its recipe is for: it is made only when a run needs its files (own_copy)."""
    uncopied = copy_to_make(mac)
    return kinds.find(uncopied[0]) if uncopied else saved_starts.device_kind(mac)


def device_copy(mac):
    """Which other test copy of its kind the device is, by its record
    (public_dump.COPIES): "" for the kind's first, or any other device. Of
    a public dump's not made yet, by its recipe."""
    uncopied = copy_to_make(mac)
    return uncopied[1] if uncopied else str((records.read_device(mac) if mac else {}).get("test_copy") or "")


def copy_to_make(mac):
    """The (kind's key, copy) of the public dump's test copy `mac` is, where it
    is one and not made yet (public_dump.of_mac); else None."""
    from tools.espressif.emulator import public_dump
    found = public_dump.of_mac(mac) if mac else None
    return found if found and not (records.device_dir(mac) / records.DEVICE_FILE).exists() else None


def list_kind(key, parser):
    """The kind `list --kind KEY` is for: an Espressif kind that is ready."""
    kind = kinds.find(key)
    if kind is None or kind.family != "espressif" or kind not in kinds.READY:
        parser.error(f"--kind {key}: no ready Espressif kind of that key")
    return kind


def routes_for(kind):
    """ROUTES as `kind` takes them."""
    out = routes_out(kind)
    return {route: route_of for route, route_of in ROUTES.items() if route not in out}


def routes_out(kind):
    """The routes of ROUTES `kind` cannot take, each with why: a scenario of
    one would have no device to start from (prep_update), or the tool stops
    before its first step (NO_BACKUP_ROUTES), so every point of it would be
    NOT-REACHED."""
    out = {}
    if kind is not kinds.SONOFF_S60:
        out.update(dict.fromkeys(S60_ONLY_ROUTES, f"{EARLIER_RELEASE}, which it starts from, knew only the S60"))
    if not earlier_tasmota_pins(kind):
        out.update(dict.fromkeys(EARLIER_TASMOTA_ROUTES,
                                 f"firmware.json pins no Tasmota release before this one for the {kind.chip}"))
    if kind.ais_sdk:
        out.update(dict.fromkeys(NO_BACKUP_ROUTES, f"with no backup the tool stops before writing anything: "
                                                   f"{espressif_identity.AIS_SDK}"))
    return out


def earlier_tasmota_pins(kind):
    """The official Tasmota releases before this one firmware.json pins for
    `kind`'s chip, the latest first: none until its pin has moved."""
    espressif = json.loads((REPO / "artifacts/firmware.json").read_text(encoding="utf-8"))["espressif"]
    return espressif[kind.chip]["tasmota"].get("earlier", [])


DEVICE = kinds.SONOFF_S60  # --device's kind (main)
# Past D5, a stock route needs the cloud no more: it starts from a device
# saved just after that step (prep), so any machine can run it. Saved there,
# the device would start Sonoff's firmware, as one switched off and on then
# does (the helper makes it the next start, and D5's write leaves it so), and
# the step after would send the installer again through the cloud; so the
# saved device starts the helper (helper_started), as a run carrying on finds
# it, never switched off.
AFTER_CLOUD = {"sonoff>tasmota": ("suite-afterD5-tasmota", "D5"),
               "sonoff>esphome": ("suite-afterD5-esphome", "D5")}


def saved_after_cloud(route, step):
    """The saved device a scenario at `step` of `route` starts from, if one
    past the cloud (AFTER_CLOUD): every step after the one it was saved at."""
    if route not in AFTER_CLOUD:
        return None
    save, after = AFTER_CLOUD[route]
    steps, step = list(ROUTES[route][2]), STEP_OF.get(step, step)
    return save if step in steps and steps.index(step) > steps.index(after) else None


CLOUD_STEPS = {"C2", "C3", "C3fb"}
# C2 goes through eWeLink: from a fresh stock device.
C2_ROUTES = {"sonoff>tasmota": "tasmota", "sonoff>esphome": "esphome"}
OTHER = {"tasmota": "esphome", "esphome": "tasmota"}

# Where a step's work starts, if not at its own line. A run from a saved device
# finds it back on Sonoff's firmware at C3 (the emulator starting is the device
# switched on) and sends the installer again first: the backup itself starts at
# its own phase. C3fb is the fault in that finding and sending again, from
# C3's own start.
# F4rs is F4's reset: Tasmota's settings erased, the device's name and
# template put in at the save, and the restart. F4tp is the restart after F4's
# fallback sent the template itself (the reset's save did not take it): cut
# off before Tasmota saves, the device comes back without it.
# D5w, I1id, I1hd and I1sel are the helper's flash writes on the ESPHome route
# from Sonoff's firmware (HELPER_WRITES): the bootloader, the identity,
# ESPHome's first sector, written last of it (plans.app_steps), and the boot
# selection set to ESPHome; S1self, S1id, S1sb, S1nvs and S1tb on the Tasmota
# route: the helper's copy of itself into ota_1 (where Sonoff's firmware ran
# from ota_1, as on the S60's test copy), the identity, Safeboot, Tasmota's
# settings and its table; R1self, R1hc, R1app, R1rest, R1set, R1phy, R1fc,
# R1tb, R1hd and R1sel on the way back to Sonoff's firmware from the
# installer: the helper's move out of Sonoff's slot, the app's first sector
# cleared, the two halves of the rest of it (after R1rest, its last block),
# its settings, PHY data, a BASICR4's fctry and table at 0xC000, the app's
# first sector, written last, and the boot selection. Each starts at its plan
# step's own event (`<plan>-<what it writes>`, helper.phase).
# The tool says "device"; the releases legacy runs use, "plug": the words are
# how a run of one of those, which writes no events, is followed.
# The writes of a move from Tasmota onto Sonoff's layout, the helper in
# Tasmota's app0 (plans.onto_sonoff_layout), I1's to ESPHome and R1's back to
# Sonoff's firmware, by the event each begins with (helper.phase): in its
# first plan, named for its app, the identity (I1 alone: R1's is in Sonoff's
# settings), the app's first sector cleared and the first half of the rest;
# in its second, `<plan>_rest`, the second half; the settings from Tasmota's
# safeboot's first sector, the first write over Tasmota's boot selection; the
# rest of them, in front of it; PHY data (cleared for ESPHome, an erase);
# a BASICR4's fctry and its table at 0xC000 (R1 alone: ESPHome needs
# neither); the app's first sector, its boot selection and Sonoff's table,
# last and unsafe.
ONTO_SONOFF_POINTS = {"tid": "{app}-identity", "thc": "{app}-erase", "tap": "{app}-{app}",
                      "trs": "{plan}_rest-{app}", "tsf": "{plan}_rest-settings", "tfr": "{plan}_rest-settings_front",
                      "tph": "{plan}_rest-{phy}", "tfc": "{plan}_rest-fctry", "tot": "{plan}_rest-own_table",
                      "thd": "{plan}_rest-{app}_head", "tsel": "{plan}_rest-otadata", "ttb": "{plan}_rest-table"}
# Each step's plans' first name (`<plan>_rest` the second's), its app's blob,
# which names its first plan, and its PHY data's step.
ONTO_SONOFF_PLANS = {"I1": ("esphome", "esphome", "erase"), "R1": ("sonoff", "sonoff_app", "phy")}
# The onto-Sonoff points each step has, past those every layout has: I1's
# identity, where its device keeps one; R1's fctry and own table, on a layout
# with them.
ONTO_SONOFF_ONLY = {"tid": "I1", "tfc": "R1", "tot": "R1"}
ONTO_SONOFF = tuple(f"R1{point}" for point in ONTO_SONOFF_POINTS if ONTO_SONOFF_ONLY.get(point, "R1") == "R1")
STARTS = {"C3": r"Backing up the (?:plug|device)'s Sonoff firmware", "C3fb": r"\] C3  ",
          "F4rs": r"Settings reset to Tasmota's defaults", "F4tp": r"Template applied as",
          "D5w": r"Writing the bootloader, every block", "I1id": r"Writing ESPHome, every block",
          "I1sel": r"Writing ESPHome, every block", "S1self": r"the installer moves itself to the other",
          "S1id": r"Writing Tasmota's safeboot and layout, every block",
          "S1sb": r"Writing Tasmota's safeboot(?: and layout)?, every block",
          "S1nvs": r"Writing Tasmota's safeboot(?: and layout)?, every block",
          "S1tb": r"Writing Tasmota's safeboot and layout, every block",
          "S1uhc": r"Writing Tasmota's safeboot, every block", "S1uhd": r"Writing Tasmota's safeboot, every block",
          "T2": r"\] T2  ",
          "I1hd": r"Writing ESPHome, every block", "R1self": r"the installer moves itself to the other",
          **{step: r"Writing Sonoff's firmware" for step in ("R1hc", "R1app", "R1rest", "R1set", "R1phy", "R1fc",
                                                              "R1tb", "R1hd", "R1sel", *ONTO_SONOFF)},
          # I1's first plan says "ESPHome", its second "ESPHome and Sonoff's layout".
          **{f"I1{point}": r"Writing ESPHome(?: and Sonoff's layout)?, every block" for point in ONTO_SONOFF_POINTS}}
# F4's reset without the Berry driver: the name and template not put in.
NOHOOK_RESET = re.compile(r"Settings reset to Tasmota's defaults, keeping the Wi-Fi; the (?:plug|device)")
STEP_OF = {"C3fb": "C3", "F4rs": "F4", "F4tp": "F4",  # the tool's own name for a step
           **{f"{step}{point}": step for step in ("I1", "R1") for point in ONTO_SONOFF_POINTS},
           "D5w": "D5", "I1id": "I1", "I1hd": "I1", "I1sel": "I1", "S1self": "S1", "S1id": "S1", "S1sb": "S1",
           "S1nvs": "S1", "S1tb": "S1", "S1uhc": "S1", "S1uhd": "S1",
           **{step: "R1" for step in ("R1self", "R1hc", "R1app", "R1rest", "R1set", "R1phy", "R1fc", "R1tb", "R1hd",
                                      "R1sel")}}
# Where each of STARTS is, and of ENDS, in a run's events (output.EVENTS) -
# (event, its step or phase).
STARTS_AT = {"C3": ("phase", "backup"), "C3fb": ("began", "C3"), "F4rs": ("phase", "settings-reset"),
             "F4tp": ("phase", "template"),
             "D5w": ("phase", "bootloader-bootloader"), "I1id": ("phase", "esphome-identity"),
             "I1sel": ("phase", "esphome-otadata"), "S1self": ("phase", "s1-selfcopy"),
             "S1id": ("phase", "tasmota-identity"),
             "S1sb": ("phase", "tasmota-safeboot"), "S1nvs": ("phase", "tasmota-settings"),
             "S1tb": ("phase", "tasmota-table"), "I1hd": ("phase", "esphome-esphome_head"),
             # Tasmota's safeboot written again under the helper (plans.tasmota_under_helper).
             "S1uhc": ("phase", "tasmota-erase"), "S1uhd": ("phase", "tasmota-safeboot_head"),
             "R1self": ("phase", "r1-selfcopy"), "R1hc": ("phase", "sonoff_app-erase"),
             "R1app": ("phase", "sonoff_app-sonoff"), "R1rest": ("phase", "sonoff_rest-sonoff"),
             "R1set": ("phase", "sonoff_rest-settings"), "R1phy": ("phase", "sonoff_rest-phy"),
             "R1fc": ("phase", "sonoff_rest-fctry"), "R1tb": ("phase", "sonoff_rest-table"),
             "R1hd": ("phase", "sonoff_rest-sonoff_head"),
             # Sonoff's firmware in ota_0 is selected by clearing the selection.
             "R1sel": ("any", [("phase", "sonoff_rest-otadata"), ("phase", "sonoff_rest-erase")]),
             **{f"{step}{point}": ("phase", event.format(plan=plan, app=app, phy=phy))
                for step, (plan, app, phy) in ONTO_SONOFF_PLANS.items() for point, event in ONTO_SONOFF_POINTS.items()}}
# A power cut or a crash at each of the helper's writes (HELPER_WRITE_FAULTS),
# at points named by where in the write they land, as the helper says on its
# serial port (fault_points.where_cut): before it begins, during it (inside
# it, for the bootloader's and Tasmota's table's: a sector of either erased
# and the write not done, a moment no order of writes can make safe), and
# after it. The device must start the helper again (or ESPHome or Safeboot,
# once selected or its table written), and the run carry on; a cut inside
# the bootloader or the table must leave the device unable to start
# (EXPECTED-BRICK), and only a cut the flash shows landed there, and that was
# meant to, is judged so. A cut that landed elsewhere than its point is MISTIMED.
# Each route's, by what it writes.
HELPER_WRITES = {"sonoff>esphome": ("D5w", "I1id", "I1hd", "I1sel"),
                 "sonoff>tasmota": ("D5w", "S1self", "S1id", "S1sb", "S1nvs", "S1tb"),
                 "installer>sonoff": ("R1self", "R1hc", "R1app", "R1rest", "R1set", "R1phy", "R1fc", "R1tb", "R1hd",
                                      "R1sel"),
                 # The moves: from Tasmota onto Sonoff's layout (ONTO_SONOFF_POINTS);
                 # from ESPHome, the helper beside it, as from Sonoff's firmware.
                 # Not D5's: a device this tool converted has ESPHome's
                 # bootloader, and D5 writes nothing.
                 "tasmota>esphome": tuple(f"I1{point}" for point in ONTO_SONOFF_POINTS
                                          if ONTO_SONOFF_ONLY.get(point, "I1") == "I1"),
                 "tasmota>sonoff": ONTO_SONOFF,
                 "esphome>tasmota": ("S1self", "S1id", "S1sb", "S1nvs", "S1tb"),
                 "esphome>sonoff": ("R1hc", "R1app", "R1rest", "R1set", "R1phy", "R1fc", "R1tb", "R1hd", "R1sel")}
# Tasmota again on the helper a move from Tasmota left on Tasmota's table
# (plans.tasmota_under_helper) is reached on the way back to Sonoff's firmware
# when it cannot be put together (sonoff.put_back), once Sonoff's layout is
# begun over Tasmota's safeboot; with the safeboot still whole, the device is
# handed back to it instead (T2). Both are cut at each of their points
# (put_back_scenarios): the way back from Tasmota with no backup here
# (nobackup>sonoff) cut first at PUT_BACK_FROM, then run again with no Sonoff
# identity to be had (--simulate-no-identity), as on a computer whose account
# no longer lists the device. tasmota_under_helper's writes: the safeboot's
# first sector cleared (S1uhc), the rest of it (S1sb) and Tasmota's settings
# (S1nvs), as S1's, then that sector (S1uhd), after which its boot selection
# is cleared (S1uhd's "after"); T2's, as it begins and as the helper restarts
# into the safeboot, its boot selection cleared (T2's "handback").
PUT_BACK_FROM = {"handback": ("R1thc", "before"), "rewrite": ("R1tsf", "after")}
PUT_BACK_WRITES = ("S1uhc", "S1sb", "S1nvs", "S1uhd")
PUT_BACK_POINTS = (("T2", "start"), ("T2", "handback"))
PUT_BACK_FAULTS = (("deviceoff", 1), ("crash", 1))
HELPER_WRITE_STEPS = {step for steps in HELPER_WRITES.values() for step in steps} | set(PUT_BACK_WRITES)
# The helper's moves into its other slot: an upload, its end the helper's own line.
SELF_COPIES = {"S1self", "R1self"}
# Where the way back to Sonoff's firmware (installer>sonoff) begins: a
# conversion to Tasmota killed once S1 has written Tasmota's settings over
# Sonoff's (and, on a BASICR4, over its table at 0xC000), Sonoff's app no
# longer whole; the tool then run again to Sonoff's firmware (--new).
BACK_FROM = ("S1nvs", "after")


def sonoff_regions(backup, layout):
    """What of Sonoff's firmware the way back to it writes from its backup
    (plans.back_to_sonoff), as (name, start, end): its app whole, in the slot
    it ran from, its settings, PHY data, own partitions behind the app slots
    and its table where its firmware reads one elsewhere."""
    from tools.autoflash import plans
    at = layout.ota[plans.stock_slot(backup, layout)]
    found = [("app", at, at + plans.app_length(backup[at:at + layout.slot_size])),
             ("settings", layout.low, layout.otadata), ("phy", layout.phy, layout.phy + plans.SECTOR)]
    found += [(label, offset, offset + size) for label, offset, size in layout.after_slots]
    if layout.sonoff_table_at != layouts.TABLE_AT:
        found.append(("table", layout.sonoff_table_at, layout.sonoff_table_at + plans.SECTOR))
    return found


def record_first(events):
    """Whether D5's bootloader was written only by a try after the one whose
    record write failed: its plan's first event after D5 began twice."""
    began = 0
    for item in events:
        if item["event"] == "began" and item.get("step") == "D5":
            began += 1
        elif item["event"] == "phase" and str(item.get("phase", "")).startswith("bootloader-"):
            return began >= 2
    return False


# The helper's writes a route comes to and never makes, by (route, step), each
# with why: the device holds those bytes, and the tool, which asks before it
# sends, sends none. There is no moment during one, so none is planned (seen:
# every fault meant for one came in the next write); its points before and after
# it are the step's own events, and stay. Not so of a device an earlier release
# converted (LEGACY_STARTS), whose identity is written on both moves.
NEVER_MADE = {
    ("tasmota>esphome", "I1tid"): "the conversion before put the Sonoff identity there, and Tasmota left it",
    ("esphome>tasmota", "S1id"): "the conversion before put the Sonoff identity there, and ESPHome left it",
    ("esphome>sonoff", "R1phy"): "ESPHome's conversion left Sonoff's PHY data, and ESPHome wrote none of its own there",
    ("esphome>sonoff", "R1fc"): "a BASICR4's fctry is still as its backup has it, as its test copy shows",
    ("esphome>sonoff", "R1tb"): "ESPHome's conversion copied a BASICR4's table from 0xC000, and left it there",
    ("installer>sonoff", "R1fc"): "as esphome>sonoff's: Tasmota was never started",
    ("tasmota>sonoff", "R1tfc"): "as esphome>sonoff's, Tasmota having run",
    ("installer>sonoff", "R1rest"): "a conversion killed at BACK_FROM has not reached the second half of Sonoff's "
                                    "app, on a device whose app is long enough (rest_untouched)",
}


def rest_untouched():
    """Whether what S1 wrote by BACK_FROM ends short of the second half of
    Sonoff's app on the device under test: by the slot the app is in and its
    length, so by its test copy. Seen so on these. The S60's copy in ota_0 is
    written there (seen), the POW Elite's on 1.2.0 has a shorter app, and any
    other device's is taken to be written, its scenarios listed."""
    if DEVICE is kinds.SONOFF_S60:
        return helper_moves()
    return DEVICE is kinds.SONOFF_BASICR4 or (DEVICE is kinds.SONOFF_POW_ELITE and not device_copy(MAC))


def never_made(route, step):
    """Whether the helper's write `step` is one `route` never makes on the device
    under test (NEVER_MADE)."""
    return (route, step) in NEVER_MADE and (step != "R1rest" or rest_untouched())


def helper_write_applies(step):
    """Whether the helper's write `step` happens on the device under test: a
    move only where the helper moves (helper_moves); a BASICR4's fctry and
    table at 0xC000 only on a layout that has them."""
    layout = espressif_images.layout_of(DEVICE)
    if step in SELF_COPIES:
        return helper_moves()
    if step in ("I1id", "S1id", "I1tid"):
        return not DEVICE.ais_sdk   # its identity is kept in its backup alone (identity.AIS_SDK)
    if step in ("R1fc", "R1tfc"):
        return bool(layout.after_slots)
    if step in ("R1tb", "R1tot"):
        return layout.sonoff_table_at != layouts.TABLE_AT
    return True


def unsafe_write_region(step):
    """Where in the flash an unsafe write (UNSAFE_WRITES) goes, (at, length):
    read as its point comes and once the power is cut (cut_in_flash)."""
    if step in TABLE_WRITES:
        return layouts.TABLE_AT, layouts.SECTOR
    if step == "D5w":
        size = installs("esphome")["bootloader"]["size"]
        return chips.of(DEVICE.chip).bootloader_at, -(-size // layouts.SECTOR) * layouts.SECTOR
    return None


def cut_in_flash(step, first, cut):
    """Where a power cut in an unsafe write landed, by the flash itself, as
    it was when the write's point began (`first`) and once cut (`cut`):
    "before" it changed, "after" it holds the whole write - the table's
    first entry, written last (helper_core.c put_sector), or the bootloader
    firmware.json pins - and "inside" otherwise."""
    if cut == first:
        return "before"
    if step in TABLE_WRITES:
        return "after" if cut[:2] == TABLE_MAGIC else "inside"
    pinned = (REPO / installs("esphome")["bootloader"]["file"]).read_bytes()
    return "after" if cut[:len(pinned)] == pinned else "inside"


# A partition table's first entry begins so (ESP-IDF's ESP_PARTITION_MAGIC).
TABLE_MAGIC = b"\xaa\x50"
# The writes broken while they are under way: a cut inside one is the moment
# no order of writes can make safe.
TABLE_WRITES = {"S1tb", "I1ttb", "R1ttb"}
UNSAFE_WRITES = {"D5w", *TABLE_WRITES}
# The own-network faults: the helper's writes through its own network, joined
# unasked, then the run cut off as they begin or this computer back on the
# home network (cut, dropupload); and the installer given the Wi-Fi there by
# the run once asked to join it, the home network back (given).
OWNNET = ("cut", "dropupload", "given")
# And on the Tasmota route: the run cut off as the helper, its writes done
# through its own network, restarts into Safeboot, which cannot join the home
# network yet and raises its own under the installer's name: the run carried
# on must take it for S1 done (helper.on_tasmota_safeboot), not for an
# earlier release's Tasmota part way (restart).
OWNNET_TASMOTA = ("restart",)
RESTARTS = {"tasmota": [{"event": "phase", "phase": "tasmota-restart"}]}
HELPER_WRITE_FAULTS = (("before", "deviceoff", 1), ("during", "deviceoff", 1), ("after", "deviceoff", 1),
                       ("during", "crash", 1))


def erases(step):
    """Whether the helper's write `step` is a clearing, which the helper says
    nothing of on its serial port: the app's first sector on the way back
    (R1hc) and on a move onto Sonoff's layout (I1thc, R1thc), ESPHome's PHY
    data cleared there (I1tph), and the boot selection on the way back where
    Sonoff's firmware goes into ota_0, its helper never moving (R1sel). A cut in one is before it, as its
    event comes, or after, as the next comes: none during, nor held to where
    the serial output says it landed (landed)."""
    return step in ("R1hc", "I1thc", "R1thc", "I1tph", "S1uhc") or (step == "R1sel" and not helper_moves())


# The writes the table's follows at once (plans.onto_sonoff_layout's boot
# selection): a cut after one is a cut before the table's, its point the same
# event, and only there is it judged by the flash (cut_in_flash), a cut that
# came as the table's sector was erased a brick, not a failure. So none is
# made after them: the table's "before" is that cut.
BEFORE_THE_TABLE = {"I1tsel", "R1tsel"}


def helper_write_faults(step):
    """A helper write's faults (HELPER_WRITE_FAULTS): "inside" for "during" at
    an unsafe one (UNSAFE_WRITES); a clearing's before and after it alone
    (erases); none after one the table's write follows (BEFORE_THE_TABLE)."""
    faults = [fault for fault in HELPER_WRITE_FAULTS if not (step in BEFORE_THE_TABLE and fault[0] == "after")]
    if erases(step):
        return [(at, fault, arg) for at, fault, arg in faults if at != "during"]
    inside = step in UNSAFE_WRITES
    return [("inside" if inside and at == "during" else at, fault, arg) for at, fault, arg in faults]


# The backup cut off part way, early and late in C3: the router off long
# enough for the helper's tries at a range to run out and for it to raise its
# own network, which the run then reads on through. The backup must go on from
# the range it stopped at (its "backup-resumed" event), not from the start
# (backup_restarted, judged of every run).
BACKUP_CUTS = ((25, "outage", 120), (75, "outage", 120))


def backup_cut(events):
    """Whether a backup stopped part way, some ranges read, by the runs'
    events (installer.read_for_backup)."""
    return any(item["event"] == "phase" and item.get("phase") == "backup-stopped" and item.get("stopped_at")
               for item in events)


def backup_restarted(events):
    """Whether a backup that stopped part way was read again from its start."""
    return backup_cut(events) and not any(item["event"] == "phase" and item.get("phase") == "backup-resumed"
                                          for item in events)


# A move carried on elsewhere that must stop, asking (elsewhere_end).
ASKS = "asks"


def elsewhere_end(sc):
    """How a scenario carried on elsewhere must end: on its route's firmware,
    or, for a move to Sonoff's firmware of a device whose Sonoff firmware
    keeps its identity in records of its own (Kind.ais_sdk), which only its
    backup, left on the first computer, holds - as sonoff.put_back goes, in
    its order - back on ESPHome, restarted into it while it is still whole
    beside the installer (cut before R1 wrote over it), else stopped, asking
    (ASKS): the run never switches firmware for the person (ONLY_THERE):
    finish there, or choose here."""
    came_from, _, target = sc["route"].partition(">")
    if not (sc.get("then") == ELSEWHERE and target == "sonoff" and DEVICE.ais_sdk
            and came_from in ("esphome", "tasmota")):
        return target
    if came_from == "esphome" and STEP_OF.get(sc["step"], sc["step"]) == "D5":   # before R1 writes over it
        return "esphome"
    return ASKS


def asks_instead(sc):
    """Whether a move carried on elsewhere must stop, asking (elsewhere_end)."""
    return elsewhere_end(sc) == ASKS


# What the run carried on says as it stops, asking (asks_instead): words of
# sonoff.ONLY_THERE, as the screen wraps them, and the unattended run's stop.
ONLY_THERE = re.compile(r"\s+".join(map(re.escape, "only in its backup, on the computer that first converted it".split())))
UNATTENDED_STOP = "An unattended run cannot answer this"


def expected_backup_line(sc, read=False):
    """What the last run's report must say of the backup. A run that reads
    the device for one (`read`: its "backup" phase) once Sonoff's firmware is
    written over keeps only what is still the device's (installer.py,
    records.save_partial_backup), Partial: a move carried on here from
    another computer, or, where the suite took no backup, a run begun again
    (--new) from the installer, whose route reads one (C3). Otherwise none
    where the suite took none, else the backup taken before the fault."""
    nobackup = sc["route"].startswith("nobackup>")
    if sc.get("then") == ELSEWHERE or (nobackup and read):
        outcome = "partial"
    else:
        outcome = "not taken" if nobackup else "existing"
    return records.BACKUP_OUTCOMES[outcome][1]

# Readouts (cli.py readout, unattended, docs/readouts.md) of a device fresh from
# Sonoff's firmware. Their phases are no steps of the tool's: each starts and
# ends at what the run says. The faults where each matters most: in the read,
# 40% of it read; and in putting Sonoff's firmware back, as its Sonoff
# firmware starts (Kind.sonoff_started): the bridge restarting the device into it,
# or the person switching it off and on where the bridge will not.
BACK = r"Restarting it into its Sonoff firmware|Read\. Now put it back on its Sonoff firmware"
STARTS.update({"read": r"Reading the device's memory", "back": BACK})
ENDS = {"read": BACK, "back": r"It is back on its Sonoff firmware"}
STARTS_AT.update({"read": ("phase", "read"), "back": ("phase", "back")})
ENDS_AT = {"read": ("phase", "back"), "back": ("phase", "back-done")}
READOUT_FAULTS = [("read", "deviceoff", 1), ("read", "outage", 30), ("read", "crash", 1),
                  ("back", "deviceoff", 1), ("back", "outage", 30)]
# And in the read, as a conversion's step has them (step_faults; the fault
# suites try each kind in a readout too: tools/repo/fault_coverage.py): the
# tool's own handling of Ctrl-C (not at its countdown: a readout asks about a
# Ctrl-C at its next question, and one unattended asks none), a closed window
# and a second run; the computer asleep or off; a weak network, a changed
# packet, a full disk, two power cuts or outages running, the device raising
# its own network, and the eWeLink account signed in to again beside it. The
# read is where a readout writes to the device's network and this computer's
# disk most.
READOUT_MORE_FAULTS = [("read", "cancel", "continue"), ("read", "cancel", "new"), ("read", "ctrlc", "once"),
                       ("read", "ctrlc", "apart"), ("read", "hangup", "continue"),
                       ("read", "second", "run"), ("read", "sleep", 120), ("read", "pcoff", 30),
                       ("read", "weak", 60), ("read", "corrupt", "once"), ("read", "diskfull", "once"),
                       ("read", "double", "deviceoff-1"), ("read", "double", "outage-30"),
                       ("read", "fallback", 150), ("read", "token", "login"),
                       # The router giving the device another address once the read is
                       # done: it takes it as it restarts into Sonoff's firmware.
                       ("read", "readdress", "new")]
# A readout cut off mid-read, the bridge still running, and the tool run again
# before the device is switched off and on: to Sonoff's firmware, or the readout;
# and (elsewhere) to Sonoff's firmware with this computer's records of the
# device's runs gone, as on another computer. The bridge is the conversions'
# installer too, but only the readout's.
READOUT_THEN = ("sonoff", "readout", "sonoff-elsewhere")
# A conversion cut off at each step the helper runs, the tool crashed, then
# carried on with this computer's records of the device's runs taken away, as
# on another computer, as a readout's sonoff-elsewhere is (Scenario.elsewhere),
# and with no firmware given: the device's own record of its run says which
# (run_record.py). Past these steps the device runs the firmware it went to,
# which says what it is; the record is the helper's. S1self is the helper
# moving with its record (an ota_1 copy's; left out where the helper starts
# in ota_1 already, helper_moves). Brought as any crash, once 40% of its
# step's data has moved (point).
ELSEWHERE_STEPS = {"sonoff>esphome": ("C3", "D5", "I1"), "sonoff>tasmota": ("C3", "D5", "S1self", "S1"),
                   # A move, once the helper has answered and written its
                   # record: before then nothing of the move is on the device.
                   "tasmota>esphome": ("D5", "I1"), "tasmota>sonoff": ("D5", "R1"),
                   "esphome>tasmota": ("D5", "S1self", "S1"), "esphome>sonoff": ("D5", "R1")}
ELSEWHERE = "elsewhere"
READOUT = "readout.tar"
# A readout of every device in the account (cli.py readout --all), the device
# fresh from Sonoff's firmware among devices the stub lists beside it, none of
# them emulated (AUTOFLASH_EMU_STUB_OTHERS): each sent to the API Worker's own
# code (unattended-test.sh's, by default). The accounts, by name: two first-stage
# devices; three alike (product, model, version: of which the API keeps one
# from one sender) and one not; two whose first is in the API's ENOUGH, with the device; and
# seven, enough quick first stages to reach the API's two readouts a minute.
# Made up, as docs/cloud-stub.md asks.
READOUT_ALL = "sonoff>readout-all"


# The faults in the emulated device's read (READOUT_FAULTS), after the other
# devices' first stages: the run stops there, and is run again.
READOUT_ALL_FAULTS = [("read", "deviceoff", 1), ("read", "crash", 1)]
# Where the readout asks for the device to be switched off and on, and waits.
# The answers read off a run's report, in its log, each up to the gap after
# it, wherever it is (report.report_screen); its result as both suites read
# it (fault_verdicts.REPORT_RESULT). The labels before 3.0.0 too, for an
# earlier release's runs.
REPORT_BACKUP = re.compile(r"(?:Sonoff backup|\bBackup):\s+(\S.*?)(?:\s{2,}|$)", re.M)
REPORT_IDENTITY = re.compile(r"(?:Sonoff identity|\bIdentity):\s+(\S.*?)(?:\s{2,}|$)", re.M)
REPORT_UNFINISHED = re.compile(r"(?:Converted from|From):\s+Unfinished (?:conversion|run)")
# A conversion's stage begun, as a run says it: the installer sent through
# eWeLink (C2), or ESPHome's bootloader written by it (D5), which every
# conversion from Sonoff's firmware or the installer begins with.
CONVERSION_STAGE = re.compile(r"Stage \d+ - (?:{})".format("|".join(
    re.escape(title) for step, title, _ in (*espressif_routes.COMMON_STEPS, espressif_routes.HELPER_BOOTLOADER_STEP)
    if step in ("C2", "D5"))))
# A readout's ask to switch it off and on now, and advice to, from a readout as
# from a conversion: in the log of a release that writes no events (run_asks,
# advised_to_switch).
READOUT_SWITCH = re.compile(r"Switch it off for five seconds, then on")
SWITCH_ADVICE = re.compile(r"switch (the device|the device|it) off and on", re.IGNORECASE)

# Each length where it can lead somewhere the others do not: an
# outage of 5 s is within every timeout of the tool's (8 s and up) and takes
# the device off the Wi-Fi, so it covers 1 s; 15 s outlasts the 8-10 s ones but
# not the 15-20 s ones; 30 s and 120 s each found bugs of their own, 60 s none
# that 30 s or 120 s did not. A crash's rerun after 1 s finds the step still going,
# after 180 s finished and any fallback network up; after 60 s - finished, no
# fallback yet - is a place of its own only where there is one (FALLBACK_STEPS).
OUTAGES = (5, 15, 30, 120, 180)
# A routine run's outages (list quick): the shortest and the longest. The
# others found bugs these did not, so the run before a release has them all.
QUICK_OUTAGES = (OUTAGES[0], OUTAGES[-1])
CORE = ([("outage", s) for s in OUTAGES]
        + [("deviceoff", s) for s in (1, 5, 30, 180)]
        + [("crash", s) for s in (1, 180)]
        + [("cancel", "continue"), ("cancel", "new"), ("ctrlc", "once")])
NEW = [("hangup", "continue"), ("sleep", 600), ("weak", 60),
       ("pcoff", 30), ("pcoff", 120), ("corrupt", "once")]
# Steps that send nothing a changed packet could reach: R2 knows Sonoff's
# firmware by its LAN port taking a connection, and reads nothing over it, so
# corrupt-once there only ever came back NO-TRAFFIC. U2 (an ESPHome update)
# asks ESPHome its version in a packet or two, then waits a minute while it
# confirms itself; its one read, the calibration, comes after the fault's
# minute is over.
NOTHING_TO_CORRUPT = {"R2", "U2"}
# Where a firmware raises its own network when it loses the home one: the
# installer (C3, S1, and as it starts, sent from ESPHome or Tasmota at X3 and
# L2: after 45 s), and ESPHome (I2: after 1.5 to 2 minutes). There the person
# joins it before being asked, and the run must carry on by itself through it.
FALLBACK_STEPS = {"C3", "S1", "X3", "L2", "I2"}
# The steps whose image the device checks, and the tool can send spoilt
# (--simulate-bad-image, routes/espressif/images.py): ESPHome (I1) and Safeboot
# (S1), whose block the helper refuses and is sent again at once; on S1 the
# helper's copy of itself, where it moves first, which it refuses whole; the
# helper itself as a move sends it (X3, L2), which ESPHome's update or
# Tasmota's safeboot refuses whole (badimage-once), and official Tasmota
# sent to its safeboot (F2), which it refuses whole: the run sends either
# again itself (resend.until_taken; Tasmota's safeboot restarted first). As
# the Beken suite's, the image is spoilt in the first run, and at each of
# these that run sends it again itself and converts the device
# (FAIL-NOT-SENT-AGAIN where a second run was needed).
BAD_IMAGE_STEPS = {"S1", "I1", "X3", "L2", "F2"}
# Where an upload to Tasmota's safeboot cut off part way leaves the device
# answering as nothing, the run restarts it - asks the person to switch it
# off and on, as it does not answer (resend.Taker.restart) - and looks for it
# again: official Tasmota (F2) and the installer (L2). There the device is
# switched off part way and kept off through the run's wait for the answer
# and its look after, until the run asks (its "switch" event, now): then the
# person switches it on, as asked (fault_verdicts.Switching). Never asked
# within UNSEEN_OFF seconds, or by the run's end, it is switched on all the
# same, for the runs after. The run must ask, and convert the device itself
# (FAIL-NOT-REVIVED where it never asked, or a second run was needed).
REVIVE_STEPS = {"F2", "L2"}
UNSEEN_OFF = fault_verdicts.UNSEEN_OFF
# Faults just begun and nearly done at the riskiest steps - 10% and 90% of
# their data moved - and two in a row there: where a firmware is replaced
# (X3, L2: the helper sent over ESPHome's other slot, or Tasmota's app), or
# a layout or firmware written (S1, R1, F2, U5). F4 moves none: as it starts,
# and as it sends the template (NAMED_POINTS).
CRITICAL = {"F2", "F4", "R1", "S1", "U5", "X3", "L2"}
CRITICAL_POINTS = {"F4": ("start", "template")}
# The steps whose faults come as they begin, though they move data. D5 tells
# one share, all of it, as the bootloader's block is written, and is done
# 0.05 s later: a fault brought then came in the next step (seen). Its work,
# some 5 s of it - the helper found, the device's record written, the plan -
# is before that. But a crash carried on elsewhere (ELSEWHERE_STEPS) needs the
# record written, and a kill does land at 40%.
AS_IT_BEGINS = {"D5"}
# The tool's own handling - a second run refused, Ctrl-C twice apart or at its
# question - is the same at every step: tried at the riskiest, and where each
# firmware is first written from (C2, L2, X3). A 2-minute sleep, too, but also
# wherever a fallback network may come up during it.
OWN_HANDLING = [("second", "run"), ("ctrlc", "countdown"), ("ctrlc", "apart")]
OWN_HANDLING_STEPS = CRITICAL | {"C2"}
TIMING_FAULTS = [("deviceoff", 1), ("outage", 30), ("crash", 1)]
DOUBLE_FAULTS = [("double", "deviceoff-1"), ("double", "outage-30")]
# A double's second fault comes in the run under way as the step's data moves
# again after the first (second_cut, fault_points.moving_again); at a step
# that moves none, as the step goes on to this. F4, cut as Tasmota resets its
# settings: a cut before the save takes the hook (at_next_save) with it, and
# the tool then sends the template (tasmota.give_template), the second as it
# does. Not the template's "by save" phase, told only once it is seen in
# place, as F4 ends: a first cut after the save leaves nothing of F4 to cut.
AGAIN_AT = {"F4": {"event": "phase", "phase": "template", "by": "commands"}}
# Doubles with no second moment in their step, left out as READDRESS_NOT_AT's
# are, and why. An outage leaves the device on, so the save it restarts into
# keeps the hook: F4's work is done as the outage lasts, and once it is over
# the tool only reads that back (template_in_place, half a second of
# commands, seen) before F4 ends; it sends nothing for a second to cut.
DOUBLE_NOT_AT = {("F4", "outage-30"): "Tasmota takes its template at the save during the outage, and F4 only "
                                      "reads it back after"}
# And at those, the router giving the device another address once the step is
# done, as a home router may (wifi-root readdress; the Beken suite's
# readdress): the device takes it when it next starts, in a later step, and
# the tool must find it there by its MAC.
AFTER_STEP_FAULTS = [("readdress", "new")]
# The end-of-run check, after a route's last step: the network gone part way
# through it, the device answering its first ask and none of the next for a
# while (fault_points.end_check), which the check must wait out
# (report.answer_wait) and pass: fault_points.END_CHECK_ROUTES' and
# END_CHECK_FAULTS', as the Beken suite's.
END_CHECK_STEP = fault_points.END_CHECK_STEP
# Not where nothing after the step starts the device again, so it never asks
# for its new address (NOT-FIRED, always), and why.
READDRESS_NOT_AT = {"U5": "U6 after it only asks Tasmota its version",
                    "F4": "H1 after it reads the regions back, Tasmota running on - seen, the device asked its "
                          "router nothing after F4"}


# -- where each fault lands (tools/repo/fault_points.py) ------------------------
# A step's point: from where its work starts (STARTS_AT, else its "began"),
# `at`% of its data moved, as the run tells each transfer's share
# (output.MovedShare: the first transfer of the step to get there) - before
# the step is done (its "done", or ENDS_AT), or the point never came in it
# (NOT-REACHED). Steps, and parts of steps, that move no data are found by
# what marks them instead (NAMED_POINTS), each after the step's start.
# What took hold only once its step was over tried the next: every fault is
# held to its step by when it took hold (Scenario.hold, note_landed), but these,
# and why.
NOT_HELD = {
    "corrupt": "held by when its packet was found changed (fault_verdicts.note_corrupted)",
    "readdress": "after its step by design: the device takes its new address as it next asks",
    "nohook": "the run's own condition from its start, shown by what F4's reset said (NOHOOK_RESET)",
    **dict.fromkeys(("badimage", "recordfail"), "the run's own option, shown by its log"),
    **dict.fromkeys(("legacy", "lostapp", "notemplate", "bootloop", "safemode", "ownbuild"),
                    "how the device is before the run, made so by the suite"),
    "none": "no fault",
}
# The device's template taken, as Tasmota's serial output says it.
TASMOTA_TEMPLATE_TAKEN = r'RESULT = \{"Module":\{"0":'
NAMED_POINTS = {
    **{(step, "start"): [] for step in AS_IT_BEGINS},
    # Waits for a firmware to start and join, and checks of it: as they start.
    **{(step, 40): [] for step in ("H1", "I2", "R2", "U2", "U6")},
    # Tasmota set up: as it starts, at the reset of its settings, and as it is
    # sent its template.
    ("F4", "start"): [], ("F4", 40): [{"event": "phase", "phase": "settings-reset"}],
    ("F4", "template"): [{"event": "phase", "phase": "template"}],
    # F4's reset, as Tasmota's serial output says: its settings erased, the
    # device's name and template put in before the save, and the restart.
    ("F4rs", "erased"): [{"serial": r"CFG: Use defaults"}],
    ("F4rs", "named"): [{"serial": TASMOTA_TEMPLATE_TAKEN}],
    ("F4rs", "restarting"): [{"serial": r"APP: Restarting"}],
    # The restart after F4's fallback sent the template: as it is sent, once
    # Tasmota has taken it, and as it restarts to save it.
    ("F4tp", "sent"): [], ("F4tp", "taken"): [{"serial": TASMOTA_TEMPLATE_TAKEN}],
    ("F4tp", "restarting"): [{"serial": r"APP: Restarting"}],
    # A move from Tasmota handed back to its safeboot (PUT_BACK_POINTS): as
    # T2 begins, and as the helper restarts into the safeboot.
    ("T2", "start"): [], ("T2", "handback"): [{"event": "phase", "phase": "hand-back"}],
}
# Steps that move data only where there is something to move, and the event
# that says there is not: there each point is that moment.
MOVES_OR_NOT: dict[str, dict] = {}
# The helper's writes' points (HELPER_WRITES), by its serial output: its lines
# as each write begins, as a sector of the bootloader or the table is erased,
# and as a write is done (fault_points.HELPER_LINE). "after" is as the next
# plan step begins, or the step ends: after the last block of the write.
HELPER_POINTS = {"before": [], "during": [{"serial": r"autoflash_bridge: (?:writing|uploading) 0x"}],
                 "inside": [{"serial": r"autoflash_bridge: erased 0x"}]}


def event_mark(event, value):
    """An event mark (fault_points) for STARTS_AT's or ENDS_AT's (event, value),
    or ("any", [(event, value), ...]) for whichever comes first."""
    if event == "any":
        return {"any": [event_mark(*each) for each in value]}
    return {"event": event, ("step" if event in ("began", "done", "again") else "phase"): value}


def start_mark(step):
    return event_mark(*STARTS_AT.get(step, ("began", step)))


def end_mark(step):
    return event_mark(*ENDS_AT.get(step, ("done", STEP_OF.get(step, step))))


def point(step, at):
    """Where a fault at `at` of `step` lands: (marks, unless) for
    fault_points.Watch."""
    if step == END_CHECK_STEP:
        return fault_points.end_check()
    if at in fault_points.SETTINGS_POINTS:   # with its backup kept from before, C3 never comes to STARTS_AT's
        return fault_points.settings_point(step, at)
    start, end = start_mark(step), end_mark(step)
    if step in HELPER_WRITE_STEPS and (at in HELPER_POINTS or at == "after"):
        if at == "after":
            # The upload into the other slot says it is done; a plan step is
            # done as the next begins, or the step ends.
            after = ({"serial": r"autoflash_bridge: uploaded "} if step in SELF_COPIES
                     else {"any": [{"event": "phase"}, end]})
            return [start, after], []
        if (step, at) == ("D5w", "before"):
            # The bootloader's write follows its plan step's event by a
            # request or two, sooner than a cut can come: as D5 begins.
            return [{"event": "began", "step": "D5"}], [end]
        return [start, *HELPER_POINTS[at]], [end]
    if (step, at) == ("back", 40):
        # Sonoff's firmware put back after a readout: as it starts, as the
        # device's kind says it does (Kind.sonoff_started).
        return [start, {"serial": DEVICE.sonoff_started}], [end]
    if (step, at) in NAMED_POINTS:
        return [start, *NAMED_POINTS[(step, at)]], [end]
    if step in MOVES_OR_NOT:
        return [start, {"any": [{"moved": at}, MOVES_OR_NOT[step]]}], [end]
    return [start, {"moved": at}], [end]


def held_to(events, step, at):
    """What a fault at `at` of `step` is held to: its run's `events` from its
    point's own on (point), and the mark that ends it - the step's end, or for
    one before or in a write of the helper's the next write's event too. One
    after a write, whose point may be the step's end itself, comes before the
    next end told, or its run's."""
    for mark in point(step, at)[0]:
        if ("event" in mark or "any" in mark) and (told := fault_points.told(events, mark)) is not None:
            events = events[told + 1:]
    end = fault_points.settings_end(step, at) if at in fault_points.SETTINGS_POINTS else end_mark(step)
    if step in HELPER_WRITE_STEPS and at in HELPER_POINTS:
        end = {"any": [{"event": "phase"}, end]}
    return events, end


def fault_wait(arg):
    """How long a run that ended before its fault did waits for the fault: a
    device off for 180 s, its run finished, was asked for its template while off."""
    return max(120, arg + 60) if isinstance(arg, int) else 120


def sid(route, step, fault, arg, at=40):
    return f"{route}:{step}{'' if at == 40 else f'@{at}'}:{fault}-{arg}"


def step_faults(step, quick=False):
    """The one-moment faults tried at `step` (40% of the way through, or
    AS_IT_BEGINS); `quick`, a routine run's, the outages only at QUICK_OUTAGES."""
    faults = [f for f in CORE if not (quick and f[0] == "outage" and f[1] not in QUICK_OUTAGES)]
    if STEP_OF.get(step, step) in FALLBACK_STEPS or step == "C2":
        faults += [("crash", 60)]
    if step == "C3fb":
        return faults
    faults += [fault for fault in NEW if not (fault[0] == "corrupt" and step in NOTHING_TO_CORRUPT)]
    if step in OWN_HANDLING_STEPS:
        faults += OWN_HANDLING
    if step in OWN_HANDLING_STEPS or step in FALLBACK_STEPS:
        faults += [("sleep", 120)]
    return faults


def step_applies(step):
    """Whether `step` has a moment on the device under test for a fault to
    land in. U6 waits for the release U5 saw rejoin already, then checks
    Tasmota's meter, which it skips on a device whose meter Tasmota does not
    calibrate (tasmota.calibrate_tasmota_meter, Kind.calibrated_as_s60): seen
    on the BASICR4, U6 over as it began, and a fault "in" it landing on the
    run's report."""
    return step != "U6" or DEVICE.calibrated_as_s60


def scenarios(quick=False):
    """Every scenario; `quick`, a routine run's (step_faults, and
    fault_points.end_check_scenarios')."""
    for route, (_, _, steps) in ROUTES.items():
        for step in filter(step_applies, steps):
            switch = step != "C3fb" and fault_verdicts.switch_offered(espressif_routes, route, step, OTHER)
            faults = step_faults(step, quick) + ([("cancel", "switch")] if switch else [])
            if step == "D5" and "D5w" in HELPER_WRITES[route]:
                faults.remove(("deviceoff", 1))   # the bootloader's "before", as D5 begins too, judged by the flash
            at = "start" if step in AS_IT_BEGINS else 40
            for fault, arg in faults:
                yield dict(id=sid(route, step, fault, arg, at), route=route, step=step, fault=fault, arg=arg, at=at)
            if step in CRITICAL:
                for at in CRITICAL_POINTS.get(step, (10, 90)):
                    for fault, arg in TIMING_FAULTS:
                        yield dict(id=sid(route, step, fault, arg, at), route=route, step=step,
                                   fault=fault, arg=arg, at=at)
                doubles = [(fault, arg) for fault, arg in DOUBLE_FAULTS if (step, arg) not in DOUBLE_NOT_AT]
                for fault, arg in doubles + (AFTER_STEP_FAULTS if step not in READDRESS_NOT_AT else []):
                    yield dict(id=sid(route, step, fault, arg), route=route, step=step, fault=fault, arg=arg, at=40)
            if step == "C3":
                yield dict(id=sid(route, step, "diskfull", "once"), route=route, step=step,
                           fault="diskfull", arg="once", at=40)
            if step in FALLBACK_STEPS:
                yield dict(id=sid(route, step, "fallback", 150), route=route, step=step,
                           fault="fallback", arg=150, at=40)
            if step in BAD_IMAGE_STEPS:
                yield dict(id=sid(route, step, "badimage", "once"), route=route, step=step,
                           fault="badimage", arg="once", at=40)
            if step in REVIVE_STEPS:
                yield dict(id=sid(route, step, "deviceoff", UNSEEN_OFF), route=route, step=step,
                           fault="deviceoff", arg=UNSEEN_OFF, at=40)
    for route in C2_ROUTES:
        for fault, arg in step_faults("C2", quick) + [("cancel", "switch"), ("token", "login")]:
            yield dict(id=sid(route, "C2", fault, arg), route=route, step="C2", fault=fault, arg=arg, at=40)
    yield from fault_points.end_check_scenarios("espressif", sid, quick, QUICK_OUTAGES,
                                                DEVICE.has_relay and not (MAC and drives_motor()))
    yield from fault_points.settings_scenarios("espressif", sid, quick, QUICK_OUTAGES,
                                               bool(DEVICE.inching) and not (MAC and drives_motor()))
    yield from composite_scenarios()


def composite_scenarios():
    """Faults a moment in a step cannot make alone (docs/testing.md):

    ownnet-cut, ownnet-dropupload (at C3, OWNNET): the home network gone,
        so the helper's writes go through the installer's own network, joined
        unasked; then the run cut off as they begin, or this computer back on
        the home network during them. ownnet-given: the home network gone
        until the run asks for the installer's own network to be joined; there
        the run gives the installer the Wi-Fi, which it must join, and the run
        carry on over it (FAIL-NOT-JOINED if it never joined, NOT-FIRED if never given it).
    seven-times (F4): the device switched off and on 7 times, which
        erases a Tasmota's settings.
    nohook-run (F4): Tasmota will not take F4's name and template at the save.
    nohook-cut (F4tp): that, and the device switched off for a second as F4
        sends the template itself, once Tasmota has taken it, and as it
        restarts to save it (NAMED_POINTS).
    F4rs: a power cut or crash at F4's reset: its settings erased, the name
        and template put in, restarting (NAMED_POINTS).
    legacy-v1.2.0, legacy-v2.0.2 (LEGACY_STARTS): a device that release
        (legacy_tree) converted, then taken on by this checkout's tool, over
        the same captures, as a person updating their checkout would - its
        bundle and pins that release's. A run such a release left part way
        is not carried on (source.EARLIER_PART_WAY).
    blips-3, lossy-phase (BLIP_STEPS): two 3 s outages, at 10% and 90% of
        the helper's plan's data, or one packet in ten lost from 10% to its
        end: converted with no step tried again, or FAIL-RETRIED.
    lostapp-factory: a converted device's Tasmota written over by an ESPHome
        factory image uploaded through Tasmota's page (go_lostapp), then the
        tool, to Tasmota, ESPHome or Sonoff; lostapp-switched: only switched
        to its safeboot, its Tasmota unharmed, which must be started again,
        never replaced.
    notemplate-generic: a converted device's template replaced with Tasmota's
        generic one, and an MQTT host set, as a person might (go_notemplate);
        then the tool, to Tasmota, ESPHome or Sonoff.
    bootloop-fallback: a device converted to Tasmota, then put on its
        fallback module, as Tasmota does in a boot loop (go_bootloop): it
        must still run its own template (BAD-TEMPLATE).
    safemode-ten: a device converted to ESPHome, switched off within a minute
        of starting ten times, which ESPHome takes for a boot loop and starts
        in safe mode (go_safemode); then the tool, to ESPHome, Tasmota or
        Sonoff: it must know the device for ESPHome in safe mode, not for one
        an earlier release left part way (FAIL-TAKEN-FOR-PART-WAY).
    ownbuild-replaced: a device converted to ESPHome, then given a build of
        its own as an ESPHome builder that adopted it would (go_ownbuild,
        tools/repo/own_build.py); the tool must leave it be, and with
        --replace-own-build put the published build back, its calibration kept.
    D5w, I1id, I1sel, S1self, S1id, S1sb, S1nvs, S1tb (HELPER_WRITES): a power cut
        before, during (inside, for the bootloader and the table) and after
        each of the helper's flash writes from Sonoff's firmware and on the
        moves - from Tasmota onto Sonoff's layout (I1t*, R1t*:
        ONTO_SONOFF_POINTS), from ESPHome beside it - and a crash during it;
        none during one the route never makes (NEVER_MADE).
    C3 outage at 25 and 75% (BACKUP_CUTS): the backup cut off part way, which
        must go on from where it stopped.

    The legacy ones need an S60: the releases they run knew no other device."""
    def one(route, step, fault, arg, at=40):
        return dict(id=sid(route, step, fault, arg, at), route=route, step=step, fault=fault, arg=arg, at=at)

    for route in C2_ROUTES:
        for arg in OWNNET + (OWNNET_TASMOTA if C2_ROUTES[route] == "tasmota" else ()):
            yield one(route, "C3", "ownnet", arg)
    for route in ("sonoff>tasmota", "esphome>tasmota"):
        yield one(route, "F4", "seven", "times")
        yield one(route, "F4", "nohook", "run")
        for at in ("sent", "taken", "restarting"):
            yield one(route, "F4tp", "nohook", "cut", at)
        for at, fault, arg in (("erased", "deviceoff", 1), ("named", "deviceoff", 1), ("restarting", "deviceoff", 1),
                               ("named", "deviceoff", 5), ("named", "crash", 1)):
            yield one(route, "F4rs", fault, arg, at)
    if DEVICE is kinds.SONOFF_S60:
        for tag, routes in LEGACY_STARTS.items():
            for route in routes:
                yield one(route, "start", "legacy", tag)
    for route, steps in HELPER_WRITES.items():
        for step in steps:
            if not helper_write_applies(step):
                continue   # its helper starts in ota_1 already, nothing to move; no fctry or 0xC000 table
            for at, fault, arg in helper_write_faults(step):
                if not (at == "during" and never_made(route, step)):
                    yield one(route, step, fault, arg, at)
    for route in C2_ROUTES:
        for at, fault, arg in BACKUP_CUTS:
            yield one(route, "C3", fault, arg, at)
        # D5 writes nothing until the device's record says Sonoff's firmware
        # is written over: its first write of it failing (go_recordfail).
        yield one(route, "D5", "recordfail", "once")
    for route in ("tasmota>tasmota", "tasmota>esphome", "tasmota>sonoff"):
        yield one(route, "start", "lostapp", "factory")
    for route in ("tasmota>tasmota", "tasmota>esphome"):
        yield one(route, "start", "lostapp", "switched")
    for route in ("tasmota>tasmota", "tasmota>esphome", "tasmota>sonoff"):
        yield one(route, "start", "notemplate", "generic")
    for route in ("sonoff>tasmota", "esphome>tasmota"):
        yield one(route, "start", "bootloop", "fallback")
    for route in ("esphome>esphome", "esphome>tasmota", "esphome>sonoff"):
        yield one(route, "start", "safemode", "ten")
    yield one("esphome>esphome", "start", "ownbuild", "replaced")
    for route, step in BLIP_STEPS:
        yield one(route, step, "blips", 3, at=10)
        yield one(route, step, "lossy", "phase", at=10)
    yield from elsewhere_scenarios()
    yield from put_back_scenarios()
    yield from readout_scenarios()
    yield from readout_all_scenarios()


def put_back_scenarios():
    """The way back to Sonoff's firmware from Tasmota cut at PUT_BACK_FROM,
    then with no identity to put it together with: Tasmota put back, cut at
    each of its points (go_putback). Not on a device whose identity only its
    backup holds (Kind.ais_sdk): it asks instead (asks_instead's case)."""
    if DEVICE.ais_sdk:
        return
    for step, at in PUT_BACK_POINTS:
        for fault, arg in PUT_BACK_FAULTS:
            yield dict(id=sid("nobackup>sonoff", step, fault, arg, at) + "-putback-handback", route="nobackup>sonoff",
                       step=step, fault=fault, arg=arg, at=at, putback="handback")
    for step in PUT_BACK_WRITES:
        for at, fault, arg in helper_write_faults(step):
            yield dict(id=sid("nobackup>sonoff", step, fault, arg, at) + "-putback-rewrite", route="nobackup>sonoff",
                       step=step, fault=fault, arg=arg, at=at, putback="rewrite")


def elsewhere_scenarios():
    """A conversion cut off at each of ELSEWHERE_STEPS, carried on elsewhere:
    at S1self only where the helper moves (helper_moves)."""
    moves = helper_moves()
    for route, steps in ELSEWHERE_STEPS.items():
        for step in steps:
            if step == "S1self" and not moves:
                continue
            if step in ROUTES[route][2] or step in STEP_OF:
                yield dict(id=sid(route, step, "crash", 1) + f"-then-{ELSEWHERE}", route=route, step=step,
                           fault="crash", arg=1, at=40, then=ELSEWHERE)


def readout_scenarios():
    """A readout of a device fresh from Sonoff's firmware, unattended (go_readout);
    the same with a fault in each phase where it matters most (READOUT_FAULTS);
    and one started on a device on Tasmota, which must read its first stage alone."""
    yield dict(id=sid("sonoff>readout", "start", "none", "unattended"), route="sonoff>readout", step="start",
               fault="none", arg="unattended", at=40)
    for step, fault, arg in READOUT_FAULTS + READOUT_MORE_FAULTS:
        yield dict(id=sid("sonoff>readout", step, fault, arg), route="sonoff>readout", step=step,
                   fault=fault, arg=arg, at=40)
    # The reader sent spoilt, which Sonoff's updater refuses (--simulate-bad-image readout).
    yield dict(id=sid("sonoff>readout", "start", "badimage", "once"), route="sonoff>readout", step="start",
               fault="badimage", arg="once", at=40)
    for then in READOUT_THEN:
        yield dict(id=sid("sonoff>readout", "read", "crash", 1) + f"-then-{then}", route="sonoff>readout",
                   step="read", fault="crash", arg=1, at=40, then=then)
    yield dict(id=sid("tasmota>readout", "start", "none", "first-stage"), route="tasmota>readout", step="start",
               fault="none", arg="first-stage", at=40)


def readout_all_scenarios():
    """A readout of every device in each account (ACCOUNTS), unattended
    (go_readout_all); and in the mixed one, with a fault in the device's read."""
    for account in ACCOUNTS:
        yield dict(id=sid(READOUT_ALL, "start", "none", account), route=READOUT_ALL, step="start",
                   fault="none", arg=account, at=40, account=account)
    for step, fault, arg in READOUT_ALL_FAULTS:
        yield dict(id=sid(READOUT_ALL, step, fault, arg), route=READOUT_ALL, step=step,
                   fault=fault, arg=arg, at=40, account="mixed")


def is_readout(route):
    """Whether `route` is a readout's (go_readout, go_readout_all), not a conversion's."""
    return route.partition(">")[2] in ("readout", "readout-all")


def device_product():
    """eWeLink's product model for the emulated device: its record's (a public
    dump's test copy has one), else its kind's example. The stub lists it so
    (AUTOFLASH_EMU_STUB_PRODUCT_MODEL), a product the tool asks /wanted of."""
    return ((records.read_device(MAC) if MAC else {}).get("product_model") or DEVICE.example_product_model).upper()


# The helper's plans, on each way they are written: each must ride out blips
# and a weak signal by itself, never needing the step tried again (PR #5: one
# early blip used up the retrying, and a later one failed on its first try).
# The helper tries each of its requests again on its own
# (helper_protocol.TRIES). The helper's plan the blips go in
# (output.MovedShare's "what", the plan's name): not the helper's move into its
# other slot that may come first (S1self), one upload.
BLIP_PLAN = {"S1": "tasmota", "I1": "esphome"}
BLIP_STEPS = (("sonoff>tasmota", "S1"), ("esphome>tasmota", "S1"), ("sonoff>esphome", "I1"),
              ("tasmota>esphome", "I1"), ("tasmota>sonoff", "R1"))


# The releases whose finished devices this checkout must take on: a device each
# converted, then moved by this checkout ("start"). Before 2.0.0 the tool
# installed only Tasmota; 1.2.0 is the last before 2.0.0's renames, and the
# latest release's devices are the most there are, converted through its hub.
# A run one left part way is not carried on (source.EARLIER_PART_WAY).
LEGACY_STARTS = {
    "v1.2.0": ("tasmota>esphome", "tasmota>sonoff"),
    "v2.0.2": ("tasmota>esphome", "tasmota>sonoff", "esphome>tasmota", "esphome>sonoff"),
    "v3.2.0": ("tasmota>esphome", "tasmota>sonoff", "esphome>tasmota", "esphome>sonoff"),
}
LEGACY = EMU / "legacy"
LEGACY_TOOL = "tools/s60_autoflash.py"  # its name until 2.0.0
# What a run says when an error it did not expect stops it (tools.autoflash.cli._main).
_legacy_lock = threading.Lock()


def legacy_tree(tag):
    """The tool as release `tag` shipped, to run in the emulator: its tagged
    files, and only tools/espressif/emulator/legacy/<tag>.patch on top, where it has
    one - 1.2.0's points it at the cloud stub, as AUTOFLASH_EWELINK_API_BASE
    has done since 2.0.0."""
    tree = LEGACY / tag
    with _legacy_lock:
        if not (tree / ".complete").exists():
            shutil.rmtree(tree, ignore_errors=True)
            tree.mkdir(parents=True)
            archive = subprocess.run(["git", "-C", str(REPO), "archive", tag], capture_output=True,
                                     check=True).stdout
            subprocess.run(["tar", "-x", "-C", str(tree)], input=archive, check=True)
            patch = REPO / f"tools/espressif/emulator/legacy/{tag}.patch"
            if patch.exists():
                subprocess.run(["patch", "-s", "-p1", "-d", str(tree), "-i", str(patch)], check=True)
            (tree / ".complete").write_text(f"{tag}\n")
    return tree


def esphome_factory_image():
    """A whole-flash image as ESPHome's builder makes one (factory.bin), for
    a serial flasher: its bootloader from 0, a partition table at 0x8000 -
    Sonoff's, which ESPHome's S60 config keeps - and the app in the first
    slot, at 0x20000. It starts with the bootloader's 0xE9, as an app does."""
    artifacts = REPO / "artifacts"
    image = bytearray(b"\xff" * 0x20000)
    bootloader = next(artifacts.glob("esphome-sonoff-s60-bootloader-*.bin")).read_bytes()
    table = (artifacts / "sonoff-s60-partition-table.bin").read_bytes()
    image[:len(bootloader)] = bootloader
    image[0x8000:0x8000 + len(table)] = table
    app = next(artifacts.glob("esphome-sonoff-s60-imprintable-*.bin")).read_bytes()
    return bytes(image) + app


# What the emulator itself writes into a device's serial output, between starts.
EMULATOR_SAYS = ("=====", "Adding SPI flash device")
# The ROM's own lines as a start begins, before it loads the bootloader.
ROM_PREAMBLE = ("ESP-ROM:", "Build:", "SPIWP:", "mode:", "configsip:", "clk_drv:", "ets ")


def bootloader_never_ran(serial):
    """Whether the device's last start, in its serial output, had the ROM load
    a bootloader that never ran: the ROM's lines after the last reset, and
    nothing after them. Seen in the emulator: a power cut inside the
    bootloader's write left the ROM loading garbage
    ("load:0x88e0fe8d,len:1485146641") and nothing after, start after start.
    A bootloader that ran may print nothing itself (ESPHome's logs warnings
    only), but what it starts does, after the ROM's "entry" line. A start
    still printing its ROM's first lines, no "load:" yet, is not the last:
    seen judged FAIL, the log read as the next start of a bricked S60
    began."""
    starts = serial.split("rst:")[1:]
    while len(starts) > 1 and "load:0x" not in starts[-1] and all(
            line.startswith(ROM_PREAMBLE + EMULATOR_SAYS) for line in starts[-1].splitlines()[1:] if line.strip()):
        starts.pop()
    last = starts[-1] if starts else ""
    if "load:0x" not in last or "2nd stage bootloader" in last:
        return False
    rom, entry, after = last.rpartition("\nentry 0x")
    # Not the emulator's own lines as the next start begins (device-supervisor),
    # nor the ROM's first lines of that start: looked at between them, a start
    # that printed nothing was taken for one that did.
    said = [line for line in after.partition("\n")[2].splitlines()
            if line.strip() and not line.startswith(EMULATOR_SAYS + ROM_PREAMBLE)]
    return not entry or not said


def needs_cloud(sc):
    # A legacy run starts from Sonoff, at C2, whatever step it stops at; a
    # readout signs in to eWeLink, and sends the bridge through it.
    return (sc["fault"] == "legacy" or is_readout(sc["route"])
            or (sc["route"].startswith("sonoff>") and sc["step"] in CLOUD_STEPS))


# Where eWeLink's own behaviour is under test: the send through it (C2, and C3fb
# sending it again), and what a run of an old release does there. Everywhere
# else a cloud scenario's fault falls once the device has left Sonoff's firmware,
# and the stub answers for eWeLink as well (each has passed there); a
# real-cloud batch leaves those to it. A device back on Sonoff's
# firmware after a power cut at C3 has the installer sent again through
# eWeLink: one there keeps that on the real cloud too. The lengths at C3fb are the
# shortest and longest of each fault, where its outcome on the stub differed.
REAL_CLOUD_C3FB = {("deviceoff", 1), ("deviceoff", 180), ("outage", 5), ("outage", 180), ("crash", 1),
                   ("ctrlc", "once")}


def cloud_matters(sc):
    if not needs_cloud(sc) or sc.get("at") in fault_points.SETTINGS_POINTS:   # its setting is made through the stub
        return False
    if sc["fault"] == "legacy":
        return sc["step"] == "C2"
    if sc["step"] == "C2":
        return True
    if sc["step"] == "C3fb":
        return (sc["fault"], sc["arg"]) in REAL_CLOUD_C3FB
    return (sc["fault"], sc["arg"]) == ("deviceoff", 1) and sc["step"] == "C3"


def kind_of(sc):
    """How `list` marks a scenario: on the real cloud, on the stub only, or anywhere."""
    return ("cloud" if cloud_matters(sc) else "stub") if needs_cloud(sc) else "any"


def starts_online(sc):
    # A device fresh from Sonoff, its first run looking it up in eWeLink at once.
    return sc.get("step") == "C2" or sc.get("fault") == "legacy"


# -- the cloud: one device at a time ----------------------------------------------
# Shut: the device's TCP to the internet answered with a reset, and eWeLink's to
# it, so each end lets go of their connection at once and the next turn starts
# clean. Only dropped, eWeLink kept the dead connection a while, and an update
# command sent in a turn soon after could go down it, never to arrive. The
# rest of the device's way out is dropped.
def shut(address):
    return [["FORWARD", "-s", address, "-o", "eth0", "-j", "DROP"],
            ["FORWARD", "-s", address, "-o", "eth0", "-p", "tcp", "-j", "REJECT", "--reject-with", "tcp-reset"],
            ["FORWARD", "-d", address, "-i", "eth0", "-p", "tcp", "-j", "REJECT", "--reject-with", "tcp-reset"]]


def addresses_of(moved_to, dhcp_log):
    """Every address an emulator's device may be at, or have connections from:
    where it starts, each its router gave it (dnsmasq's log) and the one a
    readdress has it given next (wifi-root's device-ip), before it asks."""
    return sorted({DEVICE_IP, *fault_verdicts.dhcp_addresses(dhcp_log, MAC), *moved_to.split()})


def device_addresses(n, quick=False):
    """addresses_of the device in emulator `n` (or named `n`); None where Docker
    did not say what they are (emulator_harness.container_file): not DEVICE_IP
    alone, which the device may have left. `quick`: for a clean-up, which must
    not be held up - one try, a few seconds."""
    container = n if isinstance(n, str) else name(n)
    moved_to = emulator_harness.container_file(container, f"{ROUTER}/device-ip", quick)
    # Not the saved log of the scenario's own earlier container (EmulatorStarts):
    # this is asked of any emulator by name, from the monitor's threads too.
    log = emulator_harness.container_file(container, f"{ROUTER}/dnsmasq.log", quick)
    return None if moved_to is None or log is None else addresses_of(moved_to, log)


def device_internet(n, on, quick=False):
    """The device's own way to the internet (eWeLink), on or off: off for every
    device but the one whose turn it is, as every emulated device is the same one.
    At every address it may be at: a readdress moves it. `quick`: as a
    clean-up, which Docker's silence must not hold up for minutes."""
    addresses = device_addresses(n, quick)
    if addresses is None:   # rules for DEVICE_IP alone would leave the device's own address open
        raise emulator_harness.DockerSilent(f"Docker did not say where the device in {name(n)} is")
    rules = [rule for address in addresses for rule in shut(address)]
    if on:
        script = "; ".join(f"while iptables -D {' '.join(rule)} 2>/dev/null; do :; done" for rule in rules)
    else:
        script = "; ".join(f"iptables -C {' '.join(rule)} 2>/dev/null || "
                           f"iptables -I {rule[0]} 1 {' '.join(rule[1:])}" for rule in rules)
    if emulator_harness.docker("exec", name(n), "sh", "-c", script, timeout=emulator_harness.QUICK if quick
                               else emulator_harness.DOCKER_TIMEOUT) is None:
        raise emulator_harness.DockerSilent(f"Docker did not answer shutting the device's way in {name(n)}")


def from_device(addresses):
    """A conntrack line's source being the device's, at any of `addresses`."""
    return "src=(?:" + "|".join(re.escape(address) for address in addresses) + ")"


def established(conntrack, addresses):
    """The device's connections up to the internet: (dst, sport, dport)."""
    return set(re.findall(r"\btcp\b.*\bESTABLISHED " + from_device(addresses) +
                          r" dst=(?!10\.|172\.(?:1[6-9]|2\d|3[01])\.|192\.168\.)(\S+) sport=(\d+) dport=(\d+)",
                          conntrack))


# Read in the emulator where its kernel has no /proc/net/nf_conntrack.
CONNTRACK_DUMP = Path(__file__).with_name("conntrack.py")


def not_up(said):
    """Whether docker exec's error output `said` says the emulator is not
    started yet, or gone."""
    return emulator_harness.not_there(said) or "is not running" in (said or "").lower()


# How long a watch begun with its run waits for the run's emulator to be up.
EMULATOR_UP_WITHIN = 900


def conntrack(container, timeout=emulator_harness.DOCKER_TIMEOUT):
    """The connections emulator `container`'s firewall tracks, as
    /proc/net/nf_conntrack lists them; None when they cannot be read at all,
    or Docker did not answer in `timeout`, which the suite says rather than
    take for no connections."""
    found = emulator_harness.docker("exec", container, "cat", "/proc/net/nf_conntrack", timeout=timeout)
    if found is None:
        return None
    if not_up(found.stderr):
        return ""  # an emulator still starting: its device has no connections yet
    if found.returncode:
        # A kernel built without the file (Ubuntu's): asked over netlink instead.
        try:
            found = subprocess.run(["docker", "exec", "-i", container, "python3", "-"], capture_output=True,
                                   text=True, errors="replace", timeout=timeout,
                                   input=CONNTRACK_DUMP.read_text(encoding="utf-8"))
        except (subprocess.TimeoutExpired, OSError):
            return None
    return None if found.returncode else found.stdout


def device_fetching(n, quick=False):
    """The device's connection to this computer up: what a run serves it. None
    where it is not known (connections not read, or Docker not saying where the
    device is): the turn's hold bounds how long that is taken for fetching
    (TURN_IDLE). `quick`, for the turn's loop, which looks every second or so
    and must not be held up for minutes by Docker not answering: one try of
    each read, each given QUICK seconds - the connections' two (the file, then
    the netlink dump) and the addresses' two: 4 x QUICK in all, 40 s - and
    the addresses not read where the connections were not."""
    tracked = conntrack(name(n), timeout=emulator_harness.QUICK if quick else emulator_harness.DOCKER_TIMEOUT)
    addresses = None if tracked is None else device_addresses(n, quick)
    if tracked is None or addresses is None:
        return None
    return bool(re.search(r"\btcp\b.*\bESTABLISHED " + from_device(addresses) +
                          rf" dst={re.escape(NET)}\.1 ", tracked))


def connection_changes(seen, emulator, conntrack, at, addresses):
    """Lines for what an emulator's device, at `addresses`, opened and closed
    since `seen`, which it updates: each connection once as it is seen, and
    again once no longer up. Its many short ones to this computer only when
    they are up."""
    lines, live = [], {}
    connections = re.findall(r"\btcp\s+\d+\s+\d+\s+(\w+) " + from_device(addresses) +
                             r" dst=(\S+) sport=(\d+) dport=(\d+)", conntrack)
    for state, dst, sport, dport in connections:
        conn = (emulator, dst, sport, dport)
        live[conn] = up = state == "ESTABLISHED"
        before = seen.get(conn)
        local = dst.startswith(("10.", "172.", "192.168."))
        if (before is None and (up or not local)) or (before is not None and before != up):
            lines.append(f"{at} {emulator} {state} {dst}:{dport}")
    for conn in [c for c in seen if c[0] == emulator and c not in live]:
        del seen[conn]
    seen.update(live)
    return lines


def log_connections(path, every, stop):
    """Every device's connections, with times, for the whole batch: what a turn's log
    shows of its own device, of all of them, between turns too. What cannot be
    read is said once as it stops being readable, and not again until it was; a
    log that cannot be written (a full disk) is lost, not the thread that keeps it."""
    seen, unread = {}, set()
    with open(path, "a", encoding="utf-8") as out:
        def put(*lines):
            with contextlib.suppress(OSError):
                out.writelines(lines)
        while not stop.wait(every):
            running = emulator_harness.docker("ps", "--format", "{{.Names}}")
            for emulator in running.stdout.split() if running else []:   # none where Docker did not answer
                if not emulator.startswith("autoflash-emu-"):
                    continue
                tracked = conntrack(emulator, timeout=10)
                addresses = device_addresses(emulator, quick=True) if tracked is not None else None
                if tracked is None or addresses is None:
                    if emulator not in unread:
                        unread.add(emulator)
                        what = "connections" if tracked is None else "addresses"
                        put(f"{time.strftime('%T')} {emulator} {what} cannot be read\n")
                    continue
                unread.discard(emulator)
                put(*(line + "\n" for line in connection_changes(
                    seen, emulator, tracked, time.strftime("%T"), addresses)))
            with contextlib.suppress(OSError):
                out.flush()


def cloud_connections(n, quick=False):
    """The device's open connections to the internet, as its emulator's firewall
    tracks them, or None when they cannot be read. Sonoff's firmware prints
    nothing when it signs on to eWeLink. `quick`: as device_fetching's, a look
    of at most 4 x QUICK, 40 s."""
    out = conntrack(name(n), timeout=emulator_harness.QUICK if quick else emulator_harness.DOCKER_TIMEOUT)
    addresses = None if out is None else device_addresses(n, quick)
    return None if out is None or addresses is None else established(out, addresses)


class CloudQueue:
    """Turns at the cloud, one device at a time, by how long the run can wait:
    finding the device in eWeLink (A1, A2: about a minute) first, then a device
    that went back to Sonoff's firmware part way (FALLEN: three minutes), then
    the rest (FRESH), and last a C2 scenario's turn before its run starts
    (STARTING), which can wait for ever."""
    FINDING, FALLEN, FRESH, STARTING = -1, 0, 1, 2  # STARTING: a scenario not under way yet

    # Every emulated device is the same eWeLink device: the last one's connection,
    # cut on its side, stays open at eWeLink a while, and the next to connect
    # is not seen online. A pause between turns lets eWeLink let go of it.
    COOL_DOWN = float(os.environ.get("AUTOFLASH_EMU_CLOUD_COOL_DOWN", "5"))

    def __init__(self):
        self.cv = threading.Condition()
        self.holder = None
        self.waiting = []
        self.tickets = 0
        self.released = 0.0

    def acquire(self, n, priority, give_up):
        if STUB_CLOUD:
            return True  # own stub per instance: no shared cloud to take turns at
        with self.cv:
            self.tickets += 1
            entry = (priority, self.tickets, n)
            heapq.heappush(self.waiting, entry)
            while not (self.holder is None and self.waiting[0] == entry
                       and time.monotonic() - self.released >= TUNER.cool_down):
                if give_up():
                    self.waiting.remove(entry)
                    heapq.heapify(self.waiting)
                    self.cv.notify_all()
                    return False
                self.cv.wait(1.0)
            heapq.heappop(self.waiting)
            self.holder = n
            return True

    def release(self, n):
        if STUB_CLOUD:
            return
        with self.cv:
            if self.holder == n:
                self.holder = None
                self.released = time.monotonic()
                self.cv.notify_all()


CLOUD = CloudQueue()


def wait_for_turn(sc, priority, give_up):
    """Whether `sc` got a turn, saying how long it waited: a run past its sign-in
    keeps its own time limits meanwhile, and can fail for the queue alone."""
    asked = time.time()
    got = CLOUD.acquire(sc.n, priority, give_up)
    waited = time.time() - asked
    if got and waited >= 1:
        sc.say(f"CLOUD: waited {waited:.0f}s for a turn")
    return got


class Tuner:
    """How many cloud scenarios at once, and the pause between turns: raised
    (then the pause lowered) a step after every WINDOW cloud scenarios with no
    trouble, and the last step taken back at the first trouble - then held.
    Trouble: a cloud scenario that did not pass with the cloud to blame -
    eWeLink saying the device is offline or the login gone, or a turn held to
    its limit for nothing."""
    WINDOW = 4
    NOT_THE_CLOUD = re.compile(r"stopped part way|was not fully delivered|did not request every firmware byte")
    TROUBLE = re.compile(r"offline in eWeLink|eWeLink shows it offline|access token|"
                         r"turn given up after 2[34]\ds")
    # A send the device never asked for: the command went down the last turn's
    # connection, whatever became of an earlier download in the scenario.
    COMMAND_LOST = re.compile(r"no firmware bytes were transferred")

    def __init__(self):
        self.workers = cloud_workers()
        self.most = int(os.environ.get("AUTOFLASH_EMU_CLOUD_MOST", str(self.workers)))
        self.cool_down = float(os.environ.get("AUTOFLASH_EMU_CLOUD_COOL_DOWN", "5"))
        self.phase = "workers" if self.most > self.workers else "cool-down"
        if os.environ.get("AUTOFLASH_EMU_CLOUD_PAUSE_UP") == "1":
            # From a short pause up: 5 s longer at each trouble the cloud is to
            # blame for, never shorter; how many at once left as it is.
            self.phase = "pause-up"
        elif os.environ.get("AUTOFLASH_EMU_CLOUD_BACK_OFF") == "1":
            # From many at once down: one fewer at each trouble, any failure
            # counting (a machine short of memory fails all sorts of ways),
            # until WINDOW pass in a row.
            self.phase = "backing-off"
        self.recent = []
        self.changed = time.time()  # scenarios started before a change say nothing of it
        self.lock = threading.Lock()

    def note(self, text):
        line = f"{time.strftime('%T')} TUNER {text} (workers {self.workers}, pause {self.cool_down:.0f}s)"
        print(line, flush=True)
        with open(OUT / "tuning.log", "a", encoding="utf-8") as f:
            f.write(line + "\n")

    def finished(self, row, log, started):
        """Judged on the cloud scenarios started since the last change, WINDOW
        at a time: two of them failing is trouble (one alone may be anything),
        WINDOW passing in a row a step on."""
        if STUB_CLOUD or not needs_cloud(row) or self.phase == "held" or started < self.changed:
            return
        if row["verdict"] == "NO-INTERNET":
            return  # this computer's network, not the cloud's, nor how many at once
        if fault_verdicts.no_information(row):
            return  # its emulator was lost, or Docker never answered: not the cloud's doing
        with self.lock:
            # Done is not passed where its emulator was killed for its memory cap twice (a batch
            # takes it as done only so as not to run it into the cap again). A kill for the cap,
            # once or twice, is always trouble, whatever the log says: a machine short of memory
            # fails all sorts of ways, the cloud's among them.
            ok = row["verdict"] in fault_verdicts.DONE and row["verdict"] != OOM_AGAIN
            if not ok and self.phase != "backing-off" and row["verdict"] not in ("OOM-KILLED", OOM_AGAIN):
                # A failure of the scenario's own - a join, a step - says
                # nothing of how many at once the cloud allows. Nor does a
                # download the device began and gave up: that is its network, and
                # Sonoff's firmware stays away from eWeLink after one, which
                # would read as the cloud's fault.
                try:
                    text = Path(log).read_text(encoding="utf-8", errors="replace")
                    ok = not self.COMMAND_LOST.search(text) and (
                        not self.TROUBLE.search(text) or bool(self.NOT_THE_CLOUD.search(text)))
                except OSError:
                    pass
            self.recent.append((ok, row["id"], row["verdict"]))
            last = self.recent[-self.WINDOW:]
            failed = [(i, v) for ok, i, v in last if not ok]
            if len(failed) >= 2:
                why = "; ".join(f"{v} in {i}" for i, v in failed)
                if self.phase == "pause-up":
                    self.cool_down += 5
                    self.note(f"cloud trouble ({why}): pause 5s longer")
                elif self.phase == "backing-off":
                    self.workers = max(1, self.workers - 1)
                    self.note(f"trouble ({why}): one fewer at once")
                elif self.phase == "workers":
                    self.workers = max(1, self.workers - 1)
                    self.phase = "cool-down"
                    self.note(f"trouble ({why}): one fewer at once; now the pause")
                else:
                    self.cool_down += 5
                    self.phase = "held"
                    self.note(f"trouble ({why}): pause put back; held from here")
            elif len(last) == self.WINDOW and not failed:
                if self.phase in ("backing-off", "pause-up"):
                    self.note(f"{self.WINDOW} passed in a row as it is")  # still watched
                elif self.phase == "workers":
                    self.workers += 1
                    if self.workers >= self.most:
                        self.phase = "cool-down"
                    self.note(f"{self.WINDOW} passed in a row: one more at once")
                elif self.cool_down >= 5:
                    self.cool_down -= 5
                    self.note(f"{self.WINDOW} passed in a row: pause 5s shorter")
                else:
                    # Still watched: the pause may yet prove too short.
                    self.note("no pause left to take off")
            else:
                return
            self.recent = []
            self.changed = time.time()


TUNER = Tuner()


def boots():
    """Each firmware's start in the device's serial output, by name: Sonoff's
    as the device's kind says it (Kind.sonoff_started)."""
    return re.compile(rf"(?P<sonoff>{DEVICE.sonoff_started})|(?P<bridge>autoflash_bridge)|"
                      r"(?P<tasmota>Project tasmota)|(?P<esphome>\[I\]\[app)")


INTENT = re.compile(rf"\] (?:A1|A2|C2)  |(?i:{re.escape(SAID['installer_again'])})")
HOLD_AT_MOST = 240.0
# The line each run of the tool starts its log with (and ends it with "=== run ended ===").
RUN_STARTED = "=== run started"
# A step after C2 under way: its device has left Sonoff's firmware, so the turn is free.
PAST_THE_CLOUD = re.compile(r"\] (?!A\d|C2\b)[A-Z]\d\w*  ")
# A sign-in with no device needing the cloud: time for it and the list it asks for.
SIGN_IN_TURN = 15.0
# A device's turn lets its run sign in once the device is back at eWeLink. Until
# then eWeLink can still count the last turn's connection as the device, and
# what the run sends goes down it to no one, seen failing two scenarios in turn.
# Seen: the first connection, to find its server, lasts 2 s; the next is its
# session, which may drop again within seconds - 12 of 91 did before 20 s, 4 of
# them after 10 s - and a run let in on one finds its device offline and stops. A
# device that does not get there leaves the run to find that out.
SIGNED_ON_AFTER = 15.0
DEVICE_BACK_AT_MOST = 60.0
# A run's command that this long has not brought its device to fetch anything has
# been lost, and eWeLink does not pass one on again: the turn is of no more use
# (seen: 3 minutes of one, with the device back on eWeLink after a power cut).
# Its sender sends the command again in a turn it asks for ("send"), never in the
# next run's: every emulated device is the same eWeLink device, and seen, a
# command sent then had the next turn's device leave eWeLink for five minutes.
TURN_IDLE = 60.0
SENT = re.compile(rf"\] C2  |(?i:{re.escape(SAID['installer_again'])})|upgrade command sent again")
# Where a run asks for a turn before it signs in or sends the device anything,
# saying which (get_device_key.wait_for_turn), and says it is done with one
# (TURN_DONE_FILE, get_device_key.cloud_turn).
TURN_FILE = "captures/cloud-turn"
TURN_DONE_FILE = TURN_FILE + ".done"
# There while a command's turn has its device not back on eWeLink: its run
# sends nothing meanwhile (get_device_key.in_turn). Seen
# against the real cloud: a device not back (its Sonoff firmware restarting
# over and over), the run let go on, and eWeLink answering the run's asking
# and its first switch as though from it - down the session of the device
# whose turn was before, shut but not yet let go of by eWeLink - so the run
# took a device that never came back for one answering.
TURN_ABSENT_FILE = TURN_FILE + ".absent"
# A command's turn goes on for a run that asks again this soon after it said it
# was done (seconds): a run waiting for its device back on eWeLink looks every
# 10 s (arrival.SONOFF_LOOK_EVERY), each look a turn, and seen against the real
# cloud the first, as the device came back, found it not yet online; each turn
# after waited a minute for the device to be back again.
COMMAND_AGAIN = 20.0
# A command's turn, so asked again, lasts this long at most (seconds): longer
# than a run holds one - the wait for its device back on Sonoff's firmware
# (arrival.SONOFF_WAIT), then the report's wait for it online and its relay
# check (report.ONLINE_WAIT, relay.check_relay), about nine minutes - as a turn
# ended under a run still sending would let it send to the next turn's device.
COMMAND_TURN_AT_MOST = 900.0
# What a run asks a turn for, and how it is given: its place in the queue,
# whether it waits for the run's device (and answers the run's steps asking
# meanwhile), and the turn (DeviceMonitor.hold). A sign-in needs no device: a
# short turn. An upgrade command ("send") and any other ("command": the relay
# switched, the device's readings asked, whether it answers) go once the run's
# own device is back on eWeLink, as anything sent reaches whichever device is
# on it; a send's turn lasts through the download, a command's until the run
# says it is done (get_device_key.cloud_turn).
TURNS_FOR = {"sign-in": (CloudQueue.FINDING, False, {"limit": SIGN_IN_TURN}),
             "send": (CloudQueue.FALLEN, True, {}),
             "command": (CloudQueue.FALLEN, True, {"until_done": True, "limit": COMMAND_TURN_AT_MOST})}


def carried_over(root):
    """How much of each run log, and the events beside it, a saved device at
    `root` holds (by filed_as): a scenario started from it carries its
    conversion on, adding to them."""
    found = {}
    for path in fault_verdicts.records_under(root).glob("*/runs/*/*"):
        if path.name in ("run.log", output.EVENTS):
            found[fault_verdicts.filed_as(path)] = len(path.read_text(encoding="utf-8", errors="replace"))
    return found


# The emulator container's own memory events (cgroup v2, as it sees them).
# Docker on cgroup v1 has no such file: there a kill is counted only from the
# serial output of a container started again (oom_kills_said), and said once
# a batch (MEMORY_EVENTS_UNREAD).
MEMORY_EVENTS = "/sys/fs/cgroup/memory.events"
MEMORY_EVENTS_UNREAD = threading.Event()
# The verdict of a scenario OOM-KILLED a second time: its cap is too low for
# it, and a batch running it again would only have it killed again.
OOM_AGAIN = "OOM-CAP-TOO-LOW"
# The board's note of QEMU killed from outside (board.ended), then the
# device-supervisor's line that it restarted itself: no power cut, which says
# "powered off" (fault_points.power_off, `device off`).
KILLED_UNCUT = re.compile(r"QEMU was killed by SIGKILL[^\n]*\n(?:(?!=====)[^\n]*\n)*===== device restarted itself")


def oom_kills_counted(events):
    """The kills for a memory cap a container's memory.events counts: None
    where it gave no count, as on cgroup v1, which has no such file."""
    found = re.search(r"^oom_kill (\d+)$", events or "", re.M)
    return int(found.group(1)) if found else None


def oom_kills_said(serial):
    """QEMU killed with no power cut, as the device's serial output says it:
    over the container's memory cap, the board's note says, most likely."""
    return len(KILLED_UNCUT.findall(serial))


def run_logs(state):
    found = []
    for log in fault_verdicts.records_under(state / "work").glob("*/runs/*/run.log"):
        try:  # a scenario starting replaces the captures under it
            found.append((log.stat().st_mtime, log, log.read_text(errors="replace")))
        except FileNotFoundError:
            pass
    return sorted(found, key=lambda f: f[0])


def backup_read(logs):
    """Whether the last of a scenario's runs (`logs`, as run_logs gives them)
    read the device for a backup: its "backup" phase (installer.back_up_stock)."""
    return bool(logs) and any(item.get("event") == "phase" and item.get("phase") == "backup"
                              for item in output.events(logs[-1][1].parent))


def run_asks(log, text):
    """What a run log's runs asked of the person: the networks to join, in
    turn; how many times to go back to the home one; to switch the device off
    and on as the run waits, during a conversion and a readout; and whether its
    last run has ended. From the runs' events (output.EVENTS); a release that
    writes none, from its words (`text`) - "from" says which."""
    events = output.events(log.parent)
    if events:
        def count(**fields):
            return sum(all(item.get(k) == v for k, v in fields.items()) for item in events)
        return {"from": "events", "joins": [item.get("network") for item in events if item["event"] == "join"],
                "backs": count(event="home"), **fault_verdicts.switches_asked(events),
                "ended": events[-1]["event"] == "ended"}
    return {"from": "words", "joins": [name.rstrip(",") for name in JOIN.findall(text)], "backs": text.count(BACK),
            "switch_now": len(SWITCH_NOW.findall(text)), "readout_switch": len(READOUT_SWITCH.findall(text)),
            "ended": text.rstrip().endswith("=== run ended ===")}


class DeviceMonitor:
    """The device's way to the cloud, for one scenario: shut, but for a turn each
    time the tool is about to need it."""

    def __init__(self, scenario):
        self.sc, self.n, self.state = scenario, scenario.n, scenario.state
        self.stop = threading.Event()

    def start(self):
        if not STUB_CLOUD:  # a stub per instance: its device never needs a turn
            threading.Thread(target=self.watch, daemon=True).start()
        return self

    def run_text(self):
        return "".join(text for _, _, text in run_logs(self.state))

    def live_run(self):
        text = self.run_text()
        at = text.rfind(RUN_STARTED)
        if at < 0 or "=== run ended ===" in text[at:]:
            return None
        line = text[text.rfind("\n", 0, at) + 1:text.find("\n", at)]
        return line, text[at:]

    def turn_file(self):
        return self.state / "work" / TURN_FILE

    def turn_done_file(self):
        return self.state / "work" / TURN_DONE_FILE

    def shut(self):
        """The device's way to the internet shut, as a clean-up: said where it
        could not be, never raised - the watcher goes on and shuts it again."""
        emulator_harness.cleaned_up(self.sc.say, lambda: device_internet(self.n, False, quick=True))

    def device_absent(self, absent):
        """Say whether the device is away from eWeLink in a command's turn
        (TURN_ABSENT_FILE)."""
        marker = self.state / "work" / TURN_ABSENT_FILE
        if absent:
            marker.write_text("absent", encoding="utf-8")
        else:
            marker.unlink(missing_ok=True)

    def watch(self):
        self.turn_file().unlink(missing_ok=True)  # the last scenario's run, killed while it waited
        self.turn_done_file().unlink(missing_ok=True)
        (self.state / "work" / TURN_ABSENT_FILE).unlink(missing_ok=True)
        # Shut first, and kept shut whatever goes wrong below.
        self.shut()
        last = None
        while not self.stop.is_set():
            try:
                self.watching()
                return
            except Exception as exc:  # noqa: BLE001
                self.shut()
                if repr(exc) != last:   # said once for as long as it is the same
                    self.sc.say(f"CLOUD: watcher error {exc!r}; carrying on")
                last = repr(exc)
                self.stop.wait(1.0)

    def watching(self):
        handled = {}
        live = self.live_run()
        if live:
            handled[live[0]] = len(INTENT.findall(live[1]))
        if starts_online(self.sc.sc) and not NO_CLOUD and not getattr(self, "started_online", False):
            # A fresh device, as a real one is, online from the start: A1 gives it
            # about a minute to show in eWeLink, less than a turn asked for
            # then and Sonoff's firmware reconnecting take. Held through C2.
            self.started_online = True
            if getattr(self, "preheld", False) or wait_for_turn(self.sc, CLOUD.FINDING, self.stop.is_set):
                # The first run only, as any turn: the next run asks again
                # (A1, at the front of the queue), and the cloud is free for
                # others while this one's fault plays out.
                self.hold("from the start", restart_once=True)
            live = self.live_run()
            if live:
                handled[live[0]] = len(INTENT.findall(live[1]))
        while not self.stop.is_set():
            device_internet(self.n, False)
            live = self.live_run()
            if live:
                run, text = live
                intents = list(INTENT.finditer(text))
                if len(intents) > handled.get(run, 0):
                    handled[run] = len(intents)
                    again = "again" in intents[-1].group(0)
                    finding = re.search(r"\] A[12]  ", intents[-1].group(0))
                    priority = (CLOUD.FINDING if finding else CLOUD.FALLEN if again else CLOUD.FRESH)
                    if NO_CLOUD:
                        self.sc.say("CLOUD: wanted, but this machine gives no turns")
                    elif wait_for_turn(self.sc, priority, self.stop.is_set):
                        seen = self.hold("finding" if finding else "fallen back" if again else "fresh", run=run)
                        if seen is not None:
                            handled[run] = seen
            asked = self.turn_asked()
            if asked and not NO_CLOUD:
                # A reason this suite does not know, from a newer tool: a command's turn.
                priority, device, how = TURNS_FOR.get(asked, TURNS_FOR["command"])
                if wait_for_turn(self.sc, priority, self.stop.is_set):
                    if not device:
                        self.hold(f"a {asked}", **how)
                    else:
                        seen = self.hold(f"a {asked}", run=live[0] if live else None, **how)
                        if live and seen is not None:
                            handled[live[0]] = seen
            self.stop.wait(1.0)

    def turn_asked(self):
        """What a run waiting for a turn wants it for (get_device_key.wait_for_turn,
        TURNS_FOR): "sign-in" (also a release that said nothing), "send",
        "command", or None."""
        try:
            return self.turn_file().read_text(encoding="utf-8").strip() or "sign-in"
        except FileNotFoundError:
            return None

    def intents(self, run):
        live = self.live_run()
        return len(INTENT.findall(live[1])) if live and live[0] == run else None

    def connections_seen(self, seen, before, now):
        """The device's connections begun in this turn, each with when it was
        first seen, saying which came and went: nothing else shows them. None
        when they cannot be read."""
        live = cloud_connections(self.n, quick=True)   # the loop's: not held up by Docker
        if live is None:
            return None
        live -= before
        for connection in sorted(live - seen.keys()):
            self.sc.say(f"CLOUD: device connected to {connection[0]}")
        for connection in sorted(seen.keys() - live):
            self.sc.say(f"CLOUD: device's connection to {connection[0]} closed")
        return {connection: seen.get(connection, now) for connection in live}

    def hold(self, why, limit=HOLD_AT_MOST, run=None, restart_once=False, until_done=False):
        """Gives the device its way out until the run ends, the device leaves
        Sonoff's firmware or `limit` runs out; returns how many times `run`
        had asked by then, all of them answered by this turn. `restart_once`:
        a device not back at eWeLink in DEVICE_BACK_AT_MOST is switched off and on
        once, as a person would, and waited for again (a fresh device's, with
        nothing yet sent to it). `until_done`: a command's turn (TURNS_FOR),
        ending too once the run says it is done with it and has not asked
        again within COMMAND_AGAIN; one it asks for after is the next. Its
        run sends nothing while its device is not back on eWeLink
        (device_absent), looked for on until it is."""
        uart = self.state / "logs/uart.log"
        pos = uart.stat().st_size if uart.exists() else 0
        text = self.run_text()
        ended = text.count("=== run ended ===")
        # The run the turn is for: the one under way, or the first to start
        # within it (a fresh device's turn comes before its run).
        holder = max(text.count(RUN_STARTED), 1)
        # Asked for again while it waited: this turn is theirs too.
        asked = self.intents(run)
        steps_from = len(self.run_text())
        watched = device_first = limit > SIGN_IN_TURN  # a short turn is a sign-in no device needs
        before = (cloud_connections(self.n) or set()) if watched else set()
        first_seen = {}
        blind = said_blind = False
        looked = 0.0
        try:
            device_internet(self.n, True)
        except Exception:
            # The turn was given, and nothing below would give it back: as the clean-up does.
            emulator_harness.cleaned_up(self.sc.say, self.shut, lambda: CLOUD.release(self.n))
            raise
        self.sc.say(f"CLOUD: turn taken ({why})")
        since = time.time()
        opened = opened_at = since
        back_at = None
        sent_seen = 0
        idle_from = since
        unknown_from, said_unknown = None, False   # since when whether the device fetches is not known
        given = False
        done_at = None
        device_back = False
        self.turn_done_file().unlink(missing_ok=True)   # one an earlier turn outlasted
        try:
            while not self.stop.is_set() and time.time() - since < limit:
                now = time.time()
                if watched and now - looked >= 1:
                    looked = now
                    seen = self.connections_seen(first_seen, before, now)
                    blind = seen is None
                    if blind and not said_blind:
                        # Said, not taken for a device with no connections: one
                        # switched off and on, or a turn freed, for nothing.
                        said_blind = True
                        self.sc.say("CLOUD: the device's connections cannot be read (no /proc/net/nf_conntrack, "
                                    "nor conntrack over netlink): while so, not switched off and on, nor its "
                                    "turn freed for fetching nothing")
                    first_seen = first_seen if seen is None else seen
                    if (device_first or until_done and not device_back) and \
                            any(now - seen >= SIGNED_ON_AFTER for seen in first_seen.values()):
                        device_first, device_back, back_at = False, True, back_at or now
                        self.device_absent(False)
                        self.sc.say(f"CLOUD: device back after {now - opened_at:.0f}s")
                    elif device_first and now - opened_at >= DEVICE_BACK_AT_MOST and restart_once and not blind:
                        # Seen against the real cloud: a fresh device's every TLS
                        # dial to eWeLink timing out, the run then stopping at
                        # A1 to ask, its fault never come (NOT-FIRED).
                        restart_once = False
                        self.sc.say(f"CLOUD: device not back after {now - opened_at:.0f}s; switched off and on, "
                                    "as a person would, and waited for again")
                        self.sc.notes["fresh_device_restarted"] = True
                        self.sc.ex(DEVICE_CMD, "restart")
                        before, first_seen = cloud_connections(self.n, quick=True) or set(), {}
                        opened_at = time.time()
                    elif device_first and now - opened_at >= DEVICE_BACK_AT_MOST:
                        device_first, back_at = False, now
                        self.sc.say(f"CLOUD: device not back after {now - opened_at:.0f}s; the run goes on")
                    if back_at is not None and not until_done:
                        # This run's sends: one before it, cancelled say, is not this turn's to wait on.
                        text = self.run_text()
                        sent = len(SENT.findall(text, max(text.rfind(RUN_STARTED), 0)))
                        fetching = None if sent > sent_seen or not sent else device_fetching(self.n, quick=True)
                        if sent > sent_seen or fetching:
                            sent_seen, idle_from, unknown_from = sent, now, None
                        elif fetching is None and sent:
                            # Not known: taken for fetching, so the turn is kept - for
                            # TURN_IDLE of it in a row, not for a whole Docker outage.
                            unknown_from = unknown_from or now
                            if now - unknown_from < TURN_IDLE:
                                idle_from = now
                            else:
                                idle_from = unknown_from
                                if not said_unknown:
                                    said_unknown = True
                                    self.sc.say(f"CLOUD: not known for {TURN_IDLE:.0f}s whether the device fetches; "
                                                "taken for idle")
                        else:
                            unknown_from = None
                        if sent and now - max(idle_from, back_at) >= TURN_IDLE and not blind:
                            self.sc.say(f"CLOUD: nothing fetched for {TURN_IDLE:.0f}s; the turn is free")
                            break
                if until_done and given:
                    if self.turn_done_file().exists():
                        self.turn_done_file().unlink()
                        done_at = time.time()
                    if done_at is not None and self.turn_file().exists():
                        # Asked again at once: this turn goes on.
                        self.turn_file().unlink()
                        done_at = None
                    elif done_at is not None and time.time() - done_at >= COMMAND_AGAIN:
                        self.sc.say("CLOUD: the run is done with its turn")
                        break
                elif not device_first:
                    # Unread connections are no word that the device is not back.
                    self.device_absent(until_done and not (device_back or blind))
                    self.turn_file().unlink(missing_ok=True)
                    given = True
                if time.time() - opened > 2:
                    # Again now and then: a device's emulator started in the
                    # turn (a fresh one) starts with its way shut.
                    device_internet(self.n, True)
                    opened = time.time()
                now_asked = self.intents(run)
                if asked is not None and now_asked is not None and now_asked > asked:
                    # The installer sent again part way through: a whole turn
                    # from here. Seen: a turn running out as it was sent again
                    # went with the device shut off, the download never begun.
                    asked = now_asked
                    since = time.time()
                    self.sc.say("CLOUD: turn renewed (asked again)")
                # Held through the download, not only to its start: Sonoff's
                # firmware that loses eWeLink part way gives the download up.
                # Its end is the installer starting, below.
                text = self.run_text()
                now_ended = text.count("=== run ended ===")
                if now_ended < ended:
                    # A fresh device's emulator wiped the last scenario's runs
                    # after this turn began: counted from here.
                    ended = now_ended
                    steps_from = 0
                    holder = max(text.count(RUN_STARTED), 1)
                elif now_ended > ended or PAST_THE_CLOUD.search(text, steps_from) \
                        or text.count(RUN_STARTED) > holder:
                    # A run started after the turn's own: that one was killed
                    # part way (crash), writing no end, and is gone with the
                    # server its device fetched from. The next asks for its own.
                    break
                try:
                    with open(uart, encoding="utf-8", errors="replace") as f:
                        f.seek(pos); said = f.read(); pos = f.tell()
                except FileNotFoundError:
                    said = ""  # a fresh device's emulator, given its turn before it has started
                if any(m.lastgroup != "sonoff" for m in boots().finditer(said)):
                    break
                self.stop.wait(0.5)
        finally:   # a clean-up: each step whatever the one before did, the cloud's turn given back
            emulator_harness.cleaned_up(self.sc.say, self.shut, lambda: self.device_absent(False),
                                        lambda: CLOUD.release(self.n))
            self.sc.say(f"CLOUD: turn given up after {time.time() - since:.0f}s")
        return asked


def name(n):
    return f"autoflash-emu-{n}"


def sh(*args, timeout=None):
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout)


# The note each fault leaves once it has happened, for those that wait for a
# moment in the run that may never come (Ctrl-C by the fault alone, whatever
# its argument).
FIRED_NOTE = {"cancel": "ctrl_c_logged", "ctrlc": "ctrl_c_logged", ("ownnet", "cut"): "cut_after_upload", ("ownnet", "dropupload"): "dropped_off",
              ("ownnet", "restart"): "cut_after_upload",
              ("ownnet", "given"): "installer_given_wifi", ("seven", "times"): "seven_times",
              ("ownbuild", "replaced"): "own", "diskfull": "disk_filled"}


# Official Tasmota uploaded to its safeboot (tasmota.py's upload, as T1 and F2 make it).
TASMOTA_UPLOADED = "Official Tasmota (app0) uploaded"


def lostapp_problem(arg, target, logs):
    """lostapp: what the runs since the device was left on Tasmota's safeboot
    (`logs`) did wrong, or None. Its own Tasmota, there all along
    (lostapp-switched), is never written over with Tasmota again
    (FAIL-REPLACED). Tasmota missing (lostapp-factory), a run to Tasmota puts
    it back (T1, else FAIL-NOT-PUT-BACK); a run to ESPHome or Sonoff's
    firmware sends the installer through the safeboot instead (L2), and is
    judged by whether it converted."""
    uploaded = TASMOTA_UPLOADED in logs
    if arg == "switched" and uploaded:
        return "FAIL-REPLACED"
    if arg == "factory" and target == "tasmota" and not uploaded:
        return "FAIL-NOT-PUT-BACK"
    return None


def given_problem(sc, notes):
    """ownnet-given: the run gave the installer the Wi-Fi on its own network,
    but the installer never joined with it (FAIL-NOT-JOINED). A run that never
    got as far as giving it is NOT-FIRED (fault_verdicts.not_fired)."""
    if (sc["fault"], sc["arg"]) == ("ownnet", "given") and notes.get("wifi_given") \
            and not notes.get("installer_given_wifi"):
        return "FAIL-NOT-JOINED"
    return None


# -- faults ---------------------------------------------------------------------
# The steps that send so few large packets that every other one is changed
# (corrupt): a write of a few sectors, a plan of one, a check.
FEW_PACKETS = {"D5", "H1", "I2", "U6"}


# The computer off the network: nothing between it and the device, and no
# internet - the device's own way to the internet left as it is. The router is in
# the same container, and stays up: its address leases and names still answer
# the device.
OFFLINE = [("INPUT", "-s", "{device}", "-j", "DROP"), ("OUTPUT", "-d", "{device}", "-j", "DROP"),
           ("OUTPUT", "-o", "eth0", "-j", "DROP"),
           ("INPUT", "-s", "{device}", "-p", "udp", "-m", "multiport", "--dports", "53,67", "-j", "ACCEPT"),
           ("OUTPUT", "-d", "{device}", "-p", "udp", "-m", "multiport", "--sports", "53,67", "-j", "ACCEPT")]
WEAK_INGRESS = "ingress pref 6"
# What brings each first moment (first_moment, fault_points.FIRST_MOMENT) that
# is no action of the watch's own (fault_points.ACTIONS): the computer's two.
COMMANDS = {"computer-off": [["iptables", "-I", chain, "1", *rule] for chain, *rule in OFFLINE],
            "weak": [command.split() for command in fault_verdicts.weak_network("tap0", WEAK_INGRESS)]}
# What a fault's signal goes to, as pkill -f takes them: the tool alone but
# for these - as in a crash, what it serves too, and asleep, its recorder.
SIGNALLED = {"crash": (*HELPERS, TOOL), "sleep": (TOOL, *HELPERS, "tools/repo/unattended_run.py")}
# What is noted of two blips whose second never came, the first having.
NO_SECOND_BLIP = "the second blip: the step ended before 90% of its data"


# The device unable to reach this computer, though it answers: rare, and until it
# restarts. Looked at when a scenario fails with it (probe, below), before the
# device is used again - never while a run is using it.

# What the run tells the person to join, and to go back from, in the log of a
# release that writes no events (run_asks).
JOIN = re.compile(r"join:\s*\n\[[^\]]*\]\s+(?:network\s+)?(\S+)")
BACK = "Back to your usual Wi-Fi"
# Said while the run waits on, and carries on by itself once it is done, by a
# release that writes no events. (In the run's log each line has its time first.)
SWITCH_NOW = re.compile(re.escape(SAID["switch_now"]) +   # before 3.0.0, said over two lines:
                        r"|switch it off and on:\s+(?:\[[\d:]+\]\s+)?at this stage that is safe\. "
                        r"This carries on by itself")


class Scenario:
    def __init__(self, n, sc, log, crew=None):
        self.n, self.sc, self.log = n, sc, log
        # The batch's workers, which keep what it has started, for a batch told to stop.
        self.crew = crew or batch_workers.printing()
        self.created = time.time()   # its emulator's start and any turn at eWeLink counted too
        self.state = EMU / f"state-{n}"
        self.fired = None
        self.never_started = False   # a run whose tool never started (NOT_READY)
        self.landings = []   # each fault brought and not yet held to its step (hold, note_landed)
        # Runs that only set the scenario up, before the one its fault is in
        # (go_back_to_sonoff's conversion cut at BACK_FROM): not counted as
        # runs the fault took (runs_since_set_up).
        self.set_up_runs = 0
        self.notes = {}
        self.silence = emulator_harness.Silence()   # an error of the person's, raised at the end (go)
        self.attending = threading.Event()          # set: the person is to end
        self.person_thread = None                   # the person's thread, from go()
        self.point_serial = None  # the serial log's length as the fault's point began (inject)
        self.point_flash = (None, None)  # an unsafe write's flash then, and once cut (inject)
        self.earlier_release_wrote = {}  # each run log, as far as a legacy run left it
        self.carried = {}  # each run log and its events, as far as the saved device it started from had it
        # Whether anything but the suite started the emulator again, and the
        # router's log across the suite's own restarts.
        self.starts = emulator_harness.starts_of(name(n), f"{ROUTER}/dnsmasq.log")

    def runs_since_set_up(self, results):
        """How many of `results` are runs of the scenario's own: the one its
        fault is in, and those after it."""
        return len(results) - self.set_up_runs

    def unexpected(self):
        """Whether this checkout's runs in the scenario met an error the tool did
        not see coming (fault_verdicts.unexpected): not an earlier release's,
        which is out already (1.2.0's TimeoutError, in a step of its own that
        this release no longer has)."""
        return fault_verdicts.unexpected(
            (self.ours(p, t) for m, p, t in run_logs(self.state) if m >= self.started),
            fault_verdicts.run_outcomes(self.state / "work/captures", self.started))

    def ours(self, log, text):
        """What this checkout's runs wrote to a run log: past what an earlier
        release's run (go_legacy), carried on in the same run, wrote first."""
        return text[self.earlier_release_wrote.get(fault_verdicts.filed_as(log), 0):]

    def say(self, text):
        with open(self.log, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%T')} {text}\n")

    def ex(self, *args, timeout=60, as_tool=False):
        """A command in the emulator: as root, or as the user the tool runs as."""
        user = ("-u", f"{os.getuid()}:{os.getgid()}") if as_tool else ()
        return sh("docker", "exec", *user, name(self.n), *args, timeout=timeout)

    def run_tool(self, target, extra=(), source=None, fresh=False, code=None, firmware=True):
        """A run to `target`, or a readout (target "readout"): of this
        checkout's tool, or of the one in `code` (legacy_tree) - which stays in
        place for the runs after, until another `code`. A release before 2.0.0
        had no --firmware: Tasmota only; nor is one carried on elsewhere
        (`firmware` false) given it."""
        args = [str(REPO / "tools/espressif/emulator/unattended-test.sh"), f"--instance={self.n}",
                f"--device={MAC}", "--keep"]
        every = self.sc.get("route") == READOUT_ALL
        if target == "readout":
            args.append("--readout")
        # Kept unsent, for readout_problems to judge, but a readout of every
        # device's, and the readout with no fault (to_api), which the API's
        # side judges (fault_verdicts.readout_api_problems).
        if not every and not self.to_api():
            args.append("--no-api")
        if STUB_CLOUD:
            args.append("--stub-cloud")
        if fresh:
            args.append("--fresh")
            self.carried = {}
        if source:
            args.append(f"--from={saved(source)}")
            self.carried = carried_over(EMU / "saved" / saved(source))
        if code:
            args.append(f"--code={code}")
        legacy = code is not None and (Path(code) / LEGACY_TOOL).exists()
        args += ["--", *([] if legacy or target == "readout" or not firmware else ["--firmware", target]),
                 *(["--all"] if every and target == "readout" else []), *extra]
        env = dict(os.environ)
        # The account's other devices, and the API's ENOUGH, are a readout of
        # every device's own: any other scenario's account is the device alone.
        for setting in ("AUTOFLASH_EMU_STUB_OTHERS", "AUTOFLASH_API_ENOUGH", "AUTOFLASH_LOCAL_READOUT_LIMIT"):
            env.pop(setting, None)
        if STUB_CLOUD:
            # The device's product, as eWeLink lists it, on every run: else the stub
            # takes it from this checkout's earlier runs (emu.sh), and on one with
            # none lists no product, as eWeLink never does.
            env["AUTOFLASH_EMU_STUB_PRODUCT_MODEL"] = device_product()
        if every:
            env["AUTOFLASH_EMU_STUB_OTHERS"] = str(self.others_file())
            env["AUTOFLASH_API_ENOUGH"] = ",".join(self.enough())
        if every and self.sc.get("account") == "many":
            # One a minute, not the website's two: its eight readouts, 10 to 75 s
            # apart, came three in no one minute, and the 429 never came (NOT-FIRED);
            # over the four or five minutes they take, two now share a minute.
            env["AUTOFLASH_LOCAL_READOUT_LIMIT"] = "1"
        if not STUB_CLOUD and not NO_CLOUD:
            env["AUTOFLASH_EMULATOR_CLOUD_TURN"] = f"/work/{TURN_FILE}"
        if (self.sc["fault"], self.sc["arg"]) == ("ctrlc", "countdown"):
            env["AUTOFLASH_EMULATOR_COUNTDOWN"] = "30"
        if self.sc["fault"] == "nohook":
            env["AUTOFLASH_EMULATOR_NO_AT_SAVE"] = "1"
        with open(self.log, "a", encoding="utf-8") as out:
            out.write(f"--- {' '.join(args[1:])}\n")
            out.flush()
            begun = out.tell()
            # Not once the batch is told to stop; then in its registry, whatever it
            # starts. The run starts the emulator where none is up, and --from and
            # --fresh start it again themselves.
            self.crew.register(name(self.n), *([] if "--no-api" in args else [f"{name(self.n)}-api"]))
            # No run at an emulator lost from outside: the scenario ends here, its tries left untried.
            self.starts.before_run(starting=True)
            if source or fresh:
                self.starts.starting()
            try:
                with self.starts.watching():   # the first new container is the suite's own, any after is not
                    status = self.crew.run_group(args, RUN_LIMIT, stdout=out, stderr=subprocess.STDOUT, env=env)
            except process_group.OverLimit as over:
                out.write(over.line() + "\n")
                status = 124
        self.starts.seen()
        with open(self.log, encoding="utf-8", errors="replace") as said:
            said.seek(begun)
            self.never_started |= NOT_READY in said.read()
        return status

    def another_run(self, results):
        """Whether the tool may be run again: not past MAX_RUNS runs, nor after
        one that never started, which no run after it is judged with (keep)."""
        return len(results) < MAX_RUNS and not self.never_started

    def current_run(self, since, headers):
        """The text of the run going on now: in a log written since `since`,
        after its last header, once there are more headers than `headers`."""
        logs = [(m, p, t) for m, p, t in run_logs(self.state) if m >= since]
        if not logs:
            return None
        text = logs[-1][2]
        if headers is not None and text.count(RUN_STARTED) <= headers:
            return None
        return text[text.rfind(RUN_STARTED):]

    def current_events(self, since, headers):
        """The events (output.EVENTS) of the run current_run gives: None where
        its log has none - an earlier release's, which wrote none."""
        logs = [(m, p, t) for m, p, t in run_logs(self.state) if m >= since]
        if not logs or (headers is not None and logs[-1][2].count(RUN_STARTED) <= headers):
            return None
        found = output.events(logs[-1][1].parent)
        return fault_verdicts.last_run_events(found) if found else None

    def headers_now(self):
        logs = run_logs(self.state)
        return logs[-1][2].count(RUN_STARTED) if logs else 0

    def watch(self, marks, unless, stop, since, fault=None, within_run=True, flash=None):
        """Until the run and the device reach `marks` (tools/repo/fault_points.py),
        followed inside the emulator so that the first moment of `fault`
        (first_moment) comes the moment they do; or until `unless` says the
        point will not come, the run ends, or `stop`. What the watch found:
        its "state" ("reached", "missed", "stopped"), the marks found, when the
        fault took hold ("acted_at"), and the serial log's length as the first
        mark was; with `flash`, (at, length), the device's flash there as the
        first mark came and once its power is cut. Where the first moment
        failed, or the answer was lost - Docker silent, the watch or its run
        killed - "failed": whatever it may have done undone (undo), and noted
        as not applied."""
        stop_file = f"/run/autoflash-emu/point-stop-{os.getpid()}-{threading.get_ident()}-{time.time_ns()}"
        spec = {"marks": marks, "unless": unless, "captures": "/work/captures", "serial": "/state/logs/uart.log",
                "since": since, "stop": stop_file, "limit": RUN_LIMIT, **self.first_moment(fault),
                "within_run": within_run,
                "flash": {"path": "/state/flash.bin", "at": flash[0], "length": flash[1]} if flash else None,
                # A cut in a write of a sector or a few: the device held
                # between looks once the write's point has begun (Slowed).
                "slow": marks[-1] in HELPER_POINTS["inside"] + HELPER_POINTS["during"]}
        asked = time.time()
        while True:
            with open(fault_points.__file__, "rb") as source:
                watching = subprocess.Popen(["docker", "exec", "-i", name(self.n), "python3", "-I", "-",
                                             json.dumps(spec)],
                                            stdin=source, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                while watching.poll() is None:
                    if stop.wait(0.5) or self.attending.is_set():   # its run over, or the scenario
                        self.ex("touch", stop_file)
                        break
                out, err = watching.communicate(timeout=60)
            except (OSError, subprocess.SubprocessError):
                watching.kill()
                out, err = watching.communicate()
            # Begun with the run, which starts the emulator: until it is up,
            # or plainly will not be (a limit, not a point).
            if not not_up(err) or time.time() - asked > EMULATOR_UP_WITHIN or stop.wait(2):
                break
        try:
            found = json.loads(out.strip().splitlines()[-1])
            why = None if found.get("armed") in (None, "ok") else found["armed"]
        except (IndexError, ValueError):
            found, why = {}, "its answer was lost"
            self.say(f"POINT: the watch failed: {(err or out).strip()[-300:]}")
            self.end_watch(stop_file)
        else:
            emulator_harness.cleaned_up(self.say, lambda: self.ex("rm", "-f", stop_file))
        if why is None:
            return found
        if fault:
            self.undo(fault)
            self.not_applied(f"{fault} at the point: {why}")
        return {"state": "failed", "found": [], "serial_at_first": None}

    def end_watch(self, stop_file):
        """A watch whose answer was lost, ended before what it did is undone
        (undo), as it may still go: told to stop, which it looks for before
        each thing it does (fault_points.told_to_stop), and waited for, its
        commands over by then. Killed if it goes on all the same. Its stop file,
        by whose name it is known, is left there. The device goes on, should the
        watch have been killed as it held it between looks (fault_points.Slowed)."""
        deadline = time.time() + fault_points.COMMANDS_WITHIN + 5
        while time.time() < deadline:
            try:
                self.ex("touch", stop_file)
                found = self.ex("pgrep", "-f", stop_file)
                if found.returncode == 1 and not found.stderr:   # none; Docker's own refusals say why, some with 1
                    break
            except (OSError, subprocess.SubprocessError) as exc:   # Docker not answering, now: asked again
                self.say(f"POINT: the watch not ended yet: {exc!r}")
            time.sleep(0.5)
        else:
            emulator_harness.cleaned_up(self.say, lambda: self.ex("pkill", "-KILL", "-f", stop_file))
        emulator_harness.cleaned_up(self.say, lambda: self.signal("CONT", "qemu-system", must=False))

    def first_moment(self, fault):
        """How a watch inside this emulator, which holds the device, its router
        and the computer, brings the first moment of `fault`
        (fault_points.FIRST_MOMENT): its spec's action, and what that needs. No
        action for no fault, or one that is not begun there."""
        moments = fault_points.FIRST_MOMENT.get(fault, ())
        return {"action": ["commands" if moment in COMMANDS else moment for moment in moments],
                "commands": [command for moment in moments for command in COMMANDS.get(moment, ())],
                "device": {"leases": f"{ROUTER}/leases", "mac": MAC, "else": DEVICE_IP},
                "router": [DEVICE_CMD, "router", "off"],
                "signal": fault_points.SIGNALS.get(fault), "patterns": SIGNALLED.get(fault, (TOOL,))}

    def undo(self, fault):
        """All that the first moment of `fault` may have left on, off again: each
        whatever became of the others, and nothing to what is not on. Not once
        the scenario is over: its emulator goes, and the next has its name."""
        undone = {"power-off": lambda: self.ex(DEVICE_CMD, "on"),
                  "router-off": lambda: self.ex(DEVICE_CMD, "router", "on"),
                  "signal": lambda: self.each(*(functools.partial(self.signal, "CONT", pattern, must=False)
                                                for pattern in SIGNALLED.get(fault, (TOOL,)))),
                  "computer-off": self.online, "weak": self.weak_over}
        if not self.attending.is_set():
            # A run stopped goes on first, as it does once a sleep is over.
            emulator_harness.cleaned_up(self.say, *(undone[moment] for moment in
                                                    reversed(fault_points.FIRST_MOMENT[fault])))

    def inject(self, since, headers, stop, fault, arg, first=True, step=None, at=None):
        """The fault at its point (point): in the step under test, or `step`,
        at the scenario's `at`, or `at`. A point that never came is noted
        (not_reached), the fault not brought. Whether it was brought."""
        step = step or self.sc["step"]
        at = self.sc["at"] if at is None else at
        double = fault == "double"
        if double:
            fault, arg = fault_verdicts.doubled(arg)
        if fault == "readdress":
            # Once the step is done, as the Beken suite's: the device takes its
            # new address when it next asks - as it starts again in a later step.
            marks, unless = [start_mark(step), end_mark(step)], []
        elif fault == "corrupt":
            # As its data begins to move, so that what is changed is of it; from its
            # start where it moves none, or so little that it may be over by then, or
            # none at all (seen: D5's bootloader and record right already, only asked).
            marks, unless = point(step, at)
            moving = "moved" in marks[-1] and step not in FEW_PACKETS
            marks, unless = [start_mark(step), *([{"moved": 0}] if moving else [])], [end_mark(step)]
        elif fault in ("blips", "lossy") and step in BLIP_PLAN:
            marks, unless = [start_mark(step), {"moved": at, "what": BLIP_PLAN[step]}], [end_mark(step)]
        else:
            marks, unless = point(step, at)
        flash = unsafe_write_region(step) if fault == "deviceoff" and first else None
        found = self.watch(marks, unless, stop, since, fault, flash=flash)
        if found["state"] != "reached":
            if found["state"] == "missed":
                # A later fault's run may not get there, and the next one does.
                said = f"{step} at {at}: {fault_points.describe(marks)}"
                self.notes["not_reached" if first else "later_not_reached"] = said
                self.say(f"POINT: never came: {said}")
            return False
        if first:
            self.fired = found.get("acted_at") or time.time()
            self.point_serial = found.get("serial_at_first")
            self.point_flash = (found.get("flash_first"), found.get("flash_cut"))
            self.notes["lag"] = found.get("lag")
            if fault == "crash" and at in ("during", "inside") and found.get("serial_at") is not None and (
                    fault_points.where_cut(self.serial_text(self.point_serial, found["serial_at"])) == "after"):
                self.notes["mistimed"] = "crash took hold only once its write was done"
        elif double:
            self.notes[fault_verdicts.SECOND_CUT] = True
        self.say(f"FAULT {fault} {arg} at {step}@{at}: {' then '.join(found['found'])}")
        self.bring(fault, arg, since, headers, stop, step, at, found)
        if double and first:
            self.second_cut(headers, stop, fault, arg, step, at, since)
        return True

    def bring(self, fault, arg, since, headers, stop, step, at, found):
        """The fault, its point just `found` (watch) in the run since `since`:
        held to its step by when its first moment took hold there, else by when
        it does (fault). One that ends on an error, Docker not answering say,
        is noted as not applied, and undone."""
        held = self.hold(fault, step, at, since)
        if found.get("acted_at"):
            held.took(found["acted_at"])
        try:
            self.fault(fault, arg, since, headers, stop, held)
        except Exception as exc:  # noqa: BLE001 - the injector's thread: no one else would undo it, or say so
            self.not_applied(f"{fault}: {exc!r}")
            if fault in fault_points.FIRST_MOMENT:
                self.undo(fault)
        self.say("FAULT done" + (f": took hold at {time.strftime('%T', time.localtime(held.at))}"
                                 f".{int(held.at % 1 * 1000):03d}" if held.at is not None else ""))

    def hold(self, fault, step, at, since):
        """A fault at `at` of `step`, in the run since `since`, to be held to
        that step (note_landed): called as it takes hold. Not one of NOT_HELD."""
        held = fault_points.Landing()
        if fault not in NOT_HELD:
            self.landings.append((held, fault, step, at, since))
        return held

    def note_landed(self):
        """Each fault brought held to its step (held_to, fault_points.Landing),
        by the events of the run it came in and those after: never by an
        earlier run's, the saved device's own among them, which has done its
        steps. One that never said it took hold was not applied. Before any
        verdict, and before those runs' records go (elsewhere)."""
        events = self.scenario_events()
        while self.landings:
            held, fault, step, at, since = self.landings.pop(0)
            if held.at is None:
                self.not_applied(f"{fault} at {step}: nothing says it took hold")
            held.note(self.notes, *held_to([item for item in events if item.get("at", 0) >= since], step, at), fault)

    def second_cut(self, headers, stop, fault, arg, step, at, since):
        """A double's second fault, in the run under way, as the Beken suite's:
        once the transfer the first landed in moves again, told after the
        first was over (fault_points.moving_again) - the device back and
        written to again, or sent it again - or, at a step that moves no
        data, as it goes on to AGAIN_AT. Until the step ends or the run does
        (seen: 173 of 210 doubles passed in one run, the second kept for a run
        after that never came, so one fault was all they tried); then the
        next run brings it at the scenario's point (again). Whether it was
        brought."""
        back = time.time()
        if "moved" in point(step, at)[0][-1]:
            mark = fault_points.moving_again(self.scenario_events(), self.fired, back)
        elif step in AGAIN_AT:
            mark = {**AGAIN_AT[step], "after": back}
        else:
            return False
        # The step's end looked for from the first fault on: one told as it
        # lasted ends the step too. The mark itself only after it (`after`).
        # The run's end as well, in the order told: the watch's own look for
        # it comes only once the mark is not there, so a mark told after it
        # (the next run's) would be taken.
        found = self.watch([mark], [end_mark(step), {"event": "ended"}], stop, self.fired, fault)
        if found["state"] != "reached":
            self.say(f"SECOND: not in this run ({found['state']}): {fault_points.describe([mark])}")
            return False
        # Noted before it is over: a run that ends inside a 30 s outage is
        # followed by the next at once, and that one would bring a third.
        self.notes[fault_verdicts.SECOND_CUT] = True
        self.say(f"FAULT {fault} {arg} again at {step}: {' then '.join(found['found'])}")
        self.bring(fault, arg, since, headers, stop, step, at, found)
        return True

    def off_until_asked(self, stop):
        """The device kept off (REVIVE_STEPS) until its run asks for it to be
        switched off and on (a "switch" event, now, since the fault came),
        noted ("revive_asked") and left to the person, who does as asked
        (fault_verdicts.Switching) - switched on here too once they have
        had the time, which is nothing to one on. Not asked within
        UNSEEN_OFF seconds, or by the run's end (`stop`), switched on
        unasked, for the runs after."""
        deadline = time.time() + UNSEEN_OFF
        while time.time() < deadline and not stop.is_set():
            if any(item["event"] == "switch" and item.get("now") and item.get("at", 0) >= self.fired
                   for item in self.scenario_events()):
                self.notes["revive_asked"] = True
                self.say("FAULT: the run asked for the device to be switched off and on")
                stop.wait(fault_verdicts.SWITCH_TAKES["switch_now"] + 30)
                break
            stop.wait(2)
        else:
            self.say("FAULT: never asked for; switched on unasked")
        self.must(DEVICE_CMD, "on")

    def scenario_events(self):
        """Every event (output.EVENTS) of the scenario's runs so far, oldest
        run first."""
        return [item for _, log, _ in run_logs(self.state) for item in output.events(log.parent)]

    def note_ctrl_c(self):
        """Whether the run logged the fault's Ctrl-C, and obeyed neither of two."""
        self.notes["ctrl_c_logged"] = self.ctrl_c_seen()
        fault_verdicts.note_ctrl_c_ignored(self.sc["fault"], self.notes, self.said_since())

    def ctrl_c_seen(self):
        """Whether the run logged each Ctrl-C the fault gave: two, apart."""
        return self.ctrl_c_lines() >= (2 if self.sc["arg"] == "apart" else 1)

    def ctrl_c_lines(self):
        """How many the scenario's runs logged. Every one is the fault's: the
        first may be logged before its watch's answer is back here."""
        return sum(text.count(CTRL_C_LOGGED) for text in self.said_since())

    def said_since(self):
        """What the scenario's runs wrote to each log: past what the saved
        device's held already (carried), which carry on from the Ctrl-C that
        stopped prep's run."""
        return [text[self.carried.get(fault_verdicts.filed_as(log), 0):] for _, log, text in run_logs(self.state)]

    def not_applied(self, what):
        self.say(f"FAULT: did not happen: {what}")
        self.notes.setdefault("not_applied", []).append(what)

    def must(self, *args, timeout=60, **options):
        """A command that starts a fault, or ends one the run needs ended. What
        only cleans up goes through ex: a restart may have taken what it undoes."""
        result = self.ex(*args, timeout=timeout, **options)
        if result.returncode:
            self.not_applied(" ".join(args[:4]))
        return result

    def router(self, state):
        self.must(DEVICE_CMD, "router", state)

    def signal(self, sig, *patterns, must=True):
        """To whichever of them are running; the run may have ended by a later
        Ctrl-C of two, which is not `must`."""
        patterns = patterns or (TOOL,)
        hit = [self.ex("pkill", f"-{sig}", "-f", pattern).returncode == 0 for pattern in patterns]
        if must and not any(hit):
            self.not_applied(f"{sig} to a run not running")

    @staticmethod
    def lasted(seconds, held):
        """Until the fault has lasted `seconds` since it took hold (`held`)."""
        time.sleep(max(0.0, (held.at or time.time()) + seconds - time.time()))

    def fault(self, fault, arg, since, headers, stop=None, held=None):
        """The fault, now, its first moment come already at its point where it
        is one of FIRST_MOMENT's (watch): what follows that, and its end.
        `stop`: set once the run it came in has ended. `held` (hold): when it
        took hold, called here for a fault begun here, once what makes it is done."""
        held = held or fault_points.Landing()
        if fault == "outage":
            self.lasted(arg, held)
            self.router("on")
        elif fault == "readdress":
            # The router forgets the device's address and gives it another when
            # it next asks (wifi-root readdress): .55, or .50 from there.
            address = self.address()
            moved = f"{NET}.{55 if int(address.rsplit('.', 1)[1]) < 55 else 50}"
            self.must("/opt/autoflash-emu/bin/wifi-root", "readdress", moved)
            self.notes["moved_from"] = address
        elif fault == "deviceoff":
            if arg == UNSEEN_OFF and self.sc["step"] in REVIVE_STEPS:
                self.off_until_asked(stop or threading.Event())
            else:
                self.lasted(arg, held)
                self.must(DEVICE_CMD, "on")
        elif fault == "cancel":
            self.lasted(1, held)
            self.signal("INT", must=False)
        elif fault == "ctrlc" and arg == "apart":
            self.lasted(11, held)
            self.signal("INT", must=False)
        elif fault == "ctrlc" and arg == "countdown":
            deadline = time.time() + 900
            while time.time() < deadline:
                text = self.current_run(since, headers) or ""
                if "You pressed Ctrl-C" in text:
                    time.sleep(3)
                    self.signal("INT", must=False)
                    self.notes["countdown_pressed"] = True
                    break
                time.sleep(0.5)
        elif fault == "sleep":
            # The computer asleep: nothing of it on the network, and everything
            # of the run stopped, then all back at once.
            self.lasted(arg, held)
            self.signal("CONT", *SIGNALLED["sleep"], must=False)
            self.online()
        elif fault == "fallback":
            # The home network gone long enough for the device to raise its own;
            # the person joins that as soon as it appears, before being asked.
            ends = time.time() + arg
            joined = None
            while time.time() < ends:
                network = self.ex("cat", "/run/autoflash-emu/softap").stdout.strip()
                if network and not joined:
                    time.sleep(5)
                    result = self.ex("/opt/autoflash-emu/bin/wifi-root", "join", network, timeout=90)
                    joined = network
                    self.joined = network
                    self.say(f"PERSON: joined {network} before being asked (rc {result.returncode})")
                    if result.returncode:
                        self.not_applied(f"joining {network}")
                    else:
                        self.notes["joined_early"] = network
                time.sleep(2)
            self.router("on")
            if not joined:
                self.notes["no_own_network"] = True
        elif fault == "pcoff":
            self.lasted(arg, held)
            self.online()
        elif fault == "weak":
            self.lasted(arg, held)
            self.weak_over()
        elif fault == "blips":
            # Two short outages in one transfer, at 10% and 90% of its data
            # (BLIP_STEPS).
            self.lasted(arg, held)
            self.router("on")
            step = self.sc["step"]
            what = {"what": BLIP_PLAN[step]} if step in BLIP_PLAN else {}
            second = self.watch([{"moved": 90, **what}], [end_mark(step)], stop or threading.Event(), time.time(),
                                fault)
            if second["state"] == "reached":
                self.say("FAULT blips: the second, at 90% of its data")
                held = self.hold(fault, step, self.sc["at"], since)
                held.took(second["acted_at"])
                self.lasted(arg, held)
                self.router("on")
            elif second["state"] != "failed":   # noted as it failed (watch)
                self.not_applied(NO_SECOND_BLIP)
        elif fault == "lossy":
            # One packet in ten lost, as "weak", for the rest of the phase:
            # until its step is done, or its run ends.
            self.watch([end_mark(self.sc["step"])], [], stop or threading.Event(), since)
            self.weak_over()
        elif fault == "corrupt":
            few = STEP_OF.get(self.sc["step"], self.sc["step"]) in FEW_PACKETS
            chosen = fault_points.moved_in_step(self.current_events(since, headers) or [])
            filters = fault_verdicts.corrupt_filters(chosen, 2 if few else 20)
            # All in one go: one call each would take a second, most of a short step.
            self.ex("sh", "-c", "; ".join(
                f"tc filter add dev tap0 {way} pref {pref} {words}" for way, pref, words in filters))
            # On until a packet has been changed, or the step is done: a step
            # may send little (the bootloader, a plan), or begin by sending the
            # installer again. Looked at often, so a changed packet or two is
            # all there is.
            off = "; ".join(f"tc filter del dev tap0 {way} pref {pref}" for way, pref, _ in filters)
            end = end_mark(self.sc["step"])

            def ended():
                events = self.current_events(since, headers) or []
                return fault_points.told(events, end) is not None or fault_points.told(events, {"event": "ended"}) is not None
            look = fault_verdicts.corrupt_look("tap0", off)
            shown = fault_verdicts.corrupt_until_changed(lambda: self.ex("sh", "-c", look).stdout, ended)
            self.ex("sh", "-c", off)
            fault_verdicts.note_corrupted(self.notes, shown, chosen, self.current_events(since, headers) or [], end)
        elif fault == "second":
            # A second window, same command, while this one works; marked as
            # the suite's (emulator_stats.mark). It is refused as it reaches the
            # lock, some seconds after it starts: held to its step by when it
            # has been, late if anything. One not refused, by its start: that
            # is the tool's failure, whatever the step was by the time it ended.
            started = time.time()
            out = sh("docker", "exec", "-u", f"{os.getuid()}:{os.getgid()}", "-w", "/work",
                     "-e", "HOME=/tmp", "-e", "AUTOFLASH_EMU_SUITE",
                     "-e", f"AUTOFLASH_EMULATOR_URL=http://localhost:{8080 + self.n}",
                     "-e", "AUTOFLASH_EMULATOR_SUDO_PASSWORD=autoflash",
                     # A readout asks eWeLink for the device before it holds it.
                     *(arg for key, value in (STUB_ENV.items() if STUB_CLOUD else ()) for arg in ("-e", f"{key}={value}")),
                     name(self.n), "timeout", "150",
                     "/opt/venv/bin/python", TOOL, *(["readout"] if is_readout(self.sc["route"]) else ["run"]),
                     "--unattended", "--env-file", "/tmp/autoflash-unattended.env",
                     *([] if is_readout(self.sc["route"]) else ["--firmware", self.target]), timeout=200)
            said = re.sub(r"\s+", " ", re.sub(r"\x1b\[[0-9;]*m", "", out.stdout + out.stderr))
            self.notes["second_refused"] = "another run is converting this device" in said
            held.took(time.time() if self.notes["second_refused"] else started)
            self.say("SECOND RUN: " + said[-600:])
        elif fault == "diskfull":
            pid = self.ex("pgrep", "-f", "-o", TOOL).stdout.strip()
            # As the tool's user: the emulator's root has no CAP_SYS_RESOURCE, so
            # may not touch another user's limits. The soft limit only, or
            # that user could not raise it again.
            limit = f"--fsize={fault_verdicts.DISKFULL_LIMIT}:"
            if self.must("prlimit", f"--pid={pid}", limit, as_tool=True).returncode:
                return
            held()
            self.notes["diskfull_pid"] = pid
            self.notes["disk_filled"] = fault_verdicts.until_refused(
                lambda: self.current_run(since, headers) or "", lambda: stop is not None and stop.is_set())
            self.ex("prlimit", f"--pid={pid}", "--fsize=unlimited:", as_tool=True)
        elif fault == "token":
            # Beside the run, so not given the stub's address as the run is.
            stub = (" ".join(f"{key}={value}" for key, value in STUB_ENV.items()) + " && " if STUB_CLOUD else "")
            out = self.must("sh", "-c", "cd /work && set -a && . /tmp/autoflash-unattended.env && " + stub +
                            "/opt/venv/bin/python -c 'import os; from tools.ewelink.get_device_key import login; "
                            "login(os.environ[\"EWELINK_EMAIL\"], os.environ[\"EWELINK_PASSWORD\"], \"+44\", \"eu\"); "
                            "print(\"logged in again\")'", timeout=60)
            held()   # signed in by then: late if anything
            self.notes["token"] = (out.stdout + out.stderr).strip()[-200:]
        elif fault == "ownnet" and arg == "given":
            # The home network gone until the run, on the installer's own
            # network (joined as it asked), gives the installer the Wi-Fi;
            # back then, so the installer joins with what it is given.
            threading.Thread(target=self.when_marked, daemon=True,
                             args=(since, GIVEN_JOINED,
                                   lambda: self.notes.__setitem__("installer_given_wifi", True))).start()
            self.say("FAULT: the home network gone until the installer is given the Wi-Fi on its own")
            giving = self.when_marked(since, GIVING_WIFI, lambda: None, limit=900)
            self.router("on")
            if giving:
                self.notes["wifi_given"] = True
            else:
                self.notes["no_own_network"] = True
        elif fault == "ownnet":
            # The helper's writes through the installer's own network (the
            # fallback, below); and, on it, when the run gets that far: the run
            # cut off as they begin, or this computer back on the home network.
            marks, act = {"cut": (WRITES_BEGIN[self.target], self.cut_run),
                          "dropupload": (WRITES_BEGIN[self.target] + [{"moved": DROPPED_AT}], self.drop_join),
                          "restart": (WRITES_BEGIN[self.target] + RESTARTS.get(self.target, []),
                                      self.cut_run)}[arg]
            threading.Thread(target=self.when_marked, args=(since, marks, act), daemon=True).start()
            self.fault("fallback", 150, since, headers, stop=stop, held=held)
        elif fault == "seven" and arg == "times":
            # Held to its step by when the first of the seven began, as the
            # emulator says just before it.
            out = self.must("sh", "-c", f"date +%s.%N; exec {DEVICE_CMD} cycle 7", timeout=300)
            if out.returncode == 0:
                held.took(float(out.stdout.split()[0]))
            self.notes["seven_times"] = True
        elif fault == "nohook":
            pass  # the run's own condition (run_tool): there is nothing to do to it

    def when_marked(self, since, marks, act, limit=1800):
        """Once the scenario's runs since `since` reach `marks`
        (fault_points.Watch, through their events, followed here: nothing it
        acts on is over in a moment): act(). False if they did not within
        `limit` seconds, or the scenario ended first."""
        watch = fault_points.Watch(marks, str(self.state / "work/captures"), str(self.state / "logs/uart.log"),
                                   since, within_run=False)
        deadline = time.time() + limit
        while time.time() < deadline and not getattr(self, "ended", False):
            if watch.poll() == "reached":
                act()
                return True
            time.sleep(0.3)
        return False

    def cut_run(self):
        self.say("FAULT: the tool killed as the helper's writes begin")
        self.signal("KILL", *HELPERS, TOOL)
        self.notes["cut_after_upload"] = True

    def drop_join(self):
        self.must("/opt/autoflash-emu/bin/wifi-root", "home", timeout=60)
        self.say("FAULT: this computer back on the home network, off the device's")
        self.notes["dropped_off"] = True
        self.dropped = True  # the person stand-in joins again when asked

    @staticmethod
    def each(*steps):
        """Each of `steps`, whatever became of those before it; the first's
        error, where one failed, raised after the last."""
        failed = []
        for step in steps:
            try:
                step()
            except Exception as exc:  # noqa: BLE001 - raised below, the rest done
                failed.append(exc)
        if failed:
            raise failed[0]

    def online(self):
        """The computer back on the network (OFFLINE): each rule gone whatever
        became of the others. Where Docker does not say where the device is,
        those of the address it starts at, and that raised after."""
        silent = None
        try:
            device = self.address()
        except emulator_harness.DockerSilent as exc:
            device, silent = DEVICE_IP, exc

        def gone(chain, *rule):
            while self.ex("iptables", "-D", chain, *(word.replace("{device}", device) for word in rule)).returncode == 0:
                pass
        self.each(*(functools.partial(gone, *rule) for rule in OFFLINE))
        if silent:
            raise silent

    def weak_over(self):
        """The computer's network no longer weak (COMMANDS)."""
        self.each(lambda: self.ex("tc", "filter", "del", "dev", "tap0", *WEAK_INGRESS.split()),
                  lambda: self.ex("tc", "qdisc", "del", "dev", "tap0", "root"))

    def screen_result(self):
        """How the last run ended, as both suites judge it (fault_verdicts.run_result)."""
        return fault_verdicts.run_result(Path(self.log).read_text(encoding="utf-8", errors="replace"))

    def person(self, stop):
        """attend(), the helper thread's: any error ends it, kept for go() to raise
        at the end of the scenario (a HARNESS-ERROR where it is Docker's), as no
        join or home it never delivered is a verdict on the device."""
        self.silence.watching(lambda: self.attend(stop))

    def attend(self, stop):
        """As a person at the computer would: join the device's own network when
        the run says to - again if dropped off it, while the run still asks -
        and go back to the home one when it says that, or when the network it
        is on goes (as a computer's Wi-Fi does by itself)."""
        seen = {}  # log -> (joins, backs) already acted on, or there before
        switching = fault_verdicts.Switching(lambda: self.ex(DEVICE_CMD, "restart"), self.say, self.notes)
        joined = None
        wanted = None  # (log, the name told) while the run asks for a join
        gone_since = None
        silent = 0  # looks in a row the device has not answered on its network
        while not stop.is_set():
            if getattr(self, "dropped", False):
                joined = self.joined = None
                self.dropped = False
            joined = joined or getattr(self, "joined", None)
            on_air = self.ex("cat", "/run/autoflash-emu/softap").stdout.strip()
            if joined:
                if on_air:
                    gone_since = None
                elif gone_since is None:
                    gone_since = time.time()
                elif time.time() - gone_since > 5:
                    self.ex("/opt/autoflash-emu/bin/wifi-root", "home", timeout=60)
                    self.say(f"PERSON: {joined} gone; this computer back on the home network by itself")
                    joined = self.joined = None
                    gone_since = None
            if joined and on_air and wanted:
                # Dropped off a network that came back by the same name - the
                # device restarted on it (the installer into Tasmota, say), too
                # quickly to be seen gone: joined again while the run asks.
                gateway = self.ex("cat", f"{ROUTER}/gateway").stdout.strip() or "192.168.4.1"
                silent = 0 if self.ex("ping", "-c1", "-W1", gateway).returncode == 0 else silent + 1
                if silent >= 5:  # about 15 s: not a moment's drop as Tasmota tests the details
                    self.say(f"PERSON: dropped off {joined}; joining it again")
                    joined = self.joined = None
                    silent = 0
            else:
                silent = 0
            # As run_logs read it: the tool moves a run filed as unidentified
            # under its device's MAC once it knows it, so the path may be gone.
            for written, log, text in run_logs(self.state):
                if written < self.started:
                    continue
                asks = run_asks(log, text)
                joins, backs = asks["joins"], asks["backs"]
                if seen.get(log, (None,))[0] != asks["from"]:
                    # History from before this scenario - or before its events
                    # began, the log carried on by this checkout's tool.
                    seen[log] = (asks["from"], len(joins), backs)
                    switching.there_before(log, asks)
                    continue
                _, done_joins, done_backs = seen[log]
                if len(joins) > done_joins:
                    wanted = (log, joins[-1])
                    stop.wait(8)  # a person takes a moment
                if backs > done_backs:
                    wanted = None
                    if joined:
                        self.ex("/opt/autoflash-emu/bin/wifi-root", "home", timeout=60)
                        self.say("PERSON: back on the home network")
                        joined = self.joined = None
                seen[log] = (asks["from"], len(joins), backs)
                switching.act(log, asks, stop)
                if wanted and wanted[0] == log and asks["ended"]:
                    wanted = None  # the run that asked is over
            if wanted and not joined:
                # The network picked from the list once it shows: the run may
                # give a pattern (tasmota-ABCDEF-NNNN) or two names.
                on_air = self.ex("cat", "/run/autoflash-emu/softap").stdout.strip()
                if on_air:
                    result = self.ex("/opt/autoflash-emu/bin/wifi-root", "join", on_air, timeout=90)
                    self.say(f"PERSON: joined {on_air} (as told: {wanted[1]}; rc {result.returncode})")
                    if result.returncode == 0:
                        joined = on_air
                        self.notes.setdefault("joined", []).append(on_air)
                    else:
                        stop.wait(5)
            stop.wait(2)
        if joined:
            self.ex("/opt/autoflash-emu/bin/wifi-root", "home", timeout=60)

    def go(self):
        monitor = DeviceMonitor(self)
        if starts_online(self.sc) and not NO_CLOUD and not STUB_CLOUD:
            # The turn before the run, not beside it: A1 looks the device up in
            # eWeLink within seconds of starting, and finds it offline if it
            # is still waiting for its turn then.
            self.say("CLOUD: waiting for a turn before starting")
            # Last in the queue: a run under way that needs the cloud cannot
            # wait as long as one not started yet can, and this turn lasts.
            wait_for_turn(self, CLOUD.STARTING, lambda: False)
            monitor.preheld = True
        monitor.start()
        self.started = time.time()
        uart, stub = self.state / "logs/uart.log", self.state / "logs/stub.log"
        self.uart_from = uart.stat().st_size if uart.exists() else 0  # this scenario's networks: from here
        self.stub_from = stub.stat().st_size if stub.exists() else 0
        self.person_thread = threading.Thread(target=self.person, args=(self.attending,), daemon=True)
        try:
            self.memory = MemoryWatch()
            self.memory.start()
            # As the Beken suite's: the person is started inside, and however the work ends it is told
            # it is over and waited for, bounded; its error is raised at the end where the work did not.
            try:
                with self.silence.helping(self.person_thread, self.attending, self.notes, self.say):
                    return self.go_watched()
            except emulator_harness.EmulatorLost as lost:
                return self.finish_lost(lost)
        finally:   # a clean-up: each step whatever the one before did, the cloud's turn given back
            emulator_harness.cleaned_up(self.say, self.attending.set, monitor.stop.set,
                                        lambda: device_internet(self.n, False, quick=True),
                                        lambda: CLOUD.release(self.n))

    def end_person(self):
        """The person ended and waited for, its error (Docker not answering, say) raised:
        no judge of the device. Before keep() records a row, so the one row is the
        worker's HARNESS-ERROR, not a verdict and then another. go()'s helping()
        joins it again at the end, at no cost."""
        self.attending.set()
        if self.person_thread is None:
            self.silence.raise_if()
        else:
            self.silence.joined(self.person_thread)

    def go_watched(self):
        sc = self.sc
        route, step = sc["route"], sc["step"]
        if sc["at"] in fault_points.SETTINGS_POINTS:
            return self.go_settings()
        if route == READOUT_ALL:
            return self.go_readout_all()
        if is_readout(route):
            return self.go_readout()
        if sc["fault"] == "legacy":
            return self.go_legacy()
        if sc["fault"] == "lostapp":
            return self.go_lostapp()
        if sc["fault"] == "notemplate":
            return self.go_notemplate()
        if sc["fault"] == "bootloop":
            return self.go_bootloop()
        if sc["fault"] == "safemode":
            return self.go_safemode()
        if sc["fault"] == "ownbuild":
            return self.go_ownbuild()
        if sc["fault"] == "badimage":
            return self.go_badimage()
        if sc["fault"] == "recordfail":
            return self.go_recordfail()
        if route == "installer>sonoff":
            return self.go_back_to_sonoff()
        if sc.get("putback"):
            return self.go_putback()
        source = start_of(sc)
        self.target = C2_ROUTES[route] if step == "C2" else ROUTES[route][1]
        fault, arg = sc["fault"], sc["arg"]
        first_fault = ("deviceoff", 1) if (fault, arg) == ("nohook", "cut") else (fault, arg)
        stop = threading.Event()
        since = time.time()
        injector = threading.Thread(target=self.inject, args=(since, None, stop, *first_fault), daemon=True)
        injector.start()
        results = [(self.run_tool(self.target, source=source, fresh=source is None), None)]
        results[-1] = (results[-1][0], self.screen_result())
        stop.set()
        injector.join(fault_wait(arg))  # what the fault did is part of the verdict
        if self.fired is None:
            return self.again(results, self.target, [], untried=self.unfired())
        if fault == "crash":
            time.sleep(arg)
        if sc.get("then") == ELSEWHERE:
            self.elsewhere()
            if asks_instead(sc):
                # Run once: it must stop asking, nothing more written.
                results.append((self.run_tool(self.target, [], firmware=False), None))
                results[-1] = (results[-1][0], self.screen_result())
                last = Path(self.log).read_text(encoding="utf-8", errors="replace").split("--- ")[-1]
                asked = bool(ONLY_THERE.search(last)) and UNATTENDED_STOP in last
                return self.finish(results, None if asked else "FAIL-NOT-ASKED", asked=asked)
            # Carried on by its record: given no firmware, it ends where elsewhere_end says.
            return self.again(results, elsewhere_end(sc), [], firmware=False)
        target = OTHER.get(self.target, self.target) if (fault, arg) == ("cancel", "switch") else self.target
        extra = ["--new"] if (fault, arg) == ("cancel", "new") else []
        return self.again(results, target, extra)

    def go_settings(self):
        """A conversion with its fault at the read of Sonoff's settings
        (fault_points.settings_scenarios), as the Beken suite's
        settings_scenario: of a device fresh from Sonoff's firmware, read out,
        so with a backup of its settings as they were, and given a setting
        since. Where the setting is changed again after the read (CHANGED),
        the device is switched off and on first, which starts Sonoff's firmware
        while nothing is written over it. Then again, as a person would, until
        the device is converted, which must have the setting last made
        (settings_wrong)."""
        from tools.repo import emulator_check
        sc = self.sc
        self.target = "sonoff"   # until it is read out
        results = [(self.run_tool("readout", fresh=True), None)]
        results[-1] = (results[-1][0], self.readout_result())
        self.set_up_runs, self.backup_taken = 1, fault_verdicts.backup_files(emulator_check.records_of(self.n))
        problem = (f"the readout before it ended with exit status {results[-1][0]}" if results[-1][0] else
                   "the readout before it kept no backup" if not self.backup_taken else
                   self.given_in_app(emulator_check.MOVED_INCHING if sc.get("then") == fault_points.CHANGED
                                     else emulator_check.GOES_OFF))
        if problem:
            self.notes["set_up"] = problem
            return self.set_up_missed(results)
        self.target = ROUTES[sc["route"]][1]
        fault, arg = sc["fault"], sc["arg"]
        stop = threading.Event()
        # Its run writes a log of its own, as go_back_to_sonoff's.
        injector = threading.Thread(target=self.inject, args=(time.time(), 0, stop, fault, arg), daemon=True)
        injector.start()
        results.append((self.run_tool(self.target), None))
        results[-1] = (results[-1][0], self.screen_result())
        stop.set()
        injector.join(fault_wait(arg))
        if self.fired is None:
            return self.again(results, self.target, [], untried=self.unfired())
        if fault == "crash":
            time.sleep(arg)
        if sc.get("then") == fault_points.CHANGED:
            self.say("PERSON: the device switched off and on, and its setting changed in the app")
            self.ex(DEVICE_CMD, "restart")
            if problem := self.given_in_app(emulator_check.GOES_OFF):
                self.not_applied(f"the setting changed after the read: {problem}")
        return self.again(results, self.target, [])

    def given_in_app(self, width):
        """Inching of `width` ms set on Sonoff's firmware in the app, at the
        stub (emulator_check.params_in_app), which waits for the device to be
        online there; what is wrong where it is not taken."""
        from tools.repo import emulator_check
        try:
            (deviceid,) = json.loads((self.state / "stub-reported.json").read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            return f"the device told the stub no id: {exc}"
        return emulator_check.params_in_app(self.n, deviceid, Path(self.log).with_name("app.log"),
                                            emulator_check.inching_params(DEVICE, width))

    def settings_wrong(self, firmware):
        """The verdict where the device, converted to `firmware`, has not the
        setting last made in Sonoff's, or its backup is not as the readout left
        it (fault_verdicts.settings_verdict); None for neither."""
        from tools.repo import emulator_check
        problem = emulator_check.setting_problem(DEVICE, f"127.0.0.1:{8080 + self.n}", firmware,
                                                 Path(self.log).with_name("settings.log"))
        return fault_verdicts.settings_verdict(problem, emulator_check.records_of(self.n), self.backup_taken, self.notes)

    def go_back_to_sonoff(self):
        """The way back to Sonoff's firmware from the installer (installer>sonoff):
        a conversion to Tasmota from the saved device past D5, killed once S1
        has written over Sonoff's settings (BACK_FROM); then the tool run again
        to Sonoff's firmware (--new), the scenario's fault at its point of R1;
        then again, as a person would, until the device runs Sonoff's firmware,
        which must then be as its backup has it (sonoff_not_whole)."""
        sc = self.sc
        source, self.target = start_of(sc), "tasmota"   # until its first run is cut
        stop, cut = threading.Event(), {}

        def first_cut(since):
            cut["fired"] = self.inject(since, None, stop, "crash", 1, False, *BACK_FROM)
        injector = threading.Thread(target=first_cut, args=(time.time(),), daemon=True)
        injector.start()
        results = [(self.run_tool("tasmota", source=source), None)]
        results[-1] = (results[-1][0], self.screen_result())
        stop.set()
        injector.join(fault_wait(1))
        if not cut.get("fired"):
            return self.set_up_missed(results)
        time.sleep(1)
        self.target, self.set_up_runs = "sonoff", len(results)
        fault, arg = sc["fault"], sc["arg"]
        stop = threading.Event()
        # A --new run writes a log of its own: its first header is the one to wait for.
        injector = threading.Thread(target=self.inject, args=(time.time(), 0, stop, fault, arg), daemon=True)
        injector.start()
        results.append((self.run_tool("sonoff", ["--new"]), None))
        results[-1] = (results[-1][0], self.screen_result())
        stop.set()
        injector.join(fault_wait(arg))
        if self.fired is None:
            return self.again(results, "sonoff", [], untried=self.unfired())
        if fault == "crash":
            time.sleep(arg)
        return self.again(results, "sonoff", [])

    def go_putback(self):
        """Tasmota put back where Sonoff's firmware cannot be put together
        (put_back_scenarios): the way back to it from Tasmota with no backup
        here (nobackup>sonoff) killed at PUT_BACK_FROM; then run again with
        no Sonoff identity to be had (--simulate-no-identity), the
        scenario's fault at its point of what puts Tasmota back - handed
        back to its safeboot (T2), or its safeboot and settings written
        again (S1) - and again, as a person would, until the device runs
        Tasmota. Never given a firmware: the run goes on to Tasmota by
        itself, as it says (sonoff.put_back)."""
        sc = self.sc
        source = start_of(sc)
        stop, cut = threading.Event(), {}

        def first_cut(since):
            cut["fired"] = self.inject(since, None, stop, "crash", 1, False, *PUT_BACK_FROM[sc["putback"]])
        injector = threading.Thread(target=first_cut, args=(time.time(),), daemon=True)
        injector.start()
        self.target = "sonoff"
        results = [(self.run_tool("sonoff", source=source), None)]
        results[-1] = (results[-1][0], self.screen_result())
        stop.set()
        injector.join(fault_wait(1))
        if not cut.get("fired"):
            return self.set_up_missed(results)
        time.sleep(1)
        self.target, self.set_up_runs = "tasmota", len(results)
        fault, arg = sc["fault"], sc["arg"]
        stop = threading.Event()
        injector = threading.Thread(target=self.inject, args=(time.time(), self.headers_now(), stop, fault, arg),
                                    daemon=True)
        injector.start()
        results.append((self.run_tool("tasmota", ["--simulate-no-identity"], firmware=False), None))
        results[-1] = (results[-1][0], self.screen_result())
        stop.set()
        injector.join(fault_wait(arg))
        if self.fired is None:
            return self.again(results, "tasmota", [], firmware=False, untried=self.unfired())
        if fault == "crash":
            time.sleep(arg)
        return self.again(results, "tasmota", [], firmware=False)

    def sonoff_not_whole(self):
        """What of Sonoff's firmware the device does not hold as this
        computer's backup has it (sonoff_regions): nothing, once back - but its
        settings, which Sonoff's firmware writes to as soon as it runs; that it
        started on them, joined the Wi-Fi and came online is R2's to show."""
        backups = list(fault_verdicts.records_under(self.state / "work").glob("*/sonoff-backup/flash.bin"))
        if len(backups) != 1:
            return ["no one backup to hold it to"]
        backup, flash = backups[0].read_bytes(), (self.state / "flash.bin").read_bytes()
        return [name for name, start, end in sonoff_regions(backup, espressif_images.layout_of(DEVICE))
                if name != "settings" and flash[start:end] != backup[start:end]]

    def set_up_missed(self, results):
        """A scenario the kill that sets it up never came in
        (go_back_to_sonoff, go_putback): said so, whatever its device ended
        on, as nothing under test was tried, to be run again."""
        return self.finish(results, "NOT-REACHED" if self.notes.get("later_not_reached") else "NOT-FIRED", set_up=True)

    def unfired(self):
        """The verdict of a scenario whose fault never came: its point never
        came in its step (NOT-REACHED, a finding: the notes say what it waited
        for), or it did, and the fault could not be brought (NOT-FIRED)."""
        return "NOT-REACHED" if self.notes.get("not_reached") else "NOT-FIRED"

    def elsewhere(self):
        """This computer's records of the device's runs, and any backup a run
        took, taken away, as on another computer: kept first beside the
        scenario's log (fault_verdicts.go_elsewhere). The runs after
        are judged from here (elsewhere_problem)."""
        self.note_landed()   # by the records that go
        taken = fault_verdicts.go_elsewhere(fault_verdicts.records_under(self.state / "work"),
                                            Path(self.log).parent / "first-computer",
                                            close=lambda command: self.ex(*command))
        self.elsewhere_from = Path(self.log).stat().st_size
        self.notes["elsewhere"] = taken
        self.say("records of the device's runs taken away, as on another computer")

    def go_badimage(self):
        """The step's image sent spoilt by the first run (BAD_IMAGE_STEPS), which
        the device refuses; then the tool run again, as a person would, until
        the device is converted - the image sent again, whole."""
        sc = self.sc
        source, self.target = start_of(sc), ROUTES[sc["route"]][1]
        results = [(self.run_tool(self.target, ["--simulate-bad-image", sc["step"]], source=source), None)]
        results[-1] = (results[-1][0], self.screen_result())
        return self.again(results, self.target, [], untried=None if self.spoilt_sent() else "NOT-FIRED")

    def go_recordfail(self):
        """D5's first write of the device's record, saying Sonoff's firmware is
        written over, failing (--simulate-record-failure): D5 must write
        nothing until it is there - tried again by itself, the bootloader
        written only by the try after (record_first) - and the run convert."""
        sc = self.sc
        source, self.target = start_of(sc), ROUTES[sc["route"]][1]
        results = [(self.run_tool(self.target, ["--simulate-record-failure"], source=source), None)]
        results[-1] = (results[-1][0], self.screen_result())
        if not any("simulated failure (--simulate-record-failure)" in text
                   for made, _, text in run_logs(self.state) if made >= self.started):
            return self.again(results, self.target, [], untried="NOT-FIRED")
        if not record_first([item for _, log, _ in run_logs(self.state) for item in output.events(log.parent)
                             if item.get("at", 0) >= self.started]):
            return self.finish(results, "FAIL-WROTE-FIRST")
        return self.again(results, self.target, [])

    def spoilt_sent(self):
        """Whether a run of this scenario sent its image spoilt, as asked."""
        return any("The image is spoilt, as asked" in text for made, _, text in run_logs(self.state)
                   if made >= self.started)

    def go_legacy(self):
        """An earlier release's run (sc["arg"]) on a device fresh from Sonoff,
        let convert it to the route's first firmware, then this checkout's
        tool again and again, as a person would, until the device is
        converted to the route's target."""
        sc = self.sc
        source, self.target = sc["route"].split(">")
        results = [(self.run_tool(source, fresh=True, code=legacy_tree(sc["arg"])), None)]
        results[-1] = (results[-1][0], self.screen_result())
        self.earlier_release_wrote = {fault_verdicts.filed_as(log): len(text) for _, log, text in run_logs(self.state)}
        if not fault_verdicts.converted(results[-1][1]):
            return self.finish(results, "OLD-RUN-FAILED")
        # Its starting point, not the end: the conversion under test is next.
        results[-1] = (results[-1][0], f"on {dict(tasmota='Tasmota', esphome='ESPHome')[source]}, by {sc['arg']}")
        return self.again(results, self.target, [], code=REPO)

    def go_lostapp(self):
        """A converted device on Tasmota, and what was asked on Reddit: another
        firmware's whole-flash image (ESPHome's factory.bin) uploaded through
        Tasmota's page, which switches to its safeboot for a file that big,
        whose upload takes the image, writes it over Tasmota and refuses it at
        the end. The device then starts the safeboot, even switched off and on.
        Then the tool, as a person would run it, until the device is converted."""
        sc = self.sc
        self.target = sc["route"].split(">")[1]
        # The emulator up with the converted device: asked for what it runs, a
        # run says there is nothing to do.
        results = [(self.run_tool("tasmota", source=start_of(sc)), None)]
        results[-1] = (results[-1][0], self.screen_result())
        if "nothing to convert" not in results[-1][1]:
            return self.finish(results, "NOT-FIRED")
        factory = self.state / "work/captures/esphome-factory.bin"
        factory.write_bytes(esphome_factory_image())
        device = f"http://{self.address()}"
        # From the device's own page, as a browser on it is: Tasmota turns away
        # a request without (CSRF protection).
        page_of = ["curl", "-s", "-e", f"{device}/"]
        self.say("LOSTAPP: Tasmota switched to its safeboot, as its page does for a large file")
        self.ex(*page_of, "-m", "10", f"{device}/u4?u4=fct&api=")
        if not self.until_page("/", "safeboot", 120):
            return self.finish(results, "NOT-FIRED")
        if sc["arg"] == "factory":  # "switched": its Tasmota left as it is
            self.say(f"LOSTAPP: ESPHome's factory image ({factory.stat().st_size} bytes) uploaded to it")
            page = self.ex(*page_of, "-m", "300", "-F", "u2=@/work/captures/esphome-factory.bin",
                           f"{device}/u2?fsz={factory.stat().st_size}", timeout=320).stdout
            self.notes["upload_page"] = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", page))[-300:]
            self.say(f"LOSTAPP: it answered: {self.notes['upload_page'][-120:]}")
            # Seen with Tasmota 15.6.0's safeboot in the emulator: it says the
            # upload worked and writes nothing (app0 unchanged after it); a
            # real one writes the image over Tasmota as it arrives, and checks
            # it only at the end. That, as it is on such a device, whichever
            # safeboot the emulator runs: the device off, the image where
            # Tasmota was, and on again.
            self.starts.starting()
            try:
                # A stop that fails is no start made (never emulator_start_unseen): its own words in the row's error.
                self.starts.stopped_by_suite(lambda: self.crew.stop_containers(name(self.n)))
            except emulator_harness.DockerSilent as exc:
                raise emulator_harness.DockerSilent(f"LOSTAPP: the emulator could not be stopped: {exc}") from exc
            with open(self.state / "flash.bin", "r+b") as flash:
                flash.seek(APP0_OFFSET)
                flash.write(factory.read_bytes())
            self.say("LOSTAPP: off; the image written over Tasmota (app0), as a real safeboot does; on again")
            self.switch_on()
            self.starts.seen()
        else:
            self.say("LOSTAPP: switched off and on")
            self.ex(DEVICE_CMD, "restart")
            time.sleep(5)
        if not self.until_page("/", "safeboot", 120):
            self.say("LOSTAPP: not on its safeboot after all")
            return self.finish(results, "NOT-FIRED")
        self.notes["stuck_on_safeboot"] = True
        results[-1] = (results[-1][0], "on Tasmota's safeboot, Tasmota missing")
        return self.again(results, self.target, [])

    def switch_on(self):
        """The emulator started again on its device's flash as it is, as
        unattended-test.sh starts it: detached, with no API of emu.sh's own,
        which would outlive the scenario (each run starts its own). Raises,
        with what emu.sh said, where it does not start: the scenario is then
        the harness's error, not a fault that never fired."""
        self.crew.register(name(self.n))   # started with --no-api below
        started = sh(str(REPO / "tools/espressif/emulator/emu.sh"),
                     *(["--stub-cloud"] if STUB_CLOUD else ["--cloud", "--yes"]),
                     "--detach", "--no-api", f"--device={MAC}", f"--instance={self.n}", timeout=300)
        if started.returncode:
            said = (started.stdout + started.stderr).strip()[-2000:]
            self.say(f"HARNESS: emu.sh exited {started.returncode} starting the emulator again: {said}")
            raise RuntimeError(f"emu.sh exited {started.returncode}: {said}")

    def address(self):
        """The device's address on the home network, as its router gave it:
        DEVICE_IP, unless a readdress moved it (wifi-root readdress) and the
        device has asked again since."""
        leases = emulator_harness.container_file(name(self.n), f"{ROUTER}/leases")
        log = None if leases is None else self.dhcp_log()   # no second read of what Docker would not say
        if leases is None or self.starts.log_unread:   # not known: never DEVICE_IP as if it were none
            raise emulator_harness.DockerSilent(f"Docker did not say where the device in {name(self.n)} is")
        return fault_verdicts.device_address(leases, log, MAC) or DEVICE_IP

    def tasmota(self, command):
        """What the device's Tasmota answers to `command`, as JSON - or None."""
        url = f"http://{self.address()}"
        out = self.ex("curl", "-s", "-m", "10", "-G", "-e", f"{url}/",
                      "--data-urlencode", f"cmnd={command}", f"{url}/cm").stdout
        try:
            return json.loads(out)
        except ValueError:
            return None

    def release_of(self, firmware):
        """The release of `firmware` the device runs: official Tasmota's, or this
        project's ESPHome's; None if it does not answer as that."""
        return self.tasmota_release() if firmware == "tasmota" else self.esphome_release()

    def esphome_release(self):
        """The release of this project's ESPHome the device runs, as its API
        says (project_version), asked from the emulated computer by the tool
        itself (esphome.api_device_info): the device's API is on that network
        only.  None if it does not answer as this project's.  A few tries: it may be
        starting."""
        code = ("import json, sys; sys.path.insert(0, '/work'); from tools.autoflash import esphome; "
                f"print(json.dumps(esphome.api_device_info({self.address()!r})))")
        for _ in range(3):
            said = self.ex("python3", "-c", code, as_tool=True).stdout.strip().splitlines()
            try:
                info = json.loads(said[-1]) if said else None
            except ValueError:
                info = None
            if isinstance(info, dict):
                if info.get("project_name") != DEVICE.esphome_project:
                    return None   # not this project's ESPHome
                return info.get("project_version") or None
            time.sleep(5)
        return None

    def tasmota_release(self):
        """The release of official Tasmota the device runs, as its version says
        (16.0.0(release-tasmota32)); None if it does not answer as one."""
        version = ((self.tasmota("Status 2") or {}).get("StatusFWR") or {}).get("Version", "")
        found = re.match(r"(\d+(?:\.\d+)+)\(release-tasmota", version)
        return found.group(1) if found else None

    def template_ok(self):
        """Whether the device runs Tasmota with its own template, asked a few
        times: it may still be starting."""
        for _ in range(6):
            template, module = self.tasmota("Template"), self.tasmota("Module")
            if isinstance(template, dict) and isinstance(module, dict):
                self.notes["template"] = template.get("NAME")
                return own_template(template, module)
            time.sleep(5)
        return False

    def go_notemplate(self):
        """A converted device on Tasmota whose template a person replaced with
        Tasmota's generic one - which switches nothing (firmware-liberator discussion
        #8) - having set it up for themselves (an MQTT host). Then the tool:
        to Tasmota it gives the template alone, the MQTT host kept; to the
        others it leaves Tasmota as from any converted device, never by X1."""
        self.target = self.sc["route"].split(">")[1]
        results = [(self.run_tool("tasmota", source=start_of(self.sc)), None)]
        results[-1] = (results[-1][0], self.screen_result())
        if "nothing to convert" not in results[-1][1]:
            return self.finish(results, "NOT-FIRED")
        generic = json.dumps({"NAME": "Generic", "GPIO": [0] * 22, "FLAG": 0, "BASE": 1}, separators=(",", ":"))
        self.say("NOTEMPLATE: the generic template and an MQTT host set, as a person might")
        self.tasmota(f"Backlog MqttHost {NOTEMPLATE_MQTT_HOST}; Template {generic}; Module 0")
        deadline = time.time() + 120
        while time.time() < deadline:
            time.sleep(5)
            template = self.tasmota("Template")
            if isinstance(template, dict) and template.get("NAME") == "Generic":
                break
        else:
            self.say("NOTEMPLATE: the device did not take the generic template")
            return self.finish(results, "NOT-FIRED")
        results[-1] = (results[-1][0], "on Tasmota, without the device's template")
        return self.again(results, self.target, [])

    def go_bootloop(self):
        """A device converted to Tasmota, then put through what Tasmota does
        at the sixth start in a row within 10 s of the last: taking that for
        a boot loop, it goes over to its fallback module - Generic, unless
        the device's own template is set there - keeping its Wi-Fi. Left on
        Generic, the device switches nothing (firmware-liberator discussion #8).

        Done here as Tasmota would, by `Module` to the fallback `Module2`
        names: Tasmota counts those starts in RTC memory, which the emulator
        loses at every restart (device-supervisor starts QEMU afresh). The
        restarts themselves would also do harm a real device may not: each
        start ending before 8 s counts as a quick power cycle, kept in flash,
        and at the seventh Tasmota erases every setting, its Wi-Fi too."""
        route = self.sc["route"]
        source, self.target = start_of(self.sc), ROUTES[route][1]
        results = [(self.run_tool(self.target, source=source), None)]
        results[-1] = (results[-1][0], self.screen_result())
        while not fault_verdicts.converted(results[-1][1]) and self.another_run(results):
            results.append((self.run_tool(self.target), None))
            results[-1] = (results[-1][0], self.screen_result())
        self.target_final = self.target
        if not fault_verdicts.converted(results[-1][1]):
            return self.finish(results, None)
        fallback = self.tasmota("Module2")
        fallback = fallback.get("Module2") if isinstance(fallback, dict) else None
        if not isinstance(fallback, dict) or len(fallback) != 1:
            self.say(f"BOOTLOOP: the device did not say its fallback module ({fallback})")
            return self.finish(results, "NOT-FIRED")
        (number, name), = fallback.items()
        self.notes["fallback_module"] = name
        self.say(f"BOOTLOOP: the device goes over to its fallback module, {name} ({number})")
        self.tasmota(f"Module {number}")
        time.sleep(15)  # Module restarts the device; template_ok waits on from there
        return self.finish(results, None)

    def ports_open(self, *ports):
        """Which of `ports` the device takes a connection on now."""
        probe = ("import socket, sys\n"
                 "for port in sys.argv[2:]:\n"
                 "    try:\n"
                 "        socket.create_connection((sys.argv[1], int(port)), timeout=2).close()\n"
                 "        print(port)\n"
                 "    except OSError:\n"
                 "        pass\n")
        out = self.ex("python3", "-I", "-c", probe, self.address(), *map(str, ports)).stdout
        return {int(port) for port in out.split()}

    def go_safemode(self):
        """A device converted to ESPHome, then switched off within a minute of
        starting ten times in a row: ESPHome takes that for a boot loop and
        starts in safe mode - Wi-Fi and its update service only, no page, no
        relay - for five minutes, then restarts as itself. All the network
        sees is the update service, as the mover has. Then the tool, to
        ESPHome, Tasmota or Sonoff.

        ESPHome keeps its count in flash, so the emulator keeps it too. Each
        start counts as it begins, before Wi-Fi: cut once the update service
        answers. A normal start has its page up by then; safe mode never."""
        self.target = self.sc["route"].split(">")[1]
        results = [(self.run_tool("esphome", source=start_of(self.sc)), None)]
        results[-1] = (results[-1][0], self.screen_result())
        if "nothing to convert" not in results[-1][1]:
            return self.finish(results, "NOT-FIRED")
        cuts, service = 0, esphome_ota.port_for(DEVICE.family)
        while True:
            deadline, open_now = time.time() + 50, set()
            while time.time() < deadline and service not in open_now:
                time.sleep(0.5)
                open_now = self.ports_open(service, 80)
            if service not in open_now:
                self.say(f"SAFEMODE: ESPHome did not answer within 50 s of starting ({cuts} cuts)")
                return self.finish(results, "NOT-FIRED")
            time.sleep(2)
            if 80 not in open_now and 80 not in self.ports_open(80):
                break  # in safe mode
            if cuts == 12:
                self.say("SAFEMODE: still starting normally after 12 cuts")
                return self.finish(results, "NOT-FIRED")
            self.ex(DEVICE_CMD, "off"); time.sleep(1); self.ex(DEVICE_CMD, "on")
            cuts += 1
        self.notes["safemode_cuts"] = cuts
        self.say(f"SAFEMODE: in safe mode after {cuts} cuts: its update service only")
        results[-1] = (results[-1][0], "on ESPHome's safe mode")
        return self.again(results, self.target, [])

    def in_computer(self, code, *args, timeout=60):
        """What `code`, run by the tool's Python in the emulated computer - the
        device's API and update service are on its network only - printed last,
        as JSON; None if it printed none."""
        said = self.ex("python3", "-c", "import json, sys; sys.path.insert(0, '/work')\n" + code, *args,
                       timeout=timeout, as_tool=True).stdout.strip().splitlines()
        try:
            return json.loads(said[-1]) if said else None
        except ValueError:
            return None

    def esphome_now(self):
        """When the device's ESPHome says it was built, and what its Calibration
        sensor says: as the tool asks them (esphome.api_device_info,
        calibration_state). Nones where it does not answer."""
        code = ("from tools.autoflash import esphome\n"
                "info = esphome.api_device_info(sys.argv[1])\n"
                "print(json.dumps([info and info['built'], esphome.calibration_state(sys.argv[1])]))")
        return tuple(self.in_computer(code, self.address()) or (None, None))

    def go_ownbuild(self):
        """A device converted to ESPHome, then given a build of its own, as an
        ESPHome builder that adopted it installs one (tools/repo/own_build.py):
        the tool, to ESPHome, must say it is the device's own and leave it be;
        then with --replace-own-build, put the published build back over it,
        its calibration kept (own_build.problem)."""
        self.target = "esphome"
        results = [(self.run_tool("esphome", source=start_of(self.sc)), None)]
        results[-1] = (results[-1][0], self.screen_result())
        if "nothing to convert" not in results[-1][1]:
            return self.finish(results, "NOT-FIRED")
        built, self.notes["calibration"] = self.esphome_now()
        code = ("from tools.autoflash import esphome, esphome_ota, kinds\n"
                "from tools.autoflash.routes.espressif import images\n"
                "from tools.repo import own_build\n"
                "kind, motor = kinds.find(sys.argv[2]), sys.argv[3] == 'motor'\n"
                "image, built = own_build.espressif(images.image_for(*esphome.api_wifi_details(sys.argv[1]), "
                "kind=kind, motor=motor), images.image_pin(kind, motor)['built'])\n"
                "esphome_ota.upload(sys.argv[1], image, port=esphome_ota.port_for(kind.family), timeout=30)\n"
                "print(json.dumps(built))")
        # Made from the build the device was given: a motor copy's is the motor's.
        own = self.in_computer(code, self.address(), DEVICE.key, "motor" if drives_motor() else "relays",
                               timeout=600)
        deadline = time.time() + 180
        while own and built != own and time.time() < deadline:
            time.sleep(5)
            built = self.esphome_now()[0]
        if not own or built != own:
            self.say(f"OWNBUILD: the build of its own never started (said {own}, runs {built})")
            return self.finish(results, "NOT-FIRED")
        self.notes["own"] = own
        self.say(f"OWNBUILD: the device runs a build of its own, built {own}")
        results.append((self.run_tool("esphome"), None))
        results[-1] = (results[-1][0], self.screen_result())
        self.notes["refused"] = "It is a build of its own" in self.last_said()
        self.notes["refused_built"] = self.esphome_now()[0]
        results.append((self.run_tool("esphome", ["--replace-own-build"]), None))
        results[-1] = (results[-1][0], self.screen_result())
        return self.again(results, "esphome", ["--replace-own-build"])

    def go_readout(self):
        """A readout of a device fresh from Sonoff's firmware, found as a person
        without its address would have it found, with the fault in the phase
        under test (READOUT_FAULTS) - the person switching the device off and on
        when the readout asks (person). Then the readout run again, as a
        person would, switching the device off and on where the run says to,
        until a whole readout is kept and the device is back on Sonoff's
        firmware, or MAX_RUNS runs - one whose fault never came too, no other
        brought. Or (tasmota>readout) a readout of a device on Tasmota, at its
        address: its first stage alone, the device left as it was."""
        sc = self.sc
        if sc["route"].split(">")[0] != "sonoff":
            return self.go_readout_converted()
        self.target = "sonoff"   # what the device must end on, by name too
        fault, arg = sc["fault"], sc["arg"]
        stop = threading.Event()
        injector = None
        if fault not in ("none", "badimage"):
            injector = threading.Thread(target=self.inject, daemon=True, args=(time.time(), None, stop, fault, arg))
            injector.start()
        spoil = ["--simulate-bad-image", "readout"] if fault == "badimage" else []
        results = [(self.run_tool("readout", spoil, fresh=True), None)]
        results[-1] = (results[-1][0], self.readout_result())
        stop.set()
        untried = "NOT-FIRED" if fault == "badimage" and not self.spoilt_sent() else None
        if injector:
            injector.join(fault_wait(arg))
            if self.fired is None:
                untried = self.unfired()
            elif fault == "crash":
                time.sleep(arg)
        if sc.get("then") and not untried:
            # Run again at once, the device not switched off and on: on the bridge still.
            self.say(f"PERSON: ran the tool again ({sc['then']}) before switching the device off and on")
            target, _, where = sc["then"].partition("-")
            if where == ELSEWHERE:
                self.elsewhere()
            results.append((self.run_tool(target), None))
            results[-1] = (results[-1][0], self.readout_result())
            # Its report says where it converted from; any stage of the
            # conversions' says it went on as one.
            if REPORT_UNFINISHED.search(self.last_said()) or CONVERSION_STAGE.search(self.last_said()):
                return self.finish_readout(results, "FAIL-TAKEN-FOR-CONVERSION")
        extra = ["--new"] if (fault, arg) == ("cancel", "new") and not untried else []
        while self.another_run(results) and not self.readout_done():
            if self.recover() and self.readout_done():
                break  # read already: it only had to be put back
            again = threading.Event()
            if fault == "double" and not untried and not self.notes.get(fault_verdicts.SECOND_CUT):
                # The second, not brought in the run before: as this one reads again.
                threading.Thread(target=self.inject, daemon=True, args=(
                    time.time(), None, again, fault, arg, False)).start()
            results.append((self.run_tool("readout", extra), None))
            results[-1] = (results[-1][0], self.readout_result())
            again.set()
            extra = []
        return self.finish_readout(results, untried)

    def go_readout_converted(self):
        """A readout of a device converted to Tasmota, at its address: its
        first stage alone (FAIL-READOUT, judged by first_stage_kept), ending
        with no failure (FAIL-EXIT), the device sent nothing (FAIL-SENT) and
        keeping its Tasmota and template (FAIL-DISTURBED)."""
        self.target = "tasmota"
        results = [(self.run_tool("readout", ["--device-ip", self.address()], source=start_of(self.sc)), None)]
        results[-1] = (results[-1][0], self.readout_result())
        sent = any("serve_tasmota_ota.py" in t for m, _, t in run_logs(self.state) if m >= self.started)
        problems = self.first_stage_kept()
        self.notes["readout"] = problems if problems is not None else ["none kept"]
        if sent:
            return self.finish_readout(results, "FAIL-SENT")
        if results[-1][0] != 0:
            return self.finish_readout(results, "FAIL-EXIT")
        if self.notes["readout"]:
            return self.finish_readout(results, "FAIL-READOUT")
        return self.finish_readout(results, None if self.template_ok() else "FAIL-DISTURBED")

    def go_readout_all(self):
        """A readout of every device in the account (cli.py readout --all) the
        stub lists for the scenario (ACCOUNTS), the device fresh from Sonoff's
        firmware among them, each readout sent to the API's own code - with
        the fault, where there is one, in the device's read. Then, as a person
        would, the readout of every device run again until one finishes,
        switching the device off and on where the run says to, or MAX_RUNS runs."""
        sc = self.sc
        self.target = "sonoff"
        fault, arg = sc["fault"], sc["arg"]
        stop = threading.Event()
        injector = None
        if fault != "none":
            injector = threading.Thread(target=self.inject, daemon=True, args=(time.time(), None, stop, fault, arg))
            injector.start()
        judged = []
        results = [self.run_readout_all(judged, fresh=True)]
        stop.set()
        untried = None
        if injector:
            injector.join(fault_wait(arg))
            if self.fired is None:
                untried = self.unfired()
            elif fault == "crash":
                time.sleep(arg)
        while results[-1][0] != 0 and self.another_run(results):
            self.recover()
            results.append(self.run_readout_all(judged))
        if self.advised_to_switch() and self.firmware_now(wait=120) != "sonoff":
            self.say("following the run's advice: the device switched off and on")
            self.ex(DEVICE_CMD, "restart")
        return self.finish_readout_all(results, judged, untried)

    def run_readout_all(self, judged, fresh=False):
        """One run of the readout of every device, and what it did wrong
        (fault_verdicts.readout_api_problems) added to `judged`; its row in
        the results. What the API was asked and kept is kept beside the
        scenario's log, as the next run starts the API afresh."""
        since = time.time()
        code = self.run_tool("readout", fresh=fresh)
        logs = [(m, p, t) for m, p, t in run_logs(self.state) if m >= since]
        run = fault_verdicts.last_run(logs[-1][2]) if logs else ""
        kept = sorted(path.name for path in logs[-1][1].parent.glob("readout*.tar")) if logs else []
        api = Path(self.log).with_name(f"{Path(self.log).stem}-api-{len(judged) + 1}")
        keep_earlier(api)
        if (self.state / "api").is_dir():
            shutil.copytree(self.state / "api", api)
            # And what the API said as it ran: an error that stopped it is
            # seen there (one run: Node 22.14's sqlite refused the database's
            # numbered parameters, and nothing was asked).
            if (self.state / "api-server.out").exists():
                shutil.copy(self.state / "api-server.out", api / "api-server.out")
        problems, summary = fault_verdicts.readout_api_problems(
            run, code == 0, api, len(ACCOUNTS[self.sc["account"]]) + 1, device_product(), "espressif", kept)
        judged.append({"code": code, "problems": problems, **summary})
        if problems:
            self.say(f"READOUT-ALL: {problems}")
        return code, (f"{summary['taken']} taken of {summary['wanted']} wanted, {summary['asked']} asked"
                      + ("" if code == 0 else f"; {self.readout_result()}"))

    def others_file(self):
        """The account's other devices for the stub (AUTOFLASH_EMU_STUB_OTHERS), beside the scenario's log."""
        path = Path(self.log).parent / "others.json"   # as the Beken suite's
        path.write_text(json.dumps(ACCOUNTS[self.sc["account"]], indent=1) + "\n", encoding="utf-8")
        return path

    def enough(self):
        """The API's ENOUGH (AUTOFLASH_API_ENOUGH): in the enough account, the
        device's product model and its first other device's."""
        if self.sc.get("account") != "enough":
            return []
        return [device_product(), ACCOUNTS["enough"][0]["productModel"]]

    def finish_readout_all(self, results, judged, special):
        """A readout of every device's verdict: each run as
        fault_verdicts.readout_api_problems judges it, a finished run at the
        end, and the device on working Sonoff firmware; in the many account,
        NOT-FIRED where the API never answered 429, as its limit was never
        reached."""
        self.ended = True
        left = self.leftovers()
        bad_names = self.name_problems(self.target)
        self.notes["memory"] = self.memory.note()
        self.note_landed()
        self.notes["runs"] = judged
        problems = [problem for run in judged for problem in run["problems"]]
        self.notes["firmware"] = self.firmware_now(wait=120)
        nothing = special   # its fault never brought: said last, so it hides no failure
        if not special or special in fault_verdicts.UNTRIED:
            if self.notes["firmware"] != "sonoff" and self.bricked():
                special = "BRICK"
            elif self.unexpected():
                special = "FAIL-UNEXPECTED"
            elif problems:
                special = problems[0][0]
            elif results[-1][0] != 0:
                special = "FAIL-NOT-FINISHED"
            elif self.notes["firmware"] != "sonoff":
                special = "FAIL-NOT-SONOFF"
            elif bad_names:
                special = "BAD-NAME"
                self.notes["bad_names"] = bad_names
            elif self.screen_problems():
                special = "FAIL-SCREEN"
            elif left:
                special = "LEFTOVER"
            elif self.sc["account"] == "many" and not any(run["429"] for run in judged):
                special = "NOT-FIRED"
            else:
                special = nothing or self.untried(results)
        return self.keep(results, special or "PASS", left)

    def readout_result(self):
        """How the last readout ended, as the results list it."""
        logs = run_logs(self.state)
        run = fault_verdicts.last_run(logs[-1][2]) if logs else ""
        failed = re.findall(r"FAILED: (.*)", run)
        # As the tool logs it, or before 3.0.0 said it on the screen too.
        if re.search(r"Not sent from a test run: kept in |Readout saved in .*, not sent\.", run):
            return "Readout kept, not sent"
        return f"Stopped: {failed[-1].strip()}" if failed else "no readout"

    def to_api(self):
        """Whether this scenario's readout goes to the API beside the emulator:
        the one fresh from Sonoff's firmware with no fault, so both sides of a
        readout are seen as a person's goes; each other is kept unsent, for
        what a fault left of it."""
        return self.sc["route"] == "sonoff>readout" and self.sc["fault"] == "none" and not self.sc.get("then")

    def api_problems(self):
        """What the API beside the emulator was asked and kept of this
        scenario's newest readout (fault_verdicts.readout_api_problems), as
        "VERDICT: why"; [] for nothing wrong, None with no run. What it was
        asked and kept is kept beside the scenario's log."""
        logs = [(m, p, t) for m, p, t in run_logs(self.state) if m >= self.started]
        if not logs:
            return None
        api = Path(self.log).with_name(f"{Path(self.log).stem}-api")
        shutil.rmtree(api, ignore_errors=True)
        if (self.state / "api").is_dir():
            shutil.copytree(self.state / "api", api)
        else:
            api.mkdir()
        if (self.state / "api-server.out").exists():
            shutil.copy(self.state / "api-server.out", api / "api-server.out")
        kept = sorted(path.name for path in logs[-1][1].parent.glob("readout*.tar"))
        problems, _ = fault_verdicts.readout_api_problems(fault_verdicts.last_run(logs[-1][2]), True, api, 1,
                                                          device_product(), "espressif", kept)
        return [f"{verdict}: {why}" for verdict, why in problems]

    def readout_kept(self):
        """What the newest readout.tar this scenario's runs kept lacks of a whole
        readout (fault_verdicts.readout_problems), or None when none kept one;
        sent to the API (to_api), what the API did not take of it whole."""
        if self.to_api():
            return self.api_problems()
        kept = sorted((path.stat().st_mtime, path) for path in
                      fault_verdicts.records_under(self.state / "work").glob(f"*/runs/*/{READOUT}"))
        kept = [path for written, path in kept if written >= self.started]
        return fault_verdicts.readout_problems(kept[-1].read_bytes(), "espressif") if kept else None

    def first_stage_kept(self):
        """What the newest readout.tar this scenario's runs kept lacks of the
        first stage alone of a device on Tasmota (fault_verdicts.first_stage_problems),
        or None when none kept one."""
        kept = sorted((path.stat().st_mtime, path) for path in
                      fault_verdicts.records_under(self.state / "work").glob(f"*/runs/*/{READOUT}"))
        kept = [path for written, path in kept if written >= self.started]
        return fault_verdicts.first_stage_problems(kept[-1].read_bytes(), "tasmota") if kept else None

    def firmware_now(self, wait=0):
        """What the device answers as, as the tool tells (detect.identify), looked
        at until it is Sonoff's firmware or `wait` seconds are up."""
        probe = ("import sys; sys.path.insert(0, '/work'); from tools.autoflash import detect; "
                 "print(detect.identify(sys.argv[1]))")
        deadline = time.time() + wait
        while True:
            found = self.ex("/opt/venv/bin/python", "-c", probe, self.address(), timeout=60,
                            as_tool=True).stdout.strip()
            if found == "sonoff" or time.time() >= deadline:
                return found
            time.sleep(5)

    def readout_done(self):
        """A whole readout kept, and the device back on Sonoff's firmware: given
        two minutes, as it may be starting."""
        return self.readout_kept() == [] and self.firmware_now(wait=120) == "sonoff"

    def finish_readout(self, results, special):
        """A readout scenario's verdict: a whole readout kept and the device on
        working Sonoff firmware, or for one of a converted device, the device as it
        was. `special`, a verdict come to before: as finish."""
        self.ended = True
        left = self.leftovers()
        bad_names = self.name_problems(self.target)
        self.notes["memory"] = self.memory.note()
        self.note_landed()
        converted = self.sc["route"] != "sonoff>readout"
        if not converted:
            problems = self.readout_kept()
            self.notes["readout"] = problems if problems is not None else ["none kept"]
            self.notes["firmware"] = self.firmware_now()
        self.note_ctrl_c()
        if self.sc["fault"] == "readdress":
            self.notes["moved_to"] = self.address()
        # Never tried: said last, so it hides no failure, and nothing of its handling judged.
        never = special in fault_verdicts.UNTRIED
        nothing = special if never else self.untried(results)
        if self.notes.get("firmware") != "sonoff" and self.bricked():
            special = "BRICK"
        elif self.unexpected():
            special = "FAIL-UNEXPECTED"
        elif not special or nothing == special:
            special = None
            if never and not converted and self.notes["readout"] and cut_off([results[-1][1]]):
                special = "NO-INTERNET"   # as finish: no readout, for no fault of the tool's
            elif not converted and self.notes["readout"]:
                # No whole readout kept; or sent, the API's verdict (api_problems).
                first = self.notes["readout"][0].split(":")[0]
                special = first if self.to_api() and first.startswith("FAIL-") else "FAIL-READOUT"
            elif not converted and self.notes["firmware"] != "sonoff":
                special = "FAIL-NOT-SONOFF"
            elif not converted and not nothing and (problem := self.handling_problem(results, True)):
                special = problem
            elif bad_names:
                special = "BAD-NAME"
                self.notes["bad_names"] = bad_names
            elif self.screen_problems():
                special = "FAIL-SCREEN"
            elif left:
                special = "LEFTOVER"
            else:
                special = nothing
        return self.keep(results, special or "PASS", left)

    def until_page(self, path, words, limit):
        """Whether the device's page `path` says `words`, in any case, within `limit` seconds."""
        deadline = time.time() + limit
        while time.time() < deadline:
            url = f"http://{self.address()}"
            page = self.ex("curl", "-s", "-m", "5", "-e", f"{url}/", f"{url}{path}").stdout
            if words.lower() in page.lower():
                return True
            time.sleep(3)
        return False

    def screen_problems(self):
        """What the runs of this checkout's tool left of a stage on their
        screens that they should have taken away (fault_verdicts), kept in the
        notes.  Not an earlier release's (--code= its tree), which is out already;
        a run that puts this checkout back (--code= this checkout) is this checkout's."""
        runs = ("\n" + Path(self.log).read_text(encoding="utf-8", errors="replace")).split("\n--- ")
        ours = "\n".join(run for run in runs[1:] if not earlier_release_run(run.partition("\n")[0]))
        problems = fault_verdicts.screen_problems(ours)
        if problems:
            self.notes["screen"] = problems
        return problems

    def last_said(self):
        """What the last run told the person: the screen it ended on, and its own
        log - which keeps what a question showed while it was asked, gone from
        the screen once an unattended run stops there (seen: "switch the device
        off and on", the advice beside "What now", never followed)."""
        screen = Path(self.log).read_text(encoding="utf-8", errors="replace").split("--- ")[-1]
        logs = run_logs(self.state)
        own = logs[-1][2].split(RUN_STARTED)[-1] if logs else ""
        return re.sub(r"\s+", " ", screen + "\n" + own)

    def advised_to_switch(self):
        """Whether the last run ended saying to switch the device off and on: by
        its events (fault_verdicts.advised_to_switch), or, a release's that writes
        none, by its words (last_said)."""
        logs = run_logs(self.state)
        events = output.events(logs[-1][1].parent) if logs else []
        if events:
            return fault_verdicts.advised_to_switch(fault_verdicts.last_run_events(events))
        return bool(SWITCH_ADVICE.search(self.last_said()))

    def recover(self):
        """What a person does before running the tool again: switch the device
        off and on, where the last run said to, as the Beken suite's recover;
        whether it did. A look at the emulator first, as before a run
        (EmulatorStarts.before_run): one lost from outside ends the scenario
        here, no switch or wait spent on it."""
        self.starts.before_run()
        if not self.advised_to_switch():
            return False
        self.say("following the run's advice: the device switched off and on")
        self.ex(DEVICE_CMD, "restart")
        time.sleep(5)
        return True

    def again(self, results, target, extra, code=None, firmware=True, untried=None):
        """The tool run again, as a person would - switching the device off and
        on, or joining its own network, where the run says to - until the device
        is converted, or MAX_RUNS runs in all. `code`: the first of them from
        there (run_tool), and the rest after it. `firmware`: whether each is
        given the firmware, as a run carried on elsewhere is not. `untried`: why
        the first run's fault never came (unfired), which is said once these
        are over, of a device converted: the run may have stopped before it for
        a reason of its own, and none is brought to them."""
        sc = self.sc
        fault, arg = sc["fault"], sc["arg"]
        first = len(results)
        while not fault_verdicts.converted(results[-1][1]) and self.another_run(results):
            said = self.last_said()
            if not self.recover() and "this computer did not join" in said:
                # Asked for the device's own network, which the person stand-in
                # could not join (it was not there), and nothing else to try.
                self.notes["needs_join"] = True
                break
            stop2 = threading.Event()
            if fault == "double" and not untried and not self.notes.get(fault_verdicts.SECOND_CUT):
                # The second, not brought in the run before (second_cut): at
                # the scenario's point, as this one gets there again.
                threading.Thread(target=self.inject, args=(time.time(), self.headers_now(), stop2,
                                                           fault, arg, False), daemon=True).start()
            results.append((self.run_tool(target, extra, code=code, firmware=firmware), None))
            results[-1] = (results[-1][0], self.screen_result())
            stop2.set()
            extra, code = [], None
            said = re.sub(r"\s+", " ", Path(self.log).read_text(encoding="utf-8", errors="replace").split("--- ")[-1])
            if (fault, arg) == ("cancel", "switch") and "cannot switch to" in said:
                # Refused, as it should be: started again for the other one, as it says.
                self.notes["switch_refused"] = True
                extra = ["--new"]
            elif EARLIER_RUN in said:
                # An earlier release's run that went through a Tasmota part way,
                # which this checkout does not carry on: started again with
                # --new, as it says, from wherever the device is.
                self.notes["earlier_run_new"] = True
                extra = ["--new"]
        # What the device must end on: the last run's target. A run cancelled as it
        # finished converted the device as it was asked, and none followed for `target`.
        self.target_final = target if len(results) > first else self.target
        return self.finish(results, untried, ran=untried is not None)

    def dhcp_log(self):
        """Every address the emulator's router gave the device, and any it gave
        back, as its dnsmasq logged them (container/bin/wifi-root)."""
        return self.starts.dhcp_log()

    def names_seen(self):
        """The names the device went by on the home network (DHCP, in order,
        repeats folded) and the networks it put out (its serial log: the
        fork's station joining each as it comes on the air, as
        access_point.NetworksPutOut keeps them on bekensim), repeats folded."""
        # By its MAC: a readdress gives it another address part way.
        return (fault_verdicts.dhcp_names(self.dhcp_log(), MAC),
                fault_verdicts.folded(re.findall(r"esp32_wifi: guest SoftAP (\S+) up", self.serial_text())))

    def name_problems(self, target):
        """What is wrong of the device's names (names_seen), kept in its
        notes, as every suite judges them at a scenario's end
        (fault_verdicts.names_judged): at the end `target`'s, and where one
        of its runs went through the installer, as the run recorded its
        route, by its interim name too."""
        names, networks = self.names_seen()
        runs = [log.parent for made, log, _ in run_logs(self.state) if made >= self.started]
        return fault_verdicts.names_judged(self.notes, MAC, DEVICE, names, networks, target, runs)

    def serial_text(self, since=None, until=None):
        """The device's serial output in this scenario, or from byte `since`,
        and to byte `until`; none where its log cannot be read."""
        try:
            with open(self.state / "logs/uart.log", "rb") as uart:
                since = uart.seek(getattr(self, "uart_from", 0) if since is None else since)
                return uart.read(-1 if until is None else max(0, until - since)).decode("utf-8", "replace")
        except OSError:
            return ""

    def landed(self):
        """Where a power cut at one of the helper's writes landed, as its serial
        output says (fault_points.where_cut): None for any other fault, and for
        one after a write but the bootloader's or the table's, whose point is
        the next step's event, after it whatever the serial output says - the
        next write may have begun by the moment the power goes (seen: a BASICR4's
        R1rest@after, its table at 0xC000 begun in the same moment)."""
        sc = self.sc
        if sc["fault"] != "deviceoff" or sc["step"] not in HELPER_WRITE_STEPS or self.point_serial is None \
                or erases(sc["step"]) or (sc["at"] == "after" and sc["step"] not in UNSAFE_WRITES):
            return None
        first, cut = self.point_flash
        if sc["step"] in UNSAFE_WRITES and first and cut:
            # The flash itself: the serial output is a moment behind it, a
            # write done though the cut took its last line.
            return cut_in_flash(sc["step"], bytes.fromhex(first), bytes.fromhex(cut))
        return fault_points.where_cut(self.serial_text(self.point_serial))

    def backup_whole(self):
        backups = list(fault_verdicts.records_under(self.state / "work").glob("*/sonoff-backup/flash.bin"))
        return bool(backups) and all(b.stat().st_size == 4 * 1024 * 1024 for b in backups)

    def leftovers(self):
        found = []
        rules = self.ex("ufw", "status").stdout
        if "8088" in rules or "8089" in rules or "autoflash" in rules.lower():
            found.append("firewall rule")
        if self.ex("pgrep", "-f", "|".join(HELPERS)).stdout.strip():
            found.append("helper running")
        if self.ex("pgrep", "-f", TOOL).stdout.strip():
            found.append("tool running")
        return found

    def finish_lost(self, lost):
        """A scenario ended before a run, its emulator lost from outside (EmulatorLost):
        nothing more is asked of the device, and it ends as any does, judged at its end
        and its logs kept, as the Beken suite's. Its runs before are not counted, and an
        error of its person's is in its notes (helper_error), not raised (keep)."""
        self.notes["memory"] = self.memory.note()
        return self.keep(None, fault_verdicts.lost_verdict(lost, self.notes), [])

    def finish(self, results, special, ran=False, asked=False, set_up=False):
        """The scenario judged and kept, by its device, its runs and where its
        fault landed: no pass is given before. `special`, what a scenario
        failed of or that its fault was never tried, come to before: said
        only of a device that can start, whose runs met no error the tool did
        not foresee; and a fault never tried, never of a device its last run
        did not convert, and, where the conversion `ran` all the same, only of
        one nothing else failed. `asked`: its last run stopped, asking, as it
        must (asks_instead), its end as a conversion is any other's. `set_up`:
        what sets it up never came, so nothing of it was tried, whatever its
        device ended on (set_up_missed)."""
        self.ended = True
        sc = self.sc
        converted = fault_verdicts.converted(results[-1][1])
        done = converted or asked
        fault, arg = sc["fault"], sc["arg"]
        left = self.leftovers()
        bad_names = self.name_problems(getattr(self, "target_final", self.target))
        self.notes["memory"] = self.memory.note()
        ours = re.sub(r"\s+", " ", "".join(self.ours(p, t) for m, p, t in run_logs(self.state)
                                           if m >= self.started))
        self.note_ctrl_c()
        self.note_landed()
        if fault == "readdress":
            self.notes["moved_to"] = self.address()
        if fault == "ownbuild" and converted:
            self.notes["built_now"], self.notes["calibration_now"] = self.esphome_now()
        if (given := given_problem(sc, self.notes)) and not special:
            special = given
        converted_from_untemplated = "Converting the device from Tasmota without the device's template" in ours
        # Every event of this scenario's runs (output.EVENTS): not the saved device's.
        events_since = [item for _, log, _ in run_logs(self.state) for item in output.events(log.parent)
                        if item.get("at", 0) >= self.started]
        target_final = getattr(self, "target_final", self.target)
        template_bad = converted and target_final == "tasmota" and not self.template_ok()
        # The report of the last run, from a converted device (its backup taken
        # by the run that converted it): not a legacy release's.
        last_run = re.sub(r"\x1b\[[0-9;]*m", "", Path(self.log).read_text(
            encoding="utf-8", errors="replace").split("--- ")[-1])
        line = REPORT_BACKUP.findall(last_run)
        backup_line = (line[-1].strip() if line and not sc["route"].startswith("sonoff>")
                       and fault != "legacy" else None)
        # Sonoff's firmware put together from the identity the device kept: not
        # where a put-back had none to be had, and went back to Tasmota.
        no_backup = sc["route"].startswith("nobackup>") and not sc.get("putback")
        # The report's end-of-run checks, from the run that converted the device.
        logs = run_logs(self.state)
        # Where the identity came from, in the run's log alone (report.LOG_ONLY);
        # on the screen too before 3.0.0. None to look at when the last run
        # found nothing to convert: it makes no report.
        identity = ((REPORT_IDENTITY.findall(fault_verdicts.last_run(logs[-1][2])) if logs else [])
                    or REPORT_IDENTITY.findall(last_run)
                    if "nothing to convert" not in results[-1][1] else None)
        outcomes = fault_verdicts.run_outcomes(self.state / "work/captures", self.started)
        checks = (fault_verdicts.checks_problem(logs[-1][2], target_final,
                                                fault_verdicts.meter_demand(DEVICE, target_final),
                                                outcomes[-1] if outcomes else None,
                                                fault_verdicts.known_miss(DEVICE, target_final, self.serial_text()))
                  if converted and logs else None)
        if checks:
            self.notes["checks"] = checks
        landed = self.landed()
        if landed:
            self.notes["landed"] = landed
            if landed != sc["at"]:
                self.notes["mistimed"] = True   # the cut came elsewhere in the writes than its point
        # Its fault never tried: said of a converted device last, so it hides
        # no failure, and nothing of how the run handled it is judged.
        never = special in fault_verdicts.UNTRIED
        nothing = special if never else self.untried(results)
        if (sc["at"], fault, arg) in BACKUP_CUTS and sc["step"] == "C3" and not backup_cut(events_since):
            nothing = nothing or "NOT-FIRED"  # the backup came through all the same
        elif fault == "nohook" and not NOHOOK_RESET.search(
                re.sub(r"\s+", " ", "".join(t for _, _, t in run_logs(self.state)))):
            nothing = nothing or "NOT-FIRED"  # F4 took the name and template at the save after all
        # What the phase had to ride out by itself: not blips or loss never brought, but
        # the first of two blips, its second not brought as the step or the run ended.
        brought = not nothing or nothing == "NOT-FIRED" and self.notes.get("not_applied") == [NO_SECOND_BLIP]
        # Looked at once: the device restarting over and over writes on. Cut
        # inside the bootloader's or the table's write, as its flash shows: no
        # order of writes makes that safe. One meant to land elsewhere is no
        # brick to expect.
        brick = (fault_verdicts.brick_verdict(landed == "inside" == sc["at"])
                 if not converted and self.bricked() else None)
        if brick == "BRICK":
            special = brick   # before all else, whatever its runs said
        elif self.unexpected():
            # A run stopped by an error the tool did not see coming - a bug,
            # whatever the fault - though the next run may convert the device
            # (seen: a report that could not be made, KeyError: 'safeboot').
            # Not an earlier release's, which is out already (1.2.0's
            # TimeoutError, in a step of its own this release no longer has).
            special = "FAIL-UNEXPECTED"
        elif never and not converted:
            # Its runs failed with no fault to blame, or nothing of it was tried yet: this computer
            # offline in the last of them, else said as that.
            special = "NO-INTERNET" if cut_off([results[-1][1]]) else special if set_up else None
        elif not special or ran:
            special = None
            if fault == "lostapp" and (problem := lostapp_problem(arg, self.target, "".join(
                    t for m, _, t in run_logs(self.state) if m >= self.started))):  # not the saved device's own
                special = problem
            elif fault in ("blips", "lossy") and converted and brought and (self.runs_since_set_up(results) > 1 or any(
                    "That may have been the network - trying again" in t
                    for m, _, t in run_logs(self.state) if m >= self.started)):
                special = "FAIL-RETRIED"  # the phase did not ride it out by itself
            elif not nothing and (problem := self.handling_problem(results, done)):
                special = problem
            elif converted and sc["at"] in fault_points.SETTINGS_POINTS and (wrong := self.settings_wrong(target_final)):
                special = wrong   # another setting than the device last had, whatever became of its fault
            elif sc.get("then") == ELSEWHERE and not (asked or nothing) and (elsewhere := fault_verdicts.elsewhere_problem(
                    # The screens since, and the runs' own logs: every run here is one since.
                    Path(self.log).read_bytes()[self.elsewhere_from:].decode("utf-8", "replace")
                    + "".join(text for _, _, text in run_logs(self.state)),
                    target_final, fault_verdicts.records_under(self.state / "work"), sc["step"])):
                special = elsewhere   # asked, not carried on by its record, another firmware, or no backup
            elif sc["route"] == "installer>sonoff" and converted and (parts := self.sonoff_not_whole()):
                self.notes["not_whole"] = parts
                special = "FAIL-NOT-WHOLE"   # back on Sonoff's firmware, but not all of it as it was
            elif fault == "diskfull" and not self.backup_whole():
                special = "FAIL-BAD-BACKUP"  # never on without the whole backup
            elif backup_restarted(events_since):
                special = "FAIL-BACKUP-RESTARTED"  # read again from its start, not from where it stopped
            elif any(len(re.findall(r"Type PROCEED to go ahead", run)) > 1
                     for m, p, t in run_logs(self.state) if m >= self.started
                     for run in self.ours(p, t).split(RUN_STARTED)):
                special = "FAIL-ASKED-AGAIN"  # the go-ahead is asked once a run
            elif fault == "safemode" and "ESPHome in safe mode" not in ours:
                special = "FAIL-TAKEN-FOR-PART-WAY"  # taken for an earlier release's run part way
            elif fault == "ownbuild" and (own_problem := own_build.problem(
                    self.notes, published_build())):
                special = own_problem
            elif fault == "notemplate" and not converted_from_untemplated:
                special = "FAIL-NOT-UNTEMPLATED"  # taken for something else
            elif fault == "notemplate" and "ESPHome's update service did not answer" in ours:
                special = "FAIL-ESPHOME-UPDATE-TO-TASMOTA"  # sent an ESPHome update, as in #8
            elif fault == "notemplate" and self.target == "tasmota" and converted and (
                    "Settings reset to Tasmota's defaults" in ours
                    or (self.tasmota("MqttHost") or {}).get("MqttHost") != NOTEMPLATE_MQTT_HOST):
                special = "FAIL-SETTINGS-LOST"  # its owner's settings reset with the template
            elif (fault == "legacy" and converted and target_final in LATEST
                  and (release := self.release_of(target_final)) != LATEST[target_final]):
                # Begun by an earlier release, it ends on this one's Tasmota or
                # ESPHome: updated once converted (runner.bring_up_to_date).
                self.notes["release"] = f"{target_final} {release}"
                special = "FAIL-NOT-LATEST"
            elif converted and checks:
                special = "FAIL-CHECKS"  # its relay did not switch, or was never checked
            elif converted and template_bad:
                special = "BAD-TEMPLATE"  # a Tasmota that switches nothing
            elif converted and backup_line and backup_line != expected_backup_line(
                    {**sc, "then": None} if never else sc, backup_read(logs)):   # not taken elsewhere, its fault never come
                special = "FAIL-BACKUP-LINE"  # not the backup this computer holds
            elif converted and no_backup and identity is not None and not kept_identity_reported(identity):
                special = "FAIL-IDENTITY"  # not the identity the device kept
            elif converted and bad_names:
                # A name this device should never have, or not its converted
                # one at the end (docs/device-names.md).
                special = "BAD-NAME"
                self.notes["bad_names"] = bad_names
            elif done and self.screen_problems():
                special = "FAIL-SCREEN"  # a stage's output left behind once it moved on
            elif left and done:
                special = "LEFTOVER"
            elif done:
                special = nothing
        # Every setup network can be joined (lcgamboa/qemu #15,
        # and the bridge's open since 4.4.3): none is beyond the emulator.
        verdict = special or brick or ("PASS" if done else
                                       # Asked for the device's own network to be joined: right only
                                       # where the device really is on it - each is looked at.
                                       "NEEDS-JOIN" if self.notes.get("needs_join") else "FAIL")
        return self.keep(results, no_internet(verdict, [r for _, r in results]), left)

    def untried(self, results):
        """Why the scenario proves nothing of its fault (fault_verdicts.untried), or None."""
        return fault_verdicts.untried(self.sc, self.notes, FIRED_NOTE, lambda: [
            item for made, log, _ in run_logs(self.state) if made >= self.started
            for item in output.events(log.parent) if item.get("at", 0) >= self.started],
                                      self.runs_since_set_up(results))

    def handling_problem(self, results, done):
        """What the tool's own handling of the fault got wrong, a conversion's
        or a readout's alike - `done`, the device converted or a whole
        readout kept with it back on Sonoff's: the verdict, or None."""
        fault, arg = self.sc["fault"], self.sc["arg"]
        ran = self.runs_since_set_up(results)
        # Said as an unfinished conversion is offered back: a readout never is.
        found = fault_verdicts.handling_problem(fault, arg, self.notes, done, ran, is_readout(self.sc["route"]),
                                                lambda: [t for _, _, t in run_logs(self.state)])
        if found:
            return found
        # This suite's own: the steps whose image is sent again, or whose device is revived.
        if fault == "badimage" and arg == "once" and self.sc["step"] in BAD_IMAGE_STEPS and done and ran > 1:
            return "FAIL-NOT-SENT-AGAIN"  # refused once, the run itself sends it again
        if (fault, arg) == ("deviceoff", UNSEEN_OFF) and self.sc["step"] in REVIVE_STEPS:
            # Answering as nothing, the run itself has it switched off and on.
            return fault_verdicts.revive_problem(self.notes, done, ran)
        return None

    def bricked(self):
        """Whether the device's serial output ends as a device that cannot start
        does: this scenario's alone, as the log holds the ones before it too."""
        tail = self.serial_text()[-20000:]
        return ("invalid header" in tail or "No bootable app" in tail or "ets_main.c" in tail
                # The bootloader finding no table (a cut inside the table's write).
                or "Failed to verify partition table" in tail or bootloader_never_ran(tail))

    def oom_kills(self):
        """How often the kernel killed a process of the emulator's for its
        memory cap (emu.sh) in this scenario: as its container's memory
        events count them (MEMORY_EVENTS), and, for a container started
        again since, as the board said of QEMU killed with no power cut
        (oom_kills_said); the more of the two. A cap reached is not a kill:
        page cache, which the kernel takes back first, fills it too.
        Memory events unread (cgroup v1) are noted, and said once a batch."""
        counted = oom_kills_counted(self.ex("cat", MEMORY_EVENTS).stdout)
        if counted is None:
            self.notes["memory_events"] = "unread: kills for the memory cap counted from the serial output alone"
            if not MEMORY_EVENTS_UNREAD.is_set():
                MEMORY_EVENTS_UNREAD.set()
                print(f"The emulators' {MEMORY_EVENTS} cannot be read (Docker on cgroup v1?): a process killed "
                      "for the memory cap is seen only where QEMU was, from the serial output.", flush=True)
        return max(counted or 0, oom_kills_said(self.serial_text()))

    def keep(self, results, verdict, left):
        """The scenario's row, written to the results, and its runs' logs and
        what a failure leaves kept in its folder; its emulator stopped. `results`
        None: a scenario lost from outside (finish_lost), its runs not counted and
        its person not joined again here: go()'s helping() ended it (ended) and
        noted its error, if any, as helper_error, as the Beken suite's; the
        scenario is judged by its loss."""
        sc = self.sc
        if results is not None:
            self.end_person()
        if self.never_started:
            # The harness's failure: a run in which nothing was tried, of whatever the others came
            # to - but what one before it showed of the device or the tool.
            self.notes["emulator_not_ready"] = True
            if self.notes.get("ctrl_c_ignored") and verdict not in SHOWN:
                verdict = "FAIL-NOT-STOPPED"
            if verdict not in SHOWN:
                self.notes["verdict_before_not_ready"], verdict = verdict, "HARNESS-ERROR"
        if killed := self.oom_kills():
            dhcp = self.dhcp_log()
            if self.starts.log_unread:   # as the other paths: the router's record is unknown, said, not empty
                self.notes["dhcp_log_unread"] = True
            # Whatever followed was the cap's doing as much as the fault's: run
            # again - unless it was killed before too, where the cap is too low
            # for it, and a batch would only run it into the cap again.
            self.notes["oom_kills"], self.notes["verdict_before_oom"] = killed, verdict
            verdict = OOM_AGAIN if any(row["id"] == sc["id"] and row[fault_verdicts.VERDICT] in ("OOM-KILLED", OOM_AGAIN)
                                       for row in fault_verdicts.rows(RESULTS)) else "OOM-KILLED"
            if verdict == OOM_AGAIN:
                self.notes["oom"] = ("killed for its memory cap a second time: the cap (memory in emu.sh) is too "
                                     "low for this scenario")
        else:
            # Whether its emulator was started again from outside, or its router's log could not be read, or
            # QEMU ended by itself (killed for its memory cap, above).
            verdict, dhcp = fault_verdicts.judged_after_restarts(
                self.starts, sc["id"], verdict, self.notes, RESULTS,
                stops=emulator_stops.of_qemu(self.serial_text().encode()))
        since = getattr(self, "started", self.created)
        runs = [log for mtime, log, _ in run_logs(self.state) if mtime >= since]
        self.notes["waits"] = fault_verdicts.waits((item for log in runs for item in output.events(log.parent)),
                                                   since)
        counted = {} if results is None else {"runs": len(results), "results": [r for _, r in results],
                                              "codes": [c for c, _ in results]}
        row = {**sc, "instance": self.n, "verdict": verdict, fault_verdicts.POINTS: True, **counted,
               "notes": self.notes, "leftovers": left, "log": str(self.log),
               "finished": time.strftime("%Y-%m-%d %H:%M:%S"), "host": os.uname().nodename,
               "seconds": round(time.time() - self.created)}
        # Not once told to stop: what ended the scenario is no result of it.
        self.crew.record(fault_verdicts.append_row, RESULTS, row)
        # Every run's log, events and recording, the router's DHCP log and the
        # device's serial output, whatever the verdict, laid out as the Beken suite's: gone
        # from the emulator when its next scenario begins.
        folder = Path(self.log).parent
        # What is kept of it, after the row, each as a clean-up: a file that cannot be
        # written is said, and never makes a second row of the first.
        emulator_harness.cleaned_up(
            self.say,
            lambda: fault_verdicts.keep_runs(runs, folder,
                                             lambda path: self.carried.get(fault_verdicts.filed_as(path), 0)),
            lambda: fault_verdicts.keep_recordings(Path(self.log).read_text(encoding="utf-8", errors="replace"),
                                                   self.state / "work", folder),
            lambda: fault_verdicts.keep_dhcp_log(dhcp, folder),
            # This scenario's part of its emulator's serial output and the stub's
            # log: both are added to across scenarios.
            lambda: fault_verdicts.keep_log(self.state / "logs/uart.log", folder / "serial.log",
                                            getattr(self, "uart_from", 0), SERIAL_KEPT),
            lambda: fault_verdicts.keep_log(self.state / "logs/stub.log", folder / "stub.log",
                                            getattr(self, "stub_from", 0)),
            # This scenario's own screens: the run's log goes back further.
            lambda: verdict == "PASS" or fault_verdicts.keep_evidence(
                fault_verdicts.records_under(self.state / "work"), folder),
            # After the row, which a stop that fails (or its saying so) never replaces or doubles:
            # said once, as the worker's own stop after a row says it.
            lambda: stopped_in_slot(self.crew, self.n))
        return row


# The release each firmware a legacy run ends on must be: this checkout's
# (FAIL-NOT-LATEST).
LATEST = {"tasmota": OFFICIAL_TASMOTA_VERSION, "esphome": espressif_routes.published_version(DEVICE, "esphome")}


def earlier_release_run(header):
    """Whether a run's header in a scenario's log (its unattended-test.sh
    arguments) is of an earlier release's tree, not this checkout's: one with
    --code= of another tree.  The run that carries a legacy run on names this
    checkout (code=REPO), to put it back in place."""
    found = re.search(r"--code=(\S+)", header)
    return bool(found) and Path(found.group(1)).resolve() != REPO.resolve()


def own_template(template, module):
    """Whether Tasmota's answers to Template and Module are the device's own
    template, in use (module 0)."""
    return DEVICE.names_its_tasmota(str(template.get("NAME"))) and "0" in (module.get("Module") or {})


def kept_identity_reported(lines):
    """Whether the last of a report's "Sonoff identity" lines says the device's
    own: the report starts each answer with a capital."""
    return bool(lines) and lines[-1].strip().lower() == SONOFF_IDENTITY["kept"].lower()


# This computer, not its device, cut off from eWeLink: the name not found, the
# network down. Seen on a test machine once in 75 scenarios, before the fault.
# As the tool says it (errors.plainly), and as releases before 3.1.0 did.
COMPUTER_OFFLINE = re.compile(r"This computer could not reach eWeLink|"
                              r"eWeLink is unreachable \(eWeLink connection failed: [^)]*?"
                              r"(?:Name or service not known|Temporary failure in name resolution|"
                              r"Network is unreachable)")


def cut_off(results):
    """Whether this computer could not reach eWeLink in one of the runs that came to `results`."""
    return any(COMPUTER_OFFLINE.search(result) for result in results)


def no_internet(verdict, results):
    """NO-INTERNET for a fault that never happened because this computer could
    not reach eWeLink first; any other verdict as it is. A fault that cuts this
    computer off (pcoff) has happened, so is never taken for this."""
    if verdict == "NOT-FIRED" and cut_off(results):
        return "NO-INTERNET"
    return verdict


def allowed(default):
    """How many of a batch's emulators may take a scenario now: the number in
    OUT/workers when it holds one, so a running batch can be scaled to what
    its machine has room for; else how many the batch began with."""
    try:
        return int((OUT / "workers").read_text())
    except (OSError, ValueError):
        return default


def stopped_in_slot(crew, n):
    """Instance n's emulator and the API beside it stopped, inside the slot and
    before it goes to another scenario: a stop that fails is said and stops the
    batch (Workers.stopped_in_slot), since the next scenario on the instance
    would collide with what is up yet."""
    crew.stopped_in_slot(f"instance {n}", lambda: crew.stop_containers(name(n), f"{name(n)}-api"))


def worker(n, todo, lock, cloud=False, room=None, crew=None):
    crew = crew or batch_workers.printing()
    while crew.going():
        # A cloud worker beyond how many the tuner allows now waits its turn,
        # and one beyond OUT/workers until it is raised or nothing is left.
        if cloud and n - FIRST >= TUNER.workers or room and not room(n) and not todo.empty():
            time.sleep(10)
            continue
        try:
            sc = todo.get_nowait()
        except queue.Empty:
            return
        if scenario_times.skipped(OUT, sc["id"]):
            continue
        while memory_now()[0] < LOW_MEMORY_KB and crew.going():
            time.sleep(10)
        if not crew.going():   # told to stop while it waited for memory
            return
        if not disk_space.wait_for_room(OUT, lambda line: print(line, flush=True), crew.stopping):
            if crew.going():
                crew.stop(disk_space.stop_reason(OUT))
            return
        cpu_load.wait_for_room(lambda line: print(line, flush=True), crew.stopping)
        # A slot for as long as the scenario runs, its emulator's restarts included:
        # what the computer's emulator limit counts (emulator_cap). None: the batch was
        # stopped while it waited, or Docker never answered (a HARNESS-ERROR row, the batch stopped).
        with fault_verdicts.admitted(crew, DEVICE.family, n, DEVICE.chip, sc["id"], lock,
                                     lambda notes, sc=sc: fault_verdicts.append_row(
                                         RESULTS, {**sc, "instance": n, "verdict": "HARNESS-ERROR",
                                                   "error": notes["error"], "trace": notes["trace"],
                                                   "finished": time.strftime("%Y-%m-%d %H:%M:%S"),
                                                   "notes": notes})) as slot:
            if slot is None:
                return
            folder = fault_verdicts.scenario_folder(LOGS, sc["id"])
            keep_earlier(folder)
            folder.mkdir(parents=True)
            log = folder / "tool.log"
            started = time.time()
            scenario = Scenario(n, sc, log, crew)
            try:
                row = scenario.go()
            except Exception as exc:  # noqa: BLE001
                row = {**sc, "instance": n, "verdict": "HARNESS-ERROR", "error": repr(exc),
                       "trace": traceback.format_exc(), "finished": time.strftime("%Y-%m-%d %H:%M:%S"), "notes": {}}
                # Its emulator started again, or never up, is what ended it, and judged as any scenario is.
                row["verdict"] = fault_verdicts.judged_error(scenario.starts, sc["id"], exc, row["notes"], RESULTS,
                                                             "HARNESS-ERROR")
                crew.record(fault_verdicts.append_row, RESULTS, row)
                stopped_in_slot(crew, n)   # after the row, which it never replaces
                if crew.cut_off():   # told to stop: its emulator is stopped, and that is all of it
                    return
            except BaseException:
                # BatchStopping (told to stop as it began a start), or any other that is no Exception
                # (a KeyboardInterrupt, a SystemExit): no row, and its emulator and the API beside it
                # stopped here, inside the slot, as the Beken suite's are, before another scenario
                # can take the slot.
                stopped_in_slot(crew, n)
                raise
            if crew.cut_off():   # told to stop: what ended it is not the scenario's result
                stopped_in_slot(crew, n)
                return
            with lock:
                print(fault_verdicts.batch_line(n, row["verdict"], sc["id"], row.get("notes", {})), flush=True)
            fault_verdicts.fault_stats(OUT, family=DEVICE.family, device=DEVICE.key, sc=sc, row=row, started=started,
                                       captures=EMU / f"state-{n}" / "work/captures", cloud=cloud_of(sc),
                                       workers=WORKERS, rerun=sc["id"] in EARLIER)
            TUNER.finished(row, log, started)


# How many emulators the batch runs scenarios on at most, and the scenarios
# that had run here before it began (a re-run's pass rate is apart), for its
# emulator stats.
WORKERS = None
EARLIER: set = set()


def cloud_of(sc):
    """Whose eWeLink the scenario's runs met, for its emulator stats."""
    return "stub" if STUB_CLOUD else "real" if needs_cloud(sc) else "none"


def batch(ids_file=None, prep_missing=True):
    """The scenarios in ids_file (every one without) not yet passed here: the
    cloud ones on AUTOFLASH_EMU_CLOUD_WORKERS emulators from instance 1, the rest on
    AUTOFLASH_EMU_ANY_WORKERS after them. The saved starting devices they begin
    from are made first where not ready (saved_starts.ensure); with `prep_missing`
    false, refused instead."""
    global WORKERS, EARLIER
    LOGS.mkdir(parents=True, exist_ok=True)
    known = {sc["id"]: sc for sc in scenarios()}
    earlier = fault_verdicts.latest(RESULTS)
    EARLIER = set(earlier)
    done = {i for i, row in earlier.items() if fault_verdicts.done(row)}
    cloud, anywhere = queue.Queue(), queue.Queue()
    # Of a file's ids, those this suite has: one it has not, from another
    # checkout's list or a stale re-run file, is left out, as Beken's batch does.
    ids = [i for i in scenario_times.read_ids(ids_file) if i in known] if ids_file else list(known)
    stub_only = 0
    # The longest first, so the batch does not end on one started last (scenario_times).
    took = scenario_times.times(*suite_roots())
    for sc in scenario_times.longest_first([known[i] for i in ids], took):
        i = sc["id"]
        if i in done:
            continue
        # With a stub per instance nothing is shared, so every scenario runs in
        # the one parallel pool; otherwise the cloud ones take turns at eWeLink,
        # and a no-cloud machine skips them.
        if STUB_CLOUD:
            anywhere.put(known[i])
        elif kind_of(known[i]) == "stub":
            stub_only += 1
        elif not (NO_CLOUD and needs_cloud(known[i])):
            (cloud if needs_cloud(known[i]) else anywhere).put(known[i])
    if STUB_CLOUD:
        nc = 0
        na = stub_workers()
        cloud_slots = 0
    else:
        nc = cloud_workers()
        na = int(os.environ.get("AUTOFLASH_EMU_ANY_WORKERS", "0"))
        cloud_slots = max(nc, TUNER.most)
    first = FIRST + cloud_slots   # the others after the cloud's
    print(f"batch: {cloud.qsize()} cloud on {nc}, {anywhere.qsize()} others on {na}", flush=True)
    short = cpu_load.cores_short([DEVICE.chip] * (cloud_slots + na))
    if short:
        print(f"batch: {short}", flush=True)
    if stub_only:
        print(f"batch: {stub_only} left to the stub (--stub-cloud batch): their fault comes after eWeLink",
              flush=True)
    lock = threading.Lock()
    crew = batch_workers.printing()
    # Told to stop (remote_tree.py's `stop`), the batch ends the emulators it has
    # started, and the API each may have beside it: from here, before the instances
    # are taken (nothing is running before it).
    crew.stop_on_signals()
    threads = [crew.add(worker, n, cloud, lock, True, None, crew) for n in range(FIRST, first)]
    most = max(na, int(os.environ.get("AUTOFLASH_EMU_MOST_WORKERS", na)))
    emulator_cap.take("espressif", FIRST, first + most - FIRST)
    # Of those the batch will run, before any does: one begun from a device not made would be NOT-FIRED.
    with crew.guard():   # told to stop while the starts are made: the stopper exits
        saved_starts.ensure(needs(crew), [*cloud.queue, *anywhere.queue], prep_missing)
        own_copy()
    # Said once the batch is sure to start: not before a refusal, which would have it said and no batch.
    fault_verdicts.say_lost_again(RESULTS, ids)
    threads += [crew.add(worker, n, anywhere, lock, False, lambda n: n - first < allowed(na), crew)
                for n in range(first, first + most)]
    stop_log = threading.Event()
    every = float(os.environ.get("AUTOFLASH_EMU_CONNECTION_LOG", "2"))
    if not STUB_CLOUD and every > 0:
        threading.Thread(target=log_connections, args=(OUT / "connections.log", every, stop_log),
                         daemon=True).start()
    WORKERS = len(threads)
    with crew.guard():   # told to stop (TERM, Ctrl-C), nothing is reported and it is the stopper that exits
        emulator_stats.began(OUT, family=DEVICE.family, suite="fault", device=DEVICE.key, total=len(known),
                             planned=cloud.qsize() + anywhere.qsize(), cloud="stub" if STUB_CLOUD else "real",
                             workers=WORKERS, tier=emulator_stats.tier(ids, known, (sc["id"] for sc in scenarios(quick=True))))
        for t in threads:
            if not crew.going():
                break
            t.start()
            time.sleep(20)  # staggered: start-ups are the busiest moment
        for t in threads:
            if t.ident is not None:   # started
                t.join()
        stop_log.set()
        crew.defer_if_cut_off()   # told to stop: nothing is reported, the stopper exits once it has stopped
        # Sending is after every result: said where it fails, and a batch told to stop while it
        # went reports nothing.
        emulator_harness.cleaned_up(print, lambda: print(emulator_stats.send(OUT), flush=True))
        crew.defer_if_cut_off()
        report()
        crew.end()


def installs(target):
    """What firmware.json pins that the device under test (DEVICE) converted to
    `target` is made with: its kind's ESPHome, its chip's everything else."""
    espressif = json.loads((REPO / "artifacts/firmware.json").read_text(encoding="utf-8"))["espressif"]
    chip = espressif[DEVICE.chip]
    if target == "esphome":
        return {"image": espressif[DEVICE.key]["esphome"], "bootloader": chip["bootloader"]}
    # What makes the start: not the earlier release an update looks for (update_firmware.py), which a pin moving
    # would make every converted start stale for.
    return {key: value for key, value in chip[target].items() if key != "earlier"}


def converted_start(target):
    return EMU / "saved" / saved(ROUTES[f"{target}>sonoff"][0])


def start_recipes():
    """What each saved start of the device's routes is made with, by its name in
    the suite (saved_starts.RECIPE_FILE): the firmware the tool installs in one
    converted (or copied from one), the earlier Tasmota release an update's
    holds and the release whose tool converted the other's, the helper's pin
    in a stock device kept at C2 (the installer sent) or past D5 (the helper
    started). A run from one made with other leaves an older firmware than the
    tool installs, untested for the one it does, and passes."""
    recipes = {}
    bridge = json.loads((REPO / "artifacts/firmware.json").read_text(encoding="utf-8"))["espressif"][DEVICE.chip]["bridge"]
    pinned = {key: bridge[key] for key in ("version", "sha256")}
    for route, (start, _, _) in ROUTES.items():
        source = route.split(">")[0]
        if route == "update>tasmota":
            recipes[start] = {"earlier": earlier_tasmota_pins(DEVICE)[0]["tag"]}
        elif route == "update>esphome":
            recipes[start] = {"release": EARLIER_RELEASE}
        elif source in ("tasmota", "esphome", "nobackup"):
            recipes[start] = installs(STARTS_ON.get(source, source))
    for route in AFTER_CLOUD:
        recipes[ROUTES[route][0]] = recipes[AFTER_CLOUD[route][0]] = {"bridge": pinned}
    if STUB_CLOUD:   # and the CA its Sonoff firmware trusts: one made against another tree's is not ready
        pem = stub_ca()
        ca = hashlib.sha256(pem).hexdigest() if pem is not None else None
        recipes = {start: {**recipe, "ca": ca} for start, recipe in recipes.items()}
    return recipes


UNTRUSTING = "its Sonoff firmware does not trust the stub's CA as it is now"
NO_FETCH = ("it is made from the Tasmota release before this one, fetched from GitHub, which "
            "AUTOFLASH_EMU_NO_CLOUD=1 says this computer cannot reach")
NO_ACCOUNT = "AUTOFLASH_EMU_NO_CLOUD=1 says this computer's devices never reach eWeLink, which a run on the real cloud needs"
# The eWeLink account a run on the real cloud signs in with (unattended-test.sh reads it): only
# whether it is there is looked at.
ACCOUNT_FILE = REPO / ".env"
NO_ACCOUNT_FILE = (f"a run on the real cloud signs in with the eWeLink account in {ACCOUNT_FILE.name}, which this "
                   "checkout has not (docs/unattended.md)")


def start_problems(starts):
    """Why each saved start of `starts` was not made as this checkout makes it:
    other firmware (start_recipes), or a Sonoff firmware not trusting the
    stub's CA as it is now; each looked at where saved_starts.at says (a copy
    from another tree where it is)."""
    recipes = start_recipes()
    found = {start: why for start in starts if start in recipes
             and (why := saved_starts.recipe_problem(saved_starts.at(EMU / "saved" / saved(start)), recipes[start]))}
    untrusting = set(untrusting_starts()) if STUB_CLOUD else set()
    for start in starts:
        if saved(start) in untrusting:
            found.setdefault(start, UNTRUSTING)
    return found


def cannot_make(start, maker):
    """Why `start`, made by `maker`, cannot be made on this computer: its
    devices never reach the internet (AUTOFLASH_EMU_NO_CLOUD=1), so not the
    earlier Tasmota fetched from GitHub, nor anything through the real cloud;
    or a run on the real cloud has no eWeLink account to sign in with. A start
    copied here from another (copied_starts) signs in nowhere: its source,
    needed too (needed_starts), is judged on its own."""
    if NO_CLOUD and "update>tasmota" in ROUTES and start == ROUTES["update>tasmota"][0]:
        return NO_FETCH
    if STUB_CLOUD or start in copied_starts():
        return None
    if NO_CLOUD:
        return NO_ACCOUNT
    return None if account_there() else NO_ACCOUNT_FILE


def account_there():
    """Whether the checkout has the eWeLink account a run on the real cloud
    needs, as unattended-test.sh asks (a file that is not empty): never read."""
    try:
        return ACCOUNT_FILE.stat().st_size > 0
    except OSError:
        return False


def start_command(maker):
    """The command that runs `maker` for the device the suite runs, on an instance of
    your choice (--first-instance N: one no other run on that computer uses)."""
    return (f"tools/espressif/emulator/fault_suite.py --device {MAC}{' --stub-cloud' if STUB_CLOUD else ''} "
            f"--first-instance N {maker}")


def own_copy():
    """The test copy of a public dump the device is, made where it is not there
    (public_dump.make_missing): for a run that needs its files, and only then."""
    from tools.espressif.emulator import public_dump
    public_dump.make_missing(MAC, offline=NO_CLOUD)


def needs(crew=None):
    """What this suite says of its saved starts (saved_starts.Needs): `crew`,
    the batch's, stops the emulators of the making when it is told to stop; none
    given, one is made, once, for whichever makers run."""
    shared = [crew]

    def together():
        if shared[0] is None:
            shared[0] = prep_crew()
        return shared[0]

    def make(maker):
        def made(starts):
            own_copy()
            maker(saved_starts.admitted, together(), starts)
        return made
    return saved_starts.Needs(
        saved=EMU / "saved", whose=whose, needed=needed_starts, name=saved,
        makers={"prep": make(lambda *given: prep(*given)), "prep-update": make(lambda *given: prep_update(*given))},
        command=start_command, problems=start_problems, cannot=cannot_make, sources=start_sources())


def backup_flash():
    """The device under test's Sonoff backup in this checkout's captures: its flash."""
    return fault_verdicts.records_under(REPO) / MAC.replace(":", "-").lower() / "sonoff-backup/flash.bin"


def drives_motor():
    """Whether the device under test drives a motor, as the tool tells it from
    its Sonoff backup (motor.drives): the ESPHome it is given is then the
    motor's (images.image_pin's `motor`)."""
    if not DEVICE.motor_mode:
        return False
    try:
        return bool(motor.sonoff_motor(motor.sonoff_settings(backup_flash().read_bytes())))
    except (OSError, ValueError, KeyError):
        return False


def published_build():
    """When the ESPHome the tool gives the device under test was built, as
    firmware.json pins it: what ownbuild-replaced must end on."""
    return espressif_images.image_pin(DEVICE, drives_motor())["built"]


def stub_ca():
    """The CA the stub serves this device, as emu.sh chooses it: an RSA one for
    a firmware trusting eWeLink's RSA CA. None while it is not made yet."""
    try:
        rsa = holds_rsa_ca(backup_flash().read_bytes())
        return (EMU / ("stub-cloud-rsa" if rsa else "stub-cloud") / "ca.crt").read_bytes()
    except (OSError, ValueError):
        return None


def stub_ca_made():
    """The CA the stub serves this device (stub_ca) made where it is not yet,
    as emu.sh makes it (make_ca.py, which keeps one made): before the starts'
    recipes are told, which hold it. Nothing where the device's backup is not
    there yet (its run makes it then)."""
    try:
        rsa = holds_rsa_ca(backup_flash().read_bytes())
    except (OSError, ValueError):
        return
    venv = REPO / ".venv/bin/python"
    subprocess.run([str(venv) if venv.exists() else sys.executable, "-I", str(REPO / "tools/ewelink/stub_cloud/make_ca.py"),
                    "--out-dir", str(EMU / ("stub-cloud-rsa" if rsa else "stub-cloud")), *(["--rsa"] if rsa else [])],
                   check=True, stdout=subprocess.DEVNULL)


def untrusting_starts():
    """This device's saved stub devices holding a Sonoff firmware - on the device, or
    in its backup, which a run back to Sonoff's writes - that does not trust
    the CA the stub serves it now: made before that CA was made again, or
    before emu.sh chose an RSA one for it. It turns the stub down
    (unknown_ca), never comes online, and its scenario fails its checks. Each
    looked at where saved_starts.at says: a copy from another tree being
    checked where it is, though none is in place yet."""
    pem = stub_ca()
    found = []
    pattern = f"stub-*{saved_starts.SEPARATOR}{whose()}"
    names = {kept.name for kept in (EMU / "saved").glob(pattern)}
    names |= {path.name for path in saved_starts.LOOKED_AT if path.parent == EMU / "saved" and path.match(pattern)}
    for name in sorted(names):
        kept = saved_starts.at(EMU / "saved" / name)
        for flash in [kept / "flash.bin", *fault_verdicts.records_under(kept).glob("*/sonoff-backup/flash.bin")]:
            try:
                trusted = trusts(flash.read_bytes(), pem)
            except (OSError, ValueError):
                continue   # not a whole flash, or none
            if trusted is False:
                found.append(name)
                break
    return found


def prepared(said, stop_after, stopped):
    """Whether a starting device's run got where it was meant to: stopped once
    `stop_after` was done, or else converted. Saved whatever happened, a device
    whose run stopped at the start was once listed as saved, and its
    scenarios all failed."""
    return stopped if stop_after else any(fault_verdicts.converted(found)
                                          for found in fault_verdicts.REPORT_RESULT.findall(said))


def prep_crew():
    """The workers a prep runs under, which end its emulators when it is told
    to stop (remote_tree.py's `stop`), as a batch's do."""
    crew = batch_workers.printing()
    crew.stop_on_signals()
    return crew


def make_start(save, args, crew, stop_after=None, slot=saved_starts.admitted, recipe=None, finish=None, source=None,
               n=None):
    """One starting device, saved as `save`: a run with `args`, stopped once
    `stop_after` is done, or else converted, kept under another name until it
    is whole (saved_starts.making), `finish(path)` done to it and `recipe`
    written in it - and the flash of `source`, the start it carries on from,
    where it does (saved_starts.SOURCE_FILE) - then put in place of the one
    before, which a run that fails leaves as it was. On instance `n` (prep's
    chain's), else the batch's first, in `slot`: the emulator's slot taken
    for the time it runs, its wait for room bounded (saved_starts.admitted:
    prep's chains', prep-update's and a batch's, whose workers take it
    after)."""
    # A run that could not start would count as one that failed, and take the
    # device saved before it away.
    n = emulator_cap.take("espressif", FIRST)[0] if n is None else n
    with slot("espressif", [n], DEVICE.chip):   # bounded: admitted gives up after ADMIT_WAIT
        run_start(n, save, args, crew, stop_after, recipe, finish, source)


def run_start(n, save, args, crew, stop_after, recipe=None, finish=None, source=None):
    """make_start's run, on emulator `n`."""
    unattended = str(REPO / "tools/espressif/emulator/unattended-test.sh")

    def stopped_after(step, sc, since, stopped):
        while True:
            if re.search(rf"\] {step} done", sc.current_run(since, None) or ""):
                stopped.set()
                sc.signal("INT"); time.sleep(0.5); sc.signal("INT")
                return
            time.sleep(0.2)

    log = OUT / f"prep-{save}.log"
    log.parent.mkdir(parents=True, exist_ok=True)

    def run(making):
        """The run, kept as `making`, and what makes it a start: it got there, and `finish` done."""
        # A fresh device has the cloud from the start, as a C2 scenario's does.
        fresh = "--fresh" in args
        sc = Scenario(n, {"id": "prep", "step": "C2" if fresh else "", "fault": "prep", "arg": ""}, log, crew)
        monitor = DeviceMonitor(sc).start()
        since = time.time()
        qemu = emulator_stops.Stops(lambda: EMU / f"state-{n}/logs/uart.log", emulator_stops.of_qemu)
        qemu.begin()
        stopped = threading.Event()
        if stop_after:
            threading.Thread(target=stopped_after, args=(stop_after, sc, since, stopped), daemon=True).start()
        stub = ["--stub-cloud"] if STUB_CLOUD else []
        try:
            with open(log, "w", encoding="utf-8") as out:
                # A conversion: no readout to send, so no API beside it (--no-api).
                # The device's product as every scenario's run has it (Scenario.run_tool).
                env = dict(os.environ, AUTOFLASH_EMU_STUB_PRODUCT_MODEL=device_product()) if STUB_CLOUD else None
                sc.crew.register(name(n))   # --no-api, below
                try:   # as a scenario's run is (Scenario.run_tool): never for ever
                    crew.run_group([unattended, f"--instance={n}", f"--device={MAC}", f"--save={making.name}",
                                    "--no-api", *stub, *args], RUN_LIMIT, stdout=out, stderr=subprocess.STDOUT, env=env)
                except process_group.OverLimit as over:
                    out.write(over.line() + "\n")
        finally:   # a clean-up: each step whatever the one before did, the cloud's turn given back
            # The run's exit trap stops its emulator, but its stop may have failed, and a run timed out
            # is killed before it: the name is the batch's to stop until a stop confirms it gone
            # (which releases it, so a TERM later does not wait the whole deadline for none).
            emulator_harness.cleaned_up(sc.say, monitor.stop.set, lambda: device_internet(n, False, quick=True),
                                        lambda: CLOUD.release(n), lambda: crew.stop_containers(name(n)))
        crew.defer_if_cut_off()   # told to stop: a run it cut off made no start, and the one saved stays
        if not (making / "flash.bin").exists() or not prepared(log.read_text(encoding="utf-8", errors="replace"),
                                                               stop_after, stopped.is_set()):
            # Not the device it should be: not one every scenario from it would start wrong, and
            # the one saved before, if any, left as it was (replace).
            raise SystemExit(f"{saved(save)} NOT MADE: its run did not get there - see {log}")
        if qemu.look():   # as the Beken suite's prep (no_stops): a start is a device no fault came to
            raise SystemExit(f"{saved(save)} NOT MADE: the emulator stopped by itself: {'; '.join(qemu.look())} "
                             f"(see {qemu.path()})")
        if finish:
            finish(making)
    saved_starts.replace(EMU / "saved" / saved(save), run, recipe,
                         EMU / "saved" / saved(source) if source else None)
    print(saved(save), "saved", flush=True)


def whose():
    """Whose saved starts the suite's are, as their lock and the stub devices' names say: the device's
    (saved_starts.device)."""
    return saved_starts.device(DEVICE, MAC)


def making_lock():
    """The exclusive lock on this device's saved starts, for a making
    (saved_starts.exclusive): a batch's own is not taken again."""
    return saved_starts.exclusive(EMU / "saved", whose())


def prep_at_once():
    """How many emulators prep runs its chains on at once: on the stub, as
    many as a --stub-cloud batch (stub_workers), each device with a stub of its
    own; on eWeLink, one, every emulated device being the same eWeLink device
    there (CloudQueue), which two at once would each take for the other."""
    return stub_workers() if STUB_CLOUD else 1


def prep(slot=saved_starts.admitted, crew=None, only=None):
    """The starting devices, saved: one converted to each firmware; a stock device
    stopped just after C2 (the installer sent, before the backup) for each;
    and one of those carried on as far as AFTER_CLOUD says (D5), starting the
    helper, so the steps after need no cloud; and the one on Tasmota with no
    backup, where the device's routes have it (routes_for). Of `only` (the
    starts, every one without) and what is made from them, never one that
    is ready besides: a run that fails then leaves it. Under the exclusive lock
    on the device's starts. Each is a chain (saved_starts.make_chains), on
    an instance of its own from FIRST on, prep_at_once of them at once, one
    made from another once that one is: a chain that fails is said, and
    the others carry on. `slot` as make_start's, taken by each run for the
    time it runs; `crew`, the batch's where it makes them, else its own."""
    crew = crew or prep_crew()
    sources = start_sources()
    if STUB_CLOUD:
        stub_ca_made()

    def wanted(start, *made_from):
        return only is None or start in only or any(made_from)
    chains = []

    def chain(start, *args, after=(), **options):
        chains.append(saved_starts.Chain(start, lambda n: make_start(start, *args, crew, slot=slot, n=n, **options),
                                         tuple(after)))
    remade = {}
    recipes = start_recipes()
    for target in ("tasmota", "esphome"):
        converted = ROUTES[f"{target}>sonoff"][0]
        remade[target] = wanted(converted)
        if remade[target]:
            chain(converted, ["--fresh", "--", "--firmware", target], recipe=recipes[converted])
        stock = ROUTES[f"sonoff>{target}"][0]
        save, after = AFTER_CLOUD[f"sonoff>{target}"]
        remade_stock = wanted(stock)
        if remade_stock:
            chain(stock, ["--fresh", "--", "--firmware", target], stop_after="C2", recipe=recipes[stock])
        if wanted(save, remade_stock):
            chain(save, [f"--from={saved(sources[save])}", "--", "--firmware", target], stop_after=after,
                  recipe=recipes[save], finish=lambda path: helper_started(path / "flash.bin"), source=sources[save],
                  after=[stock] if remade_stock else [])
    out = routes_out(DEVICE)
    for route in sorted(NO_BACKUP_ROUTES):
        if route in out:
            print(f"{route} skipped: {out[route]}", flush=True)
        elif wanted(ROUTES[route][0], remade["tasmota"]):
            # A copy, with no emulator: after the start it copies, where that is made too.
            chains.append(saved_starts.Chain(ROUTES[route][0], lambda n: no_backup_start(),
                                             (ROUTES["tasmota>sonoff"][0],) if remade["tasmota"] else ()))
    numbers = emulator_cap.take("espressif", FIRST, max(1, min(prep_at_once(), len(chains))))
    with making_lock(), crew.guard():   # told to stop (TERM, Ctrl-C), it is the stopper that exits
        saved_starts.make_chains(chains, numbers, crew)
        prune_captures.suggest()


# The project name the helper's app description holds (PROJECT_NAME of firmware/helper).
HELPER_PROJECT = "autoflash_bridge"


def helper_slots(flash, layout):
    """The app slots a flash holds the helper in."""
    return [index for index, address in enumerate(layout.ota)
            if (app_desc.parse(flash[address:address + app_desc.OFFSET + app_desc.SIZE]) or {}).get("project")
            == HELPER_PROJECT]


def sonoff_slot():
    """The app slot the device under test starts Sonoff's firmware from: of a
    public dump's test copy - made or not, and of the kind `list --kind` is
    for - its recipe's (public_dump.recipe: a copy is refused where it
    differs), else its Sonoff backup's (public_dump.sonoff_slot). One fact of
    the device's start, never of what a batch makes, so a list is the same
    before its copy and starts are made and after (ValueError with no backup)."""
    from tools.espressif.emulator import public_dump
    if not MAC:
        if DEVICE.key not in {*public_dump.DUMPS, *public_dump.UPDATES}:
            raise ValueError(f"{DEVICE.key}: no test copy's recipe, which says whether its helper moves")
        return public_dump.recipe(DEVICE.key).sonoff_slot
    found = public_dump.of_mac(MAC)
    if found:
        return public_dump.recipe(*found).sonoff_slot
    try:
        return public_dump.sonoff_slot((records.device_dir(MAC) / records.BACKUP / "flash.bin").read_bytes())
    except OSError:
        raise ValueError(f"{MAC}: no Sonoff backup, which says whether its helper moves") from None


def helper_moves():
    """Whether the helper moves itself into ota_1 at S1 (S1self), and at R1
    (R1self), on the device under test: where it starts in ota_0, as C2's
    update puts it in the slot beside Sonoff's firmware run from ota_1 - the
    S60's first test copy's (sonoff_slot)."""
    return sonoff_slot() == 1


def helper_started(flash_path):
    """The saved device's boot selection set to the helper's slot, where there
    is a saved device: the state a run carrying on after D5 finds, the helper
    running with Sonoff's firmware its fallback (it selects that again as it
    starts). Without, the device saved would start Sonoff's firmware."""
    if not flash_path.exists():
        return
    from tools.autoflash import plans
    layout = espressif_images.layout_of(DEVICE)
    flash = bytearray(flash_path.read_bytes())
    slots = helper_slots(flash, layout)
    if len(slots) != 1:
        raise SystemExit(f"{flash_path}: the helper is in {len(slots)} app slots, not one")
    if slots != [0 if helper_moves() else 1]:
        raise SystemExit(f"{flash_path}: the helper is in ota_{slots[0]}, not beside Sonoff's firmware in "
                         f"ota_{sonoff_slot()}, as the scenarios are listed by (helper_moves)")
    selection = plans.otadata_selecting(slots[0])
    flash[layout.otadata:layout.otadata + len(selection)] = selection
    flash_path.write_bytes(bytes(flash))
    print(f"{saved_starts.final_of(flash_path.parent).name}: starts the helper, in ota_{slots[0]}", flush=True)


def no_backup_start():
    """The device saved on Tasmota, copied without its Sonoff backup: a computer
    that never had one. The copy leaves it out; nothing is deleted."""
    kept = converted_start("nobackup")
    source = EMU / "saved" / saved(start_sources()[ROUTES["nobackup>sonoff"][0]])
    saved_starts.replace(kept, lambda path: shutil.copytree(source, path, symlinks=True,
                                                            ignore=shutil.ignore_patterns(records.BACKUP)),
                         start_recipes()[ROUTES["nobackup>sonoff"][0]], source)
    print(kept.name, "saved", flush=True)


def earlier_tasmota():
    """The app of the official Tasmota release before this one, as firmware.json
    pins it: Tasmota's own, fetched from where it is published."""
    earlier = earlier_tasmota_pins(DEVICE)[0]
    file = earlier["files"]["app"]
    url = f"https://github.com/arendst/Tasmota/releases/download/{earlier['tag']}/{file['name']}"
    with urllib.request.urlopen(url, timeout=120) as answer:
        app = answer.read()
    if hashlib.sha256(app).hexdigest() != file["sha256"]:
        raise SystemExit(f"{url} is not the file firmware.json pins")
    return app


def prep_update(slot=saved_starts.admitted, crew=None, only=None):
    """The update scenarios' starting devices, which no run of this checkout can
    make, the tool installing only this release. For update>tasmota, the device
    saved on Tasmota, the release before in its app0; for update>esphome, a
    device EARLIER_RELEASE's tool converted: a build of this checkout's has the device's Wi-Fi
    written in, so cannot simply be put in its slot. Only those the device's
    routes have (routes_for), saying why of each other, and of `only` (the
    starts, every one without), each kept with what it was made from
    (start_recipes) and put in place whole, under the exclusive lock on the
    device's starts."""
    for route, why in sorted(routes_out(DEVICE).items()):
        if route.startswith("update>"):
            print(f"{route} skipped: {why}", flush=True)
    if STUB_CLOUD:
        stub_ca_made()
    recipes, sources = start_recipes(), start_sources()
    crew = crew or prep_crew()
    with making_lock(), crew.guard():
        for route in sorted(UPDATE_ROUTES & set(ROUTES)):
            start = ROUTES[route][0]
            if only is not None and start not in only:
                continue
            if route == "update>tasmota":
                kept = EMU / "saved" / saved(start)
                source = EMU / "saved" / saved(sources[start])

                def fill(path, source=source):
                    shutil.copytree(source, path, symlinks=True)
                    with open(path / "flash.bin", "r+b") as flash:
                        flash.seek(APP0_OFFSET)
                        flash.write(earlier_tasmota())
                saved_starts.replace(kept, fill, recipes[start], source)
                print(kept.name, "saved", flush=True)
            else:
                make_start(start, ["--fresh", f"--code={legacy_tree(EARLIER_RELEASE)}", "--", "--firmware", "esphome"],
                           crew, slot=slot, recipe=recipes[start])


def listing(words=()):
    """`list`'s output: each scenario of the list `words` name ([], ["quick"], or
    the parity gate's, ["gate"] and ["gate", "small"]) with how it is run (kind_of)."""
    chosen = (fault_gate.listed(GATE, DEVICE, scenarios, list(words)) if words[:1] == ("gate",)
              else scenarios(quick=words == ("quick",)))
    for sc in chosen:
        print(sc["id"], kind_of(sc))


def gate_run(kind):
    """How this suite is asked for the gate device `kind`: the S60, which `list`
    takes with no device, by default; any other by its key (--kind), so that no
    device's record is read nor test copy made."""
    return (() if kind is kinds.SONOFF_S60 else ("--kind", kind.key)), {}


# The devices the parity gate runs (tools/repo/fault_gate.py): the S60, whose list
# is the wide one, and the POW Elite, a classic ESP32 of the S60's layout, so what
# differs between it and the S60 is the chip and the board. Every other ready
# kind's path through the tool is one of these two chips'.
GATE = fault_gate.Declared(family="espressif", wide=kinds.SONOFF_S60, run=gate_run,
                           samples=(kinds.SONOFF_POW_ELITE,))


# -- one list across devices that share it (spread) -------------------------
# Two devices of a chip whose scenario runs the same code of the tool's on
# the same flash give it the same verdict: run on one, it says what it would
# on the other. A scenario is the device's own, run on every device, unless
# it is named as one of those shared below (share_classes); a test holds
# every scenario to exactly one of the three, so one added later is never
# shared by default.
# - the device's own: its Sonoff firmware, which differs from device to
#   device, where it has a part (sonoff_firmware_acts), and what a person
#   does to the firmware it was converted to, its own build or template
#   (OWN_FIRMWARE_FAULTS). Each device's end-of-run checks, of its relays and
#   meter, are held on these too, and so is a fault inside them
#   (END_CHECK_STEP).
# - on Tasmota's layout, which S1 writes alike on every device of a chip and
#   Tasmota is the chip's: the steps there (ON_TASMOTA_LAYOUT), on a route
#   that ends on Tasmota. But for the switch refused there (cancel-switch):
#   run again with --new to ESPHome, it moves onto the device's own layout
#   (plans.onto_sonoff_layout), so is shared as the device's layout's.
# - the device's layout: the helper's writes, the backup's and each
#   firmware's place in it (ON_DEVICE_LAYOUT), by the layout's table and the
#   slot the helper starts in (helper_moves). On a route from Sonoff's
#   firmware, a cut at D5, or in S1 or I1 before Sonoff's firmware is written
#   over, leaves that firmware the next start, and it starts and is sent the
#   installer again through eWeLink, as at C3fb: that part of Sonoff's
#   firmware's is held by each device's own C3fb scenarios, so these are
#   shared all the same.
# The last two only with a fault named shared (SHARED_FAULTS), and only
# between devices the tool takes the same path for (device_path).
ON_TASMOTA_LAYOUT = {"F2", "F4", "H1", "U5", "U6"}
ON_DEVICE_LAYOUT = {"D5", "S1", "I1", "I2", "L2", "X3", "R1", "T2", "U1", "U2"}
OWN_FIRMWARE_FAULTS = {"lostapp", "notemplate", "bootloop", "safemode", "ownbuild"}
SHARED_FAULTS = {"outage", "deviceoff", "crash", "pcoff", "hangup", "sleep", "weak", "corrupt", "ctrlc", "cancel",
                 "second", "double", "readdress", "fallback", "badimage", "blips", "lossy", "recordfail", "nohook",
                 "seven"}


# Of a device's kind, what the tool's path through a shared scenario turns
# on, each field of Kind's in one of these: the kind's family and chip (its
# routes, chip and Tasmota); its Sonoff identity kept only in its backup
# (ais_sdk: what is written back, and what is refused); a motor mode, asked
# of each firmware a run finds (motor.note_running); and its meter
# calibrated as the S60's, by Tasmota at F4 and U6
# (tasmota.calibrate_tasmota_meter) and given to ESPHome at I2
# (arrived.calibrate_esphome_meter). The layout is the device layout's key
# alone (share_key): Tasmota's is the chip's.
PATH_FIELDS = ("family", "chip", "ais_sdk", "motor_mode", "calibrated_as_s60")
# And each field that changes nothing of it, and why.
OFF_THE_PATH = {
    "key": "names the kind: what the tool picks by it - its ESPHome build, the installer's file name - is "
           "written by the same code; the S60's own branches (kind is SONOFF_S60) go with calibrated_as_s60, "
           "the S60's alone",
    "ecosystem": "eWeLink's on every kind: no code asks it",
    "name": "words the tool says", "maker": "words the tool says", "short": "words the tool says",
    "product": "tells the kind in the account, before any step: the suite's stub names each device's own",
    "product_model_decides": "tells the kind apart from another of its stock model in the account, before any "
                             "step: the suite's stub names each device's product (device_product)",
    "not_products": "tells another device from this kind in the account, before any step: the suite's stub "
                    "names each device's own product (device_product)",
    "example_product_model": "the product the suite's stub names where the device's record has none",
    "stock_model": "what the stock updater is sent and eWeLink told: C2 and the readouts, each device's own",
    "wrapper_model": "what the installer is wrapped for, sent through eWeLink at C2: each device's own",
    "tasmota_gpio": "the wiring F4's template gives, sent by the same commands; the template's check is the "
                    "end of a run's (BAD-TEMPLATE), held on each device's own",
    "tasmota_base": "the module F4's template is on, in the template tasmota_gpio's pins are sent in, by the "
                    "same commands",
    "esphome_legacy_setup_prefix": "knows an ESPHome of a release before this one, which only the S60's "
                                   "legacy and update>esphome scenarios start from",
    "esphome_legacy_prefix": "knows an ESPHome of a release before this one, as esphome_legacy_setup_prefix",
    "esphome_legacy_friendly_name": "knows an ESPHome of a release before this one, as "
                                    "esphome_legacy_setup_prefix",
    "has_meter": "the end-of-run check and the report alone (report_data, fault_verdicts)",
    "has_relay": "the end-of-run check and the report alone (report.checks_apply)",
    "sensors": "the end-of-run check and the report alone (report.checks_apply)",
    "openbeken_revert": "a Beken device's alone",
    "sonoff_from": "turns a device down before any step, by its Sonoff version: an ESP8266 kind's alone",
    "sonoff_keeps": "how Sonoff's firmware keeps its settings, and so whether it goes back with no backup: an "
                    "ESP8266 kind's alone, which this suite does not run",
    "psram_mb": "the emulator's alone (emu.sh), for Sonoff's firmware to start",
    "adc_readings": "the emulator's alone (emu.sh), for Sonoff's firmware to start",
    "sonoff_started": "the suite's alone: where it sees Sonoff's firmware start (boots, a readout's back)",
    "sonoff_name_prefix": "the suites' judging of its names alone (fault_verdicts.name_problems): the tool "
                          "finds no device by its Sonoff firmware's name",
    "push_button_switches": "settings F4 gives after the template, by commands seen taken and given again "
                            "where not (give_kind_settings): an ESP8266 kind's alone so far, which this suite "
                            "does not run",
    "tasmota_options": "settings F4 gives after the template, with push_button_switches' modes, by the same "
                       "commands (give_kind_settings): no ESP32 kind has any, and this suite runs no other",
    "contact_follows": "a rule F4 gives after the template, by commands seen taken and given again where not "
                       "(dry_contact.set_up_tasmota), which emulator_check.ContactDevice sees followed",
    "inching": "a time F4 gives after the template, and I2 ESPHome, seen taken and given again where not "
               "(inching.set_up), and only where the backup has one set: no test copy's has",
    "interlock": "settings F4 gives after the template, and I2 ESPHome, seen taken and given again where not "
                 "(interlock.set_up_tasmota, set_up_esphome): an ESP8266 kind's alone, which this suite does not run",
    "fan_speeds": "the emulator's check alone (emulator_check.Device.fan_problem)",
    "serial_radio": "the emulator's check alone (emulator_check.Device.radio_problem)",
    "serial_light": "the emulator's check alone (emulator_check.light_problem)",
    "esphome_saved_words": "the room an ESP8266 kind's Sonoff identity has in ESPHome's preferences "
                              "(esp8266_identity.esphome_room): an ESP8266 kind's alone, which this suite "
                              "does not run",
}


def device_path():
    """What of the device under test (DEVICE, MAC) the tool's path through a
    shared scenario turns on: its kind's PATH_FIELDS, and on a kind with a
    motor mode how its test copy is set up, relays or a motor and how it
    drives it (public_dump.MOTOR_COPIES), which the tool carries across
    (motor.drives)."""
    return (*(getattr(DEVICE, field) for field in PATH_FIELDS), device_copy(MAC) if DEVICE.motor_mode else "")


def sonoff_firmware_acts(sc):
    """Whether the device's own Sonoff firmware has a part in `sc`: eWeLink's
    send, the backup and a readout (needs_cloud), the firmware started again
    (R2), or put together for the device with no backup: on nobackup>sonoff,
    but where Tasmota is put back instead, and on the way back to it carried
    on elsewhere, on a computer with no backup of it (ELSEWHERE_STEPS)."""
    return (needs_cloud(sc) or STEP_OF.get(sc["step"], sc["step"]) == "R2"
            or (sc["route"] in NO_BACKUP_ROUTES and not sc.get("putback"))
            or (sc.get("then") == ELSEWHERE and sc["route"].partition(">")[2] == "sonoff"))


def share_classes(sc):
    """The classes `sc` falls into (the notes above spread): ["own"] where it
    is the device's own; else each shared class it is named in, "tasmota"
    and "layout". One alone, for every scenario, or a test fails; share_key
    takes any other answer for the device's own."""
    if sonoff_firmware_acts(sc) or sc["fault"] in OWN_FIRMWARE_FAULTS or sc["step"] == END_CHECK_STEP:
        return ["own"]
    if sc["fault"] not in SHARED_FAULTS:
        return []
    step = STEP_OF.get(sc["step"], sc["step"])
    switch = (sc["fault"], sc["arg"]) == ("cancel", "switch")
    tasmota = step in ON_TASMOTA_LAYOUT and sc["route"].partition(">")[2] == "tasmota"
    return ([*(["tasmota"] if tasmota and not switch else []),
             *(["layout"] if step in ON_DEVICE_LAYOUT or (tasmota and switch) else [])])


def share_key(sc, moves):
    """What of the device under test (DEVICE) the outcome of `sc` turns on,
    as a key two devices share it by (scenario_times.spread): None where it
    is the device's alone (share_classes). `moves`: whether its helper moves
    (helper_moves)."""
    found = share_classes(sc)
    path = device_path()
    if found == ["tasmota"]:
        return ("tasmota", *path)
    if found == ["layout"]:
        return ("layout", *path, DEVICE.layout, moves)
    return None


def spread(macs, quick=False, where=Path("."), times_from=()):
    """The scenarios of the devices `macs` names, each its own list as
    `list` gives it (`quick`, a routine run's), those they share (share_key)
    dealt out among them, the longest first - as long as each took here and
    in `times_from` (suite_times) - so each is run once: written in `where`,
    one file a device, named for its results folder. What to say of each."""
    global MAC, DEVICE, ROUTES
    if len(set(macs)) != len(macs):
        raise ValueError("each device once")
    lists, files = {}, {}
    was = MAC, DEVICE, ROUTES
    try:
        for mac in macs:
            MAC, DEVICE = mac, device_kind(mac)
            ROUTES = routes_for(DEVICE)
            moves = helper_moves()
            lists[mac] = [(sc, share_key(sc, moves)) for sc in scenarios(quick)]
            files[mac] = where / f"{device_out(OUT, mac, DEVICE).name}.txt"
    finally:
        MAC, DEVICE, ROUTES = was
    dealt = scenario_times.spread(lists, suite_times(times_from))
    said = []
    for mac, scs in dealt.items():
        files[mac].write_text("".join(f"{sc['id']} {kind_of(sc)}\n" for sc in scs), encoding="utf-8")
        own = sum(key is None for _, key in lists[mac])
        said.append(f"{files[mac]}: {len(scs)} of its {len(lists[mac])} scenarios, {own} its own")
    return said


def device_out(out, mac, kind):
    """Where the results of `mac`, a device of `kind`, go: beside the S60's
    (`out`), in a folder of their own, as another test copy's do beside its
    kind's first: its scenarios share the S60's names, not their passes."""
    return saved_starts.results(out, kind, kinds.SONOFF_S60, device_copy(mac))


def suite_roots():
    """This suite's folders here, and those kept from other machines."""
    return [EMU, *scenario_times.kept(EMU)]


def suite_times(times_from=()):
    """How long each scenario took (scenario_times.times): in this suite's
    folders, and in `times_from`, other machines' copied here (--times-from)."""
    return scenario_times.times(*suite_roots(), *times_from)


def found():
    for line in fault_yield.found(fault_yield.rows(*suite_roots())):
        print(line)


def report():
    from collections import Counter
    rows = fault_verdicts.latest(RESULTS)
    print(Counter(r["verdict"] for r in rows.values()))
    for r in rows.values():
        if r["verdict"] != "PASS":
            print(f"  {r['verdict']:16} {r['id']}  runs={r.get('runs')}  {r.get('results', r.get('error'))}{fault_verdicts.starved_label(r['verdict'], r.get('notes', {}))}")


def main():
    import argparse
    global MAC, DEVICE, ROUTES, STUB_CLOUD, OUT, RESULTS, LOGS, FIRST, TUNER
    emulator_stats.mark("fault")   # its runs not taken for ones by hand
    if sys.argv[1:2] == ["status"]:   # its own arguments, as the Beken suite's (fault_status)
        sys.exit(fault_status.main(sys.argv[2:], scenarios(), EMU, "fault_suite.py status"))
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--device", help="the backed-up device's MAC, as emu.sh --device takes it")
    parser.add_argument("--stub-cloud", action="store_true",
                        help="each emulator serves its own local eWeLink stub (offline, fully "
                             "parallel, no cloud lock); the default uses the real cloud")
    parser.add_argument("command", choices=["prep", "prep-update", "starts", "list", "spread", "batch", "report",
                                            "found", "share"])
    parser.add_argument("file", nargs="?", help="batch, starts: the scenario ids to run, or to make the starts "
                        "for (else all); share: those to share out; list, spread: quick, for a routine run's")
    parser.add_argument("--kind", metavar="KEY", help="list: the kind of device to list for (kinds.py's key), in place "
                        "of --device: no device's record is read, no test copy made")
    parser.add_argument("--devices", nargs="+", metavar="MAC",
                        help="spread: the devices whose lists to make, each scenario they share run by one")
    parser.add_argument("workers", nargs="*",
                        help="share: how many emulators each machine runs, one number a machine; "
                             "list gate: small")
    emulator_instances.add_first_instance(parser, commands="prep, prep-update, starts, batch")
    saved_starts.add_options(parser, "batch", "starts")
    parser.add_argument("--times-from", action="append", default=[], type=Path, metavar="DIR",
                        help="share, spread: another machine's suite folders, copied here, for how long its "
                             "scenarios took")
    args = parser.parse_args()
    saved_starts.check_options(parser, args)
    FIRST = args.first_instance
    if args.command == "share":
        if not args.file or not args.workers or not all(each.isdigit() for each in args.workers):
            parser.error("share needs the ids file and each machine's emulators: share all.txt 4 4 6")
        args.workers = [int(each) for each in args.workers]
        try:
            for line in scenario_times.write_shares(args.file, args.workers, scenarios(),
                                                    suite_times(args.times_from)):
                print(line)
        except ValueError as exc:
            parser.error(str(exc))
        return
    STUB_CLOUD = STUB_CLOUD or args.stub_cloud
    if STUB_CLOUD and "AUTOFLASH_EMU_SUITE_DIR" not in os.environ:
        # Apart from the real cloud's results, whose batch would otherwise
        # take a stub run's passes for its own.
        OUT = EMU / "suite-stub"
        RESULTS, LOGS = OUT / "results.jsonl", OUT / "logs"
    if args.command in ("prep", "prep-update", "starts", "batch") and not args.device:
        parser.error("--device is needed: the backed-up device the emulators run copies of")
    MAC = args.device
    if args.kind and (MAC or args.command != "list"):
        parser.error("--kind is for list, in place of --device")
    # Without a device (list, report, found), the S60's scenarios and folders, or --kind's kind.
    DEVICE = device_kind(MAC) if MAC else (list_kind(args.kind, parser) if args.kind else DEVICE)
    # Made again for the device's chip: one made on import counted the S60's (cloud_workers).
    TUNER = Tuner()
    ROUTES = routes_for(DEVICE)
    if "AUTOFLASH_EMU_SUITE_DIR" not in os.environ:
        OUT = device_out(OUT, MAC, DEVICE)
        RESULTS, LOGS = OUT / "results.jsonl", OUT / "logs"
    listed = [args.file, *args.workers] if args.file else []
    if args.command == "spread" and args.file not in (None, "quick"):
        parser.error("spread takes only quick")
    if args.command == "list" and listed not in ([], ["quick"], ["gate"], ["gate", "small"]):
        parser.error("list takes quick, gate or gate small")
    if args.command == "spread":
        if not args.devices or args.device:
            parser.error("spread takes the devices as --devices MAC MAC ..., not --device")
        try:
            for line in spread(args.devices, args.file == "quick", times_from=args.times_from):
                print(line)
        except ValueError as exc:
            parser.error(str(exc))
        return
    {"prep": prep, "prep-update": prep_update, "list": lambda: listing(tuple(listed)), "report": report, "found": found,
     "starts": lambda: saved_starts.starts(needs(), list(scenarios()), args.file, args.again, args.check,
                                           **saved_starts.given(args)),
     "batch": lambda: batch(args.file, args.prep)}[args.command]()


if __name__ == "__main__":
    main()
