"""The device onto the Wi-Fi and found there (tools/autoflash/join.py)."""
import contextlib
import io
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests.autoflash.test_names import SetupNetworkTestCase
from tools.autoflash import device, errors, hostsys, join, output, prompts, report_data, routes, setup_network
from tools.autoflash.state import DONE, RunState


# The installer's fetch on an S60 (installer.bridge_transfer): its size, and
# the time the device has to fetch it.
S60_INSTALLER = join.Transfer(670_164, 120.0)
# Readings by what they come to for it: moderately weak, gone on with; too
# weak for it, asked about.
MODERATE, VERY_WEAK = -82, -99


class WeakSignalTests(unittest.TestCase):
    """A reading of the device's Wi-Fi signal: one too weak for the transfer
    that follows is asked about before anything is written, with a choice
    to proceed anyway; a merely weak one is gone on with."""

    def setUp(self):
        for patch in (mock.patch.object(output, "say"), mock.patch.object(prompts, "section"),
                      mock.patch.object(output, "transient_begin"), mock.patch.object(output, "transient_end")):
            patch.start()
            self.addCleanup(patch.stop)
        self.agreed = {}
        self.ctx = SimpleNamespace(state=SimpleNamespace(input=self.agreed.get, set_input=self.agreed.__setitem__))

    def choose(self, option):
        """ask_choice answering `option`, by its words."""
        return mock.patch.object(prompts, "ask_choice", side_effect=lambda question, options, **_: options.index(option))

    def note(self, signal, firmware="sonoff", **kwargs):
        return join.note_signal(self.ctx, signal, ["then"], firmware=firmware, transfer=lambda: S60_INSTALLER,
                                **kwargs)

    def test_a_moderately_weak_signal_is_gone_on_with_unasked(self):
        with mock.patch.object(prompts, "ask_choice") as asked:
            self.assertEqual(self.note(MODERATE), MODERATE)
        asked.assert_not_called()

    def test_a_very_weak_signal_offers_to_proceed_anyway_or_stop_stopping_by_default(self):
        with mock.patch.object(prompts, "ask_choice", return_value=0) as asked, \
                self.assertRaisesRegex(errors.Abort, "weak Wi-Fi signal; nothing was written"):
            self.note(VERY_WEAK)
        question, options = asked.call_args.args
        self.assertEqual(options, ["Stop here", "Proceed anyway"])
        # Enter alone stops: the safe answer, as the question shows.
        self.assertEqual(asked.call_args.kwargs["default"], options.index("Stop here"))
        # A "What now" as the others are, named by what it follows.
        self.assertEqual(question, "What now")
        self.assertEqual(asked.call_args.kwargs["name"], "What now, with the device's Wi-Fi signal too weak")
        self.assertEqual(self.agreed, {})

    def test_q_at_the_question_is_reported_as_weak_signal_not_other(self):
        with mock.patch.object(prompts, "UNATTENDED", False), \
                mock.patch.object(prompts, "discard_typed_ahead"), mock.patch.object(prompts, "_emit"), \
                mock.patch.object(output, "tell"), mock.patch.object(output, "answered"), \
                mock.patch.object(output, "question", return_value=""), \
                mock.patch.object(prompts, "_read_answer", return_value="q"), \
                self.assertRaises(prompts.QuitRun) as stopped:
            self.note(VERY_WEAK)
        self.assertEqual(report_data.question_word(prompts.stopped_at(stopped.exception)), "weak-signal")

    def test_proceed_anyway_goes_on_and_is_not_asked_again_in_the_run(self):
        with self.choose("Proceed anyway"):
            self.assertEqual(self.note(VERY_WEAK), VERY_WEAK)
        self.assertEqual(self.agreed, {"weak_signal_agreed": True})
        with mock.patch.object(prompts, "ask_choice") as asked:
            self.note(VERY_WEAK - 1)
        asked.assert_not_called()

    def test_an_unattended_run_stops_at_a_signal_too_weak_and_says_so(self):
        with mock.patch.object(prompts, "UNATTENDED", True), \
                mock.patch.object(prompts, "answered_unattended") as answered, \
                mock.patch.object(prompts, "_emit"), \
                mock.patch.object(prompts, "_raw", side_effect=AssertionError("asked")), \
                self.assertRaisesRegex(errors.Abort, "weak Wi-Fi signal"):
            self.note(VERY_WEAK)
        answered.assert_called_once_with("What now [1]", "Stop here")

    def test_an_unattended_run_goes_on_at_a_moderately_weak_signal(self):
        with mock.patch.object(prompts, "UNATTENDED", True), mock.patch.object(prompts, "answered_unattended") as said:
            self.assertEqual(self.note(MODERATE), MODERATE)
        said.assert_not_called()

    def test_the_transfer_is_worked_out_only_for_a_weak_reading(self):
        # Only a weak one can be too weak: a good reading loads no image.
        transfer = mock.Mock(return_value=S60_INSTALLER)
        join.note_signal(self.ctx, join.WEAK_SIGNAL_DBM, ["then"], firmware="sonoff", transfer=transfer)
        transfer.assert_not_called()
        join.note_signal(self.ctx, MODERATE, ["then"], firmware="sonoff", transfer=transfer)
        transfer.assert_called_once_with()

    def test_no_reading_is_no_question(self):
        with mock.patch.object(prompts, "ask_choice") as asked:
            self.assertIsNone(self.note(None))
        asked.assert_not_called()

    def test_it_says_what_helps_on_the_firmware_it_runs_and_never_why_it_asks(self):
        # Moved, it stays on the far access point it joined (issue #26). The
        # rule it asks by is the tool's, not the person's to weigh.
        for firmware, move in join.WEAK_SIGNAL_MOVE.items():
            with self.subTest(firmware), self.choose("Proceed anyway"):
                self.agreed.clear()
                prompts.section.reset_mock()
                join.warn_if_weak_signal(self.ctx, -99, ["then"], firmware, lambda: S60_INSTALLER)
                (title, lines) = [call.args for call in prompts.section.call_args_list][0]
                self.assertEqual(title, "The device's Wi-Fi signal is weak")
                self.assertEqual(lines, [f"It reports -99 dBm. {join.WEAK_SIGNAL_NEARER}", *move])
                self.assertLessEqual(max(map(len, lines)), 76, "a row the screen would wrap")
                said = " ".join(lines).lower()
                for word in ("timeout", "half", "50", "%", "second", "throughput", "rate"):
                    self.assertNotIn(word, said)

    def test_switching_off_and_on_is_advised_only_where_it_helps(self):
        # Tasmota rejoins the access point it joined last however it starts;
        # only ESPHome is known to choose the strongest.
        said = {firmware: " ".join(move) for firmware, move in join.WEAK_SIGNAL_MOVE.items()}
        tasmota = [advice for advice in said if advice.startswith("tasmota")]
        for advice in tasmota:
            self.assertNotIn("switch it off and on", said[advice])
        for firmware in ("esphome", "sonoff", "openbeken"):
            self.assertIn("switch it off and on", said[firmware])
        self.assertEqual([firmware for firmware, text in said.items() if "joins the strongest" in text], ["esphome"])

    def test_a_weak_reading_is_read_again_once_rejoined(self):
        # Rejoining the strongest asks nothing of anyone: it is done at a
        # merely weak reading.
        rejoin = mock.Mock(return_value=join.Rejoined(-60, "tasmota-rejoined"))
        with mock.patch.object(prompts, "ask_choice") as asked:
            self.assertEqual(self.note(MODERATE, "tasmota", rejoin=rejoin), -60)
        rejoin.assert_called_once_with()
        asked.assert_not_called()

    def test_still_too_weak_once_rejoined_it_is_asked_about(self):
        with self.choose("Stop here") as asked, self.assertRaisesRegex(errors.Abort, "weak Wi-Fi signal"):
            self.note(-89, "tasmota", rejoin=lambda: join.Rejoined(VERY_WEAK, "tasmota-rejoined"))
        asked.assert_called_once()
        with self.choose("Proceed anyway"):
            self.assertEqual(self.note(VERY_WEAK, "tasmota", rejoin=lambda: join.Rejoined(None, "tasmota")),
                             VERY_WEAK)

    def test_weak_once_rejoined_but_not_too_weak_it_goes_on(self):
        with mock.patch.object(prompts, "ask_choice") as asked:
            self.assertEqual(self.note(-89, "tasmota", rejoin=lambda: join.Rejoined(-88, "tasmota-rejoined")), -88)
        asked.assert_not_called()

    def advice(self, rejoined):
        """What the weak signal's question says once the rejoin came to `rejoined`."""
        prompts.section.reset_mock()
        self.agreed.clear()
        with self.choose("Proceed anyway"):
            self.note(VERY_WEAK, "tasmota", rejoin=lambda: rejoined)
        (lines,) = [call.args[1] for call in prompts.section.call_args_list]
        return lines[1:]

    def test_still_weak_once_rejoined_it_says_so_not_to_run_again_for_a_rejoin(self):
        # Restarted onto the strongest it finds: running again for a restart
        # gains nothing; moving it does.
        self.assertEqual(self.advice(join.Rejoined(VERY_WEAK, "tasmota-rejoined")),
                         list(join.WEAK_SIGNAL_MOVE["tasmota-rejoined"]))

    def test_not_rejoined_as_its_scan_misses_the_network_it_says_why(self):
        self.assertEqual(self.advice(join.Rejoined(None, "tasmota-unseen")),
                         list(join.WEAK_SIGNAL_MOVE["tasmota-unseen"]))
        self.assertEqual(self.advice(join.Rejoined(None, "tasmota")), list(join.WEAK_SIGNAL_MOVE["tasmota"]))

    def test_not_seen_back_or_not_set_to_rejoin_it_never_says_the_tool_restarts_it_to(self):
        # Asked to restart but not seen back, not restarted as Tasmota did
        # not confirm SetOption56, or as it stopped answering first: the
        # generic promise of a restart would mislead.
        for advice in ("tasmota-not-back", "tasmota-unconfirmed", "tasmota-unanswered"):
            with self.subTest(advice):
                said = self.advice(join.Rejoined(None, advice))
                self.assertEqual(said, list(join.WEAK_SIGNAL_MOVE[advice]))
                self.assertNotIn("the tool restarts it", " ".join(said))

    def test_every_reason_a_rejoin_gives_has_its_advice(self):
        # Each "tasmota-..." advice is one tasmota.rejoin can give, and each
        # it can give has one: read from the strings in its code.
        import ast
        import inspect
        import textwrap
        from tools.autoflash.routes.espressif import tasmota
        tree = ast.parse(textwrap.dedent(inspect.getsource(tasmota.rejoin)))
        given = {node.value for node in ast.walk(tree)
                 if isinstance(node, ast.Constant) and isinstance(node.value, str)
                 and node.value.startswith("tasmota-")}
        self.assertEqual(given, {advice for advice in join.WEAK_SIGNAL_MOVE if advice.startswith("tasmota-")})

    def test_the_advice_starts_alike_whatever_the_firmware(self):
        # Held once: WEAK_SIGNAL_NEARER.
        for firmware, move in join.WEAK_SIGNAL_MOVE.items():
            with self.subTest(firmware):
                self.assertFalse(any("move it nearer" in line for line in move))

    def test_a_good_or_agreed_signal_is_not_rejoined(self):
        rejoin = mock.Mock(return_value=join.Rejoined(-50, "tasmota-rejoined"))
        self.note(-60, "tasmota", rejoin=rejoin)
        self.agreed["weak_signal_agreed"] = True
        self.note(-89, "tasmota", rejoin=rejoin)
        rejoin.assert_not_called()


