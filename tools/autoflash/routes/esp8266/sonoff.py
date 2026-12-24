"""Back to Sonoff's firmware on an ESP8266 the tool converted, from Tasmota or
ESPHome, from the device's own backup (helper.step_backup's), or with none
on this computer from what one would have held, put together (rebuilt_from:
Sonoff's firmware as eWeLink offers it, the identity the device keeps in its
firmware's settings or its account's record of it), checked first at A5
(step_files): the installer
sent to the firmware the device runs as that firmware takes any update of
its own, the Wi-Fi this run holds in a sector trailing it (L2, X3, as the
Espressif route's moves send it); then the whole backup written back by the
installer, boot.bin last of the writes that decide what starts (R1); then
Sonoff's firmware found back in eWeLink (R2, routes/espressif/arrived.py).

The ESP8266 difference, why each step is as it is:

- **The installer goes in as an update.** Tasmota's and ESPHome's updates
  end in eboot's copy of what they were sent over 0x0 (eboot rewrites
  sector 0 on every copy, docs/espressif-research.md), so they are sent
  an eboot sector (PINNED_EBOOT), then the installer's e9 image, which
  eboot starts at 0x1000. A power cut while eboot copies leaves nothing
  that starts: the first window, as every update of theirs has.
- **The backup is bound to its chip.** Sonoff's firmware on the S20 runs
  only where the chip seal at 0xF8000 matches the chip and the flash chip
  (esp8266_seal). A backup is held to the device's MAC and the flash id kept
  with it (or, from a backup kept before that, the one Tasmota says) before
  anything is sent, and to the chip id and flash id the installer says
  before anything is written: one made on another chip is refused
  (backup_refusal). One with no seal at all, as some devices leave the
  factory, goes back where the chip id is the one the device's MAC makes. With no backup the seal is made for the chip and
  flash the installer says (flash_of).
- **boot.bin comes back in sector 0 over eboot, once**: the second window.
  Until then eboot starts the installer at 0x1000; after it boot.bin starts
  what the boot parameter names. The installer is never in the way of what
  it writes back: it ends where the backup holds an installer of its own -
  the user slot Sonoff's updater put the installer in at B2, which is the
  one Sonoff's firmware is not in. Where that is user1, where eboot started
  it, it writes the rest from there (one stage). Where it is user2, it goes
  there first - its user2 link, the boot parameter naming it in the normal
  mode every boot.bin reads, then boot.bin - and writes the rest from user2
  (two stages). So the flash ends as the backup holds it, but for the
  installer's own image where the backup holds the installer, and its tail
  (the run's record and Wi-Fi sector).
- **From wherever a stopped run left the installer.** R1 reads, each time,
  where the installer runs, under which loader, what the boot parameter
  starts and where Sonoff's firmware goes, and plans from that alone
  (back_stages): Sonoff's firmware whole and next to start is only
  restarted into; an installer whose own image overlaps Sonoff's slot
  moves to the other user link first; under boot.bin sector 0 is never
  written; under eboot at user2 or the high link (W1 or I1 written, never
  restarted) boot.bin goes back first, or with no backup here nothing is
  written and the firmware written is started (docs/espressif-research.md,
  "Back to Sonoff's firmware from where a stopped run left the installer").
"""

from __future__ import annotations

import json
import struct
import time
from typing import Any, Callable, TYPE_CHECKING

from tools.autoflash import errors, esphome, handover, helper_protocol, kinds, output, plans
from tools.autoflash import records, runs, unlock
from tools.autoflash.device import DeviceError
from tools.autoflash.errors import Abort, NothingWritten
from tools.autoflash.helper_protocol import Helper
from tools.autoflash.routes import arrival, helper_steps, public_copies, resend
from tools.autoflash.routes.esp8266 import helper, identity, images, tasmota
from tools.autoflash.routes.espressif import identity as espressif_identity, images as espressif_images, onward
from tools.autoflash.routes.espressif import sonoff_firmware
from tools.autoflash.routes.espressif import tasmota as espressif_tasmota
from tools.autoflash.routes.esp8266.helper import reach
from tools.autoflash.routes.helper_steps import facts, said_cut_off
from tools.espressif import app_desc, esp8266_boot, esp8266_identity, esp8266_image, esp8266_seal, esp8266_stores
from tools.espressif import esp8266_tasmota
from tools.espressif.sonoff_identity import Identity, IdentityError

if TYPE_CHECKING:
    from tools.autoflash.context import Context

SECTOR = plans.SECTOR
# The boot parameter's bytes boot.bin reads, at the head of the live copy.
BOOT_HEADER = 8
# What the installer's file is called as Tasmota's update page is given it.
HELPER_FILE = "autoflash-installer.bin"
# The eboot sector L2 and X3 send ahead of the installer: the pinned
# official Tasmota's, or this project's ESPHome's - not read off the device,
# which runs its own. Either is safe on any of them: what copies the upload
# over 0x0 is the device's own eboot, as it does for every update (its
# command in RTC memory, set by the firmware's own updater); the eboot sent
# only starts the e9 image at 0x1000 afterwards, which every eboot does
# alike, and nothing asks it to copy again - the installer writes the flash
# itself, and R1 puts boot.bin back over it. Both are built for the S20's
# 1 MB flash, and Arduino's updater writes the device's own flash mode into
# the sector's header as it takes the upload.
PINNED_EBOOT = "the pinned firmware's eboot"
# Where Tasmota says its flash chip's id (Status 4, StatusMEM), the JEDEC id
# as esp8266_seal reads it: "1440EF".
TASMOTA_FLASH_ID = ("StatusMEM", "FlashChipId")
# Where Tasmota says its free sketch space in KB (Status 4, StatusMEM):
# ESP.getFreeSketchSpace() / 1024, from the app's end rounded up to a sector
# to esp8266_tasmota.UPLOAD_END, so a whole number of KB (seen: 352 on the
# pinned 16.0.0, 280 on tasmota-sensors).
TASMOTA_FREE = ("StatusMEM", "Free")
# The helper's app description, as layout_whole_ea finds it (the ESP8266 RTOS
# SDK's esp_app_desc_t has the same layout as ESP-IDF's, so app_desc's magic and
# project name place), which Sonoff's own firmware has none of.
APP_DESC_MAGIC = app_desc.MAGIC.to_bytes(4, "little")
APP_DESC_PROJECT_AT = app_desc.FIELDS["project"][0]
HELPER_PROJECT = b"helper\0"


def kept_backup(ctx: Context) -> tuple[bytes, dict[str, Any]]:
    """The device's whole flash as B4 kept it (records.save_esp8266_backup),
    filed under its MAC, and its manifest: the flash as the manifest says
    (its SHA-256, the MAC it was taken from), as Beken's backup_copy holds
    its files to theirs, and laid out as the kind's. NothingWritten where this computer has none, or
    none that is so: the way back is then without it (flash_to_restore)."""
    mac = ctx.state.input("device_mac")
    found = records.find_backup(mac) if mac else None
    if found is None or found.family != "esp8266":
        raise NothingWritten("this computer has no backup of the device's Sonoff firmware. Nothing has been "
                             "written")
    flash = (found.directory / "flash.bin").read_bytes()
    try:
        manifest = json.loads((found.directory / records.ESP8266_MANIFEST).read_text(encoding="utf-8"))
        taken_from = records.folder_name(str(manifest.get("mac", "")))
    except (OSError, ValueError, AttributeError):
        manifest, taken_from = {}, None
    if manifest.get("sha256") != plans.sha256(flash) or taken_from != records.folder_name(mac):
        raise NothingWritten(f"the backup in {found.directory.name} is not as its manifest says it was taken (its "
                             "SHA-256 or the MAC it was taken from differs), so it is not written back. Nothing "
                             "has been written")
    layout = helper.layout_of(ctx)
    if len(flash) != layout.size:
        raise NothingWritten(f"the backup in {found.directory.name} is not the device's whole flash. Nothing has "
                             "been written")
    if flash[3] >> 4 != layout.size_map:
        # Written back, its boot.bin would look for the parameters elsewhere,
        # and the installer write nothing more but sector 0 (plat_may_write in
        # firmware/helper/esp8266/main/layout_esp8266.c).
        raise NothingWritten(f"the backup cannot be written back: the boot loader in {found.directory.name} names "
                             f"size map {flash[3] >> 4}, not this device's {layout.size_map}. Nothing has been "
                             "written")
    return flash, manifest


