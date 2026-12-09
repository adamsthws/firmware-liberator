"""bw's issues synced with their remote through the leak scan
(tools/repo/beadwork/sync.sh, tools/repo/bin/bw,
tools/repo/beadwork/README.md), with the pinned bw in
throwaway repositories and local bare ones as their remotes. bw
writes nothing in your home folder (HOME is the test's own) and asks GitHub
for no newer release (its once-a-day check is marked done). A `sleep` that
waits for nothing, first on PATH, notes the sync's waits.

Where the pinned bw is not installed (tools/repo/pinned/beadwork.py) these are
skipped, saying so; in CI, which installs it, they fail."""

import datetime as dt
import json
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from tools.repo.pinned import beadwork as bw_install
from tools.repo.pinned import jq as jq_install

ROOT = Path(__file__).resolve().parents[2]
WRAPPER = ROOT / "tools" / "repo" / "bin" / "bw"
JQ_WRAPPER = ROOT / "tools" / "repo" / "bin" / "jq"
SYNC = ROOT / "tools" / "repo" / "beadwork" / "sync.sh"
FIND_PYTHON = ROOT / "tools" / "repo" / "find_python.sh"
PINNED_PROGRAM = ROOT / "tools" / "repo" / "pinned" / "program.sh"
LEAK_SCAN = ROOT / "tools" / "repo" / "leak_scan.py"
BW = bw_install.binary_path(platform.system())
BRANCH = "beadwork"
OUTCOME = "beadwork-sync.outcome"
# A GitHub token's shape, which the leak scan refuses; split so the tree scan
# passes over this file.
LEAK = "ghp_" + "a" * 36


def constant(name):
    """A constant of the sync script's, as it sets it."""
    return re.search(rf"^{name}=(\S+)", SYNC.read_text(encoding="utf-8"), re.MULTILINE).group(1).strip('"')


LOCK = constant("LOCK")


def bw_or_skip():
    """The pinned bw, installed: in CI a failure where it is not."""
    if bw_install.installed(bw_install.load_pin(), platform.system(), platform.machine()):
        return
    if os.environ.get("CI"):
        raise AssertionError(f"the pinned bw is not installed at {BW}: python3 tools/repo/pinned/beadwork.py")
    raise unittest.SkipTest(f"the pinned bw is not installed ({BW}): python3 tools/repo/pinned/beadwork.py")


def copy_into(top, *paths):
    """Each of PATHS, files of this checkout, copied to the same place under TOP."""
    for path in paths:
        (top / path.relative_to(ROOT)).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(path, top / path.relative_to(ROOT))


