"""stock_hooks.py: the hooks Sonoff's firmware needs on bekensim, as rules."""

import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[3] / "tools" / "beken" / "emulator"))

BASE = 0x10000
# Made-up places in a made-up app, as stock_points.find gives them.
POINTS = dict(after_memcmp=0x10100, gate_passed=0x10140, ef_get_env_blob=0x10200, x509_crt_parse=0x10300,
              appfw_task=0x10400, appfw_loop=0x10410, link_task=0x10500, link_create=0x10510,
              ais_cloud_start=0x10600, start_cloud=0x10700, lan_publish=0x10800, ctx_pointer=0x4044ac,
              cloud_flag=0x403e31, dispatch_url="http://8.8.8.8:80/dispatch/device", url_offset=0x5f)
APP = bytes(range(256)) * 16   # 4 KiB, its bytes their offsets' low byte


class StockHooksTests(unittest.TestCase):
    def module(self, ssid="AutoflashNet", password="autoflash1234"):
        with mock.patch.dict("os.environ", {"SSID": ssid, "PASS": password, "FORCE_AT": "34"}):
            for name in ("stock_hooks", "stock_cloud"):
                sys.modules.pop(name, None)
            import stock_hooks
        self.addCleanup(sys.modules.pop, "stock_cloud", None)
        self.addCleanup(sys.modules.pop, "stock_hooks", None)
        return stock_hooks

    def rules(self, ssid="AutoflashNet", password="autoflash1234", **kw):
        module = self.module(ssid, password)
        points = SimpleNamespace(**POINTS)
        found = module.rules(points, APP, ca_pem=b"-----BEGIN CERTIFICATE-----\nOURS\n-----END CERTIFICATE-----\n", **kw)
        return module, {rule["id"]: rule for rule in found}

    def test_each_is_guarded_by_the_code_at_its_address(self):
        _, rules = self.rules()
        for rule in rules.values():
            at = int(rule.get("code_at", rule["at"]), 16)
            self.assertEqual(rule["code"], APP[at - BASE:at - BASE + 8].hex(), rule["id"])

    def test_the_integrity_gate_passes(self):
        _, rules = self.rules()
        self.assertEqual((rules["gate"]["at"], rules["gate"]["do"]), ("0x10100", [["set", "r0", 0]]))

    def test_the_wifi_a_provisioned_store_gives(self):
        _, rules = self.rules()
        for key, value in (("wifi-ssid", "AutoflashNet"), ("wifi-pass", "autoflash1234")):
            rule = rules[key]
            self.assertEqual(rule["at"], "0x10200")
            self.assertEqual(rule["if"], [["str", "r0", key]])
            self.assertEqual(rule["do"], [["write", "r1", "text:" + value], ["write", "r3", "u32:%d" % len(value)],
                                          ["set", "r0", len(value)], ["return"]])

    def test_a_utf8_wifi_name_and_password_given_by_their_length_in_bytes(self):
        # Given its length in characters, the firmware looked for "Café ☕ Wi"
        # and never joined (the attended suite's UTF-8 home Wi-Fi).
        value = "Café ☕ Wi-Fi"   # 12 characters, 15 bytes
        for key, given in (("wifi-ssid", {"ssid": value}), ("wifi-pass", {"password": value})):
            with self.subTest(key):
                _, rules = self.rules(**given)
                self.assertEqual(rules[key]["do"], [["write", "r1", "text:" + value], ["write", "r3", "u32:15"],
                                                    ["set", "r0", 15], ["return"]])

    def test_the_trust_anchor_swapped_for_the_stubs_ca(self):
        _, rules = self.rules()
        trust = rules["trust-anchor"]
        self.assertEqual(trust["at"], "0x10300")
        self.assertEqual(trust["if"], [["range", "r2", 1, 8192], ["der-contains", "r1", "r2", "CoolKit Root CA ECC"]])
        ours = b"-----BEGIN CERTIFICATE-----\nOURS\n-----END CERTIFICATE-----\n\0"
        self.assertEqual(trust["do"], [["replace", "r1", "r2", "hex:" + ours.hex()]])

    def test_the_cloud_dialled_as_a_paired_device_does(self):
        _, rules = self.rules()
        prep, pair = rules["cloud-prep"], rules["pair-trigger"]
        # 34 s from the app's start, as StockHooks counts from it: a
        # bootloader's install first moves nothing.
        self.assertEqual((prep["at"], prep["once"], prep["since"], prep["after_ms"]), ("0x10410", True, "app-start", 34000))
        self.assertEqual(prep["do"], [["log-str", "net", "*0x4044ac+0x5f", 32,
                                       "[dispatch url (factory) = %s -> redirected to the stub]"],
                                      ["write", "0x403e31", "u8:1"]])
        self.assertEqual((pair["at"], pair["once"], pair["after"]), ("0x10410", True, "cloud-prep"))
        self.assertEqual(pair["do"], [["log", "net", "[pairing-success trigger]"], ["call", "0x10801", "0x10701"]])
        self.assertEqual((rules["cloud-start"]["at"], rules["cloud-start"]["do"]), ("0x10600", []))

    def test_the_app_start_said(self):
        _, rules = self.rules()
        start = rules["app-start"]
        self.assertEqual((start["at"], start["code_at"]), ("0x10000", "0x10100"))
        self.assertEqual(start["do"], [["log", "serial", "[device] the app starts: Sonoff's firmware"]])

    def test_a_second_build_gets_its_own_ids(self):
        _, rules = self.rules(suffix=".2")
        self.assertIn("gate.2", rules)
        self.assertEqual(rules["pair-trigger.2"]["after"], "cloud-prep.2")

    def test_the_file_has_each_stock_app_this_boot_can_start_and_another_firmwares_line(self):
        module = self.module()
        found = {"app": SimpleNamespace(**POINTS), "staged": SimpleNamespace(**{**POINTS, "after_memcmp": 0x10180})}
        with mock.patch.object(module, "apps_this_boot", return_value=[APP, APP, APP]), \
                mock.patch.object(module.stock_points, "find",
                                  side_effect=[found["app"], found["staged"], SimpleNamespace(**{**POINTS, "gate_passed": 0x10144})]):
            made, misses = module.hook_file(b"flash", ca_pem=b"CA\n")
        self.assertEqual(misses, [])
        ids = [rule["id"] for rule in made["rules"]]
        self.assertIn("gate", ids)
        self.assertIn("gate.2", ids)
        self.assertNotIn("gate.3", ids, "the same rules twice, a place none uses moved: once")
        other = made["rules"][-1]
        self.assertEqual((other["id"], other["at"], other["unless"]), ("app-start-other", "0x10000",
                                                                         ["app-start", "app-start.2"]))
        self.assertEqual(other["do"], [["log", "serial", "[device] the app starts: another firmware"]])
        json.dumps(made)

    def test_a_flash_with_no_stock_app_gets_the_line_alone(self):
        module = self.module()
        with mock.patch.object(module, "apps_this_boot", return_value=[b"openbeken"]), \
                mock.patch.object(module.stock_points, "find", side_effect=module.stock_points.PointError("x", "y")):
            made, misses = module.hook_file(b"flash", ca_pem=b"CA\n")
        self.assertEqual([rule["id"] for rule in made["rules"]], ["app-start-other"])
        self.assertEqual(misses, [str(module.stock_points.PointError("x", "y"))], "why it gets no help")
        self.assertEqual(made["rules"][0]["unless"], [])

    def test_the_apps_are_the_one_there_and_the_one_the_bootloader_would_install(self):
        module = self.module()
        # The slot where the bootloader's partition table says, not a fixed one.
        flash = bytearray(b"\xff" * 0x400000)
        start = 0x300000
        table = {"download": SimpleNamespace(offset=start, length=0x10000)}
        with mock.patch.object(module.stock_points, "app_of_flash", return_value=b"current"), \
                mock.patch.object(module.rebuild_dump, "partitions", return_value=table), \
                mock.patch.object(module.rbl, "unpack", return_value=b"staged") as unpack:
            self.assertEqual(module.apps_this_boot(bytes(flash)), [b"current"])
            flash[start:start + 4] = b"RBL\0"
            self.assertEqual(module.apps_this_boot(bytes(flash)), [b"current", b"staged"])
        unpack.assert_called_once()
        with mock.patch.object(module.stock_points, "app_of_flash", return_value=b"current"), \
                mock.patch.object(module.rebuild_dump, "partitions", return_value=table), \
                mock.patch.object(module.rbl, "unpack", side_effect=module.rbl.RblError("not one")):
            self.assertEqual(module.apps_this_boot(bytes(flash)), [b"current"])


if __name__ == "__main__":
    unittest.main()
