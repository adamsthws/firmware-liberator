"""The Beken routes (the Sonoff S61): every step of every direction, and what
the runner needs to know of each.

From Sonoff's firmware every route goes through this tool's installer (the
helper, as on every Espressif route): Sonoff's own updater installs it, sent
through eWeLink (B2); it is found on the Wi-Fi, or on its own network given
the Wi-Fi there, and keeps the run's record (N1); backs the device's own data
up (B4), which Sonoff's firmware cannot read out; and writes the firmware
chosen - ESPHome (N2), OpenBeken (N3), or Sonoff's own back (N4) - into the
download slot, checked block by block, which the stock bootloader installs as
the installer restarts (routes/beken/helper.py). A device left on the
installer is carried on from there, by this computer's record or its own
("installer").

Between converted firmwares every direction is one move, without the
installer: an rt_ota image put in the download slot by the firmware running,
as it takes any update - OpenBeken's by URL (O1, O2), ESPHome's as a UF2
through its OTA (E1, E2) - which the stock bootloader installs on the
restart that follows. The Beken difference: on Espressif a move goes through
the helper, as it changes the bootloader or the partition table, which only
the helper writes; a Beken device's every firmware takes one image into the
same slot, and nothing else is written. The device's own store, with its
Wi-Fi and calibration, is never written, so each firmware reads it on first
boot and nothing is typed or copied across.

A device on an earlier release of this tool's ESPHome or OpenBeken is updated
by the same move, the firmware taking this release as any update of its own
(U1, U3): its settings are kept, and the device's store is read again only by a
firmware that has none (routes/update.py). One an earlier release left on its
interim OpenBeken, part way to ESPHome, is found as that and not carried on
(source.EARLIER_PART_WAY).
"""

from __future__ import annotations

from typing import Any, Callable, TYPE_CHECKING

from tools.autoflash import kinds
from tools.autoflash.routes import update
from tools.autoflash.routes.beken import arrived, evidence, helper, images, onward, source, stock
from tools.autoflash.routes.beken.evidence import ATTEMPTED_EVIDENCE, DESTRUCTIVE_STEPS  # noqa: F401

if TYPE_CHECKING:
    from tools.autoflash.context import Context

Steps = list[tuple[str, str, Callable[["Context"], dict[str, Any]]]]

# What a device of this family may run: the firmware a run installs, by its key.
FIRMWARES = {"openbeken": "OpenBeken", "esphome": "ESPHome", "sonoff": "Sonoff"}
# What a device of this family may be running when a run starts.
# "installer": one a run left on this tool's installer, part way from
# Sonoff's firmware, carried on by this computer's record of it or the
# device's own.
# "outdated": this tool's ESPHome or OpenBeken, an earlier release (routes/update.py).
SOURCES = ("sonoff", "openbeken", "esphome", "installer", "outdated")
# What runs of earlier releases began from that no route of this one's goes
# from, as on Espressif: their records are still read (routes.steps_of), and
# their route is a step that stops them, the device part way on firmware this
# release does not install (source.EARLIER_PART_WAY).
EARLIER_SOURCES = ("interim",)
EARLIER_STEP = ("A6", "A run of an earlier release, not carried on", source.step_earlier_part_way)
# After this step the device no longer runs its Sonoff firmware.
POINT_OF_NO_RETURN = "B2"
# The steps a dry run goes through (--dry-run): those that only read, before
# the first that writes - the prerequisites and B1, which asks eWeLink what the device runs. It stops there, as
# every step after needs what that one would have written (runner.run_steps, cli.cmd_step).
READ_ONLY_STEPS = {"A0", "A1", "A2", "A3", "A5", "B1"}
RESUME_CHECK = None


def published_version(kind: kinds.Kind, firmware: str) -> str | None:
    """The release of `firmware` this tool installs on a device of `kind`, if any:
    its ESPHome's and its OpenBeken's, both built here."""
    version = images.PINS.get(kind.key, {}).get(firmware, {}).get("version")
    return str(version) if version else None


