"""The Espressif routes: every step of every direction,
and what the runner needs to know of each - which write to the device, which
may be tried again, what each is called and what it leaves behind.
"""

from __future__ import annotations

from typing import Any, Callable, TYPE_CHECKING

from tools.autoflash import esphome as esphome, kinds
from tools.autoflash.device import DeviceError
from tools.autoflash.errors import Abort
from tools.autoflash.routes import update
from tools.autoflash.routes.espressif import arrived, bundle, helper, identity, installer, onward, source, tasmota
from tools.autoflash.routes.espressif.evidence import ATTEMPTED_EVIDENCE, DESTRUCTIVE_STEPS  # noqa: F401
from tools.autoflash.routes.espressif import images

# Sonoff's firmware goes back on from the device's own backup where this computer
# has it - or else from Sonoff's official firmware and the device's identity
# (sonoff_without_backup).
SONOFF_FROM_BACKUP = True


def sonoff_without_backup(ctx: Context, source: str) -> str | None:
    """What going back to Sonoff's firmware uses for a device with no backup on
    this computer, once it is chosen - before anything is written - in words
    for the run; None where there is nothing. Sonoff's official firmware is
    always to be had; the device's identity is what may not be. A device on
    Tasmota keeps it in a sector this reads; failing that, the eWeLink
    account's record of the device rebuilds it. ESPHome, and a device part way,
    keep it too - in that sector and in Sonoff's settings - but only the
    helper can read them (R1 does): with no record in the account, the run
    goes on counting on them, as a device this tool converted has them. (An
    ESP8266's counts on nothing unread, its firmware had only by the
    device's id: routes/esp8266's sonoff_without_backup.)"""
    if kinds.of_run(ctx.state).ais_sdk:
        raise Abort("this device cannot go back to Sonoff's firmware from this computer: there is no backup of it "
                    f"here, and {identity.AIS_SDK}, on the computer that first converted it. Nothing has been "
                    "written: go back to Sonoff's firmware there, or choose Tasmota or ESPHome here")
    try:
        kept = source in ("tasmota", "untemplated") and identity.kept_in_sector(ctx) is not None
    except (DeviceError, OSError):
        kept = False  # only what a run would use is said here
    if kept:
        return "the Sonoff identity the device keeps, with Sonoff's official firmware"
    counted_on = source in ("esphome", "committed", "safeboot")
    try:
        record = identity.account_record(ctx) is not None
    except identity.AccountUnreachable as exc:
        if not counted_on:
            raise identity.not_to_be_had_now(exc) from exc
        record = False   # the identity the device keeps is counted on
    if counted_on:
        return ("the Sonoff identity the device keeps" + (" - or, failing that, your eWeLink account's record of it"
                                                          if record else "") + ", with Sonoff's official firmware")
    if record:
        return "your eWeLink account's record of the device, with Sonoff's official firmware"
    return None


if TYPE_CHECKING:
    from tools.autoflash.context import Context

# What a device of this family may run: the firmware a run installs, by its key.
FIRMWARES = {"tasmota": "Tasmota", "esphome": "ESPHome", "sonoff": "Sonoff"}
# After this step the device no longer runs its Sonoff firmware.
POINT_OF_NO_RETURN = "C2"
# The steps a dry run goes through (--dry-run): those that only read, before
# the first that writes - the prerequisites. It stops there, as
# every step after needs what that one would have written (runner.run_steps, cli.cmd_step).
READ_ONLY_STEPS = {"A0", "A1", "A2", "A3", "A5"}


def published_version(kind: kinds.Kind, firmware: str) -> str | None:
    """The release of `firmware` this tool installs on a device of `kind`: its
    own ESPHome's, and the official Tasmota it pins."""
    return {"esphome": str(images.image_pin(kind)["version"]),
            "tasmota": str(images.chip_of(kind).pin("tasmota")["version"])}.get(firmware)


