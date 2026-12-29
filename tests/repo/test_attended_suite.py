"""The attended runs' harness (tools/repo/attended_suite.py): each
scenario's answers still answer questions the tool asks, a run is judged
from its recording as it should be - here with recordings made up, as a
terminal would have them - and both families' engines are driven alike.
Each engine's own: tests/espressif/emulator/test_attended_engine.py,
tests/beken/emulator/test_attended_engine.py."""
import ast
import io
import itertools
import json
import re
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from tests.repo.emulator_fakes import STOPPED_SAID, STOPPED_WHY
from tools.beken.emulator import attended_engine as beken_engine
from tools.espressif.emulator import attended_engine as espressif_engine
from tools.espressif.emulator.esp8266 import attended_engine as esp8266_engine
from tools.repo import attended_common, attended_suite, saved_starts, suite_coverage

ROOT = Path(__file__).resolve().parents[2]
HINT = "\x1b[2m(q to quit)\x1b[0m"
_DEVICES = []


def setUpModule():
    """The devices the suite runs, as no checkout under test has them: an S60
    copy, whatever its made-up record says (saved_starts.device_kind, which
    tests/repo/test_saved_starts.py tries), and the Beken suite's device
    under a made-up MAC, its public dump not fetched."""
    from tools.autoflash import kinds
    from tools.beken.emulator import fault_suite as beken_suite
    _DEVICES[:] = [mock.patch.object(saved_starts, "device_kind", return_value=kinds.SONOFF_S60),
                   mock.patch.object(beken_suite, "device_mac", return_value="12:34:56:ab:cd:ef")]
    for patch in _DEVICES:
        patch.start()


def tearDownModule():
    for patch in _DEVICES:
        patch.stop()


def recording(*parts: str) -> tuple[bytes, list[int]]:
    """screen.raw of made-up parts, and where each "|" between them was:
    where an answer was typed."""
    raw, marks = b"", []
    for part in parts:
        if part == "|":
            marks.append(len(raw))
        else:
            raw += part.replace("\n", "\r\n").encode()
    return raw, marks


class JudgeTests(unittest.TestCase):
    SCENARIO = {"answers": [{"when": "Which firmware", "type": "1\r"}],
                "expect": {"exit": 0, "result": "Converted"}}

    def judge(self, raw, marks, code=0, scenario=None, answers=None, result="Converted", clipboard=None):
        scenario = scenario or self.SCENARIO
        answers = answers or [{"when": item["when"], "type": item["type"], "typed_at": marks[i:i + 1]}
                              for i, item in enumerate(scenario["answers"])]
        return attended_suite.judge(scenario, raw, answers, code, result=result, clipboard=clipboard)

    def test_a_run_as_it_should_be_passes(self):
        raw, marks = recording(" Stage 1 - Choosing the firmware - Underway\n\n     1. Tasmota\n",
                               f" Which firmware would you like {HINT}: ", "|", "1\n",
                               "\x1b[1F\x1b[2K" * 4, " Stage 1 - Choosing the firmware - Complete\n\n",
                               " Conversion complete!\n")
        self.assertEqual(self.judge(raw, marks), [])

    def test_a_line_that_should_be_gone_by_the_end_may_show_before(self):
        scenario = {**self.SCENARIO, "expect": {**self.SCENARIO["expect"], "gone": ["Are you sure"]}}
        shown, marks = recording(" Are you sure\n", "\x1b[1F\x1b[2K", f" Which firmware would you like {HINT}: ",
                                 "|", "1\n", " Conversion complete!\n")
        self.assertEqual(self.judge(shown, marks, scenario=scenario), [])
        left, marks = recording(f" Which firmware would you like {HINT}: ", "|", "1\n", " Are you sure\n")
        self.assertIn("FAIL-SCREEN: left on the screen: 'Are you sure'", self.judge(left, marks, scenario=scenario))

    def test_a_question_without_the_hint_or_shown_twice_is_a_question_fault(self):
        raw, marks = recording(" Which firmware would you like: ", "|", "1\n")
        self.assertIn("FAIL-QUESTION: no (q to quit) at 'Which firmware would you like:'",
                      self.judge(raw, marks))
        raw, marks = recording(f" Which firmware would you like {HINT}: 9\n",
                               f" Which firmware would you like {HINT}: ", "|", "1\n")
        self.assertTrue(any("shown twice" in verdict for verdict in self.judge(raw, marks)))

    def test_a_row_the_terminal_wrapped_is_a_question_fault(self):
        raw, marks = recording(" " + "x" * 130 + "\n", f" Which firmware would you like {HINT}: ", "|")
        self.assertIn("FAIL-QUESTION: a row the terminal wrapped itself", self.judge(raw, marks))

    def test_a_question_left_waiting_unanswered_and_an_answer_never_typed(self):
        raw, _ = recording(f" Which firmware would you like {HINT}: 1\n", f" Type PROCEED to go ahead {HINT}: ")
        verdicts = self.judge(raw, [], code=124)
        self.assertIn("FAIL-UNANSWERED: 'Type PROCEED to go ahead (q to quit):'", verdicts)
        self.assertIn("FAIL-UNUSED: 'Which firmware'", verdicts)
        self.assertIn("FAIL-RESULT: exit 124, not 0", verdicts)

    def test_a_question_its_timeout_took_off_the_screen_is_found_unanswered(self):
        raw, _ = recording(f" Which firmware would you like {HINT}: ")
        stopped_at = len(raw)
        raw += "\r\x1b[2K Stage 3 - Choosing the firmware - Stopped\n".encode()
        scenario = {"answers": [], "expect": {"exit": 143}}
        self.assertEqual(self.judge(raw, [], code=143, scenario=scenario), [])
        self.assertEqual(attended_suite.judge(scenario, raw, [], 143, stopped_at=stopped_at),
                         ["FAIL-UNANSWERED: 'Which firmware would you like (q to quit):'"])

    def test_an_optional_answer_need_not_be_typed(self):
        scenario = {"answers": [{"when": "Use it anyway", "type": "y\r", "optional": True}], "expect": {}}
        self.assertEqual(self.judge(b" done\r\n", [], scenario=scenario), [])

    def test_the_report_must_say_what_was_expected(self):
        raw, _ = recording(" Sonoff's firmware could not be put back, so the device is back on ESPHome.\n")
        scenario = {"answers": [], "expect": {"result": "Converted"}}
        self.assertEqual(self.judge(raw, [], scenario=scenario, result="Put back on ESPHome"),
                         ["FAIL-RESULT: Result 'Put back on ESPHome', not 'Converted'"])
        self.assertEqual(self.judge(raw, [], scenario=scenario, result=None),   # a run that made no report
                         ["FAIL-RESULT: Result 'none', not 'Converted'"])

    def test_a_key_typed_anywhere_answers_no_question(self):
        scenario = {"answers": [{"when": "Stage 4", "type": "\x03", "anywhere": True}], "expect": {}}
        raw, marks = recording(" Stage 4 - Leaving Tasmota - Underway\n", "|")
        answers = [{"when": "Stage 4", "type": "\x03", "typed_at": marks, "anywhere": True}]
        self.assertEqual(self.judge(raw, marks, scenario=scenario, answers=answers), [])

    def test_an_answer_that_switches_the_device_or_signals_the_run_is_judged_too(self):
        scenario = {"answers": [{"when": "Stage 8", "power": "off", "anywhere": True},
                                {"when": "Which firmware", "signal": "TERM", "optional": True}], "expect": {}}
        raw, marks = recording(" Stage 8 - Installing interim firmware - Underway\n", "|")
        answers = [{"when": "Stage 8", "type": "", "typed_at": marks, "anywhere": True, "power": "off"},
                   {"when": "Which firmware", "type": "", "typed_at": [], "signal": "TERM"}]
        self.assertEqual(self.judge(raw, marks, scenario=scenario, answers=answers), [])
        answers[0]["typed_at"] = []
        self.assertEqual(self.judge(raw, marks, scenario=scenario, answers=answers), ["FAIL-UNUSED: 'Stage 8'"])

    def test_an_answer_that_failed_to_act_is_an_answer_fault(self):
        scenario = {"answers": [{"when": "setup network", "wifi": "join", "anywhere": True}], "expect": {}}
        raw, marks = recording(" Join the device's setup network\n", "|")
        answers = [{"when": "setup network", "type": "", "typed_at": marks, "anywhere": True, "wifi": "join",
                    "failed": ["wifi join: No network of the device's own is on the air."]}]
        self.assertEqual(self.judge(raw, marks, scenario=scenario, answers=answers),
                         ["FAIL-ANSWER: 'setup network': wifi join: No network of the device's own is on the air."])

    def test_how_the_run_ended_is_judged_with_what_it_copied(self):
        # unattended_run.end_problems, on the screen it ended on.
        scenario = {"answers": [], "expect": {}}
        report = (" FAILED: the device did not answer\n\n     Liberator: 3.0.0\n     OS:        Ubuntu\n\n"
                  " If it should not have stopped, please open an issue here:\n"
                  "     https://firmwareliberator.com/issues\n     Report ID: 0123456789abcdef\n"
                  "     This report is on your clipboard.\n\n This run's log:\n     run.log\n")
        raw, _ = recording(report)
        copied = "Liberator: 3.0.0\nReport ID: 0123456789abcdef\n"
        self.assertEqual(self.judge(raw, [], scenario=scenario, clipboard=copied), [])
        self.assertEqual(self.judge(raw, [], scenario=scenario, clipboard=""),
                         ["FAIL-SCREEN: said its report is on the clipboard, and nothing was put there"])

    def test_a_line_the_scenario_wants_shown_must_be_on_the_final_screen(self):
        scenario = {"answers": [], "expect": {"shows": [r"^ *Not needed: +1$"]}}
        raw, _ = recording(" Nothing was read out.\n")
        self.assertEqual(self.judge(raw, [], scenario=scenario),
                         ["FAIL-SCREEN: not shown: '^ *Not needed: +1$'"])

    def test_a_line_an_answer_wants_shown_must_be_on_the_screen_as_it_is_typed(self):
        # As why the answer before it was not taken: gone again by the end.
        scenario = {"answers": [{"when": "Account", "type": "123\r"},
                                {"when": "Account", "type": "a@b.example\r", "shows": ["^ *! Hint: "]}],
                    "expect": {}}
        for said, verdicts in ((" ! Hint: a phone number needs its country code\n", []),
                               ("", ["FAIL-SCREEN: not shown at 'Account': '^ *! Hint: '"])):
            with self.subTest(said=said):
                raw, marks = recording(f" Account {HINT}: ", "|", "123\n", "\x1b[1F\x1b[2K", said,
                                       f" Account {HINT}: ", "|", "a@b.example\n", "\x1b[1F\x1b[2K" * 2, " Done\n")
                answers = [{"when": "Account", "type": item["type"], "typed_at": [marks[i]]}
                           for i, item in enumerate(scenario["answers"])]
                self.assertEqual(self.judge(raw, marks, scenario=scenario, answers=answers), verdicts)

    def test_two_answers_alike_are_judged_each_by_its_own_checks(self):
        # The right password typed twice: only the first, after a wrong one,
        # wants why on the screen - and finds it missing, once.
        scenario = {"answers": [{"when": "Password", "type": "wrong\r"},
                                {"when": "Password", "type": "right\r", "shows": ["^ *! Not accepted"]},
                                {"when": "Password", "type": "right\r"}], "expect": {}}
        wipe = "\n\x1b[2J\x1b[H"
        raw, marks = recording(f" Password {HINT}: ", "|", wipe, f" Password {HINT}: ", "|",
                               wipe + " Later\n", f" Password {HINT}: ", "|", wipe + " Done\n")
        answers = [{"when": "Password", "type": item["type"], "typed_at": [marks[i]]}
                   for i, item in enumerate(scenario["answers"])]
        self.assertEqual(self.judge(raw, marks, scenario=scenario, answers=answers),
                         ["FAIL-SCREEN: not shown at 'Password': '^ *! Not accepted'"])

    def test_a_line_an_answer_never_wants_must_be_off_the_screen_as_it_is_typed(self):
        # As a list a key was pressed to clear, gone by the next question.
        scenario = {"answers": [{"when": "Press any key", "type": "x"},
                                {"when": "Which firmware", "type": "1\r", "never": ["^ *You'll need:"]}],
                    "expect": {}}
        for cleared, verdicts in (("\x1b[1F\x1b[2K" * 3, []),
                                  ("", ["FAIL-SCREEN: shown at 'Which firmware': \"^ *You'll need:\""])):
            with self.subTest(cleared=bool(cleared)):
                raw, marks = recording(" You'll need:\n     - This computer\n", f" Press any key {HINT}", "|",
                                       "\r\x1b[2K", cleared, f" Which firmware would you like {HINT}: ", "|", "1\n")
                answers = [{"when": item["when"], "type": item["type"], "typed_at": [marks[i]]}
                           for i, item in enumerate(scenario["answers"])]
                self.assertEqual(self.judge(raw, marks, scenario=scenario, answers=answers), verdicts)

    def test_the_recorder_is_given_no_judge_s_keys(self):
        scenario = {"answers": [{"when": "Account", "type": "x\r", "optional": True, "shows": ["Hint"],
                                 "never": ["Hint"]}]}
        with tempfile.TemporaryDirectory() as folder:
            given = json.loads(attended_common.run_answers(scenario, Path(folder)).read_text(encoding="utf-8"))
        self.assertEqual(given, [{"when": "Account", "type": "x\r"}])

    def test_a_line_the_scenario_never_wants_is_found_at_an_answer_or_at_the_end(self):
        scenario = {"answers": [{"when": "Stage 3", "type": "zq", "anywhere": True}], "expect": {"never": ["zq"]}}
        for shown, verdicts in ((" Stage 3 - Choosing the firmware - Underway zq\n", ["FAIL-SCREEN: shown: 'zq'"]),
                                (" Stage 3 - Choosing the firmware - Underway\n", [])):
            with self.subTest(shown=shown):
                # Echoed at one answer, then taken off by the end: found all the same.
                raw, marks = recording(shown, "|", "\x1b[1F\x1b[2K Stage 3 - Choosing the firmware - Complete\n")
                answers = [{"when": "Stage 3", "type": "zq", "typed_at": marks, "anywhere": True}]
                self.assertEqual(self.judge(raw, marks, scenario=scenario, answers=answers), verdicts)

    def test_a_row_the_terminal_wrapped_after_the_last_answer_is_a_screen_fault(self):
        scenario = {"answers": [], "expect": {}}
        raw, _ = recording(" " + "x" * 130 + "\n")
        self.assertEqual(self.judge(raw, [], scenario=scenario),
                         ["FAIL-SCREEN: a row the terminal wrapped itself, after the last answer"])


