"""A device seen in readouts and on eWeLink accounts, with nothing worked out
for it, is listed in devices/listed.json instead of having a kind: a page, a
README row and a line in llms.txt, written by hand and held to that file. The
tool treats it as it does any device it does not know, so no lookup of a kind
(kinds.for_account, the one rule every lookup goes through) may match it."""
import json
import re
import unittest
from pathlib import Path
from unittest import mock

from tests.repo import test_device_pages
from tests.repo.test_device_pages import headings, section, table
from tests.repo.test_device_status import ANY_BADGE, badge
from tools.autoflash import kinds, routes
from tools.repo import listed_devices

ROOT = Path(__file__).resolve().parents[2]
LISTED = listed_devices.load()
# The firmware name is a kind's (kinds.py), and its flash a readout's: a listed page has neither.
TABLE_FIRST = [row for row in test_device_pages.TABLE_FIRST if row not in ("Firmware name", "Flash")]
SECTIONS = ["Status", "Where it stops", "The device", "For a readout"]
# What every listed page leaves to devices/README.md, and links to it.
LEAD = "Not worked on yet ([what that means for a listed device](../README.md#devices-listed-without-a-kind))."
GENERIC_UNKNOWNS = ("firmware name", "flash contents", "pins and wiring")
# How each route family's closest route begins on a page.
ROUTE_NAMES = {"espressif": "The Espressif route", "esp8266": "The ESP8266 route", "beken": "The Beken route"}


def codes(text: str) -> list[str]:
    return re.findall(r"`([^`]+)`", text)


class ListedFileTests(unittest.TestCase):
    def test_each_is_not_supported_and_none_is_also_a_kind(self):
        said = json.loads(kinds.STATUS_FILE.read_text(encoding="utf-8"))
        self.assertEqual({key for key, status in said.items() if status == "not-supported"} - {kind.key for kind in kinds.EVERY},
                         set(LISTED))
        self.assertFalse(set(LISTED) & {kind.key for kind in kinds.EVERY}, "a device with a kind leaves listed.json")

    def test_each_has_its_facts_and_a_family_the_tool_could_route_it_by(self):
        for device in LISTED.values():
            with self.subTest(device=device.key):
                self.assertTrue(device.key.startswith("sonoff-"))
                self.assertTrue(device.products and device.firmware_models and device.what)
                self.assertTrue(device.what.endswith("."))
                self.assertIn(device.chip, listed_devices.CHIPS)
                self.assertIn(device.family, {*routes.FAMILIES, listed_devices.NONE})

    def test_the_family_is_what_the_chip_or_its_modules_name_gives(self):
        # The map is made from the routes' own chips, so what it holds is a route family.
        self.assertLessEqual(set(listed_devices.CHIP_FAMILIES.values()), set(routes.FAMILIES))
        self.assertLessEqual(set(listed_devices.MODULE_FAMILIES.values()), set(routes.FAMILIES))
        self.assertLessEqual({chip for chip in listed_devices.CHIP_FAMILIES if chip != "ESP8285"}, set(listed_devices.CHIPS))
        for device in LISTED.values():
            with self.subTest(device=device.key):
                self.assertEqual({listed_devices.family_of(device.chip, model) for model in device.firmware_models},
                                 {device.family})

    def readme(self, device: listed_devices.Listed) -> str:
        return (ROOT / kinds.device_folder(device.key) / "README.md").read_text(encoding="utf-8")

    def test_no_product_model_is_listed_twice_or_matches_a_kinds_pattern(self):
        products = [product for device in LISTED.values() for product in device.products]
        self.assertEqual(len(products), len(set(products)))
        for product in products:
            with self.subTest(product=product):
                self.assertFalse(any(kind.product_of(product) for kind in kinds.EVERY))

    def test_the_tool_would_match_none_to_a_kind(self):
        # A match would convert it, or offer it a readout, by mistake.
        for device in LISTED.values():
            for product in device.products:
                for stock_model in device.firmware_models:
                    with self.subTest(product=product, stock_model=stock_model):
                        self.assertIsNone(kinds.for_account(product, stock_model, among=kinds.EVERY))


