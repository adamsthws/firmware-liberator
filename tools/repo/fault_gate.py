#!/usr/bin/env python3
"""The parity gate's scenario lists, one way for every family's fault suite: the
scenarios that show whether a change - an emulator moving to another engine,
say - moves any verdict, chosen from the suites' own lists by what each tries,
never by hand (docs/emulator.md#the-parity-gate).

    tools/repo/fault_gate.py lists DIR [--small]
                                    one file of ids per gate device,
                                    DIR/<family>-<kind key>.txt, each from
                                    the suite's own `list gate`
    tools/repo/fault_gate.py devices [--small]
                                    each gate device: family, kind key, part,
                                    and how the suite is asked for it

A suite's `list gate [small]` (this module's gate_scenarios) gives, for the
device it is run on:

- small: a cover of the device's every scenario (`cover`, SAMPLE): the fewest
  scenarios that between them try every route, step, fault with its length or
  other argument, and point (`at`) the list has. A sample that took "two
  scenarios of each fault" left out the lengths and the end-of-run checks.
- the gate (without small): for the family's wide device (Declared.wide), a
  routine run's list (`list quick`), every scenario of the end-of-run check
  (WHOLE_STEPS), and a cover of what only the full list has (FULL_ONLY): each
  fault length at each step, each route and each point; for each other device,
  the small one.

The facets are derived from the scenarios' own fields, so a route, step,
fault, argument or point added tomorrow is a new value the cover must take.
The cover is greedy and its ties go by the suite's list order, so one checkout
always gives one list; the gate computes the lists once, from the branch, and
runs those on both sides.

A family joins by declaring itself: its fault suite module sets `GATE =
fault_gate.Declared(...)` (found by `declared`, never listed here), and
tests/repo/test_fault_gate.py holds every family of kinds.EVERY to one, or to
NOT_GATED with its reason, which comes off when the suite lands."""

from __future__ import annotations

import argparse
import collections
import dataclasses
import importlib
import os
import shlex
import subprocess
import sys
from collections.abc import Callable, Hashable, Iterable, Mapping
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.autoflash import kinds  # noqa: E402
from tools.repo import fault_points  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
# Where the fault suites are, each a module with a GATE: `list gate` is run on them.
SUITES = "tools/**/emulator/**/fault_suite.py"

# Seconds a suite may take to list a device's gate (it is a computation, and a copy of a
# public dump made where missing: the fetch of a few MB).
LIST_LIMIT = 600

# The families no fault suite covers yet, each with why: it comes off this
# table when its suite declares itself (the test fails while both stand).
NOT_GATED: dict[str, str] = {}

Scenario = Mapping[str, object]


def step_kind(sc: Scenario) -> str:
    """The step as a scenario of a step that writes in parts names it: step and
    part (N2 and tap, N2tap) in the Beken suite; the Espressif suite's is joined already."""
    return f"{sc['step']}{sc.get('write', '')}"


# What a scenario is besides where it happens: everything but its identity, its
# route, step and point, and the part a write cut is at (`part`: its `write`,
# the part's class, is in). Taken from the dict, so a field the suites add is in it.
NOT_VARIANT = {"id", "route", "step", "at", "part"}


def variant(sc: Scenario) -> tuple:
    """The fault and everything that qualifies it - its argument (a length, a
    way), what is done after (`then`), put back (`putback`), written (`write`) -
    as a value: `deviceoff-1` and `deviceoff-600` are two."""
    return tuple(sorted((key, repr(value)) for key, value in sc.items() if key not in NOT_VARIANT))


FACETS: dict[str, Callable[[Scenario], Hashable]] = {
    "route": lambda sc: sc["route"],
    "step_kind": step_kind,
    "variant": variant,
    "at": lambda sc: sc["at"],
    "step_kind+variant": lambda sc: (step_kind(sc), variant(sc)),
}
# A device's small gate: each of these values once.
SAMPLE = ("route", "step_kind", "variant", "at")
# What the wide device's full list has beyond a routine run's, each once: every
# fault length and way at each step it is tried at, every route and every point
# (so the wide gate has every value the small one does).
FULL_ONLY = ("step_kind+variant", "route", "at")