def backup_here(ctx: Context) -> bool:
    """Whether this computer has a backup of the device, kept by B4: what the
    way back writes back where it has one (flash_to_restore)."""
    mac = ctx.state.input("device_mac")
    found = records.find_backup(mac) if mac else None
    return found is not None and found.family == "esp8266"


def backup_of(ctx: Context) -> bytes:
    """The device's whole flash as B4 kept it, checked (kept_backup)."""
    return kept_backup(ctx)[0]


def holds_installer(image: bytes) -> bool:
    """Whether `image` is this tool's installer, by its app description."""
    at = image.find(APP_DESC_MAGIC)
    while at >= 0:
        if image[at + APP_DESC_PROJECT_AT:at + APP_DESC_PROJECT_AT + len(HELPER_PROJECT)] == HELPER_PROJECT:
            return True
        at = image.find(APP_DESC_MAGIC, at + 1)
    return False


def stock_slot(flash: bytes) -> int:
    """Where Sonoff's firmware is in the backup: the slot its boot parameter
    names, as the installer selected it again as it started (layout_startup).
    NothingWritten where it names neither user slot, or the one that holds
    the installer: written back, the device would start the installer B2
    sent, Sonoff's firmware nowhere it starts."""
    at = esp8266_boot.live_params(flash)
    layout = esp8266_boot.layout(flash)
    start = esp8266_boot.chosen(flash[at:at + BOOT_HEADER], layout).start
    if start not in (esp8266_boot.USER1, layout.user2) or flash[start] != 0xEA:
        raise NothingWritten("the backup's boot parameter names no Sonoff firmware in a user slot. Nothing has been "
                             "written")
    if holds_installer(flash[start:start + helper.STOCK_SLOT]):
        raise NothingWritten("the backup's boot parameter names the installer, not Sonoff's firmware: it was taken "
                             "once the installer had been selected. Nothing has been written")
    return start


def seal_refusal(flash: bytes, chip: int, flash_id: int) -> str | None:
    """Why the backup cannot go back on this chip, or None: its seal not made
    for this chip id and flash id."""
    if esp8266_seal.binds(flash[esp8266_seal.AT:esp8266_seal.AT + SECTOR], chip, flash_id):
        return None
    return ("the backup's chip seal was not made for this device's chip and flash, so Sonoff's firmware from it "
            "would not start here")


def backup_refusal(ctx: Context, flash: bytes, chip: int | None, flash_id: int) -> str | None:
    """Why the device's own backup cannot go back on the chip whose id is
    `chip` (None where not known) and flash chip `flash_id`, or None. A backup
    whose whole seal sector is erased was read from a device that ran Sonoff's
    firmware with no seal (docs/espressif-research.md, "Sonoff's earlier
    record"), so has none to hold it to: it goes back where `chip` is the one
    the device's MAC makes. Any other is held to its seal (seal_refusal)."""
    mac_chip = esp8266_seal.chip_id(ctx.state.require("device_mac")[0])
    if esp8266_seal.erased(flash[esp8266_seal.AT:esp8266_seal.AT + SECTOR]):
        if chip == mac_chip:
            return None
        return ("the backup holds no chip seal, and the device's chip is not known to be the one its MAC names, so "
                "the backup cannot be held to it")
    return seal_refusal(flash, mac_chip if chip is None else chip, flash_id)


def kept_id(manifest: dict[str, Any], key: str) -> int | None:
    """The chip id or flash id (key "chip_id", "flash_id") B4 kept with the
    backup, as /info said it ("0x1440ef"); None where it kept none."""
    try:
        return int(str(manifest[key]), 16)
    except (KeyError, ValueError):
        return None


def tasmota_flash_id(ctx: Context) -> int | None:
    """The flash chip's id Tasmota says (Status 4), None where it says none."""
    section, key = TASMOTA_FLASH_ID
    try:
        said = ctx.device.command("Status 4")
        return int(str(said[section][key]), 16)
    except (DeviceError, OSError, KeyError, TypeError, ValueError):
        return None


def tasmota_upload_room(ctx: Context) -> int | None:
    """The most bytes Tasmota's web page takes as an update, from the free
    sketch space it says (Status 4, TASMOTA_FREE) less its spare sector
    (esp8266_tasmota.upload_room's, from the app's size); None where it
    says none."""
    section, key = TASMOTA_FREE
    try:
        free = int(ctx.device.command("Status 4")[section][key])
    except (DeviceError, OSError, KeyError, TypeError, ValueError):
        return None
    return free * 1024 - esp8266_tasmota.UPLOAD_GAP


def chip_of(info: dict[str, str]) -> tuple[int, int]:
    """The chip id and flash id the installer says (plat_info_chip)."""
    try:
        return int(info["chip id"], 16), int(info["flash id"], 16)
    except (KeyError, ValueError):
        raise Abort("the installer did not say its chip id and flash id, which the backup is held to. Nothing "
                    "has been written") from None


def installer_image(ctx: Context, eboot: bytes) -> bytes:
    """What Tasmota or ESPHome is sent: `eboot`, the sector the device runs,
    then the installer's e9 image eboot starts at 0x1000, the Wi-Fi this
    run holds in the sector trailing it (installer_upload). In memory only:
    it holds the password."""
    e9 = installer_e9(images.build(helper.layout_of(ctx)))
    ssid, password = ctx.wifi(why=["The installer, which takes the firmware's place, joins your Wi-Fi with it."])
    return installer_upload(eboot, e9, ssid, password)


def installer_e9(found: images.Build) -> bytes:
    """The installer's e9 image in `found`, which eboot starts at 0x1000;
    NothingWritten where the build has none."""
    if images.USER1_E9 not in found.links:
        raise NothingWritten(f"the installer's build has no {images.USER1_E9}, which eboot starts. Nothing has "
                             "been written")
    return found.links[images.USER1_E9].data


def installer_upload(eboot: bytes, e9: bytes, ssid: str, password: str) -> bytes:
    """`eboot`, then `e9` padded to a sector, then the Wi-Fi sector
    (helper_protocol.with_wifi), where the installer started by eboot reads
    it: what L2 and X3 upload."""
    try:
        return helper_protocol.with_wifi(eboot + e9, ssid, password)
    except ValueError as exc:
        raise NothingWritten(f"the installer cannot be prepared: {exc}") from exc


def installer_size(ctx: Context) -> int:
    """How many bytes L2 and X3 upload with the installer the run sends
    (installer_image), as a weak signal is weighed against (join.note_signal)."""
    return installer_upload_size(images.build(helper.layout_of(ctx)))


def installer_upload_size(found: images.Build) -> int:
    """How many bytes L2 uploads with the installer build `found`: the
    length of installer_upload's, an eboot sector and made-up Wi-Fi in place
    of the device's (they do not change its length)."""
    return len(installer_upload(bytes(SECTOR), installer_e9(found), "made-up-network", ""))


