"""Where a pinned program is installed, as the wrappers in tools/repo/bin find
it (tools/repo/pinned/program.sh, in sh) and as the installers put it
(release.binary_path, in Python): the same path for each system."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.repo.test_find_python import script
from tools.repo.pinned import beadwork, jq

ROOT = Path(__file__).resolve().parents[2]
PROGRAM_SH = ROOT / "tools" / "repo" / "pinned" / "program.sh"
SYSTEMS = ("Linux", "Darwin", "Windows")


@unittest.skipUnless(shutil.which("sh"), "needs sh")
class InstalledProgramTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.main = Path(tmp.name).resolve() / "main"
        self.main.mkdir()

    def found(self, folder, name):
        done = subprocess.run([shutil.which("sh"), "-c", '. "$1" && installed_program "$2" "$3" "$4"', "wrapper",
                               str(PROGRAM_SH), str(self.main), folder, name], capture_output=True, text=True,
                              timeout=30, env={"PATH": os.environ["PATH"]})
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        return Path(done.stdout.rstrip("\n"))

    def test_it_is_where_it_is_with_or_without_exe(self):
        folder = self.main / ".venv" / "jq"
        # Not installed: where it would be, not there.
        self.assertEqual(self.found("jq", "jq"), folder / "jq")
        for name in ("jq.exe", "jq"):
            with self.subTest(installed=name):
                script(folder / name, "")
                self.assertEqual(self.found("jq", "jq"), folder / name)
                (folder / name).unlink()
        # Both: the one without, as it is on Linux and macOS.
        script(folder / "jq.exe", "")
        script(folder / "jq", "")
        self.assertEqual(self.found("jq", "jq"), folder / "jq")

    def test_it_is_where_the_installer_puts_it_on_each_system(self):
        subprocess.run(["git", "init", "-q", str(self.main)], check=True, capture_output=True)
        for program in (beadwork, jq):
            for system in SYSTEMS:
                with self.subTest(program=program.TOOL.name, system=system):
                    installed = program.binary_path(system, self.main)
                    # With .exe where it is Windows' program, as the wrappers expect.
                    self.assertEqual(installed.suffix, ".exe" if system == "Windows" else "")
                    script(installed, "")
                    try:
                        self.assertEqual(self.found(program.TOOL.folder, program.TOOL.program), installed)
                    finally:
                        installed.unlink()


if __name__ == "__main__":
    unittest.main()
