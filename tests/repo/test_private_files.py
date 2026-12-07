"""The guard that keeps the leak scan's tests out of this computer's own
private files (tests/repo/private_files.py), here kept to a made-up one."""

import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.repo import private_files
from tests.repo.private_files import Guarded


class GuardTests(unittest.TestCase):
    def test_an_open_by_any_path_that_leads_there_fails_the_test(self):
        with tempfile.TemporaryDirectory() as tmp:
            top = Path(tmp).resolve()
            checkout = top / "checkout"
            checkout.mkdir()
            (checkout / ".env").write_text("MADE_UP=1\n", encoding="utf-8")
            (top / "link").symlink_to(checkout)

            class Probe(Guarded):
                def test_absolute(self):
                    (checkout / ".env").read_text(encoding="utf-8")

                def test_through_a_link(self):
                    (top / "link" / ".env").read_text(encoding="utf-8")

                def test_relative(self):
                    self.addCleanup(os.chdir, os.getcwd())
                    os.chdir(checkout)
                    Path(".env").read_text(encoding="utf-8")

                def test_listed(self):
                    os.listdir(top / "link")   # the checkout it is in: not private

                def test_elsewhere(self):
                    (top / "elsewhere").write_text("", encoding="utf-8")

                def test_one_of_that_name_removed_elsewhere(self):
                    # shutil.rmtree opens each folder by its name, from its parent's dir_fd.
                    self.addCleanup(os.chdir, os.getcwd())
                    os.chdir(checkout)
                    (top / "other" / ".env").mkdir(parents=True)
                    shutil.rmtree(top / "other")

            result = unittest.TestResult()
            with mock.patch.object(private_files, "PRIVATE", (os.path.realpath(checkout / ".env"),)):
                unittest.defaultTestLoader.loadTestsFromTestCase(Probe).run(result)
        self.assertEqual(result.errors, [])
        self.assertEqual(sorted(test._testMethodName for test, _ in result.failures),
                         ["test_absolute", "test_relative", "test_through_a_link"])


if __name__ == "__main__":
    unittest.main()
