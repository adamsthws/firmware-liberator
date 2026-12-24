"""A tree of this repository on another machine (tools/repo/remote_tree.py):
what is sent, the instances a command is given, what is fetched before a
tree is removed, and that a real device's backup there goes with the tree
only where this computer holds its original. The scripts it runs there are
run here, in a home folder of the test's own."""

import contextlib
import fcntl
import hashlib
import io
import os
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

from tests.subprocesses import alive
from tools.repo import emulator_instances, remote_tree



class NameTests(unittest.TestCase):
    def test_a_tree_is_one_folder_under_the_trees(self):
        self.assertEqual(remote_tree.tree("try-1"), "autoflash-trees/try-1")
        for name in ("", ".repo.git", "..", "a/b", "-x", " x"):
            with self.subTest(name=name), self.assertRaises(SystemExit):
                remote_tree.tree(name)


class SendTests(unittest.TestCase):
    def test_the_newest_commits_are_asked_about_then_ever_further_back(self):
        commits = [f"c{n}" for n in range(20)]
        self.assertEqual(remote_tree.probes(commits), ["c0", "c1", "c3", "c7", "c15", "c19"])
        self.assertEqual(remote_tree.probes(["c0"]), ["c0"])
        self.assertEqual(remote_tree.probes([]), [])

    def test_only_what_the_other_machine_lacks_is_bundled(self):
        probed = ["c0", "c1", "c3", "c7"]
        self.assertEqual(remote_tree.bundle_range("HEAD", probed, {"c3", "c7"}), ["c3..HEAD"])
        self.assertEqual(remote_tree.bundle_range("HEAD", probed, set()), ["HEAD"])

    def test_a_commit_the_other_machine_has_is_bundled_from_one_it_had_before(self):
        # From the commit itself, the bundle held no commit, and so not the
        # ref: a second tree of the same commit could not be sent.
        probed = ["c0", "c1", "c3"]
        self.assertEqual(remote_tree.bundle_range("HEAD", probed, {"c0", "c1", "c3"}), ["c1..HEAD"])
        self.assertEqual(remote_tree.bundle_range("HEAD", ["c0"], {"c0"}), ["HEAD"])


