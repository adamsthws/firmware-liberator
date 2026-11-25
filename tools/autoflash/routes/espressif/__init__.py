"""The Espressif routes: every step of every direction,
and what the runner needs to know of each - which write to the device, which
may be tried again, what each is called and what it leaves behind.
"""

from __future__ import annotations

from typing import Any, Callable, TYPE_CHECKING

from tools.autoflash import account, esphome as esphome, kinds
from tools.autoflash.device import DeviceError
from tools.autoflash.errors import Abort
from tools.autoflash.routes import update
from tools.autoflash.routes.espressif import arrived, bundle, commit, helper, hub, identity, installer, mover, sonoff, tasmota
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
    interim Tasmota can read them (R1 does): with no record in the account,
    the run goes on counting on them, as a device this tool converted has them."""
    if kinds.of_run(ctx.state).ais_sdk:
        raise Abort("this device cannot go back to Sonoff's firmware: there is no backup of it on this computer, "
                    f"and {identity.AIS_SDK}")
    try:
        kept = source in ("tasmota", "untemplated") and identity.kept_in_sector(ctx) is not None
    except (DeviceError, OSError):
        kept = False  # only what a run would use is said here
    if kept:
        return "the Sonoff identity the device keeps, with Sonoff's official firmware"
    record = identity.account_record(ctx) is not None
    if source in ("esphome", "midway", "committed", "safeboot"):
        return ("the Sonoff identity the device keeps" + (" - or, failing that, your eWeLink account's record of it"
                                                          if record else "") + ", with Sonoff's official firmware")
    if record:
        return "your eWeLink account's record of the device, with Sonoff's official firmware"
    return None


# Tasmota to ESPHome without the hub, for a device found with ESPHome's bootloader
# already (source.leaves_tasmota_direct): the steps a run takes, not what it left
# from, which stays "tasmota" (routes.route_source). Every other device goes through
# the hub, so that every device ends with the same bootloader.
DIRECT_FROM_TASMOTA = "tasmota-direct"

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
    """A resumed run checks its bundle first (routes.FAMILY.RESUME_CHECK), of
    the kind its route takes (through_the_hub)."""
    from tools.autoflash import routes   # the families' routes, which import this package
    ctx.state.set_input(bundle.KIND_INPUT, "full" if through_the_hub(routes.steps_of(ctx.state)) else "official")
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
    ("A2", "Discover, metadata and device key", account.step_discover),
    ("C2", "Stock to recovery bridge", installer.step_bridge),
    ("C3", "Back up the Sonoff firmware", installer.step_backup),
]
# The hub every route but DIRECT_FROM_TASMOTA passes through: Sonoff's layout,
# the Berry Tasmota running from slot 1, ESPHome's bootloader in place.
HUB_STEPS: list[tuple[str, str, Callable[[Context], dict[str, Any]]]] = [
    ("D4", "Promote to high slot and freeze NVS", hub.step_promote),
    ("D5", "ESPHome's bootloader, once for every firmware", hub.step_bootloader),
]
# The device's Sonoff identity, kept where Tasmota's layout keeps it, and where it
# outlasts ESPHome's settings being wiped as the device leaves ESPHome.
KEEP_IDENTITY_STEP = ("K1", "Keep the Sonoff identity at the top of memory", hub.step_keep_identity)
# Official Tasmota, from a device on Tasmota's layout and its safeboot: taken
# by the safeboot, set up, and checked - on every route to Tasmota.
OFFICIAL_TASMOTA_STEP = ("F2", "Official Tasmota, uploaded to its safeboot", tasmota.step_canonical)
SET_UP_TASMOTA_STEP = ("F4", "Wi-Fi, SaveData and the device's template", tasmota.step_configure)
VERIFY_TASMOTA_STEP = ("H1", "Verify the four regions", tasmota.step_verify)
# Full Tasmota product from the hub: repartition to Safeboot layout, then official image.
TASMOTA_FINAL_STEPS: list[tuple[str, str, Callable[[Context], dict[str, Any]]]] = [
    KEEP_IDENTITY_STEP,
    ("E1", "Preflight (read-only)", commit.step_preflight),
    ("E2", "Stage Safeboot into the spare slot", commit.step_stage),
    ("E3", "Commit the new layout", commit.step_commit),
    OFFICIAL_TASMOTA_STEP,
    SET_UP_TASMOTA_STEP,
    ("G1", "Restore official Safeboot", commit.step_restore),
    VERIFY_TASMOTA_STEP,
]
# ESPHome product: stay on stock dual-OTA table; flash ESPHome from interim Tasmota.
ESPHOME_FINAL_STEPS: list[tuple[str, str, Callable[[Context], dict[str, Any]]]] = [
    KEEP_IDENTITY_STEP,
    ("I1", "ESPHome into the other slot, every block checked", mover.step_esphome_install),
    ("I2", "ESPHome started and on the Wi-Fi", arrived.step_esphome_check),
]
# From Sonoff's firmware the helper writes it all, planned on this computer
# (helper.py): ESPHome's bootloader, then ESPHome into Sonoff's slot with the
# identity; or Tasmota's official Safeboot, its settings and layout with the
# identity, which then takes official Tasmota (F2) and is set up as any
# Tasmota the tool installs (F4, H1).
HELPER_BOOTLOADER_STEP = ("D5", "ESPHome's bootloader, once for every firmware", helper.step_bootloader)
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
}
SONOFF_FINAL_STEPS: list[tuple[str, str, Callable[[Context], dict[str, Any]]]] = [
    ("R1", "The device's own Sonoff firmware and settings", sonoff.step_sonoff_restore),
    ("R2", "Sonoff's firmware started and on the Wi-Fi", arrived.step_sonoff_check),
]
# From a converted device: Tasmota leaves its layout for the mover; ESPHome, or
# the mover, takes the startup firmware, which takes the Berry Tasmota.
LEAVE_TASMOTA_STEP = ("L1", "From Tasmota's layout to the mover on Sonoff's", mover.step_leave_tasmota)
TO_HUB_STEPS: list[tuple[str, str, Callable[[Context], dict[str, Any]]]] = [
    ("X1", "Startup firmware, sent as an ESPHome update", mover.step_startup_from_esphome),
    ("X2", "Berry Tasmota, uploaded to the startup firmware", mover.step_berry_from_startup),
]
# What every run of this family begins with, after A0: the checks on this computer.
START_STEPS = [step for step in COMMON_STEPS if step[0] == "A5"]
# "midway": a device a run left part way, found by a new one: on Sonoff's layout,
# running the mover, the startup firmware or the interim Tasmota.
# "committed": one a run left past the commit (E3), on Tasmota's layout with the
# startup firmware or an official Tasmota not yet set up - which only this
# computer's record of that run can tell from the ESPHome route's startup
# firmware, on Sonoff's layout.
# "installer": one a run left on this tool's installer (the bridge), part way
# from Sonoff's firmware: the backup and what follows need only the installer,
# not eWeLink.
# "safeboot": a converted device on Tasmota's own safeboot, its Tasmota missing -
# an upload through Tasmota's page that failed part way (another firmware's
# whole-flash image, say): official Tasmota goes back on, then on from there.
# "untemplated": official Tasmota without the device's template, on a device this
# computer knows, not left past a commit by its runs: a converted device that
# lost it, which switches nothing.  It leaves Tasmota as any converted device;
# staying on Tasmota, it is given the template.
SOURCES = ("sonoff", "tasmota", "esphome", "midway", "committed", "installer", "safeboot",
           "untemplated", "outdated")
TASMOTA_BACK_STEP = ("T1", "Official Tasmota back, from Tasmota's safeboot", tasmota.step_tasmota_back)
# "outdated": an earlier release of the ESPHome or official Tasmota this tool
# installs (routes/update.py): updated as its firmware takes any update, its
# settings kept; left for another firmware, it is a run from the one it runs.
UPDATE_STEPS: dict[str, list[tuple[str, str, Callable[[Context], dict[str, Any]]]]] = {
    "esphome": [
        ("U1", "This release's ESPHome, sent as an ESPHome update", mover.step_esphome_update),
        ("U2", "ESPHome updated, on the Wi-Fi and kept", mover.step_esphome_updated),
    ],
    "tasmota": [
        ("U5", "This release's Tasmota, uploaded to Tasmota's safeboot", tasmota.step_tasmota_update),
        ("U6", "Tasmota updated and on the Wi-Fi", tasmota.step_tasmota_updated),
    ],
}


# The steps of a route through the hub or the mover, which takes the hub's
# bundle, its interim Tasmota and startup firmware with official Tasmota's
# (hub.step_check_bundle); every other route takes official Tasmota's alone
# (bundle.step_check).
THROUGH_THE_HUB = {"L1", "M1", "X1", "X2", "D4", "K1", "E1", "E2", "E3", "G1"}
HUB_CHECK_STEP = ("A5", "Offline preconditions", hub.step_check_bundle)


def through_the_hub(steps: list[tuple[str, str, Callable[[Context], dict[str, Any]]]]) -> bool:
    return any(step in THROUGH_THE_HUB for step, _, _ in steps)


def steps_for(firmware: str, source: str = "sonoff") -> list[tuple[str, str, Callable[[Context], dict[str, Any]]]]:
    """The steps from `source` firmware to `firmware` (none, if it is the
    same), A5 checking the bundle its route takes (THROUGH_THE_HUB)."""
    steps = route_steps(firmware, source)
    if through_the_hub(steps):
        return [HUB_CHECK_STEP if step[0] == "A5" else step for step in steps]
    return steps


def route_steps(firmware: str, source: str) -> list[tuple[str, str, Callable[[Context], dict[str, Any]]]]:
    if firmware == source:
        return []
    if source == "outdated":
        if firmware not in UPDATE_STEPS:
            raise ValueError(f"no route from {source} to {firmware}")
        return START_STEPS + UPDATE_STEPS[firmware]
    final = {"tasmota": TASMOTA_FINAL_STEPS, "esphome": ESPHOME_FINAL_STEPS,
             "sonoff": SONOFF_FINAL_STEPS}[firmware]
    if source == "sonoff":
        return COMMON_STEPS + HELPER_STEPS[firmware]
    if source == DIRECT_FROM_TASMOTA:
        # The mover takes ESPHome itself: no need to pass through the hub.
        return START_STEPS + [LEAVE_TASMOTA_STEP,
                              ("M1", "ESPHome, sent to the mover as an update", mover.step_esphome_from_mover),
                              ESPHOME_FINAL_STEPS[-1]]
    if source == "installer":
        backup = [step for step in COMMON_STEPS if step[0] == "C3"]
        if firmware == "sonoff":
            # Sonoff's firmware started again, or written back by the helper,
            # under whichever bootloader the device has: Sonoff's starts it
            # as ESPHome's does, and is still there only where neither S1 nor
            # I1 ran, so no D5 (helper.step_bootloader).
            return START_STEPS + backup + [("R1", SONOFF_FINAL_STEPS[0][1], helper.step_sonoff_back),
                                           SONOFF_FINAL_STEPS[1]]
        return START_STEPS + backup + HELPER_STEPS[firmware]
    if source == "committed":
        # Official Tasmota first, from where the run left it; then on from Tasmota.
        rest = [step for step in TASMOTA_FINAL_STEPS if step[0] in ("F2", "F4", "G1", "H1")]
        if firmware != "tasmota":
            rest += steps_for(firmware, "tasmota")[len(START_STEPS):]
        return START_STEPS + rest
    if source == "safeboot":
        # Tasmota back first, as it was; then on from Tasmota, as any converted device.
        return START_STEPS + [TASMOTA_BACK_STEP] + steps_for(firmware, "tasmota")[len(START_STEPS):]
    if source == "untemplated":
        if firmware == "tasmota":
            return START_STEPS + [step for step in TASMOTA_FINAL_STEPS if step[0] == "F4"]
        return steps_for(firmware, "tasmota")
    leave = [LEAVE_TASMOTA_STEP] if source == "tasmota" else []
    return START_STEPS + leave + TO_HUB_STEPS + HUB_STEPS + final  # esphome and midway alike


# Steps run again by themselves when they fail for a reason that may pass -
# the network, mostly.  Each is safe to repeat: it only reads, or writes only
# what it checks first (D4 the slot it is in, E2 the spare slot, G1 only over
# the recovery Safeboot), or sets what it sets again.  Not the steps that ask
# for anything, nor C2 or E3, which must happen once.
# S1 writes only what is not right yet, its table whole as the last write, and
# once the device runs Tasmota's safeboot finds it there and stops.
# U1 sends ESPHome an update, which it writes to the slot it does not run from;
# U5 switches Tasmota to its safeboot, which takes app0 again until it holds.
# I1 too: until the device restarts it runs Tasmota from ota_1, or the helper
# beside Sonoff's slot, and writes the same checked image again (the helper
# only what is not right yet); once it runs ESPHome, I1 finds it and stops.
# D5 from the helper rewrites only a sector not right yet.  I2
# only waits for ESPHome and gives it the calibration again, as R2 only waits
# for Sonoff's firmware; T1 finds Tasmota back already, or uploads to Tasmota's
# safeboot only.
RETRY_STEPS = {"A2", "D4", "K1", "E1", "E2", "F4", "G1", "H1", "I1", "I2", "S1",
               "L1", "M1", "X1", "X2", "D5", "R1", "R2", "T1", "U1", "U2", "U5", "U6"}
# A step whose verifier doubts it, recorded done, is done again, unasked.
STEP_VERIFIERS = {**tasmota.STEP_VERIFIERS, "U1": update.still_updated, "U5": update.still_updated}
# The steps that write or run the startup firmware (the Recovery Safeboot),
# built with the Wi-Fi written in: on a move through the hub (X1, and to
# Tasmota E1 to E3 and G1). From Sonoff's firmware the helper's routes need
# none, so the Wi-Fi is written into it nowhere there (context.adopt_wifi).
STARTUP_FIRMWARE_STEPS = {"X1", "E1", "E2", "E3", "G1"}
# The steps whose transfers go through the installer: it raises its own
# network once off the home one a while, and the step carried on there goes
# around the router (installer.reach_bridge), or gives the installer the
# Wi-Fi to join (installer.give_installer_wifi). The mover raises one too, but
# its uploads go to it on the home network only. By their handler, as D5 and
# I1 are the hub's too, on Tasmota.
OWN_NETWORK_STEPS = {installer.step_backup, helper.step_bootloader, helper.step_esphome_install,
                     helper.step_tasmota_layout, helper.step_sonoff_back}
# The steps run on a Tasmota given the Wi-Fi: one that has lost its settings
# instead raises its own network (F4 looks for that itself, F2 starts on the
# startup firmware). Not where the step runs on the installer, as D5 and I1
# do from Sonoff's firmware (OWN_NETWORK_STEPS).
ERASED_CHECK_STEPS = {"D4", "D5", "K1", "E1", "E2", "E3", "I1", "G1", "H1"}


# Each step's name on its stage line, in words that need no knowledge of the
# internals.
STAGE_NAMES = {
    "A5": "Validating local files",
    "A2": "Querying Sonoff firmware",
    "C2": "Sending installer firmware",
    "C3": "Backing up Sonoff firmware",
    "D4": "Preparing memory layout",
    "K1": "Keeping Sonoff identity",
    "E1": "Verifying memory layout",
    "E2": "Staging startup firmware",
    "E3": "Committing memory layout",
    "F2": "Installing Tasmota",
    "F4": "Configuring Tasmota",
    "G1": "Installing Safeboot",
    "H1": "Verifying conversion",
    "S1": "Installing Tasmota's safeboot",
    "I1": "Installing ESPHome",
    "I2": "Checking ESPHome",
    "L1": "Leaving Tasmota",
    "M1": "Installing ESPHome",
    "X1": "Installing startup firmware",
    "X2": "Installing interim firmware",
    "D5": "Updating the bootloader",
    "R1": "Restoring Sonoff firmware",
    "R2": "Checking Sonoff firmware",
    "T1": "Putting Tasmota back",
    "U1": "Updating ESPHome",
    "U2": "Checking ESPHome",
    "U5": "Updating Tasmota",
    "U6": "Checking Tasmota",
}
# Where a shared step means something else on the way to another firmware: D4
# frees the half of the memory it goes into, and the layout is not changed.
TARGET_STAGE_NAMES = {
    "esphome": {"D4": "Making room for ESPHome"},
    "sonoff": {"D4": "Making room for Sonoff firmware"},
}


# What each step does, in words that assume no knowledge of the internals.
PLAIN_DESCRIPTION = {
    "A5": "checks the files on this computer before anything is touched",
    "A2": "asks the device what firmware it is running",
    "C2": "replaces the device's Sonoff firmware with this tool's small installer",
    "C3": "keeps a backup of the device's Sonoff firmware on this computer",
    "D4": "moves Tasmota into the other half of the device's memory, out of the way",
    "K1": "keeps the device's Sonoff identity in the last sector of its memory, for going back without a backup",
    "E1": "reads the device's memory layout and checks it, changing nothing",
    "E2": "copies the new startup firmware into the unused half of the memory",
    "E3": "rewrites the device's memory map - the one step that cannot be undone",
    "F2": "installs the full Tasmota now that the new layout is in place",
    "F4": "sets up Wi-Fi, saves settings and applies the device's template",
    "G1": "replaces the temporary startup firmware with the official one",
    "H1": "checks the finished device against the official files",
    "S1": "writes Tasmota's safeboot, its settings with your Wi-Fi and its memory layout, every block checked",
    "I1": "writes ESPHome into the device, checks every block, and switches to it",
    "I2": "checks the device has started ESPHome and joined your Wi-Fi",
    "L1": "moves the device off Tasmota's memory layout, onto a small firmware that takes the next",
    "M1": "sends ESPHome to the device, which checks it and switches to it",
    "X1": "sends the startup firmware to the device as an ESPHome update",
    "X2": "puts a full Tasmota onto the device through the startup firmware",
    "D5": "updates the device's bootloader, the program that starts its firmware",
    "R1": "writes the device's own Sonoff firmware and settings back, from its backup or its identity",
    "R2": "checks the device has started its Sonoff firmware and joined your Wi-Fi",
    "T1": "puts official Tasmota back from its safeboot, its settings kept as they are",
    "U1": "sends the device this release's ESPHome as an ordinary ESPHome update, its settings kept",
    "U2": "checks the device has started the updated ESPHome, joined your Wi-Fi and kept it",
    "U5": "switches Tasmota to its safeboot and uploads this release's Tasmota to it, its settings kept",
    "U6": "checks the device has started the updated Tasmota and joined your Wi-Fi, then checks its meter",
}
