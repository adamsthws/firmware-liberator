#!/usr/bin/env python3
"""A device for the emulator from a public dump of a stock one, for the kinds of
device no one here owns.

    python tools/espressif/emulator/public_dump.py KIND
    python tools/espressif/emulator/public_dump.py --motor [COPY] KIND
    python tools/espressif/emulator/public_dump.py --copy COPY KIND
    python tools/espressif/emulator/public_dump.py --remove [--copy COPY] KIND

--copy makes another test copy of the kind (COPIES), beside the first, under
a MAC of its own: ota0, an S60 whose Sonoff firmware runs from ota_0; or one
that drives a motor. --motor makes, for a kind with a motor mode, the copy set
up to drive a motor (MOTOR_COPIES); --motor COPY another of them: calibrated,
its motor's travel timed, its outputs reversed and its wall switches hold to
run and swapped; one-button, each wall switch one push-button.

The dump is fetched from where it is published, checked against its hash and
filed as a test copy's backup (copy_device.py), under a MAC made up for the kind:
emu.sh --device MAC runs it. Nothing of it reaches this repository, and no image
holds it (CONTRIBUTING.md).

A public dump is of someone's real device, and some hold its eWeLink identity: it
is replaced with a made-up one on the way in, so that no run can ever speak as
that device, whatever it reaches.
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import os
import shutil
import struct
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from tools.autoflash import kinds, plans, records  # noqa: E402
from tools.espressif import ais_records, build_vendor_ota, dump_stock_flash, flashmap, nvs_image  # noqa: E402
from tools.espressif.emulator import appimage, copy_device, rewrite_nvs  # noqa: E402
from tools.espressif.inspect_stock_nvs import parse  # noqa: E402

COMMIT = "4d3556605da2ce101382a01b6fb7d84e68c3df2a"
FLASH_DUMPS = f"https://raw.githubusercontent.com/openshwprojects/FlashDumps/{COMMIT}/IoT/ESP32"
OTA_FIRMWARE = f"https://raw.githubusercontent.com/openshwprojects/FlashDumps/{COMMIT}/IoT/zOTAz/eWeLink"
CACHE = records.CAPTURES / "emulation" / "public-dumps"
FLASH_SIZE = 0x400000


@dataclass(frozen=True)
class Dump:
    """A public whole-flash dump, and the number its made-up identity is made from."""
    file: str
    sha256: str
    number: int
    runs_from: int | None = None  # the app slot its running firmware is moved to (running_from), if any
    runs_in: int = 0   # the app slot the dump's own boot selection starts Sonoff's firmware from

    @property
    def url(self) -> str:
        return f"{FLASH_DUMPS}/{self.file}"

    @property
    def sonoff_slot(self) -> int:
        """The app slot the test copy starts Sonoff's firmware from (sonoff_slot):
        what the fault suite lists by before the copy is made (helper_moves)."""
        return self.runs_in if self.runs_from is None else self.runs_from

    @property
    def mac(self) -> str:
        return f"12:34:56:e3:2d:{self.number:02x}"  # locally administered, so nobody's

    @property
    def deviceid(self) -> str:
        return f"10000e32{self.number:02x}"  # as long as a real one

    @property
    def apikey(self) -> str:
        return f"00000000-0000-4000-8000-0000000e32{self.number:02x}"  # in a real one's shape


DUMPS = {
    "sonoff-pow-elite": Dump("Sonoff-Powr316D.bin",
                             "d31118361c0bfdece510eed23ae4fa7ad5ebad2e7b76204d9a7bc09a66f9187e", 1),
    "sonoff-th-elite": Dump("Sonoff-THR320D.bin",
                            "538d8e6244388abe6f758e821a2c58ccdfe3a30badd248f1c64b72c23d6cdf6d", 2),
    "sonoff-powct": Dump("Sonoff-POWCT-20250518.bin",
                         "295cd9b7791d6a088216bfafc03d63bbb4622df5e68d2f26f499ed64161b3625", 3),
    "sonoff-nspanel": Dump("Sonoff-NSPanel.bin",
                           "a047dcdb5fac92d10d956cd09b0100df4aae82ef61b5df9bf71aed7270c89596", 4),
    # An S60TPG's: its test copy is the one the fault suite and the S60's
    # check run on, and its flash the donor of the ESP32-C3 updates below.
    "sonoff-s60": Dump("Sonoff_S60TPG_UK_Plug_ESP32-C3_SM-049_1.2.0.bin",
                       "a638d7251c20a20ff14cf0eef9be3058bedd26ed80e260d7d0107d6b2599dff4", 0xF0, runs_in=1),
}


def fetched(dump: "Dump | Update") -> bytes:
    """The file, once fetched into CACHE, checked against its hash."""
    path = CACHE / dump.file
    data = path.read_bytes() if path.is_file() else b""
    if hashlib.sha256(data).hexdigest() != dump.sha256:
        with urllib.request.urlopen(urllib.parse.quote(dump.url, safe=":/"), timeout=120) as reply:
            data = reply.read()
        if hashlib.sha256(data).hexdigest() != dump.sha256:
            raise SystemExit(f"{dump.url} is not the file pinned here (its hash differs)")
        CACHE.mkdir(parents=True, exist_ok=True, mode=0o700)
        path.write_bytes(data)
    return data


@dataclass(frozen=True)
class Table:
    """A device's own partition table: where its firmware reads it, and its
    entries (label, type, subtype, offset, size, flags)."""
    at: int
    partitions: tuple[tuple[str, int, int, int, int, int], ...]
    # Made-up contents (label, bytes) for a partition of its own the donor
    # lacks, where it is otherwise left erased.
    made_up: tuple[tuple[str, bytes], ...] = ()

    def sector(self) -> bytes:
        """The table's flash sector, as ESP-IDF's gen_esp32part lays one out: its
        entries, the MD5 record after them, the rest erased."""
        entries = b"".join(flashmap.ENTRY_MAGIC + bytes([kind, subtype]) + struct.pack("<II", offset, size)
                           + label.encode().ljust(16, b"\0") + struct.pack("<I", flags)
                           for label, kind, subtype, offset, size, flags in self.partitions)
        return (entries + b"\xeb\xeb" + b"\xff" * 14 + hashlib.md5(entries).digest()).ljust(
            flashmap.TABLE_SIZE, b"\xff")


# A real BASICR4's, byte for byte: its entries make again the sector read from
# one (artifacts/sonoff-basicr4-partition-table.bin), which update_firmware.py
# holds this to, never the other way round. Its Sonoff settings in nvs, the
# NVS partitions for Matter and fctry before and after it empty,
# esp_secure_cert blank and flagged encrypted (flags 1), which ESP-IDF ignores
# with flash encryption off, as it is on these.
# The MINIR4's, read from real ones, is the S60's; here it runs on its donor's.
# Its fctry, the Matter SDK's factory data, holds made-up values here, for
# going back to Sonoff's firmware to be seen to put it back as it was: another
# BASICR4 may have data there, and Tasmota's filesystem covers it.
BASICR4_FCTRY = nvs_image.build((
    nvs_image.Item("chip-factory", "serial-num", "string", b"MADE-UP-0001"),
    nvs_image.Item("chip-factory", "dac-cert", "blob", bytes(range(256)) * 2),
), 0x6000)
BASICR4_TABLE = Table(0xC000, (
    ("esp_secure_cert", 0x3F, 0x06, 0xD000, 0x2000, 1),
    ("nvs_matter", 1, 2, 0x10000, 0x6000, 0),
    ("nvs_matter_bkp", 1, 2, 0x16000, 0x6000, 0),
    ("nvs", 1, 2, 0x1C000, 0x10000, 0),
    ("otadata", 1, 0, 0x2C000, 0x2000, 0),
    ("phy_init", 1, 1, 0x2E000, 0x1000, 0),
    ("ota_0", 0, 0x10, 0x30000, 0x1E0000, 0),
    ("ota_1", 0, 0x11, 0x210000, 0x1E0000, 0),
    ("fctry", 1, 2, 0x3F0000, 0x6000, 0),
), made_up=(("fctry", BASICR4_FCTRY),))


@dataclass(frozen=True)
class Update:
    """eWeLink's public firmware update for a device no whole dump of which is
    published: run on a stock device of the same chip's flash in place of that
    one's firmware. It tests the firmware, not the device's real layout, which is
    why a real one with another stops before anything is written over Sonoff's."""
    file: str
    sha256: str
    number: int
    donor: str         # the key in DUMPS of the flash it goes on
    stock_model: str   # what its firmware calls itself, read from it
    uiid: int = 0      # eWeLink's number for its kind, where it differs from the donor's or its firmware checks it
    settings: str = ""  # Sonoff's user settings (user_usual) for it, where the donor's are not its own
    table: "Table | None" = None  # its own partition table, where it differs from the donor's
    ais_sdk: bool = False  # its firmware is Sonoff's ais SDK, which keeps its own records (ais_rows)

    @property
    def url(self) -> str:
        return f"{OTA_FIRMWARE}/{self.file}"

    mac = Dump.mac
    deviceid = Dump.deviceid
    apikey = Dump.apikey
    sonoff_slot = 0   # with_update puts its firmware in the first slot, the selection cleared


