"""A readout of an Espressif device: only the bridge sent to the device, and
only once PROCEED is typed."""
import hashlib
import json
import unittest
from pathlib import Path
from unittest import mock

from tests.autoflash.test_readout import learned, record, start_run
from tests.espressif.test_scrub import flash as wifi_flash
from tools.autoflash import account, hostsys, kinds, output, records, prompts, readout, readout_espressif, safety_locks
from tools.espressif import flashmap

# A kind a whole readout is for, through the bridge.
MINIR4 = kinds.SONOFF_MINIR4
AS_MINIR4 = account.Asked("1.2.0", MINIR4.stock_model, "MINIR4", [], {}, "1000abcdef")
DEVICE = record("MINIR4", MINIR4.stock_model)


class BridgeTests(unittest.TestCase):
    def setUp(self):
        start_run(self)
        asked = mock.patch.object(account, "ask_account", return_value=AS_MINIR4)
        asked.start()
        self.addCleanup(asked.stop)

    def test_nothing_is_sent_without_proceed(self):
        with learned(MINIR4.wrapper_model, "ESP32D0WD"), \
                mock.patch.object(prompts, "require_word", side_effect=prompts.Declined("q")), \
                mock.patch.object(hostsys, "run_tool") as sent:
            with self.assertRaises(prompts.Declined):
                readout.run(self.ctx, DEVICE)
        sent.assert_not_called()
        # The bridge has run on a real one, as on every kind the tool converts.
        warned = " ".join(prompts.warning_box.call_args.args[1])
        self.assertIn("spare firmware slot", warned)
        self.assertNotIn("New to this tool", warned)

    def test_proceed_sends_the_bridge_wrapped_as_its_firmware_name(self):
        from tools.autoflash import firewall
        from tools.espressif import analyze_vendor_ota, dump_stock_flash
        state_then = []

        def found(ctx, *, sent):
            state_then.append(ctx.state.input(readout.STATE_KEY))   # a stop from here on reads through it
            return "192.0.2.77"
        with learned(MINIR4.wrapper_model, "ESP32D0WD"), \
                mock.patch.object(prompts, "require_word", return_value=True), \
                mock.patch.object(firewall, "choose_port", return_value=8088), \
                mock.patch.object(firewall, "ensure_firewall"), \
                mock.patch.object(safety_locks, "lifted"), mock.patch.object(safety_locks, "say_lock_back"), \
                mock.patch.object(hostsys, "run_tool", return_value=0) as sent, \
                mock.patch.object(readout_espressif, "find_bridge", side_effect=found) as waited, \
                mock.patch.object(dump_stock_flash, "read_dump",
                                  return_value=(wifi_flash(), b"\0" * 124, {"size": 1, "sha256": "ab"})), \
                mock.patch.object(dump_stock_flash, "summary", return_value=[]), \
                mock.patch.object(dump_stock_flash, "read_info", return_value=b"chip: ESP32-C3"), \
                mock.patch.object(records, "save_backup", return_value=(Path(self.tmp.name), False)), \
                mock.patch.object(readout_espressif, "back_on_sonoff",
                                  side_effect=lambda ctx: self.stages.append("back on Sonoff's")) as back, \
                mock.patch.object(readout, "offer", return_value="done") as offered:
            self.assertEqual(readout.run(self.ctx, DEVICE), "done")
        back.assert_called_once()
        # Putting Sonoff's firmware back is a stage of its own, after the read.
        at = self.stages.index("6 Restoring Sonoff's firmware")
        self.assertEqual(self.stages[at - 2:at + 2], ["5 Reading the device's memory", "complete",
                                                      "6 Restoring Sonoff's firmware", "back on Sonoff's"])
        command = sent.call_args.args[0]
        self.assertEqual(command[1], "-u")  # each line of the sender's in the log as it comes
        self.assertEqual(command[command.index("--readout-model") + 1], MINIR4.wrapper_model)
        # Sent to the account's device by its id, not by its eWeLink discovery advert.
        self.assertEqual(command[command.index("--device-id") + 1], DEVICE["deviceid"])
        self.assertNotIn("--mdns-capture", command)
        wrapped = Path(command[command.index("--firmware") + 1]).read_bytes()
        self.assertEqual(analyze_vendor_ota.analyze(wrapped)["wrapper"]["model"], MINIR4.wrapper_model)
        manifest, files = offered.call_args.args[1:3]
        self.assertTrue(manifest["read"])
        for key in ("firmware", "table_sha256", "facts", "wifi_blanked", "identity_replaced"):
            self.assertIn(key, manifest)
        self.assertEqual(manifest["flash"], {"size": 1, "sha256": "ab", "matches_device": None})
        self.assertTrue(manifest["wifi_blanked"])
        # The identity checked on the flash as read, before it was anonymised:
        # outcomes alone, in the manifest, the readout's report and the log.
        checked = manifest["identity_check"]
        self.assertEqual((checked["platform"], checked["fields"]["frame_params.deviceid"]), ("esf", "unknown"))
        self.assertEqual(readout.became(self.ctx).identity_check, checked)
        logged = " ".join(str(call.args) for call in output.log_only.call_args_list)
        self.assertIn("Identity check (esf)", logged)
        for value in (DEVICE["deviceid"], "SN-ESP32C3-NEW-01", "12345678-1234-4abc-8def-123456789abc"):
            self.assertNotIn(value, logged + json.dumps(checked))
        self.assertEqual(files["info.txt"], b"chip: ESP32-C3")
        self.assertEqual(state_then, ["sent"])
        self.assertIs(waited.call_args.kwargs["sent"], True)
        self.assertTrue(self.ctx.state.input(readout.STATE_KEY))

    def test_a_reader_refused_before_it_went_out_is_not_waited_for(self):
        # Seen in the emulator: the device's version read before it was on
        # eWeLink, not the one it then said, so the sender refused - and the
        # run waited for a reader never sent, asking for its network to be joined.
        from tools.autoflash import firewall
        from tools.autoflash.errors import NothingWritten
        from tools.ewelink import ota_push
        tail = ["ERROR: Device reports 1.2.0, expected 1.0.0; refusing", ota_push.NOT_SENT]
        with learned(MINIR4.wrapper_model, "ESP32D0WD"), \
                mock.patch.object(prompts, "require_word", return_value=True), \
                mock.patch.object(firewall, "choose_port", return_value=8088), \
                mock.patch.object(firewall, "ensure_firewall"), \
                mock.patch.object(safety_locks, "lifted"), mock.patch.object(safety_locks, "say_lock_back"), \
                mock.patch.object(hostsys, "run_tool", return_value=1), \
                mock.patch.object(output, "tool_said", side_effect=lambda text: any(text in line for line in tail)), \
                mock.patch.object(output, "tool_problems", return_value=tail), \
                mock.patch.object(readout_espressif, "find_bridge",
                                  side_effect=AssertionError("waited for a reader never sent")):
            with self.assertRaises(NothingWritten) as stopped:
                readout_espressif.read_out(self.ctx, readout_espressif.chips.ESP32, MINIR4.wrapper_model, "1.0.0",
                                          "1000abcdef")
        self.assertEqual(str(stopped.exception), "the readout firmware was not sent: Device reports 1.2.0, "
                         f"expected 1.0.0; refusing. {ota_push.NOT_SENT}")
        self.assertIsNone(self.ctx.state.input(readout.STATE_KEY))

    def sent_failing(self, *tails, unattended=True, **patches):
        """read_out with the sender failing, its output each try one of
        `tails`, and never waiting for a reader: the stop it ends with, and
        the sender's stand-in."""
        import contextlib
        from tools.autoflash import firewall
        from tools.autoflash.errors import Abort
        said = []
        with contextlib.ExitStack() as stack:
            for patch in (mock.patch.object(prompts, "require_word", return_value=True),
                          mock.patch.object(firewall, "choose_port", return_value=8088),
                          mock.patch.object(firewall, "ensure_firewall"),
                          mock.patch.object(safety_locks, "lifted"), mock.patch.object(safety_locks, "say_lock_back"),
                          mock.patch.object(prompts, "UNATTENDED", unattended), *patches.values()):
                stack.enter_context(patch)
            stack.enter_context(learned(MINIR4.wrapper_model, "ESP32D0WD"))
            sent = stack.enter_context(mock.patch.object(
                hostsys, "run_tool", side_effect=lambda *a, **k: said.append(tails[len(said)]) or 1))
            stack.enter_context(mock.patch.object(
                output, "tool_said", side_effect=lambda text: any(text in line for line in said[-1])))
            stack.enter_context(mock.patch.object(
                output, "tool_problems", side_effect=lambda: [line for line in said[-1] if "ERROR" in line]))
            stack.enter_context(mock.patch.object(readout_espressif, "find_bridge",
                                                  side_effect=AssertionError("waited for a reader never coming")))
            with self.assertRaises(Abort) as stopped:
                readout_espressif.read_out(self.ctx, readout_espressif.chips.ESP32, MINIR4.wrapper_model, "1.2.0",
                                          "1000abcdef")
        self.assertIsNone(self.ctx.state.input(readout.STATE_KEY))
        return stopped.exception, sent

    def test_a_reader_turned_down_busy_is_not_waited_for(self):
        # The command went out, and the device turned it down at once, busy
        # with an update cut off part way: it fetches nothing, yet the run
        # waited two minutes for a reader and then put it down to no delivery.
        from tools.autoflash.routes import arrival
        busy = ["ERROR: Cloud rejected upgrade command: error 410", "Unique firmware bytes served: 0/1,024",
                "Device did not connect; no firmware bytes were transferred."]
        stopped, sent = self.sent_failing(busy)
        self.assertEqual(str(stopped), arrival.BUSY)
        sent.assert_called_once()

    def test_a_reader_turned_down_busy_is_sent_again_once_switched_off_and_on(self):
        # As the Beken readout and a conversion: switched off and on, sent again.
        from tools.autoflash.routes import arrival
        busy = ["ERROR: Cloud rejected upgrade command: error 410"]
        cycled = mock.patch.object(arrival, "power_cycle")
        stopped, sent = self.sent_failing(busy, busy, unattended=False, power_cycle=cycled,
                                          online=mock.patch.object(arrival, "online_in_ewelink",
                                                                   side_effect=[True, False]))
        self.assertEqual(str(stopped), arrival.BUSY)
        self.assertEqual(sent.call_count, 2)

    def test_a_reader_never_fetched_is_not_waited_for(self):
        # The device never reached this computer to ask for the reader - a
        # firewall, say: none is coming, and the firewall is told about, as
        # the Beken readout and a conversion's installer tell it.
        from tools.autoflash import firewall
        from tools.autoflash.errors import StoppedPartWay
        never = ["Unique firmware bytes served: 0/1,024", "Device did not connect; no firmware bytes were transferred."]
        with mock.patch.object(firewall, "firewall_hint", return_value=["a firewall hint"]):
            stopped, _ = self.sent_failing(never)
        self.assertIsInstance(stopped, StoppedPartWay)
        self.assertIn("never reached this computer", str(stopped))
        prompts.section.assert_called_once_with("The firmware was not delivered", ["a firewall hint"])

    def test_a_reader_asked_spoilt_is_sent_spoilt_once(self):
        # --simulate-bad-image readout, as the fault suite's badimage-once: Sonoff's
        # updater refuses it, and the next run sends it whole.
        from tools.autoflash import firewall
        from tools.autoflash.routes.espressif import images
        from tools.espressif import analyze_vendor_ota, dump_stock_flash

        def sent_app(spoil):
            with learned(MINIR4.wrapper_model, "ESP32D0WD"), \
                    mock.patch.object(images, "SPOIL_STEP", spoil), \
                    mock.patch.object(prompts, "require_word", return_value=True), \
                    mock.patch.object(firewall, "choose_port", return_value=8088), \
                    mock.patch.object(firewall, "ensure_firewall"), \
                    mock.patch.object(safety_locks, "lifted"), mock.patch.object(safety_locks, "say_lock_back"), \
                    mock.patch.object(hostsys, "run_tool", return_value=0) as sent, \
                    mock.patch.object(readout_espressif, "find_bridge", side_effect=OSError("stop here")), \
                    mock.patch.object(dump_stock_flash, "read_dump"):
                with self.assertRaises(OSError):
                    readout.run(self.ctx, DEVICE)
            command = sent.call_args.args[0]
            return Path(command[command.index("--firmware") + 1]).read_bytes()
        whole, spoilt = sent_app(None), sent_app("readout")
        self.assertEqual(len(whole), len(spoilt))
        self.assertNotEqual(whole, spoilt)
        self.assertEqual(analyze_vendor_ota.analyze(spoilt)["wrapper"]["model"], MINIR4.wrapper_model)
        self.assertEqual(self.ctx.state.data["captures"]["readout.spoilt"], 1)

    def test_on_the_reading_program_already_it_reads_through_it_sending_nothing(self):
        from tools.autoflash import firewall
        from tools.espressif import dump_stock_flash
        self.ctx.state.set_input("device_ip", "192.0.2.77")
        with mock.patch.object(prompts, "require_word", return_value=True), \
                mock.patch.object(firewall, "choose_port", return_value=8088), \
                mock.patch.object(firewall, "ensure_firewall") as firewalled, \
                mock.patch.object(readout_espressif.installer, "bridge_answers", return_value=True), \
                mock.patch.object(hostsys, "run_tool") as sent, \
                mock.patch.object(readout_espressif, "find_bridge") as waited, \
                mock.patch.object(dump_stock_flash, "read_dump",
                                  return_value=(wifi_flash(), b"\0" * 124, {"size": 1, "sha256": "ab"})) as read, \
                mock.patch.object(dump_stock_flash, "summary", return_value=[]), \
                mock.patch.object(dump_stock_flash, "read_info", return_value=None):
            readout_espressif.read_out(self.ctx, readout_espressif.chips.ESP32C3, "FWSW-E32NEW-NEW-ESP32C3", "1.0.0",
                                      "1000abcdef")
        sent.assert_not_called()
        waited.assert_not_called()
        # A firewall rule the stopped run left is taken over, to be removed as this run ends.
        firewalled.assert_called_once_with(self.ctx)
        self.assertEqual(read.call_args.args[0], "192.0.2.77")
        self.assertEqual(self.ctx.state.input(readout.STATE_KEY), "sent")