class TooWeakTests(unittest.TestCase):
    """Whether a reading is too weak for the transfer that follows: the
    transfer expected to take more than half the time allowed it, at the
    rate expected on that signal (join.EXPECTED_RATE)."""

    def test_the_rate_holds_down_to_the_weakest_reading_seen_then_falls_to_none(self):
        self.assertEqual(join.expected_rate(-40), 20_000)
        self.assertEqual(join.expected_rate(-96), 20_000)
        self.assertEqual(join.expected_rate(-98), 10_000)
        self.assertEqual(join.expected_rate(-100), 0)
        self.assertEqual(join.expected_rate(-110), 0)

    def test_too_weak_where_the_expected_time_is_over_half_the_timeout(self):
        # 20 kB/s expected at -96 dBm: 600 kB takes 30 s.
        self.assertFalse(join.too_weak(-96, join.Transfer(600_000, 60.0)))
        self.assertFalse(join.too_weak(-96, join.Transfer(600_000, 61.0)))
        self.assertTrue(join.too_weak(-96, join.Transfer(600_001, 60.0)))
        # 10 kB/s at -98: the same 600 kB takes 60 s.
        self.assertTrue(join.too_weak(-98, join.Transfer(600_000, 119.0)))
        self.assertFalse(join.too_weak(-98, join.Transfer(600_000, 120.0)))

    def test_a_bigger_transfer_or_a_shorter_timeout_asks_at_a_stronger_signal(self):
        def first_asked(transfer):
            return next(signal for signal in range(-50, -120, -1) if join.too_weak(signal, transfer))
        small, large = join.Transfer(300_000, 120.0), join.Transfer(1_000_000, 120.0)
        self.assertGreater(first_asked(large), first_asked(small))
        self.assertGreater(first_asked(join.Transfer(300_000, 60.0)), first_asked(small))

    def test_a_deadline_guards_the_whole_a_stall_limit_each_chunk(self):
        self.assertEqual(join.Transfer(600_000, 60.0).guarded, 600_000)
        self.assertEqual(join.Transfer(600_000, 60.0, chunk=8192).guarded, 8192)
        # A transfer smaller than its chunk has only itself to send.
        self.assertEqual(join.Transfer(4096, 60.0, chunk=8192).guarded, 4096)

    def test_a_stall_limit_weighs_the_chunk_against_the_timeout_as_a_deadline_weighs_the_whole(self):
        # 20 kB/s at -96 dBm: 600 kB in 30 s, half of 60 s.
        self.assertFalse(join.too_weak(-96, join.Transfer(2_000_000, 60.0, chunk=600_000)))
        self.assertTrue(join.too_weak(-96, join.Transfer(2_000_000, 60.0, chunk=600_001)))

    def test_a_large_transfer_under_a_stall_limit_asks_only_where_almost_nothing_gets_through(self):
        # 2 MB against 105 s as a deadline asks at every weak reading; as a
        # stall limit on each 8 kB, only where the rate expected nears none.
        whole, stalled = join.Transfer(2_000_000, 105.0), join.Transfer(2_000_000, 105.0, chunk=8192)
        for signal in (-76, -90, -96, -99):
            with self.subTest(signal=signal):
                self.assertTrue(join.too_weak(signal, whole))
                self.assertFalse(join.too_weak(signal, stalled))
        self.assertTrue(join.too_weak(-100, stalled))

    def test_no_signal_is_heard_at_all_below_the_last_point(self):
        self.assertTrue(join.too_weak(-100, join.Transfer(1, 3600.0)))

    def test_the_old_threshold_and_much_weaker_go_on_for_every_route_s_transfer(self):
        # Readings conversions finished at, down to -96 dBm, go on unasked.
        for transfer in (S60_INSTALLER, join.Transfer(376_000, 300.0), join.Transfer(1_020_000, 105.0)):
            for signal in (-75, -76, -82, -90, -96):
                with self.subTest(transfer=transfer, signal=signal):
                    self.assertFalse(join.too_weak(signal, transfer))

    def test_no_reading_or_not_a_number_is_never_too_weak(self):
        for signal in (None, "weak", -99.0):
            self.assertFalse(join.too_weak(signal, S60_INSTALLER))

    def test_weak_for_a_rejoin_is_still_below_minus_75_dbm(self):
        self.assertFalse(join.weak(-75))
        self.assertTrue(join.weak(-76))


