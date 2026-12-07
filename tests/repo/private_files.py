"""A guard for the tests that run the leak scan: that none opens this
computer's own private files, those the scan reads its own values from
(tools/repo/leak_scan.py own_values) - .env, tools/repo/.env.infra,
tools/repo/leak-scan.local and captures/, in each checkout it reads them in
- and the emulator suites' credentials in your home
(tools/repo/emulator_stats.py CREDENTIALS).

A test of the scan points it at a folder of its own (`own_files_in`); a test
case that is a `Guarded` fails where it opened one of the real ones in its
own process (open, os.scandir, os.listdir), by whatever path - relative,
through a link - and whether or not it was there to read, saying which. Not
watched: os.open by a relative path, and what a test runs in another
process."""

from __future__ import annotations

import contextlib
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

from tools.repo import emulator_stats, leak_scan

# As the scan would read them, before any test points it elsewhere.
PRIVATE = tuple(os.path.realpath(checkout / file) for checkout in leak_scan.CHECKOUTS
                for file in (leak_scan.ENV_FILE, leak_scan.INFRA_FILE, leak_scan.LOCAL_FILE, leak_scan.CAPTURES)
                ) + (os.path.realpath(emulator_stats.CREDENTIALS),)
# What each Guarded test running opened of them, innermost last.
OPENED: list[list[str]] = []


def noted(event: str, args: tuple) -> None:
    if OPENED and event in ("open", "os.scandir", "os.listdir") and args and \
            isinstance(args[0], (str, bytes, os.PathLike)):
        # Where it leads, a relative path from the current folder; but not
        # os.open's (its "open" has no mode), which may be from its dir_fd's,
        # as shutil.rmtree's are.
        path = os.fsdecode(args[0])
        if event == "open" and args[1] is None and not os.path.isabs(path):
            return
        path = os.path.realpath(path)
        if any(path == private or path.startswith(private + os.sep) for private in PRIVATE):
            OPENED[-1].append(path)


sys.addaudithook(noted)   # once, when first imported: a hook cannot be taken off


@contextlib.contextmanager
def own_files_in(root: Path):
    """The scan's own values read from ROOT alone, laid out as a checkout
    (.env, tools/repo/.env.infra, tools/repo/leak-scan.local, captures/),
    and the emulator suites' credentials from ROOT/emulator.env."""
    with mock.patch.object(leak_scan, "CHECKOUTS", [root]), \
            mock.patch.object(emulator_stats, "CREDENTIALS", root / "emulator.env"):
        yield


class Guarded(unittest.TestCase):
    """Fails a test that opened this computer's own private files."""

    def setUp(self):
        super().setUp()
        opened: list[str] = []
        OPENED.append(opened)
        self.addCleanup(self.none_opened, opened)

    def none_opened(self, opened: list[str]) -> None:
        OPENED.remove(opened)
        self.assertEqual(opened, [], "the test opened this computer's own private files: "
                                     "point the scan at a folder of its own (own_files_in)")
