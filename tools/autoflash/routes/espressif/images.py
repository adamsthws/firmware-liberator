"""The ESPHome images an Espressif device is given, as firmware.json pins them:
this project's own ESPHome for each kind, its bootloader, and Sonoff's
partition tables.

The run installs a pre-built ESPHome (artifacts/esphome-sonoff-s60-imprintable-*.bin,
from devices/sonoff-s60/esphome.yaml) rather than asking anyone to build one: building it
takes gigabytes of tools and minutes of compiling. Like the helper's image,
it holds placeholders instead of a Wi-Fi name and password, and the device's own
Wi-Fi is written into them in memory (imprint.py) - so the image on disk never
holds it, and the device joins the home network by itself when it starts.
A Beken device's images are routes/beken/images.py's; the device once it runs
ESPHome, whatever its family, is tools/autoflash/esphome.py's.
"""

from __future__ import annotations

import hashlib
import json
import struct
from pathlib import Path
from typing import TYPE_CHECKING

from tools.autoflash import imprint, kinds, motor, output, plans
from tools.autoflash.errors import Abort
from tools.autoflash.runs import ROOT
from tools.espressif import app_desc, chips, esp8266_image, layouts

if TYPE_CHECKING:
    from tools.autoflash.context import Context

# What each is, as firmware.json pins it: tools/repo/update_firmware.py writes it,
# docs/updating-firmware.md says when.
FIRMWARE = json.loads((ROOT / "artifacts" / "firmware.json").read_text(encoding="utf-8"))
# By chip (what its devices share) and by kind (each one's own), as Beken's are.
PINS = FIRMWARE["espressif"]
# The published image, the ESPHome made for the Sonoff S60 (kinds.SONOFF_S60),
# pinned: a changed file is refused, never used unseen.
IMAGE = ROOT / PINS[kinds.SONOFF_S60.key]["esphome"]["file"]
IMAGE_SHA256 = PINS[kinds.SONOFF_S60.key]["esphome"]["sha256"]
IMAGE_SIZE = PINS[kinds.SONOFF_S60.key]["esphome"]["size"]
# ESPHome's bootloader, from the same build, put in place of Sonoff's: Sonoff's
# (ESP-IDF 4.4) starts ESPHome but cannot roll back an update that fails to
# start ("Bootloader too old for OTA rollback").  It is all that sits before
# the partition table at 0x8000, and the one part the device cannot start without.
# It is replaced only when that is the point: a power cut in the second it
# takes to write leaves a device that has to be opened.
BOOTLOADER = chips.ESP32C3.file("bootloader")
BOOTLOADER_SHA256 = chips.ESP32C3.pin("bootloader")["sha256"]
BOOTLOADER_SIZE = chips.ESP32C3.pin("bootloader")["size"]
BOOTLOADER_ROOM = 0x8000
# Sonoff's app slots, which the run leaves as they are: ESPHome goes into ota_0.
SLOT_ADDRESS = 0x20000
SLOT_SIZE = 0x1F0000
# Testing only (run --simulate-bad-image STEP[:N]), as a Beken device's
# (routes/beken/images.py): the step whose image is sent spoilt, the first N
# times a run sends it (once, without N) - one byte in its middle changed, so
# the device takes it whole but refuses it, its own check of the image failing.
# I1 asks, for ESPHome, whose every block the helper checks against its hash as
# it arrives; and a readout, for its reader ("readout"), which Sonoff's updater
# checks. An ESP8266's steps ask too (routes/esp8266/): W1, I1 and R1 for the
# installer's writes, and B2, whose files are served spoilt while the update
# names the good files' SHA-256.
SPOIL_STEP: str | None = None
SPOIL_TIMES = 1


class ImageError(ValueError):
    pass


def spoil_now(ctx: Context, step: str) -> bool:
    """Whether `step` sends its image spoilt this time: where a test asked for
    that step's (SPOIL_STEP) and this run has sent it spoilt fewer than
    SPOIL_TIMES times. Counted as it says yes."""
    if step != SPOIL_STEP:
        return False
    spoilt_so_far = int(ctx.state.data.get("captures", {}).get(f"{step}.spoilt") or 0)
    if spoilt_so_far >= SPOIL_TIMES:
        return False
    ctx.state.capture(f"{step}.spoilt", spoilt_so_far + 1)
    output.say(f"    The image is spoilt, as asked (--simulate-bad-image {step}): the device will refuse it.")
    return True


