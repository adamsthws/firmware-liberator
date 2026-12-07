"""The workflows that keep things moving, as they are written: GitHub alone runs them."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def workflow(name):
    return (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")


class DependabotMergeTests(unittest.TestCase):
    def setUp(self):
        self.text = workflow("dependabot-merge.yml")

    def test_one_behind_main_is_brought_up_to_date_and_checked_again(self):
        self.assertIn("update-branch", self.text)
        self.assertRegex(self.text, r'for workflow in [\w. -]+; do\s+'
                                    r'gh workflow run -R "\$GITHUB_REPOSITORY" "\$workflow" --ref "\$branch"')

    def test_a_failure_on_an_old_main_is_not_held_against_it(self):
        failed = self.text[self.text.index("BLOCKED|UNSTABLE)"):]
        self.assertIn("brought_up_to_date", failed[:failed.index(";;")])


def jobs_named(text):
    """Each job of a workflow, by the name GitHub reports its check by: its
    `name:`, else its id. A job that calls another workflow (`uses:`) is left
    out: its checks are that workflow's jobs, named "job / theirs"."""
    body = text.split("\njobs:\n", 1)[1]
    named = {}
    for job_id, block in re.findall(r"^  ([\w-]+):\n((?:    .*\n|\n)*)", body, re.MULTILINE):
        if re.search(r"^    uses: ", block, re.MULTILINE):
            continue
        name = re.search(r"^    name: (.+)$", block, re.MULTILINE)
        named[name.group(1).strip().strip("'\"") if name else job_id] = block
    return named


def required_check_workflows():
    """Each check main requires, and the workflows with a job of that name."""
    from tools.repo import github_settings
    found = {check: [] for check in github_settings.REQUIRED_CHECKS}
    for path in sorted((ROOT / ".github" / "workflows").glob("*.yml")):
        for name in jobs_named(path.read_text(encoding="utf-8")):
            # A matrix job's name, "emulator (${{ matrix.name }})", is not "emulator".
            if name in found:
                found[name].append(path.name)
    return found


class RequiredCheckTests(unittest.TestCase):
    """What main requires is reported on every pull request, by one job."""

    def test_each_is_one_jobs_name(self):
        for check, workflows in required_check_workflows().items():
            self.assertEqual(len(workflows), 1, f"{check}: {workflows}")

    def required_workflows(self):
        found = required_check_workflows()
        self.assertTrue(all(found.values()), found)   # each check is a job somewhere
        return {workflows[0] for workflows in found.values()}

    def test_each_runs_on_every_pull_request(self):
        # A path filter would leave a pull request waiting for ever on a check never run.
        for workflow_name in self.required_workflows():
            triggers = workflow(workflow_name).split("\non:\n", 1)[1]
            triggers = triggers[:re.search(r"^\S", triggers, re.MULTILINE).start()]
            self.assertRegex(triggers, r"(?m)^  pull_request:\n(?!    )", workflow_name)
            self.assertRegex(triggers, r"(?m)^  workflow_dispatch:", workflow_name)

    def test_every_workflow_that_makes_a_pull_request_starts_every_check_on_its_branch(self):
        # A pull request opened, or a branch brought up to date, with a
        # workflow's own token starts no workflow: the workflow starts each
        # one holding a check main requires on that branch itself.
        required = self.required_workflows()
        makers = set()
        for path in sorted((ROOT / ".github" / "workflows").glob("*.yml")):
            text = path.read_text(encoding="utf-8")
            if not re.search(r"gh pr create|create-pull-request|pulls/\$\w+/update-branch|gh pr update-branch", text):
                continue
            makers.add(path.name)
            started = set()
            for names, ref in re.findall(r'for workflow in ([\w. -]+); do\s+gh workflow run [^\n]*--ref "?([^"\s]+)',
                                         text):
                if ref != "main":
                    started.update(names.split())
            started.update(name for name, ref in re.findall(r"gh workflow run [^\n]*?([\w-]+\.yml)[^\n]*--ref \"?([^\"\s]+)",
                                                            text) if ref != "main")
            with self.subTest(workflow=path.name):
                self.assertLessEqual(required, started)
        self.assertEqual(makers, {"dependabot-merge.yml", "firmware-update.yml", "pin-update.yml", "sponsor-badge.yml"})