# A POW Elite on Sonoff's 1.2.0: eWeLink's update for it run on the public
# dump's own flash, its 1.0.0 settings kept, as Sonoff's own update leaves
# them. A real POWR316D's readout ran the same app, byte for byte. It is the
# POW Elite's copy "1.2.0" (COPIES), and the POW Elite 20A's and POWR316's own,
# as the three share the firmware (the POWR316 by its stock model): on the
# 20A's board GPIO21 is held low and GPIO23 left high (board.HELD_LOW), and
# Sonoff's firmware drives the latching relay; the POWR316's holds both low,
# as the 16A's (devices/sonoff-pow-elite/README.md). What it does not show is
# a real POWR320D's or POWR316's partition table, bootloader or factory data:
# none has been read.
POW_ELITE_1_2_0 = Update("SONOFF_POWR316D_(FWSW-E32POWP-POWPRO-ESP32D0WDV3)_ESP32_v1.2.0_user1.bin",
                         "90a4d06b8bc59e1127bdeaefaf089323aecc426fc8f8406d9cb307abf1240946", 14,
                         "sonoff-pow-elite", "SN-ESP32D0-POWR3-01", 190)

# eWeLink's 1.3.0 for the TH Elites and the TH Origin 16A on the THR320D's
# public dump (1.0.2), its settings kept: the TH Elite 16A's copy, and the TH
# Origin 16A's under a number of its own. The firmware drives every model's
# relay alike, with no pin read to tell them apart, so each one's board is the
# THR320D's (devices/sonoff-th-elite/README.md). What it does not show is a
# real THR316D's or THR316's partition table, bootloader or factory data: none
# has been read.
TH_ELITE_1_3_0 = Update("SONOFF_THR320D_(FWSW-E32THR3-THR3-ESP32D0WDV3)_ESP32_v1.3.0_user1.bin",
                        "ec8251c25abe772518acbe8fe7d72b9a73398a0e409c621b7336dfd5afde2d2f", 16,
                        "sonoff-th-elite", "SN-ESP32D0-THR3-01")

