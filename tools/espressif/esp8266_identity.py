"""An ESP8266 device's Sonoff identity: what of Sonoff's stores makes it the
device its eWeLink account knows, kept so that the device can go back to
Sonoff's firmware with no backup on the computer - the ESP8266's side of
sonoff_identity.py, whose record keeps it.

It is the factory record Sonoff's firmware keeps at 0xF9000 and 0xFA000
(esp8266_stores.py), about 200 bytes of JSON: the device's id (`deviceid`),
its key (`factory_apikey`), its model (`device_model`), its kind (`uiid`)
and its MACs. Not the settings record at 0x78000, which holds the Wi-Fi,
the account the device is paired to and the dispatch address: going back,
those are the run's and the account's, as on every family (stores).
A device whose firmware keeps the earlier record instead (esp8266_record.py)
has the same fields there, but for its `uiid`, and is kept alike
(from_earlier).

It is kept in the record an ESP32's identity is, made and read by the same
code (sonoff_identity.from_factory, to_record, from_record), holding the
factory record as JSON where an ESP32's holds NVS entries
(sonoff_identity's docstring says how else the chips differ). No sector of a 1 MB ESP8266 outlasts both Tasmota's
and ESPHome's own updates and settings, so the tool keeps it in the
settings of the firmware it installs, both at 0xFB000 and the sectors
below it (docs/espressif-research.md, "Keeping the identity on an
ESP8266"): in Tasmota's, as text (sonoff_identity.to_text) in its Rule3,
which Tasmota keeps whole through its updates and settings saves; in
ESPHome's, as its bytes, ending where the bytes its preferences keep end
(ESPHOME_BYTES), which ESPHome loads and writes back whole and the
device's ESPHome from this project never reaches (esphome_own). Either way it is found by
what it says it is, wherever it is (find). Where it is kept is written and
read by one function each: tasmota_rule and tasmota_command,
esphome_settings; find.

Where the device has none, it is rebuilt from the device's eWeLink account
record (from_account): its id, its key, its model and its kind. What the
record lacks - the MACs - the device's chip says.
"""

from __future__ import annotations

import re

try:
    from tools.espressif import esp8266_record, esp8266_seal, esp8266_stores as stores
    from tools.espressif.sonoff_identity import (Identity, IdentityError, from_factory, to_record, to_text,
                                                 whole_records)
except ModuleNotFoundError:  # run as a script from tools/
    import esp8266_seal  # type: ignore[no-redef]
    import esp8266_stores as stores  # type: ignore[no-redef]
    import esp8266_record  # type: ignore[no-redef]  # after the stores', which lets it find tools/
    from sonoff_identity import (Identity, IdentityError, from_factory, to_record,  # type: ignore[no-redef]
                                 to_text, whole_records)

# Where each firmware keeps its settings, which hold the record: Tasmota's
# EEPROM sector and the seven it rotates through below it (settings.ino,
# 16.0.0: 0xF4000 to 0xFB000 on 1 MB), and ESPHome's preferences, its
# sector at 0xFB000 (_SPIFFS_end on eagle.flash.1m.ld). SETTINGS_SPAN reads
# them all.
SETTINGS_AT = 0xFB000
SETTINGS_SPAN = (0xF4000, SETTINGS_AT + stores.SECTOR)
# Each of those sectors, the highest - where Tasmota reads first - first.
SETTINGS_SECTORS = tuple(range(SETTINGS_AT, SETTINGS_SPAN[0] - 1, -stores.SECTOR))
# Tasmota's rule the record is kept in: Rule3, its third (settings.h's
# rules[MAX_RULE_SETS][MAX_RULE_SIZE] at 0x800), kept as plain text where it
# is shorter than MAX_RULE_SIZE (SetRule, xdrv_10_rules.ino).
TASMOTA_RULE = 3
TASMOTA_RULES_AT, TASMOTA_RULE_SIZE, TASMOTA_RULE_SETS = 0x800, 512, 3
TASMOTA_RULE_NAME = f"Rule{TASMOTA_RULE}"   # as its commands name it
# ESPHome's preferences on an ESP8266 with restore_from_flash (this
# project's): the first 128 words - 512 bytes - of their sector, read whole
# at its start and written back whole at each save (esp8266/preferences.cpp,
# setup and sync), each preference given the next words in the order it is
# made (preference_words). The record ends where they end.
ESPHOME_BYTES = 512