@unittest.skipUnless(shutil.which("git") and shutil.which("sh"), "needs git and sh")
class SentTreeTests(unittest.TestCase):
    """send, to a home of the test's own, from a repository of its own."""

    def setUp(self):
        top = tempfile.TemporaryDirectory()
        self.addCleanup(top.cleanup)
        self.home = Path(top.name) / "home"
        self.home.mkdir()
        self.repo = Path(top.name) / "repo"
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")
        self.commit("one")
        self.git("tag", "-a", "-m", "release", "v1")
        self.commit("two")

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=t", "-c", "user.email=t@example.com",
                               "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false", *args],
                              capture_output=True, text=True, check=True).stdout

    def commit(self, text):
        (self.repo / "file.txt").write_text(text, encoding="utf-8")
        self.git("add", "file.txt")
        self.git("commit", "-q", "-m", text)

    def send(self, name="t", env=None, cut_off=None):
        """send, its commands there run here; `cut_off` (N, "before" or
        "after"): the Nth of them (from 0) cut off before it runs or after."""
        home = self.home
        env = {**os.environ, "HOME": str(home), **(env or {})}
        sent = []

        class Here(remote_tree.Remote):
            def run(self, script, *args, stdin=None, check=True, capture=True, doing="", timeout=None):
                sent.append(script)
                if cut_off == (len(sent) - 1, "before"):
                    raise SystemExit("cut off")
                done = subprocess.run(["sh", "-c", script, "-", *args], cwd=home, input=stdin, capture_output=True,
                                      env=env, timeout=60, check=False)
                if check and done.returncode:
                    raise AssertionError(done.stderr.decode(errors="replace"))
                if cut_off == (len(sent) - 1, "after"):
                    raise SystemExit("cut off")
                return done

        with mock.patch.object(remote_tree, "ROOT", self.repo), mock.patch("builtins.print"):
            remote_tree.send(Here("here", None), name, "main")
        return len(sent)

    def checked_out(self, text, name="t"):
        """The tree at main, holding `text`, nothing in it changed."""
        where = self.home / remote_tree.tree(name)
        self.assertEqual((where / "file.txt").read_text(encoding="utf-8"), text)
        status = subprocess.run(["git", "-C", str(where), "status", "--porcelain", "--untracked-files=no"],
                                capture_output=True, text=True, check=True).stdout
        self.assertEqual(status, "")
        head = subprocess.run(["git", "-C", str(where), "rev-parse", "HEAD"], capture_output=True, text=True,
                              check=True).stdout
        self.assertEqual(head, self.git("rev-parse", "main"))

    def test_a_send_cut_off_between_any_two_commands_there_is_finished_by_the_next(self):
        steps = self.send("probe")
        for step in range(steps):
            for when in ("before", "after"):
                with self.subTest(step=step, when=when):
                    self.home_anew()
                    with self.assertRaises(SystemExit):
                        self.send(cut_off=(step, when))
                    self.send()
                    self.checked_out("two")

    def home_anew(self):
        shutil.rmtree(self.home)
        self.home.mkdir()

    def git_there(self, *args):
        subprocess.run(["git", *args], cwd=self.home, capture_output=True, check=True,
                       env={**os.environ, "HOME": str(self.home)})

    def test_a_send_cut_off_part_way_through_a_command_is_finished_by_the_next(self):
        # One such left a folder with no .git where the tree was, and every
        # later send of it failed ("not a git repository") until it was
        # removed by hand.
        where = remote_tree.tree("t")

        def folder_without_git():
            (self.home / where).mkdir(parents=True)
            (self.home / where / "file.txt").write_text("tw", encoding="utf-8")

        def git_init_only():
            self.git_there("init", "-q", where)

        def clone_not_checked_out():
            self.git_there("clone", "-q", "--shared", "--no-checkout", remote_tree.REPO, where)
            (self.home / where / "file.txt").write_text("tw", encoding="utf-8")

        def later_checkout_part_way():
            self.send()
            self.commit("three")
            (self.home / where / "file.txt").write_text("thr", encoding="utf-8")

        def repository_part_made():
            shutil.rmtree(self.home / remote_tree.REPO)
            (self.home / remote_tree.REPO).mkdir()

        def clone_beside_part_made():
            (self.home / remote_tree.TREES / ".t.new/.git").mkdir(parents=True)

        for state in (folder_without_git, git_init_only, clone_not_checked_out, later_checkout_part_way,
                      repository_part_made, clone_beside_part_made):
            with self.subTest(state=state.__name__):
                self.home_anew()
                self.send("u")  # the trees' repository there, holding the commit
                state()
                self.send()
                self.checked_out((self.repo / "file.txt").read_text(encoding="utf-8"))

    def test_a_tree_no_whole_checkout_that_holds_captures_or_a_backup_is_left_and_remove_named(self):
        for kept in ("captures/emulation/suite/results.jsonl", "captures/devices/12-34-56-ab-cd-ef/sonoff-backup/a.bin",
                     "old/sonoff-backup/flash.bin"):
            with self.subTest(kept=kept):
                self.home_anew()
                path = self.home / remote_tree.tree("t") / kept
                path.parent.mkdir(parents=True)
                path.write_bytes(b"a backup")
                with self.assertRaisesRegex(AssertionError, "remote_tree.py here remove t"):
                    self.send()
                self.assertEqual(path.read_bytes(), b"a backup")

    def archived(self, tag):
        return subprocess.run(["git", "-C", str(self.home / remote_tree.tree("t")), "archive", tag],
                              capture_output=True, check=False).returncode == 0

    def test_a_tree_holds_the_release_tags_its_suites_build_from(self):
        self.send()
        self.assertTrue(self.archived("v1"))
        self.git("tag", "-a", "-m", "release", "v2")
        self.commit("three")
        self.send()
        self.assertTrue(self.archived("v2"), "a tag made since the tree was sent")
        self.assertEqual((self.home / remote_tree.tree("t") / "file.txt").read_text(encoding="utf-8"), "three")

    def test_a_commit_sent_before_can_be_sent_as_another_tree(self):
        self.send()
        self.send("u")
        self.assertEqual((self.home / remote_tree.tree("u") / "file.txt").read_text(encoding="utf-8"), "two")

    def test_two_sends_at_once_each_take_what_they_sent(self):
        # One file for both had the first take the second's, or find it gone.
        top = self.home.parent
        (top / "bin").mkdir()
        waits = top / "bin/git"
        waits.write_text(f"""#!/bin/sh
case " $* " in *" fetch "*) : > {top}/fetching; while [ ! -e {top}/go ]; do sleep 0.02; done;; esac
exec {shutil.which("git")} "$@"
""", encoding="utf-8")
        waits.chmod(0o755)
        self.send("before")   # the trees' repository made
        self.commit("three")
        with ThreadPoolExecutor(1) as pool:
            first = pool.submit(self.send, "t", {"PATH": f"{top}/bin:{os.environ['PATH']}"})
            try:
                until = time.monotonic() + 30
                while not (top / "fetching").exists() and not first.done() and time.monotonic() < until:
                    time.sleep(0.02)
                self.assertTrue((top / "fetching").exists())
                self.send("u")
            finally:
                (top / "go").touch()
            first.result(timeout=60)
        self.checked_out("three", "t")
        self.checked_out("three", "u")
        self.assertEqual(list((self.home / remote_tree.TREES).glob(".incoming*")), [])

    def test_a_lightweight_tag_on_a_commit_sent_before_reaches_the_tree(self):
        # As this repository's release tags are: a bundle of what the other
        # machine lacks leaves out a tag on a commit it has, and
        # update_firmware.py then took every build there for one released.
        self.send()
        self.git("tag", "v2")
        self.commit("three")
        self.send()
        self.assertTrue(self.archived("v2"))

    def with_setup_dev(self):
        """The repository given a setup-dev that notes each time it runs."""
        (self.repo / "tools/repo").mkdir(parents=True)
        (self.repo / "requirements").mkdir()
        setup_dev = self.repo / "tools/repo/setup-dev"
        # As the real one: a .venv whose python is there is not made again,
        # and lacking its pip it fails.
        setup_dev.write_text('#!/bin/sh\nset -e\n[ -e .venv/bin/python ] || { mkdir -p .venv/bin; '
                             'touch .venv/bin/python .venv/pip; }\n'
                             '[ -e .venv/pip ] || { echo "No module named pip" >&2; exit 1; }\n'
                             'echo ran >> "$HOME/setup-dev.log"\n', encoding="utf-8")
        setup_dev.chmod(0o755)
        (self.repo / "requirements/ci.txt").write_text("one==1\n", encoding="utf-8")
        self.git("add", "tools/repo/setup-dev", "requirements/ci.txt")
        self.commit("with setup-dev")

    def setup_dev_runs(self):
        log = self.home / "setup-dev.log"
        return len(log.read_text(encoding="utf-8").split()) if log.exists() else 0

    def test_a_tree_gets_its_venv_made_again_only_when_its_requirements_change(self):
        # Without it, the Espressif emulator check stopped in a tree for
        # want of the checkout's .venv, made by hand on each machine.
        self.with_setup_dev()
        self.send()
        self.assertEqual(self.setup_dev_runs(), 1)
        self.assertTrue((self.home / remote_tree.tree("t") / ".venv/bin").is_dir())
        self.commit("three")
        self.send()
        self.assertEqual(self.setup_dev_runs(), 1, "made again with nothing it is made from changed")
        (self.repo / "requirements/ci.txt").write_text("one==2\n", encoding="utf-8")
        self.git("add", "requirements/ci.txt")
        self.commit("four")
        self.send()
        self.assertEqual(self.setup_dev_runs(), 2)

    def test_a_venv_cut_off_being_made_is_made_again(self):
        self.with_setup_dev()
        self.send()
        venv = self.home / remote_tree.tree("t") / ".venv"
        (venv / "pip").unlink()
        (venv / ".made-from").unlink()
        self.send()
        self.assertEqual(self.setup_dev_runs(), 2)
        self.assertTrue((venv / ".made-from").exists())

    def test_a_tree_has_zig_build_once_before_its_tests(self):
        # A test's own first build, in an empty cache on a busy machine, passed its limit.
        self.with_setup_dev()
        (self.repo / "tools/repo/setup-dev").write_text(
            '#!/bin/sh\nset -e\nmkdir -p .venv/bin\n'
            'printf \'#!/bin/sh\\necho "$PWD: $*" >> "$HOME/python.log"\\necho filled\\n\' > .venv/bin/python\n'
            'chmod +x .venv/bin/python\n', encoding="utf-8")
        (self.repo / "tests").mkdir()
        (self.repo / "tests/fill_zig_cache.py").write_text("", encoding="utf-8")
        self.git("add", "tools/repo/setup-dev", "tests/fill_zig_cache.py")
        self.commit("with a cache to fill")
        self.send()
        self.assertEqual((self.home / "python.log").read_text(encoding="utf-8"),
                         f"{(self.home / remote_tree.tree('t')).resolve()}: -m tests.fill_zig_cache\n")

    def refs(self):
        return subprocess.run(["git", "-C", str(self.home / remote_tree.REPO), "for-each-ref", "--format=%(refname)",
                               "refs/trees/"], capture_output=True, text=True, check=True).stdout.split()

    def test_removing_a_tree_removes_its_ref_and_no_other(self):
        # The ref left behind held every commit a tree was ever sent at.
        self.send()
        self.send("u")
        (self.home / remote_tree.TREES / ".t.new").mkdir()  # a clone a send was cut off making
        done = subprocess.run(["sh", "-c", remote_tree.REMOVE, "-", remote_tree.tree("t")], cwd=self.home,
                              capture_output=True, text=True, env={**os.environ, "HOME": str(self.home)},
                              timeout=60, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertFalse((self.home / remote_tree.tree("t")).exists())
        self.assertFalse((self.home / remote_tree.TREES / ".t.new").exists())
        self.assertEqual(self.refs(), ["refs/trees/u"])

    def test_removing_a_tree_already_gone_removes_its_ref(self):
        self.send()
        shutil.rmtree(self.home / remote_tree.tree("t"))
        done = subprocess.run(["sh", "-c", remote_tree.REMOVE, "-", remote_tree.tree("t")], cwd=self.home,
                              capture_output=True, text=True, env={**os.environ, "HOME": str(self.home)},
                              timeout=60, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.refs(), [])

    def test_a_commit_without_setup_dev_is_sent_without_a_venv(self):
        self.send()
        self.assertFalse((self.home / remote_tree.tree("t") / ".venv").exists())


@unittest.skipUnless(shutil.which("sh"), "needs sh")
class FailureTests(unittest.TestCase):
    def test_a_command_that_fails_there_shows_the_end_of_what_it_printed_and_what_it_was_doing(self):
        # A send once said only "failed (1)", its cause lost.
        remote = remote_tree.Remote("host", None)
        remote.ssh = ["sh", "-c", 'exec sh -c "$1"', "ssh"]
        script = 'echo out; i=0; while [ $i -lt 30 ]; do echo "line $i" >&2; i=$((i + 1)); done; exit 3'
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaisesRegex(SystemExit, r"^host: checking out: failed \(3\)$"):
            remote.run(script, doing="checking out")
        shown = err.getvalue().splitlines()
        self.assertEqual(shown, ["out", *(f"line {n}" for n in range(30 - remote_tree.SHOWN, 30))])

    def test_a_stop_that_fails_there_says_what_it_was_stopping(self):
        remote = remote_tree.Remote("host", None)
        with mock.patch.object(remote, "run", side_effect=SystemExit("host: failed")) as run, \
                self.assertRaises(SystemExit):
            remote_tree.stop(remote, "t")
        self.assertIn("stopping the commands of t", run.call_args.kwargs["doing"])

    def test_a_stop_is_given_its_wait_and_a_margin_not_for_ever(self):
        remote = remote_tree.Remote("host", None)
        with mock.patch.object(remote, "run", return_value=mock.Mock(stdout=b"")) as run:
            remote_tree.stop(remote, "t")
        self.assertEqual(run.call_args.kwargs["timeout"], remote_tree.STOP_WAIT + remote_tree.STOP_MARGIN)

    def run_through(self, waits):
        """remote_tree.run of a command whose exit is 7, on a machine whose WAIT connections end as `waits`
        says, one a try (255: the connection ended; 0: the command ended); what it returned, said, and asked."""
        machine = mock.Mock(host="h")
        machine.text.return_value = "log-of-h\n"
        tries = iter(waits)
        asked = []

        def follow(script, *args, doing="", timeout=None):
            asked.append(args)
            return next(tries), 10

        def run(script, *args, check=True, capture=True, doing="", timeout=None, stdin=None):
            if script == remote_tree.WAIT:   # as the code before Remote.follow waited
                return subprocess.CompletedProcess(script, follow(script, *args)[0], None, None)
            if script == remote_tree.START:
                return subprocess.CompletedProcess(script, 0, b"log-of-h\n", b"")
            ended = "$1.exit" in script and asked and waits[len(asked) - 1] == 0
            out = b"4321" if "$1.pid" in script else b"7\n" if ended else b"255\n"
            return subprocess.CompletedProcess(script, 0, out, b"")
        machine.follow.side_effect, machine.run.side_effect = follow, run
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as said, \
                mock.patch.object(remote_tree, "RECONNECT_PAUSE", 0):
            code = remote_tree.run(machine, "t", "a batch", detach=False)
        return code, said.getvalue(), asked

    def test_a_wait_whose_connection_ends_reaches_the_machine_again_and_returns_the_commands_own_exit(self):
        code, said, asked = self.run_through([255, 255, 0])
        self.assertEqual(code, 7, "not 255 while the command ran on")
        self.assertIn("the connection ended (255); reaching it again", said)
        self.assertEqual(asked, [("log-of-h", "0"), ("log-of-h", "10"), ("log-of-h", "20")],
                         "each try goes on from what was shown")

    def test_a_machine_not_reached_again_is_said_with_the_commands_pid_and_a_failure(self):
        with mock.patch.object(remote_tree, "LOST_LIMIT", 0):
            code, said, _ = self.run_through([255] * 3)
        self.assertEqual(code, 255)
        self.assertIn("h: no contact for", said)
        self.assertIn("pid 4321 there, output in log-of-h), which may still be running: stop it with `h stop t`",
                      said)

    def test_a_start_cut_off_or_unsure_may_have_started_and_is_named_with_its_stop_and_one_refused_did_not(self):
        """run's start, and so prep's without --with, is the spread's (begun): a START whose connection ended
        (255), that had no answer in time or wrote no pid in time is no plain failure, as its command may
        run on there unwatched: it is named with the command that stops it."""
        for answer, said in ((255, "the connection ended"), (remote_tree.START_UNSURE, "it wrote no pid in time"),
                             (SystemExit("h: starting its command: no answer in 120 s"), "no answer in 120 s")):
            with self.subTest(answer=answer):
                machine = mock.Mock(host="h")
                machine.run.side_effect = answer if isinstance(answer, SystemExit) else \
                    (lambda script, *args, **options: subprocess.CompletedProcess(script, answer, b"", b""))
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()), \
                        self.assertRaisesRegex(remote_tree.MayHaveStarted,
                                               rf"^h: its command may have started all the same \({said}\): "
                                               "stop it with `h stop t`$"):
                    remote_tree.run(machine, "t", "a batch", detach=False)
                self.assertEqual(machine.run.call_args.args[0], remote_tree.START)
                self.assertEqual(machine.run.call_args.kwargs["timeout"], remote_tree.STEP_LIMIT)
        machine = mock.Mock(host="h")
        machine.run.return_value = subprocess.CompletedProcess("", 1, b"", b"setsid is not installed here\n")
        with contextlib.redirect_stderr(io.StringIO()) as shown, \
                self.assertRaisesRegex(SystemExit, r"^h: its command did not start \(1\)$") as refused:
            remote_tree.run(machine, "t", "a batch", detach=False)
        self.assertNotIsInstance(refused.exception, remote_tree.MayHaveStarted)
        self.assertIn("setsid is not installed here", shown.getvalue())

    def test_a_prep_without_with_starts_as_run_does(self):
        machine = mock.Mock(host="host")
        machine.run.return_value = subprocess.CompletedProcess("", 255, b"", b"")
        with mock.patch.object(remote_tree, "Remote", return_value=machine), \
                mock.patch.object(remote_tree, "prep_on", return_value=(81, 4)), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()), \
                self.assertRaisesRegex(remote_tree.MayHaveStarted, "stop it with `host stop t`"):
            remote_tree.main(["host", "prep", "t", "esp8266"])

    def waiting(self, follow, exit_read=0):
        """waited for a command on a machine whose WAIT does as `follow` says, its exit read answering
        `exit_read`, with a limit of 50 s; what it raised and said."""
        machine = mock.Mock(host="h")
        machine.follow.side_effect = follow
        machine.run.side_effect = lambda script, *args, **options: subprocess.CompletedProcess(
            script, exit_read if "$1.exit" in script else 0, b"4321" if "$1.pid" in script else b"", b"")
        with contextlib.redirect_stderr(io.StringIO()) as said, mock.patch.object(remote_tree, "RECONNECT_PAUSE", 0), \
                self.assertRaises(SystemExit) as raised:
            remote_tree.waited(machine, "t", "log-of-h", 50, doing="waiting for its prep")
        return str(raised.exception), said.getvalue()

    def test_a_wait_past_its_limit_says_so_not_that_the_machine_was_lost(self):
        late = SystemExit("h: waiting for its prep: no answer in 50 s; what it was doing there may still be going on")
        for follow, state in ((late, "still running"), (lambda *args, **options: (255, 0), "may still be running")):
            with self.subTest(follow=follow), mock.patch.object(remote_tree.time, "monotonic",
                                                                side_effect=[0, 0, 60, 60, 60, 60]):
                raised, _ = self.waiting(follow)
            self.assertEqual(raised, f"h: waiting for its prep: {state} after its limit of 50 s (pid 4321 "
                                     "there, output in log-of-h)")

    def test_a_spreads_wait_names_the_preps_limit_and_one_not_reached_at_the_last_may_still_be_running(self):
        """The spread waits for each machine with what is left of PREP_LIMIT: that, not what was left, is
        said; and a last try that never reached the machine cannot say the prep still runs."""
        machine = mock.Mock(host="h")
        machine.follow.side_effect = lambda *args, **options: (255, 0)
        machine.run.side_effect = lambda script, *args, **options: subprocess.CompletedProcess(
            script, 0, b"4321" if "$1.pid" in script else b"", b"")
        with contextlib.redirect_stderr(io.StringIO()), mock.patch.object(remote_tree, "RECONNECT_PAUSE", 0), \
                mock.patch.object(remote_tree.time, "monotonic", side_effect=[0, 0, 200, 200]), \
                self.assertRaises(SystemExit) as raised:
            remote_tree.waited(machine, "t", "log-of-h", 120, doing="waiting for its prep", allowed=10800)
        self.assertEqual(str(raised.exception), "h: waiting for its prep: may still be running after its limit of "
                                                "10800 s (pid 4321 there, output in log-of-h)")

    def test_a_wait_that_ended_but_whose_exit_could_not_be_read_says_so(self):
        tries = iter([(0, 0), (0, 0)])
        with mock.patch.object(remote_tree.time, "monotonic", side_effect=[0, 0, 1, 1, 100, 100]):
            _, said = self.waiting(lambda *args, **options: next(tries), exit_read=255)
        self.assertIn("h: waiting for its prep: its command ended, and reading its exit failed (255); reaching it "
                      "again", said)
        self.assertNotIn("connection ended (0)", said)

    def test_follow_shows_what_the_script_prints_counts_it_and_gives_its_exit(self):
        remote = remote_tree.Remote("made-up-host", None)
        remote.ssh = ["sh", "-c"]   # ssh's command run here, as the machine's shell runs it
        out = io.BytesIO()
        with mock.patch("sys.stdout", io.TextIOWrapper(out, encoding="utf-8")) as shown:
            self.assertEqual(remote.follow('printf "%s" "$1"; exit 3', "four"), (3, 4))
            shown.flush()
        self.assertEqual(out.getvalue(), b"four")
        with mock.patch("sys.stdout", io.StringIO()), self.assertRaisesRegex(SystemExit, "no answer in 0.2 s"):
            remote.follow("sleep 30", timeout=0.2)

    def test_a_machine_that_does_not_answer_in_time_is_said_so_and_what_it_ran_may_still_go_on(self):
        remote = remote_tree.Remote("host", None)
        remote.ssh = ["sh", "-c", 'exec sh -c "$1"', "ssh"]
        with self.assertRaisesRegex(SystemExit, r"^host: stopping the commands of t: no answer in 0\.5 s; "
                                                r"what it was doing there may still be going on$"):
            remote.run("exec sleep 30", doing="stopping the commands of t", timeout=0.5)