def script(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n" + text, encoding="utf-8")
    path.chmod(0o755)


class Sandbox:
    """A temporary home, a bare remote and the checkouts that share it, each
    with a pre-push hook that runs the leak scan on what it pushes, unless
    made without."""

    def __init__(self, test: unittest.TestCase):
        tmp = tempfile.TemporaryDirectory()
        test.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name).resolve()
        home = self.top / "home"
        self.slept = self.top / "slept"
        script(self.top / "bin" / "sleep", f'echo "$*" >> "{self.slept}"\n')
        self.env = {key: value for key, value in os.environ.items() if not key.startswith(("GIT_", "BEADWORK_"))}
        self.env.update(HOME=str(home), XDG_CACHE_HOME=str(home / ".cache"), XDG_CONFIG_HOME=str(home / ".config"),
                        GIT_CONFIG_NOSYSTEM="1", NO_COLOR="1",
                        PATH=f"{self.top / 'bin'}{os.pathsep}{os.environ['PATH']}")
        # bw's version check, done today: it asks GitHub nothing (os.UserCacheDir, Linux's and macOS's).
        stamp = json.dumps({"last_check": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")})
        for cache in (home / ".cache" / "bw", home / "Library" / "Caches" / "bw"):
            cache.mkdir(parents=True)
            (cache / "version-check.json").write_text(stamp, encoding="utf-8")
        # The pre-push hook's leak scan, run on the throwaway repository: GIT_DIR
        # points its git there.
        self.hooks = self.top / "hooks"
        script(self.hooks / "pre-push",
               f'GIT_DIR=$(git rev-parse --absolute-git-dir) exec "{sys.executable}" -I "{LEAK_SCAN}" push\n')
        self.remote = self.bare("remote.git")

    def bare(self, name):
        where = self.top / name
        self.git(self.top, "init", "-q", "--bare", "-b", "main", str(where))
        return where

    def run(self, cwd, *command, env=None, check=True, stdin=None):
        done = subprocess.run([str(part) for part in command], cwd=cwd, env=env or self.env, capture_output=True,
                              text=True, timeout=120, input=stdin)
        if check and done.returncode:
            raise AssertionError(f"{command}: {done.returncode}\n{done.stdout}{done.stderr}")
        return done

    def git(self, cwd, *args):
        return self.run(cwd, "git", *args).stdout.strip()

    def checkout(self, name, first=False, hooks=True, remote="origin"):
        where = self.top / name
        if first:
            self.git(self.top, "init", "-q", "-b", "main", str(where))
            self.git(where, "remote", "add", remote, str(self.remote))
        else:
            self.git(self.top, "clone", "-q", "-o", remote, str(self.remote), str(where))
        for key, value in (("user.name", name), ("user.email", f"{name}@example.com"), ("commit.gpgsign", "false")):
            self.git(where, "config", key, value)
        if hooks:
            self.git(where, "config", "core.hooksPath", str(self.hooks))
        if first:
            self.git(where, "commit", "-q", "--allow-empty", "-m", "start")
            self.git(where, "push", "-q", remote, "main")
        self.bw(where, "init")
        return where

    def bw(self, where, *args):
        return self.run(where, BW, *args).stdout

    def create(self, where, title):
        return self.bw(where, "create", title).split()[1].rstrip(":")

    def sync(self, where, *args, env=None, check=False):
        return self.run(where, "sh", WRAPPER, "sync", *args, env=env, check=check)

    def tip(self, where, ref=f"refs/heads/{BRANCH}"):
        return self.run(where, "git", "rev-parse", "-q", "--verify", ref, check=False).stdout.strip()

    def remote_tip(self, remote=None):
        return self.tip(remote or self.remote)

    def common(self, where):
        return Path(self.git(where, "rev-parse", "--path-format=absolute", "--git-common-dir"))

    def outcome(self, where):
        path = self.common(where) / OUTCOME
        return path.read_text(encoding="utf-8") if path.exists() else None

    def messages(self, ref, where=None):
        return self.git(where or self.remote, "log", "--format=%s", ref).splitlines()

    def leaked(self):
        return LEAK in self.git(self.remote, "log", "--all", "-p")

    def waits(self):
        return self.slept.read_text(encoding="utf-8").split() if self.slept.exists() else []

    def git_doing(self, before):
        """An env whose git first runs the shell code BEFORE ($1 being the
        command's first word), then the real git."""
        script(self.top / "git-doing" / "git", f'{before}\nexec "{shutil.which("git")}" "$@"\n')
        return dict(self.env, PATH=f"{self.top / 'git-doing'}{os.pathsep}{self.env['PATH']}")

    def lock_for(self, where, pid, host=None, start=None):
        """The sync's lock, made as held by process PID on HOST (this
        computer), which started at START (as ps says it did)."""
        host = host or os.uname().nodename
        if start is None:
            start = " ".join(self.run(where, "ps", "-o", "lstart=", "-p", pid, check=False,
                                      env=dict(self.env, LC_ALL="C", TZ="UTC0")).stdout.split())
        blob = self.run(where, "git", "hash-object", "-w", "--stdin", stdin=f"{pid} {host} {start}\n").stdout.strip()
        self.git(where, "update-ref", LOCK, blob)


@unittest.skipUnless(shutil.which("git") and shutil.which("sh"), "needs git and sh")
class SyncTests(unittest.TestCase):
    def setUp(self):
        bw_or_skip()
        self.box = Sandbox(self)
        self.a = self.box.checkout("a", first=True)

    def test_a_remote_without_the_branch_is_given_it(self):
        self.box.create(self.a, "one")
        done = self.box.sync(self.a)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.box.remote_tip(), self.box.tip(self.a))
        self.assertEqual(self.box.tip(self.a, f"refs/remotes/origin/{BRANCH}"), self.box.tip(self.a))
        self.assertEqual(self.box.outcome(self.a).splitlines()[0], f"ok {self.box.tip(self.a)}")

    def test_the_same_on_both_is_left_alone(self):
        self.box.sync(self.a)
        before = self.box.remote_tip()
        done = self.box.sync(self.a)
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "up to date"))
        self.assertEqual(self.box.remote_tip(), before)

    def test_behind_is_moved_on_to_the_remotes(self):
        self.box.sync(self.a)
        b = self.box.checkout("b")
        self.box.create(b, "from b")
        self.assertEqual(self.box.sync(b).returncode, 0)
        done = self.box.sync(self.a)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.box.tip(self.a), self.box.remote_tip())

    def test_a_commit_bw_makes_while_it_moves_on_is_kept(self):
        # The move is a compare-and-swap: bw writing just before it makes it
        # fail, and the retry merges the two.
        self.box.sync(self.a)
        b = self.box.checkout("b")
        self.box.create(b, "from b")
        self.box.sync(b)
        env = self.box.git_doing(f'[ "$1 $2 $3" != "update-ref -m bw sync: fast-forward" ] || '
                                 f'"{BW}" create meanwhile >/dev/null')
        done = self.box.sync(self.a, env=env)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("trying again", done.stdout)
        self.assertTrue(any("meanwhile" in message for message in self.box.messages(BRANCH, self.a)))
        self.assertEqual(self.box.remote_tip(), self.box.tip(self.a))

    def test_a_commit_bw_makes_while_it_pushes_waits_for_the_next_sync(self):
        # What is pushed is the commit scanned, and what is recorded.
        self.box.sync(self.a)
        self.box.create(self.a, "two")
        # The branch as the push starts: bw's commit made yours (as_yours).
        at_push = self.box.top / "at-push"
        env = self.box.git_doing(f'[ "$1" != push ] || {{ git rev-parse refs/heads/{BRANCH} > "{at_push}"; '
                                 f'"{BW}" create meanwhile >/dev/null; }}')
        done = self.box.sync(self.a, env=env)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        scanned = at_push.read_text(encoding="utf-8").strip()
        self.assertEqual(self.box.remote_tip(), scanned)
        self.assertEqual(self.box.outcome(self.a).splitlines()[0], f"ok {scanned}")
        self.assertEqual(self.box.tip(self.a, f"{BRANCH}~1"), scanned)
        self.assertEqual(self.box.sync(self.a).returncode, 0)
        self.assertEqual(self.box.remote_tip(), self.box.tip(self.a))

    def test_ahead_is_pushed(self):
        self.box.sync(self.a)
        self.box.create(self.a, "two")
        done = self.box.sync(self.a)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.box.remote_tip(), self.box.tip(self.a))

    def people(self, where, ref=BRANCH):
        """Each commit's author and committer, newest first."""
        return self.box.git(where, "log", "--format=%an <%ae> | %cn <%ce>", ref).splitlines()

    def test_bws_commits_are_pushed_as_yours_with_what_they_held(self):
        self.box.create(self.a, "one")
        made = self.box.git(self.a, "log", "--format=%T %at %ct %B", BRANCH)
        self.assertIn("beadwork <beadwork@localhost>", self.people(self.a)[0])
        done = self.box.sync(self.a)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(set(self.people(self.box.remote)), {"a <a@example.com> | a <a@example.com>"})
        self.assertEqual(self.box.git(self.box.remote, "log", "--format=%T %at %ct %B", BRANCH), made)
        self.assertEqual(self.box.tip(self.a), self.box.remote_tip())

    def test_only_what_is_not_pushed_yet_is_made_again(self):
        self.box.sync(self.a)
        pushed = self.box.remote_tip()
        b = self.box.checkout("b")
        self.box.create(b, "from b")
        self.assertEqual(self.box.sync(b).returncode, 0)
        self.box.git(self.box.remote, "merge-base", "--is-ancestor", pushed, BRANCH)
        self.assertEqual(self.people(self.box.remote)[0], "b <b@example.com> | b <b@example.com>")
        self.assertEqual(set(self.people(self.box.remote, pushed)), {"a <a@example.com> | a <a@example.com>"})

    def test_bws_commits_merged_with_the_remotes_are_pushed_as_yours(self):
        theirs = self.diverge("from a")
        self.assertEqual(self.box.sync(self.a).returncode, 0)
        self.assertNotIn("beadwork@localhost", "\n".join(self.people(self.box.remote)))
        self.box.git(self.box.remote, "merge-base", "--is-ancestor", theirs, BRANCH)

    def test_bws_commits_are_signed_where_commit_gpgsign_says_so(self):
        if not shutil.which("ssh-keygen"):
            self.skipTest("needs ssh-keygen")
        key = self.box.top / "key"
        self.box.run(self.box.top, "ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "a", "-f", key)
        signers = self.box.top / "allowed_signers"
        signers.write_text(f"a@example.com {(self.box.top / 'key.pub').read_text(encoding='utf-8')}",
                           encoding="utf-8")
        for setting, value in (("gpg.format", "ssh"), ("user.signingkey", key), ("commit.gpgsign", "true"),
                               ("gpg.ssh.allowedSignersFile", signers)):
            self.box.git(self.a, "config", setting, str(value))
        self.box.create(self.a, "one")
        self.assertEqual(self.box.sync(self.a).returncode, 0)
        self.assertEqual(set(self.box.git(self.a, "log", "--format=%G?", BRANCH).split()), {"G"})

    def test_without_a_user_email_bws_commits_are_pushed_as_bw_made_them(self):
        self.box.git(self.a, "config", "--unset", "user.email")
        self.box.create(self.a, "one")
        made = self.box.tip(self.a)
        self.assertEqual(self.box.sync(self.a).returncode, 0)
        self.assertEqual(self.box.remote_tip(), made)

    def diverge(self, title_in_a, conflict=True):
        """B's change on the remote, A's not: to the same issue, a conflict bw
        settles by replaying A's on B's; or a new issue, which bw merges."""
        issue = self.box.create(self.a, "one")
        self.box.sync(self.a)
        b = self.box.checkout("b")
        self.box.bw(b, "update", issue, "--title", "from b")
        self.assertEqual(self.box.sync(b).returncode, 0)
        if conflict:
            self.box.bw(self.a, "update", issue, "--title", title_in_a)
        else:
            self.box.create(self.a, title_in_a)
        return self.box.remote_tip()

    def test_diverged_is_merged_by_bw_and_pushed_through_the_scan(self):
        theirs = self.diverge("from a")
        done = self.box.sync(self.a)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("replaying", done.stdout)
        self.assertEqual(self.box.remote_tip(), self.box.tip(self.a))
        self.box.git(self.box.remote, "merge-base", "--is-ancestor", theirs, BRANCH)
        self.assertIn('title="from a"', self.box.messages(BRANCH)[0])

    def test_diverged_without_a_conflict_is_merged_and_pushed(self):
        theirs = self.diverge("from a", conflict=False)
        done = self.box.sync(self.a)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertNotIn("replaying", done.stdout)
        self.assertEqual(self.box.remote_tip(), self.box.tip(self.a))
        self.box.git(self.box.remote, "merge-base", "--is-ancestor", theirs, BRANCH)

    def made_again(self):
        """The remote's branch made again from A's tip, with no commit in
        common with the one before (a history rewritten); B, a clone synced
        before it."""
        self.box.create(self.a, "one")
        self.box.sync(self.a)
        b = self.box.checkout("b")
        self.assertEqual(self.box.sync(b).returncode, 0)
        again = self.box.git(self.a, "commit-tree", "-m", "made again", f"{BRANCH}^{{tree}}")
        self.box.git(self.a, "push", "-q", "--force", "origin", f"{again}:refs/heads/{BRANCH}")
        return b, again

    def test_a_remote_made_again_is_moved_on_to_where_nothing_is_lost(self):
        b, again = self.made_again()
        done = self.box.sync(b)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("made again", done.stdout)
        self.assertEqual((self.box.tip(b), self.box.remote_tip()), (again, again))

    def test_a_remote_made_again_is_not_merged_with_changes_it_may_lack(self):
        b, again = self.made_again()
        self.box.create(b, "from b")
        mine = self.box.tip(b)
        done = self.box.sync(b)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn(f"git update-ref refs/heads/{BRANCH} {again} {mine}", done.stdout)
        self.assertEqual((self.box.tip(b), self.box.remote_tip()), (mine, again))

    def assert_blocked(self, done, remote_before, where=None):
        where = where or self.a
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("a GitHub token", done.stdout)
        self.assertEqual(self.box.remote_tip(), remote_before)
        self.assertEqual(self.box.outcome(where).splitlines()[0], f"blocked {self.box.tip(where)}")
        self.assertFalse(self.box.leaked())

    def test_a_leak_pushed_ahead_is_refused(self):
        self.box.sync(self.a)
        before = self.box.remote_tip()
        self.box.create(self.a, f"token {LEAK}")
        self.assert_blocked(self.box.sync(self.a), before)

    def test_a_leak_in_a_first_push_is_refused(self):
        self.box.create(self.a, f"token {LEAK}")
        self.assert_blocked(self.box.sync(self.a), "")

    def test_a_leak_replayed_on_the_remotes_is_refused(self):
        before = self.diverge(f"token {LEAK}")
        done = self.box.sync(self.a)
        self.assertIn("replaying", done.stdout)   # through bw's merge, its own push refused
        self.assert_blocked(done, before)

    def test_a_leak_merged_without_a_conflict_is_refused(self):
        before = self.diverge(f"token {LEAK}", conflict=False)
        done = self.box.sync(self.a)
        self.assertNotIn("replaying", done.stdout)
        self.assert_blocked(done, before)

    def test_a_leak_in_a_clone_without_the_hooks_is_refused(self):
        self.box.sync(self.a)
        before = self.box.remote_tip()
        bare = self.box.checkout("bare", hooks=False)
        self.box.create(bare, f"token {LEAK}")
        self.assert_blocked(self.box.sync(bare), before, bare)

    def test_a_leak_on_a_copy_left_of_a_branch_deleted_on_the_remote_is_refused(self):
        # The remote's branch deleted, to take a leak out of it: the copy of it
        # left here hides nothing from the scan, and is dropped.
        self.box.sync(self.a)
        self.box.create(self.a, f"token {LEAK}")
        self.box.git(self.a, "update-ref", f"refs/remotes/origin/{BRANCH}", f"refs/heads/{BRANCH}")
        self.box.git(self.box.remote, "update-ref", "-d", f"refs/heads/{BRANCH}")
        self.assert_blocked(self.box.sync(self.a), "")
        self.assertEqual(self.box.tip(self.a, f"refs/remotes/origin/{BRANCH}"), "")

    def put_back(self, done):
        """The commands a refusal ends with, run, bw being the pinned one."""
        commands = [line.strip() for line in done.stdout.splitlines() if line.startswith("  git ")]
        self.assertEqual(len(commands), 2, done.stdout)
        script(self.box.top / "bw-on-path" / "bw", f'exec "{BW}" "$@"\n')
        env = dict(self.box.env, PATH=f"{self.box.top / 'bw-on-path'}{os.pathsep}{self.box.env['PATH']}")
        self.assertIn(LEAK, self.box.run(self.a, "sh", "-c", commands[0], env=env).stdout)   # bw's message: what it did
        self.box.run(self.a, "sh", "-c", commands[1], env=env)

    def test_a_refusal_says_how_to_put_the_branch_back_to_the_remotes(self):
        self.box.sync(self.a)
        before = self.box.remote_tip()
        self.box.create(self.a, f"token {LEAK}")
        self.put_back(self.box.sync(self.a))
        self.assertEqual(self.box.tip(self.a), before)
        self.box.create(self.a, "token taken out")
        self.assertEqual(self.box.sync(self.a).returncode, 0)
        self.assertFalse(self.box.leaked())

    def test_a_refusal_of_a_first_push_says_how_to_start_the_branch_again(self):
        self.box.create(self.a, f"token {LEAK}")
        self.put_back(self.box.sync(self.a))
        self.assertNotIn(LEAK, self.box.git(self.a, "log", "-p", BRANCH))
        self.box.create(self.a, "token taken out")
        self.assertEqual(self.box.sync(self.a).returncode, 0)
        self.assertFalse(self.box.leaked())

    def test_a_failure_is_tried_again_once_then_recorded_as_one(self):
        self.box.sync(self.a)
        self.box.create(self.a, "two")
        self.box.git(self.a, "remote", "set-url", "origin", str(self.box.top / "gone.git"))
        done = self.box.sync(self.a)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("trying again", done.stdout)
        self.assertEqual(self.box.waits(), [constant("RETRY_AFTER")])
        self.assertEqual(self.box.outcome(self.a).splitlines()[0], f"failed {self.box.tip(self.a)}")

    def test_a_failure_leaves_a_refusal_on_record_while_its_commit_is_on_the_branch(self):
        # For the Stop hook to tell: the refusal, not what came after.
        self.box.sync(self.a)
        self.box.create(self.a, f"token {LEAK}")
        self.box.sync(self.a)
        refused = self.box.outcome(self.a)
        self.box.create(self.a, "three")
        no_fetch = self.box.git_doing('[ "$1" != fetch ] || exit 1')
        self.assertIn("trying again", self.box.sync(self.a, env=no_fetch).stdout)
        self.assertEqual(self.box.outcome(self.a), refused)
        self.box.git(self.a, "update-ref", f"refs/heads/{BRANCH}", f"refs/remotes/origin/{BRANCH}")   # taken out
        self.box.sync(self.a, env=no_fetch)
        self.assertEqual(self.box.outcome(self.a).splitlines()[0], f"failed {self.box.tip(self.a)}")

    def test_a_scan_that_fails_without_a_finding_leaves_a_refusal_on_record(self):
        # Only a scan that passes puts a refusal out of record.
        self.box.sync(self.a)
        self.box.create(self.a, f"token {LEAK}")
        self.box.sync(self.a)
        refused = self.box.outcome(self.a)
        script(self.a / ".venv" / "bin" / "python", "exit 1\n")   # the scan's Python, broken
        self.box.create(self.a, "three")
        self.assertNotEqual(self.box.sync(self.a).returncode, 0)
        self.assertEqual(self.box.outcome(self.a), refused)

    def test_the_scan_is_told_the_checkout_as_well_as_its_git_dir(self):
        # Where the git dir is kept elsewhere, git cannot find the checkout,
        # and so its own values, from GIT_DIR alone.
        seen = self.box.top / "seen"
        script(self.a / ".venv" / "bin" / "python", f'echo "$GIT_WORK_TREE" > "{seen}"\nexec "{sys.executable}" "$@"\n')
        self.box.create(self.a, "one")
        self.assertEqual(self.box.sync(self.a).returncode, 0)
        self.assertEqual(seen.read_text(encoding="utf-8").strip(), str(self.a))

    def test_a_push_that_fails_once_the_scan_passes_puts_a_refusal_out_of_record(self):
        # The scan makes the refusal no more (the value taken out of
        # leak-scan.local), and the remote then turns the push down: a
        # failure, tried again by the hooks.
        self.box.sync(self.a)
        local = self.a / "tools" / "repo" / "leak-scan.local"
        local.parent.mkdir(parents=True)
        local.write_text("fake-router-xyz\n", encoding="utf-8")
        self.box.create(self.a, "router fake-router-xyz")
        self.box.sync(self.a)
        self.assertEqual(self.box.outcome(self.a).splitlines()[0], f"blocked {self.box.tip(self.a)}")
        local.unlink()
        script(self.box.remote / "hooks" / "pre-receive", "exit 1\n")
        done = self.box.sync(self.a)
        self.assertIn("pre-receive hook declined", done.stdout)
        self.assertEqual(self.box.outcome(self.a).splitlines()[0], f"failed {self.box.tip(self.a)}")

    def test_a_failure_that_passes_is_tried_again_and_pushed(self):
        self.box.sync(self.a)
        self.box.create(self.a, "two")
        once = self.box.top / "failed-once"
        env = self.box.git_doing(f'if [ "$1" = fetch ] && [ ! -e "{once}" ]; then : > "{once}"; exit 1; fi')
        done = self.box.sync(self.a, env=env)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("trying again", done.stdout)
        self.assertEqual(self.box.waits(), [constant("RETRY_AFTER")])
        self.assertEqual(self.box.remote_tip(), self.box.tip(self.a))

    def test_without_the_branch_or_bw_it_does_nothing_and_says_nothing(self):
        plain = self.box.top / "plain"
        self.box.git(self.box.top, "init", "-q", str(plain))
        done = self.box.sync(plain)
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))
        self.box.create(self.a, "one")
        done = self.box.run(self.a, "sh", SYNC, env=dict(self.box.env, BEADWORK_BW=str(self.box.top / "none")))
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))
        self.assertEqual(self.box.remote_tip(), "")

    def wait_for_background(self, where):
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            if self.box.outcome(where) and not self.box.tip(where, LOCK):
                return
            time.sleep(0.1)
        self.fail("the background sync never ended")

    def test_in_the_background_it_syncs_detached_and_only_where_there_may_be_something_to_do(self):
        self.box.create(self.a, "one")
        done = self.box.sync(self.a, "--background")
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))
        self.wait_for_background(self.a)
        self.assertEqual(self.box.remote_tip(), self.box.tip(self.a))
        (self.box.common(self.a) / OUTCOME).unlink()
        self.box.sync(self.a, "--background")   # nothing new since: no sync started
        time.sleep(1)
        self.assertIsNone(self.box.outcome(self.a))

    def test_in_the_background_a_refused_commit_is_not_tried_again(self):
        self.box.sync(self.a)
        self.box.create(self.a, f"token {LEAK}")
        self.box.sync(self.a)
        outcome = self.box.common(self.a) / OUTCOME
        outcome.write_text(f"blocked {self.box.tip(self.a)}\nwhat it said\n", encoding="utf-8")
        self.box.sync(self.a, "--background")
        time.sleep(1)
        self.assertEqual(outcome.read_text(encoding="utf-8").splitlines()[1], "what it said")

    def test_in_the_background_a_refusal_is_recorded(self):
        # For the Stop hook to tell (tools/repo/beadwork/claude_hooks.py): no one sees what it says.
        self.box.create(self.a, f"token {LEAK}")
        self.box.sync(self.a, "--background")
        self.wait_for_background(self.a)
        self.assertEqual(self.box.outcome(self.a).splitlines()[0], f"blocked {self.box.tip(self.a)}")
        self.assertEqual(self.box.remote_tip(), "")

    def test_in_the_background_it_outlives_the_hooks_process_group(self):
        # Whatever ends the hook's process group once it returns does not end the sync.
        self.box.create(self.a, "one")
        really_sleep = shutil.which("sleep")   # this process's, not the box's stand-in
        env = self.box.git_doing(f'[ "$1" != push ] || "{really_sleep}" 2')
        hook = subprocess.Popen(["sh", "-c", f'sh "{WRAPPER}" sync --background && exec "{really_sleep}" 30'],
                                cwd=self.a, env=env, start_new_session=True, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(1)
        os.killpg(hook.pid, signal.SIGTERM)
        hook.wait()
        self.wait_for_background(self.a)
        self.assertEqual(self.box.remote_tip(), self.box.tip(self.a))

    def test_a_lock_held_by_a_sync_still_running_is_not_taken(self):
        self.box.create(self.a, "one")
        self.box.lock_for(self.a, os.getpid())   # alive: this test's
        self.box.sync(self.a, "--background")
        time.sleep(1)
        self.assertIsNone(self.box.outcome(self.a))
        done = self.box.sync(self.a)
        self.assertEqual(done.returncode, 1)
        self.assertIn(f"another sync still holds the lock: process {os.getpid()} on {os.uname().nodename}",
                      done.stderr)
        self.assertIn(f"git update-ref -d {LOCK}\n", done.stderr)
        self.assertEqual(len(self.box.waits()), int(constant("LOCK_WAIT")))
        self.assertEqual(self.box.remote_tip(), "")

    def test_a_lock_whose_process_id_another_process_has_now_is_taken_over(self):
        self.box.create(self.a, "one")
        self.box.lock_for(self.a, os.getpid(), start="Thu Jan 1 00:00:00 1970")   # this test's id, not its start
        done = self.box.sync(self.a)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.box.remote_tip(), self.box.tip(self.a))
        self.assertEqual(self.box.tip(self.a, LOCK), "")

    def test_a_lock_held_on_another_computer_is_never_taken_over(self):
        self.box.create(self.a, "one")
        ended = subprocess.Popen(["sh", "-c", "exit 0"])
        ended.wait()
        self.box.lock_for(self.a, ended.pid, host="other-computer")   # whether it runs is not known here
        self.box.sync(self.a, "--background")
        time.sleep(1)
        self.assertIsNone(self.box.outcome(self.a))
        done = self.box.sync(self.a)
        self.assertEqual(done.returncode, 1)
        self.assertIn(f"process {ended.pid} on other-computer", done.stderr)
        self.assertEqual(self.box.remote_tip(), "")

    def test_a_lock_left_by_a_sync_that_ended_is_taken_over_and_let_go_of(self):
        self.box.create(self.a, "one")
        ended = subprocess.Popen(["sh", "-c", "exit 0"])
        ended.wait()
        self.box.lock_for(self.a, ended.pid)
        done = self.box.sync(self.a)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.box.remote_tip(), self.box.tip(self.a))
        self.assertEqual(self.box.tip(self.a, LOCK), "")

    def test_a_lock_another_holds_by_its_end_is_left_to_it(self):
        # Taken over by another while it ran: it lets go of its own lock only.
        self.box.create(self.a, "one")
        theirs = self.box.top / "theirs"
        git = shutil.which("git")
        env = self.box.git_doing(f'if [ "$1" = push ] && [ ! -e "{theirs}" ]; then\n'
                                 f'    echo 1 | "{git}" hash-object -w --stdin > "{theirs}"\n'
                                 f'    "{git}" update-ref {LOCK} "$(cat "{theirs}")"\nfi')
        done = self.box.sync(self.a, env=env)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.box.tip(self.a, LOCK), theirs.read_text(encoding="utf-8").strip())