def preference_words(size: int) -> int:
    """The words ESPHome gives a preference of `size` bytes: its value's,
    rounded up, and a checksum's (make_preference in esp8266/preferences.cpp,
    rtc_pref_bytes_to_words in core/preferences_rtc.h; update_firmware.py's
    ESPHOME_INTERNALS holds each build's ESPHome to both)."""
    return (size + 3) // 4 + 1


# What this project's ESP8266 ESPHome takes of them, from the first: its
# Wi-Fi's two records (wifi_component.h's SavedWifiSettings, a name of 33 bytes
# and a password of 65), then what its entities and globals save. The S20's
# (devices/sonoff-s20/esphome.yaml) saves its relay's state, its power-on choice
# and its inching, two words each: 58 words, 232 bytes, as seen in the emulator
# (docs/espressif-research.md). The words each kind's saves are its Kind's
# esphome_saved_words, which tests/repo/test_esp8266_identity_room.py counts
# in its config, so the record never reaches into that kind's.
ESPHOME_WIFI_WORDS = 2 * preference_words(33 + 65)


def esphome_own(saved_words: int) -> int:
    """The bytes of its preferences an ESPHome whose entities and globals save
    `saved_words` takes, from the first."""
    return 4 * (ESPHOME_WIFI_WORDS + saved_words)


def esphome_room(saved_words: int) -> int:
    """The room the record has in the preferences of an ESPHome whose entities
    and globals save `saved_words`, past ESPHome's own."""
    return ESPHOME_BYTES - esphome_own(saved_words)


def from_stores(flash: bytes, *apps: bytes) -> Identity | None:
    """The identity in a flash holding Sonoff's stores, read under the key
    the first of `apps` that holds one carries (esp8266_stores.read_store);
    None where it holds no factory record, or no app that reads (cut short,
    say)."""
    try:
        return from_factory(stores.read_store(flash, stores.FACTORY, apps))
    except (ValueError, IdentityError):
        return None


def from_earlier(flash: bytes) -> Identity | None:
    """The identity in a flash holding Sonoff's earlier record
    (esp8266_record): the fields the stores keep in their factory record, so
    it is kept, and found again, as theirs is. None where the live copy is no
    record, or lacks one the firmware needs."""
    try:
        fields = esp8266_record.read(esp8266_record.live(flash))
        return from_factory({name: fields[name] for name in esp8266_record.FACTORY})
    except (ValueError, IdentityError):
        return None


def chip_of(identity: Identity) -> int | None:
    """The chip id the MAC an ESP8266's factory record names makes
    (esp8266_seal.chip_id), the chip it was made on; None where it names
    none, or it is no ESP8266's."""
    try:
        mac = str(identity.factory["sta_mac"])
    except (IdentityError, KeyError):
        return None
    return esp8266_seal.chip_id(mac) if re.fullmatch(r"[0-9A-Fa-f]{2}([:-]?[0-9A-Fa-f]{2}){5}", mac) else None


def from_account(device: dict, mac: str) -> Identity:
    """The identity rebuilt from the device's eWeLink account record: its id
    (deviceid), its key (devicekey, which is the factory record's
    factory_apikey) and extra's model and uiid; and its MACs from the
    chip's, `mac`, the soft AP's with the locally administered bit set, as
    the SDK makes it."""
    extra = device.get("extra") or {}
    if not (device.get("deviceid") and device.get("devicekey") and extra.get("model") and extra.get("uiid")):
        raise IdentityError("the eWeLink record lacks the device's id, key, model or kind")
    return from_factory({"device_model": extra["model"], "deviceid": device["deviceid"],
                         "factory_apikey": device["devicekey"], "sta_mac": mac, "sap_mac": soft_ap_mac(mac),
                         "uiid": str(extra["uiid"])})


def soft_ap_mac(mac: str) -> str:
    """The soft AP's MAC an ESP8266 has beside its station's `mac`."""
    return f"{int(mac[:2], 16) | 2:02x}{mac[2:]}"


def find(data: bytes, chips: frozenset[int] = frozenset()) -> Identity | None:
    """The identity the whole records in `data` keep, wherever they are and
    in either form (sonoff_identity.whole_records): in Tasmota's rule, in
    any of its settings' copies, or at the end of ESPHome's preferences.
    With `chips`, the device's chip ids, a record made on another chip
    (chip_of) is left out: another device's, from settings restored from
    it. None where there is none; IdentityError where two of them disagree,
    as no one of them can then be taken for the device's."""
    found = [kept.identity for kept in whole_records(data)
             if not chips or chip_of(kept.identity) in (None, *chips)]
    if any(identity != found[0] for identity in found):
        raise IdentityError("the device keeps more than one Sonoff identity, which differ")
    return found[0] if found else None