class RunTests(unittest.TestCase):
    def test_two_batches_begun_the_same_second_have_a_results_folder_each(self):
        # Seen: an S61 batch and an S60 one started together, and the second
        # stopped at once on the first's folder (FileExistsError).
        import datetime
        import tempfile
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(attended_common, "RESULTS", Path(tmp)):
            now = datetime.datetime(2026, 11, 17, 23, 43, 9)
            first, second = attended_suite.new_results(now), attended_suite.new_results(now)
        self.assertEqual((first.name, second.name), ("20261117-234309", "20261117-234309-2"))

    def test_the_api_has_enough_of_the_devices_product_where_the_scenario_says(self):
        from unittest import mock
        with mock.patch("tools.autoflash.records.read_device", return_value={"product_model": "s60tpg"}):
            environment = attended_suite.run_environment({"api_enough": True}, "espressif", "12:34:56:ab:cd:ef")
            self.assertEqual(environment["AUTOFLASH_API_ENOUGH"], "S60TPG")
            with mock.patch.dict("os.environ", {}, clear=False):
                import os
                os.environ.pop("AUTOFLASH_API_ENOUGH", None)
                self.assertNotIn("AUTOFLASH_API_ENOUGH", attended_suite.run_environment({}, "espressif", "12:34:56:ab:cd:ef"))

    def test_the_api_takes_links_where_the_scenario_says_and_files_otherwise_in_either_family(self):
        with mock.patch("tools.autoflash.records.read_device", return_value={}), \
                mock.patch.dict("os.environ", {"AUTOFLASH_LOCAL_OFFERED_SEND": "links"}):
            for family in attended_suite.ENGINES:
                with self.subTest(family=family):
                    self.assertEqual(attended_suite.run_environment({"api_links": True}, family, None)
                                     ["AUTOFLASH_LOCAL_OFFERED_SEND"], "links")
                    self.assertEqual(attended_suite.run_environment({}, family, None)
                                     ["AUTOFLASH_LOCAL_OFFERED_SEND"], "files")

    def test_an_api_links_scenarios_wanted_is_held_for_its_offer_and_no_other_scenarios_in_either_family(self):
        with mock.patch("tools.autoflash.records.read_device", return_value={}), \
                mock.patch.dict("os.environ", {"AUTOFLASH_LOCAL_WANTED_AFTER_OFFER": "99"}):
            for family in attended_suite.ENGINES:
                with self.subTest(family=family):
                    self.assertEqual(attended_suite.run_environment({"api_links": True}, family, None)
                                     ["AUTOFLASH_LOCAL_WANTED_AFTER_OFFER"], str(attended_suite.WANTED_AFTER_OFFER))
                    self.assertNotIn("AUTOFLASH_LOCAL_WANTED_AFTER_OFFER", attended_suite.run_environment({}, family, None))

    def test_the_report_held_for_a_ctrl_c_where_the_scenario_says_in_either_family(self):
        # Never as this computer's environment happens to; and passed into
        # each family's emulated computer, where the tool runs.
        from tools.autoflash import report
        with mock.patch("tools.autoflash.records.read_device", return_value={}), \
                mock.patch.dict("os.environ", {report.HOLD_REPORT: "9"}):
            for family in attended_suite.ENGINES:
                with self.subTest(family=family):
                    self.assertEqual(attended_suite.run_environment({"hold_report": True}, family, None)
                                     [report.HOLD_REPORT], str(attended_suite.HOLD_REPORT_FOR))
                    self.assertNotIn(report.HOLD_REPORT, attended_suite.run_environment({}, family, None))
        self.assertIn(f"-e {report.HOLD_REPORT}", (ROOT / "tools/repo/emulator-room.sh").read_text(encoding="utf-8"))
        # The bekensim emulators' computers are given them as emulated_computer sets them up.
        room = (ROOT / "tools/repo/emulator-room.sh").read_text(encoding="utf-8")
        self.assertIn('${TOOL_HOOKS_ENV[@]+"${TOOL_HOOKS_ENV[@]}"}', room.split("COMPUTER_OPTIONS=(", 1)[1])
        for script, given in (("tools/espressif/emulator/unattended-test.sh", '${TOOL_HOOKS_ENV[@]+"${TOOL_HOOKS_ENV[@]}"}'),
                              ("tools/beken/emulator/beken-emu.sh", "emulated_computer "),
                              ("tools/espressif/emulator/esp8266/esp8266-emu.sh", "emulated_computer ")):
            text = (ROOT / script).read_text(encoding="utf-8")
            self.assertIn(given, text, script)
            self.assertIn("tools/repo/emulator-room.sh", text, script)

    def test_a_readout_where_the_api_is_down_goes_where_nothing_answers_with_no_api_started(self):
        from unittest import mock
        scenario = {"command": "readout", "api_down": True}
        with mock.patch("tools.autoflash.records.read_device", return_value={}):
            self.assertEqual(attended_suite.run_environment(scenario, "espressif", "12:34:56:ab:cd:ef")["AUTOFLASH_READOUT_URL"],
                             attended_suite.API_DOWN)
        self.assertEqual(attended_common.api_options(scenario), ["--no-api"])
        self.assertEqual(attended_suite.api_environment({"command": "readout"}), {})
        self.assertEqual(attended_common.api_options({"command": "readout"}), [])

    def test_an_accounts_other_devices_reach_either_familys_stub(self):
        import json
        import tempfile
        from tools.ewelink.stub_cloud import accounts
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(attended_common, "RESULTS", Path(tmp)), \
                mock.patch("tools.autoflash.records.read_device", return_value={}):
            for family in attended_suite.ENGINES:
                with self.subTest(family=family):
                    environment = attended_suite.run_environment({"account": "mixed"}, family, None)
                    listed = Path(environment["AUTOFLASH_EMU_STUB_OTHERS"])
                    self.assertEqual(json.loads(listed.read_text(encoding="utf-8")), accounts.ACCOUNTS["mixed"])
                    with mock.patch.dict("os.environ", {"AUTOFLASH_EMU_STUB_OTHERS": str(listed)}):
                        self.assertNotIn("AUTOFLASH_EMU_STUB_OTHERS", attended_suite.run_environment({}, family, None))

    def test_the_stub_lists_the_device_under_its_product_on_a_checkout_with_no_runs(self):
        # Seen on a fresh checkout: the stub listed no product, and the readout
        # of readout-then-not-needed was refused by the API (400) for no model.
        from unittest import mock
        with mock.patch("tools.autoflash.records.read_device", return_value={}), \
                mock.patch.dict("os.environ", {}, clear=False):
            import os
            os.environ.pop("AUTOFLASH_EMU_STUB_PRODUCT_MODEL", None)
            environment = attended_suite.run_environment({}, "espressif", "12:34:56:ab:cd:ef")
        self.assertEqual(environment["AUTOFLASH_EMU_STUB_PRODUCT_MODEL"], "S60TPG")



