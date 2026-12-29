"""A run's report as data, for the project's API to count: what the screen's
report says (report.py), as fixed words and bounded numbers, and nothing that
identifies the person, their computer or their network. Read from the run's
record, not from the screen's words, which change as the screen does.

The device is named by a hash of its MAC, the same from any computer, so a
second run on it is known as the same device; the API stores only a keyed
hash of that. Every value here is one tools/repo/report_schema.py allows,
which the API holds every report to.
"""

from __future__ import annotations

import hashlib
import os
import platform
import re
from typing import Any, TYPE_CHECKING

from tools.autoflash import __version__, failures, hostsys, inching, interlock, interrupt, kinds, openbeken, records
from tools.autoflash import helper_protocol, motor, prompts, report, routes, runs, sonoff_kept, wifi_security
from tools.autoflash.routes import arrival
from tools.espressif import esp8266_record, identity_check, layouts as espressif_layouts
from tools.ewelink.firmware_name import A_NAME
from tools.ewelink.get_device_key import API

if TYPE_CHECKING:
    from tools.autoflash.context import Context
    from tools.autoflash.readout import Became

FORMAT = 1
DEVICE_PREFIX = "firmware-liberator device:"
# "put-back": the run ended with the device on the firmware it came from
# (report.run_result's "put back on ..."); "cancelled": the person stopped it.
RESULTS = ("converted", "updated", "put-back", "failed", "crashed", "cancelled")
# How the person stopped a cancelled run, sent as its stopped "error": q at a
# question, Ctrl-C (at once, or confirmed at a stage's end), or its window closed.
STOPPED_BY = ("quit", "ctrl-c", "window-closed")
# The highest number a device converted on one computer can have in a report
# (records.number_conversion): no cap on what people convert, only on what a
# report can claim.
NTH_DEVICE_LIMIT = 1_000_000
OS_FAMILIES = ("windows", "macos", "linux")
# The processor, as platform.machine() names it: which portable Pythons are used.
ARCHES = ("x86-64", "arm64", "other")
# Where an unexpected error came from in the tool's code (runner.crash_site).
CRASH_SITE = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,59} at tools/[A-Za-z0-9_./-]{1,120}\.py:[0-9]{1,6}")
# How letting the device through this computer's firewall went (firewall.ensure_firewall):
# no firewall in the way, a rule added, one there already, adding it failed,
# or an organisation's policy that ignores rules added here.
FIREWALL_OUTCOMES = ("none", "added", "there", "failed", "managed")
# What carries this computer to the device's network (hostsys.connection_towards).
CONNECTIONS = ("wifi", "ethernet", "other")
# How the tool was started (AUTOFLASH_LAUNCHER, set by start.sh and start.cmd),
# and from what: a git clone, or a download.
LAUNCHERS = ("start.sh", "start.cmd", "other")
INSTALLS = ("git", "download")
# The longest firmware name a report carries: Sonoff's run to 30 or so.
FIRMWARE_NAME_LIMIT = 64
# eWeLink's regions, for a run that signed in.
EWELINK_REGIONS = tuple(API)
# The most a count or time sent can be: no figure needs more.
CTRL_C_LIMIT, NETWORKS_LIMIT, WAIT_LIMIT = 99, 64, 7 * 86400
TOOL_VERSION = re.compile(r"\d{1,3}\.\d{1,3}\.\d{1,3}")
# Where the Python came from, by report.python_description's word for it;
# "other" for one it has since learnt.
PYTHON_SOURCES = {"portable": "portable", "start.sh's": "start-sh", "venv": "venv", "system": "system"}
PYTHON_WORDS = (*PYTHON_SOURCES.values(), "other")
# The end-of-run relay check (report.check_hardware and its kin), by how
# their Relay answer starts: anything else was not run or could not be.
CHECKS = ("passed", "failed", "not-run")
# How the run left the meter's calibration, from what its steps found:
# Sonoff's own, Tasmota carrying Sonoff's over (with its factory figures or
# not), skipped, ESPHome's Calibration sensor's source, OpenBeken's driver's
# (openbeken.calibration_state: Sonoff's store, or changed since), or not
# checked.
METER_WORDS = ("sonoff", "carried", "carried-factory", "skipped", "stock-nvs", "from-backup", "missing",
               "stock-store", "changed", "reported", "not-checked")
