"""From Sonoff's firmware to the installer
(tools/autoflash/routes/espressif/installer.py): the bridge, the stock
backup, and the installer reached on its own network and given the Wi-Fi."""
import collections
import hashlib
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.autoflash.test_records import efuse_with_mac
from tools.autoflash import detect, device, errors, firewall, helper_protocol, hostsys, join, kinds, output, prompts, records
from tools.autoflash import safety_locks, setup_network, state
from tools.autoflash.routes.espressif import helper, installer
from tools.autoflash.routes.espressif.helper import RECORD_PAST_IMAGE
from tools.autoflash.state import DONE, RunState
from tools.espressif import dump_stock_flash


# What the fakes below give where the helper answers: its /status, which
# setup_network.helper_answers knows it by, its page served or not.
HELPER = "bridge 5.0.0\nhome network: joined 192.0.2.51\n"

def sender_lines(exc):
    """What the sender really prints to stderr of a failure before the command went out."""
    import contextlib
    import io
    import tools.espressif.serve_tasmota_ota as sender
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        sender.report_failure(exc, False)
    return err.getvalue().splitlines()


class BridgeOnHomeNetworkTests(unittest.TestCase):
    """Bridge v4 joins the home network; D1 uploads there instead of asking."""

    def find(self, addresses, pages, timeout=10.0):
        from types import SimpleNamespace
        from unittest import mock

        polls = iter(addresses)
        ctx = SimpleNamespace(finder=SimpleNamespace(poll=lambda: next(polls, None)))
        clock = iter(range(0, 10_000, 2))
        with mock.patch.object(setup_network, "page", side_effect=lambda host, **_: pages.get(host)), \
             mock.patch.object(setup_network, "helper_answers", side_effect=lambda host, **_: pages.get(host) == HELPER), \
             mock.patch.object(time, "monotonic", side_effect=lambda: next(clock)), \
             mock.patch.object(time, "sleep"):
            return installer.bridge_on_home_network(ctx, timeout=timeout)

    def test_the_bridge_is_found_where_the_device_was(self):
        bridge = HELPER
        self.assertEqual(self.find([None, "192.0.2.51"], {"192.0.2.51": bridge}), "192.0.2.51")

    def test_stock_firmware_at_that_address_is_not_the_bridge(self):
        # Before the bridge starts, the device answers there with no web page.
        self.assertIsNone(self.find(["192.0.2.51"] * 20, {}))

    def test_no_device_on_the_network_falls_back_to_joining(self):
        self.assertIsNone(self.find([None] * 20, {}))

    def test_tasmota_there_is_not_the_bridge_unless_asked_for(self):
        tasmota = "<title>Tasmota</title> Tasmota 15.6.0 by Theo Arends"
        with mock.patch.object(installer, "tasmota_at_home", return_value="192.0.2.51"):
            self.assertIsNone(self.find(["192.0.2.51"] * 20, {"192.0.2.51": tasmota}))


class BackOnESPHomeTests(unittest.TestCase):
    """On a move from ESPHome the helper selects ESPHome for the next start
    until its first write, as it does Sonoff's firmware: a device back on it
    is sent the helper again by X3, never waited for."""

    def ctx(self, route):
        from types import SimpleNamespace
        state = SimpleNamespace(input={"device_ip": "192.0.2.51"}.get, mark=mock.Mock())
        return SimpleNamespace(state=state, finder=SimpleNamespace(poll=lambda: "192.0.2.51"))

    def test_back_on_esphome_on_a_move_from_it_it_is_sent_again_by_x3(self):
        from tools.autoflash import esphome, routes
        from tools.autoflash.routes.espressif import onward
        self.addCleanup(routes.apply_target, "tasmota", "sonoff")
        routes.apply_target("tasmota", "esphome")
        ctx = self.ctx("esphome")
        with mock.patch.object(installer, "back_on_sonoff", return_value=False), \
                mock.patch.object(esphome, "is_esphome", side_effect=[True, True]), \
                mock.patch.object(onward, "step_helper_from_esphome", return_value={"sends": 1}) as sent, \
                mock.patch.object(installer, "bridge_on_home_network", return_value="192.0.2.51"), \
                mock.patch.object(output, "tell"), mock.patch.object(output, "say"), \
                mock.patch.object(output, "log_only"):
            self.assertEqual(installer.gone_back(ctx), "esphome")
            self.assertEqual(installer.resend_if_gone_back(ctx), "192.0.2.51")
        sent.assert_called_once_with(ctx)
        self.assertEqual([call.args[:2] for call in ctx.state.mark.call_args_list], [("X3", "failed"), ("X3", "done")])

    def test_esphome_is_none_of_its_business_on_a_route_with_no_x3(self):
        from tools.autoflash import esphome, routes
        self.addCleanup(routes.apply_target, "tasmota", "sonoff")
        routes.apply_target("esphome", "sonoff")
        with mock.patch.object(installer, "back_on_sonoff", return_value=False), \
                mock.patch.object(esphome, "is_esphome", return_value=True) as asked:
            self.assertIsNone(installer.gone_back(self.ctx("sonoff")))
        asked.assert_not_called()


class BackOnSonoffTests(unittest.TestCase):
    """A power cut before the installer has done its work puts the device back on
    Sonoff's firmware, by design: the installer is sent again, not waited for."""

    def reach(self, running, sends=(None,), found=(None, "192.0.2.51"), waits=(None,)):
        from types import SimpleNamespace
        from unittest import mock

        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        state = RunState.open(Path(directory.name))
        state.set_input("device_ip", "192.0.2.51")
        state.set_input("stock_version", "1.2.0")  # as eWeLink gave it at A2
        ctx = self.ctx = SimpleNamespace(state=state, finder=SimpleNamespace(poll=lambda: "192.0.2.51"),
                                         web_password=None, esphome_login=None)
        found = iter(found)
        outcomes = iter(sends)

        def send(_):
            outcome = next(outcomes)
            if isinstance(outcome, Exception):
                raise outcome
            return {"seconds": 20}

        with mock.patch.object(setup_network, "page", return_value=None), \
             mock.patch.object(setup_network, "helper_answers", return_value=False), \
             mock.patch.object(installer, "bridge_on_home_network", side_effect=lambda *a, **k: next(found, None)), \
             mock.patch.object(detect, "identify",
                               **({"side_effect": running} if isinstance(running, list) else {"return_value": running})), \
             mock.patch.object(installer, "step_bridge", side_effect=send) as bridge, \
             mock.patch.object(installer, "wait_for_bridge", side_effect=list(waits)) as wait, \
             mock.patch.object(installer, "give_installer_wifi", return_value=None), \
             mock.patch.object(prompts, "find_ssid", return_value=None), \
             mock.patch.object(hostsys, "copy_to_clipboard", return_value=False), \
             mock.patch.object(prompts, "section"), mock.patch.object(output, "tell"), \
             mock.patch.object(output, "say"):
            try:
                address = installer.reach_bridge(ctx)
            except errors.Abort as exc:
                address = exc
        return address, bridge.call_count, wait.call_count, state

    def test_the_installer_is_sent_again_and_found(self):
        address, sent, waited, state = self.reach("sonoff")
        self.assertEqual((address, sent, waited), ("192.0.2.51", 1, 0))
        self.assertEqual(state.status("C2"), "done")
        self.assertEqual(self.ctx.bridge_sends, 1)   # counted for the run, against BRIDGE_SENDS

    def test_sent_and_not_back_on_sonoff_it_is_waited_for_not_sent_again(self):
        address, sent, waited, _ = self.reach(["sonoff"] + [None] * 10, sends=(None,) * 5, found=(None,) * 10)
        self.assertEqual((sent, waited), (1, 1))

    def test_a_send_cut_off_is_tried_again_three_times_in_all(self):
        failed = errors.Abort("the installer was not fully delivered")
        # Two cut off, the third gets there.
        address, sent, _, _ = self.reach("sonoff", sends=(failed, failed, None),
                                         found=(None, "192.0.2.51"))
        self.assertEqual((address, sent), ("192.0.2.51", 3))
        # Three cut off: it stops, with the reason, rather than go on for ever.
        address, sent, _, _ = self.reach("sonoff", sends=(failed,) * 5)
        self.assertIs(address, failed)
        self.assertEqual(sent, installer.BRIDGE_SENDS)

    def advice(self, said, reported=(), started=False, downloaded_from=None, listen_ip="192.0.2.10"):
        from types import SimpleNamespace
        from unittest import mock
        state = SimpleNamespace(input=lambda key: downloaded_from if key == installer.DOWNLOADED_FROM else None)
        ctx = SimpleNamespace(state=state, listen_ip=lambda: listen_ip)
        with mock.patch.object(output, "tool_said", side_effect=lambda text: any(text in s for s in said)), \
             mock.patch.object(firewall, "firewall_hint", return_value=["FIREWALL"]):
            return " ".join(installer.bridge_failure_advice(ctx, list(reported), started))

    def test_a_send_that_never_reached_ewelink_does_not_blame_the_firewall(self):
        # Seen against the real cloud: eWeLink's servers dropping connections
        # (SSL EOF), and the run said the firewall had kept the device out - of
        # a download it was never asked to make.
        import tools.espressif.serve_tasmota_ota as sender
        error = "ERROR: [SSL: UNEXPECTED_EOF_WHILE_READING] EOF occurred in violation of protocol"
        advice = self.advice([error, sender.NOT_SENT], reported=[error, sender.NOT_SENT])
        self.assertNotIn("FIREWALL", advice)
        self.assertIn("connection to eWeLink failed", advice)
        self.assertIn("try again in a few minutes", advice)

    def test_a_send_refused_before_the_command_says_only_that_nothing_was_sent(self):
        import tools.espressif.serve_tasmota_ota as sender
        refused = "ERROR: Device reports 1.3.0, expected 1.2.0; refusing"
        advice = self.advice([refused, sender.NOT_SENT], reported=[refused, sender.NOT_SENT])
        self.assertEqual(advice, "Nothing was sent to the device, so it keeps its Sonoff firmware.")

    def test_a_send_refused_for_a_device_of_no_kind_says_only_that_nothing_was_sent(self):
        # The sender's own output for it, through its own report_failure: a
        # change to its marker or its print is caught here.
        import tools.espressif.serve_tasmota_ota as sender
        for refused in (kinds.refusal("Device", "S26", kinds.SONOFF_S20.stock_model),
                        kinds.refusal("Device", None, kinds.SONOFF_POW_ELITE.stock_model)):
            with self.subTest(refused):
                tail = sender_lines(sender.KindRefused(refused))
                self.assertEqual(self.advice(tail, reported=tail),
                                 "Nothing was sent to the device, so it keeps its Sonoff firmware.")

    def test_only_the_sender_s_marker_makes_a_refusal_of_a_kind(self):
        # The same words from anything else are not one.
        import tools.espressif.serve_tasmota_ota as sender
        tail = sender_lines(sender.EwelinkError(kinds.refusal("Device", "S26", kinds.SONOFF_S20.stock_model)))
        self.assertNotIn(sender.REFUSED, tail)

    def test_a_command_sent_and_never_fetched_is_the_firewall(self):
        self.assertEqual(self.advice(["Upgrade command sent with owner-controlled private-LAN URLs."]), "FIREWALL")

    def test_a_device_that_downloaded_from_here_earlier_does_not_blame_the_firewall(self):
        # Seen in the fault suite: half the file served, then three sends the
        # device never asked for, each put down to the firewall.
        sent = ["Upgrade command sent with owner-controlled private-LAN URLs."]
        advice = self.advice(sent, downloaded_from="192.0.2.10")
        self.assertNotIn("FIREWALL", advice)
        self.assertIn("a firewall is not the cause", advice)
        self.assertIn("switch the device off and on", advice)

    def test_a_computer_on_a_new_address_since_the_download_may_still_be_the_firewall(self):
        sent = ["Upgrade command sent with owner-controlled private-LAN URLs."]
        self.assertEqual(self.advice(sent, downloaded_from="192.0.2.10", listen_ip="192.0.2.11"), "FIREWALL")

    def test_a_command_ewelink_turned_down_otherwise_does_not_blame_the_firewall(self):
        advice = self.advice(["Cloud: upgrade command rejected (error 406)",
                              "ERROR: Cloud rejected upgrade command: error 406"])
        self.assertNotIn("FIREWALL", advice)
        self.assertIn("eWeLink turned the command to fetch the installer down", advice)

    def test_a_device_busy_with_an_update_cut_off_is_to_be_switched_off_and_on(self):
        # The Beken S61 answers so (error 410); the S60 leaves eWeLink instead.
        advice = self.advice(["Cloud: upgrade command rejected (error 410)"])
        self.assertIn("still busy with an update", advice)
        self.assertIn("switch the device off and on", advice)

    def test_what_a_switch_off_and_on_would_fix(self):
        from types import SimpleNamespace
        from unittest import mock
        for said, downloaded_from, expected in ((["rejected (error 410)"], None, True),
                                                (["Device is offline in eWeLink; refusing"], None, True),
                                                (["Upgrade command sent"], "192.0.2.10", True),
                                                (["Upgrade command sent"], None, False)):
            state = SimpleNamespace(input=lambda key, d=downloaded_from: d if key == installer.DOWNLOADED_FROM else None)
            ctx = SimpleNamespace(state=state, listen_ip=lambda: "192.0.2.10")
            with mock.patch.object(output, "tool_said", side_effect=lambda text, s=said: any(text in x for x in s)):
                self.assertIs(installer.needs_power_cycle(ctx), expected, said)

    def test_offline_and_cut_off_sends_keep_their_own_advice(self):
        self.assertIn("eWeLink does not see the device", self.advice(["Device is offline in eWeLink; refusing"]))
        self.assertIn("stopped part way", self.advice(["Served /user1.bin"], started=True))

    def test_a_failed_send_is_followed_by_the_next_though_the_device_is_quiet(self):
        # Seen in the fault suite: a send refused (the device offline in eWeLink),
        # then the device not answering here for a moment - and the run asked the
        # person to join an installer network that was never raised.
        failed = errors.Abort("eWeLink does not see the device")
        address, sent, waited, _ = self.reach(["sonoff"] + [None] * 10, sends=(failed, None),
                                              found=(None, "192.0.2.51"))
        self.assertEqual((address, sent, waited), ("192.0.2.51", 2, 0))

    def test_back_on_sonoff_after_every_send_stops_asking_after_three(self):
        # Sent, but the device went back each time (its power keeps going): after
        # three it falls through to the usual wait, which says what is wrong.
        address, sent, waited, _ = self.reach("sonoff", sends=(None,) * 5, found=(None,) * 10)
        self.assertEqual((sent, waited), (3, 1))

    def test_back_on_sonoff_while_waiting_sends_it_again(self):
        # A power cut during the backup, once the run was waiting for the
        # installer's own network: the installer is gone, so it is sent again.
        address, sent, waited, state = self.reach([None, "sonoff"], waits=(installer.BACK_ON_SONOFF,),
                                                  found=(None, "192.0.2.51"))
        self.assertEqual((address, sent, waited), ("192.0.2.51", 1, 1))
        self.assertEqual(state.status("C2"), "done")

    def test_a_run_started_on_the_installer_says_to_start_again(self):
        # It has none of eWeLink's details, so cannot send the installer again.
        from unittest import mock
        with mock.patch.object(state.RunState, "input",
                               side_effect=lambda self, key: {"device_ip": "192.0.2.51"}.get(key),
                               autospec=True):
            address, sent, _, _ = self.reach("sonoff")
        self.assertIsInstance(address, errors.Abort)
        self.assertIn("--new", str(address))
        self.assertEqual(sent, 0)

    def test_anything_else_is_waited_for_as_before(self):
        address, sent, waited, _ = self.reach(None)
        self.assertEqual((sent, waited), (0, 1))