class TableHashTests(unittest.TestCase):
    """The table's whole sector hashed as read, for a layout added from the
    readout to be held to (layouts.Seen)."""

    def test_it_is_the_sectors_wherever_the_table_is(self):
        for at in flashmap.TABLE_OFFSETS:
            flash = bytearray(b"\xff" * 0x10000)
            flash[at:at + 4] = flashmap.ENTRY_MAGIC + b"\x01\x02"
            flash[at + 28] = 1  # a flag, which a list of the entries would lose
            self.assertEqual(readout_espressif.table_sha256(bytes(flash)),
                             hashlib.sha256(flash[at:at + flashmap.TABLE_SIZE]).hexdigest())

    def test_none_without_a_table(self):
        self.assertIsNone(readout_espressif.table_sha256(b"\xff" * 0x10000))


class BackOnSonoffTests(unittest.TestCase):
    """A readout's end: the device restarted by its bridge, else switched off
    and on by the person."""

    def setUp(self):
        start_run(self)

    def test_restarted_by_the_bridge_nobody_is_asked(self):
        self.ctx.state.set_input(readout_espressif.BRIDGE_HOST, "192.0.2.77")
        with mock.patch.object(readout_espressif.installer, "restart_into_sonoff", return_value=True) as restarted, \
                mock.patch.object(prompts, "wait_for_key") as asked:
            self.assertTrue(readout_espressif.back_on_sonoff(self.ctx))
        restarted.assert_called_once_with(self.ctx, "192.0.2.77")
        asked.assert_not_called()
        self.assertEqual(self.ctx.state.input(readout.STATE_KEY), "read")

    def test_a_bridge_that_will_not_restart_has_the_person_asked(self):
        self.ctx.state.set_input(readout_espressif.BRIDGE_HOST, "192.0.2.77")
        with mock.patch.object(readout_espressif.installer, "restart_into_sonoff", return_value=False), \
                mock.patch.object(prompts, "wait_for_key") as asked, \
                mock.patch.object(readout_espressif.installer, "back_on_sonoff", return_value=True):
            self.assertTrue(readout_espressif.back_on_sonoff(self.ctx))
        asked.assert_called_once()

    def switched_back(self, answers):
        """back_on_sonoff after the person switched it off and on, Sonoff's
        firmware answering as `answers` says, 200 s passing at each look."""
        import itertools
        with mock.patch.object(prompts, "wait_for_key"), \
                mock.patch.object(readout_espressif.installer, "back_on_sonoff", return_value=answers), \
                mock.patch.object(readout_espressif.time, "monotonic", side_effect=itertools.count(0, 200)), \
                mock.patch.object(readout_espressif.time, "sleep"):
            return readout_espressif.back_on_sonoff(self.ctx)

    def test_switched_back_on_it_is_read_once_sonoff_answers(self):
        self.assertTrue(self.switched_back(True))
        self.assertEqual(self.ctx.state.input(readout.STATE_KEY), "read")

    def test_never_answering_as_sonoff_is_said_so(self):
        self.assertFalse(self.switched_back(False))
        self.assertNotEqual(self.ctx.state.input(readout.STATE_KEY), "read")

    def test_on_its_own_network_the_person_is_asked_to_rejoin_theirs(self):
        self.ctx.state.set_input(readout_espressif.BRIDGE_HOST, readout_espressif.setup_network.SETUP_HOST)
        with mock.patch.object(readout_espressif.installer, "restart_into_sonoff") as restarted, \
                mock.patch.object(prompts, "wait_for_key") as asked, \
                mock.patch.object(readout_espressif.installer, "back_on_sonoff", return_value=True):
            readout_espressif.back_on_sonoff(self.ctx)
        restarted.assert_not_called()
        asked.assert_called_once()