# How a device's readout ended (readout.Became), as its report says it: the
# website took it; it was kept unsent; the website had readouts like it, or
# could take no more; it was passed by (one of several), the person stopped
# it, or it failed or crashed.
ACCEPTED = "accepted"
KEPT = "kept"
NOT_NEEDED = "not-needed"
WEBSITE_FULL = "website-full"
SKIPPED = "skipped"
NOT_READ = "not-read"
CANCELLED = "cancelled"
FAILED = "failed"
CRASHED = "crashed"
READOUT_RESULTS = (ACCEPTED, KEPT, NOT_NEEDED, WEBSITE_FULL, SKIPPED, NOT_READ, CANCELLED, FAILED, CRASHED)
TEXT_LIMIT = 200
# The question a run or a readout was stopped at - q, Ctrl-C, or stop after
# a Ctrl-C - as its report's stopped "question" says it, the same for both
# (question_word): A1's each its own, as most stopped runs stop there. "other"
# for a question not named here.
QUESTION_WORDS = ("which-account", "ewelink-account", "ewelink-password", "password-refused",
                  "no-supported-device", "which-device", "not-found", "device-address", "which-device-here",
                  "which-readout", "which-firmware", "go-ahead", "press-a-key", "computer-password",
                  "after-ctrl-c", "weak-signal", "other")


def questions() -> tuple[tuple[str, str], ...]:
    """Each question QUESTION_WORDS names, as (how it begins as asked or
    named - prompts.stopped_at - and its word), but "other". Named where
    each is asked, in modules that build on this one."""
    from tools.autoflash import account, context, join, readout
    from tools.autoflash.routes import source
    return (
        (context.WHICH_ACCOUNT, "which-account"),
        (context.EWELINK_ACCOUNT, "ewelink-account"),
        (context.EWELINK_PASSWORD.split("{")[0], "ewelink-password"),
        (context.PASSWORD_REFUSED, "password-refused"),
        (account.NONE_SUPPORTED, "no-supported-device"),
        (account.WHICH_DEVICE, "which-device"),
        (account.NOT_FOUND, "not-found"),
        (account.DEVICE_ADDRESS, "device-address"),
        (readout.NOT_FOUND, "device-address"),
        (source.CHOOSE, "which-device-here"),
        (readout.CHOOSE, "which-readout"),
        (routes.WHICH_FIRMWARE, "which-firmware"),
        (prompts.GO_AHEAD, "go-ahead"),
        (prompts.PRESS_ANY_KEY, "press-a-key"),
        (prompts.SUDO_PASSWORD, "computer-password"),
        (prompts.AFTER_CTRL_C, "after-ctrl-c"),
        (join.WEAK_SIGNAL_QUESTION, "weak-signal"),
    )


def question_word(question: str | None) -> str | None:
    """The word a report gives the question a run or readout was stopped at
    (prompts.stopped_at): never its words, which may name the device or the
    account. None where it stopped at none."""
    if question is None:
        return None
    return next((word for start, word in questions() if question.startswith(start)), "other")

# Where a partition table the run refused was read: an Espressif device's
# flash, where its kind's Sonoff firmware reads it (Layout.sonoff_table_at),
# or a Beken kind's official update file (routes/beken/images.checked).
UPDATE_FILE = "update-file"
TABLE_PLACES = (*sorted({f"0x{layout.sonoff_table_at:x}" for layout in espressif_layouts.ALL}), UPDATE_FILE)
MODEL = re.compile(r"[A-Z0-9][A-Z0-9-]{0,23}")
VERSION = re.compile(r"\d{1,4}(\.\d{1,4}){1,3}")
OS_VERSION = re.compile(r"[A-Za-z0-9 ._()+/-]{1,48}")


def device_hash(mac: str | None) -> str | None:
    """The device, as the same 64 hex digits from any computer: None without a MAC."""
    digits = re.sub(r"[^0-9a-f]", "", (mac or "").lower())
    if len(digits) != 12:
        return None
    normal = ":".join(digits[i:i + 2] for i in range(0, 12, 2))
    return hashlib.sha256(f"{DEVICE_PREFIX}{normal}".encode()).hexdigest()


def os_info() -> dict[str, str]:
    """The operating system's family, and its version as report.py words it."""
    family = "windows" if hostsys.IS_WINDOWS else "macos" if hostsys.IS_MAC else "linux"
    words = re.sub(r"^(Windows|macOS|Linux) ", "", report.computer_description()).strip()
    words = "".join(char for char in words if OS_VERSION.fullmatch(char))[:48].strip()
    machine = platform.machine().lower()
    arch = "x86-64" if machine in ("x86_64", "amd64") else "arm64" if machine in ("arm64", "aarch64") else "other"
    return {"family": family, "version": words or "unknown", "arch": arch}


