"""The record Sonoff's ESP8266 firmware keeps its relays' settings in, found
where that firmware finds it and refused where it is not understood."""

from __future__ import annotations

import unittest

from tools.espressif import esp8266_settings
from tools.espressif.esp8266_settings import (FOUR_CHANNELS, INDEX, INDEX_MARKS, INDEX_SLOT, INDEX_SLOTS, LONGEST, MARK,
                                              MARKS, METER, SECTORS, SLOT, SLOTS, STEP, SWITCH, THERMOSTAT, Settings)

SECTOR = 0x1000
ONE_RELAY = {"switch": SWITCH, "thermostat": THERMOSTAT, "meter": METER}
SHAPES = {**ONE_RELAY, "four channels": FOUR_CHANNELS}


def number(value, size):
    """As the firmware writes it; None as it leaves one never set."""
    return b"\xff" * size if value is None else value.to_bytes(size, "little")


def record(shape, startups=None, states=None, pulses=None, widths=None, lock=0, common=(0, 1000)):
    """A record of `shape`, each list a value a channel: every relay off with
    nothing set where not given, the bytes between as erased."""
    zeros = [0] * shape.channels
    out = bytearray(b"\xff" * shape.length)
    for at, size, values in ((shape.startup, shape.size, startups or zeros), (shape.state, shape.size, states or zeros),
                             (shape.pulse, shape.size, pulses or zeros), (shape.width, 4, widths or [1000] * shape.channels)):
        out[at:at + size * shape.channels] = b"".join(number(value, size) for value in values)
    if shape.lock is not None:
        out[shape.lock] = 0xFF if lock is None else lock
        for at, size, value in zip(shape.common, (shape.size, 4), common):
            out[at:at + size] = number(value, size)
    return bytes(out)


def going_off(shape, width):
    """A record with the first channel's inching on, `width` ms."""
    others = shape.channels - 1
    return record(shape, pulses=[1] + [0] * others, widths=[width] + [1000] * others)


def put(flash, at, data):
    flash[at:at + len(data)] = data


def erase(flash, sector):
    put(flash, sector, b"\xff" * SECTOR)


def blank():
    return bytearray(b"\xff" * esp8266_settings.END)


def one_relay(first, second, index):
    """A one-relay build's flash: a record at the start of each sector, and the index's first byte."""
    flash = blank()
    put(flash, SECTORS[0], first)
    put(flash, SECTORS[1], second)
    flash[INDEX] = index
    return flash


def marked(flash, marks, slots):
    return max((n for n in range(slots) if flash[marks + 4 * n:marks + 4 * n + 4] == MARK), default=0)


def ring_writes(flash, data):
    """The writes of the four-channel build's next save on `flash`, in its
    order, each a change to make to a flash: seen in its code and in the
    emulator's flash journal."""
    entry = marked(flash, INDEX + INDEX_MARKS, INDEX_SLOTS)
    other = 1 - (flash[INDEX + INDEX_SLOT * entry] != 0)
    sector, writes = SECTORS[other], []
    slot = (marked(flash, sector + MARKS, SLOTS) + 1) % SLOTS
    if not slot:
        writes.append(lambda out: erase(out, sector))
    writes += [lambda out: put(out, sector + SLOT * slot, data), lambda out: put(out, sector + MARKS + 4 * slot, MARK)]
    entry = (entry + 1) % INDEX_SLOTS
    if not entry:
        writes.append(lambda out: erase(out, INDEX))
    return writes + [lambda out: put(out, INDEX + INDEX_SLOT * entry, bytes([other])),
                     lambda out: put(out, INDEX + INDEX_MARKS + 4 * entry, MARK)]


def saved(flash, data):
    for write in ring_writes(flash, data):
        write(flash)


def read(flash, shape):
    return esp8266_settings.settings(esp8266_settings.newest(bytes(flash), shape), shape)