class DeviceFinderTests(unittest.TestCase):
    """The device is found at its address, or by its hardware address if it moved."""

    def finder(self, inputs):
        from types import SimpleNamespace

        moved = []
        state = SimpleNamespace(input=lambda key: inputs.get(key))
        ctx = SimpleNamespace(state=state, set_device_ip=moved.append)
        return join.DeviceFinder(ctx), moved

    def test_the_device_at_its_usual_address_is_found_without_a_sweep(self):
        from tools.autoflash import hostsys
        finder, moved = self.finder({"device_ip": "10.0.0.5", "device_mac": "aa:bb:cc:dd:ee:ff"})
        with mock.patch.object(hostsys, "ping_ok", return_value=True), \
             mock.patch.object(hostsys, "neighbour_table", return_value={"10.0.0.5": "aa:bb:cc:dd:ee:ff"}), \
             mock.patch.object(hostsys, "find_by_mac") as sweep:
            self.assertEqual(finder.poll(), "10.0.0.5")
        sweep.assert_not_called()
        self.assertEqual(moved, [])

    def test_a_different_device_at_the_old_address_is_not_mistaken_for_the_device(self):
        from tools.autoflash import hostsys
        finder, moved = self.finder({"device_ip": "10.0.0.5", "device_mac": "aa:bb:cc:dd:ee:ff"})
        with mock.patch.object(hostsys, "ping_ok", return_value=True), \
             mock.patch.object(hostsys, "neighbour_table", return_value={"10.0.0.5": "11:22:33:44:55:66"}), \
             mock.patch.object(hostsys, "find_by_mac", return_value="10.0.0.9"):
            self.assertEqual(finder.poll(), "10.0.0.9")
        self.assertEqual(moved, ["10.0.0.9"])

    def test_with_no_address_yet_it_is_looked_for_on_this_computers_own_networks(self):
        # A run begun on the installer up on its own network has none: given
        # the Wi-Fi there, the installer joined the home network and was never
        # found (seen in the ESP8266 suite: "not found on the Wi-Fi given").
        # Each network this computer is on, not the default route's: that may
        # be a VPN's, or a wired network's other than the Wi-Fi given.
        from tools.autoflash import hostsys
        finder, moved = self.finder({"device_mac": "aa:bb:cc:dd:ee:ff"})
        with mock.patch.object(hostsys, "lan_networks", return_value={"10.0.0.2": 24, "192.168.99.20": 24,
                                                                       "1.2.3.4": 24}), \
             mock.patch.object(hostsys, "local_ip_towards", return_value="10.8.0.2"), \
             mock.patch.object(hostsys, "find_by_mac", return_value="192.168.99.9") as sweep:
            self.assertEqual(finder.poll(), "192.168.99.9")
        # Private networks only: a public one is no home network's, and never swept.
        sweep.assert_called_once_with("aa:bb:cc:dd:ee:ff", ["10.0.0.2", "192.168.99.20"])
        self.assertEqual(moved, ["192.168.99.9"])
        finder, _ = self.finder({"device_mac": "aa:bb:cc:dd:ee:ff"})
        with mock.patch.object(hostsys, "lan_networks", return_value={}), \
             mock.patch.object(hostsys, "find_by_mac") as sweep:
            self.assertIsNone(finder.poll())
        sweep.assert_not_called()

    def test_sweeps_are_rate_limited(self):
        from tools.autoflash import hostsys
        finder, _ = self.finder({"device_ip": "10.0.0.5", "device_mac": "aa:bb:cc:dd:ee:ff"})
        with mock.patch.object(hostsys, "ping_ok", return_value=False), \
             mock.patch.object(hostsys, "find_by_mac", return_value=None) as sweep:
            self.assertIsNone(finder.poll())
            self.assertIsNone(finder.poll())
        self.assertEqual(sweep.call_count, 1)


