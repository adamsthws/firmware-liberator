"""The routes from Sonoff's firmware on the helper (D5, I1, S1, and R1 from
the installer), against the stand-in helper of
tests/espressif/test_helper_protocol.py."""
import hashlib
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests.autoflash.routes.espressif.test_identity import IDENTITY, MAC
from tests.espressif.test_helper_protocol import LAYOUT, StandIn, serve
from tools.autoflash import esphome, motor, output, plans, prompts, records, run_record, setup_network
from tools.autoflash.errors import Abort, CutOff, Transient
from tools.autoflash.routes.espressif import helper, identity, images, installer
from tools.autoflash.state import RunState
from tools.espressif import chips, helper_protocol, layouts, sonoff_identity


HAS_FALLBACK = installer.has_fallback   # as the helper's /status says, where a test asks
WRITE_RECORD = helper.write_record   # stood in for but by RecordTests, which try it


class HelperTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp))
        self.device = StandIn()
        server, self.host = serve(self.device)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        for patch in (mock.patch.object(records, "DEVICES", self.tmp / "devices"),
                      mock.patch.object(output, "say"), mock.patch.object(output, "tell"),
                      mock.patch.object(output, "log_only"), mock.patch.object(output, "event"),
                      mock.patch.object(output, "progress"), mock.patch.object(output, "progress_clear"),
                      mock.patch.object(helper_protocol, "TRY_AGAIN_AFTER", 0),
                      mock.patch.object(installer, "reach_bridge", side_effect=lambda ctx, **_: self.host),
                      mock.patch.object(identity, "from_backup", return_value=IDENTITY),
                      mock.patch.object(esphome, "is_esphome", return_value=False),
                      mock.patch.object(motor, "drives", return_value=False),
                      mock.patch.object(helper, "write_record"),
                      mock.patch.object(prompts, "section")):
            patch.start()
            self.addCleanup(patch.stop)
        state = RunState.open(self.tmp / "run")
        for key, value in {"device_kind": "sonoff-s60", "device_mac": MAC}.items():
            state.set_input(key, value)
        self.ctx = SimpleNamespace(state=state, wifi=lambda: ("Home-2G", "pw"), esphome_firmware=None,
                                   running_step="D5", finder=SimpleNamespace(poll=lambda: state.input("device_ip")),
                                   set_device_ip=lambda address: state.set_input("device_ip", address))


