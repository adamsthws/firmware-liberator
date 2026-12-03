#!/usr/bin/env python3
"""Two runs of a fault suite compared scenario by scenario: a parity gate's
table, for a change that should move no verdict, such as an emulator moving
to another engine (docs/emulator.md#the-parity-gate-beken). Any chip
family, any engine: it reads only the results the suites write.

    tools/repo/fault_compare.py A B [--explained FILE]

A and B: each a results.jsonl, or a folder holding one, or a folder of
machines' copies (captures/emulation/kept/, say) whose results.jsonl files,
however deep, are one side together. Each scenario's newest row on a side is
its verdict there (fault_verdicts.rows, scenario_times.when).

Each scenario is printed with its verdict on A and on B and a judgement:
only on A or only on B; not comparable, where either side tested nothing
(fault_verdicts.TESTED_NOTHING: its fault never brought, the suite's own
error, or its emulator killed for its memory cap); otherwise by
fault_verdicts.VERDICT_ORDER, same, better or worse, or differs, another
verdict of the same rank (FAIL-SCREEN for FAIL-EXIT). A
FAIL-UNEXPECTED or a BRICK on B (fault_verdicts.NEVER_ACCEPTED) blocks
whatever A shows, and says so ("same, blocks: BRICK on B"). Beside it,
flagged with !, a FAIL-UNEXPECTED or a bricked device on either side, and
where a side's rows for it varied (a re-run). FILE names the scenarios
accepted: one a line, the scenario id then its reason ("#" starts a
comment). Those print with their reason and do not block.

--rerun FILE writes the ids of every scenario that is not the same on both
sides (better ones too), one a line, for `fault_suite.py batch FILE` on B's
checkout with its results in a folder of its own: a difference confirmed
twice is a verdict, one that flips was the run's. Compare that folder with A
again.

Exit status: 0 when nothing blocks - worse, differs, not comparable, on one
side only, or never accepted on B - unless explained; 1 otherwise; 2 for
input it cannot read.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.repo import fault_verdicts, scenario_times  # noqa: E402

RESULTS = "results.jsonl"
BLOCKING = ("worse", "differs", "not comparable", "only on A", "only on B")
BRICKED = frozenset({"BRICK", "EXPECTED-BRICK"})
UNEXPECTED = "FAIL-UNEXPECTED"
MISSING = "-"


@dataclass
class Side:
    """One side's results: each scenario's rows, oldest first."""
    name: str
    rows: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    passed_over: int = 0

    def latest(self, sid: str) -> dict[str, Any] | None:
        found = self.rows.get(sid)
        return found[-1] if found else None

    def said(self, key: str) -> list[str]:
        """The values of `key` in each scenario's latest row, in order, once each."""
        values = (str(rows[-1][key]) for rows in self.rows.values() if rows[-1].get(key))
        return list(dict.fromkeys(values))


def results_files(path: Path) -> list[Path]:
    """The results files `path` names: itself, the one in the folder, or
    every one below it."""
    if path.is_file():
        return [path]
    if (path / RESULTS).is_file():
        return [path / RESULTS]
    return sorted(path.rglob(RESULTS)) if path.is_dir() else []


def load(path: Path, name: str) -> Side:
    """Side `name`'s results from `path`; ValueError where there are none."""
    files = results_files(path)
    if not files:
        raise ValueError(f"{name}: no results at {path}")
    side, found = Side(name), []
    for file in files:
        lines = file.read_text(encoding="utf-8", errors="replace").splitlines()
        for line in lines:
            try:
                row = json.loads(line) if line.strip() else None
            except ValueError:
                row = None
            if isinstance(row, dict) and isinstance(row.get("id"), str):
                found.append({**row, fault_verdicts.VERDICT: fault_verdicts.verdict(row)})
            elif line.strip():
                side.passed_over += 1
    if not found:
        raise ValueError(f"{name}: no rows in {', '.join(map(str, files))}")
    # Oldest first; a row with no time keeps its place before those with one.
    order = sorted(range(len(found)), key=lambda at: (scenario_times.when(found[at]) or dt.datetime.min, at))
    for at in order:
        side.rows.setdefault(found[at]["id"], []).append(found[at])
    return side


def read_explained(path: Path) -> dict[str, str]:
    """FILE's accepted differences: scenario id to reason; ValueError for a
    line with no reason."""
    explained = {}
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        sid, *reason = line.split(None, 1)
        if not reason:
            raise ValueError(f"{path}:{number}: {sid} needs a reason after it")
        explained[sid] = reason[0].strip()
    return explained


def judge(a: str | None, b: str | None) -> str:
    """B's verdict against A's (None where the side has none)."""
    if a is None or b is None:
        return "only on A" if b is None else "only on B"
    if any(fault_verdicts.verdict_in(v, fault_verdicts.TESTED_NOTHING) for v in (a, b)):
        return "not comparable"
    if a == b:
        return "same"
    ranks = fault_verdicts.verdict_rank(a), fault_verdicts.verdict_rank(b)
    return "differs" if ranks[0] == ranks[1] else "better" if ranks[1] < ranks[0] else "worse"


