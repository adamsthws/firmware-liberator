#!/usr/bin/env python3
"""The flash an emulated ESP8266 Sonoff boots, built at run time from files
others publish: no Sonoff firmware, and no dump, is in this repository.

    python3 tools/espressif/emulator/esp8266/flash.py [--instance N] [--device KEY] [--app USER1] [OUT]

OUT (default captures/emulation/esp8266/flash.bin, flash-N.bin for instance
N) is a Sonoff S26R2's whole 1 MB flash as it would be on 3.8.2: a public dump
of a real S26R2 (its boot.bin, its stores, its radio calibration, its SDK
parameters), which ran 3.5.1, with the 3.8.2 app for its model written over
its user1 slot. Both come from FlashDumps, pinned by hash, the same
repository and commit public_dump.py's ESP32 dumps come from. --device KEY
writes the app of the device KEY (tools/autoflash/kinds.py) into user1, the
release published for the model its firmware names (RELEASES), on the flash
DONORS names for it, the device's own or a near device's (the MINI's is a
Mini R2's), or on the S26R2's where it names none; with no --device it is
the S26R2's own. --app USER1 writes that file instead, a Sonoff app linked for
user1. Either way the factory record then names the model the device KEY's
firmware calls itself, where the app names it or names none, else one the
app names. The flash is as large as the donor's header says it is laid out
for (its size map, esp8266_boot.SIZE_MAPS): 4 MB on the POW R2's, 1 MB on
every other kind's; or larger, erased above that, for a model whose firmware
uses more of its flash chip than its header names (CHIPS). Of a dump that holds
less, a 2 MB read of a 4 MB flash, one_flash makes the whole.

The donor is a stranger's device, so what identifies it is made up before
the flash is written, as public_dump.py's donors are, and made for emulator
instance N (0 the first, made_up), whose chip's OTP holds the same MAC
(otp_mac), as a real device's flash and chip agree:

- the MAC its SDK parameters hold (0xFD000 and 0xFE000 on 1 MB) and the
  access-point name made from it (ESP_XXXXXX), wherever they are in the flash;
- in its factory record (esp8266_stores.py): its device id, its key, its MACs;
  or, for an app that keeps it, the earlier record;
- in its settings: its LAN key, the account it is paired to (account_key),
  and its own network's name, made from its device id;
- the word its chip seal holds (esp8266_seal.py, chip_sealed): its chip id,
  the MAC's last three bytes, with the emulated flash chip's JEDEC id.

Its settings are given the emulator's home Wi-Fi (public_dump.HOME_WIFI) and
eWeLink's dispatch address (rewrite_nvs.DISPATCH), so it starts as a device
paired and online would, not waiting to be paired. A copy of anything it
replaced left anywhere in the flash stops it: rather no flash than a real
identity.

    python3 tools/espressif/emulator/esp8266/flash.py [--instance N] --model MODEL [--trust-ca CA] [OUT]

writes the release published for MODEL (RELEASES), whether a kind's or, as
the first POW's PSC-B01-GL and the B1's PSF-BLB-GL, no kind's yet, on the
S26R2's flash, or that of a kind on MODEL laid out otherwise (donor), its
record naming MODEL. Not with --device, --app or
--readout. The POW's and the B1's keep the earlier record (esp8266_record.py),
not the stores, so the donor's stores become one (with_stores): the same
made-up identity, the emulator's Wi-Fi and the same dispatch address in it.
The POW's is on a 2 MB flash chip (CHIPS), its meter's record in it (RAN).

    python3 tools/espressif/emulator/esp8266/flash.py [--instance N] [--device KEY] [--app USER1] --trust-ca CA [OUT]

makes it the local stub's device instead (tools/ewelink/stub_cloud): it
trusts CA, an RSA one of make_ca.py's, in place of eWeLink's, and dials the
stub's dispatch name (make_ca.DISP_HOST).

    python3 tools/espressif/emulator/esp8266/flash.py [--instance N] --readout COPY [--trust-ca CA] [OUT]

makes a readout's copy (a readout.tar's flash.bin, esp8266_scrub.py's) the
device in place of the donor (from_readout): its own Sonoff app kept in
user1, and its MAC, chip seal and stores made instance N's as the donor's
are. The copy is sealed for a chip of its own - the made-up MAC's, with the
device's flash chip - which is not the instance's: Sonoff's firmware starts
on it only made so. The instance's flash is as large as that chip. The rest of
its flash, its user2 slot and boot choice, stays as the copy holds it. --app
and --device are not given with it.

    python3 tools/espressif/emulator/esp8266/flash.py [--instance N] [--device KEY|--model MODEL] [--trust-ca CA] --user2 [OUT]

builds the flash as after Sonoff's own update from user1 to user2
(on_user2): the release's user2 file (RELEASES, the kind's with --device, MODEL's)
in the user2 slot, trusting CA where --trust-ca gives one, the boot
parameter naming user2, as the SDK saves it, and user1 as built, the older
app an update leaves there. Not with --app or --readout, which have no
user2 file.

    python3 tools/espressif/emulator/esp8266/flash.py [OPTIONS...] --unprobed [OUT]

builds any of the flashes above with a boot.bin the probe was not run on
(unprobed): sector 0's last byte, padding, 0x00, so its hash is none
esp8266_boot.PROBE_TESTED knows and a conversion takes option A; nothing
boot.bin runs changes.

    python3 tools/espressif/emulator/esp8266/flash.py --sealed-for FLASH

prints the chip a Sonoff flash starts on (sealed_for): first the MAC the
chip's OTP must hold (esp8266-emu.sh run FLASH --otp-mac MAC), then the
JEDEC id of the flash chip its seal was made with, which must be the
emulated flash's (emulated_flash_id) for it to start in the emulator as it
is, FLASH made that large first (on_its_chip) where it is laid out for less: a
copy read in the emulator does, one read from a real device starts
only made a device (--readout). It exits 1 for a flash sealed for no chip.

    python3 tools/espressif/emulator/esp8266/flash.py --home-wifi

prints that home Wi-Fi, its name and password a line each, for the
emulator's access point.

    python3 tools/espressif/emulator/esp8266/flash.py --stub-device FLASH [--instance N] [--device KEY]

prints FLASH's device as the stub's account holds it (stub_device), JSON;
it exits NO_SONOFF_APP when FLASH holds no Sonoff app to read it from, and
with --instance, OTHER_INSTANCE when its MAC is not instance N's chip's.
With --device, the account names the product of the device KEY
(tools/autoflash/kinds.py) as eWeLink names it, as the Beken emulator's
stub names a device's (AUTOFLASH_BEKEN_EMU_FLASH_DEVICE): eWeLink gives
the product beside the model the firmware reports, which the flash holds.

    python3 tools/espressif/emulator/esp8266/flash.py --otp-mac N

prints the MAC the chip's OTP holds for emulator instance N (0 the first),
made up (otp_mac): the one instance N's flash holds.
"""

from __future__ import annotations

import base64
import json
import re
import struct
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))

from tools.autoflash import anonymise, kinds, names, records  # noqa: E402
from tools.autoflash.routes.esp8266 import sonoff  # noqa: E402
from tools.espressif.emulator import public_dump, rewrite_nvs  # noqa: E402
from tools.espressif import (esp8266_boot, esp8266_image, esp8266_record as record, esp8266_sdk,  # noqa: E402
                             esp8266_seal, esp8266_stores as stores)