class HelperRouteTests(HelperTestCase):

    def test_the_bootloader_is_written_whole_where_the_chip_looks_for_it(self):
        helper.step_bootloader(self.ctx)
        bootloader = images.published_bootloader(chips.ESP32C3)
        self.assertEqual(bytes(self.device.flash[:len(bootloader)]), bootloader)
        self.assertEqual(self.device.writes, [(0, len(plans.padded(bootloader)), True)])
        self.assertEqual(self.ctx.state.input("device_ip"), self.host)

    def test_the_bootloader_written_leaves_sonoffs_firmware_the_next_start(self):
        # Only a write from the table's end on makes the helper the next
        # start: switched off and on, the device still starts Sonoff's.
        helper.step_bootloader(self.ctx)
        self.assertTrue(HAS_FALLBACK(self.host))
        helper_protocol.Helper(self.host).write(0x100000, b"\1", LAYOUT.table_sha256)
        self.assertFalse(HAS_FALLBACK(self.host))

    def test_on_a_table_at_0xc000_it_is_copied_first_where_esphomes_bootloader_reads_it(self):
        # The BASICR4's firmware and bootloader read its table at 0xC000;
        # ESPHome's bootloader reads 0x8000. Bridge 4.4.7 copied it as an
        # upload began; on this route the plan does, before the bootloader.
        layout = layouts.SONOFF_BASICR4
        self.device = StandIn(layout)
        server, self.host = serve(self.device)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.ctx.state.set_input("device_kind", "sonoff-basicr4")
        helper.step_bootloader(self.ctx)
        bootloader = images.published_bootloader(chips.ESP32C3)
        self.assertEqual(bytes(self.device.flash[plans.TABLE_ADDRESS:plans.TABLE_ADDRESS + plans.SECTOR]),
                         layout.table)
        self.assertEqual(bytes(self.device.flash[0xC000:0xD000]), layout.table)   # Sonoff's own, as it was
        self.assertEqual(self.device.writes, [(plans.TABLE_ADDRESS, plans.SECTOR, True),
                                              (0, len(plans.padded(bootloader)), True)])
        # Then ESPHome beside the helper, on the table now at both places.
        result, _ = self.install()
        self.assertEqual(result["slot"], 0)
        self.assertEqual(self.device.writes[-3:], [(layout.ota[0] + plans.SECTOR, 0x1000, False),
                                                   (layout.ota[0], 0x1000, False), (layout.otadata, 0x2000, True)])

    def install(self, image=b"\xe9" * 0x2000, restart=None):
        with mock.patch.object(images, "esphome_image", return_value=image), \
                mock.patch.object(helper_protocol.Helper, "restart", **(restart or {})) as restarted:
            result = helper.step_esphome_install(self.ctx)
        return result, restarted

    def test_esphome_goes_beside_the_helper_with_the_identity_selected_then_restarted(self):
        image = b"\xe9" + bytes(range(256)) * 0x400 + b"\1"   # its last block not left clear
        result, restart = self.install(image)
        self.assertEqual(bytes(self.device.flash[LAYOUT.ota[0]:LAYOUT.ota[0] + len(image)]), image)
        sector = sonoff_identity.to_sector(IDENTITY)
        self.assertEqual(bytes(self.device.flash[sonoff_identity.SECTOR_AT:]), sector)
        self.assertEqual(bytes(self.device.flash[LAYOUT.otadata:LAYOUT.otadata + 0x2000]),
                         plans.otadata_selecting(0))
        # The identity first, then ESPHome complete last: its first sector
        # cleared, the rest, then that sector, so it verifies only once the
        # identity is beside it; then the selection.
        blocks = list(range(LAYOUT.ota[0] + plans.SECTOR, LAYOUT.ota[0] + len(image), plans.WHOLE_LIMIT))
        self.assertEqual([at for at, _, _ in self.device.writes],
                         [sonoff_identity.SECTOR_AT, *blocks, LAYOUT.ota[0], LAYOUT.otadata])
        restart.assert_called_once()
        self.assertEqual(result["slot"], 0)
        self.assertEqual(result["identity_sha256"], hashlib.sha256(sector).hexdigest())
        self.assertEqual(result["identity_from"], "its Sonoff backup on this computer")
        self.assertIs(result["identity_kept"], True)
        identity.from_backup.assert_called_with(self.ctx)
        installer.reach_bridge.assert_called_with(self.ctx, tasmota=True)
        shown = [call.args[0] for call in output.progress.call_args_list]
        self.assertEqual(shown[-1], "writing ESPHome: 68 of 68 blocks")

    def test_an_identity_written_over_is_written_again_with_esphome(self):
        # The device back on Sonoff's firmware, the installer sent again over
        # the slot the identity ends: I1 writes it again, as it is in its plan.
        self.install()
        self.device.flash[sonoff_identity.SECTOR_AT:] = b"\xff" * plans.SECTOR
        self.install()
        self.assertEqual(bytes(self.device.flash[sonoff_identity.SECTOR_AT:]), sonoff_identity.to_sector(IDENTITY))

    def test_with_no_identity_esphome_goes_alone(self):
        with mock.patch.object(identity, "from_backup", return_value=None), \
                mock.patch.object(identity, "SIMULATE_NONE", True):
            result, _ = self.install()
        self.assertEqual(result["identity_kept"], False)
        output.tell.assert_any_call("    No Sonoff identity or backup here: going back to Sonoff will need eWeLink.")
        self.assertEqual([at for at, _, _ in self.device.writes],
                         [LAYOUT.ota[0] + plans.SECTOR, LAYOUT.ota[0], LAYOUT.otadata])

    def test_a_device_on_sonoffs_ais_sdk_keeps_none(self):
        # Its identity is in records of its own (identity.AIS_SDK), as at K1.
        with mock.patch.object(helper.kinds, "of_run", return_value=mock.Mock(ais_sdk=True)):
            _, kept = helper.identity_sector(self.ctx, mock.Mock(), LAYOUT)
        self.assertEqual(kept, {"identity_kept": False})
        identity.from_backup.assert_not_called()

    def test_an_identity_kept_on_the_device_is_taken_before_sonoffs_settings(self):
        # A run carried on from another computer, S1 having written Tasmota's
        # settings over Sonoff's after the identity's sector.
        self.device.flash[sonoff_identity.SECTOR_AT:] = sonoff_identity.to_sector(IDENTITY)
        with mock.patch.object(identity, "from_backup", return_value=None), \
                mock.patch.object(sonoff_identity, "from_nvs") as from_nvs:
            result, _ = self.install()
        from_nvs.assert_not_called()
        self.assertEqual(result["identity_from"], "the sector that keeps it on the device")
        self.assertEqual(result["identity_sha256"], hashlib.sha256(sonoff_identity.to_sector(IDENTITY)).hexdigest())

    def test_an_identity_read_from_sonoffs_settings_through_the_helper(self):
        nvs = bytes(range(256)) * 0x10
        with mock.patch.object(identity, "from_backup", return_value=None), \
                mock.patch.object(sonoff_identity, "from_nvs", return_value=IDENTITY) as from_nvs:
            self.device.flash[LAYOUT.nvs:LAYOUT.nvs + len(nvs)] = nvs
            result, _ = self.install()
        self.assertEqual(from_nvs.call_args.args[0][:len(nvs)], nvs)
        self.assertEqual(result["identity_from"], "its own settings")

    def test_an_identity_that_cannot_be_kept_stops_before_anything_is_written(self):
        with mock.patch.object(sonoff_identity, "to_sector", side_effect=sonoff_identity.IdentityError("too long")), \
                self.assertRaisesRegex(Abort, "identity cannot be kept: too long"):
            self.install()
        self.assertEqual(self.device.writes, [])

    def test_a_restart_whose_answer_is_lost_is_left_to_what_starts(self):
        told = output.tell
        self.install(restart={"side_effect": helper_protocol.NoAnswer("gone")})
        self.assertFalse(any("did not restart" in str(call) for call in told.call_args_list))

    def test_a_restart_refused_says_to_switch_the_device_off_and_on(self):
        for error in (helper_protocol.Refused("next start is the helper"), helper_protocol.HelperError("503")):
            with self.subTest(error=error):
                output.tell.reset_mock()
                self.install(restart={"side_effect": error})
                self.assertIn("switch the device off and on", str(output.tell.call_args_list))

    def test_esphome_already_running_is_not_installed_again(self):
        self.ctx.state.set_input("device_ip", "192.0.2.50")
        with mock.patch.object(esphome, "is_esphome", return_value=True):
            self.assertEqual(helper.step_esphome_install(self.ctx), {"already_installed": True})
        self.assertEqual(self.device.requests, [])

    def test_esphome_found_by_its_mac_at_another_address_is_not_installed_again(self):
        self.ctx.finder = SimpleNamespace(poll=lambda: "192.0.2.77")
        with mock.patch.object(esphome, "is_esphome", side_effect=lambda host, *_: host == "192.0.2.77"):
            self.assertEqual(helper.step_esphome_install(self.ctx), {"already_installed": True})
        self.assertEqual(self.ctx.state.input("device_ip"), "192.0.2.77")
        self.assertEqual(self.device.requests, [])

    def test_each_plan_step_begins_with_its_event(self):
        self.install()
        phases = [call.kwargs["phase"] for call in output.event.call_args_list if call.args == ("phase",)]
        self.assertEqual(phases, ["esphome-identity", "esphome-erase", "esphome-esphome", "esphome-esphome_head",
                                  "esphome-otadata", "esphome-restart"])

    def test_a_helper_outside_the_layouts_slots_writes_nothing(self):
        with mock.patch.object(helper_protocol, "slot_address", return_value=0x100000), \
                self.assertRaisesRegex(Abort, "runs from 0x100000, not one of this device's app slots"):
            helper.step_bootloader(self.ctx)
        self.assertEqual(self.device.writes, [])

    def test_its_writes_are_sent_spoilt_where_a_test_asks(self):
        with mock.patch.object(images, "SPOIL_STEP", "I1"):
            self.ctx.running_step = "I1"
            self.install()
        self.assertEqual(self.ctx.state.data["captures"]["I1.spoilt"], 1)
        self.assertEqual(self.posts_to_write(), 5)   # the spoilt block sent again

    def posts_to_write(self):
        return sum(1 for request in self.device.requests if request == ("POST", "/write"))

    def test_an_installer_not_answering_is_said(self):
        with mock.patch.object(helper_protocol.Helper, "version", side_effect=helper_protocol.NoAnswer("gone")), \
                self.assertRaisesRegex(Abort, f"the installer did not answer at {self.host}: gone"):
            helper.step_bootloader(self.ctx)

    def test_each_step_is_named_for_what_it_writes(self):
        plan = plans.Plan(name="clear", title="x", table_sha256=LAYOUT.table_sha256, running=None,
                          steps=[plans.Erase(0x100000, plans.SECTOR)])
        self.assertEqual(helper.phase(plan, plan.steps[0]), "clear-erase")

    def test_an_installer_too_old_to_write_is_said_and_nothing_written(self):
        with mock.patch.object(helper_protocol.Helper, "version", return_value=(4, 4, 7)), \
                self.assertRaisesRegex(Abort, "earlier release's, which cannot write"):
            helper.step_bootloader(self.ctx)
        self.assertEqual(self.device.writes, [])

    def test_an_installer_too_old_to_write_is_replaced_through_its_own_upload_given_a_backup(self):
        # Seen in the fault suite (legacy-v1.2.0 at D1): switched off and on
        # as the run said, a 4.4.2 whose upload into Sonoff's slot was cut
        # off refuses to start at all.
        with mock.patch.object(helper_protocol.Helper, "version", side_effect=[(4, 4, 2), (5, 0, 0)]), \
                mock.patch.object(helper.records, "find_backup", return_value=SimpleNamespace()), \
                mock.patch.object(chips.Chip, "bridge_app", return_value=b"\xe9 the helper"), \
                mock.patch.object(helper.time, "sleep"):
            helper.step_bootloader(self.ctx)
        self.assertEqual(self.device.updates, [b"\xe9 the helper"])
        self.assertEqual(self.device.writes[-1][0], chips.ESP32C3.bootloader_at)

    def test_a_run_left_on_the_interim_tasmota_by_an_earlier_release_is_not_carried_on(self):
        # Looked for as Tasmota too: looked for as the installer alone, it was
        # waited on for 15 minutes, its network never raised.
        installer.reach_bridge.side_effect = lambda ctx, tasmota=False: installer.TASMOTA_HOME if tasmota else None
        with self.assertRaisesRegex(Abort, "--new"):
            helper.step_bootloader(self.ctx)

    def test_a_helper_gone_part_way_is_a_transfer_cut_off(self):
        # Seen in the fault suite: switched off as D5 began, the device went
        # back to Sonoff's firmware, and the run said "something unexpected".
        with mock.patch.object(helper_protocol.Helper, "write",
                               side_effect=helper_protocol.NoAnswer("the helper did not answer")), \
                self.assertRaisesRegex(CutOff, "stopped part way"):
            helper.step_bootloader(self.ctx)

    def test_a_write_that_did_not_read_back_is_worth_another_go_but_no_cut_off(self):
        self.device.spoil_next = True
        with self.assertRaisesRegex(Transient, "did not take the write: .*reads back as") as failed:
            helper.step_bootloader(self.ctx)
        self.assertNotIsInstance(failed.exception, CutOff)

    def test_a_refusal_is_said_as_nothing_written(self):
        self.device.flash[plans.TABLE_ADDRESS] ^= 1   # the device's table is another
        with self.assertRaisesRegex(Abort, "refused the bootloader, and wrote nothing"):
            helper.step_bootloader(self.ctx)

    def test_a_refusal_part_way_says_what_was_written(self):
        image = b"\xe9" * 0x21000
        self.device.flash[sonoff_identity.SECTOR_AT:] = sonoff_identity.to_sector(IDENTITY)
        self.device.flash[LAYOUT.ota[0] + plans.SECTOR:LAYOUT.ota[0] + 0x11000] = image[plans.SECTOR:0x11000]
        self.device.fail.append(("/write", helper_protocol.UNSAFE))
        with self.assertRaisesRegex(Abort, "refused ESPHome, after 17 of its 36 blocks were written, each checked"):
            self.install(image)



