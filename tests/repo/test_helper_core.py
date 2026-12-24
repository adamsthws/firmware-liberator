"""The helper's core (firmware/helper/core/), compiled on this computer against
a made-up device, and its C tests run (tests/repo/helper_core/):

- core_tests.c, with an Espressif chip's layout and the ESP-IDF layout rules
  it is built with: its refusals, its write and erase rules, its hash checks,
  form decoding, the Wi-Fi sector as helper_protocol.wifi_sector makes it,
  the Wi-Fi in Sonoff's ais pair records as tools/espressif/ais_records.py
  lays them out, and the station watched; built once for each place an
  Espressif chip's bootloader may be, and once as a platform short of room
  builds it (SMALL_PLATFORM);
- beken_tests.c, with a BK7238's layout as the helper is built with it
  (firmware/helper/libretiny/src/layout_libretiny.c): only the download slot
  written, the bootloader's FAL table named, a whole RBL what starts next;
- http_tests.c, the core's own HTTP server (helper_http_sockets.c) over this
  computer's loopback.

By the C compiler found (`cc`, `gcc` or `clang`), else zig's (`python -m
ziglang cc`, which tools/repo/setup-dev installs from requirements/dev.txt),
with the sanitizers where they build; those that do not are said on stderr.
zig's builds into this checkout's own cache (tests/subprocesses.py). A
test's builds still running after BUILD_TIMEOUT, all together, are stopped,
with all they started, and the test fails naming the one.
Skipped where there is none, but not on GitHub's runners, which have one:
there a missing compiler fails. The BK7238 layout's constants are held to the
Beken tools' here too."""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.subprocesses import ZIG_TESTS, ended_within, run_whole, use_zig_cache
from tools.autoflash import helper_protocol, records, wifi_security
from tools.beken import fal, layouts, uf2
from tools.espressif import ais_records, chips

ROOT = Path(__file__).resolve().parents[2]
TESTS = ROOT / "tests/repo/helper_core"
CORE = ROOT / "firmware/helper/core"
ESPIDF = ROOT / "firmware/helper/espidf/main"
LIBRETINY = ROOT / "firmware/helper/libretiny"
# Each program: its sources, and where its headers are, but the tests' own.
PROGRAMS = {
    "core_tests": ([TESTS / "core_tests.c", TESTS / "fake_platform.c", TESTS / "fake_layout.c", TESTS / "sha256.c",
                    CORE / "helper_own_sha256.c", ESPIDF / "layout_espidf.c"], [CORE, ESPIDF]),
    "beken_tests": ([TESTS / "beken_tests.c", TESTS / "fake_platform.c", TESTS / "sha256.c",
                     CORE / "helper_own_sha256.c"], [CORE, LIBRETINY / "src"]),
    # Its timeouts shortened, to be waited out, and on the loopback alone.
    "http_tests": ([TESTS / "http_tests.c", CORE / "helper_http_sockets.c"], [CORE]),
}
# A platform short of room, as helper_core.h lets one be built: the core's own
# SHA-256, a smaller write and stacks of its own, what may be left out left
# out, and a Wi-Fi of its own that joins no network offering WPA3 alone.
SMALL_PLATFORM = ["-DHELPER_OWN_SHA256=1", "-DWRITE_LIMIT=0x2000", "-DSERVER_STACK=4096", "-DWATCH_STACK=2560",
                  "-DRESTART_STACK=1536", "-DHELPER_RESTART_AGAIN=0", "-DHELPER_PAGE=0", "-DHELPER_JOINS_WPA3=0",
                  "-DHELPER_JOINS_PMF=0"]
HTTP_FLAGS = ["-DTIMEOUT_S=3", "-DPEER_CLOSES_WITHIN_S=1", "-DHEAD_WITHIN_S=2", "-DDRAIN_WITHIN_S=4",
              "-DLISTEN_ON=INADDR_LOOPBACK"]