def pinned_installer_upload_size() -> int:
    """installer_upload_size of the build a run sends, the one published in
    artifacts/ (images.published): Abort where it cannot be used."""
    return installer_upload_size(images.published(images.LAYOUTS["esp8266-1m"]))


# What the device answers as while the run looks for it (answering_as).
INSTALLER, SONOFF = "installer", "sonoff"


def answering_as(ctx: Context, sonoff: bool = False) -> Callable[[str | None], str | None]:
    """What the device answers as, for resend.looked_for: the installer
    (INSTALLER) - at the address it is found at, or on its own network
    (installer.bridge_up) - or with `sonoff` its Sonoff firmware (SONOFF);
    None where neither."""
    from tools.autoflash.routes.espressif import installer

    def answers(address: str | None) -> str | None:
        if installer.bridge_up(ctx, address):
            return INSTALLER
        return SONOFF if sonoff and address and arrival.sonoff_answers(ctx, address) else None
    return answers


def installer_running(ctx: Context) -> Helper | None:
    """The installer, where the device runs it already (this step done again),
    the run's record written on it, as the step first done writes it
    (reached): it may have stopped before that."""
    if resend.looked_for(ctx, answering_as(ctx), 0, "") != INSTALLER:
        return None
    found = reach(ctx)
    helper.keep_record(ctx, found)
    return found


def checked_before_sending(ctx: Context, said_flash_id: Callable[[], int | None]) -> bytes | None:
    """The backup, held to a Sonoff firmware in a user slot, and to the
    device's chip before anything is sent, which would replace the firmware
    that can say what chip it is on: the chip id the device's MAC makes and
    the flash id kept with the backup (backup_refusal; one with no seal, the
    chip id kept with it) - or, for a backup kept
    before B4 kept it, the one the firmware says (`said_flash_id`, None
    where it says none, and the backup is refused). None where this computer
    has no backup of the device: R1 then puts together what one would have
    held, sealed for the chip the installer says (rebuilt_from), A5 having
    found what that needs first (firmware_to_hand)."""
    if not backup_here(ctx):
        return None
    flash, manifest = kept_backup(ctx)
    stock_slot(flash)
    chip = kept_id(manifest, "chip_id")
    if chip not in (None, esp8266_seal.chip_id(ctx.state.require("device_mac")[0])):
        raise NothingWritten("the backup was taken from another chip than the one this device's MAC names, so it "
                             "is not written back. Nothing has been written")
    flash_id = kept_id(manifest, "flash_id")
    if flash_id is None:
        flash_id = said_flash_id()
    if flash_id is None:
        raise NothingWritten("the backup's flash chip's id was not kept with it (it was taken by an earlier version "
                             "of this tool), and the firmware the device runs does not say it, so the backup cannot "
                             "be held to this device's flash before the installer replaces that firmware. Nothing "
                             "has been written")
    why = backup_refusal(ctx, flash, chip, flash_id)
    if why:
        raise NothingWritten(f"{why}. Nothing has been written")
    return flash


def answered(ctx: Context, still_there: Callable[[str], bool]) -> dict[str, Any] | None:
    """The installer once it answers, eboot having copied it - on the home
    network, or its own network up (answering_as) - looked for as long as
    eboot's copy and its join can take (tasmota.STARTS_WITHIN, as a Tasmota
    update's, resend.after_send), then reached (reached). None where the
    device answers as what it was sent to still (`still_there`): the update
    did not take, as the Espressif route's onward.started finds it;
    resend.Unseen where it answers as neither."""
    time.sleep(5)   # what it was sent to restarts a moment after it answers
    return resend.after_send(ctx, answering_as(ctx), tasmota.STARTS_WITHIN, "waiting for the installer to start",
                             still_there,
                             f"the installer did not answer within {tasmota.STARTS_WITHIN / 60:.0f} minutes",
                             then=lambda: reached(ctx))


def reached(ctx: Context) -> dict[str, Any]:
    """The installer reached as N1 reaches it (reach) - where it answers, or
    as it answers as nothing, the person asked to join its own network -
    its record of the run written at once (helper.keep_record): where it
    runs, and the bootloader it found."""
    found = reach(ctx)
    info = found.info()
    helper.keep_record(ctx, found)
    return {"installer_at": f"0x{helper_protocol.slot_address(info) or 0:x}", "bootloader": info.get("bootloader")}


# Room the pinned Tasmota is to leave past the pinned installer's upload
# (pinned_installer_upload_size), so a bump of either that nearly fills it
# is noticed before one that does not fit (tests/repo/test_firmware_pins.py).
INSTALLER_ROOM_MARGIN = 0x4000
# Where to read on when the pinned Tasmota leaves the installer too little room.
ROOM_DOCS = "docs/espressif-research.md, 'Room for an upload to Tasmota (ESP8266)'"


def installer_room_refusal(app_size: int, upload: int) -> str | None:
    """Why a Tasmota whose image is `app_size` bytes leaves too little room
    for the installer's `upload` (installer_upload_size) to its web page
    (esp8266_tasmota.upload_room), or None where it fits: the guard on the
    Tasmota and the installer this project pins, each held to the other."""
    room = esp8266_tasmota.upload_room(app_size)
    if upload <= room:
        return None
    return (f"Tasmota's {app_size:,}-byte build leaves {room:,} bytes for an upload to its web page, "
            f"{upload - room:,} short of the installer's {upload:,} that L2 sends it: see {ROOM_DOCS}: gzip the "
            "installer at L2, or keep the previous Tasmota or installer")


# Said where Tasmota refused the last send, after a restart, "Not enough
# space": too little room to stage the installer, 307,200 bytes - a build
# over 716,800 bytes, larger than the official 16.0.0 this tool installs,
# which leaves 356,352 (esp8266_tasmota.upload_room). The room is read from
# Tasmota (tasmota_upload_room); where it is enough, the words are not the
# room's, and nothing more is said. The way out is Tasmota's own update from
# the official build's URL: unlike an upload, it falls back to Tasmota
# minimal by itself where the build is too big, then takes the official
# build, which leaves the installer room. Seen in the emulator from
# tasmota-sensors; plain HTTP, as ESP8266 Tasmota fetches no https URL
# (ROOM_DOCS). It cannot help a build leaving less room than minimal's
# 263,670 bytes, over about 761,000 bytes: no official 1 MB build is. The
# last send's words alone: the words are also those of an upload error
# latched by one cut part way, which lives in RAM, so the restart before the
# last send clears it, and an earlier send's, before that restart, says
# nothing of the room.
OFFICIAL_OTA_URL = "http://ota.tasmota.com/tasmota/release/tasmota.bin.gz"


def no_room(room: int | None, needed: int) -> str:
    """What is added to L2's stop where Tasmota said "Not enough space" on
    the last send: the room it has for an update (tasmota_upload_room, None
    where it said none) and the `needed` bytes of the installer, then what
    to do; nothing where the room is enough."""
    if room is not None and room >= needed:
        return ""
    if room is None:
        why = "Its build likely leaves too little room for the installer"
    else:
        why = (f"Its build leaves {room:,} bytes for an update through its upload page; the installer "
               f"needs {needed:,}")
    return (f". {why}. On Tasmota's Firmware Upgrade page, under Use web server, set OTA Url to "
            f"{OFFICIAL_OTA_URL} and press Start upgrade: Tasmota takes its minimal build first if it must, then "
            "the official one. Then run this again")


