"""What the attended suite's harness (tools/repo/attended_suite.py) and each
family's engine (tools/espressif/emulator/attended_engine.py, and a device
on bekensim's, tools/repo/attended_bekensim.py) both use to run a scenario: where
the batches go, a run's terminal size, time and answers, its `again`, its
harness.log, and the emulator's containers. It imports neither, so the
harness can import the engines and the engines this alone.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from typing import IO, Any

from tools.repo import emulator_harness

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "captures/emulation/attended"
# A run's terminal, columns by rows, where its scenario names none (`size`).
SIZE = (100, 40)
# How long a run may take, where its scenario says nothing (`minutes`):
# unattended_run.py --timeout. An `again` says its own, or takes this.
MINUTES = 30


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


# How long a call to Docker that does real work (the tool run in an emulator's
# container, an upload of an hour's ESPHome build) may take, where a probe has
# the harness's 60 seconds.
WORK_TIMEOUT = 3600.0


def docker(*args: str, check: bool = False,
           timeout: float = emulator_harness.DOCKER_TIMEOUT) -> subprocess.CompletedProcess:
    """emulator_harness.answered(), whose call has a timeout - a probe's, or the
    `timeout` of a call that does real work (WORK_TIMEOUT): Docker not answering
    is an error (DockerSilent) here, not a hang, and Docker not installed is
    the OSError it was."""
    try:
        done = emulator_harness.answered(*args, timeout=timeout)
    except emulator_harness.DockerSilent:
        if timeout < WORK_TIMEOUT:
            raise
        # Real work that ran over its time, not a Docker that did not answer.
        raise emulator_harness.DockerSilent(
            f"docker {' '.join(args[:3])} ran over {timeout:g} s without ending") from None
    if check:
        done.check_returncode()
    return done


def stop(*containers: str) -> None:
    """Each container stopped, given emulator_harness.STOP_GRACE to, and gone;
    a stop that cannot be made is said, never raised: it comes after a run
    whose result and recording it must not take with it."""
    if failed := emulator_harness.stopped_if_it_can(*containers):
        print(f"attended: {failed}", file=sys.stderr, flush=True)
