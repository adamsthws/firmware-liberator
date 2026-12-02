"""The ways on from a converted device (tools/autoflash/routes/espressif/onward.py):
the helper sent to ESPHome as an update (X3), or through Tasmota's safeboot
(L2), its Wi-Fi sector trailing it and its record of the run written as it first
answers; and this tool's ESPHome of an earlier release updated (U1, U2)."""
import contextlib
import io
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests.autoflash.routes.espressif.test_espressif import RouteTestCase
from tools.autoflash import cli, errors, esphome, handover, helper_protocol, join, kinds
from tools.autoflash import output, prompts, report, routes, runs, unlock
from tools.autoflash.device import UploadRefused
from tools.autoflash.routes import espressif, resend, update
from tools.autoflash.routes.espressif import evidence, helper, images, installer, onward, tasmota
from tests.autoflash.test_plans import tasmota_table_with
from tools.autoflash import plans
from tools.espressif import chips, layouts

# The published helper, byte for byte, padded to its sector, then the Wi-Fi
# sector holding what the run gave (ctx.wifi): never written into its image.
WITH_WIFI = b"\xe9 the helper".ljust(0x1000, b"\xff") + helper_protocol.wifi_sector("Home-2G", "pw")


class HelperSentTestCase(RouteTestCase):
    """The helper sent to the firmware the device runs: what it sends and
    asks, with the device and its answers stood in for."""

    APP = WITH_WIFI[:len(b"\xe9 the helper")]

    def setUp(self):
        super().setUp()
        self.sent, self.started = [], []
        for owner, name, value in ((onward, "helper_running", mock.Mock(return_value=None)),
                                   (onward, "first_answer", mock.Mock(return_value={"layout": "first"})),
                                   (onward, "started", mock.Mock(side_effect=self.look)),
                                   (handover, "consent_to_leave", mock.Mock()),
                                   (unlock, "unlock_esphome", mock.Mock()),
                                   (esphome, "signal", mock.Mock(return_value=-58)),
                                   (join, "wait_for", mock.Mock(return_value=True)),
                                   (handover, "send_as_esphome_update",
                                    mock.Mock(side_effect=lambda ctx, image, what: self.sent.append(image) or 3.9)),
                                   (tasmota, "to_safeboot", mock.Mock()),
                                   (chips.Chip, "bridge_app", mock.Mock(return_value=self.APP)),
                                   (output, "say", mock.Mock()), (output, "tell", mock.Mock())):
            patch = mock.patch.object(owner, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def ctx(self, **inputs):
        ctx = super().ctx(**inputs)
        ctx.wifi = mock.Mock(return_value=("Home-2G", "pw"))
        return ctx

    def look(self, _ctx, _still_there):
        """What onward.started finds in turn (self.started): an exception raised."""
        found = self.started.pop(0)
        if isinstance(found, BaseException):
            raise found
        return found


class FromESPHomeTests(HelperSentTestCase):
    """X3: the helper, its Wi-Fi sector trailing it, sent to ESPHome as an update."""

    def test_it_goes_as_an_esphome_update_with_the_wifi_written_in(self):
        ctx = self.ctx(source="esphome", firmware="tasmota")
        found = SimpleNamespace(name="the helper")
        self.started = [found]
        result = onward.step_helper_from_esphome(ctx)
        self.assertEqual(self.sent, [WITH_WIFI])
        onward.first_answer.assert_called_once_with(ctx, found, tasmota_layout=False)
        onward.started.assert_called_once_with(ctx, esphome.is_esphome)
        join.wait_for.assert_called_once_with(ctx, mock.ANY, "ESPHome's update service")
        with mock.patch.object(handover.esphome_ota, "probe", return_value="offer") as probe:
            self.assertEqual(join.wait_for.call_args.args[1]("192.0.2.50"), "offer")
        probe.assert_called_once_with("192.0.2.50", port=3232)   # an ESP32's: the run's kind's family
        esphome.signal.assert_called_once_with("192.0.2.50", None)
        self.assertEqual(result, {"layout": "first", "seconds": 3.9, "sends": 1})
        self.assertEqual(ctx.state.data["captures"]["X3.signal_dbm"], -58)
        unlock.unlock_esphome.assert_called_once_with(ctx)   # its password or key asked for first
        handover.consent_to_leave.assert_called_once_with(ctx, "ESPHome")

    def test_a_signal_too_weak_is_asked_about_before_the_go_ahead(self):
        esphome.signal.return_value = -100
        with mock.patch.object(prompts, "ask_choice", return_value=0), mock.patch.object(prompts, "section"), \
                mock.patch.object(onward, "helper_size", return_value=674_000), \
                self.assertRaisesRegex(errors.Abort, "weak Wi-Fi signal"):
            onward.step_helper_from_esphome(self.ctx(source="esphome", firmware="tasmota"))
        handover.consent_to_leave.assert_not_called()
        self.assertEqual(self.sent, [])

    def test_a_moderately_weak_signal_goes_on_unasked(self):
        esphome.signal.return_value = -82
        self.started = [SimpleNamespace(name="the helper")]
        with mock.patch.object(prompts, "ask_choice") as asked, \
                mock.patch.object(onward, "helper_size", return_value=674_000):
            onward.step_helper_from_esphome(self.ctx(source="esphome", firmware="tasmota"))
        asked.assert_not_called()
        handover.consent_to_leave.assert_called_once()

    def test_proceed_anyway_at_a_signal_too_weak_goes_on_to_send_the_helper(self):
        esphome.signal.return_value = -100
        self.started = [SimpleNamespace(name="the helper")]
        with mock.patch.object(prompts, "ask_choice", side_effect=lambda question, options, **_:
                               options.index("Proceed anyway")) as asked, mock.patch.object(prompts, "section"), \
                mock.patch.object(onward, "helper_size", return_value=674_000):
            onward.step_helper_from_esphome(self.ctx(source="esphome", firmware="tasmota"))
        asked.assert_called_once()
        handover.consent_to_leave.assert_called_once()
        self.assertEqual(self.sent, [WITH_WIFI])

    def test_the_signal_is_weighed_against_the_helper_sent_as_an_esphome_update(self):
        ctx = self.ctx(source="esphome", firmware="tasmota")
        size = len(helper_protocol.with_wifi(images.chip_of(kinds.of_run(ctx.state)).bridge_app(), "x", ""))
        esphome.signal.return_value = -82
        self.started = [SimpleNamespace(name="the helper")]
        with mock.patch.object(join, "warn_if_weak_signal") as weighed:
            onward.step_helper_from_esphome(ctx)
        self.assertEqual(weighed.call_args.args[4](), join.Transfer(size, handover.esphome_ota.DEVICE_DATA_TIMEOUT,
                                       chunk=handover.esphome_ota.BLOCK))

    def test_no_update_service_means_nothing_was_written(self):
        join.wait_for.side_effect = errors.Abort("ESPHome's update service did not answer")
        with self.assertRaises(errors.NothingWritten):
            onward.step_helper_from_esphome(self.ctx(source="esphome", firmware="tasmota"))
        self.assertEqual(self.sent, [])

    def test_back_on_esphome_without_it_it_is_sent_again_then_the_run_stops(self):
        self.started = [None, SimpleNamespace(name="the helper")]
        self.assertEqual(onward.step_helper_from_esphome(self.ctx(source="esphome"))["sends"], 2)
        self.sent.clear()
        self.started = [None] * resend.SENDS
        with self.assertRaisesRegex(errors.Abort, "did not take the installer"):
            onward.step_helper_from_esphome(self.ctx(source="esphome", run="again"))
        self.assertEqual(len(self.sent), resend.SENDS)
        told = [str(c.args[0]) for c in output.tell.call_args_list]
        self.assertEqual([t for t in told if "sending the installer again" in t][-2:],
                         ["    Still on ESPHome: sending the installer again (2 of 3).",
                          "    Still on ESPHome: sending the installer again (3 of 3)."])

    def test_found_on_the_helper_already_only_its_record_is_written(self):
        # Done again after it was sent: nothing sent again, nothing asked.
        found = onward.helper_running.return_value = SimpleNamespace(name="the helper")
        ctx = self.ctx(source="esphome")
        result = onward.step_helper_from_esphome(ctx)
        self.assertEqual(result, {"layout": "first", "already": True})
        onward.first_answer.assert_called_once_with(ctx, found, tasmota_layout=False)
        self.assertEqual(self.sent, [])
        handover.consent_to_leave.assert_not_called()


class FromTasmotaTests(HelperSentTestCase):
    """L2: the helper, its Wi-Fi sector trailing it, uploaded to Tasmota's safeboot."""

    @contextlib.contextmanager
    def restarts(self, back=True):
        """The safeboot's restarts stood in for (tasmota.safeboot_taker): each
        seen, the safeboot answering again after where `back`. The restarts."""
        with mock.patch.object(tasmota, "restart_after_upload", return_value=True) as restarted, \
                mock.patch.object(tasmota, "safeboot_up", return_value=back):
            yield restarted

    def ctx(self, *, safeboot=False, table=layouts.TASMOTA_TABLE_SHA256, sector=None, uploads=(), **inputs):
        """`uploads`: what each upload raises in turn (None: taken), every
        one after them taken."""
        ctx = super().ctx(source="tasmota", firmware="esphome", **inputs)
        self.uploads = []
        outcomes = list(uploads)

        def uploaded(name, image, timeout=None):
            self.uploads.append((name, image, timeout))
            if outcomes and (outcome := outcomes.pop(0)):
                raise outcome
            return "ok"
        ctx.device = SimpleNamespace(is_safeboot=lambda: safeboot, upload_image=uploaded,
                                     sha_region=mock.Mock(return_value=table),
                                     read_region=mock.Mock(return_value=sector),
                                     command=mock.Mock(return_value={}),
                                     started_at=lambda: "#3", uptime_seconds=lambda: 300)
        return ctx

    def test_switched_to_its_safeboot_it_takes_the_helper_written_in(self):
        ctx = self.ctx()
        found = SimpleNamespace(name="the helper")
        self.started = [found]
        with mock.patch.object(join, "device_signal", return_value=-60):
            result = onward.step_helper_from_tasmota(ctx)
        tasmota.to_safeboot.assert_called_once_with(ctx)
        self.assertEqual(self.uploads, [(onward.HELPER_FILE, WITH_WIFI, resend.ANSWER_WITHIN)])
        onward.first_answer.assert_called_once_with(ctx, found, tasmota_layout=True)
        ctx.device.sha_region.assert_called_once_with(onward.plans.TABLE_ADDRESS, onward.plans.SECTOR, timeout=30)
        self.assertEqual(result, {"layout": "first", "sends": 1, "signal_dbm": -60})
        handover.consent_to_leave.assert_called_once_with(ctx, "Tasmota")

    def test_a_weak_signal_is_read_again_once_tasmota_has_rejoined(self):
        # It stays on the access point it joined, however far (issue #26).
        ctx = self.ctx()
        self.started = [SimpleNamespace(name="the helper")]
        with mock.patch.object(join, "device_signal", return_value=-89), \
                mock.patch.object(onward.tasmota, "rejoin",
                                  return_value=join.Rejoined(-61, "tasmota-rejoined")) as rejoined:
            result = onward.step_helper_from_tasmota(ctx)
        rejoined.assert_called_once_with(ctx)
        self.assertEqual(result["signal_dbm"], -61)

    def test_the_signal_is_weighed_against_the_helper_uploaded_to_tasmota_s_safeboot(self):
        ctx = self.ctx()
        self.started = [SimpleNamespace(name="the helper")]
        with mock.patch.object(join, "device_signal", return_value=-82), \
                mock.patch.object(onward.tasmota, "rejoin", return_value=join.Rejoined(-82, "tasmota-rejoined")), \
                mock.patch.object(join, "warn_if_weak_signal") as weighed:
            onward.step_helper_from_tasmota(ctx)
        self.assertEqual(weighed.call_args.args[4](), join.Transfer(len(WITH_WIFI), resend.ANSWER_WITHIN))

    def test_a_tasmota_on_another_layout_is_left_as_it_is(self):
        # Its safeboot where Tasmota's app0 is: said plainly, nothing written.
        ctx = self.ctx(table="0" * 64, sector=tasmota_table_with(safeboot_at=0x20000))
        with mock.patch.object(join, "device_signal", return_value=None), \
                self.assertRaisesRegex(errors.NothingWritten, "this layout is not supported, and nothing has been"):
            onward.step_helper_from_tasmota(ctx)
        tasmota.to_safeboot.assert_not_called()
        self.assertEqual(self.uploads, [])
        handover.consent_to_leave.assert_not_called()

    def test_a_tasmota_on_another_layout_keeping_what_a_move_relies_on_is_moved(self):
        ctx = self.ctx(table="0" * 64, sector=tasmota_table_with(spiffs_size=0x100000))
        self.started = [SimpleNamespace(name="the helper")]
        with mock.patch.object(join, "device_signal", return_value=None):
            onward.step_helper_from_tasmota(ctx)
        ctx.device.read_region.assert_called_once_with(onward.plans.TABLE_ADDRESS, onward.plans.SECTOR)
        self.assertEqual(len(self.uploads), 1)

    def test_on_its_safeboot_already_it_is_uploaded_there(self):
        # Its layout is Tasmota's: only Tasmota's layout has its safeboot.
        ctx = self.ctx(safeboot=True)
        self.started = [SimpleNamespace(name="the helper")]
        with mock.patch.object(join, "device_signal") as read:
            self.assertEqual(onward.step_helper_from_tasmota(ctx)["signal_dbm"], None)
        read.assert_not_called()   # a safeboot has no Wi-Fi status (tasmota.signal_leaving)
        ctx.device.sha_region.assert_not_called()
        self.assertEqual(len(self.uploads), 1)

    def test_found_on_the_helper_already_only_its_record_is_written(self):
        found = onward.helper_running.return_value = SimpleNamespace(name="the helper")
        ctx = self.ctx()
        self.assertEqual(onward.step_helper_from_tasmota(ctx), {"layout": "first", "already": True})
        onward.first_answer.assert_called_once_with(ctx, found, tasmota_layout=True)
        self.assertEqual(self.uploads, [])
        handover.consent_to_leave.assert_not_called()

    def test_refused_its_safeboot_is_restarted_and_it_is_sent_again(self):
        # Seen in the emulator (tasmota>esphome:L2:double-outage-30): an
        # upload cut part way left the next refused, "Not enough space";
        # that refusal clears it, and a restart of the safeboot makes sure
        # (docs/espressif-research.md).
        ctx = self.ctx(uploads=[UploadRefused("Not enough space")])
        self.started = [SimpleNamespace(name="the helper")]
        with mock.patch.object(join, "device_signal", return_value=None), \
                self.restarts() as restarted:
            self.assertEqual(onward.step_helper_from_tasmota(ctx)["sends"], 2)
        restarted.assert_called_once_with(ctx)
        self.assertEqual(len(self.uploads), 2)
        told = " ".join(str(c.args[0]) for c in output.tell.call_args_list)
        self.assertIn("refused the installer (Not enough space): restarting it and sending again (2 of 3)", told)

    def test_refused_every_time_the_run_stops_saying_what_the_device_holds(self):
        ctx = self.ctx(uploads=[UploadRefused("too big")] * resend.SENDS)
        with mock.patch.object(join, "device_signal", return_value=None), \
                self.restarts() as restarted, \
                self.assertRaisesRegex(errors.Abort, "did not take the installer, sent 3 times, refusing it the "
                                                     "last \\(too big\\)\\. The device runs Tasmota's safeboot, and "
                                                     "the Tasmota it holds may be partly"):
            onward.step_helper_from_tasmota(ctx)
        self.assertEqual(len(self.uploads), resend.SENDS)
        self.assertEqual(restarted.call_count, resend.SENDS)   # the last too, for the next run's send
        onward.started.assert_not_called()

    def sends_told(self):
        """The "(n of 3)" lines told, in turn."""
        return [str(c.args[0]) for c in output.tell.call_args_list if " of 3)" in str(c.args[0])]

    def test_cut_and_its_safeboot_answering_still_it_is_restarted_before_the_next_send(self):
        # Seen in the emulator before: a cut send, the refusal it latched,
        # then the send taken - all three sends spent on one cut. The
        # restart clears what the cut latched first.
        cut = ConnectionResetError("cut")
        ctx = self.ctx(uploads=[cut])
        self.started = [None, SimpleNamespace(name="the helper")]
        with mock.patch.object(join, "device_signal", return_value=None), \
                self.restarts() as restarted:
            self.assertEqual(onward.step_helper_from_tasmota(ctx)["sends"], 2)
        self.assertEqual(len(self.uploads), 2)
        restarted.assert_called_once_with(ctx)
        self.assertEqual(self.sends_told(), ["    Still on Tasmota's safeboot, the upload cut part way: restarting it "
                                             "and sending again (2 of 3)."])

    def test_cut_and_the_device_answering_as_nothing_it_is_restarted_and_looked_for_again(self):
        # Restart 1, or the person asked to switch it off and on where it does
        # not answer (tasmota.restart_after_upload); then found as it came back.
        ctx = self.ctx(uploads=[ConnectionResetError("cut")])
        found = SimpleNamespace(name="the helper")
        self.started = [resend.Unseen("the installer did not answer within 150s"), found]
        with mock.patch.object(join, "device_signal", return_value=None), \
                self.restarts() as restarted:
            self.assertEqual(onward.step_helper_from_tasmota(ctx)["sends"], 1)
        restarted.assert_called_once_with(ctx)
        onward.first_answer.assert_called_once_with(ctx, found, tasmota_layout=True)

    def test_answering_as_nothing_after_its_restart_too_it_is_reached_as_it_answers(self):
        # helper.reach, which asks the person to join the installer's network.
        ctx = self.ctx(uploads=[ConnectionResetError("cut")])
        self.started = [resend.Unseen("first"), resend.Unseen("again")]
        with mock.patch.object(join, "device_signal", return_value=None), self.restarts() as restarted, \
                mock.patch.object(helper, "reach", return_value="the helper") as reached:
            self.assertEqual(onward.step_helper_from_tasmota(ctx)["sends"], 1)
        restarted.assert_called_once_with(ctx)
        reached.assert_called_once_with(ctx, replace=False)
        onward.first_answer.assert_called_once_with(ctx, "the helper", tasmota_layout=True)

    def test_taken_and_answering_as_nothing_it_is_reached_unrestarted(self):
        # Its answer come, the installer was taken: reached, as before.
        ctx = self.ctx()
        self.started = [resend.Unseen("not at home")]
        with mock.patch.object(join, "device_signal", return_value=None), self.restarts() as restarted, \
                mock.patch.object(helper, "reach", return_value="the helper") as reached:
            self.assertEqual(onward.step_helper_from_tasmota(ctx)["sends"], 1)
        restarted.assert_not_called()
        reached.assert_called_once_with(ctx, replace=False)

    def test_cuts_and_refusals_without_end_stop_after_three_sends(self):
        ctx = self.ctx(uploads=[ConnectionResetError("cut"), UploadRefused("Not enough space")] * 10)
        self.started = [None] * 10
        with mock.patch.object(join, "device_signal", return_value=None), \
                self.restarts() as restarted, \
                self.assertRaisesRegex(errors.Abort, "did not take the installer, sent 3 times\\. The device"):
            onward.step_helper_from_tasmota(ctx)
        self.assertEqual(len(self.uploads), resend.SENDS)   # cut, refused, cut
        self.assertEqual(restarted.call_count, resend.SENDS)

    def test_a_send_taken_and_not_started_is_sent_again_unrestarted(self):
        # A cut, its restart, then a send whose answer came that did not
        # start it - not restarted - then a refusal: the last send,
        # restarted for the next run's.
        ctx = self.ctx(uploads=[ConnectionResetError("cut"), None, UploadRefused("too big")])
        self.started = [None, None]
        with mock.patch.object(join, "device_signal", return_value=None), \
                self.restarts() as restarted, \
                self.assertRaisesRegex(errors.Abort, "did not take the installer, sent 3 times, refusing it the last "
                                                     "\\(too big\\)"):
            onward.step_helper_from_tasmota(ctx)
        self.assertEqual(len(self.uploads), resend.SENDS)
        self.assertEqual(restarted.call_count, 2)

    def test_its_safeboot_not_back_from_the_restart_the_run_stops_saying_what_the_device_holds(self):
        ctx = self.ctx(uploads=[UploadRefused("Not enough space")])
        ctx.device.reachable = mock.Mock(return_value=False)
        with mock.patch.object(join, "device_signal", return_value=None), \
                mock.patch.object(tasmota, "safeboot_up", return_value=False), \
                mock.patch.object(tasmota.restart, "until_restarted", return_value=True), \
                self.assertRaisesRegex(resend.GaveUp, "^Tasmota's safeboot did not answer again after it was "
                                                      "restarted\. The device runs Tasmota's safeboot, and the "
                                                      "Tasmota it holds may be partly"):
            onward.step_helper_from_tasmota(ctx)
        ctx.device.command.assert_called_once_with("Restart 1", timeout=10)
        self.assertEqual(len(self.uploads), 1)
        onward.started.assert_not_called()

    def test_still_on_its_safeboot_it_is_sent_again(self):
        self.started = [None, SimpleNamespace(name="the helper")]
        with mock.patch.object(join, "device_signal", return_value=None):
            self.assertEqual(onward.step_helper_from_tasmota(self.ctx())["sends"], 2)
        self.assertEqual(len(self.uploads), 2)

    def test_never_started_the_run_stops_saying_what_the_device_holds(self):
        # Not "its page takes Tasmota back": a cut upload wrote part of app0.
        self.started = [None] * resend.SENDS
        with mock.patch.object(join, "device_signal", return_value=None), \
                self.assertRaisesRegex(errors.Abort, "did not take the installer, sent 3 times\\. The device runs "
                                                     "Tasmota's safeboot, and the Tasmota it holds may be partly"):
            onward.step_helper_from_tasmota(self.ctx())
        # told of each send again, and of none past the last
        told = [str(c.args[0]) for c in output.tell.call_args_list]
        self.assertEqual([t for t in told if "sending the installer again" in t],
                         ["    Still on Tasmota's safeboot: sending the installer again (2 of 3).",
                          "    Still on Tasmota's safeboot: sending the installer again (3 of 3)."])


class StartedTests(unittest.TestCase):
    """The look for the helper after L2's or X3's send (onward.started)."""

    def started(self, found):
        ctx = SimpleNamespace()
        with mock.patch.object(time, "sleep"), \
                mock.patch.object(resend, "looked_for", return_value=found) as looked, \
                mock.patch.object(helper, "reach", return_value="the helper") as reached:
            try:
                return onward.started(ctx, esphome.is_esphome), looked, reached
            except resend.Unseen as unseen:
                return unseen, looked, reached

    def test_found_it_is_reached(self):
        found, _, reached = self.started(True)
        self.assertEqual(found, "the helper")
        reached.assert_called_once_with(mock.ANY, replace=False)

    def test_what_it_was_sent_to_still_is_none(self):
        found, looked, reached = self.started(resend.STILL)
        self.assertIsNone(found)
        reached.assert_not_called()
        self.assertIs(looked.call_args.args[4], esphome.is_esphome)

    def test_neither_is_unseen_for_the_loop_to_restart_or_reach_its_way(self):
        # helper.reach asks the person to join its network, once the loop
        # has restarted the device where it can (resend.until_taken).
        unseen, _, reached = self.started(None)
        self.assertIsInstance(unseen, resend.Unseen)
        self.assertEqual(str(unseen), f"the installer did not answer within {onward.STARTS_WITHIN:.0f}s")
        reached.assert_not_called()

    def test_its_own_network_up_is_the_installer_looked_for_only_where_not_found_at_home(self):
        # A scan takes seconds: not made where the device answers at home.
        ctx = SimpleNamespace()
        with mock.patch.object(installer, "bridge_answers", return_value=False) as asked, \
                mock.patch.object(installer.names, "bridge_networks", return_value=("autoflash-recovery-ABCD",)), \
                mock.patch.object(installer.prompts, "find_ssid", side_effect=[None, "autoflash-recovery-ABCD"]) \
                as scanned:
            self.assertFalse(installer.bridge_up(ctx, "192.0.2.50"))
            scanned.assert_not_called()
            self.assertFalse(installer.bridge_up(ctx, None))
            self.assertTrue(installer.bridge_up(ctx, None))
        asked.assert_called_once_with("192.0.2.50")
        self.assertEqual(scanned.call_count, 2)


class TasmotaBootloaderTests(RouteTestCase):
    """An update of Tasmota brings the bootloader only where the tool's is
    newer than the device's, which Tasmota hashes (device_bootloader)."""

    def test_asked_of_tasmota_and_through_the_helper_only_where_newer(self):
        older = ("0" * 64, 0x5000)
        chip = chips.ESP32C3
        for found, through in ((older[0], True), ("1" * 64, False)):
            with self.subTest(found=found), mock.patch.dict(images.EARLIER_BOOTLOADERS, esp32c3=(older,)):
                ctx = self.ctx(device_kind="sonoff-s60", run=f"tasmota-{found[0]}")
                ctx.device = SimpleNamespace(sha_region=mock.Mock(return_value=found))
                with mock.patch.object(output, "say"):
                    self.assertEqual(onward.update_brings_bootloader(ctx, "tasmota"), through)
                ctx.device.sha_region.assert_called_once_with(chip.bootloader_at, older[1], timeout=30)
        steps = [step for step, _, _ in espressif.steps_for("tasmota", update.THROUGH_HELPER)]
        self.assertEqual(steps[1:], ["L2", "D5", "T2", "U5", "U6"])

    def test_the_bootloader_d5_wrote_is_in_this_computers_records(self):
        ctx = self.ctx(device_kind="sonoff-s60", device_mac="12:34:56:ab:cd:ef", run="written")
        ctx.state.mark("D5", "done", result={"bootloader_sha256": "2" * 64})
        other = self.ctx(device_kind="sonoff-s60", run="another")
        other.state.mark("D5", "done", result={"bootloader_sha256": "3" * 64})
        # The latest run first: one of another device's, passed over, then this one's.
        macs = {ctx.state.path.parent: "12:34:56:ab:cd:ef", other.state.path.parent: "12:34:56:ab:cd:01"}
        with mock.patch.object(onward.runs, "run_directories",
                               return_value=[ctx.state.path.parent, other.state.path.parent]), \
                mock.patch.object(onward.records, "mac_of_run", side_effect=macs.get):
            self.assertEqual(onward.written_bootloader(ctx), "2" * 64)
        ctx.state.set_input("device_mac", None)
        with mock.patch.object(onward.runs, "run_directories", side_effect=AssertionError("not looked")):
            self.assertIsNone(onward.written_bootloader(ctx))


class FirstAnswerTests(RouteTestCase):
    """The helper sent, on the layout its move expects, has the run's record
    written at once; on another, nothing more is written but the record,
    complete, as the helper hands the device back (helper.restart_into)."""

    def answer(self, info, tasmota_layout, table=None):
        found = self.found = SimpleNamespace(info=lambda: info, read=mock.Mock(return_value=table),
                                             sha256=mock.Mock(return_value="0" * 64), erase=mock.Mock(),
                                             host="192.0.2.50")
        self.last_ctx = self.ctx(run=f"answer-{tasmota_layout}-{id(info)}")
        with mock.patch.object(helper, "write_record") as recorded, \
                mock.patch.object(helper, "restart_helper") as restarted:
            try:
                result = onward.first_answer(self.last_ctx, found, tasmota_layout)
            except errors.Abort as exc:
                result = exc
        return result, recorded, restarted

    def test_from_tasmota_on_tasmotas_table_in_app0(self):
        for table in (tasmota_table_with(), tasmota_table_with(spiffs_size=0x100000)):
            with self.subTest(table=plans.sha256(table)):
                info = {"partition table sha256": plans.sha256(table),
                        "running slot": "ota_0 at 0xe0000, 0x2d0000 bytes"}
                result, recorded, restarted = self.answer(info, True, table)
                self.assertEqual(result, {"installer_at": "0xe0000", "layout": "tasmota"})
                recorded.assert_called_once_with(self.last_ctx, self.found, move=True)
                restarted.assert_not_called()

    def test_from_tasmota_on_a_layout_not_supported_it_hands_back_to_the_safeboot(self):
        # Seen in review: it aborted, and the restart it asked for was refused,
        # its boot selection naming the helper itself: left on the helper. And
        # again with app0 elsewhere than 0xE0000: only there was it handed back,
        # and the page it pointed to, for an image, had no slot to take one into.
        from tests.espressif.test_layouts import sector_of
        moved = sector_of([(label, kind, subtype, 0xD0000 if label == "app0" else offset,
                            0x2E0000 if label == "app0" else 0xC0000 if label == "safeboot" else size, flags)
                           for label, kind, subtype, offset, size, flags in helper.layouts.entries(tasmota_table_with())])
        for table, app0 in ((tasmota_table_with(safeboot_at=0x20000), 0xE0000), (moved, 0xD0000)):
            with self.subTest(app0=hex(app0)):
                info = {"partition table sha256": plans.sha256(table),
                        "running slot": f"app0 at 0x{app0:x}, 0x2d0000 bytes"}
                result, recorded, restarted = self.answer(info, True, table)
                self.assertIsInstance(result, errors.Abort)
                self.assertIn(f"this layout is not supported. {onward.HANDED_BACK}", str(result))
                self.found.erase.assert_called_once_with(layouts.TASMOTA_OTADATA, plans.OTADATA_SIZE,
                                                         plans.sha256(table))
                restarted.assert_called_once_with(self.found, "Tasmota's safeboot")
                recorded.assert_called_once_with(self.last_ctx, self.found, complete=True)

    def test_with_no_boot_selection_it_is_handed_back_all_the_same(self):
        from tests.espressif.test_layouts import sector_of
        table = sector_of([entry for entry in helper.layouts.entries(tasmota_table_with(safeboot_at=0x20000))
                           if entry[1:3] != (1, 0)])
        info = {"partition table sha256": plans.sha256(table), "running slot": "app0 at 0xe0000, 0x2d0000 bytes"}
        result, recorded, restarted = self.answer(info, True, table)
        self.assertIn(onward.HANDED_BACK, str(result))
        # As the hand-back to ESPHome says it: the restart may not happen, and
        # the page that takes Tasmota back is the safeboot's, not the installer's.
        self.assertIn("switch it off and on if it does not", onward.HANDED_BACK)
        self.assertIn("safeboot - switch it off and on if it does not - whose page", onward.HANDED_BACK)
        self.assertNotIn("an image", str(result))
        self.found.erase.assert_not_called()
        restarted.assert_called_once_with(self.found, "Tasmota's safeboot")

    def test_with_a_slot_beside_it_its_page_takes_tasmota_there(self):
        from tests.espressif.test_layouts import sector_of
        # Its safeboot elsewhere too: no layout a move goes from.
        rows = [entry for entry in helper.layouts.entries(tasmota_table_with(safeboot_at=0x20000))
                if entry[0] != "spiffs"]
        table = sector_of([*[(label, kind, subtype, offset, 0x150000 if label == "app0" else size, flags)
                             for label, kind, subtype, offset, size, flags in rows],
                           ("app1", 0, 0x11, 0x230000, 0x1D0000, 0)])
        info = {"partition table sha256": plans.sha256(table), "running slot": "app0 at 0xe0000, 0x150000 bytes"}
        result, recorded, restarted = self.answer(info, True, table)
        self.assertIn(onward.ITS_PAGE_TAKES_TASMOTA, str(result))
        self.found.erase.assert_not_called()
        restarted.assert_not_called()
        recorded.assert_not_called()

    def test_from_esphome_on_the_kinds_layout_beside_it(self):
        layout = layouts.SONOFF_DUAL_OTA
        info = {"partition table sha256": layout.table_sha256, "running slot": "ota_0 at 0x20000, 0x1f0000 bytes"}
        result, recorded, _ = self.answer(info, False)
        self.assertEqual(result, {"installer_at": "0x20000", "layout": layout.key})
        recorded.assert_called_once_with(self.last_ctx, self.found, move=True)

    def test_on_another_layout_it_hands_the_device_back_and_writes_nothing(self):
        info = {"partition table sha256": "0" * 64, "running slot": "ota_0 at 0x10000, 0x1c0000 bytes"}
        result, recorded, restarted = self.answer(info, False)
        self.assertIsInstance(result, errors.Abort)
        self.assertIn("not laid out as this tool expects", str(result))
        recorded.assert_called_once_with(self.last_ctx, self.found, complete=True)
        restarted.assert_called_once_with(self.found, "ESPHome")

    def test_the_helper_is_told_by_the_published_files_sha256(self):
        published = chips.ESP32C3.bridge_app()
        info = {"own image": "0x20000 to 0xb0000"}
        found = SimpleNamespace(info=lambda: info, sha256=mock.Mock(return_value=plans.sha256(published)))
        ctx = self.ctx(run="published", device_kind="sonoff-s60")
        self.assertTrue(onward.published_helper(ctx, found))
        found.sha256.assert_called_once_with(0x20000, len(published))
        found.sha256.return_value = "0" * 64
        self.assertFalse(onward.published_helper(ctx, found))


class ESPHomeUpdateTests(RouteTestCase):
    """This tool's ESPHome, an earlier release, is offered this one as an
    update; any other ESPHome is not."""

    def settle(self, info, *, given=None, answer=0, run="run", **inputs):
        ctx = self.ctx(given=given, run=run, device_kind="sonoff-s60", **inputs)
        with mock.patch.object(routes.source, "find_current_firmware", return_value="esphome"), \
                mock.patch.object(esphome, "api_device_info", return_value=info), \
                mock.patch.object(espressif, "published_version", return_value="1.6.0"), \
                mock.patch.object(routes, "sonoff_backup_exists", return_value=True), \
                mock.patch.object(prompts, "ask_choice", return_value=answer) as asked:
            route = routes.settle_route(ctx)
        self.addCleanup(routes.apply_target, "tasmota", "sonoff")
        return ctx, route, (asked.call_args.args[1] if asked.called else None)

    @staticmethod
    def ours(release="1.4.0", **changed):
        return {"name": "esphome-abcdef", "esphome_version": "2026.10.0", "project_name": "liberator.sonoff-s60",
                "project_version": release, "built": images.PINS["sonoff-s60"]["esphome"]["built"], "encrypted": False, **changed}

    def test_an_earlier_release_is_offered_the_update(self):
        ctx, route, offered = self.settle(self.ours(), answer=1)
        self.assertEqual(offered, ["Tasmota", "ESPHome, update to 1.6.0",
                                   "Sonoff (eWeLink)"])
        self.assertEqual(route, ("esphome", "outdated"))
        self.assertEqual([step for step, _, _ in routes.steps_of(ctx.state)], ["A0", "A3", "A5", "U1", "U2"])
        self.assertEqual(update.versions(ctx), ("1.4.0", "1.6.0"))

    def test_an_update_brings_the_bootloader_only_where_the_tools_is_newer(self):
        # Through the helper then, as a move sends it, which alone writes one;
        # else on ESPHome's own updater. One bootloader published so far: none
        # older, nothing asked.
        older = ("0" * 64, 0x5000)
        for earlier, written, through in (((), older[0], False), ((older,), older[0], True),
                                          ((older,), None, False), ((older,), "1" * 64, False)):
            with self.subTest(earlier=bool(earlier), written=written), \
                    mock.patch.dict(images.EARLIER_BOOTLOADERS, esp32c3=earlier), \
                    mock.patch.object(onward, "written_bootloader", return_value=written) as asked:
                ctx, route, _ = self.settle(self.ours(), answer=1, run=f"boot-{bool(earlier)}-{written}")
                steps = [step for step, _, _ in routes.steps_of(ctx.state)]
                self.assertEqual(steps[steps.index("A5") + 1:], ["X3", "D5", "I1", "U2"] if through else ["U1", "U2"])
                self.assertEqual(asked.called, bool(earlier))

    def test_one_named_as_before_2_4_0_is_offered_it_too(self):
        # The images published before 3.0.0 call themselves adamsthws.sonoff-s60.
        _, route, offered = self.settle(self.ours(project_name="adamsthws.sonoff-s60"), answer=1)
        self.assertEqual(route, ("esphome", "outdated"))
        self.assertIn("ESPHome, update to 1.6.0", offered)

    def test_asked_for_on_the_command_line_it_is_updated_unasked(self):
        _, route, offered = self.settle(self.ours(), given="esphome")
        self.assertEqual((route, offered), (("esphome", "outdated"), None))

    def test_leaving_it_is_leaving_any_esphome(self):
        ctx, route, _ = self.settle(self.ours(), answer=0)
        self.assertEqual(route, ("tasmota", "esphome"))
        self.assertEqual(routes.steps_of(ctx.state), routes.steps_for("tasmota", "esphome"))

    def test_any_other_esphome_is_not_offered_it(self):
        for why, info in (("this release", self.ours("1.6.0")), ("a later one", self.ours("1.10.0")),
                          ("another project", self.ours(project_name="someone.else")),
                          ("another kind's", self.ours(project_name="liberator.sonoff-s61")),
                          ("another kind's, named as before 3.0.0", self.ours(project_name="adamsthws.sonoff-s61")),
                          ("adopted, its API given a key", self.ours(encrypted=True)),
                          ("adopted without a key: not a build published",
                           self.ours(built="2026-11-04 21:19:12 +0000")),
                          ("not one of our releases", self.ours("dev")), ("not saying", None)):
            with self.subTest(why):
                with self.assertRaisesRegex(routes.NothingToDo, "already runs ESPHome"):
                    self.settle(info, given="esphome", run=why)

    def test_not_with_an_esphome_built_by_hand(self):
        ctx = self.ctx(given="esphome", device_kind="sonoff-s60")
        ctx.esphome_firmware = Path("own.bin")
        with mock.patch.object(esphome, "api_device_info", return_value=self.ours()):
            self.assertFalse(update.outdated(ctx, "esphome", "1.6.0"))

    def test_status_says_an_update_is_available_and_records_nothing(self):
        ctx = self.ctx(device_kind="sonoff-s60", firmware="esphome", source="sonoff")
        with mock.patch.object(esphome, "api_device_info", return_value=self.ours()), \
                mock.patch.object(espressif, "published_version", return_value="1.6.0"):
            self.assertEqual(routes.update_available(ctx),
                             "ESPHome 1.4.0 is on the device, and 1.6.0 is available: run the tool again")
        self.assertIsNone(ctx.state.input("update_from"))

    def test_status_shows_it_with_the_run(self):
        ctx = self.ctx(device_kind="sonoff-s60", firmware="esphome", source="sonoff")
        ctx.run, ctx.manifest_path = "12:34:56:ab:cd:ef", "manifest.json"
        with mock.patch.object(routes, "update_available", return_value="1.6.0 is available"), \
                contextlib.redirect_stdout(io.StringIO()) as shown:
            self.assertEqual(cli.cmd_status(ctx), 0)
        self.assertIn("Update:    1.6.0 is available", shown.getvalue())

    def test_status_says_nothing_where_there_is_no_update_to_offer(self):
        for why, firmware, info in (("this release", "esphome", self.ours("1.6.0")),
                                    ("adopted", "esphome", self.ours(encrypted=True)),
                                    ("not answering", "esphome", None),
                                    ("no firmware chosen", None, self.ours()),
                                    ("back on Sonoff's", "sonoff", self.ours())):
            with self.subTest(why):
                ctx = self.ctx(run=why, device_kind="sonoff-s60", firmware=firmware, source="sonoff")
                with mock.patch.object(esphome, "api_device_info", return_value=info), \
                        mock.patch.object(espressif, "published_version", return_value="1.6.0"):
                    self.assertIsNone(routes.update_available(ctx))

    def test_status_survives_a_device_that_fails_when_asked(self):
        ctx = self.ctx(device_kind="sonoff-s60", firmware="esphome", source="sonoff")
        with mock.patch.object(esphome, "api_device_info", side_effect=OSError("no route")), \
                mock.patch.object(espressif, "published_version", return_value="1.6.0"):
            self.assertIsNone(routes.update_available(ctx))

    OWN = "2026-11-04 21:19:12 +0000"

    def replacing(self, info, *, word=True, **inputs):
        ctx = self.ctx(given="esphome", run=str(id(info)) + str(word), device_kind="sonoff-s60", **inputs)
        ctx.replace_own_build = True
        with mock.patch.object(routes.source, "find_current_firmware", return_value="esphome"), \
                mock.patch.object(esphome, "api_device_info", **(
                    {"side_effect": info} if isinstance(info, BaseException) else {"return_value": info})), \
                mock.patch.object(espressif, "published_version", return_value="1.6.0"), \
                mock.patch.object(routes, "sonoff_backup_exists", return_value=True), \
                mock.patch.object(prompts, "warning_box") as warned, \
                mock.patch.object(prompts, "require_word", **(
                    {"return_value": True} if word else {"side_effect": prompts.Declined("q")})):
            self.addCleanup(routes.apply_target, "tasmota", "sonoff")
            return ctx, routes.settle_route(ctx), warned

    def test_replacing_an_own_build_without_a_key_of_the_same_version(self):
        ctx, route, warned = self.replacing(self.ours("1.6.0", built=self.OWN))
        self.assertEqual(route, ("esphome", "outdated"))
        self.assertEqual(update.versions(ctx), (update.OWN_BUILD, "1.6.0"))
        self.assertEqual([step for step, _, _ in routes.steps_of(ctx.state)], ["A0", "A3", "A5", "U1", "U2"])
        said = " ".join(warned.call_args.args[1])
        self.assertIn("Your config changes and API encryption key are lost", said)
        self.assertIn("A renamed relay reverts", said)

    def test_replacing_an_own_build_with_a_key_given(self):
        ctx, route, _ = self.replacing(self.ours("1.6.0", built=self.OWN, encrypted=True))
        self.assertEqual(route, ("esphome", "outdated"))

    def test_with_no_key_to_give_nothing_is_replaced(self):
        with mock.patch.object(unlock, "ask_esphome_key", return_value=False):
            with self.assertRaisesRegex(errors.Abort, "API encryption key, and none was given"):
                self.replacing(esphome.ApiLocked())
            with self.assertRaisesRegex(errors.Abort, "API encryption key, and the one given is not it"):
                self.replacing(esphome.ApiLocked(wrong=True))

    def test_a_key_given_and_refused_again_says_so_here_not_as_the_updates(self):
        # The key typed, the device refuses it all the same: this option's
        # need, said - never an ApiLocked left to be asked for as the update's key.
        with mock.patch.object(unlock, "ask_esphome_key", return_value=True) as asked:
            with self.assertRaisesRegex(errors.Abort, "needs the device's API encryption key") as stopped:
                self.replacing(esphome.ApiLocked(host="192.0.2.50"))   # before and after the key alike
        self.assertNotIsInstance(stopped.exception, errors.Locked)
        asked.assert_called_once()
        self.assertEqual(asked.call_args.kwargs, {"wifi": True})

    def test_not_agreeing_stops_before_anything_is_recorded(self):
        with self.assertRaises(prompts.Declined):
            self.replacing(self.ours("1.6.0", built=self.OWN), word=False)

    def test_another_projects_esphome_is_never_replaced(self):
        for info in (self.ours(project_name="someone.else"), self.ours(project_name="liberator.sonoff-s61"),
                     self.ours(project_name="adamsthws.sonoff-s61"), None):
            with self.subTest(info=info), self.assertRaisesRegex(errors.Abort, "only replaces this project's"):
                self.replacing(info)

    def test_a_published_build_has_nothing_to_replace(self):
        with self.assertRaisesRegex(routes.NothingToDo, "nothing to convert\\.$"):
            self.replacing(self.ours("1.6.0"))

    def test_a_published_earlier_release_is_just_updated(self):
        ctx, route, warned = self.replacing(self.ours())
        self.assertEqual(update.versions(ctx), ("1.4.0", "1.6.0"))
        warned.assert_not_called()

    def test_any_other_firmware_is_not_replaced(self):
        ctx = self.ctx(given="esphome", device_kind="sonoff-s60")
        with self.assertRaisesRegex(errors.Abort, "does not answer as that: it runs Tasmota"):
            update.replace_own_build(ctx, "tasmota", "16.0.0")

    def test_the_update_is_only_done_once_the_published_build_answers(self):
        # Often the same version: an own build that kept running, or a device that
        # went back to it, must not pass for the release sent.
        ctx = self.ctx(device_kind="sonoff-s60", firmware="esphome", replaced_build=self.OWN)
        with mock.patch.object(esphome, "api_device_info", return_value=self.ours("1.6.0", built=self.OWN)):
            self.assertEqual(update.esphome_release(ctx), update.OWN_BUILD)
        with mock.patch.object(esphome, "api_device_info", return_value=self.ours("1.6.0")):
            self.assertEqual(update.esphome_release(ctx), "1.6.0")

    def test_a_refused_update_points_to_the_option_for_an_own_build_alone(self):
        for info, says in ((self.ours("1.6.0", built=self.OWN), True), (self.ours("1.6.0"), False),
                           (esphome.ApiLocked(), True), (None, False)):
            ctx = self.ctx(given="esphome", run=f"hint{id(info)}", device_kind="sonoff-s60")
            with self.subTest(info=info), mock.patch.object(esphome, "api_device_info", **(
                    {"side_effect": info} if isinstance(info, BaseException) else {"return_value": info})):
                with self.assertRaises(routes.NothingToDo) as stopped:
                    routes.nothing_to_convert(ctx, "esphome")
                self.assertEqual("--replace-own-build" in str(stopped.exception), says)

    def test_a_build_published_for_an_earlier_release_is_offered_it(self):
        ctx, route, _ = self.settle(self.ours(built=images.PINS["sonoff-s60"]["esphome"]["earlier_builds"][0]), answer=1)
        self.assertEqual(route, ("esphome", "outdated"))

    def test_published_builds_are_each_kinds_own(self):
        s60, s61 = (update.published_builds(kinds.by_key(key)) for key in ("sonoff-s60", "sonoff-s61"))
        self.assertIn(images.PINS["sonoff-s60"]["esphome"]["built"], s60)
        self.assertIn(images.FIRMWARE["beken"]["sonoff-s61"]["esphome"]["built"], s61)
        self.assertEqual(s60 & s61, set())

    def test_releases_are_compared_as_numbers(self):
        self.assertTrue(update.older("1.9.0", "1.10.0"))
        self.assertFalse(update.older("1.10.0", "1.9.0"))
        self.assertFalse(update.older("1.6.0", "1.6.0"))
        self.assertFalse(update.older("", "1.6.0"))

    def test_openbekens_builds_of_a_release_are_compared_too(self):
        self.assertTrue(update.older("1.1.0", "1.18.320-1"))
        self.assertTrue(update.older("1.18.320-1", "1.18.320-2"))
        self.assertTrue(update.older("1.18.320-2", "1.18.321-1"))
        self.assertFalse(update.older("1.18.320-2", "1.18.320-2"))
        self.assertFalse(update.older("16.0.0(release-tasmota32)", "16.0.0"))

    def check(self, versions, confirm=0.0, wait=60.0, firmware="esphome", releases=("1.4.0", "1.6.0")):
        """`versions`: what the device answers, in turn; the last, from then on.
        Time passes only as the run sleeps."""
        ctx = self.ctx(source="outdated", firmware=firmware, update_from=releases[0], update_to=releases[1],
                       device_kind="sonoff-s60")
        clock = [0.0]
        self.clock = 0.0
        said = list(versions)

        def version():
            return said.pop(0) if len(said) > 1 else said[0]

        def answer(*a, **k):
            found = version()
            return self.ours(found) if found else None

        def sleep(seconds):
            clock[0] += seconds
            self.clock = clock[0]
        with mock.patch.object(esphome, "api_device_info", side_effect=answer), \
                mock.patch.dict(update.RELEASE, {"tasmota": lambda _ctx: version()}), \
                mock.patch.object(time, "sleep", side_effect=sleep), \
                mock.patch.object(time, "monotonic", side_effect=lambda: clock[0]):
            return update.wait_for_update(ctx, wait=wait, confirm=confirm)

    def test_the_check_waits_for_the_new_release(self):
        # Its old release still answering until it restarts.
        result = self.check(["1.4.0", "1.4.0", None, "1.6.0"])
        self.assertEqual((result["from"], result["to"]), ("1.4.0", "1.6.0"))

    def test_one_back_on_its_old_release_once_gone_stops_at_once(self):
        # As after an ESPHome rollback: the new release never answered.
        with self.assertRaisesRegex(errors.Abort, "went back to ESPHome 1.4.0"):
            self.check(["1.4.0", None, None, "1.4.0"], wait=180.0)
        self.assertLess(self.clock, 30.0, "not the whole wait")

    def test_one_answer_lost_before_it_restarts_is_not_gone(self):
        # Its old release answering either side of one look it missed: it has
        # not restarted yet, so that is no update taken back.
        result = self.check(["1.4.0", None, "1.4.0", "1.4.0", None, None, "1.6.0"], wait=180.0)
        self.assertEqual(result["to"], "1.6.0")

    def test_tasmota_answering_its_old_release_as_it_fetches_is_waited_for(self):
        # It fetches its update itself: busy, it may not answer, then answers as it was.
        result = self.check(["16.0.0", None, "16.0.0", "16.0.0", "16.1.0"], firmware="tasmota",
                            releases=("16.0.0", "16.1.0"))
        self.assertEqual(result["to"], "16.1.0")

    def test_one_gone_back_to_its_old_release_is_not_done(self):
        # The S60's ESPHome takes an update back if it restarts before confirming it.
        with self.assertRaisesRegex(errors.Abort, "went back to ESPHome 1.4.0"):
            self.check(["1.6.0", "1.6.0", "1.4.0"], confirm=70.0)
        self.assertEqual(self.check(["1.6.0"], confirm=70.0)["to"], "1.6.0")

    def test_one_not_answering_during_its_minute_is_not_taken_to_have_kept_it(self):
        # Only a device seen to run the new release a whole minute on end has kept it.
        with self.assertRaisesRegex(errors.Abort, "was not seen running for a minute"):
            self.check(["1.6.0"] * 6 + [None], confirm=60.0)

    def test_the_minute_starts_again_once_a_device_that_stopped_answering_is_back(self):
        # update>esphome:U2:deviceoff-180: switched off 24 s into the minute, back
        # three minutes later; said done before, unseen.
        answers = ["1.6.0"] * 5 + [None] * 38 + ["1.6.0"]
        with mock.patch.object(output, "say") as said:
            self.assertEqual(self.check(answers, confirm=60.0, wait=180.0)["to"], "1.6.0")   # U2's own wait
        self.assertTrue(any("stopped answering" in c.args[0] for c in said.call_args_list))

    def test_one_that_keeps_restarting_is_not_waited_on_for_ever(self):
        with self.assertRaisesRegex(errors.Abort, "was not seen running for a minute"):
            self.check(["1.6.0"] + ["1.6.0", None] * 200, confirm=60.0)

    def test_a_send_cut_off_is_judged_by_the_release_it_runs(self):
        ctx = self.ctx(source="outdated", firmware="esphome", update_from="1.4.0", update_to="1.6.0",
                       device_kind="sonoff-s60")
        for version, finished in (("1.6.0", True), ("1.4.0", False), (None, None)):
            with mock.patch.object(esphome, "api_device_info", return_value=self.ours(version) if version else None):
                self.assertIs(evidence.ATTEMPTED_EVIDENCE["U1"](ctx)[0], finished, version)
                self.assertIs(espressif.STEP_VERIFIERS["U1"](ctx)[0], finished is not False, version)

    def test_its_report_says_it_was_updated(self):
        for running, firmware, result in (("outdated", "esphome", "Updated"), ("esphome", "tasmota", "Converted")):
            ctx = self.ctx(source=running, firmware=firmware, run=running)
            with mock.patch.object(report, "check_esphome_hardware", return_value={}), \
                    mock.patch.object(report, "check_hardware", return_value={}), \
                    mock.patch.object(report, "offer_report") as offered:
                report.invite_report(ctx, 60.0, False)
            self.assertEqual(report.answer(dict(offered.call_args.args[1])["Result"]), result, running)

    def test_the_wifi_is_read_from_esphome_not_tasmota(self):
        ctx = self.ctx(source="outdated", firmware="esphome")
        self.assertFalse(runs.device_runs_tasmota(ctx.state))


if __name__ == "__main__":
    unittest.main()
