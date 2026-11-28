"""The ESP8266 routes (the Sonoff S20): every step of every direction built so
far, and what the runner needs to know of each.

From Sonoff's firmware every route goes through this tool's installer (the
helper, firmware/helper/esp8266/), as on the Beken and Espressif routes:
Sonoff's own updater installs it, sent through eWeLink (B2); it is found on
the Wi-Fi, or on its own network given the Wi-Fi there, and keeps the run's
record (N1); backs the whole flash up (B4); and moves to the link the
firmware to come is written from, its high one where boot.bin is one the
probe was run on, else staying where it is (L1, routes/esp8266/helper.py).

To Tasmota, the installer then writes official Tasmota raw, eboot last of
all, directly from its high link or by way of Tasmota lite, which takes the
full build as its own update (W1, W2), and it is set up as every Tasmota
the tool installs (F4): routes/esp8266/tasmota.py. To ESPHome, the installer
writes this project's ESPHome the same way, from its high link, or else
from user2, below which it ends (moving there first from user1), the
Wi-Fi written into the image as on every Espressif device (I1), and it is
found on the Wi-Fi as there (I2): routes/esp8266/esphome.py. Until the rest
is built, the S20 is a kind not ready yet (devices/status.json), run only in
the emulator.

Back to Sonoff's firmware, from Tasmota or ESPHome, the installer goes in as
that firmware's own update (L2, X3) and writes the device's own backup back,
held to its chip first, boot.bin last (R1), and Sonoff's firmware is found
back in eWeLink (R2): routes/esp8266/sonoff.py. Between Tasmota and ESPHome
no move is built: a run asked for one stops before anything is written
(MOVE_NOT_BUILT).
"""

from __future__ import annotations

from typing import Any, Callable, NoReturn, TYPE_CHECKING

from tools.autoflash import kinds
from tools.autoflash.routes import helper_steps
from tools.autoflash.errors import NothingWritten
from tools.autoflash.routes.esp8266 import esphome, helper, sonoff, stock, tasmota
from tools.autoflash.routes.espressif import arrived, images as espressif_images

if TYPE_CHECKING:
    from tools.autoflash.context import Context

Steps = list[tuple[str, str, Callable[["Context"], dict[str, Any]]]]

# What a device of this family may run: the firmware a run installs, by its
# key - the finals every ESP8266 firmware the tool reads joins with
# (wifi_security.JOINS_WPA3_ONLY's ESP8266 entries).
FIRMWARES = {"tasmota": "Tasmota", "esphome": "ESPHome", "sonoff": "Sonoff"}
# What a device of this family may be running when a run starts: Sonoff's
# firmware, or the Tasmota or ESPHome a run of this tool's put on it. A run
# stopped part way is carried on by this computer's record of it.
SOURCES = ("sonoff", "tasmota", "esphome")
# After this step the device no longer runs its Sonoff firmware.
POINT_OF_NO_RETURN = "B2"
# The steps a dry run goes through (--dry-run): those that only read, before
# the first that writes.
READ_ONLY_STEPS = {"A0", "A1", "A3", "A5", "B1"}
RESUME_CHECK = None


def published_version(kind: kinds.Kind, firmware: str) -> str | None:
    """The release of `firmware` this tool installs on a device of `kind`: the
    official Tasmota it pins for the ESP8266, and its own ESPHome's."""
    if firmware == "tasmota":
        return str(tasmota.CHIP.pin("tasmota")["version"])
    return str(espressif_images.image_pin(kind)["version"]) if firmware == "esphome" else None