@unittest.skipUnless(shutil.which("git") and shutil.which("sh"), "needs git and sh")
class RemoteTests(unittest.TestCase):
    """The remote synced with is the one bw syncs with (choose_remote)."""

    def setUp(self):
        bw_or_skip()
        self.box = Sandbox(self)

    def test_a_lone_remote_of_any_name(self):
        a = self.box.checkout("a", first=True, remote="upstream")
        self.box.create(a, "one")
        done = self.box.sync(a)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.box.remote_tip(), self.box.tip(a))

    def test_where_none_has_it_the_one_git_config_names_else_origin(self):
        a = self.box.checkout("a", first=True)
        other = self.box.bare("other.git")
        self.box.git(a, "remote", "add", "other", str(other))
        self.box.create(a, "one")
        self.assertEqual(self.box.sync(a).returncode, 0)
        self.assertEqual((self.box.remote_tip(), self.box.remote_tip(other)), (self.box.tip(a), ""))
        self.box.git(self.box.remote, "update-ref", "-d", f"refs/heads/{BRANCH}")
        self.box.git(a, "config", "beadwork.remote", "other")
        self.assertEqual(self.box.sync(a).returncode, 0)
        self.assertEqual((self.box.remote_tip(), self.box.remote_tip(other)), ("", self.box.tip(a)))
        self.box.git(a, "config", "beadwork.remote", "gone")
        self.box.git(other, "update-ref", "-d", f"refs/heads/{BRANCH}")
        done = self.box.sync(a)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("beadwork.remote names gone", done.stdout)

    def test_where_two_have_it_the_first_by_name_as_bw_merges_with_it(self):
        # git config names the other, so bw's choice, not git config's, is
        # taken; the two have diverged, so bw's merge must be with it.
        a = self.box.checkout("a", first=True, remote="zeta")
        issue = self.box.create(a, "one")
        self.box.sync(a)
        alpha = self.box.bare("alpha.git")
        self.box.git(a, "remote", "add", "alpha", str(alpha))
        self.box.git(a, "push", "-q", "--no-verify", "alpha", BRANCH)
        self.box.git(a, "config", "beadwork.remote", "zeta")
        b = self.box.checkout("b")
        self.box.git(b, "remote", "add", "alpha", str(alpha))
        self.box.git(b, "fetch", "-q", "alpha")
        self.box.bw(b, "update", issue, "--title", "from b")
        self.assertEqual(self.box.sync(b).returncode, 0)
        self.assertEqual(self.box.remote_tip(alpha), self.box.tip(b))
        self.box.bw(a, "update", issue, "--title", "from a")
        done = self.box.sync(a)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("pushed to alpha", done.stdout)
        self.assertEqual(self.box.remote_tip(alpha), self.box.tip(a))


