"""What every family's readout does on the device alike (readout_device.py):
the memory read through the reader, the reader found, and the wait for
Sonoff's firmware to answer again."""
import contextlib
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from tests.autoflash.test_readout import start_run
from tools.autoflash import errors, output, prompts, readout_device, readout_beken, readout_esp8266, readout_espressif


class ReadTriedTests(unittest.TestCase):
    """A read that does not come through stops the readout with the family's
    own advice: what gets its device back on Sonoff's firmware differs by how
    the reader went in."""

    def stopped(self, reader) -> str:
        ctx = SimpleNamespace(state=mock.Mock())
        with mock.patch.object(output, "working", side_effect=lambda text: contextlib.nullcontext()), \
                mock.patch.object(output, "log_only"), mock.patch.object(output, "event"), \
                mock.patch.object(output, "say"), self.assertRaises(errors.Abort) as stopped:
            readout_device.read_tried(ctx, "192.0.2.60", mock.Mock(side_effect=TimeoutError("timed out")),
                                      advice=reader.ADVICE)
        return str(stopped.exception)

    def test_each_family_says_its_own_way_back(self):
        for reader in (readout_espressif, readout_esp8266, readout_beken):
            with self.subTest(reader.__name__):
                self.assertTrue(self.stopped(reader).endswith(reader.ADVICE))

    def test_an_esp8266_is_never_told_a_switch_off_and_on_starts_sonoff(self):
        # Switched off and on, it may start the installer again (readout_esp8266).
        said = self.stopped(readout_esp8266)
        self.assertNotIn("it starts its Sonoff firmware again", said)
        self.assertIn("run the readout again", said)

    def test_tried_as_many_times_as_asked_and_its_end_an_event(self):
        ctx = SimpleNamespace(state=mock.Mock())
        read = mock.Mock(side_effect=[OSError("cut"), b"flash"])
        events = []
        with mock.patch.object(output, "working", side_effect=lambda text: contextlib.nullcontext()), \
                mock.patch.object(output, "log_only"), mock.patch.object(output, "say"), \
                mock.patch.object(output, "event", side_effect=lambda name, **fields: events.append(fields)):
            self.assertEqual(readout_device.read_tried(ctx, "192.0.2.60", read, advice="x"), b"flash")
        self.assertEqual(read.call_count, 2)
        self.assertEqual(events, [{"phase": "read"}, {"phase": "read-done"}])


class KeptTests(unittest.TestCase):
    """One backup policy for every family: kept where its MAC can be told,
    else said not to be, and the readout goes on."""

    def test_one_not_kept_is_said_to_be(self):
        with mock.patch.object(output, "tell") as told:
            self.assertIsNone(readout_device.kept(None, False))
        told.assert_called_once_with(readout_device.NO_BACKUP)

    def test_one_kept_before_says_nothing_one_kept_now_where(self):
        from pathlib import Path
        with mock.patch.object(output, "say") as said, mock.patch.object(output, "tell") as told:
            self.assertEqual(readout_device.kept(Path("backup"), False), Path("backup"))
            said.assert_not_called()
            readout_device.kept(Path("backup"), True)
        self.assertIn("Kept on this computer too", said.call_args_list[0].args[0])
        told.assert_not_called()


