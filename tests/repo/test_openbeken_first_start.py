"""What OpenBeken's driver sets as it starts, and what it leaves alone
(tools/beken/openbeken/drv_autoflash.c): the driver itself with each device's
table, compiled on this computer against a stand-in for OpenBeken
(tests/repo/openbeken_driver/) and started on flashes, over every
combination of what OpenBeken's settings there, Sonoff's store and the
installer's record may be."""

from __future__ import annotations

import itertools
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.repo.test_helper_core import FLAGS, build, compiler
from tools.autoflash import kinds, run_record
from tools.beken import ef40, layouts
from tools.repo import update_firmware

ROOT = Path(__file__).resolve().parents[2]
STAND_IN = ROOT / "tests/repo/openbeken_driver"
READOUT = "readout"
S61, BASIC = "sonoff-s61", "sonoff-basic-1gs"
DEVICES = [device for device in update_firmware.BEKEN_BUILDS if device != READOUT]
SETTINGS = 0x3E1000
SLOT = next((start, start + size) for name, start, size in layouts.BEKEN_4M.partitions if name.lower() == "ota")
# The flash each start has begins at the installer's record (start_driver.c, FLASH_AT).
RECORD = SLOT[1] - run_record.SIZE
OLD, NEW = {"ssid": "old network", "pass": "old password"}, {"ssid": "new network", "pass": "new password"}
# Settings of its owner's, on any device: none of the driver's.
OWN = {"mqtt_host": "192.0.2.7", "startup": "backlog setChannel 5 1", "short_name": "lamp", "long_name": "My lamp",
       "web_password": "made-up", "pin14": "9", "start1": "1"}
NAME = "openbeken-abcdef"
# What OpenBeken's settings on a device may be from.
SETTINGS_HELD = NONE, RELEASED_READOUT, EARLIER_STAY = "none", "a released readout", "an earlier stay"


def calibration() -> bytes:
    """elecCalibCoef: 8 bytes, then for each of current, voltage and power a, b and c, and 12 more."""
    return b"\0" * 8 + b"".join(b"\0" * 4 + b.to_bytes(4, "little") + b"\0" * 16 for b in (1_010_000, 990_000, 1_020_000))


def record(firmware: str = "openbeken", **changed) -> run_record.Record:
    return run_record.Record(**{"kind": S61, "firmware": firmware, "chip": "bk7238", "flash_size": 0x400000,
                                "mac_sha256": "0" * 64, "run": "20260101-000000-aaaa", "begun": "2026-01-01",
                                "options": {"inching": {"1": {"to": "off", "width": 86_399_500}}}, **changed})


class OpenBekenFirstStartTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cc = compiler()
        if cc is None:
            if os.environ.get("GITHUB_ACTIONS"):
                raise AssertionError("no C compiler on a runner, which has one")
            raise unittest.SkipTest("no C compiler here (cc, gcc, clang, or zig's from requirements/dev.txt)")
        work = tempfile.TemporaryDirectory(prefix="openbeken-first-start-")
        cls.addClassCleanup(work.cleanup)
        cls.programs = {device: cls.built(cc, Path(work.name) / device, device) for device in [*DEVICES, READOUT]}

    @staticmethod
    def built(cc, tree: Path, device: str) -> Path:
        """`device`'s driver laid out as in OpenBeken's src/driver/, each header
        of OpenBeken's and its SDK's it includes the stand-in's."""
        driver = tree / "src/driver"
        driver.mkdir(parents=True)
        (tree / "include").mkdir()
        sources = [ROOT / source for source in update_firmware.openbeken_sources(device)]
        for source in sources:
            (driver / source.name).write_bytes(source.read_bytes())
        for source in sources:
            for name in re.findall(r'^#include "(.+)"', source.read_text(encoding="utf-8"), re.M):
                if not (driver / name).exists():
                    header = (driver if "/" in name else tree / "include") / name
                    header.parent.mkdir(parents=True, exist_ok=True)
                    header.write_text('#include "openbeken.h"\n', encoding="utf-8")
        done = build(cc, [*FLAGS, "-Wno-unused-parameter", f"-I{STAND_IN}", f"-I{tree / 'include'}", str(STAND_IN / "start_driver.c"),
                          *(str(driver / source.name) for source in sources if source.suffix == ".c"),
                          "-o", str(tree / "start_driver")], f"start_driver for {device}")
        if done.returncode:
            raise AssertionError(done.stderr)
        return tree / "start_driver"

    def setUp(self):
        work = tempfile.TemporaryDirectory(prefix="openbeken-flash-")
        self.addCleanup(work.cleanup)
        self.file = Path(work.name) / "flash.bin"
        self.file.write_bytes(b"\xff" * (0x400000 - RECORD))
        self.store(NEW)

    # ------------------------------------------------------- the device's flash
    def write(self, at: int, data: bytes) -> None:
        with open(self.file, "r+b") as flash:
            flash.seek(at - RECORD)
            flash.write(data)

    def read(self, start: int, end: int) -> bytes:
        return self.file.read_bytes()[start - RECORD:end - RECORD]

    def store(self, wifi: dict[str, str] | None) -> None:
        """Sonoff's store, with this Wi-Fi, or none."""
        values = {b"elecCalibCoef": calibration(), b"outlet&conf": b"{}"}
        if wifi:
            values |= {b"wifi-" + name.encode(): value.encode() for name, value in wifi.items() if value}
        start, end = ef40.APP_STORE
        self.write(start, ef40.build(values, end - start))

    def installed(self, *records: run_record.Record) -> None:
        """The records the installer keeps of its run, one after another."""
        for each in records:
            at, sector = run_record.next_write(self.read(RECORD, SLOT[1]), each)
            self.write(RECORD + at, sector)

    def start(self, device: str = S61, own: dict[str, str] | None = None, power_goes_at: int = -1) -> dict[str, str]:
        """One start of `device`'s OpenBeken, its owner then giving it `own`: its settings as it runs."""
        done = subprocess.run([str(self.programs[device]), str(self.file), str(power_goes_at),
                               *(f"{name}={value}" for name, value in (own or {}).items())],
                              capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return dict(line.split("=", 1) for line in done.stdout.splitlines())

    def as_new(self, device: str, wifi: dict[str, str] = NEW) -> dict[str, str]:
        """What a device never on OpenBeken is given, its Wi-Fi `wifi`."""
        kept = self.file.read_bytes()
        self.write(SETTINGS, b"\xff" * 0x1000)
        self.store(wifi)
        found = self.start(device)
        self.file.write_bytes(kept)
        return found

    def settings(self, which: str, device: str = S61, own: dict[str, str] | None = None) -> dict[str, str]:
        """OpenBeken's settings on the device as one of SETTINGS_HELD has them,
        its owner having given it `own` since: what they are."""
        kept = self.file.read_bytes()
        self.write(SETTINGS, b"\xff" * 0x1000)
        self.write(RECORD, b"\xff" * run_record.SIZE)
        found: dict[str, str] = {}
        if which == EARLIER_STAY:
            self.store(OLD)
            found = self.start(device, own)
        elif which == RELEASED_READOUT:
            # With nothing in the store the driver leaves what is there: the settings that
            # the readout's OpenBeken of 3.3.0 and before made, its table's relay channel 0.
            self.store(None)
            found = self.start(device, {**OLD, "short_name": NAME, "long_name": NAME, "start0": "-1", **(own or {})})
        made = self.read(SETTINGS, SETTINGS + 0x1000)
        self.file.write_bytes(kept)
        self.write(SETTINGS, made)
        return found

    def assert_same(self, found: dict[str, str], wanted: dict[str, str], but: tuple[str, ...] = ()) -> None:
        ignored = {"writes", "fast_connect_forgotten", *but}
        self.assertEqual({name: value for name, value in found.items() if name not in ignored},
                         {name: value for name, value in wanted.items() if name not in ignored})

    def assert_set_up_anew(self, found: dict[str, str], device: str, wifi: dict[str, str]) -> None:
        self.assert_same(found, self.as_new(device, wifi))

    # ------------------------------------------------------------- the tests
    def test_a_device_new_to_openbeken_is_set_up_for_its_kind(self):
        for device in DEVICES:
            with self.subTest(device):
                self.settings(NONE)
                found = self.start(device)
                self.assertEqual({name: found[name] for name in ("ssid", "pass", "short_name", "long_name", "start1")},
                                 {**NEW, "short_name": NAME, "long_name": NAME, "start1": "-1"})
                self.assertNotIn("start0", found)
                table = (ROOT / update_firmware.BEKEN_BUILDS[device]["openbeken"][0]).read_text(encoding="utf-8")
                self.assertEqual({name for name in found if name.startswith("pin")},
                                 {f"pin{pin}" for pin in re.findall(r"^\t\{(\d+), IOR_", table, re.M)})
                metered = "0.000000" not in [found[f"calibration{index}"] for index in range(4)]
                self.assertEqual(metered, kinds.by_key(device).has_meter)
                self.store(None)   # saved: not made again from the store at the next start
                self.assert_same(self.start(device), found)
                self.store(NEW)

    def test_every_combination_of_settings_store_and_record(self):
        records = {"none": (), "to OpenBeken": (record(),),
                   "to OpenBeken, complete": (record(), record(backup_taken=True), record(backup_taken=True, status="complete")),
                   "to ESPHome": (record("esphome"), record("esphome", status="complete")), "taken": (record(),)}
        stores = {"the same": OLD, "another": NEW, "an open one": {"ssid": "open network", "pass": ""}, "none": None}
        own = {name: value for name, value in OWN.items() if name != "start1"}
        for held, (kept, installed), (_, wifi) in itertools.product(SETTINGS_HELD, records.items(), stores.items()):
            with self.subTest(settings=held, record=kept, wifi=wifi):
                before = self.settings(held, own=own if held == EARLIER_STAY else None)
                self.write(RECORD, b"\xff" * run_record.SIZE)
                self.installed(*installed)
                self.store(wifi)
                if kept == "taken":
                    settings = self.read(SETTINGS, SETTINGS + 0x1000)
                    self.start()
                    self.write(SETTINGS, settings)
                flash = self.file.read_bytes()
                found = self.start()
                # The Wi-Fi: the store's for new settings, and where Sonoff's firmware ran since.
                if held == NONE:
                    joins = wifi or {"ssid": "", "pass": ""}
                else:
                    joins = wifi if wifi and kept.startswith("to OpenBeken") else OLD
                self.assertEqual({name: found[name] for name in ("ssid", "pass")}, joins)
                was = {name: before.get(name, "") for name in joins}
                self.assertEqual(found["fast_connect_forgotten"], str(int(joins != was)))
                # The rest: set up where it never was, else as it was, its owner's own among it.
                if held == EARLIER_STAY:
                    self.assert_same(found, before, but=("ssid", "pass"))
                elif held == RELEASED_READOUT or wifi:
                    self.assert_same(found, self.as_new(S61), but=("ssid", "pass"))
                # Nothing else of the flash written, Sonoff's store least of all: a mark past each record's own.
                after = self.file.read_bytes()
                self.assertEqual(after[SETTINGS + 0x1000 - RECORD:], flash[SETTINGS + 0x1000 - RECORD:])
                self.assertEqual(after[run_record.SIZE:SETTINGS - RECORD], flash[run_record.SIZE:SETTINGS - RECORD])
                area, was = after[:run_record.SIZE], flash[:run_record.SIZE]
                self.assertEqual(run_record.latest(area), run_record.latest(was))
                if not kept.startswith("to OpenBeken"):
                    self.assertEqual(area, was)
                # Started again, and with a Wi-Fi of its owner's: neither changes.
                self.assert_same(self.start(own={"ssid": "its owner's"}), found, but=("ssid",))
                self.assert_same(self.start(), found | {"ssid": "its owner's"},
                                 but=() if found["ssid"] or wifi else ("pass",))

    def test_after_a_released_readout_every_device_is_set_up_as_a_new_one(self):
        for device in DEVICES:
            with self.subTest(device):
                self.settings(RELEASED_READOUT)
                self.assert_set_up_anew(self.start(device), device, OLD)

    def test_a_device_converted_so_by_an_earlier_release_keeps_what_its_owner_set_since(self):
        own = {name: value for name, value in OWN.items() if not name.startswith(("pin", "start"))}
        self.settings(RELEASED_READOUT, own=own)
        self.assert_same(self.start(), self.as_new(S61, OLD) | own)

    def test_pins_an_owner_gave_or_took_away_are_left(self):
        # Given by hand on a device a readout had left with none.
        by_hand = self.settings(RELEASED_READOUT, own={"pin26": "1", "pin9": "2"})
        self.assert_same(self.start(), by_hand)
        # Each taken away, on one set up: no readout's.
        pins = {name: "0" for name in self.as_new(S61) if name.startswith("pin")}
        bare = self.settings(EARLIER_STAY, own=pins)
        self.assertFalse([name for name in bare if name.startswith("pin")])
        self.assert_same(self.start(), bare)

    def test_an_earlier_stay_of_every_device_takes_the_wifi_alone(self):
        for device in DEVICES:
            with self.subTest(device):
                before = self.settings(EARLIER_STAY, device, own=OWN)
                self.write(RECORD, b"\xff" * run_record.SIZE)
                self.installed(record(kind=device))
                found = self.start(device)
                self.assert_same(found, before | NEW)
                self.assertEqual([found["fast_connect_forgotten"], self.start(device)["fast_connect_forgotten"]], ["1", "0"])

    def test_each_run_is_told_from_the_one_before(self):
        # Back to Sonoff's firmware and converted again, its record now in one place, now in the other.
        self.settings(NONE)
        for number in range(4):
            self.installed(record(run=f"2026010{number + 1}-000000-aaaa"))
            with self.subTest(number):
                self.assertEqual(self.start()["ssid"], NEW["ssid"])
                self.start(own={"ssid": "its owner's"})
                self.assertEqual(self.start()["ssid"], "its owner's")

    def test_the_power_cut_at_any_write_of_the_first_start(self):
        for held, device in itertools.product(SETTINGS_HELD, (S61, BASIC)):
            for at in itertools.count():
                before = self.settings(held, device, own=OWN if held == EARLIER_STAY else None)
                self.write(RECORD, b"\xff" * run_record.SIZE)
                self.installed(record(kind=device), record(kind=device, status="complete"))
                flash = self.file.read_bytes()
                whole = self.start(device)
                if at >= int(whole["writes"]):
                    break
                self.file.write_bytes(flash)
                self.cut(device, at)
                with self.subTest(settings=held, device=device, cut_at=at):
                    found = self.start(device)
                    if held == EARLIER_STAY and at == 0:
                        # OpenBeken keeps one copy of its settings: a save cut half way loses them,
                        # its owner's too, whatever it was for. The device is then set up as a new one.
                        self.assertNotEqual(found["mqtt_host"], before["mqtt_host"])
                        self.assert_set_up_anew(found, device, NEW)
                    else:
                        self.assert_same(found, whole)
                    self.assert_same(self.start(device), found)
            self.assertGreaterEqual(at, 3)

    def cut(self, device: str, at: int) -> None:
        subprocess.run([str(self.programs[device]), str(self.file), str(at)], capture_output=True, timeout=60, check=True)

    def test_the_readouts_openbeken_sets_no_pin_and_keeps_nothing(self):
        for held, own in ((NONE, None), (RELEASED_READOUT, None), (EARLIER_STAY, OWN)):
            with self.subTest(held):
                self.settings(held, own=own)
                self.write(RECORD, b"\xff" * run_record.SIZE)
                self.installed(record())
                before = self.file.read_bytes()
                found = self.start(READOUT, own={"mqtt_host": "192.0.2.9"})
                # On the Wi-Fi Sonoff's firmware was on, with none of an owner's settings: no password to read past.
                self.assertEqual({name: found[name] for name in ("ssid", "pass", "startup", "web_password", "short_name")},
                                 {**NEW, "startup": "", "web_password": "", "short_name": NAME})
                self.assertFalse([name for name in found if name.startswith("pin")])
                after = self.file.read_bytes()
                if held == NONE:
                    # OpenBeken saves new settings before the driver starts: no Wi-Fi in them, so new still.
                    at = SETTINGS - RECORD
                    self.assertEqual(after[:at] + after[at + 0x1000:], before[:at] + before[at + 0x1000:])
                    self.assert_set_up_anew(self.start(), S61, NEW)
                else:
                    self.assertEqual(after, before)


if __name__ == "__main__":
    unittest.main()