class BeadworkScanTests(unittest.TestCase):
    """bw's issues on GitHub, the beadwork branch, scanned whole each day: a
    push to it starts no workflow, as it holds none."""

    def setUp(self):
        self.jobs = jobs_named(workflow("leak-scan.yml"))

    def test_it_is_scanned_whole_each_day(self):
        self.assertRegex(workflow("leak-scan.yml"), r'(?m)^  schedule:\n    - cron: "[0-9]+ [0-9]+ \* \* \*"')
        self.assertIn("github.event_name == 'schedule'", self.jobs["beadwork"])
        self.assertIn("leak_scan.py range refs/remotes/origin/beadwork\n", self.jobs["beadwork"])
        self.assertIn("fetch-depth: 0", self.jobs["beadwork"])

    def test_the_required_scan_is_not_run_for_it(self):
        self.assertIn("if: github.event_name != 'schedule'", self.jobs["scan"])


def pinned_tools():
    """Each program pinned to a release: the name of its pin, tools/repo/pinned/<tool>.json."""
    return sorted(path.stem for path in (ROOT / "tools" / "repo" / "pinned").glob("*.json"))


class PinUpdateTests(unittest.TestCase):
    """The weekly move of each pinned program (bw, jq) is a pull request a
    maintainer merges, made by one reusable workflow its own workflow calls."""

    def setUp(self):
        self.text = workflow("pin-update.yml")

    def test_it_is_never_merged_by_a_workflow(self):
        self.assertNotIn("gh pr merge", self.text)
        for tool in pinned_tools():
            self.assertNotIn(f"{tool}-update", workflow("dependabot-merge.yml"))

    def test_the_program_is_a_name_only_before_it_is_used_in_a_path_or_a_branch(self):
        checked = self.text.index('if ! [[ "$TOOL" =~ ^[a-z]+$ ]]')
        self.assertLess(checked, self.text.index('pinned/$TOOL.py" --update'))

    def test_only_a_changed_pin_makes_one(self):
        self.assertIn('--update\n          if git diff --quiet -- "$pin"; then\n              exit 0', self.text)
        self.assertIn("if: steps.pin.outputs.version != ''", self.text)

    def test_a_release_turned_down_is_not_offered_again_each_week(self):
        # Its pull request closed unmerged: by that, not by its branch being
        # there, which a run that failed between push and pull request leaves too.
        turned_down = self.text.index('gh pr list -R "$GITHUB_REPOSITORY" --state closed --head "$branch"')
        self.assertIn("select(.mergedAt == null)", self.text[turned_down:turned_down + 250])
        self.assertIn("exit 0", self.text[turned_down:self.text.index("git ls-remote")])

    def test_only_this_repositorys_pull_requests_count(self):
        # --head matches a fork's branch of the same name too.
        for state in ("open", "closed"):
            listed = self.text.index(f'gh pr list -R "$GITHUB_REPOSITORY" --state {state} --head "$branch"')
            self.assertIn("select(.isCrossRepository | not)", self.text[listed:listed + 250], state)

    def test_a_branch_pushed_without_its_pull_request_gets_one(self):
        # Pushed only where the branch is not there (pushing to it again would
        # be refused); the pull request made either way.
        there = self.text.index('if ! git ls-remote --exit-code --heads origin "refs/heads/$branch"')
        pushed = self.text.index('git push -q origin "$branch"')
        self.assertLess(there, pushed)
        self.assertLess(pushed, self.text.index("\n          fi\n", there))
        self.assertLess(self.text.index("\n          fi\n", there), self.text.index("gh pr create"))

    def test_gh_is_told_which_repository(self):
        for line in re.findall(r"gh (?:pr|workflow) [^\n]*", self.text):
            self.assertIn('-R "$GITHUB_REPOSITORY"', line)

    def test_the_pull_request_and_its_commit_are_titled_with_the_program_the_version_and_the_old_one(self):
        # "beadwork 0.13.4, in place of 0.13.3": the program's name as its workflow gives it.
        self.assertIn('title="$TOOL $VERSION, in place of $OLD"\n', self.text)
        self.assertIn('git commit -q -m "$title"', self.text)
        self.assertIn('--title "$title"', self.text)

    def test_its_checklist_is_the_programs_own(self):
        self.assertIn('python3 "tools/repo/pinned/$TOOL.py" --checklist "$OLD" "$VERSION"', self.text)

    def test_it_lists_the_upstream_fixes_the_release_holds_and_fails_only_for_a_refusal(self):
        from tools.repo.upstream_integration import judge
        # The new program installed first: a check looks in it.
        said = self.text.index(f'python3 {judge.SCRIPT} --pull-request "$TOOL-update.yml" || status=$?\n')
        self.assertLess(self.text.index('python3 "tools/repo/pinned/$TOOL.py" >&2 || true\n'), said)
        # Exit 1 is a check not judged, which its section says; the judge's refusal of the
        # workflow's name (exit 2) is not passed over.
        self.assertLess(self.text.index('status=0\n'), said)
        refused = self.text.index('[ "$status" -le 1 ] || exit "$status"\n')
        self.assertLess(said, refused)
        self.assertLess(refused, self.text.index('} > "$RUNNER_TEMP/body.md"'))

    def test_each_pinned_program_has_a_workflow_of_its_own_that_calls_it_weekly_with_the_permissions_it_needs(self):
        def permissions(text):
            block = re.search(r"    permissions:\n((?:      .*\n)+)", job(text, "update")).group(1)
            return re.findall(r"^      ([\w-]+: \w+)", block, re.MULTILINE)

        for tool in pinned_tools():
            with self.subTest(tool=tool):
                caller = workflow(f"{tool}-update.yml")
                self.assertTrue((ROOT / "tools" / "repo" / "pinned" / f"{tool}.py").is_file())
                self.assertRegex(caller, r'(?m)^  schedule:\n    - cron: "[0-9]+ [0-9]+ \* \* 1"')
                self.assertRegex(caller, r"(?m)^  workflow_dispatch:")
                self.assertRegex(caller, rf"(?m)^    uses: \./\.github/workflows/pin-update\.yml\n    with:\n      tool: {tool}\n")
                self.assertIn(f"group: {tool}-update\n", caller)
                # A called workflow gets no more than its caller gives.
                self.assertEqual(permissions(caller), permissions(self.text))

    def test_no_workflow_calls_it_for_a_program_that_is_not_pinned(self):
        callers = sorted(path.name for path in (ROOT / ".github" / "workflows").glob("*.yml")
                         if "pin-update.yml" in path.read_text(encoding="utf-8") and path.name != "pin-update.yml")
        self.assertEqual(callers, [f"{tool}-update.yml" for tool in pinned_tools()])

    def test_the_unit_tests_that_check_it_run_the_bw_it_pins(self):
        for name in ("emulator-check.yml", "firmware-update.yml"):
            text = workflow(name)
            self.assertEqual(text.count("python3 tools/repo/pinned/beadwork.py"), text.count("unittest discover"), name)