class TasmotaLayoutTests(HelperTestCase):
    """S1: Tasmota's official Safeboot, its settings and its layout, written
    over Sonoff's by the helper (helper.step_tasmota_layout)."""

    SAFEBOOT = bytes([0xE9]) + bytes(range(1, 256)) * (0xC8000 // 256)

    def setUp(self):
        super().setUp()
        from tests.autoflash.test_plans import tasmota_table
        self.table = tasmota_table()
        bundle = {"safeboot": self.SAFEBOOT, "target_table": self.table}
        for patch in (mock.patch.object(helper, "load_manifest", return_value={}),
                      mock.patch.object(helper, "artifact_bytes", side_effect=lambda path, manifest, name: bundle[name]),
                      mock.patch.object(helper, "on_tasmota_safeboot", return_value=False),
                      mock.patch.object(helper.time, "sleep"),
                      mock.patch.object(chips.Chip, "bridge_app", return_value=b"\xe9 the helper")):
            patch.start()
            self.addCleanup(patch.stop)
        self.ctx.manifest_path = self.tmp / "manifest.json"
        self.ctx.running_step = "S1"
        bootloader = images.published_bootloader(chips.ESP32C3)   # D5's
        self.device.flash[:len(bootloader)] = bootloader

    def test_with_sonoffs_bootloader_still_there_nothing_is_written(self):
        # Seen by review: a BASICR4's own bootloader reads its table at
        # 0xC000, which Safeboot's write takes; S1 never checked D5's was there.
        self.device.flash[:plans.SECTOR] = b"\xff" * plans.SECTOR
        with self.assertRaisesRegex(Abort, "bootloader is not ESPHome's"):
            self.layout()
        self.assertEqual(self.device.writes, [])
        # Nor is the helper moved over Sonoff's ota_1 app first.
        self.device.running, self.device.own = 0, (LAYOUT.ota[0], LAYOUT.ota[0] + 0x90000)
        with self.assertRaisesRegex(Abort, "bootloader is not ESPHome's"):
            self.layout()
        self.assertEqual(self.device.updates, [])

    def layout(self, restart=None):
        with mock.patch.object(helper_protocol.Helper, "restart", **(restart or {})) as restarted:
            result = helper.step_tasmota_layout(self.ctx)
        return result, restarted

    def test_tasmotas_layout_goes_over_sonoffs_its_table_last_then_a_restart(self):
        from tools.autoflash import names, tasmota_settings
        from tools.espressif import inspect_stock_nvs
        result, restart = self.layout()
        flash = self.device.flash
        self.assertEqual(bytes(flash[plans.TASMOTA_SAFEBOOT:plans.TASMOTA_SAFEBOOT + len(self.SAFEBOOT)]),
                         self.SAFEBOOT)
        self.assertEqual(bytes(flash[plans.TABLE_ADDRESS:plans.TABLE_ADDRESS + plans.SECTOR]), self.table)
        self.assertEqual(bytes(flash[plans.TASMOTA_OTADATA:plans.TASMOTA_SAFEBOOT]), b"\xff" * 0x2000)
        self.assertEqual(bytes(flash[sonoff_identity.SECTOR_AT:]), sonoff_identity.to_sector(IDENTITY))
        # Tasmota's settings, as official Safeboot and Tasmota load them.
        names_, values = inspect_stock_nvs.parse(bytes(flash[plans.TASMOTA_NVS:plans.TASMOTA_NVS + 0x5000]))
        space = next(index for index, name in names_.items() if name == tasmota_settings.NVS_NAMESPACE)
        record = values[(space, tasmota_settings.NVS_KEY)].data
        self.assertEqual((tasmota_settings.text(record, tasmota_settings.SET_STASSID1),
                          tasmota_settings.text(record, tasmota_settings.SET_STAPWD1),
                          tasmota_settings.text(record, tasmota_settings.SET_HOSTNAME)),
                         ("Home-2G", "pw", names.our_setup_network(self.ctx)))
        self.assertTrue(int.from_bytes(record[tasmota_settings.FLAG5:tasmota_settings.FLAG5 + 4], "little")
                        & tasmota_settings.WIFI_NO_SLEEP)
        writes = [at for at, _, _ in self.device.writes]
        self.assertEqual(writes[:2], [sonoff_identity.SECTOR_AT, LAYOUT.ota[0]])
        self.assertEqual(writes[-1], plans.TABLE_ADDRESS)
        restart.assert_called_once()
        self.assertEqual((result["copied_itself"], result["identity_kept"]), (False, True))
        self.assertEqual(result["safeboot_sha256"], hashlib.sha256(self.SAFEBOOT).hexdigest())
        self.assertEqual(self.device.updates, [])

    def test_a_helper_in_ota_0_moves_itself_to_ota_1_first(self):
        # Sonoff's firmware ran from ota_1 (after an update from Sonoff): the
        # helper landed in ota_0, where Safeboot goes.
        self.device.running, self.device.own = 0, (LAYOUT.ota[0], LAYOUT.ota[0] + 0x90000)
        result, _ = self.layout()
        self.assertEqual(self.device.updates, [b"\xe9 the helper"])
        self.assertEqual(self.device.running, 1)
        self.assertTrue(result["copied_itself"])
        output.event.assert_any_call("phase", phase="s1-selfcopy")
        self.assertEqual(bytes(self.device.flash[plans.TABLE_ADDRESS:plans.TABLE_ADDRESS + plans.SECTOR]),
                         self.table)

    def test_a_move_taken_whose_answer_was_lost_is_not_sent_again(self):
        # Seen in the fault suite (S1@10:blips-3): the second outage of the
        # helper's move came as it answered; sent again, the helper would
        # have moved back where it was, and S1 was done again.
        self.device.running, self.device.own = 0, (LAYOUT.ota[0], LAYOUT.ota[0] + 0x90000)
        self.device.drop_next_answer = True
        result, _ = self.layout()
        self.assertEqual(self.device.updates, [b"\xe9 the helper"])
        self.assertEqual(self.device.running, 1)
        self.assertTrue(result["copied_itself"])

    def test_an_installer_quiet_after_a_cut_is_asked_again_until_it_answers(self):
        quiet = [helper_protocol.NoAnswer("restarting"), helper_protocol.NoAnswer("restarting")]
        answers = mock.Mock(side_effect=[*quiet, {"running slot": "ota_1 at 0x210000, 0x1f0000 bytes"}])
        with mock.patch.object(helper_protocol.Helper, "info", answers):
            self.assertTrue(helper.upload_taken(self.host, lambda found: True))
        self.assertEqual(answers.call_count, 3)

    def test_an_installer_never_answering_after_a_cut_is_the_step_tried_again(self):
        clock = iter(range(0, 1000, 20))
        with mock.patch.object(helper_protocol.Helper, "info", side_effect=helper_protocol.NoAnswer("gone")), \
                mock.patch.object(helper.time, "monotonic", side_effect=lambda: next(clock)), \
                self.assertRaisesRegex(CutOff, "did not answer .* after its upload was cut off"):
            helper.upload_taken(self.host, lambda found: True)

    def test_a_move_cut_off_every_time_is_sent_as_often_as_any_request(self):
        self.device.running, self.device.own = 0, (LAYOUT.ota[0], LAYOUT.ota[0] + 0x90000)
        cut = helper.setup_network.UploadCut("[Errno 104] Connection reset by peer")
        with mock.patch.object(helper.setup_network, "upload_to_bridge", side_effect=cut) as sent, \
                self.assertRaisesRegex(Abort, "Connection reset by peer"):
            self.layout()
        self.assertEqual(sent.call_count, helper_protocol.TRIES)

    def test_a_move_cut_off_is_sent_again(self):
        self.device.running, self.device.own = 0, (LAYOUT.ota[0], LAYOUT.ota[0] + 0x90000)
        self.device.fail = [("/update", 0)]
        self.layout()
        self.assertEqual(self.device.updates, [b"\xe9 the helper"])   # the second, taken
        self.assertEqual(self.device.running, 1)

    def test_until_it_runs_from_the_other_slot_it_is_waited_for(self):
        # Its answer comes a moment before its restart: found still where it
        # was, it is looked for again.
        old, new = mock.Mock(host=self.host), mock.Mock(host=self.host)
        with mock.patch.object(helper.setup_network, "upload_to_bridge"), \
                mock.patch.object(helper, "reach", side_effect=[old, new]) as reached, \
                mock.patch.object(helper, "running_slot", side_effect=lambda found, layout: {id(old): 0}.get(id(found), 1)):
            moved = helper.into_other_slot(self.ctx, old, LAYOUT, "why")
        self.assertIs(moved, new)
        self.assertEqual(reached.call_count, 2)

    def test_its_copy_of_itself_is_sent_spoilt_where_a_test_asks(self):
        self.device.running, self.device.own = 0, (LAYOUT.ota[0], LAYOUT.ota[0] + 0x90000)
        with mock.patch.object(images, "SPOIL_STEP", "S1"), \
                mock.patch.object(helper.setup_network, "upload_to_bridge",
                                  side_effect=helper.setup_network.SetupError("the bridge refused the image")) as sent, \
                self.assertRaisesRegex(Abort, "the bridge refused the image; the installer still runs where it was"):
            self.layout()
        self.assertNotEqual(sent.call_args.args[0], b"\xe9 the helper")
        self.assertEqual(self.device.writes, [])

    def test_its_copy_cut_off_is_a_transfer_cut_off(self):
        self.device.running, self.device.own = 0, (LAYOUT.ota[0], LAYOUT.ota[0] + 0x90000)
        with mock.patch.object(helper.setup_network, "upload_to_bridge",
                               side_effect=helper.setup_network.UploadCut("timed out")) as sent, \
                mock.patch.object(helper.time, "sleep"), self.assertRaises(CutOff):
            self.layout()
        self.assertEqual(sent.call_count, helper_protocol.TRIES)

    def test_its_copy_cut_off_by_the_network_is_sent_again_not_the_step(self):
        # Seen in the fault suite: a 3 s outage reset the upload, and the
        # whole step was done again (FAIL-RETRIED).
        old, new = mock.Mock(host=self.host), mock.Mock(host=self.host)
        cut = helper.setup_network.UploadCut("[Errno 104] Connection reset by peer")
        with mock.patch.object(helper.setup_network, "upload_to_bridge", side_effect=[cut, None]) as sent, \
                mock.patch.object(helper, "reach", return_value=new), mock.patch.object(helper.time, "sleep"), \
                mock.patch.object(helper, "running_slot", side_effect=lambda found, layout: 1 if found is new else 0):
            # Asked after the cut, the installer still runs where it was.
            self.assertIs(helper.into_other_slot(self.ctx, old, LAYOUT, "why"), new)
        self.assertEqual(sent.call_count, 2)

    def test_a_device_on_tasmotas_safeboot_already_has_it_all(self):
        with mock.patch.object(helper, "on_tasmota_safeboot", return_value=True):
            self.assertEqual(self.layout()[0], {"already_written": True})
        self.assertEqual(self.device.writes, [])

    def test_without_a_template_for_its_settings_nothing_is_written(self):
        with mock.patch.object(helper.tasmota_settings, "load_template", return_value=(None, "none captured")), \
                self.assertRaisesRegex(Abort, "settings cannot be prepared: none captured. Nothing has been"):
            self.layout()
        self.assertEqual(self.device.writes, [])

    def test_done_again_it_sends_only_what_is_not_there_yet(self):
        self.layout()
        self.device.writes.clear()
        self.device.flash[plans.TABLE_ADDRESS:plans.TABLE_ADDRESS + plans.SECTOR] = LAYOUT.table   # cut before the table
        self.layout()
        self.assertEqual([at for at, _, _ in self.device.writes], [plans.TABLE_ADDRESS])

    def test_on_its_own_network_the_person_goes_back_to_their_wifi_after(self):
        with mock.patch.object(helper.setup_network, "SETUP_HOST", self.host), \
                mock.patch.object(installer, "back_to_usual_wifi") as home:
            self.layout()
        home.assert_called_once_with()


class RecordTests(HelperTestCase):
    """The run's record of itself on the device (helper.write_record,
    record_on): a sector past the helper's image, in its own slot, read back
    by a computer that carries the run on."""

    def setUp(self):
        super().setUp()
        self.ctx.state.set_input("firmware", "esphome")
        self.at = self.device.own[1] + plans.SECTOR

    def record(self):
        return run_record.latest(bytes(self.device.flash[self.at:self.at + run_record.SIZE]))

    def test_it_goes_a_sector_past_the_helpers_image_changing_nothing_of_sonoffs(self):
        WRITE_RECORD(self.ctx, helper_protocol.Helper(self.host))
        place, sequence, record = self.record()
        self.assertEqual((place, sequence, record.kind, record.firmware), (0, 1, "sonoff-s60", "esphome"))
        self.assertEqual((record.chip, record.flash_size, record.table_sha256),
                         ("esp32c3", 0x400000, LAYOUT.table_sha256))
        self.assertTrue(record.sonoff_whole)
        self.assertFalse(record.backup_taken)
        self.assertEqual(self.device.writes, [(self.at, plans.SECTOR, True)])
        # Before the backup: Sonoff's firmware is still the next start.
        self.assertTrue(HAS_FALLBACK(self.host))

    def test_it_says_the_backup_taken_and_sonoffs_firmware_written_over(self):
        WRITE_RECORD(self.ctx, helper_protocol.Helper(self.host))
        self.ctx.state.set_input("backup_outcome", "saved")
        WRITE_RECORD(self.ctx, helper_protocol.Helper(self.host))
        self.assertEqual(self.record()[:2], (1, 2))
        self.assertTrue(self.record()[2].backup_taken and self.record()[2].sonoff_whole)
        self.ctx.state.mark("D5", "attempted")
        WRITE_RECORD(self.ctx, helper_protocol.Helper(self.host))
        self.assertEqual(self.record()[:2], (0, 3))
        self.assertFalse(self.record()[2].sonoff_whole)

    def test_d5_writes_nothing_until_the_record_says_sonoffs_firmware_written_over(self):
        # Seen by review: D5 went on with its record not written, and a
        # computer carrying the run on took what was left for a full backup.
        self.device.fail = [("/write", helper_protocol.UNSAFE)]
        with mock.patch.object(helper, "write_record", WRITE_RECORD), self.assertRaisesRegex(Transient, "written over"):
            helper.step_bootloader(self.ctx)
        self.assertEqual(self.device.writes, [])
        with mock.patch.object(helper, "write_record", WRITE_RECORD):
            helper.step_bootloader(self.ctx)
        self.assertFalse(self.record()[2].sonoff_whole)
        self.assertEqual(self.device.writes[0], (self.at, plans.SECTOR, True))

    def test_a_simulated_failure_of_its_record_stops_d5_once(self):
        # The fault suite's recordfail (--simulate-record-failure).
        with mock.patch.object(helper, "write_record", WRITE_RECORD), \
                mock.patch.object(helper, "SIMULATED_RECORD_FAILURES", 1):
            with self.assertRaisesRegex(Transient, "simulated failure"):
                helper.step_bootloader(self.ctx)
            self.assertEqual(self.device.writes, [])
            helper.step_bootloader(self.ctx)
        self.assertFalse(self.record()[2].sonoff_whole)

    def test_whole_only_where_the_device_says_so_too(self):
        # A fresh run over an earlier run's record is no longer whole, whatever
        # this run has done; ESPHome's bootloader alone, a device given its
        # Sonoff firmware back (R1), is.
        earlier = run_record.Record(kind="sonoff-s60", firmware="esphome", chip="esp32c3", flash_size=0x400000,
                                    mac_sha256=run_record.mac_sha256(MAC), run="earlier", begun="2026-11-01",
                                    sonoff_whole=False)
        self.device.flash[self.at:self.at + plans.SECTOR] = run_record.encode(earlier, 1)
        WRITE_RECORD(self.ctx, helper_protocol.Helper(self.host))
        self.assertFalse(self.record()[2].sonoff_whole)
        self.assertNotEqual(self.record()[2].run, "earlier")
        self.device.flash[self.at:self.at + run_record.SIZE] = b"\xff" * run_record.SIZE
        bootloader = images.published_bootloader(chips.ESP32C3)
        self.device.flash[:len(bootloader)] = bootloader
        WRITE_RECORD(self.ctx, helper_protocol.Helper(self.host))
        self.assertTrue(self.record()[2].sonoff_whole)

    def test_one_saying_it_all_already_is_not_written_again(self):
        WRITE_RECORD(self.ctx, helper_protocol.Helper(self.host))
        WRITE_RECORD(self.ctx, helper_protocol.Helper(self.host))
        self.assertEqual(self.device.writes, [(self.at, plans.SECTOR, True)])

    def test_d5_writes_it_before_the_bootloader(self):
        with mock.patch.object(helper, "write_record") as written:
            written.side_effect = lambda ctx, found, **_: self.assertEqual(self.device.writes, [])
            helper.step_bootloader(self.ctx)
        written.assert_called_once()

    def test_where_the_helper_moves_it_goes_first(self):
        # Sonoff's firmware ran from ota_1: the helper copies itself there for
        # Tasmota, and finds the record where it starts.
        self.device.running, self.device.own = 0, (LAYOUT.ota[0], LAYOUT.ota[0] + 0x90000)
        with mock.patch.object(helper.setup_network, "upload_to_bridge") as sent, \
                mock.patch.object(helper.time, "sleep"), \
                mock.patch.object(chips.Chip, "bridge_app", return_value=b"\xe9 the helper"), \
                mock.patch.object(helper, "reach", return_value=helper_protocol.Helper(self.host)), \
                mock.patch.object(helper, "running_slot", side_effect=[0, 1]), \
                mock.patch.object(helper, "write_record",
                                  side_effect=lambda *a, **k: (WRITE_RECORD(*a, **k), sent.assert_not_called())):
            helper.into_other_slot(self.ctx, helper_protocol.Helper(self.host), LAYOUT, "why")
        self.device.running, self.device.own = 1, (LAYOUT.ota[1], LAYOUT.ota[1] + 0x90000)
        self.assertIsNotNone(helper.record_of(self.host))

    def test_where_the_helper_moves_over_sonoffs_app_it_goes_all_the_same(self):
        # Seen in the emulator (S60, to Tasmota): the slot it moves to holds
        # Sonoff's app there, which its upload leaves past its own image.
        self.device.running, self.device.own = 0, (LAYOUT.ota[0], LAYOUT.ota[0] + 0x90000)
        at = LAYOUT.ota[1] + 0x90000 + plans.SECTOR
        self.device.flash[at:at + run_record.SIZE] = b"\xe9app" * (run_record.SIZE // 4)
        WRITE_RECORD(self.ctx, helper_protocol.Helper(self.host), slot=LAYOUT.ota[1])
        self.assertIsNotNone(run_record.latest(bytes(self.device.flash[at:at + run_record.SIZE])))

    def test_read_back_on_the_device_it_was_written_for(self):
        WRITE_RECORD(self.ctx, helper_protocol.Helper(self.host))
        self.assertEqual(helper.record_of(self.host), self.record()[2])
        self.device.mac = "12:34:56:ab:cd:00"
        self.assertIsNone(helper.record_of(self.host))
        output.tell.assert_called_once()
        self.assertIn("another device's MAC", output.tell.call_args.args[0])

    def test_a_table_written_since_is_the_tasmota_routes_alone(self):
        from tests.autoflash.test_plans import tasmota_table
        WRITE_RECORD(self.ctx, helper_protocol.Helper(self.host))
        self.device.flash[plans.TABLE_ADDRESS:plans.TABLE_ADDRESS + plans.SECTOR] = tasmota_table()
        self.assertIsNone(helper.record_of(self.host))   # ESPHome's route writes no table
        self.device.flash[plans.TABLE_ADDRESS:plans.TABLE_ADDRESS + plans.SECTOR] = LAYOUT.table
        self.ctx.state.set_input("firmware", "tasmota")
        WRITE_RECORD(self.ctx, helper_protocol.Helper(self.host))
        self.device.flash[plans.TABLE_ADDRESS:plans.TABLE_ADDRESS + plans.SECTOR] = tasmota_table()
        self.assertEqual(helper.record_of(self.host).firmware, "tasmota")

    def test_none_there_is_none(self):
        self.assertIsNone(helper.record_of(self.host))
        output.tell.assert_not_called()

    def test_one_that_cannot_be_read_is_none_and_logged(self):
        WRITE_RECORD(self.ctx, helper_protocol.Helper(self.host))
        self.device.fail = [("/flash", helper_protocol.UNSAFE)]
        self.assertIsNone(helper.record_of(self.host))
        self.assertIn("could not be read", output.log_only.call_args.args[0])

    def test_a_later_format_stops_the_run(self):
        WRITE_RECORD(self.ctx, helper_protocol.Helper(self.host))
        with mock.patch.object(run_record, "FORMAT", 0), self.assertRaisesRegex(Abort, "format 1"):
            helper.record_of(self.host)

    def test_one_it_cannot_write_never_stops_the_run(self):
        self.device.fail = [("/write", helper_protocol.UNSAFE)]
        WRITE_RECORD(self.ctx, helper_protocol.Helper(self.host))
        self.assertIsNone(self.record())
        self.assertIn("was not written", output.log_only.call_args.args[0])

    def test_d5_clears_what_an_earlier_app_left_there_then_writes_it(self):
        # Seen by review: a stock update that erases only as far as its image
        # leaves an earlier app's bytes there, and D5 refused for good. In
        # both of the record's places: the one not written is cleared too.
        self.device.flash[self.at:self.at + 8] = b"\xe9oldapp!"
        self.device.flash[self.at + run_record.SECTOR:self.at + run_record.SECTOR + 8] = b"oldapp!!"
        with mock.patch.object(helper, "write_record", WRITE_RECORD):
            helper.step_bootloader(self.ctx)
        self.assertFalse(self.record()[2].sonoff_whole)
        self.assertEqual(self.device.flash[self.at + run_record.SECTOR:self.at + run_record.SIZE],
                         b"\xff" * run_record.SECTOR)
        self.assertTrue(HAS_FALLBACK(self.host))   # nothing pinned: the helper's own tail

    def test_never_over_something_else(self):
        self.device.flash[self.at:self.at + 4] = b"\xe9abc"
        WRITE_RECORD(self.ctx, helper_protocol.Helper(self.host))
        self.assertEqual(self.device.writes, [])
        self.assertIn("holds something else", output.log_only.call_args.args[0])


class OnTasmotaSafebootTests(unittest.TestCase):
    """Whether S1 is done already: the device answers as Tasmota's safeboot,
    on the home network or on its own."""

    def on(self, address, page, safeboot, version="16.0.0(release-safeboot)", there=None, bridge=False):
        """`there`: the page on the safeboot's own network, where it is not
        on the home one; `bridge`: the installer answers there instead."""
        ips = []
        ctx = SimpleNamespace(finder=SimpleNamespace(poll=lambda: address), set_device_ip=ips.append)
        pages = {setup_network.SETUP_HOST: there}
        with mock.patch.object(helper.setup_network, "page",
                               side_effect=lambda host, timeout: pages.get(host, page)) as asked, \
                mock.patch.object(helper.device, "Device", return_value=SimpleNamespace(
                    is_safeboot=lambda: safeboot, firmware_version=lambda: version)), \
                mock.patch.object(installer, "bridge_answers", return_value=bridge), \
                mock.patch.object(installer, "back_to_usual_wifi") as self.back_home:
            found = helper.on_tasmota_safeboot(ctx)
        return found, ips, asked

    def test_tasmotas_safeboot_answering_at_the_devices_address(self):
        found, ips, asked = self.on("192.0.2.52", "<title>Tasmota</title>", True)
        self.assertEqual((found, ips), (True, ["192.0.2.52"]))
        asked.assert_called_once_with("192.0.2.52", timeout=3.0)
        self.back_home.assert_not_called()

    def test_on_its_own_network_it_is_this_runs_and_this_computer_goes_back_to_the_wifi(self):
        # Seen by review: S1 carried on with Safeboot on its own network,
        # under the installer's name, was taken for an earlier release's
        # Tasmota part way (EARLIER_RUN), and the run stopped.
        found, ips, _ = self.on(None, None, True, there="<title>Tasmota</title>")
        self.assertEqual((found, ips), (True, []))
        self.back_home.assert_called_once()

    def test_on_its_own_network_the_installer_or_a_full_tasmota_is_not(self):
        self.assertFalse(self.on(None, None, True, there="<title>Tasmota</title>", bridge=True)[0])
        self.assertFalse(self.on(None, None, False, there="<title>Tasmota</title>")[0])
        self.assertFalse(self.on(None, None, True, there=None)[0])
        self.back_home.assert_not_called()

    def test_an_earlier_releases_startup_firmware_is_its_run_not_carried_on(self):
        # Seen: 2.0.2's run left at its F2, taken for S1 done, ended with H1
        # finding that startup firmware where Tasmota's own safeboot goes.
        with self.assertRaisesRegex(Abort, "earlier release"):
            self.on("192.0.2.52", "<title>Tasmota</title>", True, version="15.6.0(safeboot)")
        with self.assertRaisesRegex(Abort, "earlier release"):
            self.on(None, None, True, version="15.6.0(safeboot)", there="<title>Tasmota</title>")
        self.assertTrue(self.on("192.0.2.52", "<title>Tasmota</title>", True, version="")[0])

    def test_not_the_installer_nor_a_full_tasmota_nor_nothing(self):
        self.assertFalse(self.on("192.0.2.52", "<title>Autoflash bridge</title>", True)[0])
        self.assertFalse(self.on("192.0.2.52", "<title>Tasmota</title>", False)[0])
        found, ips, asked = self.on(None, None, True)
        self.assertEqual((found, ips), (False, []))
        self.assertEqual([call.args[0] for call in asked.call_args_list], [setup_network.SETUP_HOST])


class SonoffBackTests(HelperTestCase):
    """R1 from the installer: Sonoff's firmware started again, or written back
    from its backup by the helper (helper.step_sonoff_back)."""

    def setUp(self):
        super().setUp()
        from tests.autoflash.test_plans import stock_flash
        self.backup = self.tmp / "devices" / "backup"
        self.backup.mkdir(parents=True)
        flash, self.app_size = stock_flash(stock_slot=0)
        (self.backup / "flash.bin").write_bytes(flash)
        for patch in (mock.patch.object(helper.records, "find_backup",
                                        return_value=SimpleNamespace(directory=self.backup)),
                      mock.patch.object(plans, "app_length", return_value=0x3000),
                      mock.patch.object(helper.time, "sleep"),
                      mock.patch.object(chips.Chip, "bridge_app", return_value=b"\xe9 the helper"),
                      mock.patch.object(installer, "has_fallback", return_value=False)):
            patch.start()
            self.addCleanup(patch.stop)
        self.ctx.running_step = "R1"

    def back(self):
        with mock.patch.object(helper_protocol.Helper, "restart") as restarted:
            return helper.step_sonoff_back(self.ctx), restarted

    def test_a_device_back_on_sonoffs_firmware_has_it_back(self):
        # Seen in the fault suite (installer>sonoff:R1hd@after on a BASICR4):
        # cut before the selection, the device fell back to Sonoff's firmware,
        # and R1 carried on stopped there, saying to send the installer again.
        with mock.patch.object(installer, "back_on_sonoff", return_value=True), \
                mock.patch.object(helper, "reach") as reached:
            self.assertEqual(helper.step_sonoff_back(self.ctx), {"already_back": True})
        reached.assert_not_called()
        self.assertEqual(self.device.writes, [])

    def as_backed_up(self):
        """The device holding Sonoff's firmware and settings as its backup has
        them, beside the helper: only D5 begun, say."""
        flash = (self.backup / "flash.bin").read_bytes()
        for start, end in ((0x9000, 0x20000), (LAYOUT.ota[0], LAYOUT.ota[0] + 0x3000)):
            self.device.flash[start:end] = flash[start:end]

    def test_where_sonoffs_firmware_is_still_there_it_is_started_again(self):
        self.as_backed_up()
        with mock.patch.object(installer, "restart_into_sonoff", return_value=True):
            self.assertEqual(self.back()[0], {"restarted": True})
        self.assertEqual(self.device.writes, [])

    def test_on_the_way_back_no_bootloader_is_written(self):
        # Seen by review: the way back wrote ESPHome's bootloader where a
        # restart into Sonoff's would do. Sonoff's firmware starts under either
        # bootloader, so the route has no D5 at all.
        from tools.autoflash.routes import espressif
        self.assertEqual([step for step, _, _ in espressif.steps_for("sonoff", "installer")], ["A5", "C3", "R1", "R2"])

    def test_one_that_ran_sonoffs_firmware_since_its_backup_is_restarted_into(self):
        # Seen by review: Sonoff's firmware writes its settings as soon as it
        # runs, so they were taken for written over, and R1 put older ones back.
        self.as_backed_up()
        self.device.flash[0x9000:0x9010] = b"\x77" * 0x10   # its NVS, written to since
        with mock.patch.object(installer, "restart_into_sonoff", return_value=True):
            self.assertEqual(self.back()[0], {"restarted": True})
        self.assertEqual(self.device.writes, [])

    def test_once_anything_of_sonoffs_is_written_over_it_is_written_back_never_restarted_into(self):
        # Seen by review: S1 or I1 cut part way, the app still whole but its
        # settings, PHY data or a BASICR4's table not, and R1 restarted into it.
        self.as_backed_up()
        self.device.flash[0x1F000:0x20000] = b"\x5a" * plans.SECTOR   # its PHY data written over
        with mock.patch.object(installer, "restart_into_sonoff") as restarted:
            result, _ = self.back()
        restarted.assert_not_called()
        self.assertEqual(result["from"], "backup")
        flash = (self.backup / "flash.bin").read_bytes()
        self.assertEqual(bytes(self.device.flash[0x1F000:0x20000]), flash[0x1F000:0x20000])

    def test_an_installer_left_restarts_into_sonoffs_own_firmware_only(self):
        self.as_backed_up()
        self.assertTrue(helper.restarts_into_sonoff(self.host))
        self.device.flash[LAYOUT.ota[0] + plans.APP_PROJECT_AT:LAYOUT.ota[0] + plans.APP_PROJECT_END] = \
            b"esphome".ljust(32, b"\0")
        self.assertFalse(helper.restarts_into_sonoff(self.host))
        with mock.patch.object(helper_protocol.Helper, "writes", return_value=False), \
                mock.patch.object(installer, "has_fallback", return_value=True) as earlier:
            self.assertTrue(helper.restarts_into_sonoff(self.host))   # an earlier bridge: Sonoff's or none
        earlier.assert_called_once_with(self.host)

    def test_a_fallback_that_is_not_sonoffs_own_is_never_restarted_into(self):
        # ESPHome written whole beside the helper verifies too.
        self.as_backed_up()
        self.device.flash[LAYOUT.ota[0] + plans.APP_PROJECT_AT:LAYOUT.ota[0] + plans.APP_PROJECT_END] = \
            b"esphome".ljust(32, b"\0")
        self.assertFalse(helper.fallback_is_sonoff(helper_protocol.Helper(self.host)))
        with mock.patch.object(installer, "restart_into_sonoff") as restarted:
            self.assertEqual(self.back()[0]["from"], "backup")
        restarted.assert_not_called()

    def test_with_no_backup_sonoffs_own_fallback_is_restarted_into(self):
        self.as_backed_up()
        with mock.patch.object(helper.records, "find_backup", return_value=None):
            self.assertTrue(helper.sonoff_by_restart(self.ctx, helper_protocol.Helper(self.host)))
        self.device.others.discard(0)   # its app gone: no fallback
        self.assertFalse(helper.sonoff_by_restart(self.ctx, helper_protocol.Helper(self.host)))

    def test_with_no_backup_a_whole_sonoff_is_restarted_into_from_its_own_network_too(self):
        self.as_backed_up()
        with mock.patch.object(helper.records, "find_backup", return_value=None), \
                mock.patch.object(helper, "reach", return_value=helper_protocol.Helper(setup_network.SETUP_HOST)), \
                mock.patch.object(helper, "sonoff_by_restart", return_value=True), \
                mock.patch.object(installer, "back_to_usual_wifi") as home, \
                mock.patch.object(helper_protocol.Helper, "restart") as restarted:
            self.assertEqual(helper.step_sonoff_back(self.ctx), {"restarted": True})
        restarted.assert_called_once()
        home.assert_called_once()

    def test_else_it_is_written_back_from_its_backup_beside_the_helper(self):
        result, restarted = self.back()
        flash = (self.backup / "flash.bin").read_bytes()
        self.assertEqual(bytes(self.device.flash[LAYOUT.ota[0]:LAYOUT.ota[0] + 0x3000]),
                         flash[LAYOUT.ota[0]:LAYOUT.ota[0] + 0x3000])
        self.assertEqual(bytes(self.device.flash[LAYOUT.otadata:LAYOUT.otadata + 0x2000]), b"\xff" * 0x2000)
        restarted.assert_called_once()
        self.assertEqual(result["from"], "backup")
        self.assertEqual(self.device.updates, [])

    def test_where_it_goes_back_where_the_helper_runs_the_helper_moves_first(self):
        self.device.running, self.device.own = 0, (LAYOUT.ota[0], LAYOUT.ota[0] + 0x90000)
        self.back()
        self.assertEqual(self.device.updates, [b"\xe9 the helper"])
        self.assertEqual(bytes(self.device.flash[LAYOUT.ota[0]:LAYOUT.ota[0] + 4]), b"\xe9\x01\x02\x2f")

    def test_where_the_helper_moved_over_sonoffs_firmware_it_is_written_back_not_restarted(self):
        # S1 moved the helper from ota_0 over Sonoff's in ota_1: the copy it
        # left in ota_0 is no fallback to restart into.
        self.device.running, self.device.own = 0, (LAYOUT.ota[0], LAYOUT.ota[0] + 0x90000)
        self.device.selected, self.device.others = 1, {1}
        helper.into_other_slot(self.ctx, helper_protocol.Helper(self.host), LAYOUT, "for the test")
        with mock.patch.object(installer, "has_fallback", HAS_FALLBACK), \
                mock.patch.object(installer, "restart_into_sonoff") as restart:
            result, _ = self.back()
        restart.assert_not_called()
        self.assertEqual(result["from"], "backup")

    def test_with_no_backup_it_says_to_choose_another_firmware(self):
        with mock.patch.object(helper.records, "find_backup", return_value=None), \
                self.assertRaisesRegex(Abort, "no backup of the device's Sonoff firmware"):
            self.back()
        self.assertEqual(self.device.writes, [])


if __name__ == "__main__":
    unittest.main()
