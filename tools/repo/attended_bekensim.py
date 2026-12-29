"""The attended suite's engine for a device on bekensim
(tools/repo/attended_suite.py): its scenarios run in an emulator whose
device, computer, API beside it and switches are bekensim's - the Beken
emulator's (beken-emu.sh) and the ESP8266 emulator's (esp8266-emu.sh), which
set them up alike (tools/repo/emulator-room.sh). The device is started fresh
or from one its family's fault suite's prep saved, waited for, made ready as
the scenario's `prep` says, and the tool run on the computer on its Wi-Fi
(SCRIPT computer). The device, and the API beside it, go on between a
scenario's runs.

A family's engine (tools/beken/emulator/attended_engine.py) is a Bekensim
made with its fault suite - whose Instance names the emulator's script, its
containers and its state folder, whose STATS_DEVICE is the device and whose
saved() its saved starts - and what is its own: how a device is started
fresh (fresh), waited for (up) and made ready (prepare). What the harness
asks of an engine (attended_suite.Engine) it binds under its own names.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from types import ModuleType
from typing import Any, IO

from tools.autoflash import kinds
from tools.beken.emulator import folders
from tools.repo import attended_common as common, emulator_stops


class Bekensim:
    """A family's engine for a device on bekensim, made of its fault suite."""

    # The device, and the API beside it, go on between a scenario's runs.
    API_KEPT_BETWEEN_RUNS = True
    # Its device is the one its fault suite runs, from the files it starts from.
    NEEDS_DEVICE = False
    # The scenario's `start` of a device started afresh (fresh), not saved.
    FRESH: tuple[str, ...] = ("fresh",)
    # What the emulator's script is given besides the run's environment: none.
    SETTINGS: dict[str, str] = {}

    def __init__(self, suite: ModuleType):
        self.suite = suite

    def instance(self, n: int):
        """Emulator `n`, as the family's fault suite has it."""
        return self.suite.Instance(n)

    def device(self, mac: str | None) -> kinds.Kind:
        """The kind of device the scenarios run on: the one the family's fault suite runs."""
        return self.suite.STATS_DEVICE

    def product(self, mac: str | None) -> str:
        """The emulated device's product model, as eWeLink lists it: its kind's."""
        return self.device(mac).example_product_model

    def saved_start(self, start: str, mac: str | None) -> str:
        """The saved device `start` (a scenario's), as the family's fault
        suite's prep names it, by its kind and its MAC (its own saved())."""
        return self.suite.saved(start).name

    def state(self, n: int) -> Path:
        """Emulator `n`'s state: the tool's records under work/captures/, and the
        API beside it in api/ (SCRIPT computer)."""
        return self.instance(n).state

    def stops(self, n: int) -> emulator_stops.Stops:
        """Whether emulator `n` stops by itself in the scenario to be run
        there: all its serial log will hold, as run() makes the device anew."""
        return emulator_stops.Stops(lambda: self.state(n) / "serial.log")

    def stop(self, n: int) -> None:
        """Emulator `n` stopped: its device, and the API beside it. Named, not
        looked for in a listing, so that a Docker that does not answer the listing
        stops none of them."""
        stem = self.instance(n).CONTAINER_STEM
        common.stop(f"{stem}-{n}", f"{stem}-{n}-api")

    def script(self, n: int, *args: str) -> list[str]:
        """The emulator's script for instance `n`, with `args`."""
        return self.instance(n).command(*args)

    def call(self, n: int, log: IO[str], environment: dict[str, str], *args: str) -> int:
        """The emulator's script for instance `n` run with `args` (its device started, say), in the
        run's `environment` with SETTINGS, what it said kept in `log`: its exit status."""
        return subprocess.call(self.script(n, *args), stdout=log, stderr=subprocess.STDOUT, timeout=1200,
                               env=environment | self.SETTINGS)

    def fresh(self, n: int, start: str, log: IO[str], environment: dict[str, str]) -> bool:
        """Emulator `n`'s device started afresh as `start` (of FRESH): False
        where it could not be made so, the scenario then not run."""
        raise NotImplementedError

    def place(self, start: str, at: Path) -> None:
        """The saved device `start` copied into the state folder `at`."""
        shutil.copytree(self.suite.saved(start), at)

    def up(self, n: int, scenario: dict[str, Any]) -> bool:
        """Whether emulator `n`'s device is up, waited for as the family needs."""
        raise NotImplementedError

    def prepare(self, n: int, scenario: dict[str, Any], log: IO[str]) -> bool:
        """What `prep` does to emulator `n`'s device, once it is up: False when
        that could not be done."""
        raise NotImplementedError

    def run(self, n: int, scenario: dict[str, Any], folder: Path, mac: str | None,
            environment: dict[str, str]) -> tuple[int, Path | None]:
        """The scenario on emulator `n`: the device as it starts - afresh, or
        one the family's fault suite's prep saved (`start`) - then the tool on
        the computer on its Wi-Fi (SCRIPT computer), its eWeLink sign-in
        typed. The device is left running for a scenario's `again`
        (run_again). The device's own start takes the run's `environment`
        too: its stub lists an `account`'s other devices (SCRIPT device).
        A device that could not be started, or never came up, is the
        harness's (125), the emulator stopped and no tool run at it: what the
        tool did there would be charged to it."""
        at, start = self.state(n), scenario.get("start", "fresh")
        with common.harness_log(folder) as log:
            if start in self.FRESH:
                if not self.fresh(n, start, log, environment):
                    log.write(f"HARNESS: the device could not be made afresh as {start}\n")
                    self.stop(n)
                    return 125, None
            else:
                self.stop(n)
                folders.clear(at)
                self.place(start, at)
                status = self.call(n, log, environment, "device")
                if status:
                    log.write(f"HARNESS: the saved device {start} could not be started (exit {status})\n")
                    self.stop(n)
                    return 125, None
            if not self.up(n, scenario):
                log.write("HARNESS: the device did not come up on its network\n")
                self.stop(n)
                return 125, None
            if not self.prepare(n, scenario, log):
                self.stop(n)
                return 125, None
            result = self.computer(n, scenario, common.run_answers(scenario, folder), "attended", ["--new"], log,
                                   environment)
            if not scenario.get("again"):
                self.stop(n)
        return result

    def run_again(self, n: int, scenario: dict[str, Any], folder: Path, mac: str | None,
                  environment: dict[str, str]) -> tuple[int, Path | None]:
        """The tool once more on emulator `n`'s device as the first run left
        it, as an S60's is run again: no --new."""
        again = common.again_of(scenario)
        with common.harness_log(folder) as log:
            try:
                if again.get("api_enough") != scenario.get("api_enough"):
                    # The API beside the device goes on between runs, as it was started:
                    # started again with what it has enough of, its store kept. A removal that
                    # fails ends the run here, with the device stopped, as any other failure does.
                    common.docker("rm", "-f", f"{self.instance(n).CONTAINER_STEM}-{n}-api")
                return self.computer(n, again, common.run_answers(again, folder, "again-answers-given.json"),
                                     "attended-again", [], log, environment)
            finally:
                self.stop(n)

    def computer(self, n: int, scenario: dict[str, Any], answers: Path, save: str, first: list[str],
                 log: Any, environment: dict[str, str]) -> tuple[int, Path]:
        """The tool run attended on the computer on emulator `n`'s Wi-Fi: its
        exit code, and its recording, kept under captures/unattended/`save`."""
        at = self.state(n)
        (at / "work/captures").mkdir(parents=True, exist_ok=True)
        shutil.copyfile(answers, at / f"work/captures/{answers.name}")
        command = self.script(n, *common.api_options(scenario), "computer",
                              "tools/repo/unattended_run.py", "--size", common.size(scenario),
                              "--timeout", str(common.minutes(scenario)), "--attended", "--answers",
                              f"captures/{answers.name}", "--save", f"captures/unattended/{save}",
                              *(["--command", "readout"] if scenario.get("command") == "readout" else []),
                              "--", *first, *scenario.get("args", []))
        code, _ = common.run_logged(command, log, environment | self.SETTINGS)
        return code, at / f"work/captures/unattended/{save}"