FLAGS = ["-std=c99", "-D_DEFAULT_SOURCE", "-Wall", "-Wextra", "-Werror", "-pthread", "-g", f"-I{TESTS}"]
# The sanitizers each program is built with, the most first: each left out in
# turn where the compiler cannot build it.
SANITIZERS = (["address", "undefined"], ["undefined"], [])
SANITIZER_FLAGS = ["-fno-omit-frame-pointer", "-fno-sanitize-recover=all"]
# Seconds a test's builds may take together, below tests/run.py's 60 for it: a
# zig build takes under one in a cache that has zig's libraries, and some 20
# to make them first, or more than this at a load of 15 on 4 cores - so a
# tree on a test machine has them made as it is sent (tests/fill_zig_cache.py).
BUILD_TIMEOUT = 45.0
# The Wi-Fi sectors the tests read, as a move sends them: (file, name, password).
SECTORS = (("wifi-home.bin", "Home-2G", "a made-up password"), ("wifi-open.bin", "Cafe", ""),
           ("wifi-full.bin", "abcdefghijklmnopqrstuvwxyz012345", "0123456789" * 6 + "0123"))
# The pair records of Sonoff's ais firmware the tests read, of each layout
# ais_records knows: (file, version, size, name, password).
PAIRS = (("pair-1.bin", 1, 142, "Home-2G", "a made-up password"),
         ("pair-1-short.bin", 1, 110, "Home-2G", "a made-up password"),
         ("pair-2.bin", 2, 176, "Home-2G", "a made-up password"),
         ("pair-1-full.bin", 1, 142, *SECTORS[2][1:]), ("pair-2-full.bin", 2, 176, *SECTORS[2][1:]),
         ("pair-1-short-full.bin", 1, 110, SECTORS[2][1], "0123456789" * 3 + "01"),
         ("pair-2-open.bin", 2, 176, "Cafe", ""))


def pair_record(version: int, size: int, ssid: str, password: str) -> bytes:
    """A pair record of `version` and `size`, as ais_records lays it out,
    holding this network and made-up dispatch details."""
    assert (version, size) in ais_records.PAIR_LAYOUTS
    empty = struct.pack("<HH", ais_records.MAGIC, version).ljust(size, b"\0")
    return ais_records.pair_with(empty, 443, host="dispatch.example", ssid=ssid, password=password)


def compiler() -> list[str] | None:
    """The command that compiles C here: the system's, else zig's."""
    found = next((found for name in ("cc", "gcc", "clang") if (found := shutil.which(name))), None)
    if found:
        return [found]
    if importlib.util.find_spec("ziglang") is not None:
        use_zig_cache()
        return [sys.executable, "-m", "ziglang", "cc"]
    return None


def sanitized(sanitizers: list[str]) -> list[str]:
    return [f"-fsanitize={','.join(sanitizers)}", *SANITIZER_FLAGS] if sanitizers else []


def build_command(name: str, program: Path, *defines: str) -> list[str]:
    """What the compiler is given to build `name`, one of PROGRAMS, into `program`."""
    sources, headers = PROGRAMS[name]
    return [*FLAGS, *(f"-I{folder}" for folder in headers), *defines, *map(str, sources), "-o", str(program)]


def build(cc: list[str], command: list[str], name: str, deadline: float | None = None) -> subprocess.CompletedProcess:
    """`command` compiled with `cc` - `name`, the program - with as many
    SANITIZERS as build here, those left out said on stderr: the last try.
    Stopped at `deadline` (time.monotonic; by default BUILD_TIMEOUT from
    now), all its tries together, failing its test: a test building more
    than one program gives each the one deadline, so stays within
    tests/run.py's limit however many builds and tries it takes."""
    deadline = time.monotonic() + BUILD_TIMEOUT if deadline is None else deadline
    for sanitizers in SANITIZERS:
        left = round(deadline - time.monotonic(), 1)
        if left <= 0:
            raise AssertionError(f"building {name}: not built in the test's {BUILD_TIMEOUT:g} s of building")
        done = run_whole([*cc, *sanitized(sanitizers), *command], left, f"building {name}")
        if done.returncode == 0 or not sanitizers:
            break
    left_out = sorted(set(SANITIZERS[0]) - set(sanitizers))
    if done.returncode == 0 and left_out:
        print(f"{name}: built without the {' and '.join(left_out)} sanitizer{'s' * (len(left_out) > 1)}: "
              f"{Path(cc[-1]).name} cannot build {'them' if len(left_out) > 1 else 'it'} here", file=sys.stderr)
    return done


