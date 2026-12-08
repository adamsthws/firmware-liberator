"""The dev container (.devcontainer/, tools/repo/devcontainer_init.sh): what it
mounts and why, that nothing of one person's computer is written in it, that
everything it pins is pinned and kept up to date, and that the versions in it
are the ones CI tests with."""

import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FOLDER = ROOT / ".devcontainer"
INIT = ROOT / "tools" / "repo" / "devcontainer_init.sh"
# Where Claude Code keeps its own settings file when told its folder (found by
# running `claude mcp add --scope user` with CLAUDE_CONFIG_DIR set).
CLAUDE_FOLDER = "${localEnv:HOME}/.claude"

# Every path of a checkout is the same inside the container as on your computer:
# the folder holding the checkout is mounted at its own path, so the tool's
# `docker run -v PATH:...` for the emulators, which Docker runs on your
# computer, finds the same files.
WORKSPACE_MOUNT = "source=${localWorkspaceFolder}/..,target=${localWorkspaceFolder}/..,type=bind"
WORKSPACE_FOLDER = "${localWorkspaceFolder}"
# What a mount's source may begin with: the checkout, the lock folder, a named
# volume. Never your home folder: what of it the container mounts, it mounts
# through .git/devcontainer-host (HOST_FOLDER), so that no start makes anything there.
SOURCES = ("${localWorkspaceFolder}", "/run/lock", "/tmp", "firmware-liberator-")
HOST_FOLDER = "${localWorkspaceFolder}/.git/devcontainer-host"
# What the container mounts from your home folder: the name in the host folder, and the path
# below your home folder, which is also where the container mounts it.
HOME_MOUNTS = {"claude": ".claude", "gh": ".config/gh", "ssh": ".ssh"}
# Sharing the computer's network and processes is what lets the tool find a
# device by its MAC address, a device reach the tool back, and bw's sync lock
# (tools/repo/beadwork/sync.sh) see a sync of the host's through ps.
RUN_ARGS = ("--network=host", "--pid=host")
# The emulators' claims on instance numbers and cores (emulator_instances.py)
# are files under it: a container with a /run/lock of its own claims blind to
# yours.
LOCK_FOLDER = "/run/lock"
# The temporary folders tools make and give to `docker run -v` (oldest_python.py's
# tree, say): Docker runs on your computer, where a path of the container's own
# /tmp is not.
TEMP_FOLDER = "/tmp"
# The editor tools it installs (not pinned: they update themselves), and where
# the virtual environment's Python and shellcheck, which the settings point the
# Python and shellcheck extensions at, are.
EXTENSIONS = (
    "anthropic.claude-code",
    "ms-python.python",
    "ms-python.vscode-pylance",
    "ms-python.debugpy",
    "timonwong.shellcheck",
    "ms-vscode.powershell",
    "bierner.markdown-preview-github-styles",
)
VENV_BIN = "${containerWorkspaceFolder}/.venv/bin"
# Where on your computer a person's own path would show.
PERSONAL = re.compile(r"/home/|/Users/|[A-Za-z]:\\")


def config() -> dict:
    return json.loads((FOLDER / "devcontainer.json").read_text(encoding="utf-8"))


def mounts() -> list[dict[str, str]]:
    return [dict(part.split("=", 1) if "=" in part else (part, "") for part in text.split(","))
            for text in config()["mounts"]]