@unittest.skipUnless(shutil.which("git") and shutil.which("sh"), "needs git and sh")
class NetworkTests(unittest.TestCase):
    """No network step waits for ever: none prompts, and ssh gives up. An ssh
    remote is reached with an ssh of the test's own, which notes how it was
    run and connects nowhere."""

    def setUp(self):
        bw_or_skip()
        self.box = Sandbox(self)
        self.a = self.box.checkout("a", first=True)
        self.box.create(self.a, "one")
        self.box.git(self.a, "remote", "set-url", "origin", "ssh://nobody@example.invalid/remote.git")
        self.ran = self.box.top / "ssh.log"

    def ssh_run_as(self, name, *args, **env):
        """What the ssh program NAME was run with, by a sync given ARGS."""
        program = self.box.top / "fake" / name
        script(program, f'echo "$* GIT_TERMINAL_PROMPT=$GIT_TERMINAL_PROMPT" >> "{self.ran}"\nexit 255\n')
        self.box.sync(self.a, *args, env=dict(self.box.env, **env))
        return self.ran.read_text(encoding="utf-8")

    GIVE_UP = (f"ConnectTimeout={constant('CONNECT_SECONDS')}", f"ServerAliveInterval={constant('SERVER_ALIVE_SECONDS')}",
               f"ServerAliveCountMax={constant('SERVER_ALIVE_COUNT')}")

    def test_openssh_detached_is_told_to_ask_nothing_and_give_up(self):
        said = self.ssh_run_as("ssh", "--detached", GIT_SSH_COMMAND=f"{self.box.top / 'fake' / 'ssh'} -o User=theirs")
        for option in ("User=theirs", "BatchMode=yes", "GIT_TERMINAL_PROMPT=0", *self.GIVE_UP):
            self.assertIn(option, said)

    def test_openssh_run_by_hand_gives_up_but_may_ask(self):
        # A password, or a key's passphrase where no agent holds it.
        said = self.ssh_run_as("ssh", GIT_SSH_COMMAND=f"{self.box.top / 'fake' / 'ssh'} -o User=theirs")
        for option in ("User=theirs", *self.GIVE_UP):
            self.assertIn(option, said)
        self.assertNotIn("BatchMode", said)
        self.assertNotIn("GIT_TERMINAL_PROMPT=0", said)

    def test_core_sshcommand_is_kept(self):
        self.box.git(self.a, "config", "core.sshCommand", str(self.box.top / "fake" / "ssh"))
        self.assertIn("BatchMode=yes", self.ssh_run_as("ssh", "--detached"))

    def test_another_ssh_program_is_left_as_it_is(self):
        said = self.ssh_run_as("plink", "--detached", GIT_SSH_COMMAND=str(self.box.top / "fake" / "plink"))
        self.assertNotIn("BatchMode", said)
        self.assertNotIn("ConnectTimeout", said)
        self.assertIn("GIT_TERMINAL_PROMPT=0", said)