def python_info() -> dict[str, str]:
    version, _, source = report.python_description().partition(" (")
    return {"version": version if VERSION.fullmatch(version) else "unknown",
            "source": PYTHON_SOURCES.get(source.rstrip(")"), "other")}


# How a calibration's words begin, as the firmware says them, and the
# report's word for each: our ESPHome's Calibration sensor (devices/*/
# esphome.yaml, its `source`), and OpenBeken's driver (openbeken.
# CALIBRATION_STATES, CALIBRATION_CHANGED). tests/autoflash/test_report_data.py
# holds every word those say to one of these, so none is sent as "reported".
CALIBRATION_WORDS = (("stock NVS", "stock-nvs"), ("from backup", "from-backup"), ("missing", "missing"),
                     (openbeken.CALIBRATION_STATES["stock"], "stock-store"), (openbeken.CALIBRATION_CHANGED, "changed"))


def meter_word(captures: dict[str, Any], firmware: str | None) -> str:
    """How the run left the meter's calibration: one of METER_WORDS."""
    if firmware == "sonoff":
        return "sonoff"
    found: Any = None
    for key, value in captures.items():
        if key.endswith(".meter") or key.endswith(".calibration"):
            found = value   # the last step's counts: an update checks it again
    if isinstance(found, dict) and "skipped" in found:
        return "skipped"
    if isinstance(found, dict) and "changed" in found:
        return "carried-factory" if found.get("factory") else "carried"
    said = found.get("calibration") if isinstance(found, dict) else found
    if isinstance(said, str) and said:
        return next((word for start, word in CALIBRATION_WORDS if said.startswith(start)), "reported")
    return "not-checked"


def checks_word(hardware: dict[str, str] | None) -> str:
    """The report's Checks answer (report.checks_passed), as the API takes it."""
    return {"pass": "passed", "fail": "failed"}.get(report.checks_passed(hardware or {}), "not-run")


def plain(text: str, limit: int = TEXT_LIMIT) -> str:
    """`text` for the API: report.public_text's, in printable ASCII alone."""
    text = "".join(char for char in report.public_text(text, limit) if " " <= char <= "~")
    return text[:limit]


def stopped_step(ctx: Context) -> str | None:
    """The step a run stopped at, as report.run_result finds it."""
    failed = getattr(ctx, "last_failed_step", "")
    if failed:
        return failed
    return next((step for step, _, _ in routes.STEPS if not ctx.state.is_done(step)), None)


def stages(ctx: Context) -> dict[str, dict[str, int]]:
    """Each step the run timed: its seconds, how many times it was tried, how long it waited on the person, why this
    computer joined a device's own network in it, if it did, and how many times the
    person was asked to switch the device off and on: where the setup network
    and power cycles, which a run should never need, keep being needed."""
    captures = ctx.state.data.get("captures", {})
    found = {}
    for step, _, _ in routes.STEPS:
        seconds = captures.get(f"{step}.seconds")
        if not isinstance(seconds, (int, float)) or isinstance(seconds, bool):
            continue
        tries = captures.get(f"{step}.attempts")
        waited = captures.get(f"{step}.waited")
        cycles = captures.get(f"{step}.power_cycles")
        found[step] = {"seconds": min(int(seconds), 86400),
                       "tries": min(tries, 99) if isinstance(tries, int) and tries > 0 else 1,
                       # How long the person took over its questions.
                       "wait": min(max(int(waited), 0), WAIT_LIMIT) if isinstance(waited, (int, float)) else 0,
                       "setup_network": report.own_network_at(ctx.state, step),
                       "power_cycles": min(cycles, 99) if isinstance(cycles, int) and cycles > 0 else 0}
    return found


def converted_to_another(ctx: Context) -> bool:
    """Whether the run converted the device to a firmware other than Sonoff's:
    what the API counts as a conversion (website/api/reports.js) - not an
    update, a device put back, or one taken back to Sonoff's."""
    state = ctx.state
    return (not state.input("put_back") and runs.run_source(state) != "outdated"
            and routes.recorded_firmware(state) not in (None, "sonoff"))