def resume_check(ctx: Context) -> None:
    """A resumed run checks its bundle first (routes.FAMILY.RESUME_CHECK):
    official Tasmota's, the one bundle every route takes."""
    bundle.bundle_of_this_version(ctx)


RESUME_CHECK = resume_check
# What an update of a device just converted needs first (runner.bring_up_to_date):
# official Tasmota's bundle, of this release rather than the one the run began with.
PREPARE_UPDATE = {"tasmota": tasmota.prepare_update}


# From Sonoff's firmware, after the start every route shares (routes.STOCK_START:
# A0, the device found in eWeLink, the firmware chosen): the installer (the
# helper) sent through eWeLink, and the backup read through it.
COMMON_STEPS: list[tuple[str, str, Callable[[Context], dict[str, Any]]]] = [
    ("A5", "Offline preconditions", bundle.step_check),
    ("A2", "Discover, metadata and device key", installer.step_discover),
    ("C2", "Stock to recovery bridge", installer.step_bridge),
    ("C3", "Back up the Sonoff firmware", installer.step_backup),
]
# Official Tasmota, from a device on Tasmota's layout and its safeboot: taken
# by the safeboot, set up, and checked - on every route to Tasmota.
OFFICIAL_TASMOTA_STEP = ("F2", "Official Tasmota, uploaded to its safeboot", tasmota.step_canonical)
SET_UP_TASMOTA_STEP = ("F4", "Wi-Fi, SaveData and the device's template", tasmota.step_configure)
VERIFY_TASMOTA_STEP = ("H1", "Verify the four regions", tasmota.step_verify)
# Once the helper runs, it writes it all, planned on this computer
# (helper.py): ESPHome's bootloader, then ESPHome with the identity; or
# Tasmota's official Safeboot, its settings and layout with the identity, which
# then takes official Tasmota (F2) and is set up as any Tasmota the tool
# installs (F4, H1); or Sonoff's own firmware back (R1), then started (R2).
HELPER_BOOTLOADER_STEP = ("D5", "ESPHome's bootloader, once for every firmware", helper.step_bootloader)
SONOFF_BACK_STEP = ("R1", "The device's own Sonoff firmware and settings", helper.step_sonoff_back)
SONOFF_STARTED_STEP = ("R2", "Sonoff's firmware started and on the Wi-Fi", arrived.step_sonoff_check)
HELPER_STEPS: dict[str, list[tuple[str, str, Callable[[Context], dict[str, Any]]]]] = {
    "esphome": [
        HELPER_BOOTLOADER_STEP,
        ("I1", "ESPHome and the Sonoff identity, every block checked", helper.step_esphome_install),
        ("I2", "ESPHome started and on the Wi-Fi", arrived.step_esphome_check),
    ],
    "tasmota": [
        HELPER_BOOTLOADER_STEP,
        ("S1", "Tasmota's safeboot, settings and layout, every block checked", helper.step_tasmota_layout),
        OFFICIAL_TASMOTA_STEP, SET_UP_TASMOTA_STEP, VERIFY_TASMOTA_STEP,
    ],
    "sonoff": [HELPER_BOOTLOADER_STEP, SONOFF_BACK_STEP, SONOFF_STARTED_STEP],
}
# From a converted device: the helper sent to the firmware it runs, as that
# firmware takes an update (onward.py) - to ESPHome as an ESPHome update, to
# Tasmota through its safeboot - which then goes on as from Sonoff's.
HELPER_FROM = {
    "esphome": ("X3", "The installer, sent to ESPHome as an update", onward.step_helper_from_esphome),
    "tasmota": ("L2", "The installer, uploaded to Tasmota's safeboot", onward.step_helper_from_tasmota),
}
# What every run of this family begins with, after A0: the checks on this computer.
START_STEPS = [step for step in COMMON_STEPS if step[0] == "A5"]
# "installer": one a run left on this tool's installer (the helper), part
# way from Sonoff's firmware, or from another on a move: the backup and what
# follows need only the installer, not eWeLink.
# "committed": one a run of this computer's left past S1, on Tasmota's safeboot
# with Tasmota's layout, official Tasmota not yet taken - which only this
# computer's record of that run can tell from a converted device's own
# safeboot.
# "safeboot": a converted device on Tasmota's own safeboot, its Tasmota missing -
# an upload through Tasmota's page that failed part way (another firmware's
# whole-flash image, say): official Tasmota goes back on; or it goes on from
# the safeboot, as from Tasmota.
# "untemplated": official Tasmota without the device's template, on a device this
# computer knows, not left past S1 by its runs: a converted device that lost
# it, which switches nothing.  It leaves Tasmota as any converted device;
# staying on Tasmota, it is given the template.
SOURCES = ("sonoff", "tasmota", "esphome", "committed", "installer", "safeboot", "untemplated", "outdated")
# What runs of earlier releases began from that no route of this one's goes
# from: their records are still read (routes.steps_of), and their route is
# their start and a step that stops them - the device part way on firmware
# this release does not install, which it does not carry on
# (source.EARLIER_PART_WAY) - so none ends as if converted.
EARLIER_SOURCES = ("midway", "tasmota-direct")
EARLIER_STEP = ("A6", "A run of an earlier release, not carried on", source.step_earlier_part_way)
TASMOTA_BACK_STEP = ("T1", "Official Tasmota back, from Tasmota's safeboot", tasmota.step_tasmota_back)
# "outdated": an earlier release of the ESPHome or official Tasmota this tool
# installs (routes/update.py): updated as its firmware takes any update, its
# settings kept; left for another firmware, it is a run from the one it runs.
UPDATE_STEPS: dict[str, list[tuple[str, str, Callable[[Context], dict[str, Any]]]]] = {
    "esphome": [
        ("U1", "This release's ESPHome, sent as an ESPHome update", onward.step_esphome_update),
        ("U2", "ESPHome updated, on the Wi-Fi and kept", onward.step_esphome_updated),
    ],
    "tasmota": [
        ("U5", "This release's Tasmota, uploaded to Tasmota's safeboot", tasmota.step_tasmota_update),
        ("U6", "Tasmota updated and on the Wi-Fi", tasmota.step_tasmota_updated),
    ],
}


