"""What a bw release lets the repository drop (tools/repo/beadwork_simplifications.py),
said on the beadwork-update workflow's pull request: from programs and checkouts made
here."""

import io
import shutil
import tempfile
import unittest
from unittest import mock
from contextlib import redirect_stdout
from pathlib import Path

from tools.repo import beadwork_simplifications as simplifications

ROOT = Path(__file__).resolve().parents[2]
VERIFY, NO_CHECK = simplifications.SIMPLIFICATIONS


def program(*names: str) -> bytes:
    """A stand-in for bw's program: its setting names among other bytes."""
    return b"\x7fELF\x00beadwork.remote\x00BW_DEBUG\x00" + b"\x00".join(name.encode() for name in names)


class PendingTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        for path in {path for each in simplifications.SIMPLIFICATIONS for path in each.used_in}:
            (self.root / path).parent.mkdir(parents=True, exist_ok=True)
            (self.root / path).write_text("#!/bin/sh\n", encoding="utf-8")

    def pending(self, bw: bytes) -> list:
        return simplifications.pending(bw, self.root)

    def test_a_bw_without_them_lets_nothing_go(self):
        self.assertEqual(self.pending(program()), [])

    def test_each_is_said_once_bw_has_its_setting(self):
        self.assertEqual(self.pending(program(VERIFY.name)), [VERIFY])
        self.assertEqual(self.pending(program(NO_CHECK.name)), [NO_CHECK])
        self.assertEqual(self.pending(program(VERIFY.name, NO_CHECK.name)), [VERIFY, NO_CHECK])

    def test_one_the_repository_uses_is_not_said_again(self):
        for each in simplifications.SIMPLIFICATIONS:
            for path in each.used_in:
                with self.subTest(each.name, path=path):
                    (self.root / path).write_text(f"#!/bin/sh\n# {each.name}\n", encoding="utf-8")
                    others = [other for other in simplifications.SIMPLIFICATIONS if other is not each]
                    self.assertEqual(self.pending(program(VERIFY.name, NO_CHECK.name)), others)
                    (self.root / path).write_text("#!/bin/sh\n", encoding="utf-8")

    def test_a_file_that_is_not_there_does_not_hide_one(self):
        for path in VERIFY.used_in:
            (self.root / path).unlink()
        self.assertEqual(self.pending(program(VERIFY.name)), [VERIFY])


class RepositoryTests(unittest.TestCase):
    def test_the_files_each_is_looked_for_in_are_the_repositorys(self):
        for each in simplifications.SIMPLIFICATIONS:
            for path in each.used_in:
                with self.subTest(path):
                    self.assertTrue((ROOT / path).is_file())

    def test_the_bw_update_workflow_says_them_on_its_pull_request(self):
        workflow = (ROOT / ".github/workflows/beadwork-update.yml").read_text(encoding="utf-8")
        self.assertIn("python3 tools/repo/install_beadwork.py", workflow)
        self.assertIn("python3 tools/repo/beadwork_simplifications.py .venv/beadwork/bw", workflow)


class MainTests(unittest.TestCase):
    def run_main(self, bw: bytes) -> tuple[int, str]:
        with tempfile.NamedTemporaryFile() as file:
            file.write(bw)
            file.flush()
            out = io.StringIO()
            with redirect_stdout(out):
                code = simplifications.main([file.name])
        return code, out.getvalue()

    def test_each_is_a_checklist_line_linking_its_pull_request(self):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)
        with mock.patch.object(simplifications, "ROOT", root):
            code, said = self.run_main(program(VERIFY.name, NO_CHECK.name))
        self.assertEqual(code, 0)
        lines = said.splitlines()
        self.assertEqual(len(lines), 2)
        for line, number in zip(lines, ("153", "154")):
            self.assertTrue(line.startswith("- [ ] "))
            self.assertIn(f"https://github.com/jallum/beadwork/pull/{number}", line)

    def test_a_bw_without_them_says_nothing(self):
        self.assertEqual(self.run_main(program()), (0, ""))

    def test_no_program_named_is_refused(self):
        with redirect_stdout(io.StringIO()), mock.patch("sys.stderr", io.StringIO()):
            self.assertEqual(simplifications.main([]), 2)


if __name__ == "__main__":
    unittest.main()
