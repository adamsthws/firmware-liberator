"""Tasmota's settings record, as the pinned release lays it out.

On ESP32, Tasmota loads its settings at boot from NVS (namespace "main", key
"Settings") and uses them whenever `cfg_holder` matches; otherwise it starts
from defaults with no Wi-Fi and raises its setup network.  A record carrying the
home Wi-Fi therefore lets a freshly installed Tasmota join it straight away.

The record here is a *template*: Tasmota's own defaults with the Wi-Fi fields
blanked, captured once from a device running Tasmota.  On the way from Sonoff's
firmware this computer fills in the Wi-Fi, the device's name and SetOption127,
and puts the record in an NVS of its own (`nvs`), which the helper writes where
Tasmota's layout keeps its settings: official Safeboot joins the Wi-Fi with it
and takes official Tasmota, which starts on it too.

Layout: tasmota/include/tasmota_types.h and tasmota.h at commit db3ae7e.
Algorithms: settings.ino (GetCfgCrc32, SettingsUpdateText, SettingsBufferXor).
"""

from __future__ import annotations

import struct
from typing import TYPE_CHECKING

from tools.espressif import chips, nvs_image

if TYPE_CHECKING:
    from pathlib import Path

SIZE = 4096

CFG_HOLDER = 4617                # my_user_config.h
CONFIG_FILE_XOR = 0x5A           # backups are XORed with this + offset
TEXT_POOL = 0x017                # char text_pool[...]
TEXT_POOL_SIZE = 699             # settings_text_size
SET_STASSID1, SET_STASSID2, SET_STAPWD1, SET_STAPWD2 = 4, 5, 6, 7
# Its name on the network, and its setup network's.  The template has
# Tasmota's own default, WIFI_HOSTNAME "%s-%04d" (tasmota-ABCDEF-1234).
SET_HOSTNAME = 8
IPV4_ADDRESS = 0x544             # ip, gateway, mask, dns1, dns2; ip 0.0.0.0 = DHCP
# my_user_config.h defaults.  With DHCP Tasmota records the gateway and DNS it
# was given here, so a template gets these back rather than the source network's.
IPV4_DEFAULTS = bytes([0, 0, 0, 0, 192, 168, 1, 1, 255, 255, 255, 0, 192, 168, 1, 1, 0, 0, 0, 0])
WIFI_CHANNEL = 0xF09             # last channel, used for a quick reconnect
WIFI_BSSID = 0xF0A               # last access point's address (6 bytes)
CONFIG_VERSION = 0xF36           # chip family; Tasmota refuses a restore otherwise
FLAG3 = 0x3A0                    # SOBitfield3: SetOption50 to 81
NO_POWER_CYCLE_RESET = 1 << 15   # SetOption65: no settings reset after quick power cycles
FLAG5 = 0xFB4                    # SOBitfield5: SetOption114 to 145
WIFI_NO_SLEEP = 1 << 13          # SetOption127: Wi-Fi never in modem sleep
ESP32C3 = 4
CRC32 = 0xFFC                    # over everything before it
SSID_MAX, PASSWORD_MAX = 32, 64
HOSTNAME_MAX = 32                # TasmotaGlobal.hostname[33]

# The release the template was captured from: official Tasmota 15.6.0, at
# commit db3ae7e0276fdc38b7aeb241a2a8e33d8ffd6892. A later release takes it as long
# as its cfg_holder is CFG_HOLDER (tools/repo/update_firmware.py checks the
# pinned release's), and moves the record on to its own layout as it loads it
# (SettingsDelta). Seen in the emulator, on both chips: official Safeboot
# 16.0.0 took the Wi-Fi and SetOption127 from a record made from it
# (docs/espressif-research.md). See archive/docs/reference/automatic-wifi.md.
TEMPLATE_VERSION = 0x0F060000
# Where Tasmota keeps the record in NVS: SettingsLoad's namespace and key.
NVS_NAMESPACE, NVS_KEY = "main", "Settings"


class SettingsError(ValueError):
    pass


def crc32(data: bytes) -> int:
    """Tasmota's GetCfgCrc32: reflected 0xEDB88320, initial 0, inverted at the end."""
    crc = 0
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ (0xEDB88320 if crc & 1 else 0)
    return ~crc & 0xFFFFFFFF


def holder(settings: bytes) -> int:
    return struct.unpack_from("<H", settings, 0)[0]


def version(settings: bytes) -> int:
    """TASMOTA_VERSION of the firmware that wrote the record, e.g. 0x0F010000."""
    return struct.unpack_from("<I", settings, 8)[0]


def version_text(value: int) -> str:
    return ".".join(str((value >> shift) & 0xFF) for shift in (24, 16, 8, 0))