class AgainTests(unittest.TestCase):
    """A scenario can be run again on the device as its first run left it, in
    either family (Engine.run_again): an S61's device left running for that,
    and stopped once it is done, or not needed."""

    def run_one(self, first_passes, again_raises=False):
        calls = []
        scenario = {"answers": [], "expect": {}, "again": {"answers": [], "expect": {}}}

        def again(*_args):
            calls.append("again")
            if again_raises:
                raise RuntimeError("again broke")
            return 0, Path("r")
        with tempfile.TemporaryDirectory() as results, \
                mock.patch.object(beken_engine, "run", lambda *a: calls.append("first") or (0, Path("r"))), \
                mock.patch.object(beken_engine, "run_again", again), \
                mock.patch.object(attended_suite, "harness_failed"), \
                mock.patch.object(attended_suite, "judged", return_value=[] if first_passes else ["FAIL-RESULT: x"]), \
                mock.patch.object(attended_suite, "readout_verdicts", return_value=[]), \
                mock.patch.object(beken_engine, "stop", lambda n: calls.append("stopped")), \
                mock.patch.object(attended_suite.emulator_stats, "attended_run"):
            attended_suite.run_one(61, "s61-x", "beken", scenario, Path(results), None)
        return calls

    def test_it_is_run_again_then_stopped(self):
        self.assertEqual(self.run_one(True), ["first", "again", "stopped"])

    def test_an_again_that_raised_stops_its_device_once_at_the_end(self):
        self.assertEqual(self.run_one(True, again_raises=True), ["first", "again", "stopped"])

    def test_a_scenario_whose_emulator_stopped_by_itself_does_not_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp, "serial.log")
            for family, engine in (("beken", beken_engine), ("esp8266", esp8266_engine)):
                log.unlink(missing_ok=True)

                def run(*_args):
                    log.write_text(STOPPED_SAID, encoding="utf-8")
                    return 0, Path("r")
                with self.subTest(family), mock.patch.object(engine, "run", run), \
                        mock.patch.object(engine.ENGINE, "state", return_value=Path(tmp)), \
                        mock.patch.object(attended_suite, "judged", return_value=[]), \
                        mock.patch.object(attended_suite, "readout_verdicts", return_value=[]), \
                        mock.patch.object(engine, "stop"), \
                        mock.patch.object(attended_suite.emulator_stats, "attended_run"):
                    line = attended_suite.run_one(61, family, family, {"answers": []}, Path(tmp, "results"), None)
                self.assertTrue(line.startswith("EMULATOR-STOPPED"), line)
                self.assertTrue(line.endswith(f"\n    EMULATOR-STOPPED: {STOPPED_WHY}"), line)
                self.assertEqual(Path(tmp, "results", family, "serial.log").read_text(encoding="utf-8"), STOPPED_SAID)

    def test_a_first_run_that_failed_is_not_run_again_and_its_device_is_stopped(self):
        self.assertEqual(self.run_one(False), ["first", "stopped"])

