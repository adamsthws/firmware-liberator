"""Which fixes made upstream let the repository drop a workaround
(tools/repo/upstream_integration/judge.py): judged against GitHub's answers
made up here, on checks written for each test."""

import http.client
import io
import re
import shutil
import tempfile
import textwrap
import unittest
import urllib.error
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from tests.repo.test_layout import repository_files
from tools.repo import install_beadwork
from tools.repo.emulator_images import EMULATORS, upstream_pin
from tools.repo.upstream_integration import judge
from tools.repo.upstream_integration.judge import Project, State

ROOT = Path(__file__).resolve().parents[2]


def merge(number: int) -> str:
    """A made-up merge commit for pull request `number`."""
    return f"{number:x}".rjust(40, "a")


class FakeGitHub:
    """GitHub's API as `answers` says, by path: an answer, or an error raised.
    A path it was not given fails the test; each one asked is kept."""

    def __init__(self, test: unittest.TestCase, answers: dict):
        self.test, self.answers, self.asked = test, answers, []

    def __call__(self, path: str):
        self.asked.append(path)
        if path not in self.answers:
            self.test.fail(f"asked GitHub for {path}")
        answer = self.answers[path]
        if isinstance(answer, Exception):
            raise answer
        return answer


def pull(repo: str, number: int, *, merged: bool, state: str = "closed") -> dict:
    return {f"repos/{repo}/pulls/{number}": {"merged": merged, "state": state,
                                             "merge_commit_sha": merge(number) if merged else None}}


def compare(repo: str, number: int, ref: str, status: str) -> dict:
    return {f"repos/{repo}/compare/{merge(number)}...{ref}?per_page=1": {"status": status}}


def refused(code: int = 403) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("https://api.github.com/", code, "rate limit exceeded", {}, None)


