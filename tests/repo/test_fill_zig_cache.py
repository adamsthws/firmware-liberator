"""tests/fill_zig_cache.py: zig's first build in a new tree, made before any test's clock."""

import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tests import fill_zig_cache
from tests.repo import test_helper_core as core
from tests.subprocesses import ended_within

ZIG = [sys.executable, "-m", "ziglang", "cc"]


class FillTests(unittest.TestCase):
    def test_nothing_is_built_where_zig_is_not_the_compiler(self):
        for cc in (None, ["/usr/bin/cc"]):
            with self.subTest(cc=cc), mock.patch.object(core, "compiler", return_value=cc), \
                    mock.patch.object(core, "build") as build:
                self.assertEqual(fill_zig_cache.fill(), "no zig cache needed")
                build.assert_not_called()

    def test_a_program_is_built_as_its_test_builds_it_but_given_longer(self):
        done = subprocess.CompletedProcess([], 0)
        with mock.patch.object(core, "compiler", return_value=ZIG), \
                mock.patch.object(core, "build", return_value=done) as build:
            self.assertIn("zig's cache filled", fill_zig_cache.fill())
        cc, command, name, deadline = build.call_args.args
        self.assertEqual((cc, name), (ZIG, "core_tests"))
        self.assertEqual(command, core.build_command(name, Path(command[-1])))
        self.assertGreater(deadline - time.monotonic(), 2 * core.BUILD_TIMEOUT)

    def test_a_build_that_fails_is_said(self):
        with mock.patch.object(core, "compiler", return_value=ZIG), \
                mock.patch.object(core, "build", return_value=subprocess.CompletedProcess([], 1)):
            self.assertEqual(fill_zig_cache.fill(), "zig's cache not filled: core_tests does not build")

    @unittest.skipIf(sys.platform == "win32", "a fake compiler in sh")
    def test_a_hung_build_is_stopped_whole_and_said(self):
        with tempfile.TemporaryDirectory() as folder:
            fake, child = Path(folder) / "cc", Path(folder) / "child"
            fake.write_text(f"#!/bin/sh\nsleep 300 &\necho $! > {child}\nsleep 300\n", encoding="utf-8")
            fake.chmod(0o755)
            with mock.patch.object(core, "compiler", return_value=[str(fake), "ziglang"]), \
                    mock.patch.object(fill_zig_cache, "FILL_TIMEOUT", 1.0):
                self.assertEqual(fill_zig_cache.fill(), "zig's cache not filled: building core_tests: "
                                                        "still running after 1 s, stopped with everything it started")
            self.assertTrue(ended_within(int(child.read_text(encoding="utf-8"))))


if __name__ == "__main__":
    unittest.main()
