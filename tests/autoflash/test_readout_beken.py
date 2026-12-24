"""A readout of a Beken device: the stock firmware found in the offered file,
the round trip driven through the proven helpers, nothing sent without PROCEED."""
import contextlib
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tools.autoflash import kinds
from tools.autoflash import readout_beken as rb
from tools.beken import fota_wrap, layouts, rbl


def a_ctx() -> SimpleNamespace:
    state = SimpleNamespace(_d={}, set_input=lambda k, v: state._d.__setitem__(k, v),
                            input=lambda k: state._d.get(k), require=lambda *k: [state._d[x] for x in k])
    state._d["device_ip"] = "192.0.2.60"
    state._d["device_mac"] = "12:34:56:ab:cd:ef"
    return SimpleNamespace(state=state, dir=None, listen_ip=lambda: "192.0.2.141",
                           email=lambda: "me@example.com", ewelink_env=lambda: {"EWELINK_PASSWORD": "pw"},
                           ewelink=mock.sentinel.account)


def s61_app() -> bytes:
    """A minimal app carrying the known 4 MB BK7238 table, as layouts reads it."""
    from tests.beken.test_layouts import an_app
    return an_app(layouts.BEKEN_4M.partitions)


class StockFromOfferedTests(unittest.TestCase):
    def offered(self, data):
        return [SimpleNamespace(name="user1.bin", version="1.0.2", data=data)]

    def test_the_offered_stock_fota_gives_its_rbl_and_table(self):
        app = s61_app()
        rbl_image = rbl.pack(app, name="app", version="1.0.2")
        fota = fota_wrap.wrap(rbl_image, name="FWSW-01-S61-BK7238", version="1.0.2")
        found = rb.stock_from_offered(self.offered(fota), {"FWSW-01-S61-BK7238"})
        self.assertIsNotNone(found)
        self.assertEqual(found.rbl, rbl_image)
        self.assertEqual(found.layout.key, layouts.BEKEN_4M.key)

    def test_its_version_is_the_images_own_else_the_offers(self):
        rbl_image = rbl.pack(s61_app(), name="app", version="1.0.3")
        listed = [SimpleNamespace(name="user1.bin", version="1.0.2", data=b"fota")]
        for inside, expected in (("1.0.3", "1.0.3"), ("", "1.0.2")):
            with self.subTest(inside), \
                    mock.patch.object(rb.fota_wrap, "unwrap", return_value=[("app", inside, rbl_image)]):
                self.assertEqual(rb.stock_from_offered(listed, {"app"}).version, expected)

    def test_a_file_that_is_not_a_known_table_is_passed_over(self):
        self.assertIsNone(rb.stock_from_offered(self.offered(b"not a fota"), {"FWSW-01-S61-BK7238"}))

    def test_a_file_under_another_name_than_the_one_learned_is_passed_over(self):
        # The name may come from the public list, eWeLink's own file fetched
        # apart from it: another device's, whole and on the same table, put
        # back would leave the device unable to start.
        def named(name):
            return SimpleNamespace(name="user1.bin", version="1.0.2", data=fota_wrap.wrap(
                rbl.pack(s61_app(), name="app", version="1.0.2"), name=name, version="1.0.2"))
        other, own = named("FWSW-01-OTHER-BK7238"), named("FWSW-01-S61-BK7238")
        learned = SimpleNamespace(name="FWSW-01-S61-BK7238")
        self.assertIsNone(rb.reads(learned, [other], kinds.SONOFF_S61))
        self.assertEqual(rb.reads(learned, [other, own], kinds.SONOFF_S61).file, own.data)


