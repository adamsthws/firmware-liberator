"""The routes from Sonoff's firmware on the helper (D5, I1, S1, and R1 from
the installer), against the stand-in helper of
tests/autoflash/test_helper_protocol.py."""
import dataclasses
import hashlib
import itertools
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests.autoflash.routes.espressif.test_identity import IDENTITY, MAC
from tests.autoflash.test_helper_protocol import LAYOUT, StandIn, serve
from tools.autoflash import esphome, helper_protocol, motor, output, plans, prompts, records, run_record, setup_network
from tools.autoflash.errors import Abort, CutOff, Transient
from tools.autoflash.routes.espressif import helper, identity, images, installer
from tools.autoflash.state import RunState
from tools.espressif import chips, layouts, nvs_image, sonoff_identity
from tools.espressif.emulator import partition_wizard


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
                                   web_password=None, esphome_login=None, running_step="D5", finder=SimpleNamespace(poll=lambda: state.input("device_ip")),
                                   set_device_ip=lambda address: state.set_input("device_ip", address))


class HelperRouteTests(HelperTestCase):

    def test_a_network_offering_wpa3_alone_stops_tasmota_before_anything_is_written(self):
        # The helper joins it; Tasmota's prebuilt Wi-Fi has no WPA3 (wifi_security.py).
        self.device.home = "home network: joined 192.0.2.50 (wpa3-only)\n"
        with self.assertRaisesRegex(Abort, "offers WPA3 alone, which Tasmota on the Sonoff S60 cannot join"):
            helper.step_bootloader(self.ctx)
        self.assertEqual(self.device.writes, [])
        self.ctx.state.set_input("firmware", "esphome")   # which joins it
        helper.step_bootloader(self.ctx)
        self.assertNotEqual(self.device.writes, [])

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
            found, sector, kept = helper.identity_sector(self.ctx, mock.Mock(), LAYOUT)
        self.assertEqual((found, sector, kept), (None, None, {"identity_kept": False}))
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
        plan = plans.Plan(name="clear", title="x", table_sha256=LAYOUT.table_sha256,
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
        with mock.patch.object(helper_protocol.Helper, "version", side_effect=itertools.chain([(4, 4, 2)],
                                                                                              itertools.repeat((5, 0, 0)))), \
                mock.patch.object(helper.records, "find_backup", return_value=SimpleNamespace()), \
                mock.patch.object(chips.Chip, "bridge_app", return_value=b"\xe9 the helper"), \
                mock.patch.object(helper.sonoff_kept, "hold_before_replacing") as held, \
                mock.patch.object(helper.sonoff_kept, "earlier", return_value=None), \
                mock.patch.object(helper.time, "sleep"):
            held.side_effect = lambda *_: self.assertEqual(self.device.updates, [])   # before Sonoff's slot is written
            helper.step_bootloader(self.ctx)
        held.assert_called_once()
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

    def test_on_a_move_its_copy_of_itself_takes_the_wifi_with_it(self):
        # From ESPHome the helper reads no Sonoff Wi-Fi: its copy in the other
        # slot is sent its Wi-Fi sector trailing it, as the move sent the helper.
        for source, trailing in (("esphome", True), ("sonoff", False)):
            with self.subTest(source=source):
                self.ctx.state.set_input("source", source)
                old, new = mock.Mock(host=self.host), mock.Mock(host=self.host)
                with mock.patch.object(helper.setup_network, "upload_to_bridge") as sent, \
                        mock.patch.object(helper, "reach", return_value=new), \
                        mock.patch.object(helper, "running_slot",
                                          side_effect=lambda found, layout: {id(old): 0}.get(id(found), 1)):
                    helper.into_other_slot(self.ctx, old, LAYOUT, "why")
                app = helper.chips.of("esp32c3").bridge_app()
                wanted = helper_protocol.with_wifi(app, "Home-2G", "pw") if trailing else app
                self.assertEqual(sent.call_args.args[0], wanted)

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


class OnTasmotaTestCase(HelperTestCase):
    """The helper on a move from Tasmota, run from Tasmota's app0 (L2), on the
    table `tasmota_table` gives."""

    SAFEBOOT = bytes([0xE9]) + bytes(range(1, 256)) * (0xC8000 // 256)

    @staticmethod
    def tasmota_table() -> bytes:
        from tests.autoflash.test_plans import tasmota_table
        return tasmota_table()

    def setUp(self):
        super().setUp()
        self.tasmota = self.tasmota_table()
        self.on_tasmota(LAYOUT)
        bundle = {"safeboot": self.SAFEBOOT, "target_table": self.tasmota}
        for patch in (mock.patch.object(helper, "load_manifest", return_value={}),
                      mock.patch.object(helper, "artifact_bytes", side_effect=lambda path, manifest, name: bundle[name]),
                      mock.patch.object(helper, "on_tasmota_safeboot", return_value=False),
                      mock.patch.object(installer, "back_on_sonoff", return_value=False),
                      mock.patch.object(plans, "app_length", return_value=0x3000),
                      mock.patch.object(helper.time, "sleep")):
            patch.start()
            self.addCleanup(patch.stop)
        self.ctx.manifest_path = self.tmp / "manifest.json"
        self.ctx.state.set_input("source", "tasmota")

    def on_tasmota(self, layout, kind="sonoff-s60"):
        self.device = StandIn(layout).on_tasmotas_table(self.tasmota)
        # What Tasmota and its safeboot left there: their settings, boot
        # selection and safeboot, which starts where there is no selection.
        self.device.flash[0x9000:0xE000] = b"\x5a" * 0x5000
        self.device.flash[0xE000:0x10000] = plans.otadata_selecting(0)
        self.device.flash[0x10000:0x10000 + len(self.SAFEBOOT)] = self.SAFEBOOT
        server, self.host = serve(self.device)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.ctx.state.set_input("device_kind", kind)

    def install(self):
        image = bytearray(b"\xe9" + bytes(range(256)) * 0x400 + b"\1")
        image[plans.APP_PROJECT_AT:plans.APP_PROJECT_END] = plans.ESPHOME_PROJECT.ljust(32, b"\0")
        image = bytes(image)
        with mock.patch.object(images, "esphome_image", return_value=image), \
                mock.patch.object(helper_protocol.Helper, "restart") as restarted:
            return helper.step_esphome_install(self.ctx), restarted, image


class FromTasmotasLayoutTests(OnTasmotaTestCase):
    """The helper on a move from Tasmota, from Tasmota's app0 on Tasmota's own
    table (L2): ESPHome's bootloader (D5), then ESPHome (I1) or Sonoff's own
    firmware (R1) onto Sonoff's layout, the table last; or Tasmota's safeboot
    and settings again (S1)."""

    def starts(self) -> str:
        """What the bootloader starts on the flash as it is: under Tasmota's
        table, its boot selection's app0 (the helper), else the safeboot where
        it is whole, else app0; under Sonoff's, the slot its selection names."""
        flash = self.device.flash
        table = hashlib.sha256(flash[plans.TABLE_ADDRESS:plans.TABLE_ADDRESS + plans.SECTOR]).hexdigest()
        if table == plans.TASMOTA_TABLE_SHA256:
            if flash[0xE000:0xE020] == plans.otadata_selecting(0)[:32]:
                return "helper"
            return "safeboot" if flash[0x10000:0x10000 + len(self.SAFEBOOT)] == self.SAFEBOOT else "helper"
        layout = self.device.layout
        if table == layout.table_sha256 and flash[layout.otadata:layout.otadata + 32] == plans.otadata_selecting(1)[:32]:
            return "ota_1"
        return "nothing"

    def test_d5_writes_the_bootloader_on_tasmotas_table(self):
        for layout, kind in ((LAYOUT, "sonoff-s60"), (layouts.SONOFF_BASICR4, "sonoff-basicr4")):
            with self.subTest(kind=kind):
                self.on_tasmota(layout, kind)
                with mock.patch.object(helper.kinds, "ALL", helper.kinds.EVERY):
                    helper.step_bootloader(self.ctx)
                bootloader = images.published_bootloader(chips.ESP32C3)
                self.assertEqual(bytes(self.device.flash[:len(bootloader)]), bootloader)
                # Nothing of a BASICR4's own table where Tasmota's is.
                self.assertEqual(self.device.writes, [(0, len(plans.padded(bootloader)), True)])

    def test_esphome_goes_into_sonoffs_ota_1_with_its_layout_the_table_last(self):
        result, restarted, image = self.install()
        flash = self.device.flash
        self.assertEqual(bytes(flash[LAYOUT.ota[1]:LAYOUT.ota[1] + len(image)]), image)
        self.assertEqual(bytes(flash[sonoff_identity.SECTOR_AT:]), sonoff_identity.to_sector(IDENTITY))
        self.assertEqual(bytes(flash[LAYOUT.otadata:LAYOUT.otadata + 0x2000]), plans.otadata_selecting(1))
        self.assertEqual(bytes(flash[plans.TABLE_ADDRESS:plans.TABLE_ADDRESS + plans.SECTOR]), LAYOUT.table)
        # ESPHome's settings: the identity, as Sonoff's firmware kept it.
        self.assertEqual(sonoff_identity.from_nvs(bytes(flash[LAYOUT.nvs:LAYOUT.nvs + LAYOUT.nvs_size])), IDENTITY)
        self.assertEqual(bytes(flash[LAYOUT.phy:LAYOUT.phy + plans.SECTOR]), b"\xff" * plans.SECTOR)
        self.assertEqual(self.device.writes[-1], (plans.TABLE_ADDRESS, plans.SECTOR, True))
        restarted.assert_called_once()
        self.assertEqual((result["slot"], result["from_layout"]), (1, "tasmota"))

    def test_carried_on_once_the_table_is_written_it_only_restarts(self):
        # Seen in the fault suite: killed as Sonoff's table went in, the
        # helper still running from app0, and every run after refused it.
        self.install()
        writes = list(self.device.writes)
        result, restarted, _ = self.install()
        self.assertEqual(result, {"restarted": True})
        restarted.assert_called_once()
        self.assertEqual(self.device.writes, writes)
        # Given Sonoff's firmware then (--firmware), it restarted into ota_1,
        # ESPHome, as if it were Sonoff's: it says what it starts, and stops.
        with mock.patch.object(helper_protocol.Helper, "restart") as again, \
                self.assertRaisesRegex(Abort, "the device holds ESPHome, which the run before wrote whole, not "
                                              "Sonoff's firmware"):
            helper.step_sonoff_back(self.ctx)
        again.assert_called_once()
        self.assertEqual(self.device.writes, writes)

    def test_cut_anywhere_before_the_table_the_helper_starts_again(self):
        # Every write in turn, the bootloader's choice after each: the helper,
        # never Tasmota's safeboot with Tasmota's settings gone.
        seen = []
        put = self.device.put

        def watched(at, data):
            put(at, data)
            seen.append((at, self.starts()))
        with mock.patch.object(self.device, "put", side_effect=watched):
            self.install()
        self.assertEqual({starts for _, starts in seen[:-1]}, {"helper"})
        self.assertEqual(seen[-1], (plans.TABLE_ADDRESS, "ota_1"))

    def test_sonoffs_firmware_goes_back_from_its_backup_onto_its_layout(self):
        from tests.autoflash.test_plans import stock_flash
        backup = self.tmp / "devices" / "backup"
        backup.mkdir(parents=True)
        flash, _ = stock_flash(stock_slot=0)
        (backup / "flash.bin").write_bytes(flash)
        with mock.patch.object(helper.records, "find_backup", return_value=SimpleNamespace(directory=backup)), \
                mock.patch.object(helper_protocol.Helper, "restart") as restarted:
            result = helper.step_sonoff_back(self.ctx)
        on = self.device.flash
        # Its app from ota_0 in the backup, into ota_1: an app runs from either.
        self.assertEqual(bytes(on[LAYOUT.ota[1]:LAYOUT.ota[1] + 0x3000]), flash[LAYOUT.ota[0]:LAYOUT.ota[0] + 0x3000])
        self.assertEqual(bytes(on[LAYOUT.low:LAYOUT.otadata]), flash[LAYOUT.low:LAYOUT.otadata])
        self.assertEqual(bytes(on[LAYOUT.phy:LAYOUT.phy + plans.SECTOR]), flash[LAYOUT.phy:LAYOUT.phy + plans.SECTOR])
        self.assertEqual(bytes(on[LAYOUT.otadata:LAYOUT.otadata + 0x2000]), plans.otadata_selecting(1))
        self.assertEqual(self.device.writes[-1], (plans.TABLE_ADDRESS, plans.SECTOR, True))
        restarted.assert_called_once()
        self.assertEqual(result["from"], "backup")

    def test_tasmota_chosen_again_its_safeboot_and_settings_go_back(self):
        # The helper's writes cut part way over Tasmota's settings, say.
        self.device.flash[0x10000:0x14000] = b"\x5a" * 0x4000
        bootloader = images.published_bootloader(chips.ESP32C3)   # D5's
        self.device.flash[:len(bootloader)] = bootloader
        with mock.patch.object(helper_protocol.Helper, "restart") as restarted:
            result = helper.step_tasmota_layout(self.ctx)
        flash = self.device.flash
        self.assertEqual(bytes(flash[0x10000:0x10000 + len(self.SAFEBOOT)]), self.SAFEBOOT)
        self.assertEqual(bytes(flash[plans.TASMOTA_OTADATA:plans.TASMOTA_OTADATA + 0x2000]), b"\xff" * 0x2000)
        self.assertEqual(bytes(flash[plans.TABLE_ADDRESS:plans.TABLE_ADDRESS + plans.SECTOR]), self.tasmota)
        self.assertEqual(self.starts(), "safeboot")
        self.assertNotIn(plans.TABLE_ADDRESS, [at for at, _, _ in self.device.writes])   # its table as it is
        restarted.assert_called_once()
        self.assertFalse(result["copied_itself"])



class WizardResizedTests(OnTasmotaTestCase):
    """A move from a Tasmota whose Partition Wizard resized its table
    (tools/espressif/emulator/partition_wizard.py): app0 shorter, the
    filesystem longer and over the sector at the top of the flash, which a
    file's data fills now, the Sonoff identity a conversion kept there gone;
    and no backup on this computer. The move goes ahead from it; going back
    to Sonoff's firmware takes nothing from that sector."""

    # As far into app0 as official Tasmota's app reaches (firmware.json).
    APP_END = layouts.TASMOTA_APP0 + 0x221FA0
    RECORD = {"deviceid": "10000e32ab", "devicekey": "made-up-key", "params": {"staMac": MAC.upper()},
              "extra": {"model": "SN-ESP32C3-S60-01", "uiid": 190}}

    @classmethod
    def tasmota_table(cls) -> bytes:
        from tests.autoflash.test_plans import tasmota_table
        return partition_wizard.resized(tasmota_table(), 0xC0000, cls.APP_END)

    def setUp(self):
        super().setUp()
        for patch in (mock.patch.object(identity, "from_backup", return_value=None),
                      mock.patch.object(helper.records, "find_backup", return_value=None)):
            patch.start()
            self.addCleanup(patch.stop)
        self.ctx.ewelink_region = lambda: "eu"
        self.ctx.account_devices = lambda: [self.RECORD]

    def on_tasmota(self, layout, kind="sonoff-s60"):
        super().on_tasmota(layout, kind)
        self.device.flash[sonoff_identity.SECTOR_AT:] = partition_wizard.littlefs_block()

    def test_its_table_is_a_tasmota_layout_a_move_goes_from(self):
        self.assertNotIn(plans.sha256(self.tasmota), layouts.TASMOTA_TABLES)
        self.assertEqual(helper.tasmota_table_under(helper_protocol.Helper(self.host)), self.tasmota)

    def test_the_move_to_esphome_goes_ahead_keeping_no_identity(self):
        result, restarted, image = self.install()
        flash = self.device.flash
        self.assertEqual(bytes(flash[LAYOUT.ota[1]:LAYOUT.ota[1] + len(image)]), image)
        self.assertEqual(bytes(flash[plans.TABLE_ADDRESS:plans.TABLE_ADDRESS + plans.SECTOR]), LAYOUT.table)
        self.assertEqual(self.device.writes[-1], (plans.TABLE_ADDRESS, plans.SECTOR, True))
        self.assertEqual((result["from_layout"], result["identity_kept"]), ("tasmota", False))
        # The file's data taken for no identity: none in ESPHome's settings.
        self.assertIsNone(sonoff_identity.from_nvs(bytes(flash[LAYOUT.nvs:LAYOUT.nvs + LAYOUT.nvs_size])))
        restarted.assert_called_once()

    def back(self):
        from tests.autoflash.routes.espressif.test_sonoff_firmware import SONOFF_APP
        from tools.autoflash import routes
        from tools.autoflash.routes.espressif import sonoff_firmware
        with mock.patch.object(sonoff_firmware, "official_app",
                               return_value=(SONOFF_APP, "the file eWeLink offers the device")), \
                mock.patch.object(routes, "go_on_instead") as instead, \
                mock.patch.object(helper_protocol.Helper, "restart") as restarted:
            return helper.step_sonoff_back(self.ctx), instead, restarted, SONOFF_APP

    def test_back_to_sonoff_its_identity_is_rebuilt_from_the_account(self):
        result, instead, restarted, app = self.back()
        flash = self.device.flash
        self.assertEqual(result["from"], "rebuilt")
        self.assertEqual(self.ctx.state.data["captures"]["R1.identity"], "account")
        import json
        from tests.autoflash.routes.espressif.test_identity import settings_of
        frame = json.loads(settings_of(bytes(flash[LAYOUT.nvs:LAYOUT.nvs + LAYOUT.nvs_size]))[sonoff_identity.FRAME])
        self.assertEqual((frame["deviceid"], frame["apikey"], frame["ssid"]), ("10000e32ab", "made-up-key", "Home-2G"))
        self.assertEqual(bytes(flash[LAYOUT.ota[1]:LAYOUT.ota[1] + 0x3000]), app[:0x3000])   # as long as app_length says
        self.assertEqual(bytes(flash[plans.TABLE_ADDRESS:plans.TABLE_ADDRESS + plans.SECTOR]), LAYOUT.table)
        self.assertEqual(self.device.writes[-1], (plans.TABLE_ADDRESS, plans.SECTOR, True))
        restarted.assert_called_once()
        instead.assert_not_called()

    def test_back_to_sonoff_with_none_in_the_account_it_is_handed_back_to_tasmota(self):
        from tools.autoflash.routes import update
        self.ctx.account_devices = lambda: []
        result, instead, _, _ = self.back()
        self.assertEqual(result, {"stage_outcome": "stopped", "put_back": "tasmota", "by": update.HANDED_BACK})
        self.assertEqual(self.device.writes, [])

    def test_a_basicr4_back_to_sonoff_stops_and_offers_the_choices(self):
        # Its identity is in its backup alone (identity.AIS_SDK): the sector
        # and the account are never asked.
        from tools.autoflash.routes.espressif import sonoff
        with mock.patch.object(helper.kinds, "ALL", helper.kinds.EVERY):
            self.on_tasmota(layouts.SONOFF_BASICR4, "sonoff-basicr4")
            self.ctx.account_devices = mock.Mock(side_effect=AssertionError("not the account"))
            with mock.patch.object(prompts, "ask_choice", return_value=0) as asked, \
                    self.assertRaisesRegex(Abort, "only in its backup, on the computer that first converted it"):
                self.back()
        self.assertEqual(asked.call_args.args[1], [label for _, label in sonoff.GO_ON])
        self.assertIn(sonoff.ONLY_THERE, asked.call_args.kwargs["help_lines"])
        self.assertEqual(self.device.writes, [])

class RecordTests(HelperTestCase):
    """The run's record of itself on the device (helper.write_record,
    record_on): a sector past the helper's image, in its own slot, read back
    by a computer that carries the run on."""

    def setUp(self):
        super().setUp()
        self.ctx.state.set_input("firmware", "esphome")
        self.at = self.device.own[1] + helper.RECORD_PAST_IMAGE
        self.sonoffs_app = LAYOUT.ota[0] + plans.APP_PROJECT_AT
        self.device.flash[self.sonoffs_app:LAYOUT.ota[0] + plans.APP_PROJECT_END] = plans.SONOFF_PROJECT.ljust(32, b"\0")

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

    def test_on_a_move_it_says_no_sonoff_firmware_and_clears_what_its_place_held(self):
        # The helper's upload over ESPHome, or Tasmota, erased only as far as
        # its image: what was past it is cleared for the record, written at
        # once, which says what the device came from.
        self.device.flash[self.at:self.at + run_record.SIZE] = b"\x5a" * run_record.SIZE
        self.ctx.state.set_input("source", "tasmota")
        WRITE_RECORD(self.ctx, helper_protocol.Helper(self.host))   # not a move's: left as it is
        self.assertIsNone(self.record())
        WRITE_RECORD(self.ctx, helper_protocol.Helper(self.host), move=True)
        record = self.record()[2]
        self.assertEqual((record.sonoff_whole, record.came_from), (False, "tasmota"))
        self.ctx.state.set_input("source", "esphome")
        self.assertEqual(run_record.of_run(self.ctx, chip="esp32c3", flash_size=0x400000).came_from, "esphome")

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

    def test_never_whole_once_the_tool_has_written_over_sonoffs_slot(self):
        # Seen by review: this release's installer uploaded over it from an earlier release's, at C3, D5 to come and
        # no record in the slot it then ran from.
        for name, over in (("the earlier installer", b"autoflash_bridge"), ("ESPHome", plans.ESPHOME_PROJECT)):
            self.device.flash[self.sonoffs_app:self.sonoffs_app + 32] = over.ljust(32, b"\0")
            self.device.flash[self.at:self.at + run_record.SIZE] = b"\xff" * run_record.SIZE
            with self.subTest(name):
                WRITE_RECORD(self.ctx, helper_protocol.Helper(self.host))
                self.assertFalse(self.record()[2].sonoff_whole)
        self.device.others.clear()   # nothing whole there
        self.device.flash[self.at:self.at + run_record.SIZE] = b"\xff" * run_record.SIZE
        WRITE_RECORD(self.ctx, helper_protocol.Helper(self.host))
        self.assertFalse(self.record()[2].sonoff_whole)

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
        at = LAYOUT.ota[1] + 0x90000 + helper.RECORD_PAST_IMAGE
        self.device.flash[at:at + run_record.SIZE] = b"\xe9app" * (run_record.SIZE // 4)
        WRITE_RECORD(self.ctx, helper_protocol.Helper(self.host), slot=LAYOUT.ota[1])
        self.assertIsNotNone(run_record.latest(bytes(self.device.flash[at:at + run_record.SIZE])))

    def test_where_the_helper_moves_what_an_earlier_run_read_goes_with_it(self):
        # On the way back to Sonoff's firmware, say, which reads none of its settings itself: stopped there, the slot
        # it moved from written over, they would be nowhere.
        kept = {run_record.SONOFFS: {"relays": None, "motor": {"deviceMode": 2}}}
        earlier = run_record.Record(kind="sonoff-s60", firmware="tasmota", chip="esp32c3", flash_size=0x400000,
                                    mac_sha256=run_record.mac_sha256(MAC), run="earlier", begun="2026-12-20", options=kept)
        self.device.flash[self.at:self.at + plans.SECTOR] = run_record.encode(earlier, 1)
        self.ctx.state.set_input("firmware", "sonoff")
        WRITE_RECORD(self.ctx, helper_protocol.Helper(self.host), slot=LAYOUT.ota[0])
        at = LAYOUT.ota[0] + self.at - LAYOUT.ota[1]
        moved = run_record.latest(bytes(self.device.flash[at:at + run_record.SIZE]))[2]
        self.assertEqual((moved.options, moved.run), (kept, self.ctx.state.data["run_id"]))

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

    def test_never_over_something_else_while_sonoffs_app_is_whole(self):
        self.device.flash[self.at:self.at + 4] = b"\xe9abc"
        flash = bytes(self.device.flash)
        WRITE_RECORD(self.ctx, helper_protocol.Helper(self.host))
        self.assertEqual(bytes(self.device.flash), flash)
        self.assertIn("holds something else", output.log_only.call_args.args[0])

    def test_over_it_once_sonoffs_app_is_not_whole(self):
        # Seen by review: the helper in an earlier installer's place, over Sonoff's app, whose bytes past the helper's
        # image were left where the record goes, so what was read of Sonoff's settings was on the one computer alone.
        self.device.flash[self.at:self.at + run_record.SIZE] = b"\x5a" * run_record.SIZE
        self.device.flash[LAYOUT.ota[0] + 80:LAYOUT.ota[0] + 112] = b"autoflash_bridge".ljust(32, b"\0")
        WRITE_RECORD(self.ctx, helper_protocol.Helper(self.host))
        self.assertFalse(self.record()[2].sonoff_whole)
        self.assertEqual(self.device.writes, [(self.at, plans.SECTOR, True)])

    def test_as_the_helper_leaves_it_is_written_complete_before_the_restart(self):
        WRITE_RECORD(self.ctx, helper_protocol.Helper(self.host))
        with mock.patch.object(helper, "write_record", WRITE_RECORD), \
                mock.patch.object(helper, "restart_helper",
                                  side_effect=lambda *_: self.assertEqual(self.record()[2].status,
                                                                          run_record.COMPLETE)) as restarted:
            helper.restart_into(self.ctx, helper_protocol.Helper(self.host), "ESPHome", event="esphome-restart")
        restarted.assert_called_once()
        self.assertEqual((self.record()[2].run, self.record()[2].firmware),
                         (self.ctx.state.data["run_id"], "esphome"))
        output.event.assert_called_with("phase", phase="esphome-restart")
        self.assertIsNone(helper.record_of(self.host))   # the run's history, carried on by none

    def test_a_later_moves_helper_carries_nothing_on_by_an_earlier_runs_complete_record(self):
        # The stale record: an earlier conversion's left in the helper's slot,
        # where a later move's helper, uploaded over ESPHome into that slot,
        # ends short of it. Complete, it is that run's history.
        earlier = run_record.Record(kind="sonoff-s60", firmware="esphome", chip="esp32c3", flash_size=0x400000,
                                    mac_sha256=run_record.mac_sha256(MAC), run="earlier", begun="2026-11-01",
                                    table_sha256=LAYOUT.table_sha256, backup_taken=True, sonoff_whole=False,
                                    status=run_record.COMPLETE)
        self.device.flash[self.at:self.at + plans.SECTOR] = run_record.encode(earlier, 1)
        self.assertIsNone(helper.record_of(self.host))
        self.assertIn("a run that is over", output.log_only.call_args.args[0])
        output.tell.assert_not_called()
        # This move's own then goes in beside it, and is the one found.
        self.ctx.state.set_input("source", "esphome")
        WRITE_RECORD(self.ctx, helper_protocol.Helper(self.host), move=True)
        found = helper.record_of(self.host)
        self.assertEqual((found.run, found.status, found.came_from, found.backup_taken),
                         (self.ctx.state.data["run_id"], run_record.RUNNING, "esphome", False))
        # Under way still, the same record is carried on.
        self.device.flash[self.at:self.at + plans.SECTOR] = run_record.encode(
            dataclasses.replace(earlier, status=run_record.RUNNING), 9)
        self.assertEqual(helper.record_of(self.host).run, "earlier")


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

    def recorded(self):
        """Whether each record helper.write_record was asked for was complete."""
        return [call.kwargs.get("complete", False) for call in helper.write_record.call_args_list]

    def test_where_sonoffs_firmware_is_still_there_it_is_started_again(self):
        self.as_backed_up()
        with mock.patch.object(installer, "restart_bridge", return_value=True), \
                mock.patch.object(installer, "sonoff_back", return_value=True):
            self.assertEqual(self.back()[0], {"restarted": True})
        self.assertEqual(self.device.writes, [])
        self.assertEqual(self.recorded(), [True])

    def test_a_restart_into_sonoffs_firmware_refused_leaves_the_record_running(self):
        # Seen by review: the record was written complete before a restart
        # that did not happen, and the run went on to write Sonoff's firmware
        # back, its record saying it was done.
        self.as_backed_up()
        with mock.patch.object(installer, "restart_bridge", return_value=False), \
                mock.patch.object(installer, "sonoff_back") as waited:
            result, _ = self.back()
        waited.assert_not_called()
        self.assertEqual(result["from"], "backup")
        # Complete, then running again, then complete as the helper leaves
        # for the Sonoff firmware it wrote back.
        self.assertEqual(self.recorded(), [True, False, True])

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
        with mock.patch.object(installer, "restart_bridge", return_value=True), \
                mock.patch.object(installer, "sonoff_back", return_value=True):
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

    def test_with_no_backup_it_is_written_back_from_what_its_backup_would_have_held(self):
        from tools.autoflash.routes.espressif import sonoff
        flash = (self.backup / "flash.bin").read_bytes()
        with mock.patch.object(helper.records, "find_backup", return_value=None), \
                mock.patch.object(sonoff, "rebuilt_by_helper", return_value=(flash, "the identity it kept")):
            result, restarted = self.back()
        self.assertEqual(result["from"], "rebuilt")
        self.assertEqual(bytes(self.device.flash[LAYOUT.ota[0]:LAYOUT.ota[0] + 0x3000]),
                         flash[LAYOUT.ota[0]:LAYOUT.ota[0] + 0x3000])
        restarted.assert_called_once()

    def test_with_nothing_to_put_it_together_from_it_goes_back_where_it_came_from(self):
        from tools.autoflash.errors import NothingWritten
        from tools.autoflash.routes.espressif import sonoff
        with mock.patch.object(helper.records, "find_backup", return_value=None), \
                mock.patch.object(sonoff, "rebuilt_by_helper", side_effect=NothingWritten("no record of it")), \
                mock.patch.object(sonoff, "put_back", return_value={"put_back": "tasmota"}) as back:
            self.assertEqual(self.back()[0], {"put_back": "tasmota"})
        back.assert_called_once_with(self.ctx, "no record of it", mock.ANY)
        self.assertEqual(self.device.writes, [])


class RestartWrittenTests(unittest.TestCase):
    """What a move from Tasmota wrote whole onto Sonoff's layout, judged by
    what this run writes: restarted into where it is that, else started and
    the run stopped."""

    def restart(self, firmware, written, esphome_firmware=None):
        ctx = SimpleNamespace(esphome_firmware=esphome_firmware)
        with mock.patch.object(helper, "restart_into") as restarted, mock.patch.object(helper.output, "say"), \
                mock.patch.object(helper.output, "event"):
            try:
                result = helper.restart_written(ctx, SimpleNamespace(), firmware, written)
            except Abort as exc:
                result = exc
        return result, restarted

    def test_the_firmware_the_run_is_for_is_restarted_into(self):
        for firmware, project in (("esphome", plans.ESPHOME_PROJECT), ("sonoff", plans.SONOFF_PROJECT)):
            with self.subTest(firmware=firmware):
                result, restarted = self.restart(firmware, project)
                self.assertEqual(result, {"restarted": True})
                restarted.assert_called_once_with(mock.ANY, mock.ANY, helper.STARTS[firmware],
                                                  event=f"{firmware}-restart")

    def test_the_runs_own_esphome_build_is_its_own_whatever_it_calls_itself(self):
        # Seen in review: a build of the person's own, the run's --esphome,
        # was taken for "another" and the run stopped.
        with tempfile.TemporaryDirectory() as folder:
            build = Path(folder) / "own.bin"
            build.write_bytes(b"\xe9" + b"\0" * 79 + b"my-device".ljust(32, b"\0") + b"\0" * 0x100)
            result, restarted = self.restart("esphome", b"my-device", esphome_firmware=build)
            self.assertEqual(result, {"restarted": True})
            result, restarted = self.restart("esphome", plans.ESPHOME_PROJECT, esphome_firmware=build)
            self.assertIsInstance(result, Abort)
            self.assertIn("the device holds ESPHome, which the run before wrote whole, not ESPHome, which this run "
                          "is for", str(result))

    def test_another_is_started_and_the_run_stops(self):
        result, restarted = self.restart("sonoff", plans.ESPHOME_PROJECT)
        self.assertIn("the device holds ESPHome", str(result))
        restarted.assert_called_once_with(mock.ANY, mock.ANY, "ESPHome")
        result, restarted = self.restart("esphome", b"tasmota")
        self.assertIn("the device holds another firmware", str(result))


class HandBackTests(unittest.TestCase):
    """T2: on an update of Tasmota through the helper, its safeboot started
    again, Tasmota's settings kept."""

    def test_the_helper_hands_back_and_the_safeboot_is_waited_for(self):
        ctx = SimpleNamespace()
        found = SimpleNamespace(name="the helper")
        with mock.patch.object(helper, "on_tasmota_safeboot", side_effect=[False, False, True]), \
                mock.patch.object(helper, "reach", return_value=found), \
                mock.patch.object(helper, "hand_back_to_safeboot") as handed, \
                mock.patch.object(helper.time, "sleep"):
            self.assertEqual(helper.step_hand_back(ctx), {"safeboot": True})
        handed.assert_called_once_with(ctx, found)
        with mock.patch.object(helper, "on_tasmota_safeboot", return_value=True), \
                mock.patch.object(helper, "reach") as reached:
            self.assertEqual(helper.step_hand_back(ctx), {"safeboot": True})
        reached.assert_not_called()

    def test_a_safeboot_never_answering_is_said_honestly_by_whether_the_installer_restarted(self):
        # The installer refusing its restart (a table with no boot selection),
        # the person was asked to switch the device off and on instead.
        for restarted, said in ((True, "after the installer restarted into it"),
                                (False, "after the device was to be switched off and on")):
            clock = [0.0]
            with self.subTest(restarted=restarted), \
                    mock.patch.object(helper, "on_tasmota_safeboot", return_value=False), \
                    mock.patch.object(helper, "reach"), \
                    mock.patch.object(helper, "hand_back_to_safeboot", return_value=restarted), \
                    mock.patch.object(helper.time, "monotonic", side_effect=lambda: clock[0]), \
                    mock.patch.object(helper.time, "sleep", side_effect=lambda s: clock.__setitem__(0, clock[0] + s)), \
                    self.assertRaisesRegex(helper.errors.Transient, said):
                helper.step_hand_back(SimpleNamespace())

    def test_hand_back_says_whether_the_installer_began_its_restart(self):
        from tests.autoflash.test_plans import tasmota_table_with
        found = SimpleNamespace(read=mock.Mock(return_value=tasmota_table_with()), erase=mock.Mock(), host="192.0.2.50")
        for began in (True, False):
            with mock.patch.object(helper, "restart_helper", return_value=began), \
                    mock.patch.object(helper, "write_record"), mock.patch.object(helper.output, "event"):
                self.assertIs(helper.hand_back_to_safeboot(SimpleNamespace(), found), began)


class HandBackToSafebootTests(unittest.TestCase):
    """The helper on a Tasmota table cleared that table's own boot selection,
    wherever it is, before it restarts into the safeboot."""

    def test_its_boot_selection_cleared_where_the_table_has_one(self):
        from tests.autoflash.test_plans import tasmota_table_with
        from tests.espressif.test_layouts import sector_of
        table = tasmota_table_with()
        ctx = SimpleNamespace()
        found = SimpleNamespace(read=mock.Mock(return_value=table), erase=mock.Mock(), host="192.0.2.50")
        with mock.patch.object(helper, "restart_helper") as restarted, \
                mock.patch.object(helper, "write_record") as recorded, \
                mock.patch.object(helper.output, "event") as said:
            helper.hand_back_to_safeboot(ctx, found)
        found.erase.assert_called_once_with(plans.TASMOTA_OTADATA, plans.OTADATA_SIZE, plans.sha256(table))
        restarted.assert_called_once_with(found, "Tasmota's safeboot", None)
        said.assert_called_once_with("phase", phase="hand-back")
        # The run's record complete as it leaves: what the safeboot uploads
        # next fills app0 only as far as its image.
        recorded.assert_called_once_with(ctx, found, complete=True)
        # With none, the bootloader starts the safeboot already: only the restart.
        without = sector_of([entry for entry in helper.layouts.entries(table) if entry[1:3] != (1, 0)])
        found = SimpleNamespace(read=mock.Mock(return_value=without), erase=mock.Mock(), host="192.0.2.50")
        with mock.patch.object(helper, "restart_helper") as restarted, mock.patch.object(helper, "write_record"):
            helper.hand_back_to_safeboot(ctx, found)
        found.erase.assert_not_called()
        restarted.assert_called_once_with(found, "Tasmota's safeboot", None)

    def test_a_slot_beside_the_helper_is_one_of_the_tables_ota_slots_not_its_own(self):
        from tests.autoflash.test_plans import tasmota_table_with
        from tests.espressif.test_layouts import sector_of
        own = tasmota_table_with()
        for running, table, beside in ((0xE0000, own, False), (0xD0000, own, True),
                                       (0xE0000, sector_of([*helper.layouts.entries(own),
                                                            ("app1", 0, 0x11, 0x3B0000, 0x40000, 0)]), True)):
            with self.subTest(running=hex(running), beside=beside):
                found = SimpleNamespace(info=lambda: {"running slot": f"app0 at 0x{running:x}, 0x1000 bytes"})
                self.assertEqual(helper.other_app_slot(found, table), beside)


class EsphomeSinceTests(HelperTestCase):
    """An earlier run's record is told from the one under way by whether ESPHome, beside the helper, has run since."""

    def setUp(self):
        super().setUp()
        self.device.flash[LAYOUT.ota[0] + 80:LAYOUT.ota[0] + 112] = plans.ESPHOME_PROJECT.ljust(32, b"\0")
        self.at = helper.record_at(helper_protocol.Helper(self.host).info())
        self.ctx.state.set_input("source", "installer")

    def settings(self, *namespaces):
        items = [nvs_image.Item(name, "a", "blob", b"\1") for name in ("user_usual", *namespaces)]
        self.device.flash[LAYOUT.nvs:LAYOUT.nvs + LAYOUT.nvs_size] = nvs_image.build(items, LAYOUT.nvs_size)

    def record(self, **changed):
        found = run_record.Record(**{
            "kind": "sonoff-s60", "firmware": "esphome", "chip": "esp32c3", "flash_size": 0x400000, "run": "earlier",
            "mac_sha256": run_record.mac_sha256(MAC), "begun": "2026-12-20", "table_sha256": LAYOUT.table_sha256,
            "options": {run_record.SONOFFS: {"relays": None, "motor": None}}, **changed})
        self.device.flash[self.at:self.at + run_record.SIZE] = run_record.encode(found, 1).ljust(run_record.SIZE, b"\xff")

    def test_a_record_that_outlasts_esphomes_update_is_no_proof_it_never_ran(self):
        # Seen by review: on an ESP32 one of its two places is past what the update erases, so a move stopped before
        # its own was written was taken for a conversion from Sonoff's firmware, and given the first one's settings.
        for status in (run_record.COMPLETE, run_record.RUNNING):
            for ran, came in ((False, "sonoff"), (True, "esphome")):
                self.settings(*([helper.ESPHOME_NAMESPACE] if ran else []))
                self.record(status=status)
                self.ctx.state.set_input(run_record.CAME_FROM, None)
                with self.subTest(status=status, ran=ran):
                    self.assertEqual(helper.record_of(self.host, settings=True) is None, ran)
                    self.assertEqual(helper.came_from(self.ctx, helper_protocol.Helper(self.host)), came)

    def test_a_moves_own_record_from_esphome_is_its_own_and_the_settings_are_not_read_for_it(self):
        self.settings(helper.ESPHOME_NAMESPACE)
        self.record(came_from="esphome", firmware="tasmota")
        with mock.patch.object(helper, "esphome_has_run", side_effect=AssertionError("asked")):
            self.assertIsNotNone(helper.record_of(self.host))

    def test_with_sonoffs_app_or_none_beside_it_the_settings_are_not_read(self):
        self.record()
        for project in (plans.SONOFF_PROJECT, None):
            self.device.flash[LAYOUT.ota[0] + 80:LAYOUT.ota[0] + 112] = (project or b"").ljust(32, b"\0")
            self.device.others = {0} if project else set()
            with mock.patch.object(helper_protocol, "read_span", side_effect=AssertionError("read")):
                self.assertIsNotNone(helper.record_of(self.host))

    def test_settings_that_cannot_be_read_are_never_taken_for_none(self):
        self.settings(helper.ESPHOME_NAMESPACE)
        self.record()
        with mock.patch.object(helper_protocol, "read_span", side_effect=helper_protocol.HelperError("gone")):
            self.assertIsNone(helper.record_of(self.host))   # as a run begins: not carried on
            with self.assertRaises(helper_protocol.HelperError):   # asked for the settings: tried again
                helper.record_of(self.host, settings=True)


class CameFromTests(unittest.TestCase):
    """What the device ran before the helper (helper.came_from): as the run
    says, else as the device does, kept for the run."""

    def ctx(self, **inputs):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        from tools.autoflash.state import RunState
        state = RunState.open(Path(folder.name))
        for key, value in inputs.items():
            state.set_input(key, value)
        return SimpleNamespace(state=state)

    def test_as_the_run_says_it_the_device_is_not_asked(self):
        for source, came in (("esphome", "esphome"), ("safeboot", "tasmota"), ("sonoff", "sonoff")):
            with self.subTest(source=source), mock.patch.object(helper, "tasmota_table_under") as asked:
                self.assertEqual(helper.came_from(self.ctx(source=source), SimpleNamespace()), came)
            asked.assert_not_called()

    def test_with_no_record_as_the_device_says_it(self):
        # --firmware another left the record out: it was taken for Sonoff's.
        for tasmota, fallback, came in ((b"table", None, "tasmota"), (None, plans.ESPHOME_PROJECT, "esphome"),
                                        (None, plans.SONOFF_PROJECT, "sonoff"), (None, None, None),
                                        (None, b"someone_elses", None)):
            with self.subTest(came=came), mock.patch.object(helper, "tasmota_table_under", return_value=tasmota), \
                    mock.patch.object(helper, "record_of", return_value=None), \
                    mock.patch.object(helper, "fallback_project", return_value=fallback):
                ctx = self.ctx(source="installer")
                self.assertEqual(helper.came_from(ctx, SimpleNamespace(host="192.0.2.50")), came)
                self.assertEqual(run_record.came_from_of(ctx.state), came)

    def test_esphome_written_by_a_run_from_sonoffs_firmware_and_not_started_since_is_no_moves(self):
        # Its power cut as I1 ended: ESPHome whole beside the installer, whose record is that run's. Taken for a move,
        # a run begun anew carried nothing of Sonoff's, nor said so.
        for options, came in (({run_record.SONOFFS: {"relays": None, "motor": None}}, "sonoff"), ({}, "esphome")):
            with self.subTest(came), mock.patch.object(helper, "tasmota_table_under", return_value=None), \
                    mock.patch.object(helper, "fallback_project", return_value=plans.ESPHOME_PROJECT), \
                    mock.patch.object(helper, "record_of", return_value=SimpleNamespace(options=options)) as asked:
                self.assertEqual(helper.came_from(self.ctx(source="installer"), SimpleNamespace(host="192.0.2.50")), came)
                asked.assert_called_once_with("192.0.2.50", settings=True)


if __name__ == "__main__":
    unittest.main()