class ReadoutVerdictTests(unittest.TestCase):
    """A readout's other side, after its run: what the API beside the emulator
    was asked and kept, or for an api_down scenario, the readout kept whole."""

    WANTED = '2026-11-17T10:00:01.000Z POST /v1/wanted 140 -> 200 {"wanted":true,"held":[]}'
    DIGEST = "a" * 64

    def verdicts(self, scenario, *, requests=(), stored=False, kept=False, whole=(), code=0, family="espressif",
                 offer=()):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            state, folder = Path(tmp, "state"), Path(tmp, "results")
            run = state / "work/captures/devices/12-34-56-ab-cd-ef/runs/1/run.log"
            run.parent.mkdir(parents=True)
            folder.mkdir()
            run.write_text("=== run started ===\n[10:00:00] --- Stage 1 - Querying eWeLink for devices\n"
                           "[10:00:09] --- Stage 7 - Saving the readout\n", encoding="utf-8")
            # A conversion prep made first, not a readout of the sitting.
            converted = state / "work/captures/devices/12-34-56-ab-cd-ef/runs/0/run.log"
            converted.parent.mkdir(parents=True)
            converted.write_text("=== run started ===\n[09:00:00] --- Stage 1 - Confirming prerequisites\n",
                                 encoding="utf-8")
            if kept:
                (run.parent / "readout.tar").write_bytes(b"tar")
            (state / "api").mkdir()
            (state / "api/requests.log").write_text("".join(f"{line}\n" for line in requests), encoding="utf-8")
            if stored:
                (state / f"api/readouts__2026-11-17__{self.DIGEST[:24]}.tar").write_bytes(b"tar")
            with mock.patch.object(attended_suite.fault_verdicts, "readout_problems", return_value=list(whole)), \
                    mock.patch.object(attended_suite.fault_verdicts, "own_offer_problems",
                                      return_value=list(offer)) as self.own_offer:
                found = attended_suite.readout_verdicts(scenario, family, state, 0, code, folder, "S60TPG")
            self.copied = (folder / "api/requests.log").exists()
        return [verdict.split(":")[0] for verdict in found]

    def taken(self):
        return f'2026-11-17T10:00:10.000Z POST /v1/readout 9000 -> 201 {{"id":"2026-11-17-{self.DIGEST[:12]}"}}'

    def test_a_readout_taken_whole_by_the_api_passes_and_what_it_kept_is_kept(self):
        readout = {"command": "readout"}
        for family in ("espressif", "beken"):
            with self.subTest(family=family):
                self.assertEqual(self.verdicts(readout, requests=[self.WANTED, self.taken()], stored=True,
                                               family=family), [])
                self.assertTrue(self.copied)

    def test_one_device_chosen_of_the_accounts_is_judged_as_one_readout(self):
        # Seen: a scenario choosing one of the account's devices judged as a
        # readout of all three, FAIL-NOT-ASKED, as any with an account was.
        chosen = {"command": "readout", "account": "mixed",
                  "answers": attended_suite.with_shared([{"when": attended_suite.CHOOSE_READOUT, "type": "2\r"}])}
        self.assertEqual(self.verdicts(chosen, requests=[self.WANTED, self.taken()], stored=True), [])

    def test_every_device_is_read_out_with_all_or_its_first_option_chosen(self):
        def scenario(*answers, **more):
            return {"account": "mixed", "answers": attended_suite.with_shared(
                [{"when": attended_suite.CHOOSE_READOUT, "type": typed} for typed in answers]), **more}
        self.assertTrue(attended_suite.reads_every_device(scenario(args=["--all"])))
        self.assertTrue(attended_suite.reads_every_device(scenario()))   # the shared answer: 1
        self.assertTrue(attended_suite.reads_every_device(scenario("9\r", "1\r")))
        self.assertFalse(attended_suite.reads_every_device(scenario("1\r", "2\r")))
        self.assertFalse(attended_suite.reads_every_device({"answers": attended_suite.with_shared([])}))

    def test_a_readout_the_api_did_not_get_or_keep_whole_is_found(self):
        readout = {"command": "readout"}
        self.assertEqual(self.verdicts(readout), ["FAIL-NOT-ASKED"])
        self.assertEqual(self.verdicts(readout, requests=[self.WANTED]), ["FAIL-NOT-SENT"])
        self.assertEqual(self.verdicts(readout, requests=[self.WANTED, self.taken()]), ["FAIL-NOT-STORED"])
        self.assertEqual(self.verdicts(readout, requests=[self.WANTED, self.taken()], stored=True,
                                       whole=["no flash.bin.xz"]), ["FAIL-READOUT"])
        self.assertEqual(self.verdicts(readout, requests=[self.WANTED, self.taken()], stored=True, kept=True),
                         ["FAIL-KEPT-UNSENT"])

    def test_with_the_api_down_the_readout_is_kept_whole(self):
        down = {"command": "readout", "api_down": True}
        self.assertEqual(self.verdicts(down, kept=True, code=1), [])
        self.assertEqual(self.verdicts(down, code=1), ["FAIL-READOUT"])
        self.assertEqual(self.verdicts(down, kept=True, whole=["no flash.bin.xz"], code=1), ["FAIL-READOUT"])

    def test_a_device_converted_first_or_saved_so_is_read_out_its_first_stage_alone(self):
        self.assertEqual(attended_suite.firmware_at_start({"prep": [["convert", "tasmota"]]}), "tasmota")
        self.assertEqual(attended_suite.firmware_at_start({"start": "openbeken"}), "openbeken")
        self.assertEqual(attended_suite.firmware_at_start({"start": "stub-suite-esphome"}), "esphome")
        self.assertIsNone(attended_suite.firmware_at_start({"start": "fresh", "prep": ["sudo forgets"]}))

    def test_a_scenarios_first_run_is_judged_from_its_apis_start_its_second_from_where_the_first_left_it(self):
        # Seen: an S61's readout judged from where an earlier scenario's API log
        # had ended - cut off its own first requests - as the device's state,
        # API and all, is made anew for each scenario.
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp, "state")
            (state / "api").mkdir(parents=True)
            (state / "api/requests.log").write_text("x" * 500, encoding="utf-8")   # an earlier scenario's
            scenario = {"command": "readout", "answers": [], "expect": {}, "again": {"answers": [], "expect": {}}}
            asked = []

            def first(*_args, **_kwargs):
                (state / "api/requests.log").write_text("y" * 120, encoding="utf-8")   # its API anew
                return 0, Path(tmp)

            def again(*_args, **_kwargs):
                with open(state / "api/requests.log", "a", encoding="utf-8") as log:
                    log.write("z" * 80)
                return 0, Path(tmp)
            with mock.patch.object(beken_engine, "state", return_value=state), \
                    mock.patch.object(beken_engine, "run", side_effect=first), \
                    mock.patch.object(beken_engine, "run_again", side_effect=again), \
                    mock.patch.object(attended_suite, "judged", return_value=[]), \
                    mock.patch.object(attended_suite, "readout_verdicts",
                                      side_effect=lambda *a, **k: asked.append(k.get("asked", a[8] if len(a) > 8 else 0))
                                      or []), \
                    mock.patch.object(attended_suite.emulator_stats, "attended_run"), \
                    mock.patch.object(beken_engine, "stop"):   # never this computer's instance 61
                attended_suite.run_one(61, "x", "beken", scenario, Path(tmp, "results"), None)
        self.assertEqual(asked, [0, 120])

    def test_a_readout_after_its_own_offer_is_judged_by_that_offer_too(self):
        links = {"command": "readout", "api_links": True}
        requests = [self.WANTED, self.taken()]
        for family in ("espressif", "beken"):
            with self.subTest(family=family):
                self.assertEqual(self.verdicts(links, requests=requests, stored=True, family=family), [])
                self.assertEqual(self.own_offer.call_args.args[1], "S60TPG")
                self.assertEqual(self.verdicts(links, requests=requests, stored=True, family=family,
                                               offer=[("FAIL-OFFER", "none taken")]), ["FAIL-OFFER"])
        self.verdicts({"command": "readout"}, requests=requests, stored=True)
        self.own_offer.assert_not_called()

    def test_a_case_not_tried_is_not_fired_whatever_else_was_found(self):
        self.assertEqual(attended_suite.overall([]), "PASS")
        self.assertEqual(attended_suite.overall(["FAIL-SCREEN: x", "FAIL-OFFER: y"]), "FAIL-SCREEN")
        self.assertEqual(attended_suite.overall(["FAIL-SCREEN: x", "NOT-FIRED: the offer was sent only after"]),
                         "NOT-FIRED")
        self.assertEqual(attended_suite.overall(["NOT-FIRED: x", "EMULATOR-STOPPED: [!] why"]), "EMULATOR-STOPPED",
                         "but where its emulator stopped, as in the fault suites")
        self.assertEqual(attended_suite.overall(["NOT-FIRED: again: the offer was sent only after"]), "NOT-FIRED")

    def test_a_conversion_has_no_readout_to_judge(self):
        self.assertEqual(self.verdicts({}), [])


def question_texts() -> list[str]:
    """Every text the tool can show, as it is written in its code: each
    string, an f-string's run-time parts as "...". The questions are among
    them."""
    texts = []
    for folder in ("tools/autoflash",):
        for path in (ROOT / folder).rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    texts.append(node.value)
                elif isinstance(node, ast.JoinedStr):
                    texts.append("".join(part.value if isinstance(part, ast.Constant) else "..."
                                         for part in node.values))
    return texts


def shows_as_a_stage(pattern: re.Pattern[str], texts: list[str]) -> bool:
    """Whether `pattern` finds a stage line, "Stage N - <name>  - Underway",
    with one of the tool's texts as the name."""
    return any(pattern.search(f"Stage {number} - {text}  - Underway")
               for text in texts if "\n" not in text and len(text) < 60 for number in range(1, 21))


