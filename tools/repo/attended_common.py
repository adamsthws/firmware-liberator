"""What the attended suite's harness (tools/repo/attended_suite.py) and each
family's engine (tools/espressif/emulator/attended_engine.py,
tools/beken/emulator/attended_engine.py) both use to run a scenario: where
the batches go, a run's terminal size, time and answers, its `again`, its
harness.log, and the emulator's containers. It imports neither, so the
harness can import the engines and the engines this alone.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import IO, Any

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "captures/emulation/attended"
# A run's terminal, columns by rows, where its scenario names none (`size`).
SIZE = (100, 40)
# How long a run may take, where its scenario says nothing (`minutes`):
# unattended_run.py --timeout. An `again` says its own, or takes this.
MINUTES = 30
# How long an emulator's container is given to stop before it is killed: the
# Beken emulator's device keeps its flash as it stops (device_bekensim.py),
# which the Beken fault suite gives 30 s too; the Espressif emulator's QEMU
# writes its flash file as it goes, so loses nothing to the wait.
STOP_GRACE = 30


def size(run: dict[str, Any]) -> str:
    """A run's terminal as unattended_run.py --size takes it: "100x40"."""
    return run.get("size") or "x".join(map(str, SIZE))


def minutes(run: dict[str, Any]) -> int:
    """How long a run may take (MINUTES, unless it says)."""
    return run.get("minutes", MINUTES)


def again_of(scenario: dict[str, Any]) -> dict[str, Any]:
    """A scenario's `again` as a run of its own: what it runs (`command`) and
    its terminal (`size`) the scenario's, unless it says."""
    return {key: scenario[key] for key in ("command", "size") if key in scenario} | scenario["again"]


def run_answers(run: dict[str, Any], folder: Path, name: str = "answers-given.json") -> Path:
    """A run's answers as the recorder takes them (no `optional`, `shows` or
    `never`: they are for judging)."""
    path = folder / name
    path.write_text(json.dumps([{key: value for key, value in item.items()
                                 if key not in ("optional", "shows", "never")}
                                for item in run["answers"]], indent=1), encoding="utf-8")
    return path


def api_options(run: dict[str, Any]) -> list[str]:
    """No API beside the emulator for an `api_down` run: its readout goes
    where nothing answers instead (attended_suite.api_environment)."""
    return ["--no-api"] if run.get("api_down") else []


def harness_log(folder: Path) -> IO[str]:
    """The scenario's harness.log, to add to: what its runs said."""
    return open(folder / "harness.log", "a", encoding="utf-8")


def run_logged(command: list[str], log: IO[str], environment: dict[str, str]) -> tuple[int, str]:
    """`command` run - a script that runs the tool and says "Exit code N" -
    with what it said kept in `log`: the tool's exit code (the script's own
    where it says none), and what it printed."""
    log.write("--- " + " ".join(command[1:]) + "\n")
    log.flush()
    out = subprocess.run(command, capture_output=True, text=True, env=environment)
    log.write(out.stdout + out.stderr)
    found = re.search(r"Exit code (-?\d+)", out.stdout)
    return (int(found.group(1)) if found else out.returncode), out.stdout


def docker(*args: str, check: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", *args], capture_output=True, text=True, check=check)


def stop(*containers: str) -> None:
    """Each container stopped, given STOP_GRACE to."""
    for container in containers:
        docker("stop", "-t", str(STOP_GRACE), container)