class InstanceTests(unittest.TestCase):
    def test_first_is_the_first_free_instance(self):
        self.assertEqual(remote_tree.first_instance(["suite", "--first-instance", "{first}"], 31),
                         ["suite", "--first-instance", "31"])

    def test_first_named_with_none_chosen_is_refused(self):
        with self.assertRaises(SystemExit):
            remote_tree.first_instance(["suite", "--first-instance", "{first}"], None)
        self.assertEqual(remote_tree.first_instance(["python3", "tests/run.py"], None), ["python3", "tests/run.py"])

    def test_run_takes_its_options_before_the_command_and_the_command_whole(self):
        with mock.patch.object(remote_tree, "free", return_value=7) as free, \
                mock.patch.object(remote_tree, "run", return_value=0) as run:
            self.assertEqual(remote_tree.main(["host", "run", "t", "--family", "beken", "--emulators", "2", "--",
                                               "suite", "--first-instance", "{first}", "--detach"]), 0)
        self.assertEqual(free.call_args.args[1:], ("t", "beken", 2))
        self.assertEqual(run.call_args.args[1:], ("t", "suite --first-instance 7 --detach", False))

    def test_the_free_instances_start_at_the_shared_first_not_at_one(self):
        # Seen: {first} gave 1, where other sessions' runs start lower down.
        argv = ["x", "beken", "2"]
        with mock.patch.object(emulator_instances, "running", return_value={81}), \
                mock.patch.object(emulator_instances, "claimed_elsewhere", return_value=set()), \
                mock.patch("sys.argv", argv), contextlib.redirect_stdout(io.StringIO()) as out:
            exec(remote_tree.FREE, {})
        self.assertEqual(out.getvalue().strip(), str(emulator_instances.FIRST_SHARED + 1))
        self.assertEqual(emulator_instances.FIRST_SHARED, 81)

    def test_run_takes_the_first_instance_it_is_given_for_first(self):
        for more in (["--emulators", "2", "--family", "beken"], []):
            with mock.patch.object(remote_tree, "free") as free, \
                    mock.patch.object(remote_tree, "run", return_value=0) as run:
                remote_tree.main(["host", "run", "t", "--first-instance", "90", *more, "--", "suite", "{first}"])
            free.assert_not_called()
            self.assertEqual(run.call_args.args[2], "suite 90")

    def prep(self, *more):
        with mock.patch.object(remote_tree, "free", return_value=1) as free, \
                mock.patch.object(remote_tree.Remote, "run", return_value=mock.Mock(returncode=1)), \
                mock.patch.object(remote_tree, "cores", return_value=4), \
                mock.patch.object(remote_tree, "run", return_value=0) as run:
            self.assertEqual(remote_tree.main(["host", "prep", "t", "beken", *more]), 0)
        return free, run.call_args.args[2]

    def test_a_prep_runs_on_the_first_free_instance_or_the_one_given(self):
        # Seen: preps took 1 to 3, which another session there may hold.
        free, command = self.prep()
        free.assert_called_once()
        self.assertTrue(command.endswith("--first-instance 1"), command)
        free, command = self.prep("--first-instance", "81")
        free.assert_not_called()
        self.assertTrue(command.endswith("--first-instance 81"), command)

    def test_a_prep_makes_the_starts_not_ready_each_time_and_all_of_them_again(self):
        """The suite's `starts` costs a few file checks where none is unmade, so no
        marker is kept; a second device's is its own (saved_starts), made too."""
        _, command = self.prep()
        self.assertIn(" starts --first-instance 1", command)
        self.assertNotIn("--again", command)
        self.assertNotIn("prepped", command)
        self.assertTrue(self.prep("--again")[1].endswith(" --again"))
        for family, device in (("espressif", "12:34:56:ab:cd:ef"), ("beken", "sonoff-s61")):
            self.assertIn(" starts", remote_tree.prep_command(family, device, 81))
            self.assertTrue(remote_tree.prep_command(family, device, 81, True).endswith(" --again"))

    def test_a_beken_prep_is_of_the_device_given(self):
        """As an Espressif one: a second Beken kind's prep in one tree is
        made too, from its rebuilt flash (emulator_check.rebuilt_flash)."""
        _, command = self.prep()
        self.assertIn("AUTOFLASH_BEKEN_EMU_FLASH_DEVICE=sonoff-s61 ", command)
        self.assertNotIn("AUTOFLASH_BEKEN_EMU_FLASH=", command, "the public dump's own")
        _, command = self.prep("--device", "sonoff-basic-1gs")
        self.assertIn("AUTOFLASH_BEKEN_EMU_FLASH_DEVICE=sonoff-basic-1gs "
                      "AUTOFLASH_BEKEN_EMU_FLASH=captures/emulation/beken/rebuilt/sonoff-basic-1gs.bin ", command)
        with self.assertRaises(SystemExit), mock.patch("sys.stderr"):
            self.prep("--device", "sonoff-s60")

    def test_an_esp8266_prep_is_of_the_device_given_the_s20_by_default(self):
        with mock.patch.object(remote_tree, "free", return_value=1), mock.patch.object(remote_tree, "cores", return_value=4), \
                mock.patch.object(remote_tree, "run", return_value=0) as run:
            self.assertEqual(remote_tree.main(["host", "prep", "t", "esp8266"]), 0)
            self.assertEqual(run.call_args.args[2], "AUTOFLASH_ESP8266_EMU_WORKERS=4 "
                             "AUTOFLASH_ESP8266_EMU_FLASH_DEVICE=sonoff-s20 "
                             ".venv/bin/python tools/espressif/emulator/esp8266/fault_suite.py starts --first-instance 1")
            remote_tree.main(["host", "prep", "t", "esp8266", "--device", "sonoff-s26"])
            self.assertIn("AUTOFLASH_ESP8266_EMU_FLASH_DEVICE=sonoff-s26 ", run.call_args.args[2])
            with self.assertRaises(SystemExit), mock.patch("sys.stderr"):
                remote_tree.main(["host", "prep", "t", "esp8266", "--device", "sonoff-s61"])

    def test_a_prep_takes_as_many_free_instances_as_it_runs_at_once(self):
        """One a core there for the ESP8266 and Beken suites, each chain on one; the Espressif suite's own count."""
        free, command = self.prep()
        self.assertEqual(free.call_args.args[2:], ("beken", 4))
        self.assertTrue(command.startswith("AUTOFLASH_BEKEN_EMU_WORKERS=4 "), command)
        with mock.patch.object(remote_tree, "free", return_value=1) as free, \
                mock.patch.object(remote_tree, "cores") as cores, \
                mock.patch.object(remote_tree, "run", return_value=0) as run:
            remote_tree.main(["host", "prep", "t", "espressif", "--device", "12:34:56:ab:cd:ef"])
        cores.assert_not_called()
        self.assertEqual(free.call_args.args[2:], ("espressif", 3))
        self.assertNotIn("WORKERS", run.call_args.args[2])

    def test_each_prep_runs_by_the_trees_venv_not_the_machines_python3(self):
        # Seen: an Espressif prep there ran by python3, which had no ESP-IDF NVS generator, and failed at once.
        for family in remote_tree.PREP:
            with self.subTest(family=family):
                words = remote_tree.prep_command(family, "12:34:56:ab:cd:ef", 1).split()
                script = next(index for index, word in enumerate(words) if word.endswith("fault_suite.py"))
                self.assertEqual(words[script - 1], ".venv/bin/python")

    def test_each_family_has_a_prep(self):
        for family, command in remote_tree.PREP.items():
            with self.subTest(family=family):
                self.assertIn("{first}", command)
                self.assertIn(family, command)
                self.assertIn(family, remote_tree.PREP_EMULATORS)


class Machine:
    """Another machine as spread() asks it, standing in for Remote: what each script there answers."""

    def __init__(self, host, head="c0ffee", ca="", code="0", packs=0, silent=(), order=None, starts=0, waits=None,
                 in_use=False):
        """`silent`: the scripts (or a word of them) it gives no answer to, from then on: as Remote.run
        says a machine that does not answer in time, or is not reached, says so (SystemExit). `starts`:
        START's exit; `waits`: what WAIT does instead of answering 0 (raised, where an exception);
        `in_use`: a command runs in its tree (CA_UNPACK's CA_IN_USE, where asked)."""
        self.host, self.head, self.ca, self.code, self.packs, self.in_use = host, head, ca, code, packs, in_use
        self.starts, self.waits, self.cas = starts, waits, {}   # cas: each CA folder's, where not `ca`
        self.silent, self.order = silent, [] if order is None else order
        self.calls, self.timeouts = [], []

    def text(self, script, *args, doing="", timeout=None):
        return self.run(script, *args, doing=doing, timeout=timeout).stdout.decode()

    def follow(self, script, *args, doing="", timeout=None):
        return self.run(script, *args, doing=doing, timeout=timeout, check=False).returncode, 0

    def run(self, script, *args, stdin=None, check=True, capture=True, doing="", timeout=None):
        self.calls.append((script, args, stdin))
        self.timeouts.append((script, timeout))
        self.order.append((self.host, script))
        if any(script == silent or (len(silent) < 40 and silent in script) for silent in self.silent):
            raise SystemExit(f"{self.host}: {doing + ': ' if doing else ''}no answer in {timeout} s; what it "
                             "was doing there may still be going on")
        out, code = b"", 0
        if "rev-parse HEAD" in script:
            out = self.head.encode()
        elif script == remote_tree.CA_DIGEST:
            out = self.cas.get(args[1], self.ca).encode()
        elif script == remote_tree.CA_MAKE:
            self.cas[args[1]] = "made-on-" + self.host
            out = self.cas[args[1]].encode()
        elif script == remote_tree.CA_PACK:
            out = f"CA of {self.host}".encode()
        elif script == remote_tree.CA_UNPACK and self.in_use and args[2] == "1":
            out, code = b"log-in-use", remote_tree.CA_IN_USE
        elif script == remote_tree.GROUPS:
            out = b"fetching the dump\ngroup: a b\ngroup: c\ngroup: d\n"
        elif "os.cpu_count" in script:
            out = b"4"
        elif "first_free" in script:
            out = b"81"
        elif script == remote_tree.START:
            out, code = f"log-of-{self.host}".encode() if not self.starts else b"", self.starts
        elif script == remote_tree.WAIT and self.waits is not None:
            raise self.waits
        elif "$1.pid" in script:
            out = b"4321"
        elif "$1.exit" in script:
            out = self.code.encode()
        elif script == remote_tree.PACK:
            out, code = f"starts of {self.host}".encode(), self.packs
        elif script == remote_tree.UNPACK:
            out = b"put in place"
        if check and code:
            raise SystemExit(f"{self.host}: {doing + ': ' if doing else ''}failed ({code})")
        return subprocess.CompletedProcess(script, code, out, b"")

    def asked(self, script):
        return [(args, stdin) for called, args, stdin in self.calls if called == script]