@unittest.skipUnless(shutil.which("git") and shutil.which("sh"), "needs git and sh")
class TripwireTests(unittest.TestCase):
    """What sync.sh relies on bw doing: pushing with the git program,
    so that the git it is given in a sync can refuse the push, and with
    --no-verify, which is why the sync pushes itself."""

    def test_bw_pushes_with_git_and_past_the_hooks(self):
        bw_or_skip()
        box = Sandbox(self)
        a = box.checkout("a", first=True)
        log = box.top / "git.log"
        env = box.git_doing(f'echo "$*" >> "{log}"')
        for title in ("one", "two"):   # the branch new to the remote, then on it
            box.create(a, title)
            log.write_text("", encoding="utf-8")
            box.run(a, BW, "sync", env=env)
            pushes = [line for line in log.read_text(encoding="utf-8").splitlines() if line.split()[:1] == ["push"]]
            if not pushes:
                self.fail("bw no longer pushes with the git program; sync.sh can no longer stop its push")
            if not all("--no-verify" in push.split() for push in pushes):
                self.fail("bw now runs pre-push hooks; sync.sh may be unnecessary")
            self.assertEqual(box.remote_tip(), box.tip(a), title)


class FakeCheckout:
    """A checkout's tools/repo/bin/bw and jq and the rules bw's checks issues
    with, beside stand-ins for the sync script and the installed bw and jq,
    each saying how it was run. bw runs with git's own settings alone, and a PATH of
    only what it runs: `bin`'s sh, dirname, git and a python3 that is this
    Python."""

    def __init__(self, test: unittest.TestCase, git_dir_elsewhere=False):
        tmp = tempfile.TemporaryDirectory()
        test.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name).resolve() / "checkout"
        self.bin = self.top.parent / "bin"
        self.bin.mkdir()
        for name in ("sh", "dirname", "git"):
            (self.bin / name).symlink_to(shutil.which(name))
        script(self.bin / "python3", f'exec "{sys.executable}" "$@"\n')
        self.env = {key: value for key, value in os.environ.items() if not key.startswith(("GIT_", "BEADWORK_"))}
        self.env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, PATH=str(self.bin))
        elsewhere = ["--separate-git-dir", str(self.top.parent / "store.git")] if git_dir_elsewhere else []
        subprocess.run(["git", "init", "-q", *elsewhere, str(self.top)], env=self.env, check=True, capture_output=True)
        copy_into(self.top, WRAPPER, JQ_WRAPPER, FIND_PYTHON, PINNED_PROGRAM)
        script(self.top / "tools" / "repo" / "beadwork" / "sync.sh", 'echo "sync script: $*"\n')
        copy_into(self.top, *(ROOT / "tools" / "repo" / "beadwork" / name for name in ("rules.py", "rules.json")))
        self.installed = bw_install.binary_path("Linux", self.top)
        script(self.installed, 'echo "bw: $*"\n')
        self.installed_jq = jq_install.binary_path("Linux", self.top)
        script(self.installed_jq, 'echo "jq: $*"\n')

    def run(self, *args, program="bw"):
        return subprocess.run([str(self.bin / "sh"), str(self.top / "tools" / "repo" / "bin" / program), *args],
                              cwd=self.top, env=self.env, capture_output=True, text=True, timeout=30)