UPDATES = {
    # Built with the S60 bootloader's ESP-IDF (v4.4.2-dirty), but for a table at
    # 0xC000 (its load_partitions maps sector 0 and adds 0xC000): the S60's
    # flash is laid out on a real BASICR4's table. Its uiid is
    # SonoffLAN's (DEVICES.md), which has the S60's as the S60's settings do; the
    # MINIR4's, below, is the same.
    "sonoff-basicr4": Update("SONOFF_BASICR4_(FWSW-E32R4-BASICR4-ESP32C3)_ESP32-C3_v1.1.0_user1.bin",
                             "cd4bbf2b08d9918a920d81c3ed2cef6e546673fd2c280106fd6852528866ac4a", 5,
                             "sonoff-s60", "SN-ESP32C3-BASICR4-01", 138, table=BASICR4_TABLE, ais_sdk=True),
    "sonoff-minir4": Update("SONOFF_MINIR4_(FWSW-E32R4-MINIR4-ESP32D0WDR2V3)_ESP32_v1.2.0_user1.bin",
                            "c881ddd667bc9d8c6905acf30051a1f2e4270c4be2dcfcfa39a5bfdd137c6ec0", 6,
                            "sonoff-pow-elite", "SN-ESP32D0-MINIR4-01", 138, ais_sdk=True),
    # The DualR3's firmware keeps its work mode as deviceMode in user_usual (1
    # its two relays, 2 a motor) and, finding none, starts as a motor,
    # refusing every switch. Its own settings in relay mode, as a DualR3 out of
    # the box is taken to be, in place of the TH Elite's; the firmware writes the
    # rest of its defaults itself. uiid 126 is eWeLink's DualR3.
    # docs/espressif-research.md#the-dual-r3s-work-mode
    "sonoff-dualr3": Update("SONOFF_DUALR3-Family_(FWSWES-E32DR3-DUALR3-ESP32D0WDV3)_ESP32_v1.6.1_user1.bin",
                            "4f14b1298061ee6669fd5fcbfa89baf6c2ef3daafa8c575736f38088179240b2", 7,
                            "sonoff-th-elite", "E32-2SW-P0", 126, '{"init":"true","deviceMode":1}'),
    **{f"sonoff-m5-{gang}c": Update("SONOFF_M5-1C-3C_(FWSWES-E32T5-T5-ESP32D0WDV3)_ESP32_v1.3.0_user1.bin",
                                    "f149baf000eb226c27babd1ea2a4bef6bcc3ca2973d9c57063106730112f4e6b", 7 + gang,
                                    "sonoff-pow-elite", "ESP32D0-MSW-T5", 159 + gang)
       for gang in (1, 2, 3)},
    "sonoff-pow-elite-20a": dataclasses.replace(POW_ELITE_1_2_0, number=15),
    "sonoff-powr316": dataclasses.replace(POW_ELITE_1_2_0, number=17),
    "sonoff-th-elite-16a": TH_ELITE_1_3_0,
    "sonoff-thr316": dataclasses.replace(TH_ELITE_1_3_0, number=18),
}


