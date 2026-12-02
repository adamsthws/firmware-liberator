"""An ESP8266 device's Sonoff identity (routes/esp8266/identity.py): one
whose factory record names another chip's MAC is not this device's
(its_own). Made-up identities throughout, the MAC 12:34:56:ab:cd:ef's."""
import unittest
from types import SimpleNamespace
from unittest import mock

from tests.autoflash.routes.esp8266.test_tasmota import Inputs
from tests.espressif.test_esp8266_identity import FACTORY, IDENTITY
from tools.autoflash.routes.esp8266 import identity
from tools.espressif import esp8266_seal, sonoff_identity

MAC = FACTORY["sta_mac"]
OTHER_MAC = "12:34:56:0a:0b:0c"


def made_on(mac: str) -> sonoff_identity.Identity:
    """IDENTITY, its factory record naming `mac`."""
    return sonoff_identity.from_factory({**FACTORY, "sta_mac": mac, "sap_mac": mac})


class ItsOwnTests(unittest.TestCase):

    def setUp(self):
        patch = mock.patch.object(identity.output, "tell")
        patch.start()
        self.addCleanup(patch.stop)

    def its_own(self, found, mac=MAC, chip=None):
        ctx = SimpleNamespace(state=Inputs(device_mac=mac))
        return identity.its_own(ctx, found, chip)

    def test_one_made_on_this_devices_chip_is_taken(self):
        self.assertEqual(self.its_own(IDENTITY), IDENTITY)

    def test_one_made_on_another_chip_is_not(self):
        self.assertIsNone(self.its_own(made_on(OTHER_MAC)))
        self.assertIsNone(self.its_own(made_on(OTHER_MAC), chip=esp8266_seal.chip_id(MAC)))

    def test_where_the_installer_says_another_chip_than_the_mac_one_made_on_either_is_taken(self):
        other = esp8266_seal.chip_id(OTHER_MAC)
        self.assertEqual(self.its_own(IDENTITY, chip=other), IDENTITY)
        self.assertEqual(self.its_own(made_on(OTHER_MAC), chip=other), made_on(OTHER_MAC))
        self.assertIsNone(self.its_own(made_on("12:34:56:01:02:03"), chip=other))

    def test_with_no_mac_the_installers_chip_alone_says(self):
        chip = esp8266_seal.chip_id(MAC)
        self.assertEqual(self.its_own(IDENTITY, mac=None, chip=chip), IDENTITY)
        self.assertIsNone(self.its_own(made_on(OTHER_MAC), mac=None, chip=chip))


if __name__ == "__main__":
    unittest.main()