@unittest.skipUnless(shutil.which("git") and shutil.which("sh"), "needs git and sh")
class WrapperTests(unittest.TestCase):
    def setUp(self):
        self.checkout = FakeCheckout(self)

    def test_sync_is_the_sync_script(self):
        for args in (["sync"], ["sync", "--background"]):
            done = self.checkout.run(*args)
            self.assertEqual(done.stdout.strip(), f"sync script: {' '.join(args[1:])}".strip())

    def test_a_sync_with_bws_options_is_refused_not_passed_on(self):
        for args in (["-C", "elsewhere", "sync"], ["--no-color", "sync"]):
            done = self.checkout.run(*args)
            self.assertEqual((done.returncode, done.stdout), (2, ""), args)

    def test_upgrade_is_refused_and_upgrade_repo_passed_on(self):
        for args in (["upgrade"], ["upgrade", "--yes"], ["--no-color", "upgrade"]):
            done = self.checkout.run(*args)
            self.assertEqual((done.returncode, done.stdout), (2, ""), args)
            self.assertIn("tools/repo/pinned/beadwork.py", done.stderr)
        self.assertEqual(self.checkout.run("upgrade", "repo").stdout.strip(), "bw: upgrade repo")

    def test_any_other_command_is_bws(self):
        self.assertEqual(self.checkout.run("list", "--all").stdout.strip(), "bw: list --all")

    def test_it_runs_the_bw_pinned_beadwork_py_installs_where_the_git_dir_is_kept_elsewhere(self):
        checkout = FakeCheckout(self, git_dir_elsewhere=True)
        self.assertEqual(checkout.run("list").stdout.strip(), "bw: list")

    def test_it_runs_the_bw_installed_with_exe_where_that_is_how_it_is_installed(self):
        # Git Bash on Windows: pinned/beadwork.py installs bw.exe.
        windows = bw_install.binary_path("Windows", self.checkout.top)
        self.checkout.installed.rename(windows)
        self.assertEqual(self.checkout.run("list").stdout.strip(), "bw: list")

    def test_without_bw_installed_it_says_how_not_where(self):
        # Where it goes is not said: run as it is, its sync pushes unscanned.
        self.checkout.installed.unlink()
        done = self.checkout.run("list")
        self.assertEqual(done.returncode, 1)
        self.assertIn("python3 tools/repo/pinned/beadwork.py", done.stderr)
        self.assertNotIn(str(self.checkout.installed.parent), done.stderr)