FLASH_DUMPS = f"https://raw.githubusercontent.com/openshwprojects/FlashDumps/{public_dump.COMMIT}/IoT/ESP8266"
OUT = records.CAPTURES / "emulation" / "esp8266" / "flash.bin"
# On a flash of two 512 KB halves (size maps 2, 1 MB, and 4, 4 MB): boot.bin, then user1, at most 0x73000
# (the stock updater's limit, docs/espressif-research.md "The update path").
USER1, SLOT_LIMIT = esp8266_boot.USER1, 0x73000
# How much of either holds what is Sonoff's: its slots, stores and seal.
SONOFFS = 0x100000
# Its access point's name, the radio's default (names.default_network).
AP_SSID = re.compile(re.escape(names.DEFAULT_NETWORK_PREFIX.encode()) + rb"([0-9A-F]{6})\0")
# The name firmware that keeps the earlier record gives its own network, made from
# its device id, which it leaves there (seen of the B1's 2.6.0 in the emulator).
OWN_SSID = re.compile(rb"ITEAD-[0-9a-f]{10}\0")
# The models a Sonoff app names, in its data: the S26R2's PSF-B01-GL, the S20's
# PSA-B01-GL and ITA-GZ1-GL (docs/espressif-research.md "The update path").
MODEL = re.compile(rb"([A-Z]{3}-[A-Z0-9]{3}-GL)\0")
# The earlier record's word, as the code of every Sonoff app that knows that record holds it, those that turn
# it into the stores too.
RECORD_WORD = struct.pack("<I", record.WORD)
# What a flash's earlier firmware kept beside its settings as it ran, in the same three sectors on either form
# (docs/espressif-research.md, "Sonoff's earlier record").
RUNNING = (0x7C000, 0x7D000, 0x7E000)
# What a model's firmware needs there, in the first copy, to run as on a real
# device: 2.6.1 on the POW takes its meter's factors from its record there, A
# watts for each pulse a second and B, and reads erased bytes as no number. These
# are the ones its own code names (devices/sonoff-pow/research.md).
RAN = {"PSC-B01-GL": struct.pack("<ff", 11.34, 0.0)}
# The CA 3.8.2 trusts: its name in 32 bytes, its length (u16), then its DER in
# a slot that size, in the app; and the firmware's copy of the three, in a
# sector of its own (docs/espressif-research.md "The stock firmware").
CA_NAME = b"ca-17727.cer".ljust(32, b"\0")
CA_SECTOR = 0x7F000
PEM = re.compile(rb"-----BEGIN CERTIFICATE-----(.+?)-----END CERTIFICATE-----", re.S)
# --stub-device's exit status for a flash with no Sonoff app (esp8266-emu.sh's
# device step reads it): one already converted, say, which has no record.
NO_SONOFF_APP = 3
# --stub-device --instance N's, for a flash made for another instance's chip.
OTHER_INSTANCE = 4
# The local stub's dispatch name, as tools/ewelink/stub_cloud/make_ca.py's
# DISP_HOST (which needs a package this does not), and its port.
STUB_DISPATCH = ("disp.autoflash-stub.test", 443)


@dataclass(frozen=True)
class Published:
    """A file someone publishes, fetched once and checked (public_dump.fetched)."""
    file: str
    sha256: str
    url: str


DONOR = Published("Sonoff_S26.bin", "8ce784a3f2ef3cb938aa8c94e063c891b11f0d8401908c1574943b9812fe9698",
                  f"{FLASH_DUMPS}/Sonoff_S26.bin")
# The app Sonoff publishes for the S26R2 and the Basic R2 (FWSW-0185), 3.8.2,
# linked for user1 and user2: the two files eWeLink offered a real TX1C on
# PSF-B01-GL, byte for byte (docs/espressif-research.md, "Learning the
# firmware name"). Sonoff's build of 3.8.2 for the S20, S26, S26R1 and SV is
# another file, built the same day for other models (PSA-B01-GL, ITA-GZ1-GL).
PSF_FILE = "SONOFF_Basic-R2-S26_(FWSW-0185)_ESP8266_v3.8.2_user{}.bin"
PSF_USER1 = Published(PSF_FILE.format(1), "25fdaaf6fe8449f5fc501c0bf43901d3189ea0accd4473000e84f0380efe8126",
                      f"{public_dump.OTA_FIRMWARE}/{PSF_FILE.format(1)}")
PSF_USER2 = Published(PSF_FILE.format(2), "a4dc4153c3c985e599ea05572585115179199bf2239d34792fd8efeead6e4360",
                      f"{public_dump.OTA_FIRMWARE}/{PSF_FILE.format(2)}")
# That build, as FlashDumps publishes it under the S26R1's and SV's name: byte
# for byte the two files eWeLink offers an S20 (docs/espressif-research.md,
# "Learning the firmware name").
PSA_FILE = "SONOFF_S26R1-SV_(FWSW-01)_ESP8266_v3.8.2_user{}.bin"
PSA_USER1 = Published(PSA_FILE.format(1), "2e6e185b74bb1653fff3c3d79b5125bf9198e342127115b77a8366753c562f8b",
                      f"{public_dump.OTA_FIRMWARE}/{PSA_FILE.format(1)}")
PSA_USER2 = Published(PSA_FILE.format(2), "7014205935ab8f4e1c75263ee0d9e384684402daa35a1a54fc65395110c00d9c",
                      f"{public_dump.OTA_FIRMWARE}/{PSA_FILE.format(2)}")
# Sonoff's 3.8.1 of that build, as FlashDumps publishes it for ITA-GZ1-GL: byte
# for byte the two files eWeLink offers a BASIC. It is the 3.8.2 above but for
# its version, its build's time and its checksums, and names the same two
# models (docs/espressif-research.md, "The first Basic's firmware").
ITA_FILE = "eWeLink_ITA-GZ1-GL_(FWSW-01)_ESP8266_v3.8.1_user{}.bin"
ITA_USER1 = Published(ITA_FILE.format(1), "2ed9c147d114671a602e308740b70c9c7841bfe6e564f5921beb5b0fea6ea8fc",
                      f"{public_dump.OTA_FIRMWARE}/{ITA_FILE.format(1)}")
ITA_USER2 = Published(ITA_FILE.format(2), "f929cc822099fcfbc1a993dcb7ca19c99e0174aa53e1cb0f3b19e3cfebc755e6",
                      f"{public_dump.OTA_FIRMWARE}/{ITA_FILE.format(2)}")
# Sonoff's 3.8.2 for the Dual R2 (FWSWES-0485), whose firmware calls itself
# PSF-B04-GL, as FlashDumps publishes it: the two files eWeLink offers a Dual
# R2, and other devices on that model (offers reported to the tool,
# docs/espressif-research.md "The Dual R2's build").
B04_FILE = "SONOFF_Dual-R2-TwoGang_(FWSWES-0485)_ESP8266_v3.8.2_user{}.bin"
B04_USER1 = Published(B04_FILE.format(1), "5efdd3b3bb8f864ca143bf9970229d765a2e13476eca6c4df7ccd1e5a11b285c",
                      f"{public_dump.OTA_FIRMWARE}/{B04_FILE.format(1)}")