class BridgeScreenTests(unittest.TestCase):
    """What reaching the bridge shows goes once it is reached: its network
    joined, the instructions to join it are done with (output.until_done)."""

    def screen(self, waits, resend=None):
        import io
        import os
        from types import SimpleNamespace
        from tools.repo import unattended_run

        class Terminal(io.StringIO):
            def isatty(self):
                return True
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        ctx = SimpleNamespace(state=RunState.open(Path(directory.name)))
        terminal = Terminal()
        with mock.patch("sys.stdout", terminal), mock.patch.object(output, "colour_ok", return_value=True), \
             mock.patch("shutil.get_terminal_size", return_value=os.terminal_size((100, 40))), \
             mock.patch.object(installer, "bridge_answers", return_value=False), \
             mock.patch.object(installer, "bridge_on_home_network", return_value=None), \
             mock.patch.object(installer, "resend_if_gone_back", side_effect=resend or (lambda ctx: None)), \
             mock.patch.object(prompts, "find_ssid", return_value="autoflash-recovery-ABCD"), \
             mock.patch.object(installer, "give_installer_wifi", return_value=None), \
             mock.patch.object(installer, "wait_for_bridge",
                               side_effect=waits if callable(waits) else list(waits)):
            output.start(Path(directory.name) / "run.log", verbose=False)
            output.stage_begin(7, "Backing up Sonoff firmware")
            try:
                installer.reach_bridge(ctx)
                output.stage_end("stopped")   # stopped all the same: what is left shows
            except errors.Abort:
                output.stage_end("stopped")
            finally:
                output.finish()
        screen = unattended_run.Screen(100, 40)
        screen.feed(terminal.getvalue().replace("\n", "\r\n"))
        return screen.render(colour=False), (Path(directory.name) / "run.log").read_text(encoding="utf-8")

    def test_the_instructions_and_the_waits_go_once_the_bridge_is_reached(self):
        screen, log = self.screen([installer.BACK_ON_SONOFF, installer.BACK_ON_SONOFF, setup_network.SETUP_HOST])
        self.assertNotIn("Join the installer's Wi-Fi network", screen)
        self.assertNotIn("While waiting", screen)
        self.assertIn("Join the installer's Wi-Fi network", log)        # the log keeps them
        self.assertEqual(log.count("went back to its Sonoff firmware."), 1)   # said once, then
        self.assertIn("went back to its Sonoff firmware again", log)  # only noted

    def test_back_on_sonoff_the_instructions_go_until_the_bridge_is_back(self):
        # The bridge's network gone with it, joining it is no longer to do;
        # given again once the installer has made it again. Kept, they stood
        # above the installer sent again (the fault suite's C3fb:outage-5).
        import sys
        from tools.repo import unattended_run

        def joins_shown():
            screen = unattended_run.Screen(100, 40)
            screen.feed(sys.stdout.getvalue().replace("\n", "\r\n"))
            return screen.render(colour=False).count("Join the installer's Wi-Fi network")
        sending, waiting = [], []

        def resend(ctx):
            sending.append(joins_shown())   # as the installer is sent again
            return None

        def wait(ctx, network, **kwargs):
            waiting.append(joins_shown())
            return [installer.BACK_ON_SONOFF, setup_network.SETUP_HOST][len(waiting) - 1]
        self.screen(wait, resend=resend)
        self.assertEqual(sending, [0, 0])   # not while it is sent again
        self.assertEqual(waiting, [1, 1])   # asked again once back, never twice over

    def test_they_stay_when_the_wait_stops_the_stage(self):
        screen, _ = self.screen([errors.Abort("the bridge never appeared")])
        self.assertIn("Join the installer's Wi-Fi network", screen)


class WaitForBridgeTests(unittest.TestCase):
    """While waiting for the bridge's own network, a late join of the home one
    must still be noticed: the bridge then never raises its own."""

    def wait(self, addresses, pages, timeout=60.0, gone_back=None, answering=True, told=None, in_the_air=()):
        from types import SimpleNamespace
        from unittest import mock

        polls = iter(addresses)
        ctx = SimpleNamespace(finder=SimpleNamespace(poll=lambda: next(polls, None)),
                              state=SimpleNamespace(input=lambda key: "192.0.2.51"))
        clock = iter(range(5_000, 105_000, 2))   # a computer up a while
        with mock.patch.object(setup_network, "page", side_effect=lambda host, **_: pages.get(host)), \
             mock.patch.object(setup_network, "helper_answers", side_effect=lambda host, **_: pages.get(host) == HELPER), \
             mock.patch.object(time, "monotonic", side_effect=lambda: next(clock)), \
             mock.patch.object(time, "sleep"), \
             mock.patch.object(hostsys, "ping_ok", return_value=answering), \
             mock.patch.object(prompts, "scan_wifi_ssids", return_value=list(in_the_air)), \
             mock.patch.object(output, "tell", side_effect=lambda line: (told if told is not None else []).append(line)), \
             mock.patch.object(output, "say"):
            return installer.wait_for_bridge(ctx, "autoflash-recovery-CDEF", timeout=timeout,
                                                 gone_back=gone_back)

    def test_a_late_join_of_the_home_network_is_taken(self):
        bridge = HELPER
        self.assertEqual(
            self.wait([None, None, "192.0.2.51"], {"192.0.2.51": bridge}), "192.0.2.51"
        )

    def test_joining_the_bridge_network_still_works(self):
        bridge = HELPER
        self.assertIsNone(self.wait([None] * 50, {setup_network.SETUP_HOST: bridge}))

    def test_a_device_gone_back_to_sonoffs_firmware_ends_the_wait(self):
        self.assertEqual(self.wait([None] * 100, {}, timeout=600.0, gone_back=lambda: True),
                         installer.BACK_ON_SONOFF)

    def test_nothing_at_the_devices_address_is_told_to_switch_it_off_and_on(self):
        # Sonoff's firmware, its Wi-Fi gone while it started, stays off it.
        told = []
        with self.assertRaises(errors.Abort):
            self.wait([None] * 500, {}, timeout=400.0, answering=False, told=told)
        self.assertIn("switch it off and on", " ".join(told))
        self.assertEqual(sum("No answer from the device" in line for line in told), 1)   # once, not each look
        told = []
        with self.assertRaises(errors.Abort):
            self.wait([None] * 500, {}, timeout=400.0, answering=True, told=told)
        self.assertNotIn("switch it off and on", " ".join(told))  # something is there

    def test_the_installers_own_network_in_the_air_is_never_told_to_switch_it_off_and_on(self):
        # Fine on its own network, waiting to be joined: nothing answers at its
        # home address, and it needs no restart.
        told = []
        with self.assertRaises(errors.Abort):
            self.wait([None] * 500, {}, timeout=400.0, answering=False, told=told,
                      in_the_air=("Home-2G", "autoflash-recovery-CDEF"))
        self.assertNotIn("No answer from the device", " ".join(told))

    def test_neither_in_time_stops_with_a_reason(self):
        with self.assertRaisesRegex(errors.Abort, "did not appear on your network"):
            self.wait([None] * 50, {}, timeout=20.0)


class TasmotaAtHomeTests(unittest.TestCase):
    """Tasmota found on the home network, and the name it goes by kept - one
    it keeps, not the run's for it part way through."""

    def found(self, hostname):
        from types import SimpleNamespace
        inputs = {}
        ctx = SimpleNamespace(finder=SimpleNamespace(poll=lambda: "192.0.2.51"),
                              state=SimpleNamespace(set_input=inputs.__setitem__, input=inputs.get),
                              set_device_ip=lambda ip: inputs.__setitem__("device_ip", ip))
        client = mock.Mock()
        client.command.return_value = {"StatusNET": {"Hostname": hostname}}
        with mock.patch.object(setup_network, "page", return_value="<title>Tasmota</title>"), \
             mock.patch.object(device, "Device", return_value=client), \
             mock.patch.object(output, "say"):
            self.assertEqual(installer.tasmota_at_home(ctx), "192.0.2.51")
        return inputs.get("device_name")

    def test_tasmotas_own_name_is_kept(self):
        self.assertEqual(self.found("tasmota-ABCDEF-1234"), "tasmota-ABCDEF-1234")

    def test_the_runs_name_for_it_part_way_is_not(self):
        self.assertIsNone(self.found("autoflash-recovery-CDEF"))