class HelperCoreTests(unittest.TestCase):
    def setUp(self):
        self.cc = compiler()
        if self.cc is None:
            if os.environ.get("GITHUB_ACTIONS"):
                self.fail("no C compiler on a runner, which has one")
            self.skipTest("no C compiler here (cc, gcc, clang, or zig's from requirements/dev.txt)")
        self.deadline = time.monotonic() + BUILD_TIMEOUT   # for every build of the test together
        work = tempfile.TemporaryDirectory(prefix="helper-core-")
        self.addCleanup(work.cleanup)
        self.work = Path(work.name)
        for name, ssid, password in SECTORS:
            (self.work / name).write_bytes(helper_protocol.wifi_sector(ssid, password))
        for name, version, size, ssid, password in PAIRS:
            (self.work / name).write_bytes(pair_record(version, size, ssid, password))

    def built(self, name: str, *defines: str) -> Path:
        program = self.work / "-".join((name, *(define.rpartition("=")[2] for define in defines)))
        done = build(self.cc, build_command(name, program, *defines), name, self.deadline)
        self.assertEqual(done.returncode, 0, done.stderr)
        return program

    def passes(self, program: Path, source: Path, *args: str) -> None:
        """`program` run, and every test `source` lists ran and passed."""
        done = subprocess.run([str(program), *args], capture_output=True, text=True, timeout=180)
        failed = [line for line in done.stdout.splitlines() if line.startswith("not ok")]
        self.assertEqual(failed, [], done.stderr[-2000:])
        self.assertEqual(done.returncode, 0, done.stdout[-2000:] + done.stderr[-2000:])
        summary = re.search(r"^(\d+) tests, 0 failed$", done.stdout, re.MULTILINE)
        self.assertIsNotNone(summary, done.stdout[-500:])
        listed = len(re.findall(r"^    TEST\(", source.read_text(encoding="utf-8"), re.MULTILINE))
        self.assertEqual(int(summary.group(1)), listed)
        self.assertEqual(len(re.findall(r"^ok ", done.stdout, re.MULTILINE)), listed)

    def test_the_core_on_each_espressif_chips_layout(self):
        for bootloader_at in sorted({chip.bootloader_at for chip in chips.ALL}):
            with self.subTest(bootloader_at=f"{bootloader_at:#x}"):
                program = self.built("core_tests", f"-DCONFIG_BOOTLOADER_OFFSET_IN_FLASH={bootloader_at:#x}")
                self.passes(program, TESTS / "core_tests.c", str(self.work))

    def test_the_core_as_a_platform_short_of_room_builds_it(self):
        self.passes(self.built("core_tests", *SMALL_PLATFORM), TESTS / "core_tests.c", str(self.work))

    def test_the_core_on_flash_of_another_size(self):
        # FAKE_FLASH_SIZE, for a chip with more flash or less (the default 4 MiB's layouts fit 8 MiB).
        self.passes(self.built("core_tests", "-DFAKE_FLASH_SIZE=0x800000"), TESTS / "core_tests.c", str(self.work))

    def test_the_core_on_a_bk7238s_layout(self):
        self.passes(self.built("beken_tests"), TESTS / "beken_tests.c", str(self.work))

    def test_the_cores_own_http_server(self):
        self.passes(self.built("http_tests", *HTTP_FLAGS), TESTS / "http_tests.c")

    def test_the_cores_own_http_server_as_a_platform_short_of_room_builds_it(self):
        # Its drain cap is the platform's write (DRAIN_MOST, WRITE_LIMIT).
        self.passes(self.built("http_tests", *HTTP_FLAGS, *SMALL_PLATFORM), TESTS / "http_tests.c")


