"""The relay's settings in Sonoff's Beken firmware's own store, found in a
backup where that firmware finds them, and not guessed where it holds none."""

from __future__ import annotations

import json
import unittest

from tools.autoflash import records
from tools.beken import ef40, outlet_settings
from tools.beken.ef40 import BEGUN, BEING_REPLACED, DELETED, WRITTEN
from tools.beken.outlet_settings import KEY, LONGEST, STEP, STORE

SIZE = STORE.stop - STORE.start
# As a device with none ever set has it, on the public S61 dump.
NEVER_SET = (b'{"configure":[{"outlet":0,"startup":"off","enableDelay":0,"width":35000}],'
             b'"pulses":[{"outlet":0,"pulse":"off","switch":"off","width":500}],"offBrightness":50}')


def value(*pulses):
    """The settings with these entries of inching."""
    return json.dumps({**json.loads(NEVER_SET), "pulses": list(pulses)}, separators=(",", ":")).encode()


def entry(pulse="on", switch="off", width=STEP, outlet=0):
    return {"outlet": outlet, "pulse": pulse, "switch": switch, "width": width}


def region(store=b""):
    """A backup's region, erased but for its app store."""
    out = bytearray(b"\xff" * records.BEKEN_REGION[1])
    out[STORE.start:STORE.start + len(store)] = store
    return bytes(out)


def node(status, held, name=KEY):
    """A node of the store with its status, padded to where the next starts."""
    data = b"\0" * status + b"\xff" * (8 - status) + ef40.encode_node(name, held)[:-8]
    return data + b"\xff" * (-len(data) % 4)


def sector(*nodes):
    """A sector of the store in use, holding these."""
    return ef40.build({b"any": b""}, 2 * ef40.SECTOR)[:ef40.SECTOR_HEADER] + b"".join(nodes)


OLD, NEW = value(entry(width=STEP)), value(entry(width=LONGEST))


class KeptTests(unittest.TestCase):
    def test_the_value_is_found_among_the_devices_others(self):
        store = ef40.build({b"outlet&info": b"{}", KEY: NEVER_SET, b"outlet&protect": b"{}"}, SIZE)
        self.assertEqual(outlet_settings.kept(region(store)), NEVER_SET)

    def test_of_two_copies_the_one_the_firmware_finds(self):
        # A save's steps, in its order: the old copy marked, the new one begun,
        # written, and the old one deleted.
        for copies, found in (
                ([(WRITTEN, OLD)], OLD),
                ([(BEING_REPLACED, OLD)], OLD),
                ([(BEING_REPLACED, OLD), (BEGUN, NEW)], OLD),
                ([(BEING_REPLACED, OLD), (WRITTEN, NEW)], NEW),
                ([(DELETED, OLD), (WRITTEN, NEW)], NEW),
                # The new copy in a sector before the old one's, as they are used in turn.
                ([(WRITTEN, NEW), (BEING_REPLACED, OLD)], NEW),
                ([(WRITTEN, NEW), (DELETED, OLD)], NEW),
                ([(DELETED, OLD)], None)):
            with self.subTest(copies=[(status, held == NEW) for status, held in copies]):
                self.assertEqual(outlet_settings.kept(region(sector(*(node(*copy) for copy in copies)))), found)

    def test_a_copy_whose_checksum_is_wrong_is_not_taken(self):
        new = bytearray(node(WRITTEN, NEW))
        new[new.index(b'"pulse":"on"') + len('"pulse":"')] ^= 1
        self.assertEqual(outlet_settings.kept(region(sector(node(BEING_REPLACED, OLD), bytes(new)))), OLD)
        self.assertIsNone(outlet_settings.kept(region(sector(bytes(new)))))

    def test_a_copy_in_any_sector_of_the_store_is_found(self):
        for at in range(0, SIZE, ef40.SECTOR):
            with self.subTest(sector=at // ef40.SECTOR):
                store = b"\xff" * at + sector(node(WRITTEN, NEW))
                self.assertEqual(outlet_settings.kept(region(store)), NEW)

    def test_nothing_outside_the_store_is_read(self):
        held = sector(node(WRITTEN, NEW))
        for at in (0, STORE.start - ef40.SECTOR, STORE.stop, records.BEKEN_REGION[1] - ef40.SECTOR):
            with self.subTest(at=hex(at)):
                data = bytearray(region())
                data[at:at + len(held)] = held
                self.assertIsNone(outlet_settings.kept(bytes(data)))

    def test_a_region_with_no_such_value_gives_none(self):
        whole = region(ef40.build({KEY: NEW}, SIZE))
        at = whole.index(NEW)
        for name, data in {"another key alone": region(ef40.build({b"outlet&info": NEW}, SIZE)),
                           "erased": region(), "empty": b"", "cut before the store": whole[:STORE.start],
                           "cut in the value": whole[:at + len(NEW) - 1]}.items():
            with self.subTest(name):
                self.assertIsNone(outlet_settings.kept(data))
        self.assertEqual(outlet_settings.kept(whole[:at + len(NEW)]), NEW)


class PulseTests(unittest.TestCase):
    def test_none_ever_set(self):
        self.assertEqual(outlet_settings.pulse(NEVER_SET), ("off", "off", STEP))

    def test_each_way_at_each_limit(self):
        for switch in ("off", "on"):
            for width in (STEP, LONGEST):
                with self.subTest(switch=switch, width=width):
                    self.assertEqual(outlet_settings.pulse(value(entry(switch=switch, width=width))), ("on", switch, width))

    def test_what_is_there_is_given_as_it_is(self):
        # What a value no app sends means is not judged here.
        self.assertEqual(outlet_settings.pulse(value(entry("maybe", "sideways", "3000"))), ("maybe", "sideways", "3000"))

    def test_the_relays_entry_is_found_by_its_outlet(self):
        others = entry(width=LONGEST, outlet=1)
        self.assertEqual(outlet_settings.pulse(value(others, entry())), ("on", "off", STEP))

    def test_the_value_ends_at_its_first_nul(self):
        self.assertEqual(outlet_settings.pulse(value(entry()) + b"\0"), ("on", "off", STEP))
        self.assertEqual(outlet_settings.pulse(value(entry()) + b"\0}\xff\0"), ("on", "off", STEP))

    def test_a_value_not_understood_gives_none(self):
        missing = {f"no {field}": value({k: v for k, v in entry().items() if k != field})
                   for field in ("outlet", "pulse", "switch", "width")}
        for name, held in {"empty": b"", "not JSON": b"{not json", "cut short": NEVER_SET[:-1], "not text": b"\xff\xfe\xfd",
                           "no object": b"[]", "a number": b"5", "no pulses": b'{"configure":[]}',
                           "pulses no list": b'{"pulses":5}', "pulses an object": b'{"pulses":{"outlet":0}}',
                           "an empty list": value(), "outlet 1 alone": value(entry(outlet=1)),
                           "an entry no object": value(5), **missing}.items():
            with self.subTest(name):
                self.assertIsNone(outlet_settings.pulse(held))


if __name__ == "__main__":
    unittest.main()
