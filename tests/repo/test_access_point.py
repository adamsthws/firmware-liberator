"""The access points around a device, one interface for every engine
(tools/repo/access_point.py): bekensim's, on its control port."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from tools.repo import access_point


class BekensimAccessPointTests(unittest.TestCase):
    def access_point(self, *answers: str):
        asked: list[str] = []
        replies = iter(answers)
        return access_point.BekensimAccessPoint(lambda command: asked.append(command) or next(replies)), asked

    def test_the_router_and_the_station_are_its_commands(self) -> None:
        air, asked = self.access_point("ok", "ok", "ok", "ok", "ok")
        air.router(False)
        air.router(True)
        air.router(True, "new password")
        air.station_leave()
        air.station_join()
        self.assertEqual(asked, ["router off", "router on", "router on new password", "station leave",
                                 "station join"])

    def test_a_command_refused_is_raised(self) -> None:
        air, _ = self.access_point("error no station on the air (--own-tap)")
        with self.assertRaisesRegex(access_point.AccessPointError, "no station"):
            air.station_leave()

    def test_what_the_station_hears_is_the_rest_of_its_line(self) -> None:
        air, _ = self.access_point("ok joining=0 mac=02:53:36:30:00:02 network=a name with spaces",
                                   "ok joining=1 mac=02:53:36:30:00:02 network=")
        self.assertEqual(air.station_heard(), "a name with spaces")
        self.assertIsNone(air.station_heard())

    def test_says_its_stations_mac_and_whether_it_joins(self) -> None:
        joined = "ok joining=1 mac=02:53:36:30:00:02 network="
        air, _ = self.access_point(joined, joined, "error no station on the air")
        self.assertEqual(air.station(), {"joining": "1", "mac": "02:53:36:30:00:02", "network": ""})
        self.assertEqual(air.station_mac(), "02:53:36:30:00:02")
        self.assertIsNone(air.station_mac())

    def test_offers_the_whole_interface(self) -> None:
        names = [name for name in vars(access_point.AccessPoint) if not name.startswith("_")]
        for name in names:
            self.assertTrue(hasattr(access_point.BekensimAccessPoint(lambda _: "ok"), name), name)
        self.assertIn("surveys", access_point.AccessPoint.__annotations__)


class NetworksPutOutTests(unittest.TestCase):
    """Every network the device put out, kept as its station hears them, for
    the fault suites to judge (fault_verdicts.name_problems)."""

    def test_each_network_as_it_comes_on_the_air(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            record = access_point.NetworksPutOut(Path(tmp) / "air" / access_point.NETWORKS_PUT_OUT)
            self.assertEqual(record.read(), [])
            # Looked at again and again: a network kept once while it stays
            # on, again once it comes back, and one up for a moment kept too.
            for heard in (None, "autoflash-recovery-CDEF", "autoflash-recovery-CDEF", None,
                          "autoflash-recovery-CDEF", "esphome-abcdef", None, None):
                record.heard(heard)
            self.assertEqual(record.read(), ["autoflash-recovery-CDEF", "autoflash-recovery-CDEF", "esphome-abcdef"])
            # Read by another process, as the fault suite reads it.
            self.assertEqual(access_point.NetworksPutOut(record.path).read(), record.read())

    def test_each_with_how_long_the_serial_log_was_as_it_was_heard(self) -> None:
        # So what ran as it came on the air can be told, whatever ran since.
        with tempfile.TemporaryDirectory() as tmp:
            record = access_point.NetworksPutOut.for_state(Path(tmp))
            record.heard("a network")   # no log yet
            for said in (b"started\n", b"more\n"):
                with open(Path(tmp) / "serial.log", "ab") as serial:
                    serial.write(said)
                record.heard(None)
                record.heard("esphome-abcdef")
            self.assertEqual(record.heard_at(), [(0, "a network"), (8, "esphome-abcdef"), (13, "esphome-abcdef")])
            self.assertEqual(record.read(), ["a network", "esphome-abcdef", "esphome-abcdef"])

    def test_cleared_for_a_new_start(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            record = access_point.NetworksPutOut(Path(tmp) / access_point.NETWORKS_PUT_OUT)
            record.heard("openbeken-abcdef")
            record.clear()
            self.assertEqual(record.read(), [])
            record.heard("openbeken-abcdef")   # on the air at once: the first heard after the start
            self.assertEqual(record.read(), ["openbeken-abcdef"])
            record.clear()
            record.clear()   # with nothing kept

    def test_only_whole_lines_read(self) -> None:
        # A line being written as the suite reads it is left for the next read.
        with tempfile.TemporaryDirectory() as tmp:
            record = access_point.NetworksPutOut.for_state(Path(tmp))
            self.assertEqual(record.path, Path(tmp) / "air" / "networks_put_out")
            record.heard("autoflash-recovery-CDEF")
            with open(record.path, "a", encoding="utf-8") as being_written:
                being_written.write("esphome-ab")
            self.assertEqual(record.read(), ["autoflash-recovery-CDEF"])


if __name__ == "__main__":
    unittest.main()