# Test copies of each kind with a motor mode (kinds.Kind.motor_mode), beside
# the one in relay mode, which tools/repo/emulator_check.py --motor [COPY]
# converts: "motor" set up as Sonoff's app sets a motor (deviceMode 2), not yet
# calibrated, its wall switches as its firmware starts them (push-buttons);
# "calibrated" as its firmware keeps one it timed at 8 s each way
# (calibrate_time, in ms, as seen in the emulator), its outputs reversed in the
# app (motorDriverReverse), its wall switches hold to run (motorSwMode 3) and
# swapped (motorKeyReverse); "one-button" with each wall switch one
# push-button (motorSwMode 1).
MOTOR_COPIES = {"sonoff-dualr3": {
    "motor": dataclasses.replace(UPDATES["sonoff-dualr3"], number=11, settings='{"init":"true","deviceMode":2}'),
    "calibrated": dataclasses.replace(
        UPDATES["sonoff-dualr3"], number=12,
        settings='{"init":"true","deviceMode":2,"motorCalibrate":true,"calibrate_time":8000,'
                 '"motorDriverReverse":true,"motorSwMode":3,"motorKeyReverse":true}'),
    "one-button": dataclasses.replace(UPDATES["sonoff-dualr3"], number=13,
                                      settings='{"init":"true","deviceMode":2,"motorSwMode":1}'),
}}

# Every test copy of a kind beside its first, each under a MAC of its own, which
# recipe(key, copy) and --copy COPY make: the motor copies, and "ota0", an S60
# whose Sonoff firmware runs from ota_0, where the dump's runs from ota_1, so
# the installer goes into ota_1 and never moves out of Sonoff's slot. The
# dump's ota_0 holds an earlier release, which verifies and starts; but its
# settings were written by the later one, in ota_1, so the two swap slots
# (running_from): the copy differs from the first only in where each app is,
# the other release kept in the other slot as on an updated device, and C2's
# update writes the installer over it before the tool reads a backup.
# "1.2.0", a POW Elite on Sonoff's 1.2.0 (POW_ELITE_1_2_0). "1.0.2", a TH
# Origin 16A on the firmware the THR320D's dump holds, the earlier one published.
COPIES = {**MOTOR_COPIES, "sonoff-s60": {"ota0": dataclasses.replace(DUMPS["sonoff-s60"], number=0xF1, runs_from=0)},
          "sonoff-pow-elite": {"1.2.0": POW_ELITE_1_2_0},
          "sonoff-thr316": {"1.0.2": dataclasses.replace(DUMPS["sonoff-th-elite"], number=19)}}


def identities(frame: dict, dump: Dump) -> dict[bytes, bytes]:
    """What of the device's own eWeLink identity to replace, and with what. The
    two keys are often one value, which then stays one."""
    new = {frame["deviceid"].encode(): dump.deviceid.encode(), frame["apikey"].encode(): dump.apikey.encode()}
    if frame.get("encrypt_key"):
        new.setdefault(frame["encrypt_key"].encode(), dump.apikey.replace("-4000-", "-4001-").encode())
    return new


# Of a donor's settings, what is not its own alone.
KEPT_SPACES = {"frame_params", "nvs.net80211", "phy", "misc", "data_backups", "user_usual", "user_unusual"}
# Of those, what a device on Sonoff's ais SDK does not have: a real MINIR4's
# NVS held no Wi-Fi in ESP-IDF's nvs.net80211, only in its pair record
# (ais_rows). Kept, the donor's network there let the installer join without
# reading the pair record, which hid that it could not.
AIS_KEPT_SPACES = KEPT_SPACES - {"nvs.net80211"}

def factory_record(update: Update) -> bytes:
    """The record a device of `update`'s kind would have been given at the
    factory (tools/espressif/ais_records.py), with the test copy's made-up
    identity."""
    octets = bytes.fromhex(update.mac.replace(":", ""))
    softap = octets[:5] + bytes([(octets[5] + 1) & 0xFF])  # ESP-IDF's softAP MAC: the base + 1
    return ais_records.factory_record({
        "chip_mac": octets.hex().upper(), "device_model": update.stock_model, "deviceid": update.deviceid,
        "factory_apikey": update.apikey, "sta_mac": ":".join(f"{b:02X}" for b in octets),
        "sap_mac": ":".join(f"{b:02X}" for b in softap)}, update.uiid)