class KeptOfferedTests(unittest.TestCase):
    """The offered file, kept in the device's folder before the reader goes in."""

    MAC = "12:34:56:ab:cd:ef"
    KIND = kinds.SONOFF_S61

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patch = mock.patch.object(rb.records, "DEVICES", Path(folder.name))
        patch.start()
        self.addCleanup(patch.stop)

    def fota(self, app=None, name=None):
        return fota_wrap.wrap(rbl.pack(app or s61_app(), name="app", version="1.0.2"),
                              name=name or self.KIND.wrapper_model, version="1.0.2")

    def left(self):
        return rb.saved_stock(self.MAC, self.KIND)

    def test_a_device_left_on_the_reader_has_the_file_kept_then(self):
        self.assertIsNone(self.left())
        file = self.fota()
        rb.records.keep_offered(self.MAC, file)
        found = self.left()
        self.assertEqual((found.rbl, found.version, found.layout, found.file),
                         (fota_wrap.unwrap(file)[0][2], "1.0.2", layouts.BEKEN_4M, file))
        self.assertIsNone(rb.saved_stock(None, self.KIND))

    def test_it_is_checked_as_the_offer_is(self):
        whole = self.fota()
        for why, file in (("another firmware's name", self.fota(name="FWSW-01-OTHER-BK7238")),
                          ("an unknown partition table", self.fota(app=b"\0" * 4096)),
                          ("cut short", whole[:-1]), ("a byte changed", whole[:-1] + bytes([whole[-1] ^ 1]))):
            with self.subTest(why):
                rb.records.keep_offered(self.MAC, file)
                self.assertIsNone(self.left())

    def test_it_is_no_backup_and_leaves_the_devices_own_alone(self):
        rb.records.keep_offered(self.MAC, self.fota())
        self.assertIsNone(rb.records.find_backup(self.MAC))
        self.assertEqual(rb.saved_stock(self.MAC, self.KIND).version, "1.0.2")   # put_back's, with no backup
        original = rbl.pack(s61_app(), name="app", version="1.0.0")
        directory, saved = rb.records.save_beken_backup(self.MAC, b"own data", original, "1.0.0", file_version="1.0.0")
        self.assertTrue(saved)
        before = {path.name: path.read_bytes() for path in directory.iterdir()}
        rb.records.keep_offered(self.MAC, self.fota())
        self.assertEqual({path.name: path.read_bytes() for path in directory.iterdir()}, before)
        self.assertEqual(rb.saved_stock(self.MAC, self.KIND).version, "1.0.0")   # the backup's first

    def test_with_the_kind_not_known_it_is_held_to_a_listed_beken_kinds_name(self):
        for name, used in ((self.KIND.wrapper_model, True), ("FWSW-01-OTHER-BK7238", False),
                           (kinds.SONOFF_S60.wrapper_model, False)):
            with self.subTest(name):
                rb.records.keep_offered(self.MAC, self.fota(name=name))
                self.assertEqual(rb.saved_stock(self.MAC, None) is not None, used)
        rb.records.keep_offered(self.MAC, self.fota())
        self.assertIsNone(rb.saved_stock(self.MAC, kinds.SONOFF_BASIC_1GS), "another kind's name")

    def test_a_backup_whose_app_names_another_firmware_gives_way_to_the_file_kept(self):
        def app(name):
            return s61_app() + b"\0" + name.encode() + b"\0"
        rb.records.keep_offered(self.MAC, self.fota())
        for name, version in (("FWSW-01-OTHER-BK7238", "1.0.2"), (self.KIND.wrapper_model, "1.0.0")):
            with self.subTest(name), mock.patch.object(rb.images, "backup_copy", return_value=(
                    rbl.pack(app(name), name="app", version="1.0.0"), "1.0.0", layouts.BEKEN_4M)):
                self.assertEqual(rb.saved_stock(self.MAC, self.KIND).version, version)

    def test_it_is_kept_whole_or_not_at_all(self):
        # The disk filling part way through: the file kept before stays, whole.
        first = self.fota()
        rb.records.keep_offered(self.MAC, first)
        write = Path.write_bytes

        def full(path, data):
            write(path, data[:len(data) // 2])
            raise OSError(28, "No space left on device")
        with mock.patch.object(Path, "write_bytes", full), self.assertRaises(OSError):
            rb.records.keep_offered(self.MAC, first + b"newer")
        self.assertEqual(rb.records.offered_kept(self.MAC), first)
        self.assertEqual([path.name for path in rb.records.device_dir(self.MAC).iterdir()], [rb.records.OFFERED])


class RevertTests(unittest.TestCase):
    def test_a_fetch_that_asked_for_nothing_restarts_openbeken_by_its_boot(self):
        # As every restart is judged (restart.restart_openbeken).
        def serve(ctx, image, what, fetch, unstick=None):
            self.assertIs(unstick(), True)
            return 4.0
        with mock.patch.object(rb.onward, "serve_to_device", side_effect=serve), \
                mock.patch.object(rb.restart, "restart_openbeken", return_value=True) as restarted, \
                mock.patch.object(rb.output, "event"), mock.patch.object(rb.output, "say"):
            rb.revert_to_sonoff(a_ctx(), "192.0.2.50", SimpleNamespace(rbl=b"rbl", version="1.0.2"))
        restarted.assert_called_once_with("192.0.2.50")


class ReadoutImageTests(unittest.TestCase):
    def test_it_refuses_a_file_that_is_not_the_pin(self):
        with mock.patch.object(rb, "PIN", {"file": rb.PIN["file"], "sha256": "0" * 64}):
            with self.assertRaisesRegex(rb.Abort, "not the file firmware.json pins"):
                rb.readout_image()

    def test_the_pinned_file_is_returned(self):
        self.assertGreater(len(rb.readout_image()), 1000)


class RoundTripTests(unittest.TestCase):
    def setUp(self):
        for name in ("say", "tell", "transient_begin", "transient_end", "progress", "progress_clear"):
            patch = mock.patch.object(rb.output, name)
            patch.start()
            self.addCleanup(patch.stop)
        self.found = rb.Stock(b"RBL\0stock", "1.0.2", layouts.BEKEN_4M)
        self.device = {"deviceid": "1000abcdef", "name": "Hall light", "productModel": "S61STPF",
                       "params": {"staMac": "12:34:56:ab:cd:ef"}}
        self.ctx = a_ctx()
        # On Sonoff's firmware, as a readout begins: not the readout firmware already.
        for patch in (mock.patch.object(rb.openbeken, "is_readout", return_value=False),
                      mock.patch.object(rb.readout_device, "own_mac", return_value="12:34:56:ab:cd:ef"),
                      mock.patch.object(rb.records, "read_device", return_value={}),
                      mock.patch.object(rb.hostsys, "mac_of", return_value=None)):
            patch.start()
            self.addCleanup(patch.stop)

    def round_trip(self, version: str = "1.0.2"):
        """The device read (rb.read), then put back (rb.restore), as
        readout.read_in_full takes every family's: what was read, and
        whether Sonoff's firmware answered again."""
        got = rb.read(self.ctx, self.found, "FWSW-01-S61-BK7238", version, self.device)
        return got, rb.restore(self.ctx, self.found, got, self.device)

    def test_nothing_is_sent_without_proceed(self):
        asked = mock.Mock()
        with mock.patch.object(rb.prompts, "warning_box", asked.warning), \
                mock.patch.object(rb.prompts, "require_word", asked.word), \
                mock.patch.object(rb, "deliver_readout") as sent:
            asked.word.side_effect = rb.prompts.Declined("q")
            with self.assertRaises(rb.prompts.Declined):
                rb.read(self.ctx, self.found, "FWSW-01-S61-BK7238", "1.0.2", self.device)
        sent.assert_not_called()
        # Warned not to cut its power before being asked.
        self.assertEqual([call[0] for call in asked.mock_calls], ["warning", "word"])
        self.assertIn("DO NOT CUT ITS POWER", " ".join(asked.warning.call_args.args[1]))

    def test_proceed_runs_the_round_trip_in_order(self):
        order = []
        with mock.patch.object(rb.prompts, "warning_box"), \
                mock.patch.object(rb.prompts, "require_word", return_value=True), \
                mock.patch.object(rb, "deliver_readout", side_effect=lambda *a: order.append("deliver")), \
                mock.patch.object(rb, "wait_for_openbeken", side_effect=lambda ctx: order.append("wait") or "192.0.2.60"), \
                mock.patch.object(rb.openbeken, "info", return_value={"build": "obk", "chipset": "BK7238"}), \
                mock.patch.object(rb, "read_whole_flash", side_effect=lambda ctx, host: order.append("read") or b"\xff" * rb.WHOLE_FLASH), \
                mock.patch.object(rb.records, "save_beken_backup", return_value=(None, False)), \
                mock.patch.object(rb, "revert_to_sonoff", side_effect=lambda *a: order.append("revert")), \
                mock.patch.object(rb, "wait_for_sonoff",
                                  side_effect=lambda ctx, did, host: order.append(("sonoff", host)) or True):
            got, back = self.round_trip()
        self.assertEqual(order, ["deliver", "wait", "read", "revert", ("sonoff", "192.0.2.60")])
        self.assertEqual((len(got.flash), got.info, back),
                         (rb.WHOLE_FLASH, {"openbeken": "obk", "chipset": "BK7238"}, True))

    def test_the_offered_file_is_kept_before_the_reader_is_sent(self):
        # A read cut off leaves no backup, and eWeLink may offer nothing by the next run.
        order = []
        self.found.file = b"the offered file"
        with mock.patch.object(rb.prompts, "warning_box"), \
                mock.patch.object(rb.prompts, "require_word", side_effect=lambda *a, **k: order.append("asked") or True), \
                mock.patch.object(rb.records, "keep_offered", side_effect=lambda *kept: order.append(kept)), \
                mock.patch.object(rb, "deliver_readout", side_effect=lambda *a: order.append("sent")), \
                mock.patch.object(rb, "wait_for_openbeken", side_effect=rb.Abort("cut off")), \
                self.assertRaises(rb.Abort):
            rb.read(self.ctx, self.found, "FWSW-01-S61-BK7238", "1.0.2", self.device)
        self.assertEqual(order, ["asked", ("12:34:56:ab:cd:ef", b"the offered file"), "sent"])

    def test_another_device_on_the_reader_is_neither_read_nor_written(self):
        # Found there already, or answering where the reader had just been sent.
        rb.readout_device.own_mac.return_value = "12:34:56:ab:cd:01"
        for already, words in ((True, "Nothing was put on it"), (False, "without --device-ip")):
            with self.subTest(already=already), mock.patch.object(rb.prompts, "warning_box"), \
                    mock.patch.object(rb.prompts, "require_word", return_value=True), \
                    mock.patch.object(rb.openbeken, "is_readout", return_value=already), \
                    mock.patch.object(rb.records, "keep_offered") as kept, \
                    mock.patch.object(rb, "deliver_readout"), \
                    mock.patch.object(rb, "wait_for_openbeken", return_value="192.0.2.61"), \
                    mock.patch.object(rb, "read_whole_flash") as read, \
                    mock.patch.object(rb, "revert_to_sonoff") as back:
                self.found.file = b"the offered file"
                with self.assertRaisesRegex(rb.Abort, "is not 'Hall light'.*" + words) as stopped:
                    self.round_trip()
                self.assertEqual(stopped.exception.failure, "device-not-found")
                read.assert_not_called()
                back.assert_not_called()
                self.assertEqual(kept.called, not already)

    def test_the_file_and_the_backup_go_under_the_devices_mac_not_an_extenders(self):
        self.ctx.state.set_input("device_mac", "12:34:56:ab:cd:99")
        self.found.file = b"the offered file"
        with mock.patch.object(rb.prompts, "warning_box"), \
                mock.patch.object(rb.prompts, "require_word", return_value=True), \
                mock.patch.object(rb.records, "keep_offered") as kept, \
                mock.patch.object(rb, "deliver_readout"), \
                mock.patch.object(rb, "wait_for_openbeken", return_value="192.0.2.60"), \
                mock.patch.object(rb.openbeken, "info", return_value={}), \
                mock.patch.object(rb, "read_whole_flash", return_value=b"\xff" * rb.WHOLE_FLASH), \
                mock.patch.object(rb.records, "save_beken_backup", return_value=(None, False)) as backup, \
                mock.patch.object(rb, "revert_to_sonoff"), mock.patch.object(rb, "wait_for_sonoff", return_value=True):
            self.round_trip()
        self.assertEqual((kept.call_args.args[0], backup.call_args.args[0]), ("12:34:56:ab:cd:ef",) * 2)

    def test_no_room_to_keep_it_stops_before_the_reader_is_sent_but_nothing_once_it_is_on(self):
        self.found.file = b"the offered file"
        for on_reader in (False, True):
            with self.subTest(on_reader=on_reader), mock.patch.object(rb.prompts, "warning_box"), \
                    mock.patch.object(rb.prompts, "require_word", return_value=True), \
                    mock.patch.object(rb.openbeken, "is_readout", return_value=on_reader), \
                    mock.patch.object(rb.records, "keep_offered", side_effect=OSError(28, "No space left on device")), \
                    mock.patch.object(rb, "deliver_readout") as sent, \
                    mock.patch.object(rb.output, "log_only"), \
                    mock.patch.object(rb.openbeken, "info", return_value={}), \
                    mock.patch.object(rb, "read_whole_flash", return_value=b"\xff" * rb.WHOLE_FLASH) as read, \
                    mock.patch.object(rb.records, "save_beken_backup", return_value=(None, False)), \
                    mock.patch.object(rb, "revert_to_sonoff") as back, \
                    mock.patch.object(rb, "wait_for_sonoff", return_value=True):
                if on_reader:
                    self.round_trip()
                    read.assert_called_once()
                    back.assert_called_once()
                else:
                    with self.assertRaisesRegex(rb.Abort, "no room to save"):
                        self.round_trip()
                    self.assertIsNone(self.ctx.state.input(rb.STATE_KEY), "the device still on Sonoff's firmware")
                sent.assert_not_called()

    def test_no_room_for_the_backup_does_not_keep_sonoffs_firmware_off_the_device(self):
        with mock.patch.object(rb.prompts, "warning_box"), \
                mock.patch.object(rb.prompts, "require_word", return_value=True), \
                mock.patch.object(rb, "deliver_readout"), \
                mock.patch.object(rb, "wait_for_openbeken", return_value="192.0.2.60"), \
                mock.patch.object(rb.openbeken, "info", return_value={}), \
                mock.patch.object(rb, "read_whole_flash", return_value=b"\xff" * rb.WHOLE_FLASH), \
                mock.patch.object(rb.records, "save_beken_backup", side_effect=OSError(28, "No space left on device")), \
                mock.patch.object(rb, "revert_to_sonoff") as back, \
                mock.patch.object(rb, "wait_for_sonoff", return_value=True):
            got, _ = self.round_trip()
        self.assertIsNone(got.backup)
        back.assert_called_once()
        self.assertIn("could not be kept as a backup", rb.output.tell.call_args.args[0])

    def test_one_left_on_the_reader_and_read_out_notes_how_it_was_put_back_and_one_just_sent_it_nothing(self):
        def ends(back=True, state=None):
            def wait(ctx, *_args, **_kwargs):
                if state:
                    ctx.state.set_input(rb.STATE_KEY, state)
                return back
            return wait
        self.found.source = rb.FROM_KEPT
        for left, wait, ended in ((True, ends(), rb.BACK), (True, ends(False), rb.NOT_ONLINE),
                                  (True, ends(False, rb.REPLACED), rb.ON_READER), (False, ends(), None),
                                  (True, KeyboardInterrupt, rb.NOT_ONLINE)):
            self.ctx.state.set_input(rb.PUT_BACK, None)
            self.ctx.state.set_input(rb.STATE_KEY, rb.LEFT if left else None)
            with self.subTest(left=left, ended=ended), mock.patch.object(rb.prompts, "warning_box"), \
                    mock.patch.object(rb.prompts, "require_word", return_value=True), \
                    mock.patch.object(rb, "deliver_readout"), \
                    mock.patch.object(rb, "wait_for_openbeken", return_value="192.0.2.60"), \
                    mock.patch.object(rb.openbeken, "info", return_value={}), \
                    mock.patch.object(rb, "read_whole_flash", return_value=b"\xff" * rb.WHOLE_FLASH), \
                    mock.patch.object(rb.records, "save_beken_backup", return_value=(None, False)), \
                    mock.patch.object(rb, "revert_to_sonoff"), \
                    mock.patch.object(rb, "wait_for_sonoff", side_effect=wait), \
                    contextlib.suppress(KeyboardInterrupt):
                self.round_trip()
            self.assertEqual(self.ctx.state.input(rb.PUT_BACK), ended and {"source": rb.FROM_KEPT, "outcome": ended})

    def test_one_left_on_the_reader_whose_read_is_cut_off_is_noted_still_on_it(self):
        self.ctx.state.set_input(rb.STATE_KEY, rb.LEFT)
        with mock.patch.object(rb.prompts, "warning_box"), \
                mock.patch.object(rb.prompts, "require_word", return_value=True), \
                mock.patch.object(rb.openbeken, "info", return_value={}), \
                mock.patch.object(rb, "read_whole_flash", side_effect=rb.Abort(rb.LOST)), self.assertRaises(rb.Abort):
            self.round_trip()
        self.assertEqual(self.ctx.state.input(rb.PUT_BACK), {"source": rb.FROM_OFFER, "outcome": rb.ON_READER})

    def test_a_device_found_on_the_reader_as_the_readout_began_is_sent_nothing_though_a_look_misses_it(self):
        self.ctx.state.set_input(rb.STATE_KEY, rb.LEFT)   # openbeken.is_readout says no, as one look may
        with mock.patch.object(rb.prompts, "warning_box"), \
                mock.patch.object(rb.prompts, "require_word", return_value=True), \
                mock.patch.object(rb, "deliver_readout") as sent, \
                mock.patch.object(rb.openbeken, "info", return_value={}), \
                mock.patch.object(rb, "read_whole_flash", return_value=b"\xff" * rb.WHOLE_FLASH), \
                mock.patch.object(rb.records, "save_beken_backup", return_value=(None, False)), \
                mock.patch.object(rb, "revert_to_sonoff"), mock.patch.object(rb, "wait_for_sonoff", return_value=True):
            self.round_trip()
        sent.assert_not_called()

    def test_sonoffs_firmware_not_fetched_whole_says_the_device_is_still_on_the_reader(self):
        # And is a failure, not a device passed by, as NothingWritten would have it.
        for raised in (rb.NothingWritten("the device asked for nothing", failure="device-no-answer"),
                       rb.StoppedPartWay("the delivery stopped part way")):
            with self.subTest(type(raised)), mock.patch.object(rb.onward, "serve_to_device", side_effect=raised), \
                    self.assertRaises(rb.Abort) as stopped:
                rb.revert_to_sonoff(self.ctx, "192.0.2.60", self.found)
            self.assertNotIsInstance(stopped.exception, rb.NothingWritten)
            self.assertEqual(stopped.exception.failure, raised.failure)
            self.assertIn(rb.STILL_ON_READOUT, str(stopped.exception))

    def test_the_wait_for_sonoff_looks_for_the_reader_where_it_answered(self):
        # Found at another address than the device had (a new lease), or there
        # already from a readout stopped part way: the wait looks there.
        for already, found, host in ((False, "192.0.2.61", "192.0.2.61"), (True, None, "192.0.2.60")):
            with self.subTest(already=already), mock.patch.object(rb.prompts, "warning_box"), \
                    mock.patch.object(rb.prompts, "require_word", return_value=True), \
                    mock.patch.object(rb.openbeken, "is_readout", return_value=already), \
                    mock.patch.object(rb, "deliver_readout"), \
                    mock.patch.object(rb, "wait_for_openbeken", return_value=found), \
                    mock.patch.object(rb.openbeken, "info", return_value={}), \
                    mock.patch.object(rb, "read_whole_flash", return_value=b"\xff" * rb.WHOLE_FLASH), \
                    mock.patch.object(rb.records, "save_beken_backup", return_value=(None, False)), \
                    mock.patch.object(rb, "revert_to_sonoff"), \
                    mock.patch.object(rb, "wait_for_sonoff", return_value=True) as waited:
                self.round_trip()
            waited.assert_called_once_with(self.ctx, "1000abcdef", host=host)

    def test_the_record_says_the_reader_stands_in_for_sonoff_until_it_is_fetched_back(self):
        # So a Ctrl-C meanwhile ends by saying to run the readout again: on a
        # Beken device, switching it off and on starts the reader, not Sonoff.
        seen = {}
        key = rb.STATE_KEY
        with mock.patch.object(rb.prompts, "warning_box"), \
                mock.patch.object(rb.prompts, "require_word", return_value=True), \
                mock.patch.object(rb, "deliver_readout", side_effect=lambda *a: seen.setdefault(
                    "delivering", self.ctx.state.input(key))), \
                mock.patch.object(rb, "wait_for_openbeken", return_value="192.0.2.60"), \
                mock.patch.object(rb.openbeken, "info", return_value={}), \
                mock.patch.object(rb, "read_whole_flash", return_value=b"\xff" * rb.WHOLE_FLASH), \
                mock.patch.object(rb.records, "save_beken_backup", return_value=(None, False)), \
                mock.patch.object(rb, "revert_to_sonoff", side_effect=lambda *a: seen.setdefault(
                    "reverting", self.ctx.state.input(key))), \
                mock.patch.object(rb, "wait_for_sonoff", return_value=True):
            self.round_trip()
        self.assertEqual(seen, {"delivering": rb.REPLACED, "reverting": rb.REPLACED})
        self.assertEqual(self.ctx.state.input(key), "read")

    def test_the_devices_own_data_is_kept_from_the_whole_flash_read(self):
        flash = bytes(range(256)) * (rb.WHOLE_FLASH // 256)
        with mock.patch.object(rb.prompts, "warning_box"), \
                mock.patch.object(rb.prompts, "require_word", return_value=True), \
                mock.patch.object(rb, "deliver_readout"), \
                mock.patch.object(rb, "wait_for_openbeken", return_value="192.0.2.60"), \
                mock.patch.object(rb.openbeken, "info", return_value={}), \
                mock.patch.object(rb, "read_whole_flash", return_value=flash), \
                mock.patch.object(rb.records, "save_beken_backup", return_value=(None, False)) as kept, \
                mock.patch.object(rb, "revert_to_sonoff"), mock.patch.object(rb, "wait_for_sonoff", return_value=True):
            # The device ran 1.0.0; eWeLink offered 1.0.2.
            self.round_trip("1.0.0")
        mac, data, stock, version = kept.call_args.args
        self.assertEqual((mac, stock, version), ("12:34:56:ab:cd:ef", b"RBL\0stock", "1.0.0"))
        self.assertEqual(kept.call_args.kwargs["file_version"], "1.0.2")
        self.assertEqual(data, flash[rb.records.BEKEN_REGION[0]:])

    def test_revert_uses_the_revert_command_and_the_offered_rbl(self):
        served = {}
        with mock.patch.object(rb.onward, "serve_to_device",
                               side_effect=lambda ctx, image, what, fetch, unstick=None: served.update(image=image, what=what) or 1.0), \
                mock.patch.object(rb.openbeken, "command") as command:
            rb.revert_to_sonoff(self.ctx, "192.0.2.60", self.found)
            fetch = rb.onward.serve_to_device.call_args.args[3]
            fetch("http://192.0.2.141:8088/firmware.rbl")
        self.assertEqual(served["image"], b"RBL\0stock")
        command.assert_called_once_with("192.0.2.60", "AutoflashRevertToStock http://192.0.2.141:8088/firmware.rbl")

    def test_a_readout_found_already_on_the_readout_firmware_reads_through_it(self):
        rb.openbeken.is_readout.return_value = True
        with mock.patch.object(rb.prompts, "warning_box"), \
                mock.patch.object(rb.prompts, "require_word", return_value=True), \
                mock.patch.object(rb, "deliver_readout") as sent, \
                mock.patch.object(rb, "wait_for_openbeken") as waited, \
                mock.patch.object(rb.openbeken, "info", return_value={"build": "obk", "chipset": "BK7238"}), \
                mock.patch.object(rb, "read_whole_flash", return_value=b"\xff" * rb.WHOLE_FLASH) as read, \
                mock.patch.object(rb.records, "save_beken_backup", return_value=(None, False)), \
                mock.patch.object(rb, "revert_to_sonoff"), mock.patch.object(rb, "wait_for_sonoff", return_value=True):
            self.round_trip()
        sent.assert_not_called()
        waited.assert_not_called()
        self.assertEqual(read.call_args.args[1], "192.0.2.60")


class WaitForOpenBekenTests(unittest.TestCase):
    def test_sonoffs_firmware_still_answering_stops_it_unasked_saying_to_try_again(self):
        # As a conversion's J1 and K1 (arrival.until_back's from_sonoff): the
        # reader was not installed, and a switch off and on would not install it.
        ctx = a_ctx()
        with mock.patch.object(rb, "_poll", side_effect=rb.arrival.NotBack), \
                mock.patch.object(rb.arrival, "still_on_sonoff", return_value=True), \
                mock.patch.object(rb.arrival.prompts, "ask_choice", side_effect=rb.prompts.QuitRun(130)) as asked, \
                mock.patch.object(rb.arrival.prompts, "section"), mock.patch.object(rb.output, "say"), \
                self.assertRaisesRegex(rb.Abort, "^The readout firmware was not installed: "):
            rb.wait_for_openbeken(ctx)
        asked.assert_not_called()


class PollTests(unittest.TestCase):
    def test_a_device_wanting_its_password_is_said_at_once_not_taken_for_not_back(self):
        refused = rb.openbeken.NeedsPassword("192.0.2.50", False)
        with mock.patch("tools.autoflash.join.wait_for", side_effect=refused):
            with self.assertRaises(rb.openbeken.NeedsPassword):
                rb._poll(a_ctx(), lambda host: None, 60)
        with mock.patch("tools.autoflash.join.wait_for", side_effect=rb.Abort("did not answer within 1 minutes")):
            with self.assertRaises(rb.arrival.NotBack):
                rb._poll(a_ctx(), lambda host: None, 60)


class WaitForSonoffTests(unittest.TestCase):
    def wait(self, readout_answers, online=False, wait=rb.SONOFF_WAIT):
        """`readout_answers`: whether the readout firmware answers, in turn; the
        last, from then on. Time passes only as the wait sleeps."""
        self.ctx = a_ctx()
        clock = [0.0]
        said = list(readout_answers)
        self.told = []
        with mock.patch.object(rb, "own_time", side_effect=lambda: clock[0]), \
                mock.patch.object(time, "sleep", side_effect=lambda s: clock.__setitem__(0, clock[0] + s)), \
                mock.patch.object(rb.arrival, "answering", return_value=(None, None, online)), \
                mock.patch.object(rb.openbeken, "is_readout",
                                  side_effect=lambda host: said.pop(0) if len(said) > 1 else said[0]), \
                mock.patch.object(rb.output, "tell", side_effect=self.told.append), \
                mock.patch.object(rb.output, "say"), mock.patch.object(rb.output, "event"):
            back = rb.wait_for_sonoff(self.ctx, "1000abcdef", wait=wait, host="192.0.2.60")
        return back, clock[0]

    def test_the_readout_firmware_back_once_gone_ends_the_wait_saying_so(self):
        # Its bootloader turned Sonoff's image down, and started it again.
        back, waited = self.wait([True, False, False, True])
        self.assertFalse(back)
        self.assertEqual(waited, 30.0, "not the whole wait")
        self.assertEqual(self.told, [f"    {rb.STILL_ON_READOUT}"])
        self.assertEqual(self.ctx.state.input(rb.STATE_KEY), rb.REPLACED)

    def test_one_look_missed_is_not_the_readout_firmware_gone(self):
        # One answer lost while it fetches Sonoff's image: no restart yet, so
        # its answering again is waited out as one that never went.
        back, waited = self.wait([True, False, True])
        self.assertFalse(back)
        self.assertEqual(waited, rb.READOUT_GONE_BY)

    def test_the_readout_firmware_never_gone_ends_the_wait_once_it_had_time_to_go(self):
        back, waited = self.wait([True])
        self.assertFalse(back)
        self.assertEqual(waited, rb.READOUT_GONE_BY)
        self.assertEqual(self.told, [f"    {rb.STILL_ON_READOUT}"])

    def test_a_device_on_neither_is_waited_for_and_told_to_be_switched_off_and_on(self):
        back, waited = self.wait([False])
        self.assertFalse(back)
        self.assertGreaterEqual(waited, rb.SONOFF_WAIT)
        self.assertEqual(self.told, [f"    {rb.readout_device.NOT_ONLINE_YET}"])
        self.assertIsNone(self.ctx.state.input(rb.STATE_KEY))

    def test_one_online_again_is_back(self):
        self.assertEqual(self.wait([True], online=True), (True, 0.0))


class WhoseTests(unittest.TestCase):
    """Whether the device on the reader at an address is the account's device a
    run is for: another device's firmware put on it could leave it unable to
    start."""

    MAC, OTHER = "12:34:56:ab:cd:ef", "12:34:56:ab:cd:01"

    def whose(self, listed, own=None, seen=None, recorded=None, sent=False):
        device = {"deviceid": "1000abcdef", "name": "Hall", "productModel": "S61STPF",
                  "params": {"staMac": listed} if listed else {}}
        with mock.patch.object(rb.readout_device, "own_mac", return_value=own), \
                mock.patch.object(rb.hostsys, "mac_of", return_value=seen), \
                mock.patch.object(rb.records, "read_device", side_effect=lambda mac: (recorded or {}).get(mac, {})):
            return rb.whose("192.0.2.60", device, sent=sent)

    def test_it_is_told_by_either_mac_or_this_computers_record(self):
        ours, others = {"ewelink_id": "1000abcdef"}, {"ewelink_id": "2000bbbbbb"}
        for why, told in (("its own, behind a router", dict(listed=self.MAC, own=self.MAC)),
                          ("its own, behind an extender", dict(listed=self.MAC, own=self.MAC, seen=self.OTHER)),
                          ("the one answering there, its own not read", dict(listed=self.MAC, seen=self.MAC)),
                          ("eWeLink's word before a record's", dict(listed=self.MAC, own=self.MAC,
                                                                    recorded={self.MAC: others})),
                          ("this computer's record", dict(listed=None, own=self.MAC, recorded={self.MAC: ours}))):
            with self.subTest(why):
                self.assertEqual(self.whose(**told), self.MAC)

    def test_another_or_one_nothing_tells_is_left_alone(self):
        others = {"ewelink_id": "2000bbbbbb"}
        for why, told, words in (
                ("another's own MAC", dict(listed=self.MAC, own=self.OTHER), "is not 'Hall'"),
                ("another's MAC there", dict(listed=self.MAC, seen=self.OTHER), "is not 'Hall'"),
                ("recorded as another", dict(listed=None, own=self.MAC, recorded={self.MAC: others}), "is not 'Hall'"),
                ("no record of its MAC", dict(listed=None, own=self.MAC), "could not tell which device"),
                ("no MAC to be had", dict(listed=self.MAC), "could not tell which device")):
            with self.subTest(why), self.assertRaisesRegex(rb.Abort, words + ".*Nothing was put on it"):
                self.whose(**told)

    def test_one_the_reader_was_just_sent_to_is_stopped_only_by_anothers_mac(self):
        self.assertIsNone(self.whose(self.MAC, sent=True))
        self.assertEqual(self.whose(None, own=self.MAC, sent=True), self.MAC)
        with self.assertRaisesRegex(rb.Abort, "is not 'Hall'.*was sent to 'Hall'"):
            self.whose(self.MAC, own=self.OTHER, sent=True)

    def test_its_own_mac_is_its_factory_records_read_through_the_reader(self):
        import struct
        body = b"\x02\x11\x11\x11" + struct.pack("<I", 6) + bytes.fromhex("123456abcdef")
        region = b"TLV\0" + struct.pack("<I", len(body)) + body
        own_mac = rb.readout_device.own_mac
        with mock.patch.object(rb.openbeken, "is_readout", return_value=True) as reader, \
                mock.patch.object(rb.output, "log_only"), \
                mock.patch.object(rb.openbeken, "read_flash", return_value=region.ljust(4096, b"\xff")) as read:
            self.assertEqual(own_mac("192.0.2.60"), self.MAC)
            self.assertEqual(read.call_args.args, ("192.0.2.60", rb.records.BEKEN_REGION[0], 4096))
            for result in ({"return_value": b"\xff" * 4096}, {"side_effect": OSError("short read")}):
                read.configure_mock(**result)
                self.assertIsNone(own_mac("192.0.2.60"))
            read.reset_mock()
            reader.return_value = False   # Sonoff's firmware, or none of ours: not asked
            self.assertIsNone(own_mac("192.0.2.60"))
            read.assert_not_called()


class PutBackTests(unittest.TestCase):
    """A device a readout stopped part way left on the readout firmware: its
    Sonoff firmware put back by the next run."""

    MAC = "12:34:56:ab:cd:ef"
    S61 = kinds.SONOFF_S61

    def setUp(self):
        from tools.autoflash import account
        for name in ("say", "tell", "log_only"):
            patch = mock.patch.object(rb.output, name)
            patch.start()
            self.addCleanup(patch.stop)
        self.ctx = a_ctx()
        self.device = {"deviceid": "1000abcdef", "productModel": "S61STPF", "extra": {"model": self.S61.stock_model},
                       "params": {"staMac": self.MAC}}
        self.ctx.account_devices = mock.Mock(side_effect=lambda: [self.device])
        self.found = rb.Stock(b"RBL\0stock", "1.0.2", layouts.BEKEN_4M)
        self.record = {"ewelink_id": "1000abcdef", "model": "S61STPF"}
        self.asked = account.Asked("1.0.2", self.S61.stock_model, "S61STPF", [], {"offers": [{"x": 1}]}, "1000abcdef")
        for patch in (mock.patch.object(rb.records, "read_device", side_effect=lambda mac: self.record),
                      mock.patch.object(rb.records, "offered_kept", return_value=None),
                      mock.patch.object(rb.records, "find_backup", return_value=None),
                      mock.patch.object(rb.images, "against_stub", return_value=False),
                      mock.patch.object(rb.public_copies, "fetch", side_effect=rb.public_copies.Unavailable("none")),
                      mock.patch.object(rb.offered_firmware, "fetch", return_value=([], [])),
                      mock.patch.object(account, "ask_account", side_effect=lambda ctx, deviceid: self.asked),
                      mock.patch.object(rb.readout_device, "own_mac", return_value=self.MAC),
                      mock.patch.object(rb.openbeken, "is_readout", return_value=False),
                      mock.patch.object(rb, "revert_to_sonoff"),
                      mock.patch.object(rb, "wait_for_sonoff", return_value=True)):
            patch.start()
            self.addCleanup(patch.stop)
        self.ask = account.ask_account

    @staticmethod
    def file(kind, version="1.0.2"):
        return rb.offered_firmware.Offered("user1.bin", version, fota_wrap.wrap(
            rbl.pack(s61_app(), name="app", version=version), name=kind.wrapper_model, version=version))

    def offer(self, *files):
        rb.offered_firmware.fetch.return_value = (list(files), [])

    def put_back(self):
        """The firmware put on the device, and what the run ends by saying."""
        said = rb.put_back(self.ctx, "192.0.2.60")
        rb.revert_to_sonoff.assert_called_once()
        self.assertEqual(rb.revert_to_sonoff.call_args.args[1], "192.0.2.60")
        return rb.revert_to_sonoff.call_args.args[2], said

    def left_alone(self, words):
        with self.assertRaisesRegex(rb.Abort, words) as stopped:
            rb.put_back(self.ctx, "192.0.2.60")
        rb.revert_to_sonoff.assert_not_called()
        return stopped.exception

    def test_from_the_firmware_kept_with_the_backup_eWeLink_asked_nothing(self):
        with mock.patch.object(rb, "saved_stock", return_value=self.found):
            found, said = self.put_back()
        self.ask.assert_not_called()
        self.ctx.account_devices.assert_not_called()
        self.assertIs(found, self.found)
        rb.wait_for_sonoff.assert_called_once_with(self.ctx, "1000abcdef", host="192.0.2.60")
        self.assertIn("Sonoff's firmware 1.0.2 is back", said)

    def noted(self):
        found = self.ctx.state.input(rb.PUT_BACK)
        return found["source"], found["outcome"]

    def test_each_source_is_noted_for_the_report(self):
        file = self.file(self.S61)
        for source in rb.PUT_BACK_SOURCES:
            backup = ((rbl.pack(s61_app(), name="app", version="1.0.2"), "1.0.2", layouts.BEKEN_4M)
                      if source == rb.FROM_BACKUP else None)
            rb.records.offered_kept.return_value = file.data if source == rb.FROM_KEPT else None
            self.offer(*([file] if source == rb.FROM_OFFER else []))
            rb.public_copies.fetch.side_effect = None if source == rb.FROM_PUBLIC else rb.public_copies.Unavailable("none")
            rb.public_copies.fetch.return_value = file.data
            rb.revert_to_sonoff.reset_mock()
            with self.subTest(source), mock.patch.object(rb.images, "backup_copy", return_value=backup):
                self.put_back()
                self.assertEqual(self.noted(), (source, rb.BACK))

    def test_how_it_ended_is_noted_for_the_report(self):
        rb.wait_for_sonoff.return_value = False
        with mock.patch.object(rb, "saved_stock", return_value=self.found):
            for on_reader, ended in ((True, rb.ON_READER), (False, rb.NOT_ONLINE)):
                rb.openbeken.is_readout.return_value = on_reader
                rb.put_back(self.ctx, "192.0.2.60")
                self.assertEqual(self.noted(), (rb.FROM_OFFER, ended))
            rb.wait_for_sonoff.side_effect = KeyboardInterrupt   # written, and the wait stopped
            with self.assertRaises(KeyboardInterrupt):
                rb.put_back(self.ctx, "192.0.2.60")
            self.assertEqual(self.noted(), (rb.FROM_OFFER, rb.NOT_ONLINE))
            rb.revert_to_sonoff.side_effect = rb.Abort("the readout firmware would not fetch it")
            with self.assertRaises(rb.Abort):
                rb.put_back(self.ctx, "192.0.2.60")
            self.assertEqual(self.noted(), (rb.FROM_OFFER, rb.ON_READER))

    def test_none_to_put_back_is_noted_apart_from_ewelink_not_answering(self):
        self.left_alone("found neither")
        self.assertEqual(self.noted(), (None, rb.NONE_FOUND))
        self.ask.side_effect = rb.Abort("no answer")
        self.left_alone("still on the readout firmware")
        self.assertEqual(self.noted(), (None, rb.NOT_ANSWERED))
        self.ctx.account_devices.side_effect = lambda: None
        rb.note_put_back(self.ctx, rb.BACK)
        self.left_alone("could not be asked for it")
        self.assertEqual(self.noted(), (None, rb.NOT_ANSWERED))

    def test_one_still_on_the_readout_firmware_is_said_to_be(self):
        rb.wait_for_sonoff.return_value = False
        with mock.patch.object(rb, "saved_stock", return_value=self.found):
            rb.openbeken.is_readout.return_value = True
            self.assertEqual(self.put_back()[1], rb.STILL_ON_READOUT)
            self.assertEqual(self.ctx.state.input(rb.STATE_KEY), rb.REPLACED)
            rb.openbeken.is_readout.return_value = False
            self.assertIn("eWeLink has not shown it online", rb.put_back(self.ctx, "192.0.2.60"))

    def test_a_wait_stopped_part_way_leaves_it_said_that_sonoffs_firmware_was_put_back(self):
        from tools.autoflash import readout
        rb.wait_for_sonoff.side_effect = KeyboardInterrupt
        with mock.patch.object(rb, "saved_stock", return_value=self.found), self.assertRaises(KeyboardInterrupt):
            self.put_back()
        self.assertIn("Sonoff's firmware was put back", readout.stopped_by_ctrl_c(self.ctx))

    def test_else_from_the_file_ewelink_offers_it(self):
        file = self.file(self.S61)
        self.offer(file)
        for record in (self.record, {}):   # with none, found in the account by its MAC
            with self.subTest(record=record):
                self.record = record
                rb.revert_to_sonoff.reset_mock()
                self.assertEqual(self.put_back()[0].file, file.data)
                self.assertEqual(self.ask.call_args.args[1], "1000abcdef")
                self.assertEqual(rb.offered_firmware.fetch.call_args.args, ([{"x": 1}], "1000abcdef"))

    def test_a_file_ewelink_offers_is_held_to_the_name_of_the_devices_kind(self):
        # The kind the account says, else eWeLink's answer; one neither tells
        # gets no file, as any could be another's.
        from tools.autoflash import account
        basic = kinds.SONOFF_BASIC_1GS
        for listed, product, model, kind, used in (
                ("S61STPF", "", "", self.S61, True), ("S61STPF", "", "", basic, False),
                ("", "S61STPF", self.S61.stock_model, self.S61, True), ("", "S61STPF", self.S61.stock_model, basic, False),
                ("", "NEWBK", "SN-BK7238-NEW-01", self.S61, False)):
            file = self.file(kind)
            self.offer(file)
            self.device = {**self.device, "productModel": listed, "extra": {}}
            self.asked = account.Asked("1.0.2", model, product, [], {"offers": [{"x": 1}]}, "1000abcdef")
            rb.revert_to_sonoff.reset_mock()
            with self.subTest(listed=listed, product=product, kind=kind.key):
                if used:
                    self.assertEqual(self.put_back()[0].file, file.data)
                else:
                    self.left_alone("found neither.* Read it out again on the computer")

    def test_another_devices_firmware_never_goes_on_it_where_the_account_has_only_that(self):
        # An S61 alone in the account, a Basic Gen5 on the reader: with a
        # record of its own, with none, or its own file kept here.
        basic, own = kinds.SONOFF_BASIC_1GS, "12:34:56:ab:cd:01"
        rb.readout_device.own_mac.return_value = own
        self.offer(self.file(self.S61))
        for record in ({"ewelink_id": "2000bbbbbb", "model": "BASIC-1GS"}, {}):
            with self.subTest(record=record):
                self.record = record
                self.left_alone("found neither")
                self.ask.assert_not_called()
        for record, waits in (({"ewelink_id": "2000bbbbbb", "model": "BASIC-1GS"}, True), ({}, False)):
            kept = self.file(basic, "1.0.4")
            rb.records.offered_kept.return_value = kept.data
            rb.revert_to_sonoff.reset_mock()
            rb.wait_for_sonoff.reset_mock()
            with self.subTest("its own file kept", record=record):
                self.record = record
                self.assertEqual(self.put_back()[0].file, kept.data)
                self.assertEqual(rb.wait_for_sonoff.called, waits)   # not known in this account: no id to wait by

    def test_a_record_naming_another_kind_gives_way_to_the_accounts_device_with_its_mac(self):
        # As an earlier run may have written it, the only device taken for this one.
        basic = kinds.SONOFF_BASIC_1GS
        self.record = {"ewelink_id": "2000bbbbbb", "model": "S61STPF"}
        self.device = {**self.device, "productModel": "BASIC-1GS", "extra": {}}
        kept = self.file(basic, "1.0.4")
        rb.records.offered_kept.return_value = kept.data
        self.assertEqual(self.put_back()[0].file, kept.data)
        self.assertEqual(rb.wait_for_sonoff.call_args.args[1], "1000abcdef")

    def test_ewelink_not_answering_is_said_once(self):
        whole = "the eWeLink query failed: HTTP 500"
        self.ask.side_effect = rb.Abort(whole)
        stopped = self.left_alone("still on the readout firmware")
        self.assertEqual((str(stopped).count(whole), stopped.failure), (1, "ewelink-account"))
        self.ctx.account_devices.side_effect = lambda: None
        self.assertEqual(self.left_alone("could not be asked for it").failure, "ewelink-unreachable")

    def test_with_neither_the_public_copy_of_its_kinds_firmware_is_the_last_resort(self):
        copy = self.file(self.S61, "1.1.0")
        rb.public_copies.fetch.side_effect = None
        rb.public_copies.fetch.return_value = copy.data
        for why in ("nothing offered", "eWeLink not answering"):
            with self.subTest(why):
                self.ask.side_effect = rb.Abort("no answer") if why != "nothing offered" else self.ask.side_effect
                rb.revert_to_sonoff.reset_mock()
                self.assertEqual(self.put_back()[0].version, "1.1.0")
                rb.public_copies.fetch.assert_called_with(self.S61)
        # Held to the kind's name, as an offer is; and never on the emulator's stand-in for eWeLink.
        rb.revert_to_sonoff.reset_mock()
        rb.public_copies.fetch.return_value = self.file(kinds.SONOFF_BASIC_1GS).data
        self.left_alone("still on the readout firmware")
        rb.public_copies.fetch.reset_mock()
        rb.images.against_stub.return_value = True
        self.left_alone("still on the readout firmware")
        rb.public_copies.fetch.assert_not_called()

    def test_a_kind_told_already_is_enough_for_the_public_copy_with_ewelink_out_of_reach(self):
        copy = self.file(self.S61, "1.1.0")
        rb.public_copies.fetch.side_effect = None
        rb.public_copies.fetch.return_value = copy.data
        self.ctx.account_devices.side_effect = lambda: None
        self.ask.side_effect = rb.Abort("eWeLink could not be reached")
        self.assertIn("1.1.0 is back on the device. Then.", rb.put_back(self.ctx, "192.0.2.60", self.S61, " Then."))
        self.assertEqual(rb.revert_to_sonoff.call_args.args[2].file, copy.data)
        rb.revert_to_sonoff.reset_mock()
        self.left_alone("could not be asked for it")   # not told: this computer's record is not enough
        rb.public_copies.fetch.assert_called_once()

    def test_no_public_copy_is_taken_where_the_kind_is_not_certain(self):
        # Not in the account, whatever this computer's record says of it.
        rb.readout_device.own_mac.return_value = "12:34:56:ab:cd:01"
        self.left_alone("found neither")
        rb.public_copies.fetch.assert_not_called()

    def test_the_kept_firmware_is_read_from_the_backup(self):
        import tempfile
        from pathlib import Path
        app = s61_app()
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "stock-app-1.0.2.rbl").write_bytes(rbl.pack(app, name="app", version="1.0.2"))
            backup = SimpleNamespace(family="beken", directory=Path(tmp))
            with mock.patch.object(rb.records, "find_backup", return_value=backup):
                found = rb.saved_stock("12:34:56:ab:cd:ef", kinds.SONOFF_S61)
        self.assertEqual((found.version, found.layout), ("1.0.2", layouts.BEKEN_4M))
        with mock.patch.object(rb.records, "find_backup", return_value=None):
            self.assertIsNone(rb.saved_stock("12:34:56:ab:cd:ef", kinds.SONOFF_S61))



class ReadWholeFlashTests(unittest.TestCase):
    def test_the_whole_flash_is_the_4_mb_of_the_table_it_reads(self):
        self.assertEqual(rb.WHOLE_FLASH, layouts.BEKEN_4M.flash_size)

    def test_a_read_cut_off_is_a_stop_to_act_on_not_a_crash(self):
        # A raw OSError here was recorded as the readout having crashed.
        import contextlib
        from tools.autoflash import errors, failures, output
        for read in (mock.Mock(side_effect=OSError("short read of the device's flash at 0x1000: 0 of 4096 bytes")),
                     mock.Mock(return_value=b"\xff" * 100)):
            with mock.patch.object(output, "working", side_effect=lambda text: contextlib.nullcontext()), \
                    mock.patch.object(output, "log_only"), mock.patch.object(output, "say"), \
                    mock.patch.object(output, "progress_clear"), mock.patch.object(rb.openbeken, "read_flash", read):
                with self.assertRaises(errors.Abort) as stopped:
                    rb.read_whole_flash(a_ctx(), "192.0.2.60")
            self.assertIn("run the readout again", str(stopped.exception))
            self.assertEqual(failures.classify(str(stopped.exception)), "device-lost")

    def test_a_delivery_cut_part_way_is_a_stop_to_act_on_not_a_crash(self):
        from types import SimpleNamespace
        from tools.autoflash import errors, failures
        cut = SimpleNamespace(sent=True, complete=False, bytes_served=1024, error=None, interrupted=False)
        ctx = a_ctx()
        ctx.state.set_input("device_ip", "192.0.2.60")
        ctx.listen_ip = lambda: "192.0.2.10"
        with mock.patch.object(rb, "readout_image", return_value=b"image"), \
                mock.patch.object(rb.fota_wrap, "wrap", return_value=b"wrapped"), \
                mock.patch.object(rb.firewall, "choose_port", return_value=8088), \
                mock.patch.object(rb.firewall, "ensure_firewall"), mock.patch.object(rb.output, "say"), \
                mock.patch.object(rb.safety_locks, "say_lock_back"), \
                mock.patch.object(rb.ota_push, "deliver", return_value=cut):
            with self.assertRaises(errors.StoppedPartWay) as stopped:
                rb.deliver_readout(ctx, "name", "1.0.2", {"deviceid": "1000abcdef"})
        self.assertEqual(failures.classify(str(stopped.exception)), "upload-cut")
        # None of it asked for: the device never reached this computer, as a
        # conversion's B2 says it (firewall.never_fetched).
        none = SimpleNamespace(sent=True, complete=False, bytes_served=0, error=None, interrupted=False)
        with mock.patch.object(rb, "readout_image", return_value=b"image"), \
                mock.patch.object(rb.fota_wrap, "wrap", return_value=b"wrapped"), \
                mock.patch.object(rb.firewall, "choose_port", return_value=8088), \
                mock.patch.object(rb.firewall, "ensure_firewall"), mock.patch.object(rb.output, "say"), \
                mock.patch.object(rb.safety_locks, "say_lock_back"), \
                mock.patch.object(rb.firewall, "firewall_hint", return_value=["the firewall"]), \
                mock.patch.object(rb.firewall.prompts, "section") as shown, \
                mock.patch.object(rb.ota_push, "deliver", return_value=none):
            with self.assertRaisesRegex(errors.StoppedPartWay, "fetched 0 of .*never reached this computer"):
                rb.deliver_readout(ctx, "name", "1.0.2", {"deviceid": "1000abcdef"})
        shown.assert_called_once_with("The firmware was not delivered", ["the firewall"])
        # Stopped as asked - Ctrl-C twice, the window closed - it stops so.
        with mock.patch.object(rb, "readout_image", return_value=b"image"), \
                mock.patch.object(rb.fota_wrap, "wrap", return_value=b"wrapped"), \
                mock.patch.object(rb.firewall, "choose_port", return_value=8088), \
                mock.patch.object(rb.firewall, "ensure_firewall"), mock.patch.object(rb.output, "say"), \
                mock.patch.object(rb.safety_locks, "say_lock_back"), \
                mock.patch.object(rb.ota_push, "deliver", return_value=SimpleNamespace(
                    sent=True, complete=False, bytes_served=1024, error="interrupted", interrupted=True)):
            with self.assertRaises(KeyboardInterrupt):
                rb.deliver_readout(ctx, "name", "1.0.2", {"deviceid": "1000abcdef"})

    def test_the_reader_is_sent_spoilt_only_where_a_test_asks(self):
        # --simulate-bad-image readout, for the fault suite's refused reader:
        # one byte of its body changed, so the device's bootloader refuses it.
        from types import SimpleNamespace
        image = bytes(range(256)) * 64
        done = SimpleNamespace(sent=True, complete=True, bytes_served=1, error=None, interrupted=False)
        for asked, spoilt in ((None, False), ("B2", False), ("readout", True)):
            ctx = a_ctx()
            ctx.state.data = {"captures": {}}   # what as_sent counts its spoilt sends in
            ctx.state.capture = lambda key, value: ctx.state.data["captures"].__setitem__(key, value)
            with self.subTest(asked=asked), mock.patch.object(rb.images, "SPOIL_STEP", asked), \
                    mock.patch.object(rb, "readout_image", return_value=image), \
                    mock.patch.object(rb.fota_wrap, "wrap", side_effect=lambda body, **_: body) as wrap, \
                    mock.patch.object(rb.firewall, "choose_port", return_value=8088), \
                    mock.patch.object(rb.firewall, "ensure_firewall"), mock.patch.object(rb.output, "say"), \
                    mock.patch.object(rb.safety_locks, "say_lock_back"), \
                    mock.patch.object(rb.ota_push, "deliver", return_value=done):
                rb.deliver_readout(ctx, "name", "1.0.2", {"deviceid": "1000abcdef"})
            self.assertEqual(wrap.call_args.args[0] != image, spoilt)

    def test_the_reads_start_and_end_are_events_and_its_start_is_in_the_runs_log(self):
        # The Beken fault suite times a fault in the read from its events
        # (READOUT_PHASES); on a terminal the wait is shown, not logged.
        import contextlib
        from tools.autoflash import output
        from tools.beken.emulator import fault_suite
        logged = []
        with mock.patch.object(output, "working", side_effect=lambda text: contextlib.nullcontext()), \
                mock.patch.object(output, "log_only", side_effect=logged.append), \
                mock.patch.object(output, "say", side_effect=logged.append), \
                mock.patch.object(output, "event", side_effect=lambda name, **f: logged.append((name, f))), \
                mock.patch.object(output, "progress_clear"), \
                mock.patch.object(rb.openbeken, "read_flash", return_value=b"\xff" * rb.WHOLE_FLASH) as read:
            self.assertEqual(rb.read_whole_flash(a_ctx(), "192.0.2.60"), b"\xff" * rb.WHOLE_FLASH)
        self.assertEqual(read.call_args.args, ("192.0.2.60", 0, rb.WHOLE_FLASH))   # all of it, from the start
        start, end = fault_suite.READOUT_PHASES["read"]
        self.assertLess(logged.index(("phase", {"phase": start})), logged.index(("phase", {"phase": end})))
        # Its share told as it goes, by which the suite brings a fault part way.
        with mock.patch.object(output, "progress"), \
                mock.patch.object(output, "event", side_effect=lambda name, **f: logged.append((name, f))):
            read.call_args.kwargs["progress"](rb.WHOLE_FLASH // 2, rb.WHOLE_FLASH)
        self.assertEqual(logged[-1], ("moved", {"what": "read", "percent": 50}))
        self.assertIn("Reading the device's memory...", logged)

    def test_a_read_cut_off_says_why_plainly(self):
        # As the Espressif readout says it (test_readout_espressif).
        import contextlib
        from tools.autoflash import errors, failures, output
        with mock.patch.object(output, "working", side_effect=lambda text: contextlib.nullcontext()), \
                mock.patch.object(output, "log_only"), mock.patch.object(output, "event"), \
                mock.patch.object(output, "progress_clear"), \
                mock.patch.object(rb.openbeken, "read_flash", side_effect=TimeoutError("timed out")), \
                self.assertRaises(errors.Abort) as stopped:
            rb.read_whole_flash(a_ctx(), "192.0.2.60")
        self.assertIn("as its memory was read: the device did not answer in time. Try again later.",
                      str(stopped.exception))
        self.assertEqual(failures.classify(str(stopped.exception)), "device-lost")


if __name__ == "__main__":
    unittest.main()