STOCK_STEPS: Steps = [
    ("B1", "What the device reports, through eWeLink", stock.step_identify),
    ("B2", "The installer, sent through eWeLink", stock.step_push),
]
# Once the installer runs, it backs the device up and writes the firmware
# chosen, planned on this computer (helper.py).
INSTALLER_STEPS: Steps = [
    ("N1", "The installer started and on the Wi-Fi", helper.step_installer_check),
    ("B4", "Back up the device's own data, through the installer", helper.step_backup),
]
THROUGH_HELPER: dict[str, Steps] = {
    "esphome": [("N2", "ESPHome, every block checked", helper.step_esphome_install)],
    "openbeken": [("N3", "OpenBeken, every block checked", helper.step_openbeken_install)],
    "sonoff": [("N4", "Sonoff's firmware back, every block checked", helper.step_sonoff_back)],
}
OPENBEKEN_STARTED_STEP = ("K1", "OpenBeken started and on the Wi-Fi", arrived.step_openbeken_check)
# The backup on a move to OpenBeken or from it, which has no installer:
# through OpenBeken's own flash reads.
OPENBEKEN_BACKUP_STEP = ("B4", "Back up the device's own data, through OpenBeken", arrived.step_backup)
OPENBEKEN_FINAL_STEPS: Steps = [OPENBEKEN_STARTED_STEP, OPENBEKEN_BACKUP_STEP]
ESPHOME_FINAL_STEPS: Steps = [("K2", "ESPHome started and on the Wi-Fi", arrived.step_esphome_check)]
SONOFF_FINAL_STEPS: Steps = [("K3", "Sonoff's firmware started and back in eWeLink", arrived.step_sonoff_check)]
FINAL_STEPS = {"openbeken": [OPENBEKEN_STARTED_STEP], "esphome": ESPHOME_FINAL_STEPS, "sonoff": SONOFF_FINAL_STEPS}
FROM_OPENBEKEN: dict[str, Steps] = {
    "esphome": [("O1", "ESPHome, fetched by OpenBeken", onward.step_openbeken_to_esphome)],
    "sonoff": [("O2", "Sonoff's firmware, fetched by OpenBeken", onward.step_openbeken_to_sonoff)],
}
UPDATE_ESPHOME_STEPS: Steps = [
    ("U1", "This release's ESPHome, sent as an ESPHome update", onward.step_esphome_update),
    ("U2", "ESPHome updated and on the Wi-Fi", update.wait_for_update),
]
UPDATE_OPENBEKEN_STEPS: Steps = [
    ("U3", "This release's OpenBeken, fetched by OpenBeken as an update", onward.step_openbeken_update),
    ("U4", "OpenBeken updated and on the Wi-Fi", update.wait_for_update),
]
# A device on an earlier release, updated as its firmware takes any update, its
# settings kept: left for another firmware, it is a run from the one it runs.
UPDATE_STEPS = {"esphome": UPDATE_ESPHOME_STEPS, "openbeken": UPDATE_OPENBEKEN_STEPS}
FROM_ESPHOME: dict[str, Steps] = {
    "openbeken": [("E1", "OpenBeken, sent to ESPHome as an update", onward.step_esphome_to_openbeken)],
    "sonoff": [("E2", "Sonoff's firmware, sent to ESPHome as an update", onward.step_esphome_to_sonoff)],
}


def steps_for(firmware: str, source: str = "sonoff") -> Steps:
    """The steps from `source` firmware to `firmware` (none, if it is the same),
    after the start every route shares (routes.steps_for)."""
    if firmware == source:
        return []
    if source in EARLIER_SOURCES:
        return [EARLIER_STEP]
    if source == "sonoff":
        return STOCK_STEPS + INSTALLER_STEPS + THROUGH_HELPER[firmware] + FINAL_STEPS[firmware]
    if source == "installer":
        return INSTALLER_STEPS + THROUGH_HELPER[firmware] + FINAL_STEPS[firmware]
    # The moves between converted firmwares, without the installer (the
    # module's docstring says why). To OpenBeken, it backs the device up
    # once it runs, where nothing else could.
    final = OPENBEKEN_FINAL_STEPS if firmware == "openbeken" else FINAL_STEPS[firmware]
    if source == "openbeken":
        # The backup first, where the device has none yet: only OpenBeken reads it out.
        return [OPENBEKEN_BACKUP_STEP] + FROM_OPENBEKEN[firmware] + final
    if source == "outdated" and firmware in UPDATE_STEPS:
        return UPDATE_STEPS[firmware]
    if source == "esphome":
        return FROM_ESPHOME[firmware] + final
    raise ValueError(f"no route from {source}")


