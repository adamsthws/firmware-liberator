"""The devices this project lists but has not worked on yet (devices/listed.json).

A device with a kind (tools/autoflash/kinds.py) is one the tool knows. A device
seen in readouts and on eWeLink accounts, with nothing worked out for it, has
only a page, a row in the README's tables and a line in website/public/llms.txt.
Those are written by hand, not made from its entry here: tests/repo/test_listed_devices.py
checks each against the entry, in the order the README lists them. Its status
is "not-supported" in devices/status.json, like any device's. To work on one,
give it a kind and take its entry out (docs/adding-a-device.md).

unlisted() names the product models that have neither a kind nor an entry:
`python3 tools/repo/readouts.py unlisted` lists those people's devices show
(SIGHTINGS), and the API's nightly email tells of each the night after it
first counts as seen (website/api/alerts.js), from the names and the query
report_schema.py writes for it.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from tools.autoflash import kinds
from tools.espressif import chips

ROOT = Path(__file__).resolve().parents[2]
LISTED_FILE = ROOT / "devices" / "listed.json"

NOT_KNOWN = "not known"
# The chips a page names, as its table spells them: the one a source or its
# firmware model names, or NOT_KNOWN. A co-processor (the ZBBridge-P's Zigbee
# radio) is the page's text, not its chip.
CHIPS = ("ESP8266", "ESP8285", "ESP32", "ESP32-C3", "ESP32-C6", "ESP32-S3", "BK7238", "BL602", "Icomm-Semi SV6166F",
         "OPL1000", "OPL1000 or OPL1200", "Ingenic T23N", "EFR32MG22", NOT_KNOWN)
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
# Product models seen that are not a product's name, so no page lists them
# (devices/README.md, "Not matched to a product").
NOT_PRODUCTS = ("SONOFF", "0185")
# Product models a kind's page names, by that kind, that no kind's product
# pattern matches: the tool finds them by their firmware model.
ON_KIND_PAGES = {"S60TPG-M": "sonoff-s61"}
# Each product model the API's database holds that counts as seen by the end
# of the day its one parameter gives, with its firmware models, where it was
# seen and the first day: readouts.py unlisted and the nightly email
# (website/api/alerts.js, by way of report-schema.json) both run this. Kept
# in: a readout's key ("PRODUCT|firmware model|version"), not one rejected;
# people's reports and readout reports, not the maintainer's nor one held for
# review; an address's devices; a device asked of. Anyone can send any name,
# so a model counts only once two readouts' senders show it (a keyed hash of
# the address it came from, told apart only within one firmware version), or
# two addresses (each confirmed by email), or once a readout of it passed
# review: by quorum, which PER_KEY (index.js) senders of its key already make,
# or approved by the maintainer. Reports and devices asked of are listed among
# the places but never make a model count: their device is a hash the sender
# chooses, so one sender can be any number of devices.
SIGHTINGS = """SELECT model, group_concat(DISTINCT stock_model) AS stock_models,
  group_concat(DISTINCT place) AS places, min(day) AS first
  FROM (SELECT upper(trim(model)) AS model, stock_model, place, day, who, sender, passed
    FROM (SELECT substr(key, 1, instr(key, '|') - 1) AS model,
        substr(key, instr(key, '|') + 1, instr(substr(key, instr(key, '|') + 1), '|') - 1) AS stock_model,
        'readouts' AS place, substr(received, 1, 10) AS day, NULL AS who, sender,
        review IN ('quorum', 'approved') AS passed FROM readouts WHERE review <> 'rejected'
      UNION ALL SELECT model, NULL, 'reports', day, NULL, NULL, 0 FROM reports
        WHERE model IS NOT NULL AND tag = 'user' AND quarantined = 0
      UNION ALL SELECT model, stock_model, 'readout_reports', day, NULL, NULL, 0 FROM readout_reports
        WHERE model IS NOT NULL AND tag = 'user' AND quarantined = 0
      UNION ALL SELECT model, stock_model, 'subscriber_devices', substr(first_seen, 1, 10), who, NULL, 0
        FROM subscriber_devices
      UNION ALL SELECT model, NULL, 'wanted_devices', first_day, NULL, NULL, 0 FROM wanted_devices))
  WHERE model NOT IN ('', '-') AND day <= ?
  GROUP BY model
  HAVING max(passed) = 1 OR max(count(DISTINCT who), count(DISTINCT sender)) >= 2
  ORDER BY model"""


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


def known_names() -> tuple[str, ...]:
    """Every product model known by name, not by a kind's pattern: each
    listed device's, those a kind's page names, and those no product has."""
    return (*(product for device in load().values() for product in device.products), *ON_KIND_PAGES, *NOT_PRODUCTS)


def unlisted(products: Iterable[str]) -> list[str]:
    """Each product model of `products`, as the kinds' patterns are written
    (kinds.normalised), that no kind matches and no name of known_names()
    is: one that wants a page. None ("" or "-") is no product's."""
    names = set(known_names())
    found = dict.fromkeys(kinds.normalised(product) for product in products)
    return [product for product in found if product not in ("", "-") and product not in names
            and not any(kind.product_of(product) for kind in kinds.EVERY)]
