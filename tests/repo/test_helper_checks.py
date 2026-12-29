"""What every chip's helper checks share (tools/repo/helper_checks.py), off
the emulator: /status waited for as the helper's answers change, the tries
of the home network from its own judged, and the groups of checks run."""

from __future__ import annotations

import contextlib
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from tests.repo.emulator_fakes import never_stopped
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


class Helper:
    """A helper on its chip's clock, its serial log grown as it goes, and the
    access points around it (access_point.AccessPoint), the checks' clock
    too: its own network raised 45 s after the router goes off, then a try
    of the home network every HOME_RETRY_EVERY while no station is joined,
    surveying its one access point first where the router is on. Each way
    it can go wrong: `ignores_station`, a try whether one is joined or not;
    `never_tries`, none at all; `tries_at_once`, one as the station leaves,
    off its period; `surveys_twice`; `never_home`, still gone with the
    router back."""

    EVERY = helper_checks.HOME_RETRY_EVERY
    surveys = 1

    def __init__(self, ignores_station: bool = False, never_tries: bool = False, tries_at_once: bool = False,
                 surveys_twice: bool = False, never_home: bool = False) -> None:
        self.now, self.log, self.router_on, self.joining = 0.0, b"I (10) autoflash_bridge: joining the home network\n", True, True
        self.raised_at: float | None = None
        self.off_at = 0.0
        self.next_try: float | None = None
        self.ignores_station, self.never_tries, self.tries_at_once = ignores_station, never_tries, tries_at_once
        self.surveys_twice, self.never_home = surveys_twice, never_home

    def say(self, level: str, line: bytes) -> None:
        self.log += f"{level} ({int(self.now * 1000)}) autoflash_bridge: ".encode() + line + b"\n"

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        end = self.now + seconds
        while self.now < end:
            self.now = min(end, self.now + 1)
            if not self.router_on and self.raised_at is None and self.now >= self.off_at + 45:
                self.raised_at, self.next_try = self.now, self.now + self.EVERY
                self.say("W", helper_checks.RAISED)
                self.say("I", helper_checks.OWN_NETWORK + b": autoflash-recovery-CDEF")
            if self.next_try is not None and self.now >= self.next_try:
                self.next_try += self.EVERY
                if self.never_tries or (self.joining and not self.ignores_station):
                    continue
                self.retry()

    def retry(self) -> None:
        self.say("I", helper_checks.RETRYING)
        if self.router_on and not self.never_home:
            self.say("I", helper_checks.SURVEYED + b"wpa2")
            if self.surveys_twice:
                self.say("I", helper_checks.SURVEYED + b"wpa2")
            self.say("I", helper_checks.BACK_HOME)
            self.next_try = None
        else:
            self.say("W", helper_checks.STILL_GONE)
            self.say("I", helper_checks.OWN_NETWORK + b": autoflash-recovery-CDEF")

    def router(self, on: bool) -> None:
        if not on and self.router_on:
            self.off_at = self.now
        self.router_on = on

    def station_join(self) -> None:
        self.joining = True

    def station_leave(self) -> None:
        self.joining = False
        if self.tries_at_once and self.raised_at is not None:
            self.retry()

    def station_heard(self) -> str | None:
        return "autoflash-recovery-CDEF" if self.raised_at is not None else None

    def station_mac(self) -> str | None:
        return "02:53:36:30:00:02"

    def checks(self) -> dict[str, bool]:
        found: dict[str, bool] = {}
        helper_checks.own_network_retry_checks(lambda: self.log, self, lambda name, ok, said: found.update({name: ok}),
                                               clock=self)
        return found