class BusyDeviceTests(unittest.TestCase):
    """A device still finishing a stopped step is waited for, not misread."""

    def ctx(self, *, runs_tasmota=True, answers=(), pings=True):
        from types import SimpleNamespace
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        state = RunState.open(Path(directory.name))
        state.set_input("device_ip", "10.0.0.63")
        if runs_tasmota:
            state.mark("F2", DONE)   # from Sonoff's, official Tasmota on
        device = mock.Mock(answers=mock.Mock(side_effect=list(answers)))
        return SimpleNamespace(state=state, device=device, steps=routes.STEPS), pings

    def wait(self, ctx, pings):
        clock = iter(range(50_000, 150_000, 3))  # as far from 0 as a real clock is
        with mock.patch.object(hostsys, "ping_ok", return_value=pings), \
             mock.patch.object(time, "monotonic", side_effect=lambda: next(clock)), \
             mock.patch.object(time, "sleep") as self.slept, \
             mock.patch.object(output, "tell") as told, \
             mock.patch.object(output, "working") as self.working:
            join.wait_while_device_busy(ctx)
        return told

    def test_a_device_that_answers_is_not_waited_for(self):
        ctx, pings = self.ctx(answers=[True])
        self.wait(ctx, pings).assert_not_called()

    def test_a_busy_device_is_waited_for_until_it_answers(self):
        ctx, pings = self.ctx(answers=[False, False, False, True])
        told = self.wait(ctx, pings)
        self.assertEqual(ctx.device.answers.call_count, 4)
        # Said as a wait while it lasts, and nothing left on the screen after.
        self.assertIn("finish the stopped step", self.working.call_args.args[0])
        self.assertEqual(self.working.call_args.kwargs, {"wait": "stopped-step"})
        told.assert_not_called()
        self.assertEqual(self.slept.call_count, 2)  # a pause between each two asks

    def test_a_device_that_never_answers_is_said_to_need_switching_off_and_on(self):
        ctx, pings = self.ctx(answers=[False] * 100)
        told = self.wait(ctx, pings)
        self.assertIn("switch it off and on", told.call_args.args[0])

    def test_a_device_off_the_network_is_left_to_the_steps(self):
        ctx, _ = self.ctx(answers=[False])
        self.wait(ctx, False).assert_not_called()

    def test_before_tasmota_nothing_is_checked(self):
        ctx, pings = self.ctx(runs_tasmota=False)
        self.wait(ctx, pings)
        ctx.device.answers.assert_not_called()

    def test_with_no_address_a_finished_run_or_esphome_nothing_is_checked(self):
        for left in ("no address", routes.STEPS[-1][0], "esphome"):
            with self.subTest(left=left):
                ctx, pings = self.ctx(answers=[False])
                if left == "no address":
                    ctx.state.set_input("device_ip", None)
                elif left == "esphome":
                    ctx.state.set_input("firmware", "esphome")   # from Sonoff's: never Tasmota
                else:
                    ctx.state.mark(left, DONE)
                self.wait(ctx, pings)
                ctx.device.answers.assert_not_called()


