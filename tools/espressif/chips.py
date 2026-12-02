"""What differs from one Espressif chip to the next: where its bootloader goes,
what Tasmota's files for it are called, and the firmware published for it.

The conversion is otherwise the same on each: Tasmota's partition table for a
4 MB ESP32-C3 and for a 4 MB classic ESP32 are byte for byte one table.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tools.espressif.analyze_vendor_ota import WRAPPER_SIZE

ROOT = Path(__file__).resolve().parents[2]
FIRMWARE = json.loads((ROOT / "artifacts" / "firmware.json").read_text(encoding="utf-8"))


@dataclass(frozen=True)
class Chip:
    key: str             # as kinds.Kind.chip, and tasmota.arch() on the device
    label: str           # what a person calls it
    chip_id: int | None  # in an ESP image's header: none on the ESP8266, whose images name no chip
    bootloader_at: int   # where its ROM looks for the bootloader
    tasmota_prefix: str  # tasmota32c3.bin, tasmota32.bin
    bundle: str          # the firmware bundle's folder under captures/
    config_version: int  # Tasmota's settings: its chip family
    # Whether the radio's default name for its own network (ESP_ABCDF0) is
    # made from the access point's MAC, the Wi-Fi MAC plus one, not from the
    # Wi-Fi MAC itself (names.default_network).
    default_network_from_ap_mac: bool = False

    @property
    def pins(self) -> dict[str, Any]:
        """What firmware.json pins for it: what every device on it shares."""
        return FIRMWARE["espressif"].get(self.key, {})

    def pin(self, name: str) -> dict[str, Any]:
        try:
            return self.pins[name]
        except KeyError:
            raise ValueError(f"artifacts/firmware.json pins no {name} for the {self.label}") from None

    def file(self, name: str) -> Path:
        """A file published in artifacts/, as firmware.json pins it."""
        return ROOT / self.pin(name)["file"]

    def bundle_file(self, name: str) -> Path:
        """Where a run's firmware bundle keeps one of its files."""
        from tools.autoflash import records
        return records.CAPTURES / self.bundle / name

    def _bridge_pin(self) -> tuple[dict[str, Any], bool]:
        """The bridge's pin, and whether its file is published wrapped for the
        S60 on the ESP32-C3 (.ota) rather than bare, as on the others. Raises
        ValueError where firmware.json pins no single file for it (the
        ESP8266's is a file for each of its links)."""
        pin = self.pin("bridge")
        if not isinstance(pin.get("file"), str) or not isinstance(pin.get("size"), int):
            raise ValueError(f"artifacts/firmware.json pins no single bridge file for the {self.label}")
        return pin, pin["file"].endswith(".ota")

    def bridge_app(self) -> bytes:
        """The bridge's app, as firmware.json pins it (_bridge_pin), unwrapped.
        Raises ValueError for a file that is not the one pinned."""
        pin, wrapped = self._bridge_pin()
        data = (ROOT / pin["file"]).read_bytes()
        if hashlib.sha256(data).hexdigest() != pin["sha256"]:
            raise ValueError(f"{pin['file']} is not the file firmware.json pins")
        return data[WRAPPER_SIZE:] if wrapped else data

    def bridge_size(self) -> int:
        """How many bytes the bridge's app is once wrapped for a device's stock
        updater, from its pin alone, nothing read: the pinned file's size,
        the wrapper's added where the app is pinned bare. Raises ValueError
        as _bridge_pin does."""
        pin, wrapped = self._bridge_pin()
        return pin["size"] + (0 if wrapped else WRAPPER_SIZE)


ESP32C3 = Chip("esp32c3", "ESP32-C3", 5, 0x0, "tasmota32c3", "safeboot-recovery-migration", 4,
               default_network_from_ap_mac=True)
ESP32 = Chip("esp32", "ESP32", 0, 0x1000, "tasmota32", "safeboot-recovery-migration-esp32", 1)
# The chips the Espressif route converts (tools/autoflash/routes/espressif/).
ALL = (ESP32C3, ESP32)
# The Sonoff S20's: no ESP-IDF image, bootloader or partition table, so a
# route of its own (tools/autoflash/routes/esp8266/), not one of ALL. What it
# shares with them is official Tasmota - its release, pinned in firmware.json
# beside theirs, the settings record Tasmota starts on, of its own chip
# family (config_version 0) - fetched into a bundle folder of its own - and
# the bridge, pinned as theirs is but a file for each of its links
# (routes/esp8266/images.py).
ESP8266 = Chip("esp8266", "ESP8266", None, 0x0, "tasmota", "tasmota-esp8266", 0)


def of(key: str) -> Chip:
    for chip in (*ALL, ESP8266):
        if chip.key == key:
            return chip
    raise ValueError(f"no such chip: {key}")


def by_id(chip_id: int) -> Chip | None:
    return next((chip for chip in ALL if chip.chip_id == chip_id), None)