STOCK_STEPS: Steps = [
    ("B1", "What the device reports, through eWeLink", stock.step_identify),
    ("B2", "The installer, sent through eWeLink", stock.step_push),
]
# Once the installer runs, it backs the device up and moves to the link the
# firmware to come is written from, planned on this computer (helper.py).
INSTALLER_STEPS: Steps = [
    ("N1", "The installer started and on the Wi-Fi", helper.step_installer_check),
    ("B4", "Back up the device's Sonoff firmware, through the installer", helper.step_backup),
    ("L1", "The installer at the link the firmware is written from", helper.step_link),
]
# To Tasmota: its files first, while nothing is written; then, once the
# installer is placed, Tasmota written by it, started - through lite where
# the route goes that way - and set up as every Tasmota the tool installs
# (F4, the Espressif route's, then lite's one setting of its own undone).
TASMOTA_FILES_STEP = ("A5", "Official Tasmota's files, fetched and checked", tasmota.step_files)
# To ESPHome: its image checked first, as Tasmota's files are, then written
# by the installer from its high link and found on the Wi-Fi, as the
# Espressif route's I2 finds it.
ESPHOME_FILES_STEP = ("A5", "ESPHome's image, checked", esphome.step_files)
ESPHOME_STEPS: Steps = [
    ("I1", "ESPHome, written by the installer", esphome.step_write),
    ("I2", "ESPHome started and on the Wi-Fi", arrived.step_esphome_check),
]
TASMOTA_STEPS: Steps = [
    ("W1", "Official Tasmota, written by the installer", tasmota.step_write),
    ("W2", "Tasmota started, and the full build", tasmota.step_started),
    ("F4", "Wi-Fi, SaveData and the device's template", tasmota.step_configure),
]


# Back to Sonoff's firmware: the installer, sent as the firmware's own update,
# then the backup written back by it, and Sonoff's firmware found back.
HELPER_FROM: dict[str, tuple[str, str, Callable[["Context"], dict[str, Any]]]] = {
    "tasmota": ("L2", "The installer, uploaded to Tasmota as its update", sonoff.step_helper_from_tasmota),
    "esphome": ("X3", "The installer, sent to ESPHome as an update", sonoff.step_helper_from_esphome),
}
SONOFF_STEPS: Steps = [
    ("R1", "The device's own Sonoff firmware, from its backup", sonoff.step_sonoff_back),
    ("R2", "Sonoff's firmware started and back in eWeLink", arrived.step_sonoff_check),
]


def step_move_not_built(ctx: Context) -> dict[str, Any]:
    """M0 - a move between Tasmota and ESPHome, not built on an ESP8266:
    stopped before anything is written."""
    raise NothingWritten("moving an ESP8266 device between Tasmota and ESPHome is not built yet. Nothing has been "
                         "written: go back to Sonoff's firmware first (--firmware sonoff), then convert it again",
                         failure="unsupported-device")


MOVE_NOT_BUILT = ("M0", "A move between converted firmwares", step_move_not_built)


def steps_for(firmware: str, source: str = "sonoff") -> Steps:
    """The steps from `source` firmware to `firmware` (none, if it is the same),
    after the start every route shares (routes.steps_for)."""
    if firmware == source:
        return []
    if source == "sonoff":
        if firmware == "tasmota":
            return [TASMOTA_FILES_STEP] + STOCK_STEPS + INSTALLER_STEPS + TASMOTA_STEPS
        if firmware == "esphome":
            return [ESPHOME_FILES_STEP] + STOCK_STEPS + INSTALLER_STEPS + ESPHOME_STEPS
    if source in HELPER_FROM:
        return [HELPER_FROM[source]] + SONOFF_STEPS if firmware == "sonoff" else [MOVE_NOT_BUILT]
    raise ValueError(f"no route from {source}")


# The steps that write to the device.
DESTRUCTIVE_STEPS = {"B2", "L1", "W1", "W2", "F4", "I1", "L2", "X3", "R1"}
# The steps tried again by themselves when they fail for a reason that may
# pass: each only reads, or waits - or, L1, writes only what is not right
# yet, its parameter last, and finds where the installer runs first; W1
# writes only what is not right yet, and finds Tasmota there once it is;
# W2 waits, and sends lite the full build again; F4 as on every route; I1 as
# W1, I2 only waits; L2 and X3 find the installer there already, R1 writes
# only what is not right yet from where the installer is, R2 only waits.
RETRY_STEPS = {"B1", "N1", "B4", "L1", "W1", "W2", "F4", "I1", "I2", "L2", "X3", "R1", "R2"}
# No Tasmota here to lose its settings and raise a network of its own.
ERASED_CHECK_STEPS: set[str] = set()
# The steps whose transfers go through the installer, which raises its own
# network once off the home one a while, as on every family. By their handler.
OWN_NETWORK_STEPS = {helper.step_installer_check, helper.step_backup, helper.step_link, tasmota.step_write,
                     esphome.step_write, sonoff.step_sonoff_back}
