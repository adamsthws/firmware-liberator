"""The emulators' shared shell: their copy of the checkout, waiting for room,
the API's own code beside them, and the device's home network."""

import os
import re
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "tools" / "repo" / "emulator-room.sh"


def bash(command, env=None, timeout=60):
    # As the emulators run it: set -euo pipefail.
    return subprocess.run(["bash", "-c", f"set -euo pipefail; . {SCRIPT}; {command}"], capture_output=True, text=True,
                          timeout=timeout, env={**os.environ, **(env or {})})


@unittest.skipIf(shutil.which("bash") is None or shutil.which("python3") is None, "no bash or python3")
class RunScriptHelperTests(unittest.TestCase):
    """What emu.sh, beken-emu.sh and esp8266-emu.sh share of their own."""

    def test_a_path_under_the_checkout_is_told_as_the_container_sees_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.realpath(tmp)
            done = bash(f"ROOT={root}; in_checkout {root}/captures/x.bin")
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "/work/captures/x.bin"), done.stderr)

    def test_one_outside_it_is_refused(self):
        done = bash("ROOT=/checkout; in_checkout /nowhere/x.bin")
        self.assertEqual(done.returncode, 2)
        self.assertIn("not under this checkout", done.stderr)

    def test_a_path_beside_the_checkout_or_a_link_out_of_it_is_outside_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(os.path.realpath(tmp), "checkout")
            (root / "captures").mkdir(parents=True)
            beside = root.parent / "checkout-evil"
            beside.mkdir()
            (beside / "x.bin").write_text("x\n", encoding="utf-8")
            (root / "captures" / "out").symlink_to(beside)
            for path in (beside / "x.bin", root / "captures" / "out" / "x.bin", root / ".." / "checkout-evil" / "x.bin"):
                with self.subTest(path=str(path.relative_to(root.parent))):
                    done = bash(f"ROOT={root}; in_checkout {path}")
                    self.assertEqual(done.returncode, 2, done.stdout)
                    self.assertIn("not under this checkout", done.stderr)
            # And the checkout itself, with nothing under it, is not a file in it.
            self.assertEqual(bash(f"ROOT={root}; in_checkout {root}").returncode, 2)

    def test_an_instance_is_one_to_ninety_nine(self):
        for number, ok in (("1", True), ("99", True), ("0", False), ("100", False), ("07", False), ("x", False)):
            with self.subTest(number=number):
                done = bash(f"instance_number {number}")
                self.assertEqual(done.returncode, 0 if ok else 2, done.stderr)

    def test_the_stubs_ca_is_made_by_the_python_that_has_cryptography(self):
        with tempfile.TemporaryDirectory() as tmp:
            py = Path(tmp, "py")
            py.write_text(f'#!/bin/sh\n[ "$1" = -c ] && exit 0\necho "$@" > {tmp}/called\n', encoding="utf-8")
            py.chmod(0o755)
            done = bash(f'ROOT=/checkout PY={py}; make_stub_ca /ca --rsa --router-ip 10.0.0.1')
            called = Path(tmp, "called").read_text(encoding="utf-8").strip()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(called, "-I /checkout/tools/ewelink/stub_cloud/make_ca.py --out-dir /ca --rsa --router-ip 10.0.0.1")

    def test_a_python_that_is_not_there_is_told_apart_from_one_without_cryptography(self):
        done = bash("ROOT=/checkout PY=/nowhere/bin/python; make_stub_ca /ca")
        self.assertEqual(done.returncode, 1)
        self.assertIn("/nowhere/bin/python: no Python there", done.stderr)
        self.assertNotIn("cryptography package", done.stderr)

    def test_the_stub_is_found_where_the_container_is_told_it_is(self):
        self.assertEqual(bash("echo $STUB_DIR").stdout.strip(), "tools/ewelink/stub_cloud")

    def test_without_cryptography_it_says_how_to_install_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            py = Path(tmp, "py")
            py.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
            py.chmod(0o755)
            done = bash(f"ROOT=/checkout PY={py}; make_stub_ca /ca")
        self.assertEqual(done.returncode, 1)
        self.assertIn("cryptography", done.stderr)

    def test_the_accounts_other_devices_are_copied_in_for_the_stub_or_none(self):
        # As emu.sh copies them for the Espressif emulator's stub; for both
        # bekensim emulators' devices (beken-emu.sh, esp8266-emu.sh device).
        with tempfile.TemporaryDirectory() as tmp:
            listed = Path(tmp, "mixed.json")
            listed.write_text("[1]", encoding="utf-8")
            Path(tmp, "stub-others.json").write_text("left by an earlier start", encoding="utf-8")
            for given, kept in ((str(listed), "[1]"), ("", None)):
                done = bash(f"stub_others {tmp}", env={"AUTOFLASH_EMU_STUB_OTHERS": given})
                self.assertEqual(done.returncode, 0, done.stderr)
                found = Path(tmp, "stub-others.json")
                self.assertEqual(found.read_text(encoding="utf-8") if found.exists() else None, kept)

    def test_the_pin_is_a_field_of_bekensims_upstream(self):
        done = bash(f"ROOT={ROOT}; bekensim_pin commit")
        self.assertRegex(done.stdout.strip(), r"^[0-9a-f]{40}$")

    def test_a_pin_field_is_its_value_and_empty_where_the_file_has_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            pin = Path(tmp, "UPSTREAM")
            pin.write_text("# commit not this\nrepo https://example.invalid/x.git\ncommit abc\n", encoding="utf-8")
            self.assertEqual(bash(f"pin_field {pin} repo").stdout, "https://example.invalid/x.git\n")
            self.assertEqual(bash(f"pin_field {pin} commit").stdout, "abc\n")
            self.assertEqual(bash(f"pin_field {pin} sha256").stdout, "")

    def test_usage_is_the_scripts_header_and_exits_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp, "run.sh")
            script.write_text("#!/bin/bash\n# Does a thing.\n#   run.sh go\nset -euo pipefail\necho no\n", encoding="utf-8")
            done = bash(f"usage {script}")
            self.assertEqual((done.returncode, done.stdout), (2, "Does a thing.\n  run.sh go\n"))