# A paired device's home network, made up: rewrite_nvs points it at the emulator's.
HOME_WIFI = ("home-wifi", "made-up-password")


def ais_rows(update: Update) -> tuple[tuple[str, str, str, str], ...]:
    """The ais SDK's records of a device of `update`'s kind that has been made
    and paired, as rows for the NVS generator. The donor's settings, in
    another SDK's places, mean nothing to its firmware."""
    paired = ais_records.pair_record(*HOME_WIFI, *rewrite_nvs.DISPATCH)
    return (("factory", "namespace", "", ""), ("info", "data", "hex2bin", factory_record(update).hex()),
            ("pair", "namespace", "", ""), ("info", "data", "hex2bin", paired.hex()))


def anonymised(flash: bytes, dump: "Dump | Update", stock_model: str | None = None, uiid: int = 0,
               user_settings: str = "", added: tuple[tuple[str, str, str, str], ...] = ()) -> bytes:
    """The dump with the device's identity replaced throughout its settings - and,
    given `stock_model`, what it calls itself, given `uiid` its kind's number, and
    given `user_settings` those for its user settings. `added` are more settings,
    as rows for the NVS generator."""
    partition = flashmap.nvs(flash)
    settings = flash[partition.offset:partition.offset + partition.size]
    names, values = parse(settings)
    frame = next(json.loads(value.data.split(b"\0", 1)[0]) for (space, key), value in values.items()
                 if names[space] == "frame_params" and key == "content")
    replaced = identities(frame, dump)
    # The eWeLink account it was paired to, made up as the stub's is (the device's
    # own apikey). Kept, it is someone's account, and the stub's would differ
    # from it: the DualR3's firmware, seeing a new account, puts its user
    # settings back to their defaults.
    account = next((json.loads(value.data.split(b"\0", 1)[0]).get("finalUserApikey")
                    for (space, key), value in values.items()
                    if names[space] == "user_unusual" and key == "content"), None)
    if account:
        replaced.setdefault(account.encode(), dump.apikey.encode())
    if stock_model:
        replaced[frame["model"].encode()] = stock_model.encode()
    if uiid:
        replaced[f'"uiid":{frame["uiid"]}'.encode()] = f'"uiid":{uiid}'.encode()
    kept = AIS_KEPT_SPACES if getattr(dump, "ais_sdk", False) else KEPT_SPACES
    rows: list[tuple[str, str, str, str]] = []
    for space in sorted({space for space, _ in values}):
        if stock_model and names[space] not in kept:
            continue
        rows.append((names[space], "namespace", "", ""))
        for (_, key), value in sorted(item for item in values.items() if item[0][0] == space):
            data = value.data
            if user_settings and (names[space], key) == ("user_usual", "content"):
                data = user_settings.encode()
            for old, new in replaced.items():
                data = data.replace(old, new)
            if names[space] == "nvs.net80211" and key in ("sta.mac", "ap.mac"):
                data = bytes.fromhex(dump.mac.replace(":", ""))
            if value.kind in rewrite_nvs.INTS:
                signed = value.kind & 0x10 != 0
                rows.append((key, "data", rewrite_nvs.INTS[value.kind],
                             str(int.from_bytes(data, "little", signed=signed))))
            elif value.kind == 0x21:
                rows.append((key, "data", "string", data.rstrip(b"\0").decode()))
            else:
                rows.append((key, "data", "hex2bin", data.hex()))
    new = rewrite_nvs.rebuild(rows + list(added), partition.size)
    out = bytearray(flash)
    out[partition.offset:partition.offset + partition.size] = new
    if any(old in out for old in replaced):
        # A copy somewhere else in the flash: rather no device than a real identity.
        for old, new_value in replaced.items():
            if len(old) != len(new_value):  # the model, from the settings: not an identity
                continue
            at = out.find(old)
            while at >= 0:
                out[at:at + len(old)] = new_value
                at = out.find(old, at + 1)
    return bytes(out)


# Where the S60's bootloader (ESP-IDF v4.4.2-dirty) says where its table is:
# c.lui of 0x8000, in load_partition_table's bootloader_mmap and in its error
# message. Each is the flash offset of the instruction and its register.
S60_BOOTLOADER_TABLE_AT = ((0x316A, 10), (0x3194, 13))  # a0, a3
S60_BOOTLOADER_SHA256 = "1b8ab8e5dbf1474c796bda4bc356c03fb22040e5eae63ed584359730bf1d72e1"


