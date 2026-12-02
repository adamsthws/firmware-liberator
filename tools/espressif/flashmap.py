"""What a whole-flash dump of an Espressif device holds, read from the dump itself:
which chip it is for, where its partition table says things are, and how to
read the MAC from its eFuses. No device's layout is assumed.
"""

from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass

TABLE_AT = 0x8000
# Where a bootloader and its apps read the table is set when they are built
# (CONFIG_PARTITION_TABLE_OFFSET): ESP-IDF's 0x8000, or 0xC000 in the BASICR4's.
TABLE_OFFSETS = (TABLE_AT, 0xC000)
TABLE_SIZE = 0x1000
ENTRY_SIZE = 32
ENTRY_MAGIC = b"\xaa\x50"
IMAGE_MAGIC = 0xE9
CHIP_ID_AT = 12  # in an ESP image's header

# ESP-IDF's chip ids, and where each chip's ROM looks for the bootloader.
CHIP_IDS = {0: "esp32", 5: "esp32c3"}
BOOTLOADER_AT = {"esp32": 0x1000, "esp32c3": 0x0}
TYPE_APP = 0
TYPE_DATA = 1
SUBTYPE_NVS = 2
NVS_LABEL = "nvs"  # ESP-IDF's default settings partition (NVS_DEFAULT_PART_NAME)

# The eFuse files QEMU reads. An ESP32-C3's are the read registers from
# EFUSE_RD_WR_DIS on, 1024 bytes as kept here; a classic ESP32's are its four
# blocks' read registers, 31 words.
ESP32_EFUSE_SIZE = 124
ESP32C3_EFUSE_SIZE = 1024


@dataclass(frozen=True)
class Partition:
    label: str
    type: int
    subtype: int
    offset: int
    size: int
    # The entry's last word: bit 0 encrypted, bit 1 read-only (ESP-IDF's
    # PART_FLAG_*). The BASICR4's esp_secure_cert has 1; a table rebuilt
    # without it is not the device's (layouts.Seen).
    flags: int = 0


def table_at(flash: bytes) -> int:
    """Where the dump's partition table is, of the places one is built to be."""
    for at in TABLE_OFFSETS:
        if flash[at:at + len(ENTRY_MAGIC)] == ENTRY_MAGIC:
            return at
    raise ValueError("no partition table at 0x8000 or 0xC000: an encrypted dump, or not a whole flash")


def table_sector(flash: bytes) -> bytes:
    """The partition table's whole sector, as the device holds it: all of it,
    flags, MD5 record and padding too, which a list of its entries leaves out."""
    at = table_at(flash)
    return flash[at:at + TABLE_SIZE]


def table_sha256(sector: bytes) -> str:
    """What a table is known by: the SHA-256 of its whole sector, as a layout
    pins it (layouts.Layout.table_sha256), a readout's manifest gives it and a
    run's report gives a table refused."""
    return hashlib.sha256(sector).hexdigest()


def partitions(flash: bytes) -> list[Partition]:
    """The partition table's entries, in the order it lists them."""
    found = []
    start = table_at(flash)
    for at in range(start, start + TABLE_SIZE, ENTRY_SIZE):
        entry = flash[at:at + ENTRY_SIZE]
        if entry[:2] != ENTRY_MAGIC:
            break
        offset, size = struct.unpack_from("<II", entry, 4)
        flags = struct.unpack_from("<I", entry, 28)[0]
        found.append(Partition(entry[12:28].split(b"\0", 1)[0].decode("ascii"), entry[2], entry[3], offset, size,
                               flags))
    return found


def nvs_partitions(flash: bytes) -> list[Partition]:
    """Every NVS partition: a table may have more than the settings' (the
    BASICR4's has nvs_matter, nvs_matter_bkp and fctry before and after it)."""
    return [partition for partition in partitions(flash)
            if partition.type == TYPE_DATA and partition.subtype == SUBTYPE_NVS]


def nvs(flash: bytes) -> Partition:
    """The NVS partition the stock firmware keeps its settings in: the one
    labelled "nvs", which ESP-IDF's nvs_flash_init opens, or else the first."""
    found = nvs_partitions(flash)
    if not found:
        raise ValueError("the partition table has no NVS partition")
    return next((partition for partition in found if partition.label == NVS_LABEL), found[0])