class SpreadTests(unittest.TestCase):
    """prep --with: the starts shared out between machines, then each one's put in place in every tree."""

    def spread(self, *machines, family="esp8266"):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return remote_tree.spread(list(machines), "t", family, "sonoff-s20", None, False)

    def test_the_groups_are_shared_out_in_turn_each_made_with_only_its_own(self):
        one, two, three = Machine("one"), Machine("two"), Machine("three")
        self.assertEqual(self.spread(one, two, three), 0)
        for machine, starts in ((one, "a b"), (two, "c"), (three, "d")):
            (_, line), = [args for args, _ in machine.asked(remote_tree.START)]
            self.assertTrue(line.endswith("starts --first-instance 81" + "".join(f" --only {s}" for s in starts.split())),
                            line)
            self.assertTrue(line.startswith("AUTOFLASH_ESP8266_EMU_WORKERS=4 "), line)
        self.assertEqual(len(one.asked(remote_tree.GROUPS)), 1)
        self.assertEqual(two.asked(remote_tree.GROUPS), [], "asked once, of the first")

    def test_each_machines_starts_are_put_in_place_in_every_other_tree(self):
        machines = Machine("one"), Machine("two"), Machine("three")
        self.spread(*machines)
        for machine in machines:
            received = {stdin.decode() for _, stdin in machine.asked(remote_tree.UNPACK)}
            self.assertEqual(received, {f"starts of {other.host}" for other in machines if other is not machine})
            (args, _), = machine.asked(remote_tree.PACK)
            self.assertIn("--only", args[1])
        for _, args, stdin in machines[1].calls:
            if stdin == b"starts of one":
                self.assertTrue(args[1].endswith("--only a --only b"), "taken as the starts they are")

    def test_a_machine_whose_making_failed_is_said_and_the_others_starts_are_gathered_all_the_same(self):
        one, two = Machine("one"), Machine("two", code="1")
        self.assertEqual(self.spread(one, two), 1)
        self.assertEqual([stdin for _, stdin in one.asked(remote_tree.UNPACK)], [b"starts of two"],
                         "what it made is packed too: its ready starts only (saved_starts.write)")
        self.assertEqual([stdin for _, stdin in two.asked(remote_tree.UNPACK)], [b"starts of one"])
        one, two = Machine("one", packs=1), Machine("two")
        self.assertEqual(self.spread(one, two), 1)
        self.assertEqual(two.asked(remote_tree.UNPACK), [], "nothing is sent of a pack that failed")

    def test_trees_of_other_commits_are_refused_before_anything_is_made(self):
        one, two = Machine("one"), Machine("two", head="beef")
        with self.assertRaisesRegex(SystemExit, "other commits"):
            self.spread(one, two)
        self.assertEqual(one.asked(remote_tree.START) + two.asked(remote_tree.START), [])

    def test_espressif_starts_on_the_stub_spread_every_tree_given_both_its_stub_cas_first(self):
        """emu.sh's two: an EC CA, and an RSA one for a firmware that trusts eWeLink's RSA CA."""
        one, two, three = Machine("one"), Machine("two"), Machine("three")
        self.assertEqual(self.spread(one, two, three, family="espressif"), 0)
        made = [(args[1], args[2]) for args, _ in one.asked(remote_tree.CA_MAKE)]
        self.assertEqual(made, [("captures/emulation/stub-cloud", ""), ("captures/emulation/stub-cloud-rsa", "--rsa")])
        for machine in (two, three):
            self.assertEqual([args[1] for args, _ in machine.asked(remote_tree.CA_UNPACK)],
                             ["captures/emulation/stub-cloud", "captures/emulation/stub-cloud-rsa"])
            calls = [script for script, _, _ in machine.calls]
            self.assertLess(max(i for i, script in enumerate(calls) if script == remote_tree.CA_UNPACK),
                            calls.index(remote_tree.START))
            (_, line), = [args for args, _ in machine.asked(remote_tree.START)]
            self.assertIn("--stub-cloud", line)
        self.assertEqual({stdin for _, stdin in three.asked(remote_tree.UNPACK)}, {b"starts of one", b"starts of two"})

    def test_every_esp8266_tree_is_given_one_stub_ca_before_any_start_is_made(self):
        one, two, three = Machine("one"), Machine("two", ca="theirs"), Machine("three")
        self.spread(one, two, three)
        self.assertEqual([stdin for _, stdin in one.asked(remote_tree.CA_UNPACK)], [b"CA of two"])
        self.assertEqual([stdin for _, stdin in three.asked(remote_tree.CA_UNPACK)], [b"CA of two"])
        self.assertEqual(two.asked(remote_tree.CA_UNPACK) + two.asked(remote_tree.CA_MAKE), [])
        first = Machine("one")
        self.spread(first, Machine("two"))
        self.assertEqual(len(first.asked(remote_tree.CA_MAKE)), 1, "made in the first where none has one")
        self.assertEqual(first.asked(remote_tree.CA_MAKE)[0][0][2], "--rsa", "the ESP8266's is an RSA one")
        for machine in (one, three):
            calls = [script for script, _, _ in machine.calls]
            self.assertLess(calls.index(remote_tree.CA_UNPACK), calls.index(remote_tree.START))
        beken = Machine("one"), Machine("two")
        self.spread(*beken, family="beken")
        self.assertEqual([script for machine in beken for script, _, _ in machine.calls
                          if script in (remote_tree.CA_DIGEST, remote_tree.CA_MAKE)], [], "a Beken start holds no CA")

    def test_a_tree_with_another_stub_ca_is_given_the_first_trees_and_said_so_and_the_spread_goes_on(self):
        """The CA is test material, made per tree: one tree's other CA stops no one. It is given the first
        tree's; its starts made trusting the one before are then not ready (their recipes hold its SHA-256),
        and are made again."""
        one, two, three = Machine("one", ca="mine"), Machine("two", ca="theirs"), Machine("three", ca="mine")
        with contextlib.redirect_stdout(io.StringIO()) as said, contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(remote_tree.spread([one, two, three], "t", "esp8266", "sonoff-s20", None, False), 0)
        self.assertEqual([stdin for _, stdin in two.asked(remote_tree.CA_UNPACK)], [b"CA of one"])
        self.assertEqual(one.asked(remote_tree.CA_UNPACK) + three.asked(remote_tree.CA_UNPACK), [])
        self.assertIn("two: its tree's stub CA (captures/emulation/esp8266/stub-cloud) was not one's: given one's, "
                      "so its saved starts made trusting the one before are not ready, and are made again",
                      said.getvalue())
        calls = [script for script, _, _ in two.calls]
        self.assertLess(calls.index(remote_tree.CA_UNPACK), calls.index(remote_tree.START))
        self.assertEqual({stdin for _, stdin in two.asked(remote_tree.UNPACK)}, {b"starts of one", b"starts of three"})

    def test_the_stub_ca_most_trees_share_is_kept_the_first_listed_trees_on_a_tie(self):
        """The trees that hold the starts made trusting it keep them, whichever is listed first."""
        one, two, three = Machine("one", ca="lone"), Machine("two", ca="ours"), Machine("three", ca="ours")
        self.spread(one, two, three)
        self.assertEqual([stdin for _, stdin in one.asked(remote_tree.CA_UNPACK)], [b"CA of two"])
        self.assertEqual(two.asked(remote_tree.CA_UNPACK) + three.asked(remote_tree.CA_UNPACK), [])
        one, two = Machine("one", ca="mine"), Machine("two", ca="theirs")
        self.spread(one, two)
        self.assertEqual([stdin for _, stdin in two.asked(remote_tree.CA_UNPACK)], [b"CA of one"])

    def test_a_tree_whose_other_stub_ca_is_in_use_is_left_as_it_is_and_named_and_the_spread_goes_on(self):
        """Its batch's emulators started after would trust another CA than the starts it restores: a tree
        lacking a CA is given one all the same, as no start there trusts any."""
        one, two, three = Machine("one", ca="ours"), Machine("two", ca="theirs", in_use=True), \
            Machine("three", in_use=True)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as said:
            self.assertEqual(remote_tree.spread([one, two, three], "t", "esp8266", "sonoff-s20", None, False), 1)
        self.assertEqual([args[2] for args, _ in two.asked(remote_tree.CA_UNPACK)], ["1"])
        self.assertEqual([args[2] for args, _ in three.asked(remote_tree.CA_UNPACK)], ["0"])
        self.assertIn("two: its tree's stub CA (captures/emulation/esp8266/stub-cloud) is not one's, and was left as "
                      "it was: a command runs in that tree (log-in-use), whose emulators would start trusting "
                      "another. Stop it with `two stop t`", said.getvalue())
        self.assertIn("failed on: two\n", said.getvalue())
        self.assertEqual(two.asked(remote_tree.START) + two.asked(remote_tree.UNPACK), [])
        self.assertEqual({stdin for _, stdin in three.asked(remote_tree.UNPACK)}, {b"starts of one"})

    def test_a_machine_that_stops_answering_while_it_makes_is_named_and_the_others_are_gathered(self):
        """Its prep is never waited on for ever (the wait's deadline, ssh's own), nor stopped there by a
        pattern: by its own log's pid, where it can be; nothing is gathered from or into it, the others'
        starts are put in place in each other's trees, and the exit is 1, naming it."""
        one, two, three = Machine("one"), Machine("two", silent=(remote_tree.WAIT, remote_tree.STOP)), Machine("three")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as said:
            self.assertEqual(remote_tree.spread([one, two, three], "t", "esp8266", "sonoff-s20", None, False), 1)
        self.assertEqual({stdin for _, stdin in one.asked(remote_tree.UNPACK)}, {b"starts of three"})
        self.assertEqual({stdin for _, stdin in three.asked(remote_tree.UNPACK)}, {b"starts of one"})
        self.assertEqual(two.asked(remote_tree.PACK) + two.asked(remote_tree.UNPACK), [])
        (args, _), = two.asked(remote_tree.STOP)
        self.assertEqual(args[2], "log-of-two", "stopped by its own log, not every command of the tree")
        self.assertIn("failed on: two", said.getvalue())
        self.assertNotIn("failed on: one", said.getvalue())
        for machine in (one, two, three):
            for script, timeout in machine.timeouts:
                with self.subTest(host=machine.host, script=script[:40]):
                    self.assertIsNotNone(timeout, "no step there waits for ever")

    def test_a_prep_too_slow_is_stopped_by_its_own_pid_and_its_ready_starts_still_gathered(self):
        one, two = Machine("one"), Machine("two", silent=(remote_tree.WAIT,))
        self.assertEqual(self.spread(one, two), 1)
        (args, _), = two.asked(remote_tree.STOP)
        self.assertEqual(args[2], "log-of-two")
        self.assertEqual([stdin for _, stdin in one.asked(remote_tree.UNPACK)], [b"starts of two"])
        self.assertEqual([stdin for _, stdin in two.asked(remote_tree.UNPACK)], [b"starts of one"])

    def test_a_machine_that_fails_before_its_prep_starts_leaves_the_others_to_make_and_gather_theirs(self):
        """Where each prep runs is chosen on every machine before any is started: one that fails then has
        nothing running there, and the others' are started, waited for and gathered."""
        order = []
        one, two, three = (Machine("one", order=order), Machine("two", order=order),
                           Machine("three", silent=("first_free",), order=order))
        self.assertEqual(self.spread(one, two, three), 1)
        self.assertEqual(three.asked(remote_tree.START), [])
        self.assertEqual({stdin for _, stdin in three.asked(remote_tree.UNPACK)}, {b"starts of one", b"starts of two"},
                         "it still takes the others' starts")
        self.assertEqual({stdin for _, stdin in one.asked(remote_tree.UNPACK)}, {b"starts of two"})
        starts = [index for index, (_, script) in enumerate(order) if script == remote_tree.START]
        chosen = [index for index, (_, script) in enumerate(order) if "first_free" in script]
        self.assertLess(max(chosen), min(starts))

    def test_a_prep_that_cannot_be_started_on_one_machine_leaves_the_others_running_to_their_end(self):
        one, two = Machine("one"), Machine("two", silent=(remote_tree.START,))
        self.assertEqual(self.spread(one, two), 1)
        self.assertEqual(len(one.asked(remote_tree.WAIT)), 1, "the one started is waited for")
        self.assertEqual(two.asked(remote_tree.UNPACK) + two.asked(remote_tree.WAIT), [],
                         "it may have started there: nothing is put in place under it")

    def test_a_prep_refused_outright_did_not_start_and_its_machine_still_takes_the_others_starts(self):
        """START's own refusal (a tool missing there) starts nothing: said as not started, and the machine is
        gathered into; one that may have started all the same (no pid in time) is not."""
        one, two = Machine("one"), Machine("two", starts=1)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as said:
            self.assertEqual(remote_tree.spread([one, two], "t", "esp8266", "sonoff-s20", None, False), 1)
        self.assertIn("two: its prep did not start (1)", said.getvalue())
        self.assertNotIn("may have started", said.getvalue())
        self.assertEqual([stdin for _, stdin in two.asked(remote_tree.UNPACK)], [b"starts of one"])
        self.assertEqual(two.asked(remote_tree.WAIT) + two.asked(remote_tree.PACK), [])
        one, two = Machine("one"), Machine("two", starts=remote_tree.START_UNSURE)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as said:
            self.assertEqual(remote_tree.spread([one, two], "t", "esp8266", "sonoff-s20", None, False), 1)
        self.assertIn("may have started all the same", said.getvalue())
        self.assertEqual(two.asked(remote_tree.UNPACK), [])

    def test_a_ctrl_c_stops_each_prep_it_started_by_its_own_pid_and_names_it(self):
        one, two = Machine("one", waits=KeyboardInterrupt()), Machine("two")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as said, \
                self.assertRaises(KeyboardInterrupt):
            remote_tree.spread([one, two], "t", "esp8266", "sonoff-s20", None, False)
        for machine in (one, two):
            (args, _), = machine.asked(remote_tree.STOP)
            self.assertEqual(args[2], f"log-of-{machine.host}", "by its own log's pid")
            self.assertIn(f"{machine.host}: stopping its prep (log-of-{machine.host})", said.getvalue())
        self.assertEqual(one.asked(remote_tree.UNPACK) + two.asked(remote_tree.UNPACK), [])

    def test_a_pack_or_unpack_that_does_not_answer_leaves_the_others_gathered(self):
        one, two, three = Machine("one", silent=(remote_tree.PACK,)), Machine("two"), Machine("three")
        self.assertEqual(self.spread(one, two, three), 1)
        self.assertEqual({stdin for _, stdin in two.asked(remote_tree.UNPACK)}, {b"starts of three"})
        self.assertEqual({stdin for _, stdin in three.asked(remote_tree.UNPACK)}, {b"starts of two"})
        one, two, three = Machine("one"), Machine("two", silent=(remote_tree.UNPACK,)), Machine("three")
        self.assertEqual(self.spread(one, two, three), 1)
        self.assertEqual({stdin for _, stdin in one.asked(remote_tree.UNPACK)}, {b"starts of two", b"starts of three"})
        self.assertEqual({stdin for _, stdin in three.asked(remote_tree.UNPACK)}, {b"starts of one", b"starts of two"})

    def test_a_machine_not_reached_at_all_is_named_and_the_others_share_its_starts_out(self):
        one, two = Machine("one"), Machine("two", silent=("rev-parse HEAD",))
        self.assertEqual(self.spread(one, two), 1)
        (_, line), = [args for args, _ in one.asked(remote_tree.START)]
        self.assertTrue(line.endswith("--only a --only b --only c --only d"), line)
        self.assertEqual(len(two.calls), 1)

    def test_a_machine_that_cannot_take_the_stub_ca_is_named_and_left_out(self):
        one, two, three = Machine("one", ca="ours"), Machine("two", silent=(remote_tree.CA_UNPACK,)), Machine("three")
        self.assertEqual(self.spread(one, two, three), 1)
        self.assertEqual(two.asked(remote_tree.START), [])
        self.assertEqual([stdin for _, stdin in three.asked(remote_tree.CA_UNPACK)], [b"CA of one"])
        self.assertEqual(len(one.asked(remote_tree.START)) + len(three.asked(remote_tree.START)), 2)

    def test_every_ssh_connection_gives_up_on_a_machine_that_stops_answering(self):
        remote = remote_tree.Remote("made-up-host", None)
        options = " ".join(remote.ssh)
        for option in ("ConnectTimeout=", "ServerAliveInterval=", "ServerAliveCountMax="):
            self.assertIn(option, options)
        self.assertEqual(remote.ssh[-1], "made-up-host")
        self.assertIn("ServerAliveInterval=", remote.rsh, "rsync's too")

    def test_prep_with_another_host_spreads(self):
        with mock.patch.object(remote_tree, "spread", return_value=0) as spread, \
                mock.patch.object(remote_tree, "is_this_machine", return_value=False):
            self.assertEqual(remote_tree.main(["one", "prep", "t", "esp8266", "--with", "two", "--with", "three"]), 0)
        self.assertEqual([remote.host for remote in spread.call_args.args[0]], ["one", "two", "three"])