def tag() -> str:
    """A report's tag: "dev" for the maintainer's own testing, left out of the
    figures - an emulator's run (hostsys.emulated) always, else
    AUTOFLASH_REPORT_TAG=dev - and "user" for everyone else's."""
    return "dev" if hostsys.emulated() or os.environ.get("AUTOFLASH_REPORT_TAG") == "dev" else "user"


def readout_payload(report_id: str, became: Became, seconds: float) -> dict[str, Any]:
    """One device's readout's report as the API takes it, but its proof: one
    report a readout, sent as it ends (readout.run). Nothing of the device's
    name in the account, nor the reference its readout was sent under; for
    how many one person converts, how many devices this computer has
    converted (records.converted_here)."""
    kind = kinds.for_account(became.product, became.model, among=kinds.EVERY)
    product, stock_model = became.product.strip().upper(), became.model.strip().upper()
    # Where eWeLink gave no product model, a kind with only one says it (report.run_model).
    product = product or (kind.only_product if kind else "")
    return {
        "format": FORMAT,
        "id": report_id,
        "tag": tag(),
        "tool": __version__,
        "kind": "readout",
        "result": became.outcome,
        "error": became.error if became.outcome == FAILED else None,
        "family": kind.family if kind else None,
        "device": kind.key if kind else None,
        "model": product if MODEL.fullmatch(product) else None,
        "stock_model": stock_model if MODEL.fullmatch(stock_model) else None,
        "stock_version": became.version if VERSION.fullmatch(became.version) else None,
        "whole": became.whole,
        "device_hash": device_hash(became.mac),
        "os": os_info(),
        "python": python_info(),
        "seconds": max(0, min(int(seconds), 7 * 86400)),
        "converted_here": min(records.converted_here(), NTH_DEVICE_LIMIT),
        # Where one stopped, failed or crashed: the stage (readout.STAGES), and
        # the question it was stopped at, as a run's report says them.
        "stopped": ({"step": became.step, "question": became.question}
                    if became.outcome in (CANCELLED, FAILED, CRASHED) else None),
        # Whether Sonoff's firmware still answered once the reader had not, as a run's.
        "stock_check": stock_check(became.stock_check),
        # Whether its identity could be rebuilt from its account record, as
        # outcomes alone (identity_check): None where its memory was not read.
        "identity_check": identity_check.valid(became.identity_check),
        "put_back": put_back(became),
        "too_old": too_old(became.update_offered),
        "flash_size_map": flash_size_map(became.size_map),
        "settings_kept": settings_kept(became.settings_kept),
    }


def put_back(became: Became) -> dict[str, Any] | None:
    """How a Beken device a readout stopped part way had left on its reader
    was put back on Sonoff's firmware (readout_beken.PUT_BACK): from which of
    PUT_BACK_SOURCES, None where it came to none, and how it ended, one of
    PUT_BACK_OUTCOMES. None for a device not found on it, or left there as
    the person stopped the readout: no failure of the tool's. A conversion
    that puts one back ends before its first stage, and sends no report."""
    from tools.autoflash import readout_beken   # it builds on the routes
    found = became.put_back or {}
    source, ended = found.get("source"), found.get("outcome")
    if ended not in readout_beken.PUT_BACK_OUTCOMES or (
            became.outcome == CANCELLED and ended == readout_beken.ON_READER):
        return None
    return {"source": source if source in readout_beken.PUT_BACK_SOURCES else None, "outcome": ended}


def too_old(offered: Any) -> str | None:
    """Whether eWeLink offers a device turned down as its Sonoff version is
    before those the tool reads (kinds.Kind.too_old) one that it reads, a word
    of kinds.UPDATES_OFFERED: None for one not turned down for it. The version
    is the report's stock_version. The same for a run and a readout."""
    return offered if offered in kinds.UPDATES_OFFERED else None


# The most a size map can be: half a byte of boot.bin's header.
SIZE_MAP_MOST = 15


def flash_size_map(found: Any) -> int | None:
    """The size map an ESP8266's flash was found laid out by
    (kinds.FLASH_SIZE_MAP), where the device was turned down as that
    is not its kind's: None for any other. A number the same on every device
    laid out so. The same for a run and a readout."""
    return found if type(found) is int and 0 <= found <= SIZE_MAP_MOST else None


# What an ESP8266's Sonoff firmware can be found to keep its settings in.
SETTINGS_FORMS = (esp8266_record.STORES, esp8266_record.RECORD)