# The steps tried again by themselves when they fail for a reason that may
# pass: each only reads, or waits - or, J3, sets the name it set again and
# restarts the device - or, N2, N3 and N4, writes only what is not right yet,
# its header last, as the Espressif route's I1 does, until the device restarts
# into what they wrote, which they find. (B2 and the moves, which happen once,
# are evidence.DESTRUCTIVE_STEPS with them.)
RETRY_STEPS = {"B1", "N1", "N2", "N3", "N4", "J1", "J3", "K1", "K2", "K3", "B4", "U2", "U4"}
# No Tasmota here to lose its settings and raise a network of its own.
ERASED_CHECK_STEPS: set[str] = set()
# The steps whose transfers go through the installer: it raises its own
# network once off the home one a while, and the step carried on there goes
# around the router, or gives it the Wi-Fi to join
# (installer.give_installer_wifi), as on Espressif. By their handler.
OWN_NETWORK_STEPS = {helper.step_installer_check, helper.step_backup, helper.step_esphome_install,
                     helper.step_openbeken_install, helper.step_sonoff_back}
STAGE_NAMES = {
    "A6": "Checking an earlier run",
    "B1": "Querying Sonoff firmware",
    "B2": "Sending installer firmware",
    "N1": "Checking the installer",
    "B4": "Backing up the device's data",
    "N2": "Installing ESPHome",
    "N3": "Installing OpenBeken",
    "N4": "Restoring Sonoff firmware",
    "J1": "Checking interim firmware",
    "J2": "Sending ESPHome",
    "J3": "Setting up OpenBeken",
    "J4": "Sending Sonoff firmware",
    "K1": "Checking OpenBeken",
    "K2": "Checking ESPHome",
    "K3": "Checking Sonoff firmware",
    "O1": "Sending ESPHome",
    "O2": "Sending Sonoff firmware",
    "E1": "Sending OpenBeken",
    "E2": "Sending Sonoff firmware",
    "U1": "Updating ESPHome",
    "U2": "Checking ESPHome",
    "U3": "Updating OpenBeken",
    "U4": "Checking OpenBeken",
}
# Where a shared step means something else on the way to another firmware.
TARGET_STAGE_NAMES: dict[str, dict[str, str]] = {}
PLAIN_DESCRIPTION = {
    "A6": "stops a run an earlier release began, which this one does not carry on",
    "B1": "asks eWeLink what model and firmware the device has",
    "B2": "replaces the device's Sonoff firmware with this tool's small installer, which it installs as it "
          "restarts",
    "N1": "checks the device has started the installer and it is on your Wi-Fi, or on its own network",
    "B4": "keeps a backup of the device's own data on this computer",
    "N2": "writes ESPHome into the device, checks every block, and restarts it into ESPHome",
    "N3": "writes OpenBeken into the device, checks every block, and restarts it into OpenBeken",
    "N4": "writes Sonoff's firmware back into the device, checks every block, and restarts it into it",
    "J1": "checks the device has started the interim firmware, there only to back it up, and joined your Wi-Fi",
    "J2": "has the interim firmware fetch ESPHome, which the device installs as it restarts",
    "J3": "sets the device up on OpenBeken in place of the interim firmware, and restarts it so your network "
          "knows it by its new name",
    "J4": "has the interim firmware fetch Sonoff's firmware, which the device installs as it restarts",
    "K1": "checks the device has started OpenBeken and joined your Wi-Fi",
    "K2": "checks the device has started ESPHome and joined your Wi-Fi",
    "K3": "checks the device has started its Sonoff firmware and is back in eWeLink",
    "O1": "has OpenBeken fetch ESPHome, which the device installs as it restarts",
    "O2": "has OpenBeken fetch Sonoff's firmware, which the device installs as it restarts",
    "E1": "sends ESPHome an update carrying OpenBeken, which the device installs as it restarts",
    "E2": "sends ESPHome an update carrying Sonoff's firmware, which the device installs as it restarts",
    "U1": "sends ESPHome an update carrying this release's ESPHome, which the device installs as it restarts",
    "U2": "checks the device has started the updated ESPHome and joined your Wi-Fi",
    "U3": "has OpenBeken fetch this release's OpenBeken, which the device installs as it restarts",
    "U4": "checks the device has started the updated OpenBeken and joined your Wi-Fi",
}
# A step from OpenBeken or ESPHome recorded done is doubted where the device
# still answers as the firmware it was leaving: the image was never applied (a
# power cut while it was written, say), and sending it again is what is wanted.
# The check steps ask the device afresh anyway.
STEP_VERIFIERS: dict[str, Callable[["Context"], tuple[bool, str]]] = {
    **{step: evidence.still_installed for step in ("N2", "N3", "N4", "J2", "J4", "O1", "O2", "E1", "E2")},
    "U1": update.still_updated, "U3": update.still_updated}
# Going back needs no backup: Sonoff's firmware comes from the device's backup
# where it has one, else eWeLink's offer or a public copy (images.stock_rbl),
# and the device keeps its own data.
SONOFF_FROM_BACKUP = False