# An update that brings a newer bootloader than the device's
# (onward.update_brings_bootloader): through the helper, which alone writes
# one, as a move sends it - then ESPHome's bootloader (D5), and the update:
# to ESPHome, this release's beside the helper (I1), its settings kept; to
# Tasmota, its safeboot started again, its settings as they were (T2), and
# this release's uploaded to it as any Tasmota update (U5).
HAND_BACK_STEP = ("T2", "Back to Tasmota's safeboot, its settings kept", helper.step_hand_back)
UPDATE_THROUGH_HELPER: dict[str, list[tuple[str, str, Callable[[Context], dict[str, Any]]]]] = {
    "esphome": [HELPER_FROM["esphome"], HELPER_BOOTLOADER_STEP, HELPER_STEPS["esphome"][1],
                UPDATE_STEPS["esphome"][1]],
    "tasmota": [HELPER_FROM["tasmota"], HELPER_BOOTLOADER_STEP, HAND_BACK_STEP, *UPDATE_STEPS["tasmota"]],
}
# A move from Tasmota put back where Sonoff's firmware cannot be
# (sonoff.put_back), Tasmota's safeboot still whole: handed back to it and
# official Tasmota taken as an update is, Tasmota's own settings kept - the
# update through the helper's steps after D5 (routes.route_source).
HAND_BACK_STEPS = UPDATE_THROUGH_HELPER["tasmota"][2:]
update_brings_bootloader = onward.update_brings_bootloader