@unittest.skipUnless(shutil.which("git") and shutil.which("sh"), "needs git and sh")
class SyncPythonTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name).resolve()
        self.main, self.worktree = self.top / "main", self.top / "worktree"
        self.env = {key: value for key, value in os.environ.items() if not key.startswith(("GIT_", "BEADWORK_"))}
        self.env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        self.git(self.top, "init", "-q", str(self.main))
        self.git(self.main, "commit", "-q", "--allow-empty", "-m", "start")
        self.git(self.main, "worktree", "add", "-q", "--detach", str(self.worktree))
        copy_into(self.worktree, SYNC, FIND_PYTHON)
        # Anywhere: sync.sh only checks that it runs.
        self.installed = bw_install.binary_path("Linux", self.worktree)
        script(self.installed, "exit 0\n")
        # A commit on the branch that no remote holds: a sync to start.
        empty = self.git(self.worktree, "hash-object", "-t", "tree", "-w", "--stdin", stdin="")
        self.git(self.worktree, "update-ref", f"refs/heads/{BRANCH}",
                 self.git(self.worktree, "commit-tree", "-m", "issues", empty))

    def git(self, cwd, *args, stdin=None):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=cwd,
                              env=self.env, input=stdin, capture_output=True, text=True, check=True).stdout.strip()

    def sync_in_background(self, **env):
        return subprocess.run([shutil.which("sh"), str(self.worktree / SYNC.relative_to(ROOT)), "--background"],
                              cwd=self.worktree, env=dict(self.env, BEADWORK_BW=str(self.installed), **env),
                              capture_output=True, text=True, timeout=30)

    def test_in_a_linked_worktree_it_runs_the_main_checkouts_venv(self):
        # Seen by review: it looked for that Python in a folder named after an
        # older place of bw's, which never exists, so it ran python3.
        ran = self.top / "ran"
        python = self.main / ".venv" / "bin" / "python"
        script(python, f'echo "$0" >> "{ran}"\n')
        self.assertEqual(self.sync_in_background().returncode, 0)
        self.assertEqual(ran.read_text(encoding="utf-8").split() if ran.exists() else [], [str(python)])

    def test_with_nothing_to_sync_it_looks_for_no_python(self):
        # Every commit's post-commit hook starts one: without a Python, each
        # would say so.
        bin_dir = self.top / "bin"
        bin_dir.mkdir()
        for name in ("git", "dirname", "sed"):
            (bin_dir / name).symlink_to(shutil.which(name))
        done = self.sync_in_background(PATH=str(bin_dir))
        self.assertEqual(done.returncode, 1)
        self.assertRegex(done.stderr, "^sync.sh: no Python")
        tip = self.git(self.worktree, "rev-parse", f"refs/heads/{BRANCH}")
        outcome = Path(self.git(self.worktree, "rev-parse", "--path-format=absolute", "--git-common-dir")) / OUTCOME
        for nothing_to_do in ("blocked", "seen on a remote"):
            with self.subTest(nothing_to_do):
                if nothing_to_do == "blocked":
                    outcome.write_text(f"blocked {tip}\n", encoding="utf-8")
                else:
                    outcome.unlink()
                    self.git(self.worktree, "update-ref", f"refs/remotes/origin/{BRANCH}", tip)
                done = self.sync_in_background(PATH=str(bin_dir))
                self.assertEqual((done.returncode, done.stderr), (0, ""))