def decode_backup(data: bytes) -> bytes:
    """The settings record from a Tasmota backup (`/dl`, a .dmp file)."""
    if len(data) < SIZE:
        raise SettingsError(f"a backup is at least {SIZE} bytes, this is {len(data)}")
    start = 18 if len(data) > SIZE else 2  # larger backups have a 16-byte file header
    plain = bytearray(data)
    for index in range(start, len(plain)):
        plain[index] ^= (CONFIG_FILE_XOR + index) & 0xFF
    record = bytes(plain[16 : 16 + SIZE]) if len(data) > SIZE else bytes(plain)
    return record


def encode_backup(settings: bytes) -> bytes:
    """A record as a restorable backup file (no extra driver files)."""
    _require_size(settings)
    data = bytearray(settings)
    for index in range(2, len(data)):
        data[index] ^= (CONFIG_FILE_XOR + index) & 0xFF
    return bytes(data)


def text(settings: bytes, index: int) -> str:
    """Entry `index` of the text pool (Tasmota's SettingsText)."""
    pool = settings[TEXT_POOL : TEXT_POOL + TEXT_POOL_SIZE]
    start = 0
    for _ in range(index):
        start = pool.index(b"\0", start) + 1
    return pool[start : pool.index(b"\0", start)].decode("utf-8", errors="replace")


def with_text(settings: bytes, index: int, value: str) -> bytes:
    """Replace entry `index` as Tasmota's SettingsUpdateText does: shift, never overflow."""
    encoded = value.encode("utf-8")
    if b"\0" in encoded:
        raise SettingsError("a setting cannot contain a NUL character")
    pool = settings[TEXT_POOL : TEXT_POOL + TEXT_POOL_SIZE]
    start = 0
    for _ in range(index):
        start = pool.index(b"\0", start) + 1
    end = pool.index(b"\0", start)
    rebuilt = pool[:start] + encoded + pool[end:]
    if any(rebuilt[TEXT_POOL_SIZE:]):
        raise SettingsError(f"no room in Tasmota's text settings for {len(encoded)} more bytes")
    rebuilt = rebuilt[:TEXT_POOL_SIZE].ljust(TEXT_POOL_SIZE, b"\0")
    return settings[:TEXT_POOL] + rebuilt + settings[TEXT_POOL + TEXT_POOL_SIZE :]


def with_crc(settings: bytes) -> bytes:
    _require_size(settings)
    return settings[:CRC32] + struct.pack("<I", crc32(settings[:CRC32]))


def problems(settings: bytes, config_version: int = ESP32C3) -> list[str]:
    """Why Tasmota would not take this record, if it would not: for an ESP32-C3,
    or the chip family `config_version` names."""
    if len(settings) != SIZE:
        return [f"the record is {len(settings)} bytes, not {SIZE}"]
    found = []
    if holder(settings) != CFG_HOLDER:
        found.append(f"cfg_holder is {holder(settings)}, not {CFG_HOLDER}")
    if settings[CONFIG_VERSION] != config_version:
        found.append(f"it is for chip family {settings[CONFIG_VERSION]}, not "
                     f"{'ESP32-C3' if config_version == ESP32C3 else config_version}")
    if struct.unpack_from("<I", settings, CRC32)[0] != crc32(settings[:CRC32]):
        found.append("its checksum does not match")
    try:
        for index in (SET_STASSID1, SET_STASSID2, SET_STAPWD1, SET_STAPWD2):
            text(settings, index)
    except ValueError:
        found.append("its text settings are not in Tasmota's format")
    return found


def taken(sector: bytes) -> bool:
    """Whether Tasmota on an ESP8266, reading `sector` for its settings as it
    starts, takes it for a record (SettingsLoad): its checksum, neither all
    0 nor all 1 bits, that of the rest. Taken, the one with the highest
    save_flag of all it reads is loaded, and one whose cfg_holder is not
    CFG_HOLDER then starts Tasmota on its defaults, with no Wi-Fi."""
    if len(sector) != SIZE:
        return False
    crc = struct.unpack_from("<I", sector, CRC32)[0]
    return crc not in (0, 0xFFFFFFFF) and crc == crc32(sector[:CRC32])


def make_template(settings: bytes) -> bytes:
    """Strip everything that identifies a network: Wi-Fi, last AP, addresses (DHCP on)."""
    record = settings
    for index in (SET_STASSID1, SET_STASSID2, SET_STAPWD1, SET_STAPWD2):
        record = with_text(record, index, "")
    record = (record[:WIFI_CHANNEL] + bytes(7) + record[WIFI_CHANNEL + 7 :])  # channel + BSSID
    record = (record[:IPV4_ADDRESS] + IPV4_DEFAULTS
              + record[IPV4_ADDRESS + len(IPV4_DEFAULTS) :])
    return with_crc(record)