@unittest.skipUnless(os.name == "posix", "a fake compiler in sh")
class BuildTests(unittest.TestCase):
    def test_a_hung_build_fails_its_test_quickly_naming_it(self):
        # As zig was seen to, two runs of the tests at once: a compiler that never ends.
        with tempfile.TemporaryDirectory() as folder:
            fake, child = Path(folder) / "cc", Path(folder) / "child"
            fake.write_text(f"#!/bin/sh\nsleep 300 &\necho $! > {child}\nsleep 300\n", encoding="utf-8")
            fake.chmod(0o755)
            started = time.monotonic()
            with mock.patch(f"{__name__}.BUILD_TIMEOUT", 1), self.assertRaises(AssertionError) as raised:
                build([str(fake)], ["-o", str(Path(folder) / "x")], "core_tests")
            self.assertLess(time.monotonic() - started, 10)   # the first try stopped, not each sanitizer's
            self.assertIn("building core_tests: still running after 1 s", str(raised.exception))
            self.assertTrue(ended_within(int(child.read_text(encoding="utf-8"))))   # what it started too

    def test_its_tries_share_one_time_limit(self):
        # Each try that fails slowly takes from the next's time: never past
        # BUILD_TIMEOUT in all, nor so tests/run.py's limit.
        with tempfile.TemporaryDirectory() as folder:
            fake, tries = Path(folder) / "cc", Path(folder) / "tries"
            fake.write_text(f"#!/bin/sh\necho try >> {tries}\nsleep 1\nexit 1\n", encoding="utf-8")
            fake.chmod(0o755)
            started = time.monotonic()
            # Three tries of 1 s each, in 2.5 s: the last stopped part way.
            with mock.patch(f"{__name__}.BUILD_TIMEOUT", 2.5), self.assertRaises(AssertionError) as raised:
                build([str(fake)], ["-o", str(Path(folder) / "x")], "core_tests")
            self.assertLess(time.monotonic() - started, 2.5 + 1.5)
            self.assertIn("building core_tests: ", str(raised.exception))
            self.assertGreaterEqual(len(tries.read_text(encoding="utf-8").split()), 2)

    def test_a_tests_builds_share_one_time_limit(self):
        # As the per-layout test builds once for each layout: the second
        # build has what the first left of the test's time.
        with tempfile.TemporaryDirectory() as folder:
            fake = Path(folder) / "cc"
            fake.write_text("#!/bin/sh\nsleep 1\n", encoding="utf-8")
            fake.chmod(0o755)
            deadline = time.monotonic() + 1.6
            self.assertEqual(build([str(fake)], [], "first", deadline).returncode, 0)
            with self.assertRaises(AssertionError) as raised:
                build([str(fake)], [], "second", deadline)
            self.assertIn("building second: ", str(raised.exception))

    def test_zigs_cache_is_the_checkouts_own(self):
        with mock.patch("shutil.which", return_value=None), \
                mock.patch("importlib.util.find_spec", return_value=object()), mock.patch.dict(os.environ):
            os.environ.pop("ZIG_GLOBAL_CACHE_DIR", None)
            self.assertEqual(compiler(), [sys.executable, "-m", "ziglang", "cc"])
            self.assertEqual(os.environ["ZIG_GLOBAL_CACHE_DIR"], str(ZIG_TESTS))
            self.assertTrue(ZIG_TESTS.is_dir())   # kept, for the next run
            os.environ["ZIG_GLOBAL_CACHE_DIR"] = "yours"
            compiler()
            self.assertEqual(os.environ["ZIG_GLOBAL_CACHE_DIR"], "yours")


class AisPairLayoutsAlikeTests(unittest.TestCase):
    """The helper's pair record layouts (layout_espidf.c) are ais_records'."""

    def test_each_layout_is_ais_records(self):
        source = (ESPIDF / "layout_espidf.c").read_text(encoding="utf-8")
        table = re.search(r"AIS_PAIR_LAYOUTS\[\] = \{(.*?)\n\};", source, re.DOTALL).group(1)
        found = {(int(version), int(size)): (int(ssid), int(password), int(room))
                 for version, size, ssid, password, room in re.findall(r"\{(\d+), (\d+), (\d+), (\d+), (\d+)\}", table)}
        expected = {key: (fields["ssid"][0], *fields["password"])
                    for key, fields in ais_records.PAIR_LAYOUTS.items()}
        self.assertEqual(found, expected)
        self.assertTrue(all(fields["ssid"][1] == 33 for fields in ais_records.PAIR_LAYOUTS.values()))
        self.assertEqual(int(defines(ESPIDF / "layout_espidf.h")["AIS_PAIR_MOST"]),
                         max(size for _, size in ais_records.PAIR_LAYOUTS))


