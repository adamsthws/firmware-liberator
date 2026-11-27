"""update.py: an update's files, by the names eWeLink gives them."""

import unittest

from tools.ewelink.stub_cloud.update import Update


class UpdateTests(unittest.TestCase):
    def test_one_file_or_an_esp8266s_two(self):
        self.assertEqual(Update("1.2.0", b"one").files(), {"user1.bin": b"one"})
        self.assertEqual(Update("9.0.0", b"one", b"two").files(), {"user1.bin": b"one", "user2.bin": b"two"})


if __name__ == "__main__":
    unittest.main()
