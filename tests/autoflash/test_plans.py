"""Plans: what the device is to write, checked before anything is sent."""
import struct
import unittest

from tests.espressif.test_esp8266_image import eboot_image
from tools.autoflash import plans
from tools.espressif import layouts
from tools.espressif import tasmota_release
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
        at = layouts.SONOFF_DUAL_OTA.ota[slot]
        flash[at:at + 4] = b"\xe9\x01\x02\x2f"
        flash[at + 80:at + 112] = project.ljust(32, b"\0")  # as an app description pads it
    return bytes(flash), app_size


def tasmota_table():
    """The table a conversion to Tasmota writes, made from Tasmota's own."""
    from tests.espressif.test_tasmota_release import partition_sector
    return tasmota_release.target_table(partition_sector(tasmota_release.OFFICIAL_PARTITIONS))


def tasmota_table_with(spiffs_size=None, safeboot_at=None):
    """Tasmota's own table, its filesystem's size or its safeboot's place changed."""
    from tests.espressif.test_tasmota_release import partition_sector
    rows = []
    for row in tasmota_release.OFFICIAL_PARTITIONS:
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
    """The partition table the device has once `plan` is done, as the helper
    is told it (Plan.new_table_at)."""
    for step in plan.steps:
        if isinstance(step, plans.Write) and step.address == plan.new_table_at:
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
                self.assertEqual((plan.table_sha256, final_table(plan)),
                                 (layout.table_sha256, plans.TASMOTA_TABLE_SHA256))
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
    def test_from_sonoffs_firmware_the_identity_goes_with_esphome_before_the_selection(self):
        # Seen by review: ESPHome written whole before the identity verified,
        # and the helper, starting again after a power cut, fell back to it:
        # the identity was never written. The identity first, then ESPHome
        # complete last (plans.app_steps), then the selection.
        image = b"\xe9" * 0x3000
        plan = plans.esphome_beside_helper(image, layouts.SONOFF_DUAL_OTA, 1, b"\x02" * SECTOR)
        self.assertEqual(plan.steps, [plans.Write("identity", 0x3FF000, whole=True),
                                      plans.Erase(layouts.SONOFF_DUAL_OTA.ota[0], SECTOR),
                                      plans.Write("esphome", layouts.SONOFF_DUAL_OTA.ota[0] + SECTOR, SECTOR),
                                      plans.Write("esphome_head", layouts.SONOFF_DUAL_OTA.ota[0]),
                                      plans.Write("otadata", layouts.SONOFF_DUAL_OTA.otadata, whole=True)])
        self.assertEqual(plan.blobs["esphome_head"] + plan.blobs["esphome"][SECTOR:], image)
        alone = plans.esphome_beside_helper(b"\xe9" * 0x3000, layouts.SONOFF_DUAL_OTA, 0)
        self.assertEqual([getattr(step, "blob", "erase") for step in alone.steps],
                         ["erase", "esphome", "esphome_head", "otadata"])
        with self.assertRaisesRegex(plans.PlanError, "one sector"):
            plans.esphome_beside_helper(b"\xe9" * 0x3000, layouts.SONOFF_DUAL_OTA, 1, b"\x02" * 10)

    def test_the_bootloader_alone_kept_to_the_slot_it_is_told(self):
        plan = plans.bootloader(b"\xe9" * 0x5000, address=0x1000)
        self.assertEqual(plan.name, "bootloader")
        self.assertEqual(plan.steps, [plans.Write("bootloader", 0x1000, whole=True)])

    def test_a_table_read_elsewhere_is_copied_before_the_bootloader_that_reads_it_here(self):
        layout = layouts.SONOFF_BASICR4
        plan = plans.bootloader(b"\xe9" * 0x5000, table_sha256=layout.table_sha256, table_copy=layout.table)
        self.assertEqual(plan.steps, [plans.Write("table", plans.TABLE_ADDRESS, whole=True),
                                      plans.Write("bootloader", 0, whole=True)])
        self.assertEqual((plan.blobs["table"], final_table(plan)), (layout.table, layout.table_sha256))
        with self.assertRaisesRegex(plans.PlanError, "not the one the plan is for"):
            plans.bootloader(b"\xe9" * 0x5000, table_sha256=layout.table_sha256,
                             table_copy=layouts.SONOFF_DUAL_OTA.table)

    def test_from_ota_0_esphome_goes_into_ota_1(self):
        plan = plans.esphome_beside_helper(b"\xe9" + b"\0" * 0x3000, layouts.SONOFF_DUAL_OTA, running=0)
        self.assertEqual(plan.steps[0].address, layouts.SONOFF_DUAL_OTA.ota[1])
        self.assertEqual(plan.blobs["otadata"], plans.otadata_selecting(1))

    def test_overlapping_and_unaligned_writes_are_refused(self):
        plan = plans.Plan("x", "x", plans.SONOFF_TABLE_SHA256,
                          steps=[plans.Write("a", 0x20000), plans.Erase(0x20000, SECTOR)],
                          blobs={"a": b"\xe9" * 100})
        with self.assertRaisesRegex(plans.PlanError, "overlap"):
            plan.check()
        plan = plans.Plan("x", "x", plans.SONOFF_TABLE_SHA256,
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
        writes = [s for s in first.steps + second.steps if isinstance(s, plans.Write)]
        self.assertEqual(writes[0].address, layouts.SONOFF_DUAL_OTA.ota[0] + SECTOR)
        self.assertEqual(writes[1].address, layouts.SONOFF_DUAL_OTA.ota[0] + SECTOR + writes[0].length)
        # ota_0 is chosen by clearing the boot selection, as the last step.
        self.assertEqual(second.steps[-1], plans.Erase(layouts.SONOFF_DUAL_OTA.otadata, plans.OTADATA_SIZE))

    def test_the_app_is_measured_in_its_own_slot(self):
        flash, size = stock_flash(stock_slot=0)
        from unittest import mock
        with mock.patch.object(plans, "app_length", return_value=size) as measured:
            plans.back_to_sonoff(flash, running=1)
        at = layouts.SONOFF_DUAL_OTA.ota[0]
        self.assertEqual(measured.call_args.args[0], flash[at:at + layouts.SONOFF_DUAL_OTA.slot_size])

    def test_firmware_kept_in_ota_1_gets_a_boot_selection_written(self):
        _, second = self.plans_for(stock_slot=1, running=0)
        self.assertEqual(second.steps[-1], plans.Write("otadata", layouts.SONOFF_DUAL_OTA.otadata, whole=True))
        self.assertEqual(second.blobs["otadata"], plans.otadata_selecting(1))

    def test_with_sonoffs_firmware_in_both_slots_it_is_the_one_selected(self):
        # A device Sonoff's update updated keeps the release before in its
        # other slot (the S60TPG's public dump): a backup of it taken whole
        # holds two, and was refused.
        flash = bytearray(stock_flash(stock_slot=1)[0])
        flash[layouts.SONOFF_DUAL_OTA.ota[0] + 80:layouts.SONOFF_DUAL_OTA.ota[0] + 112] = b"esp32_fw".ljust(32, b"\0")
        flash[layouts.SONOFF_DUAL_OTA.otadata:layouts.SONOFF_DUAL_OTA.otadata + plans.OTADATA_SIZE] = plans.otadata_selecting(1)
        self.assertEqual(plans.stock_slot(bytes(flash)), 1)
        flash[layouts.SONOFF_DUAL_OTA.otadata:layouts.SONOFF_DUAL_OTA.otadata + plans.OTADATA_SIZE] = plans.otadata_selecting(0)
        self.assertEqual(plans.stock_slot(bytes(flash)), 0)
        # No selection: the first, as the bootloader starts it.
        flash[layouts.SONOFF_DUAL_OTA.otadata:layouts.SONOFF_DUAL_OTA.otadata + plans.OTADATA_SIZE] = b"\xff" * plans.OTADATA_SIZE
        self.assertEqual(plans.stock_slot(bytes(flash)), 0)

    def test_with_no_sonoff_firmware_there_is_none(self):
        flash = bytearray(stock_flash(stock_slot=0)[0])
        flash[layouts.SONOFF_DUAL_OTA.ota[0] + 80:layouts.SONOFF_DUAL_OTA.ota[0] + 112] = b"other".ljust(32, b"\0")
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
        self.assertEqual(first.steps, [plans.Erase(layouts.SONOFF_DUAL_OTA.ota[0], SECTOR),
                                       plans.Write("sonoff", layouts.SONOFF_DUAL_OTA.ota[0] + SECTOR, SECTOR, half - SECTOR)])
        self.assertEqual(second.steps, [
            plans.Write("sonoff", layouts.SONOFF_DUAL_OTA.ota[0] + half, half, 0x163874 - half),
            plans.Write("settings", 0x9000), plans.Write("phy", 0x1F000, whole=True),
            plans.Write("sonoff_head", layouts.SONOFF_DUAL_OTA.ota[0]),
            plans.Erase(layouts.SONOFF_DUAL_OTA.otadata, plans.OTADATA_SIZE)])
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


class SonoffsSettingsTests(unittest.TestCase):
    """No plan carried out beside Sonoff's app writes over its settings while that app is whole, on any layout: what
    lets the installer say the settings are, by the app alone (routes/espressif/helper.holds_sonoffs)."""

    def test_no_plan_reaches_sonoffs_settings_before_its_app_is_gone(self):
        app, table = b"\xe9" + b"\x11" * 0x2FFF, tasmota_table()
        for layout in layouts.ALL:
            safeboot = b"\xe9" + b"\x5a" * (layout.ota[0] - plans.TASMOTA_SAFEBOOT + 2 * SECTOR)
            beside = {   # each plan by the slot Sonoff's app is in
                "D5": (0, plans.bootloader(b"\xe9" * 0x3000, table_sha256=layout.table_sha256, table_copy=layout.table)),
                "I1, ota_0": (0, plans.esphome_beside_helper(app, layout, 1, b"\1" * SECTOR)),
                "I1, ota_1": (1, plans.esphome_beside_helper(app, layout, 0, b"\1" * SECTOR)),
                "S1": (0, plans.tasmota_beside_helper(safeboot, b"\2" * plans.TASMOTA_NVS_SIZE, table, layout))}
            for name, (slot, plan) in beside.items():
                gone, reached = False, False
                with self.subTest(layout=layout.key, plan=name):
                    for step in plan.steps:
                        length = step.length if isinstance(step, plans.Erase) else plan.span(step)[1]
                        if step.address < layout.nvs + layout.nvs_size and layout.nvs < step.address + length:
                            reached = True
                            self.assertTrue(gone, f"{step} is over the settings")
                        gone = gone or step.address <= layout.ota[slot] < step.address + length
                    self.assertEqual((gone, reached), {"D5": (False, False), "S1": (True, True)}.get(name, (True, False)))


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
        self.assertEqual(final_table(rest), layout.table_sha256)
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
        self.assertEqual(final_table(plan), plans.TASMOTA_TABLE_SHA256)   # its table as it is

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
        self.assertEqual(final_table(second), self.LAYOUT.table_sha256)  # 0x8000's copy stays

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
        return plans.Plan(name, "x", plans.SONOFF_TABLE_SHA256, steps=list(steps), blobs=blobs)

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

    def test_a_plan_is_bounded_by_its_own_devices_flash(self):
        # 1 MiB (an ESP8266's), and 8 MiB, past the 4 MiB every plan had.
        small = self.plan(plans.Erase(0x100000, SECTOR))
        small.flash_size = 0x100000
        self.refused(small, "x: a step is outside the 1 MiB flash")
        small.steps = [plans.Erase(0xFF000, SECTOR)]
        self.allowed(small)
        large = self.plan(plans.Erase(0x7FF000, SECTOR))
        large.flash_size = 0x800000
        self.allowed(large)
        odd = self.plan(plans.Erase(0x80000, SECTOR))
        odd.flash_size = 0x80000
        self.refused(odd, "x: a step is outside the 512 KiB flash")
        # An erase reaching past the end, though another step ends later in the list.
        large.steps = [plans.Erase(0x7FF000, 0x2000), plans.Erase(0x100000, SECTOR)]
        self.refused(large, "x: a step is outside the 8 MiB flash")



# A Beken device's download slot and its run's record past it, as the
# helper's /info says them on the Beken SDK's 4 MB table.
SLOT = (0x286000, 0x3DE000)
FAL_TABLE = "922fb57d1de2b2f752bada1597fb1f3f16e677069560a9294e67e1cf40c95ea8"


def any_image(title, image):
    """A family's image check that takes every image (plans.download_slot's
    `installable`), where its own are not what a test is of."""


def beken_image(size=0x3400, version="9.9.9", name="app"):
    """A made-up firmware packed as the S61's bootloader takes it: bytes that
    do not compress, so its image is about as long."""
    import hashlib
    from tools.beken import rbl
    firmware = b"".join(hashlib.sha256(i.to_bytes(4, "little")).digest() for i in range(size // 32))
    return rbl.pack(firmware, name=name, version=version)


def installs(slot):
    """What the S61's stock bootloader starts, given the download slot's
    bytes, as it is seen to (docs/beken-research.md#what-the-bootloader-checks):
    the image there where it is whole - header and body CRC-32s, the
    firmware's size and hash, named "app" - else the app it has, the helper."""
    from tools.beken import rbl
    try:
        image = rbl.unpack(slot)
    except rbl.RblError:
        return "helper"
    return "new" if rbl.header(slot).name == "app" and image else "helper"


class BekenDownloadSlotTests(unittest.TestCase):
    """plans.download_slot: a Beken device's next firmware into its download
    slot, checked first as its family checks it, its header written last."""

    def test_its_header_cleared_first_and_written_last_the_rest_hashed_again_before(self):
        image = beken_image()
        plan = plans.download_slot("esphome", "ESPHome", image, SLOT, FAL_TABLE, installable=any_image)
        self.assertEqual(plan.steps, [plans.Erase(0x286000, SECTOR), plans.Write("esphome", 0x287000, SECTOR),
                                      plans.Write("esphome_head", 0x286000)])
        self.assertEqual((plan.table_sha256, plan.commits_at, plan.new_table_at), (FAL_TABLE, 0x286000, None))
        self.assertEqual(plan.blobs["esphome_head"], image[:SECTOR])

    def test_cut_after_any_sector_the_device_starts_the_helper_or_the_whole_new_firmware(self):
        # What an earlier conversion left in the slot: the helper's own RBL,
        # which its install erased the first sector of, and more past it.
        image = beken_image()
        for left in (b"\xff", b"\x5a"):
            with self.subTest(left=left):
                slot = bytearray(left * (SLOT[1] - SLOT[0]))
                slot[:SECTOR] = b"\xff" * SECTOR
                plan = plans.download_slot("esphome", "ESPHome", image, SLOT, FAL_TABLE, installable=any_image)
                seen = []
                for step in plan.steps:
                    if isinstance(step, plans.Erase):
                        data = b"\xff" * step.length
                    else:
                        start, length = plan.span(step)
                        data = plans.padded(plan.blobs[step.blob][start:start + length])
                    for offset in range(0, len(data), SECTOR):
                        at = step.address - SLOT[0] + offset
                        sector = data[offset:offset + SECTOR]
                        if at == 0 and isinstance(step, plans.Write):
                            # The helper writes the header's 96 bytes after the
                            # rest of its sector (layout_libretiny.c's
                            # plat_write_last): cut between the two, no header.
                            slot[96:SECTOR] = sector[96:]
                            seen.append((step.blob, installs(bytes(slot))))
                        slot[at:at + SECTOR] = sector
                        seen.append((getattr(step, "blob", "erase"), installs(bytes(slot))))
                self.assertTrue(all(started == "helper" for _, started in seen[:-1]), seen)
                self.assertEqual(seen[-1], ("esphome_head", "new"))

    def test_the_familys_check_comes_before_anything_is_planned(self):
        checked = []

        def installable(title, image):
            checked.append((title, image))
            raise plans.PlanError(f"{title} is not one this loader takes")
        with self.assertRaisesRegex(plans.PlanError, "^ESPHome is not one this loader takes$"):
            plans.download_slot("esphome", "ESPHome", beken_image(), SLOT, FAL_TABLE, installable=installable)
        self.assertEqual(checked, [("ESPHome", beken_image())])

    def test_the_slot_is_bounded_by_the_devices_flash(self):
        image = beken_image()
        plan = plans.download_slot("esphome", "ESPHome", image, (0xF0000, 0x100000), FAL_TABLE, flash_size=0x100000,
                                   installable=any_image)
        self.assertEqual(plan.flash_size, 0x100000)
        with self.assertRaisesRegex(plans.PlanError, "outside the 1 MiB flash"):
            plans.download_slot("esphome", "ESPHome", image, (0xFE000, 0x110000), FAL_TABLE, flash_size=0x100000,
                                installable=any_image)

    def test_an_image_filling_the_slot_up_to_the_record_fits(self):
        image = beken_image()
        room = (SLOT[0], SLOT[0] + len(plans.padded(image)))
        self.assertTrue(plans.download_slot("openbeken", "OpenBeken", image, room, FAL_TABLE,
                                            installable=any_image).steps)
        with self.assertRaisesRegex(plans.PlanError, "does not fit"):
            plans.download_slot("openbeken", "OpenBeken", image, (room[0], room[1] - SECTOR), FAL_TABLE,
                                installable=any_image)



def esp8266_flash(flag=0):
    """A made-up 1 MB ESP8266 flash under boot_v1.7 (size map 2), its live
    parameters naming user2 in normal mode, where the helper runs."""
    from tools.espressif import esp8266_boot
    flash = bytearray(b"\xff" * 0x100000)
    flash[0:4] = b"\xe9\x02\x00\x20"
    at = esp8266_boot.layout_of(2)
    for copy in at.params:
        flash[copy:copy + SECTOR] = esp8266_boot.normal(bytes([0, 0x87]) + bytes(SECTOR - 2), user2=True)
    flash[at.flag:at.flag + 4] = bytes([flag, 0, 0, 0])
    return flash


def carried_out(flash, plan, until=None):
    """`flash` as `plan` leaves it, each sector in turn, stopped after `until` of them."""
    done = 0
    for step in plan.steps:
        if isinstance(step, plans.Erase):
            data = b"\xff" * step.length
        else:
            start, length = plan.span(step)
            data = plans.padded(plan.blobs[step.blob][start:start + length])
        for offset in range(0, len(data), SECTOR):
            if until is not None and done == until:
                return flash
            flash[step.address + offset:step.address + offset + SECTOR] = data[offset:offset + SECTOR]
            done += 1
    return flash


class Esp8266LinkTests(unittest.TestCase):
    """plans.esp8266_link and esp8266_selecting: a link of the ESP8266 helper
    beside the one it runs from, its first sector last; then, a plan of its
    own made from the parameters as that leaves them, the boot parameter
    naming it, the flag last of all."""
    IMAGE = b"\xea\x04" + bytes(range(256)) * 0x30

    def plan(self, flash, installable=any_image, **kwargs):
        """The plan that writes user1 from user2."""
        return plans.esp8266_link("user1", "the installer at user1", self.IMAGE, 0x1000, 0x51000, "ab" * 32,
                                  installable=installable, flash_size=0x100000, **kwargs)

    def selecting(self, flash):
        """The plan that names user1, from `flash`'s parameters as they are."""
        from tools.espressif import esp8266_boot
        at = esp8266_boot.layout_of(2)
        now = bytes(flash[at.params[0]:at.flag + SECTOR])
        live = esp8266_boot.live_params(bytes(flash))
        param = esp8266_boot.normal(bytes(flash[live:live + SECTOR]), user2=False)
        return plans.esp8266_selecting("user1_start", "the boot parameter naming user1", at.params[0], now, param,
                                       "ab" * 32, flash_size=0x100000)

    def test_the_head_is_last_of_the_link_and_the_flag_last_of_the_parameters(self):
        plan = self.plan(esp8266_flash(), wifi=(0xF7000, b"\x01" * SECTOR))
        self.assertEqual(plan.steps, [
            plans.Write("wifi", 0xF7000, whole=True), plans.Erase(0x1000, SECTOR), plans.Write("user1", 0x2000, SECTOR),
            plans.Write("user1_head", 0x1000)])
        self.assertEqual((plan.commits_at, plan.new_table_at, plan.flash_size), (0x1000, None, 0x100000))
        selecting = self.selecting(esp8266_flash())
        self.assertEqual(selecting.steps, [plans.Write("parameters", 0xFE000, whole=True),
                                           plans.Write("parameter_flag", 0xFF000, whole=True)])
        self.assertEqual((selecting.commits_at, selecting.new_table_at), (0xFF000, None))
        self.assertEqual(selecting.blobs["parameter_flag"], b"\x01\0\0\0" + b"\xff" * (SECTOR - 4))

    def test_the_copy_the_flag_does_not_name_is_the_one_written(self):
        for flag, written, named in ((0, 0xFE000, 1), (0xFF, 0xFD000, 0), (1, 0xFD000, 0)):
            with self.subTest(flag=flag):
                plan = self.selecting(esp8266_flash(flag))
                self.assertEqual(plan.steps[-2].address, written)
                self.assertEqual(plan.blobs["parameter_flag"][0], named)

    def test_cut_after_any_sector_the_device_starts_the_link_it_ran_or_the_new_one_whole(self):
        from tools.espressif import esp8266_boot
        at = esp8266_boot.layout_of(2)
        plan = self.plan(esp8266_flash())
        total = 1 + plan.blocks()   # the erase, then each sector written
        for until in range(total + 1):
            with self.subTest(until=until):
                flash = carried_out(esp8266_flash(), plan, until)
                live = esp8266_boot.live_params(bytes(flash))
                self.assertEqual(esp8266_boot.chosen(bytes(flash[live:live + 8]), at).start, 0x81000,
                                 "the link it runs from, until the parameters name the new one")
                if until < total:
                    self.assertNotEqual(bytes(flash[0x1000:0x1000 + SECTOR]), self.IMAGE[:SECTOR],
                                        "no whole image at user1 until its head is written")
        flash = carried_out(esp8266_flash(), plan, total)
        selecting = self.selecting(flash)
        for until in range(selecting.blocks() + 1):
            with self.subTest(selecting=until):
                done = carried_out(bytearray(flash), selecting, until)
                live = esp8266_boot.live_params(bytes(done))
                started = esp8266_boot.chosen(bytes(done[live:live + 8]), at).start
                self.assertEqual(started, 0x1000 if until == selecting.blocks() else 0x81000)
        self.assertEqual(bytes(flash[0x1000:0x1000 + len(self.IMAGE)]), self.IMAGE)

    def test_it_is_refused_where_it_reaches_what_it_must_end_before_or_past_the_flash(self):
        from tools.espressif import esp8266_boot
        at = esp8266_boot.layout_of(2)
        with self.assertRaisesRegex(plans.PlanError, "does not fit at 0x1000, in front of 0x2000"):
            plans.esp8266_link("user1", "the installer", self.IMAGE, 0x1000, 0x2000, "ab" * 32,
                               installable=any_image, flash_size=0x100000)
        with self.assertRaisesRegex(plans.PlanError, "outside the 512 KiB flash"):
            plans.esp8266_link("user1", "the installer", self.IMAGE, 0x7F000, 0xFF000, "ab" * 32,
                               installable=any_image, flash_size=0x80000)
        flash = esp8266_flash()
        with self.assertRaisesRegex(plans.PlanError, "outside the 512 KiB flash"):
            plans.esp8266_selecting("user1_start", "the boot parameter", at.params[0],
                                    bytes(flash[at.params[0]:]), bytes(SECTOR), "ab" * 32, flash_size=0x80000)
        with self.assertRaisesRegex(plans.PlanError, "two copies and a flag"):
            plans.esp8266_selecting("user1_start", "the boot parameter", at.params[0], bytes(SECTOR), bytes(SECTOR),
                                    "ab" * 32, flash_size=0x100000)

    def test_the_familys_check_comes_first(self):
        def installable(title, image):
            raise plans.PlanError(f"{title} is not one boot.bin starts")
        with self.assertRaisesRegex(plans.PlanError, "^the installer at user1 is not one boot.bin starts$"):
            self.plan(esp8266_flash(), installable=installable)


class Esp8266EbootImageTests(unittest.TestCase):
    """plans.esp8266_eboot_image: firmware an ESP8266 runs under Arduino's
    eboot (Tasmota's), written by the helper from the link it runs from."""
    IMAGE = eboot_image(0x6000, 1)
    END = 0xAD000   # a helper's high link

    def plan(self, image=IMAGE, end=END, clear=()):
        return plans.esp8266_eboot_image("tasmota", "official Tasmota", image, b"S" * SECTOR, 0xFB000, end, "t" * 64,
                                         flash_size=0x100000, clear=clear)

    def test_the_app_complete_last_then_eboots_sector_last_of_all(self):
        plan = self.plan()
        self.assertEqual([(type(step).__name__, step.address) for step in plan.steps],
                         [("Erase", 0x1000), ("Write", 0x2000), ("Write", 0xFB000), ("Write", 0x1000),
                          ("Write", 0)])
        self.assertEqual((plan.commits_at, plan.new_table_at), (0, 0))
        self.assertTrue(plan.steps[-1].whole)
        self.assertEqual(plan.blobs["eboot"], self.IMAGE[:SECTOR])
        self.assertEqual(plan.blobs[plans.head("tasmota")], self.IMAGE[SECTOR:2 * SECTOR])
        body = plan.steps[1]
        self.assertEqual(plan.blobs[body.blob][body.start:], self.IMAGE[2 * SECTOR:])

    def test_without_settings_none_is_written(self):
        # ESPHome, its Wi-Fi in its image.
        plan = plans.esp8266_eboot_image("esphome", "ESPHome", self.IMAGE, None, None, self.END, "t" * 64,
                                         flash_size=0x100000)
        self.assertEqual([(type(step).__name__, step.address) for step in plan.steps],
                         [("Erase", 0x1000), ("Write", 0x2000), ("Write", 0x1000), ("Write", 0)])
        self.assertNotIn("settings", plan.blobs)

    def test_its_sdks_parameters_are_there_before_its_app_is_whole(self):
        params = b"P" * 3 * SECTOR
        plan = plans.esp8266_eboot_image("esphome", "ESPHome", self.IMAGE, b"S" * SECTOR, 0xFB000, self.END, "t" * 64,
                                         flash_size=0x400000, parameters=(0xFD000, params))
        self.assertEqual([(type(step).__name__, step.address) for step in plan.steps],
                         [("Erase", 0x1000), ("Write", 0x2000), ("Write", 0xFB000), ("Write", 0xFD000),
                          ("Write", 0x1000), ("Write", 0)])
        self.assertEqual(plan.blobs["parameters"], params)
        self.assertNotIn("parameters", self.plan().blobs)

    def test_a_sector_to_clear_is_erased_before_anything_is_written(self):
        plan = self.plan(clear=(0xF4000, 0xF9000))
        self.assertEqual([(type(step).__name__, step.address) for step in plan.steps[:3]],
                         [("Erase", 0xF4000), ("Erase", 0xF9000), ("Erase", 0x1000)])
        self.assertEqual(plan.steps[-1], plans.Write("eboot", 0, whole=True))

    def test_one_past_where_the_helper_runs_or_not_eboots_is_refused(self):
        with self.assertRaisesRegex(plans.PlanError, "ends at 0x6000, past 0x5000"):
            self.plan(end=0x5000)
        for image in (b"\xea" + self.IMAGE[1:], self.IMAGE[:SECTOR] + b"\xea" + self.IMAGE[SECTOR + 1:],
                      self.IMAGE[:2 * SECTOR]):
            with self.subTest(image=image[:2].hex()), \
                    self.assertRaisesRegex(plans.PlanError, "^official Tasmota is not eboot's sector then an app"):
                self.plan(image=image)


if __name__ == "__main__":
    unittest.main()
