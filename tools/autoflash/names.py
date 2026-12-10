"""What the device's networks are called, firmware by firmware: the interim
names the tool's own firmware goes by, the final ones, and the names older
releases used.  docs/device-names.md says why each is as it is.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from tools.autoflash import hostsys, kinds

if TYPE_CHECKING:
    from tools.autoflash.context import Context

# Every firmware a device runs part way through a conversion - the installer,
# the mover, the startup firmware, a Tasmota not yet set up - goes by this and
# the last two bytes of the device's Wi-Fi MAC (autoflash-recovery-CDEF): on the
# home network, and for the open network the installer and the mover raise
# when they cannot join that (the others, given the Wi-Fi, only retry it).
SETUP_SSID_PREFIX = "autoflash-recovery-"
# The networks of the same firmware before 4.4.4 (the installer) and 1.1.0
# (the mover), for a device a run of an older checkout left on one; and the
# installer's before 4.4.3, with a fixed password.
LEGACY_SETUP_PREFIX = "Sonoff-Setup-"
LEGACY_BRIDGE_PREFIX = "S60-OTA-Bridge"
LEGACY_BRIDGE_PASSWORD = "s60-ota-bridge"
# The hostnames an earlier installer and the first movers asked DHCP for,
# the movers' with the last three bytes of the MAC.
LEGACY_BRIDGE_HOSTNAME = "s60-ota-bridge"
LEGACY_MOVER_PREFIX = "sonoff-s60-mover-"
# 1.2.0's Safeboot's name, and official Tasmota's after that Safeboot until
# 1.2.0's F4: its saved name had a format in it (s60-recovery-%04d), which
# Tasmota takes for its own (artifacts/README.md).  Each with four decimal
# digits of no fixed rule after it, as Tasmota's own (tasmota_own_prefix).
LEGACY_NUMBERED_PREFIXES = ("s60-recovery-", "x")
# Official Tasmota's own name, and its network's, once the tool has named it.
TASMOTA_PREFIX = "tasmota-"
# Tasmota's own name from its defaults (tasmota.ino), what its settings erased
# leave it with: tasmota-, the last three bytes of the MAC, upper case, and
# four decimal digits of no fixed rule (tasmota_own_prefix) - any device's.
TASMOTA_OWN_NAME = re.compile(rf"{re.escape(TASMOTA_PREFIX)}[0-9A-F]{{6}}-\d{{4}}")
# The four decimal digits after a numbered name (numbered_prefixes).
NUMBER = re.compile(r"\d{4}")
# The final ESPHome's own name, and its network's (devices/sonoff-s60/esphome.yaml).
ESPHOME_PREFIX = "esphome-"
# A Beken device's OpenBeken, named by the tool's driver
# (tools/beken/openbeken/drv_autoflash.c, autoflash_set_names).
OPENBEKEN_PREFIX = "openbeken-"
# The radio's default name for its own network, which a firmware that turns
# that on before naming it goes out under for a moment (default_network).
DEFAULT_NETWORK_PREFIX = "ESP_"
# Each converted firmware's prefix, by the name a run gives the firmware.
FIRMWARE_PREFIXES = {"tasmota": TASMOTA_PREFIX, "esphome": ESPHOME_PREFIX, "openbeken": OPENBEKEN_PREFIX}
# Sonoff's own firmware's name, by chip family (kinds.Kind.family): never
# changed by the tool, and not made from the MAC, seen in the emulators' DHCP
# logs. An ESP8266's is made from its MAC, its SDK's default, and so is that
# of a kind whose firmware names itself (Kind.sonoff_name_prefix): sonoff_name.
SONOFF_NAMES = {"espressif": "espressif", "beken": "wlan0"}
# The chip families whose devices an earlier release converted through the
# installer and the movers of before 4.4.4 and 1.1.0 (legacy_names): Beken
# devices were first converted by 2.3.0, under today's names (seen in the
# Beken suite's DHCP logs, docs/device-names.md).
LEGACY_FAMILIES = ("espressif",)


def _mac_tail(mac: str, add: int = 0) -> str:
    """The last three bytes of `mac` (plus `add`), as six hex digits."""
    value = int(hostsys.normalise_mac(mac).replace(":", ""), 16) + add
    return f"{value & 0xFFFFFF:06X}"


def interim_name(mac: str) -> str:
    """The name every firmware of this project part way through a conversion
    goes by, on the home network and for its own: autoflash-recovery- and
    the last two bytes of the device's Wi-Fi MAC, upper case
    (autoflash-recovery-CDEF).  The helper makes the same in its core
    (BRIDGE_NAME_FORMAT in firmware/helper/core/helper_core.c)."""
    return f"{SETUP_SSID_PREFIX}{_mac_tail(mac)[-4:]}"


def converted_name(mac: str, prefix: str) -> str:
    """The name a converted device goes by, and its own network: its
    firmware's prefix (TASMOTA_PREFIX, ESPHOME_PREFIX, OPENBEKEN_PREFIX) and
    the last three bytes of its Wi-Fi MAC, lower case (tasmota-abcdef,
    esphome-abcdef, openbeken-abcdef)."""
    return f"{prefix}{_mac_tail(mac).lower()}"


def sonoff_name(mac: str, kind: kinds.Kind) -> str | None:
    """The name a device of `kind` goes by on Sonoff's own firmware: where
    its firmware names itself, the kind's prefix and its whole Wi-Fi MAC,
    lower case (Kind.sonoff_name_prefix: sonoffws01-123456abcdef, seen in
    the Beken emulator on an Orb Socket's 1.0.4); else its family's,
    SONOFF_NAMES'; an ESP8266's, its SDK's default, ESP_ and the last three
    bytes of its Wi-Fi MAC (ESP_ABCDEF: default_network, the same as its
    access point's name), seen in the ESP8266 emulator on an S20's 3.8.2.
    None for a family of none known."""
    if kind.sonoff_name_prefix:
        return f"{kind.sonoff_name_prefix}{hostsys.normalise_mac(mac).replace(':', '').lower()}"
    if kind.family == "esp8266":
        return default_network(mac, "esp8266")
    return SONOFF_NAMES.get(kind.family)


def firmware_name(mac: str, firmware: str, kind: kinds.Kind) -> str | None:
    """The name a device of `kind` goes by on `firmware` (as a run names
    it: tasmota, esphome, openbeken, sonoff) at a run's end: its converted
    name, or Sonoff's own (sonoff_name). None where none is known, and for
    anything else - a readout, say - which names no device."""
    if firmware == "sonoff":
        return sonoff_name(mac, kind)
    prefix = FIRMWARE_PREFIXES.get(firmware)
    return converted_name(mac, prefix) if prefix else None


def tasmota_own_prefix(mac: str) -> str:
    """What Tasmota's own name for the device starts with, where its
    settings are gone: tasmota- and the last three bytes of its Wi-Fi MAC,
    upper case, then four decimal digits (tasmota-ABCDEF-1234)."""
    return f"{TASMOTA_PREFIX}{_mac_tail(mac)}-"


def legacy_names(mac: str, kind: kinds.Kind) -> frozenset[str]:
    """Every name, as a network or a hostname, that a firmware of an earlier
    release gave a device of `kind`, for one a run of an older checkout left
    on it: the installer's and the movers' (Sonoff-Setup-CDEF,
    S60-OTA-Bridge-CDEF, s60-ota-bridge, sonoff-s60-mover-abcdef) and the
    kind's earlier ESPHome builds' (esphome_networks).  1.2.0's numbered
    names are numbered_prefixes'.  Empty for a kind of a family no earlier
    release named otherwise (LEGACY_FAMILIES)."""
    if kind.family not in LEGACY_FAMILIES:
        return frozenset()
    tail = _mac_tail(mac)
    two, three = tail[-4:], tail.lower()
    found = {f"{LEGACY_SETUP_PREFIX}{two}", f"{LEGACY_BRIDGE_PREFIX}-{two}", LEGACY_BRIDGE_HOSTNAME,
             f"{LEGACY_MOVER_PREFIX}{three}"}
    if kind.esphome_legacy_setup_prefix:
        found.add(f"{kind.esphome_legacy_setup_prefix}{two}")
    if kind.esphome_legacy_prefix:
        found.add(f"{kind.esphome_legacy_prefix}{three}")
    return frozenset(found)


def numbered_prefixes(mac: str) -> tuple[str, ...]:
    """The names the device can have with four decimal digits after them:
    Tasmota's own (tasmota_own_prefix), and an earlier release's
    (LEGACY_NUMBERED_PREFIXES)."""
    return (tasmota_own_prefix(mac), *LEGACY_NUMBERED_PREFIXES)


def is_numbered(name: str, mac: str) -> bool:
    """Whether `name` is one of the device's with four decimal digits after
    it (numbered_prefixes)."""
    return any(name.startswith(prefix) and NUMBER.fullmatch(name[len(prefix):])
               for prefix in numbered_prefixes(mac))


def is_tasmota_own_name(name: str) -> bool:
    """Whether `name` is Tasmota's own from its defaults, for any device
    (TASMOTA_OWN_NAME)."""
    return TASMOTA_OWN_NAME.fullmatch(name) is not None


def default_network(mac: str, chip: str) -> str:
    """The radio's default name for the device's own network on `chip` (as
    kinds.Kind.chip): ESP_ and the last three bytes of a MAC.  On an
    ESP32-C3 the access point's, one more than the Wi-Fi MAC (ESP_ABCDF0:
    its Chip's default_network_from_ap_mac); on a classic ESP32 the Wi-Fi
    MAC itself (ESP_ABCDEF), both seen in the emulator as Tasmota's network
    started; on an ESP8266 the Wi-Fi MAC's too, the name its SDK's
    parameters hold (ESP_ABCDEF): its access point's MAC differs from that
    only in the first byte."""
    # Not imported with this module: the emulator's serial-log redactor takes
    # it in (through prompts) from a copy of tools/ alone, and chips reads
    # artifacts/firmware.json as it is imported.
    from tools.espressif import chips
    return f"{DEFAULT_NETWORK_PREFIX}{_mac_tail(mac, chips.of(chip).default_network_from_ap_mac)}"


def final_name(ctx: "Context", prefix: str) -> str | None:
    """The name official Tasmota or ESPHome has once converted, for every kind
    of device (converted_name) - its own network's too.  None when the MAC is
    not known."""
    mac = ctx.state.input("device_mac")
    return converted_name(mac, prefix) if mac else None


def setup_networks(ctx: "Context") -> tuple[str, ...]:
    """What a Tasmota's own setup network on this device can be called, to look for.

    Tasmota raises one only without Wi-Fi details, named after itself:
    tasmota-abcdef once set up (F4 names it), tasmota-ABCDEF-1234 when it
    started from its defaults - Tasmota's own name, from the device's MAC.  One
    the run named autoflash-recovery-CDEF has the details, and only retries
    them - and that name is the installer's network's, not looked for here:
    still up for a moment as the installer restarts into Tasmota, it was
    taken for Tasmota's (seen in the fault suite).  Tasmota has also been seen
    broadcasting ESP-IDF's default name instead (_default_network).  Knowing
    the MAC, only this device's are matched, never a neighbour's Tasmota;
    without it, any Tasmota's.
    """
    mac = ctx.state.input("device_mac")
    if not mac:
        return (TASMOTA_PREFIX,)
    return (final_name(ctx, TASMOTA_PREFIX), tasmota_own_prefix(mac), _default_network(ctx, mac))


def _default_network(ctx: "Context", mac: str) -> str:
    """The radio's default name for this device's network (default_network)."""
    return default_network(mac, kinds.of_run(ctx.state).chip)


def setup_network_hint(ctx: "Context") -> str:
    """The setup network's name as a person should look for it in a list."""
    mac = ctx.state.input("device_mac")
    if not mac:
        return "tasmota-xxxxxx or tasmota-XXXXXX-NNNN"
    return f"{final_name(ctx, TASMOTA_PREFIX)}, {tasmota_own_prefix(mac)}NNNN, or {_default_network(ctx, mac)}"


def note_setup_network(ctx: "Context", network: str) -> None:
    """Keep the device's name, from its setup network - only when that is
    Tasmota's own name for it, which its router shows too, not ESP-IDF's."""
    if network.startswith(TASMOTA_PREFIX):
        ctx.state.set_input("device_name", network)


def named(ctx: "Context", prefix: str) -> str:
    """`prefix` and the last two bytes of the device's Wi-Fi MAC, as this
    project's firmware names itself (XXXX when the MAC is not known)."""
    mac = ctx.state.input("device_mac")
    return f"{prefix}{_mac_tail(mac)[-4:]}" if mac else f"{prefix}XXXX"


def our_setup_network(ctx: "Context") -> str:
    """This device's name, and its network's, while it runs firmware of this
    project part way through a conversion (interim_name)."""
    mac = ctx.state.input("device_mac")
    return interim_name(mac) if mac else f"{SETUP_SSID_PREFIX}XXXX"


def installer_networks(mac: str) -> tuple[str, ...]:
    """The installer's own network on the device `mac`, by each name it has
    had that says which device it is on: the interim name, and what the
    installer and the mover raised before 4.4.4 and 1.1.0 (Sonoff-Setup-CDEF).
    The installer's before 4.4.3 is S60-OTA-Bridge on any device
    (bridge_networks)."""
    return interim_name(mac), f"{LEGACY_SETUP_PREFIX}{_mac_tail(mac)[-4:]}"


def bridge_networks(ctx: "Context") -> tuple[str, ...]:
    """The installer's own network, by every name it has had: this device's
    (installer_networks), any device's where its MAC is not known."""
    mac = ctx.state.input("device_mac")
    return (*(installer_networks(mac) if mac else (SETUP_SSID_PREFIX, LEGACY_SETUP_PREFIX)), LEGACY_BRIDGE_PREFIX)


def esphome_networks(ctx: "Context") -> tuple[str, ...]:
    """ESPHome's own network, once installed - its name (esphome-abcdef) -
    and the names an earlier build of this kind of device's gave it.  A kind
    with no earlier build has none: an empty prefix would match every network."""
    kind = kinds.of_run(ctx.state)
    mac = ctx.state.input("device_mac")
    legacy = ()
    if kind.esphome_legacy_setup_prefix:
        legacy += (named(ctx, kind.esphome_legacy_setup_prefix) if mac else kind.esphome_legacy_setup_prefix,)
    if kind.esphome_legacy_prefix:
        legacy += (kind.esphome_legacy_prefix,)
    return (final_name(ctx, ESPHOME_PREFIX) or ESPHOME_PREFIX, *legacy)


def esphome_network_hint(ctx: "Context") -> str:
    """ESPHome's own network."""
    return final_name(ctx, ESPHOME_PREFIX) or f"{ESPHOME_PREFIX}xxxxxx"
