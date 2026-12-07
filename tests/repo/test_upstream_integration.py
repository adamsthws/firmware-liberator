"""Which fixes made upstream let the repository drop a workaround
(tools/repo/upstream_integration/judge.py): judged against GitHub's answers
made up here, on checks written for each test."""

import http.client
import io
import json
import re
import shutil
import subprocess
import tempfile
import textwrap
import types
import unittest
import urllib.error
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from tests.repo.test_layout import repository_files
from tools.repo.emulator_images import EMULATORS, upstream_pin
from tools.repo.pinned import beadwork as bw_install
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
        self.set_marketplaces({})

    def set_marketplaces(self, marketplaces: dict) -> None:
        """The settings file's marketplaces: made up, so no pin of the real one is asked about."""
        path = self.folder.parent / f"{self.folder.name}-settings.json"
        path.write_text(json.dumps({"extraKnownMarketplaces": marketplaces}), encoding="utf-8")
        self.addCleanup(path.unlink, missing_ok=True)
        patcher = mock.patch.object(judge, "SETTINGS", path)
        patcher.start()
        self.addCleanup(patcher.stop)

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
        with mock.patch.object(bw_install, "installed", return_value=False), \
                mock.patch.object(bw_install, "binary_path") as binary:
            with self.assertRaisesRegex(bw_install.InstallError, "tools/repo/pinned/beadwork.py"):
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

    def test_its_pin_moves_by_hand_where_no_workflow_moves_it_or_its_workaround_is_a_patch(self):
        self.assertTrue(self.check("lcgamboa_qemu_1_x").moved_by_hand)
        self.assertFalse(self.check("tasmota_2_x").moved_by_hand)
        # A patch the update applies fails once the pin holds the fix: no update comes.
        self.assertTrue(self.check("tasmota_3_x", where=("tools/example.patch", "tools/example.py")).moved_by_hand)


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
        gh = fake_gh(self)
        self.write("tasmota_1_x", '"""The bug."""\nPULL = 1\nWHERE = ()\n')
        for args in ((), ("--issue",)):
            with self.subTest(args), self.assertRaisesRegex(ValueError, "no THEN"):
                self.main(*args)
        self.assertEqual(gh.commands, [])

    def test_a_pull_request_says_nothing_where_nothing_is_ready(self):
        self.write("tasmota_1_open", pull=1)
        self.github(pull("example/tasmota", 1, merged=False, state="open"))
        self.assertEqual(self.main("--pull-request", "firmware-update.yml"), (0, "", ""))

    def test_a_workflow_that_moves_no_pin_a_check_is_for_has_an_empty_section_and_judges_nothing(self):
        # jq-update.yml: its pull request runs judge.py as every update's does.
        self.write("beadwork_1_ready", pull=1)
        self.write("tasmota_2_ready", pull=2)
        gh = fake_gh(self)
        self.github()
        self.assertEqual(self.main("--pull-request", "jq-update.yml"), (0, "", ""))
        self.assertEqual(gh.commands, [])

    def test_a_name_that_is_no_update_workflow_is_refused_not_judged_as_empty(self):
        for name in ("nothing.yml", "jq-updat.yml"):
            with self.subTest(name), self.assertRaises(SystemExit) as stopped, redirect_stderr(io.StringIO()):
                judge.main(["--pull-request", name])
            self.assertEqual(stopped.exception.code, 2)

    def test_each_pin_is_read_once_and_only_for_the_projects_asked_for(self):
        for number in (1, 2, 3):
            self.write(f"tasmota_{number}_x", pull=number)
        self.write("beadwork_4_x", pull=4)
        self.github(*(pull("example/tasmota", number, merged=False) for number in (1, 2, 3)))
        self.main("--pull-request", "firmware-update.yml")
        self.assertEqual(self.pins_read, ["tasmota"])


# The workflow's repository, made up.
REPOSITORY = "example/repository"