@unittest.skipUnless(shutil.which("git") and shutil.which("sh"), "needs git and sh")
class JqWrapperTests(unittest.TestCase):
    def setUp(self):
        self.checkout = FakeCheckout(self)

    def test_every_command_is_jqs_as_it_is(self):
        done = self.checkout.run(".a | .b", "--arg", "x", "y", program="jq")
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "jq: .a | .b --arg x y"))

    def test_it_runs_the_jq_pinned_jq_py_installs_where_the_git_dir_is_kept_elsewhere(self):
        checkout = FakeCheckout(self, git_dir_elsewhere=True)
        self.assertEqual(checkout.run(".", program="jq").stdout.strip(), "jq: .")

    def test_it_runs_the_main_checkouts_jq_from_a_linked_worktree(self):
        top = self.checkout.top
        worktree = top.parent / "worktree"
        git = ["git", "-c", "user.name=a", "-c", "user.email=a@example.com"]
        for args in (["commit", "-q", "--allow-empty", "-m", "first"], ["worktree", "add", "-q", str(worktree)]):
            subprocess.run([*git, *args], cwd=top, env=self.checkout.env, check=True, capture_output=True)
        copy_into(worktree, JQ_WRAPPER, FIND_PYTHON, PINNED_PROGRAM)
        done = subprocess.run([str(self.checkout.bin / "sh"), str(worktree / JQ_WRAPPER.relative_to(ROOT)), "."],
                              cwd=worktree, env=self.checkout.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(done.stdout.strip(), "jq: .")   # the main checkout's: the worktree has no .venv

    def test_it_runs_the_jq_installed_with_exe_where_that_is_how_it_is_installed(self):
        # Git Bash on Windows: pinned/jq.py installs jq.exe.
        self.checkout.installed_jq.rename(jq_install.binary_path("Windows", self.checkout.top))
        done = self.checkout.run(".", program="jq")
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "jq: ."))

    def test_without_jq_installed_it_says_how_and_exits_1(self):
        self.checkout.installed_jq.unlink()
        done = self.checkout.run(".", program="jq")
        self.assertEqual((done.returncode, done.stdout), (1, ""))
        self.assertIn("python3 tools/repo/pinned/jq.py", done.stderr)


if __name__ == "__main__":
    unittest.main()