class ListedPageTests(unittest.TestCase):
    readme = ListedFileTests.readme

    def test_each_has_a_page_laid_out_alike(self):
        for device in LISTED.values():
            with self.subTest(device=device.key):
                text = self.readme(device)
                self.assertEqual(headings(text, 1), [device.name])
                self.assertEqual(headings(text, 2), SECTIONS)
                lines = [line for line in text.splitlines() if line.strip()]
                self.assertEqual(lines[2], badge(device.key, "README.md"))
                self.assertEqual(set(ANY_BADGE.findall(text)), {device.key})
                self.assertIn(f"## Where it stops\n\n{LEAD}", text)
                self.assertNotIn("Not looked at yet", text)

    def test_its_table_says_what_the_file_does(self):
        for device in LISTED.values():
            with self.subTest(device=device.key):
                rows = table(section(self.readme(device), "The device"))
                self.assertEqual([name for name, _ in rows[:len(TABLE_FIRST)]], TABLE_FIRST)
                cells = dict(rows)
                self.assertEqual(cells["Chip"], device.chip)
                self.assertEqual(codes(cells["Stock model"]), list(device.firmware_models))
                self.assertEqual(codes(cells["Product models"]), list(device.products))
                self.assertTrue(section(self.readme(device), "The device").lstrip().startswith(device.what))

    def test_it_names_each_device_of_its_firmware_model_and_names_a_route(self):
        stock_models = {**{kind.key: {kind.stock_model} for kind in kinds.EVERY},
                        **{key: set(device.firmware_models) for key, device in LISTED.items()}}
        for device in LISTED.values():
            with self.subTest(device=device.key):
                readout = section(self.readme(device), "For a readout")
                same = re.search(r"(?m)^- \*\*Same firmware model as\*\*: (.+)$", readout)
                named = set(re.findall(r"\(\.\./([a-z0-9-]+)/README\.md\)", same.group(1))) if same else set()
                self.assertEqual(named, {key for key, models in stock_models.items()
                                         if key != device.key and models & set(device.firmware_models)})
                self.assertRegex(readout, r"(?m)^- \*\*Closest route\*\*: ")
                # What every page leaves unknown is said once, in devices/README.md.
                for unknown in GENERIC_UNKNOWNS:
                    self.assertNotIn(unknown, readout)
                self.assertNotIn("Flash |", self.readme(device))

    def test_the_closest_route_names_the_route_of_the_family_or_says_none(self):
        self.assertEqual(set(ROUTE_NAMES), set(routes.FAMILIES))
        for device in LISTED.values():
            with self.subTest(device=device.key):
                route = re.search(r"(?m)^- \*\*Closest route\*\*: (.+)$", section(self.readme(device), "For a readout")).group(1)
                self.assertTrue(route.startswith("None" if device.family == listed_devices.NONE else ROUTE_NAMES[device.family]),
                                route)

    def test_no_sentence_is_said_on_more_than_two_pages(self):
        # What every page would say is said once, in devices/README.md; a page keeps what is its own.
        seen: dict[str, set[str]] = {}
        for device in LISTED.values():
            kept = [line for line in self.readme(device).splitlines()
                    if line.strip() and not line.startswith(("#", "|", "[![", "- **Closest route", "- **Same firmware model",
                                                             "- **Sources", LEAD))]
            for sentence in re.split(r"(?<=[.;:])\s+", " ".join(kept)):
                if len(sentence.split()) >= 5:
                    seen.setdefault(sentence.strip().rstrip(".;:"), set()).add(device.key)
        for sentence, keys in seen.items():
            with self.subTest(sentence=sentence):
                self.assertLessEqual(len(keys), 2, f"{sorted(keys)} say: {sentence}")

    def test_the_devices_page_holds_what_each_page_leaves_to_it_and_lists_each_in_order(self):
        page = (ROOT / "devices" / "README.md").read_text(encoding="utf-8")
        self.assertIn("## Devices listed without a kind", page)
        # The product models that are no product's name are said there, once.
        for unmatched in (*(f"`{name}`" for name in listed_devices.NOT_PRODUCTS), "is not matched to a product"):
            self.assertEqual(page.count(unmatched), 1, unmatched)
        header = "| Device | Models | Chip |"
        rows = page.split(header + "\n|---|---|---|\n", 1)[1].split("\n\n", 1)[0].splitlines()
        self.assertEqual(rows, [f"| [{device.name}]({device.key}/README.md) | {device.models} | {device.chip} |"
                                for device in LISTED.values()])


class UnlistedTests(unittest.TestCase):
    """unlisted(): the product models that want a page, which the nightly
    email and readouts.py unlisted name."""

    def test_only_a_name_no_kind_or_listed_device_knows_is_unlisted(self):
        listed = [product for device in LISTED.values() for product in device.products]
        seen = ["S60TPF", "s60tpf", " S61STPB ", *listed, *listed_devices.NOT_PRODUCTS, *listed_devices.ON_KIND_PAGES,
                "-", "", "XYZ-1", "xyz-1"]
        self.assertEqual(listed_devices.unlisted(seen), ["XYZ-1"])

    def test_a_listed_device_taken_out_is_unlisted_again(self):
        device = next(iter(LISTED.values()))
        rest = {key: entry for key, entry in LISTED.items() if key != device.key}
        with mock.patch.object(listed_devices, "load", return_value=rest):
            self.assertEqual(listed_devices.unlisted(device.products), list(device.products))

    def test_every_kinds_product_is_known(self):
        for kind in kinds.EVERY:
            with self.subTest(kind=kind.key):
                self.assertEqual(listed_devices.unlisted([kind.only_product or kind.example_product_model]), [])

    def test_a_kinds_not_products_want_a_page_of_their_own(self):
        # Only where a kind's page names one (ON_KIND_PAGES) is it known.
        for kind in kinds.EVERY:
            for pattern in kind.not_products:
                with self.subTest(product=pattern.pattern):
                    self.assertEqual(listed_devices.unlisted([pattern.pattern]),
                                     [] if pattern.pattern in listed_devices.ON_KIND_PAGES else [pattern.pattern])

    def test_no_name_that_is_no_products_is_a_listed_product_or_a_kinds(self):
        listed = [product for device in LISTED.values() for product in device.products]
        for name in listed_devices.NOT_PRODUCTS:
            with self.subTest(name=name):
                self.assertNotIn(name, listed)
                self.assertNotIn(name, listed_devices.ON_KIND_PAGES)
                self.assertFalse(any(kind.product_of(name) for kind in kinds.EVERY))

    def test_each_name_on_a_kinds_page_is_there_and_no_pattern_matches_it(self):
        for product, key in listed_devices.ON_KIND_PAGES.items():
            with self.subTest(product=product):
                kind = next(kind for kind in kinds.EVERY if kind.key == key)
                self.assertIn(product, (ROOT / kind.folder / "README.md").read_text(encoding="utf-8"))
                self.assertFalse(any(each.product_of(product) for each in kinds.EVERY))
                self.assertNotIn(product, [name for device in LISTED.values() for name in device.products])


if __name__ == "__main__":
    unittest.main()