@said_cut_off(failed=helper_steps.DID_NOT_ANSWER)   # once it is there: only its record is written
def step_helper_from_tasmota(ctx: Context) -> dict[str, Any]:
    """L2 - the installer uploaded to Tasmota's own update page, behind
    Tasmota's eboot (installer_image), once the backup is held to the device
    (checked_before_sending): eboot copies it over Tasmota and starts it.
    Refused, or cut with Tasmota answering still, Tasmota is restarted
    (tasmota.taker) and sent it again; not taken, sent it again; cut and
    answering as neither, restarted - switched off and on by the person
    where it does not answer - and looked for again (resend.until_taken),
    then, as after a send taken, reached as it answers (reached), as the
    Espressif route's L2 sends it; it runs as before till it takes one.
    Every send, the first too, waits until Tasmota's quick-power-cycle erase
    has passed (tasmota.until_update_safe): a Tasmota just switched on, or
    back from a power cut, answers some 4 s after it starts, before the
    erase - and after the restart a weak signal can bring first, as the
    Espressif route's L2 reads it (espressif_tasmota.signal_leaving). The
    device found on the installer already (done again) is carried on."""
    if installer_running(ctx) is not None:
        output.say("The device runs the installer already.")
        return {"already": True}
    signal = espressif_tasmota.signal_leaving(ctx, lambda: installer_size(ctx))
    checked_before_sending(ctx, lambda: tasmota_flash_id(ctx))
    handover.consent_to_leave(ctx, "Tasmota")
    image = installer_image(ctx, tasmota.official("app")[:SECTOR])   # PINNED_EBOOT
    output.event("phase", phase="installer-upload")

    def send() -> None:
        # Until arendst/Tasmota#25369 is in the pinned tasmota: tools/repo/upstream_integration/tasmota_25369_power_cycle_erase.py
        tasmota.until_update_safe(ctx)
        output.say("    Uploading the installer to Tasmota, as its own update...")
        ctx.device.upload_image(HELPER_FILE, image, timeout=resend.ANSWER_WITHIN)

    def advice(reason: str) -> str:
        return no_room(tasmota_upload_room(ctx), len(image)) if "space" in reason.lower() else ""

    found, sends = resend.until_taken(tasmota.taker(ctx, "Tasmota", "the installer", resend.RUNS_AS_BEFORE), send,
                                      lambda: answered(ctx, tasmota.tasmota_at), last_refused=advice,
                                      otherwise=lambda: reached(ctx))
    return {**found, "sends": sends, "signal_dbm": signal}


@said_cut_off(failed=helper_steps.DID_NOT_ANSWER)   # as L2
def step_helper_from_esphome(ctx: Context) -> dict[str, Any]:
    """X3 - the installer sent to ESPHome as an ordinary ESPHome update, behind
    the eboot this project's ESPHome is built with (installer_image), once
    the backup is held to the device: eboot copies it over ESPHome and
    starts it, all on ESPHome's update port on an ESP8266 (unlock.esphome_port:
    8266, not an ESP32's 3232), its Wi-Fi signal read first, as the
    Espressif route's X3 reads it (onward.esphome_signal). Refused, cut, or
    not taken, it is sent again within the run, as the Espressif route's X3
    sends it (resend.to_esphome): ESPHome stages an update above the app it
    runs and sets eboot's copy only for a whole one, so it runs on as it was.
    No wait for an erase as Tasmota's (tasmota.until_update_safe): this
    project's ESPHome keeps its settings at 0xFB000, past where an update is
    staged (devices/sonoff-s20/research.md). The device found on the
    installer already is carried on."""
    if installer_running(ctx) is not None:
        output.say("The device runs the installer already.")
        return {"already": True}
    checked_before_sending(ctx, lambda: None)   # ESPHome says no flash id
    unlock.unlock_esphome(ctx)
    onward.esphome_signal(ctx, lambda: installer_size(ctx))
    handover.consent_to_leave(ctx, "ESPHome")
    eboot = espressif_images.published_image(kinds.of_run(ctx.state))[:SECTOR]   # PINNED_EBOOT
    image = installer_image(ctx, eboot)
    output.event("phase", phase="installer-upload")
    found, record = resend.to_esphome(ctx, image, lambda: answered(ctx, esphome.is_esphome),
                                      otherwise=lambda: reached(ctx))
    return {**found, **record}


# Where A5 keeps the SHA-256 of Sonoff's firmware it checked (firmware_to_hand),
# which R1 is to write (rebuilt_from).
CHECKED_APP = "sonoff_app_sha256"


def firmware_to_hand(ctx: Context, installer: Helper | None = None) -> dict[str, Any]:
    """A5's check on a run to Sonoff's firmware with no backup on this
    computer, as the Espressif route's firmware_to_hand: the identity R1
    puts Sonoff's firmware together with is there to be had - kept by
    Tasmota, which says it (identity.kept_in_settings), or on a run begun
    on the installer (`installer`) kept where R1 reads it through the
    installer (kept_on_installer), or its eWeLink
    account's record - else the run stops, nothing written (NO_IDENTITY),
    never the installer sent for R1 to find nothing; then Sonoff's firmware
    for the device, as eWeLink offers it by that identity, and Espressif's
    files fetched and checked before anything is written, the firmware's
    SHA-256 kept for R1 (CHECKED_APP). One not to be had now, or eWeLink not
    reached to look the device up, is no reason to switch firmware: the step
    is tried again, then the run stops, nothing written
    (identity.not_to_be_had_now). Unlike the Espressif route, nothing is
    counted on that cannot be read now: ESPHome keeps the identity where
    only the installer reads it, and with no record of the device there is
    no id to ask eWeLink for its firmware with. One that is another
    device's - from settings restored from it - is not taken (identity.its_own).
    Tasmota says only the rule it runs on, where R1 reads every copy of its
    settings (identity.in_settings), the copy Tasmota last saved among them:
    R1 finds what this finds, unless an older copy holds another record
    made on this chip - then R1 writes nothing, two that differ - or the
    rule was changed between the two. A kind that goes back from its backup
    alone is refused first (refuse_without_backup). Where the identity came
    from goes into the step's result."""
    refuse_without_backup(ctx)
    source = "kept"
    try:
        found = identity.its_own(ctx, identity.kept_in_settings(ctx)) \
            if runs.run_source(ctx.state) in ("tasmota", "untemplated") else None
    except (DeviceError, OSError, IdentityError) as exc:
        output.log_only(f"    Tasmota did not say the identity it keeps ({exc}).")
        found = None
    if found is None and installer is not None:
        found = kept_on_installer(ctx, installer, installer.info())
    try:
        if found is None:
            source, found = "account", identity.from_account(ctx)
        if found is None:
            raise NothingWritten(NO_IDENTITY)
        app, where = official_app(ctx, found)
        for name in public_copies.SDK_FILES:
            public_copies.sdk_file(name)
    except (sonoff_firmware.FirmwareError, public_copies.Unavailable, identity.AccountUnreachable) as exc:
        raise identity.not_to_be_had_now(exc) from exc
    ctx.state.set_input(CHECKED_APP, plans.sha256(app))
    output.say(f"    Sonoff's firmware to put back: {where}, checked.")
    return {"identity": source}


def fetched_first(ctx: Context) -> None:
    """What a run begun on the installer, going back to Sonoff's firmware
    with no backup on this computer, needs from the internet, fetched first
    (source.fetches_first): the device's account record and Sonoff's
    firmware eWeLink offers it by the identity rebuilt from that, which
    the run keeps (source.fetched_first), and Espressif's SDK files, which
    public_copies keeps. A5 and R1 then take each from there where it is
    the one they ask for, in this run of the tool. Nothing stops the run
    here: what is not to be had now is asked again where it is needed,
    which says so."""
    try:
        found = identity.from_account(ctx)
        if found is not None:
            official_app(ctx, found)
        for name in public_copies.SDK_FILES:
            public_copies.sdk_file(name)
    except (sonoff_firmware.FirmwareError, public_copies.Unavailable, identity.AccountUnreachable) as exc:
        output.log_only(f"    Not fetched before the installer is joined: {exc}")


