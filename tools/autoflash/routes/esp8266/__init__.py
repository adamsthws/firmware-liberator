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

Back to Sonoff's firmware, from Tasmota or ESPHome, what it is written back
from is checked first (A5); the installer goes in as that firmware's own
update (L2, X3) and writes the device's own backup back, held to its chip
first - or with none on this computer, Sonoff's firmware as eWeLink offers it
and the identity the device kept in its firmware's settings (W1, I1) -
boot.bin last (R1), and Sonoff's firmware is found back in eWeLink (R2):
routes/esp8266/sonoff.py. Between Tasmota and ESPHome
no move is built: a run asked for one stops before anything is written
(MOVE_NOT_BUILT).

A Tasmota a stopped run left without the device's template
("untemplated", found by its MAC as one this computer converted) goes on
to Tasmota by W2 and F4, its files fetched first; back to Sonoff's
firmware as from Tasmota.

A device a stopped run left on the installer ("installer": found as one,
and carried on as a conversion, source.installer_left_by) goes on from the
installer with the steps there are: to Tasmota or ESPHome as from Sonoff's
firmware but for B1 and B2 - N1, B4, L1 again, as W1 and I1 read L1's
choice from the run - and back to Sonoff's firmware by A5, B4, R1 and R2,
R1 finding where the installer and Sonoff's firmware are before it writes
anything. Each fetches what it needs from the internet before this computer
joins the installer's own network (A5 first). B4 on such a run reads a
backup only where the installer says Sonoff's firmware is whole
(helper.step_backup).
"""

from __future__ import annotations

from typing import Any, Callable, TYPE_CHECKING

from tools.autoflash import kinds
from tools.autoflash.device import DeviceError
from tools.autoflash.routes import helper_steps
from tools.autoflash.errors import NothingWritten
from tools.autoflash.helper_protocol import Helper, HelperError, Refused, fallback_address
from tools.autoflash.routes.esp8266 import esphome, helper, identity, sonoff, stock, tasmota
from tools.autoflash.routes.esp8266.own_update import blocked_for  # noqa: F401 - source.wait_out_blocked's
from tools.autoflash.routes.espressif import arrived, images as espressif_images
from tools.espressif.sonoff_identity import IdentityError

if TYPE_CHECKING:
    from tools.autoflash.context import Context

Steps = list[tuple[str, str, Callable[["Context"], dict[str, Any]]]]

# What a device of this family may run: the firmware a run installs, by its
# key - the finals every ESP8266 firmware the tool reads joins with
# (wifi_security.JOINS' ESP8266 entries).
FIRMWARES = {"tasmota": "Tasmota", "esphome": "ESPHome", "sonoff": "Sonoff"}
# What a device of this family may be running when a run starts: Sonoff's
# firmware, or the Tasmota or ESPHome a run of this tool's put on it, or this
# tool's installer, where a stopped run left it, or a Tasmota of a run's not
# given the device's template yet ("untemplated", a run stopped at W2 or F4).
# A run stopped part way is carried on by this computer's record of it; a
# run begun anew on either goes on from there.
SOURCES = ("sonoff", "tasmota", "esphome", "installer", "untemplated")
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
BACKUP_STEP = ("B4", "Back up the device's Sonoff firmware, through the installer", helper.step_backup)
INSTALLER_STEPS: Steps = [
    ("N1", "The installer started and on the Wi-Fi", helper.step_installer_check),
    BACKUP_STEP,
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
# A Tasmota without the device's template is left as from Tasmota.
HELPER_FROM["untemplated"] = HELPER_FROM["tasmota"]
SONOFF_FILES_STEP = ("A5", "Sonoff's firmware to put back, checked", sonoff.step_files)
SONOFF_STEPS: Steps = [
    ("R1", "The device's own Sonoff firmware, written back", sonoff.step_sonoff_back),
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
    if source in ("sonoff", "installer"):
        # From the installer, as from Sonoff's firmware but for B1 and B2,
        # which put it there.
        stock = STOCK_STEPS if source == "sonoff" else []
        if firmware == "tasmota":
            return [TASMOTA_FILES_STEP] + stock + INSTALLER_STEPS + TASMOTA_STEPS
        if firmware == "esphome":
            return [ESPHOME_FILES_STEP] + stock + INSTALLER_STEPS + ESPHOME_STEPS
    if source == "installer" and firmware == "sonoff":
        # What it is written back from checked first, as on every route
        # back, what that needs from the internet fetched before the
        # installer's own network is joined (sonoff.step_files); then its
        # backup, read only where Sonoff's firmware is whole - where A5 has
        # nothing to check, as R1 restarts into it. No N1, as R1 reaches the
        # installer and keeps the run's record itself.
        return [SONOFF_FILES_STEP, BACKUP_STEP] + SONOFF_STEPS
    if source == "untemplated" and firmware == "tasmota":
        # Lite or the full build, as a stopped run's W2 or F4 left it: lite
        # sent the full build (W2, its files fetched first), then set up.
        return [TASMOTA_FILES_STEP, *(step for step in TASMOTA_STEPS if step[0] in ("W2", "F4"))]
    if source in HELPER_FROM:
        return [SONOFF_FILES_STEP, HELPER_FROM[source]] + SONOFF_STEPS if firmware == "sonoff" else [MOVE_NOT_BUILT]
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
# The steps that send the installer to a device not yet running it, by their
# handler: B2 through eWeLink, L2 to Tasmota as its update, X3 to ESPHome as one.
INSTALLER_SENDERS = {stock.step_push, sonoff.step_helper_from_tasmota, sonoff.step_helper_from_esphome}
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
    "L2": "has Tasmota fetch this tool's small installer from this computer as its own update, which then takes "
          "Tasmota's place",
    "X3": "sends ESPHome this tool's small installer as an ordinary update, which then takes its place",
    "R1": "writes the device's own Sonoff firmware and settings back - from its backup, or else as eWeLink offers "
          "it with the identity the device kept - every block checked",
    "R2": "checks the device has started its Sonoff firmware and is back in eWeLink",
    "M0": "stops a move between Tasmota and ESPHome, which is not built for this device",
}
# What a step cut off part way may have left: the device says, by what it
# answers as. L1 has none: done again, it finds where the installer runs.
ATTEMPTED_EVIDENCE: dict[str, Callable[["Context"], tuple[bool | None, str]]] = {
    "B2": helper_steps.evidence_installer_sent,
}
STEP_VERIFIERS: dict[str, Callable[["Context"], tuple[bool, str]]] = {}
# Sonoff's firmware goes back on from the device's own backup where this
# computer has it - or else from the firmware eWeLink offers the device and
# the identity it keeps (sonoff_without_backup), as on the Espressif route.
SONOFF_FROM_BACKUP = True


# What going back uses where the installer is up on its own network: what it
# finds there (sonoff_without_backup).
INSTALLER_DECIDES = ("what the installer finds on the device once this computer joins its network: its Sonoff "
                     "firmware, if still whole, else the Sonoff identity the device keeps, or your eWeLink "
                     "account's record of it, with Sonoff's firmware as eWeLink offers it")
# The same, for a kind that goes back from its own backup alone.
ONLY_IF_WHOLE = ("its Sonoff firmware, if the installer finds it still whole on the device once this computer joins its "
                 "network, and nothing else")


def sonoff_without_backup(ctx: Context, source: str) -> str | None:
    """What going back to Sonoff's firmware uses for a device with no backup
    on this computer, once it is chosen - before anything is written - in
    words for the run; None where there is nothing, as the Espressif route's
    sonoff_without_backup says it. Tasmota keeps the device's identity in
    its settings and says it (identity.kept_in_settings); failing that, the
    eWeLink account's record of the device rebuilds it. ESPHome keeps it too,
    but only the installer can read it: unlike the Espressif route, nothing
    is counted on there, as Sonoff's firmware for an ESP8266 is had only from
    eWeLink's offer by the device's id, which then only the account's
    record gives (sonoff.firmware_to_hand) - so where eWeLink cannot be
    reached to look it up, the run stops, nothing written, saying so
    (identity.not_to_be_had_now), as the Espressif route's does where it
    counts on the record alone. That is the one difference from the
    Espressif route's policy, and why: its official firmware is always to
    be had, so what the device keeps is counted on unread. An identity
    that is another device's is not said (identity.its_own), as A5 and R1 do
    not use it. On the installer, it is asked as R1 asks it: where it says
    Sonoff's firmware is whole and starts next (/info's fallback slot),
    nothing is needed, as R1 restarts into it; else the identity R1 reads
    through it counts (sonoff.kept_on_installer). Up on its own network,
    which this computer joins only once a step reaches it, nothing is asked
    now: A5 asks it there, and stops the run, nothing written, where there
    is nothing (INSTALLER_DECIDES). A kind that goes back from its own backup
    alone (Kind.back_from_backup_alone) has only that firmware still whole:
    NothingWritten where it is not (sonoff.refuse_without_backup)."""
    alone = kinds.of_run(ctx.state).back_from_backup_alone
    if source == "installer":
        host = str(ctx.state.input("device_ip") or "")
        if not host:
            return ONLY_IF_WHOLE if alone else INSTALLER_DECIDES
        try:
            installer = Helper(host)
            info = installer.info()   # asked once: each may wait a minute
            if fallback_address(info) is not None:
                return "its Sonoff firmware, still whole on the device"
            kept = not alone and sonoff.kept_on_installer(ctx, installer, info) is not None
        except (HelperError, Refused, NothingWritten):
            kept = False  # only what a run would use is said here
    else:
        try:
            kept = not alone and source in ("tasmota", "untemplated") and \
                identity.its_own(ctx, identity.kept_in_settings(ctx)) is not None
        except (DeviceError, OSError, IdentityError):
            kept = False  # only what a run would use is said here
    sonoff.refuse_without_backup(ctx)
    if kept:
        return "the Sonoff identity the device keeps, with Sonoff's firmware as eWeLink offers it"
    try:
        record = identity.account_record(ctx)
    except identity.AccountUnreachable as exc:
        raise identity.not_to_be_had_now(exc) from exc
    if record is not None:
        return ("the Sonoff identity the device keeps - or, failing that, your eWeLink account's record of it - "
                "with Sonoff's firmware as eWeLink offers it" if source == "esphome" else
                "your eWeLink account's record of the device, with Sonoff's firmware as eWeLink offers it")
    return None
