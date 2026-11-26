"""The helper's core (archive/bridge/core/), compiled on this computer against
a made-up device and the ESP-IDF layout rules it is built with, and its C
tests run (tests/repo/helper_core/core_tests.c): its refusals, its write and
erase rules, its hash checks, form decoding, the Wi-Fi sector as
helper_protocol.wifi_sector makes it, and the station watched.

Built once for each place an Espressif chip's bootloader may be, by the C
compiler found (`cc`, `gcc` or `clang`), with the sanitizers where they
build. Skipped where there is none, but not on GitHub's runners, which have
one: there a missing compiler fails."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tools.espressif import chips
from tools.autoflash import helper_protocol

ROOT = Path(__file__).resolve().parents[2]
TESTS = ROOT / "tests/repo/helper_core"
CORE = ROOT / "archive/bridge/core"
ESPIDF = ROOT / "archive/bridge/espidf/main"
SOURCES = [TESTS / "core_tests.c", TESTS / "fake_platform.c", TESTS / "sha256.c", ESPIDF / "layout_espidf.c"]
FLAGS = ["-std=c99", "-D_DEFAULT_SOURCE", "-Wall", "-Wextra", "-Werror", "-pthread", "-g",
         *(f"-I{folder}" for folder in (TESTS, CORE, ESPIDF))]
SANITIZERS = ["-fsanitize=address,undefined", "-fno-omit-frame-pointer", "-fno-sanitize-recover=all"]
# The Wi-Fi sectors the tests read, as a move sends them: (file, name, password).
SECTORS = (("wifi-home.bin", "Home-2G", "a made-up password"), ("wifi-open.bin", "Cafe", ""),
           ("wifi-full.bin", "abcdefghijklmnopqrstuvwxyz012345", "0123456789" * 6 + "0123"))


def compiler() -> str | None:
    return next((found for name in ("cc", "gcc", "clang") if (found := shutil.which(name))), None)


class HelperCoreTests(unittest.TestCase):
    def setUp(self):
        self.cc = compiler()
        if self.cc is None:
            if os.environ.get("GITHUB_ACTIONS"):
                self.fail("no C compiler on a runner, which has one")
            self.skipTest("no C compiler here (cc, gcc or clang)")
        work = tempfile.TemporaryDirectory(prefix="helper-core-")
        self.addCleanup(work.cleanup)
        self.work = Path(work.name)
        for name, ssid, password in SECTORS:
            (self.work / name).write_bytes(helper_protocol.wifi_sector(ssid, password))

    def built(self, bootloader_at: int) -> Path:
        program = self.work / f"core_tests-{bootloader_at:x}"
        command = [self.cc, *FLAGS, f"-DCONFIG_BOOTLOADER_OFFSET_IN_FLASH={bootloader_at:#x}",
                   *map(str, SOURCES), "-o", str(program)]
        done = subprocess.run([*command[:1], *SANITIZERS, *command[1:]], capture_output=True, text=True)
        if done.returncode != 0:   # no sanitizers here: built without them
            done = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return program

    def test_the_core_on_each_chips_layout(self):
        for bootloader_at in sorted({chip.bootloader_at for chip in chips.ALL}):
            with self.subTest(bootloader_at=f"{bootloader_at:#x}"):
                done = subprocess.run([str(self.built(bootloader_at)), str(self.work)], capture_output=True,
                                      text=True, timeout=120)
                failed = [line for line in done.stdout.splitlines() if line.startswith("not ok")]
                self.assertEqual(failed, [], done.stderr[-2000:])
                self.assertEqual(done.returncode, 0, done.stdout[-2000:] + done.stderr[-2000:])
                summary = re.search(r"^(\d+) tests, 0 failed$", done.stdout, re.MULTILINE)
                self.assertIsNotNone(summary, done.stdout[-500:])
                # Every test the program has ran and passed.
                listed = len(re.findall(r"^    TEST\(", (TESTS / "core_tests.c").read_text(encoding="utf-8"),
                                        re.MULTILINE))
                self.assertEqual(int(summary.group(1)), listed)
                self.assertEqual(len(re.findall(r"^ok ", done.stdout, re.MULTILINE)), listed)


if __name__ == "__main__":
    unittest.main()