@unittest.skipIf(shutil.which("bash") is None or shutil.which("git") is None, "no bash or git")
class CopyCheckoutTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.src, self.dest = Path(temp.name, "src"), Path(temp.name, "dest")
        self.src.mkdir()
        git = ["git", "-C", str(self.src), "-c", "user.name=t", "-c", "user.email=t@example.com",
               "-c", "commit.gpgsign=false"]
        subprocess.run([*git[:3], "init", "--quiet"], check=True)
        (self.src / ".gitignore").write_text("captures/\n.env\n", encoding="utf-8")
        (self.src / "tools").mkdir()
        (self.src / "tools" / "run.py").write_text("tracked\n", encoding="utf-8")
        subprocess.run([*git, "add", "."], check=True)
        subprocess.run([*git, "commit", "--quiet", "-m", "x"], check=True)
        (self.src / "new.py").write_text("not yet added\n", encoding="utf-8")
        (self.src / ".env").write_text("SECRET=1\n", encoding="utf-8")
        (self.src / "captures").mkdir()
        (self.src / "captures" / "backup.bin").write_text("private\n", encoding="utf-8")
        info = self.src / ".git" / "info" / "exclude"
        info.write_text("worktrees/\n", encoding="utf-8")
        (self.src / "worktrees" / "agent" / "toolchain").mkdir(parents=True)
        (self.src / "worktrees" / "agent" / "toolchain" / "gcc").write_text("big\n", encoding="utf-8")

    def copy(self):
        done = bash(f'copy_checkout "{self.src}" "{self.dest}"')
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_it_takes_what_git_tracks_or_would_and_nothing_ignored(self):
        self.copy()
        self.assertTrue((self.dest / "tools" / "run.py").is_file())
        self.assertTrue((self.dest / "new.py").is_file())
        for ignored in (".env", "captures/backup.bin", "worktrees/agent/toolchain/gcc"):
            self.assertFalse((self.dest / ignored).exists(), ignored)

    def test_what_the_checkout_no_longer_has_goes_but_the_copys_own_captures_stay(self):
        (self.dest / "captures").mkdir(parents=True)
        (self.dest / "captures" / "run.log").write_text("the run's own\n", encoding="utf-8")
        (self.dest / ".venv").mkdir()
        (self.dest / "tools").mkdir()
        (self.dest / "tools" / "gone.py").write_text("stale\n", encoding="utf-8")
        locked = self.dest / ".claude" / "worktrees" / "x" / "toolchain"
        locked.mkdir(parents=True)
        (locked / "gcc").write_text("old copy\n", encoding="utf-8")
        locked.chmod(0o555)
        self.copy()
        self.assertTrue((self.dest / "captures" / "run.log").is_file())
        self.assertTrue((self.dest / ".venv").is_dir())
        self.assertFalse((self.dest / "tools" / "gone.py").exists())
        self.assertFalse((self.dest / ".claude").exists())

    def test_under_pipefail_no_folder_the_checkout_has_goes(self):
        # Enough names for grep -q to stop reading before the writer is done.
        for n in range(3000):
            (self.src / "tools" / f"module_{n:04}.py").write_text("x\n", encoding="utf-8")
        (self.src / "zz-last").mkdir()
        (self.src / "zz-last" / "status.json").write_text("{}\n", encoding="utf-8")
        for attempt in range(5):
            self.copy()
            self.assertTrue((self.dest / "zz-last" / "status.json").is_file(), attempt)
            self.assertTrue((self.dest / "tools" / "module_2999.py").is_file(), attempt)

    def test_a_list_git_cannot_give_leaves_the_copy_as_it_was(self):
        self.copy()
        before = sorted(path.relative_to(self.dest) for path in self.dest.rglob("*"))
        done = bash(f'copy_checkout "{self.dest / "nowhere"}" "{self.dest}"')
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("left as it was", done.stderr)
        self.assertEqual(sorted(path.relative_to(self.dest) for path in self.dest.rglob("*")), before)

    def test_each_file_keeps_its_mode_and_time_and_a_link_stays_a_link(self):
        script = self.src / "tools" / "run.py"
        script.chmod(0o750)
        os.utime(script, ns=(0, 1_600_000_000_123_456_789))
        (self.src / "tools" / "alias.py").symlink_to("run.py")
        self.copy()
        copied = (self.dest / "tools" / "run.py").stat()
        self.assertEqual((copied.st_mode & 0o777, copied.st_mtime_ns), (0o750, 1_600_000_000_123_456_789))
        self.assertEqual(os.readlink(self.dest / "tools" / "alias.py"), "run.py")

    def test_a_file_git_lists_that_is_gone_is_passed_over_and_its_copy_kept(self):
        self.copy()
        (self.src / "tools" / "run.py").unlink()   # deleted, not yet committed: git still lists it
        self.copy()
        self.assertEqual((self.dest / "tools" / "run.py").read_text(encoding="utf-8"), "tracked\n")

    def test_one_the_same_size_and_time_is_left_as_it_is_as_rsync_leaves_it(self):
        self.copy()
        copy = self.dest / "tools" / "run.py"
        copy.write_text("TRACKED\n", encoding="utf-8")   # the same size
        os.utime(copy, ns=(0, (self.src / "tools" / "run.py").stat().st_mtime_ns))
        self.copy()
        self.assertEqual(copy.read_text(encoding="utf-8"), "TRACKED\n")
        (self.src / "tools" / "run.py").write_text("changed\n", encoding="utf-8")
        os.utime(self.src / "tools" / "run.py", ns=(0, 1_700_000_000_000_000_000))
        self.copy()
        self.assertEqual(copy.read_text(encoding="utf-8"), "changed\n")

    def test_what_stands_in_the_way_of_a_folder_or_a_file_goes(self):
        (self.dest / "tools").parent.mkdir(parents=True, exist_ok=True)
        (self.dest / "tools").write_text("a file where a folder goes\n", encoding="utf-8")
        (self.dest / "new.py").symlink_to("elsewhere")
        self.copy()
        self.assertTrue((self.dest / "tools" / "run.py").is_file())
        self.assertFalse((self.dest / "new.py").is_symlink())
        self.assertEqual((self.dest / "new.py").read_text(encoding="utf-8"), "not yet added\n")

    def test_neither_emulator_copies_any_other_way(self):
        # The bekensim emulators' computers are copied by emulated_computer, which both call.
        for script, copies in (("tools/espressif/emulator/emu.sh", "copy_checkout"),
                               ("tools/beken/emulator/beken-emu.sh", "emulated_computer"),
                               ("tools/espressif/emulator/esp8266/esp8266-emu.sh", "emulated_computer")):
            text = (ROOT / script).read_text(encoding="utf-8")
            self.assertIn(copies, text, script)
            self.assertNotIn("rsync", text, script)
        room = (ROOT / "tools/repo/emulator-room.sh").read_text(encoding="utf-8")
        self.assertIn('copy_checkout "$ROOT" "$WORK"', room.split("emulated_computer() {", 1)[1])

    def test_the_windows_vm_copies_only_the_files_git_lists(self):
        # A tar of the whole folder took .claude's worktrees too, and failed
        # when another session removed one part way through.
        self.assertIn('checkout_files "$ROOT" > "$CACHE/repo-files"',
                      (ROOT / "tools/espressif/emulator/windows-test.sh").read_text(encoding="utf-8"))
        vm_run = (ROOT / "tools/espressif/emulator/windows/vm-run.sh").read_text(encoding="utf-8")
        self.assertIn("--null --no-recursion --ignore-failed-read -T /cache/repo-files", vm_run)
        self.assertNotIn("--exclude", vm_run)

    def test_the_list_a_removed_file_is_in_is_still_copied_without_it(self):
        listed = Path(self.dest.parent, "repo-files")
        done = bash(f'checkout_files "{self.src}" > "{listed}"')
        self.assertEqual(done.returncode, 0, done.stderr)
        (self.src / "new.py").unlink()
        archive = Path(self.dest.parent, "repo.tar")
        done = subprocess.run(["tar", "-C", str(self.src), "-cf", str(archive), "--null", "--no-recursion",
                               "--ignore-failed-read", "-T", str(listed)], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        names = subprocess.run(["tar", "-tf", str(archive)], capture_output=True, text=True).stdout.split()
        self.assertIn("tools/run.py", names)
        self.assertNotIn("new.py", names)
        self.assertFalse([name for name in names if name.startswith(("captures", ".env", "worktrees"))], names)


class LinkTimeTests(unittest.TestCase):
    """copy_checkout.py sets a link's own time where the system can: where it
    cannot, the link is copied all the same, as rsync copies it."""

    def test_a_link_whose_time_cannot_be_set_is_left_with_its_own(self):
        from unittest import mock
        from tools.repo import copy_checkout
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / "run.py").write_text("x\n", encoding="utf-8")
            link, file = os.path.join(temp, "alias.py").encode(), os.path.join(temp, "run.py").encode()
            try:
                os.symlink("run.py", link)
            except (OSError, NotImplementedError):
                self.skipTest("this system makes no symbolic links")
            with mock.patch.object(copy_checkout.os, "utime", side_effect=NotImplementedError("no lutimes")):
                copy_checkout.same_attributes(link, os.lstat(link), exact_time=True)
                with self.assertRaises(NotImplementedError):
                    copy_checkout.same_attributes(file, os.lstat(file), exact_time=True)