class InstanceTests(unittest.TestCase):
    def setUp(self):
        # No times from this checkout's own batches: tests leave captures/ be.
        patcher = mock.patch.object(attended_suite.scenario_times, "times", return_value={})
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_all(self, found, workers):
        """The instances each family's scenarios ran on, and the most run at
        once, of each family and in all."""
        busy, used, most, lock = set(), [], {"espressif": 0, "beken": 0, "all": 0}, threading.Lock()

        def run_one(n, name, family, scenario, results, mac, at_once, rerun):
            with lock:
                self.assertNotIn((family, n), busy, f"{name} on {n}, which another scenario is using")
                busy.add((family, n))
                used.append((family, n))
                most[family] = max(most[family], sum(1 for each, _ in busy if each == family))
                most["all"] = max(most["all"], len(busy))
            time.sleep(0.05)
            with lock:
                busy.discard((family, n))
            return f"PASS {name}"

        with mock.patch.object(attended_suite, "run_one", run_one), redirect_stdout(io.StringIO()), \
                mock.patch.object(attended_suite.emulator_instances, "running", return_value=set()):
            lines = attended_suite.run_all(list(found), found, Path("no-results"), None, workers=workers, first=81)
        self.assertEqual(len(lines), len(found))
        return ({family: {n for each, n in used if each == family} for family in ("espressif", "beken")}, most)

    def test_a_run_uses_one_instance_per_worker_never_two_scenarios_at_once(self):
        found = {f"s60-{i}": ("espressif", {}) for i in range(7)} | {f"s61-{i}": ("beken", {}) for i in range(3)}
        used, most = self.run_all(found, 3)
        self.assertEqual(used, {"espressif": {81, 82, 83}, "beken": {81, 82, 83}})
        self.assertLessEqual(most["all"], 3)

    def test_the_s61s_run_side_by_side_as_the_s60s_do(self):
        found = {f"s61-{i}": ("beken", {}) for i in range(4)}
        used, most = self.run_all(found, 2)
        self.assertEqual((used["beken"], most["beken"]), ({81, 82}, 2))
        # One of each family's numbers is taken only as one of its scenarios runs.
        self.assertEqual(self.run_all({"s60-a": ("espressif", {}), "s61-a": ("beken", {})}, 4)[0],
                         {"espressif": {81}, "beken": {81}})

    def test_workers_whose_devices_need_more_cores_than_the_computer_has_run_saying_so(self):
        found = {f"s60-{i}": ("espressif", {}) for i in range(3)} | {"s61-a": ("beken", {})}
        for kind, cores, short in ((attended_suite.kinds.SONOFF_DUALR3, 4, True), (attended_suite.kinds.SONOFF_S60, 4, False),
                                   (attended_suite.kinds.SONOFF_DUALR3, 6, False)):
            with self.subTest(kind=kind.key, cores=cores), redirect_stdout(io.StringIO()) as said, \
                    mock.patch.object(espressif_engine, "device", return_value=kind), \
                    mock.patch.object(beken_engine, "device", return_value=attended_suite.kinds.SONOFF_S61), \
                    mock.patch.object(attended_suite.cpu_load.os, "cpu_count", return_value=cores), \
                    mock.patch.object(attended_suite, "run_one", return_value="PASS"), \
                    mock.patch.object(attended_suite.emulator_instances, "running", return_value=set()):
                attended_suite.run_all(list(found), found, Path("no-results"), None, workers=3, first=81)
            # Three of the four at once: at worst three of the classic ESP32's, two cores each.
            self.assertEqual("at once need 6 cores" in said.getvalue(), short)

    def test_a_run_refuses_instances_another_run_has_before_any_starts(self):
        found = {"s60-a": ("espressif", {}), "s61-a": ("beken", {})}
        running = {"espressif": set(), "beken": {61}}
        with mock.patch.object(attended_suite, "run_one") as run_one, \
                mock.patch.object(attended_suite.emulator_instances, "running", side_effect=running.get):
            with self.assertRaises(SystemExit) as refused:
                attended_suite.run_all(list(found), found, Path("no-results"), None, workers=2, first=61)
        self.assertIn("beken emulator instance 61", str(refused.exception))
        run_one.assert_not_called()


class BatchTests(unittest.TestCase):
    """A batch run again into its folder carries on, as a fault suite's does;
    one its skip file names is left out; and the scenarios are shared out
    between machines by the fault suites' own helpers (scenario_times)."""

    FOUND = {"a": ("espressif", {}), "b": ("espressif", {}), "c": ("beken", {}), "d": ("espressif", {})}

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        # A batch's folder, where scenario_times reads it: one of several in the suite's.
        self.results = Path(folder.name, "attended", "batch")
        self.results.mkdir(parents=True)
        self.times = attended_suite.scenario_times.times
        for patcher in (mock.patch.object(attended_suite.emulator_instances, "running", return_value=set()),
                        mock.patch.object(attended_suite.emulator_stats, "began"),
                        mock.patch.object(attended_suite.scenario_times, "times", return_value={})):
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_all(self, took=None):
        ran = []

        def run_one(n, name, family, scenario, results, mac, workers, rerun):
            ran.append((name, rerun))
            attended_suite.record(results, {"id": name, "verdict": "PASS", "verdicts": [], "seconds": 1})
            return f"PASS {name}"
        with mock.patch.object(attended_suite, "run_one", run_one), redirect_stdout(io.StringIO()), \
                mock.patch.object(attended_suite.scenario_times, "times", return_value=took or {}):
            attended_suite.run_all(list(self.FOUND), self.FOUND, self.results, None, workers=1, first=61)
        return ran

    def test_a_batch_run_again_runs_only_what_has_not_passed_there(self):
        attended_suite.record(self.results, {"id": "a", "verdict": "PASS", "verdicts": [], "seconds": 5})
        attended_suite.record(self.results, {"id": "b", "verdict": "PASS", "verdicts": [], "seconds": 5})
        attended_suite.record(self.results, {"id": "b", "verdict": "FAIL-RESULT", "verdicts": ["FAIL-RESULT: x"],
                                             "seconds": 5})
        self.assertEqual(sorted(self.run_all()), [("b", True), ("c", False), ("d", False)])
        self.assertEqual(self.run_all(), [])

    def test_a_batch_starts_the_longest_first(self):
        # An S61's (c) among the S60's, by its time alone.
        self.assertEqual([name for name, _ in self.run_all({"a": 60, "b": 600, "c": 400, "d": 300})],
                         ["b", "c", "d", "a"])

    def test_a_scenario_its_skip_file_names_is_left_out_as_the_batch_runs(self):
        (self.results / "skip.txt").write_text("b\nc\n", encoding="utf-8")
        self.assertEqual(sorted(self.run_all()), [("a", False), ("d", False)])

    def test_a_scenario_waits_for_room_on_the_disk_and_a_disk_that_stays_full_stops_the_batch(self):
        # As the fault suites: on 2026-11-19 another job filled a test machine's
        # disk during a batch, and writes failed part way.
        with mock.patch.object(attended_suite.disk_space, "wait_for_room", return_value=True) as wait:
            self.assertEqual(len(self.run_all()), len(self.FOUND))
        self.assertEqual(wait.call_count, len(self.FOUND))
        self.assertEqual(wait.call_args.args[0], self.results)
        screen = io.StringIO()
        with mock.patch.object(attended_suite.disk_space, "wait_for_room", return_value=False), \
                mock.patch.object(attended_suite.disk_space, "stop_reason", return_value="disk full"), \
                mock.patch.object(attended_suite, "run_one") as run_one, redirect_stdout(screen):
            attended_suite.run_all(list(self.FOUND), self.FOUND, Path(self.results, "again"), None, workers=1, first=61)
        run_one.assert_not_called()
        self.assertEqual(screen.getvalue().count("batch stopped before its end: disk full"), 1)

    def test_a_scenarios_run_is_recorded_in_its_batch_as_it_ends(self):
        with mock.patch.object(espressif_engine, "run", return_value=(1, Path("r"))), \
                mock.patch.object(espressif_engine, "stop"), \
                mock.patch.object(attended_suite, "judged", return_value=["FAIL-RESULT: exit 1"]), \
                mock.patch.object(attended_suite, "readout_verdicts", return_value=[]), \
                mock.patch.object(espressif_engine, "product", return_value="S60"), \
                mock.patch.object(attended_suite.time, "monotonic", side_effect=itertools.count(0, 30)), \
                mock.patch.object(attended_suite.emulator_stats, "attended_run") as stats:
            line = attended_suite.run_one(61, "a", "espressif", {"answers": []}, self.results, None, rerun=True)
        row = attended_suite.fault_verdicts.latest(self.results / attended_suite.ROWS)["a"]
        self.assertEqual((row["verdict"], row["verdicts"], row["instance"]), ("FAIL-RESULT", ["FAIL-RESULT: exit 1"], 61))
        self.assertEqual(line, attended_suite.line_of(row))
        self.assertTrue(line.startswith("FAIL-RESULT") and line.endswith("\n    FAIL-RESULT: exit 1"))
        self.assertIs(stats.call_args.kwargs["rerun"], True)
        # Its time read back as the fault suites' are, for the next batch's order and shares.
        self.assertEqual(self.times(self.results.parent), {"a": 30.0})

    def main(self, *argv):
        with mock.patch.object(attended_suite.sys, "argv", ["attended_suite.py", *argv]), \
                mock.patch.object(attended_suite, "scenarios", return_value=self.FOUND), \
                mock.patch.object(attended_suite.emulator_stats, "send", return_value=""), \
                redirect_stdout(io.StringIO()) as said:
            return attended_suite.main(), said.getvalue()

    def test_a_batch_passes_once_every_scenario_given_has_passed_in_its_folder(self):
        (self.results / "names").write_text("a\nc\n", encoding="utf-8")
        attended_suite.record(self.results, {"id": "a", "verdict": "PASS", "verdicts": [], "seconds": 5})
        attended_suite.record(self.results, {"id": "c", "verdict": "FAIL-RESULT", "verdicts": [], "seconds": 5})
        with mock.patch.object(attended_suite, "run_all") as run_all:
            code, _ = self.main("run", "--file", str(self.results / "names"), "--results", str(self.results),
                                 "--device", "12:34:56:ab:cd:ef")
        self.assertEqual(code, 1)
        self.assertEqual(run_all.call_args.args[:3], (["a", "c"], self.FOUND, self.results.resolve()))
        attended_suite.record(self.results, {"id": "c", "verdict": "PASS", "verdicts": [], "seconds": 5})
        with mock.patch.object(attended_suite, "run_all"):
            code, _ = self.main("run", "--file", str(self.results / "names"), "--results", str(self.results),
                                 "--device", "12:34:56:ab:cd:ef")
        self.assertEqual(code, 0)
        # Every scenario's last result in the folder, from before the batch was run again too.
        self.assertEqual((self.results / "results.txt").read_text(encoding="utf-8").split("\n")[0].split()[:2],
                         ["PASS", "a"])

    def test_share_writes_each_machines_share_by_how_long_each_took(self):
        names = self.results / "all.txt"
        names.write_text("a espressif about a\nb espressif\nc beken\n", encoding="utf-8")
        with mock.patch.object(attended_suite.scenario_times, "times", return_value={"a": 600, "b": 300, "c": 300}):
            code, said = self.main("share", str(names), "1", "1")
        self.assertEqual(code, 0)
        self.assertEqual([Path(f"{names}.{n}").read_text(encoding="utf-8") for n in (1, 2)], ["a\n", "b\nc\n"])
        self.assertIn("all.txt.1: 1 scenarios on 1 emulators", said)

    def test_times_come_from_every_batch_here_and_those_kept_from_other_machines(self):
        emulation = self.results.parent.parent
        (emulation / "kept" / "second" / "attended").mkdir(parents=True)
        with mock.patch.object(attended_common, "RESULTS", self.results.parent):
            self.assertEqual(attended_suite.suite_roots(),
                             [emulation / "attended", emulation / "kept" / "second" / "attended"])