class SendThroughOwnNetworkTests(unittest.TestCase):
    """The Wi-Fi details sent through a device's own network: tried three times."""

    def send(self, failures):
        with mock.patch.object(prompts, "section"), mock.patch.object(hostsys, "wifi_menu_hint", return_value="x"), \
                mock.patch.object(join, "wait_until_joined"), mock.patch.object(time, "sleep"), \
                mock.patch.object(output, "tell"), mock.patch.object(output, "event") as self.event, \
                mock.patch.object(setup_network, "send_esphome_wifi", side_effect=[
                    *(setup_network.SetupError("no answer") for _ in range(failures)), None]) as sent:
            try:
                join.send_through_own_network("ESP_ABCDF0", "Home", "pw")
            finally:
                self.sent = sent.call_count

    def test_a_third_try_that_works_is_enough(self):
        self.send(2)
        self.assertEqual(self.sent, 3)
        # Asked once, as the fault suites' stand-in person sees it (output.EVENTS).
        self.assertEqual(self.event.call_args_list, [mock.call("join", network="ESP_ABCDF0")])

    def test_a_join_made_is_an_event(self):
        with mock.patch.object(setup_network, "wait_for_port", return_value=True), \
                mock.patch.object(output, "event") as event, mock.patch.object(output, "say"):
            join.wait_until_joined("ESP_ABCDF0")
        event.assert_called_once_with("joined", network="ESP_ABCDF0")

    def test_three_tries_that_fail_stop_the_run(self):
        with self.assertRaisesRegex(errors.Abort, "could not be sent"):
            self.send(3)
        self.assertEqual(self.sent, 3)