class UpstreamIntegrationsTests(unittest.TestCase):
    """The weekly issue of upstream fixes that let the repository drop a
    workaround, kept by judge.py --issue (its tests: test_upstream_integration)."""

    def setUp(self):
        from tools.repo.upstream_integration import judge
        self.judge = judge
        self.text = workflow(judge.ISSUE_WORKFLOW)
        self.report = job(self.text, "report")

    def test_it_runs_weekly_and_by_hand(self):
        self.assertRegex(self.text, r'(?m)^  schedule:\n    - cron: "[0-9]+ [0-9]+ \* \* [0-6]"')
        self.assertRegex(self.text, r"(?m)^  workflow_dispatch:")

    def test_it_may_only_read_the_code_and_write_issues(self):
        self.assertIn("\npermissions: {}\n", self.text)
        permissions = re.search(r"    permissions:\n((?:      .*\n)+)", self.report).group(1)
        self.assertEqual(re.findall(r"^      ([\w-]+: \w+)", permissions, re.MULTILINE),
                         ["contents: read", "issues: write"])

    def test_the_issue_is_kept_with_the_pinned_bw_installed_and_nothing_else_touches_it(self):
        kept = self.report.index(f"run: python3 {self.judge.SCRIPT} --issue\n")
        self.assertLess(self.report.index("run: python3 tools/repo/pinned/beadwork.py\n"), kept)
        self.assertNotIn("gh ", self.text)


