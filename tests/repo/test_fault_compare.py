"""Two fault-suite result sets compared scenario by scenario, as a parity gate
does (tools/repo/fault_compare.py)."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from tools.repo import fault_compare


def results(folder: Path, *rows: dict, extra: str = "") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "results.jsonl"
    path.write_text("".join(json.dumps(row) + "\n" for row in rows) + extra, encoding="utf-8")
    return path


def row(sid: str, verdict: str, minute: int = 0, **more) -> dict:
    return {"id": sid, "verdict": verdict, "at": f"2026-11-28T10:{minute:02}:00", **more}


class CompareTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def run_main(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = fault_compare.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def line_of(self, output: str, sid: str) -> str:
        return next(line for line in output.splitlines() if line.startswith(sid + " "))

    def test_the_same_verdicts_pass_the_gate(self):
        a = results(self.root / "a", row("s>o:B2:none", "PASS", engine="python"), row("s>o:B4:cut-1", "FAIL-EXIT"))
        b = results(self.root / "b", row("s>o:B2:none", "PASS", engine="bekensim"), row("s>o:B4:cut-1", "FAIL-EXIT"))
        code, out, _ = self.run_main(str(a), str(b))
        self.assertEqual(code, 0, out)
        self.assertRegex(self.line_of(out, "s>o:B2:none"), r"PASS +PASS +same$")
        self.assertIn("2 scenarios: 2 same", out)
        self.assertIn("engine python", out)
        self.assertIn("engine bekensim", out)

    def test_a_better_verdict_passes_and_is_named(self):
        a = results(self.root / "a", row("x", "FAIL-EXIT"), row("y", "FAIL-UNEXPECTED"))
        b = results(self.root / "b", row("x", "PASS"), row("y", "FAIL-SCREEN"))
        code, out, _ = self.run_main(str(a), str(b))
        self.assertEqual(code, 0, out)
        self.assertRegex(self.line_of(out, "x"), r"FAIL-EXIT +PASS +better")
        self.assertRegex(self.line_of(out, "y"), r"FAIL-UNEXPECTED +FAIL-SCREEN +better")

    def test_a_worse_verdict_blocks(self):
        a = results(self.root / "a", row("x", "PASS"), row("y", "FAIL-EXIT"), row("z", "FAIL-SCREEN"))
        b = results(self.root / "b", row("x", "FAIL-CHECKS"), row("y", "BRICK"), row("z", "FAIL-EXIT"))
        code, out, _ = self.run_main(str(a), str(b))
        self.assertEqual(code, 1)
        self.assertRegex(self.line_of(out, "x"), r"PASS +FAIL-CHECKS +worse")
        self.assertRegex(self.line_of(out, "y"), r"FAIL-EXIT +BRICK +worse")
        # Another failure of the same rank is not the same verdict.
        self.assertRegex(self.line_of(out, "z"), r"FAIL-SCREEN +FAIL-EXIT +differs")
        self.assertIn("blocked: 3", out)

    def test_a_brick_or_unexpected_failure_on_b_blocks_whatever_a_shows(self):
        a = results(self.root / "a", row("x", "NOT-REACHED"), row("y", "BRICK"), row("z", "FAIL-UNEXPECTED"),
                    row("w", "HARNESS-ERROR"), row("v", "BRICK"))
        b = results(self.root / "b", row("x", "BRICK"), row("y", "BRICK"), row("z", "FAIL-UNEXPECTED"),
                    row("w", "FAIL-UNEXPECTED"), row("v", "FAIL-UNEXPECTED"))
        code, out, _ = self.run_main(str(a), str(b))
        self.assertEqual(code, 1, out)
        # A new brick where A never got that far is no improvement.
        self.assertRegex(self.line_of(out, "x"), r"NOT-REACHED +BRICK +not comparable")
        # One A had too is still a brick: never acceptable in a parity gate.
        self.assertRegex(self.line_of(out, "y"), r"BRICK +BRICK +same, blocks: BRICK on B")
        self.assertRegex(self.line_of(out, "z"), r"FAIL-UNEXPECTED +FAIL-UNEXPECTED +same, blocks: FAIL-UNEXPECTED on B")
        self.assertRegex(self.line_of(out, "w"), r"HARNESS-ERROR +FAIL-UNEXPECTED +not comparable")
        self.assertRegex(self.line_of(out, "v"), r"BRICK +FAIL-UNEXPECTED +better, blocks: FAIL-UNEXPECTED on B")
        self.assertIn("blocked: 5", out)

    def test_a_brick_on_b_does_not_block_once_explained(self):
        a = results(self.root / "a", row("y", "BRICK"))
        b = results(self.root / "b", row("y", "BRICK"))
        explained = self.root / "explained.txt"
        explained.write_text("y  the cut lands in the bootloader on both engines\n", encoding="utf-8")
        code, out, err = self.run_main(str(a), str(b), "--explained", str(explained))
        self.assertEqual(code, 0, out)
        self.assertIn("same, blocks: BRICK on B, explained: the cut lands", self.line_of(out, "y"))
        self.assertNotIn("does not differ", err)

    def test_a_scenario_that_tested_nothing_on_either_side_is_not_comparable_and_blocks(self):
        a = results(self.root / "a", row("x", "NOT-FIRED"), row("y", "FAIL-EXIT"), row("z", "NOT-READY"),
                    row("w", "PASS"))
        b = results(self.root / "b", row("x", "FAIL-SCREEN"), row("y", "NOT-REACHED"), row("z", "NOT-READY"),
                    row("w", "ERROR"))
        code, out, _ = self.run_main(str(a), str(b))
        self.assertEqual(code, 1, out)
        # A fault that fires now, where it never did, has nothing on A to compare with.
        self.assertRegex(self.line_of(out, "x"), r"NOT-FIRED +FAIL-SCREEN +not comparable$")
        # A fault no longer brought hides whatever it would find.
        self.assertRegex(self.line_of(out, "y"), r"FAIL-EXIT +NOT-REACHED +not comparable$")
        self.assertRegex(self.line_of(out, "z"), r"NOT-READY +NOT-READY +not comparable$")
        self.assertRegex(self.line_of(out, "w"), r"PASS +ERROR +not comparable$")
        self.assertIn("4 scenarios: 4 not comparable", out)
        self.assertIn("blocked: 4", out)

    def test_a_scenario_on_one_side_only_blocks(self):
        a = results(self.root / "a", row("x", "PASS"), row("y", "PASS"))
        b = results(self.root / "b", row("x", "PASS"), row("z", "PASS"))
        code, out, _ = self.run_main(str(a), str(b))
        self.assertEqual(code, 1)
        self.assertRegex(self.line_of(out, "y"), r"PASS +- +only on A")
        self.assertRegex(self.line_of(out, "z"), r"- +PASS +only on B")

    def test_an_explained_difference_prints_its_reason_and_does_not_block(self):
        a = results(self.root / "a", row("x", "PASS"), row("y", "PASS"), row("w", "PASS"))
        b = results(self.root / "b", row("x", "NOT-FIRED"), row("w", "PASS"))
        explained = self.root / "explained.txt"
        explained.write_text("# accepted differences\n\nx  bekensim's timer never fires there\n"
                             "y\tnot in the bekensim list yet\nw  stale: no longer differs\n", encoding="utf-8")
        code, out, err = self.run_main(str(a), str(b), "--explained", str(explained))
        self.assertEqual(code, 0, out)
        self.assertIn("not comparable, explained: bekensim's timer never fires there", self.line_of(out, "x"))
        self.assertIn("only on A, explained: not in the bekensim list yet", self.line_of(out, "y"))
        self.assertIn("w", err)   # an explanation for nothing that differs is said, so it is taken out
        self.assertIn("2 explained", out)

    def test_unexpected_failures_and_bricks_are_flagged_on_either_side(self):
        a = results(self.root / "a", row("x", "FAIL-UNEXPECTED"), row("y", "PASS"), row("z", "EXPECTED-BRICK"))
        b = results(self.root / "b", row("x", "FAIL-UNEXPECTED"), row("y", "BRICK"), row("z", "EXPECTED-BRICK"))
        code, out, _ = self.run_main(str(a), str(b))
        self.assertEqual(code, 1)
        self.assertIn("! FAIL-UNEXPECTED on A and B", self.line_of(out, "x"))
        self.assertIn("! bricked on B", self.line_of(out, "y"))
        self.assertIn("! bricked on A and B", self.line_of(out, "z"))

    def test_each_side_takes_a_scenarios_latest_row_and_says_where_it_varied(self):
        a = results(self.root / "a", row("x", "FAIL", 0), row("x", "PASS", 10))
        b = results(self.root / "b", row("x", "PASS", 5))
        code, out, _ = self.run_main(str(a), str(b))
        self.assertEqual(code, 0, out)
        self.assertRegex(self.line_of(out, "x"), r"PASS +PASS +same +varied on A: FAIL, PASS")

    def test_a_folder_of_machines_results_is_one_side(self):
        results(self.root / "a" / "vm1" / "suite", row("x", "PASS"))
        results(self.root / "a" / "vm2" / "suite", row("y", "PASS"))
        b = results(self.root / "b", row("x", "PASS"), row("y", "PASS"))
        code, out, _ = self.run_main(str(self.root / "a"), str(b.parent))
        self.assertEqual(code, 0, out)
        self.assertIn("2 scenarios: 2 same", out)

    def test_the_scenarios_that_differ_are_written_to_run_again(self):
        a = results(self.root / "a", row("one", "PASS"), row("two", "PASS"), row("three", "FAIL"), row("four", "PASS"))
        b = results(self.root / "b", row("one", "PASS"), row("two", "FAIL-EXIT"), row("three", "PASS"), row("five", "PASS"))
        again = self.root / "again.txt"
        code, _, _ = self.run_main(str(a), str(b), "--rerun", str(again))
        self.assertEqual(code, 1)
        self.assertEqual(again.read_text(encoding="utf-8").split(), ["five", "four", "three", "two"])

    def test_a_file_for_the_scenarios_that_differ_that_cannot_be_written_is_refused(self):
        a = results(self.root / "a", row("one", "PASS"))
        b = results(self.root / "b", row("one", "FAIL"))
        code, out, err = self.run_main(str(a), str(b), "--rerun", str(self.root / "no-such-folder" / "again.txt"))
        self.assertEqual(code, 2)
        self.assertIn("fault_compare:", err)
        self.assertEqual(out, "")

    def test_malformed_input_is_refused_or_said(self):
        b = results(self.root / "b", row("x", "PASS"))
        code, _, err = self.run_main(str(self.root / "missing"), str(b))
        self.assertEqual(code, 2)
        self.assertIn("no results", err)
        empty = results(self.root / "empty", extra="not json\n")
        code, _, err = self.run_main(str(empty), str(b))
        self.assertEqual(code, 2)
        self.assertIn("no rows", err)
        # A line cut short is passed over, and said; the rows around it count.
        cut = results(self.root / "cut", row("x", "PASS"), extra='{"id": "y", "verd')
        code, out, err = self.run_main(str(cut), str(b))
        self.assertEqual(code, 0, out)
        self.assertIn("1 line that is no row passed over", err)
        explained = self.root / "explained.txt"
        explained.write_text("x\n", encoding="utf-8")
        code, _, err = self.run_main(str(b), str(b), "--explained", str(explained))
        self.assertEqual(code, 2)
        self.assertIn("needs a reason", err)

    def test_both_sides_on_one_engine_is_said(self):
        a = results(self.root / "a", row("x", "PASS", engine="python", image="aaaa1111"))
        b = results(self.root / "b", row("x", "PASS", engine="python", image="aaaa1111"))
        code, _, err = self.run_main(str(a), str(b))
        self.assertEqual(code, 0)
        self.assertIn("both sides ran on engine python", err)


if __name__ == "__main__":
    unittest.main()