@said_cut_off(failed=helper_steps.DID_NOT_ANSWER)   # the installer's answers, on a run begun on it
def step_files(ctx: Context) -> dict[str, Any]:
    """A5 - on the way back to Sonoff's firmware, what it is written back
    from, checked before anything is written: the device's backup on this
    computer, as R1 checks it again (kept_backup); else what puts it
    together without one (firmware_to_hand), and where its identity came
    from ("kept", "account"); on a run begun on the installer, one with
    neither says the device can still go on to Tasmota or ESPHome from
    there. On a run begun on the installer, it is asked as R1 asks it,
    reached where it is - on its own network too, which B4 has joined: where
    it says Sonoff's firmware is whole and starts next (/info's fallback
    slot), nothing is to be checked, as R1 only restarts into it
    (into_whole_sonoff), so a device with no backup and no account record
    is not refused that; and the identity R1 reads through it counts
    (kept_on_installer)."""
    installer = None
    if runs.run_source(ctx.state) == "installer":
        from tools.autoflash.routes import source   # it reads the routes, which build on this module
        if source.fetches_first(ctx, backup_here(ctx)) and not kinds.of_run(ctx.state).back_from_backup_alone:
            fetched_first(ctx)   # its own network may be joined next
        installer = reach(ctx)
        if helper_protocol.fallback_address(installer.info()) is not None:
            output.say("    Sonoff's firmware to put back: its own, still whole on the device.")
            return {"from": "device"}
    if backup_here(ctx):
        kept_backup(ctx)
        output.say("    Sonoff's firmware to put back: the device's backup on this computer, checked.")
        return {"from": "backup"}
    try:
        return {"from": "rebuilt", **firmware_to_hand(ctx, installer)}
    except NothingWritten as exc:
        if runs.run_source(ctx.state) != "installer":
            raise
        raise NothingWritten(f"{exc}. The device stays on the installer, and can still go on to Tasmota or "
                             "ESPHome (--firmware tasmota, or --firmware esphome)") from exc


def restore_ranges(keep: tuple[int, int], end: int) -> list[tuple[int, int]]:
    """What R1 writes back of the backup: from 0x1000 to `end`, the SDK's
    parameters, but for `keep` (the installer's own image, where it runs;
    started by eboot, up to the Wi-Fi sector past it, layout_esp8266.c's
    own_end) and its run's record. Its Wi-Fi sectors, the tail's and the one
    past eboot's copy of it, are written back with the rest, before
    Sonoff's app is whole (esp8266_restore: its first sector last): from
    then on a power cut leaves the device starting Sonoff's firmware, which
    no restart of the installer's clears them for. A cut before that starts
    the installer again, which joins through Sonoff's settings or raises its
    own network."""
    edges = sorted([keep, (images.RECORD_AT, images.TAIL_END - SECTOR)])
    found, at = [], SECTOR
    for start, stop in edges:
        if at < start:
            found.append((at, start))
        at = max(at, stop)
    found.append((at, end))
    return found


def restore_plan(flash: bytes, keep: tuple[int, int], stock: int, table_sha256: str,
                 layout: esp8266_boot.Layout) -> plans.Plan:
    """The plan R1 writes the backup `flash` back by, all but `keep` (the
    installer's own image, where it runs) and its tail (restore_ranges),
    Sonoff's app in the slot at `stock` complete last, on a device laid out
    as `layout` whose table is `table_sha256` (plans.esp8266_restore).
    PlanError where it cannot be written."""
    return plans.esp8266_restore("sonoff", "Sonoff's firmware", flash, restore_ranges(keep, layout.params[0]),
                                 stock, table_sha256, flash_size=layout.size)


def backup_param(flash: bytes) -> bytes:
    """The live boot parameter of the backup `flash`, the sector R1 makes
    live again (sonoff_start_plan)."""
    live = esp8266_boot.live_params(flash)
    return flash[live:live + SECTOR]


def sonoff_start_plan(now: bytes, param: bytes, table_sha256: str, layout: esp8266_boot.Layout) -> plans.Plan:
    """The plan that makes `param` the live boot parameter, from `now`, the
    SDK's parameters as read: their two copies and the flag sector
    (plans.esp8266_selecting). PlanError where it cannot be made."""
    return plans.esp8266_selecting("sonoff_start", "the boot parameter", layout.params[0], now, param,
                                   table_sha256, flash_size=layout.size)


def boot_bin_plan(flash: bytes, table_sha256: str, layout: esp8266_boot.Layout) -> plans.Plan:
    """The plan that writes the backup `flash`'s sector 0, Sonoff's boot.bin,
    back over eboot, last of all (plans.esp8266_boot_bin). PlanError where
    it is not a loader's sector."""
    return plans.esp8266_boot_bin("boot_bin", "Sonoff's boot.bin", flash[:SECTOR], table_sha256,
                                  flash_size=layout.size)


def selecting_plan(ctx: Context, installer: Helper, info: dict[str, str], param: bytes) -> plans.Plan:
    """The plan that makes `param` the live boot parameter, from the
    parameters as they are now (sonoff_start_plan)."""
    layout = helper.layout_of(ctx)
    now = installer.read_checked(layout.params[0], 3 * SECTOR)
    return sonoff_start_plan(now, param, facts(info)[2], layout)


def sonoff_or_installer(ctx: Context) -> Helper | None:
    """The installer, or None where the device runs Sonoff's firmware: R1
    done again after a power cut, the device starting again as long as it
    takes (helper.STARTS_WITHIN). Sonoff's firmware starts only once R1 has
    written its app's first sector back and, under eboot, boot.bin - all it
    needs written back before - so finding it is finding R1 done. Not found
    either way, the installer is reached as N1 reaches it."""
    if resend.looked_for(ctx, answering_as(ctx, sonoff=True), helper.STARTS_WITHIN,
                         "waiting for the device to start") == SONOFF:
        return None
    return reach(ctx)


# R1's stages (back_stages), in the order it runs them: the installer moved
# to the user link Sonoff's firmware does not go into - its link, the
# parameter naming it, the restart into it (MOVE_USER1, MOVE_USER2) - and,
# from 0x1000 under eboot, boot.bin back in sector 0 before that restart
# (MOVE_USER2_BOOT_BIN); the backup, all but the installer's own image and
# its tail (RESTORE); the boot parameter naming Sonoff's slot (PARAMETER);
# boot.bin back over eboot (BOOT_BIN), first where W1 or I1 wrote eboot
# under the installer at user2 or its high link, else last. The last is the
# one the installer leaves after (helper_steps.install).
MOVE_USER1, MOVE_USER2, MOVE_USER2_BOOT_BIN = "move-user1", "move-user2", "move-user2+boot-bin"
RESTORE, PARAMETER, BOOT_BIN = "restore", "parameter", "boot-bin"
# Each move's link, and whether boot.bin goes back before its restart.
MOVES = {MOVE_USER1: (images.USER1, False), MOVE_USER2: (images.USER2, False),
         MOVE_USER2_BOOT_BIN: (images.USER2, True)}