def flags(a: Side, b: Side, sid: str) -> list[str]:
    """What is said beside a scenario: a FAIL-UNEXPECTED or a bricked device
    on either side, and a side whose rows for it varied."""
    said = []
    for what, test in ((UNEXPECTED, lambda v: v == UNEXPECTED), ("bricked", lambda v: v in BRICKED)):
        on = [side.name for side in (a, b) if side.latest(sid) and test(side.latest(sid)[fault_verdicts.VERDICT])]
        if on:
            said.append(f"! {what} on {' and '.join(on)}")
    for side in (a, b):
        verdicts = list(dict.fromkeys(row[fault_verdicts.VERDICT] for row in side.rows.get(sid, ())))
        if len(verdicts) > 1:
            said.append(f"varied on {side.name}: {', '.join(verdicts)}")
    return said


def differing(a: Side, b: Side) -> list[str]:
    """The ids of the scenarios whose verdict is not the same on both sides,
    those on one side only included: what to run again."""
    return [sid for sid in sorted(set(a.rows) | set(b.rows))
            if judge((a.latest(sid) or {}).get(fault_verdicts.VERDICT),
                     (b.latest(sid) or {}).get(fault_verdicts.VERDICT)) != "same"]


def compare(a: Side, b: Side, explained: dict[str, str]) -> tuple[list[str], int, list[str]]:
    """The table's lines and summary, how many scenarios block, and the
    explanations given for scenarios that do not differ."""
    ids = sorted(set(a.rows) | set(b.rows))
    verdict = lambda side, sid: (side.latest(sid) or {}).get(fault_verdicts.VERDICT)
    width = max(len("scenario"), *map(len, ids))
    cell = max(len("A"), len(MISSING), *(len(row[fault_verdicts.VERDICT]) for side in (a, b)
                                         for rows in side.rows.values() for row in rows[-1:]))
    lines = [f"{'scenario':{width}}  {'A':{cell}}  {'B':{cell}}  judgement"]
    counts: dict[str, int] = {}
    blocked, used = 0, set()
    for sid in ids:
        va, vb = verdict(a, sid), verdict(b, sid)
        judgement = judge(va, vb)
        counts[judgement] = counts.get(judgement, 0) + 1
        said, blocks = judgement, judgement in BLOCKING
        if judgement not in BLOCKING and fault_verdicts.verdict_in(vb, fault_verdicts.NEVER_ACCEPTED):
            said, blocks = f"{judgement}, blocks: {vb} on B", True
        if (blocks or judgement != "same") and sid in explained:
            said, used = f"{said}, explained: {explained[sid]}", used | {sid}
        elif blocks:
            blocked += 1
        lines.append("  ".join([f"{sid:{width}}", f"{va or MISSING:{cell}}", f"{vb or MISSING:{cell}}", said,
                                *flags(a, b, sid)]).rstrip())
    summary = ", ".join(f"{counts[name]} {name}" for name in ("same", "better", *BLOCKING) if counts.get(name))
    lines += ["", f"{len(ids)} scenarios: {summary}; {len(used)} explained; blocked: {blocked}"]
    return lines, blocked, sorted(set(explained) - used)


def about(side: Side, path: Path) -> str:
    engines, images = side.said("engine"), side.said("image")
    return (f"{side.name}: {path}  {len(side.rows)} scenarios, engine {', '.join(engines) or '?'}, "
            f"image {', '.join(images) or '?'}")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="fault_compare.py", description=__doc__.split("\n\n")[0])
    parser.add_argument("a", type=Path, help="a results.jsonl, or a folder of them")
    parser.add_argument("b", type=Path, help="the same, of the other run")
    parser.add_argument("--explained", type=Path, metavar="FILE",
                        help="the differences accepted: a scenario id and its reason a line")
    parser.add_argument("--rerun", type=Path, metavar="FILE",
                        help="write the ids of the scenarios that differ, one a line, to run them again (batch)")
    args = parser.parse_args(argv)
    try:
        a, b = load(args.a, "A"), load(args.b, "B")
        explained = read_explained(args.explained) if args.explained else {}
    except (OSError, ValueError) as error:
        print(f"fault_compare: {error}", file=sys.stderr)
        return 2
    for side in (a, b):
        if side.passed_over:
            lines = "line that is no row" if side.passed_over == 1 else "lines that are no rows"
            print(f"fault_compare: {side.name}: {side.passed_over} {lines} passed over", file=sys.stderr)
    if a.said("engine") and a.said("engine") == b.said("engine"):
        print(f"fault_compare: both sides ran on engine {', '.join(a.said('engine'))}", file=sys.stderr)
    lines, blocked, unused = compare(a, b, explained)
    if args.rerun:
        try:
            args.rerun.write_text("".join(f"{sid}\n" for sid in differing(a, b)), encoding="utf-8")
        except OSError as error:
            print(f"fault_compare: {error}", file=sys.stderr)
            return 2
    print(about(a, args.a))
    print(about(b, args.b))
    print()
    print("\n".join(lines))
    for sid in unused:
        print(f"fault_compare: {sid} is explained but does not differ: take it out of {args.explained}",
              file=sys.stderr)
    return 1 if blocked else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