def app_slots(flash: bytes) -> list[Partition]:
    """The app partitions."""
    return [partition for partition in partitions(flash) if partition.type == TYPE_APP]


def chip_of(flash: bytes) -> str:
    """The chip a dump is for, by its bootloader's header: "esp32" or "esp32c3"."""
    for chip, at in sorted(BOOTLOADER_AT.items(), key=lambda item: item[1]):
        if flash[at:at + 1] == bytes([IMAGE_MAGIC]):
            found = CHIP_IDS.get(struct.unpack_from("<H", flash, at + CHIP_ID_AT)[0])
            if found != chip:
                raise ValueError(f"the bootloader at 0x{at:x} is not one for {chip}")
            return chip
    raise ValueError("no bootloader at 0x0 or 0x1000: an encrypted dump, or not a whole flash")


def crc8(data: bytes) -> int:
    """The CRC a classic ESP32 keeps its MAC with (espefuse's calc_crc)."""
    crc = 0
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0x8C if crc & 1 else crc >> 1
    return crc


def esp32_efuse(mac: str) -> bytes:
    """A classic ESP32's eFuse file with this MAC and nothing else in it."""
    raw = bytes.fromhex(mac.replace(":", ""))
    efuse = bytearray(ESP32_EFUSE_SIZE)
    # BLOCK0's words 1 and 2: the MAC's last four bytes, first byte highest,
    # then its first two and their CRC.
    efuse[4:8] = raw[:1:-1]
    efuse[8:10] = raw[1::-1]
    efuse[10] = crc8(raw)
    return bytes(efuse)


def min_chip_revision(flash: bytes, slot: Partition) -> int:
    """The lowest chip revision the app in a slot says it runs on: its header's byte 14."""
    return flash[slot.offset + 14]


def esp32c3_efuse(mac: str, revision: int = 0) -> bytes:
    """An ESP32-C3's eFuse file with this MAC and chip revision, and the ADC
    calibration every chip leaves Espressif with."""
    efuse = bytearray(ESP32C3_EFUSE_SIZE)
    efuse[0x18:0x1E] = bytes.fromhex(mac.replace(":", ""))[::-1]
    # EFUSE_RD_MAC_SPI_SYS_3's WAFER_VERSION, bits 18 to 20.
    efuse[0x24:0x28] = struct.pack("<I", (revision & 7) << 18)
    # Block 2's BLK_VERSION_MAJOR (EFUSE_RD_SYS_PART1_DATA4, bits 0 and 1) 1: "with
    # calibration". Its ADC fields left 0 are mid-range ones (init code 1000, 2000
    # at the calibration voltage): without any, esp_adc_cal reads every input as
    # 0 mV, and the BASICR4's firmware takes its thermistor to be overheating.
    efuse[0x40:0x44] = struct.pack("<I", 1)
    return bytes(efuse)


# Where an ESP32-C3's base MAC sits in its eFuse file's read registers, last byte first.
ESP32C3_MAC_AT = slice(0x18, 0x1E)


def efuse_with_mac(efuse: bytes, mac: str) -> bytes:
    """`efuse` with `mac` in place of its own, all else as it was: on a
    classic ESP32 its CRC too (esp32_efuse), which the chip checks it by; an
    ESP32-C3's read registers keep none beside it (its coding is over the
    raw bits burnt, not the registers read)."""
    data = bytearray(efuse)
    if len(efuse) == ESP32_EFUSE_SIZE:
        data[4:11] = esp32_efuse(mac)[4:11]
    else:
        data[ESP32C3_MAC_AT] = bytes.fromhex(mac.replace(":", ""))[::-1]
    return bytes(data)


def mac_of_efuse(efuse: bytes) -> str:
    """The device's MAC from its eFuse file, whichever chip's it is."""
    if len(efuse) == ESP32_EFUSE_SIZE:
        raw = efuse[4:8][::-1]
        raw = efuse[8:10][::-1] + raw
    else:
        raw = efuse[0x18:0x1E][::-1]
    return ":".join(f"{byte:02x}" for byte in raw)