def steps_for(firmware: str, source: str = "sonoff") -> list[tuple[str, str, Callable[[Context], dict[str, Any]]]]:
    """The steps from `source` firmware to `firmware` (none, if it is the same)."""
    if firmware == source:
        return []
    if source in EARLIER_SOURCES:
        return START_STEPS + [EARLIER_STEP]
    if source == update.PUT_BACK:
        # A move put back onto the firmware it came from (sonoff.put_back):
        # on from the helper as the move went (HELPER_FROM), its steps done.
        return START_STEPS + [HELPER_FROM[firmware]] + HELPER_STEPS[firmware]
    if source in ("outdated", update.THROUGH_HELPER):
        if firmware not in UPDATE_STEPS:
            raise ValueError(f"no route from {source} to {firmware}")
        return START_STEPS + (UPDATE_STEPS if source == "outdated" else UPDATE_THROUGH_HELPER)[firmware]
    if source == "sonoff":
        if firmware == "sonoff":
            raise ValueError("no route from sonoff to sonoff")
        return COMMON_STEPS + HELPER_STEPS[firmware]
    if source == "installer":
        backup = [step for step in COMMON_STEPS if step[0] == "C3"]
        if firmware == "sonoff":
            # Sonoff's firmware started again, or written back by the helper,
            # under whichever bootloader the device has: Sonoff's starts it
            # as ESPHome's does, and is still there only where neither S1 nor
            # I1 ran, so no D5 (helper.step_bootloader).
            return START_STEPS + backup + [SONOFF_BACK_STEP, SONOFF_STARTED_STEP]
        return START_STEPS + backup + HELPER_STEPS[firmware]
    if source == "committed" and firmware == "tasmota":
        # Official Tasmota, from where the run left it.
        return START_STEPS + [OFFICIAL_TASMOTA_STEP, SET_UP_TASMOTA_STEP, VERIFY_TASMOTA_STEP]
    if source == "safeboot" and firmware == "tasmota":
        # Tasmota back first, as it was.
        return START_STEPS + [TASMOTA_BACK_STEP]
    if source == "untemplated" and firmware == "tasmota":
        return START_STEPS + [SET_UP_TASMOTA_STEP]
    # From ESPHome, or Tasmota however it is - its safeboot too, where S1 or
    # Tasmota's own upload left it - the helper sent to it, then on from the
    # helper, ESPHome's bootloader first on every way, as from Sonoff's.
    moved = "esphome" if source == "esphome" else "tasmota"
    return START_STEPS + [HELPER_FROM[moved]] + HELPER_STEPS[firmware]


# Steps run again by themselves when they fail for a reason that may pass -
# the network, mostly.  Each is safe to repeat: it only reads, or writes only
# what it checks first, or sets what it sets again.  Not the steps that ask
# for anything, nor C2, which must happen once.
# S1 writes only what is not right yet, its table whole as the last write, and
# once the device runs Tasmota's safeboot finds it there and stops; I1 and R1
# alike, until the device restarts into what they wrote, which they find.
# D5 rewrites only a sector not right yet. X3 and L2 find the installer
# there already, or send it again to the firmware it was not taken by.
# U1 sends ESPHome an update, which it writes to the slot it does not run from;
# U5 switches Tasmota to its safeboot, which takes app0 again until it holds.
# I2 only waits for ESPHome and gives it the calibration, and its motor's or
# relays' settings, again, as R2 only waits for Sonoff's firmware; T1 finds Tasmota back already, or uploads to
# Tasmota's safeboot only.
RETRY_STEPS = {"A2", "F4", "H1", "I1", "I2", "S1", "X3", "L2", "D5", "R1", "R2", "T1", "U1", "U2", "U5", "U6"}
# A step whose verifier doubts it, recorded done, is done again, unasked.
STEP_VERIFIERS = {**tasmota.STEP_VERIFIERS, "U1": update.still_updated, "U5": update.still_updated}
# The steps whose transfers go through the installer: it raises its own
# network once off the home one a while, and the step carried on there goes
# around the router (installer.reach_bridge), or gives the installer the
# Wi-Fi to join (installer.give_installer_wifi). By their handler.
OWN_NETWORK_STEPS = {installer.step_backup, helper.step_bootloader, helper.step_esphome_install,
                     helper.step_tasmota_layout, helper.step_sonoff_back}