class FakeGh:
    """gh, as subprocess.run starts it, on REPOSITORY: `issues` made up, by
    number, each its author, body, comments ({"author": {"login"}, "body"})
    and whether it is open, and `labels` by name, which GitHub's API also
    answers (label()). It gives only the --json fields asked for, as gh does,
    so a field not asked for is missing. Every command it is given is kept;
    one it does not know, or on another repository, fails the test."""

    def __init__(self, test: unittest.TestCase, issues: dict | None = None, labels: tuple[str, ...] = ()):
        self.test, self.issues, self.labels, self.commands = test, issues or {}, set(labels), []

    def __call__(self, argv: list[str], **_) -> subprocess.CompletedProcess:
        self.test.assertEqual((argv[0], argv[-2:]), ("gh", ["-R", REPOSITORY]))
        args = tuple(argv[1:-2])
        self.commands.append(args)
        return subprocess.CompletedProcess(argv, 0, stdout=self.answer(args))

    @staticmethod
    def option(args: tuple[str, ...], name: str) -> str:
        return args[args.index(name) + 1]

    def fields(self, args: tuple[str, ...], record: dict) -> dict:
        asked = self.option(args, "--json").split(",")
        self.test.assertLessEqual(set(asked), set(record), "a field the fake does not give")
        return {field: record[field] for field in asked}

    def answer(self, args: tuple[str, ...]) -> str:
        match args[:2]:
            case ("issue", "list"):
                self.test.assertEqual(self.option(args, "--label"), judge.ISSUE_LABEL)
                return json.dumps([self.fields(args, {"number": number, "author": {"login": issue["author"]}})
                                   for number, issue in self.issues.items() if issue["open"]])
            case ("issue", "view"):
                issue = self.issues[int(args[2])]
                return json.dumps(self.fields(args, {"author": {"login": issue["author"]}, "body": issue["body"],
                                                     "comments": issue["comments"]}))
            case ("issue", "create"):
                # GitHub refuses a label the repository does not have.
                self.test.assertIn(self.option(args, "--label"), self.labels)
                self.issues[max(self.issues, default=0) + 1] = {"author": judge.ISSUE_AUTHOR, "comments": [],
                                                                "body": self.option(args, "--body"), "open": True}
            case ("issue", "comment"):
                self.issues[int(args[2])]["comments"].append({"author": {"login": judge.ISSUE_BOT},
                                                              "body": self.option(args, "--body")})
            case ("issue", "close"):
                self.issues[int(args[2])]["open"] = False
            case ("label", "create"):
                if args[2] in self.labels and "--force" not in args:
                    self.test.fail(f"gh label create {args[2]}: it is already there")
                self.labels.add(args[2])
            case _:
                self.test.fail(f"gh {' '.join(args)}")
        return ""

    def label(self, path: str) -> dict:
        """GitHub's API on a label of REPOSITORY, by its exact name: 404 where
        there is none."""
        prefix = f"repos/{REPOSITORY}/labels/"
        self.test.assertTrue(path.startswith(prefix), f"asked GitHub for {path}")
        if path[len(prefix):] not in self.labels:
            raise urllib.error.HTTPError(f"https://api.github.com/{path}", 404, "Not Found", {}, None)
        return {"name": path[len(prefix):]}

    def did(self) -> list[tuple[str, str]]:
        """What changed GitHub: each command but a read."""
        return [args[:2] for args in self.commands if args[1] not in ("list", "view")]


def fake_gh(test: unittest.TestCase, issues: dict | None = None, labels: tuple[str, ...] = ()) -> FakeGh:
    """gh, made up, for run_gh on the workflow's repository, and GitHub's
    API on its labels (has_label)."""
    gh = FakeGh(test, issues, labels)
    for patcher in (mock.patch.object(judge, "subprocess", types.SimpleNamespace(run=gh, PIPE=subprocess.PIPE)),
                    mock.patch.object(judge, "github", gh.label),
                    mock.patch.dict("os.environ", {"GITHUB_REPOSITORY": REPOSITORY})):
        patcher.start()
        test.addCleanup(patcher.stop)
    return gh


def issue(body: str, *comments: tuple[str, str], open_: bool = True, author: str = judge.ISSUE_AUTHOR) -> dict:
    return {"author": author, "body": body, "open": open_,
            "comments": [{"author": {"login": login}, "body": text} for login, text in comments]}


