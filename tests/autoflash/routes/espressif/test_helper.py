"""The ESPHome route from Sonoff's firmware on the helper (D5, I1), against
the stand-in helper of tests/espressif/test_helper_protocol.py."""
import hashlib
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests.autoflash.routes.espressif.test_identity import IDENTITY, MAC
from tests.espressif.test_helper_protocol import LAYOUT, StandIn, serve
from tools.autoflash import esphome, motor, output, plans, prompts, records
from tools.autoflash.errors import Abort, CutOff, Transient
from tools.autoflash.routes.espressif import helper, identity, images, installer, mover
from tools.autoflash.state import RunState
from tools.espressif import chips, helper_protocol, layouts, sonoff_identity


class HelperRouteTests(unittest.TestCase):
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
                      mock.patch.object(prompts, "section")):
            patch.start()
            self.addCleanup(patch.stop)
        state = RunState.open(self.tmp / "run")
        for key, value in {"device_kind": "sonoff-s60", "device_mac": MAC}.items():
            state.set_input(key, value)
        self.ctx = SimpleNamespace(state=state, wifi=lambda: ("Home-2G", "pw"), esphome_firmware=None,
                                   running_step="D5", finder=SimpleNamespace(poll=lambda: state.input("device_ip")),
                                   set_device_ip=lambda address: state.set_input("device_ip", address))

    def test_the_bootloader_is_written_whole_where_the_chip_looks_for_it(self):
        helper.step_bootloader(self.ctx)
        bootloader = images.published_bootloader(chips.ESP32C3)
        self.assertEqual(bytes(self.device.flash[:len(bootloader)]), bootloader)
        self.assertEqual(self.device.writes, [(0, len(plans.padded(bootloader)), True)])
        self.assertEqual(self.ctx.state.input("device_ip"), self.host)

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
        with mock.patch.object(mover, "esphome_image", return_value=image), \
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


if __name__ == "__main__":
    unittest.main()
