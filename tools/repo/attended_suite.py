#!/usr/bin/env python3
"""Attended runs in the emulators: the tool run as a person sits through it,
every question asked and answered as a scenario's answer set says
(tools/repo/unattended_run.py --attended), and the screen judged at every
answer and at the end - what the fault suites cannot see, as they run the
tool unattended.

One harness, an engine for each chip family's emulator (Engine, ENGINES):
the scenarios' format, their answers, the judging and the batch are this
suite's, the same for every family; how an emulator starts a device and runs
the tool on it is its engine's (tools/espressif/emulator/attended_engine.py;
tools/beken/emulator/attended_engine.py and
tools/espressif/emulator/esp8266/attended_engine.py, each a device on
bekensim's, made of tools/repo/attended_bekensim.py). What every engine uses
to run one is tools/repo/attended_common.py's.

A scenario is a JSON file in its engine's folder,
tools/espressif/emulator/attended/ (an S60's, in the Espressif emulator),
tools/beken/emulator/attended/ (an S61's) or
tools/espressif/emulator/esp8266/attended/ (an S20's, in the ESP8266
emulator):

    {"about": "what it shows", "covers": [situation, ...],
     "start": "fresh" | a device the fault suite's prep saved, as it names it
              before keying it by the device (each engine's saved_start:
              unattended-test.sh --from; on an S61 or an S20, its family's
              fault suite's saved(); on an S20, "unprobed" too, fresh under a
              boot.bin the probe was not run on, and "tasmota-nobackup", the
              saved "tasmota" without its backup),
     "prep": [...], "args": [...], "size": "100x40", "minutes": 30,
     "answers": [{"when": regex, "type": keys, "times": n, "optional": bool,
                  "shows": [regex, ...], "never": [regex, ...]}, ...],
     "expect": {"exit": 0, "result": "Converted", "screen": true, "shows": [regex, ...],
                "never": [regex, ...], "gone": [regex, ...]},
     "again": {"answers": [...], "args": [...], "expect": {...}}}

`size` and `minutes`: the terminal, and how long the run may take, where not
attended_common.SIZE and MINUTES; an `again` takes the scenario's `size`,
and says its own `minutes`.

`covers`: the situations it tries, each to be tried in every cell - a
conversion and a readout, in each chip family - or NOT_EVERYWHERE (or, for
one cell, NOT_IN) says why not, or NOT_YET that it is still to come (SUITE,
tools/repo/suite_coverage.py). Every key is taken by every family's engine
alike, but those some engines name as their own (one_family_keys), with why
the others do not.

`answers`: the scenario's own, before SHARED_ANSWERS - what every run is
answered alike - for each question it does not answer itself (with_shared).

`again`: the tool run once more on the device as the first run left it, with
no --new - a run stopped part way, offered back ("did not finish") - judged
as the first is.

`prep`, before the run, on the device - each action the engines' that name
it alone (Engine.PREPS, prep_actions). On an S60: ["convert", FIRMWARE] first, if at all (the device converted to it, unattended); "sudo forgets" (sudo
remembers no password in the emulator, so it asks again at every use - the
end of the run too); ["tasmota password", PASSWORD] (Tasmota's web password
set); ["locked esphome", "login" | "login and updates"] (this project's
ESPHome with a web login, admin and "test-login-1", and the made-up API
encryption key attended_engine.LOCKED_KEY; and with "updates", taking only encrypted
updates); ["partition wizard", KB] (its Tasmota's table resized as Tasmota's
Partition Wizard does, the filesystem KB long and over the Sonoff identity's
sector, which a file's data fills: tools/espressif/emulator/partition_wizard.py).
On an S61, once it is up: ["openbeken password", PASSWORD] (OpenBeken's web
password set, as its "Enable web authentication" does). On an S20, once it is
up: ["tasmota password", PASSWORD] (Tasmota's, as its console sets it). An answer is typed at its question only (unattended_run.Answer);
one `optional` need not be asked. A `when` names a conversion's stage by its
step, "Stage +{stage:H1} - ", for the number the tool shows it with
(stage_of), never a number a route's steps can move. An answer's `shows`: lines on the screen
each time it is typed, for what leaves the screen before the run ends - why
the answer before it was not taken, say; its `never`: lines not on it then,
for what an earlier answer should have taken off. In place of `type`, an
answer can switch the device ("power": "off") or its home Wi-Fi's router
("router": "off", or on the Beken or ESP8266 emulator "on NEW-PASSWORD",
the password changed), move the computer onto the device's own network or back ("wifi":
"join", "home"), or signal the run ("signal": "TERM"). Before typing, it can
fill in the helper's own page and send it as a browser does ("page": {"ssid":
..., "password": ...}, once the page says each of "page_shows"), this
computer on the helper's network: the Wi-Fi typed there, not by the run.
`command`: "readout" for a readout, not a conversion; `api_enough`: true
for the API beside the emulator to have enough readouts of the device's
product already (AUTOFLASH_API_ENOUGH), so a readout of it is not needed;
`api_down`: true for the readout to go where nothing answers (API_DOWN), so
it cannot be sent and is kept; `api_links`: true for that API to take
offers' links in place of their files (AUTOFLASH_LOCAL_OFFERED_SEND=links),
so the offer the run sends beside it goes to /v1/offers, its file fetched
from the stub on first sight, before the person's own readout of the device;
`account`: one of stub_cloud.accounts' made-up accounts, its other devices
listed by the stub beside the emulated one, for a readout of every device
(args ["--all"]) or of one chosen at the menu of them (reads_every_device);
`home_wifi` (the Beken engine's alone): the home Wi-Fi's name, for a device started fresh
(beken-emu.sh device's AUTOFLASH_BEKEN_EMU_HOME_WIFI); `hold_report`: true
for the wait as the report is put together to hold until a Ctrl-C comes, up
to HOLD_REPORT_FOR (report.HOLD_REPORT, inert outside an emulator), so one
typed there lands in it. `expect`'s `gone`: lines that may show as the run
goes, a Ctrl-C's notice say, but not on the screen it ends on.

The verdict, from the recording alone (judge):
    PASS              ended as expected, every answer typed, nothing wrong
    FAIL-RESULT       ended otherwise: its exit code, or its report's Result
                      (the recorder's result.txt, from the run's log)
    FAIL-UNANSWERED   it ended, or its --timeout stopped it, at a question no
                      answer covers: new, or reworded
    FAIL-UNUSED       an answer never typed: its question no longer asked
    FAIL-ANSWER       an answer that switches the device or the router,
                      moves the computer's Wi-Fi, or fills in the helper's
                      page, failed to: the network not on the air to join,
                      say, or the page with no form to fill in
    FAIL-QUESTION     as a question was answered: no "(q to quit)" on it, a
                      row the terminal wrapped itself, or a question shown
                      twice - an earlier try left on the screen
    FAIL-SCREEN       the screen it ended on, as every suite judges one
                      (unattended_run.screen_problems): its stages, a row said
                      twice, its report and how it ended (with what the
                      run put on the clipboard), a row the terminal wrapped
                      itself, or a line `expect`'s `shows` wants not on it, or
                      one its `never` wants nowhere: on the screen at any
                      answer, or at the end - a key pressed by accident,
                      echoed - or one its `gone` wants not at the end; or,
                      as an answer was typed, a line its `shows` wants not
                      on the screen, or one its `never` does not want on it
    FAIL-NOT-ASKED, FAIL-NOT-SENT, FAIL-SENT-UNWANTED, FAIL-NOT-STORED,
    FAIL-READOUT, FAIL-KEPT-UNSENT
                      a readout's other side: what the API beside the
                      emulator was asked and kept (readout_verdicts,
                      fault_verdicts.readout_api_problems); of an `api_down`
                      scenario's, FAIL-READOUT where the readout kept is not
                      whole, or none was kept
    FAIL-OFFER, FAIL-NOT-WANTED
                      of an `api_links` scenario's, the offer sent beside the
                      run never sent or taken, not in the API's store, or its
                      files not fetched and held; or the readout, after that
                      offer, not wanted (fault_verdicts.own_offer_problems)
    NOT-FIRED         of an `api_links` scenario's, the offer sent only after
                      the readout asked /v1/wanted: the case not tried, so
                      neither a pass nor a failure, as a fault suite's fault
                      that never happened; it wins over any other verdict

    tools/repo/attended_suite.py list
    tools/repo/attended_suite.py run [NAME ...] [--file FILE] [--results DIR] [--workers N]
                                     [--first-instance N] --device MAC
    tools/repo/attended_suite.py share FILE N ... [--times-from DIR]

Its results, and each run's recording, go to a batch's folder,
captures/emulation/attended/<time>/ or --results DIR: a verdict a line in
results.jsonl as each scenario ends (ROWS), and results.txt as the batch does.
Run again into the same folder, a batch runs only what has not passed there,
as a fault suite's batch does; and leaves out, as it runs, each scenario
named in skip.txt in that folder (scenario_times.SKIP). `share` splits FILE's
scenarios (as `list` writes them, a name a line) between machines running N
emulators each, by how long each took last, as the fault suites' share does:
FILE.1, FILE.2, ..., one per machine to `run --file`.

Run on a computer with the emulators (docs/emulator.md); each scenario runs
on an emulator of its own, --workers at once, the longest first, an S61's
beside an S60's, numbered from --first-instance (61) to one per worker in
each family, each started afresh: a run uses no more instance numbers than
it has workers, and refuses to start on one already running
(tools/repo/emulator_instances.py). It says so where --workers at once may
need more cores than the computer has (cpu_load.EMULATOR_CORES).
"""