STAGE_NAMES = {
    "B1": "Querying Sonoff firmware",
    "B2": "Sending installer firmware",
    "N1": "Checking the installer",
    "B4": "Backing up Sonoff firmware",
    "L1": "Placing the installer",
    "A5": "Validating local files",
    "W1": "Installing Tasmota",
    "W2": "Starting Tasmota",
    "F4": "Configuring Tasmota",
    "I1": "Installing ESPHome",
    "I2": "Checking ESPHome",
    "L2": "Sending installer firmware",
    "X3": "Sending installer firmware",
    "R1": "Restoring Sonoff firmware",
    "R2": "Checking Sonoff firmware",
    "M0": "Checking the move",
}
# Where a shared step means something else on the way to another firmware.
TARGET_STAGE_NAMES: dict[str, dict[str, str]] = {}
PLAIN_DESCRIPTION = {
    "B1": "asks eWeLink what model and firmware the device has",
    "B2": "has the device's own updater fetch this tool's small installer and start it in place of its Sonoff "
          "firmware",
    "N1": "checks the device has started the installer and it is on your Wi-Fi, or on its own network",
    "B4": "keeps a backup of the device's whole memory, Sonoff firmware and all, on this computer",
    "L1": "moves the installer to where it leaves the most room for the firmware to come, where the device's "
          "bootloader allows",
    "A5": "fetches or reads the firmware's files for this device and checks each before anything is touched",
    "W1": "has the installer write official Tasmota, every block checked, then restart into it",
    "W2": "checks the device has started Tasmota and joined your Wi-Fi; by way of Tasmota lite, it has lite "
          "update itself to the full Tasmota",
    "F4": "sets up Wi-Fi, saves settings and applies the device's template",
    "I1": "has the installer write ESPHome, your Wi-Fi in it, every block checked, then restart into it",
    "I2": "checks the device has started ESPHome and joined your Wi-Fi",
    "L2": "uploads this tool's small installer to Tasmota as its own update, which then takes Tasmota's place",
    "X3": "sends ESPHome this tool's small installer as an ordinary update, which then takes its place",
    "R1": "writes the device's own Sonoff firmware and settings back from its backup, every block checked",
    "R2": "checks the device has started its Sonoff firmware and is back in eWeLink",
    "M0": "stops a move between Tasmota and ESPHome, which is not built for this device",
}
# What a step cut off part way may have left: the device says, by what it
# answers as. L1 has none: done again, it finds where the installer runs.
ATTEMPTED_EVIDENCE: dict[str, Callable[["Context"], tuple[bool | None, str]]] = {
    "B2": helper_steps.evidence_installer_sent,
}
STEP_VERIFIERS: dict[str, Callable[["Context"], tuple[bool, str]]] = {}
# Going back to Sonoff's firmware needs the device's own backup, as an
# Espressif device's does where it keeps no identity.
SONOFF_FROM_BACKUP = True


def sonoff_without_backup(ctx: Context, source: str) -> NoReturn:
    """What going back could use instead of the backup, which every family
    is asked (routes/__init__.py): nothing, so it always raises. Sonoff's
    firmware on the S20 starts only where the chip seal at 0xF8000 was made
    for its chip and flash (tools/espressif/esp8266_seal.py), and its stores
    and factory record are the device's own. A way without a backup would
    need Sonoff's firmware from an offer or a public copy, the stores made
    anew, and the seal made from the chip id and flash id the installer
    says (/info): not built. So the run stops, saying why."""
    raise NothingWritten("this device cannot go back to Sonoff's firmware from this computer: there is no backup of "
                         "it here, and an ESP8266 Sonoff's firmware runs only with the device's own, bound to its "
                         "chip. Nothing has been written: go back to Sonoff's firmware on the computer that "
                         "converted it", failure="backup")