def fill(template: bytes, ssid: str, password: str) -> bytes:
    """The template with one Wi-Fi network in it, ready for Tasmota."""
    if not 0 < len(ssid.encode()) <= SSID_MAX:
        raise SettingsError(f"a Wi-Fi name is 1 to {SSID_MAX} bytes")
    if len(password.encode()) > PASSWORD_MAX:
        raise SettingsError(f"a Wi-Fi password is at most {PASSWORD_MAX} bytes")
    record = with_text(template, SET_STASSID1, ssid)
    record = with_text(record, SET_STAPWD1, password)
    return with_crc(record)


def named(template: bytes, hostname: str) -> bytes:
    """The template with `hostname` for Tasmota's name.

    Only a name written out: Tasmota takes one with a format in it (a %) for
    its own default instead, at every start (tasmota.ino, setup()).
    """
    if not 0 < len(hostname.encode()) <= HOSTNAME_MAX or "%" in hostname:
        raise SettingsError(f"a Tasmota name is 1 to {HOSTNAME_MAX} bytes, with no %")
    return with_crc(with_text(template, SET_HOSTNAME, hostname))


def awake(template: bytes) -> bytes:
    """The template with Tasmota's Wi-Fi kept out of modem sleep (SetOption127 1).

    Tasmota otherwise lets the radio sleep between the router's beacons
    (support_wifi.ino WiFiSetSleepMode, with its default Sleep 50), and a router
    that holds the device's frames badly meanwhile stalls a long transfer until
    it is cut off. Every device the tool converts is on mains, so the sleep
    saves nothing. Tasmota applies it each time it joins the network.
    """
    _require_size(template)
    flags = struct.unpack_from("<I", template, FLAG5)[0] | WIFI_NO_SLEEP
    return with_crc(template[:FLAG5] + struct.pack("<I", flags) + template[FLAG5 + 4:])


def no_power_cycle_reset(template: bytes) -> bytes:
    """The template with Tasmota's quick-power-cycle reset turned off
    (SetOption65 1), as Tasmota lite on an ESP8266 is given it: there the
    counter's sector lies where Tasmota's own update stages its new image,
    and the erase it makes 8 s after each start would take a sector of that
    image with it (tools/espressif/esp8266_tasmota.py). With it off,
    UpdateQuickPowerCycle returns before touching its sector (settings.ino,
    16.0.0). F4 puts Tasmota's default back on the full build.
    """
    _require_size(template)
    flags = struct.unpack_from("<I", template, FLAG3)[0] | NO_POWER_CYCLE_RESET
    return with_crc(template[:FLAG3] + struct.pack("<I", flags) + template[FLAG3 + 4:])


def _require_size(settings: bytes) -> None:
    if len(settings) != SIZE:
        raise SettingsError(f"the record is {len(settings)} bytes, not {SIZE}")


# The ESP32-C3's template was published before a chip's files named it. One
# captured at another release is named as every other chip's is
# (tests/repo/test_firmware_pins.py holds each published file to the rule).
UNNAMED_TEMPLATE_VERSION = 0x0F060000


def template_path(root, chip: chips.Chip = chips.ESP32C3) -> "Path":
    from pathlib import Path
    unnamed = chip is chips.ESP32C3 and TEMPLATE_VERSION == UNNAMED_TEMPLATE_VERSION
    family = "" if unnamed else f"{chip.key}-"
    return Path(root) / "artifacts" / f"tasmota-settings-template-{family}{version_text(TEMPLATE_VERSION)}.bin"


def load_template(root, chip: chips.Chip = chips.ESP32C3) -> tuple[bytes | None, str]:
    """The saved template for `chip`, if it is one Tasmota takes, else None and
    why not."""
    path = template_path(root, chip)
    if not path.exists():
        return None, "no Tasmota settings template has been captured yet"
    template = path.read_bytes()
    found = problems(template, chip.config_version)
    if version(template) != TEMPLATE_VERSION:
        found.append(f"it is from Tasmota {version_text(version(template))}")
    if not found and (text(template, SET_STASSID1) or text(template, SET_STAPWD1)):
        found.append("it still has Wi-Fi details in it")
    if found:
        return None, "the saved template is not usable: " + "; ".join(found)
    return template, ""


def nvs(record: bytes, size: int) -> bytes:
    """An NVS partition of `size` bytes holding `record` alone, where Tasmota
    loads its settings from (NVS_NAMESPACE, NVS_KEY)."""
    _require_size(record)
    return nvs_image.build([nvs_image.Item(NVS_NAMESPACE, NVS_KEY, "blob", record)], size)