def defines(path: Path) -> dict[str, str]:
    return dict(re.findall(r"^#define (\w+) (.+?)\s*(?:/\*.*)?$", path.read_text(encoding="utf-8"), re.MULTILINE))


class BekenLayoutAlikeTests(unittest.TestCase):
    """The BK7238 helper's layout (layout_libretiny.h) is the Beken tools'
    4 MB table and what its build declares, and its record the size the
    computer's is."""

    def setUp(self):
        self.found = defines(LIBRETINY / "src/layout_libretiny.h")
        self.table = {name: (start, length) for name, start, length in layouts.BEKEN_4M.partitions}

    def value(self, name: str) -> int:
        return int(self.found[name], 16)

    def test_the_slot_is_the_tables_and_the_uf2s(self):
        start, length = self.table["ota"]
        self.assertEqual((self.value("DOWNLOAD_AT"), self.value("DOWNLOAD_END")), (start, start + length))
        self.assertEqual((uf2.DOWNLOAD_OFFSET, uf2.DOWNLOAD_SIZE), (start, length))

    def test_the_app_ends_where_the_slot_begins(self):
        self.assertEqual(self.value("APP_AT"), self.table["Application"][0])
        self.assertEqual(self.value("APP_END"), self.value("DOWNLOAD_AT"))
        self.assertEqual(self.value("BOOTLOADER_END"), self.value("APP_AT"))

    def test_the_fal_tables_striped_device_is_the_beken_tools(self):
        self.assertEqual(self.found["FAL_STRIPED_DEVICE"], f'"{fal.STRIPED_DEVICE}"')

    def test_the_slot_ends_where_the_devices_own_begins(self):
        self.assertEqual(self.value("DOWNLOAD_END"), self.table["RF Firmware"][0])
        self.assertEqual(self.value("DOWNLOAD_END"), records.BEKEN_REGION[0])

    def test_the_record_is_the_slots_last_sectors(self):
        # RUN_RECORD_SIZE is run_record.SIZE (tests/autoflash/test_helper_protocol.py).
        self.assertEqual(self.found["RECORD_AT"], "(DOWNLOAD_END - RUN_RECORD_SIZE)")

    def test_the_build_declares_the_same_layout(self):
        ini = (LIBRETINY / "platformio.ini").read_text(encoding="utf-8")
        flash = {name: (int(at, 16), int(length, 16)) for name, at, length in
                 re.findall(r"^board_flash\.(\w+) = 0x([0-9A-Fa-f]+)\+0x([0-9A-Fa-f]+)$", ini, re.MULTILINE)}
        self.assertEqual(flash["app"], (self.value("APP_AT"), self.value("APP_END") - self.value("APP_AT")))
        self.assertEqual(flash["download"],
                         (self.value("DOWNLOAD_AT"), self.value("DOWNLOAD_END") - self.value("DOWNLOAD_AT")))
        self.assertEqual(max(at + length for at, length in flash.values()), layouts.BEKEN_4M.flash_size)


# Whether each chip's helper reads protected management frames required
# (MFPR) from an access point's RSN element as it scans (plat_wifi_scan's
# contract, firmware/helper/core/helper_platform.h). ESP-IDF's and LibreTiny's
# scan results have no MFPR (docs/beken-research.md says why the SDK's own
# cannot stand in on the BK7238); the ESP8266's reads every beacon.
READS_MFPR = {"esp32": False, "esp32c3": False, "bk7238": False, "esp8266": True}
# Where each chip's helper build sets its defines.
BUILDS = {"esp32": ("espidf/CMakeLists.txt", "espidf/main/CMakeLists.txt", "espidf/platformio.ini"),
          "esp32c3": ("espidf/CMakeLists.txt", "espidf/main/CMakeLists.txt", "espidf/platformio.ini"),
          "bk7238": ("libretiny/platformio.ini",),
          "esp8266": ("esp8266/main/component.mk", "esp8266/Makefile")}