class SharedAnswerTests(unittest.TestCase):
    def test_each_answers_a_question_the_tool_asks_and_need_not_be_asked(self):
        # Optional, so the check on every answer passes them by: a question
        # reworded must still fail here, not leave every run to hang at it.
        texts = question_texts()
        # A yes-or-no hint ("Y/n") is put in its brackets as the question is
        # asked (prompts.ask_yes_no, signup.ask_on_exit).
        texts += [f"{opening}{text}{closing}" for text in texts if re.fullmatch("[Yy]/[Nn]", text)
                  for opening, closing in ("()", "[]")]
        for answer in attended_suite.SHARED_ANSWERS:
            with self.subTest(when=answer["when"]):
                self.assertTrue(answer.get("optional"))
                self.assertTrue(any(re.search(answer["when"], text) for text in texts),
                                f"nothing the tool shows says {answer['when']!r}")

    def test_a_named_question_is_matched_by_its_words_and_anything_where_it_is_filled_in(self):
        asked = attended_suite.asked
        self.assertEqual(asked("Type {} to go ahead"), "Type .+ to go ahead")
        self.assertEqual(asked("eWeLink password for {}"), "eWeLink password for")
        self.assertEqual(asked("This computer's password (for sudo)"), "This computer's password \\(for sudo\\)")
        self.assertTrue(re.search(asked("Type {} to go ahead"), "Type PROCEED to go ahead"))
        self.assertFalse(re.search(asked("Done? (y/n)"), "Done! (y/n)"))

    def test_a_scenario_answering_a_shared_question_itself_says_it_as_the_shared_one_does(self):
        # Else its answer is not taken in the shared one's place (with_shared):
        # both are typed, and its own count and checks no longer hold.
        from tools.autoflash import cli, context, prompts, readout, signup
        from tools.autoflash.routes import source
        shown = [source.CHOOSE, readout.CHOOSE, prompts.SUDO_PASSWORD, f"{prompts.PRESS_ANY_KEY} to continue",
                 prompts.GO_AHEAD.format("PROCEED"), context.WHICH_ACCOUNT, context.EWELINK_ACCOUNT,
                 context.EWELINK_PASSWORD.format("someone@example.invalid"), cli.WHAT_NEXT, signup.QUESTION]
        shared = [answer["when"] for answer in attended_suite.SHARED_ANSWERS[:len(shown)]]
        for family in attended_suite.ENGINES:
            for path in sorted(attended_suite.engine(family).SCENARIOS.glob("*.json")):
                scenario = json.loads(path.read_text(encoding="utf-8"))
                for run in (scenario, *([scenario["again"]] if "again" in scenario else [])):
                    for answer in run.get("answers", []):
                        for question, when in zip(shown, shared):
                            if re.search(answer["when"], question):
                                with self.subTest(scenario=path.stem, question=question):
                                    self.assertEqual(answer["when"], when)

    def test_a_scenarios_own_answer_to_a_question_replaces_the_shared_one(self):
        # Its count and checks hold: one "What next" answered once, a second
        # is unanswered, not quit by the shared one.
        own = [{"when": "What next", "type": "1\r"}]
        answers = attended_suite.with_shared(own)
        self.assertEqual(answers[0], own[0])
        self.assertEqual([answer for answer in answers if answer["when"] == "What next"], own)
        self.assertEqual(answers[1:], [answer for answer in attended_suite.SHARED_ANSWERS
                                       if answer["when"] != "What next"])

    def test_every_run_of_a_scenario_has_them(self):
        for name, (_, scenario) in attended_suite.scenarios().items():
            for run in (scenario, *([scenario["again"]] if "again" in scenario else [])):
                with self.subTest(scenario=name):
                    asked = {answer["when"] for answer in run["answers"]}
                    self.assertLessEqual({answer["when"] for answer in attended_suite.SHARED_ANSWERS}, asked)

    def test_no_scenario_file_copies_one(self):
        # A copy would hold the old words when a question is reworded.
        for family in attended_suite.ENGINES:
            for path in sorted(attended_suite.engine(family).SCENARIOS.glob("*.json")):
                scenario = json.loads(path.read_text(encoding="utf-8"))
                for run in (scenario, *([scenario["again"]] if "again" in scenario else [])):
                    own = run.get("answers", [])
                    for answer in own:
                        with self.subTest(scenario=path.stem, when=answer["when"]):
                            alone = [other for other in own if other["when"] == answer["when"]] == [answer]
                            self.assertFalse(alone and answer in attended_suite.SHARED_ANSWERS,
                                             "attended_suite.SHARED_ANSWERS answers it already")