def back_stages(eboot: bool, running: int | None, own: tuple[int | None, int | None], starts: int | None,
                stock: int, layout: esp8266_boot.Layout, high: int) -> tuple[str, ...]:
    """The stages R1 writes Sonoff's firmware back by, with a backup or what
    was put together in its place, from what it read: the loader in sector 0
    (`eboot`, else boot.bin), the link the installer runs from (`running`)
    and its own image (`own`, /info's), what the live boot parameter starts
    (`starts`, None where it is not read), and the slot Sonoff's firmware
    goes into (`stock`, stock_slot of what is written back), on a device
    laid out as `layout` whose high link is at `high`.

    One rule: where the installer's own image overlaps Sonoff's slot, it
    moves to the other user link first, then writes; else it writes from
    where it runs. A move never overlaps the link it is made from: the user
    links are at most LINK_MOST long and the high link starts past user1's,
    so a move into user2 is only ever made from user1. Under eboot, a move
    puts boot.bin back before its restart (the way back's own two stages),
    and with none, boot.bin goes back last. Under eboot at user2 or the high
    link - W1 or I1 written whole, the restart never made - boot.bin goes
    back first, where the parameter starts the installer there (it pinned
    itself before writing, and the backup's boot.bin is the one that started
    it), then on as under boot.bin from that link. Under boot.bin sector 0 is
    never written. ValueError, why, for any other layout: R1 then writes
    nothing."""
    start, end = own
    user1, user2 = esp8266_boot.USER1, layout.user2
    if running not in (user1, user2, high) or start is None or end is None:
        raise ValueError("it is at none of its links")
    if eboot and running != user1:
        if starts != running:
            raise ValueError("the boot parameter does not start the installer where it runs, so boot.bin back "
                             "would not start it again")
        return (BOOT_BIN, *back_stages(False, running, own, starts, stock, layout, high))
    if not (start < stock + helper.STOCK_SLOT and stock < end):
        return (RESTORE, PARAMETER, BOOT_BIN) if eboot else (RESTORE, PARAMETER)
    if stock == user2:
        return MOVE_USER1, RESTORE, PARAMETER
    if running != user1:
        raise ValueError("a move into user2 is made from user1 alone")
    return (MOVE_USER2_BOOT_BIN if eboot else MOVE_USER2), RESTORE, PARAMETER


@said_cut_off
def step_sonoff_back(ctx: Context) -> dict[str, Any]:
    """R1 - the device's own Sonoff firmware back from its backup, by the
    installer, once the backup is held to the chip and flash it says
    (backup_refusal); or, where the installer says Sonoff's firmware is whole
    and starts next, only a restart into it (into_whole_sonoff). What is
    written, and in what order, is back_stages', from what is read now -
    where the installer runs, under which loader, what the boot parameter
    starts, and where Sonoff's firmware goes - never from the run or the
    route: so it carries on from wherever a stopped run left the installer.
    Under eboot at user2 or the high link with no backup on this computer,
    nothing is written: the installer is restarted into the firmware W1 or
    I1 wrote whole, and the way back goes from there (restart_written). Each
    plan sends only what is not right yet, so done again it carries on from
    where the installer is."""
    installer = sonoff_or_installer(ctx)
    if installer is None:
        output.say("The device runs its Sonoff firmware again: it is written back.")
        return {"already_back": True}
    layout = helper.layout_of(ctx)
    info = installer.info()
    whole = helper_protocol.fallback_address(info)
    if whole is not None:
        return into_whole_sonoff(ctx, installer, info, whole)
    eboot, running = info.get("bootloader") == helper.EBOOT, helper_protocol.slot_address(info)
    if eboot and running != esp8266_boot.USER1 and not backup_here(ctx):
        raise restart_written(ctx, installer, info)
    flash, source = flash_to_restore(ctx, installer, info)
    stock = stock_slot(flash)
    why = backup_refusal(ctx, flash, *chip_of(info))
    if why:
        raise Abort(f"{why}. Nothing has been written: the device stays on the installer", failure="backup")
    found = images.build(layout)
    read = {"loader": info.get("bootloader"), "installer": helper.link_name(info), "sonoff_into": f"0x{stock:x}"}
    try:
        stages = back_stages(eboot, running, helper_protocol.own_image(info), starts_now(installer, layout),
                             stock, layout, found.links[images.HIGH].at)
    except ValueError as exc:
        raise Abort(f"the installer runs from {helper.link_name(info)} on {info.get('bootloader', 'no loader')}, "
                    f"where it cannot write Sonoff's firmware back ({exc}). Nothing more has been written") from exc
    # Where sector 0 stays the device's own boot.bin and nothing is written
    # back in its place, the parameter is in the form that boot.bin reads.
    own_loader = source != "backup" and not eboot
    done: list[dict[str, Any]] = []
    for index, stage in enumerate(stages):
        if stage in MOVES:
            installer, info = move_first(ctx, installer, info, stage, flash, found)
            continue
        try:
            plan = (restore_plan(flash, helper_protocol.own_image(info), stock, facts(info)[2], layout)
                    if stage == RESTORE else
                    selecting_plan(ctx, installer, info, own_form(installer, layout, stock) if own_loader
                                   else backup_param(flash)) if stage == PARAMETER
                    else boot_bin_plan(flash, facts(info)[2], layout))
        except plans.PlanError as exc:
            raise Abort(f"the backup cannot be written back: {exc}") from exc
        done.append(helper_steps.install(ctx, installer, plan, "sonoff", "its Sonoff firmware")
                    if index == len(stages) - 1 else helper_steps.run_plan(ctx, installer, plan))
        info = installer.info()
    return {"plans": done, "stock_in": f"0x{stock:x}", "from": source, "read": read, "stages": list(stages)}


def starts_now(installer: Helper, layout: esp8266_boot.Layout) -> int | None:
    """What the live boot parameter starts, read now (esp8266_boot.chosen);
    None where its version is not one whose choice is known."""
    try:
        live = helper.live_copy(installer.read_checked(layout.params[0], 3 * SECTOR))
        return esp8266_boot.chosen(live[:BOOT_HEADER], layout).start
    except ValueError:
        return None


def own_form(installer: Helper, layout: esp8266_boot.Layout, stock: int) -> bytes:
    """The device's own live boot parameter, read now, set to start Sonoff's
    slot `stock` in normal mode (esp8266_boot.normal), the form its own
    boot.bin reads, as a readout's sonoff_next sets it: what R1 makes live
    with no backup where sector 0 stays the device's boot.bin, not the form
    boot.bin 1.7 reads, which flash_of puts together with it. Abort,
    nothing more written, where its version is not one known."""
    live = helper.live_copy(installer.read_checked(layout.params[0], 3 * SECTOR))
    try:
        return esp8266_boot.normal(live, user2=stock == layout.user2)
    except ValueError as exc:
        raise Abort(f"the device's boot parameter cannot be set to start Sonoff's firmware: {exc}. Nothing more "
                    "has been written: the device stays on the installer") from exc


def move_first(ctx: Context, installer: Helper, info: dict[str, str], stage: str, flash: bytes,
               found: images.Build) -> tuple[Helper, dict[str, str]]:
    """R1's move of the installer (MOVES) off Sonoff's slot: its link beside
    the one it runs from, the boot parameter naming it in normal mode, which
    every boot.bin reads, and - under eboot - boot.bin back before the
    restart into it (helper.move); then the installer, seen to come up
    there (helper.started_at), and what it says."""
    layout = helper.layout_of(ctx)
    name, with_boot_bin = MOVES[stage]
    link = found.links[name]
    target = name.removesuffix(".bin")
    output.say(f"    Moving the installer to {target} first: Sonoff's firmware goes back where it runs.")
    helper.move(ctx, installer, info, target, link, link.at + images.LINK_MOST,
                lambda now: esp8266_boot.normal(now, user2=name == images.USER2),
                helper.joined_wifi(ctx, installer, info),
                then=(lambda moved: boot_bin_plan(flash, facts(moved.info())[2], layout)) if with_boot_bin else None)
    moved = helper.started_at(ctx, {link.at})[0]
    return moved, moved.info()