class SecurityContractTests(unittest.TestCase):
    """A helper that cannot read MFPR says a network requiring protected
    management frames is wpa2 or wpa2/wpa3: so the run goes on, which is
    right only where the helper and every final on the chip join one."""

    def test_every_chip_the_table_names_says_whether_its_helper_reads_mfpr(self):
        self.assertEqual({chip for _, chip in wifi_security.JOINS}, set(READS_MFPR))
        self.assertEqual(set(BUILDS), set(READS_MFPR))

    def test_a_helper_that_cannot_read_mfpr_and_every_final_on_its_chip_join_such_a_network(self):
        for chip, reads in READS_MFPR.items():
            if reads:
                continue
            with self.subTest(chip=chip):
                build = "\n".join((ROOT / "firmware/helper" / path).read_text(encoding="utf-8")
                                  for path in BUILDS[chip])
                self.assertNotRegex(build, r"HELPER_JOINS_PMF\W*0")
                finals = [key for key, entry in wifi_security.JOINS.items() if key[1] == chip]
                self.assertTrue(finals)
                self.assertEqual([key for key in finals if wifi_security.JOINS[key].pmf_required is not True], [])

    def test_the_build_that_joins_no_such_network_is_one_whose_helper_reads_mfpr(self):
        for chip, files in BUILDS.items():
            build = "\n".join((ROOT / "firmware/helper" / path).read_text(encoding="utf-8") for path in files)
            if re.search(r"HELPER_JOINS_PMF=0", build):
                with self.subTest(chip=chip):
                    self.assertTrue(READS_MFPR[chip])


class SourceTests(unittest.TestCase):
    """The helper's source says what it is built of."""

    def test_every_c_file_its_comments_name_is_there(self):
        named = {}
        for path in (ROOT / "firmware/helper").rglob("*"):
            if path.suffix in (".c", ".cpp", ".h"):
                for name in re.findall(r"\b([a-z0-9_]+\.c(?:pp)?)\b", path.read_text(encoding="utf-8")):
                    named.setdefault(name, path.name)
        built = {path.name for path in ROOT.glob("firmware/helper/**/*.c*")} | {path.name for path in TESTS.glob("*.c")}
        self.assertEqual({name: where for name, where in named.items() if name not in built}, {})

    def test_the_esp_idf_build_sets_nothing_of_a_server_it_does_not_link(self):
        # The core's own server (helper_http_sockets.c) replaced esp_http_server.
        cmake = (ESPIDF / "CMakeLists.txt").read_text(encoding="utf-8")
        self.assertNotIn("esp_http_server", cmake)
        self.assertNotRegex((ESPIDF.parent / "sdkconfig.defaults").read_text(encoding="utf-8"), r"(?m)^CONFIG_HTTPD_")

    def test_each_familys_station_joins_the_strongest_access_point(self):
        # ESP-IDF's and the ESP8266 SDK's default fast scan joins the first
        # access point of the name it hears; LibreTiny's, given no channel or
        # BSSID, leaves the choice to the SDK's supplicant, which ranks them
        # by signal.
        for layer, station in (("espidf/main/platform_espidf.c", "s_station"),
                               ("esp8266/main/platform_esp8266.c", "s_config")):
            with self.subTest(layer):
                source = (ROOT / "firmware/helper" / layer).read_text(encoding="utf-8")
                self.assertIn(f"{station}.sta.scan_method = WIFI_ALL_CHANNEL_SCAN;", source)
                self.assertIn(f"{station}.sta.sort_method = WIFI_CONNECT_AP_BY_SIGNAL;", source)
        libretiny = (LIBRETINY / "src/platform_libretiny.cpp").read_text(encoding="utf-8")
        self.assertRegex(libretiny, r"WiFi\.begin\(ssid, password\[0\] != 0 \? password : NULL\);")


if __name__ == "__main__":
    unittest.main()
