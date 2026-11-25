"""The partition tables: each the one a real device holds, and a sound one."""
import hashlib
import unittest

from tools.espressif import layouts
from tools.espressif import tasmota_release


class SeenTests(unittest.TestCase):
    """Each layout pins the table a real device holds: its sector's hash, as
    read from a public dump or a real device's readout, never one made again
    from a list of entries (layouts.Seen)."""

    def test_each_layouts_table_is_the_one_seen_on_a_real_device(self):
        for layout in layouts.ALL:
            self.assertIsNotNone(layout.seen, layout.key)
            self.assertEqual(layout.table_sha256, layout.seen.sha256, layout.key)
            self.assertEqual(hashlib.sha256(layout.table).hexdigest(), layout.seen.sha256, layout.key)

    def test_each_says_where_it_was_read(self):
        from tools.espressif.emulator import public_dump
        for layout in layouts.ALL:
            if layout.seen.source != layouts.READOUT:
                public_dump.DUMPS[layout.seen.source]  # a public dump's key


class BasicR4Tests(unittest.TestCase):
    """Its firmware reads its table at 0xC000, and its own partitions come
    before its settings and after its slots."""
    LAYOUT = layouts.SONOFF_BASICR4

    def test_its_table_is_the_reviewed_one_and_sound(self):
        self.assertEqual(hashlib.sha256(self.LAYOUT.table).hexdigest(), self.LAYOUT.table_sha256)
        tasmota_release.parse_partition_sector(self.LAYOUT.table)  # no overlaps, all inside the flash
        self.assertEqual(self.LAYOUT.sonoff_table_at, 0xC000)
        self.assertEqual(layouts.by_table(self.LAYOUT.table_sha256), self.LAYOUT)

    def test_all_in_front_of_ota_0_starts_at_its_first_partition(self):
        self.assertEqual(self.LAYOUT.low, 0xD000)

    def test_behind_its_slots_is_fctry_and_nothing_else_has_anything(self):
        self.assertEqual(self.LAYOUT.after_slots, (("fctry", 0x3F0000, 0x6000),))
        for layout in layouts.ALL:
            if layout is not self.LAYOUT:
                self.assertEqual(layout.after_slots, (), layout.key)


class TasmotaLayoutTests(unittest.TestCase):
    """layouts.tasmota_layout: a Tasmota layout a move goes from and back to."""

    def test_tasmotas_own_and_another_keeping_what_a_move_relies_on(self):
        from tests.autoflash.test_plans import tasmota_table, tasmota_table_with
        self.assertTrue(layouts.tasmota_layout(tasmota_table()))
        self.assertTrue(layouts.tasmota_layout(tasmota_table_with()))
        # A larger filesystem, app0 shorter: nothing a move writes moved.
        self.assertTrue(layouts.tasmota_layout(tasmota_table_with(spiffs_size=0x100000)))

    def test_one_keeping_any_of_it_elsewhere_is_not(self):
        from tests.autoflash.test_plans import tasmota_table_with
        self.assertFalse(layouts.tasmota_layout(tasmota_table_with(safeboot_at=0x20000)))
        self.assertFalse(layouts.tasmota_layout(layouts.SONOFF_DUAL_OTA.table))
        self.assertFalse(layouts.tasmota_layout(b"\xff" * layouts.SECTOR))
        for row in layouts.TASMOTA_RELIED_ON:
            with self.subTest(row=row):
                entries = [entry for entry in layouts.entries(tasmota_table_with())
                           if (entry[1], entry[2], entry[3]) != row[:3]]
                self.assertFalse(layouts.tasmota_layout(sector_of(entries)))


    def test_its_settings_elsewhere_or_its_safeboot_smaller_is_not(self):
        # Moved or resized, the settings Tasmota's again are written as
        # (plans.tasmota_under_helper) would land on something else, and a
        # safeboot that fits Tasmota's own layout would overrun a smaller slot.
        from tests.autoflash.test_plans import tasmota_table_with
        for label, offset, size in (("nvs", 0xA000, 0x4000), ("nvs", 0x9000, 0x4000), ("safeboot", 0x10000, 0x80000)):
            with self.subTest(label=label, offset=hex(offset), size=hex(size)):
                entries = [(name, kind, subtype, offset, size, flags) if name == label else
                           (name, kind, subtype, at, length, flags)
                           for name, kind, subtype, at, length, flags in layouts.entries(tasmota_table_with())]
                self.assertFalse(layouts.tasmota_layout(sector_of(entries)))

    def test_any_safeboot_tasmotas_own_layout_fits_fits_every_one_accepted(self):
        from tests.autoflash.test_plans import tasmota_table, tasmota_table_with
        from tools.autoflash import plans
        largest = b"\xe9" * (layouts.TASMOTA_APP0 - layouts.TASMOTA_SAFEBOOT)
        for table in (tasmota_table(), tasmota_table_with(), tasmota_table_with(spiffs_size=0x100000)):
            with self.subTest(table=plans.sha256(table)):
                self.assertTrue(layouts.tasmota_layout(table))
                factory = next(size for _, kind, subtype, offset, size, _ in layouts.entries(table)
                               if (kind, subtype) == (layouts.APP_TYPE, 0))
                plan = plans.tasmota_under_helper(largest, b"\x05" * layouts.TASMOTA_NVS_SIZE, table)
                end = max(start + len(plans.padded(b"\0" * plan.span(step)[1])) for step in plan.steps
                          if isinstance(step, plans.Write) and (start := step.address) >= layouts.TASMOTA_SAFEBOOT)
                self.assertLessEqual(end, layouts.TASMOTA_SAFEBOOT + factory)

def sector_of(entries):
    from tests.espressif.test_tasmota_release import partition_sector
    return partition_sector(tuple(entries))


if __name__ == "__main__":
    unittest.main()