@unittest.skipUnless(shutil.which("sh") and shutil.which("mktemp"), "needs sh and mktemp")
class GatherScriptTests(unittest.TestCase):
    """PACK and UNPACK as the other machine runs them, with a starts command standing in for the suite's."""

    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = Path(home.name)
        (self.home / "tree").mkdir()
        # The suite's --pack FILE writes its tar there; --unpack FILE reads it: here, a copy each way.
        (self.home / "tree/starts").write_text(
            '#!/bin/sh\necho "a line of its own"\n'
            'case "$1" in --pack) printf "the starts" > "$2" ;; --unpack) cp "$2" received ;; esac\n',
            encoding="utf-8")
        (self.home / "tree/starts").chmod(0o755)

    def there(self, script, *args, stdin=b""):
        return subprocess.run(["sh", "-c", script, "-", *args], cwd=self.home, capture_output=True, input=stdin,
                              env={**os.environ, "HOME": str(self.home)}, timeout=30, check=False)

    def test_what_is_packed_is_the_output_alone_and_unpacked_from_a_file_of_it(self):
        packed = self.there(remote_tree.PACK, "tree", "./starts")
        self.assertEqual((packed.returncode, packed.stdout), (0, b"the starts"), "its own lines go to stderr")
        done = self.there(remote_tree.UNPACK, "tree", "./starts", stdin=packed.stdout)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual((self.home / "tree/received").read_bytes(), b"the starts")
        failed = self.there(remote_tree.PACK, "tree", "./starts --unknown; false")
        self.assertNotEqual(failed.returncode, 0)
        self.assertEqual(failed.stdout, b"")


# The tests that run a command as a session of its own (START), and find and end it (STOP, WAIT, REMOVE),
# need setsid, pgrep, pkill and /proc.
NEEDS_GROUPS = unittest.skipUnless(all(map(shutil.which, ("setsid", "pgrep", "pkill"))) and os.path.isdir("/proc"),
                                   "runs a command as a session of its own, and finds and ends it: "
                                   "needs setsid, pgrep, pkill and /proc")


