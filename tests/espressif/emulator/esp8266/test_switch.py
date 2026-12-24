"""switch.py: the update the app sends a device to switch it, through the stub."""

import unittest
from contextlib import redirect_stderr
from io import StringIO
from unittest import mock

from tools.espressif.emulator.esp8266 import switch, upgrade
from tools.ewelink import relay


class SwitchTests(unittest.TestCase):
    def test_the_apps_switch_is_sent_and_no_answer_waited_for(self):
        device, session, ws = {"deviceid": "1000abcdef"}, {"at": "token"}, mock.Mock()
        with mock.patch.object(upgrade, "signed_in", return_value=("eu", session, device)) as signed_in, \
                mock.patch.object(relay, "app_socket", return_value=ws) as app_socket, \
                mock.patch.object(relay, "send_update") as send:
            self.assertEqual(switch.main(["198.18.61.1", "ca.crt", "off"]), 0)
        signed_in.assert_called_once_with("198.18.61.1", "ca.crt")
        app_socket.assert_called_once_with("eu", session)
        send.assert_called_once_with(ws, device, {"switch": "off"})
        ws.receive_json.assert_not_called()
        ws.close.assert_called_once_with()

    def test_anything_but_on_or_off_is_refused(self):
        for args in ([], ["198.18.61.1", "ca.crt"], ["198.18.61.1", "ca.crt", "toggle"]):
            with self.subTest(args), redirect_stderr(StringIO()):
                self.assertEqual(switch.main(args), 2)


if __name__ == "__main__":
    unittest.main()