# The steps that send the installer to a device not yet running it, by their
# handler: C2 through eWeLink, X3 to ESPHome as an update, L2 to Tasmota's
# safeboot. Done, the device runs it (the fault suites' reached_installer).
INSTALLER_SENDERS = {installer.step_bridge, onward.step_helper_from_tasmota, onward.step_helper_from_esphome}
# The steps run on a Tasmota given the Wi-Fi: one that has lost its settings
# instead raises its own network (F4 looks for that itself, F2 starts on its
# safeboot). Not where the step runs on the installer (OWN_NETWORK_STEPS).
ERASED_CHECK_STEPS = {"L2", "H1"}


# Each step's name on its stage line, in words that need no knowledge of the
# internals.
STAGE_NAMES = {
    "A5": "Validating local files",
    "A2": "Querying Sonoff firmware",
    "C2": "Sending installer firmware",
    "C3": "Backing up Sonoff firmware",
    "X3": "Sending installer firmware",
    "L2": "Sending installer firmware",
    "F2": "Installing Tasmota",
    "F4": "Configuring Tasmota",
    "H1": "Verifying conversion",
    "S1": "Installing Tasmota's safeboot",
    "I1": "Installing ESPHome",
    "I2": "Checking ESPHome",
    "D5": "Updating the bootloader",
    "R1": "Restoring Sonoff firmware",
    "R2": "Checking Sonoff firmware",
    "T1": "Putting Tasmota back",
    "U1": "Updating ESPHome",
    "U2": "Checking ESPHome",
    "U5": "Updating Tasmota",
    "U6": "Checking Tasmota",
}
# Where a shared step means something else on the way to another firmware.
TARGET_STAGE_NAMES: dict[str, dict[str, str]] = {}


# What each step does, in words that assume no knowledge of the internals.
PLAIN_DESCRIPTION = {
    "A5": "checks the files on this computer before anything is touched",
    "A2": "asks the device what firmware it is running",
    "C2": "replaces the device's Sonoff firmware with this tool's small installer",
    "C3": "keeps a backup of the device's Sonoff firmware on this computer",
    "X3": "sends ESPHome this tool's small installer as an ordinary update, which then takes its place",
    "L2": "uploads this tool's small installer to Tasmota's safeboot, which then takes Tasmota's place",
    "F2": "installs the full Tasmota now that the new layout is in place",
    "F4": "sets up Wi-Fi, saves settings and applies the device's template",
    "H1": "checks the finished device against the official files",
    "S1": "writes Tasmota's safeboot, its settings with your Wi-Fi and its memory layout, every block checked",
    "I1": "writes ESPHome into the device, checks every block, and switches to it",
    "I2": "checks the device has started ESPHome and joined your Wi-Fi",
    "D5": "updates the device's bootloader, the program that starts its firmware",
    "R1": "writes the device's own Sonoff firmware and settings back, from its backup or its identity",
    "R2": "checks the device has started its Sonoff firmware and joined your Wi-Fi",
    "T1": "puts official Tasmota back from its safeboot, its settings kept as they are",
    "U1": "sends the device this release's ESPHome as an ordinary ESPHome update, its settings kept",
    "U2": "checks the device has started the updated ESPHome, joined your Wi-Fi and kept it",
    "U5": "switches Tasmota to its safeboot and uploads this release's Tasmota to it, its settings kept",
    "U6": "checks the device has started the updated Tasmota and joined your Wi-Fi, then checks its meter",
}