def flash_with(apps, nvs=b"settings", tail=b""):
    """A 2 MB flash: a table at 0x8000 (nvs, ota_0, ota_1), and in each slot an
    app of (project, version, build hash), or nothing; `nvs` its settings,
    `tail` what an earlier firmware left past the app in its slot."""
    import struct
    flash = bytearray(b"\xff" * 0x200000)
    entries = [("nvs", 1, 2, 0x9000, 0x5000), ("ota_0", 0, 0x10, 0x10000, 0x80000), ("ota_1", 0, 0x11, 0x90000, 0x80000)]
    for n, (label, kind, subtype, offset, size) in enumerate(entries):
        flash[0x8000 + 32 * n:0x8000 + 32 * (n + 1)] = (b"\xaa\x50" + bytes([kind, subtype]) + struct.pack("<II", offset, size)
                                                       + label.encode().ljust(16, b"\0") + b"\0" * 4)
    flash[0x9000:0x9000 + len(nvs)] = nvs
    for (_, _, _, offset, _), app in zip(entries[1:], apps):
        if app is None:
            continue
        project, version, built = app
        image = bytearray(b"\xe9" + b"\0" * 511)
        struct.pack_into("<I", image, 32, 0xABCD5432)
        image[32 + 16:32 + 48] = version.encode().ljust(32, b"\0")
        image[32 + 48:32 + 80] = project.encode().ljust(32, b"\0")
        image[32 + 144:32 + 176] = built
        flash[offset:offset + len(image)] = image
        flash[offset + 0x40000:offset + 0x40000 + len(tail)] = tail
    return bytes(flash)


