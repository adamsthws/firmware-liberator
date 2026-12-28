"""An ESP8266 device's Sonoff identity (routes/esp8266/identity.py): read
from a flash in whichever form Sonoff's firmware keeps it there (from_flash);
one whose factory record names another chip's MAC is not this device's
(its_own). Made-up identities throughout, the MAC 12:34:56:ab:cd:ef's."""
import unittest
from types import SimpleNamespace
from unittest import mock

from tests.autoflash.routes.esp8266.test_tasmota import Inputs
from tests.espressif.test_esp8266_identity import FACTORY, IDENTITY
from tests.espressif.test_esp8266_record import FIELDS as EARLIER, flash_of as earlier_flash
from tests.espressif.test_esp8266_stores import KEY, app
from tools.autoflash import records
from tools.autoflash.routes.esp8266 import identity
from tools.espressif import esp8266_boot, esp8266_record, esp8266_seal, esp8266_stores, sonoff_identity

MAC = FACTORY["sta_mac"]
OTHER_MAC = "12:34:56:0a:0b:0c"


def made_on(mac: str) -> sonoff_identity.Identity:
    """IDENTITY, its factory record naming `mac`."""
    return sonoff_identity.from_factory({**FACTORY, "sta_mac": mac, "sap_mac": mac})


def with_app(flash: bytes) -> bytes:
    """`flash`, a megabyte, with a boot.bin's header and a Sonoff app that carries the stores' key."""
    out, stock = bytearray(flash), app(KEY)
    out[:4] = b"\xe9\x01\x00\x20"
    out[esp8266_boot.USER1:esp8266_boot.USER1 + len(stock)] = stock
    return bytes(out)


class FromFlashTests(unittest.TestCase):
    def test_from_the_earlier_record_where_the_flash_keeps_that(self):
        flash = with_app(earlier_flash(esp8266_record.written(EARLIER), flag=0))
        self.assertEqual(identity.from_flash(flash).deviceid, EARLIER["deviceid"])
        self.assertIsNone(identity.from_flash(with_app(earlier_flash())))

    def test_from_the_stores_where_they_read_whatever_an_earlier_record_left(self):
        # Updated from it: the settings' second copy is the stores', the first still the record.
        flash = bytearray(with_app(earlier_flash(esp8266_record.written(EARLIER),
                                                 esp8266_stores.written({"staSsid": "home-wifi"}, KEY), flag=0)))
        for at in esp8266_stores.FACTORY:
            flash[at:at + esp8266_stores.SECTOR] = esp8266_stores.written(FACTORY, KEY)
        self.assertEqual(identity.from_flash(bytes(flash)), IDENTITY)


class ItsOwnTests(unittest.TestCase):

    def setUp(self):
        patch = mock.patch.object(identity.output, "tell")
        patch.start()
        self.addCleanup(patch.stop)

    def its_own(self, found, mac=MAC, chip=None, filed=None):
        ctx = SimpleNamespace(state=Inputs(device_mac=mac), dir=records.runs_dir(filed) / "run")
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

    def test_behind_a_repeater_showing_its_own_mac_the_one_the_run_is_filed_under_says(self):
        repeater = "12:34:56:01:02:03"
        self.assertEqual(self.its_own(IDENTITY, mac=repeater, filed=MAC), IDENTITY)
        self.assertIsNone(self.its_own(made_on(OTHER_MAC), mac=repeater, filed=MAC))


if __name__ == "__main__":
    unittest.main()