class MonthlyDryRunTests(unittest.TestCase):
    MONTHLY = "github.event.schedule == '0 6 1 * *'"

    def setUp(self):
        self.text = workflow("firmware-update.yml")

    def test_it_is_scheduled_and_is_a_dry_run(self):
        self.assertIn('cron: "0 6 1 * *"', self.text)
        self.assertIn(f"DRY_RUN: ${{{{ inputs.dry_run || {self.MONTHLY} }}}}", self.text)

    def test_it_takes_what_is_pinned_so_every_step_runs(self):
        self.assertIn('pinned_version(u.load_pins(), "esphome")', self.text)
        self.assertIn('pinned_version(u.load_pins(), "openbeken")', self.text)

    def test_it_merges_nothing_and_opens_no_issue(self):
        merge = self.text[self.text.index("\n  merge:"):]
        self.assertIn(self.MONTHLY.replace("==", "!="), merge.split("\n")[2])
        self.assertEqual(self.text.count(self.MONTHLY.replace("==", "!=")), 4)

    def test_it_publishes_nothing(self):
        # The publish job runs only on what the update job says to, which a dry run never does.
        self.assertIn("if: ${{ needs.update.outputs.publish == 'yes' }}", job(self.text, "publish"))
        made = job(self.text, "update")
        self.assertLess(made.index('if [ "$DRY_RUN" = true ]; then'), made.index('echo "publish=yes"'))


def job(text, name):
    """One job of a workflow, as written: from its name to the next job's."""
    start = text.index(f"\n  {name}:\n")
    following = re.search(r"\n(?:  #.*\n)*  [a-z-]+:\n", text[start + 1:])
    return text[start:start + 1 + following.start()] if following else text[start:]


class FirmwareUpdateTests(unittest.TestCase):
    """The weekly update builds with the releases' own tools, so the job that
    does can only read; what it made is pushed by a job that runs none of it,
    and only a pull request it opened is merged, which releases it."""

    def setUp(self):
        self.text = workflow("firmware-update.yml")

    def test_no_token_is_given_to_every_job(self):
        top = self.text[:self.text.index("\njobs:")]
        self.assertNotIn("github.token", top)

    def test_the_build_can_only_read(self):
        update = job(self.text, "update")
        permissions = re.search(r"    permissions:\n((?:      .*\n)+)", update).group(1)
        self.assertNotIn("write", permissions)
        self.assertIn("update_firmware.py esphome", update)
        self.assertIn("git bundle create", update)

    def test_the_publish_job_runs_nothing_of_the_update_and_checks_it_first(self):
        publish = job(self.text, "publish")
        self.assertIn("contents: write", publish)
        for update_code in (".venv", "update_firmware.py esphome", "update_firmware.py openbeken", "unittest",
                            "fault_suite", "pip install", "npm"):
            self.assertNotIn(update_code, publish)
        push = publish.index("git push")
        self.assertLess(publish.index('update_firmware.py publishable "$GITHUB_SHA" FETCH_HEAD'), push)
        self.assertLess(publish.index('leak_scan.py range "$GITHUB_SHA..FETCH_HEAD"'), push)
        # Run from this commit's checkout: the update's commit is fetched, never checked out.
        self.assertNotRegex(publish, r"git (checkout|switch)")

    def test_both_jobs_name_the_same_branch(self):
        made = re.search(r'branch="(firmware/[^"]+)"', job(self.text, "update")).group(1)
        published = re.search(r"BRANCH: (firmware/.+)", job(self.text, "publish")).group(1)
        self.assertEqual(re.sub(r"\$\{(\w+):-same\}", lambda m: m.group(1).lower(), made),
                         re.sub(r"\$\{\{ needs\.due\.outputs\.(\w+) \|\| 'same' \}\}", r"\1", published))

    def test_its_pull_request_lists_the_upstream_fixes_the_update_holds_and_never_fails_for_them(self):
        from tools.repo.upstream_integration import judge
        made = job(self.text, "update")
        said = made.index(f"python3 {judge.SCRIPT} --pull-request firmware-update.yml || true\n")
        self.assertLess(said, made.index("} > body.md"))

    def test_only_a_pull_request_it_opened_is_merged(self):
        merge = job(self.text, "merge")
        listed = merge[merge.index("gh pr list"):merge.index("; do")]
        self.assertIn("--author app/github-actions", listed)
        self.assertIn("select(.isCrossRepository | not)", listed)
        self.assertIn('select(.headRefName | startswith(\\"firmware/\\"))', listed)