B04_USER2 = Published(B04_FILE.format(2), "64db151caca566279af0f340abe0b56d4382f52d62c81359bc1e132a59bb32ce",
                      f"{public_dump.OTA_FIRMWARE}/{B04_FILE.format(2)}")
# Sonoff's 3.8.1 for the MINI (FWSW-01DIY85), whose firmware calls itself
# PSF-BD1-GL, as FlashDumps publishes it under the Mini R2's name: byte for
# byte the two files eWeLink offers a MINI (docs/espressif-research.md, "The
# MINI's build").
BD1_FILE = "SONOFF_Mini-R2_(FWSW-01DIY85)_ESP8266_v3.8.1_user{}.bin"
BD1_USER1 = Published(BD1_FILE.format(1), "0057dc6d7ee110f81cd003e7d7cb986f3d9c5130ce4a1aa4d988111af9c11f83",
                      f"{public_dump.OTA_FIRMWARE}/{BD1_FILE.format(1)}")
BD1_USER2 = Published(BD1_FILE.format(2), "d92d72dc62f9155ca9bbec31b0ec99d6ca8b215b5e5bbebafa3a6c0a0053e99d",
                      f"{public_dump.OTA_FIRMWARE}/{BD1_FILE.format(2)}")
# Sonoff's 3.6.3 for the TH10 and TH16 (FWSW-01TH), whose firmware calls itself
# PSA-BHA-GL, as FlashDumps publishes it: byte for byte the two files eWeLink
# offers a TH16R2 and a TH10R2 (docs/espressif-research.md, "The TH16's build").
BHA_FILE = "SONOFF_TH10-TH16_(FWSW-01TH)_ESP8266_v3.6.3_user{}.bin"
BHA_USER1 = Published(BHA_FILE.format(1), "30215b247d5497195dea984d28a892b85d1640443aaa164db8d9c191e38141af",
                      f"{public_dump.OTA_FIRMWARE}/{BHA_FILE.format(1)}")
BHA_USER2 = Published(BHA_FILE.format(2), "c44066457433f51ff601707ac9645fc660116599c617fca687780e40ddb6f9c3",
                      f"{public_dump.OTA_FIRMWARE}/{BHA_FILE.format(2)}")
# Sonoff's 3.6.2 for the RF Bridge 433 (FWRF-BG85), whose firmware calls
# itself PSF-BRA-GL, as FlashDumps publishes it: byte for byte the two files
# eWeLink offers an RFBRIDGE433 (docs/espressif-research.md, "The RF Bridge
# 433's build").
BRA_FILE = "SONOFF_RFBridge433_(FWRF-BG85)_ESP8266_v3.6.2_user{}.bin"
BRA_USER1 = Published(BRA_FILE.format(1), "498922fabfc2ab967d0be7ef9181da541c91a7d1b70f7f32b35418aab07b459f",
                      f"{public_dump.OTA_FIRMWARE}/{BRA_FILE.format(1)}")
BRA_USER2 = Published(BRA_FILE.format(2), "a060be53c80e3f20078d1866c9b3f97c45f620ef7c2472b56138822f7fbe9599",
                      f"{public_dump.OTA_FIRMWARE}/{BRA_FILE.format(2)}")
# Sonoff's 3.4.3 for the L1 (FWTRX-TA85), whose firmware calls itself
# PSF-BTA-GL, as FlashDumps publishes it: byte for byte the two files eWeLink
# offers an L1 (docs/espressif-research.md, "The L1's build").
BTA_FILE = "SONOFF_L1-PSF-BTA-GL_(FWTRX-TA85)_ESP8266_v3.4.3_user{}.bin"
BTA_USER1 = Published(BTA_FILE.format(1), "22e152eeb72ff01b7d5f07662b7e9bd424f672e274c2272685dcd98d60901844",
                      f"{public_dump.OTA_FIRMWARE}/{BTA_FILE.format(1)}")
BTA_USER2 = Published(BTA_FILE.format(2), "4e744221e7da496b569f8f2f01e25e590ca03119c25151421ed4be70dd3f63f8",
                      f"{public_dump.OTA_FIRMWARE}/{BTA_FILE.format(2)}")
# Sonoff's 3.6.1 for the iFan03 and iFan04 (FWFAN-FB85), whose firmware calls
# itself PSF-BFB-GL, as FlashDumps publishes it: byte for byte the two files
# eWeLink offers an IFAN04 (docs/espressif-research.md, "The iFan04's build").
BFB_FILE = "SONOFF_iFan03-iFan04_(FWFAN-FB85)_ESP8266_v3.6.1_user{}.bin"
BFB_USER1 = Published(BFB_FILE.format(1), "b4dc38d6b8400e341c15ca70a9de3817250fa3d910eae74c708762b2db9b79c6",
                      f"{public_dump.OTA_FIRMWARE}/{BFB_FILE.format(1)}")
BFB_USER2 = Published(BFB_FILE.format(2), "1ab4f51c951bcb2a911132d3d7e0d8e2764793007770833c58b047402de1e639",
                      f"{public_dump.OTA_FIRMWARE}/{BFB_FILE.format(2)}")
# Sonoff's 2.6.1 for the first POW (FWSW-01P) and 2.6.0 for the B1 (FWLED-LB85),
# as FlashDumps publishes them: byte for byte the two files eWeLink offers each
# (docs/espressif-research.md, "The POW's build", "The B1's build"). Both keep
# the earlier record, and name no model.
POW_FILE = "eWeLink_Sonoff-Pow_(FWSW-01P)_ESP8266_v2.6.1_user{}.bin"
POW_USER1 = Published(POW_FILE.format(1), "5f921b2500282a5f87b7822102695df71fc9c1d3479b7a4b3701ef2666a72bd3",
                      f"{public_dump.OTA_FIRMWARE}/{POW_FILE.format(1)}")
POW_USER2 = Published(POW_FILE.format(2), "7fcb1735b45ebddfa5103484d7b31e6d8e2d63babe84e970a4b103a5749d6a0b",
                      f"{public_dump.OTA_FIRMWARE}/{POW_FILE.format(2)}")
B1_FILE = "eWeLink_B1_(FWLED-LB85)_ESP8266_v2.6.0_user{}.bin"
B1_USER1 = Published(B1_FILE.format(1), "d625f92e71d308f29a2e02020f0ed51383edb89bed190463aa95df6b65aad627",
                     f"{public_dump.OTA_FIRMWARE}/{B1_FILE.format(1)}")
B1_USER2 = Published(B1_FILE.format(2), "d0dda932c9a90b4084e2749ebb3077d0a154bb2125e62e690b483bd8708e5ff3",
                     f"{public_dump.OTA_FIRMWARE}/{B1_FILE.format(2)}")