from __future__ import annotations

import argparse
import codecs
import concurrent.futures
import datetime
import json
import os
import queue
import re
import shutil
import sys
import threading
import time
from pathlib import Path
from typing import Any, Protocol

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.autoflash import cli, context, kinds, prompts, readout, report, signup  # noqa: E402
from tools.autoflash.routes import source  # noqa: E402
from tools.beken.emulator import attended_engine as beken_engine  # noqa: E402
from tools.espressif.emulator import attended_engine as espressif_engine  # noqa: E402
from tools.espressif.emulator.esp8266 import attended_engine as esp8266_engine  # noqa: E402
from tools.ewelink.stub_cloud import accounts  # noqa: E402
from tools.repo import (attended_common, cpu_load, disk_space, emulator_cap, emulator_instances, emulator_stats,  # noqa: E402
                        emulator_stops, fault_verdicts, scenario_times, suite_coverage, unattended_run)
from tools.repo.attended_common import SIZE  # noqa: E402

FIRST_INSTANCE = 61
# How long a `hold_report` scenario's report waits for its Ctrl-C at most.
HOLD_REPORT_FOR = 120
# Where an `api_down` scenario's readout goes: the discard port on the tool's
# own computer, where nothing listens, so it is refused at once.
API_DOWN = "http://127.0.0.1:9/v1/readout"


class Engine(Protocol):
    """What the suite asks of a chip family's emulator, the one piece each has
    of its own (its module, ENGINES): everything else - the scenarios' format,
    their answers, the judging, the batch - is the suite's, the same for every family."""

    SCENARIOS: Path                  # its scenarios' folder
    OWN_KEYS: dict[str, str]         # the scenario keys it alone takes, and why
    PREPS: dict[str, str]            # the `prep` actions it alone does, and why
    KEY_VARIABLES: dict[str, str]    # each of those that sets a variable on the run, and that variable
    API_KEPT_BETWEEN_RUNS: bool      # the API beside it kept between a scenario's run and its `again`
    NEEDS_DEVICE: bool               # its scenarios run on the device --device names

    def device(self, mac: str | None) -> kinds.Kind:
        """The kind of device its scenarios run on."""

    def product(self, mac: str | None) -> str:
        """That device's product model, as eWeLink lists it."""

    def state(self, n: int) -> Path:
        """Emulator `n`'s state: the tool's records, and the API's in api/."""

    def run(self, n: int, scenario: dict[str, Any], folder: Path, mac: str | None,
            environment: dict[str, str]) -> tuple[int, Path | None]:
        """The scenario's run on emulator `n`, in `environment` (run_environment):
        its exit code, and its recording."""

    def run_again(self, n: int, scenario: dict[str, Any], folder: Path, mac: str | None,
                  environment: dict[str, str]) -> tuple[int, Path | None]:
        """The scenario's `again`, on the device as its run left it."""

    def stops(self, n: int) -> emulator_stops.Stops:
        """Whether emulator `n` stops by itself in the scenario about to be run there."""

    def stop(self, n: int) -> None:
        """Emulator `n`, and all beside it, stopped."""


# Each chip family's engine, by the family's name (suite_coverage.FAMILIES,
# routes.FAMILIES): its emulator's module, attended_engine.py beside the
# family's fault suite (the one whose GATE names the family).
ENGINES: dict[str, Engine] = {"espressif": espressif_engine, "beken": beken_engine, "esp8266": esp8266_engine}


def engine(family: str) -> Engine:
    return ENGINES[family]