class OwnNetworkJoinedTests(unittest.TestCase):
    """The installer's own network joined: recorded for the report, and the
    installer given the Wi-Fi there (give_installer_wifi)."""

    def join(self, given, resent=(None,)):
        from types import SimpleNamespace
        inputs = {"device_kind": "sonoff-s60"}
        ctx = SimpleNamespace(state=SimpleNamespace(set_input=inputs.__setitem__, input=inputs.get))
        with mock.patch.object(installer, "resend_if_gone_back", side_effect=resent), \
             mock.patch.object(prompts, "find_ssid", return_value="autoflash-recovery-CDEF"), \
             mock.patch.object(installer, "ask_to_join_bridge"), \
             mock.patch.object(installer, "wait_for_bridge", return_value=None), \
             mock.patch.object(installer, "give_installer_wifi", return_value=given) as gave, \
             mock.patch.object(output, "mark"), mock.patch.object(output, "rewind"), \
             mock.patch.object(output, "tell"):
            found = installer.join_bridge(ctx)
        self.assertEqual(gave.call_args.args, (ctx, "autoflash-recovery-CDEF"))
        self.assertTrue(callable(gave.call_args.kwargs["gone_back"]))   # its own wait looks for it gone back too
        # Whether the run stops once it reaches the installer, asked as
        # require_joinable decides it: for the run's firmware.
        with mock.patch.object(installer.wifi_security, "stops_for", return_value=True) as stops_for:
            self.assertTrue(gave.call_args.kwargs["stops"]("the helper"))
        stops_for.assert_called_once_with(ctx, "the helper")
        return found, inputs

    def test_the_bridges_own_network_asked_for_is_recorded_as_the_installer_not_joining(self):
        found, inputs = self.join(None)
        self.assertEqual(found, setup_network.SETUP_HOST)   # carried on through it
        self.assertEqual(inputs[join.OWN_NETWORK], [join.NOT_JOINED])

    def test_given_the_wifi_there_it_is_found_on_the_home_network(self):
        self.assertEqual(self.join("192.0.2.52")[0], "192.0.2.52")

    def test_gone_back_to_sonoff_as_it_was_given_the_wifi_it_is_sent_again(self):
        # Restarted as it tried the details, the installer gave the device
        # back to Sonoff's firmware (seen in the emulator): sent again.
        found, _ = self.join(installer.BACK_ON_SONOFF, resent=(None, "192.0.2.53"))
        self.assertEqual(found, "192.0.2.53")


class GiveInstallerWifiTests(unittest.TestCase):
    """On its own network, the installer is given the home Wi-Fi to join
    (POST /wifi): the details this run holds, or those given in advance, or
    typed; it is then found on the home network, or back on its own, where it
    says why it did not join."""

    class Helper:
        def __init__(self, outcomes, given=("not joined: no network of that name",), writes=True):
            self.outcomes, self.answers, self.writes_ = list(outcomes), list(given), writes
            self.sent = []

        def __call__(self, host, **_):
            self.host = host
            return self

        def writes(self):
            return self.writes_

        def give_wifi(self, ssid, password):
            self.sent.append((ssid, password))
            outcome = self.outcomes.pop(0)
            if isinstance(outcome, Exception):
                raise outcome
            return "Trying them for 20 s"

        def given(self, tries=3):
            # Each answer in turn, the last for every look after it.
            answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
            if isinstance(answer, Exception):
                raise answer
            return answer

    def give(self, helper, *, held=None, env=None, home=(None,), back=(None,), typed=(), unattended=True,
             stops=None):
        from types import SimpleNamespace
        remembered = []
        ctx = SimpleNamespace(held_wifi=lambda: held, remember_wifi=lambda *a: remembered.append(a))
        home, back, typed = iter(home), iter(back), iter(typed)
        with mock.patch.object(installer, "Helper", helper), \
             mock.patch.object(installer.credentials, "get", side_effect=lambda key: (env or {}).get(key)), \
             mock.patch.object(prompts, "UNATTENDED", unattended), \
             mock.patch.object(installer, "ask_wifi_to_give", side_effect=lambda: next(typed, None)) as asked, \
             mock.patch.object(installer, "bridge_on_home_network", side_effect=lambda *a, **k: next(home)), \
             mock.patch.object(installer, "ask_to_join_bridge") as rejoin, \
             mock.patch.object(installer, "wait_for_bridge", side_effect=lambda *a, **k: next(back)), \
             mock.patch.object(installer, "back_to_usual_wifi") as went_home, \
             mock.patch.object(output, "tell") as told, mock.patch.object(output, "say") as said, \
             mock.patch.object(output, "private"), mock.patch.object(output, "event"):
            found = installer.give_installer_wifi(ctx, "autoflash-recovery-CDEF",
                                                  **({"stops": stops} if stops else {}))
        self.told = [str(call.args[0]) for call in told.call_args_list + said.call_args_list]
        return found, remembered, asked.call_count, rejoin.call_count, went_home.call_count

    def give_with(self, helper, gone_back, *, held=None):
        from types import SimpleNamespace
        ctx = SimpleNamespace(held_wifi=lambda: held, remember_wifi=lambda *a: None)
        with mock.patch.object(installer, "Helper", helper), \
             mock.patch.object(prompts, "UNATTENDED", True), \
             mock.patch.object(installer, "bridge_on_home_network", return_value=None), \
             mock.patch.object(installer, "ask_to_join_bridge"), mock.patch.object(installer, "back_to_usual_wifi"), \
             mock.patch.object(output, "tell"), mock.patch.object(output, "say"), \
             mock.patch.object(output, "private"), mock.patch.object(output, "event"):
            return (installer.give_installer_wifi(ctx, "autoflash-recovery-CDEF", gone_back=gone_back),)

    def test_the_details_held_are_given_and_the_installer_found_at_home(self):
        helper = self.Helper([None])
        found, remembered, asked, rejoined, went_home = self.give(helper, held=("Home-2G", "a secret"),
                                                                   home=("192.0.2.52",))
        self.assertEqual(found, "192.0.2.52")
        self.assertEqual(helper.sent, [("Home-2G", "a secret")])
        self.assertEqual((remembered, asked, rejoined, went_home), ([], 0, 0, 1))
        self.assertFalse(any("a secret" in line for line in self.told))   # never shown

    def test_those_given_in_advance_are_kept_for_the_run_once_they_join(self):
        helper = self.Helper([None])
        found, remembered, *_ = self.give(helper, env={"AUTOFLASH_WIFI_SSID": "Given-2G"}, home=("192.0.2.52",))
        self.assertEqual(found, "192.0.2.52")
        self.assertEqual(helper.sent, [("Given-2G", "")])   # no password given: an open network
        self.assertEqual(remembered, [("Given-2G", "")])

    def test_the_details_are_kept_out_of_the_log_and_given_to_the_installer_on_its_network(self):
        helper = self.Helper([None])
        with mock.patch.object(output, "private") as private, \
                mock.patch.object(installer, "bridge_on_home_network", return_value="192.0.2.52") as home:
            from types import SimpleNamespace
            ctx = SimpleNamespace(held_wifi=lambda: ("Home-2G", "a secret"), remember_wifi=lambda *a: None)
            with mock.patch.object(installer, "Helper", helper), mock.patch.object(installer, "back_to_usual_wifi"), \
                    mock.patch.object(output, "tell"), mock.patch.object(output, "say"), mock.patch.object(output, "event"):
                installer.give_installer_wifi(ctx, "autoflash-recovery-CDEF")
        private.assert_any_call("Home-2G", "wifi-name")
        private.assert_any_call("a secret", "wifi-password")
        self.assertEqual(helper.host, installer.setup_network.SETUP_HOST)
        home.assert_called_once_with(ctx, timeout=installer.GIVEN_WAIT)

    def test_with_someone_there_it_gives_up_after_its_rounds(self):
        helper = self.Helper([None] * 5, given=["not joined: no network of that name"] * 5)
        typed = [("Home-2G", f"try {n}") for n in range(5)]
        found, _, asked, rejoined, _ = self.give(helper, held=("Home-2G", "old"), home=(None,) * 5,
                                                 back=(None,) * 5, typed=typed, unattended=False)
        self.assertIsNone(found)
        self.assertEqual(len(helper.sent), installer.GIVE_ROUNDS)
        self.assertEqual((asked, rejoined), (installer.GIVE_ROUNDS - 1, installer.GIVE_ROUNDS))

    def test_with_none_held_or_given_someone_there_is_asked(self):
        from types import SimpleNamespace
        ctx = SimpleNamespace(held_wifi=lambda: None)
        with mock.patch.object(installer.credentials, "get", return_value=None), \
                mock.patch.object(prompts, "UNATTENDED", False), \
                mock.patch.object(installer, "ask_wifi_to_give", return_value=("Home-2G", "typed")) as asked:
            self.assertEqual(installer.wifi_to_give(ctx), ("Home-2G", "typed"))
        asked.assert_called_once_with()
        given = {"AUTOFLASH_WIFI_SSID": "Given-2G", "AUTOFLASH_WIFI_PASSWORD": "given"}
        with mock.patch.object(installer.credentials, "get", side_effect=given.get):
            self.assertEqual(installer.wifi_to_give(ctx), ("Given-2G", "given"))

    def test_details_to_be_typed_are_asked_for_over_those_given_in_advance(self):
        # --wifi, as Context.wifi takes it: the attended suite types them so.
        from types import SimpleNamespace
        ctx = SimpleNamespace(held_wifi=lambda: None, args=SimpleNamespace(wifi=True))
        given = {"AUTOFLASH_WIFI_SSID": "Given-2G", "AUTOFLASH_WIFI_PASSWORD": "given"}
        with mock.patch.object(installer.credentials, "get", side_effect=given.get), \
                mock.patch.object(prompts, "UNATTENDED", False), \
                mock.patch.object(installer, "ask_wifi_to_give", return_value=("Home-2G", "typed")):
            self.assertEqual(installer.wifi_to_give(ctx), ("Home-2G", "typed"))

    def test_unattended_with_none_to_give_it_carries_on_through_its_network(self):
        helper = self.Helper([])
        self.assertEqual(self.give(helper)[0], None)
        self.assertEqual(helper.sent, [])

    def test_an_installer_before_the_helper_is_given_nothing(self):
        helper = self.Helper([], writes=False)
        self.assertIsNone(self.give(helper, held=("Home-2G", "a secret"))[0])
        self.assertEqual(helper.sent, [])

    def test_not_joined_it_is_joined_again_and_says_why(self):
        helper = self.Helper([None])
        found, _, asked, rejoined, _ = self.give(helper, held=("Home-2G", "a secret"))
        self.assertIsNone(found)
        self.assertEqual((asked, rejoined), (0, 1))   # unattended: nobody to type others
        self.assertIn("    The installer is not on 'Home-2G': no network of that name.", self.told)
        self.assertIn("    Carrying on through the installer's own network.", self.told)

    def test_joined_where_nothing_reaches_it_it_says_so(self):
        # A guest network, say (issue #20): joined, but this computer never
        # found it there; the installer takes the details back and raises
        # its own network again.
        helper = self.Helper([None], given=("not joined: it joined, but nothing reached it there, as on a guest "
                                            "network",))
        found, *_ = self.give(helper, held=("Home-2G", "a secret"))
        self.assertIsNone(found)
        self.assertIn("    The installer is not on 'Home-2G': it joined, but nothing reached it there, as on a "
                      "guest network.", self.told)

    def test_not_joined_as_its_network_offers_wpa3_alone_it_says_what_to_do(self):
        # A helper whose own Wi-Fi joins no such network (HELPER_JOINS_WPA3 0).
        from tools.autoflash import helper_protocol
        helper = self.Helper([None], given=(helper_protocol.GIVEN_WPA3_ONLY,))
        found, *_ = self.give(helper, held=("Home-2G", "a secret"))
        self.assertIsNone(found)
        self.assertIn("    The installer is not on 'Home-2G': it offers WPA3 alone, which the installer cannot "
                      "join; set your router to accept WPA2 too (often called WPA2/WPA3 or transition mode), or "
                      "give it another network.", self.told)

    def test_not_joined_where_the_run_stops_for_that_network_it_does_not_say_it_carries_on(self):
        # Seen: "Carrying on through the installer's own network." just
        # before the run stopped, the firmware unable to join WPA3 alone
        # either (wifi_security.require_joinable): its reason comes next.
        from tools.autoflash import helper_protocol
        helper = self.Helper([None], given=(helper_protocol.GIVEN_WPA3_ONLY,))
        asked = []
        found, *_ = self.give(helper, held=("Home-2G", "a secret"), stops=lambda h: asked.append(h) or True)
        self.assertIsNone(found)
        self.assertEqual(asked, [helper])
        self.assertTrue(any("it offers WPA3 alone" in line for line in self.told))
        self.assertFalse(any("Carrying on" in line for line in self.told), self.told)
        # A firmware that joins it, the run going on: said.
        self.give(self.Helper([None], given=(helper_protocol.GIVEN_WPA3_ONLY,)), held=("Home-2G", "a secret"),
                  stops=lambda h: False)
        self.assertIn("    Carrying on through the installer's own network.", self.told)

    def test_details_typed_again_not_taken_where_the_run_stops_it_does_not_say_it_carries_on(self):
        # Attended: the first round learned WPA3 alone, the second's details
        # never reached the installer (HelperError). The run stops for the
        # first's all the same, so nothing carries on there either.
        from tools.autoflash import helper_protocol
        for stops, carries_on in ((True, False), (False, True)):
            with self.subTest(stops=stops):
                helper = self.Helper([None, helper_protocol.HelperError("gone")],
                                     given=(helper_protocol.GIVEN_WPA3_ONLY,))
                found, *_ = self.give(helper, held=("Home-2G", "a secret"), typed=(("Home-2G", "again"),),
                                      unattended=False, stops=lambda h: stops)
                self.assertIsNone(found)
                taken = [line for line in self.told if "did not take them" in line]
                self.assertEqual(len(taken), 1, self.told)
                self.assertEqual(any("carrying on" in line.lower() for line in self.told), carries_on, self.told)

    def test_not_joined_as_its_network_requires_protected_management_frames_it_says_what_to_do(self):
        # A helper whose own Wi-Fi joins no such network (HELPER_JOINS_PMF 0).
        from tools.autoflash import helper_protocol
        helper = self.Helper([None], given=(helper_protocol.GIVEN_PMF_REQUIRED,))
        found, *_ = self.give(helper, held=("Home-2G", "a secret"))
        self.assertIsNone(found)
        self.assertIn("    The installer is not on 'Home-2G': it requires protected management frames, which the "
                      "installer cannot join; set your router's protected management frames (PMF, or 802.11w) to "
                      "optional rather than required, or give it another network.", self.told)

    def test_joined_late_it_is_found_as_this_computer_waits_to_join_its_network(self):
        found, *_ = self.give(self.Helper([None]), held=("Home-2G", "a secret"), back=("192.0.2.53",))
        self.assertEqual(found, "192.0.2.53")

    def test_with_someone_there_others_are_asked_for_until_they_join(self):
        helper = self.Helper([None, None])
        found, remembered, asked, rejoined, _ = self.give(helper, held=("Home-2G", "old"), home=(None, "192.0.2.52"),
                                                          typed=(("Home-2G", "new"),), unattended=False)
        self.assertEqual(found, "192.0.2.52")
        self.assertEqual(helper.sent, [("Home-2G", "old"), ("Home-2G", "new")])
        self.assertEqual((asked, rejoined), (1, 1))
        self.assertEqual(remembered, [])   # this run held details already, which it keeps

    def test_details_refused_are_asked_for_again(self):
        from tools.autoflash.helper_protocol import Refused
        helper = self.Helper([Refused("A Wi-Fi name is 1 to 32 bytes"), None])
        found, _, asked, _, _ = self.give(helper, held=("x" * 40, ""), home=("192.0.2.52",),
                                          typed=(("Home-2G", "a secret"),), unattended=False)
        self.assertEqual(found, "192.0.2.52")
        self.assertEqual(asked, 1)
        self.assertIn("    The installer is not on '" + "x" * 40 + "': it refused them (A Wi-Fi name is 1 to 32 bytes).",
                      self.told)

    def test_given_on_its_page_as_asked_it_is_found_on_the_home_network(self):
        # The person types them on its page, then answers no to typing them
        # here: carried on through its own network, the run lost it as it
        # left for the home Wi-Fi.
        helper = self.Helper([], given=("trying",))
        found, remembered, asked, rejoined, went_home = self.give(helper, typed=(None,), home=("192.0.2.52",),
                                                                   unattended=False)
        self.assertEqual(found, "192.0.2.52")
        self.assertEqual((helper.sent, remembered, asked, rejoined, went_home), ([], [], 1, 0, 1))
        self.assertIn("    The installer joined the Wi-Fi typed on its page, at 192.0.2.52.", self.told)

    def test_gone_from_its_network_as_it_tries_those_given_on_its_page_it_is_looked_for_at_home(self):
        from tools.autoflash.helper_protocol import NoAnswer
        helper = self.Helper([], given=(NoAnswer("the helper did not answer"),))
        found, *_ = self.give(helper, typed=(None,), home=("192.0.2.52",), unattended=False)
        self.assertEqual(found, "192.0.2.52")

    def test_given_on_its_page_and_not_joined_it_says_why_and_asks_again(self):
        helper = self.Helper([], given=("trying", "not joined: no network of that name", "trying"))
        found, _, asked, rejoined, went_home = self.give(helper, typed=(None, None), home=(None, "192.0.2.52"),
                                                         back=(None,), unattended=False)
        self.assertEqual(found, "192.0.2.52")
        self.assertEqual((helper.sent, asked, rejoined, went_home), ([], 2, 1, 2))
        self.assertIn("    The installer is not on the Wi-Fi typed on its page: no network of that name.", self.told)

    def test_back_on_sonoff_as_its_network_is_waited_for_again_it_says_so_to_its_caller(self):
        gone_back = mock.Mock(return_value=True)
        helper = self.Helper([None])
        with mock.patch.object(installer, "wait_for_bridge", return_value=installer.BACK_ON_SONOFF) as waited:
            found, *_ = self.give_with(helper, gone_back, held=("Home-2G", "a secret"))
        self.assertEqual(found, installer.BACK_ON_SONOFF)
        self.assertIs(waited.call_args.kwargs["gone_back"], gone_back)

    def test_declined_with_nothing_given_on_its_page_it_carries_on_through_its_network(self):
        for said in (None, "not joined: no network of that name"):   # none given, or an earlier try's
            with self.subTest(said=said):
                helper = self.Helper([], given=(said,))
                found, _, asked, _, went_home = self.give(helper, typed=(None,), unattended=False)
                self.assertIsNone(found)
                self.assertEqual((asked, went_home), (1, 0))

    def test_declined_it_carries_on_through_its_network(self):
        helper = self.Helper([None])
        found, *_ = self.give(helper, held=("Home-2G", "a secret"), typed=(None,), unattended=False)
        self.assertIsNone(found)
        self.assertEqual(len(helper.sent), 1)

    def test_an_installer_that_does_not_take_them_is_not_asked_again(self):
        from tools.autoflash.helper_protocol import NoAnswer
        helper = self.Helper([NoAnswer("timed out")])
        self.assertIsNone(self.give(helper, held=("Home-2G", "a secret"), unattended=False)[0])
        self.assertEqual(len(helper.sent), 1)