def esphome_settings(identity: Identity, saved_words: int) -> bytes:
    """ESPHome's preferences sector as the tool writes it with ESPHome:
    erased, but for the record's bytes ending where the bytes ESPHome keeps
    end (ESPHOME_BYTES), which it then loads and writes back with its own;
    IdentityError where it would reach into the own of an ESPHome whose
    entities and globals save `saved_words`, the device's kind's (esphome_room)."""
    kept = to_record(identity)
    room = esphome_room(saved_words)
    if len(kept) > room:
        raise IdentityError(f"the identity, {len(kept)} bytes, does not fit the {room} ESPHome's "
                            "preferences leave")
    sector = bytearray(b"\xff" * stores.SECTOR)
    sector[ESPHOME_BYTES - len(kept):ESPHOME_BYTES] = kept
    return bytes(sector)


def tasmota_text(identity: Identity) -> bytes:
    """The record as the text of Tasmota's rule (sonoff_identity.to_text);
    IdentityError where it would not fit the rule (TASMOTA_RULE_SIZE, less
    its NUL)."""
    kept = to_text(identity)
    if len(kept) >= TASMOTA_RULE_SIZE:
        raise IdentityError(f"the identity, {len(kept)} characters, does not fit Tasmota's rule")
    return kept


def tasmota_rule(settings: bytes, identity: Identity) -> bytes:
    """Tasmota's settings record `settings` with the record as the text of
    its Rule3 (TASMOTA_RULE, tasmota_text), the rule left off; its checksum
    is the caller's to make again (tasmota_settings.with_crc)."""
    at = TASMOTA_RULES_AT + (TASMOTA_RULE - 1) * TASMOTA_RULE_SIZE
    return settings[:at] + tasmota_text(identity).ljust(TASMOTA_RULE_SIZE, b"\0") + settings[at + TASMOTA_RULE_SIZE:]


def tasmota_command(identity: Identity) -> str:
    """The command that has Tasmota keep the record as its Rule3's text, as
    tasmota_rule writes it; the rule's own name reads it back."""
    return f"{TASMOTA_RULE_NAME} {tasmota_text(identity).decode()}"


# The settings record Sonoff's firmware is given going back, but for what is
# the device's or the run's (settings): its fields and defaults as 3.8.2
# writes them for a device paired and on its Wi-Fi.
SETTINGS_DEFAULTS = {
    "staSsid": "", "staPwd": "", "staBssidSet": 0, "staBssid": "", "sapSsid": "", "sapPwd": "12345678",
    "sapSsidLen": 0, "sapChannel": 7, "sapAuthMode": 4, "sapSsidHidden": 0, "sapMaxConn": 4, "sapBeaconInterval": 0,
    "sapIpAddr": 17238538, "sapNetmaskAddr": 16777215, "sapGwAddr": 17238538, "distorHost": "", "distorPort": 443,
    "distorLastIp": "0", "sledState": 0, "otaErrCode": "0", "otaSeq": "", "otaFlag": "0", "otaVer": "",
    "otaBreakpoint": "0", "userApikey": "", "lanPwd": "", "lanEncFlag": "1", "ignoreDelFlag": "0"}


def settings(identity: Identity, wifi: tuple[str, str], dispatch: tuple[str, int], account_key: str) -> dict:
    """The settings record for Sonoff's firmware: the Wi-Fi `wifi` to join,
    the `dispatch` address it asks, the key of the account it is paired to
    (`account_key`, the account record's apikey: it takes no answer to its
    register without it), its own network named from its id, its LAN key
    its own key, as a paired device's."""
    own_network = f"ITEAD-{identity.deviceid}"
    return {**SETTINGS_DEFAULTS, "staSsid": wifi[0], "staPwd": wifi[1], "sapSsid": own_network,
            "sapSsidLen": len(own_network), "distorHost": dispatch[0], "distorPort": dispatch[1],
            "userApikey": account_key, "lanPwd": identity.factory["factory_apikey"]}


def stores_of(identity: Identity, key: bytes, wifi: tuple[str, str], dispatch: tuple[str, int],
              account_key: str) -> dict[int, bytes]:
    """Each sector of Sonoff's stores going back, by its address: both copies
    of the settings record (settings) and of the factory record, written as
    the firmware writes them under `key` (esp8266_stores.written)."""
    written = {at: stores.written(settings(identity, wifi, dispatch, account_key), key) for at in stores.SETTINGS}
    return written | {at: stores.written(identity.factory, key) for at in stores.FACTORY}