def c_lui(register: int, upper: int) -> bytes:
    """RISC-V's compressed lui, for an upper immediate of 1 to 31."""
    return (0x6001 | (register << 7) | (upper << 2)).to_bytes(2, "little")


def relaid(flash: bytes, table: Table) -> bytes:
    """An S60 flash as a device with `table` has it: its bootloader reading the
    table where that device's does, and each partition of the S60's of a label
    the table has where the table puts it. One the S60 has not (the BASICR4's
    nvs_matter, say) is left empty, as on a real one, and so are the apps: the
    update's firmware goes in after."""
    bootloader_end = appimage.parse(flash).length
    if hashlib.sha256(flash[:bootloader_end]).hexdigest() != S60_BOOTLOADER_SHA256:
        raise SystemExit("the donor's bootloader is not the S60's this knows how to move the table for")
    old = flashmap.table_at(flash)
    out = bytearray(flash[:old]).ljust(len(flash), b"\xff")
    for at, register in S60_BOOTLOADER_TABLE_AT:
        if out[at:at + 2] != c_lui(register, old >> 12):
            raise SystemExit(f"the S60's bootloader does not read its table at 0x{old:x}")
        out[at:at + 2] = c_lui(register, table.at >> 12)
    boot = bytearray(out[:bootloader_end])
    appimage.reseal(boot, appimage.parse(boot))
    out[:bootloader_end] = boot

    donor = {partition.label: partition for partition in flashmap.partitions(flash)}
    for label, kind, _, offset, size, _ in table.partitions:
        if label not in donor or kind == flashmap.TYPE_APP:
            continue
        kept = flash[donor[label].offset:donor[label].offset + donor[label].size]
        if kept[size:].count(0xFF) != len(kept[size:]):
            raise SystemExit(f"the S60's {label} does not fit the table's")
        out[offset:offset + min(size, len(kept))] = kept[:size]
    offsets = {label: offset for label, _, _, offset, _, _ in table.partitions}
    for label, data in table.made_up:
        out[offsets[label]:offsets[label] + len(data)] = data
    out[table.at:table.at + flashmap.TABLE_SIZE] = table.sector()
    return bytes(out)


def with_update(donor: bytes, update: Update) -> bytes:
    """The donor device's flash with the update's firmware in place of its own,
    and started."""
    firmware = fetched(update)
    app = firmware[build_vendor_ota.WRAPPER_SIZE:]
    added = ais_rows(update) if update.ais_sdk else ()
    flash = bytearray(anonymised(donor, update, update.stock_model, update.uiid, update.settings, added))
    if update.table:
        flash = bytearray(relaid(flash, update.table))
    first, second = flashmap.app_slots(flash)[:2]
    if len(app) > first.size:
        raise SystemExit(f"{update.file} does not fit the donor's slot")
    flash[first.offset:first.offset + first.size] = app.ljust(first.size, b"\xff")
    flash[second.offset:second.offset + second.size] = b"\xff" * second.size
    otadata = otadata_of(flash)
    flash[otadata.offset:otadata.offset + otadata.size] = b"\xff" * otadata.size
    return bytes(flash)


def otadata_of(flash: bytes) -> flashmap.Partition:
    """The flash's boot selection partition."""
    return next(p for p in flashmap.partitions(flash) if p.type == flashmap.TYPE_DATA and p.subtype == 0)


def running_from(flash: bytes, slot: int) -> bytes:
    """`flash` with the app its boot selection starts moved into ota_<slot> and
    selected there, and the app that was there moved into the slot it left.
    An ESP32 app runs from either slot, mapped through the MMU."""
    first, second = flashmap.app_slots(flash)
    otadata = otadata_of(flash)
    running = dump_stock_flash.selected_ota_slot(flash[otadata.offset:otadata.offset + otadata.size], 2)
    if running is None or running == slot or first.size != second.size:
        raise SystemExit(f"the dump does not run from the slot beside ota_{slot}, of the same size")
    out = bytearray(flash)
    out[first.offset:first.offset + first.size] = flash[second.offset:second.offset + second.size]
    out[second.offset:second.offset + second.size] = flash[first.offset:first.offset + first.size]
    out[otadata.offset:otadata.offset + otadata.size] = plans.otadata_selecting(slot)
    return bytes(out)


def sonoff_slot(flash: bytes) -> int:
    """The app slot `flash` starts Sonoff's firmware from: the one its boot
    selection names, or with none, ota_0, as the bootloader takes it."""
    otadata = otadata_of(flash)
    selected = dump_stock_flash.selected_ota_slot(flash[otadata.offset:otadata.offset + otadata.size], 2)
    return 0 if selected is None else selected