class StockBackupTests(unittest.TestCase):
    """D1 keeps the device's whole flash through the bridge before writing Tasmota."""

    REPORT = {"size": 8, "sha256": "0" * 64, "partition_table_md5_valid": True,
              "partitions": [], "otadata_selects": "ota_0"}
    MAC = "58:cf:79:01:02:03"
    RECORD_AT = 0x2A0000 + RECORD_PAST_IMAGE   # past the image, its Wi-Fi sector and one more
    INFO = {"own image": "0x210000 to 0x2a0000", "running slot": "ota_1 at 0x210000, 0x1f0000 bytes",
            "run record": f"0x{RECORD_AT:x}"}

    def setUp(self):
        from types import SimpleNamespace
        self.records = records
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        patch = mock.patch.object(records, "DEVICES", Path(self.dir.name))
        patch.start()
        self.addCleanup(patch.stop)
        self.inputs = {"stock_version": "1.2.0", "device_mac": self.MAC, "device_kind": "sonoff-s60"}
        self.captures = {}
        state = SimpleNamespace(input=lambda key, default=None: self.inputs.get(key, default),
                                set_input=self.inputs.__setitem__, capture=self.captures.__setitem__)
        self.ctx = SimpleNamespace(state=state, args=SimpleNamespace(no_backup=False))
        unread = mock.patch.object(installer, "require_known_layout")  # its own tests: StockLayoutTests
        self.layout_checked = unread.start()
        self.addCleanup(unread.stop)
        recorded = mock.patch.object(installer, "keep_record")   # its own tests: RecordKeptTests
        self.recorded = recorded.start()
        self.addCleanup(recorded.stop)
        held = mock.patch.object(helper, "hold_settings", return_value=None)   # its own tests: test_sonoff_kept.py
        self.held = held.start()
        self.addCleanup(held.stop)
        whole = mock.patch.object(helper, "fallback_is_sonoff", return_value=True)   # what it would restart into
        self.sonoffs = whole.start()
        self.addCleanup(whole.stop)
        # Where the helper says its image is: the record a sector past it.
        info = mock.patch.object(installer.Helper, "info", return_value=dict(self.INFO))
        info.start()
        self.addCleanup(info.stop)
        self.dump = (b"F" * 8, efuse_with_mac(self.MAC), dict(self.REPORT))
        self.reached = "192.0.2.51"  # where reach_bridge finds the installer again

    def back_up(self, reads, answers=(1,)):
        """Run the backup with each read in turn returning or raising `reads`,
        and the failure menu answered with `answers` (0 again, 1 without)."""
        from tools.autoflash.prompts import QuitRun
        outcomes, replies = iter(reads), iter(answers)
        asked = []
        self.read_from = []

        self.kept_seen = []

        def read(host, progress=None, kept=None):
            self.read_from.append(host)
            self.kept_seen.append(kept)
            outcome = next(outcomes)
            if callable(outcome):
                outcome = outcome(kept)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome

        def ask(question, options, help_lines=()):
            asked.append(options)
            reply = next(replies)
            if reply == "quit":
                raise QuitRun(130)
            return reply

        with mock.patch.object(dump_stock_flash, "read_dump", side_effect=read), \
             mock.patch.object(installer, "reach_bridge", return_value=self.reached), \
             mock.patch.object(prompts, "ask_choice", side_effect=ask), \
             mock.patch.object(prompts, "section") as self.section, \
             mock.patch.object(output, "say"):
            installer.back_up_stock(self.ctx, "192.0.2.51")
        return asked

    def test_the_backup_is_kept_under_the_devices_mac(self):
        self.assertEqual(self.back_up([self.dump]), [])
        saved = self.records.backup_dir(self.MAC)
        self.assertEqual((saved / "flash.bin").read_bytes(), b"F" * 8)
        self.assertIn("write_flash 0x0 flash.bin", (saved / "README.txt").read_text())
        self.assertIn("sonoff-backup", self.inputs["stock_backup"])
        self.assertEqual(self.records.read_device(self.MAC)["stock_version"], "1.2.0")

    def test_the_identity_is_checked_on_the_backup_as_read(self):
        from tools.autoflash.routes.espressif import identity
        with mock.patch.object(identity, "check_backup") as checked:
            self.back_up([self.dump])
        checked.assert_called_once_with(self.ctx, self.dump[0], self.dump[1])

    def test_the_identity_is_checked_at_c3_on_every_route_through_the_helper(self):
        # The check came with the backup read through the earlier installer:
        # every route through the helper reads it at the same step, C3.
        from tools.autoflash.routes import espressif
        for firmware, source in (("tasmota", "sonoff"), ("esphome", "sonoff"), ("tasmota", "installer"),
                                 ("esphome", "installer"), ("sonoff", "installer")):
            with self.subTest(firmware=firmware, source=source):
                steps = {step: handler for step, _, handler in espressif.steps_for(firmware, source)}
                self.assertIs(steps["C3"], installer.step_backup)

    def test_one_failed_read_is_retried(self):
        self.back_up([OSError("timed out"), self.dump])
        self.assertIn("stock_backup", self.inputs)

    def test_a_retry_reads_where_the_installer_is_now(self):
        # Seen in the fault suite: the home Wi-Fi gone mid-backup, the
        # installer raised its own network, and this computer joined it -
        # both reads went to its address on the home network, and timed out.
        self.reached = "192.168.4.1"
        self.back_up([OSError("timed out"), self.dump])
        self.assertEqual(self.read_from, ["192.0.2.51", "192.168.4.1"])
        self.assertIn("stock_backup", self.inputs)

    def test_a_read_cut_off_is_read_again_its_progress_shown(self):
        # Seen on a real device: the reply cut short, which went past these tries.
        from tools.espressif.dump_stock_flash import IncompleteDump
        self.back_up([IncompleteDump("the read was cut off after 1,048,576 bytes"), self.dump])
        self.assertIn("stock_backup", self.inputs)
        with mock.patch.object(dump_stock_flash, "read_dump", return_value=self.dump) as read, \
                mock.patch.object(output, "progress") as shown, mock.patch.object(output, "progress_clear"):
            installer.read_for_backup("192.0.2.51", {})
            read.call_args.args[1](0x100000, 0x400000)
        shown.assert_called_once_with("backing up: 1,024 of 4,096 KiB")

    def test_a_read_cut_off_goes_on_from_where_it_stopped(self):
        # The ranges read so far are kept over every try, and said.
        def cut(kept):
            kept[0] = b"read"
            return dump_stock_flash.IncompleteDump("the read stopped at 0x40000")
        self.back_up([cut, self.dump])
        self.assertIs(self.kept_seen[0], self.kept_seen[1])
        self.assertEqual(self.kept_seen[1], {0: b"read"})
        self.assertIn("stock_backup", self.inputs)

    def backed_up_from(self, device, restarted):
        """The backup read from the stand-in helper `device`, unattended, the
        read cut off half way, once, `restarted` called before it is read on:
        how it went, and how many ranges were read."""
        from tests.autoflash.test_helper_protocol import serve
        server, host = serve(device)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        read, reads, half = helper_protocol.Helper.read, [], len(device.flash) // 2

        def cut_once(helper, at, length):
            reads.append(at)
            if reads.count(half) <= dump_stock_flash.RANGE_TRIES and at == half:
                raise helper_protocol.NoAnswer("gone")
            return read(helper, at, length)

        def reach(ctx):
            restarted()
            return host
        with mock.patch.object(helper_protocol.Helper, "read", cut_once), \
                mock.patch.object(helper_protocol.Helper, "info",
                                  return_value={"flash size": str(len(device.flash))}), \
                mock.patch.object(installer, "reach_bridge", side_effect=reach), \
                mock.patch.object(prompts, "UNATTENDED", True), \
                mock.patch.object(output, "say"), mock.patch.object(output, "progress"), \
                mock.patch.object(output, "progress_clear"):
            return installer.read_in_rounds(self.ctx, host, installer.read_for_backup, "C3"), len(reads)

    def test_sonoffs_firmware_run_as_the_read_was_cut_off_costs_only_what_it_wrote(self):
        from tests.autoflash.test_helper_protocol import StandIn
        ranges = 0x400000 // dump_stock_flash.RANGE
        for wrote, more in ((b"", 0), (b"nvs", 1)):
            with self.subTest(wrote=wrote):
                device = StandIn()

                def restarted(device=device, wrote=wrote):
                    device.flash[0x9000:0x9000 + len(wrote)] = wrote
                (_, (flash, _, report)), reads = self.backed_up_from(device, restarted)
                self.assertEqual(flash, bytes(device.flash))
                self.assertIs(report["matches_device"], True)
                self.assertEqual(self.captures["C3.attempts"], 2)
                self.assertEqual(reads, ranges + dump_stock_flash.RANGE_TRIES + more)

    def test_a_flash_that_never_stops_changing_stops_the_backup(self):
        from tests.autoflash.test_helper_protocol import StandIn
        device, hashed = StandIn(), dump_stock_flash.device_sha256

        def changing(host):
            device.flash[0x9000] ^= 0xFF
            return hashed(host)
        with mock.patch.object(dump_stock_flash, "device_sha256", side_effect=changing):
            went, _ = self.backed_up_from(device, lambda: None)
        self.assertEqual(went, "failed")

    def test_the_read_on_says_so(self):
        with mock.patch.object(dump_stock_flash, "read_dump", return_value=self.dump) as read, \
                mock.patch.object(output, "say") as said, mock.patch.object(output, "progress"), \
                mock.patch.object(output, "progress_clear"):
            installer.read_for_backup("192.0.2.51", {0: b"x" * dump_stock_flash.RANGE})
        self.assertIn(f"{installer.BACKUP_RESUMED}, 256 KiB read already.", said.call_args.args[0])
        progress = read.call_args.args[1]
        with mock.patch.object(output, "progress") as shown:
            progress(0x100000, 0x400000)
        shown.assert_called_once_with("backing up: 1,024 of 4,096 KiB")

    def test_the_backups_stop_and_its_read_on_are_events(self):
        # The fault suites judge a backup cut off part way by them, and bring
        # a fault part way through it by its share moved.
        stopped = dump_stock_flash.IncompleteDump("the read stopped at 0x40000: gone")
        stopped.at = 0x40000
        events = []
        with mock.patch.object(dump_stock_flash, "read_dump", side_effect=stopped), \
                mock.patch.object(output, "event", side_effect=lambda name, **fields: events.append((name, fields))), \
                mock.patch.object(output, "say"), mock.patch.object(output, "progress_clear"):
            with self.assertRaises(dump_stock_flash.IncompleteDump):
                installer.read_for_backup("192.0.2.51", {0: b"x" * dump_stock_flash.RANGE})
        self.assertEqual(events, [("phase", {"phase": "backup-resumed"}),
                                  ("phase", {"phase": "backup-stopped", "stopped_at": 0x40000})])
        with mock.patch.object(dump_stock_flash, "read_dump", return_value=self.dump) as read, \
                mock.patch.object(output, "event", side_effect=lambda name, **fields: events.append((name, fields))), \
                mock.patch.object(output, "progress"), mock.patch.object(output, "progress_clear"):
            installer.read_for_backup("192.0.2.51", {})
            read.call_args.args[1](0x100000, 0x400000)
        self.assertEqual(events[-1], ("moved", {"what": "backup", "percent": 25}))

    def test_a_bridge_that_cannot_read_flash_means_no_backup(self):
        import urllib.error
        missing = urllib.error.HTTPError("http://x/flash", 404, "Not Found", {}, None)
        self.assertEqual(self.back_up([missing]), [])
        self.assertNotIn("stock_backup", self.inputs)

    def failing(self):
        """Every read of a round of BACKUP_ROUNDS failing."""
        return [OSError(str(n)) for n in range(2 * installer.BACKUP_ROUNDS)]

    def test_a_failed_round_is_read_again_before_anyone_is_asked(self):
        # The reads only read: another round is what the person would choose.
        self.assertEqual(self.back_up([OSError("a"), OSError("b"), self.dump]), [])
        self.assertIn("stock_backup", self.inputs)
        self.assertEqual(self.captures["C3.attempts"], 3)   # its retries in the report, as B4's are

    def test_after_every_round_fails_the_person_may_carry_on_without(self):
        (options,) = self.back_up(self.failing())
        self.assertEqual(options, ["Try again", "Carry on without a backup"])
        self.assertNotIn("stock_backup", self.inputs)

    def test_or_try_again(self):
        self.back_up(self.failing() + [self.dump], answers=(0,))
        self.assertIn("stock_backup", self.inputs)

    def stopped_unattended(self, sonoff_next=True, where=(None, None)):
        """C3 run unattended on a backup that will not come: the stop."""
        from tools.autoflash import errors
        self.ctx.state.status = lambda step: "pending"
        with mock.patch.object(installer, "reach_bridge", return_value="192.0.2.51"), \
             mock.patch.object(dump_stock_flash, "read_dump", side_effect=OSError("timed out")), \
             mock.patch.object(installer, "where_sonoff_is", return_value=(sonoff_next, *where)), \
             mock.patch.object(prompts, "UNATTENDED", True), \
             mock.patch.object(prompts, "ask_choice", side_effect=AssertionError("not asked")), \
             mock.patch.object(output, "say"), self.assertRaises(errors.Abort) as stopped:
            installer.step_backup(self.ctx)
        return str(stopped.exception)

    def test_an_unattended_run_stops_rather_than_go_on_without(self):
        # A Sonoff backup cannot be made again once its firmware is written
        # over: only the person chooses to go on without one (issue #26).
        from tools.autoflash import errors, failures
        said = self.stopped_unattended()
        self.assertNotIn("stock_backup", self.inputs)
        self.assertEqual(said, str(installer.stopped_without_backup(installer.UNATTENDED_NEVER_WITHOUT, True)))
        self.assertIn("run this again to try the backup again", said)
        self.assertIn("switch the device off and on to go back to Sonoff's firmware", said)
        self.assertIsNone(errors.TRANSIENT_RE.search(said), "not tried again as the network's")
        self.assertEqual(failures.classify(said), "backup")

    def test_it_leaves_the_run_as_b4_does(self):
        # The outcome recorded, and no choice of the person's: the same run
        # state as an ESP8266's stop at B4.
        self.stopped_unattended()
        self.assertEqual(self.inputs["backup_outcome"], "failed")
        self.assertNotIn(installer.WITHOUT_BACKUP, self.inputs)

    def test_a_power_cycle_is_offered_only_where_the_installer_says_sonoff_starts_next(self):
        # A move's installer, say, falls back to itself, not Sonoff's firmware.
        self.assertNotIn("off and on", self.stopped_unattended(sonoff_next=False))

    def test_it_says_where_the_installer_and_sonoffs_firmware_are_where_the_installer_says(self):
        said = self.stopped_unattended(where=("ota_1", "ota_0"))
        self.assertEqual(said, str(installer.stopped_without_backup(installer.UNATTENDED_NEVER_WITHOUT, True,
                                                                    "ota_1", "ota_0")))
        self.assertIn("nothing was written over Sonoff's firmware (the installer is in ota_1, Sonoff's firmware in "
                      "ota_0): switch the device off and on", said)
        self.assertIn("(the installer is in ota_1): run this again",
                      self.stopped_unattended(sonoff_next=False, where=("ota_1", None)))

    def test_unattended_the_stage_stops_before_the_layout_is_judged(self):
        self.stopped_unattended()
        self.layout_checked.assert_not_called()

    def test_the_persons_choice_to_go_without_is_kept_and_not_stopped_at(self):
        self.ctx.state.status = lambda step: "pending"
        with mock.patch.object(installer, "reach_bridge", return_value="192.0.2.51"):
            self.back_up(self.failing(), answers=(1,))
        self.assertTrue(self.inputs[installer.WITHOUT_BACKUP])
        self.assertTrue(installer.waived_backup(self.ctx))

    def test_sonoff_next_is_the_installers_fallback(self):
        from tools.autoflash.routes.espressif import helper
        info = {"running slot": "ota_1 at 0x210000, 0x1f0000 bytes",
                "fallback slot": "ota_0 at 0x20000, 0x1f0000 bytes"}
        with mock.patch.object(installer, "reach_bridge", return_value="192.0.2.51"), \
                mock.patch.object(installer.Helper, "info", return_value=info), \
                mock.patch.object(helper, "fallback_is_sonoff", side_effect=[True, False, OSError("timed out")]):
            self.assertEqual(installer.where_sonoff_is(self.ctx), (True, "ota_1", "ota_0"))
            self.assertEqual(installer.where_sonoff_is(self.ctx), (False, "ota_1", None))
            self.assertEqual(installer.where_sonoff_is(self.ctx), (False, None, None), "not answering: no promise")

    def test_rounds_that_read_on_further_are_not_counted(self):
        # Each try goes on from where the last stopped (kept): a backup that
        # gets somewhere every round, as on a weak signal, is not given up on.
        def reads_on(at):
            def read(kept):
                kept[at] = b"range"
                return OSError(f"cut off after 0x{at:x}")
            return read
        on = [reads_on(n) for n in range(2 * installer.BACKUP_ROUNDS_READING_ON)]
        self.assertEqual(self.back_up(on + [self.dump]), [])
        self.assertIn("stock_backup", self.inputs)

    def test_but_only_so_many(self):
        def reads_on(at):
            def read(kept):
                kept[at] = b"range"
                return OSError("cut off")
            return read
        endless = [reads_on(n) for n in range(2 * (installer.BACKUP_ROUNDS_READING_ON + installer.BACKUP_ROUNDS))]
        (options,) = self.back_up(endless)
        self.assertEqual(options, ["Try again", "Carry on without a backup"])
        self.assertEqual(len(self.read_from), len(endless))

    def test_the_question_says_how_many_reads_failed(self):
        self.back_up(self.failing())
        self.assertIn(f"failed {2 * installer.BACKUP_ROUNDS} times", self.section.call_args.args[1][0])

    def test_a_simulated_failure_fails_until_the_question_only(self):
        with mock.patch.object(installer, "SIMULATED_BACKUP_FAILURES", 2 * installer.BACKUP_ROUNDS):
            asked = self.back_up([self.dump], answers=(0,))
        self.assertEqual(len(asked), 1)
        self.assertIn("stock_backup", self.inputs)

    def stage(self, done=()):
        """Run the backup stage, C3, with the bridge reached at 192.0.2.51."""
        self.ctx.state.status = lambda step: DONE if step in done else "pending"
        with mock.patch.object(installer, "reach_bridge", return_value="192.0.2.51") as reach, \
             mock.patch.object(dump_stock_flash, "read_dump", return_value=self.dump) as read, \
             mock.patch.object(output, "say"):
            result = installer.step_backup(self.ctx)
        return result, reach, read

    def test_the_backup_stage_reads_through_the_bridge(self):
        result, reach, read = self.stage()
        self.assertEqual([call.args[0] for call in read.call_args_list], ["192.0.2.51"])
        self.assertEqual(result, {"outcome": "saved", "stage_outcome": "complete"})
        self.assertIn("sonoff-backup", self.inputs["stock_backup"])
        self.layout_checked.assert_called_once_with(self.ctx)   # before D1 writes over Sonoff's firmware

    def test_the_runs_record_goes_on_the_device_before_the_backup_and_after(self):
        # Before: the backup can fail too. After: it says the backup was taken.
        self.recorded.side_effect = lambda ctx, host: self.assertEqual(
            "stock_backup" in self.inputs, bool(self.recorded.call_count - 1))
        self.stage()
        self.assertEqual(self.recorded.call_args_list, [mock.call(self.ctx, "192.0.2.51")] * 2)

    def test_with_no_backup_read_d5_writes_the_record(self):
        self.ctx.args.no_backup = True
        self.stage()
        self.recorded.assert_not_called()

    def test_carried_on_past_d5_what_is_still_sonoffs_is_kept_apart(self):
        # Never a backup to restore from: Sonoff's firmware is no longer whole.
        from tools.autoflash import run_record
        from tools.espressif import layouts
        self.inputs[run_record.CARRIED] = {"sonoff_whole": False}
        flash = bytes(range(256)) * 0x4000
        self.dump = (flash, efuse_with_mac(self.MAC), dict(self.REPORT))
        result, _, _ = self.stage()
        self.assertEqual(result, {"outcome": "partial", "stage_outcome": "partial"})
        self.assertIsNone(self.records.find_backup(self.MAC))
        self.assertNotIn("stock_backup", self.inputs)
        (kept,) = self.records.device_dir(self.MAC).glob(f"{self.records.PARTIAL}-*")
        layout = layouts.SONOFF_DUAL_OTA
        self.assertEqual((kept / f"settings-0x{layout.low:x}.bin").read_bytes(), flash[layout.low:layout.otadata])
        self.assertEqual((kept / f"phy-0x{layout.phy:x}.bin").read_bytes(), flash[layout.phy:layout.phy + 0x1000])
        self.assertTrue(json.loads((kept / "report.json").read_text())["partial"])
        self.assertIn("NOT a backup", (kept / "README.txt").read_text())
        self.assertNotIn("flash.bin", {path.name for path in kept.iterdir()})
        self.recorded.assert_called_once()   # before, but no backup taken to say after

    def test_carried_on_with_no_record_what_it_came_from_is_read_off_the_device(self):
        # The record left out (--firmware another): a move from ESPHome's
        # settings were filed as Sonoff's.
        from tools.autoflash import run_record
        from tools.autoflash.routes.espressif import helper
        self.inputs["source"] = "installer"
        self.inputs[run_record.CARRIED] = {"sonoff_whole": False}
        self.dump = (bytes(range(256)) * 0x4000, efuse_with_mac(self.MAC), dict(self.REPORT))
        with mock.patch.object(helper, "came_from", return_value="esphome") as asked:
            self.assertEqual(self.stage()[0]["outcome"], "partial")
        asked.assert_called()
        (kept,) = self.records.device_dir(self.MAC).glob(f"{self.records.PARTIAL}-*")
        self.assertIn("a move from ESPHome", (kept / "README.txt").read_text())

    def written_over(self, flash):
        """The backup of `flash` taken by a run of this computer's own, begun
        again (--new) with no record of the device's past: no full backup."""
        self.dump = (flash, efuse_with_mac(self.MAC), dict(self.REPORT))
        result, _, _ = self.stage()
        self.assertEqual(result["outcome"], "partial")
        self.assertIsNone(self.records.find_backup(self.MAC))

    def test_one_the_device_records_written_over_is_never_the_full_backup(self):
        # Seen by review: a run begun again after D5 saved what was left of
        # Sonoff's firmware as its original backup.
        from tools.autoflash import run_record
        record = run_record.Record(kind="sonoff-s60", firmware="esphome", chip="esp32c3", flash_size=0x400000,
                                   mac_sha256=run_record.mac_sha256(self.MAC), run="earlier", begun="2026-11-01",
                                   sonoff_whole=False)
        flash = bytearray(b"\xff" * 0x400000)
        flash[self.RECORD_AT:self.RECORD_AT + run_record.SECTOR] = run_record.encode(record, 1)
        self.written_over(bytes(flash))

    def test_one_given_back_its_sonoff_firmware_is_the_full_backup_esphomes_bootloader_and_all(self):
        # Seen by review: a device R1 gave back to Sonoff's firmware, its
        # bootloader left ESPHome's, was only ever backed up in part.
        from tools.autoflash.routes.espressif import images
        from tools.espressif import chips
        flash = bytearray(b"\xff" * 0x400000)
        bootloader = images.published_bootloader(chips.ESP32C3)
        flash[chips.ESP32C3.bootloader_at:chips.ESP32C3.bootloader_at + len(bootloader)] = bootloader
        self.dump = (bytes(flash), efuse_with_mac(self.MAC), dict(self.REPORT))
        self.assertEqual(self.stage()[0]["outcome"], "saved")

    def test_one_whose_sonoff_firmware_the_tool_wrote_over_is_never_the_full_backup(self):
        # Seen by review: this release's installer put over Sonoff's slot, then a record saying it whole, or none.
        from tools.autoflash import run_record
        record = run_record.Record(kind="sonoff-s60", firmware="esphome", chip="esp32c3", flash_size=0x400000,
                                   mac_sha256=run_record.mac_sha256(self.MAC), run="earlier", begun="2026-11-01")
        flash = bytearray(b"\xff" * 0x400000)
        self.sonoffs.return_value = False
        for there in (b"", run_record.encode(record, 1)):
            flash[self.RECORD_AT:self.RECORD_AT + len(there)] = there
            with self.subTest(record=bool(there)):
                self.written_over(bytes(flash))
        self.sonoffs.side_effect = installer.HelperError("gone")   # nor where that cannot be asked
        self.written_over(bytes(flash))

    def test_where_the_record_is_cannot_be_asked_none_is_taken_for_whole(self):
        with mock.patch.object(installer.Helper, "info", side_effect=installer.HelperError("gone")):
            self.written_over(b"\xff" * 0x400000)

    def test_once_d5_has_begun_none_is_read(self):
        # D5 writes over Sonoff's bootloader first: a backup read after is no full one.
        result, _, read = self.stage(done=("D5",))
        self.assertEqual(result["outcome"], "not taken")
        read.assert_not_called()

    def test_one_whose_record_says_whole_is_the_full_backup(self):
        from tools.autoflash import run_record
        record = run_record.Record(kind="sonoff-s60", firmware="esphome", chip="esp32c3", flash_size=0x400000,
                                   mac_sha256=run_record.mac_sha256(self.MAC), run="earlier", begun="2026-11-01")
        flash = bytearray(b"\xff" * 0x400000)
        flash[self.RECORD_AT:self.RECORD_AT + run_record.SECTOR] = run_record.encode(record, 1)
        self.dump = (bytes(flash), efuse_with_mac(self.MAC), dict(self.REPORT))
        self.assertEqual(self.stage()[0]["outcome"], "saved")

    def test_carried_on_before_d5_it_is_the_devices_backup(self):
        from tools.autoflash import run_record
        self.inputs[run_record.CARRIED] = {"sonoff_whole": True}
        result, _, _ = self.stage()
        self.assertEqual(result["outcome"], "saved")
        self.assertIsNotNone(self.records.find_backup(self.MAC))

    def test_carrying_on_without_a_backup_skips_the_stage(self):
        self.ctx.state.status = lambda step: "pending"
        with mock.patch.object(installer, "reach_bridge", return_value="192.0.2.51"), \
             mock.patch.object(dump_stock_flash, "read_dump", side_effect=OSError("timed out")), \
             mock.patch.object(prompts, "ask_choice", return_value=1), \
             mock.patch.object(prompts, "section"), mock.patch.object(output, "say"):
            result = installer.step_backup(self.ctx)
        self.assertEqual(result, {"outcome": "failed", "stage_outcome": "skipped"})
        self.assertEqual(self.inputs["backup_outcome"], "failed")

    def test_a_device_backed_up_before_needs_no_bridge(self):
        self.records.save_backup(b"original", efuse_with_mac(self.MAC), {}, "1.2.0")
        result, reach, read = self.stage()
        reach.assert_not_called()
        read.assert_not_called()
        self.assertEqual(result, {"outcome": "existing", "stage_outcome": "already done"})
        self.assertIn("sonoff-backup", self.inputs["stock_backup"])
        self.layout_checked.assert_called_once_with(self.ctx)   # its layout checked all the same

    def test_a_resumed_run_does_not_read_again(self):
        self.inputs["stock_backup"] = "captures/devices/x/sonoff-backup"
        _, reach, read = self.stage()
        reach.assert_not_called()
        read.assert_not_called()

    def test_no_backup_when_asked_for_none(self):
        self.ctx.args.no_backup = True
        result, reach, read = self.stage()
        read.assert_not_called()
        self.assertEqual(result["outcome"], "not wanted")
        self.assertNotIn("stock_backup", self.inputs)

    def test_a_resumed_run_keeps_how_its_backup_went(self):
        self.inputs["stock_backup"] = "captures/devices/x/sonoff-backup"
        for earlier, outcome in (("saved", "saved"), (None, "existing")):
            self.inputs["backup_outcome"] = earlier
            self.assertEqual(self.stage()[0]["outcome"], outcome, earlier)

    def test_a_run_past_the_installer_does_not_look_for_it(self):
        # Resumed once Tasmota's layout is written: no installer to read through.
        result, reach, _ = self.stage(done=("S1",))
        reach.assert_not_called()
        self.assertEqual(result, {"outcome": "not taken", "stage_outcome": "skipped"})

    def test_or_quit_before_tasmota_is_written(self):
        from tools.autoflash.prompts import QuitRun
        with self.assertRaises(QuitRun):
            self.back_up(self.failing(), answers=("quit",))
        self.assertNotIn("stock_backup", self.inputs)