class ScenarioTests(unittest.TestCase):
    def test_every_answer_still_answers_a_question_the_tool_asks(self):
        # A question reworded fails here, in a second, not as FAIL-UNANSWERED
        # after an hour in the emulator. Optional answers answer what may not
        # be asked.
        texts = question_texts()
        found = attended_suite.scenarios()
        self.assertGreater(len(found), 8)
        for name, (_, scenario) in found.items():
            for answer in scenario["answers"] + scenario.get("again", {}).get("answers", []):
                with self.subTest(scenario=name, when=answer["when"]):
                    self.assertLessEqual(set(answer), {"when", "type", "times", "optional", "anywhere", "power",
                                                       "signal", "router", "wifi", "after", "shows", "never",
                                                       "page", "page_shows"})
                    for wanted in answer.get("shows", []) + answer.get("never", []):
                        re.compile(wanted)
                    if "after" in answer:
                        self.assertTrue(answer.get("anywhere"), "after: for an answer typed anywhere")
                    # Each does one thing: types, switches the device or the
                    # router, moves the computer's Wi-Fi, or signals the run.
                    self.assertEqual(sum(key in answer for key in ("type", "power", "signal", "router", "wifi")), 1,
                                     answer)
                    self.assertIn(answer.get("power", "off"), ("off", "on"))
                    self.assertIn(answer.get("signal", "TERM"), ("TERM", "HUP", "INT"))
                    self.assertRegex(answer.get("router", "off"), r"^(off|on( \S{8,63})?)$")
                    self.assertRegex(answer.get("wifi", "home"), r"^(home|join( \S+)?)$")
                    if "page" in answer or "page_shows" in answer:
                        # The helper's page filled in, then its question answered.
                        self.assertIn("type", answer)
                        self.assertFalse(answer.get("anywhere"), "a page is filled in at a question")
                        self.assertLessEqual(set(answer.get("page", {})), {"ssid", "password"}, "its form's fields")
                        for wanted in answer.get("page_shows", []):
                            re.compile(wanted)
                    pattern = re.compile(answer["when"])
                    if answer.get("optional"):
                        continue
                    # A key typed, or the device switched, anywhere still waits
                    # for a line the run must show: a note, or a stage line as
                    # output draws it.
                    self.assertTrue(any(pattern.search(text) for text in texts)
                                    or answer.get("anywhere") and shows_as_a_stage(pattern, texts),
                                    f"{name}: nothing the tool shows says {answer['when']!r}")

    def test_a_scenario_is_in_the_cell_of_its_family_and_command(self):
        # Its situations each in every cell, or NOT_EVERYWHERE says why not:
        # tests/repo/test_suite_coverage.py.
        self.assertEqual(attended_suite.cell("beken", {"command": "readout"}), ("readout", "beken"))
        self.assertEqual(attended_suite.cell("espressif", {}), ("conversion", "espressif"))
        # A family's engine is registered by its name, in every place one is,
        # beside the fault suite that declares the family's gate.
        from tools.autoflash import routes
        from tools.repo import fault_gate
        self.assertEqual(set(attended_suite.ENGINES), set(suite_coverage.FAMILIES))
        suites = fault_gate.declared()
        for family, engine in attended_suite.ENGINES.items():
            with self.subTest(family=family):
                self.assertEqual(Path(engine.__file__), suites[family][0].parent / "attended_engine.py")
                self.assertIn(family, routes.FAMILIES)   # its stages (stage_of)

    def test_a_key_one_family_alone_takes_is_said_by_that_familys_scenarios_alone(self):
        for name, (family, scenario) in attended_suite.scenarios().items():
            for key in scenario:
                if key in attended_suite.one_family_keys():
                    with self.subTest(scenario=name, key=key):
                        self.assertIn(family, attended_suite.one_family_keys()[key][0])

    def test_both_families_engines_take_a_scenarios_settings_from_one_place(self):
        # So a setting - api_enough, api_down, again, start - reaches both:
        # each engine's runs are given their environment by the harness
        # (run_environment, in run_one), never make their own, and take their
        # answers, and the command that starts the tool its options, from
        # attended_common. A device on bekensim's runs are its shared
        # engine's (attended_bekensim.Bekensim), the S61's among them.
        import inspect
        import textwrap
        from tools.repo import attended_bekensim
        self.assertEqual(inspect.getsource(attended_suite.run_one).count("run_environment("), 2)

        def calls(function):
            tree = ast.parse(textwrap.dedent(inspect.getsource(function)))
            return {call.func.attr if isinstance(call.func, ast.Attribute) else call.func.id
                    for call in ast.walk(tree) if isinstance(call, ast.Call)
                    and isinstance(call.func, (ast.Name, ast.Attribute))}
        for family, starts in (("espressif", espressif_engine.wrapper), ("beken", beken_engine.ENGINE.computer),
                               ("esp8266", esp8266_engine.ENGINE.computer)):
            module = attended_suite.engine(family)
            with self.subTest(family=family):
                for path in {module.__file__, inspect.getsourcefile(module.run)}:
                    self.assertNotIn("os.environ", Path(path).read_text(encoding="utf-8"), path)
                self.assertIn("api_options", calls(starts))
                for runner in (module.run, module.run_again):
                    self.assertLessEqual({"run_answers", starts.__name__}, calls(runner), runner.__name__)
        for module in (beken_engine, esp8266_engine):
            self.assertIs(module.run.__func__, attended_bekensim.Bekensim.run)

    def test_every_engine_offers_what_the_harness_asks_of_one_as_it_asks_it(self):
        import inspect
        methods = {name: method for name, method in vars(attended_suite.Engine).items()
                   if inspect.isfunction(method) and not name.startswith("_")}
        for family, module in attended_suite.ENGINES.items():
            with self.subTest(family=family):
                self.assertEqual({name for name in attended_suite.Engine.__annotations__
                                  if not hasattr(module, name)}, set())
                for name, method in methods.items():
                    wanted, offered = inspect.signature(method), inspect.signature(getattr(module, name))
                    self.assertEqual([(each.name, each.annotation, each.kind) for each in offered.parameters.values()],
                                     [(each.name, each.annotation, each.kind)
                                      for each in list(wanted.parameters.values())[1:]], name)
                    self.assertEqual(offered.return_annotation, wanted.return_annotation, name)

    def test_each_engines_own_keys_are_its_alone_and_what_it_sets_on_a_run_is_of_them(self):
        shared, own = set(attended_suite.SHARED_KEYS), set()
        for family, module in attended_suite.ENGINES.items():
            with self.subTest(family=family):
                self.assertFalse(set(module.OWN_KEYS) & (shared | own))
                self.assertLessEqual(set(module.KEY_VARIABLES), set(module.OWN_KEYS))
                own |= set(module.OWN_KEYS)
        self.assertEqual(set(attended_suite.KEYS), shared | own)

    def test_a_key_every_family_claims_or_every_family_takes_is_refused(self):
        for claimed in ("prep", "about"):
            with self.subTest(key=claimed), mock.patch.object(beken_engine, "OWN_KEYS", {claimed: "why"}), \
                    self.assertRaisesRegex(ValueError, claimed):
                attended_suite.one_family_keys()
        # Two families' own is theirs alone; every family's is no engine's own.
        with mock.patch.object(beken_engine, "OWN_KEYS", {"made_up": "why"}), \
                mock.patch.object(esp8266_engine, "OWN_KEYS", {"made_up": "why"}):
            self.assertEqual(attended_suite.one_family_keys()["made_up"], (("beken", "esp8266"), "why"))
            with mock.patch.object(espressif_engine, "OWN_KEYS", {"made_up": "why"}), \
                    self.assertRaisesRegex(ValueError, "made_up"):
                attended_suite.one_family_keys()
            # Said for two reasons, it is refused, never one of them kept unseen.
            with mock.patch.object(esp8266_engine, "OWN_KEYS", {"made_up": "another"}), \
                    self.assertRaisesRegex(ValueError, "'why', 'another'"):
                attended_suite.one_family_keys()

    def test_a_prep_action_is_said_by_its_familys_scenarios_alone(self):
        for name, (family, scenario) in attended_suite.scenarios().items():
            for action in scenario.get("prep", []):
                kind = action if isinstance(action, str) else action[0]
                with self.subTest(scenario=name, action=kind):
                    self.assertIn(family, attended_suite.prep_actions()[kind][0])
        # A Tasmota's web password is the S60's and the S20's, not the S61's.
        self.assertEqual(attended_suite.prep_actions()["tasmota password"][0], ("espressif", "esp8266"))
        # One every engine claims is refused, and an engine refuses one it does not do.
        with mock.patch.object(beken_engine, "PREPS", {"convert": "why"}), \
                mock.patch.object(esp8266_engine, "PREPS", {"convert": "why"}), \
                self.assertRaisesRegex(ValueError, "convert"):
            attended_suite.prep_actions()
        with self.assertRaisesRegex(ValueError, "no such prep on an S61: tasmota password"):
            beken_engine.prepare(81, {"prep": [["tasmota password", "made-up-pw-1"]]}, io.StringIO())
        with self.assertRaisesRegex(ValueError, "no such prep on an S20: openbeken password"):
            esp8266_engine.prepare(81, {"prep": [["openbeken password", "made-up-pw-1"]]}, io.StringIO())

    def test_an_openbeken_password_is_set_and_seen_asked_for(self):
        # As its Config page sets it, then /api/info refused with OpenBeken's realm.
        from tests.autoflash.test_openbeken import FakeOpenBeken
        from tools.beken.emulator import fault_suite as beken_suite
        server = FakeOpenBeken()
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        set_on = []

        def configured(handler):
            if handler.path.startswith("/cfg_wifi_set?"):
                set_on.append(handler.path)
                server.password = "made-up-pw-1"
                handler._send(200, b"<html>saved</html>", "text/html")
                return True
            return False
        handler_class = server.RequestHandlerClass
        get = handler_class.do_GET
        # No lease at first, while it starts: waited for, nothing asked of "None".
        with mock.patch.object(handler_class, "do_GET", lambda handler: configured(handler) or get(handler)), \
                mock.patch.object(beken_suite.Instance, "lease", side_effect=[None, server.host]), \
                mock.patch.object(beken_engine.time, "sleep"):
            log = io.StringIO()
            self.assertTrue(beken_engine.prepare(81, {"prep": [["openbeken password", "made-up-pw-1"]]}, log))
        self.assertIn("at None: no answer (no lease yet)", log.getvalue())
        self.assertEqual(len(set_on), 1)
        self.assertIn("web_admin_password_enabled=1", set_on[0])
        self.assertIn("refused for want of it", log.getvalue())

    def test_every_scenarios_folder_is_a_registered_engines(self):
        # One beside an engine not in ENGINES would never be run, and none would say so.
        folders = {path for path in (ROOT / "tools").glob("**/attended") if path.is_dir()}
        self.assertEqual(folders, {module.SCENARIOS for module in attended_suite.ENGINES.values()})

    def test_every_scenario_says_what_it_shows_and_how_it_ends(self):
        for name, (_, scenario) in attended_suite.scenarios().items():
            with self.subTest(scenario=name):
                self.assertTrue(scenario.get("about"))
                self.assertIn("expect", scenario)
                self.assertLessEqual(set(scenario), set(attended_suite.KEYS))
                self.assertTrue(scenario.get("covers"), "say which situations it covers (attended_suite.NOT_EVERYWHERE)")
                for expect in (scenario["expect"], scenario.get("again", {}).get("expect", {})):
                    self.assertLessEqual(set(expect), {"exit", "result", "screen", "shows", "never", "gone"})
                    for wanted in expect.get("shows", []) + expect.get("never", []) + expect.get("gone", []):
                        re.compile(wanted)
                for action in scenario.get("prep", []):
                    self.assertIn(action if isinstance(action, str) else action[0], attended_suite.prep_actions())
                self.assertEqual(json.loads(json.dumps(scenario)), scenario)