class KeepIssueTests(unittest.TestCase):
    def test_a_first_list_opens_the_issue_labelled(self):
        gh = fake_gh(self)
        judge.keep_issue("- [ ] one")
        self.assertEqual(gh.did(), [("label", "create"), ("issue", "create")])
        self.assertEqual(gh.issues[1]["body"], "- [ ] one")
        created = gh.commands[-1]
        self.assertEqual(created[created.index("--label") + 1], judge.ISSUE_LABEL)

    def test_a_label_already_there_is_left_as_it_is(self):
        # Its colour and description, as a maintainer may have set them.
        gh = fake_gh(self, labels=(judge.ISSUE_LABEL,))
        judge.keep_issue("- [ ] one")
        self.assertEqual(gh.did(), [("issue", "create")])

    def test_only_the_label_by_its_exact_name_is_there(self):
        # gh's label search would find these too, sharing a word with it.
        gh = fake_gh(self, labels=(f"{judge.ISSUE_LABEL}-old", *judge.ISSUE_LABEL.split("-")))
        judge.keep_issue("- [ ] one")
        self.assertEqual(gh.did(), [("label", "create"), ("issue", "create")])
        self.assertEqual(gh.commands[-2][2], judge.ISSUE_LABEL)

    def test_github_refusing_the_label_lookup_fails_and_changes_nothing(self):
        gh = fake_gh(self)
        with mock.patch.object(judge, "github", side_effect=refused()), \
                self.assertRaises(urllib.error.HTTPError):
            judge.keep_issue("- [ ] one")
        self.assertEqual(gh.did(), [])

    def test_nothing_to_say_and_no_issue_does_nothing(self):
        gh = fake_gh(self)
        judge.keep_issue("")
        self.assertEqual(gh.did(), [])

    def test_the_same_list_again_says_nothing(self):
        for issues in ({7: issue("- [ ] one\n")},
                       {7: issue("- [ ] old", (judge.ISSUE_BOT, "- [ ] one"))}):
            with self.subTest(issues):
                gh = fake_gh(self, issues)
                judge.keep_issue("- [ ] one")
                self.assertEqual(gh.did(), [])

    def test_the_same_list_in_other_words_or_ticked_says_nothing(self):
        said = "### Ready\n\nDo this.\n\n- [ ] one\n- [ ] two\n\nKept weekly."
        for now in ("### Ready\n\nDo that.\n\n- [ ] one\n- [ ] two\n\nKept each week.",
                    "### Ready\n\nDo this.\n\n- [x] one\n- [ ] two\n\nKept weekly."):
            with self.subTest(now):
                gh = fake_gh(self, {7: issue(said)})
                judge.keep_issue(now)
                self.assertEqual(gh.did(), [])

    def test_a_check_under_another_heading_is_a_changed_list(self):
        gh = fake_gh(self, {7: issue("### Merged\n\n- [ ] one")})
        judge.keep_issue("### Ready\n\n- [ ] one")
        self.assertEqual(gh.did(), [("issue", "comment")])

    def test_a_changed_list_is_a_comment_and_the_issue_text_stays(self):
        gh = fake_gh(self, {7: issue("- [ ] one")})
        judge.keep_issue("- [ ] two")
        self.assertEqual(gh.did(), [("issue", "comment")])
        self.assertEqual(gh.issues[7]["body"], "- [ ] one")
        self.assertEqual(gh.issues[7]["comments"][-1]["body"], "- [ ] two")

    def test_the_list_last_said_is_the_workflows_last_comment(self):
        # Once the list has changed, the issue's text is no longer what was last said.
        gh = fake_gh(self, {7: issue("- [ ] one", (judge.ISSUE_BOT, "- [ ] two"))})
        judge.keep_issue("- [ ] two")
        self.assertEqual(gh.did(), [])

    def test_a_comment_by_someone_else_is_not_what_was_said(self):
        gh = fake_gh(self, {7: issue("- [ ] one", ("someone", "- [ ] two"))})
        judge.keep_issue("- [ ] one")
        self.assertEqual(gh.did(), [])
        judge.keep_issue("- [ ] two")
        self.assertEqual(gh.did(), [("issue", "comment")])

    def test_an_issue_a_person_opened_with_the_label_is_never_kept(self):
        theirs = issue("- [ ] one", author="someone")
        gh = fake_gh(self, {7: theirs}, labels=(judge.ISSUE_LABEL,))
        judge.keep_issue("")
        judge.keep_issue("- [ ] two")
        self.assertEqual(gh.did(), [("issue", "create")])
        self.assertEqual((theirs["open"], theirs["comments"]), (True, []))
        self.assertEqual(gh.issues[8]["body"], "- [ ] two")

    def test_an_emptied_list_closes_the_issue(self):
        gh = fake_gh(self, {7: issue("- [ ] one")})
        judge.keep_issue("")
        self.assertEqual(gh.did(), [("issue", "close")])
        self.assertFalse(gh.issues[7]["open"])