class StockLayoutTests(unittest.TestCase):
    """C3 - a device laid out as no plan expects stops while it can still go back."""

    def run_gate(self, table, backup=None):
        from types import SimpleNamespace
        from unittest import mock
        from tools.autoflash.routes.espressif import installer
        self.inputs = {}
        ctx = SimpleNamespace(state=SimpleNamespace(input={"device_kind": "sonoff-s60"}.get, set_input=self.inputs.__setitem__))
        with mock.patch.object(installer, "reach_bridge", return_value="192.0.2.51"), \
                mock.patch.object(installer, "bridge_info", return_value={}), \
                mock.patch.object(installer.dump_stock_flash, "read_table", return_value=table):
            installer.require_known_layout(ctx)

    def test_sonoffs_usual_table_goes_on(self):
        from tools.espressif import layouts
        self.run_gate(layouts.SONOFF_DUAL_OTA.table)
        self.assertIsNone(self.inputs["table_refused"], "none refused: none in the report")

    def test_any_other_stops_before_anything_is_written(self):
        from tools.autoflash.errors import Abort
        with self.assertRaisesRegex(Abort, "switch it off and on"):
            self.run_gate(b"\xff" * 0x1000)

    def test_a_table_refused_is_kept_for_the_report_by_its_hash_and_where_it_was_read(self):
        from tools.autoflash.errors import Abort
        with self.assertRaises(Abort):
            self.run_gate(b"\xff" * 0x1000)
        self.assertEqual(self.inputs["table_refused"],
                         {"sha256": hashlib.sha256(b"\xff" * 0x1000).hexdigest(), "at": "0x8000"})

    def test_a_table_is_read_where_the_kinds_sonoff_firmware_reads_it(self):
        # The BASICR4's at 0xC000, with 0x8000 blank: read there, from its backup
        # or the installer, it goes on; a device of the kind with another stops.
        from types import SimpleNamespace
        from unittest import mock
        from tools.autoflash import kinds, records
        from tools.autoflash.errors import Abort
        from tools.autoflash.routes.espressif import installer
        from tools.espressif import layouts
        table = layouts.SONOFF_BASICR4.table
        inputs = {"device_kind": "sonoff-basicr4", "device_mac": "12:34:56:ab:cd:ef"}
        ctx = SimpleNamespace(state=SimpleNamespace(input=inputs.get, set_input=inputs.__setitem__))
        with tempfile.TemporaryDirectory() as folder:
            flash = bytearray(b"\xff" * 0x400000)
            flash[0xC000:0xD000] = table
            (Path(folder) / "flash.bin").write_bytes(flash)
            backup = SimpleNamespace(directory=Path(folder))
            from tests.autoflash.test_plans import tasmota_table, tasmota_table_with
            other = layouts.SONOFF_DUAL_OTA.table
            # Where Sonoff's firmware reads it, then where Tasmota's is: a move
            # from Tasmota, carried on here, finds the helper on Tasmota's own.
            for found, reads, known in ((backup, {}, True), (None, {0xC000: table}, True),
                                        (None, {0xC000: other, 0x8000: other}, False),
                                        (None, {0xC000: b"\x11" * 0x1000, 0x8000: tasmota_table()}, True),
                                        # Another Tasmota's, keeping what a move relies on where Tasmota's does.
                                        (None, {0xC000: b"\x11" * 0x1000,
                                                0x8000: tasmota_table_with(spiffs_size=0x100000)}, True)):
                with self.subTest(backup=bool(found), known=known), mock.patch.object(kinds, "ALL", kinds.EVERY), \
                        mock.patch.object(records, "find_backup", return_value=found), \
                        mock.patch.object(installer, "reach_bridge", return_value="192.0.2.51"), \
                        mock.patch.object(installer, "bridge_info", return_value={}), \
                        mock.patch.object(installer, "log_device_facts"), \
                        mock.patch.object(installer.dump_stock_flash, "read_table",
                                          side_effect=lambda host, at: reads[at]) as asked:
                    if known:
                        installer.require_known_layout(ctx)
                    else:
                        with self.assertRaisesRegex(Abort, "switch it off and on"):
                            installer.require_known_layout(ctx)
                        self.assertEqual(inputs["table_refused"]["at"], "0xc000")
                    if found is None:
                        self.assertEqual(asked.call_args_list[0].kwargs["at"], 0xC000)


