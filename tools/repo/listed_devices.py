"""The devices this project lists but has not worked on yet (devices/listed.json).

A device with a kind (tools/autoflash/kinds.py) is one the tool knows. A device
seen in readouts and on eWeLink accounts, with nothing worked out for it, has
only a page, a row in the README's tables and a line in website/public/llms.txt.
Those are written by hand, not made from its entry here: tests/repo/test_listed_devices.py
checks each against the entry, in the order the README lists them. Its status
is "not-supported" in devices/status.json, like any device's. To work on one,
give it a kind and take its entry out (docs/adding-a-device.md).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from tools.autoflash import kinds
from tools.espressif import chips

ROOT = Path(__file__).resolve().parents[2]
LISTED_FILE = ROOT / "devices" / "listed.json"

NOT_KNOWN = "not known"
# The chips a page names, as its table spells them: the one a source or its
# firmware model names, or NOT_KNOWN. A co-processor (the ZBBridge-P's Zigbee
# radio) is the page's text, not its chip.
CHIPS = ("ESP8266", "ESP8285", "ESP32", "ESP32-C3", "ESP32-C6", "ESP32-S3", "BK7238", "BL602", "Icomm-Semi SV6166F",
         "OPL1000", "Ingenic T23N", "EFR32MG22", NOT_KNOWN)
# The route family of each chip a route of this tool installs firmware on,
# made from the chips and routes themselves (routes.FAMILIES). The ESP8285 is
# listed in Espressif's ESP8266 series, so it counts as an ESP8266 (source:
# https://www.espressif.com/en/products/socs/esp8285).
CHIP_FAMILIES = {
    **{chip.label: "espressif" for chip in chips.ALL},
    chips.ESP8266.label: "esp8266",
    "ESP8285": "esp8266",
    **{kind.chip.upper(): kind.family for kind in kinds.EVERY if kind.family == "beken"},
}
# An assumption, not a finding: a firmware model that starts with one of these
# names a module of ITEAD's, and such a module is taken to hold an ESP8266 or
# ESP8285. What shows it: Coolkit's datasheets for the PSF-B01-GL and PSF-B04-GL
# modules name an ESP chip, and the S20, whose firmware model is PSA-B01-GL, is
# an ESP8266. That PSF-, PSA- and PSC- modules otherwise are ESP modules is read
# from their names alone.
MODULE_FAMILIES = {"PSF-": "esp8266", "PSA-": "esp8266", "PSC-": "esp8266"}
# `family` is the route family the device would go through, and NONE where no
# route of this tool could reach it: it has no Wi-Fi, or a chip no route
# installs firmware on (CHIP_FAMILIES). A chip that is not known counts for a
# route only where its firmware model's module prefix does (MODULE_FAMILIES).
NONE = "none"


def family_of(chip: str, firmware_model: str) -> str:
    """The route family of a device with this chip (or NOT_KNOWN) and firmware model."""
    if chip != NOT_KNOWN:
        return CHIP_FAMILIES.get(chip, NONE)
    return next((family for prefix, family in MODULE_FAMILIES.items() if firmware_model.startswith(prefix)), NONE)


@dataclass(frozen=True)
class Listed:
    key: str
    name: str
    # eWeLink's product models for it, and what its firmware calls itself.
    products: tuple[str, ...]
    firmware_models: tuple[str, ...]
    # Its chip as its page says it (CHIPS), and its route family (see NONE).
    chip: str
    family: str
    # One sentence: what it is, from a source, or that this is not known.
    what: str

    @property
    def models(self) -> str:
        """The README's Models cell."""
        return ", ".join(self.products)


def load() -> dict[str, Listed]:
    """Every listed device by key, in the README's order."""
    entries = json.loads(LISTED_FILE.read_text(encoding="utf-8"))
    return {key: Listed(key=key, name=entry["name"], products=tuple(entry["products"]),
                        firmware_models=tuple(entry["firmware_models"]), chip=entry["chip"],
                        family=entry["family"], what=entry["what"])
            for key, entry in entries.items()}