# Sonoff's 3.7.1 for the POW R2 (FWSW-01P76), whose firmware calls itself
# PSC-B67-GL, as FlashDumps publishes it: byte for byte the two files eWeLink
# offers a POWR2 (docs/espressif-research.md, "The POW R2's build").
B67_FILE = "SONOFF_POW-R2_(FWSW-01P76)_ESP8266_v3.7.1_user{}.bin"
B67_USER1 = Published(B67_FILE.format(1), "2f0f1ca3508d78a4122f5723ce698da340eb6170c608f0682a93e7513b88f5ba",
                      f"{public_dump.OTA_FIRMWARE}/{B67_FILE.format(1)}")
B67_USER2 = Published(B67_FILE.format(2), "09a5e02e45ead79d09c1d56dce03392a09e6f3a2123dc9314fd57c266a8a38bd",
                      f"{public_dump.OTA_FIRMWARE}/{B67_FILE.format(2)}")
# A real Dual R2's whole flash (an ESP8285), on 3.4.1, the file Sonoff then
# published for the 4CH Pro: its own stores and radio calibration, its boot.bin
# the S26R2's. Its factory record holds no uiid (stub_device).
DUALR2_DONOR = Published("ESP8285_WS-05H1-aka-Sonoff_Dual_R2.bin",
                         "b9affdf4bf92261f4bca15cf9411c8524e9491915917b4579dcfb30a992c6a14",
                         f"{FLASH_DUMPS}/ESP8285_WS-05H1-aka-Sonoff_Dual_R2.bin")
# A real BASICR2's whole flash (an ESP8285), on 3.7.6 of the S26R2's build
# (FWSW-0185): its own stores and radio calibration, its boot.bin byte for
# byte the S26R2's.
BASICR2_DONOR = Published("eWeLink_Sonoff_Basic_R2_ESP8285_1mb.bin",
                          "1f3db7210b9959206f35d1610e20062a00c1b924671db363b881c7744497a320",
                          f"{FLASH_DUMPS}/eWeLink_Sonoff_Basic_R2_ESP8285_1mb.bin")
# A real Mini R2's whole flash, on 3.6.0 of the MINI's build (FWSW-01DIY85),
# its factory record naming the MINI's model: its own stores and radio
# calibration, its boot.bin byte for byte the S26R2's. No MINI's is public.
MINIR2_DONOR = Published("Sonoff-Mini-R2.bin", "1fb083f65d49965e9f91073f75fe9a0053a2ef7a87e9f18c21bdbe1b3dedb03e",
                         f"{FLASH_DUMPS}/Sonoff-Mini-R2.bin")
# A real TH10's or TH16's whole flash (an ESP8266), on 3.5.0 of the TH16's
# build (FWSW-01TH), its factory record naming PSA-BHA-GL: its own stores and
# radio calibration, its boot.bin the S26R2's but for the flash mode in its
# header. It is a 1 MB flash read as 2 MB, so it holds the same twice
# (one_flash). Its file does not say which of the two it is, nor a revision,
# and names it a WS 03H1 first.
TH_DONOR = Published("ESP8266_WS_03H1-aka-_Sonoff_TH10slash16.bin",
                     "4210752678d1d1cdc246b9911c60bee2e6fcefad1a75b29a76f26570fd091df4",
                     f"{FLASH_DUMPS}/ESP8266_WS_03H1-aka-_Sonoff_TH10slash16.bin")
# A real POW R2's flash on 3.5.0, laid out for 4 MB (size map 4), the one such
# public: its first 2 MB, which one_flash makes whole.
POWR2_DONOR = Published("ESP8266_WS_04H1-aka-_Sonoff_POW_R2.bin",
                        "61976fad6a85e9585de1ee2942ad3f886ef0641f1502bb833e024d6529f4ae14",
                        f"{FLASH_DUMPS}/ESP8266_WS_04H1-aka-_Sonoff_POW_R2.bin")
# The flash a kind's test copy is built on, where a dump of its own is
# public, or, as the MINI's, of a device on its own firmware build; the
# S26R2's (DONOR) for every other. A record with no uiid, as the Dual R2's
# and the Mini R2's, has the stub's account give -1 for it (stub_device),
# where a real account gives eWeLink's number for the kind.
DONORS = {"sonoff-dualr2": DUALR2_DONOR, "sonoff-basicr2": BASICR2_DONOR, "sonoff-mini": MINIR2_DONOR,
          "sonoff-th16r2": TH_DONOR, "sonoff-th10r2": TH_DONOR, "sonoff-powr2": POWR2_DONOR}


@dataclass(frozen=True)
class Release:
    """Sonoff's firmware for the devices whose firmware calls itself one
    model: its version, and its files linked for user1 and user2, as eWeLink
    offers them."""
    version: str
    user1: Published
    user2: Published


# Each model's release, by the model a kind's firmware names (Kind.stock_model):
# what flash.py --device KEY writes into user1, and what the ESP8266 check
# offers the device at its stub, as eWeLink offers it its own firmware. One of
# no kind is had by --model.
RELEASES = {"PSA-B01-GL": Release("3.8.2", PSA_USER1, PSA_USER2),
            "ITA-GZ1-GL": Release("3.8.1", ITA_USER1, ITA_USER2),
            "PSF-B01-GL": Release("3.8.2", PSF_USER1, PSF_USER2),
            "PSF-B04-GL": Release("3.8.2", B04_USER1, B04_USER2),
            "PSF-BD1-GL": Release("3.8.1", BD1_USER1, BD1_USER2),
            "PSA-BHA-GL": Release("3.6.3", BHA_USER1, BHA_USER2),
            "PSF-BRA-GL": Release("3.6.2", BRA_USER1, BRA_USER2),
            "PSF-BTA-GL": Release("3.4.3", BTA_USER1, BTA_USER2),
            "PSF-BFB-GL": Release("3.6.1", BFB_USER1, BFB_USER2),
            "PSC-B67-GL": Release("3.7.1", B67_USER1, B67_USER2),
            "PSC-B01-GL": Release("2.6.1", POW_USER1, POW_USER2),
            "PSF-BLB-GL": Release("2.6.0", B1_USER1, B1_USER2)}


# The flash chip a model's test copy is on, in bytes, where its firmware uses
# more than its layout names: 2.6.1 on the POW keeps its energy history from
# 0x100000 up, under a header that names 1 MB here, and does not stay up on a
# 1 MB chip (devices/sonoff-pow/research.md). What a real one's flash is, is not
# known: this says nothing of it.
CHIPS = {"PSC-B01-GL": 0x200000}


def chip_size(model: str | None, flash: bytes) -> int:
    """How large a flash chip `model`'s test copy is on, laid out as `flash`:
    its own (CHIPS), else as large as it is laid out for."""
    return CHIPS.get(model or "") or esp8266_boot.layout(flash).size


def release(kind: kinds.Kind) -> Release:
    """`kind`'s release (RELEASES); refused for a kind with none published."""
    if kind.stock_model not in RELEASES:
        raise SystemExit(f"{kind.key}: no Sonoff firmware published for its model, {kind.stock_model or 'none'}")
    return RELEASES[kind.stock_model]


def donor(kind: kinds.Kind | None, model: str | None = None) -> Published:
    """The flash `kind`'s test copy is built on (DONORS), the S26R2's for one
    not there. With no kind, the same for a kind whose firmware calls itself
    `model` where its flash is laid out otherwise than the S26R2's, as the POW
    R2's is; the S26R2's for any other."""
    if kind is None:
        kind = next((one for one in kinds.EVERY if one.family == "esp8266" and one.stock_model == model
                     and one.layout != kinds.SONOFF_S26R2.layout), None)
    return DONORS.get(kind.key, DONOR) if kind else DONOR


