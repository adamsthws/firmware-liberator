"""From one converted firmware to the next: each fetched or sent as an update
of the firmware's own kind, and an earlier release of OpenBeken updated."""
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests.autoflash.test_openbeken import FakeOpenBeken
from tests.autoflash.routes.beken.test_beken import a_context
from tools.autoflash import errors, esphome_ota, failures, handover, openbeken, output, report, routes, state, unlock
from tools.autoflash.routes import beken, update
from tools.autoflash.routes.beken import images, onward
from tools.beken import uf2
from tools.ewelink import ota_push


class OnwardTests(unittest.TestCase):
    def setUp(self):
        self.server = FakeOpenBeken()
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        for patch in (mock.patch.object(onward.firewall, "choose_port", return_value=8088),
                      mock.patch.object(onward.firewall, "ensure_firewall"),
                      mock.patch.object(onward.output, "say"), mock.patch.object(onward.output, "progress"),
                      mock.patch.object(onward.output, "progress_clear")):
            patch.start()
            self.addCleanup(patch.stop)

    def served(self, ctx, step, fetched):
        """Run `step` with the firmware server stood in for: what the device was told to fetch."""
        class Server:
            def __init__(self, address, image, device_ip, say=print, names=("user1.bin", "user2.bin"), live=None):
                self.image = image
                fetched["image"] = image
                fetched["names"] = names
                fetched["live"] = live

            def serve_forever(self):
                pass

            def unique_bytes_served(self):
                return len(self.image)

            def shutdown(self):
                pass

            def server_close(self):
                pass

        with mock.patch.object(ota_push, "FirmwareServer", Server):
            return step(ctx)

    def test_every_direction_checks_the_wifi_signal_before_the_go_ahead(self):
        # OpenBeken's as Tasmota gives it, ESPHome's from its sensor: a weak one asked about first,
        # weighed against what follows - OpenBeken's fetch, or an update sent to ESPHome.
        order = []
        with tempfile.TemporaryDirectory() as tmp:
            ctx = a_context(tmp, device_ip="192.0.2.50", firmware="esphome", source="openbeken")
            ctx.device = SimpleNamespace(wifi_status=lambda: {"Signal": -85})
            with mock.patch.object(onward.join, "warn_if_weak_signal",
                                   side_effect=lambda ctx, signal, then, firmware, transfer: order.append(
                                       ("weak?", signal, firmware, transfer().timeout))), \
                    mock.patch.object(onward.handover, "consent_to_leave",
                                      side_effect=lambda ctx, what: order.append(("go-ahead", what))), \
                    mock.patch.object(onward, "serve_to_device", return_value=1.0), \
                    mock.patch.object(onward.openbeken, "info", return_value=None), \
                    mock.patch.object(onward.join.output, "say"):
                self.assertEqual(onward.step_openbeken_to_esphome(ctx)["signal_dbm"], -85)
                with mock.patch.object(onward.join.esphome, "signal", return_value=-70), \
                        mock.patch.object(onward.handover, "send_as_esphome_update", return_value=1.0):
                    self.assertEqual(onward.step_esphome_to_openbeken(ctx)["signal_dbm"], -70)
        self.assertEqual(order, [("weak?", -85, "openbeken", onward.FETCH_WAIT), ("go-ahead", "OpenBeken"),
                                 ("weak?", -70, "esphome", esphome_ota.DEVICE_DATA_TIMEOUT), ("go-ahead", "ESPHome")])

    def weighed(self, step, source, kept=None):
        """`step` run to its weak signal's question, which stops it: the
        Transfer it weighed the signal against, and whether it fetched
        Sonoff's firmware first (stock_rbl_given_backup). `kept`, the device's own backup
        on this computer (backup_copy)."""
        transfers = []

        def stop(ctx, signal, then, firmware, transfer):
            transfers.append(transfer())
            raise errors.Abort("stopped for a weak Wi-Fi signal; nothing was written")
        with tempfile.TemporaryDirectory() as tmp:
            ctx = a_context(tmp, firmware="sonoff", source=source)
            with mock.patch.object(onward.join, "warn_if_weak_signal", side_effect=stop), \
                    mock.patch.object(onward.join, "esphome_device_signal", return_value=-99), \
                    mock.patch.object(images, "backup_copy", return_value=kept), \
                    mock.patch.object(images, "stock_rbl_given_backup", side_effect=AssertionError("fetched")) as fetched, \
                    mock.patch.object(handover, "consent_to_leave", side_effect=AssertionError("asked to go")), \
                    mock.patch.object(onward.join.output, "say"), \
                    self.assertRaisesRegex(errors.Abort, "weak Wi-Fi signal"):
                step(ctx)
        fetched.assert_not_called()
        (transfer,) = transfers
        return transfer

    def test_a_stop_at_the_weak_signal_going_back_never_signs_in_or_downloads(self):
        # Sonoff's firmware may come from eWeLink or the public copy, each a
        # download: weighed by its known size, fetched only once gone on with.
        for step, source in ((onward.step_openbeken_to_sonoff, "openbeken"),
                             (onward.step_esphome_to_sonoff, "esphome")):
            with self.subTest(step.__name__):
                self.weighed(step, source)

    def test_o2_weighs_openbeken_s_fetch_of_sonoff_s_firmware(self):
        self.assertEqual(self.weighed(onward.step_openbeken_to_sonoff, "openbeken"),
                         onward.join.Transfer(images.STOCK_SIZES["sonoff-s61"], onward.FETCH_WAIT))
        # The device's own backup here, its own size: what is sent.
        kept = (b"x" * 600_000, "1.0.2", images.layouts.of("beken-4m"))
        self.assertEqual(self.weighed(onward.step_openbeken_to_sonoff, "openbeken", kept),
                         onward.join.Transfer(600_000, onward.FETCH_WAIT))

    def test_e2_weighs_the_uf2_sent_to_esphome(self):
        # Its whole size, guarded block by block by ESPHome's stall limit.
        self.assertEqual(self.weighed(onward.step_esphome_to_sonoff, "esphome"),
                         onward.join.Transfer(uf2.length(images.STOCK_SIZES["sonoff-s61"]),
                                              esphome_ota.DEVICE_DATA_TIMEOUT, chunk=esphome_ota.BLOCK))

    def test_e1_and_e2_ask_only_where_almost_nothing_gets_through(self):
        # ESPHome gives an update up only after a silence, never for its
        # length: a weak reading conversions finished at goes on unasked,
        # however big the UF2; one where nothing is expected is asked about.
        for step in (onward.step_esphome_to_openbeken, onward.step_esphome_to_sonoff):
            transfer = self.weighed(step, "esphome")
            with self.subTest(step.__name__):
                self.assertGreater(transfer.size, esphome_ota.BLOCK)
                for signal in (-82, -90, -96, -99):
                    self.assertFalse(onward.join.too_weak(signal, transfer), signal)
                self.assertTrue(onward.join.too_weak(-100, transfer))

    def test_going_back_fetches_sonoff_s_firmware_after_the_signal_and_before_the_go_ahead(self):
        # The question needs only its size; a fetch that fails (eWeLink's
        # sign-in, the public copy's download) stops the run before the
        # person is asked to go on, and their go-ahead is followed by the send.
        # The device's own backup is read once, for its size and to send it.
        kept = (b"x" * 600_000, "1.0.2", images.layouts.of("beken-4m"))
        for step, source in ((onward.step_openbeken_to_sonoff, "openbeken"),
                             (onward.step_esphome_to_sonoff, "esphome")):
            order = []

            def note(*args, **kwargs):
                order.append("weak?")
                return -60

            def fetch(*args):
                order.append("fetch")
                return real_stock_rbl(*args)
            real_stock_rbl = images.stock_rbl_given_backup
            with self.subTest(step.__name__), tempfile.TemporaryDirectory() as tmp:
                ctx = a_context(tmp, firmware="sonoff", source=source)
                with mock.patch.object(images, "backup_copy", side_effect=lambda mac: order.append("backup") or kept), \
                        mock.patch.object(onward.join, "device_signal", return_value=-60), \
                        mock.patch.object(onward.join, "esphome_device_signal", return_value=-60), \
                        mock.patch.object(onward.join, "note_signal", side_effect=note), \
                        mock.patch.object(images, "stock_rbl_given_backup", side_effect=fetch), \
                        mock.patch.object(handover, "consent_to_leave", side_effect=lambda *args: order.append("go")), \
                        mock.patch.object(onward, "serve_to_device",
                                          side_effect=lambda *args, **kwargs: order.append("send") or 1.0), \
                        mock.patch.object(handover, "send_as_esphome_update",
                                          side_effect=lambda *args: order.append("send") or 1.0):
                    step(ctx)
                self.assertEqual(order, ["backup", "weak?", "fetch", "go", "send"])

    def test_openbeken_fetches_esphome_by_url(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = a_context(tmp, device_ip=self.server.host, firmware="esphome", source="openbeken")
            fetched = {}
            result = self.served(ctx, onward.step_openbeken_to_esphome, fetched)
            image, version = images.image(ctx, "esphome")
            self.assertEqual(fetched["image"], image)
            self.assertEqual(result["version"], version)
            self.assertEqual(self.server.commands, ["ota_http http://192.0.2.2:8088/firmware.rbl"])
            # Served under the name the device is sent to fetch (it was once 404).
            self.assertIn("firmware.rbl", fetched["names"])
            # Its progress logged, never drawn over the stage line.
            self.assertIs(fetched["live"], False)

    def test_an_openbeken_that_asks_for_nothing_is_restarted_and_asked_again(self):
        # Its last download cut off - this computer stopped mid-way - OpenBeken
        # refuses another until it restarts (seen in the fault suite).
        asked = []

        class Server:
            def __init__(self, address, image, device_ip, say=print, names=(), live=None):
                self.image = image

            def serve_forever(self):
                pass

            def unique_bytes_served(self):
                return len(self.image) if len(asked) > 1 else 0

            def shutdown(self):
                pass

            def server_close(self):
                pass

        restarts = []
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(ota_push, "FirmwareServer", Server), \
                mock.patch.object(onward, "FIRST_BYTE_WAIT", 0.0), mock.patch.object(onward.time, "sleep"):
            ctx = a_context(tmp, device_ip=self.server.host, firmware="esphome", source="openbeken")
            onward.serve_to_device(ctx, b"image", "ESPHome", asked.append,
                                 unstick=lambda: restarts.append(1) or True)
        self.assertEqual((len(asked), len(restarts)), (2, 1))

    def test_openbeken_fetches_sonoffs_firmware_through_the_modules_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = a_context(tmp, device_ip=self.server.host, firmware="sonoff", source="openbeken")
            fetched = {}
            with mock.patch.object(images, "stock_rbl_given_backup", return_value=(b"RBL stock", "1.0.2")):
                result = self.served(ctx, onward.step_openbeken_to_sonoff, fetched)
            self.assertEqual((fetched["image"], result["version"]), (b"RBL stock", "1.0.2"))
            self.assertEqual(self.server.commands, ["AutoflashRevertToStock http://192.0.2.2:8088/firmware.rbl"])
            self.assertIn("firmware.rbl", fetched["names"])
            # An OpenBeken without the module cannot check where the image would go: refused.
            self.server.unknown.add("AutoflashRevertToStock")
            with mock.patch.object(images, "stock_rbl_given_backup", return_value=(b"RBL stock", "1.0.2")):
                with self.assertRaisesRegex(errors.Abort, "no AutoflashRevertToStock"):
                    self.served(ctx, onward.step_openbeken_to_sonoff, fetched)

    def test_esphome_is_sent_a_uf2_on_libretinys_port(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = a_context(tmp, firmware="openbeken", source="esphome")
            with mock.patch.object(handover, "send_as_esphome_update", return_value=4.0) as sent:
                result = onward.step_esphome_to_openbeken(ctx)
            image, version = images.image(ctx, "openbeken")
            data, what = sent.call_args.args[1], sent.call_args.args[2]
            self.assertEqual(uf2.image_in(data), ("download", image))
            self.assertEqual(unlock.esphome_port(ctx), 8892)   # where it is sent: LibreTiny's
            self.assertEqual((result["seconds"], result["version"]), (4.0, version))
            self.assertIn(version, what)
            with mock.patch.object(images, "stock_rbl_given_backup", return_value=(b"RBL stock", "1.0.2")), \
                    mock.patch.object(handover, "consent_to_leave") as asked, \
                    mock.patch.object(handover, "send_as_esphome_update", return_value=4.0) as sent:
                result = onward.step_esphome_to_sonoff(ctx)
            self.assertEqual(uf2.image_in(sent.call_args.args[1]), ("download", b"RBL stock"))
            asked.assert_called_once_with(ctx, "ESPHome")   # the go-ahead to leave it
            self.assertEqual((result["seconds"], result["version"]), (4.0, "1.0.2"))

    def test_an_earlier_esphome_is_sent_this_release_the_same_way(self):
        # No go-ahead: an ESPHome update, not a conversion.
        with tempfile.TemporaryDirectory() as tmp:
            ctx = a_context(tmp, firmware="esphome", source="outdated")
            with mock.patch.object(handover, "send_as_esphome_update", return_value=4.0) as sent, \
                    mock.patch.object(handover, "consent_to_leave", side_effect=AssertionError("asked")):
                result = onward.step_esphome_update(ctx)
            image, version = images.image(ctx, "esphome")
            self.assertEqual(uf2.image_in(sent.call_args.args[1]), ("download", image))
            self.assertEqual(unlock.esphome_port(ctx), 8892)   # where it is sent: LibreTiny's
            self.assertEqual(result["version"], version)

    def test_the_go_ahead_comes_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = a_context(tmp, firmware="esphome", source="openbeken")
            ctx.consented = False
            with mock.patch.object(handover.prompts, "warning_box"), \
                    mock.patch.object(handover.prompts, "require_word", side_effect=handover.prompts.Declined("q")):
                with self.assertRaises(handover.prompts.Declined):
                    onward.step_openbeken_to_esphome(ctx)
            self.assertEqual(self.server.commands, [])


class ServeToDeviceTests(unittest.TestCase):
    """The image served to the device: how long it is given to ask for it, to
    fetch it, and when it is restarted to ask again."""

    def serve(self, served, *, unstick=True, redoing=False, refusals=0):
        """serve_to_device with the device having fetched `served` bytes at
        each look (the last for every look after), on a clock moved on only by
        its pauses: what it returned, and when it asked the device to fetch."""
        served = list(served)
        self.clock = 1000.0   # not from 0: times are measured from the start
        self.closed = []
        self.fetches = []
        test = self

        class Server:
            def __init__(self, address, image, device_ip, say=print, names=(), live=None):
                pass

            def serve_forever(self):
                pass

            def unique_bytes_served(self):
                return served.pop(0) if len(served) > 1 else served[0]

            def shutdown(self):
                test.closed.append("shutdown")

            def server_close(self):
                test.closed.append("close")

        self.pauses = []

        def sleep(seconds):
            self.pauses.append(seconds)
            self.clock += seconds

        def monotonic():
            self.clock += 0.001   # a step on each look too, so no loop can spin for ever
            return self.clock

        self.unstick = mock.Mock(side_effect=[unstick, AssertionError("restarted a second time")])
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(ota_push, "FirmwareServer", Server), \
                mock.patch.object(onward.firewall, "choose_port", return_value=8088), \
                mock.patch.object(onward.firewall, "ensure_firewall") as self.opened, \
                mock.patch.object(onward.output, "say"), mock.patch.object(onward.output, "progress"), \
                mock.patch.object(onward.output, "progress_clear"), \
                mock.patch.object(onward.output, "working", wraps=onward.output.working) as self.working, \
                mock.patch.object(onward.time, "monotonic", side_effect=monotonic), \
                mock.patch.object(onward.time, "sleep", side_effect=sleep):
            ctx = a_context(tmp, device_ip="192.0.2.50", firmware="esphome", source="openbeken")
            ctx.running_step, ctx.redoing_interrupted = "O1", {"O1"} if redoing else set()
            refused = [refusals]

            def fetch(url):
                self.fetches.append(self.clock)
                if refused[0]:
                    refused[0] -= 1
                    raise onward.openbeken.CommandError("ota_http: Command found but returned error")
            return onward.serve_to_device(ctx, b"image", "ESPHome", fetch, unstick=self.unstick)

    def test_redoing_an_interrupted_fetch_restarts_openbeken_first(self):
        # The fetch the run before began may still be waiting inside it.
        self.serve([5], redoing=True)
        self.unstick.assert_called_once()
        self.assertEqual(len(self.fetches), 1)
        # Explained under the stage's line while it lasts, as a busy Tasmota's wait is.
        self.assertIn("a fetch asked for before", self.working.call_args.args[0])
        self.assertEqual(self.working.call_args.kwargs, {"wait": "fetch-under-way"})

    def test_a_fetch_openbeken_would_not_start_restarts_it_and_asks_again(self):
        self.serve([5], refusals=1)
        self.unstick.assert_called_once()
        self.assertEqual(len(self.fetches), 2)
        with self.assertRaises(errors.NothingWritten):
            self.serve([5], refusals=1, unstick=False)

    def test_it_is_served_through_the_firewall_and_the_server_closed_after(self):
        self.serve([5])
        self.opened.assert_called_once()
        self.assertEqual(self.closed, ["shutdown", "close"])

    def test_the_time_the_device_took_is_what_is_returned(self):
        # A device that asks within FIRST_BYTE_WAIT is not restarted.
        self.assertEqual(self.serve([0] * 5 + [5]), 10.0)
        self.unstick.assert_not_called()

    def test_what_the_device_fetched_is_looked_at_as_often_as_the_fault_suites_count_on(self):
        # A share is told at the next look: a fault suite counts data as
        # moved after a moment only from a share told later than this past
        # it (fault_points.moving_again), so the two are one constant.
        with mock.patch.object(output, "MOVED_POLL", 0.25):   # by the constant's name, not its value
            self.serve([1, 2, 5])
        self.assertEqual(set(self.pauses), {0.25})

    def test_a_device_part_way_through_is_never_restarted(self):
        self.serve([1] * 30 + [5])
        self.unstick.assert_not_called()

    def test_restarted_once_at_most_then_given_the_whole_wait_again(self):
        with self.assertRaisesRegex(errors.StoppedPartWay, "fetched 0 of 5 bytes"):
            self.serve([0])
        self.unstick.assert_called_once()
        self.assertEqual(len(self.fetches), 2)
        self.assertGreaterEqual(self.clock - self.fetches[1], onward.FETCH_WAIT)
        self.assertEqual(self.closed, ["shutdown", "close"])


    def test_a_fetch_cut_part_way_is_a_stop_to_act_on_not_an_unexpected_error(self):
        # Seen in the Beken fault suite: the device switched off for 30 s as
        # OpenBeken fetched (O1, O2) stopped the run with "something unexpected
        # went wrong: OSError: the device fetched 278,528 of 951,664 bytes".
        with self.assertRaises(errors.StoppedPartWay) as stopped:
            self.serve([2])
        self.assertIn("switch it off and on, then try again", str(stopped.exception))
        self.assertEqual(failures.classify(str(stopped.exception)), "upload-cut")

    def test_a_device_that_asks_for_nothing_even_restarted_wrote_nothing(self):
        with self.assertRaises(errors.NothingWritten) as stopped:
            self.serve([0], unstick=False)
        self.assertEqual(failures.classify(str(stopped.exception)), "device-no-answer")


class UptimeBeforeTests(unittest.TestCase):
    """The device's uptime as ESPHome is fetched, which the check after takes
    an OpenBeken that started since for one whose bootloader refused it by."""

    def fetch(self, restarts):
        from types import SimpleNamespace
        ctx = SimpleNamespace(state=mock.Mock(input=mock.Mock(return_value="192.0.2.50")))

        def serve(ctx, image, what, fetch, unstick=None):
            for _ in range(restarts):
                unstick()
            return 12.0
        with mock.patch.object(onward.images, "image", return_value=(b"image", "2026.10.0-3")), \
                mock.patch.object(onward.images, "as_sent", return_value=b"image"), \
                mock.patch.object(onward.openbeken, "info", side_effect=[{"uptime_s": 500}, {"uptime_s": 3}]), \
                mock.patch.object(onward.restart, "restart_openbeken", return_value=True), \
                mock.patch.object(onward, "serve_to_device", side_effect=serve):
            return onward._fetch_esphome(ctx, "O1")

    def test_its_uptime_before_the_fetch(self):
        self.assertEqual(self.fetch(0)["uptime_before"], 500)

    def test_restarted_to_fetch_it_afresh_its_uptime_is_from_then(self):
        # Not 500: the check after would take the fetch's own restart for a refusal.
        self.assertEqual(self.fetch(1)["uptime_before"], 3)


class UnstickTests(unittest.TestCase):
    """A fetch by OpenBeken that asked for nothing restarts it as every
    restart is judged: by its boot (restart.restart_openbeken)."""

    def test_each_fetch_by_openbeken_restarts_it_by_its_boot(self):
        for name, step in (("O1", lambda ctx: onward._fetch_esphome(ctx, "O1")),
                           ("O2", onward.step_openbeken_to_sonoff), ("U3", onward.step_openbeken_update)):
            ctx = SimpleNamespace(state=mock.Mock(input=mock.Mock(return_value="192.0.2.50"),
                                                  require_address=lambda: "192.0.2.50"))

            def serve(ctx, image, what, fetch, unstick=None):
                self.assertIs(unstick(), True)
                return 4.0
            with self.subTest(name), mock.patch.object(onward, "serve_to_device", side_effect=serve), \
                    mock.patch.object(onward.restart, "restart_openbeken", return_value=True) as restarted, \
                    mock.patch.object(onward.images, "image", return_value=(b"image", "1.0.0")), \
                    mock.patch.object(onward.images, "as_sent", return_value=b"image"), \
                    mock.patch.object(onward.openbeken, "info", return_value={"uptime_s": 9}), \
                    mock.patch.object(onward.kinds, "of_run", return_value=SimpleNamespace(openbeken_revert=None)), \
                    mock.patch.object(onward, "weigh_then_fetch_stock", return_value=(None, b"rbl", "1.0.2")), \
                    mock.patch.object(onward.handover, "consent_to_leave"):
                step(ctx)
            restarted.assert_called_once_with("192.0.2.50")


class InterimFoundTests(unittest.TestCase):
    """A device an earlier release left on its interim firmware, found by a run
    of this one: known for what it is, and not carried on."""

    def setUp(self):
        self.server = FakeOpenBeken()
        self.server.interim, self.server.short_name = True, "autoflash-recovery-CDEF"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        for patch in (mock.patch.object(onward.firewall, "choose_port", return_value=8088),
                      mock.patch.object(onward.firewall, "ensure_firewall"),
                      mock.patch.object(onward.output, "say"), mock.patch.object(onward.output, "progress"),
                      mock.patch.object(onward.output, "progress_clear"), mock.patch.object(openbeken.time, "sleep"),
                      mock.patch.object(handover.output, "transient_begin"),
                      mock.patch.object(handover.output, "transient_end")):
            patch.start()
            self.addCleanup(patch.stop)

    def test_with_device_ip_it_is_found_with_its_kind(self):
        # As the search finds it: the device's kind is its import module's to say
        # (an OpenBeken at --device-ip was taken for Sonoff's firmware before).
        from tools.autoflash.routes import source
        for interim, running in ((True, "interim"), (False, "openbeken")):
            with self.subTest(running=running), tempfile.TemporaryDirectory() as tmp:
                self.server.interim = interim
                run = state.RunState.open(Path(tmp) / "run")
                run.set_input("device_ip", self.server.host)
                ctx = SimpleNamespace(state=run, web_password=None, esphome_login=None,
                                      set_device_ip=lambda ip: run.set_input("device_ip", ip))
                with mock.patch.object(source.unlock, "identify", return_value=running), \
                        mock.patch.object(source.hostsys, "mac_of", return_value=None), \
                        mock.patch.object(source.output, "say"):
                    if interim:
                        # An earlier release's interim firmware: found, and not
                        # carried on, nothing written (routes/beken/source.py).
                        with self.assertRaisesRegex(errors.Abort, "the interim firmware an earlier release"):
                            source.find_current_firmware(ctx)
                    else:
                        self.assertEqual(source.find_current_firmware(ctx), running)
                self.assertEqual(run.input("device_kind"), "sonoff-s61")
        # Answering otherwise the second time: never guessed at.
        with tempfile.TemporaryDirectory() as tmp:
            run = state.RunState.open(Path(tmp) / "run")
            run.set_input("device_ip", self.server.host)
            ctx = SimpleNamespace(state=run, web_password=None, esphome_login=None, set_device_ip=lambda ip: None)
            with mock.patch.object(source.unlock, "identify", return_value="interim"), \
                    mock.patch.object(source.hostsys, "mac_of", return_value=None):
                with self.assertRaisesRegex(errors.Abort, "did not say twice alike"):
                    source.find_current_firmware(ctx)


class OpenBekenUpdateTests(unittest.TestCase):
    """This tool's OpenBeken, an earlier release, is offered this one as an
    update, fetched as any OpenBeken update is; any other OpenBeken is not."""

    def setUp(self):
        self.server = FakeOpenBeken()
        self.server.version = "1.0.9"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.tmp = directory.name
        self.published = images.PINS["sonoff-s61"]["openbeken"]["version"]

    def ctx(self, run="run", **inputs):
        ctx = a_context(Path(self.tmp) / run, device_ip=self.server.host, **inputs)
        ctx.firmware_given, ctx.replace_own_build = inputs.get("given"), False
        return ctx

    def settle(self, *, given=None, answer=0, run="run"):
        ctx = self.ctx(run)
        ctx.firmware_given = given
        with mock.patch.object(routes.source, "find_current_firmware", return_value="openbeken"), \
                mock.patch.object(routes, "sonoff_backup_exists", return_value=True), \
                mock.patch.object(routes.output, "say"), \
                mock.patch.object(routes.prompts, "section"), \
                mock.patch.object(routes.prompts, "ask_choice", return_value=answer) as asked:
            route = routes.settle_route(ctx)
        self.addCleanup(routes.apply_target, "tasmota", "sonoff")
        return ctx, route, (asked.call_args.args[1] if asked.called else None)

    def test_an_earlier_release_is_offered_the_update(self):
        ctx, route, offered = self.settle(answer=0)
        self.assertEqual(offered, [f"OpenBeken, update to {self.published}", "ESPHome",
                                   "Sonoff (eWeLink)"])
        self.assertEqual(route, ("openbeken", "outdated"))
        self.assertEqual([step for step, _, _ in routes.steps_of(ctx.state)], ["A0", "A3", "U3", "U4"])
        self.assertEqual(update.versions(ctx), ("1.0.9", self.published))

    def test_asked_for_on_the_command_line_it_is_updated_unasked(self):
        _, route, offered = self.settle(given="openbeken")
        self.assertEqual((route, offered), (("openbeken", "outdated"), None))

    def test_leaving_it_is_leaving_any_openbeken(self):
        ctx, route, _ = self.settle(answer=1)
        self.assertEqual(route, ("esphome", "openbeken"))
        self.assertEqual(routes.steps_of(ctx.state), routes.steps_for("esphome", "openbeken", beken))

    def test_any_other_openbeken_is_not_offered_it(self):
        release, build = self.published.split("-")
        later = f"{release}-{int(build) + 1}"
        for why, version, kind in (("this release", self.published, "sonoff-s61"), ("a later one", later, "sonoff-s61"),
                                   ("not one of our releases", "1.18.320-dev", "sonoff-s61"),
                                   ("another kind's", "1.0.9", "sonoff-s99")):
            with self.subTest(why):
                self.server.version, self.server.kind = version, kind
                with self.assertRaisesRegex(routes.NothingToDo, "already runs OpenBeken"):
                    self.settle(given="openbeken", run=why)

    def test_it_is_fetched_by_the_earlier_release_unasked(self):
        # No go-ahead and no backup: an OpenBeken update, not a conversion.
        ctx = self.ctx(firmware="openbeken", source="outdated")
        with mock.patch.object(onward, "serve_to_device", return_value=4.0) as served, \
                mock.patch.object(handover, "consent_to_leave", side_effect=AssertionError("asked")):
            result = onward.step_openbeken_update(ctx)
        image, version = images.image(ctx, "openbeken")
        self.assertEqual(served.call_args.args[1], image)
        served.call_args.args[3]("http://192.0.2.2:8088/firmware.rbl")
        self.assertEqual(self.server.commands[-1], "ota_http http://192.0.2.2:8088/firmware.rbl")
        self.assertEqual((result["seconds"], result["version"]), (4.0, version))

    def test_the_check_waits_for_the_new_release(self):
        ctx = self.ctx(firmware="openbeken", source="outdated", update_from="1.0.9", update_to=self.published)
        answers = iter(["1.0.9", self.published])

        def sleep(_seconds):
            self.server.version = next(answers)
        with mock.patch.object(time, "sleep", side_effect=sleep), mock.patch.object(update.output, "say"):
            self.server.version = "1.0.9"
            result = update.wait_for_update(ctx, wait=60.0)
        self.assertEqual((result["from"], result["to"]), ("1.0.9", self.published))

    def test_a_send_cut_off_is_judged_by_the_release_it_runs(self):
        ctx = self.ctx(firmware="openbeken", source="outdated", update_from="1.0.9", update_to=self.published)
        for version, finished in ((self.published, True), ("1.0.9", False)):
            self.server.version = version
            self.assertIs(beken.ATTEMPTED_EVIDENCE["U3"](ctx)[0], finished, version)
            self.assertIs(beken.STEP_VERIFIERS["U3"](ctx)[0], finished, version)
        self.server.kind = None   # an OpenBeken not ours, or none: cannot say
        self.assertIsNone(beken.ATTEMPTED_EVIDENCE["U3"](ctx)[0])

    def test_its_report_says_it_was_updated_from_an_earlier_openbeken(self):
        ctx = self.ctx(firmware="openbeken", source="outdated")
        with mock.patch.object(routes, "STEPS", []), mock.patch.object(routes, "ROUTE", ("openbeken", "outdated")):
            fields = dict(report.report_fields(ctx, result=report.run_result(ctx, "converted")))
        self.assertEqual((fields["Result"], fields["From"]), ("Updated", "OpenBeken, earlier release"))


if __name__ == "__main__":
    unittest.main()