class OwnNetworkRecordedTests(SetupNetworkTestCase):
    """Joining a device's own network is recorded for the report
    (report.own_network_joined), whichever firmware raised it."""

    def test_set_up_through_esphomes_own_network(self):
        ctx = self.ctx()
        ctx.wifi = lambda why=(): ("Home", "pw")
        with mock.patch.object(prompts, "find_ssid", return_value="esphome-abcdef"), \
                mock.patch.object(prompts, "section"), mock.patch.object(output, "tell"), \
                mock.patch.object(join, "send_through_own_network"), mock.patch.object(join, "wait_for"), \
                mock.patch.object(output, "event") as event:
            self.assertEqual(join.set_up_through_own_network(ctx, "ESPHome", bool, ("esphome-abcdef",)),
                             ("Home", "pw"))
        self.assertEqual(ctx.state.input(join.OWN_NETWORK), [join.NOT_JOINED])
        event.assert_called_once_with("home")   # told to go back (output.EVENTS)

    def test_details_it_did_not_join_with_are_a_warning_then_asked_again(self):
        ctx = self.ctx()
        ctx.wifi = lambda why=(): ("Home", "wrong")
        with mock.patch.object(prompts, "find_ssid", return_value="esphome-abcdef"), \
                mock.patch.object(prompts, "section"), mock.patch.object(output, "tell"), \
                mock.patch.object(output, "transient_begin"), mock.patch.object(output, "transient_end"), \
                mock.patch.object(join, "ask_credentials", return_value=("Home", "right")), \
                mock.patch.object(join, "send_through_own_network"), mock.patch.object(output, "event"), \
                mock.patch.object(join, "wait_for", side_effect=[errors.Abort("not back"), None]), \
                mock.patch.object(prompts, "warn") as warned:
            self.assertEqual(join.set_up_through_own_network(ctx, "ESPHome", bool, ("esphome-abcdef",)),
                             ("Home", "right"))
        warned.assert_called_once_with(["ESPHome did not join 'Home' with those details: check its name and password."])

    def test_a_device_back_wanting_a_secret_is_said_at_once_not_asked_new_details(self):
        # A Tasmota safeboot with a web password, back on the Wi-Fi: its
        # refusal (device.NeedsPassword) is no Wi-Fi details failing.
        ctx = self.ctx()
        ctx.wifi = lambda why=(): ("Home", "pw")
        refused = device.NeedsPassword("192.0.2.50", False)
        with mock.patch.object(prompts, "find_ssid", return_value="esphome-abcdef"), \
                mock.patch.object(prompts, "section"), mock.patch.object(output, "tell"), \
                mock.patch.object(join, "send_through_own_network"), mock.patch.object(output, "event"), \
                mock.patch.object(join, "wait_for", side_effect=refused) as waited, \
                mock.patch.object(join, "ask_credentials") as asked, mock.patch.object(prompts, "warn") as warned, \
                self.assertRaises(errors.Locked) as stopped:
            join.set_up_through_own_network(ctx, "ESPHome", bool, ("esphome-abcdef",))
        self.assertIs(stopped.exception, refused)
        self.assertEqual(waited.call_count, 1)
        asked.assert_not_called()
        warned.assert_not_called()

    def test_its_network_not_seen_is_not_recorded(self):
        ctx = self.ctx()
        with mock.patch.object(prompts, "find_ssid", return_value=None), \
                mock.patch.object(join, "on_a_device_network", return_value=False):
            self.assertIsNone(join.set_up_through_own_network(ctx, "ESPHome", bool, ("esphome-abcdef",)))
        self.assertIsNone(ctx.state.input(join.OWN_NETWORK))

    def test_tasmotas_setup_network_joined(self):
        ctx = self.ctx()
        ctx.wifi = lambda why=(): None
        with mock.patch.object(prompts, "section"), mock.patch.object(hostsys, "wifi_menu_hint", return_value="x"), \
                mock.patch.object(join, "wait_until_joined"), \
                mock.patch.object(join, "locate_device", return_value="192.0.2.50"):
            self.assertEqual(join.configure_device_wifi(ctx, "tasmota-ABCDEF-1234", join.SETTINGS_LOST), "192.0.2.50")
        self.assertEqual(ctx.state.input(join.OWN_NETWORK), [join.SETTINGS_LOST])


class BackByItselfTests(SetupNetworkTestCase):
    """A device that raised its own network while its router was off, back on
    the home network by itself before this computer has joined that: nothing
    to set up, and the run carries on (a router restart while a run waits)."""

    def test_the_wait_to_be_joined_ends_once_the_device_is_back(self):
        looks = []

        def wait_for_port(timeout, tick):
            for elapsed in (5.0, 16.0, 31.0):
                tick(elapsed)
            return False
        with mock.patch.object(setup_network, "wait_for_port", side_effect=wait_for_port), \
                mock.patch.object(output, "progress"), mock.patch.object(output, "progress_clear"):
            with self.assertRaises(join.BackByItself):
                join.wait_until_joined("esphome-abcdef", back=lambda: looks.append(1) or len(looks) == 2)
        self.assertEqual(len(looks), 2, "looked at every BACK_LOOK_EVERY, not every tick")

    def test_nothing_is_set_up_and_no_join_is_recorded(self):
        ctx = self.ctx()
        ctx.wifi = lambda why=(): ("Home", "pw")
        ctx.state.set_input("device_ip", "192.0.2.50")
        ctx.finder = mock.Mock(poll=mock.Mock(return_value=None))
        checked = []

        def send(network, ssid, password, back=None, send=None):
            if back():
                raise join.BackByItself
        with mock.patch.object(prompts, "find_ssid", return_value="esphome-abcdef"), \
                mock.patch.object(output, "tell") as told, \
                mock.patch.object(join, "send_through_own_network", side_effect=send), \
                mock.patch.object(join, "wait_for") as waited:
            with self.assertRaises(join.BackByItself):
                join.set_up_through_own_network(ctx, "ESPHome", lambda host: checked.append(host) or True,
                                                ("esphome-abcdef",))
        self.assertEqual(checked, ["192.0.2.50"])
        waited.assert_not_called()
        self.assertEqual(ctx.state.input(join.OWN_NETWORK), [])
        self.assertIn("back on your Wi-Fi by itself", told.call_args.args[0])


class UserActionWaitTests(unittest.TestCase):
    """Waiting on a person has no time limit - unless nobody is coming."""

    def test_a_person_is_waited_for_as_long_as_it_takes(self):
        with mock.patch.object(prompts, "UNATTENDED", False):
            self.assertEqual(join.user_action_limit(), float("inf"))
        with mock.patch.object(prompts, "UNATTENDED", True):
            self.assertEqual(join.user_action_limit(), 900.0)