def emulated_flash_id(size: int) -> int:
    """The JEDEC id bekensim's flash answers for a flash of `size` bytes: a
    Winbond's (EF 40, then log2 of the size, its src/esp/esp_spi.cpp)."""
    return size.bit_length() - 1 << 16 | 0x40EF


def one_flash(dump: bytes) -> bytes:
    """The flash `dump` holds, as large as its header says. A chip read past
    its end answers from its start again, so a 1 MB one read as 2 MB is the
    same megabyte twice: one of them. One read short of its end, as a 4 MB
    one read as 2 MB, lacks the sectors its layout keeps there, the radio's
    init data and the SDK's parameters: the rest erased, those are the
    S26R2's (DONOR), and the chip seal is made for the MAC they hold, as the
    dump's own, which its parameters held, is not known. Any other dump as
    it is (built refuses one that is not whole), one of less than SONOFFS too."""
    if len(dump) < SONOFFS:
        return dump
    at = esp8266_boot.layout(dump)
    if dump == dump[:at.size] * 2:
        return dump[:at.size]
    if len(dump) >= at.size:
        return dump
    tail = public_dump.fetched(DONOR)
    kept = esp8266_boot.layout(tail)
    out = bytearray(dump.ljust(at.size, b"\xff"))
    out[at.init_data:at.size] = tail[kept.init_data:kept.size]
    seal = slice(esp8266_seal.AT, esp8266_seal.AT + stores.SECTOR)
    out[seal] = esp8266_seal.with_word(out[seal], esp8266_seal.chip_id(donor_mac(tail).hex())
                                       ^ emulated_flash_id(at.size))
    return bytes(out)


@dataclass(frozen=True)
class Identity:
    """The made-up identity of emulator instance N's device, in the shape
    public_dump.Dump's are, but apart from theirs (12:34:56:e3:2d:NN): its
    flash's and its chip's alike."""
    instance: int

    def __post_init__(self):
        if not 0 <= self.instance <= 0xff:
            raise SystemExit(f"no made-up identity for instance {self.instance}: 0-255")

    @property
    def mac(self) -> str:
        return f"12:34:56:e3:8e:{self.instance:02x}"  # locally administered, so nobody's

    @property
    def deviceid(self) -> str:
        return f"10000e38{self.instance:02x}"  # as long as a real one

    @property
    def apikey(self) -> str:
        return f"00000000-0000-4000-8000-0000000e38{self.instance:02x}"  # in a real one's shape


def made_up(instance: int = 0) -> Identity:
    """The identity instance N's test flash goes by."""
    return Identity(instance)


def made_up_mac(instance: int = 0) -> bytes:
    """Instance N's made-up MAC, as bytes."""
    return bytes.fromhex(made_up(instance).mac.replace(":", ""))


def otp_mac(instance: int = 0) -> str:
    """The MAC the emulated chip's OTP holds (bekensim --otp-mac) for
    emulator instance N, so each device is a chip of its own: the one its
    flash holds (made_up), as a real chip's and its flash's agree."""
    return made_up(instance).mac


def chip_sealed(flash: bytes, old: bytes, mac: bytes) -> bytes:
    """The chip seal (esp8266_seal.py: the chip id, the MAC's last three
    bytes, XOR the flash chip's JEDEC id) made again for the chip whose MAC
    is `mac` and bekensim's flash of this size, from the donor's, sealed for
    its chip (MAC `old`) and its flash: the rest of the sector, filler, kept."""
    seal = flash[esp8266_seal.AT:esp8266_seal.AT + stores.SECTOR]
    if esp8266_seal.flash_id(seal, esp8266_seal.chip_id(old.hex()), esp8266_boot.layout(flash).size) is None:
        raise SystemExit("the donor's chip seal is not where flash.py expects it: not anonymised")
    sealed = esp8266_seal.with_word(seal, esp8266_seal.chip_id(mac.hex()) ^ emulated_flash_id(len(flash)))
    return flash[:esp8266_seal.AT] + sealed + flash[esp8266_seal.AT + stores.SECTOR:]


def app_models(app: bytes) -> list[str]:
    """The models a Sonoff app names, in its order."""
    return [found.decode() for found in MODEL.findall(app)]


def params_mac(flash: bytes) -> bytes | None:
    """The station MAC the flash's live SDK parameters hold, checked against
    the access point's name beside it: the one the SDK made from it, or, on a
    flash that keeps the earlier record, the one its firmware names its own
    network by once it has run (OWN_SSID). None where they hold none so."""
    at = esp8266_boot.live_params(flash)
    mac = flash[at + esp8266_boot.PARAMS_STATION_MAC:at + esp8266_boot.PARAMS_STATION_MAC + 6]
    named = at + esp8266_boot.PARAMS_AP_SSID
    name = AP_SSID.match(flash, named)
    its_own = bytes.fromhex(name.group(1).decode()) == mac[3:] if name else (
        record.holds(flash) and OWN_SSID.match(flash, named) is not None)
    return mac if its_own and not mac[0] & 1 else None


def donor_mac(flash: bytes) -> bytes:
    """The donor's MAC, from its SDK parameters (params_mac)."""
    mac = params_mac(flash)
    if mac is None:
        raise SystemExit("the donor's SDK parameters are not where flash.py expects them: not anonymised")
    return mac


def sealed_for(flash: bytes) -> tuple[bytes, int]:
    """The chip a Sonoff flash starts on, as its app checks at start
    (docs/espressif-research.md, "The chip seal (ESP8266)"): the MAC its SDK
    parameters hold (params_mac), which the chip's OTP must hold too, and the
    JEDEC id of the flash chip its seal was made with for that MAC
    (esp8266_seal.flash_id). `flash` is as large as its header says, or as a
    larger chip it is sealed for (on_its_chip), or between. ValueError where it is
    sealed for no such chip: Sonoff's firmware on it starts on none."""
    try:
        size = esp8266_boot.layout(flash).size
    except ValueError as e:
        raise ValueError(f"no SDK parameters: {e}") from e
    if len(flash) < size:
        raise ValueError(f"{len(flash):,} bytes, not the {size:,} its header says")
    mac = params_mac(flash)
    if mac is None:
        raise ValueError("its SDK parameters hold no MAC with the access point's name made from it")
    found = esp8266_seal.flash_id(flash[esp8266_seal.AT:esp8266_seal.AT + stores.SECTOR],
                                  esp8266_seal.chip_id(mac.hex()), size)
    if found is None:
        raise ValueError(f"its chip seal holds no flash chip's id for its MAC, {mac_text(mac)}")
    if len(flash) > size_of(found):
        raise ValueError(f"{len(flash):,} bytes, more than the {size_of(found):,} of the flash chip its seal names")
    return mac, found


def size_of(flash_id: int) -> int:
    """How many bytes the flash chip with JEDEC id `flash_id` has, by its
    capacity byte (esp8266_seal.flash_id)."""
    return 1 << (flash_id >> 16)