class FirmwareOfTests(unittest.TestCase):
    """What every genuine readout of a model and version shares, for the
    website to tell those that agree from one that does not."""

    SONOFF = ("esp32_fw", "1.1.0", bytes(range(32)))
    BRIDGE = ("autoflash_bridge", "4.4.6", bytes(32))

    def test_two_devices_settings_and_leftovers_apart_agree(self):
        one = readout_espressif.firmware_of(flash_with([self.SONOFF, self.BRIDGE], nvs=b"mine", tail=b"old"))
        two = readout_espressif.firmware_of(flash_with([self.BRIDGE, self.SONOFF], nvs=b"yours", tail=b"older"))
        self.assertEqual(one, two)
        self.assertEqual(one["apps"], [{"project": "esp32_fw", "version": "1.1.0", "elf_sha256": bytes(range(32)).hex()}])
        self.assertRegex(one["table"], r"^[0-9a-f]{64}$")

    def test_another_build_does_not(self):
        other = ("esp32_fw", "1.1.0", bytes(range(1, 33)))
        self.assertNotEqual(readout_espressif.firmware_of(flash_with([self.SONOFF, self.BRIDGE])),
                            readout_espressif.firmware_of(flash_with([other, self.BRIDGE])))

    def test_a_flash_with_no_table_has_none(self):
        self.assertEqual(readout_espressif.firmware_of(b"\xff" * 0x10000), {})

    def test_a_table_without_flags_digests_as_earlier_tools_did(self):
        # The website hashes this: readouts of such a table from this tool and
        # earlier ones, which read no flags, must still agree.
        rows = [["nvs", 1, 2, 0x9000, 0x5000], ["ota_0", 0, 0x10, 0x10000, 0x80000],
                ["ota_1", 0, 0x11, 0x90000, 0x80000]]
        self.assertEqual(readout_espressif.firmware_of(flash_with([self.SONOFF, self.BRIDGE]))["table"],
                         hashlib.sha256(json.dumps(rows).encode()).hexdigest())

    def test_a_flag_set_tells_two_tables_apart(self):
        # The BASICR4's esp_secure_cert is flagged encrypted: a table alike
        # but for that is not the same table.
        plain = flash_with([self.SONOFF, self.BRIDGE])
        flagged = bytearray(plain)
        flagged[0x8000 + 28] = 1
        self.assertNotEqual(readout_espressif.firmware_of(plain)["table"],
                            readout_espressif.firmware_of(bytes(flagged))["table"])

    def test_a_read_that_does_not_come_through_says_why_plainly(self):
        # As the Beken readout says it (test_readout_beken).
        import contextlib
        from types import SimpleNamespace
        from tools.autoflash import errors, output
        ctx = SimpleNamespace(state=mock.Mock())
        with mock.patch.object(output, "working", side_effect=lambda text: contextlib.nullcontext()), \
                mock.patch.object(output, "log_only"), mock.patch.object(output, "event"), \
                mock.patch.object(output, "say") as said, \
                mock.patch.object(readout_espressif.dump_stock_flash, "read_dump", side_effect=TimeoutError("timed out")), \
                self.assertRaises(errors.Abort) as stopped:
            readout_espressif.read_through(ctx, "192.0.2.60")
        self.assertIn("could not be read: the device did not answer in time. Try again later.", str(stopped.exception))
        said.assert_any_call("    The read did not come through: the device did not answer in time. Try again later")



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
            found = readout_espressif.find_bridge(ctx, sent=True)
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