class OneRelay(unittest.TestCase):
    def test_each_build_has_its_settings_where_its_firmware_keeps_them(self):
        # Seen in the emulator, 3000 ms set as the app sets it.
        for shape, data in (
                (SWITCH, "ffffffff 00000000 00000000 01000000 b80b0000 01ffffff"),
                (THERMOSTAT, "00000000 00000000 01000000 b80b0000 ffffffff"),
                (METER, "64000000 00000000 ebffffff 66000000 00000000 67000000 d0ffffff ebffffff 66000000 00000000"
                        " 00000000 01000000" + " 00000000" * 8 + " 01000000 b80b0000 00000000")):
            data = bytes.fromhex(data)
            with self.subTest(shape):
                self.assertEqual(esp8266_settings.settings(data, shape), Settings({1: 3000}, None))

    def test_the_index_byte_says_which_sector_is_the_newest(self):
        for name, shape in ONE_RELAY.items():
            # 0 is the first; the firmware takes any other for the second, one erased too.
            for index, width in ((0, 3000), (1, 5000), (2, 5000), (0xFF, 5000)):
                with self.subTest(shape=name, index=index):
                    flash = one_relay(going_off(shape, 3000), going_off(shape, 5000), index)
                    self.assertEqual(read(flash, shape), Settings({1: width}, None))

    def test_a_save_cut_before_the_index_is_erased_leaves_the_record_before(self):
        for name, shape in ONE_RELAY.items():
            flash = one_relay(going_off(shape, 3000), going_off(shape, 5000), 0)
            for what, second in (("erased", b""), ("half written", going_off(shape, 7000)[:shape.length // 2]),
                                 ("written", going_off(shape, 7000))):
                with self.subTest(shape=name, second=what):
                    erase(flash, SECTORS[1])
                    put(flash, SECTORS[1], second)
                    self.assertEqual(read(flash, shape), Settings({1: 3000}, None))

    def test_a_sector_named_and_blank_is_nothing_set(self):
        for name, shape in ONE_RELAY.items():
            with self.subTest(name):
                self.assertEqual(read(blank(), shape), Settings({}, None))

    def test_its_firmware_goes_by_no_mark(self):
        # Some of its versions can write a slot of the four-channel build's, its marks too, and read none.
        for name, shape in ONE_RELAY.items():
            with self.subTest(name):
                flash = one_relay(going_off(shape, 3000), going_off(shape, 5000), 0)
                for _ in SECTORS:
                    saved(flash, going_off(shape, 7000))
                    self.assertEqual(read(flash, shape), Settings({1: 3000}, None))


class FourChannels(unittest.TestCase):
    def test_it_has_its_settings_where_its_firmware_keeps_them(self):
        # Seen in the emulator: 2, 3, 4 s and an hour set on channels 1 to 4, then channel 2's cleared.
        data = bytes.fromhex("00010200 01000001 00000000 e8030000 01000101 d0070000 b80b0000 a00f0000 80ee3600 00ffffff"
                             " ffffffff")
        self.assertEqual(esp8266_settings.settings(data, FOUR_CHANNELS), Settings({1: 2000, 3: 4000, 4: LONGEST}, False))

    def test_interlock(self):
        for lock, on in ((0, False), (1, True), (None, False)):
            with self.subTest(lock):
                self.assertEqual(esp8266_settings.settings(record(FOUR_CHANNELS, lock=lock), FOUR_CHANNELS),
                                 Settings({}, on))

    def test_an_earlier_versions_one_inching_is_every_channels(self):
        # The firmware gives it to each as it starts, over what each has.
        data = record(FOUR_CHANNELS, pulses=[0, 1, 0, 0], widths=[2000] * 4, common=(1, 5000))
        self.assertEqual(esp8266_settings.settings(data, FOUR_CHANNELS), Settings(dict.fromkeys(range(1, 5), 5000), False))

    def test_its_marks_are_where_its_firmware_puts_them(self):
        # Seen in the emulator's flash journal: a save early in the ring, and the last before both sectors' wrap.
        for record_at, mark, index_byte, sector, index_mark in ((0x7D190, 0x7DFDB, 0x7E190, 1, 0x7EFB7),
                                                                (0x7CE10, 0x7CFFB, 0x7EED8, 0, 0x7EFFB)):
            with self.subTest(hex(record_at)):
                flash = blank()
                put(flash, record_at, going_off(FOUR_CHANNELS, 3000))
                flash[index_byte] = sector
                for at in (mark, index_mark):
                    put(flash, at, bytes(4))
                self.assertEqual(read(flash, FOUR_CHANNELS), Settings({1: 3000}, False))

    def test_the_newest_save_is_read_all_the_way_round(self):
        flash = blank()
        for n in range(1, 2 * INDEX_SLOTS + 3):
            saved(flash, going_off(FOUR_CHANNELS, STEP * n))
            with self.subTest(save=n):
                self.assertEqual(read(flash, FOUR_CHANNELS), Settings({1: STEP * n}, False))

    def test_saves_start_beside_what_a_one_relay_build_left(self):
        for index in (0, 1, 0xFF):
            with self.subTest(index):
                flash = one_relay(going_off(SWITCH, 3000), going_off(SWITCH, 5000), index)
                saved(flash, going_off(FOUR_CHANNELS, 7000))
                self.assertEqual(marked(flash, INDEX + INDEX_MARKS, INDEX_SLOTS), 1)
                self.assertEqual(read(flash, FOUR_CHANNELS), Settings({1: 7000}, False))

    def test_a_save_cut_at_any_write_leaves_the_record_before(self):
        # From the first save to past the index's wrap. Only the wrap's own
        # can end otherwise: with the index erased, its sector's newest is
        # the second's, the save's own where that is the one it wrote.
        flash, wraps = blank(), 0
        for n in range(1, INDEX_SLOTS + 2):
            before, after = {1: STEP * n}, {1: STEP * (n + 1)}
            saved(flash, going_off(FOUR_CHANNELS, STEP * n))
            writes, cut = ring_writes(flash, going_off(FOUR_CHANNELS, STEP * (n + 1))), bytearray(flash)
            wrap = marked(flash, INDEX + INDEX_MARKS, INDEX_SLOTS) == INDEX_SLOTS - 1
            wraps += wrap
            for done, write in enumerate(writes[:-1], 1):
                write(cut)
                with self.subTest(save=n + 1, writes=done):
                    self.assertIn(read(cut, FOUR_CHANNELS).inching, [before, after] if wrap else [before])
        self.assertEqual(wraps, 1)

    def test_with_the_index_erased_the_second_sectors_newest_is_read(self):
        flash = blank()
        saved(flash, going_off(FOUR_CHANNELS, 3000))   # blank's index says the second: the first
        saved(flash, going_off(FOUR_CHANNELS, 5000))   # the second
        saved(flash, going_off(FOUR_CHANNELS, 7000))   # the first
        erase(flash, INDEX)
        self.assertEqual(read(flash, FOUR_CHANNELS), Settings({1: 5000}, False))

    def test_a_mark_half_written_is_none(self):
        for where, at in (("the record's", SECTORS[0] + MARKS), ("the index's", INDEX + INDEX_MARKS)):
            with self.subTest(where):
                flash = blank()
                saved(flash, going_off(FOUR_CHANNELS, 3000))
                saved(flash, going_off(FOUR_CHANNELS, 5000))
                saved(flash, going_off(FOUR_CHANNELS, 7000))
                last = 2 if at < INDEX else 3
                put(flash, at + 4 * last, MARK[:2] + b"\xff\xff")
                self.assertEqual(read(flash, FOUR_CHANNELS), Settings({1: 3000 if at < INDEX else 5000}, False))

    def test_it_goes_by_the_marks_not_by_the_index_bytes(self):
        flash = blank()
        for n in range(1, 6):
            saved(flash, going_off(FOUR_CHANNELS, STEP * n))
        for entry in (3, 4, 5):
            put(flash, INDEX + INDEX_MARKS + 4 * entry, b"\xff" * 4)
        # The second entry names the second sector, whose own newest is the fourth save.
        self.assertEqual(read(flash, FOUR_CHANNELS), Settings({1: STEP * 4}, False))
        # And an index byte blank, its mark there, names the second.
        saved(flash := blank(), going_off(FOUR_CHANNELS, 3000))
        saved(flash, going_off(FOUR_CHANNELS, 5000))
        saved(flash, going_off(FOUR_CHANNELS, 7000))
        flash[INDEX + INDEX_SLOT * 3] = 0xFF
        self.assertEqual(read(flash, FOUR_CHANNELS), Settings({1: 5000}, False))

    def test_a_blank_flash_is_nothing_set(self):
        self.assertEqual(read(blank(), FOUR_CHANNELS), Settings({}, False))


class Understood(unittest.TestCase):
    """What of a record is taken, and what refuses the whole of it."""

    def said(self, shape, **fields):
        return esp8266_settings.settings(record(shape, **fields), shape)

    def test_each_value_the_firmware_writes_or_leaves_is_taken(self):
        for name, shape in SHAPES.items():
            interlock = False if shape.lock is not None else None
            for field, values in (("startups", (0, 1, 2, None)), ("states", (0, 1, None)), ("pulses", (0, None)),
                                  ("widths", (STEP, LONGEST, None))):
                for value in values:
                    for n in range(shape.channels):
                        given = [0 if field != "widths" else 1000] * shape.channels
                        given[n] = value
                        with self.subTest(shape=name, field=field, value=value, channel=n + 1):
                            self.assertEqual(self.said(shape, **{field: given}), Settings({}, interlock))

    def test_channels_may_each_differ(self):
        self.assertEqual(self.said(FOUR_CHANNELS, startups=[0, 1, 2, None], states=[0, 1, None, 0], pulses=[0, 1, None, 1],
                                   widths=[None, 3000, 1000, 5000]), Settings({2: 3000, 4: 5000}, False))

    def test_one_value_it_never_writes_refuses_the_record(self):
        for name, shape in SHAPES.items():
            for field, values in (("startups", (3, 0xFE)), ("states", (2, 0xFE)), ("pulses", (2, 0xFE)),
                                  ("widths", (0, 250, STEP + 1, 1234, LONGEST + STEP, 0xFFFFFFFE))):
                for value in values:
                    for n in range(shape.channels):
                        given = [0 if field != "widths" else 1000] * shape.channels
                        given[n] = value
                        with self.subTest(shape=name, field=field, value=value, channel=n + 1):
                            self.assertIsNone(self.said(shape, **{field: given}))

    def test_a_setting_of_four_bytes_is_read_whole(self):
        for name, shape in ONE_RELAY.items():
            for field in ("startups", "states", "pulses"):
                with self.subTest(shape=name, field=field):
                    self.assertIsNone(self.said(shape, **{field: [0x100]}))

    def test_inching_on_needs_its_time(self):
        for name, shape in SHAPES.items():
            others = shape.channels - 1
            for width, said in ((STEP, True), (LONGEST, True), (None, False)):
                with self.subTest(shape=name, width=width):
                    found = self.said(shape, pulses=[1] + [0] * others, widths=[width] + [1000] * others)
                    self.assertEqual(found and found.inching, {1: width} if said else None)

    def test_the_four_channel_builds_own_values(self):
        for what, fields in (("interlock", {"lock": 2}), ("the common inching", {"common": (2, 1000)}),
                             ("its time", {"common": (0, 1234)}), ("its time never set", {"common": (1, None)})):
            with self.subTest(what):
                self.assertIsNone(self.said(FOUR_CHANNELS, **fields))
        self.assertEqual(self.said(FOUR_CHANNELS, common=(None, None)), Settings({}, False))

    def test_interlock_and_inching_are_never_both_on(self):
        self.assertIsNone(self.said(FOUR_CHANNELS, pulses=[0, 0, 0, 1], lock=1))
        self.assertIsNone(self.said(FOUR_CHANNELS, common=(1, 1000), lock=1))


    def test_the_places_and_limits_its_firmware_has(self):
        # In numbers, as its code has them.
        for shape, places in ((SWITCH, (0, 4, 12)), (THERMOSTAT, (0, 4, 8)), (METER, (0x28, 0x2C, 0x50)),
                              (FOUR_CHANNELS, (0, 3, 4, 7, 8, 16, 19, 36))):
            for at in places:
                with self.subTest(shape=shape, at=at):
                    data = bytearray(record(shape))
                    data[at] = 3
                    self.assertIsNone(esp8266_settings.settings(bytes(data), shape))
        for width, taken in ((500, True), (600, False), (3_600_000, True), (3_600_500, False)):
            with self.subTest(width):
                self.assertEqual(self.said(SWITCH, widths=[width]) is not None, taken)


class Fields(unittest.TestCase):
    def test_each_setting_by_its_name_none_for_one_never_set(self):
        self.assertEqual(esp8266_settings.fields(record(SWITCH, startups=[None], states=[1], widths=[1234]), SWITCH),
                         {"startup": [None], "state": [1], "pulse": [0], "width": [1234], "lock": [], "common": []})
        self.assertEqual(esp8266_settings.fields(record(FOUR_CHANNELS, startups=[0, 1, 2, 3], lock=2), FOUR_CHANNELS),
                         {"startup": [0, 1, 2, 3], "state": [0] * 4, "pulse": [0] * 4, "width": [1000] * 4, "lock": [2],
                          "common": [0, 1000]})


class Newest(unittest.TestCase):
    def test_a_flash_that_ends_before_the_index_does_is_not_read(self):
        for name, shape in SHAPES.items():
            with self.subTest(name):
                self.assertIsNone(esp8266_settings.newest(bytes(blank()[:-1]), shape))
                self.assertIsNotNone(esp8266_settings.newest(b"\xff" * 0x7F000, shape))

    def test_it_gives_the_record_as_far_as_its_settings_go(self):
        for name, shape in SHAPES.items():
            with self.subTest(name):
                flash = one_relay(going_off(shape, 3000) + b"more", b"", 0)
                self.assertEqual(esp8266_settings.newest(bytes(flash), shape), going_off(shape, 3000))


if __name__ == "__main__":
    unittest.main()
