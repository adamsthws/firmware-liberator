"""Plans: what the device is to write, checked before anything is sent."""
import struct
import unittest
from pathlib import Path

from tools.autoflash import kinds, plans
from tools.espressif import chips, layouts
from tools.espressif.safeboot import safeboot_migration
from tools.autoflash.routes.espressif import images

SECTOR = plans.SECTOR


def stock_flash(stock_slot=0, app_size=0x163874):
    """A 4 MiB flash laid out as Sonoff's, its firmware in `stock_slot`."""
    from tools.autoflash.imprint import parse_esp_image  # noqa: F401 - its format is what is built
    flash = bytearray(b"\xff" * 0x400000)
    flash[0x8000:0x9000] = images.sonoff_table()
    flash[0x9000:0x1D000] = bytes(range(256)) * (0x14000 // 256)
    flash[0x1F000:0x20000] = b"\x07" * SECTOR
    for slot, project in ((stock_slot, b"esp32_fw"), (1 - stock_slot, b"autoflash_bridge")):
        at = plans.SONOFF_OTA[slot]
        flash[at:at + 4] = b"\xe9\x01\x02\x2f"
        flash[at + 80:at + 112] = project.ljust(32, b"\0")  # as an app description pads it
    return bytes(flash), app_size


def tasmota_table():
    """The table a conversion to Tasmota writes, made from Tasmota's own."""
    from tests.espressif.safeboot.test_safeboot_migration import partition_sector
    return safeboot_migration.target_table(partition_sector(safeboot_migration.OFFICIAL_PARTITIONS))


def tasmota_table_with(spiffs_size=None, safeboot_at=None):
    """Tasmota's own table, its filesystem's size or its safeboot's place changed."""
    from tests.espressif.safeboot.test_safeboot_migration import partition_sector
    rows = []
    for row in safeboot_migration.OFFICIAL_PARTITIONS:
        label, kind, subtype, offset, size, flags = row
        if label == "spiffs" and spiffs_size:
            offset, size = 0x400000 - spiffs_size, spiffs_size
        if label == "app0" and spiffs_size:
            size = 0x400000 - spiffs_size - offset
        if label == "safeboot" and safeboot_at:
            offset = safeboot_at
        rows.append((label, kind, subtype, offset, size, flags))
    return partition_sector(tuple(rows))


def final_table(plan):
    """The partition table the device has once `plan` is done."""
    for step in plan.steps:
        if isinstance(step, plans.Write) and step.address == plans.TABLE_ADDRESS:
            start, length = plan.span(step)
            return plans.sha256(plan.blobs[step.blob][start:start + length])
    return plan.table_sha256


class TasmotaBesideHelperTests(unittest.TestCase):
    """plans.tasmota_beside_helper: Tasmota's layout written over Sonoff's by
    the helper in ota_1, each write placed so a power cut anywhere but in the
    table's own sector leaves a device that starts the helper or Safeboot."""

    SAFEBOOT = bytes([0xE9]) + bytes(range(1, 256)) * (0xC8000 // 256)
    SETTINGS = b"\x5a" * plans.TASMOTA_NVS_SIZE

    def plan(self, layout=layouts.SONOFF_DUAL_OTA, identity=b"\x02" * SECTOR, **changed):
        given = {"safeboot": self.SAFEBOOT, "settings": self.SETTINGS, "table": tasmota_table(), **changed}
        return plans.tasmota_beside_helper(given["safeboot"], given["settings"], given["table"], layout, identity)

    def test_the_identity_then_the_other_slot_then_the_rest_and_the_table_last(self):
        for layout in (layouts.SONOFF_DUAL_OTA, layouts.SONOFF_TH_ELITE, layouts.SONOFF_BASICR4):
            with self.subTest(layout=layout.key):
                plan = self.plan(layout)
                start = layout.ota[0] - plans.TASMOTA_SAFEBOOT
                self.assertEqual(plan.steps, [
                    plans.Write("identity", 0x3FF000, whole=True),
                    plans.Write("safeboot", layout.ota[0], start, SECTOR),
                    plans.Write("safeboot", plans.TASMOTA_SAFEBOOT, 0, start),
                    plans.Write("safeboot", layout.ota[0] + SECTOR, start + SECTOR),
                    plans.Write("settings", plans.TASMOTA_NVS),
                    plans.Erase(plans.TASMOTA_OTADATA, plans.OTADATA_SIZE),
                    plans.Write("table", plans.TABLE_ADDRESS, whole=True)])
                self.assertEqual((plan.table_sha256, plan.final_table_sha256()),
                                 (layout.table_sha256, plans.TASMOTA_TABLE_SHA256))
                # The helper guards its own image (in ota_1); nothing checks the slot it runs from.
                self.assertEqual((plan.running, plan.restart), (None, False))
                # Safeboot whole, once, where Tasmota's table has it.
                written = b"".join(plan.blobs["safeboot"][s.start:s.start + plan.span(s)[1]]
                                   for s in sorted((s for s in plan.steps if getattr(s, "blob", None) == "safeboot"),
                                                   key=lambda step: step.address))
                self.assertEqual(written, self.SAFEBOOT)

    def test_named_for_its_events_and_shown_for_what_it_writes(self):
        # The fault suite times its faults by "tasmota-<what it writes>".
        plan = self.plan()
        self.assertEqual((plan.name, plan.title), ("tasmota", "Tasmota's safeboot and layout"))

    def test_safeboot_up_to_tasmotas_app_fits_and_an_other_slot_at_its_start_is_refused(self):
        import dataclasses
        exactly = bytes([0xE9]) + b"\1" * (plans.TASMOTA_APP0 - plans.TASMOTA_SAFEBOOT - 1)
        self.assertEqual(self.plan(safeboot=exactly).span(self.plan(safeboot=exactly).steps[3])[1],
                         len(exactly) - (layouts.SONOFF_DUAL_OTA.ota[0] - plans.TASMOTA_SAFEBOOT) - SECTOR)
        at_safeboot = dataclasses.replace(layouts.SONOFF_DUAL_OTA, ota=(plans.TASMOTA_SAFEBOOT, 0x210000))
        with self.assertRaisesRegex(plans.PlanError, "does not reach past"):
            self.plan(at_safeboot)

    def test_without_an_identity_none_is_written(self):
        self.assertNotIn("identity", [getattr(step, "blob", None) for step in self.plan(identity=None).steps])
        with self.assertRaisesRegex(plans.PlanError, "one sector"):
            self.plan(identity=b"\x02" * 10)

    def test_what_it_is_not_for_is_refused(self):
        for changed, why in (({"table": layouts.SONOFF_DUAL_OTA.table}, "not the Tasmota layout"),
                             ({"settings": self.SETTINGS[:-SECTOR]}, "size of its NVS"),
                             ({"safeboot": b"\xe9" * 0xD1000}, "does not fit in front"),
                             ({"safeboot": b"\xe9" * 0x10000}, "does not reach past")):
            with self.subTest(why=why), self.assertRaisesRegex(plans.PlanError, why):
                self.plan(**changed)

    def what_starts(self, flash, layout, table):
        """What the bootloader starts on `flash`, as Sonoff's and ESPHome's do
        (docs/espressif-research.md): on Tasmota's table with its boot selection
        clear, the factory app (Safeboot) if it is whole; on Sonoff's, the slot a
        valid boot selection names, else the first slot holding an app."""
        at = plans.TABLE_ADDRESS
        if flash[at:at + SECTOR] == table:
            whole = flash[plans.TASMOTA_SAFEBOOT:plans.TASMOTA_SAFEBOOT + len(self.SAFEBOOT)] == self.SAFEBOOT
            clear = flash[plans.TASMOTA_OTADATA:plans.TASMOTA_OTADATA + plans.OTADATA_SIZE] == b"\xff" * 0x2000
            return "safeboot" if whole and clear else "nothing"
        if flash[at:at + SECTOR] != layout.table:
            return "nothing"
        selection = flash[layout.otadata:layout.otadata + 32]
        if selection == plans.otadata_selecting(1)[:32]:
            return "helper"
        return "sonoff" if flash[layout.ota[0]:layout.ota[0] + 4] == b"\xe9SON" else "helper"

    def test_a_power_cut_anywhere_but_the_table_starts_the_helper_or_safeboot(self):
        for layout in (layouts.SONOFF_DUAL_OTA, layouts.SONOFF_TH_ELITE, layouts.SONOFF_BASICR4):
            plan = self.plan(layout)
            table = plan.blobs["table"]
            flash = bytearray(b"\xff" * 0x400000)
            flash[plans.TABLE_ADDRESS:plans.TABLE_ADDRESS + SECTOR] = layout.table
            flash[layout.ota[0]:layout.ota[0] + SECTOR] = b"\xe9SON" + b"\0" * (SECTOR - 4)   # Sonoff's app
            flash[layout.otadata:layout.otadata + 2 * SECTOR] = plans.otadata_selecting(1)   # the helper, pinned
            cuts = []
            for step in plan.steps:
                if isinstance(step, plans.Write):
                    start, length = plan.span(step)
                    data = plans.padded(plan.blobs[step.blob][start:start + length])
                else:
                    data = b"\xff" * step.length
                for offset in range(0, len(data), SECTOR):
                    flash[step.address + offset:step.address + offset + SECTOR] = data[offset:offset + SECTOR]
                    cuts.append((step.address + offset, self.what_starts(flash, layout, table)))
            with self.subTest(layout=layout.key):
                self.assertEqual({starts for _, starts in cuts[:-1]}, {"helper"})
                self.assertEqual(cuts[-1], (plans.TABLE_ADDRESS, "safeboot"))


class PlanTests(unittest.TestCase):
    def test_every_plan_stays_inside_the_time_a_device_may_be_busy(self):
        image = images.published_image()
        for plan in (plans.bootloader(images.published_bootloader()), plans.esphome(image),
                     plans.leave_tasmota(images.mover_for("Home", "pw"), images.sonoff_table())):
            self.assertLessEqual(plan.busy_estimate(), plans.BUSY_LIMIT, plan.name)

    def test_a_plan_travels_whole_and_says_the_same_on_arrival(self):
        plan = plans.leave_tasmota(images.mover_for("Home", "pw"), images.sonoff_table())
        again = plans.Plan.from_bundle(plan.bundle())
        self.assertEqual(again.expected(), plan.expected())
        self.assertEqual(again.final_table_sha256(), plans.SONOFF_TABLE_SHA256)
        self.assertEqual(again.table_sha256, plans.TASMOTA_TABLE_SHA256)
        with self.assertRaises(plans.PlanError):
            plans.Plan.from_bundle(plan.bundle()[:-1])  # cut short

    def test_leaving_tasmota_writes_in_front_of_it_and_the_table_last(self):
        plan = plans.leave_tasmota(images.mover_for("Home", "pw"), images.sonoff_table())
        ends = [end for _, end, _ in plan.regions()]
        self.assertLessEqual(max(ends), plans.TASMOTA_APP0)  # never where Tasmota runs
        self.assertEqual(plan.steps[-1], plans.Write("table", plans.TABLE_ADDRESS, whole=True))
        self.assertEqual(plan.running, 0)
        with self.assertRaisesRegex(plans.PlanError, "fit"):
            plans.leave_tasmota(b"\xe9" * 0xC1000, images.sonoff_table())
        plans.leave_tasmota(b"\xe9" * (plans.TASMOTA_APP0 - layouts.MOVER_AT), images.sonoff_table())  # just fits
        with self.assertRaisesRegex(plans.PlanError, "Sonoff's partition table"):
            plans.leave_tasmota(b"\xe9" * 1000, b"\0" * SECTOR)

    def test_leaving_tasmota_carries_the_identity_into_sonoffs_settings(self):
        settings = b"\x01" * (2 * SECTOR + 100)
        for kind in (kinds.SONOFF_S60, kinds.SONOFF_TH_ELITE):
            layout = images.layout_of(kind)
            plan = plans.leave_tasmota(images.mover_for("Home", "pw", images.chip_of(kind)),
                                       images.leaving_table(kind), layout, settings=settings)
            self.assertEqual(plan.steps[1], plans.Write("settings", layout.nvs), kind.key)
            # The rest of where Sonoff's layout keeps its settings and boot selection, cleared.
            self.assertEqual(plan.steps[2], plans.Erase(layout.nvs + 3 * SECTOR, layouts.MOVER_AT - layout.nvs - 3 * SECTOR))
            self.assertEqual(plan.steps[-1], plans.Write("table", plans.TABLE_ADDRESS, whole=True))
            self.assertLessEqual(plan.busy_estimate(), plans.BUSY_LIMIT)
        with self.assertRaisesRegex(plans.PlanError, "do not fit"):
            plans.leave_tasmota(b"\xe9" * 1000, images.sonoff_table(), settings=b"\x01" * 0x15000)

    def test_the_settings_may_fill_all_the_room_sonoffs_layout_keeps_them_in(self):
        layout = images.layout_of(kinds.SONOFF_S60)
        room = layout.otadata - layout.nvs
        mover, table = images.mover_for("Home", "pw"), images.sonoff_table()
        plans.leave_tasmota(mover, table, layout, settings=b"\x01" * room)
        with self.assertRaisesRegex(plans.PlanError, "settings do not fit"):
            plans.leave_tasmota(mover, table, layout, settings=b"\x01" * (room + 1))

    def test_a_device_on_tasmotas_own_table_leaves_it_too(self):
        # Converted before the identity was kept: the plan checks for the table it has.
        own = plans.leave_tasmota(b"\xe9" * 1000, images.sonoff_table(),
                                  tasmota_table=safeboot_migration.OFFICIAL_TABLE_SHA256)
        self.assertEqual(own.table_sha256, safeboot_migration.OFFICIAL_TABLE_SHA256)
        self.assertEqual(plans.leave_tasmota(b"\xe9" * 1000, images.sonoff_table()).table_sha256,
                         safeboot_migration.TARGET_TABLE_SHA256)
        with self.assertRaisesRegex(plans.PlanError, "Tasmota layout"):
            plans.leave_tasmota(b"\xe9" * 1000, images.sonoff_table(), tasmota_table=plans.SONOFF_TABLE_SHA256)

    def test_the_identity_is_kept_at_the_top_of_the_flash_from_the_hub(self):
        plan = plans.keep_identity(b"\x02" * SECTOR)
        self.assertEqual(plan.steps, [plans.Write("identity", 0x3FF000, whole=True)])
        self.assertEqual((plan.table_sha256, plan.running, plan.restart), (plans.SONOFF_TABLE_SHA256, 1, False))
        # Past the Berry Tasmota in ota_1, and inside no partition of the TH Elite's.
        for chip in chips.ALL:
            self.assertGreater(0x3FF000, plans.SONOFF_OTA[1] + safeboot_migration.pinned_artifacts(chip)["bluetooth"]["size"])
        th = plans.keep_identity(b"\x02" * SECTOR, layouts.SONOFF_TH_ELITE)
        self.assertEqual(th.table_sha256, layouts.SONOFF_TH_ELITE.table_sha256)
        self.assertGreaterEqual(0x3FF000, layouts.SONOFF_TH_ELITE.ota[1] + layouts.SONOFF_TH_ELITE.slot_size)
        with self.assertRaisesRegex(plans.PlanError, "one sector"):
            plans.keep_identity(b"\x02" * 10)

    def test_from_sonoffs_firmware_the_identity_goes_with_esphome_before_the_selection(self):
        # Seen by review: ESPHome written whole before the identity verified,
        # and the helper, starting again after a power cut, fell back to it:
        # the identity was never written. The identity first, then ESPHome
        # complete last (plans.app_steps), then the selection.
        image = b"\xe9" * 0x3000
        plan = plans.esphome_beside_helper(image, layouts.SONOFF_DUAL_OTA, 1, b"\x02" * SECTOR)
        self.assertEqual(plan.steps, [plans.Write("identity", 0x3FF000, whole=True),
                                      plans.Erase(plans.SONOFF_OTA[0], SECTOR),
                                      plans.Write("esphome", plans.SONOFF_OTA[0] + SECTOR, SECTOR),
                                      plans.Write("esphome_head", plans.SONOFF_OTA[0]),
                                      plans.Write("otadata", plans.SONOFF_OTADATA, whole=True)])
        self.assertEqual(plan.blobs["esphome_head"] + plan.blobs["esphome"][SECTOR:], image)
        # The helper guards its own image; nothing checks the slot it runs from.
        self.assertEqual((plan.running, plan.restart), (None, False))
        alone = plans.esphome_beside_helper(b"\xe9" * 0x3000, layouts.SONOFF_DUAL_OTA, 0)
        self.assertEqual([getattr(step, "blob", "erase") for step in alone.steps],
                         ["erase", "esphome", "esphome_head", "otadata"])
        with self.assertRaisesRegex(plans.PlanError, "one sector"):
            plans.esphome_beside_helper(b"\xe9" * 0x3000, layouts.SONOFF_DUAL_OTA, 1, b"\x02" * 10)

    def test_the_bootloader_alone_kept_to_the_slot_it_is_told(self):
        plan = plans.bootloader(b"\xe9" * 0x5000, address=0x1000)
        self.assertEqual((plan.name, plan.running, plan.restart), ("bootloader", 1, False))
        self.assertEqual(plan.steps, [plans.Write("bootloader", 0x1000, whole=True)])
        self.assertIsNone(plans.bootloader(b"\xe9" * 0x5000, running=None).running)   # the helper's

    def test_a_table_read_elsewhere_is_copied_before_the_bootloader_that_reads_it_here(self):
        layout = layouts.SONOFF_BASICR4
        plan = plans.bootloader(b"\xe9" * 0x5000, table_sha256=layout.table_sha256, running=None,
                                table_copy=layout.table)
        self.assertEqual(plan.steps, [plans.Write("table", plans.TABLE_ADDRESS, whole=True),
                                      plans.Write("bootloader", 0, whole=True)])
        self.assertEqual(plan.blobs["table"], layout.table)
        self.assertEqual(plan.final_table_sha256(), layout.table_sha256)   # the same table, in both places
        with self.assertRaisesRegex(plans.PlanError, "not the one the plan is for"):
            plans.bootloader(b"\xe9" * 0x5000, table_sha256=layout.table_sha256,
                             table_copy=layouts.SONOFF_DUAL_OTA.table)

    def test_each_plan_named_for_its_report(self):
        self.assertEqual(plans.keep_identity(b"\x02" * SECTOR).name, "keep_identity")
        self.assertEqual(plans.keep_identity(b"\x02" * SECTOR).title, "the device's Sonoff identity")

    def test_from_ota_0_esphome_goes_into_ota_1(self):
        plan = plans.esphome_beside_helper(b"\xe9" + b"\0" * 0x3000, layouts.SONOFF_DUAL_OTA, running=0)
        self.assertEqual(plan.steps[0].address, plans.SONOFF_OTA[1])
        self.assertEqual(plan.blobs["otadata"], plans.otadata_selecting(1))

    def test_leaving_tasmota_leaves_the_bootloader_as_it_is(self):
        # The full Tasmota has too little memory to hold ESPHome's while it writes
        # it (a classic ESP32: BRY: MEMORY ALLOCATION FAILED). The hub writes it.
        for kind, chip in ((kinds.SONOFF_S60, chips.ESP32C3), (kinds.SONOFF_POW_ELITE, chips.ESP32),
                           (kinds.SONOFF_TH_ELITE, chips.ESP32)):
            plan = plans.leave_tasmota(images.mover_for("Home", "pw", chip), images.leaving_table(kind),
                                       images.layout_of(kind))
            self.assertGreater(min(start for start, _, _ in plan.regions()), plans.TABLE_ADDRESS - 1, kind.key)
            self.assertNotIn("bootloader", plan.blobs, kind.key)

    def test_a_th_elite_leaves_tasmota_through_its_temporary_table(self):
        layout = layouts.SONOFF_TH_ELITE
        table = images.leaving_table(kinds.SONOFF_TH_ELITE)
        plan = plans.leave_tasmota(images.mover_for("Home", "pw", chips.ESP32), table, layout)
        self.assertEqual(plan.steps[0], plans.Write("mover", layouts.MOVER_AT))
        self.assertEqual(plan.steps[1], plans.Erase(0x9000, layouts.MOVER_AT - 0x9000))
        self.assertEqual(plan.steps[-1], plans.Write("table", plans.TABLE_ADDRESS, whole=True))
        self.assertEqual(plan.final_table_sha256(), layout.temporary_sha256)
        self.assertEqual((plan.table_sha256, plan.running), (plans.TASMOTA_TABLE_SHA256, 0))
        self.assertLessEqual(max(end for _, end, _ in plan.regions()), plans.TASMOTA_APP0)
        with self.assertRaisesRegex(plans.PlanError, "Sonoff's partition table"):
            plans.leave_tasmota(images.mover_for("Home", "pw", chips.ESP32), layout.table, layout)

    def test_from_the_temporary_table_each_step_leaves_a_device_that_starts(self):
        layout = layouts.SONOFF_TH_ELITE
        plan = plans.own_table_from_temporary(images.sonoff_table(kinds.SONOFF_TH_ELITE), layout)
        self.assertEqual((plan.table_sha256, plan.final_table_sha256(), plan.running, plan.restart),
                         (layout.temporary_sha256, layout.table_sha256, 1, True))
        self.assertEqual(plan.steps[0], plans.Write("otadata", layout.otadata, whole=True))
        self.assertEqual(plan.blobs["otadata"], plans.otadata_selecting(1))
        # The temporary selection goes only after the app it could start, and the
        # table last: a cut before it leaves the temporary table, with ota_1 to start.
        temporary_ota_0, selection = plan.steps[1], plan.steps[3]
        self.assertEqual(temporary_ota_0.address, layouts.MOVER_AT)
        self.assertEqual(selection, plans.Erase(layouts.TEMPORARY_OTADATA, layouts.MOVER_AT - layouts.TEMPORARY_OTADATA))
        self.assertEqual(plan.steps[-1], plans.Write("table", plans.TABLE_ADDRESS, whole=True))
        # Nothing of the settings Tasmota holds, and nothing of ota_1 it runs from.
        for start, end, _ in plan.regions():
            if start != plans.TABLE_ADDRESS:
                self.assertGreaterEqual(start, layouts.TEMPORARY_OTADATA)
                self.assertLessEqual(end, layout.ota[1])
        # All the larger NVS's new room reads erased, or it would take it for pages.
        cleared = sorted((step.address, step.address + step.length) for step in plan.steps
                         if isinstance(step, plans.Erase))
        self.assertEqual(cleared[0], (layouts.TEMPORARY_OTADATA, layouts.MOVER_AT))
        self.assertEqual(cleared[1], (layouts.MOVER_AT, layout.otadata))
        self.assertLessEqual(plan.busy_estimate(), plans.BUSY_LIMIT)
        with self.assertRaisesRegex(plans.PlanError, "Sonoff's partition table"):
            plans.own_table_from_temporary(b"\0" * SECTOR, layout)

    def test_a_basicr4_leaves_tasmota_with_its_settings_from_just_after_the_table(self):
        # Its own settings are behind partitions of its own: the temporary table
        # has them where the TH Elite's are, and all from there to the mover cleared.
        layout = layouts.SONOFF_BASICR4
        mover, table = images.mover_for("Home", "pw", chips.ESP32C3), images.leaving_table(kinds.SONOFF_BASICR4)
        plan = plans.leave_tasmota(mover, table, layout)
        self.assertEqual(plan.steps[1], plans.Erase(layouts.TEMPORARY_NVS, layouts.MOVER_AT - layouts.TEMPORARY_NVS))
        self.assertEqual(plan.final_table_sha256(), layout.temporary_sha256)
        with self.assertRaisesRegex(plans.PlanError, "settings do not fit"):
            plans.leave_tasmota(mover, table, layout, settings=b"\x01" * (layout.nvs_size + 1))

    def test_a_basicr4_takes_its_settings_home_from_the_temporary_table(self):
        layout = layouts.SONOFF_BASICR4
        plan = plans.own_table_from_temporary(images.sonoff_table(kinds.SONOFF_BASICR4), layout)
        self.assertEqual((plan.table_sha256, plan.final_table_sha256(), plan.running),
                         (layout.temporary_sha256, layout.table_sha256, 1))
        # The selection of ota_1 first, then the settings copied whole to their
        # own place - over the temporary selection and the start of the temporary
        # ota_0 - and the table last.
        self.assertEqual(plan.steps[0], plans.Write("otadata", layout.otadata, whole=True))
        self.assertEqual(plan.steps[1], plans.Copy(layouts.TEMPORARY_NVS, layout.nvs, layout.nvs_size))
        self.assertEqual(plan.steps[-1], plans.Write("table", plans.TABLE_ADDRESS, whole=True))
        copied = range(layout.nvs, layout.nvs + layout.nvs_size)
        self.assertIn(layouts.TEMPORARY_OTADATA, copied)
        self.assertIn(layouts.MOVER_AT, copied)
        # Its own ota_0's start, in the temporary one's app, erased.
        self.assertIn(plans.Erase(layout.phy, layout.ota[0] + SECTOR - layout.phy), plan.steps)
        self.assertLessEqual(plan.busy_estimate(), plans.BUSY_LIMIT)

    def test_putting_sonoffs_layout_back_copies_the_settings_home_then_the_table(self):
        plan = plans.sonoff_layout_back(images.sonoff_table())
        self.assertEqual((plan.table_sha256, plan.running, plan.restart),
                         (safeboot_migration.INTERIM_TABLE_SHA256, 1, True))
        self.assertEqual(plan.steps, [plans.Copy(safeboot_migration.MOVED_LOW_OFFSET, safeboot_migration.LOW_REGIONS_OFFSET,
                                                 safeboot_migration.LOW_REGIONS_SIZE),
                                      plans.Write("table", plans.TABLE_ADDRESS, whole=True)])
        self.assertEqual(plan.final_table_sha256(), plans.SONOFF_TABLE_SHA256)
        # The settings are the device's own: what was copied cannot be known here.
        self.assertEqual(plan.expected()["step0"], "copied")
        self.assertLessEqual(plan.busy_estimate(), plans.BUSY_LIMIT)
        again = plans.Plan.from_bundle(plan.bundle())
        self.assertEqual((again.steps, again.expected()), (plan.steps, plan.expected()))
        self.assertIn('"op":"copy"', plan.berry())
        with self.assertRaisesRegex(plans.PlanError, "Sonoff's partition table"):
            plans.sonoff_layout_back(b"\0" * SECTOR)

    def test_a_copy_from_where_the_plan_writes_is_refused(self):
        plan = plans.Plan("x", "x", plans.SONOFF_TABLE_SHA256, 1,
                          steps=[plans.Copy(0x20000, 0x9000, SECTOR), plans.Erase(0x20000, SECTOR)])
        with self.assertRaisesRegex(plans.PlanError, "copy is from a region the plan writes"):
            plan.check()
        plan = plans.Plan("x", "x", plans.SONOFF_TABLE_SHA256, 1, steps=[plans.Copy(0x20000, 0x9000, 100)])
        with self.assertRaisesRegex(plans.PlanError, "sector-aligned"):
            plan.check()

    def test_overlapping_writes_and_too_much_at_once_are_refused(self):
        plan = plans.Plan("x", "x", plans.SONOFF_TABLE_SHA256, 1,
                          steps=[plans.Write("a", 0x20000), plans.Erase(0x20000, SECTOR)],
                          blobs={"a": b"\xe9" * 100})
        with self.assertRaisesRegex(plans.PlanError, "overlap"):
            plan.check()
        plan = plans.Plan("x", "x", plans.SONOFF_TABLE_SHA256, 1,
                          steps=[plans.Write("a", 0x20000)], blobs={"a": b"\xe9" * 0x1F0000})
        with self.assertRaisesRegex(plans.PlanError, "split it"):
            plan.check()
        plan = plans.Plan("x", "x", plans.SONOFF_TABLE_SHA256, 1,
                          steps=[plans.Write("a", 0x20001)], blobs={"a": b"\xe9"})
        with self.assertRaisesRegex(plans.PlanError, "aligned"):
            plan.check()

    def test_the_boot_selection_is_espidfs_own(self):
        # As in Sonoff's own flash: sequence 11 starts ota_0, its CRC 0x28fe78fe.
        entry = plans.otadata_selecting(1)
        sequence, _, state, crc = struct.unpack_from("<I20sII", entry)
        self.assertEqual((sequence - 1) % 2, 1)
        self.assertNotIn(sequence, (0, 0xFFFFFFFF))   # ESP-IDF takes neither as a selection
        self.assertEqual(state, 0xFFFFFFFF)
        import binascii
        self.assertEqual(binascii.crc32(struct.pack("<I", 11), 0xFFFFFFFF) & 0xFFFFFFFF, 0x28FE78FE)
        self.assertEqual(crc, binascii.crc32(struct.pack("<I", sequence), 0xFFFFFFFF) & 0xFFFFFFFF)
        self.assertEqual(len(entry), plans.OTADATA_SIZE)
        self.assertEqual(set(entry[SECTOR:]), {0xFF})  # the other entry invalid


class BackToSonoffTests(unittest.TestCase):
    def plans_for(self, stock_slot, running, app_size=0x163874):
        flash, size = stock_flash(stock_slot, app_size)
        from unittest import mock
        with mock.patch.object(plans, "app_length", return_value=size):
            return plans.back_to_sonoff(flash, running=running)

    def test_sonoffs_firmware_is_split_and_selected_last(self):
        first, second = self.plans_for(stock_slot=0, running=1)
        self.assertFalse(first.restart)
        self.assertTrue(second.restart)
        writes = [s for s in first.steps + second.steps if isinstance(s, plans.Write)]
        self.assertEqual(writes[0].address, plans.SONOFF_OTA[0] + SECTOR)
        self.assertEqual(writes[1].address, plans.SONOFF_OTA[0] + SECTOR + writes[0].length)
        # ota_0 is chosen by clearing the boot selection, as the last step.
        self.assertEqual(second.steps[-1], plans.Erase(plans.SONOFF_OTADATA, plans.OTADATA_SIZE))
        for plan in (first, second):
            self.assertLessEqual(plan.busy_estimate(), plans.BUSY_LIMIT)

    def test_the_app_is_measured_in_its_own_slot(self):
        flash, size = stock_flash(stock_slot=0)
        from unittest import mock
        with mock.patch.object(plans, "app_length", return_value=size) as measured:
            plans.back_to_sonoff(flash, running=1)
        at = plans.SONOFF_OTA[0]
        self.assertEqual(measured.call_args.args[0], flash[at:at + layouts.SONOFF_DUAL_OTA.slot_size])

    def test_firmware_kept_in_ota_1_gets_a_boot_selection_written(self):
        _, second = self.plans_for(stock_slot=1, running=0)
        self.assertEqual(second.steps[-1], plans.Write("otadata", plans.SONOFF_OTADATA, whole=True))
        self.assertEqual(second.blobs["otadata"], plans.otadata_selecting(1))

    def test_with_sonoffs_firmware_in_both_slots_it_is_the_one_selected(self):
        # A device Sonoff's update updated keeps the release before in its
        # other slot (the S60TPG's public dump): a backup of it taken whole
        # holds two, and was refused.
        flash = bytearray(stock_flash(stock_slot=1)[0])
        flash[plans.SONOFF_OTA[0] + 80:plans.SONOFF_OTA[0] + 112] = b"esp32_fw".ljust(32, b"\0")
        flash[plans.SONOFF_OTADATA:plans.SONOFF_OTADATA + plans.OTADATA_SIZE] = plans.otadata_selecting(1)
        self.assertEqual(plans.stock_slot(bytes(flash)), 1)
        flash[plans.SONOFF_OTADATA:plans.SONOFF_OTADATA + plans.OTADATA_SIZE] = plans.otadata_selecting(0)
        self.assertEqual(plans.stock_slot(bytes(flash)), 0)
        # No selection: the first, as the bootloader starts it.
        flash[plans.SONOFF_OTADATA:plans.SONOFF_OTADATA + plans.OTADATA_SIZE] = b"\xff" * plans.OTADATA_SIZE
        self.assertEqual(plans.stock_slot(bytes(flash)), 0)

    def test_with_no_sonoff_firmware_there_is_none(self):
        flash = bytearray(stock_flash(stock_slot=0)[0])
        flash[plans.SONOFF_OTA[0] + 80:plans.SONOFF_OTA[0] + 112] = b"other".ljust(32, b"\0")
        with self.assertRaisesRegex(plans.PlanError, "exactly one Sonoff firmware"):
            plans.stock_slot(bytes(flash))

    def test_it_never_writes_the_slot_the_device_runs_from(self):
        with self.assertRaisesRegex(plans.PlanError, "running from"):
            self.plans_for(stock_slot=1, running=1)

    def test_on_a_layout_with_nothing_behind_its_slots_it_writes_what_it_always_has(self):
        # The S60's, the NSPanel's and the TH Elite's: their app, settings, PHY
        # data and boot selection, and nothing else.
        for layout in (layouts.SONOFF_DUAL_OTA, layouts.SONOFF_NSPANEL, layouts.SONOFF_TH_ELITE):
            self.assertEqual(layout.after_slots, (), layout.key)
        first, second = self.plans_for(stock_slot=0, running=1)
        half = SECTOR + first.steps[1].length
        self.assertEqual(first.steps, [plans.Erase(plans.SONOFF_OTA[0], SECTOR),
                                       plans.Write("sonoff", plans.SONOFF_OTA[0] + SECTOR, SECTOR, half - SECTOR)])
        self.assertEqual(second.steps, [
            plans.Write("sonoff", plans.SONOFF_OTA[0] + half, half, 0x163874 - half),
            plans.Write("settings", 0x9000), plans.Write("phy", 0x1F000, whole=True),
            plans.Write("sonoff_head", plans.SONOFF_OTA[0]),
            plans.Erase(plans.SONOFF_OTADATA, plans.OTADATA_SIZE)])
        self.assertEqual(set(second.blobs), {"sonoff", "sonoff_head", "settings", "phy"})

    def test_a_backup_of_something_else_is_refused(self):
        flash, _ = stock_flash()
        with self.assertRaisesRegex(plans.PlanError, "not a backup"):
            plans.back_to_sonoff(flash[:-1], running=1)
        broken = bytearray(flash)
        broken[0x8000] ^= 1
        with self.assertRaisesRegex(plans.PlanError, "not a backup"):
            plans.back_to_sonoff(bytes(broken), running=1)


class CompleteLastTests(unittest.TestCase):
    """The rule every plan that writes an app keeps (plans.py): the app
    verifies only once all it needs is in place. Seen by review: the way back
    to Sonoff's firmware made its app whole before its settings, PHY data,
    a BASICR4's table at 0xC000 and its fctry, and the helper, starting again
    after a power cut there, fell back to it: Sonoff's firmware started on
    Tasmota's settings, or on a BASICR4 with no table where it reads one."""

    def backup(self, layout, slot=0):
        flash = bytearray(b"\xff" * 0x400000)
        flash[layout.sonoff_table_at:layout.sonoff_table_at + SECTOR] = layout.table
        flash[layout.low:layout.otadata] = bytes(range(256)) * ((layout.otadata - layout.low) // 256)
        flash[layout.phy:layout.phy + SECTOR] = b"\x07" * SECTOR
        for _, offset, size in layout.after_slots:
            flash[offset:offset + size] = b"\x3c" * size
        at = layout.ota[slot]
        flash[at:at + 0x3000] = b"\xe9" + bytes(range(1, 256)) + b"\x11" * (0x3000 - 256)
        flash[at + 80:at + 112] = b"esp32_fw".ljust(32, b"\0")
        return bytes(flash)

    def test_cut_after_any_sector_the_app_verifies_only_with_all_it_needs(self):
        # On every layout, Sonoff's firmware in ota_0 beside the helper in
        # ota_1, and in ota_1 beside the helper in ota_0 (an S60 Sonoff's own
        # update had updated).
        for layout in (layouts.SONOFF_DUAL_OTA, layouts.SONOFF_NSPANEL, layouts.SONOFF_TH_ELITE,
                       layouts.SONOFF_BASICR4):
            for slot in (0, 1):
                with self.subTest(layout=layout.key, slot=slot):
                    self.cut_everywhere(layout, slot)

    def cut_everywhere(self, layout, slot):
        from unittest import mock
        backup = self.backup(layout, slot)
        app_at, running = layout.ota[slot], 1 - slot
        needs = [(layout.low, layout.otadata), (layout.phy, layout.phy + SECTOR),
                 *((offset, offset + size) for _, offset, size in layout.after_slots),
                 (layout.sonoff_table_at, layout.sonoff_table_at + SECTOR)]
        with mock.patch.object(plans, "app_length", return_value=0x3000):
            written = plans.back_to_sonoff(backup, running=running, layout=layout)
        # What a cut part way left: Tasmota's settings and filesystem, an app
        # that was not Sonoff's, no table where its firmware reads one; the
        # helper as it is, in the slot it runs from.
        flash = bytearray(b"\x5a" * 0x400000)
        flash[plans.TABLE_ADDRESS:plans.TABLE_ADDRESS + SECTOR] = layout.table   # D5's, or Sonoff's own
        helper_at = layout.ota[running]
        flash[helper_at:helper_at + layout.slot_size] = b"\x48" * layout.slot_size
        seen = []
        for plan in written:
            for step in plan.steps:
                self.assertFalse(isinstance(step, plans.Write) and step.address < helper_at + layout.slot_size
                                 and helper_at < step.address + plan.span(step)[1], "over the helper")
                if isinstance(step, plans.Write):
                    start, length = plan.span(step)
                    data = plans.padded(plan.blobs[step.blob][start:start + length])
                else:
                    data = b"\xff" * step.length
                for offset in range(0, len(data), SECTOR):
                    flash[step.address + offset:step.address + offset + SECTOR] = data[offset:offset + SECTOR]
                    # The app verifies only once it is all there, as ESP-IDF's do.
                    if flash[app_at:app_at + 0x3000] == backup[app_at:app_at + 0x3000]:
                        seen.append(all(flash[a:b] == backup[a:b] for a, b in needs))
        self.assertTrue(seen)
        self.assertTrue(all(seen), "the app was whole before all it needs")


class OntoSonoffsLayoutTests(unittest.TestCase):
    """plans.onto_sonoff_layout: from Tasmota's layout, the helper in its
    app0, an app into Sonoff's ota_1 with all it needs, Sonoff's table last."""

    def plans(self, layout=layouts.SONOFF_DUAL_OTA, app=b"\xe9" + b"\x11" * 0x2FFF, **changed):
        given = {"settings": b"\x22" * (layout.otadata - layout.low), **changed}
        return plans.onto_sonoff_layout(("app", "app_rest"), "an app", app, layout, tasmota_table(),
                                        **given)

    def test_the_settings_go_from_the_safeboots_first_sector_on_first(self):
        # Their write is the first over Tasmota's boot selection: the safeboot
        # is no app from before it, and the helper, in app0, starts again.
        for layout in layouts.ALL:
            with self.subTest(layout=layout.key):
                _, rest = self.plans(layout)
                writes = [step for step in rest.steps if isinstance(step, plans.Write)]
                settings = [step for step in writes if step.blob.startswith("settings")]
                self.assertEqual([step.address for step in settings], [plans.TASMOTA_SAFEBOOT, layout.low])
                self.assertLess(rest.steps.index(settings[0]), rest.steps.index(settings[1]))
                self.assertTrue(all(step.address >= plans.TABLE_ADDRESS + SECTOR or step.address == plans.TABLE_ADDRESS
                                    for step in writes))

    def test_the_app_into_ota_1_its_first_sector_then_the_selection_then_the_table_last(self):
        first, rest = self.plans(identity=b"\x02" * SECTOR)
        layout = layouts.SONOFF_DUAL_OTA
        self.assertEqual([type(step).__name__ for step in first.steps], ["Write", "Erase", "Write"])
        self.assertEqual(first.steps[0].address, 0x3FF000)
        self.assertEqual(first.steps[1], plans.Erase(layout.ota[1], SECTOR))
        self.assertEqual([(step.blob, step.address) for step in rest.steps[-3:]],
                         [("app_head", layout.ota[1]), ("otadata", layout.otadata), ("table", plans.TABLE_ADDRESS)])
        self.assertEqual(rest.blobs["otadata"], plans.otadata_selecting(1))
        self.assertEqual((first.table_sha256, rest.table_sha256), (plans.TASMOTA_TABLE_SHA256,) * 2)
        self.assertEqual(rest.final_table_sha256(), layout.table_sha256)
        self.assertNotIn("identity", rest.blobs)

    def test_named_for_their_events_and_every_sector_a_device_starts_by_written_whole(self):
        # The fault suite times its cuts by "<plan>-<what it writes>"; a whole
        # write keeps the old bytes and puts them back if the new do not read back.
        first, rest = self.plans(layouts.SONOFF_BASICR4, identity=b"\x02" * SECTOR, phy=b"\x07" * SECTOR,
                                 own_table=True)
        self.assertEqual((first.name, rest.name), ("app", "app_rest"))
        whole = {step.blob for plan in (first, rest) for step in plan.steps
                 if isinstance(step, plans.Write) and step.whole}
        self.assertEqual(whole, {"identity", "phy", "own_table", "otadata", "table"})

    def test_an_app_as_long_as_its_slot_fits(self):
        layout = layouts.SONOFF_DUAL_OTA
        self.plans(app=b"\xe9" * layout.slot_size)   # not refused
        with self.assertRaisesRegex(plans.PlanError, "does not fit"):
            self.plans(app=b"\xe9" * (layout.slot_size + 1))

    def test_phy_cleared_or_written_and_what_lies_behind_the_slots_and_a_table_elsewhere(self):
        _, rest = self.plans()
        self.assertIn(plans.Erase(layouts.SONOFF_DUAL_OTA.phy, SECTOR), rest.steps)
        layout = layouts.SONOFF_BASICR4
        _, rest = self.plans(layout, phy=b"\x07" * SECTOR, behind={"fctry": b"\x3c" * 0x6000}, own_table=True)
        written = {step.blob: step.address for step in rest.steps if isinstance(step, plans.Write)}
        self.assertEqual((written["phy"], written["fctry"], written["own_table"]), (layout.phy, 0x3F0000, 0xC000))
        _, without = self.plans(layout)   # ESPHome reads its table where Tasmota's is: no copy there
        self.assertNotIn("own_table", without.blobs)

    def test_what_it_is_not_for_is_refused(self):
        for changed, why in (({"settings": b"\x22"}, "settings"),
                             ({"app": b"\xe9" * (layouts.SONOFF_DUAL_OTA.slot_size + 1)}, "does not fit")):
            with self.subTest(why=why), self.assertRaisesRegex(plans.PlanError, why):
                self.plans(**changed)
        with self.assertRaisesRegex(plans.PlanError, "Tasmota layout"):
            plans.onto_sonoff_layout(("a", "b"), "x", b"\xe9" * 0x2000, layouts.SONOFF_DUAL_OTA,
                                     layouts.SONOFF_DUAL_OTA.table, settings=b"\x22" * 0x14000)

    def test_another_tasmota_layout_keeping_what_a_move_relies_on_is_taken(self):
        # A Tasmota built with a larger filesystem, its app0 shorter: the moves
        # write only where its boot selection, safeboot, app0 and settings are.
        other = tasmota_table_with(spiffs_size=0x100000)
        first, rest = plans.onto_sonoff_layout(("app", "app_rest"), "an app", b"\xe9" + b"\x11" * 0x2FFF,
                                               layouts.SONOFF_DUAL_OTA, other, settings=b"\x22" * 0x14000)
        self.assertEqual({first.table_sha256, rest.table_sha256}, {plans.sha256(other)})
        with self.assertRaisesRegex(plans.PlanError, "Tasmota layout"):
            plans.onto_sonoff_layout(("app", "app_rest"), "an app", b"\xe9" * 0x3000, layouts.SONOFF_DUAL_OTA,
                                     tasmota_table_with(safeboot_at=0x20000), settings=b"\x22" * 0x14000)

    def test_the_helper_s_room_is_left_in_front_of_ota_1(self):
        # Its image in app0 never reaches Sonoff's ota_1 (layouts.HELPER_MOST).
        for layout in layouts.ALL:
            self.assertGreaterEqual(layout.ota[1] - plans.TASMOTA_APP0, layouts.HELPER_MOST, layout.key)


class TasmotaUnderHelperTests(unittest.TestCase):
    def test_safeboot_complete_last_then_its_selection_cleared(self):
        safeboot = b"\xe9" + b"\x01" * 0xC7FFF
        plan = plans.tasmota_under_helper(safeboot, b"\x05" * plans.TASMOTA_NVS_SIZE, tasmota_table())
        self.assertEqual(plan.steps[0], plans.Erase(plans.TASMOTA_SAFEBOOT, SECTOR))
        self.assertEqual([getattr(step, "blob", "erase") for step in plan.steps[1:]],
                         ["safeboot", "settings", "safeboot_head", "erase"])
        self.assertEqual(plan.steps[-1], plans.Erase(plans.TASMOTA_OTADATA, plans.OTADATA_SIZE))
        self.assertEqual(plan.final_table_sha256(), plans.TASMOTA_TABLE_SHA256)   # its table as it is

    def test_what_it_is_not_for_is_refused(self):
        safeboot = b"\xe9" * 0xC8000
        with self.assertRaisesRegex(plans.PlanError, "Tasmota layout"):
            plans.tasmota_under_helper(safeboot, b"\x05" * plans.TASMOTA_NVS_SIZE, layouts.SONOFF_DUAL_OTA.table)
        with self.assertRaisesRegex(plans.PlanError, "size of its NVS"):
            plans.tasmota_under_helper(safeboot, b"\x05", tasmota_table())
        with self.assertRaisesRegex(plans.PlanError, "does not fit"):
            plans.tasmota_under_helper(b"\xe9" * 0xD1000, b"\x05" * plans.TASMOTA_NVS_SIZE, tasmota_table())

    def test_named_for_its_events_and_safeboot_up_to_tasmotas_app_fits(self):
        plan = plans.tasmota_under_helper(b"\xe9" * (plans.TASMOTA_APP0 - plans.TASMOTA_SAFEBOOT),
                                          b"\x05" * plans.TASMOTA_NVS_SIZE, tasmota_table())
        self.assertEqual((plan.name, plan.title), ("tasmota", "Tasmota's safeboot"))


class BasicR4BackToSonoffTests(unittest.TestCase):
    """Its firmware reads its table at 0xC000, behind which its own partitions
    come before its settings."""

    LAYOUT = layouts.SONOFF_BASICR4

    def backup(self):
        flash = bytearray(b"\xff" * 0x400000)
        flash[0xC000:0xD000] = self.LAYOUT.table
        flash[0xD000:0x2C000] = bytes(range(256)) * (0x1F000 // 256)
        at = self.LAYOUT.ota[0]
        flash[at:at + 4] = b"\xe9\x01\x02\x2f"
        flash[at + 80:at + 112] = b"esp32_fw".ljust(32, b"\0")
        return bytes(flash)

    def test_its_table_goes_back_where_its_firmware_reads_it_with_all_in_front_of_its_boot_selection(self):
        from unittest import mock
        backup = self.backup()
        with mock.patch.object(plans, "app_length", return_value=0x163090):
            first, second = plans.back_to_sonoff(backup, running=1, layout=self.LAYOUT)
        self.assertEqual(first.steps[0], plans.Erase(self.LAYOUT.ota[0], SECTOR))
        self.assertIn(plans.Write("table", 0xC000, whole=True), second.steps)
        self.assertEqual(second.blobs["table"], self.LAYOUT.table)
        self.assertIn(plans.Write("settings", 0xD000), second.steps)
        self.assertEqual(second.blobs["settings"], backup[0xD000:self.LAYOUT.otadata])
        self.assertEqual(second.final_table_sha256(), self.LAYOUT.table_sha256)  # 0x8000's copy stays
        for plan in (first, second):
            self.assertLessEqual(plan.busy_estimate(), plans.BUSY_LIMIT)

    def test_its_partitions_behind_the_slots_go_back_as_the_backup_has_them(self):
        # fctry, the Matter SDK's factory data, empty on the one read out, is
        # where Tasmota's filesystem goes: made-up data stands for what another
        # might hold.
        from unittest import mock
        backup = bytearray(self.backup())
        backup[0x3F0000:0x3F6000] = bytes(range(255, -1, -1)) * (0x6000 // 256)
        flash = bytearray(backup)
        flash[0x3B0000:0x3FF000] = b"\x42" * 0x4F000  # Tasmota's filesystem
        with mock.patch.object(plans, "app_length", return_value=0x163090):
            first, second = plans.back_to_sonoff(bytes(backup), running=1, layout=self.LAYOUT)
        for plan in (first, second):
            for step in plan.steps:
                if isinstance(step, plans.Write):
                    start, length = plan.span(step)
                    flash[step.address:step.address + length] = plan.blobs[step.blob][start:start + length]
        self.assertEqual(flash[0x3F0000:0x3F6000], backup[0x3F0000:0x3F6000])
        # Before the app's first sector and the boot selection, so a power cut
        # leaves Tasmota or the helper starting.
        self.assertEqual(second.steps[-4:-1], [plans.Write("fctry", 0x3F0000),
                                               plans.Write("table", 0xC000, whole=True),
                                               plans.Write("sonoff_head", self.LAYOUT.ota[0])])
        self.assertLessEqual(second.busy_estimate(), plans.BUSY_LIMIT)

    def test_a_backup_with_no_table_at_0xc000_is_refused(self):
        backup = bytearray(self.backup())
        backup[0x8000:0x9000], backup[0xC000:0xD000] = backup[0xC000:0xD000], b"\xff" * SECTOR
        with self.assertRaisesRegex(plans.PlanError, "not a backup"):
            plans.back_to_sonoff(bytes(backup), running=1, layout=self.LAYOUT)


class PlanCheckTests(unittest.TestCase):
    """Plan.check, the last word before a plan reaches the device: each refusal
    for its own reason, and each limit allowed up to it and refused past it."""

    FLASH = 0x400000

    @staticmethod
    def plan(*steps, name="x", **blobs):
        return plans.Plan(name, "x", plans.SONOFF_TABLE_SHA256, 1, steps=list(steps), blobs=blobs)

    def refused(self, plan, reason):
        with self.assertRaises(plans.PlanError) as refusal:
            plan.check()
        self.assertEqual(str(refusal.exception), reason)

    def allowed(self, plan):
        self.assertIs(plan.check(), plan)

    def test_a_name_that_is_not_a_plain_word(self):
        self.refused(self.plan(name="two words"), "plan name 'two words' is not a plain word")

    def test_a_write_of_data_it_does_not_have(self):
        self.refused(self.plan(plans.Write("b", 0x20000), a=b"\xe9"), "x: no data called b")

    def test_a_write_off_a_sector(self):
        data = b"\xe9" * (2 * SECTOR)
        self.refused(self.plan(plans.Write("a", 0x20001), a=data), "x: a is not sector-aligned")
        self.refused(self.plan(plans.Write("a", 0x20000, start=1), a=data), "x: a is not sector-aligned")
        self.allowed(self.plan(plans.Write("a", 0x20000, start=SECTOR), a=data))

    def test_a_write_of_nothing_or_past_its_data(self):
        data = b"\xe9" * (SECTOR + 100)
        self.refused(self.plan(plans.Write("a", 0x20000, length=0), a=data), "x: a slice is outside it")
        self.allowed(self.plan(plans.Write("a", 0x20000, length=1), a=data))
        self.refused(self.plan(plans.Write("a", 0x20000, start=SECTOR, length=101), a=data),
                     "x: a slice is outside it")
        self.allowed(self.plan(plans.Write("a", 0x20000, start=SECTOR, length=100), a=data))

    def test_a_whole_write_held_in_the_devices_memory(self):
        self.allowed(self.plan(plans.Write("a", 0x20000, whole=True), a=b"\xe9" * plans.WHOLE_LIMIT))
        self.refused(self.plan(plans.Write("a", 0x20000, whole=True), a=b"\xe9" * (plans.WHOLE_LIMIT + 1)),
                     "x: a is too big to write whole")

    def test_an_erase_off_a_sector_or_of_nothing(self):
        for erase in (plans.Erase(0x20001, SECTOR), plans.Erase(0x20000, SECTOR + 1), plans.Erase(0x20000, 0)):
            self.refused(self.plan(erase), "x: an erase is not sector-aligned")
        self.allowed(self.plan(plans.Erase(0x20000, SECTOR)))

    def test_a_copy_off_a_sector_or_of_nothing(self):
        for copy in (plans.Copy(0x20001, 0x30000, SECTOR), plans.Copy(0x20000, 0x30001, SECTOR),
                     plans.Copy(0x20000, 0x30000, SECTOR + 1), plans.Copy(0x20000, 0x30000, 0)):
            self.refused(self.plan(copy), "x: a copy is not sector-aligned")
        self.allowed(self.plan(plans.Copy(0x20000, 0x30000, SECTOR)))

    def test_a_step_of_no_known_kind(self):
        self.refused(self.plan("erase it"), "x: unknown step 'erase it'")

    def test_steps_that_overlap(self):
        erase, write = plans.Erase(0x20000, 2 * SECTOR), plans.Write("a", 0x21000)
        self.refused(self.plan(erase, write, a=b"\xe9"), f"x: {erase} and {write} overlap")
        self.allowed(self.plan(plans.Erase(0x20000, SECTOR), write, a=b"\xe9"))
        # An app's first sector, cleared first and written last (plans.app_steps):
        # that sector alone, and in that order.
        head = plans.Write("a", 0x20000)
        self.allowed(self.plan(plans.Erase(0x20000, SECTOR), head, a=b"\xe9"))
        with self.assertRaisesRegex(plans.PlanError, "a is no app: it is not longer than a sector"):
            plans.app_steps("a", b"\xe9" * SECTOR, 0x20000)
        self.assertEqual(plans.app_steps("a", b"\xe9" * (SECTOR + 1), 0x20000)[1], [plans.Write("a_head", 0x20000)])
        self.refused(self.plan(head, plans.Erase(0x20000, SECTOR), a=b"\xe9"),
                     f"x: {head} and {plans.Erase(0x20000, SECTOR)} overlap")

    def test_a_step_outside_the_flash(self):
        self.allowed(self.plan(plans.Write("a", self.FLASH - SECTOR), a=b"\xe9" * SECTOR))
        for step in (plans.Erase(self.FLASH, SECTOR), plans.Erase(-SECTOR, SECTOR)):
            self.refused(self.plan(step), "x: a step is outside the 4 MiB flash")

    def test_a_copy_from_outside_the_flash(self):
        self.allowed(self.plan(plans.Copy(self.FLASH - SECTOR, 0x20000, SECTOR)))
        self.refused(self.plan(plans.Copy(self.FLASH, 0x20000, SECTOR)),
                     "x: a copy is from outside the 4 MiB flash")

    def test_a_copy_from_beside_a_region_written_is_allowed(self):
        # Only a copy from where the plan writes is refused
        # (test_a_copy_from_where_the_plan_writes_is_refused): one next to it is not.
        self.allowed(self.plan(plans.Copy(0x20000, 0x9000, SECTOR), plans.Erase(0x21000, SECTOR)))
        self.allowed(self.plan(plans.Copy(0x21000, 0x9000, SECTOR), plans.Erase(0x20000, SECTOR)))

    def test_a_plan_keeping_the_device_busy_too_long(self):
        from unittest import mock
        plan = self.plan(plans.Write("a", 0x20000), a=b"\xe9" * 0x100000)
        with mock.patch.object(plans, "BUSY_LIMIT", plan.busy_estimate()):
            self.allowed(plan)
        with mock.patch.object(plans, "BUSY_LIMIT", plan.busy_estimate() - 0.01):
            with self.assertRaisesRegex(plans.PlanError, "keeps the device busy past .* s; split it"):
                plan.check()



class WhatTheDeviceIsGivenTests(unittest.TestCase):
    """A write of part of its data - Sonoff's app split in two - is hashed,
    padded and timed as that part, in what the device is given and checks."""

    def setUp(self):
        self.data = bytes(range(256)) * 32   # two sectors
        self.plan = plans.Plan("x", "x", plans.SONOFF_TABLE_SHA256, 1,
                               steps=[plans.Write("a", 0x20000, SECTOR, SECTOR - 100),
                                      plans.Erase(0x30000, SECTOR)],
                               blobs={"a": self.data})
        self.part = self.data[SECTOR:2 * SECTOR - 100]

    def test_what_the_device_reports_is_the_hash_of_the_part_written(self):
        self.assertEqual(self.plan.expected(), {"step0": plans.sha256(self.part), "step1": "erased"})

    def test_the_berry_plan_gives_the_part_its_padding_and_their_hashes(self):
        import json
        write, erase = json.loads(self.plan.berry())
        self.assertEqual((write["first"], write["len"], write["sha"], write["pad"], write["padsha"]),
                         (1, SECTOR - 100, plans.sha256(self.part), 100, plans.sha256(b"\xff" * 100)))
        self.assertEqual(erase["sha"], plans.sha256(b"\xff" * SECTOR))

    def test_copies_count_towards_the_time_busy_as_writes_do(self):
        alone = self.plan.busy_estimate()
        self.plan.steps.append(plans.Copy(0x100000, 0x40000, 0x10000))
        self.assertAlmostEqual(self.plan.busy_estimate(), alone + 0x10000 * plans.SECONDS_PER_BYTE)


class WholeWriteTests(unittest.TestCase):
    def test_what_is_already_in_place_is_not_fetched_into_memory_first(self):
        # A classic ESP32's bootloader, held whole, is more than the full Tasmota
        # has free, and every conversion has already put it there.
        program = Path(plans.__file__).parents[1] / "espressif/safeboot/repartition/berry/plan.be.tmpl"
        body = program.read_text(encoding="utf-8").split("def write_whole(step)")[1]
        self.assertLess(body.index('sha_region(address, total) == bytes(step["sha"])'), body.index("fetch_chunk"))


if __name__ == "__main__":
    unittest.main()