@unittest.skipIf(shutil.which("bash") is None, "no bash")
class WifiSecurityKindTests(unittest.TestCase):
    """wifi_security_kind, the one check of an emulated device's
    --wifi-security for both emulators (bekensim refuses any other)."""

    def test_each_kind_with_a_password_is_itself(self):
        for kind in ("wpa2", "mixed", "wpa3"):
            done = bash(f"wifi_security_kind {kind}")
            self.assertEqual((done.returncode, done.stdout, done.stderr), (0, kind + "\n", ""), kind)

    def test_none_given_is_refused(self):
        done = bash("wifi_security_kind ''")
        self.assertEqual((done.returncode, done.stdout), (2, ""))
        self.assertIn("--wifi-security needs a kind: wpa2, mixed or wpa3", done.stderr)

    def test_any_other_is_refused_open_too(self):
        for kind in ("open", "wep", "WPA2"):
            done = bash(f"wifi_security_kind {kind}")
            self.assertEqual((done.returncode, done.stdout), (2, ""), kind)
            self.assertIn(f"--wifi-security {kind}: wpa2, mixed or wpa3 (the home Wi-Fi has a password)",
                          done.stderr)


@unittest.skipIf(shutil.which("bash") is None, "no bash")
class WaitForRoomTests(unittest.TestCase):
    def proc(self, free_mb, load):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        meminfo, loadavg = Path(temp.name, "meminfo"), Path(temp.name, "loadavg")
        meminfo.write_text(f"MemTotal: 8000000 kB\nMemAvailable: {free_mb * 1024} kB\n", encoding="utf-8")
        loadavg.write_text(f"{load} 1.0 1.0 1/100 1\n", encoding="utf-8")
        return {"AUTOFLASH_EMULATOR_MEMINFO": str(meminfo), "AUTOFLASH_EMULATOR_LOADAVG": str(loadavg)}

    def test_with_room_it_starts_at_once(self):
        done = bash("wait_for_room 350", self.proc(2000, 0.5))
        self.assertEqual((done.returncode, done.stderr), (0, ""))

    def test_short_of_memory_it_waits_then_starts_saying_so(self):
        done = bash("wait_for_room 350", {**self.proc(300, 0.5), "AUTOFLASH_EMULATOR_ROOM_WAIT": "0"})
        self.assertEqual(done.returncode, 0)
        self.assertIn("300 MB free", done.stderr)

    def test_a_load_twice_the_cores_counts_as_no_room(self):
        cores = os.cpu_count() or 1
        done = bash("wait_for_room 350", {**self.proc(4000, 2 * cores + 1), "AUTOFLASH_EMULATOR_ROOM_WAIT": "0"})
        self.assertIn("a failure may be the computer's", done.stderr)

    def test_it_waits_for_what_that_emulator_needs(self):
        done = bash("wait_for_room 350", {**self.proc(300, 0.5), "AUTOFLASH_EMULATOR_ROOM_WAIT": "0"})
        self.assertIn("Starting with 300 MB free", done.stderr)   # short of the 350 it needs
        self.assertEqual(bash("wait_for_room 250", self.proc(300, 0.5)).stderr, "")

    def test_each_emulator_says_what_it_needs(self):
        for script, needs in (("tools/espressif/emulator/emu.sh", "room=250"),
                              ("tools/beken/emulator/beken-emu.sh", "wait_for_room 350")):
            self.assertIn(needs, (ROOT / script).read_text(encoding="utf-8"), script)

    def test_where_proc_says_nothing_it_does_not_wait(self):
        done = bash("wait_for_room 350", {"AUTOFLASH_EMULATOR_MEMINFO": "/nonexistent", "AUTOFLASH_EMULATOR_LOADAVG": "/nonexistent"})
        self.assertEqual((done.returncode, done.stderr), (0, ""))


