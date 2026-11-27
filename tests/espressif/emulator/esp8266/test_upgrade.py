"""upgrade.py: the command the app sends for the stub's offer, and the
device's answer to it, as 3.8.2 gives it."""

import unittest

from tools.espressif.emulator.esp8266 import upgrade

OFFER = {"deviceid": "1000abcdef", "model": "PSF-B01-GL", "version": "9.0.0",
         "binList": [{"name": "user1.bin", "downloadUrl": "http://192.0.2.1/ota/rom/t/user1.bin", "digest": "a"},
                     {"name": "user2.bin", "downloadUrl": "http://192.0.2.1/ota/rom/t/user2.bin", "digest": "b"}]}


class Socket:
    """The app's socket, saying `messages` in turn."""

    def __init__(self, *messages):
        self.messages = list(messages)

    def receive_json(self, timeout):
        if not self.messages:
            raise TimeoutError
        return self.messages.pop(0)


class UpgradeTests(unittest.TestCase):
    def test_the_command_names_both_files_as_offered(self):
        sent = upgrade.command({"deviceid": "1000abcdef"}, OFFER, "account-key", "17")
        self.assertEqual(sent, {"action": "upgrade", "deviceid": "1000abcdef", "apikey": "account-key",
                                "userAgent": "app", "sequence": "17",
                                "params": {"model": "PSF-B01-GL", "version": "9.0.0", "binList": OFFER["binList"]}})

    def test_its_update_saying_it_started_is_its_answer(self):
        ws = Socket({"action": "update", "params": {"switch": "off"}},
                    {"action": "update", "params": {"only_device": {"ota": "start"}}})
        self.assertEqual(upgrade.answer_to(ws, "17"), {"error": 0})

    def test_an_answer_naming_the_command_is_its_answer(self):
        ws = Socket({"error": 0, "sequence": "16"}, {"error": 404, "sequence": "17"})
        self.assertEqual(upgrade.answer_to(ws, "17"), {"error": 404, "sequence": "17"})

    def test_no_answer_fails(self):
        with self.assertRaisesRegex(SystemExit, "did not answer"):
            upgrade.answer_to(Socket({"action": "date"}), "17", wait=1)

    def test_it_says_how_it_is_run(self):
        self.assertEqual(upgrade.main([]), 2)


if __name__ == "__main__":
    unittest.main()