def restart_written(ctx: Context, installer: Helper, info: dict[str, str]) -> Abort:
    """R1 under eboot at user2 or the high link - W1 or I1 written whole, the
    restart never made - with no backup on this computer: no boot.bin is
    written, as the device's own is not here to write and Espressif's 1.7
    was never seen to start that link. The installer is restarted
    (helper_steps.restart_helper), which writes nothing and starts the
    firmware written whole, and the run stops: run anew (--new: this run's
    route goes from the installer, gone now), the way back goes from that
    firmware, with no backup, as from any converted device."""
    output.say(f"    The installer runs from {helper.link_name(info)} under eboot, the firmware written whole below "
               "it, and there is no backup here: restarting into that firmware, nothing written.")
    helper_steps.restart_helper(installer, "the firmware written before", ctx.running_step)
    return Abort("the firmware written before this run was whole, its installer not yet restarted: it has been "
                 "started now, nothing written. Run this again with --new to go back to Sonoff's firmware from it")


def into_whole_sonoff(ctx: Context, installer: Helper, info: dict[str, str], at: int) -> dict[str, Any]:
    """R1 where the installer names a fallback slot (/info's, work_out in
    layout_esp8266.c): sector 0 boot.bin, and the boot parameter starting a
    slot at `at` that holds Sonoff's firmware whole, CRC checked, not the
    installer - so Sonoff's firmware is whole and what starts next. Nothing
    is written but the run's record, complete; the installer is restarted
    into it (helper_steps.leave), as switching the device off and on would
    start it. So R1 stopped between writing boot.bin or the boot parameter
    back and its restart, run again, restarts, and no backup is needed."""
    output.say(f"    Sonoff's firmware is whole in {helper.link_name(info, 'fallback slot')} and starts next: "
               "restarting into it, nothing written.")
    helper_steps.leave(ctx, installer, helper.layout_of(ctx).size, "sonoff", "its Sonoff firmware")
    return {"plans": [], "stock_in": f"0x{at:x}", "restarted": True}


def flash_to_restore(ctx: Context, installer: Helper, info: dict[str, str]) -> tuple[bytes, str]:
    """The flash R1 writes Sonoff's firmware back from, and where it came
    from, as the Espressif route's flash_to_restore: the device's backup on
    this computer (kept_backup), else what it would have held (rebuilt_from).
    NothingWritten where neither can be had."""
    if backup_here(ctx):
        ctx.state.capture("R1.identity", "backup")
        return backup_of(ctx), "backup"
    return rebuilt_from(ctx, installer, info), "rebuilt"


# What R1 says where what it needs from eWeLink or Espressif is not to be had
# now: what the device is left on, and how it goes on.
ON_THE_INSTALLER = ("nothing more has been written: the device runs the installer, on your Wi-Fi or its own "
                    "network, until this step puts Sonoff's firmware back - run this again to carry on from there")


def rebuilt_from(ctx: Context, installer: Helper, info: dict[str, str]) -> bytes:
    """For a device with no backup on this computer, what its backup would
    have held of what Sonoff's firmware needs, as the Espressif route's
    rebuilt_from puts it together: the identity the device keeps in its
    firmware's settings (identity.in_settings), else in Sonoff's own
    factory store, where an R1 cut off part way wrote it (factory_kept) -
    either only where it is this device's (identity.chips, identity.its_own):
    one another device's, restored with its settings, is left out - else
    its eWeLink
    account's record; Sonoff's firmware as eWeLink offers it the device,
    the one A5 checked (CHECKED_APP); and the rest from Espressif's SDK and
    the device itself (flash_of). Says which; NothingWritten where there is
    no identity, or two that differ, or the kind goes back from its backup
    alone (refuse_without_backup)."""
    refuse_without_backup(ctx)
    kept = kept_on_installer(ctx, installer, info)
    where = ("the Sonoff identity the device kept" if kept else
             "its eWeLink account's record of it (its id, key, model and kind)")
    try:
        found = kept or identity.from_account(ctx)
        if found is None:
            raise NothingWritten(NO_IDENTITY)
        record = identity.account_record(ctx, found)
        app, source = official_app(ctx, found)
        checked_by_a5(ctx, app)
        flash = flash_of(ctx, installer, info, found, app, str((record or {}).get("apikey") or ""))
    except (sonoff_firmware.FirmwareError, public_copies.Unavailable, identity.AccountUnreachable) as exc:
        # Not to be had now, as A5 found it could be (firmware_to_hand): the
        # step is tried again, then the run stops - never another firmware.
        raise errors.Transient(f"{exc}; {ON_THE_INSTALLER}") from exc
    output.say("There is no backup of the device's Sonoff firmware on this computer, so it")
    output.say(f"is put together: Sonoff's firmware from {source}, and its identity from")
    output.say(f"{where}, with the Wi-Fi it is on now.")
    if record is None:
        output.tell("    The device is not in your eWeLink account: pair it again in the eWeLink app once it is back.")
    ctx.state.capture("R1.rebuilt", {"firmware": source, "identity": "kept" if kept else "account"})
    ctx.state.capture("R1.identity", "kept" if kept else "account")
    return flash


def kept_on_installer(ctx: Context, installer: Helper, info: dict[str, str]) -> Identity | None:
    """The Sonoff identity the device keeps, read through the installer: in
    its firmware's settings (identity.in_settings), else in Sonoff's own
    factory store, where an R1 cut off part way wrote it (factory_kept) -
    either only where it is this device's (identity.chips,
    identity.its_own): one another device's, restored with its settings, is
    left out. None where there is none; NothingWritten where two differ."""
    chip = chip_of(info)[0]
    try:
        return identity.in_settings(lambda at, length: helper.read_span(installer, at, length),
                                    identity.chips(ctx, chip)) \
            or identity.its_own(ctx, factory_kept(ctx, installer), chip)
    except IdentityError as exc:
        raise NothingWritten(f"{exc}, so Sonoff's firmware cannot be put together. Nothing more has been "
                             "written: the device stays on the installer") from exc


def factory_kept(ctx: Context, installer: Helper) -> Identity | None:
    """The identity in Sonoff's factory store, read through the installer
    (identity.from_flash), as helper.identity_for_helper reads it going in:
    where R1, cut off, wrote it with Sonoff's firmware before, so R1 again
    goes on with no need of eWeLink's record. The store's two sectors are
    read first, and the user slots, for the key, only where one of them
    holds a sound record. None where there is none."""
    if espressif_identity.SIMULATE_NONE:
        return None
    start = esp8266_stores.FACTORY[0]
    sectors = helper.read_span(installer, start, 2 * SECTOR)
    if not any(esp8266_stores.sound(sectors[at:at + SECTOR]) for at in (0, SECTOR)):
        return None
    return identity.from_flash(helper.stock_parts(ctx, installer, ((start, 2 * SECTOR),)))


def checked_by_a5(ctx: Context, app: bytes) -> None:
    """Refuses Sonoff's firmware `app` where it is not the one A5 checked
    (CHECKED_APP): eWeLink offering the device another since, or by another
    identity than A5 asked with. The check is then dropped, so a run again
    goes on with the file offered then, checked as A5 checks it
    (official_app)."""
    checked = ctx.state.input(CHECKED_APP)
    if checked and checked != plans.sha256(app):
        ctx.state.set_input(CHECKED_APP, None)
        raise Abort("Sonoff's firmware eWeLink offers the device now is not the one checked before anything was "
                    "written (A5), so it is not written. Nothing more has been written: the device stays on the "
                    "installer. Run this again to go on with the file offered then, checked as before")