def settings_kept(found: Any) -> str | None:
    """What an ESP8266's Sonoff firmware keeps its settings in
    (kinds.SETTINGS_KEPT), where the device was turned down as that is not
    what its kind's does: a word of SETTINGS_FORMS, None for any other. The
    same for a run and a readout."""
    return found if found in SETTINGS_FORMS else None


def settings_read(ctx: Context) -> str | None:
    """Where the run had what it carries across of Sonoff's settings from, one
    of sonoff_kept.REPORTED, whatever the chip: None for one that carries none,
    a move among them, or did not get so far. What it had a Dual R3's motor mode
    from, where the device did not tell it (motor.doubt), a move's too. Never a
    setting."""
    found, kind = sonoff_kept.source(ctx), kinds.recorded(ctx.state)
    if sonoff_kept.now(ctx) is not None:
        if kind and kind.motor_mode and not motor.found_now(ctx):
            found = sonoff_kept.NOT_UNDERSTOOD
    elif doubt := ctx.state.input(motor.DOUBT):
        found = doubt[1]
    return found if found in sonoff_kept.REPORTED else None


def carried(found: Any, outcomes: tuple[str, ...]) -> str | None:
    """How carrying inching or interlock across went, one of its `outcomes`
    (inching.OUTCOMES, interlock.OUTCOMES), whatever the chip: None for a device
    that had none to carry, or a run that did not get so far. Never a time, nor
    which relay. Where Sonoff's settings do not say, inching's speaks for both."""
    return found if found in outcomes else None


def stock_check(found: Any) -> str | None:
    """What the check before a switch off and on was asked for found
    (arrival.still_on_sonoff), as a report says it: a word of
    arrival.STOCK_CHECKS, or None where no check ran. The same for a run and
    a readout."""
    return found if found in arrival.STOCK_CHECKS.values() else None


def outcome(ctx: Context, ending: str) -> tuple[str, dict[str, Any] | None]:
    """How the run ended, as its report says it: its result, and where it
    stopped and why (None for one that converted) - the class of what it
    stopped with (failures.classify), or how the person stopped it."""
    if ending == "converted":
        put_back = ctx.state.input("put_back") or {}
        return ("put-back" if put_back else "updated" if runs.run_source(ctx.state) == "outdated"
                else "converted"), None
    if ending == "cancelled":
        # Where people stop, and how: no words, as nothing went wrong.
        return ending, {"step": stopped_step(ctx), "error": getattr(ctx, "stopped_by", None) or "quit", "text": "",
                        "crash_site": None, "question": question_word(getattr(ctx, "stopped_at", None))}
    reason = ctx.last_failure or ""
    text = plain(reason)
    # The class what stopped it said (errors.Abort's failure), else classed by
    # the words sent, as the API checks them (website/api/review.js), but for
    # words cut short, where the whole reason says more.
    site = getattr(ctx, "crash_site", None)
    said = getattr(ctx, "last_failure_class", None)
    # A crash escaped the runner: in the step under way, or in none (cli.py).
    step = (getattr(ctx, "last_failed_step", "") or None) if ending == "crashed" else stopped_step(ctx)
    return ending, {"step": step,
                    "error": "crash" if ending == "crashed"
                    else said if said in failures.CLASSES
                    else failures.classify(reason if text.endswith("...") else text),
                    "text": text,
                    "crash_site": site if isinstance(site, str) and CRASH_SITE.fullmatch(site) else None,
                    "question": None}