class Fixture(unittest.TestCase):
    """Made-up projects (PROJECTS), each pin read counted, and a folder of checks."""

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder)
        self.pins_read: list[str] = []
        self.program = b"\x7fELF\x00beadwork.remote\x00"
        projects = {
            "beadwork": Project("example/beadwork", self.pinned("beadwork", "v1.0.0"), "beadwork-update.yml",
                                lambda: self.program),
            "tasmota": Project("example/tasmota", self.pinned("tasmota", "v2.0.0"), "firmware-update.yml"),
            "lcgamboa_qemu": Project("example/qemu", self.pinned("lcgamboa_qemu", "c" * 40), None),
        }
        patcher = mock.patch.dict(judge.PROJECTS, projects, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        folder = mock.patch.object(judge, "FOLDER", self.folder)
        folder.start()
        self.addCleanup(folder.stop)

    def pinned(self, project: str, *refs: str):
        def read() -> frozenset[str]:
            self.pins_read.append(project)
            return frozenset(refs)
        return read

    def write(self, name: str, text: str | None = None, *, pull: int = 1, probe: str | None = None,
              where: tuple[str, ...] = ("tools/example.py",)) -> Path:
        path = self.folder / f"{name}.py"
        if text is None:
            text = textwrap.dedent(f'''\
                """The bug, in {name}.

                What the repository does meanwhile."""

                PULL = {pull}
                WHERE = {where!r}
                THEN = "Drop the workaround."
                ''') + (f"PROBE = {probe!r}\n" if probe else "")
        path.write_text(text, encoding="utf-8")
        return path

    def github(self, *answers: dict) -> FakeGitHub:
        fake = FakeGitHub(self, {path: answer for each in answers for path, answer in each.items()})
        patcher = mock.patch.object(judge, "github", fake)
        patcher.start()
        self.addCleanup(patcher.stop)
        return fake

    def check(self, name: str, **fields) -> judge.Check:
        return judge.load(self.write(name, **fields))

    def main(self, *args: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = judge.main(list(args))
        return code, out.getvalue(), err.getvalue()


class MergedIntoTests(Fixture):
    def test_one_not_merged_is_open_or_closed_as_github_says(self):
        self.github(pull("example/tasmota", 1, merged=False, state="open"),
                    pull("example/tasmota", 2, merged=False, state="closed"))
        self.assertIs(judge.merged_into("example/tasmota", 1, frozenset({"v2.0.0"})), State.OPEN)
        self.assertIs(judge.merged_into("example/tasmota", 2, frozenset({"v2.0.0"})), State.CLOSED)

    def test_one_merged_is_ready_only_where_the_ref_holds_the_merge(self):
        for status, expected in (("ahead", State.READY), ("identical", State.READY),
                                 ("behind", State.MERGED), ("diverged", State.MERGED)):
            with self.subTest(status):
                self.github(pull("example/tasmota", 1, merged=True), compare("example/tasmota", 1, "v2.0.0", status))
                self.assertIs(judge.merged_into("example/tasmota", 1, frozenset({"v2.0.0"})), expected)

    def test_where_several_versions_are_used_it_is_ready_only_once_in_every_one(self):
        # A Tasmota for each chip: a fix in one chip's alone is not yet ready.
        for second, expected in (("ahead", State.READY), ("behind", State.MERGED)):
            with self.subTest(second):
                self.github(pull("example/tasmota", 1, merged=True), compare("example/tasmota", 1, "v2.0.0", "ahead"),
                            compare("example/tasmota", 1, "v2.1.0", second))
                self.assertIs(judge.merged_into("example/tasmota", 1, frozenset({"v2.0.0", "v2.1.0"})), expected)

    def test_it_compares_from_the_merge_to_the_ref(self):
        # The other way round, "ahead" and "behind" would swap.
        fake = self.github(pull("example/tasmota", 1, merged=True), compare("example/tasmota", 1, "v2.0.0", "ahead"))
        judge.merged_into("example/tasmota", 1, frozenset({"v2.0.0"}))
        self.assertEqual(fake.asked[-1], f"repos/example/tasmota/compare/{merge(1)}...v2.0.0?per_page=1")

    def test_no_pin_at_all_is_an_error_never_ready(self):
        # Held by every one of no refs, a merge would be READY.
        self.github(pull("example/tasmota", 1, merged=True))
        with self.assertRaisesRegex(ValueError, "no pin"):
            judge.merged_into("example/tasmota", 1, frozenset())

    def test_an_answer_without_its_fields_is_an_error(self):
        self.github({"repos/example/tasmota/pulls/1": {"message": "Not Found"}})
        with self.assertRaises(KeyError):
            judge.merged_into("example/tasmota", 1, frozenset({"v2.0.0"}))


class StateTests(Fixture):
    def test_a_probe_found_is_ready_without_asking_github(self):
        fake = self.github()
        found = judge.state(self.check("beadwork_1_x", probe="beadwork.verify"), frozenset({"v1.0.0"}),
                            b"\x00beadwork.verify\x00")
        self.assertIs(found, State.READY)
        self.assertEqual(fake.asked, [])

    def test_a_probe_missed_leaves_it_to_github(self):
        fake = self.github(pull("example/beadwork", 1, merged=False, state="open"))
        found = judge.state(self.check("beadwork_1_x", probe="beadwork.verify"), frozenset({"v1.0.0"}),
                            b"\x00other\x00")
        self.assertIs(found, State.OPEN)
        self.assertEqual(fake.asked, ["repos/example/beadwork/pulls/1"])


class BwProgramTests(unittest.TestCase):
    def test_a_bw_that_is_not_the_pinned_one_is_never_read(self):
        with mock.patch.object(install_beadwork, "installed", return_value=False), \
                mock.patch.object(install_beadwork, "binary_path") as binary:
            with self.assertRaisesRegex(install_beadwork.InstallError, "install_beadwork.py"):
                judge.bw_program()
        binary.assert_not_called()


class LoadTests(Fixture):
    def test_a_check_is_its_files_fields(self):
        check = self.check("tasmota_25367_upload_abort", pull=25367)
        self.assertEqual((check.project, check.pull, check.where, check.then, check.probe),
                         ("tasmota", 25367, ("tools/example.py",), "Drop the workaround.", None))
        self.assertEqual(check.title, "The bug, in tasmota_25367_upload_abort.")
        self.assertEqual(check.url, "https://github.com/example/tasmota/pull/25367")
        self.assertEqual(check.path, f"{judge.FOLDER_PATH}/tasmota_25367_upload_abort.py")

    def test_a_name_of_no_project_is_an_error_naming_the_file(self):
        with self.assertRaisesRegex(ValueError, "esphome_1_x.py"):
            self.check("esphome_1_x")

    def test_a_check_without_its_pull_request_is_an_error_naming_the_file(self):
        with self.assertRaisesRegex(ValueError, r"tasmota_1_x\.py: no PULL"):
            judge.load(self.write("tasmota_1_x", '"""The bug."""\nWHERE = ()\nTHEN = ""\n'))

    def test_the_longest_project_its_name_starts_with_is_its_own(self):
        with mock.patch.dict(judge.PROJECTS, {"beken": Project("example/beken", frozenset, None),
                                              "beken_freertos_sdk": Project("example/sdk", frozenset, None)}):
            self.assertEqual(judge.project_of("beken_freertos_sdk_13_x"), "beken_freertos_sdk")
            self.assertEqual(judge.project_of("beken_2_x"), "beken")

    def test_every_check_of_the_folder_in_name_order_and_nothing_else(self):
        self.write("tasmota_2_b")
        self.write("tasmota_1_a")
        for name in ("__init__.py", Path(judge.__file__).name):
            (self.folder / name).write_text("", encoding="utf-8")
        self.assertEqual([check.name for check in judge.checks()], ["tasmota_1_a", "tasmota_2_b"])

class JudgeTests(Fixture):
    def test_a_pin_not_read_leaves_each_of_its_checks_unjudged_and_is_read_once(self):
        projects = dict(judge.PROJECTS)
        projects["tasmota"] = Project("example/tasmota", mock.Mock(side_effect=ValueError("no pin")),
                                      "firmware-update.yml")
        for number in (1, 2):
            self.write(f"tasmota_{number}_x", pull=number)
        self.github()
        with mock.patch.dict(judge.PROJECTS, projects):
            judged, failed = judge.judge(judge.checks())
            self.assertEqual(judge.PROJECTS["tasmota"].pinned.call_count, 1)
        self.assertEqual((judged, [check.name for check, _ in failed]), ([], ["tasmota_1_x", "tasmota_2_x"]))

    def test_an_answer_cut_short_leaves_a_check_unjudged(self):
        self.write("tasmota_1_x")
        self.github({"repos/example/tasmota/pulls/1": http.client.IncompleteRead(b"")})
        judged, failed = judge.judge(judge.checks())
        self.assertEqual((judged, [check.name for check, _ in failed]), ([], ["tasmota_1_x"]))


class MainTests(Fixture):
    def test_every_check_is_listed_and_one_not_judged_is_said_and_fails_the_run(self):
        self.write("tasmota_1_refused", pull=1)
        self.write("tasmota_2_open", pull=2)
        self.github({"repos/example/tasmota/pulls/1": refused()},
                    pull("example/tasmota", 2, merged=False, state="open"))
        with mock.patch.dict("os.environ", {"GITHUB_TOKEN": ""}):
            code, out, err = self.main()
        self.assertEqual(code, 1)
        self.assertIn("OPEN", out)
        self.assertIn("example/tasmota#2", out)
        self.assertIn(f"{judge.FOLDER_PATH}/tasmota_1_refused.py: not judged", err)
        self.assertIn("GITHUB_TOKEN", err)

    def test_the_token_is_suggested_for_either_refusal_of_githubs_limit(self):
        for code in (403, 429):
            with self.subTest(code), mock.patch.dict("os.environ", {"GITHUB_TOKEN": ""}):
                self.write("tasmota_1_refused", pull=1)
                self.github({"repos/example/tasmota/pulls/1": refused(code)})
                self.assertIn("GITHUB_TOKEN", self.main()[2])

    def test_a_pull_request_lists_the_ready_checks_of_the_projects_its_workflow_moves(self):
        self.write("beadwork_1_ready", pull=1)
        self.write("beadwork_2_merged", pull=2)
        self.write("tasmota_3_ready", pull=3)
        self.github(pull("example/beadwork", 1, merged=True), compare("example/beadwork", 1, "v1.0.0", "identical"),
                    pull("example/beadwork", 2, merged=True), compare("example/beadwork", 2, "v1.0.0", "diverged"))
        code, out, _ = self.main("--pull-request", "beadwork-update.yml")
        self.assertEqual(code, 0)
        ready = judge.markdown(judge.load(self.folder / "beadwork_1_ready.py"))
        self.assertTrue(ready.startswith("- [ ] [example/beadwork#1](https://github.com/example/beadwork/pull/1): "))
        self.assertEqual(out.splitlines()[2:], [ready, ""])
        self.assertTrue(out.splitlines()[0].startswith("### "))

    def test_a_pull_request_keeps_what_was_judged_and_says_what_was_not(self):
        self.write("beadwork_1_ready", pull=1)
        self.write("beadwork_2_refused", pull=2)
        self.github(pull("example/beadwork", 1, merged=True), compare("example/beadwork", 1, "v1.0.0", "ahead"),
                    {"repos/example/beadwork/pulls/2": OSError("down")})
        code, out, _ = self.main("--pull-request", "beadwork-update.yml")
        self.assertEqual(code, 1)
        self.assertIn(judge.markdown(judge.load(self.folder / "beadwork_1_ready.py")), out)
        self.assertIn(f"`{judge.SCRIPT}` could not judge every check", out)

    def test_a_pull_request_says_where_judge_py_fails_outright(self):
        # Its workflow goes on whatever the exit: the section must say it is missing.
        def broken_check():
            self.write("tasmota_1_x", '"""The bug."""\nPULL = 1\nWHERE = ()\n')
            self.github()

        def broken_pin():
            self.write("tasmota_1_x")
            self.github()
            projects = dict(judge.PROJECTS, tasmota=Project("example/tasmota", mock.Mock(side_effect=RuntimeError),
                                                            "firmware-update.yml"))
            patcher = mock.patch.dict(judge.PROJECTS, projects)
            patcher.start()
            self.addCleanup(patcher.stop)

        for name, broken in (("a check file refused", broken_check), ("an error not foreseen", broken_pin)):
            with self.subTest(name):
                for path in self.folder.glob("*.py"):
                    path.unlink()
                broken()
                code, out, err = self.main("--pull-request", "firmware-update.yml")
                self.assertEqual(code, 1)
                self.assertTrue(out.startswith("### "))
                self.assertIn(f"`{judge.SCRIPT}` could not judge every check", out)
                self.assertIn("Traceback", err)

    def test_only_a_pull_request_holds_back_a_failure(self):
        self.write("tasmota_1_x", '"""The bug."""\nPULL = 1\nWHERE = ()\n')
        with self.assertRaisesRegex(ValueError, "no THEN"):
            self.main()

    def test_a_pull_request_says_nothing_where_nothing_is_ready(self):
        self.write("tasmota_1_open", pull=1)
        self.github(pull("example/tasmota", 1, merged=False, state="open"))
        self.assertEqual(self.main("--pull-request", "firmware-update.yml"), (0, "", ""))

    def test_a_workflow_that_moves_no_pin_is_refused(self):
        with self.assertRaises(SystemExit) as stopped, redirect_stderr(io.StringIO()):
            judge.main(["--pull-request", "nothing.yml"])
        self.assertEqual(stopped.exception.code, 2)

    def test_each_pin_is_read_once_and_only_for_the_projects_asked_for(self):
        for number in (1, 2, 3):
            self.write(f"tasmota_{number}_x", pull=number)
        self.write("beadwork_4_x", pull=4)
        self.github(*(pull("example/tasmota", number, merged=False) for number in (1, 2, 3)))
        self.main("--pull-request", "firmware-update.yml")
        self.assertEqual(self.pins_read, ["tasmota"])


class ReaderTests(unittest.TestCase):
    """The real projects' pins, read from what the repository records."""

    @classmethod
    def setUpClass(cls):
        from tools.repo import update_firmware
        cls.update_firmware = update_firmware
        cls.pins = update_firmware.load_pins()

    def test_bw_is_its_pins_release_tag(self):
        self.assertEqual(judge.PROJECTS["beadwork"].pinned(), {f"v{install_beadwork.load_pin()['version']}"})

    def test_tasmota_is_every_chips_commit(self):
        # An ESP8266 fix is judged against the ESP8266's Tasmota too, not only the ESP32-C3's.
        pinned = judge.PROJECTS["tasmota"].pinned()
        for chip in ("esp32c3", "esp32", "esp8266"):
            with self.subTest(chip):
                self.assertIn(self.pins["espressif"][chip]["tasmota"]["commit"], pinned)

    def test_openbeken_and_its_sdk_are_every_builds_commits(self):
        for project, field in (("openbeken", "app_commit"), ("beken_freertos_sdk", "sdk_commit")):
            pinned = judge.PROJECTS[project].pinned()
            built = {owner: section for owner, section in self.pins["beken"].items() if "openbeken" in section}
            self.assertTrue(built)
            for device, section in built.items():
                with self.subTest(project, device=device):
                    self.assertIn(section["openbeken"][field], pinned)

    def test_each_pin_is_a_commit_or_a_release_tag(self):
        for key, project in judge.PROJECTS.items():
            with self.subTest(key):
                pinned = project.pinned()
                self.assertTrue(pinned)
                for ref in pinned:
                    self.assertRegex(ref, r"^([0-9a-f]{40}|v\d+(\.\d+)+)$")

    def test_a_firmware_not_recorded_is_an_error(self):
        with self.assertRaisesRegex(ValueError, "records no"):
            judge.recorded("tasmota", "no_such_field")()

    def test_each_emulators_pin_and_repo_are_its_upstreams(self):
        for key, emulator in (("lcgamboa_qemu", "espressif"), ("bekenemulator", "bekensim")):
            with self.subTest(key):
                pin = upstream_pin(EMULATORS[emulator])
                self.assertEqual(judge.PROJECTS[key].pinned(), {pin["commit"]})
                self.assertEqual(f"https://github.com/{judge.PROJECTS[key].repo}.git", pin["repo"])

    def test_the_sdks_repo_is_the_one_notices_names_at_its_commit(self):
        # NOTICES.md names the SDK each OpenBeken build is made from, at the commit firmware.json records.
        sdk = judge.PROJECTS["beken_freertos_sdk"]
        notices = (ROOT / "NOTICES.md").read_text(encoding="utf-8")
        for commit in sdk.pinned():
            with self.subTest(commit):
                self.assertIn(f"https://github.com/{sdk.repo}/tree/{commit}", notices)

    def test_each_firmware_repo_is_the_one_its_update_takes(self):
        self.assertEqual(judge.PROJECTS["tasmota"].repo, self.update_firmware.TASMOTA_REPO)
        self.assertEqual(judge.PROJECTS["openbeken"].repo, self.update_firmware.OPENBEKEN_REPO)
        self.assertEqual(judge.PROJECTS["beadwork"].repo, install_beadwork.REPO)


class RepositoryTests(unittest.TestCase):
    """The repository's own checks, held to their workarounds, the
    contributions they come from, and the workflows that say them."""

    @classmethod
    def setUpClass(cls):
        cls.checks = judge.checks()

    def test_each_is_named_for_its_project_and_pull_request(self):
        self.assertTrue(self.checks)
        projects = "|".join(re.escape(key) for key in judge.PROJECTS)
        for check in self.checks:
            with self.subTest(check.name):
                self.assertRegex(check.name, rf"^({projects})_{check.pull}_[a-z0-9_]+$")

    def test_each_names_its_workaround_and_its_workaround_names_it(self):
        # A .patch is a build's input, which a comment would make new: only the check names it.
        for check in self.checks:
            self.assertTrue(check.where, check.name)
            for path in check.where:
                with self.subTest(check.name, path=path):
                    self.assertTrue((ROOT / path).is_file())
                    if not path.endswith(".patch"):
                        self.assertIn(check.path, (ROOT / path).read_text(encoding="utf-8"))

    def test_every_check_named_is_there(self):
        named = re.compile(rf"{re.escape(judge.FOLDER_PATH)}/(\w+)\.py".encode())
        here = {check.name for check in self.checks} | {Path(name).stem for name in judge.NOT_CHECKS}
        for file in repository_files():
            for name in named.findall(file.read_bytes()):
                with self.subTest(file=file.relative_to(ROOT).as_posix(), check=name.decode()):
                    self.assertIn(name.decode(), here)

    def test_each_pull_request_is_a_recorded_contribution(self):
        recorded = (ROOT / "docs" / "upstream-contributions.md").read_text(encoding="utf-8")
        for check in self.checks:
            with self.subTest(check.name):
                self.assertIn(f"]({check.url})", recorded)

    def test_every_project_has_a_check(self):
        # A project's readers go with its last check.
        self.assertEqual(sorted(judge.PROJECTS), sorted({check.project for check in self.checks}))

    def test_a_probe_only_where_the_project_has_a_program(self):
        for check in self.checks:
            if check.probe:
                with self.subTest(check.name):
                    self.assertIsNotNone(judge.PROJECTS[check.project].program)

    def test_the_folder_holds_checks_alone_and_its_readme_names_none(self):
        self.assertEqual({path.name for path in judge.FOLDER.iterdir() if path.name != "__pycache__"},
                         {"README.md", *judge.NOT_CHECKS, *(f"{check.name}.py" for check in self.checks)})
        readme = (judge.FOLDER / "README.md").read_text(encoding="utf-8")
        for check in self.checks:
            self.assertNotIn(check.name, readme)

    def test_each_workflow_that_moves_a_pin_says_what_it_makes_ready(self):
        workflows = ROOT / ".github" / "workflows"
        moved = {project.workflow for project in judge.PROJECTS.values() if project.workflow}
        said = set()
        for path in sorted(workflows.glob("*.yml")):
            for name in re.findall(rf"{re.escape(judge.SCRIPT)} --pull-request ([\w.-]+\.yml)",
                                   path.read_text(encoding="utf-8")):
                with self.subTest(path.name):
                    self.assertEqual(name, path.name)
                said.add(name)
        self.assertEqual(said, moved)


if __name__ == "__main__":
    unittest.main()