def on_its_chip(copy: bytes) -> bytes:
    """A readout's copy, its layout's bytes alone, on the flash chip its seal
    names (sealed_for): the rest of that chip erased."""
    return copy.ljust(size_of(sealed_for(copy)[1]), b"\xff")


def mac_text(mac: bytes) -> str:
    """`mac` as 12:34:56:ab:cd:ef."""
    return mac.hex(":")


def default_network(mac: bytes) -> bytes:
    """The access point's name its SDK's parameters hold for `mac`
    (names.default_network)."""
    return names.default_network(mac.hex(), "esp8266").encode()


def anonymised(flash: bytes, mac: bytes) -> bytes:
    """The donor's MAC, the soft AP's (its first byte with the local bit), and
    the access point's name from it, replaced by `mac`'s throughout, and its
    chip seal made for `mac`'s chip."""
    old = donor_mac(flash)
    out = chip_sealed(flash, old, mac)
    for before, after in ((old, mac), (bytes([old[0] | 2]) + old[1:], bytes([mac[0] | 2]) + mac[1:]),
                          (default_network(old), default_network(mac))):
        out = out.replace(before, after)
    return out


def ca_der(ca_pem: bytes) -> bytes:
    """The DER of the one certificate in `ca_pem`, refused if it is eWeLink's."""
    found = PEM.findall(ca_pem)
    if len(found) != 1:
        raise SystemExit("the CA to trust is not one PEM certificate")
    der = base64.b64decode(b"".join(found[0].split()))
    if b"coolkit" in der.lower():
        raise SystemExit("the CA to trust is eWeLink's (coolkit); expected the stub's own")
    return der


def trusting(app: bytes, ca_pem: bytes) -> bytes:
    """The stock `app` trusting `ca_pem`'s CA in place of eWeLink's, in its
    slot, the rest of the slot zeroed, the app sealed again."""
    der = ca_der(ca_pem)
    at = app.find(CA_NAME)
    if at < 0 or app.find(CA_NAME, at + 1) >= 0:
        raise SystemExit("the app does not hold one ca-17727.cer: not a Sonoff app this knows")
    slot = struct.unpack_from("<H", app, at + 32)[0]
    if b"coolkit" not in app[at + 34:at + 34 + slot].lower():
        raise SystemExit("the app's ca-17727.cer is not eWeLink's CA: not a Sonoff app this knows")
    if len(der) > slot:
        raise SystemExit(f"the CA is {len(der)} bytes, more than the app's {slot}-byte slot (make_ca.py --rsa)")
    out = bytearray(app)
    out[at + 32:at + 34 + slot] = struct.pack("<H", len(der)) + der.ljust(slot, b"\0")
    return esp8266_image.sealed(bytes(out))


def ca_sector(app: bytes) -> bytes:
    """The sector the firmware keeps its copy of the CA it trusts in, as it
    writes it from `app`: the name, the length, the DER, padded to a word."""
    at = app.find(CA_NAME)
    record = app[at:at + 34 + struct.unpack_from("<H", app, at + 32)[0]]
    record += b"\0" * (-len(record) % 4)
    return record.ljust(stores.SECTOR, b"\xff")


def account_key(identity: Identity) -> str:
    """The key of the made-up account the test flash is paired to (its
    settings' userApikey). Not the device's own, as public_dump.py's ESP32
    accounts are: eWeLink answers 3.8.2's register with the account's key, and
    it takes no answer with its own key in it."""
    return identity.apikey.replace("-8000-", "-8001-")


class NoSonoffApp(Exception):
    """The flash holds no Sonoff app whose stores, or earlier record, can be read."""


def knows_record(app: bytes) -> bool:
    """Whether `app` is one that reads the earlier record, by the record's
    word in its code. Those that keep the stores do too: a record is what
    `app` keeps only where it carries no key. This tool's installer reads it
    as well, and keeps none."""
    return app[:1] == b"\xea" and RECORD_WORD in app and not sonoff.holds_installer(app)


def held(flash: bytes, *apps: bytes) -> tuple[dict, dict]:
    """The settings and the factory record `flash` holds, under the names the
    stores give them: the stores', under the key one of `apps` carries, or the
    earlier record's (esp8266_record.kept). ValueError where it holds neither."""
    if record.kept(flash, apps) == record.RECORD:
        settings = record.read(record.live(flash))
        return settings, {name: settings.pop(name) for name in record.FACTORY}
    key = stores.key_of(flash, apps)
    settings, factory = (stores.read(stores.current(flash, at), key) for at in (stores.SETTINGS, stores.FACTORY))
    return settings, factory


def stub_device(flash: bytes) -> dict:
    """The device's record at the local stub, as eWeLink's account holds it,
    from the stores of the Sonoff app in its user1 slot, or the earlier record
    it keeps in their place: its id, its account's key, its own (the LAN key),
    its model and MAC, and its uiid: where its factory record has none, as one
    written before the firmware kept it (the Dual R2's, the Mini R2's) and
    every earlier record, -1, what 3.8.2 itself takes for the field missing.
    An earlier record holds no account: it is given the made-up one of the
    instance its MAC names. NoSonoffApp if the slot holds no app, or the flash
    none of its records, that this reads."""
    app = flash[USER1:USER1 + SLOT_LIMIT]
    try:
        settings, factory = held(flash, app)
        if "userApikey" not in settings and not knows_record(app):
            raise ValueError("an earlier settings record, and no app that reads it")
    except ValueError as e:
        raise NoSonoffApp(f"no Sonoff app with its stores in user1: {e}") from e
    return {"deviceid": factory["deviceid"],
            "apikey": settings["userApikey"] if "userApikey" in settings
            else account_key(made_up(int(factory["sta_mac"][-2:], 16))),
            "devicekey": factory["factory_apikey"], "model": factory["device_model"],
            "uiid": factory.get("uiid", -1), "staMac": factory["sta_mac"], "name": "ESP8266 (stub)"}


def nobodys(value: str) -> bool:
    """Whether a value of the donor's stores is nobody's: one a readout's
    scrub made up (anonymise.made_up, and MADE_UP_MAC and its soft AP's), so
    the copies of it the scrub left elsewhere in a readout's copy name no one."""
    made = anonymise.mac_bytes(anonymise.MADE_UP_MAC)
    return value == anonymise.made_up(value) or anonymise.mac_bytes(value) in (made, bytes([made[0] | 2]) + made[1:])


