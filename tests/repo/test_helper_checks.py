"""What both families' helper checks share (tools/repo/helper_checks.py), off
the emulator: /status waited for as the helper's answers change."""

from __future__ import annotations

import unittest
from pathlib import Path
from unittest import mock

from tools.repo import helper_checks

ROOT = Path(__file__).resolve().parents[2]


class Answers:
    """A helper whose /status says each of `said` in turn, then the last again."""

    def __init__(self, *said: bytes) -> None:
        self.said = list(said)

    def ask(self, path: str, data: bytes | None = None) -> tuple[int, bytes]:
        assert path == "/status" and data is None
        return 200, self.said.pop(0) if len(self.said) > 1 else self.said[0]


class StatusWhenTests(unittest.TestCase):
    def setUp(self) -> None:
        patcher = mock.patch.object(helper_checks.time, "sleep")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_every_part_waited_for_at_once(self) -> None:
        # Details given that did not join are said before the helper is back
        # on the home network: a check of both waits for both.
        joining = b"bridge 5.0.0\nhome network: joining\nwifi given: not joined: no network of that name\n"
        back = b"bridge 5.0.0\nhome network: joined 192.0.2.50\nwifi given: not joined: no network of that name\n"
        device = Answers(b"bridge 5.0.0\nhome network: joining\nwifi given: trying\n", joining, back)
        said = helper_checks.status_when(device, b"wifi given: not joined", b"home network: joined", within=60)
        self.assertEqual(said, back)

    def test_one_part(self) -> None:
        device = Answers(b"home network: joining\n", b"home network: joined 192.0.2.50\n")
        self.assertEqual(helper_checks.status_when(device, b"home network: joined", within=60),
                         b"home network: joined 192.0.2.50\n")

    def test_the_last_said_once_the_time_is_up(self) -> None:
        device = Answers(b"home network: joining\n")
        with mock.patch.object(helper_checks.time, "time", side_effect=[0, 0, 61]):
            self.assertEqual(helper_checks.status_when(device, b"home network: joined", within=60),
                             b"home network: joining\n")

    def test_an_ask_that_fails_is_asked_again(self) -> None:
        # The helper restarting refuses or resets a connection or two first.
        device = mock.Mock()
        device.ask.side_effect = [ConnectionResetError(), OSError("refused"), (200, b"bridge 5.0.0\n")]
        self.assertEqual(helper_checks.status_when(device, b"bridge 5.", within=60), b"bridge 5.0.0\n")


class StartedByTests(unittest.TestCase):
    def test_each_familys_helper_says_what_started_it_alike(self) -> None:
        line = f'"{helper_checks.STARTED_BY.decode()}%s (reset reason %d)"'
        for source in ("firmware/helper/espidf/main/platform_espidf.c",
                       "firmware/helper/libretiny/src/platform_libretiny.cpp"):
            with self.subTest(source=source):
                self.assertIn(line, (ROOT / source).read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