def built(dump: "Dump | Update") -> tuple[bytes, bytes]:
    """The test copy's flash and eFuses, made from the fetched dump: the same
    bytes each time, for the same recipe. One that starts Sonoff's firmware
    from another slot than the recipe says (sonoff_slot) is refused: the
    fault suite lists a copy by the recipe's, made or not."""
    if isinstance(dump, Update):
        flash = with_update(fetched(DUMPS[dump.donor]), dump)
    else:
        flash = anonymised(fetched(dump), dump)
        if dump.runs_from is not None:
            flash = running_from(flash, dump.runs_from)
    if len(flash) != FLASH_SIZE:
        raise SystemExit(f"{dump.url} is not a whole flash")
    if sonoff_slot(flash) != dump.sonoff_slot:
        raise SystemExit(f"{dump.url} starts Sonoff's firmware from ota_{sonoff_slot(flash)}, where its recipe "
                         f"says ota_{dump.sonoff_slot} (Dump.runs_in)")
    # An emulated C3 is the revision its firmware needs, or its bootloader stops there.
    efuse = flashmap.esp32_efuse(dump.mac) if flashmap.chip_of(flash) == "esp32" else flashmap.esp32c3_efuse(
        dump.mac, flashmap.min_chip_revision(flash, flashmap.app_slots(flash)[0]))
    return flash, efuse


def recipe(key: str, copy: str = "") -> "Dump | Update":
    """What the kind's test copy is made from: with `copy`, that other copy's (COPIES)."""
    return COPIES[key][copy] if copy else DUMPS.get(key) or UPDATES[key]