def with_stores(flash: bytes, app: bytes, identity: Identity,
                dispatch: tuple[str, int] = rewrite_nvs.DISPATCH, model: str | None = None,
                own: bytes = b"") -> bytes:
    """The donor's stores with its identity made up, the home Wi-Fi and the
    `dispatch` address in its settings: both copies of each, as the firmware
    writes them. For an app that keeps the earlier record in their place, one
    that carries no key they read under but knows the record (knows_record),
    they are that record, both copies, made from the same fields (as_record):
    the donor's, read by its `own` app. Refused where a copy of a value it
    replaced is left anywhere in the flash, but one that is nobody's (nobodys).

    An app refuses a factory record whose model it does not name; an earlier
    app names none, and reports the record's. So the record is given the first
    of these the app names, or simply the first where it names none: `model`,
    the device's own, where given; the model the donor's record had; the first
    the app names."""
    try:
        key = stores.find_key(app, stores.current(flash, stores.SETTINGS))
    except ValueError:
        if not knows_record(app):
            raise
        key = None
    settings, factory = held(flash, app, own)
    # The MACs as the donor writes them (its case), the soft AP's with the local bit.
    mac = identity.mac.upper() if factory["sta_mac"].isupper() else identity.mac
    ap_mac = f"{int(mac[:2], 16) | 2:02{'X' if mac.isupper() else 'x'}}{mac[2:]}"
    deviceid = factory["deviceid"]
    # What is empty is nobody's, and is in every flash: a device never paired has no LAN key.
    replaced = {old: new for old, new in ((deviceid, identity.deviceid), (factory["factory_apikey"], identity.apikey),
                                          (factory["sta_mac"], mac), (factory["sap_mac"], ap_mac),
                                          (settings.get("lanPwd"), identity.apikey)) if old}
    factory = {k: replaced.get(v, v) if isinstance(v, str) else v for k, v in factory.items()}
    models = app_models(app)
    if model and (model in models or not models):
        factory["device_model"] = model
    elif models and factory["device_model"] not in models:
        factory["device_model"] = models[0]
    # Its own network's name is made from its device id (ITEAD-<deviceid>), where it has one.
    settings = {k: v.replace(deviceid, identity.deviceid) if isinstance(v, str) and deviceid else v
                for k, v in settings.items()}
    if settings.get("userApikey"):
        replaced[settings["userApikey"]] = account_key(identity)
    settings.update(staSsid=public_dump.HOME_WIFI[0], staPwd=public_dump.HOME_WIFI[1], lanPwd=identity.apikey,
                    userApikey=account_key(identity), distorHost=dispatch[0], distorPort=dispatch[1])
    if key is None:
        out = bytearray(as_record(flash, {**settings, **factory}))
    else:
        out = bytearray(flash)
        for at in stores.SETTINGS:
            out[at:at + stores.SECTOR] = stores.written(settings, key)
        for at in stores.FACTORY:
            out[at:at + stores.SECTOR] = stores.written(factory, key)
    for old, new in replaced.items():
        if nobodys(old) or old == new:
            continue
        # A MAC's bytes too, as the earlier record holds them.
        if any(form in out for form in (old.encode(), old.encode().hex().encode(), anonymise.mac_bytes(old)) if form):
            raise SystemExit("a copy of the donor's identity is left in the flash: not written")
    return bytes(out)


def as_record(flash: bytes, fields: dict) -> bytes:
    """`flash` with `fields` kept in the earlier record, not the stores: both
    copies, the first live, no access point's MAC nor the server's address once
    resolved in them, and no factory record beside them. What firmware that
    kept the stores left in RUNNING is erased: it is laid out for that firmware
    alone. What the model's own needs there is put in its place (RAN)."""
    sector = record.written({**fields, "staBssid": mac_text(bytes(6)), "staBssidSet": 0, "distorLastIp": 0})
    out = bytearray(flash)
    if not record.holds(flash):
        for at in (*stores.FACTORY, *RUNNING):
            out[at:at + record.SECTOR] = b"\xff" * record.SECTOR
        if ran := RAN.get(fields["device_model"]):
            out[RUNNING[0]:RUNNING[0] + len(ran)] = ran
            out[RUNNING[2]] = 0   # the first copy is live
    for at in record.COPIES:
        out[at:at + record.SECTOR] = sector
    out[record.FLAG:record.FLAG + record.SECTOR] = b"\0".ljust(record.SECTOR, b"\xff")
    return bytes(out)


def built(donor: bytes, user1: bytes, identity: Identity | None = None, ca_pem: bytes | None = None,
          model: str | None = None) -> bytes:
    """The donor's flash with `user1` in its user1 slot, the rest of the slot
    erased, its identity made up and its home Wi-Fi the emulator's; with
    `ca_pem`, the stub's device, trusting that CA; its factory record naming
    `model` where `user1` names it or none (with_stores). The rest of the flash is
    the donor's: what its user2 slot holds, and which slot its boot
    parameter starts. It is on a flash chip as large as `donor` is, which may be
    more than its header says."""
    identity = identity or made_up()
    dispatch = rewrite_nvs.DISPATCH
    if ca_pem is not None:
        user1, dispatch = trusting(user1, ca_pem), STUB_DISPATCH
    if len(donor) < esp8266_boot.layout(donor).size:
        raise SystemExit(f"the donor is {len(donor):,} bytes, not the {esp8266_boot.layout(donor).size:,} its header "
                         "says")
    if len(donor) != size_of(emulated_flash_id(len(donor))):
        raise SystemExit(f"the donor is {len(donor):,} bytes: no flash chip is that large")
    if not user1.startswith(b"\xea") or len(user1) > SLOT_LIMIT:
        raise SystemExit("not an app for user1: an ea image of at most 0x73000 bytes")
    flash = bytearray(donor)
    flash[USER1:USER1 + SLOT_LIMIT] = b"\xff" * SLOT_LIMIT
    flash[USER1:USER1 + len(user1)] = user1
    if ca_pem is not None:
        flash[CA_SECTOR:CA_SECTOR + stores.SECTOR] = ca_sector(user1)
    return with_stores(anonymised(bytes(flash), bytes.fromhex(identity.mac.replace(":", ""))), user1, identity,
                       dispatch, model, own=donor[USER1:USER1 + SLOT_LIMIT])


def unprobed(flash: bytes) -> bytes:
    """`flash` with a boot.bin the probe was not run on: sector 0's last
    byte, padding past the image boot.bin runs, 0xFF made 0x00. Its hash
    (esp8266_boot.sector_hash) is then none PROBE_TESTED knows, so a
    conversion takes option A (esp8266_boot.start_plan), while nothing
    boot.bin runs changes. Refused where the sector's last 16 bytes are not
    all 0xFF: then they are not padding."""
    last = esp8266_boot.SECTOR - 1
    if flash[last - 15:last + 1] != b"\xff" * 16:
        raise SystemExit("sector 0 does not end in 16 bytes of 0xFF padding: its last byte is not padding to change")
    return flash[:last] + b"\0" + flash[last + 1:]


def on_user2(flash: bytes, user2: bytes, ca_pem: bytes | None = None) -> bytes:
    """`flash` as after Sonoff's own update from user1 to user2: `user2`, an
    app linked for user2, in the user2 slot (esp8266_boot.layout), the rest
    of the slot erased; with `ca_pem`, trusting that CA as `built` makes
    user1 trust it; and the boot parameter naming user2 in normal mode
    (esp8266_boot.normal), as the SDK saves it: the live copy of its
    parameters, changed, written to the other copy, then the flag sector's
    first byte naming that copy, and its check of it where it keeps one
    (esp8266_sdk). user1 is left as it is, as an update
    leaves the older app there; the stores are the same either way."""
    if ca_pem is not None:
        user2 = trusting(user2, ca_pem)
    at = esp8266_boot.layout(flash)
    if not user2.startswith(b"\xea") or len(user2) > SLOT_LIMIT:
        raise SystemExit("not an app for user2: an ea image of at most 0x73000 bytes")
    out = bytearray(flash)
    out[at.user2:at.user2 + SLOT_LIMIT] = b"\xff" * SLOT_LIMIT
    out[at.user2:at.user2 + len(user2)] = user2
    live, other = esp8266_boot.live_params(flash), esp8266_boot.other_params(flash)
    out[other:other + stores.SECTOR] = esp8266_boot.normal(flash[live:live + stores.SECTOR], user2=True)
    copy = at.params.index(other)
    out[at.flag] = copy
    if out[at.flag + 4:at.flag + 8] == esp8266_sdk.MAGIC:   # its check of that copy, which the change made wrong
        out[at.flag + esp8266_sdk.CHECKS[copy]] = esp8266_sdk.check(bytes(out[other:other + stores.SECTOR]))
    return bytes(out)