def payload(ctx: Context, report_id: str, seconds: float, resumed: bool, ending: str,
            hardware: dict[str, str] | None = None) -> dict[str, Any]:
    """The run's report as the API takes it, but its proof. `ending`:
    "converted", "failed", "crashed" or "cancelled" (how: ctx.stopped_by,
    one of STOPPED_BY)."""
    state = ctx.state
    kind = kinds.by_key(state.input("device_kind"))
    firmware = routes.recorded_firmware(state)
    espressif = kind is not None and kind.family == "espressif"
    record = records.read_device(state.input("device_mac") or "")
    captures = state.data.get("captures", {})
    source = runs.run_source(state)
    product = report.run_model(ctx)
    stock = str(state.input("stock_version") or record.get("stock_version") or "")
    readings = [value for key, value in captures.items() if key.endswith(".signal_dbm")
                and isinstance(value, int) and not isinstance(value, bool)]
    put_back = state.input("put_back") or {}
    result, stopped = outcome(ctx, ending)
    backup = state.input("backup_outcome") or ("existing" if routes.sonoff_backup_exists(ctx) else "not taken")
    # For a conversion, the device's number among those converted on this
    # computer (records.number_conversion): how many one computer converts.
    nth = record.get(records.CONVERTED_NUMBER)
    if result != "converted" or not converted_to_another(ctx) or not isinstance(nth, int) or isinstance(nth, bool):
        nth = None
    # The version that began a run another carried on: where resuming goes wrong.
    begun = state.input("begun_on")
    if not resumed or not isinstance(begun, str) or not TOOL_VERSION.fullmatch(begun) or begun == __version__:
        begun = None
    # The longest a device took to answer once switched off and on (arrival.until_back).
    back = state.input("back_after_power_cycle")
    back = min(back, WAIT_LIMIT) if isinstance(back, int) and not isinstance(back, bool) and back >= 0 else None
    return {
        "format": FORMAT,
        "id": report_id,
        "tag": tag(),
        "tool": __version__,
        "kind": "run",
        "result": result,
        "stopped": stopped,
        "family": kind.family if kind else None,
        "device": kind.key if kind else None,
        "model": product if MODEL.fullmatch(product) else None,
        "stock_version": stock if VERSION.fullmatch(stock) else None,
        "device_hash": device_hash(state.input("device_mac")),
        "firmware": firmware,
        "source": put_back.get("came_from") or source,
        "backup": backup,
        "identity": captures.get("R1.identity") if captures.get("R1.identity") in ("backup", "kept", "account")
        else None,
        "os": os_info(),
        "python": python_info(),
        "seconds": max(0, min(int(seconds), 7 * 86400)),
        "resumed": bool(resumed),
        "stages": stages(ctx),
        "signal": max(-127, min(min(readings), 0)) if readings else None,
        # Each only where its route has it, as report.report_fields shows them.
        "wifi_typed": bool(state.input("wifi_typed")) if espressif else None,
        "setup_network": report.own_network_joined(state),
        "power_cycled": bool(state.input("power_cycles")),
        "checks": checks_word(hardware),
        "meter": meter_word(captures, firmware) if kind and kind.has_meter else None,
        "nth_device": nth,
        "chip": chip_info(state),
        "computer": computer_info(state),
        "ewelink_region": ewelink_region(ctx),
        "ctrl_c_carried_on": min(interrupt.carried_on(), CTRL_C_LIMIT),
        "launcher": os.environ.get("AUTOFLASH_LAUNCHER") if os.environ.get("AUTOFLASH_LAUNCHER") in LAUNCHERS
        else "other",
        "install": "git" if (runs.ROOT / ".git").exists() else "download",
        **firmware_name_info(state, captures),
        "begun_on": begun,
        "back_after_power_cycle": back,
        "offers": offers_info(ctx),
        "table_refused": table_refused(state),
        "home_wifi": home_wifi(state, kind),
        "esp8266_boot": esp8266_boot(state),
        "esp8266_tasmota": esp8266_tasmota(state),
        "esp8266_esphome": esp8266_esphome(state),
        "esp8266_update": esp8266_update(state),
        "too_old": too_old(state.input(kinds.TOO_OLD)),
        "flash_size_map": flash_size_map(state.input(kinds.FLASH_SIZE_MAP)),
        "settings_kept": settings_kept(state.input(kinds.SETTINGS_KEPT)),
        "settings_read": settings_read(ctx),
        "inching": carried(state.input(inching.OUTCOME), inching.OUTCOMES),
        "interlock": carried(state.input(interlock.OUTCOME), interlock.OUTCOMES),
        "stock_check": stock_check(state.input(arrival.STOCK_CHECK)),
        # Whether the identity in the backup C3 took could be rebuilt from the
        # account record, as outcomes alone (identity.check_backup).
        "identity_check": identity_check.valid(state.input(IDENTITY_CHECK)),
    }


# Where a run keeps its identity check's outcomes (routes/espressif/identity.check_backup).
IDENTITY_CHECK = "identity_check"