class NamedWithTheWifiTests(unittest.TestCase):
    """A Tasmota whose settings were erased (switched off and on 7 times) is
    named again as it saves the Wi-Fi given on its setup network."""

    def run_it(self, current, done=()):
        from types import SimpleNamespace
        hooked = []

        class Device:
            def __init__(self, host, timeout=None):
                self.host = host

            def command(self, c, timeout=None):
                # As Tasmota answers on its setup network: Hostname would give
                # the setting (%s-%04d for its default), Status 5 the name.
                return {"StatusNET": {"Hostname": current}} if c == "Status 5" else None

            def at_next_save(self, commands, timeout=None):
                hooked.append((self.host, commands))
                return True

        inputs = {"device_mac": "12:34:56:ab:cd:ef"}
        ctx = SimpleNamespace(state=SimpleNamespace(input=inputs.get, is_done=lambda step: step in done))
        with mock.patch.object(device, "Device", Device), mock.patch.object(output, "say"):
            join.name_with_the_wifi(ctx)
        return hooked

    def test_part_way_through_it_is_the_runs_name_for_it_again(self):
        self.assertEqual(self.run_it("tasmota-ABCDEF-1234"),
                         [("192.168.4.1", ["Hostname autoflash-recovery-CDEF"])])

    def test_once_converted_it_is_its_converted_name_again(self):
        self.assertEqual(self.run_it("tasmota-ABCDEF-1234", done=("F4",)),
                         [("192.168.4.1", ["Hostname tasmota-abcdef"])])

    def test_a_name_it_still_has_is_left_alone(self):
        for name in ("autoflash-recovery-CDEF", "tasmota-abcdef", "kitchen-plug"):
            self.assertEqual(self.run_it(name), [], name)


class SetupNetworkGoneTests(unittest.TestCase):
    """Whether the device's setup network has gone, after the Wi-Fi was sent."""

    def gone(self, answering, visible, network="tasmota-ABCDEF-1234"):
        from types import SimpleNamespace
        clock = iter(range(5000, 6000, 2))  # as far from 0 as a real clock is
        ctx = SimpleNamespace(state=SimpleNamespace(input={"device_mac": "12:34:56:ab:cd:ef", "device_kind": "sonoff-s60"}.get))
        with mock.patch.object(setup_network, "port_open", return_value=answering), \
             mock.patch.object(prompts, "scan_wifi_ssids", return_value=visible), \
             mock.patch.object(time, "monotonic", side_effect=lambda: next(clock)), \
             mock.patch.object(time, "sleep"):
            return join.setup_network_gone(ctx, network)

    def test_nothing_answering_and_not_listed_is_gone(self):
        self.assertTrue(self.gone(False, ["Home"]))

    def test_it_looks_again_only_after_a_pause(self):
        from types import SimpleNamespace
        clock = iter(range(5000, 6000, 2))  # as far from 0 as a real clock is
        ctx = SimpleNamespace(state=SimpleNamespace(input={"device_mac": "12:34:56:ab:cd:ef", "device_kind": "sonoff-s60"}.get))
        with mock.patch.object(setup_network, "port_open", return_value=False) as asked, \
             mock.patch.object(prompts, "scan_wifi_ssids", return_value=["Home"]), \
             mock.patch.object(time, "monotonic", side_effect=lambda: next(clock)), \
             mock.patch.object(time, "sleep") as slept:
            join.setup_network_gone(ctx, "tasmota-ABCDEF-1234")
        self.assertEqual(slept.call_count, asked.call_count)

    def test_still_answering_is_not(self):
        self.assertFalse(self.gone(True, ["Home"]))

    def test_still_listed_is_not(self):
        self.assertFalse(self.gone(False, ["Home", "tasmota-ABCDEF-1234"]))

    def test_a_scan_that_sees_nothing_cannot_say(self):
        self.assertFalse(self.gone(False, []))

    def test_given_as_a_hint_any_of_its_names_counts(self):
        hint = "tasmota-abcdef, tasmota-ABCDEF-NNNN, or ESP_ABCDF0"
        self.assertFalse(self.gone(False, ["ESP_ABCDF0"], network=hint))
        self.assertTrue(self.gone(False, ["Home"], network=hint))


