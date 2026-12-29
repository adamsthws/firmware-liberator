"""From Sonoff's firmware on an ESP8266 device: what it reports through
eWeLink (B1), and the installer sent to it, a file for each app slot (B2)."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.autoflash.routes.beken.test_beken import MAC, a_context
from tests.autoflash.routes.esp8266.test_images import write_build
from tools.autoflash import errors, failures, kinds, records
from tools.autoflash.routes import helper_steps
from tools.autoflash.routes.esp8266 import images, stock
from tools.autoflash.routes.espressif import images as espressif_images, installer
from tools.ewelink import ota_push

S20 = kinds.SONOFF_S20


class Esp8266TestCase(unittest.TestCase):
    """The S20 taken as the emulator's runs take a kind not ready yet
    (AUTOFLASH_NOT_READY_YET), its installer's build a made-up one."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.tmp = Path(directory.name)
        (self.tmp / "build").mkdir()
        self.files = write_build(self.tmp / "build")
        for patch in (mock.patch.object(kinds, "ALL", kinds.EVERY),
                      mock.patch.dict(os.environ, {images.HELPER_BUILD: str(self.tmp / "build")}),
                      mock.patch.object(records, "DEVICES", self.tmp / "devices"),
                      mock.patch.object(records, "CAPTURES", self.tmp)):
            patch.start()
            self.addCleanup(patch.stop)

    def context(self, **inputs):
        return a_context(self.tmp, **{"device_kind": S20.key, **inputs})