# What a scenario may say (the docstring above), taken by every chip family's
# engine alike - through run_environment and attended_common - and, after
# them, the keys an engine names as its own (one_family_keys; tests/repo/
# test_attended_suite.py fails on a scenario of another family that says one).
SHARED_KEYS = ("about", "covers", "start", "prep", "args", "size", "minutes", "answers", "expect", "command", "again",
               "api_enough", "api_down", "api_links", "account", "hold_report")


def one_family_keys() -> dict[str, tuple[tuple[str, ...], str]]:
    """The scenario keys some families alone take: those families, and why
    the others do not. One every family takes is refused (ValueError)."""
    return _each_ones("OWN_KEYS", "key", SHARED_KEYS)


def prep_actions() -> dict[str, tuple[tuple[str, ...], str]]:
    """The `prep` actions, each some families' engines' alone: those
    families, and why the others have none. One every family claims is
    refused (ValueError): it is then no engine's own."""
    return _each_ones("PREPS", "prep", ())


def _each_ones(name: str, what: str, every: tuple[str, ...]) -> dict[str, tuple[tuple[str, ...], str]]:
    """Each engine's `name` (OWN_KEYS, PREPS) by its entries: the families
    whose it is, and why the others have none - one in `every`, claimed by
    every family, or said by two families with two reasons, refused."""
    found: dict[str, tuple[tuple[str, ...], str]] = {}
    for family, each in ENGINES.items():
        for key, why in getattr(each, name).items():
            if key in every:
                raise ValueError(f"{family}'s own {what} {key!r} is every family's too")
            families, said = found.get(key, ((), why))
            if said != why:
                raise ValueError(f"the {what} {key!r} is {', '.join(families)}'s for one reason and {family}'s "
                                 f"for another: {said!r}, {why!r}")
            found[key] = ((*families, family), said)
    for key, (families, _) in found.items():
        if len(families) == len(ENGINES):
            raise ValueError(f"the {what} {key!r} is every family's own: it is no engine's alone")
    return found


KEYS = SHARED_KEYS + tuple(one_family_keys())


# Each scenario names the situations it covers (`covers`). Every situation one
# covers is to be covered in every cell - a conversion and a readout, in each
# chip family - so the families, and conversions and readouts, are tried
# alike and cannot drift apart: tools/repo/suite_coverage.py lists any
# cell without it, and tests/repo/test_suite_coverage.py fails on one. A
# situation that cannot be in every cell is named here, with the cells it is
# for - "conversion", "readout", "espressif", "beken", "esp8266", each
# narrowing - and why.
NOT_EVERYWHERE: dict[str, tuple[tuple[str, ...], str]] = {
    "accepted": (("readout",), "what the website made of a readout sent to it: a conversion sends none"),
    "not-needed": (("readout",), "the website holding enough of a readout's product: a conversion asks it nothing"),
    "not-sent": (("readout",), "a readout the website could not be sent, kept for later: a conversion sends none"),
    "update": (("conversion",), "a readout leaves the firmware it finds: there is nothing to update"),
    "back-to-sonoff": (("conversion",), "a readout puts Sonoff's firmware back itself, as a stage of its own"),
    "back-to-sonoff-refused": (("conversion",), "the way back to Sonoff's firmware refused before anything is "
                                                "written: a readout puts it back itself, from what it read"),
    "image-refused": (("conversion",), "--simulate-bad-image spoils an image a conversion sends; a readout's "
                                       "reading program is none of them"),
    "kept-as-it-is": (("conversion",), "only Tasmota is kept as it is (its meter checked) - any other firmware a "
                                       "device runs is left out of the choices - and a readout keeps every "
                                       "firmware as it is"),
    "device-password": (("conversion",), "a readout of a converted device sends it nothing, so never meets its "
                                         "password"),
    "sudo-asked-again": (("espressif",), "the emulated computer an S61 or an S20 is converted from has no sudo "
                                         "(tools/bekensim/bekensim-emu.Dockerfile), so it is never asked for"),
    "wifi-typed": (("conversion", "espressif"), "an S61's or an S20's Wi-Fi details are typed, or given in advance, "
                                                "whether --wifi is given or not: only an ESP32's are read off the "
                                                "device (context.py), and a readout sends a device none"),
    "home-wifi-changed": (("conversion",), "a readout leaves the device on the network it found it on"),
    "own-network": (("conversion",), "ESPHome raising its own network when the home Wi-Fi's password has changed: a "
                                     "readout installs no ESPHome"),
    "own-network-joined-early": (("conversion",), "as own-network"),
    "chosen-from-the-account": (("readout",), "a readout offers the account's devices to choose from "
                                              "(readout.choose); a conversion offers those found on the network "
                                              "(routes/source.py), asked in every scenario of a device on another "
                                              "firmware"),
    "every-device": (("readout",), "a conversion is of one device; a readout alone goes through every device in "
                                   "the account (readout --all)"),
    "own-offer-first": (("readout",), "a readout of the device after the offer the run sent of it beside it: a "
                                      "conversion sends that offer too, but no readout after it"),
    "repartitioned": (("conversion", "espressif"), "Tasmota's Partition Wizard resizes an ESP32's partition table: "
                                                   "an ESP8266 has none, and an S61 runs no Tasmota; a readout of a "
                                                   "device on Tasmota sends it nothing, so never reads its table or "
                                                   "the identity's sector"),
    "address-typed": (("conversion",), "a readout asks the address only of a device that answers nowhere on the "
                                       "network, which no emulator can arrange while eWeLink lists it online"),
    "move-not-built": (("conversion", "esp8266"), "a move between Tasmota and ESPHome refused as not built: only "
                                                  "the ESP8266's routes have none (routes/esp8266 MOVE_NOT_BUILT), "
                                                  "and a readout moves nothing"),
}
# A cell a situation cannot be tried in though the others it is for can, and
# why: as NOT_EVERYWHERE, for one cell alone.
NOT_IN: dict[str, dict[suite_coverage.Cell, str]] = {
    "helper-page": {("readout", "beken"): "an S61 is read out through the reading OpenBeken (readout_beken.py), "
                                          "not the helper, so there is no helper's page to fill in"},
    "back-to-sonoff-refused": {("conversion", "beken"): "an S61 goes back to Sonoff from the image eWeLink offers, "
                                                        "never from a backup (routes/beken SONOFF_FROM_BACKUP), so no "
                                                        "backup's want refuses it"},
    "kept-as-it-is": {("conversion", "beken"): "an S61 runs no Tasmota"},
    **{situation: {("conversion", "espressif"): "only a bekensim emulator's router changes the home Wi-Fi's "
                                                "password (beken-emu.sh, esp8266-emu.sh router on PASSWORD)"}
       for situation in ("home-wifi-changed", "own-network", "own-network-joined-early")},
}
# Each cell a situation could be tried in and is not yet. Filling one takes it
# off; finding it cannot be moves it to NOT_EVERYWHERE or NOT_IN, with why.
NOT_YET: dict[str, tuple[suite_coverage.Cell, ...]] = {
    # The tool has no update for an ESP8266 device (routes/esp8266 has no
    # "outdated" source): fw-liberator-jve.
    "update": (("conversion", "esp8266"),),
}