def cover(scenarios: Iterable[Scenario], facets: Iterable[str], seen: Iterable[Scenario] = ()) -> list[Scenario]:
    """The fewest scenarios (greedily: each time, the one that adds most
    values not yet seen, the first of them in list order) that between them
    have each value of each of `facets` that any of `scenarios` has and none of
    `seen` (already taken) does, in list order."""
    pool = list(scenarios)
    wanted = [FACETS[name] for name in facets]

    def of(sc: Scenario) -> set:
        return {(i, facet(sc)) for i, facet in enumerate(wanted)}
    values = [of(sc) for sc in pool]
    uncovered = (set().union(*values) if values else set()).difference(*(of(sc) for sc in seen))
    chosen: set[int] = set()
    while uncovered:
        best = max(range(len(pool)), key=lambda n: (len(values[n] & uncovered), -n))
        chosen.add(best)
        uncovered -= values[best]
    return [sc for n, sc in enumerate(pool) if n in chosen]


# The steps whose every scenario the wide gate has: a fault inside the end-of-run
# check, whose outages are all full-list only (a routine run has none of it).
WHOLE_STEPS = (fault_points.END_CHECK_STEP,)


def gate_scenarios(scenarios: Callable[..., Iterable[Scenario]], wide: bool) -> list[Scenario]:
    """The gate's scenarios of a suite, whose `scenarios(quick)` lists them: of
    the wide device, a routine run's, all of WHOLE_STEPS', and a cover of the
    rest (FULL_ONLY); of any other, or `wide` not asked, a cover of every one
    (SAMPLE). In the suite's order."""
    full = list(scenarios(quick=False))
    if not wide:
        return cover(full, SAMPLE)
    chosen = {sc["id"] for sc in scenarios(quick=True)}
    chosen |= {sc["id"] for sc in full if sc["step"] in WHOLE_STEPS}
    taken = [sc for sc in full if sc["id"] in chosen]
    chosen |= {sc["id"] for sc in cover((sc for sc in full if sc["id"] not in chosen), FULL_ONLY, taken)}
    return [sc for sc in full if sc["id"] in chosen]


LEFT_OUT = "scenarios are left out of every list until their issues are fixed (NOT_YET): "


def left_out(not_yet: Mapping[str, str]) -> str:
    """What a suite's `list` and batch say of the scenarios it leaves out of
    every list until an issue is fixed (`not_yet`: each one's id, and why,
    its issue first): how many, by issue. Empty where it leaves out none."""
    issues = collections.Counter(why.partition(":")[0] for why in not_yet.values())
    if not issues:
        return ""
    return (f"{len(not_yet)} {LEFT_OUT}"
            + ", ".join(f"{count} by {issue}" for issue, count in issues.items()))


# How a suite is asked for a gate device: the arguments before its command, and
# the settings in its environment.
Run = tuple[tuple[str, ...], Mapping[str, str]]


@dataclasses.dataclass(frozen=True)
class Declared:
    """A fault suite's declaration of its gate devices: the device whose list is
    the family's wide one, those of the family's other chips (small lists),
    and how the suite is asked for each (`run`)."""
    family: str
    wide: kinds.Kind
    run: Callable[[kinds.Kind], Run]
    samples: tuple[kinds.Kind, ...] = ()

    @property
    def devices(self) -> tuple[kinds.Kind, ...]:
        return (self.wide, *self.samples)

    def is_wide(self, kind: kinds.Kind, small: bool) -> bool:
        """Whether `kind`'s gate list is the wide one (a family's wide device, with no `small` asked)."""
        return kind is self.wide and not small