class FromStockTests(Esp8266TestCase):
    DEVICE = {"deviceid": "1001234abc", "apikey": "k", "online": True, "productModel": "S20",
              "extra": {"model": "PSA-B01-GL"}, "params": {"fwVersion": "3.8.2"}}

    def test_b1_knows_the_s20_by_its_account_record(self):
        ctx = self.context(device_kind=None)
        ctx.account_devices = lambda: [self.DEVICE]
        records.remember_device(MAC, ewelink_id="1001234abc")
        with mock.patch.object(stock.prompts, "section"):
            result = stock.step_identify(ctx)
        self.assertEqual(result, {"stock_version": "3.8.2", "model": "PSA-B01-GL", "product": "S20",
                                  "signal_dbm": None})
        self.assertEqual([ctx.state.input(key) for key in ("device_kind", "stock_version", "product_model")],
                         [S20.key, "3.8.2", "S20"])

    def test_b1_turns_down_a_sonoff_version_it_cannot_read(self):
        ctx = self.context(device_kind=None)
        ctx.account_devices = lambda: [{**self.DEVICE, "params": {"fwVersion": "2.6.0"}}]
        records.remember_device(MAC, ewelink_id="1001234abc")
        update, none = "update it in the eWeLink app, then start again$", "eWeLink offers it no version this tool converts$"
        # Told to update it unless eWeLink says it offers it none that helps; it may not say, or not answer.
        for latest, says, word in (({"offers": [{"version": "3.8.2"}]}, update, "offered"),
                                   ({"offers": [{"version": "2.6.1"}]}, none, "not-offered"),
                                   ({"offers": []}, none, "not-offered"), ({"problem": "OSError"}, update, "not-said"),
                                   (errors.Abort("no"), update, "not-said")):
            asked = mock.Mock(side_effect=[latest if isinstance(latest, Exception) else mock.Mock(latest=latest)])
            with self.subTest(latest), mock.patch.object(stock.account, "ask_account", asked), \
                    self.assertRaisesRegex(errors.Abort, "firmware 2.6.0, which this tool does not convert yet. "
                                                         f"Nothing was written: {says}") as raised:
                stock.step_identify(ctx)
            self.assertEqual(asked.call_args.args[1], "1001234abc")
            self.assertEqual(failures.class_of(raised.exception), "unsupported-device")
            self.assertEqual((ctx.state.input("stock_version"), ctx.state.input(kinds.TOO_OLD)), ("2.6.0", word))
        # Updated, and the run carried on: its report no longer says so.
        ctx.account_devices = lambda: [self.DEVICE]
        with mock.patch.object(stock.prompts, "section"):
            stock.step_identify(ctx)
        self.assertIsNone(ctx.state.input(kinds.TOO_OLD))

    def test_b1_takes_a_first_pow_on_the_version_an_s20_is_turned_down_on(self):
        # 2.6.1 is the newest eWeLink offers a POW: nothing asked of what it offers, nor said to be updated.
        ctx = self.context(device_kind=None)
        ctx.account_devices = lambda: [{**self.DEVICE, "productModel": "POW", "extra": {"model": "PSC-B01-GL"},
                                        "params": {"fwVersion": "2.6.1"}}]
        records.remember_device(MAC, ewelink_id="1001234abc")
        with mock.patch.object(stock.prompts, "section"), \
                mock.patch.object(stock.account, "ask_account", side_effect=AssertionError("asked")):
            self.assertEqual(stock.step_identify(ctx)["stock_version"], "2.6.1")
        self.assertEqual((ctx.state.input("device_kind"), ctx.state.input(kinds.TOO_OLD)), ("sonoff-pow", None))
        self.assertTrue(kinds.SONOFF_S20.too_old("2.6.1"))

    def test_b1_weighs_a_weak_signal_against_the_installer_s_fetch_through_ewelink(self):
        ctx = self.context(device_kind=None)
        ctx.account_devices = lambda: [{**self.DEVICE, "params": {"fwVersion": "3.8.2", "rssi": -82}}]
        records.remember_device(MAC, ewelink_id="1001234abc")
        with mock.patch.object(stock.prompts, "section"), mock.patch.object(stock.join.output, "say"), \
                mock.patch.object(stock.join, "warn_if_weak_signal") as weighed:
            self.assertEqual(stock.step_identify(ctx)["signal_dbm"], -82)
        files = stock.installer_files(images.build(images.LAYOUTS[S20.layout]))
        self.assertEqual(weighed.call_args.args[4](),
                         stock.join.Transfer(max(map(len, files.values())), helper_steps.DELIVERY_WAIT))

    def test_b1_knows_the_s26r2_by_its_account_record(self):
        # Its firmware calls itself PSF-B01-GL, as other devices' does: its product model says which.
        ctx = self.context(device_kind=None)
        ctx.account_devices = lambda: [{**self.DEVICE, "productModel": "S26R2", "extra": {"model": "PSF-B01-GL"}}]
        records.remember_device(MAC, ewelink_id="1001234abc")
        with mock.patch.object(stock.prompts, "section"):
            result = stock.step_identify(ctx)
        self.assertEqual((result["model"], result["product"]), ("PSF-B01-GL", "S26R2"))
        self.assertEqual(ctx.state.input("device_kind"), kinds.SONOFF_S26R2.key)

    def test_b1_turns_down_a_model_it_does_not_convert(self):
        # A product no kind names, on the S26R2's firmware: another of its group, never taken for it.
        ctx = self.context(device_kind=None)
        ctx.account_devices = lambda: [{**self.DEVICE, "productModel": "OTHER", "extra": {"model": "PSF-B01-GL"}}]
        records.remember_device(MAC, ewelink_id="1001234abc")
        with mock.patch.object(stock.prompts, "section"), \
                self.assertRaisesRegex(errors.Abort, "PSF-B01-GL, which this tool does not convert yet"):
            stock.step_identify(ctx)
        self.assertIsNone(ctx.state.input("device_kind"))

    def test_b1_says_when_ewelink_gave_no_product_model_for_the_s20s_firmware(self):
        ctx = self.context(device_kind=None)
        ctx.account_devices = lambda: [{**self.DEVICE, "productModel": ""}]
        records.remember_device(MAC, ewelink_id="1001234abc")
        with mock.patch.object(stock.prompts, "section"), \
                self.assertRaisesRegex(errors.Abort, "the device has no product model from eWeLink"):
            stock.step_identify(ctx)

    def test_b1_turns_down_a_device_no_kind_names_whose_firmware_calls_itself_an_s20s(self):
        # Readouts sent in show the original S26, S26R1 and SV with the S20's
        # PSA-B01-GL: only a kind's product model (S20, S26, SV) says which device
        # it is; another product on that firmware is none of them.
        for product in ("S26R", "OTHER"):
            with self.subTest(product):
                ctx = self.context(device_kind=None)
                ctx.account_devices = lambda product=product: [{**self.DEVICE, "productModel": product}]
                records.remember_device(MAC, ewelink_id="1001234abc")
                with mock.patch.object(stock.prompts, "section"), \
                        self.assertRaisesRegex(errors.Abort, "PSA-B01-GL, which this tool does not convert yet"):
                    stock.step_identify(ctx)
                self.assertIsNone(ctx.state.input("device_kind"))

    def test_b1_turns_down_an_s26r1_while_its_kind_is_not_ready(self):
        # The kinds a real run takes (READY), not EVERY as the emulator's: an
        # S26R1 is the S26's kind, which is not ready, so no kind of them.
        self.assertFalse(kinds.SONOFF_S26.ready)
        ctx = self.context(device_kind=None)
        ctx.account_devices = lambda: [{**self.DEVICE, "productModel": "S26R1"}]
        records.remember_device(MAC, ewelink_id="1001234abc")
        with mock.patch.object(kinds, "ALL", kinds.READY), mock.patch.object(stock.prompts, "section"), \
                self.assertRaisesRegex(errors.Abort, "PSA-B01-GL, which this tool does not convert yet"):
            stock.step_identify(ctx)
        self.assertIsNone(ctx.state.input("device_kind"))

    def test_b1_turns_down_an_s26r2_while_its_kind_is_not_ready(self):
        self.assertFalse(kinds.SONOFF_S26R2.ready)
        ctx = self.context(device_kind=None)
        ctx.account_devices = lambda: [{**self.DEVICE, "productModel": "S26R2", "extra": {"model": "PSF-B01-GL"}}]
        records.remember_device(MAC, ewelink_id="1001234abc")
        with mock.patch.object(kinds, "ALL", kinds.READY), mock.patch.object(stock.prompts, "section"), \
                self.assertRaisesRegex(errors.Abort, "PSF-B01-GL, which this tool does not convert yet"):
            stock.step_identify(ctx)
        self.assertIsNone(ctx.state.input("device_kind"))

    def test_b1_turns_down_a_kind_named_by_its_product_on_another_firmware(self):
        # Taken by its product model, it would get as far as B2, which sends it nothing.
        for kind in (kind for kind in kinds.EVERY if kind.family == "esp8266"):
            other = next(model for model in ("PSA-B01-GL", "PSF-B01-GL") if model != kind.stock_model)
            with self.subTest(kind.key):
                ctx = self.context(device_kind=None)
                ctx.account_devices = lambda kind=kind, other=other: [
                    {**self.DEVICE, "productModel": kind.example_product_model, "extra": {"model": other}}]
                records.remember_device(MAC, ewelink_id="1001234abc")
                with mock.patch.object(stock.prompts, "section"), \
                        self.assertRaisesRegex(errors.Abort, f"{other}, which this tool does not convert yet"):
                    stock.step_identify(ctx)
                self.assertIsNone(ctx.state.input("device_kind"))

    def test_b2_sends_a_kind_named_by_its_product_on_another_firmware_nothing(self):
        # A kind's product model finds it whatever the firmware calls itself
        # (kinds.for_account): one on another firmware than its kind's, an
        # S26R2 or a PS-16 calling itself an S20's say, is turned down before
        # this step, by B1 and by a readout (readout.listed_as); were it not,
        # it would be sent nothing here either.
        on_esp8266 = [kind for kind in kinds.EVERY
                      if kind.family == "esp8266" and kind.product_model_decides and kind.stock_model]
        self.assertIn(kinds.SONOFF_S26R2, on_esp8266)
        self.assertIn(kinds.SONOFF_PS16, on_esp8266)
        self.assertIn(kinds.SONOFF_S55R1, on_esp8266)
        self.assertIn(kinds.SONOFF_TX2C, on_esp8266)
        self.assertIn(kinds.SONOFF_4CHPROR3, on_esp8266)
        self.assertIn(kinds.SONOFF_IFAN02, on_esp8266)
        self.assertIn(kinds.SONOFF_4CHPROR2, on_esp8266)
        self.assertIn(kinds.SONOFF_MINI, on_esp8266)
        self.assertIn(kinds.SONOFF_TH16R2, on_esp8266)
        self.assertIn(kinds.SONOFF_TH10R2, on_esp8266)
        self.assertIn(kinds.SONOFF_RFBRIDGE433, on_esp8266)
        self.assertIn(kinds.SONOFF_BASIC, on_esp8266)
        self.assertIn(kinds.SONOFF_TX3C, on_esp8266)
        self.assertIn(kinds.SONOFF_RF, on_esp8266)
        self.assertIn(kinds.SONOFF_4CHR3, on_esp8266)
        self.assertIn(kinds.SONOFF_L1, on_esp8266)
        self.assertIn(kinds.SONOFF_4CH, on_esp8266)
        self.assertIn(kinds.SONOFF_IFAN04, on_esp8266)
        self.assertIn(kinds.SONOFF_POWR2, on_esp8266)
        self.assertIn(kinds.SONOFF_POW, on_esp8266)
        for kind in on_esp8266:
            other = next(model for model in ("PSA-B01-GL", "PSF-B01-GL") if model != kind.stock_model)
            with self.subTest(kind.key):
                ctx = self.context(device_kind=kind.key, stock_version="3.8.2")
                ctx.account_device = mock.Mock(device_id="1001234abc")
                device = {**self.DEVICE, "productModel": kind.example_product_model, "extra": {"model": other}}
                ctx.account_devices = lambda device=device: [device]

                def deliver(device=device, other=other, **kwargs):
                    kwargs["check_device"](device, other)
                    raise AssertionError("sent")

                with mock.patch.object(helper_steps.firewall, "choose_port", return_value=8088), \
                        mock.patch.object(helper_steps.firewall, "ensure_firewall"), \
                        mock.patch.object(helper_steps.output, "say"), \
                        mock.patch.object(ota_push, "deliver", side_effect=deliver), \
                        self.assertRaisesRegex(helper_steps.EwelinkError,
                                               f"the device's model is {other}, not the "
                                               f"{kind.name}'s {kind.stock_model}"):
                    stock.step_push(ctx)

    def test_b1_turns_down_a_dual_r2_while_its_kind_is_not_ready(self):
        # As the S26R1: the Dual R2's kind is not among the kinds a real run takes.
        kind = kinds.SONOFF_DUALR2
        self.assertFalse(kind.ready)
        ctx = self.context(device_kind=None)
        ctx.account_devices = lambda: [{**self.DEVICE, "productModel": "DUALR2", "extra": {"model": kind.stock_model}}]
        records.remember_device(MAC, ewelink_id="1001234abc")
        with mock.patch.object(kinds, "ALL", kinds.READY), mock.patch.object(stock.prompts, "section"), \
                self.assertRaisesRegex(errors.Abort, f"{kind.stock_model}, which this tool does not convert yet"):
            stock.step_identify(ctx)
        self.assertIsNone(ctx.state.input("device_kind"))

    def test_b2_offers_each_app_slot_its_own_link_through_ewelink(self):
        ctx = self.context(stock_version="3.8.2")
        ctx.account_device = mock.Mock(device_id="1001234abc")
        ctx.account_devices = lambda: [self.DEVICE]
        sent = {}

        def deliver(**kwargs):
            sent.update(kwargs)
            kwargs["check_device"](self.DEVICE, "PSA-B01-GL")
            return ota_push.Delivery(sent=True, complete=True, bytes_served=len(kwargs["firmware"]["user2.bin"]),
                                     seconds=9.5)

        with mock.patch.object(helper_steps.firewall, "choose_port", return_value=8088), \
                mock.patch.object(helper_steps.firewall, "ensure_firewall"), \
                mock.patch.object(helper_steps.output, "say"), \
                mock.patch.object(ota_push, "deliver", side_effect=deliver), \
                mock.patch.object(images, "build", wraps=images.build) as built:
            result = stock.step_push(ctx)
        # Each slot's link, as the build records it, under the name the updater fetches it by.
        self.assertEqual(sent["firmware"], {"user1.bin": self.files[images.USER1],
                                            "user2.bin": self.files[images.USER2]})
        self.assertEqual(sent["version"], "5.0.0")
        self.assertEqual((result["firmware"], result["version"], result["bytes"]),
                         ("installer", "5.0.0", len(self.files[images.USER2])))
        self.assertEqual(built.call_count, 2, "read, then read again just before it goes")

    def pushed(self, ctx, spoil=None, times=1):
        """What each B2 sends through eWeLink (ota_push.deliver's arguments),
        B2 run once, then again as a device gone back to Sonoff's firmware
        sends it again (installer.send_again), --simulate-bad-image `spoil`
        given or not."""
        from tools.autoflash import routes
        from tools.autoflash.routes import esp8266
        self.addCleanup(routes.apply_target, "tasmota", "sonoff")
        routes.apply_target("tasmota", "sonoff", esp8266)
        ctx.account_device = mock.Mock(device_id="1001234abc")
        ctx.account_devices = lambda: [self.DEVICE]
        sent = []

        def deliver(**kwargs):
            sent.append(kwargs)
            return ota_push.Delivery(sent=True, complete=True, bytes_served=len(kwargs["firmware"]["user2.bin"]))

        with mock.patch.object(helper_steps.firewall, "choose_port", return_value=8088), \
                mock.patch.object(helper_steps.firewall, "ensure_firewall"), \
                mock.patch.object(helper_steps.output, "say"), \
                mock.patch.object(ota_push, "deliver", side_effect=deliver), \
                mock.patch.object(espressif_images, "SPOIL_STEP", spoil), \
                mock.patch.object(espressif_images, "SPOIL_TIMES", times):
            stock.step_push(ctx)
            self.assertEqual(installer.sent_by("sonoff"), "B2")
            installer.send_again(ctx, "sonoff")
        return sent

    def test_b2_asked_to_spoil_serves_other_bytes_than_the_digest_named_once_a_run(self):
        # --simulate-bad-image B2: the command names the good files (their
        # SHA-256, which Sonoff's updater checks the slot it wrote against),
        # while both files served have a byte changed; sent again, whole.
        ctx = self.context(stock_version="3.8.2")
        good = {"user1.bin": self.files[images.USER1], "user2.bin": self.files[images.USER2]}
        first, again = self.pushed(ctx, spoil="B2")
        self.assertEqual(first["firmware"], good)
        for name, file in good.items():
            served = first["served"][name]
            self.assertEqual(len(served), len(file))
            self.assertEqual([at for at in range(len(file)) if served[at] != file[at]], [len(file) // 2], name)
        self.assertEqual(ctx.state.data["captures"]["B2.spoilt"], 1)
        self.assertEqual((again["firmware"], again["served"]), (good, None))
        self.assertEqual(ctx.state.data["captures"]["B2.spoilt"], 1, "counted once")

    def test_b2_spoils_as_many_times_as_asked(self):
        ctx = self.context(stock_version="3.8.2")
        self.assertEqual([bool(push["served"]) for push in self.pushed(ctx, spoil="B2", times=2)], [True, True])
        self.assertEqual(ctx.state.data["captures"]["B2.spoilt"], 2)

    def test_b2_serves_the_files_whole_without_the_flag_or_for_another_steps(self):
        for spoil in (None, "W1"):
            with self.subTest(spoil=spoil):
                ctx = self.context(stock_version="3.8.2")
                self.assertEqual([push["served"] for push in self.pushed(ctx, spoil=spoil)], [None, None])
                self.assertNotIn("B2.spoilt", ctx.state.data.get("captures", {}))

    def test_b2_cut_off_says_how_much_of_the_file_it_fetched_came(self):
        # Each slot's link may differ in size: the file fetched is the one said.
        ctx = self.context(stock_version="3.8.2")
        ctx.account_device = mock.Mock(device_id="1001234abc")
        ctx.account_devices = lambda: [self.DEVICE]
        cut = ota_push.Delivery(sent=True, complete=False, bytes_served=100, size=0x2000)
        with mock.patch.object(helper_steps.firewall, "choose_port", return_value=8088), \
                mock.patch.object(helper_steps.firewall, "ensure_firewall"), \
                mock.patch.object(helper_steps.output, "say"), \
                mock.patch.object(ota_push, "deliver", return_value=cut), \
                self.assertRaisesRegex(errors.StoppedPartWay, "fetched 100 of 8,192 bytes"):
            stock.step_push(ctx)

    def test_b2_sends_nothing_from_a_build_that_is_not_its_record(self):
        write_build(self.tmp / "build", spoil=images.USER1)
        ctx = self.context(stock_version="3.8.2")
        with mock.patch.object(ota_push, "deliver", side_effect=AssertionError("nothing sent")), \
                self.assertRaisesRegex(errors.Abort, "user1.bin is not the file build.json records"):
            stock.step_push(ctx)


if __name__ == "__main__":
    unittest.main()