def table_refused(state: Any) -> dict[str, str] | None:
    """The partition table the run refused, as its SHA-256 and where it was
    read (installer.require_known_layout, routes/beken/images.checked): None
    for a run that refused none. A table is the same on every device of a
    model and firmware, so its hash says nothing of the device."""
    found = state.input("table_refused") or {}
    sha, at = found.get("sha256"), found.get("at")
    if not (isinstance(sha, str) and re.fullmatch(r"[0-9a-f]{64}", sha) and at in TABLE_PLACES):
        return None
    return {"sha256": sha, "at": at}


def home_wifi(state: Any, kind: kinds.Kind | None) -> dict[str, Any] | None:
    """What the helper said the device's network asks to join (one of
    helper_protocol.SECURITIES, or wifi_security.UNKNOWN), on which chip,
    and whether the run was refused for it (wifi_security.require_joinable):
    None for a run that never asked, as one that ran no helper. Never the
    network's name. The firmware it was refused for is the report's own."""
    found = state.input(wifi_security.HOME_WIFI) or {}
    security, refused = found.get("security"), found.get("refused")
    if kind is None or security not in HOME_WIFI_SECURITIES or not isinstance(refused, bool):
        return None
    return {"security": security, "chip": kind.chip, "refused": refused}


# What home_wifi says of a network's security.
HOME_WIFI_SECURITIES = (*helper_protocol.SECURITIES, wifi_security.UNKNOWN)