@unittest.skipIf(shutil.which("bash") is None, "no bash")
class LocalApiTests(unittest.TestCase):
    """The API's own code in a container beside an emulated computer, for its
    readouts: both emulators start it so. Docker here a fake that says what it
    was asked, its API container up at 192.0.2.7."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name)
        self.calls = self.tmp / "calls"
        (self.tmp / "bin").mkdir()
        (self.tmp / "bin" / "docker").write_text(
            '#!/bin/sh\necho "$*" >> %s\n'
            'case "$1 $2 $3 $4" in "logs "*) echo "API on 0.0.0.0:8080" ;; "inspect --type container -f")\n'
            '  case "$5" in *Running*) echo true ;; *IPAddress*) echo 192.0.2.7 ;; esac ;; esac\n' % self.calls,
            encoding="utf-8")
        (self.tmp / "bin" / "docker").chmod(0o755)
        self.env = {"PATH": f"{self.tmp}/bin:{os.environ['PATH']}", "ROOT": str(ROOT)}

    def asked(self):
        return self.calls.read_text(encoding="utf-8").splitlines() if self.calls.exists() else []

    def test_it_starts_on_the_network_given_and_says_where_readouts_go(self):
        folder = self.tmp / "state" / "api"
        done = bash(f'local_api_start emu-3-api emu-net "{folder}" X; echo "$LOCAL_API_READOUT_URL"', self.env)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.strip(), "http://192.0.2.7:8080/v1/readout")
        self.assertTrue(folder.is_dir())
        run = next(line for line in self.asked() if line.startswith("run "))
        self.assertIn("--name emu-3-api --network emu-net", run)
        self.assertIn(f"-v {ROOT}/website:/website:ro -v {folder}:/api", run)
        self.assertTrue(run.endswith("node /website/api/local.mjs 0.0.0.0 8080 /api X"), run)
        # Whatever local.mjs takes from the environment reaches it.
        taken = set(re.findall(r"process\.env\.(AUTOFLASH_LOCAL_\w+)",
                               (ROOT / "website/api/local.mjs").read_text(encoding="utf-8")))
        self.assertTrue(taken)
        for name in taken:
            self.assertIn(f" -e {name} ", run)
        self.assertEqual(self.asked()[0], "rm -f emu-3-api")   # one a killed run left goes first

    def test_it_is_stopped_with_what_it_said_kept(self):
        log = self.tmp / "api-server.out"
        done = bash(f'local_api_stop emu-3-api "{log}"', self.env)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("API on", log.read_text(encoding="utf-8"))
        self.assertEqual(self.asked(), ["logs emu-3-api", "rm -f emu-3-api"])

    def test_it_goes_once_the_container_beside_it_stops(self):
        done = bash("local_api_goes_with emu-3 emu-3-api", self.env)
        self.assertEqual(done.returncode, 0, done.stderr)
        for _ in range(100):   # a watcher of its own, in the background
            if "rm -f emu-3-api" in self.asked():
                break
            time.sleep(0.1)
        self.assertEqual(self.asked(), ["inspect --type container emu-3", "wait emu-3", "rm -f emu-3-api"])

    @unittest.skipIf(shutil.which("setsid") is None or shutil.which("ps") is None, "no setsid or ps")
    def test_its_watcher_is_in_a_process_group_of_its_own_so_a_run_waiting_for_the_scripts_is_not_kept(self):
        # remote_tree.py's `run` waits for the whole group of the command; the emulator, and
        # so the watcher, outlives it.
        theirs, mine = self.tmp / "theirs", self.tmp / "mine"
        (self.tmp / "bin" / "docker").write_text(
            '#!/bin/sh\necho "$*" >> %s\ncase "$1" in wait) ps -o pgid= -p $$ | tr -d " " > %s ;; esac\n'
            % (self.calls, theirs), encoding="utf-8")
        done = bash(f'local_api_goes_with emu-3 emu-3-api; ps -o pgid= -p $$ | tr -d " " > "{mine}"', self.env)
        self.assertEqual(done.returncode, 0, done.stderr)
        for _ in range(100):
            if theirs.exists() and theirs.read_text(encoding="utf-8").strip():
                break
            time.sleep(0.1)
        self.assertNotEqual(theirs.read_text(encoding="utf-8").strip(), mine.read_text(encoding="utf-8").strip())


@unittest.skipIf(shutil.which("bash") is None or shutil.which("git") is None, "no bash or git")
class FetchPublishedTests(unittest.TestCase):
    """fetch_published: the files a repository publishes, at a commit, by pattern."""

    def test_the_files_matched_come_flat_by_name_and_those_there_stay(self):
        with tempfile.TemporaryDirectory() as temp:
            repo, dest = Path(temp, "repo"), Path(temp, "dest")
            git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com",
                   "-c", "commit.gpgsign=false"]
            subprocess.run(["git", "init", "--quiet", str(repo)], check=True)
            (repo / "firmwares").mkdir()
            for name in ("a.bin", "b.bin", "c.bin"):
                (repo / "firmwares" / name).write_text(name, encoding="utf-8")
            (repo / "other.txt").write_text("not asked for", encoding="utf-8")
            subprocess.run([*git, "add", "."], check=True)
            subprocess.run([*git, "commit", "--quiet", "-m", "x"], check=True)
            commit = subprocess.run([*git, "rev-parse", "HEAD"], capture_output=True, text=True,
                                    check=True).stdout.strip()
            dest.mkdir()
            (dest / "b.bin").write_text("kept", encoding="utf-8")
            done = bash(f"fetch_published file://{repo} {commit} {dest} /firmwares/a.bin /firmwares/b.bin")
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(sorted(p.name for p in dest.iterdir()), ["a.bin", "b.bin"])
            self.assertEqual((dest / "b.bin").read_text(encoding="utf-8"), "kept")
            self.assertEqual(list(Path(temp).glob("dest.part.*")), [])
            # A commit not there: it fails, leaving nothing half fetched.
            done = bash(f"fetch_published file://{repo} {'0' * 40} {dest} /firmwares/c.bin")
            self.assertNotEqual(done.returncode, 0)
            self.assertFalse((dest / "c.bin").exists())
            self.assertEqual(list(Path(temp).glob("dest.part.*")), [])


@unittest.skipIf(shutil.which("bash") is None, "no bash")
class NetworkRaceTests(unittest.TestCase):
    """Devices started side by side may choose the same free subnet: the one
    whose create loses chooses again (seen with eight at once on a VM)."""

    def make(self, creates_fail):
        with tempfile.TemporaryDirectory() as tmp:
            calls = Path(tmp, "calls")
            docker = ("#!/bin/sh\necho \"$*\" >> %s\n"
                      "case \"$1 $2\" in\n"
                      "  'network inspect') [ -f %s/made ] ;;\n"
                      "  'network ls') : ;;\n"
                      "  'network create') n=$(grep -c 'network create' %s); [ \"$n\" -gt %d ] && touch %s/made ;;\n"
                      "esac\n" % (calls, tmp, calls, creates_fail, tmp))
            for name, text in {"docker": docker, "sleep": "#!/bin/sh\n", "ip": "#!/bin/sh\n"}.items():
                Path(tmp, name).write_text(text, encoding="utf-8")
                Path(tmp, name).chmod(0o755)
            done = subprocess.run(["bash", "-c", "set -u\n. %s\nNETWORK=net\nhome_network" % SCRIPT],
                                  capture_output=True, text=True, timeout=60,
                                  env={**os.environ, "PATH": f"{tmp}:{os.environ['PATH']}"})
            return done, calls.read_text(encoding="utf-8").count("network create")

    def test_a_lost_race_is_tried_again(self):
        done, creates = self.make(creates_fail=2)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(creates, 3)

    def test_it_gives_up_in_the_end(self):
        done, creates = self.make(creates_fail=99)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("Could not make the Docker network net", done.stderr)


@unittest.skipIf(shutil.which("bash") is None, "no bash")
class ReadIntoTests(unittest.TestCase):
    """read_into, the scripts' one way to read lines or NUL-separated items
    into an array, as bash 3.2 has no mapfile."""

    def items(self, given, end=None):
        delimiter = "" if end is None else f" {end}"
        done = bash(f'got=(); read_into got{delimiter} < <(printf "{given}"); '
                    'printf "%s\\n" "${#got[@]}" ${got[@]+"${got[@]}"}')
        self.assertEqual(done.returncode, 0, done.stderr)
        count, *got = done.stdout.split("\n")[:-1]
        self.assertEqual(int(count), len(got))
        return got

    def test_lines_the_last_whether_or_not_it_ends(self):
        self.assertEqual(self.items("a b\\n\\nc"), ["a b", "", "c"])
        self.assertEqual(self.items("a\\nb\\n"), ["a", "b"])

    def test_nul_separated(self):
        self.assertEqual(self.items("a b\\0c\\0d", end="''"), ["a b", "c", "d"])

    def test_nothing_is_none(self):
        self.assertEqual(self.items(""), [])

    def test_every_script_reads_into_an_array_so(self):
        # One idiom, the shared one: no loop of its own appending to an array.
        for script in (SCRIPT, ROOT / "tools/beken/emulator/beken-emu.sh",
                       ROOT / "tools/espressif/emulator/esp8266/esp8266-emu.sh",
                       ROOT / "tools/espressif/emulator/emu.sh", ROOT / "tools/espressif/emulator/unattended-test.sh"):
            text = script.read_text(encoding="utf-8")
            self.assertNotRegex(text, r"while IFS= read[^;]*; do \w+\+=\(", script.name)


@unittest.skipIf(shutil.which("bash") is None, "no bash")
class ReadableFilesTests(unittest.TestCase):
    """readable_files: of the files listed, those a tar of them can take, as
    GNU tar's --ignore-failed-read, which macOS's tar lacks, passed over the
    rest (website/scripts/preview.sh)."""

    def test_one_gone_or_unreadable_is_left_out_and_a_link_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "kept").write_text("x\n", encoding="utf-8")
            Path(tmp, "link").symlink_to("nowhere")
            Path(tmp, "locked").write_text("x\n", encoding="utf-8")
            Path(tmp, "locked").chmod(0)
            done = bash(f'printf "kept\\0gone\\0link\\0locked\\0" | readable_files "{tmp}"')
            Path(tmp, "locked").chmod(0o600)
        self.assertEqual(done.returncode, 0, done.stderr)
        kept = done.stdout.split("\0")[:-1]
        # Root reads whatever its mode says.
        self.assertEqual(kept, ["kept", "link"] + (["locked"] if os.geteuid() == 0 else []))

    def test_the_preview_tars_only_those(self):
        preview = (ROOT / "website/scripts/preview.sh").read_text(encoding="utf-8")
        self.assertIn('checkout_files "$ROOT" | readable_files "$ROOT" | tar', preview)


@unittest.skipIf(shutil.which("bash") is None, "no bash")
class StopTests(unittest.TestCase):
    """home_network_stop ends everything on the device's network, then removes
    that network by its exact name, when the tool made it and none is attached."""

    def run_stop(self, attached, own=1, network="autoflash-beken-emu-7"):
        with tempfile.TemporaryDirectory() as tmp:
            calls = Path(tmp, "calls")
            docker = ("#!/bin/sh\necho \"$*\" >> %s\n"
                      "case \"$1 $2\" in\n"
                      "  'network inspect') case \"$*\" in *len*) echo %d ;; esac ;;\n"
                      "  'ps -q') echo abc ;;\n"
                      "esac\n" % (calls, attached))
            for name, text in {"docker": docker, "sleep": "#!/bin/sh\n"}.items():
                Path(tmp, name).write_text(text, encoding="utf-8")
                Path(tmp, name).chmod(0o755)
            done = subprocess.run(["bash", "-c", "set -u\n. %s\nNETWORK=%s OWN_NETWORK=%d\nhome_network_stop" % (SCRIPT, network, own)],
                                  capture_output=True, text=True, timeout=60,
                                  env={**os.environ, "PATH": f"{tmp}:{os.environ['PATH']}"})
            self.assertEqual(done.returncode, 0, done.stderr)
            return calls.read_text(encoding="utf-8").splitlines()

    def test_an_empty_network_is_removed_by_its_exact_name(self):
        calls = self.run_stop(attached=0)
        self.assertIn("stop -t 30 abc", calls)
        self.assertIn("network rm autoflash-beken-emu-7", calls)
        self.assertEqual([c for c in calls if c.startswith("network rm")], ["network rm autoflash-beken-emu-7"])

    def test_a_network_with_a_container_still_on_it_is_kept(self):
        self.assertFalse([c for c in self.run_stop(attached=1) if c.startswith("network rm")])

    def test_a_network_the_caller_named_is_kept(self):
        calls = self.run_stop(attached=0, own=0)
        self.assertIn("stop -t 30 abc", calls)
        self.assertFalse([c for c in calls if c.startswith("network rm")])

    def test_the_beken_emulators_fresh_start_stops_its_network_so(self):
        # The same first steps, shared (stop_network_containers), not a copy.
        beken = (ROOT / "tools/beken/emulator/beken-emu.sh").read_text(encoding="utf-8")
        self.assertIn("stop_network_containers", beken)
        for script in (SCRIPT, ROOT / "tools/beken/emulator/beken-emu.sh"):
            self.assertEqual(script.read_text(encoding="utf-8").count('docker ps -q --filter "network=$NETWORK"'),
                             1 if script == SCRIPT else 0, script.name)