class BackOnSonoffTests(unittest.TestCase):
    """A readout's end: the device restarted by its bridge, else switched off
    and on by the person."""

    def setUp(self):
        start_run(self)

    def test_restarted_by_the_bridge_nobody_is_asked(self):
        self.ctx.state.set_input(readout_device.BRIDGE_HOST, "192.0.2.77")
        with mock.patch.object(readout_device.installer, "restart_into_sonoff", return_value=True) as restarted, \
                mock.patch.object(prompts, "wait_for_key") as asked:
            self.assertTrue(readout_device.back_on_sonoff(self.ctx))
        restarted.assert_called_once_with(self.ctx, "192.0.2.77")
        asked.assert_not_called()
        self.assertEqual(self.ctx.state.input(readout_device.STATE_KEY), "read")

    def test_a_bridge_that_will_not_restart_has_the_person_asked(self):
        self.ctx.state.set_input(readout_device.BRIDGE_HOST, "192.0.2.77")
        with mock.patch.object(readout_device.installer, "restart_into_sonoff", return_value=False), \
                mock.patch.object(prompts, "wait_for_key") as asked, \
                mock.patch.object(readout_device.installer, "back_on_sonoff", return_value=True):
            self.assertTrue(readout_device.back_on_sonoff(self.ctx))
        asked.assert_called_once()

    def switched_back(self, answers):
        """back_on_sonoff after the person switched it off and on, Sonoff's
        firmware answering as `answers` says, 200 s passing at each look."""
        import itertools
        with mock.patch.object(prompts, "wait_for_key"), \
                mock.patch.object(readout_device.installer, "back_on_sonoff", return_value=answers), \
                mock.patch.object(time, "monotonic", side_effect=itertools.count(0, 200)), \
                mock.patch.object(time, "sleep"):
            return readout_device.back_on_sonoff(self.ctx)

    def test_switched_back_on_it_is_read_once_sonoff_answers(self):
        self.assertTrue(self.switched_back(True))
        self.assertEqual(self.ctx.state.input(readout_device.STATE_KEY), "read")

    def test_never_answering_as_sonoff_is_said_so(self):
        self.assertFalse(self.switched_back(False))
        self.assertNotEqual(self.ctx.state.input(readout_device.STATE_KEY), "read")

    def test_on_its_own_network_the_person_is_asked_to_rejoin_theirs(self):
        self.ctx.state.set_input(readout_device.BRIDGE_HOST, readout_device.setup_network.SETUP_HOST)
        with mock.patch.object(readout_device.installer, "restart_into_sonoff") as restarted, \
                mock.patch.object(prompts, "wait_for_key") as asked, \
                mock.patch.object(readout_device.installer, "back_on_sonoff", return_value=True):
            readout_device.back_on_sonoff(self.ctx)
        restarted.assert_not_called()
        asked.assert_called_once()



class FindBridgeTests(unittest.TestCase):
    """The reader on its own network, this computer asked to join it: given the
    Wi-Fi there, as a conversion's installer is (installer.give_installer_wifi)."""

    def find(self, given):
        from types import SimpleNamespace
        from tools.autoflash import names, output
        from tools.autoflash.routes.espressif import installer
        ctx = SimpleNamespace(state=None)
        with mock.patch.object(installer, "bridge_on_home_network", return_value=None), \
                mock.patch.object(installer, "bridge_answers", return_value=False), \
                mock.patch.object(installer, "back_on_sonoff", return_value=False), \
                mock.patch.object(prompts, "find_ssid", return_value="autoflash-recovery-CDEF"), \
                mock.patch.object(names, "bridge_networks", return_value=()), \
                mock.patch.object(installer, "ask_to_join_bridge") as asked, \
                mock.patch.object(installer, "wait_for_bridge", return_value=None), \
                mock.patch.object(installer, "give_installer_wifi", return_value=given) as gave, \
                mock.patch.object(output, "say"):
            found = readout_device.find_bridge(ctx, sent=True)
        asked.assert_called_once_with("autoflash-recovery-CDEF", what="reader")
        self.assertEqual(gave.call_args.args, (ctx, "autoflash-recovery-CDEF"))
        self.assertTrue(callable(gave.call_args.kwargs["gone_back"]))
        return found

    def test_given_the_wifi_there_it_is_read_over_the_home_network(self):
        self.assertEqual(self.find("192.0.2.52"), "192.0.2.52")

    def test_back_on_sonoff_as_it_was_given_the_wifi_nothing_is_read(self):
        from tools.autoflash.errors import Abort
        from tools.autoflash.routes.espressif import installer
        with self.assertRaisesRegex(Abort, "went back to its Sonoff firmware"):
            self.find(installer.BACK_ON_SONOFF)

    def test_else_it_is_read_through_its_own(self):
        from tools.autoflash import setup_network
        self.assertEqual(self.find(None), setup_network.SETUP_HOST)


if __name__ == "__main__":
    unittest.main()