class ReasonsTests(unittest.TestCase):
    """Each reason a cell is left out for that rests on a fact of the code, held to it."""

    def test_the_esp8266_has_no_update_yet(self):
        from tools.autoflash.routes import esp8266
        self.assertNotIn("outdated", esp8266.SOURCES)
        self.assertEqual(attended_suite.NOT_YET["update"], (("conversion", "esp8266"),))

    def test_a_computer_on_bekensim_has_no_sudo(self):
        dockerfile = ROOT / "tools/bekensim/bekensim-emu.Dockerfile"
        self.assertNotIn("sudo", dockerfile.read_text(encoding="utf-8"))

    def test_only_the_esp8266_refuses_a_move_between_tasmota_and_esphome_as_not_built(self):
        from tools.autoflash import routes
        from tools.autoflash.routes import esp8266
        for source, firmware in (("tasmota", "esphome"), ("esphome", "tasmota")):
            self.assertEqual(esp8266.steps_for(firmware, source), [esp8266.MOVE_NOT_BUILT])
        for family, module in routes.FAMILIES.items():
            if family == "esp8266":
                continue
            for source in module.SOURCES:
                for firmware in module.FIRMWARES:
                    try:
                        steps = routes.steps_for(firmware, source, module)
                    except ValueError:
                        continue
                    with self.subTest(family=family, source=source, firmware=firmware):
                        self.assertNotIn(esp8266.MOVE_NOT_BUILT[0], [name for name, _, _ in steps])

    def test_an_s61_runs_no_tasmota(self):
        from tools.autoflash.routes import beken
        self.assertNotIn("tasmota", beken.FIRMWARES)


class S20ScenarioTests(unittest.TestCase):
    def test_the_wifi_an_s20s_scenarios_type_is_its_test_flashs(self):
        # The home Wi-Fi is the one the ESP8266 emulator's test flash joins;
        # a page filled in with another name is one no network has.
        from tools.espressif.emulator import public_dump
        ssid, password = public_dump.HOME_WIFI
        found = [scenario for family, scenario in attended_suite.scenarios().values() if family == "esp8266"]
        self.assertEqual(len(found), 44)
        named = pages = 0
        for scenario in found:
            for run in (scenario, scenario.get("again", {})):
                for answer in run.get("answers", []):
                    if answer["when"] == "Wi-Fi network name":
                        named += 1
                        self.assertEqual(answer["type"], f"{ssid}\r")
                    if answer.get("page", {}).get("ssid") == ssid:
                        pages += 1
                        self.assertEqual(answer["page"]["password"], password)
        self.assertTrue(named and pages)


class RefusedImageTests(unittest.TestCase):
    """The scenarios whose run the installer's refusals fail (--simulate-bad-image STEP:N)."""

    def refusals(self, name):
        args = attended_suite.scenarios()[name][1]["args"]
        return int(args[args.index("--simulate-bad-image") + 1].partition(":")[2])

    def test_a_run_tried_again_is_refused_as_often_as_a_run_tries(self):
        # Each block tried TRIES times, in each of the stage's ATTEMPTS: so
        # many refusals fail the first run, and the run carried on converts.
        from tools.autoflash import helper_protocol, runner
        self.assertEqual(self.refusals("failed-then-tried-again"), helper_protocol.TRIES * runner.ATTEMPTS)
        self.assertEqual(self.refusals("s20-esphome-failed-then-tried-again"), helper_protocol.TRIES * runner.ATTEMPTS)
        self.assertGreater(self.refusals("installer-refuses-tasmota-fails"), helper_protocol.TRIES * runner.ATTEMPTS)
        # The S61's: a run writes ESPHome once and again GO_BACK_LIMIT times,
        # then restarts the device and writes it as often again; refused so
        # often, the first run fails and the one carried on converts.
        self.assertEqual(self.refusals("s61-esphome-failed-then-tried-again"), 2 * (runner.GO_BACK_LIMIT + 1))

    def test_a_run_tried_again_failed_first(self):
        # What next offers the device again only after a run that failed.
        for name in ("failed-then-tried-again", "s61-esphome-failed-then-tried-again",
                     "s20-esphome-failed-then-tried-again"):
            with self.subTest(name):
                self.what_next_offers_it_again_only_after_a_failure(name)

    def what_next_offers_it_again_only_after_a_failure(self, name):
        answer = next(answer for answer in attended_suite.scenarios()[name][1]["answers"]
                      if answer["when"] == "What next")
        screen = ROOT.joinpath("tests/autoflash/end_screens/conversion-failed-what-next.txt")
        converted = ROOT.joinpath("tests/autoflash/end_screens/conversion-what-next.txt")
        for wanted in answer["shows"]:
            self.assertRegex(screen.read_text(encoding="utf-8"), re.compile(wanted, re.M))
        self.assertFalse(all(re.search(wanted, converted.read_text(encoding="utf-8"), re.M)
                             for wanted in answer["shows"]))


# A stage named by its number in a scenario's answers or expect, however the
# regex writes it: "Stage +6", "Stage 6", "Stage\s+6", at a string's end too.
STAGE_NUMBER = re.compile(r"Stage(?:\s|\\s|\\|[+*?])*(\d+)")


def strings(node):
    """Every string in a scenario's part, however deep."""
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for value in node.values():
            yield from strings(value)
    elif isinstance(node, list):
        for value in node:
            yield from strings(value)


class StageTests(unittest.TestCase):
    def test_a_stage_named_by_its_step_has_the_number_the_tool_shows_it_with(self):
        # Seen: stray-keys waited for Stage 15, the route since cut to 12.
        from tools.autoflash import routes
        steps = [name for name, _, _ in routes.steps_for("tasmota")]
        self.assertEqual(attended_suite.stage_of("espressif", {"start": "fresh"}, "H1"), len(steps))
        self.assertEqual(attended_suite.stage_of("espressif", {"start": "fresh"}, "A2"), steps.index("A2") + 1)
        answers = attended_suite.with_stages("espressif", {"start": "fresh"},
                                             [{"when": "Stage +{stage:H1} - .* +- Underway"}, {"power": "off"}])
        self.assertEqual(answers, [{"when": f"Stage +{len(steps)} - .* +- Underway"}, {"power": "off"}])

    def test_a_step_that_is_no_one_stage_is_refused(self):
        # H1 is on no route of the S61's.
        with self.assertRaisesRegex(ValueError, "not one stage"):
            attended_suite.stage_of("beken", {"start": "fresh"}, "H1")

    def test_a_step_at_another_stage_on_another_route_is_refused(self):
        from tools.autoflash import routes
        steps = {"tasmota": ["A1", "S1"], "esphome": ["A1", "A2", "S1"]}

        def steps_for(firmware, source, module):
            if firmware not in steps:
                raise ValueError(firmware)
            return [(name, None, None) for name in steps[firmware]]
        with mock.patch.object(routes, "steps_for", side_effect=steps_for):
            self.assertEqual(attended_suite.stage_of("espressif", {"start": "fresh"}, "A1"), 1)
            with self.assertRaisesRegex(ValueError, r"S1 is stage \[2, 3\] .*not one stage"):
                attended_suite.stage_of("espressif", {"start": "fresh"}, "S1")

    def test_no_scenario_waits_for_a_stage_its_route_never_has(self):
        from tools.autoflash import routes
        for name, (family, scenario) in attended_suite.scenarios().items():
            source = attended_suite.firmware_at_start(scenario) or "sonoff"
            module = routes.FAMILIES[family]
            most = max((len(routes.steps_for(firmware, source, module)) for firmware in module.FIRMWARES
                        if firmware != source), default=0)
            if scenario.get("command") == "readout":
                continue   # its stages are the readout's (readout.STAGES)
            for run in (scenario, scenario.get("again", {})):
                for text in strings([run.get("answers", []), run.get("expect", {})]):
                    for number in STAGE_NUMBER.findall(text):
                        with self.subTest(scenario=name, text=text):
                            self.assertLessEqual(int(number), most)

    def test_a_conversions_stage_is_named_by_its_step_never_its_number(self):
        # Seen: two S61 scenarios waited for "Stage +6 - Checking OpenBeken",
        # which the route had since moved to stage 9: FAIL-UNUSED in the emulator.
        for family in attended_suite.ENGINES:
            for path in sorted(attended_suite.engine(family).SCENARIOS.glob("*.json")):
                scenario = json.loads(path.read_text(encoding="utf-8"))
                if scenario.get("command") == "readout":
                    continue   # its stages are the readout's own, never moved (readout.STAGES)
                for run in (scenario, scenario.get("again", {})):
                    for text in strings([run.get("answers", []), run.get("expect", {})]):
                        with self.subTest(scenario=path.stem, text=text):
                            self.assertNotRegex(text, STAGE_NUMBER, "name the stage by its step: Stage +{stage:STEP}")

    def test_a_stage_named_by_its_number_is_found_however_it_is_written(self):
        for text in ("Stage +6 - Checking", "Stage 6", "x Stage\\s+6", "Stage \\+6", "ends at Stage 6"):
            with self.subTest(text=text):
                self.assertRegex(text, STAGE_NUMBER)
        self.assertNotRegex("Stage +{stage:K1} - Checking", STAGE_NUMBER)




if __name__ == "__main__":
    unittest.main()