@unittest.skipUnless(shutil.which("rsync") and shutil.which("sh"), "needs sh and rsync")
class BackupTests(unittest.TestCase):
    """The scripts run as the other machine would, in a home of the test's own."""

    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = Path(home.name)
        self.source = self.home / "other/captures/devices/12-34-56-ab-cd-ef"
        (self.source / "sonoff-backup").mkdir(parents=True)
        (self.source / "sonoff-backup/flash.bin").write_bytes(b"stock")
        (self.source / "device.json").write_text("{}", encoding="utf-8")

    def there(self, script, *args):
        return subprocess.run(["sh", "-c", script, "-", *args], cwd=self.home, capture_output=True, text=True,
                              env={**os.environ, "HOME": str(self.home)}, timeout=30, check=False)

    def copied(self):
        tree = remote_tree.tree("t")
        done = self.there(remote_tree.DEVICES, "other/captures/devices", tree, "12-34-56-ab-cd-ef")
        self.assertEqual(done.returncode, 0, done.stderr)
        return self.home / tree / "captures/devices/12-34-56-ab-cd-ef"

    def test_a_devices_backup_is_linked_and_the_rest_copied(self):
        copy = self.copied()
        self.assertTrue((copy / "sonoff-backup/flash.bin").samefile(self.source / "sonoff-backup/flash.bin"))
        self.assertFalse((copy / "device.json").samefile(self.source / "device.json"))
        self.assertEqual(sorted(p.name for p in self.source.iterdir()), ["device.json", "sonoff-backup"],
                         "nothing is written where it is copied from")

    def test_a_device_already_in_the_tree_is_left_as_it_is(self):
        copy = self.copied()
        (copy / "device.json").write_text("mine", encoding="utf-8")
        self.copied()
        self.assertEqual((copy / "device.json").read_text(encoding="utf-8"), "mine")

    def test_removing_the_tree_deletes_all_of_it_and_leaves_a_linked_original(self):
        copy = self.copied()
        (copy.parents[2] / "run.log").write_text("output", encoding="utf-8")
        done = self.there(remote_tree.REMOVE, remote_tree.tree("t"))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertFalse((self.home / remote_tree.tree("t")).exists())
        self.assertEqual((self.source / "sonoff-backup/flash.bin").read_bytes(), b"stock")

    def removal(self, originals=None):
        """remove() of tree t run against this home, the scripts as there;
        this computer's captures/ holding `originals`, each file's path in
        it to its bytes. Returns that captures/."""
        there = self.there

        class Local(remote_tree.Remote):
            def text(self, script, *args, doing="", timeout=None):
                if script == "hostname":
                    return "another-machine"
                return there(script, *args).stdout

        captures = tempfile.TemporaryDirectory()
        self.addCleanup(captures.cleanup)
        for path, data in (originals or {}).items():
            (Path(captures.name) / path).parent.mkdir(parents=True, exist_ok=True)
            (Path(captures.name) / path).write_bytes(data)
        with mock.patch.object(remote_tree, "captures", return_value=Path(captures.name)), \
                mock.patch.object(remote_tree, "fetch"), mock.patch("builtins.print"):
            remote_tree.remove(Local("other", None), "t", fetch_first=True)
        return Path(captures.name)

    def test_an_emulated_devices_backup_is_deleted_with_the_tree_and_copied_nowhere(self):
        self.copied()
        tree = self.home / remote_tree.tree("t")
        (tree / "captures/devices/12-34-56-ab-cd-ef/sonoff-backup/flash.bin").unlink()
        emulated = tree / "captures/emulation/state-81/work/captures/devices/12-34-56-e3-2d-01/sonoff-backup/flash.bin"
        emulated.parent.mkdir(parents=True)
        emulated.write_bytes(b"emulated")
        kept = self.removal()
        self.assertFalse(tree.exists())
        self.assertEqual(list(kept.rglob("flash.bin")), [], "nothing copied home")

    def test_a_real_devices_backup_whose_original_is_here_goes_with_the_tree(self):
        # A duplicate made for testing: the original on this computer is
        # the same, byte for byte.
        self.copied()
        tree = self.home / remote_tree.tree("t")
        partial = tree / "captures/devices/12-34-56-ab-cd-ef/partial-backup/settings-0x9000.bin"
        partial.parent.mkdir()
        partial.write_bytes(b"settings")
        self.removal({"devices/12-34-56-ab-cd-ef/sonoff-backup/flash.bin": b"stock",
                      "devices/12-34-56-ab-cd-ef/partial-backup/settings-0x9000.bin": b"settings"})
        self.assertFalse(tree.exists())
        self.assertEqual((self.source / "sonoff-backup/flash.bin").read_bytes(), b"stock", "a link, not the original")

    def test_a_real_devices_backup_whose_original_is_missing_stops_the_removal_and_nothing_is_deleted(self):
        copy = self.copied()
        for originals in ({}, {"devices/12-34-56-ab-cd-ef/device.json": b"{}"},
                          {"devices/12-34-56-ab-cd-ef/partial-backup/flash.bin": b"stock"}):
            with self.subTest(originals=originals), self.assertRaises(SystemExit) as refused:
                self.removal(originals)
            self.assertIn("12-34-56-ab-cd-ef/sonoff-backup/flash.bin: no ", str(refused.exception))
            self.assertIn("devices/12-34-56-ab-cd-ef/sonoff-backup/flash.bin here", str(refused.exception))
            self.assertEqual((copy / "sonoff-backup/flash.bin").read_bytes(), b"stock")

    def test_a_real_devices_backup_whose_original_differs_stops_the_removal_and_nothing_is_deleted(self):
        # The copy there may be the only good one.
        copy = self.copied()
        with self.assertRaises(SystemExit) as refused:
            self.removal({"devices/12-34-56-ab-cd-ef/sonoff-backup/flash.bin": b"stocK"})
        self.assertIn("12-34-56-ab-cd-ef/sonoff-backup/flash.bin here differs", str(refused.exception))
        self.assertEqual((copy / "sonoff-backup/flash.bin").read_bytes(), b"stock")

    def test_a_backup_in_no_devices_folder_stops_the_removal(self):
        self.copied()
        loose = self.home / remote_tree.tree("t") / "old/sonoff-backup/flash.bin"
        loose.parent.mkdir(parents=True)
        loose.write_bytes(b"stock")
        with self.assertRaisesRegex(SystemExit, "old/sonoff-backup: in no device's folder"):
            self.removal({"devices/12-34-56-ab-cd-ef/sonoff-backup/flash.bin": b"stock"})
        self.assertEqual(loose.read_bytes(), b"stock")

    def test_each_file_is_listed_with_its_sha256(self):
        copy = self.copied()
        self.assertEqual(self.there(remote_tree.BACKUPS, remote_tree.tree("t")).stdout,
                         f"{copy.relative_to(self.home)}/sonoff-backup\t{hashlib.sha256(b'stock').hexdigest()}"
                         "\tflash.bin\n")

    def backups(self, tree="t"):
        done = self.there(remote_tree.BACKUPS, remote_tree.tree(tree))
        self.assertEqual(done.returncode, 0, done.stderr)
        return sorted({line.split("\t")[0] for line in done.stdout.splitlines()})

    def test_only_a_real_devices_backup_is_listed(self):
        # An emulator's own folders, the saved starts' and the test devices
        # made from public dumps are emulated; so is a partial backup there.
        self.copied()
        captures = self.home / remote_tree.tree("t") / "captures"
        emulated = [captures / "emulation/state-81/work/captures/devices/12-34-56-e3-2d-01/sonoff-backup/flash.bin",
                    captures / "emulation/saved/start/captures/devices/12-34-56-e3-2d-01/partial-backup/a.bin",
                    captures / "emulation/beken/state-1/work/captures/devices/12-34-56-e3-2d-09/sonoff-backup/a.rbl",
                    captures / "devices/12-34-56-e3-2d-01/sonoff-backup/flash.bin"]
        real = captures / "devices/12-34-56-ab-cd-01/partial-backup/flash.bin"
        for path in (*emulated, real):
            path.parent.mkdir(parents=True)
            path.write_bytes(b"a backup")
        (captures / "devices/12-34-56-e3-2d-01/device.json").write_text(
            '{\n  "mac": "12:34:56:e3:2d:01",\n  "test_copy_of": "https://example.com/dump.bin"\n}\n', encoding="utf-8")
        (real.parents[1] / "device.json").write_text('{"mac": "12:34:56:ab:cd:01", "test_copy_of": ""}',
                                                     encoding="utf-8")
        self.assertEqual(sorted(self.backups()), sorted([
            str(real.parent.relative_to(self.home)),
            "autoflash-trees/t/captures/devices/12-34-56-ab-cd-ef/sonoff-backup"]))

    def test_a_device_with_no_record_is_real_and_an_empty_backup_folder_is_nothing(self):
        copy = self.copied()  # a real device's: device.json says no test copy
        self.assertEqual(self.backups(), [str(copy.relative_to(self.home) / "sonoff-backup")])
        (copy / "sonoff-backup/flash.bin").unlink()
        self.assertEqual(self.backups(), [])
        self.assertEqual(self.backups("none"), [], "no tree")

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root deletes what it cannot write")
    def test_a_tree_not_wholly_deleted_says_so(self):
        copy = self.copied()
        stuck = copy / "stuck"
        stuck.mkdir()
        (stuck / "file").write_text("x", encoding="utf-8")
        stuck.chmod(0o500)
        self.addCleanup(stuck.chmod, 0o700)
        done = self.there(remote_tree.REMOVE, remote_tree.tree("t"))
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("stuck/file", done.stderr)

    def started(self, command):
        """A command started as `run` does: its log, and its session's (and process group's) id. What is
        left of the session is killed at the end, by its exact number."""
        done = self.there(remote_tree.START, remote_tree.tree("t"), command)
        log = Path(done.stdout.strip())
        pid = int(Path(f"{log}.pid").read_text(encoding="utf-8"))
        self.addCleanup(subprocess.run, ["pkill", "-KILL", "-s", str(pid)], check=False)
        return log, pid

    @NEEDS_GROUPS
    def test_a_machine_without_setsid_pgrep_or_pkill_refuses_to_start_a_command_and_says_why(self):
        self.copied()
        needed = ("setsid", "pgrep", "pkill")
        for missing in needed:
            with self.subTest(missing=missing):
                bin_dir = Path(tempfile.mkdtemp(prefix=f"no{missing}-"))
                self.addCleanup(shutil.rmtree, bin_dir)
                for tool in ("sh", "mkdir", "date", "printf", "seq", "sleep", "cat", "sed", "cut", "nohup", *needed):
                    if tool != missing:
                        (bin_dir / tool).symlink_to(shutil.which(tool))
                done = subprocess.run(["sh", "-c", remote_tree.START, "-", remote_tree.tree("t"), "true"],
                                      cwd=self.home, capture_output=True, text=True, check=False,
                                      env={"HOME": str(self.home), "PATH": str(bin_dir)})
                self.assertEqual(done.returncode, 1)
                self.assertIn(f"{missing} is not installed", done.stderr)
                self.assertEqual(done.stdout, "")
                self.assertFalse((self.home / f"{remote_tree.tree('t')}.runs").exists(),
                                 "nothing was started or logged")

    @NEEDS_GROUPS
    def test_a_tree_still_running_is_not_removed_but_one_whose_command_ended_is(self):
        self.copied()
        log, pid = self.started("sleep 300")
        done = self.there(remote_tree.REMOVE, remote_tree.tree("t"))
        self.assertNotEqual(done.returncode, 0)
        self.assertTrue((self.home / "autoflash-trees/t/captures/devices/12-34-56-ab-cd-ef/device.json").exists())
        os.killpg(pid, signal.SIGKILL)
        self.until(lambda: not self.group_alive(pid))
        done = self.there(remote_tree.REMOVE, remote_tree.tree("t"))
        self.assertEqual(done.returncode, 0, done.stderr)

    @NEEDS_GROUPS
    def test_two_runs_started_together_keep_their_own_log_and_exit(self):
        self.copied()
        started = [subprocess.Popen(["sh", "-c", remote_tree.START, "-", remote_tree.tree("t"), command],
                                    cwd=self.home, stdout=subprocess.PIPE, text=True,
                                    env={**os.environ, "HOME": str(self.home)})
                   for command in ("echo one; (exit 3)", "echo two")]
        logs = [Path(run.communicate(timeout=30)[0].strip()) for run in started]
        self.assertEqual(len(set(logs)), 2, "two runs in the same second, one log")
        for log, said, code in zip(logs, ("one", "two"), ("3", "0")):
            exit_file = Path(f"{log}.exit")
            for _ in range(300):
                if exit_file.exists() and exit_file.read_text(encoding="utf-8").strip():
                    break
                time.sleep(0.1)
            self.assertEqual(log.read_text(encoding="utf-8").strip(), said)
            self.assertEqual(exit_file.read_text(encoding="utf-8").strip(), code)

    @NEEDS_GROUPS
    def test_a_run_is_a_group_of_its_own_and_stop_ends_the_whole_of_it(self):
        # Seen: the pid kept was the shell's that started the command, so a TERM
        # to it left the batch (its child) running.
        self.copied()
        child = self.home / "child.pid"
        log, pid = self.started(f"sleep 300 & echo $! > {child}; wait")
        self.until(lambda: child.exists() and child.read_text(encoding="utf-8").strip())
        sleeper = int(child.read_text(encoding="utf-8"))
        self.assertEqual(os.getpgid(pid), pid, "the recorded pid is its group's")
        self.assertEqual(os.getpgid(sleeper), pid)
        done = self.there(remote_tree.STOP, remote_tree.tree("t"), "10")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("stopping", done.stdout)
        self.until(lambda: not self.group_alive(pid))
        self.assertFalse(self.group_alive(pid), "the command's child is left running")
        # The exit it never wrote is written: a run waiting for it returns, and its pid is no live one.
        self.assertEqual(Path(f"{log}.exit").read_text(encoding="utf-8").strip(), "143")

    @NEEDS_GROUPS
    @unittest.skipUnless(shutil.which("flock") and shutil.which("tar"), "needs flock and tar")
    def test_a_trees_stub_ca_is_replaced_only_where_nothing_runs_there_and_under_make_cas_lock(self):
        """Its emulators started after would trust another CA than its starts (share_ca); an emulator's
        make_ca.py makes its leaf from the pair under the folder's .lock, which the unpack waits for."""
        self.copied()
        folder = self.home / remote_tree.tree("t") / "ca"
        folder.mkdir()
        for name in ("ca.crt", "ca.key"):
            (folder / name).write_text(f"old {name}", encoding="utf-8")
            (self.home / name).write_text(f"new {name}", encoding="utf-8")
        packed = subprocess.run(["tar", "-cf", "-", "ca.crt", "ca.key"], cwd=self.home, capture_output=True,
                                check=True).stdout

        def unpack(replacing="1"):
            return subprocess.Popen(["sh", "-c", remote_tree.CA_UNPACK, "-", remote_tree.tree("t"), "ca", replacing],
                                    cwd=self.home, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, env={**os.environ, "HOME": str(self.home)})

        def pair():
            return sorted(path.read_text(encoding="utf-8") for path in folder.iterdir() if path.name != ".lock")
        log, _ = self.started("sleep 300")
        out, err = unpack().communicate(packed, timeout=30)
        self.assertEqual(out.decode().strip(), str(log), err)
        self.assertEqual(pair(), ["old ca.crt", "old ca.key"])
        self.assertEqual(self.there(remote_tree.STOP, remote_tree.tree("t"), "5").returncode, 0)
        with open(folder / ".lock", "w", encoding="utf-8") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            waiting = unpack()
            self.addCleanup(waiting.kill)
            time.sleep(0.5)
            self.assertIsNone(waiting.poll(), "waits for make_ca.py's lock")
            self.assertEqual(pair(), ["old ca.crt", "old ca.key"])
            log, _ = self.started("sleep 300")   # as it waits: seen once it has the lock
        out, err = waiting.communicate(packed, timeout=30)
        self.assertEqual((waiting.returncode, out.decode().strip()), (remote_tree.CA_IN_USE, str(log)), err)
        self.assertEqual(pair(), ["old ca.crt", "old ca.key"])
        self.assertEqual(self.there(remote_tree.STOP, remote_tree.tree("t"), "5").returncode, 0)
        waiting = unpack()
        _, err = waiting.communicate(packed, timeout=30)
        self.assertEqual(waiting.returncode, 0, err)
        self.assertEqual(pair(), ["new ca.crt", "new ca.key"], "nothing left beside them")

    @NEEDS_GROUPS
    @unittest.skipUnless(shutil.which("flock"), "needs flock")
    def test_a_stub_ca_locked_for_longer_than_its_wait_is_left_and_said(self):
        self.copied()
        folder = self.home / remote_tree.tree("t") / "ca"
        folder.mkdir()
        self.assertLess(remote_tree.CA_LOCK_WAIT, remote_tree.STEP_LIMIT)
        script = remote_tree.CA_UNPACK.replace(f"flock -w {remote_tree.CA_LOCK_WAIT} ", "flock -w 1 ")
        with open(folder / ".lock", "w", encoding="utf-8") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            done = subprocess.run(["sh", "-c", script, "-", remote_tree.tree("t"), "ca", "0"], cwd=self.home,
                                  input=b"", capture_output=True, timeout=30,
                                  env={**os.environ, "HOME": str(self.home)})
        self.assertEqual(done.returncode, 1)
        self.assertIn("is held", done.stderr.decode())
        self.assertEqual([path.name for path in folder.iterdir()], [".lock"])

    @NEEDS_GROUPS
    def test_stop_given_a_log_ends_that_command_alone(self):
        """A spread stops a machine's prep it gave up on by its own pid, not every command of the tree."""
        self.copied()
        mine, mine_pid = self.started("sleep 300")
        other, other_pid = self.started("sleep 300")
        self.addCleanup(lambda: self.there(remote_tree.STOP, remote_tree.tree("t"), "1"))
        done = self.there(remote_tree.STOP, remote_tree.tree("t"), "5", mine)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.until(lambda: not self.group_alive(mine_pid))
        self.assertFalse(self.group_alive(mine_pid))
        self.assertTrue(self.group_alive(other_pid), "another command of the tree is left running")
        self.assertEqual(Path(f"{mine}.exit").read_text(encoding="utf-8").strip(), "143")
        self.assertFalse(Path(f"{other}.exit").exists())

    @NEEDS_GROUPS
    def test_stop_kills_a_command_that_ignores_term_and_touches_nothing_else(self):
        self.copied()
        bystander = subprocess.Popen(["sleep", "300"])
        self.addCleanup(bystander.kill)
        ready = self.home / "ready"
        log, pid = self.started(f"trap '' TERM; touch {ready}; while :; do sleep 1; done")
        self.until(ready.exists)   # its trap is set
        done = self.there(remote_tree.STOP, remote_tree.tree("t"), "1")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertFalse(self.group_alive(pid))
        self.assertEqual(Path(f"{log}.exit").read_text(encoding="utf-8").strip(), "137")
        self.assertIsNone(bystander.poll())

    @NEEDS_GROUPS
    def test_stop_with_nothing_running_says_nothing_and_ends_well(self):
        self.copied()
        self.assertEqual(self.there(remote_tree.STOP, remote_tree.tree("t"), "1").returncode, 0)  # no runs folder
        log, pid = self.started("true")
        self.until(lambda: Path(f"{log}.exit").exists() and Path(f"{log}.exit").stat().st_size)
        done = self.there(remote_tree.STOP, remote_tree.tree("t"), "1")
        self.assertEqual((done.returncode, done.stdout), (0, ""))

    @NEEDS_GROUPS
    def test_a_pid_left_by_a_command_that_is_gone_is_never_signalled_though_a_group_has_it_now(self):
        # After a reboot, or as pids come round, the pid may be a live group's again:
        # recognised by the leader's start time, kept when the command started.
        self.copied()
        bystander = subprocess.Popen(["sleep", "300"], start_new_session=True)
        self.addCleanup(bystander.kill)
        runs = self.home / "autoflash-trees/t.runs"
        runs.mkdir(parents=True)
        (runs / "x.log.pid").write_text(f"{bystander.pid}\n", encoding="utf-8")
        (runs / "x.log.start").write_text("1\n", encoding="utf-8")   # not when that one started
        done = self.there(remote_tree.STOP, remote_tree.tree("t"), "1")
        self.assertEqual((done.returncode, done.stdout), (0, ""))
        self.assertIsNone(bystander.poll())

    def test_a_command_started_that_recorded_no_pid_is_not_removed_under(self):
        # START timed out waiting for its pid: what it left is not known, and the tree is not deleted under it.
        self.copied()
        runs = self.home / "autoflash-trees/t.runs"
        runs.mkdir(parents=True)
        (runs / "x.log.command").write_text("sleep 300\n", encoding="utf-8")
        done = self.there(remote_tree.REMOVE, remote_tree.tree("t"))
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("recorded no pid", done.stderr)
        self.assertIn("delete autoflash-trees/t.runs/x.log.command", done.stderr)
        self.assertTrue((self.home / "autoflash-trees/t/captures/devices/12-34-56-ab-cd-ef/device.json").exists())

    @NEEDS_GROUPS
    def test_a_live_leader_with_no_start_time_kept_counts_as_running_so_remove_never_goes_under_it(self):
        self.copied()
        log, pid = self.started("sleep 300")
        Path(f"{log}.start").unlink()
        done = self.there(remote_tree.REMOVE, remote_tree.tree("t"))
        self.assertNotEqual(done.returncode, 0)
        self.assertTrue((self.home / "autoflash-trees/t/captures/devices/12-34-56-ab-cd-ef/device.json").exists())

    @NEEDS_GROUPS
    def test_run_waits_for_the_group_and_returns_the_exit_stop_wrote_where_the_shell_is_gone(self):
        # Seen: `run` waited on the shell that started the batch and read no exit, answering 255
        # as the batch was still stopping.
        self.copied()
        log, pid = self.started("sleep 300")
        waiter = self.waiting_on(log)
        self.assertIsNone(waiter.poll(), "still waiting while the group runs")
        stopped = self.there(remote_tree.STOP, remote_tree.tree("t"), "5")
        self.assertEqual(stopped.returncode, 0, stopped.stderr)
        self.assertEqual(waiter.wait(30), 0)
        self.assertEqual(Path(f"{log}.exit").read_text(encoding="utf-8").strip(), "143")

    @NEEDS_GROUPS
    def test_run_shows_the_whole_of_what_a_command_wrote_just_before_it_ended(self):
        # The end of a large output was cut off where the follower was killed a second after the exit.
        self.copied()
        log, pid = self.started("echo first; sleep 1; head -c 3000000 /dev/zero | tr '\\0' x; echo last")
        done = self.there(remote_tree.WAIT, str(log))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.until(lambda: Path(f"{log}.exit").exists())
        self.assertEqual(done.stdout, log.read_text(encoding="utf-8"))
        self.assertTrue(done.stdout.startswith("first\nxxx"))
        self.assertTrue(done.stdout.endswith("xxxlast\n"))
        self.assertGreater(len(done.stdout), 3000000)

    @NEEDS_GROUPS
    def test_a_wait_made_again_shows_the_log_from_where_the_last_one_ended(self):
        self.copied()
        log, pid = self.started("echo first; echo second")
        self.until(lambda: Path(f"{log}.exit").exists())
        done = self.there(remote_tree.WAIT, str(log), "6")
        self.assertEqual((done.returncode, done.stdout), (0, "second\n"))

    @NEEDS_GROUPS
    def test_what_a_command_leaves_running_after_it_ended_is_stopped_with_it(self):
        # Its exit is written, and a member of its group lives on: the group is the command's still.
        self.copied()
        child = self.home / "child.pid"
        log, pid = self.started(f"(sleep 300 & echo $! > {child}); true")
        self.until(lambda: Path(f"{log}.exit").exists() and Path(f"{log}.exit").stat().st_size)
        self.until(lambda: child.exists() and child.read_text(encoding="utf-8").strip())
        self.assertTrue(self.group_alive(pid))
        self.assertEqual(self.there(remote_tree.STOP, remote_tree.tree("t"), "5").returncode, 0)
        self.until(lambda: not self.group_alive(pid))
        self.assertFalse(self.group_alive(pid))
        self.assertEqual(Path(f"{log}.exit").read_text(encoding="utf-8").strip(), "0", "its own exit stands")

    @NEEDS_GROUPS
    def test_stop_ends_a_batch_and_the_runs_it_started_as_process_groups_of_their_own(self):
        # A run is outside the batch's group (batch_workers.Workers.run_group): the batch, told TERM, stops it.
        self.copied()
        child = self.home / "child.pid"
        batch = self.home / "batch.py"
        batch.write_text("import sys\n"
                         f"sys.path.insert(0, {str(Path(__file__).resolve().parents[2])!r})\n"
                         "from tools.repo import batch_workers\n"
                         "workers = batch_workers.Workers()\n"
                         "workers.stop_on_signals(lambda name: True, 0)\n"
                         f"workers.run_group(['sh', '-c', '(sleep 417 & echo $! > {child}); exec sleep 418'], 60)\n",
                         encoding="utf-8")
        log, pid = self.started(f"{shlex.quote(sys.executable)} {batch}")
        self.assertTrue(self.until(lambda: child.exists() and child.read_text(encoding="utf-8").strip()))
        sleeper = int(child.read_text(encoding="utf-8"))
        self.addCleanup(lambda: os.kill(sleeper, signal.SIGKILL) if alive(sleeper) else None)
        self.assertNotEqual(os.getpgid(sleeper), pid, "the run is a group of its own")
        done = self.there(remote_tree.STOP, remote_tree.tree("t"), "20")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(self.until(lambda: not alive(sleeper)), "the batch's run is left running")
        self.assertEqual(Path(f"{log}.exit").read_text(encoding="utf-8").strip(), "143")

    def batch_killed(self):
        """A batch started as `run` does, whose run (a group of its own, with a double-forked child) is
        under way, killed (SIGKILL) before it could stop that group: its log, its session's id, and the
        pids of the run's two processes, both still running."""
        self.copied()
        pids = self.home / "pids"
        batch = self.home / "batch.py"
        batch.write_text("import os, sys\n"
                         f"sys.path.insert(0, {str(Path(__file__).resolve().parents[2])!r})\n"
                         "from tools.repo import batch_workers\n"
                         "workers = batch_workers.Workers()\n"
                         "workers.stop_on_signals(lambda name: True, 0)\n"
                         f"workers.run_group(['sh', '-c', '(sleep 417 & echo $! >> {pids}); "
                         f"echo $$ >> {pids}; echo ' + str(os.getpid()) + ' >> {pids}; exec sleep 418'], 60)\n",
                         encoding="utf-8")
        log, session = self.started(f"{shlex.quote(sys.executable)} {batch}")
        self.assertTrue(self.until(lambda: pids.exists() and len(pids.read_text(encoding="utf-8").split()) == 3))
        child, run, batch_pid = map(int, pids.read_text(encoding="utf-8").split())
        os.kill(batch_pid, signal.SIGKILL)
        self.assertTrue(self.until(lambda: Path(f"{log}.exit").exists() and Path(f"{log}.exit").stat().st_size),
                        "the batch's shell did not end")
        self.assertTrue(alive(child) and alive(run))
        self.assertEqual((os.getsid(run), os.getsid(child)), (session, session))
        return log, session, (child, run)

    @NEEDS_GROUPS
    def test_stop_ends_the_runs_a_batch_killed_left_and_says_so(self):
        # The batch could not stop its runs' groups (killed, say, by the kernel for memory): stop's KILL
        # to the whole session ends them, where a KILL to the batch's group alone missed them.
        log, session, run = self.batch_killed()
        done = self.there(remote_tree.STOP, remote_tree.tree("t"), "1")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn(f"stopping {log} (group {session})", done.stdout)
        self.assertTrue(self.until(lambda: not any(map(alive, run))), "the run is left running")
        self.assertEqual(Path(f"{log}.exit").read_text(encoding="utf-8").strip(), "137", "the batch's own exit")

    @NEEDS_GROUPS
    def test_run_waits_while_a_run_a_batch_killed_left_goes_on(self):
        log, session, run = self.batch_killed()
        waiter = self.waiting_on(log)
        time.sleep(2)   # past a turn or two of its loop
        self.assertIsNone(waiter.poll(), "the wait returned while the run went on")
        self.there(remote_tree.STOP, remote_tree.tree("t"), "1")
        self.assertEqual(waiter.wait(30), 0)

    @NEEDS_GROUPS
    def test_stop_ends_all_the_groups_in_one_wait_not_one_after_another(self):
        # Each ignores TERM and notes when it came: one wait for all means the three
        # TERMs come together, where one group after another would space them a wait apart.
        self.copied()
        marks = [self.home / f"termed{i}" for i in range(3)]
        ready = [self.home / f"ready{i}" for i in range(3)]
        groups = [self.started(f"trap 'date +%s%N > {mark}' TERM; touch {up}; while :; do sleep 1; done")[1]
                  for mark, up in zip(marks, ready)]
        for up in ready:
            self.until(up.exists)
        wait = 4
        done = self.there(remote_tree.STOP, remote_tree.tree("t"), str(wait))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertFalse(any(self.group_alive(pid) for pid in groups))
        stamps = [int(mark.read_text(encoding="utf-8")) / 1e9 for mark in marks]
        self.assertLess(max(stamps) - min(stamps), wait / 2)

    @NEEDS_GROUPS
    def test_stop_fails_and_says_which_group_it_could_not_end(self):
        self.copied()
        log, pid = self.started("sleep 300")
        # Signals that end nothing (a process stuck in the kernel, as it cannot be made here).
        done = self.there("kill() { return 0; }\npkill() { return 0; }\n" + remote_tree.STOP, remote_tree.tree("t"), "1")
        self.assertEqual(done.returncode, 1)
        self.assertIn(f"session {pid} is still running", done.stderr)
        # Its exit is written all the same, and a run waiting for it is let go (a group that
        # survives KILL would else keep it waiting for ever).
        self.assertEqual(Path(f"{log}.exit").read_text(encoding="utf-8").strip(), "137")
        self.assertTrue(Path(f"{log}.survivor").exists())

    @NEEDS_GROUPS
    def test_a_pgrep_that_fails_is_said_and_never_taken_for_a_command_not_running(self):
        # Taken for one: STOP would write its exit and leave it running, WAIT return as it ran, REMOVE delete under it.
        self.copied()
        log, pid = self.started("sleep 300")
        failing = "pgrep() { return 3; }\n"
        for name, script, args in (("STOP", remote_tree.STOP, (remote_tree.tree("t"), "1")),
                                   ("WAIT", remote_tree.WAIT, (str(log),)),
                                   ("REMOVE", remote_tree.REMOVE, (remote_tree.tree("t"),))):
            with self.subTest(script=name):
                done = self.there(failing + script, *args)
                self.assertEqual(done.returncode, 2, done.stderr)
                self.assertIn(f"pgrep failed: whether session {pid} runs is not known", done.stderr)
                self.assertTrue(self.group_alive(pid))
                self.assertFalse(Path(f"{log}.exit").exists())
                self.assertTrue((self.home / remote_tree.tree("t")).exists())

    @NEEDS_GROUPS
    def test_run_stops_waiting_for_a_group_that_survived_stops_kill(self):
        self.copied()
        log, pid = self.started("sleep 300")
        waiter = self.waiting_on(log)
        self.assertIsNone(waiter.poll())
        self.there("kill() { return 0; }\npkill() { return 0; }\n" + remote_tree.STOP, remote_tree.tree("t"), "1")
        try:
            returncode = waiter.wait(30)
        except subprocess.TimeoutExpired:
            self.fail("the group is still there, and the wait is not")
        self.assertEqual(returncode, 0)
        self.assertIn("survived", waiter.stderr.read())

    @staticmethod
    def until(condition, seconds=10):
        """Whether `condition` came true within `seconds`, tried every 0.1."""
        for _ in range(int(seconds * 10)):
            if condition():
                return True
            time.sleep(0.1)
        return bool(condition())

    def waiting_on(self, log):
        """The WAIT script on `log` started, and seen at its loop's pause (it
        found the group running); its Popen, which the test ends."""
        proc = subprocess.Popen(["sh", "-c", remote_tree.WAIT, "-", str(log)], cwd=self.home, text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                env={**os.environ, "HOME": str(self.home)})
        self.addCleanup(proc.stderr.close)
        self.addCleanup(proc.stdout.close)
        self.addCleanup(lambda: proc.poll() is None and proc.kill())
        self.assertTrue(self.until(lambda: self.is_waiting(proc), 60), "the wait never got to its first turn")
        return proc

    @staticmethod
    def is_waiting(proc):
        """Whether a `sleep` is a child of `proc`, the WAIT script's shell: it
        is at its loop's pause. Read from /proc, with no argv of anyone's to parse."""
        for stat in Path("/proc").glob("[0-9]*/stat"):
            try:
                text = stat.read_text(encoding="utf-8", errors="replace")
            except OSError:   # the process ended meanwhile
                continue
            # "pid (comm) state ppid ...": comm may hold spaces and brackets, so from its last ")".
            comm = text[text.index("(") + 1:text.rindex(")")]
            if comm == "sleep" and int(text[text.rindex(")") + 2:].split()[1]) == proc.pid:
                return True
        return False

    @staticmethod
    def group_alive(pid):
        try:
            os.killpg(pid, 0)
        except ProcessLookupError:
            return False
        return True