class HardwareNoteTests(unittest.TestCase):
    """C3 - the chip's revision and the flash chip, kept for the run's report."""

    def noted(self, info, backup=None):
        from types import SimpleNamespace
        from tools.autoflash.routes.espressif import installer
        kept = {}
        ctx = SimpleNamespace(state=SimpleNamespace(set_input=kept.__setitem__))
        installer.note_hardware(ctx, info, backup)
        return kept["hardware"]

    def test_as_the_installer_says_them(self):
        self.assertEqual(self.noted({"chip revision": "0.4", "flash id": "C84016", "flash chip size": "4194304"}),
                         {"revision": "0.4", "flash_id": "c84016", "flash_mb": 4})

    def test_the_size_from_the_backup_where_the_installer_says_none_and_nothing_made_up(self):
        import tempfile
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "flash.bin").write_bytes(b"\xff" * 0x800000)
            backup = SimpleNamespace(directory=Path(tmp))
            self.assertEqual(self.noted({"chip revision": "three", "flash id": "not readable"}, backup),
                             {"revision": None, "flash_id": None, "flash_mb": 8})
        self.assertEqual(self.noted({}), {"revision": None, "flash_id": None, "flash_mb": None})


class BridgeInfoTests(unittest.TestCase):
    """C3 - what only the chip can say goes in the log, and costs a run nothing."""

    INFO = b"bridge 4.4.5\nchip: esp32\nchip revision: 3.1\nflash id: c84016\n"

    def setUp(self):
        from types import SimpleNamespace
        from unittest import mock
        from tools.autoflash.routes.espressif import installer
        self.installer = installer
        self.ctx = SimpleNamespace(state=SimpleNamespace(input={"device_kind": "sonoff-s60"}.get, set_input=lambda name, value: None))
        self.logged = []
        for patch in (mock.patch.object(installer.output, "log_only", self.logged.append),
                      mock.patch.object(installer.output, "progress_clear"),
                      mock.patch.object(installer.dump_stock_flash, "read_table",
                                        return_value=self.table()),
                      mock.patch.object(installer, "reach_bridge", return_value="192.0.2.51")):
            patch.start()
            self.addCleanup(patch.stop)

    @staticmethod
    def table():
        from tools.espressif import layouts
        return layouts.SONOFF_DUAL_OTA.table

    def read(self, *, answers=True, home=None, body=INFO):
        from unittest import mock
        with mock.patch.object(self.installer, "bridge_answers", return_value=answers), \
                mock.patch.object(self.installer, "bridge_on_home_network", return_value=home) as looked, \
                mock.patch.object(self.installer.dump_stock_flash, "read_info", return_value=body) as read:
            return self.installer.bridge_info(self.ctx), looked, read

    def test_read_once_on_the_installers_own_network(self):
        info, looked, read = self.read()
        self.assertEqual(info["flash id"], "c84016")
        read.assert_called_once_with(self.installer.setup_network.SETUP_HOST)
        looked.assert_not_called()

    def test_or_on_the_home_network_without_asking_anyone(self):
        info, looked, read = self.read(answers=False, home="192.0.2.51")
        self.assertEqual(info["chip"], "esp32")
        read.assert_called_once_with("192.0.2.51")
        self.assertLessEqual(looked.call_args.kwargs["timeout"], 15)

    def test_an_older_bridge_or_no_bridge_gives_nothing(self):
        self.assertEqual(self.read(body=None)[0], {})
        info, _, read = self.read(answers=False, home=None)
        self.assertEqual(info, {})
        read.assert_not_called()

    def test_a_network_error_gives_nothing(self):
        from unittest import mock
        with mock.patch.object(self.installer, "bridge_answers", side_effect=OSError("gone")):
            self.assertEqual(self.installer.bridge_info(self.ctx), {})

    def test_with_no_backup_its_lines_are_still_logged(self):
        from unittest import mock
        with mock.patch.object(self.installer, "bridge_info",
                               return_value=self.installer.device_facts.parse_info(self.INFO)):
            self.installer.require_known_layout(self.ctx)
        self.assertIn("    Chip revision: 3.1", self.logged)
        self.assertIn("    Installer says flash id: c84016", self.logged)

    def test_with_an_older_bridge_the_run_goes_on_and_logs_nothing_of_it(self):
        from unittest import mock
        with mock.patch.object(self.installer, "bridge_info", return_value={}):
            self.installer.require_known_layout(self.ctx)
        self.assertEqual(self.logged, [])

    def test_the_backups_facts_carry_the_exact_revision(self):
        import tempfile
        from pathlib import Path
        from unittest import mock
        from tools.espressif import flashmap
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "flash.bin").write_bytes(b"\xff" * 0x400000)
            (Path(folder) / "efuse.bin").write_bytes(bytes(flashmap.ESP32_EFUSE_SIZE))
            with mock.patch.object(self.installer.kinds, "of_run"):
                self.installer.log_device_facts(self.ctx, Path(folder), shown=False,
                                                info=self.installer.device_facts.parse_info(self.INFO))
        self.assertIn("    Chip revision: 3.1", self.logged)
        self.assertFalse([line for line in self.logged if "at least" in line], self.logged)