def cell(family: str, scenario: dict[str, Any]) -> suite_coverage.Cell:
    """Where a scenario is in the coverage matrix: what it runs, in which chip family."""
    return ("readout" if scenario.get("command") == "readout" else "conversion", family)


def tried() -> dict[str, set[suite_coverage.Cell]]:
    """The cells each situation a scenario covers is tried in."""
    cells: dict[str, set[suite_coverage.Cell]] = {}
    for family, scenario in scenarios().values():
        for situation in scenario.get("covers", []):
            cells.setdefault(situation, set()).add(cell(family, scenario))
    return cells


SUITE = suite_coverage.Suite("attended scenarios", tried, NOT_EVERYWHERE, NOT_IN, NOT_YET)


def asked(question: str) -> str:
    """A question the tool names, as an answer's `when`: its words matched as
    they are, each {} it is filled in at as anything - one ending the
    question left off, as the question shows its words before it."""
    words = question.removesuffix(" {}")
    # Its regex characters escaped, not its spaces, as scenarios write one.
    return re.sub(r"([.^$*+?()\[\]{}|\\])", r"\\\1", words).replace("\\{\\}", ".+")


# The readout's question when the account holds several devices: its first
# option is every device.
CHOOSE_READOUT = asked(readout.CHOOSE)


# What a person answers in every run alike, of either family, a conversion or
# a readout: the device chosen, the computer's password, the go-ahead word,
# the sign-in, the questions as it ends. Each scenario has them after its own
# answers (with_shared) for every question it does not answer itself by the
# same `when`: one it does is answered its way alone - its count, its checks,
# a signal in place of typing - and the shared one left out. All optional: a
# run need not ask them. A question reworded is changed here, once.
SHARED_ANSWERS: tuple[dict[str, Any], ...] = (
    {"when": asked(source.CHOOSE), "type": "1\r", "optional": True},
    {"when": CHOOSE_READOUT, "type": "1\r", "optional": True},
    {"when": asked(prompts.SUDO_PASSWORD), "type": "autoflash\r", "times": 6, "optional": True},
    {"when": asked(prompts.PRESS_ANY_KEY), "type": "x", "times": 3, "optional": True},
    {"when": asked(prompts.GO_AHEAD), "type": "PROCEED\r", "times": 3, "optional": True},
    {"when": asked(context.WHICH_ACCOUNT), "type": "2\r", "optional": True},
    {"when": asked(context.EWELINK_ACCOUNT), "type": "someone@example.invalid\r", "optional": True},
    {"when": asked(context.EWELINK_PASSWORD), "type": "made-up-password\r", "optional": True},
    {"when": asked(cli.WHAT_NEXT), "type": "q\r", "optional": True},
    {"when": asked(signup.QUESTION), "type": "n\r", "optional": True},
    # Any other yes or no, as prompts.ask_yes_no asks it.
    {"when": "\\(y/N[^)]*\\)|\\(Y/n[^)]*\\)", "type": "y\r", "times": 3, "optional": True},
)