@unittest.skipUnless(shutil.which("rsync"), "needs rsync")
class FetchTests(unittest.TestCase):
    """What a fetch brings back of a tree's captures/emulation/ (FETCHED)."""

    KEPT = ("suite/results.jsonl", "suite/logs/a_K1_crash-1/run-1.log", "suite/logs/a_K1_crash-1/run-1.raw",
            "beken/suite/results.jsonl", "beken/suite/logs/b/serial.log", "device-check/sonoff-s60/1-tasmota.log",
            "attended/20261120-120000/s/api/api.sqlite", "state-81/logs/uart.log", "state-81/stub-reported.json",
            "state-81/work/captures/devices/12-34-56-ab-cd-ef/runs/20261120-120000/run.log",
            "state-81/work/captures/devices/12-34-56-ab-cd-ef/runs/20261120-120000/events.jsonl",
            "state-81/work/captures/unattended/20261120-120000/screen.txt", "beken/state-2/serial.log",
            "beken/state-2/work/captures/devices/12-34-56-ab-cd-ef/runs/20261120-120000/outcomes.jsonl")
    LEFT = ("state-81/flash.bin", "state-81/work/tools/autoflash/__init__.py",
            "state-81/work/captures/devices/12-34-56-ab-cd-ef/sonoff-backup/flash.bin",
            "state-81/work/captures/safeboot-recovery-migration/tasmota32c3.bin",
            "state-81/work/captures/esphome-build/x/firmware.elf", "beken/state-2/flash.bin",
            "beken/state-2/leaf.key", "beken/state-2/offered.fota", "beken/state-2/work/README.md",
            "saved/stub-suite-tasmota/flash.bin", "saved/stub-suite-tasmota/notes.txt", "legacy/v1/README.md",
            "public-dumps/Sonoff-Powr316D.bin", "beken/saved/esphome/serial.log", "beken/firmwares/x.txt",
            "beken/rebuilt/s.bin", "stub-cloud/ca.crt", "cache/x.json", "kept/other/suite/results.jsonl",
            "suite/logs/r-api/readouts__2026-11-17__6f8f.tar")

    def test_what_is_worth_keeping_comes_back_and_what_is_made_again_does_not(self):
        top = tempfile.TemporaryDirectory()
        self.addCleanup(top.cleanup)
        source, copy = Path(top.name, "emulation"), Path(top.name, "kept")
        for name in (*self.KEPT, *self.LEFT):
            (source / name).parent.mkdir(parents=True, exist_ok=True)
            (source / name).write_text(name, encoding="utf-8")
        subprocess.run(["rsync", "-a", "--prune-empty-dirs", *remote_tree.FETCHED, f"{source}/", f"{copy}/"],
                       check=True)
        self.assertEqual(sorted(str(p.relative_to(copy)) for p in copy.rglob("*") if p.is_file()), sorted(self.KEPT))

    def fetch_from(self, files):
        """fetch, of tree t holding `files` in a home of the test's own, the
        other machine's ssh a script that runs rsync's other end there."""
        top = tempfile.TemporaryDirectory()
        self.addCleanup(top.cleanup)
        home, captures = Path(top.name, "home"), Path(top.name, "captures")
        home.mkdir()
        for name in files:
            (home / name).parent.mkdir(parents=True, exist_ok=True)
            (home / name).write_text(name, encoding="utf-8")
        ssh = Path(top.name, "ssh")
        ssh.write_text(f'#!/bin/sh\nshift\ncd "{home}" && exec sh -c "$*"\n', encoding="utf-8")
        ssh.chmod(0o755)

        class There(remote_tree.Remote):
            def text(self, script, *args):
                return subprocess.run(["sh", "-c", script, "-", *args], cwd=home, capture_output=True, text=True,
                                      timeout=30, check=True).stdout

        remote = There("host", None)
        remote.rsh = str(ssh)
        with mock.patch.object(remote_tree, "captures", return_value=captures), mock.patch("builtins.print"):
            folder = remote_tree.fetch(remote, "t")
        return folder, captures / "emulation" / remote_tree.scenario_times.KEPT

    def test_a_fetch_brings_back_the_results_and_the_commands_output(self):
        folder, kept = self.fetch_from(["autoflash-trees/t/captures/emulation/suite/results.jsonl",
                                        "autoflash-trees/t/captures/emulation/state-81/flash.bin",
                                        "autoflash-trees/t.runs/1.log"])
        self.assertEqual(folder, kept / "host-t")
        self.assertEqual(sorted(str(p.relative_to(folder)) for p in folder.rglob("*") if p.is_file()),
                         ["runs/1.log", "suite/results.jsonl"])

    @unittest.skipUnless(shutil.which("git"), "needs git")
    def test_a_fetch_from_a_worktree_keeps_it_in_the_main_checkouts_captures(self):
        # The worktree's own captures/ went with it, and what was fetched too.
        top = tempfile.TemporaryDirectory()
        self.addCleanup(top.cleanup)
        main, linked = Path(top.name, "main"), Path(top.name, "linked")
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
        subprocess.run([*git, "init", "-q", str(main)], check=True)
        subprocess.run([*git, "-C", str(main), "commit", "-q", "--allow-empty", "-m", "one"], check=True)
        subprocess.run([*git, "-C", str(main), "worktree", "add", "-q", "--detach", str(linked)], check=True)
        env = {name: value for name, value in os.environ.items() if name != "AUTOFLASH_CAPTURES"}
        for root in (main, linked):
            with self.subTest(root=root.name), mock.patch.object(remote_tree, "ROOT", root), \
                    mock.patch.dict(os.environ, env, clear=True):
                self.assertEqual(remote_tree.captures(), main.resolve() / "captures")
        with mock.patch.dict(os.environ, {"AUTOFLASH_CAPTURES": str(top.name)}):
            self.assertEqual(remote_tree.captures(), remote_tree.records.CAPTURES)

    def test_a_fetch_with_nothing_worth_keeping_leaves_no_folder(self):
        folder, kept = self.fetch_from(["autoflash-trees/t/captures/emulation/state-81/flash.bin"])
        self.assertIsNone(folder)
        self.assertEqual(list(kept.iterdir()), [])
        self.assertIsNone(self.fetch_from([])[0], "no tree")