class DeliveryPortTests(unittest.TestCase):
    """The bridge is served on 8088 unless something else has it."""

    def run_bridge(self, busy, sends=1, codes=(0,)):
        from types import SimpleNamespace
        from unittest import mock
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / safety_locks.DIR).mkdir(parents=True)
            (root / safety_locks.DIR / "RECOVERY_LOCK").write_text("locked")
            state = RunState.open(root)
            state.set_input("device_ip", "192.0.2.96")
            state.set_input("stock_version", "1.2.0")
            state.set_input("device_kind", "sonoff-s60")
            ctx = SimpleNamespace(state=state, bridge=Path("bridge.ota"), dir=root,
                                  args=SimpleNamespace(listen_ip=None), listen_ip=lambda: "192.0.2.141", email=lambda: "me@example.com",
                                  ewelink_env=lambda: {}, helper_env=lambda: {}, ewelink_region=lambda: "eu",
                                  account_device=SimpleNamespace(device_id="1001234abc"))
            opened = []
            # installer's own ROOT: the lock it lifts is this one, never the checkout's.
            with mock.patch.object(installer, "ROOT", root), \
                 mock.patch.object(hostsys, "port_is_free", lambda ip, port: port not in busy), \
                 mock.patch.object(firewall, "ensure_firewall",
                                   lambda c: opened.append(firewall.firewall_ports(c))), \
                 mock.patch.object(prompts, "warning_box"), \
                 mock.patch.object(prompts, "require_word", return_value=True) as asked, \
                 mock.patch.object(hostsys, "run_tool", side_effect=list(codes) * sends) as run_tool, \
                 mock.patch.object(output, "say"), \
                 mock.patch.object(output._s, "tool_tail", collections.deque(maxlen=40)):
                # The sender's words its own, none another test's helper left in
                # the process: "Served /user" there reads as a delivery begun.
                try:
                    for _ in range(sends):
                        self.result = installer.step_bridge(ctx)
                    error = None
                except errors.Abort as exc:
                    error = str(exc)
            self.asked = asked.call_count
            command = self.command = run_tool.call_args.args[0] if run_tool.called else None
            port = command[command.index("--listen-port") + 1] if command else None
            if command:
                # Lifted here, under this root: its record says so.
                self.assertTrue((root / "captures" / ".safety-locks" / "RECOVERY_LOCK.guard").exists())
            return port, opened, state.input("delivery_port"), error

    def test_not_delivered_for_want_of_a_switch_off_and_on_it_is_asked_for_and_sent_again(self):
        # As the Beken route's B2 asks (arrival.power_cycle), counted for the report.
        from unittest import mock
        with mock.patch.object(installer, "evidence_bridge_installed", return_value=(False, "")), \
                mock.patch.object(installer, "needs_power_cycle", return_value=True), \
                mock.patch.object(installer, "bridge_failure_advice", return_value=["switch it off and on"]), \
                mock.patch.object(output, "tool_problems", return_value=[]), \
                mock.patch.object(installer.arrival, "power_cycle") as asked, \
                mock.patch.object(installer.arrival, "online_in_ewelink", return_value=True):
            self.run_bridge(busy=set(), codes=(1, 0))
        asked.assert_called_once()
        self.assertIn("seconds", self.result)
        with mock.patch.object(installer, "evidence_bridge_installed", return_value=(False, "")), \
                mock.patch.object(installer, "needs_power_cycle", return_value=True), \
                mock.patch.object(prompts, "UNATTENDED", True), mock.patch.object(prompts, "section"), \
                mock.patch.object(installer.arrival, "power_cycle") as asked:
            self.assertEqual(self.run_bridge(busy=set(), codes=(1,))[3], "the installer was not delivered")
        asked.assert_not_called()   # unattended: it stops, saying to

    def test_an_installer_turned_down_on_sight_is_not_looked_for(self):
        # The sender stopped on what eWeLink said of the device - another
        # version than looked at, or turned down busy - which only its Sonoff
        # firmware says: the run looked a minute for an installer not sent.
        from unittest import mock
        import tools.espressif.serve_tasmota_ota as sender
        for tail in (["ERROR: Device reports 1.3.0, expected 1.2.0; refusing", sender.NOT_SENT],
                     sender_lines(sender.KindRefused(
                         kinds.refusal("Device", "S26", kinds.SONOFF_S20.stock_model))),
                     sender_lines(sender.KindRefused(
                         kinds.refusal("Device", None, kinds.SONOFF_POW_ELITE.stock_model))),
                     ["ERROR: Cloud rejected upgrade command: error 410"]):
            with self.subTest(tail[0]), \
                    mock.patch.object(installer, "evidence_bridge_installed",
                                      side_effect=AssertionError("looked for an installer not sent")), \
                    mock.patch.object(output, "tool_said", side_effect=lambda text: any(text in line for line in tail)), \
                    mock.patch.object(output, "tool_problems", return_value=tail), \
                    mock.patch.object(prompts, "UNATTENDED", True), mock.patch.object(prompts, "section"):
                self.assertEqual(self.run_bridge(busy=set(), codes=(1,))[3], "the installer was not delivered")

    def test_sent_again_in_the_same_run_the_go_ahead_is_not_asked_again(self):
        # The device back on Sonoff's firmware after a power cut, the installer is
        # sent again by itself (resend_if_gone_back): asked again, an
        # unattended run's PROCEED was typed twice (the suite's FAIL-ASKED-AGAIN).
        self.run_bridge(busy=set(), sends=2)
        self.assertEqual(self.asked, 1)

    def test_the_sender_adds_its_events_to_the_runs(self):
        # Its sending again, for the fault suites to follow (output.EVENTS).
        from unittest import mock
        events = Path("/run-folder") / output.EVENTS
        with mock.patch.object(output, "events_path", return_value=events):
            self.run_bridge(busy=set())
        self.assertEqual(self.command[self.command.index("--events") + 1], str(events))
        with mock.patch.object(output, "events_path", return_value=None):
            self.run_bridge(busy=set())
        self.assertNotIn("--events", self.command)

    def test_the_sender_says_each_line_as_it_comes(self):
        # Seen: its lines reached the run's log all at once as it ended, each
        # stamped then, so when eWeLink said the device was back could not be told.
        self.run_bridge(busy=set())
        self.assertEqual(self.command[1], "-u")

    def test_8088_is_used_when_free(self):
        port, opened, recorded, _ = self.run_bridge(busy=set())
        self.assertEqual((port, recorded), ("8088", "8088"))
        self.assertTrue(0 <= self.result["seconds"] < 60, self.result)   # how long it took, for the report
        self.assertEqual(opened, [[8088]])

    def test_the_sender_waits_the_time_a_weak_signal_is_weighed_against(self):
        # installer.bridge_transfer's: what A2 weighs the signal by is the
        # sender's own first window, its --wait given no other.
        import argparse
        from tools.espressif import serve_tasmota_ota
        self.run_bridge(busy=set())
        self.assertNotIn("--wait", self.command)
        parsers = []

        def parse(parser, *_):
            parsers.append(parser)
            raise SystemExit
        with mock.patch.object(argparse.ArgumentParser, "parse_args", autospec=True, side_effect=parse), \
                self.assertRaises(SystemExit):
            serve_tasmota_ota.main()
        self.assertEqual(parsers[0].get_default("wait"), installer.ota_push.FIRST_WAIT)

    def test_the_sender_is_given_the_accounts_device_id_not_a_discovery_report(self):
        self.run_bridge(busy=set())
        self.assertEqual(self.command[self.command.index("--device-id") + 1], "1001234abc")
        self.assertNotIn("--mdns-capture", self.command)

    def test_a_busy_8088_moves_to_8090_and_the_firewall_follows(self):
        port, opened, recorded, _ = self.run_bridge(busy={8088})
        self.assertEqual((port, recorded), ("8090", "8090"))
        self.assertEqual(opened, [[8090]])

    def test_every_port_busy_stops_before_anything_is_sent(self):
        port, opened, _, error = self.run_bridge(busy={8088, *range(8090, 8100)})
        self.assertIsNone(port)
        self.assertEqual(opened, [])
        self.assertIn("all in use", error)