class OwnNetworkRetryTests(unittest.TestCase):
    def failed(self, **wrong: bool) -> set[str]:
        return {name for name, ok in Helper(**wrong).checks().items() if not ok}

    def test_a_helper_that_tries_only_with_nobody_joined_passes_every_check(self) -> None:
        helper = Helper()
        found = helper.checks()
        self.assertTrue(found and all(found.values()), found)
        self.assertTrue(helper.router_on and helper.joining, "the router and the station left as they began")

    def test_a_try_while_the_station_is_joined_fails(self) -> None:
        self.assertIn("no try of the home network while the station is joined", self.failed(ignores_station=True))

    def test_no_try_once_the_station_has_left_fails(self) -> None:
        self.assertIn("the station gone, the home network tried", self.failed(never_tries=True))

    def test_a_try_as_the_station_leaves_off_its_period_fails(self) -> None:
        self.assertEqual(self.failed(tries_at_once=True), {"the try at the first retry once the station left, none before"})

    def test_a_try_that_surveys_twice_fails(self) -> None:
        self.assertEqual(self.failed(surveys_twice=True), {"the try that joined surveyed the network 1 time(s)"})

    def test_a_helper_that_never_goes_home_fails(self) -> None:
        self.assertEqual(self.failed(never_home=True), {"the router back, the next try joins it"})

    def test_the_station_left_too_soon_for_the_chips_clock_fails(self) -> None:
        # A chip slower than this computer: the station's time joined is
        # judged by its clock, not this computer's.
        found = {}
        helper = Helper()
        helper_checks.own_network_retry_checks(lambda: helper.log, helper,
                                               lambda name, ok, said: found.update({name: ok}), clock=helper,
                                               joined_for=helper_checks.HOME_RETRY_EVERY / 2)
        self.assertFalse(found["the station joined over a whole retry period of the chip's time"])

    def test_the_time_a_log_line_says(self) -> None:
        log = b"boot\n\x1b[0mW (66880) autoflash_bridge: " + helper_checks.RAISED + b"\n"
        self.assertEqual(helper_checks.logged_at(log, helper_checks.RAISED)[1], 66.88)
        self.assertEqual(helper_checks.logged_at(log, b"nothing said"), (-1, None))

    def test_the_retry_period_is_the_helpers_own(self) -> None:
        core = (ROOT / "firmware/helper/core/helper_core.c").read_text(encoding="utf-8")
        self.assertIn(f"#define HOME_RETRY_EVERY_MS {int(helper_checks.HOME_RETRY_EVERY * 1000)}\n", core)


class RunnerTests(unittest.TestCase):
    def test_a_group_that_raises_fails_and_the_emulator_is_stopped_after_each(self) -> None:
        stopped, events = [], []
        emulated = mock.Mock(stops=never_stopped(), stop=lambda: (stopped.append(True), events.append("stop")))

        @contextlib.contextmanager
        def admission():
            events.append("in")
            yield
            events.append("out")

        def raises(_emulated):
            raise TimeoutError("never came online")
        groups = {"good": lambda _emulated: [("fine", True, "")], "bad": raises}
        with mock.patch("builtins.print") as said:
            self.assertFalse(helper_checks.run_groups("chip", groups, ["good", "bad"], emulated, (TimeoutError,),
                                                      admission))
        self.assertEqual(stopped, [True, True])
        self.assertEqual(events, ["in", "stop", "out"] * 2, "each group's emulator in a slot until it is stopped")
        lines = [call.args[0] for call in said.call_args_list]
        self.assertIn("chip good: PASS  fine", lines)
        self.assertIn("chip bad: FAIL  bad: never came online", lines)

    def test_what_a_check_said_is_recorded_as_text(self) -> None:
        found: helper_checks.Found = []
        check = helper_checks.recorder(found)
        check("bytes", False, b" said \xff" + b"x" * 400)
        check("text", True, "fine")
        self.assertEqual([(name, ok) for name, ok, _ in found], [("bytes", False), ("text", True)])
        self.assertTrue(found[0][2].startswith("said \ufffd") and len(found[0][2]) == 300)

    def test_each_runner_is_imported_and_says_how_to_run_it_without_running_anything(self) -> None:
        # Nothing read or started as it is imported: --help alone.
        for runner in ("tools/espressif/emulator/esp8266/helper_check.py", "tools/beken/emulator/helper_check.py"):
            with self.subTest(runner):
                done = subprocess.run([sys.executable, "-I", str(ROOT / runner), "--help"], capture_output=True,
                                      text=True, timeout=60)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertIn("--only", done.stdout)


if __name__ == "__main__":
    unittest.main()