class IssueTests(Fixture):
    def test_a_check_not_judged_leaves_the_issue_untouched(self):
        # An empty list closes the issue: never for an outage.
        gh = fake_gh(self, {7: issue("- [ ] one")})
        self.write("tasmota_1_closed", pull=1)
        self.write("tasmota_2_refused", pull=2)
        self.github(pull("example/tasmota", 1, merged=False), {"repos/example/tasmota/pulls/2": OSError("down")})
        code, _, err = self.main("--issue")
        self.assertEqual(code, 1)
        self.assertEqual(gh.commands, [])
        self.assertIn("left as it was", err)

    def test_it_is_refused_away_from_the_workflow(self):
        with mock.patch.dict("os.environ", {"GITHUB_REPOSITORY": ""}), \
                self.assertRaises(SystemExit) as stopped, redirect_stderr(io.StringIO()):
            judge.main(["--issue"])
        self.assertEqual(stopped.exception.code, 2)

    def test_the_issue_is_kept_to_what_needs_acting_on(self):
        gh = fake_gh(self, {7: issue("- [ ] one")})
        self.write("tasmota_1_open", pull=1)
        self.github(pull("example/tasmota", 1, merged=False, state="open"))
        code, out, _ = self.main("--issue")
        self.assertEqual(code, 0)
        self.assertEqual(gh.did(), [("issue", "close")])
        self.assertIn("#7", out)

    def test_the_issue_lists_what_needs_acting_on(self):
        self.write("tasmota_1_ready", pull=1)
        self.write("tasmota_2_closed", pull=2)
        self.write("tasmota_3_merged", pull=3)
        self.write("lcgamboa_qemu_4_merged", pull=4)
        self.write("tasmota_5_merged_patch", pull=5, where=("tools/example.patch",))
        self.github(pull("example/tasmota", 1, merged=True), compare("example/tasmota", 1, "v2.0.0", "ahead"),
                    pull("example/tasmota", 2, merged=False), pull("example/tasmota", 3, merged=True),
                    compare("example/tasmota", 3, "v2.0.0", "behind"),
                    pull("example/qemu", 4, merged=True), compare("example/qemu", 4, "c" * 40, "behind"),
                    pull("example/tasmota", 5, merged=True), compare("example/tasmota", 5, "v2.0.0", "behind"))
        judged, failed = judge.judge(judge.checks())
        self.assertEqual(failed, [])
        text = judge.issue_text(judged)
        for state, name, number in ((State.READY, "tasmota_1_ready", "example/tasmota/pull/1"),
                                    (State.CLOSED, "tasmota_2_closed", "example/tasmota/pull/2"),
                                    (State.MERGED, "lcgamboa_qemu_4_merged", "example/qemu/pull/4"),
                                    (State.MERGED, "tasmota_5_merged_patch", "example/tasmota/pull/5")):
            with self.subTest(name):
                self.assertIn(f"### {state.value}", text)
                self.assertIn(f"https://github.com/{number})", text)
                self.assertIn(f"{judge.FOLDER_PATH}/{name}.py", text)
        # Merged where a workflow moves the pin: that workflow's pull request says it, in time.
        self.assertNotIn("tasmota_3_merged", text)
        self.assertIn(judge.ISSUE_WORKFLOW, text)

    def test_the_issue_says_nothing_where_nothing_needs_acting_on(self):
        self.write("tasmota_1_open", pull=1)
        self.write("tasmota_2_merged", pull=2)
        self.github(pull("example/tasmota", 1, merged=False, state="open"), pull("example/tasmota", 2, merged=True),
                    compare("example/tasmota", 2, "v2.0.0", "behind"))
        self.assertEqual(judge.issue_text(judge.judge(judge.checks())[0]), "")