def with_shared(answers: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A run's answers: its own, then the shared ones for the questions it
    does not answer itself (SHARED_ANSWERS)."""
    own = {answer["when"] for answer in answers}
    return [*answers, *(dict(answer) for answer in SHARED_ANSWERS if answer["when"] not in own)]


# A conversion's stage named in a `when` by its step ("Stage +{stage:H1} - "):
# the number the tool's stage line shows for it (routes.stage_number), so an
# answer goes with its stage wherever a route's steps put it.
STAGE_OF = re.compile(r"\{stage:(\w+)\}")


def stage_of(family: str, scenario: dict[str, Any], step: str) -> int:
    """The number of `step`'s stage on the scenario's run: the same on every
    route of its family's from the firmware it starts on that takes the step,
    or it is no one stage (ValueError)."""
    from tools.autoflash import routes
    module = routes.FAMILIES[family]
    source = firmware_at_start(scenario) or "sonoff"
    numbers = set()
    for firmware in module.FIRMWARES:
        try:
            names = [name for name, _, _ in routes.steps_for(firmware, source, module)]
        except ValueError:
            continue
        if step in names:
            numbers.add(names.index(step) + 1)
    if len(numbers) != 1:
        raise ValueError(f"{step} is stage {sorted(numbers) or 'none'} of the routes from {source}, not one stage")
    return numbers.pop()


def with_stages(family: str, scenario: dict[str, Any], answers: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """`answers`, each stage a `when` names by its step given its number (STAGE_OF)."""
    return [{**answer, "when": STAGE_OF.sub(lambda found: str(stage_of(family, scenario, found.group(1))),
                                            answer["when"])} if "when" in answer else answer for answer in answers]


def scenarios() -> dict[str, tuple[str, dict[str, Any]]]:
    """Every scenario, by name: its family's, and what its file says, each
    run's answers with the shared ones (with_shared), its stages numbered
    (with_stages)."""
    found = {}
    for family in ENGINES:
        for path in sorted(engine(family).SCENARIOS.glob("*.json")):
            scenario = json.loads(path.read_text(encoding="utf-8"))
            for run in (scenario, *([scenario["again"]] if "again" in scenario else [])):
                run["answers"] = with_stages(family, scenario, with_shared(run.get("answers", [])))
            found[path.stem] = (family, scenario)
    return found


# ---------------------------------------------------------------- judging


def screen_at(raw: bytes, upto: int, size: tuple[int, int] = SIZE) -> unattended_run.Screen:
    screen = unattended_run.Screen(*size)
    screen.feed(codecs.decode(raw[:upto], "utf-8", errors="replace"))
    return screen


def question_problems(screen: unattended_run.Screen, wrapped_before: int) -> list[str]:
    """What is wrong with the screen as a question was answered."""
    problems = []
    rows = [row for row in screen.render(colour=False).splitlines() if row.strip()]
    asked = unattended_run.question(screen)
    if "(q to quit)" not in asked:
        problems.append(f"no (q to quit) at {asked.strip().splitlines()[-1].strip()[:60]!r}")
    if screen.wrapped > wrapped_before:
        problems.append("a row the terminal wrapped itself")
    since = max((index for index, row in enumerate(rows) if unattended_run.STAGE_ROW.match(row)), default=-1)
    shown = [row.split("(q to quit)")[0].strip() for row in rows[since + 1:] if "(q to quit)" in row]
    twice = sorted({question for question in shown if shown.count(question) > 1})
    if twice:
        problems.append(f"shown twice: {twice[0][:60]!r}")
    return problems


def judge(scenario: dict[str, Any], raw: bytes, answers: list[dict[str, Any]], code: int,
          size: tuple[int, int] = SIZE, result: str | None = None, clipboard: str | None = None,
          stopped_at: int | None = None) -> list[str]:
    """The verdicts of a run, from its recording (screen.raw), the answers as
    the recorder kept them (answers.json, with typed_at), its exit code, its
    report's Result (result.txt), what it put on the clipboard
    (clipboard.txt; "" for nothing, None where that is not known) and, for
    a run its --timeout stopped, how much it had written then
    (stopped-at.txt): empty for a PASS."""
    expect = scenario.get("expect", {})
    verdicts = []
    final = screen_at(raw, len(raw), size)
    text = final.render(colour=False)
    # A run stopped by its timeout takes the question it waited at off the
    # screen as it stops: seen, only "exit 143" said why one hung 20 minutes.
    asked = unattended_run.question(final if stopped_at is None else screen_at(raw, stopped_at, size))
    if unattended_run.waiting(asked) and "(q to quit)" in asked:
        waiting = next(row for row in reversed(asked.splitlines()) if "(q to quit)" in row)
        verdicts.append(f"FAIL-UNANSWERED: {waiting.strip()[:70]!r}")
    if code != expect.get("exit", 0):
        verdicts.append(f"FAIL-RESULT: exit {code}, not {expect.get('exit', 0)}")
    if expect.get("result") and not (result or "").startswith(expect["result"]):
        verdicts.append(f"FAIL-RESULT: Result {result or 'none'!r}, not {expect['result']!r}")
    # The recorder keeps the answers it was given, in their order: paired by
    # place, as two can say the same (a password typed again, each judged apart).
    for answer, item in zip(answers, scenario["answers"], strict=True):
        if not answer["typed_at"] and not item.get("optional"):
            verdicts.append(f"FAIL-UNUSED: {answer['when']!r}")
        for why in answer.get("failed", []):
            verdicts.append(f"FAIL-ANSWER: {answer['when']!r}: {why}")
        for at in answer["typed_at"] if item.get("shows") or item.get("never") else []:
            shown = screen_at(raw, at, size).render(colour=False)
            verdicts += [f"FAIL-SCREEN: not shown at {answer['when']!r}: {wanted!r}"
                         for wanted in item.get("shows", []) if not re.search(wanted, shown, re.M)]
            verdicts += [f"FAIL-SCREEN: shown at {answer['when']!r}: {unwanted!r}"
                         for unwanted in item.get("never", []) if re.search(unwanted, shown, re.M)]
    wrapped = 0
    # A key typed anywhere (a Ctrl-C as a stage shows) answers no question.
    for at in sorted(at for answer in answers if not answer.get("anywhere") for at in answer["typed_at"]):
        screen = screen_at(raw, at, size)
        for problem in question_problems(screen, wrapped):
            verdicts.append(f"FAIL-QUESTION: {problem}")
        wrapped = screen.wrapped
    if expect.get("screen", True):
        verdicts += [f"FAIL-SCREEN: {problem}" for problem in unattended_run.screen_problems(text, clipboard, size[1])]
        if final.wrapped > wrapped:
            verdicts.append("FAIL-SCREEN: a row the terminal wrapped itself, after the last answer")
    for unwanted in expect.get("never", []):
        seen = [screen_at(raw, at, size).render(colour=False) for answer in answers for at in answer["typed_at"]]
        if any(re.search(unwanted, shown, re.M) for shown in [*seen, text]):
            verdicts.append(f"FAIL-SCREEN: shown: {unwanted!r}")
    for wanted in expect.get("shows", []):
        if not re.search(wanted, text, re.M):
            verdicts.append(f"FAIL-SCREEN: not shown: {wanted!r}")
    for left in expect.get("gone", []):
        if re.search(left, text, re.M):
            verdicts.append(f"FAIL-SCREEN: left on the screen: {left!r}")
    return verdicts


# ---------------------------------------------------------------- running


# How long the API beside the emulator holds an `api_links` scenario's
# /v1/wanted for the offer sent beside the run (local.mjs's
# AUTOFLASH_LOCAL_WANTED_AFTER_OFFER), which otherwise comes about a second
# after it: many times that, yet well inside the 15 s the tool waits for an
# answer (readout.light_post). An offer later still is NOT-FIRED.
WANTED_AFTER_OFFER = 8


def run_environment(scenario: dict[str, Any], family: str, mac: str | None) -> dict[str, str]:
    """The environment a scenario's run goes on in, in either chip family -
    run_one gives it to both engines' runs, so a setting cannot reach one
    alone: the API beside the emulator told it has enough of the device's
    product where the scenario says (`api_enough`), as fault_suite.enough,
    and taking offers' links for `api_links`, its /v1/wanted held for the
    offer the run sends beside it, so the readout comes after it; its readout
    sent where nothing answers for `api_down`; and the device's product
    model, for the stub to list it under (AUTOFLASH_EMU_STUB_PRODUCT_MODEL,
    which the Espressif emulator's stub reads; the Beken emulator's lists its
    device's kind's own). Without that, the Espressif stub takes the product
    from this checkout's earlier runs (emu.sh), and on one with none lists no
    product: a readout then sent no model, which the API refused (400)."""
    environment = {name: value for name, value in os.environ.items() if name != "AUTOFLASH_EMU_STUB_OTHERS"}
    product = engine(family).product(mac)
    environment.setdefault("AUTOFLASH_EMU_STUB_PRODUCT_MODEL", product)
    if scenario.get("api_enough"):
        environment["AUTOFLASH_API_ENOUGH"] = product
    # How the API beside it takes offers: as the scenario says, never as this
    # computer's environment happens to (local.mjs takes files unset).
    environment["AUTOFLASH_LOCAL_OFFERED_SEND"] = "links" if scenario.get("api_links") else "files"
    environment.pop("AUTOFLASH_LOCAL_WANTED_AFTER_OFFER", None)
    if scenario.get("api_links"):
        environment["AUTOFLASH_LOCAL_WANTED_AFTER_OFFER"] = str(WANTED_AFTER_OFFER)
    # What a key one engine alone takes sets on its emulator (Engine.KEY_VARIABLES):
    # as the scenario says, never as this computer's environment happens to.
    for each in ENGINES:
        for key, name in engine(each).KEY_VARIABLES.items():
            environment.pop(name, None)
            if each == family and scenario.get(key):
                environment[name] = scenario[key]
    # The report's wait held for a Ctrl-C (report.HOLD_REPORT) where the
    # scenario says, so a key it types there lands before the wait is over.
    environment.pop(report.HOLD_REPORT, None)
    if scenario.get("hold_report"):
        environment[report.HOLD_REPORT] = str(HOLD_REPORT_FOR)
    if scenario.get("account"):
        # The account's other devices, made up, for the stub to list beside the
        # device (emu.sh, beken-emu.sh device): one of stub_cloud.accounts'.
        listed = attended_common.RESULTS / "accounts" / f"{scenario['account']}.json"
        listed.parent.mkdir(parents=True, exist_ok=True)
        listed.write_text(json.dumps(accounts.ACCOUNTS[scenario["account"]], indent=1) + "\n", encoding="utf-8")
        environment["AUTOFLASH_EMU_STUB_OTHERS"] = str(listed)
    return environment | api_environment(scenario)


def api_environment(scenario: dict[str, Any]) -> dict[str, str]:
    """An `api_down` scenario's readout sent to API_DOWN, in either family,
    with no API beside the emulator (attended_common.api_options)."""
    return {"AUTOFLASH_READOUT_URL": API_DOWN} if scenario.get("api_down") else {}


def firmware_at_start(scenario: dict[str, Any]) -> str | None:
    """The firmware other than Sonoff's the device runs as the scenario's run
    starts (detect.NAMES' key) - converted by `prep`, or a saved device on it
    (`start`) - whose readout is its first stage alone; None for Sonoff's."""
    converted = [action[1] for action in scenario.get("prep", []) if isinstance(action, list) and action[0] == "convert"]
    named = converted[-1] if converted else scenario.get("start", "fresh")
    return next((firmware for firmware in ("tasmota", "esphome", "openbeken") if firmware in named), None)


def requests_made(state: Path) -> int:
    """How long the API's requests.log beside emulator `state` is: what a run
    adds after it is that run's (readout_verdicts)."""
    requests = state / "api/requests.log"
    return requests.stat().st_size if requests.exists() else 0


def reads_every_device(scenario: dict[str, Any]) -> bool:
    """Whether a readout scenario reads out every device in its `account`:
    asked so with --all, or by the last answer to the device question
    choosing its first option - else it reads out the one device chosen."""
    if not scenario.get("account"):
        return False
    if "--all" in scenario.get("args", []):
        return True
    chosen = [answer["type"].strip() for answer in scenario.get("answers", [])
              if answer.get("when") == CHOOSE_READOUT and "type" in answer]
    return bool(chosen) and chosen[-1] == "1"


def readout_verdicts(scenario: dict[str, Any], family: str, state: Path, since: float, code: int,
                     folder: Path, product: str, prefix: str = "", asked: int = 0) -> list[str]:
    """A readout's other side, after its run (begun at `since`): what the API
    beside the emulator was asked and kept, judged as the fault suites judge
    it (fault_verdicts.readout_api_problems) and kept in `folder` as
    `prefix`api/, as the next run starts it afresh; or for an `api_down`
    scenario's, the readout kept for later, whole; for an `api_links` one,
    the offer the run sent before it too (own_offer_problems). [] for nothing
    wrong, and for a run that is not a readout."""
    if scenario.get("command") != "readout":
        return []
    # A readout's runs alone: not a conversion `prep` made first.
    first = f"--- Stage 1 - {readout.STAGES[0][1]}"
    logs = sorted((log.stat().st_mtime, log) for log in (state / "work/captures/devices").glob("*/runs/*/run.log")
                  if log.stat().st_mtime >= since and first in log.read_text(encoding="utf-8", errors="replace"))
    if not logs:
        return ["FAIL-NOT-ASKED: the readout left no run log"]
    # Each readout of the sitting ("What next": read out another) in a run folder of its own.
    run = "\n".join(fault_verdicts.last_run(log.read_text(encoding="utf-8", errors="replace")) for _, log in logs)
    kept = sorted(path for _, log in logs for path in log.parent.glob("readout*.tar"))
    if scenario.get("api_down"):
        if not kept:
            return ["FAIL-READOUT: not sent, and not kept"]
        missing = fault_verdicts.readout_problems(kept[-1].read_bytes(), family)
        return [f"FAIL-READOUT: the readout kept: {'; '.join(missing)}"] if missing else []
    api = folder / f"{prefix}api"
    shutil.rmtree(api, ignore_errors=True)
    if (state / "api").is_dir():
        shutil.copytree(state / "api", api)
    else:
        api.mkdir()
    if (state / "api-server.out").exists():   # what the API said: an error that stopped it shows there
        shutil.copyfile(state / "api-server.out", api / "api-server.out")
    # This run's requests alone: an S61's API goes on between a scenario's runs
    # (`asked` its log's length before), an S60's starts afresh for each.
    requests = api / "requests.log"
    if requests.exists() and requests.stat().st_size >= asked:
        requests.write_bytes(requests.read_bytes()[asked:])
    # A readout of every device: the account's, and the device; else each of
    # the sitting's readouts of the device alone.
    readouts = len(accounts.ACCOUNTS[scenario["account"]]) + 1 if reads_every_device(scenario) else len(logs)
    runs = firmware_at_start(scenario)
    problems, _ = fault_verdicts.readout_api_problems(run, code == 0, api, readouts, product, family,
                                                      [path.name for path in kept], runs)
    if scenario.get("api_links"):
        problems += fault_verdicts.own_offer_problems(api, product)
    return [f"{verdict}: {why}" for verdict, why in problems]


def judged(scenario: dict[str, Any], folder: Path, code: int, recording: Path | None,
           prefix: str = "") -> list[str]:
    """A run's verdicts, its recording kept in `folder` (names `prefix`ed)."""
    if recording is None or not (recording / "screen.raw").exists():
        return [f"HARNESS: no run to judge (exit {code}); see harness.log"]
    for item in ("screen.raw", "screen.txt", "answers.json", "result.txt", "clipboard.txt", "stopped-at.txt"):
        (folder / f"{prefix}{item}").unlink(missing_ok=True)
        if (recording / item).exists():
            shutil.copyfile(recording / item, folder / f"{prefix}{item}")
    size = tuple(int(part) for part in attended_common.size(scenario).split("x"))
    result, copied = folder / f"{prefix}result.txt", folder / f"{prefix}clipboard.txt"
    # The recorder's stand-in keeps what was copied: no file, nothing was.
    stopped = folder / f"{prefix}stopped-at.txt"
    return judge(scenario, (folder / f"{prefix}screen.raw").read_bytes(),
                 json.loads((folder / f"{prefix}answers.json").read_text(encoding="utf-8")), code, size,
                 result.read_text(encoding="utf-8").strip() if result.exists() else None,
                 copied.read_text(encoding="utf-8") if copied.exists() else "",
                 int(stopped.read_text(encoding="utf-8")) if stopped.exists() else None)


def overall(verdicts: list[str]) -> str:
    """A scenario's one verdict, from all its runs' (judged, readout_verdicts):
    PASS for none; EMULATOR-STOPPED where its emulator stopped by itself, as in
    the fault suites (fault_verdicts.stopped_verdict); NOT-FIRED where the case
    was not tried, whatever else was found, as in the fault suites; else the
    first."""
    if not verdicts:
        return "PASS"
    if any(verdict.startswith(f"{fault_verdicts.EMULATOR_STOPPED}:") for verdict in verdicts):
        return fault_verdicts.EMULATOR_STOPPED
    return "NOT-FIRED" if any(verdict.startswith("NOT-FIRED:") for verdict in verdicts) else verdicts[0].split(":")[0]


# How much of the serial output of an emulator that stopped by itself is kept, its end (bytes).
SERIAL_KEPT = 300_000


def run_one(n: int, name: str, family: str, scenario: dict[str, Any], results: Path, mac: str,
            workers: int = 1, rerun: bool = False) -> str:
    """The scenario run and judged on emulator `n`: its verdict kept in its
    batch's `results` folder (record), and its result line."""
    folder = results / name
    folder.mkdir(parents=True, exist_ok=True)
    on = engine(family)
    started, since = time.monotonic(), time.time()
    state, product, stops = on.state(n), on.product(mac), on.stops(n)
    # A scenario's first run starts its API afresh (the device's state made anew,
    # or copied from a saved one); its `again` shares the first's where the
    # engine keeps it between them (Engine.API_KEPT_BETWEEN_RUNS).
    try:
        code, recording = on.run(n, scenario, folder, mac, run_environment(scenario, family, mac))
    except Exception as exc:  # noqa: BLE001 - one scenario's trouble is its own; the rest go on
        code, recording = 125, None
        harness_failed(folder, exc)
        on.stop(n)
    verdicts = judged(scenario, folder, code, recording)
    if recording is not None:
        verdicts += readout_verdicts(scenario, family, state, since, code, folder, product)
    if not verdicts and scenario.get("again"):
        since = time.time()
        asked = requests_made(state) if on.API_KEPT_BETWEEN_RUNS else 0
        try:
            code, recording = on.run_again(n, scenario, folder, mac,
                                           run_environment(scenario | scenario["again"], family, mac))
        except Exception as exc:  # noqa: BLE001 - as above
            code, recording = 125, None
            harness_failed(folder, exc)
        again = attended_common.again_of(scenario)
        verdicts = judged(again, folder, code, recording, "again-")
        if recording is not None:
            verdicts += readout_verdicts(again, family, state, since, code, folder, product, "again-", asked)
        verdicts = [f"{verdict.split(':')[0]}: again: {verdict.split(': ', 1)[1]}" for verdict in verdicts]
    on.stop(n)   # what it left running for an `again` not run: the first run did not pass
    if recording is not None and (stopped := stops.look()):
        verdicts += [f"{fault_verdicts.EMULATOR_STOPPED}: {why}" for why in stopped]
        fault_verdicts.keep_log(stops.path(), folder / "serial.log", most=SERIAL_KEPT)
    verdict = overall(verdicts)
    # Kept beside every batch's folder, so one not sent goes with the next.
    seconds = round(time.monotonic() - started)
    emulator_stats.attended_run(attended_common.RESULTS, family=family, device=on.device(mac).key, name=name,
                                verdict=verdict, seconds=seconds, workers=workers, rerun=rerun)
    (folder / "verdict.txt").write_text("\n".join(verdicts or ["PASS"]) + "\n", encoding="utf-8")
    row = {"id": name, "family": family, "verdict": verdict, "verdicts": verdicts, "seconds": seconds,
           "instance": n, "finished": datetime.datetime.now().isoformat(timespec="seconds")}
    record(results, row)
    return line_of(row)


# A batch's results, a JSON line for each scenario as it ends, in its folder:
# what a batch run again there leaves out (passed), and how long each took
# (scenario_times, which reads every batch's).
ROWS = "results.jsonl"
_recording = threading.Lock()


def harness_failed(folder: Path, exc: Exception) -> None:
    """What went wrong in the harness itself, kept in the scenario's harness.log."""
    with attended_common.harness_log(folder) as log:
        log.write(f"HARNESS: {type(exc).__name__}: {exc}\n")


def record(results: Path, row: dict[str, Any]) -> None:
    with _recording, open(results / ROWS, "a", encoding="utf-8") as rows:
        rows.write(json.dumps(row) + "\n")


def line_of(row: dict[str, Any]) -> str:
    """A scenario's result line: its verdict, name and time, and under them
    what was found."""
    return (f"{row['verdict']:<16} {row['id']:<28} {row.get('seconds', 0):5.0f}s"
            + "".join(f"\n    {verdict}" for verdict in row.get("verdicts", [])))


def passed(results: Path) -> set[str]:
    """The scenarios whose last run in a batch's folder passed."""
    return {name for name, row in fault_verdicts.latest(results / ROWS).items() if row.get("verdict") == "PASS"}


def suite_roots() -> list[Path]:
    """Where batches' folders are: this computer's, and those kept from other
    machines (scenario_times.kept), for how long each scenario took."""
    results = attended_common.RESULTS
    return [results, *scenario_times.kept(results.parent, results.name)]


def new_results(now: datetime.datetime) -> Path:
    """A batch's own results folder, named for when it began: another batch
    begun the same second (the S61's beside the S60's, say) has that name,
    so this one takes the next free -N after it."""
    name, results = now.strftime("%Y%m%d-%H%M%S"), attended_common.RESULTS
    results.mkdir(parents=True, exist_ok=True)
    for number in range(1, 100):
        folder = results / (name if number == 1 else f"{name}-{number}")
        try:
            folder.mkdir()
            return folder
        except FileExistsError:
            continue
    raise RuntimeError(f"no results folder free for {name} in {results}")


def run_all(chosen: list[str], found: dict[str, tuple[str, dict[str, Any]]], results: Path, mac: str | None,
            workers: int, first: int) -> list[str]:
    """Each chosen scenario not yet passed in `results` (a batch run again
    there carries on), `workers` at once, the longest first
    (scenario_times), each on an emulator of its family numbered from
    `first` that no scenario under way is using; one its skip file names
    (scenario_times.SKIP) as it is about to start is left out. Each waits
    for room on the disk first, as the fault suites' do, and the batch stops,
    saying so, if there is none (disk_space). A result line for each run,
    printed as it comes."""
    earlier = fault_verdicts.latest(results / ROWS)
    done = passed(results)
    todo = [sc["id"] for sc in scenario_times.longest_first([{"id": name} for name in chosen if name not in done],
                                                            scenario_times.times(*suite_roots()))]
    # Both families side by side, an S61's as an S60's: each emulator waits for
    # room as it starts (docs/emulator.md), and the readout once missed with an
    # S61 beside three S60s now looks for its device again (readout.LOOK_FOR).
    planned = {family: sum(1 for name in todo if found[name][0] == family) for family in ENGINES}
    at_once = {family: min(max(1, workers), count) for family, count in planned.items() if count}
    emulator_cap.limit()   # a bad AUTOFLASH_EMULATOR_CORES stops the run here
    for family, count in at_once.items():
        emulator_instances.refuse_taken(family, range(first, first + count))
    # The most cores `workers` at once may need: the costliest scenarios' devices together.
    chip = {family: engine(family).device(mac).chip for family in at_once}
    costliest = sorted((chip[found[name][0]] for name in todo), key=cpu_load.emulator_cores, reverse=True)
    short = cpu_load.cores_short(costliest[:max(1, workers)])
    if short:
        print(short, flush=True)
    free: dict[str, queue.SimpleQueue[int]] = {}
    for family, count in at_once.items():
        emulator_stats.began(attended_common.RESULTS, family=family, suite="attended",
                             device=engine(family).device(mac).key,
                             total=sum(1 for each, _ in found.values() if each == family),
                             planned=planned[family], cloud="stub", workers=count)
        free[family] = queue.SimpleQueue()
        for n in range(first, first + count):
            free[family].put(n)

    stopping, stopped = threading.Event(), []

    def one(name: str) -> str | None:
        if stopping.is_set() or scenario_times.skipped(results, name):
            return None
        if not disk_space.wait_for_room(results, lambda line: print(line, flush=True), stopping):
            if not stopping.is_set():
                stopping.set()
                stopped.append(disk_space.stop_reason(results))
            return None
        family = found[name][0]
        n = free[family].get()
        try:
            with emulator_cap.admitted(family, n, chip[family], stopping) as slot:
                if slot is None:   # the batch was stopped while it waited
                    return None
                return run_one(n, name, *found[name], results, mac, at_once[family], rerun=name in earlier)
        finally:
            free[family].put(n)

    lines = []
    with concurrent.futures.ThreadPoolExecutor(max(1, workers)) as pool:
        for job in concurrent.futures.as_completed([pool.submit(one, name) for name in todo]):
            line = job.result()
            if line is not None:
                lines.append(line)
                print(line, flush=True)
    if stopped:
        print(f"batch stopped before its end: {stopped[0]}", flush=True)
    return lines


def main() -> int:
    emulator_stats.mark("attended")   # its runs not taken for ones by hand
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["list", "run", "share"])
    parser.add_argument("names", nargs="*", help="run: the scenarios to run (default: all); share: the file "
                        "of names to share out, then how many emulators each machine runs")
    parser.add_argument("--workers", type=int, default=1, help="scenarios at once, each on an emulator of its own")
    parser.add_argument("--first-instance", type=int, default=FIRST_INSTANCE,
                        help="the first emulator instance it uses, one more for each worker")
    parser.add_argument("--device", help="the backed-up S60 the Espressif scenarios start from, its MAC "
                        "as emu.sh --device takes it")
    parser.add_argument("--file", help="run: the scenarios named in this file, one a line (as list and share "
                        "write them)")
    parser.add_argument("--results", type=Path, help="run: the batch's results folder, where one run there "
                        "before is carried on (default: a new one in captures/emulation/attended/)")
    parser.add_argument("--times-from", action="append", default=[], type=Path, metavar="DIR",
                        help="share: another machine's attended folder, copied here, for how long its scenarios "
                        "took")
    args = parser.parse_args()
    found = scenarios()
    if args.command == "list":
        for name, (family, scenario) in found.items():
            print(f"{name:<28} {family:<10} {scenario.get('about', '')}")
        return 0
    if args.command == "share":
        if len(args.names) < 2 or not all(number.isdigit() for number in args.names[1:]):
            parser.error("share needs the names' file and each machine's emulators: share all.txt 4 8 8")
        try:
            for line in scenario_times.write_shares(args.names[0], [int(number) for number in args.names[1:]],
                                                    ({"id": name} for name in found),
                                                    scenario_times.times(*suite_roots(), *args.times_from)):
                print(line)
        except ValueError as exc:
            parser.error(str(exc))
        return 0
    chosen = (scenario_times.read_ids(args.file) if args.file else []) + args.names or list(found)
    unknown = [name for name in chosen if name not in found]
    if unknown:
        parser.error(f"no such scenario: {', '.join(unknown)}")
    if not args.device and any(engine(found[name][0]).NEEDS_DEVICE for name in chosen):
        parser.error("an S60's scenarios need --device: the backed-up device the emulator runs a copy of")
    results = args.results.resolve() if args.results else new_results(datetime.datetime.now())
    results.mkdir(parents=True, exist_ok=True)
    run_all(chosen, found, results, args.device, args.workers, args.first_instance)
    latest = fault_verdicts.latest(results / ROWS)
    (results / "results.txt").write_text("".join(line_of(row) + "\n" for _, row in sorted(latest.items())),
                                         encoding="utf-8")
    print(emulator_stats.send(attended_common.RESULTS), flush=True)
    print(f"Results: {shown(results)}/results.txt")
    return 0 if all(latest.get(name, {}).get("verdict") == "PASS" for name in chosen) else 1


def shown(path: Path) -> Path:
    """`path` as said on the screen: from the checkout, where it is in it."""
    return path.relative_to(ROOT) if path.is_relative_to(ROOT) else path


if __name__ == "__main__":
    raise SystemExit(main())