def readout_app(copy: bytes) -> bytes:
    """The Sonoff app a readout's copy holds in its user1 slot, whole, its
    stores read under its key (stub_device): what --readout keeps. Refused
    where there is none: a copy read on user2, or of a device converted."""
    try:
        stub_device(copy)
        return copy[USER1:USER1 + esp8266_image.ea_size(copy, USER1)]
    except (NoSonoffApp, ValueError) as e:
        raise SystemExit(f"the readout's copy holds no Sonoff app in user1 to start ({e})") from e


def from_readout(copy: bytes, identity: Identity | None = None, ca_pem: bytes | None = None) -> bytes:
    """A readout's copy (esp8266_scrub.py's, a readout.tar's flash.bin)
    made a device of emulator instance N, as built makes the public donor
    one: its own Sonoff app kept (readout_app), its MAC, its chip seal and
    its stores made the instance's, on the emulator's Wi-Fi. Its seal names
    the made-up MAC's chip and the device's own flash chip, which the
    emulator's flash is not unless the copy was read in the emulator: so it
    starts there only made again so. Its flash is as large as the device's own
    chip (on_its_chip). Refused where it is sealed for no chip (sealed_for)."""
    try:
        whole = on_its_chip(copy)
    except ValueError as e:
        raise SystemExit(f"the readout's copy is sealed for no chip ({e}): Sonoff's firmware on it starts on none") \
            from e
    return built(whole, readout_app(copy), identity, ca_pem)


def options(args: list[str], names: tuple[str, ...],
            switches: tuple[str, ...] = ()) -> tuple[dict[str, str], list[str]] | None:
    """`args`' leading options among `names`, each with its value, and among
    `switches`, which take none (given as ""), and what follows; None for one
    given twice or with no value, or an option among what follows (never the
    name of a file to write)."""
    given: dict[str, str] = {}
    while args and args[0] in names + switches:
        if args[0] in given:
            return None
        if args[0] in switches:
            given[args[0]], args = "", args[1:]
            continue
        if len(args) < 2 or args[1].startswith("-"):
            return None
        given[args[0]], args = args[1], args[2:]
    if any(a.startswith("-") for a in args):
        return None
    return given, args


def instance_of(given: dict[str, str]) -> int | None:
    """--instance's number, 0 when it is not given; None when it is not one."""
    value = given.get("--instance", "0")
    return int(value) if value.isdigit() and int(value) <= 0xff else None


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args in (["-h"], ["--help"]):
        print(__doc__)
        return 0
    if args == ["--home-wifi"]:
        print("\n".join(public_dump.HOME_WIFI))
        return 0
    if len(args) == 2 and args[0] == "--otp-mac" and args[1].isdigit() and int(args[1]) <= 0xff:
        print(otp_mac(int(args[1])))
        return 0
    if args[:1] == ["--stub-device"] and len(args) >= 2 and not args[1].startswith("-"):
        parsed = options(args[2:], ("--instance", "--device"))
        kind = kinds.find(parsed[0].get("--device")) if parsed else None
        if parsed and not parsed[1] and instance_of(parsed[0]) is not None \
                and (kind is not None or "--device" not in parsed[0]):
            try:
                device = stub_device(Path(args[1]).read_bytes())
            except NoSonoffApp as e:
                print(f"{args[1]}: {e}", file=sys.stderr)
                return NO_SONOFF_APP
            if "--instance" in parsed[0] and device["staMac"].lower() != otp_mac(instance_of(parsed[0])):
                print(f"{args[1]}: its MAC is {device['staMac']}, not instance {parsed[0]['--instance']}'s chip's "
                      f"({otp_mac(instance_of(parsed[0]))}): made for another instance", file=sys.stderr)
                return OTHER_INSTANCE
            if kind is not None:
                device["productModel"] = kind.example_product_model
            print(json.dumps(device))
            return 0
    if len(args) == 2 and args[0] == "--sealed-for" and not args[1].startswith("-"):
        try:
            mac, flash_id = sealed_for(Path(args[1]).read_bytes())
        except (OSError, ValueError) as e:
            print(f"{args[1]}: {e}", file=sys.stderr)
            return 1
        print(f"{mac_text(mac)}\n0x{flash_id:06x}")
        return 0
    parsed = options(args, ("--instance", "--device", "--model", "--app", "--readout", "--trust-ca"),
                     ("--user2", "--unprobed"))
    # What is left is OUT alone. An option there is a mistake, never the name
    # of the flash to write. A readout's copy keeps its own app: no other is
    # given, nor a user2. An app of yours has no user2 published beside it.
    # A model's release is an app and a model already.
    kind = kinds.find(parsed[0].get("--device")) if parsed else None
    if not parsed or len(parsed[1]) > 1 or instance_of(parsed[0]) is None \
            or ("--device" in parsed[0] and kind is None) \
            or ("--model" in parsed[0] and (parsed[0]["--model"] not in RELEASES
                                            or {"--device", "--app", "--readout"} & parsed[0].keys())) \
            or ("--readout" in parsed[0] and ("--app" in parsed[0] or "--device" in parsed[0])) \
            or ("--user2" in parsed[0] and ("--app" in parsed[0] or "--readout" in parsed[0])):
        print(__doc__, file=sys.stderr)
        return 2
    given, rest = parsed
    instance = instance_of(given)
    ca_pem = Path(given["--trust-ca"]).read_bytes() if "--trust-ca" in given else None
    if "--readout" in given:
        flash = from_readout(Path(given["--readout"]).read_bytes(), made_up(instance), ca_pem)
    else:
        model = kind.stock_model if kind else given.get("--model")
        published = release(kind) if kind else RELEASES[model or "PSF-B01-GL"]
        app = Path(given["--app"]).read_bytes() if "--app" in given else public_dump.fetched(published.user1)
        base = one_flash(public_dump.fetched(donor(kind, model)))
        flash = built(base.ljust(chip_size(model, base), b"\xff"), app, made_up(instance), ca_pem=ca_pem, model=model)
        if "--user2" in given:
            flash = on_user2(flash, public_dump.fetched(published.user2), ca_pem)
    if "--unprobed" in given:
        flash = unprobed(flash)
    out = Path(rest[0]) if rest else instance_out(instance)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(flash)
    print(out)
    return 0


def instance_out(instance: int) -> Path:
    """Where instance N's test flash is written by default."""
    return OUT if instance == 0 else OUT.with_name(f"flash-{instance}.bin")


if __name__ == "__main__":
    sys.exit(main())