# Said where going back to Sonoff's firmware has no identity to put it
# together with (the Espressif route's NO_IDENTITY, which counts on ESPHome
# keeping one it cannot read): an ESP8266 must know the device's id before
# the installer goes in, as the tool takes Sonoff's firmware for it only
# from the offer eWeLink makes the device by its id. It does not yet fall
# back to the copy of the S20's 3.8.2 FlashDumps publishes, as the Espressif
# and Beken routes fall back to theirs (routes.public_copies).
NO_IDENTITY = ("there is no backup of this device's Sonoff firmware on this computer, and no Sonoff identity "
               "to ask eWeLink for its firmware with: none that Tasmota keeps, and no record of the device in "
               "your eWeLink account. Nothing has been written: go back to Sonoff's firmware on the computer "
               "that converted it")


# Said, on a kind that goes back to Sonoff's firmware from its own backup alone
# (Kind.back_from_backup_alone), where this computer has none.
BACKUP_ALONE = ("there is no backup of this device's Sonoff firmware on this computer, and this tool puts a {kind}'s "
                "back only from one. Nothing has been written: go back to Sonoff's firmware on the computer that "
                "converted it")


def refuse_without_backup(ctx: Context) -> None:
    """Stops a run going back to Sonoff's firmware with no backup of the
    device here, where its kind goes back from one alone (BACKUP_ALONE)."""
    kind = kinds.of_run(ctx.state)
    if kind.back_from_backup_alone:
        raise NothingWritten(BACKUP_ALONE.format(kind=kind.name))


def official_app(ctx: Context, found: Identity) -> tuple[bytes, str]:
    """Sonoff's firmware for the device, as eWeLink offers it the device by
    its id (the Espressif route's sonoff_firmware.offered): its user1 file,
    checked (checked_app); and where it came from. The one place the tool
    takes it from: it does not yet fall back to the copy of the S20's 3.8.2
    FlashDumps publishes (routes.public_copies, as the other routes do).
    As the run fetched it first where it did (source.fetched_first)."""
    from tools.autoflash.routes import source   # it reads the routes, which build on this module
    if sonoff_firmware.SIMULATE_NONE:
        raise sonoff_firmware.FirmwareError("Sonoff's firmware for this device could not be fetched (simulated)")
    return source.fetched_first(ctx, ("sonoff-firmware", found.deviceid, found.model),
                                lambda: offered_app(ctx, found))


def offered_app(ctx: Context, found: Identity) -> tuple[bytes, str]:
    """official_app, fetched now."""
    try:
        data = sonoff_firmware.offered(ctx, found)  # type: ignore[arg-type]
    except (OSError, ValueError) as exc:
        raise sonoff_firmware.FirmwareError(f"Sonoff's firmware for this device could not be fetched: {exc}") \
            from exc
    if data is None:
        raise sonoff_firmware.FirmwareError("eWeLink offers no Sonoff firmware for this device")
    return checked_app(data, found.model), "the file eWeLink offers the device"


def checked_app(app: bytes, model: str) -> bytes:
    """`app`, if it is a whole user1 image of Sonoff's firmware for `model`:
    an `ea` image for user1, sealed (esp8266_image.ea_size), fitting
    Sonoff's slot, naming the model, and carrying a key its stores are kept
    under (esp8266_stores.key_in): none for a kind whose app keeps the earlier
    record comes here (refuse_without_backup)."""
    try:
        size = esp8266_image.ea_size(app)
        esp8266_stores.key_in(app)
    except (ValueError, struct.error) as exc:
        raise sonoff_firmware.FirmwareError(f"the firmware is not Sonoff's for the ESP8266: {exc}") from exc
    if size > helper.STOCK_SLOT or model.encode() + b"\0" not in app:
        raise sonoff_firmware.FirmwareError(f"the firmware is not Sonoff's for a {model}, or does not fit its slot")
    return app[:size]


def flash_of(ctx: Context, installer: Helper, info: dict[str, str], found: Identity, app: bytes,
             account_key: str) -> bytes:
    """What a backup of the device would hold of what Sonoff's firmware
    needs, the rest erased, so that R1 writes it as it writes a backup: as
    the S26R2's public dump has them (docs/espressif-research.md, "Keeping the
    identity on an ESP8266"), Espressif's boot.bin 1.7, its header the
    device's own flash mode and speed (eboot's, as the device's updater
    wrote it) for the layout's size map; Sonoff's `app` in user1; its stores
    holding `found` and the run's Wi-Fi
    (esp8266_identity.stores_of, under the key the app carries); the chip
    seal made for the chip and flash the installer says - once its chip id
    is the one the device's MAC makes, as the backup is held to it
    (checked_before_sending); the radio's init data; and a boot parameter
    naming user1 in normal mode, the SDK's parameters otherwise erased,
    which Sonoff's SDK starts on. The Wi-Fi is the run's (ctx.wifi), as the
    Espressif route's rebuilt_from gives it. Read back before it is
    returned: its stores must hold `found` under the app's key, and its
    seal bind the chip (seal_refusal), as a backup's must. NothingWritten
    where the chip is not the MAC's, Espressif's boot.bin is longer than
    its sector, or what was put together does not read back so."""
    layout = helper.layout_of(ctx)
    chip, flash_id = chip_of(info)
    if chip != esp8266_seal.chip_id(ctx.state.require("device_mac")[0]):
        raise NothingWritten("the installer says another chip than the one this device's MAC names, so Sonoff's "
                             "firmware is not sealed for it. Nothing more has been written: the device stays on "
                             "the installer")
    flash = bytearray(b"\xff" * layout.size)
    boot_bin = public_copies.sdk_file("boot_v1.7.bin")
    if len(boot_bin) > SECTOR:
        raise NothingWritten(f"Espressif's boot.bin is {len(boot_bin):,} bytes, more than the sector it is written "
                             "to. Nothing more has been written: the device stays on the installer")
    boot = bytearray(boot_bin.ljust(SECTOR, b"\xff"))
    now = installer.read_checked(0, SECTOR)
    boot[2] = now[2]
    boot[3] = layout.size_map << 4 | now[3] & 0x0F
    flash[:SECTOR] = boot
    flash[esp8266_boot.USER1:esp8266_boot.USER1 + len(app)] = app
    dispatch = identity.dispatch(ctx)
    wifi = ctx.wifi(why=["Sonoff's firmware, put back, joins your Wi-Fi with it."])
    sectors = esp8266_identity.stores_of(found, esp8266_stores.key_in(app), wifi, dispatch, account_key)
    for at, sector in sectors.items():
        flash[at:at + SECTOR] = sector
    flash[esp8266_seal.AT:esp8266_seal.AT + SECTOR] = esp8266_seal.sealed(chip, flash_id)
    init = public_copies.sdk_file("esp_init_data_default_v08.bin")
    flash[layout.init_data:layout.init_data + len(init)] = init
    flash[layout.params[0]:layout.params[0] + 8] = esp8266_boot.normal(bytes([0xFC, 0xE7]) + bytes(6), user2=False)
    flash[layout.flag] = 0
    if esp8266_identity.from_stores(bytes(flash), app) != found or seal_refusal(bytes(flash), chip, flash_id):
        raise NothingWritten("Sonoff's firmware as it was put together does not read back as the device's identity "
                             "and chip, so it is not written. Nothing more has been written: the device stays on "
                             "the installer")
    return bytes(flash)