def spoilt(image: bytes) -> bytes:
    """`image` with one byte in its middle changed."""
    changed = bytearray(image)
    changed[len(image) // 2] ^= 0xFF
    return bytes(changed)


def as_sent(ctx: Context, step: str, image: bytes) -> bytes:
    """`image` as `step` sends it: spoilt where spoil_now says so."""
    return spoilt(image) if spoil_now(ctx, step) else image


def check_app(image: bytes, label: str, chip: chips.Chip = chips.ESP32C3) -> None:
    """Refuse anything but an app for the device's chip that fits Sonoff's slot:
    on an ESP8266, check_eboot_then_app's."""
    if chip is chips.ESP8266:
        check_eboot_then_app(image, label)
        return
    if len(image) > SLOT_SIZE:
        raise ImageError(f"{label} is {len(image):,} bytes; the device's app slot holds {SLOT_SIZE:,}")
    if len(image) < 64 or image[0] != 0xE9:
        raise ImageError(f"{label} is not an ESP32 firmware image")
    if struct.unpack_from("<H", image, 12)[0] != chip.chip_id:
        raise ImageError(f"{label} is not built for the device's {chip.label}")
    # An app starts with its app description; a factory image, with the bootloader.
    if not app_desc.has_magic(image):
        raise ImageError(
            f"{label} is not an app image: use firmware.ota.bin, not firmware.factory.bin"
        )
    try:
        report = imprint.parse_esp_image(image)
    except ValueError as exc:
        raise ImageError(f"{label} is not a valid firmware image: {exc}") from exc
    if not report["checksum_valid"] or report["sha256_valid"] is False:
        raise ImageError(f"{label} fails its own integrity check")


def check_eboot_then_app(image: bytes, label: str) -> None:
    """Refuse anything but an ESP8266's ESPHome as it is written raw: eboot's
    sector, then the app (plans.eboot_then_app), both the ESP8266's and the
    app's checksum and CRC intact (esp8266_image). Arduino's app has no
    ESP-IDF app description to look for, and no slot: where it must end, in
    front of the installer's high link, is the route's to check, from the
    installer's build (routes/esp8266/)."""
    try:
        plans.eboot_then_app(label, image)
    except plans.PlanError as exc:
        raise ImageError(str(exc)) from exc
    if not esp8266_image.intact(image):
        raise ImageError(f"{label} fails its own integrity check")


def image_pin(kind: kinds.Kind, motor: bool = False) -> dict:
    """What firmware.json pins for `kind`'s ESPHome: with `motor`, the build
    for a device that drives a motor (kinds.MOTOR_ESPHOME)."""
    try:
        return PINS[kind.key][kinds.MOTOR_ESPHOME if motor else "esphome"]
    except KeyError:
        raise ImageError(f"no ESPHome {'for a motor ' if motor else ''}is published for the {kind.name}") from None


def image_file(kind: kinds.Kind, motor: bool = False) -> Path:
    return ROOT / image_pin(kind, motor)["file"]


def chip_of(kind: kinds.Kind) -> chips.Chip:
    return chips.of(kind.chip)


def published_image(kind: kinds.Kind = kinds.SONOFF_S60, motor: bool = False) -> bytes:
    """The pinned image, its placeholders untouched: with `motor`, the motor's."""
    pin = image_pin(kind, motor)
    path = IMAGE if kind is kinds.SONOFF_S60 else ROOT / pin["file"]
    image = path.read_bytes()
    size, digest = (IMAGE_SIZE, IMAGE_SHA256) if kind is kinds.SONOFF_S60 else (pin["size"], pin["sha256"])
    if len(image) != size or hashlib.sha256(image).hexdigest() != digest:
        raise ImageError(f"{path.name} differs from the pinned file")
    check_app(image, path.name, chip_of(kind))
    if not imprint.has_placeholders(image):
        raise ImageError(f"{path.name} has no untouched Wi-Fi placeholders")
    return image


def bootloader_file(chip: chips.Chip = chips.ESP32C3) -> tuple[Path, int, str]:
    """The pinned bootloader for `chip`: its file, size and hash."""
    if chip is chips.ESP32C3:
        return BOOTLOADER, BOOTLOADER_SIZE, BOOTLOADER_SHA256
    pin = chip.pin("bootloader")
    return ROOT / pin["file"], pin["size"], pin["sha256"]


# The bootloaders this tool published for each chip before the one it pins
# (firmware.json's), oldest first, each (SHA-256, size): with the pinned one
# last, the order an update goes by (bootloader_newer). Each release so far
# has published the same one, so there are none before it yet; one built anew
# (update_firmware.py esphome --new-bootloader) puts the one it replaces here.
EARLIER_BOOTLOADERS: dict[str, tuple[tuple[str, int], ...]] = {"esp32c3": (), "esp32": ()}


def bootloaders(chip: chips.Chip) -> list[tuple[str, int]]:
    """Every bootloader this tool published for `chip`, oldest first, the
    pinned one last: (SHA-256, size)."""
    _, size, digest = bootloader_file(chip)
    return [*EARLIER_BOOTLOADERS[chip.key], (digest, size)]


def bootloader_newer(chip: chips.Chip, found: str | None) -> bool:
    """Whether the pinned bootloader is newer than the one the device has,
    by its SHA-256 (`found`): one this tool published before it. One it never
    published - Sonoff's own, or another tool's - is not older by this, nor
    is one not known (None): nothing says what it is, and a bootloader that
    starts the firmware is kept rather than written for an update, its one
    write no order makes safe."""
    return found in [digest for digest, _ in bootloaders(chip)[:-1]]


def published_bootloader(chip: chips.Chip = chips.ESP32C3) -> bytes:
    """The pinned bootloader, checked to be one for this device."""
    path, size, digest = bootloader_file(chip)
    bootloader = path.read_bytes()
    if len(bootloader) != size or hashlib.sha256(bootloader).hexdigest() != digest:
        raise ImageError(f"{path.name} differs from the pinned file")
    if len(bootloader) > BOOTLOADER_ROOM - chip.bootloader_at or bootloader[0] != 0xE9:
        raise ImageError(f"{path.name} is not an ESP32 bootloader that fits before 0x8000")
    if struct.unpack_from("<H", bootloader, 12)[0] != chip.chip_id:
        raise ImageError(f"{path.name} is not built for the device's {chip.label}")
    report = imprint.parse_esp_image(bootloader)
    if not report["checksum_valid"] or report["sha256_valid"] is not True:
        raise ImageError(f"{path.name} fails its own integrity check")
    return bootloader


def layout_of(kind: kinds.Kind) -> layouts.Layout:
    return layouts.of(kind.layout)


def sonoff_table(kind: kinds.Kind = kinds.SONOFF_S60) -> bytes:
    layout = layout_of(kind)
    table = layout.table
    if hashlib.sha256(table).hexdigest() != layout.table_sha256:
        raise ImageError(f"{layout.table_file} is not Sonoff's partition table")
    return table


def image_for(ssid: str, password: str, own: Path | None = None, kind: kinds.Kind = kinds.SONOFF_S60,
              motor: bool = False) -> bytes:
    """The image to install: the published one with this Wi-Fi written in -
    with `motor`, the one for a device that drives a motor (tools/autoflash/motor.py)
    - or one built by hand (--esphome PATH), imprinted too if it has placeholders."""
    if own is None:
        return imprint.imprint(published_image(kind, motor), ssid, password)
    image = own.read_bytes()
    check_app(image, own.name, chip_of(kind))
    if imprint.has_placeholders(image):
        return imprint.imprint(image, ssid, password)
    return image  # built with its own Wi-Fi


def esphome_image(ctx: Context, ssid: str, password: str, own: bool = True) -> bytes:
    """The ESPHome the run installs, this Wi-Fi written in: the person's own
    (--esphome), unless not `own`, as for an update; else the one this
    project publishes for the device - the motor's, where it drives one
    (motor.drives)."""
    try:
        return image_for(ssid, password, own=ctx.esphome_firmware if own else None,
                                kind=kinds.of_run(ctx.state), motor=motor.drives(ctx))
    except (ImageError, imprint.ImprintError, OSError) as exc:
        raise Abort(f"the ESPHome image cannot be used: {exc}") from exc