def workflow(name: str) -> str:
    return (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")


class ConfigTests(unittest.TestCase):
    def test_the_folder_holding_the_checkout_is_mounted_at_its_own_path(self):
        self.assertEqual(config()["workspaceMount"], WORKSPACE_MOUNT)
        self.assertEqual(config()["workspaceFolder"], WORKSPACE_FOLDER)

    def test_it_shares_the_computers_network_and_processes(self):
        for arg in RUN_ARGS:
            self.assertIn(arg, config()["runArgs"])

    def test_the_lock_folder_is_the_computers_own(self):
        self.assertIn(LOCK_FOLDER, [mount["source"] for mount in mounts()])
        self.assertIn(LOCK_FOLDER, [mount["target"] for mount in mounts()])

    def test_the_temporary_folder_is_the_computers_own(self):
        self.assertIn(TEMP_FOLDER, [mount["source"] for mount in mounts()])
        self.assertIn(TEMP_FOLDER, [mount["target"] for mount in mounts()])

    def test_each_mount_is_from_and_to_the_same_place_for_anyone(self):
        for mount in mounts():
            with self.subTest(mount=mount):
                self.assertTrue(mount["source"].startswith(SOURCES), mount)
                if mount["type"] == "bind":
                    if mount["source"].startswith(HOST_FOLDER):
                        self.assertTrue(mount["target"].startswith("${localEnv:HOME}/"), mount)
                    else:
                        self.assertEqual(mount["source"], mount["target"])

    def test_the_virtual_environment_is_the_containers_own(self):
        volumes = [mount for mount in mounts() if mount["type"] == "volume"]
        self.assertEqual([mount["target"] for mount in volumes], ["${localWorkspaceFolder}/.venv"])

    def test_what_the_container_takes_from_your_home_folder_comes_through_the_host_folder(self):
        by_target = {mount["target"]: mount["source"] for mount in mounts()}
        for name, path in HOME_MOUNTS.items():
            with self.subTest(name=name):
                self.assertEqual(by_target[f"${{localEnv:HOME}}/{path}"], f"{HOST_FOLDER}/{name}")
        self.assertFalse([mount for mount in mounts() if mount["source"].startswith("${localEnv:HOME}")])

    def test_ssh_keys_are_read_only(self):
        self.assertTrue([mount for mount in mounts() if mount["source"].endswith("/devcontainer-host/ssh") and "readonly" in mount])

    def test_nothing_of_one_persons_computer_is_in_the_folder(self):
        for path in sorted(path for path in FOLDER.iterdir() if path.is_file()):
            with self.subTest(path=path.name):
                self.assertIsNone(PERSONAL.search(path.read_text(encoding="utf-8")))
        self.assertEqual(config()["remoteUser"], "${localEnv:USER}")
        self.assertEqual(set(config()["build"]["args"].values()), {"${localEnv:USER}", "${localEnv:HOME}"})

    def test_the_pinned_tools_and_then_the_virtual_environment_are_first_on_the_path(self):
        self.assertTrue(config()["remoteEnv"]["PATH"].startswith(
            "${containerWorkspaceFolder}/tools/repo/bin:${containerWorkspaceFolder}/.venv/bin:"))

    def test_claude_code_keeps_everything_in_the_mounted_folder(self):
        # A single-file mount of ~/.claude.json cannot be replaced by a rename,
        # which is how a settings file may be saved.
        self.assertEqual(config()["remoteEnv"]["CLAUDE_CONFIG_DIR"], CLAUDE_FOLDER)
        self.assertIn(CLAUDE_FOLDER, [mount["target"] for mount in mounts()])
        self.assertEqual([mount for mount in mounts() if mount["source"].endswith(".claude.json")], [])

    def test_the_editor_extensions_are_installed(self):
        self.assertEqual(sorted(config()["customizations"]["vscode"]["extensions"]), sorted(EXTENSIONS))

    def test_python_and_shellcheck_use_the_pinned_ones_in_the_virtual_environment(self):
        settings = config()["customizations"]["vscode"]["settings"]
        self.assertEqual(settings["python.defaultInterpreterPath"], f"{VENV_BIN}/python")
        self.assertEqual(settings["shellcheck.executablePath"], f"{VENV_BIN}/shellcheck")

    def test_the_terminal_does_not_activate_the_environment_the_path_already_has(self):
        settings = config()["customizations"]["vscode"]["settings"]
        self.assertIs(settings["python.terminal.activateEnvironment"], False)
        self.assertEqual(config()["remoteEnv"]["PATH"].split(":")[1], VENV_BIN)

    def test_the_editor_does_not_watch_the_folders_that_are_many_or_large(self):
        watched = config()["customizations"]["vscode"]["settings"]["files.watcherExclude"]
        self.assertEqual(watched, {f"**/{folder}/**": True for folder in
                                   (".claude/worktrees", "captures", ".venv", "node_modules",
                                    ".git/devcontainer-host")})

    def test_the_editor_does_not_search_the_links_to_your_folders(self):
        settings = config()["customizations"]["vscode"]["settings"]
        self.assertEqual(settings["search.exclude"], {"**/.git/devcontainer-host/**": True})

    def test_the_initialize_command_runs_the_script_in_tools_repo(self):
        self.assertEqual(config()["initializeCommand"], f"sh {INIT.relative_to(ROOT).as_posix()}")


class SetupTests(unittest.TestCase):
    def setup_script(self) -> str:
        command = config()["postCreateCommand"]
        self.assertTrue((ROOT / command).is_file(), command)
        return (ROOT / command).read_text(encoding="utf-8")

    def test_it_is_set_up_as_any_checkout_is(self):
        text = self.setup_script()
        self.assertRegex(text, r"(?m)^tools/repo/setup-dev$")
        self.assertRegex(text, r"(?m)^python3 tools/repo/leak_scan\.py install$")

    def test_it_installs_every_pinned_program(self):
        # setup-dev installs each pin in tools/repo/pinned by its name (test_setup_dev.py): what
        # the container gets is every pin there, each with the installer setup-dev runs for it.
        pins = sorted((ROOT / "tools" / "repo" / "pinned").glob("*.json"))
        self.assertTrue(pins)
        setup = (ROOT / "tools" / "repo" / "setup-dev").read_text(encoding="utf-8")
        self.assertIn('for pin in "$root"/tools/repo/pinned/*.json; do', setup)
        self.assertIn('"$python" "${pin%.json}.py"', setup)
        for pin in pins:
            with self.subTest(program=pin.stem):
                self.assertTrue(pin.with_suffix(".py").is_file())

    def test_the_virtual_environment_volume_is_given_to_the_user_before_it_is_used(self):
        # Docker makes a new volume root's.
        text = self.setup_script()
        chown = re.search(r'(?m)^sudo chown "\$\(id -u\):\$\(id -g\)" \.venv$', text)
        self.assertIsNotNone(chown)
        self.assertLess(chown.start(), re.search(r"(?m)^tools/repo/setup-dev$", text).start())
        volume = [mount for mount in mounts() if mount["type"] == "volume"][0]
        self.assertEqual(volume["target"], "${localWorkspaceFolder}/.venv")


class ImageTests(unittest.TestCase):
    """The Dockerfile makes the image's user you, and holds Claude Code's managed settings."""

    def dockerfile(self) -> str:
        return (FOLDER / "Dockerfile").read_text(encoding="utf-8")

    def test_the_names_come_from_the_build_args(self):
        text = self.dockerfile()
        for name in config()["build"]["args"]:
            self.assertRegex(text, rf"(?m)^ARG {name}$")

    def test_the_user_group_home_and_sudo_rule_are_renamed(self):
        # Anchored to the start of a command line of the RUN, so that a line
        # commented out, or a sed aimed at another file, does not count.
        text = self.dockerfile()
        for command in (
            r'usermod --login "\$USERNAME" --home "\$USER_HOME" --move-home vscode \\',
            r'&& groupmod --new-name "\$USERNAME" vscode \\',
            r'&& sed -i "s/\^vscode /\$USERNAME /" /etc/sudoers\.d/vscode; \\',
        ):
            self.assertRegex(text, rf"(?m)^\s+{command}$")

    def test_the_managed_settings_are_copied_to_where_claude_code_reads_them_as_root_with_mode_0644(self):
        from tools.repo.beadwork import claude_hooks
        text, path = self.dockerfile(), re.escape(str(claude_hooks.MANAGED_SETTINGS))
        self.assertTrue((FOLDER / "claude-managed-settings.json").is_file())
        self.assertRegex(text, rf"(?m)^COPY claude-managed-settings\.json {path}$")
        self.assertRegex(text, rf"(?m)^RUN chown root:root {path} \\\n    && chmod 0644 {path}$")

    def test_the_sudoers_file_keeps_a_name_without_a_dot(self):
        self.assertNotIn("mv /etc/sudoers.d", self.dockerfile())


class PinTests(unittest.TestCase):
    def test_the_image_is_pinned_by_its_digest(self):
        self.assertRegex((FOLDER / "Dockerfile").read_text(encoding="utf-8"), r"(?m)^FROM \S+@sha256:[0-9a-f]{64}$")

    def test_each_feature_is_pinned_by_the_lock_file(self):
        locked = json.loads((FOLDER / "devcontainer-lock.json").read_text(encoding="utf-8"))["features"]
        self.assertEqual(sorted(locked), sorted(config()["features"]))
        for feature, pin in locked.items():
            with self.subTest(feature=feature):
                self.assertRegex(pin["resolved"], r"@sha256:[0-9a-f]{64}$")

    def test_dependabot_moves_both(self):
        text = (ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8")
        self.assertRegex(text, r"package-ecosystem: devcontainers\n    directory: /\n")
        self.assertRegex(text, r"package-ecosystem: docker\n    directory: /\.devcontainer\n")

    def test_what_dependabot_moves_is_built_before_it_is_merged(self):
        build = workflow("devcontainer.yml")
        self.assertRegex(build, r"(?m)^  pull_request:\n    paths:\n(      - .+\n)*      - \.devcontainer/\*\*\n")
        self.assertRegex(build, r"(?m)^    name: (dev container)$")
        merge = workflow("dependabot-merge.yml")
        self.assertIn('select(.name == "dev container")', merge)
        # A pull request merged only once built, and one brought up to date built again.
        self.assertRegex(merge, r'(?s)CLEAN\)\n\s+if changes_dev_container "\$number" && ! dev_container_built "\$number"')
        self.assertIn('gh workflow run -R "$GITHUB_REPOSITORY" devcontainer.yml --ref "$branch"', merge)

    def test_the_merge_waits_for_the_build_on_the_paths_the_build_runs_for(self):
        build_paths = re.findall(r"(?m)^      - (\S+)$", workflow("devcontainer.yml").split("pull_request:")[1].split("workflow_dispatch")[0])
        expected = {path[:-2].replace(".", r"\.") if path.endswith("**") else path.replace(".", r"\.") + "$"
                    for path in build_paths}
        gate = re.search(r"(?m)^ *dev_container_paths='\^\((.+)\)'$", workflow("dependabot-merge.yml")).group(1)
        self.assertEqual(set(gate.split("|")), expected)


class MergeGateTests(unittest.TestCase):
    """The merge workflow's own shell (dev_container_built, changes_dev_container, the CLEAN case's gate and
    the update step), run as the workflow runs it (bash -e) with a gh on PATH that answers as told."""

    FAKE_GH = """#!/bin/sh
echo "$*" >> "$GH_LOG"
case "$1 $2" in
"pr diff") if [ -n "$GH_DIFF_FAILS" ]; then echo "HTTP 502" >&2; exit 1; fi; printf '%s\\n' $GH_FILES ;;
"pr checks") printf '%s\\n' $GH_BUCKETS; exit "${GH_CHECKS_EXIT:-0}" ;;
"pr view") echo "abc123 branch" ;;
"api repos/o/r/compare/main...abc123") echo 1 ;;
esac
exit 0
"""

    @staticmethod
    def piece(start: str, end: str) -> str:
        merge = workflow("dependabot-merge.yml")
        first = merge.index(start)
        return "\n".join(line[10:] for line in merge[first:merge.index(end, first)].splitlines())

    def run_gate(self, code: str, *, files="README.md", buckets="", checks_exit=0, diff_fails=False) -> str:
        """The calls the code made to gh."""
        with tempfile.TemporaryDirectory() as folder:
            gh = Path(folder) / "gh"
            gh.write_text(self.FAKE_GH, encoding="utf-8")
            gh.chmod(0o755)
            log = Path(folder) / "log"
            env = {**os.environ, "PATH": f"{folder}{os.pathsep}{os.environ['PATH']}", "GITHUB_REPOSITORY": "o/r",
                   "GH_LOG": str(log), "GH_FILES": files, "GH_BUCKETS": buckets, "GH_CHECKS_EXIT": str(checks_exit),
                   "GH_DIFF_FAILS": "1" if diff_fails else ""}
            done = subprocess.run(["bash", "-e", "-c", code], env=env, capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr)
            return log.read_text(encoding="utf-8") if log.exists() else ""

    def merged(self, **answers) -> bool:
        """Whether the CLEAN case would merge pull request 1, as the workflow's text reads."""
        code = (self.piece("          dev_container_paths=", "          # Behind main")
                + "\nfor number in 1; do\n"
                + self.piece("                  if changes_dev_container", "                  merged=1")
                + "\ndone\n")
        return "pr merge" in self.run_gate(code, **answers)

    def brought_up_to_date(self, **answers) -> str:
        code = (self.piece("          dev_container_paths=", "          # Behind main")
                + "\n" + self.piece("          brought_up_to_date() {", "          for number in")
                + "\nbrought_up_to_date 1\n")
        return self.run_gate(code, **answers)

    def test_a_pull_request_that_changes_a_path_of_the_build_waits_for_it(self):
        for path in ("requirements/x.txt", ".devcontainer/Dockerfile", "tools/repo/setup-dev",
                     "tools/repo/pinned/jq.json", "tools/repo/lint.py", "tests/run.py"):
            with self.subTest(path=path):
                self.assertFalse(self.merged(files=f"README.md {path}"))

    def test_one_that_changes_none_merges_whatever_the_build(self):
        self.assertTrue(self.merged(files="README.md tools/repo2/x tests/run.pyc", buckets="fail", checks_exit=1))

    def test_one_whose_files_cannot_be_listed_waits(self):
        self.assertFalse(self.merged(diff_fails=True, buckets="fail", checks_exit=1))

    def test_one_with_a_passed_build_merges(self):
        self.assertTrue(self.merged(files=".devcontainer/Dockerfile", buckets="pass"))

    def test_one_with_a_failed_pending_or_missing_build_does_not(self):
        for buckets, checks_exit in (("fail", 1), ("pending", 8), ("", 8), ("skipping", 0), ("cancel", 1)):
            with self.subTest(buckets=buckets):
                self.assertFalse(self.merged(files=".devcontainer/Dockerfile", buckets=buckets,
                                             checks_exit=checks_exit))

    def test_a_pass_counts_though_gh_exits_nonzero_while_other_checks_pend(self):
        self.assertTrue(self.merged(files=".devcontainer/Dockerfile", buckets="pass", checks_exit=8))

    def test_one_brought_up_to_date_has_the_build_run_again_only_if_it_changes_it(self):
        self.assertIn("workflow run -R o/r devcontainer.yml --ref branch",
                      self.brought_up_to_date(files=".devcontainer/Dockerfile"))
        self.assertNotIn("devcontainer.yml", self.brought_up_to_date(files="README.md"))
        self.assertIn("workflow run -R o/r lint.yml --ref branch", self.brought_up_to_date(files="README.md"))


class CiVersionTests(unittest.TestCase):
    """The container tests with what CI tests with."""

    def test_python_is_the_unit_tests_main_one(self):
        ci = re.search(r'python-version: "(3\.\d+)\.\d+"', workflow("emulator-check.yml")).group(1)
        image = re.search(r"(?m)^FROM \S+/python:(\d\.\d+)-", (FOLDER / "Dockerfile").read_text(encoding="utf-8"))
        self.assertEqual(image.group(1), ci)

    def test_node_is_the_websites(self):
        ci = re.search(r'node-version: "(\d+)"', workflow("website.yml")).group(1)
        self.assertEqual(config()["features"]["ghcr.io/devcontainers/features/node:1"]["version"], ci)

    def test_psscriptanalyzer_is_the_linters(self):
        ci = re.search(r"-RequiredVersion (\S+)", workflow("lint.yml")).group(1)
        self.assertIn(f"-RequiredVersion {ci} ", (FOLDER / "post-create.sh").read_text(encoding="utf-8"))


# The checkouts these tests make are not the one a GIT_DIR in the environment names.
GIT_ENV = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}


@unittest.skipIf(shutil.which("git") is None or shutil.which("sh") is None, "needs git and sh")
class InitScriptTests(unittest.TestCase):
    """tools/repo/devcontainer_init.sh, run in a checkout of its own and a home folder of its own."""

    def setUp(self):
        self.temp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.temp, ignore_errors=True)
        self.home = self.temp / "home"
        self.home.mkdir()
        self.checkout = self.temp / "checkout"
        (self.checkout / "tools" / "repo").mkdir(parents=True)
        shutil.copy(INIT, self.checkout / "tools" / "repo")
        self.git(self.checkout, "init", "-q")
        self.git(self.checkout, "commit", "-q", "--allow-empty", "-m", "first")

    def git(self, where, *args):
        subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@example.com", "-c", "commit.gpgsign=false",
                        *args], cwd=where, env=GIT_ENV, check=True, capture_output=True)

    def run_script(self, checkout, user="someone"):
        env = {**GIT_ENV, "HOME": str(self.home), "USER": user}
        return subprocess.run(["sh", str(checkout / "tools" / "repo" / "devcontainer_init.sh")], env=env,
                              capture_output=True, text=True)

    def host(self, name):
        return self.checkout / ".git" / "devcontainer-host" / name

    def home_tree(self):
        return sorted((str(path.relative_to(self.home)), path.is_symlink()) for path in self.home.rglob("*"))

    def start(self, checkout=None):
        done = self.run_script(checkout or self.checkout)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done

    def test_where_you_have_none_it_makes_private_folders_and_nothing_in_your_home_folder(self):
        before = self.home_tree()
        self.start()
        self.assertEqual(self.home_tree(), before)
        for name in HOME_MOUNTS:
            with self.subTest(name=name):
                self.assertTrue(self.host(name).is_dir())
                self.assertFalse(self.host(name).is_symlink())
                self.assertEqual(os.listdir(self.host(name)), [])

    def test_where_you_have_them_the_folders_are_links_to_yours(self):
        for path in HOME_MOUNTS.values():
            (self.home / path).mkdir(parents=True)
        self.start()
        for name, path in HOME_MOUNTS.items():
            with self.subTest(name=name):
                self.assertTrue(self.host(name).is_symlink())
                self.assertEqual(self.host(name).resolve(), (self.home / path).resolve())
        (self.host("gh") / "hosts.yml").write_text("x", encoding="utf-8")
        self.assertTrue((self.home / ".config" / "gh" / "hosts.yml").is_file())

    def test_it_copies_your_claude_settings_into_the_container_once(self):
        (self.home / ".claude").mkdir()
        (self.home / ".claude.json").write_text('{"a": 1}', encoding="utf-8")
        self.start()
        inside = self.home / ".claude" / ".claude.json"
        self.assertEqual(inside.read_text(encoding="utf-8"), '{"a": 1}')
        inside.write_text('{"b": 2}', encoding="utf-8")
        self.start()
        self.assertEqual(inside.read_text(encoding="utf-8"), '{"b": 2}')
        self.assertEqual((self.home / ".claude.json").read_text(encoding="utf-8"), '{"a": 1}')

    def test_without_a_claude_folder_your_settings_file_is_not_copied_anywhere(self):
        (self.home / ".claude.json").write_text('{"a": 1}', encoding="utf-8")
        before = self.home_tree()
        self.start()
        self.assertEqual(self.home_tree(), before)
        self.assertEqual(os.listdir(self.host("claude")), [])

    def test_it_makes_no_settings_file_where_you_have_none(self):
        (self.home / ".claude").mkdir()
        self.start()
        self.assertFalse((self.home / ".claude.json").exists())
        self.assertFalse((self.home / ".claude" / ".claude.json").exists())

    def test_starting_Claude_Code_later_links_your_folder_at_the_next_start(self):
        self.start()
        self.assertFalse(self.host("claude").is_symlink())
        (self.home / ".claude").mkdir()
        (self.home / ".claude.json").write_text('{"a": 1}', encoding="utf-8")
        self.start()
        self.assertEqual(self.host("claude").resolve(), (self.home / ".claude").resolve())
        self.assertEqual((self.home / ".claude" / ".claude.json").read_text(encoding="utf-8"), '{"a": 1}')

    def test_what_the_container_kept_before_you_had_a_folder_is_kept_aside_and_said(self):
        self.start()
        (self.host("gh") / "hosts.yml").write_text("kept", encoding="utf-8")
        (self.home / ".config" / "gh").mkdir(parents=True)
        done = self.start()
        self.assertTrue(self.host("gh").is_symlink())
        self.assertIn("kept as gh.unlinked.", done.stderr)
        (kept,) = self.host("gh").parent.glob("gh.unlinked.*")
        self.assertEqual((kept / "hosts.yml").read_text(encoding="utf-8"), "kept")

    def test_an_empty_private_folder_is_replaced_without_a_word(self):
        self.start()
        (self.home / ".config" / "gh").mkdir(parents=True)
        self.assertEqual(self.start().stderr, "")
        self.assertEqual(list(self.host("gh").parent.glob("gh.unlinked.*")), [])

    def test_when_your_folder_goes_the_link_gives_way_to_a_private_folder_and_yours_is_untouched(self):
        (self.home / ".claude").mkdir()
        (self.home / ".claude" / "memory").write_text("m", encoding="utf-8")
        self.start()
        shutil.move(self.home / ".claude", self.temp / "elsewhere")
        self.start()
        self.assertFalse(self.host("claude").is_symlink())
        self.assertTrue(self.host("claude").is_dir())
        self.assertEqual((self.temp / "elsewhere" / "memory").read_text(encoding="utf-8"), "m")

    def test_a_second_start_changes_nothing(self):
        for path in (".claude", ".ssh"):
            (self.home / path).mkdir()
        self.start()
        (self.host("gh") / "kept").write_text("k", encoding="utf-8")
        shape = lambda: sorted((str(p.relative_to(self.checkout)), p.is_symlink(), os.readlink(p) if p.is_symlink() else "")
                               for p in (self.checkout / ".git" / "devcontainer-host").rglob("*"))
        before, home = shape(), self.home_tree()
        done = self.start()
        self.assertEqual((shape(), self.home_tree(), done.stderr), (before, home, ""))

    def test_the_host_folder_is_not_in_the_working_tree(self):
        (self.home / ".ssh").mkdir()
        self.start()
        self.assertFalse((self.checkout / ".devcontainer").exists())
        done = subprocess.run(["git", "status", "--short", "--ignored"], cwd=self.checkout, env=GIT_ENV,
                              capture_output=True, text=True)
        self.assertNotIn("devcontainer-host", done.stdout)

    def start_at_once(self, count=20):
        env = {**GIT_ENV, "HOME": str(self.home), "USER": "someone"}
        script = str(self.checkout / "tools" / "repo" / "devcontainer_init.sh")
        running = [subprocess.Popen(["sh", script], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    text=True) for _ in range(count)]
        results = [(run.wait(), run.stderr.read()) for run in running]
        for run in running:
            run.stderr.close()
            run.stdout.close()
        self.assertEqual([code for code, _ in results if code != 0], [], results)
        for name, path in HOME_MOUNTS.items():
            self.assertEqual(self.host(name).resolve(), (self.home / path).resolve())
        self.assertEqual([p for p in self.home.rglob("*") if p.is_symlink()], [])
        self.assertEqual([p.name for p in self.host("gh").parent.iterdir() if p.name not in HOME_MOUNTS], [])

    def test_starts_at_once_all_succeed_and_make_no_link_inside_your_folders(self):
        for path in HOME_MOUNTS.values():
            (self.home / path).mkdir(parents=True)
        for round_ in range(3):
            with self.subTest(round=round_):
                for name in HOME_MOUNTS:   # a round starts from none and from a link alike
                    if round_ == 0 and self.host(name).is_symlink():
                        self.host(name).unlink()
                self.start_at_once()

    def test_starts_at_once_where_a_link_points_elsewhere_all_succeed(self):
        for path in HOME_MOUNTS.values():
            (self.home / path).mkdir(parents=True)
        for round_ in range(5):
            with self.subTest(round=round_):
                host = self.checkout / ".git" / "devcontainer-host"
                shutil.rmtree(host, ignore_errors=True)
                host.mkdir()
                for name in HOME_MOUNTS:
                    (host / name).symlink_to(self.temp / "elsewhere")
                self.start_at_once()

    def test_starts_at_once_where_a_private_folder_becomes_a_link_all_succeed(self):
        for round_ in range(5):
            with self.subTest(round=round_):
                shutil.rmtree(self.checkout / ".git" / "devcontainer-host", ignore_errors=True)
                shutil.rmtree(self.home, ignore_errors=True)
                self.home.mkdir()
                self.start()
                for path in HOME_MOUNTS.values():
                    (self.home / path).mkdir(parents=True)
                self.start_at_once()

    def test_the_lock_is_gone_after_a_start_that_went_well_and_one_that_failed(self):
        lock = self.checkout / ".git" / "devcontainer-host" / ".lock"
        self.start()
        self.assertFalse(lock.exists())
        self.host("gh").rmdir()
        self.host("gh").write_text("x", encoding="utf-8")
        self.assertEqual(self.run_script(self.checkout).returncode, 1)
        self.assertFalse(lock.exists())

    def test_a_lock_left_by_a_start_that_died_is_taken_over(self):
        self.start()
        lock = self.checkout / ".git" / "devcontainer-host" / ".lock"
        lock.mkdir()
        (self.home / ".ssh").mkdir()
        done = self.run_script(self.checkout)   # waits the script's own 10 seconds
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(self.host("ssh").is_symlink())
        self.assertFalse(lock.exists())

    def test_a_lock_changing_hands_is_not_taken_over_however_long_the_wait(self):
        # Two holders of 6 s each: 12 s of waiting in all, but neither held it
        # for the 10 s that mark a start that died.
        self.start()
        lock = self.checkout / ".git" / "devcontainer-host" / ".lock"
        lock.mkdir()
        (lock / "pid").write_text("111\n", encoding="utf-8")
        seen = []

        def hold():
            time.sleep(6)
            (lock / "pid").write_text("222\n", encoding="utf-8")
            time.sleep(6)
            seen.append((lock / "pid").read_text(encoding="utf-8") if (lock / "pid").exists() else None)
            (lock / "pid").unlink()
            lock.rmdir()

        holder = threading.Thread(target=hold)
        holder.start()
        done = self.run_script(self.checkout)
        holder.join()
        self.assertEqual((done.returncode, seen), (0, ["222\n"]), done.stderr)
        self.assertFalse(lock.exists())

    def test_the_private_folders_are_for_you_alone(self):
        self.start()
        for name in HOME_MOUNTS:
            with self.subTest(name=name):
                self.assertEqual(self.host(name).stat().st_mode & 0o777, 0o700)

    def test_a_file_in_the_way_is_said_and_refused(self):
        self.start()
        self.host("gh").rmdir()
        self.host("gh").write_text("x", encoding="utf-8")
        done = self.run_script(self.checkout)
        self.assertEqual(done.returncode, 1)
        self.assertIn("in the way", done.stderr)

    def test_it_leaves_what_there_is_as_it_is(self):
        (self.home / ".ssh").mkdir(mode=0o750)
        self.start()
        if os.name == "posix":
            self.assertEqual((self.home / ".ssh").stat().st_mode & 0o777, 0o750)

    def test_it_refuses_a_user_the_image_cannot_rename(self):
        for user in ("root", ""):
            with self.subTest(user=user):
                done = self.run_script(self.checkout, user)
                self.assertEqual(done.returncode, 1)
                self.assertIn("other than root", done.stderr)
                self.assertEqual(self.home_tree(), [])
                self.assertFalse((self.checkout / ".git" / "devcontainer-host").exists())

    def test_it_refuses_a_linked_worktree(self):
        linked = self.temp / "linked"
        self.git(self.checkout, "worktree", "add", "-q", "-b", "other", str(linked))
        (linked / "tools" / "repo").mkdir(parents=True, exist_ok=True)
        shutil.copy(INIT, linked / "tools" / "repo")
        done = self.run_script(linked)
        self.assertEqual(done.returncode, 1)
        self.assertIn("main checkout", done.stderr)
        self.assertEqual(self.home_tree(), [])
        self.assertFalse((linked / ".devcontainer").exists())
        self.assertFalse((self.checkout / ".git" / "devcontainer-host").exists())


if __name__ == "__main__":
    unittest.main()