class BridgeSizeTests(unittest.TestCase):
    """The installer's size as A2 weighs the signal by it (bridge_size):
    known from its pin, with nothing written or read for it, and the size of
    the file C2 then sends."""

    def ctx(self, kind, directory, bridge=installer.BRIDGE_OTA):
        from types import SimpleNamespace
        return SimpleNamespace(state=SimpleNamespace(input={"device_kind": kind.key}.get), dir=Path(directory),
                               bridge=bridge, research_bridge=bridge != installer.BRIDGE_OTA)

    def test_it_is_the_size_of_the_file_sent_on_every_espressif_kind(self):
        from tools.autoflash import kinds
        for kind in (kind for kind in kinds.READY if kind.family == "espressif"):
            with self.subTest(kind.key), tempfile.TemporaryDirectory() as directory:
                ctx = self.ctx(kind, directory)
                size = installer.bridge_size(ctx)
                self.assertEqual(list(Path(directory).iterdir()), [])
                self.assertEqual(size, (installer.ROOT / installer.bridge_file(ctx)).stat().st_size)

    def test_it_neither_reads_the_app_nor_writes_a_file_nor_stops(self):
        # A2 only reads: a missing or wrong app is C2's to refuse.
        from tools.autoflash import kinds
        from tools.espressif import chips
        with tempfile.TemporaryDirectory() as directory, \
                mock.patch.object(chips.Chip, "bridge_app", side_effect=AssertionError("read the app")):
            ctx = self.ctx(kinds.SONOFF_POW_ELITE, directory)
            self.assertGreater(installer.bridge_size(ctx), 0)
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_one_given_by_hand_is_its_own_size(self):
        from tools.autoflash import kinds
        with tempfile.TemporaryDirectory() as directory:
            given = Path(directory) / "research.ota"
            given.write_bytes(b"x" * 1234)
            self.assertEqual(installer.bridge_size(self.ctx(kinds.SONOFF_S60, directory, given)), 1234)

    def test_a_chip_with_no_single_bridge_file_is_refused_as_c2_refuses_it(self):
        # No pin at all, or the ESP8266's - a file for each link: a clean
        # stop, as bridge_file's, never a traceback.
        from tools.autoflash import kinds
        from tools.espressif import chips
        esp8266 = chips.ESP8266.pins["bridge"]
        for pins in ({}, {"bridge": esp8266}):
            with self.subTest(pins=list(pins)), tempfile.TemporaryDirectory() as directory, \
                    mock.patch.object(chips.Chip, "pins", new_callable=mock.PropertyMock, return_value=pins):
                ctx = self.ctx(kinds.SONOFF_POW_ELITE, directory)
                with self.assertRaisesRegex(errors.Abort, "refusing to send it"):
                    installer.bridge_size(ctx)
                with self.assertRaisesRegex(errors.Abort, "refusing to send it"):
                    installer.bridge_file(ctx)

    def test_a2_weighs_the_signal_against_the_installer_s_fetch(self):
        from tools.autoflash import account, kinds
        with tempfile.TemporaryDirectory() as directory, \
                mock.patch.object(account, "step_discover", return_value={}) as discovered:
            ctx = self.ctx(kinds.SONOFF_S60, directory)
            installer.step_discover(ctx)
        transfer = discovered.call_args.kwargs["transfer"]()
        self.assertEqual(transfer, join.Transfer((installer.ROOT / installer.BRIDGE_OTA).stat().st_size,
                                                 installer.ota_push.FIRST_WAIT))


class BridgeEvidenceTests(unittest.TestCase):
    """The installer raises its own network only when the home one fails."""

    def test_bridge_on_the_home_network_counts(self):
        from unittest import mock
        with mock.patch.object(installer, "bridge_on_home_network", return_value="192.0.2.50"), \
             mock.patch.object(prompts, "find_ssid", return_value=None):
            installed, reason = installer.evidence_bridge_installed(mock.Mock())
        self.assertTrue(installed)
        self.assertIn("192.0.2.50", reason)

    def test_its_own_network_still_counts(self):
        from unittest import mock
        with mock.patch.object(installer, "bridge_on_home_network", return_value=None), \
             mock.patch.object(prompts, "find_ssid", return_value="autoflash-recovery-CDEF"):
            installed, _ = installer.evidence_bridge_installed(self.ctx())
        self.assertTrue(installed)

    def test_neither_is_not_proof_of_failure(self):
        from unittest import mock
        with mock.patch.object(installer, "bridge_on_home_network", return_value=None), \
             mock.patch.object(prompts, "find_ssid", return_value=None):
            installed, _ = installer.evidence_bridge_installed(self.ctx())
        self.assertIsNone(installed)

    def ctx(self):
        from types import SimpleNamespace
        return SimpleNamespace(state=SimpleNamespace(input=lambda key: "12:34:56:ab:cd:ef" if key == "device_mac" else None))


class JoinBridgeTests(unittest.TestCase):
    """The installer's network is open, like every setup network of this
    project's firmware; only an earlier release's has a password."""

    def shown(self, network):
        from unittest import mock
        with mock.patch.object(prompts, "section") as section, \
             mock.patch.object(hostsys, "copy_to_clipboard", return_value=False) as copied:
            installer.ask_to_join_bridge(network)
        return " ".join(section.call_args.args[1]), copied.called

    def test_open_no_password(self):
        # 4.4.4's, and 4.4.3's before it.
        for network in ("autoflash-recovery-CDEF", "Sonoff-Setup-CDEF"):
            text, copied = self.shown(network)
            self.assertIn(f"{network}      (open - no password)", text)
            self.assertNotIn("password  ", text)
            self.assertFalse(copied)

    def test_an_earlier_installers_network_has_its_password(self):
        text, copied = self.shown("S60-OTA-Bridge-A04D")
        self.assertIn("password  s60-ota-bridge", text)
        self.assertTrue(copied)


class RestartBridgeTests(unittest.TestCase):
    """POST /restart (bridge 4.4.6): the device started again into Sonoff's
    firmware, as switching it off and on would."""

    def serve(self, status):
        import http.server
        import threading
        asked = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_POST(self):
                asked.append(self.path)
                self.send_response(status if self.path == "/restart" else 404)
                self.end_headers()
                self.wfile.write(b"Restarting into app0 at 0x00010000.\n")

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f"127.0.0.1:{server.server_address[1]}", asked

    def test_a_bridge_that_restarts_says_so(self):
        host, asked = self.serve(200)
        self.assertTrue(installer.restart_bridge(host))
        self.assertEqual(asked, ["/restart"])

    def test_one_that_refuses_or_has_no_restart_does_not(self):
        for status in (409, 404):   # an upload under way; a bridge before 4.4.6
            with self.subTest(status):
                host, _ = self.serve(status)
                self.assertFalse(installer.restart_bridge(host))

    def test_its_status_says_whether_sonoffs_firmware_is_there_to_start(self):
        for status, has in (("bridge 4.4.6\nhome network: joined 192.0.2.77\n", True),
                            ("bridge 4.4.6\nhome network: joined 192.0.2.77\nfallback: none - an upload was cut "
                             "off\n", False),
                            (None, True)):   # unreadable: a restart is tried, and refused or failing, asked
            with self.subTest(status=status), mock.patch.object(setup_network, "page", return_value=status):
                self.assertEqual(installer.has_fallback("192.0.2.77"), has)

    def test_restarted_it_is_waited_for_until_sonoff_answers(self):
        ctx = mock.sentinel.ctx
        with mock.patch.object(installer, "restart_bridge", return_value=True), \
                mock.patch.object(installer.time, "sleep"), mock.patch.object(output, "say"), \
                mock.patch.object(installer.arrival, "sonoff_answers", side_effect=[False, False, True]) as asked:
            self.assertTrue(installer.restart_into_sonoff(ctx, "192.0.2.77"))
        self.assertEqual(asked.call_count, 3)
        asked.assert_called_with(ctx, "192.0.2.77")

    def test_one_that_will_not_restart_is_not_waited_for(self):
        with mock.patch.object(installer, "restart_bridge", return_value=False), \
                mock.patch.object(installer.arrival, "sonoff_answers") as asked:
            self.assertFalse(installer.restart_into_sonoff(mock.sentinel.ctx, "192.0.2.77"))
        asked.assert_not_called()

    def test_back_on_sonoff_is_sonoffs_firmware_answering_for_certain(self):
        from types import SimpleNamespace
        # With LAN Control off it answers nothing here: eWeLink says (arrival.sonoff_answers).
        ctx = SimpleNamespace(state=mock.Mock(input=lambda key: {"device_ip": "192.0.2.50"}.get(key)))
        for answers in (True, False):
            with self.subTest(answers), \
                    mock.patch.object(installer.arrival, "sonoff_answers", return_value=answers) as asked:
                self.assertEqual(installer.back_on_sonoff(ctx), answers)
            asked.assert_called_once_with(ctx, "192.0.2.50")


class RecordKeptTests(unittest.TestCase):
    """C3's record of the run on the device (installer.keep_record): only
    through a helper that writes, on the table the kind's layout has."""

    def keep(self, table, writes=True):
        from types import SimpleNamespace
        from tools.autoflash.routes.espressif import helper
        from tools.espressif import layouts
        ctx = SimpleNamespace(state=SimpleNamespace(input={"device_kind": "sonoff-s60"}.get))
        info = {"partition table sha256": layouts.SONOFF_DUAL_OTA.table_sha256 if table else "ab" * 32}
        with mock.patch.object(installer.Helper, "writes", return_value=writes), \
                mock.patch.object(installer.Helper, "info", return_value=info), \
                mock.patch.object(helper, "write_record") as written:
            installer.keep_record(ctx, "192.0.2.51")
        return written

    def test_on_the_kinds_table_it_is_written(self):
        self.assertEqual(self.keep(True).call_args.args[1].host, "192.0.2.51")

    def test_on_another_table_or_an_earlier_installer_it_is_not(self):
        self.keep(False).assert_not_called()
        self.keep(True, writes=False).assert_not_called()

    def test_an_installer_not_answering_never_stops_the_run(self):
        from types import SimpleNamespace
        ctx = SimpleNamespace(state=SimpleNamespace(input={"device_kind": "sonoff-s60"}.get))
        with mock.patch.object(installer.Helper, "writes", side_effect=installer.HelperError("gone")), \
                mock.patch.object(output, "log_only") as logged:
            installer.keep_record(ctx, "192.0.2.51")
        self.assertIn("was not written: gone", logged.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