def esp8266_boot(state: Any) -> dict[str, Any] | None:
    """What an ESP8266 run found of the device's boot.bin, and which way it
    went on from it (routes/esp8266/helper.BOOT): boot.bin's version as it
    prints it, None where it holds none; the SHA-256 esp8266_boot.PROBE_TESTED
    knows a boot.bin by; and the plan (esp8266_helper.PLANS) and why
    (esp8266_helper.REASONS), None before the run chose. None for a run that
    read no boot.bin. A boot.bin is Sonoff's or Espressif's, the same on every
    device that has it, so it says nothing of the device's owner; an unknown
    one counted tells the project which to try next."""
    from tools.autoflash.routes.esp8266 import helper as esp8266_helper   # it builds on the routes
    found = state.input(esp8266_helper.BOOT) or {}
    sha256, version = found.get("sha256"), found.get("version")
    if not isinstance(sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", sha256):
        return None
    return {"version": version if isinstance(version, str) and BOOT_VERSION.fullmatch(version) else None,
            "sha256": sha256,
            "plan": found.get("plan") if found.get("plan") in esp8266_helper.PLANS else None,
            "reason": found.get("reason") if found.get("reason") in esp8266_helper.REASONS else None}


# A boot.bin's version as esp8266_boot.boot_version reads it ("1.7(5d6f877)"),
# sent only where it is printable and short.
BOOT_VERSION = re.compile(r"[ -~]{1,32}")


def esp8266_tasmota(state: Any) -> dict[str, Any] | None:
    """Which way an ESP8266 run took official Tasmota on
    (routes/esp8266/tasmota.ROUTE): the route, "direct" from the installer's
    high link or "via-lite" (one of ROUTES), why (one of REASONS), and how
    many bytes in front of the high link the full build ends, negative
    where it ends past it (within ROOM_MOST either way). None for a run
    that wrote no Tasmota on an ESP8266. Every device has the same figures
    for one release of the tool and of Tasmota: nothing of its owner's. A
    full build outgrowing the high link shows here before it goes past it."""
    from tools.autoflash.routes.esp8266 import tasmota as esp8266_tasmota_route   # it builds on the routes
    found = state.input(esp8266_tasmota_route.ROUTE) or {}
    room = found.get("room")
    if (found.get("route") not in esp8266_tasmota_route.ROUTES or found.get("reason") not in esp8266_tasmota_route.REASONS
            or not isinstance(room, int) or isinstance(room, bool) or abs(room) > ROOM_MOST):
        return None
    return {"route": found["route"], "reason": found["reason"], "room": room}


# The most the room Tasmota has in front of the high link can be, either way:
# an ESP8266's 1 MB flash.
ROOM_MOST = 0x100000


def esp8266_esphome(state: Any) -> dict[str, Any] | None:
    """Where this project's ESPHome was written from on an ESP8266, one of
    routes/esp8266/esphome.ROUTES (None where the run was refused at A5,
    before L1 chose), and how many bytes in front of that link it ends
    (esphome.ROOM; at A5, in front of user2), negative past it, where the
    run was refused (within ROOM_MOST either way), as esp8266_tasmota's room
    says Tasmota's. None for a run that checked no ESPHome. The same on
    every device for one release of the tool: nothing of its owner's."""
    from tools.autoflash.routes.esp8266 import esphome as esp8266_esphome_route   # it builds on the routes
    found = state.input(esp8266_esphome_route.ROOM) or {}
    route, room = found.get("route"), found.get("room")
    if "route" not in found or (route is not None and route not in esp8266_esphome_route.ROUTES):
        return None
    if not isinstance(room, int) or isinstance(room, bool) or abs(room) > ROOM_MOST:
        return None
    return {"route": route, "room": room}


def esp8266_update(state: Any) -> dict[str, Any] | None:
    """How the update an ESP8266 run had Tasmota fetch from this computer went
    (routes/esp8266/own_update.UPDATES): the step (one of STEPS), and how
    many sends of it Tasmota refused, its MD5 not that of what came, and how
    many it never came for (COUNTS, each UPDATES_MOST at most). None for a
    run that had it make none. Counts alone: nothing of its owner's."""
    from tools.autoflash.routes.esp8266 import own_update   # it builds on the routes
    found = state.input(own_update.UPDATES) or {}
    counts = [found.get(name) for name in own_update.COUNTS]
    if found.get("step") not in own_update.STEPS or not all(
            isinstance(count, int) and not isinstance(count, bool) and count >= 0 for count in counts):
        return None
    return {"step": found["step"], **{name: min(count, UPDATES_MOST) for name, count in zip(own_update.COUNTS, counts)}}


# The most sends of one kind a report counts: a run done again and again keeps counting.
UPDATES_MOST = 99


def offers_info(ctx: Context) -> dict[str, Any]:
    """The offers sent beside the run, as far as they had got: counts and
    flags alone (offers.report_counts)."""
    from tools.autoflash import offers   # which reads this module
    return offers.report_counts(ctx)


def firmware_name_info(state: Any, captures: dict[str, Any]) -> dict[str, Any]:
    """The name the device's own updater checks, as the run learned it
    (account.note_firmware_name, kept as its step's firmware_name), and
    whether it is the name this tool wraps its firmware under for that kind:
    one that is not may turn the update down."""
    name = None
    for key, value in captures.items():
        if key.endswith(".firmware_name") and isinstance(value, str) and value:
            name = value
    if name is None or len(name) > FIRMWARE_NAME_LIMIT or not A_NAME.fullmatch(name):
        return {"firmware_name": None, "firmware_name_expected": None}
    kind = kinds.by_key(state.input("device_kind"))
    return {"firmware_name": name, "firmware_name_expected": name == kind.wrapper_model if kind else None}


def chip_info(state: Any) -> dict[str, Any]:
    """The chip's revision, the flash chip's ID and size, as the installer
    said them (installer.note_hardware): an Espressif run's alone."""
    found = state.input("hardware") or {}
    revision, flash_id, size = found.get("revision"), found.get("flash_id"), found.get("flash_mb")
    return {"revision": revision if isinstance(revision, str) and re.fullmatch(r"\d{1,3}\.\d{1,3}", revision) else None,
            "flash_id": flash_id if isinstance(flash_id, str) and re.fullmatch(r"[0-9a-f]{6}", flash_id) else None,
            "flash_mb": size if isinstance(size, int) and not isinstance(size, bool) and 0 < size <= 128 else None}


def computer_info(state: Any) -> dict[str, Any]:
    """What on this computer's side may get in a run's way: what carries it to
    the device's network, a VPN, how many networks it is on, the note on other
    security software shown, the firewall rule, administrator rights asked
    for. Asked of the system as the report is made; nothing is sent anywhere."""
    device_ip = state.input("device_ip")
    connection = hostsys.connection_towards(device_ip) if device_ip else None
    firewall = state.input("firewall_outcome")
    return {"connection": connection if connection in CONNECTIONS else None,
            "vpn": hostsys.vpn_active(),
            "networks": min(len(hostsys.lan_networks()), NETWORKS_LIMIT),
            "security_note": bool(hostsys.security_note_shown),
            "firewall": firewall if firewall in FIREWALL_OUTCOMES else None,
            "admin": bool(hostsys.asked_for_admin)}


def ewelink_region(ctx: Context) -> str | None:
    """The region of the eWeLink account the run signed in to, if it did."""
    held = getattr(getattr(ctx, "ewelink", None), "held", None)
    region = held[0] if isinstance(held, tuple) and held else None
    return region if region in EWELINK_REGIONS else None