def make(key: str, copy: str = "") -> Path:
    """The kind's test copy - with `copy`, that other one (COPIES) - made
    again where one made before differs from what this makes now: an earlier
    recipe's, which its firmware may not start on."""
    dump = recipe(key, copy)
    target = records.DEVICES / records.folder_name(dump.mac)
    flash, efuse = built(dump)
    backup = target / "sonoff-backup"
    if target.exists():
        try:
            if (backup / "flash.bin").read_bytes() == flash and (backup / "efuse.bin").read_bytes() == efuse:
                return target
        except OSError:
            pass
        copy_device.remove(dump.mac)  # a real device's backup is left alone: it stops here
        print(f"{target} was made by an earlier version of this; it is made again "
              "(emu.sh --fresh puts an emulator that ran it on the new one).", file=sys.stderr)
    # Made under another name, and put in place whole: a make that stops, or a second at the
    # same time, never leaves a copy that is only part of one (complete).
    records.DEVICES.mkdir(parents=True, exist_ok=True)
    whole = target
    clear_leftovers(whole)
    target = Path(tempfile.mkdtemp(prefix=f"{whole.name}{MAKING}", dir=records.DEVICES))
    try:
        backup = target / "sonoff-backup"
        backup.mkdir(mode=0o700)
        report = {"note": f"From the public dump {dump.url}, its identity made up."}
        (backup / "flash.bin").write_bytes(flash)
        (backup / "efuse.bin").write_bytes(efuse)
        (backup / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        (backup / "README.txt").write_text(f"{report['note']}\nA test copy, for the emulator.\n", encoding="utf-8")
        (target / "device.json").write_text(json.dumps({
            "backed_up": time.strftime("%Y-%m-%d"), "ewelink_name": "Emulator test copy",
            "mac": dump.mac, "stock_version": "", "test_copy_of": dump.url,
            "product_model": kinds.find(key).example_product_model if kinds.find(key) else "",
            **({"test_copy": copy} if copy else {}),   # its fault suite's results apart (fault_suite.device_copy)
        }, indent=2) + "\n", encoding="utf-8")
        for path in backup.iterdir():
            path.chmod(0o400)
        os.replace(target, whole)
    except OSError:   # another make put its own there first, or the folder is not empty
        discard(target)
        if not complete(whole):
            raise
    except BaseException:   # stopped part way: nothing of it left behind
        discard(target)
        raise
    return whole


# A test copy being made is in a folder named so, beside where it goes, until it is whole (make).
MAKING = ".making-"
# Seconds after which one is taken for a make that was killed: a make writes it in well under one.
LEFTOVER_AGE = 600


def discard(folder: Path) -> None:
    """A copy made part way, or not put in place, removed: its backup's files
    are read-only (make)."""
    for path in (folder / "sonoff-backup").glob("*"):
        path.chmod(0o600)
    shutil.rmtree(folder, ignore_errors=True)


def clear_leftovers(whole: Path) -> None:
    """What a make of the copy at `whole` that was killed left beside it
    (MAKING), removed once LEFTOVER_AGE has passed: not one being made now."""
    for folder in whole.parent.glob(f"{whole.name}{MAKING}*"):
        try:
            old = time.time() - folder.stat().st_mtime > LEFTOVER_AGE
        except OSError:
            continue
        if old:
            discard(folder)


def of_mac(mac: str) -> tuple[str, str] | None:
    """The kind's key and test copy ("" for the first) whose made-up MAC `mac` is
    (DUMPS, UPDATES, COPIES), or None for any other device."""
    digits = mac.replace(":", "").replace("-", "").lower()
    for key in sorted({*DUMPS, *UPDATES}):
        for copy in ("", *COPIES.get(key, {})):
            if recipe(key, copy).mac.replace(":", "").lower() == digits:
                return key, copy
    return None


# What a test copy holds whole: make puts it in place only when it does.
COMPLETE = ("device.json", "sonoff-backup/flash.bin", "sonoff-backup/efuse.bin", "sonoff-backup/report.json")


def complete(target: Path) -> bool:
    """Whether the test copy in `target` holds every file make writes."""
    return all((target / name).is_file() for name in COMPLETE)


def cached(dump: "Dump | Update") -> bool:
    """Whether what a copy is made from is in CACHE already (donor included), so it
    is made with no network."""
    wanted = [dump, *([DUMPS[dump.donor]] if isinstance(dump, Update) else [])]
    return all((CACHE / each.file).is_file()
               and hashlib.sha256((CACHE / each.file).read_bytes()).hexdigest() == each.sha256 for each in wanted)


def make_missing(mac: str, offline: bool = False) -> Path | None:
    """The test copy under `mac`, where `mac` is one this module's recipes give
    (of_mac) and the folder is not there yet: made, as the fault suite does for
    a device it runs, so a gate's classic sample needs no step before it. None
    for any other device, or one already there (make refreshes one that differs:
    that is its own command's to ask). A copy that is there and not whole stops
    the run, naming it. Where what it is made from cannot be fetched - `offline`,
    or no answer - SystemExit says so, and how to make it where it can."""
    found = of_mac(mac)
    if found is None:
        return None
    key, copy = found
    target = records.DEVICES / records.folder_name(mac)
    if target.exists():
        if not complete(target):
            raise SystemExit(f"{target} is not a whole test copy (an earlier make stopped part way): remove it, "
                             f"then python3 tools/espressif/emulator/public_dump.py {key}"
                             f"{f' --copy {copy}' if copy else ''} makes it")
        return None
    how = f"python3 tools/espressif/emulator/public_dump.py {key}{f' --copy {copy}' if copy else ''}"
    if offline and not cached(recipe(key, copy)):
        raise SystemExit(f"the test copy of {mac} is not made, and what it is made from is not here and cannot be "
                         f"fetched with AUTOFLASH_EMU_NO_CLOUD=1: make it where it can ({how})")
    try:
        return make(key, copy)
    except (urllib.error.URLError, TimeoutError) as error:
        raise SystemExit(f"the test copy of {mac} is not made: {recipe(key, copy).url} could not be fetched "
                         f"({error}). Make it where it can: {how}") from None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("kind", choices=sorted({*DUMPS, *UPDATES}))
    parser.add_argument("--remove", action="store_true", help="delete the test copy")
    chosen = parser.add_mutually_exclusive_group()
    chosen.add_argument("--motor", nargs="?", const="motor", default="",
                        choices=sorted({copy for copies in MOTOR_COPIES.values() for copy in copies}),
                        help="a copy that drives a motor (MOTOR_COPIES)")
    chosen.add_argument("--copy", default="", choices=sorted({copy for copies in COPIES.values() for copy in copies}),
                        help="another test copy of the kind (COPIES)")
    args = parser.parse_args(argv)
    try:
        records.take_over_earlier_names()
    except records.EarlierNames as error:
        sys.exit(str(error))
    if args.motor and args.kind not in MOTOR_COPIES:
        parser.error(f"{args.kind} has no motor mode")
    copy = args.motor or args.copy
    if copy and copy not in COPIES.get(args.kind, {}):
        parser.error(f"{args.kind} has no test copy {copy}")
    mac = recipe(args.kind, copy).mac
    if args.remove:
        copy_device.remove(mac)
        print(f"Removed the test copy of {args.kind}.")
        return 0
    print(f"{make(args.kind, copy)}: run it with tools/espressif/emulator/emu.sh --device {mac}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