class MovedPinTests(Fixture):
    """A marketplace pinned in the settings file to a commit moves only by hand:
    the issue says when its repository has gone past it."""

    PIN = "a1" * 20

    def setUp(self):
        super().setUp()
        self.set_marketplaces({"market": {"source": {"source": "github", "repo": "example/plugin", "ref": self.PIN}},
                               "other": {"source": {"source": "github", "repo": "example/loose"}},
                               "elsewhere": {"source": {"source": "url", "url": "https://example.com/x.git",
                                                        "ref": "b" * 40}}})

    def asked(self, status: int | Exception = 3) -> dict:
        return {"repos/example/plugin": {"default_branch": "trunk"},
                f"repos/example/plugin/compare/{self.PIN}...trunk?per_page=1":
                    status if isinstance(status, Exception) else {"ahead_by": status}}

    def test_only_a_github_marketplace_pinned_to_a_commit_is_asked_about(self):
        self.assertEqual(judge.settings_pins(), [("example/plugin", self.PIN)])

    def test_the_real_settings_pin_each_marketplace_to_a_full_commit(self):
        with mock.patch.object(judge, "SETTINGS", ROOT / judge.SETTINGS_PATH):
            pins = judge.settings_pins()
        self.assertTrue(pins)
        for repo, ref in pins:
            self.assertRegex(ref, r"^[0-9a-f]{40}$", repo)

    def test_a_repository_past_the_pin_is_a_line_that_names_the_pin_and_the_file(self):
        self.github(self.asked(3))
        [line] = judge.moved_pins()
        self.assertTrue(line.startswith(f"- [ ] [example/plugin](https://github.com/example/plugin/compare/{self.PIN}...trunk)"))
        self.assertIn(f"`{self.PIN[:7]}`", line)
        self.assertIn(judge.SETTINGS_PATH, line)
        self.assertEqual(judge.listed(line), [line])   # one line, as the issue's list compares them

    def test_the_line_does_not_change_with_each_new_commit(self):
        self.github(self.asked(3))
        before = judge.moved_pins()
        self.github(self.asked(30))
        self.assertEqual(judge.moved_pins(), before)

    def test_a_repository_not_past_the_pin_has_no_line(self):
        self.github(self.asked(0))
        self.assertEqual(judge.moved_pins(), [])

    def test_the_issue_lists_it_with_what_it_asks_of_you_and_is_empty_without_it(self):
        self.github(self.asked(1))
        moved = judge.moved_pins()
        text = judge.issue_text([], moved)
        self.assertIn(f"### {judge.MOVED_HEADING}", text)
        self.assertIn(judge.MOVED_ASK, text)
        self.assertIn(moved[0], text)
        self.assertEqual(judge.issue_text([], []), "")

    def test_the_weekly_issue_is_kept_to_it(self):
        self.github(self.asked(2))
        with mock.patch.object(judge, "keep_issue", return_value="kept") as kept, \
                mock.patch.dict("os.environ", {"GITHUB_REPOSITORY": REPOSITORY}):
            self.assertEqual(self.main("--issue"), (0, "kept\n", ""))
        [text] = kept.call_args.args
        self.assertEqual(text, judge.issue_text([], judge.moved_pins()))
        self.assertIn(judge.MOVED_HEADING, text)

    def test_where_github_cannot_be_asked_the_issue_is_left_as_it_was_and_it_exits_1(self):
        gh = fake_gh(self, {7: issue("- [ ] one")})
        self.github(self.asked(OSError("down")))
        code, _, err = self.main("--issue")
        self.assertEqual((code, gh.commands), (1, []))
        self.assertIn(f"{judge.SETTINGS_PATH}: pins not judged", err)
        self.assertIn("left as it was", err)

    def test_it_is_asked_only_for_the_issue(self):
        # A pull request's section and the listing never ask about it (the fake fails a path not given).
        self.github()
        self.assertEqual(self.main("--pull-request", "beadwork-update.yml"), (0, "", ""))
        self.assertEqual(self.main(), (0, "", ""))


class ReaderTests(unittest.TestCase):
    """The real projects' pins, read from what the repository records."""

    @classmethod
    def setUpClass(cls):
        from tools.repo import update_firmware
        cls.update_firmware = update_firmware
        cls.pins = update_firmware.load_pins()

    def test_bw_is_its_pins_release_tag(self):
        self.assertEqual(judge.PROJECTS["beadwork"].pinned(), {f"v{bw_install.load_pin()['version']}"})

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
        self.assertEqual(judge.PROJECTS["beadwork"].repo, bw_install.REPO)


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

    def test_each_is_one_line_in_the_issue(self):
        # The issue's list is compared line by line (listed()): a title or THEN
        # broken over lines would leave out the rest, so a change there says nothing.
        for check in self.checks:
            with self.subTest(check.name):
                line = judge.markdown(check)
                self.assertEqual(judge.listed(line), [line])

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
        # Each update workflow says it: its own, or pin-update.yml for the one of each pinned program.
        workflows = ROOT / ".github" / "workflows"
        moved = {project.workflow for project in judge.PROJECTS.values() if project.workflow}
        said = set()
        for path in sorted(workflows.glob("*.yml")):
            text = path.read_text(encoding="utf-8")
            for name in re.findall(rf"{re.escape(judge.SCRIPT)} --pull-request ([\w.-]+\.yml)", text):
                with self.subTest(path.name):
                    self.assertEqual(name, path.name)
                said.add(name)
            if f'{judge.SCRIPT} --pull-request "$TOOL-update.yml"' in text:
                said.update(f"{pin.stem}-update.yml" for pin in (ROOT / "tools" / "repo" / "pinned").glob("*.json"))
        self.assertTrue(all((workflows / name).is_file() for name in said), said)
        self.assertEqual(said, moved | judge.PIN_UPDATE_WORKFLOWS)


if __name__ == "__main__":
    unittest.main()