class LocateTests(SetupNetworkTestCase):
    def test_a_device_not_found_can_be_set_up_on_its_own_network_instead(self):
        ctx = self.ctx()
        ctx.state.set_input("device_ip", "192.0.2.50")
        ctx.finder = SimpleNamespace(poll=lambda: None)
        ctx.set_device_ip = lambda ip: ctx.state.set_input("device_ip", ip)
        offered = []

        def choose(question, options, help_lines=()):
            offered.extend(options)
            return 2

        with contextlib.redirect_stdout(io.StringIO()), \
                mock.patch.object(time, "sleep"), \
                mock.patch.object(time, "monotonic", side_effect=iter(range(0, 10_000, 100))), \
                mock.patch.object(prompts, "wait_for_host", return_value=None), \
                mock.patch.object(prompts, "ask_choice", side_effect=choose), \
                mock.patch.object(join, "configure_device_wifi", return_value="192.0.2.77") as setup:
            self.assertEqual(join.locate_device(ctx, setup=True), "192.0.2.77")
        setup.assert_called_once_with(ctx, None, join.NOT_JOINED)
        self.assertIn("tasmota-ABCDEF-NNNN, or ESP_ABCDF0", offered[2])

    def test_an_address_given_when_it_is_not_found_is_kept_and_no_setup_network_offered(self):
        moved = []
        ctx = SimpleNamespace(state=SimpleNamespace(input={"device_ip": "192.0.2.50"}.get),
                              finder=SimpleNamespace(poll=lambda: None), set_device_ip=moved.append)
        with mock.patch.object(time, "sleep") as slept, \
                mock.patch.object(time, "monotonic", side_effect=iter(range(0, 10_000, 100))), \
                mock.patch.object(output, "progress"), mock.patch.object(output, "progress_clear"), \
                mock.patch.object(prompts, "wait_or_ask", return_value="192.0.2.9") as asked:
            self.assertEqual(join.locate_device(ctx), "192.0.2.9")
        self.assertIsNone(asked.call_args.kwargs["other"])
        self.assertEqual(moved, ["192.0.2.9"])
        self.assertTrue(slept.called)  # a pause between looks

    def test_without_it_only_waiting_or_an_address_is_offered(self):
        offered = []
        with contextlib.redirect_stdout(io.StringIO()), \
                mock.patch.object(prompts, "wait_for_host", return_value=None), \
                mock.patch.object(prompts, "ask_choice",
                                  side_effect=lambda q, options, help_lines=(): offered.extend(options) or 1), \
                mock.patch.object(prompts, "ask_ipv4", return_value="192.0.2.9"):
            self.assertEqual(prompts.wait_or_ask("192.0.2.50", lambda: None), "192.0.2.9")
        self.assertEqual(len(offered), 2)

    def test_kept_waited_for_it_is_taken_where_it_is_found_never_what_has_its_address(self):
        ctx = SimpleNamespace(state=SimpleNamespace(input={"device_ip": "192.0.2.50"}.get), set_device_ip=mock.Mock())
        now = [0.0]
        ctx.finder = SimpleNamespace(poll=lambda: "192.0.2.77" if now[0] > 400 else None)
        with mock.patch.object(time, "sleep", side_effect=lambda seconds: now.__setitem__(0, now[0] + seconds)), \
                mock.patch.object(time, "monotonic", side_effect=lambda: now[0]), \
                mock.patch.object(output, "progress"), mock.patch.object(output, "show"), \
                mock.patch.object(prompts, "ping_ok", return_value=True), \
                mock.patch.object(prompts, "ask_choice", return_value=0) as asked:
            self.assertEqual(join.locate_device(ctx), "192.0.2.77")
        self.assertTrue(asked.called)
        ctx.set_device_ip.assert_called_once_with("192.0.2.77")



class OwnNetworkWatchTests(unittest.TestCase):
    """A device that cannot join raises its own network after a minute or two:
    the wait for it on the home network ends then, not when its time is out."""

    def waited(self, scans, own_network=("esphome-abcdef",), timeout=180.0):
        clock = [0.0]
        ctx = SimpleNamespace(state=SimpleNamespace(input=lambda key: "192.0.2.50"),
                              finder=SimpleNamespace(poll=lambda: None))
        with mock.patch.object(join.time, "monotonic", side_effect=lambda: clock[0]), \
                mock.patch.object(join.time, "sleep", side_effect=lambda s: clock.__setitem__(0, clock[0] + s)), \
                mock.patch.object(join.prompts, "find_ssid", side_effect=scans) as scanned, \
                mock.patch.object(join.output, "progress"), mock.patch.object(join.output, "progress_clear"):
            try:
                join.wait_for(ctx, lambda host: None, "ESPHome on your Wi-Fi", timeout=timeout,
                              own_network=own_network)
            except errors.Abort as exc:
                return exc, clock[0], scanned.call_count
        raise AssertionError("the wait ended with the device answering")

    def test_the_wait_ends_once_the_devices_own_network_is_up(self):
        stopped, at, scans = self.waited([None, None, "esphome-abcdef"])
        self.assertIsInstance(stopped, join.OwnNetworkUp)
        self.assertEqual(stopped.network, "esphome-abcdef")
        self.assertEqual(scans, 3, "every OWN_NETWORK_LOOK_EVERY seconds, not each look at the device")
        self.assertLess(at, 3 * join.OWN_NETWORK_LOOK_EVERY + 10)

    def test_with_none_up_the_wait_runs_its_time_out(self):
        stopped, at, _ = self.waited(lambda *a, **k: None)
        self.assertNotIsInstance(stopped, join.OwnNetworkUp)
        self.assertGreaterEqual(at, 180.0)

    def test_without_its_names_nothing_is_looked_for(self):
        stopped, _, scans = self.waited(AssertionError("scanned"), own_network=())
        self.assertNotIsInstance(stopped, join.OwnNetworkUp)
        self.assertEqual(scans, 0)


if __name__ == "__main__":
    unittest.main()
