"""The access points around a device, one interface for every engine
(tools/repo/access_point.py): bekensim's, on its control port."""

from __future__ import annotations

import unittest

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


if __name__ == "__main__":
    unittest.main()