class RemoveTests(unittest.TestCase):
    """remove: fetched first, then deleted, what was fetched set apart."""

    def setUp(self):
        captures = tempfile.TemporaryDirectory()
        self.addCleanup(captures.cleanup)
        patch = mock.patch.object(remote_tree, "captures", return_value=Path(captures.name))
        patch.start()
        self.addCleanup(patch.stop)
        self.steps = []
        steps = self.steps
        steps_real = self.real = [""]   # what BACKUPS answers: no real device's backup

        class There(remote_tree.Remote):
            def text(self, script, *args, doing="", timeout=None):
                if script == "hostname":
                    return "another-machine"
                if script == remote_tree.BACKUPS:
                    return steps_real[0]
                steps.append("remove" if script == remote_tree.REMOVE else script)
                return "removed"

        self.remote = There("host", None)

    def fetched(self, remote, name):
        self.steps.append("fetch")
        folder = remote_tree.kept(remote.host, name)
        folder.mkdir(parents=True)
        (folder / "results.jsonl").write_text("{}", encoding="utf-8")
        return folder

    def test_a_tree_is_fetched_before_it_is_removed(self):
        # Nothing made anyone fetch first, and trees were removed with their
        # logs never fetched.
        with mock.patch.object(remote_tree, "fetch", side_effect=self.fetched), mock.patch("builtins.print"):
            remote_tree.remove(self.remote, "t", fetch_first=True)
        self.assertEqual(self.steps, ["fetch", "remove"])
        self.assertFalse(remote_tree.kept("host", "t").exists())
        sealed = list(remote_tree.kept("host", "t").parent.glob("host-t-*/results.jsonl"))
        self.assertEqual(len(sealed), 1, "what was fetched is kept apart from a later tree of the same name")

    def test_a_real_devices_backup_with_no_original_here_stops_the_removal_with_nothing_fetched_or_deleted(self):
        self.real[0] = "autoflash-trees/t/captures/devices/12-34-56-ab-cd-01/sonoff-backup\tabc\tflash.bin\n"
        with mock.patch.object(remote_tree, "fetch", side_effect=self.fetched), mock.patch("builtins.print"), \
                self.assertRaises(SystemExit) as refused:
            remote_tree.remove(self.remote, "t", fetch_first=True)
        self.assertIn("12-34-56-ab-cd-01/sonoff-backup", str(refused.exception))
        self.assertEqual(self.steps, [], "not fetched, not deleted")

    def test_no_backup_is_copied_home_when_the_tree_goes(self):
        with mock.patch.object(remote_tree, "fetch"), mock.patch("builtins.print"), \
                mock.patch.object(subprocess, "run") as ran:
            remote_tree.remove(self.remote, "t", fetch_first=True)
        ran.assert_not_called()
        self.assertEqual(self.steps, ["remove"])
        self.assertEqual(list(remote_tree.kept("host", "t").parent.glob("*-backups-*")), [])

    def test_a_fetch_that_fails_leaves_the_tree(self):
        with mock.patch.object(remote_tree, "fetch", side_effect=SystemExit("rsync failed")), \
                self.assertRaises(SystemExit):
            remote_tree.remove(self.remote, "t", fetch_first=True)
        self.assertEqual(self.steps, [])

    def test_no_fetch_removes_without(self):
        with mock.patch.object(remote_tree, "remove") as remove:
            remote_tree.main(["host", "remove", "t", "--no-fetch"])
        self.assertFalse(remove.call_args.args[2])
        with mock.patch.object(remote_tree, "fetch") as fetch, mock.patch("builtins.print"):
            remote_tree.remove(self.remote, "t", fetch_first=False)
        fetch.assert_not_called()
        self.assertEqual(self.steps, ["remove"])


class ThisMachineTests(unittest.TestCase):
    """Nothing is ever deleted on the machine the work is done from."""

    def test_this_machine_is_refused_as_a_host(self):
        for host in ("localhost", "user@localhost", "127.0.0.1", "::1", "[::1]", socket.gethostname(),
                     f"me@{socket.gethostname()}"):
            with self.subTest(host=host), self.assertRaises(SystemExit) as refused:
                remote_tree.Remote(host, None)
            self.assertIn("this machine", str(refused.exception))
        self.assertEqual(remote_tree.Remote("s60vm", None).host, "s60vm")

    def test_a_host_that_answers_as_this_machine_is_not_removed_from(self):
        # An ssh alias for this machine has no name that says so.
        calls = []

        class Alias(remote_tree.Remote):
            def text(self, script, *args, doing="", timeout=None):
                calls.append(script)
                return socket.gethostname() + "\n"

        with self.assertRaises(SystemExit) as refused:
            remote_tree.remove(Alias("some-alias", None), "t", fetch_first=True)
        self.assertIn("this machine", str(refused.exception))
        self.assertEqual(calls, ["hostname"], "nothing was fetched, copied or deleted")


class UsageTests(unittest.TestCase):
    def test_each_option_the_usage_names_is_one_its_command_takes(self):
        import re
        lines = re.findall(r"(?m)^\s+tools/repo/remote_tree\.py HOST (\w+) (.*)$", remote_tree.__doc__)
        self.assertEqual(len(lines), 8)
        for command, rest in lines:
            out = io.StringIO()
            with self.subTest(command=command), contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
                remote_tree.main(["host", command, "--help"])
            for option in re.findall(r"--[a-z][a-z-]*", rest):
                self.assertIn(option, out.getvalue(), f"{command} {option}")


if __name__ == "__main__":
    unittest.main()