def listed(declared: Declared, kind: kinds.Kind, scenarios: Callable[..., Iterable[Scenario]],
           words: list[str]) -> list[Scenario]:
    """What a suite's `list` of `words` (["gate"] or ["gate", "small"]) gives,
    for the device of `kind` it runs: gate_scenarios. SystemExit for others."""
    if words not in (["gate"], ["gate", "small"]):
        raise SystemExit("list gate takes small, or nothing")
    return gate_scenarios(scenarios, declared.is_wide(kind, words == ["gate", "small"]))


def declared() -> dict[str, tuple[Path, Declared]]:
    """Each fault suite that declares itself, by family: its file and GATE
    (the modules of SUITES are imported). SystemExit where a suite declares
    none, or two a family."""
    found: dict[str, tuple[Path, Declared]] = {}
    for path in sorted(ROOT.glob(SUITES)):
        module = importlib.import_module(".".join(path.relative_to(ROOT).with_suffix("").parts))
        gate = getattr(module, "GATE", None)
        if not isinstance(gate, Declared):
            raise SystemExit(f"{path.relative_to(ROOT)} declares no GATE (fault_gate.Declared): "
                             "every fault suite says which devices its gate runs")
        if gate.family in found:
            raise SystemExit(f"{path.relative_to(ROOT)} and {found[gate.family][0].relative_to(ROOT)} both "
                             f"declare the {gate.family} gate")
        found[gate.family] = (path, gate)
    return found


def devices(small: bool) -> list[tuple[str, kinds.Kind, str, Path, Run]]:
    """Each gate device: its family, kind, which list it has ("wide" or
    "small"), its suite, and how the suite is asked for it."""
    return [(family, kind, "wide" if gate.is_wide(kind, small) else "small", path, gate.run(kind))
            for family, (path, gate) in declared().items() for kind in gate.devices]


def lists(folder: Path, small: bool) -> list[str]:
    """Each gate device's `list gate` run by its suite, as its own process (a
    suite's module settings are those of the device it was started for), written
    to FOLDER/<family>-<kind key>.txt; what each says."""
    folder.mkdir(parents=True, exist_ok=True)
    said = []
    for family, kind, part, path, (args, env) in devices(small):
        try:
            done = subprocess.run([sys.executable, str(path), *args, "list", "gate", *(["small"] if small else [])],
                                  capture_output=True, text=True, env={**os.environ, **env}, check=False,
                                  timeout=LIST_LIMIT)
        except subprocess.TimeoutExpired:
            raise SystemExit(f"{path.relative_to(ROOT)} list gate for {kind.key} did not finish in {LIST_LIMIT} s") from None
        if done.returncode:
            raise SystemExit(f"{path.relative_to(ROOT)} list gate for {kind.key} failed:\n{done.stderr.strip()}")
        if not done.stdout.split():
            raise SystemExit(f"{path.relative_to(ROOT)} list gate for {kind.key} gave no scenario")
        target = folder / f"{family}-{kind.key}.txt"
        target.write_text(done.stdout, encoding="utf-8")
        said.append(f"{target}: {len(done.stdout.splitlines())} scenarios, {kind.key}'s {part} gate")
        # What the suite leaves out, of all it may say beside its ids (a migration's line, a warning).
        said += [f"  {line}" for line in done.stderr.splitlines() if LEFT_OUT in line]
    return said


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("lists", help="one file of ids per gate device")
    one.add_argument("folder", type=Path)
    for each in (one, commands.add_parser("devices", help="each gate device")):
        each.add_argument("--small", action="store_true", help="every device's list the small one")
    args = parser.parse_args(argv)
    if args.command == "lists":
        print("\n".join(lists(args.folder, args.small)))
    else:
        for family, kind, part, _, (arguments, env) in devices(args.small):
            print(" ".join(filter(None, [family, kind.key, part,
                                       shlex.join([*(f"{key}={value}" for key, value in env.items()), *arguments])])))
    return 0


if __name__ == "__main__":
    # The module a suite imports, so the GATE it declares is this module's Declared.
    from tools.repo import fault_gate
    sys.exit(fault_gate.main())
