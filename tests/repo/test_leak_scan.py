"""Secrets and real identifiers are kept out of Git (tools/repo/leak_scan.py)."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.repo.private_files import Guarded, own_files_in
from tools.repo import leak_scan as ls

ROOT = Path(__file__).resolve().parents[2]


def scanner(own=None, allow=()):
    with mock.patch.object(ls, "own_values", return_value=dict(own or {})), \
         mock.patch.object(ls, "allowed", return_value=set(allow)):
        return ls.Scanner()


class ShapeTests(unittest.TestCase):
    def found(self, text, **kwargs):
        s = scanner(**kwargs)
        s.text("f:1", text)
        return [f.what for f in s.findings]

    def test_a_mac_that_could_be_a_real_devices_is_found(self):
        self.assertTrue(self.found("router 58:cf:79:12:34:56 here"))
        self.assertTrue(self.found("58-CF-79-12-34-56"))

    def test_made_up_and_listed_macs_are_not(self):
        for text in ("12:34:56:ab:cd:ef", "aa:bb:cc:dd:ee:ff", "02:00:00:00:00:01",   # locally administered
                     "ff:ff:ff:ff:ff:ff", "01:00:5e:00:00:fb"):                        # broadcast, multicast
            self.assertEqual(self.found(text), [], text)
        self.assertEqual(self.found("58:cf:79:01:02:03", allow={"58:cf:79:01:02:03"}), [])

    def test_hex_that_is_not_a_mac_is_not(self):
        self.assertEqual(self.found("sha256 5c4181c756fb0a98c107a4d53389536f878b69fedbbce47168b07458122f53e8"), [])
        self.assertEqual(self.found("2026-10-23T12:34:56Z"), [])

    def test_a_uuid_that_could_be_a_device_apikey_or_id_is_found(self):
        uuid = "deadbeef-0000-1111-2222-" + "333344445555"   # split so the tree scan ignores this file
        self.assertTrue(self.found("apikey " + uuid))
        self.assertEqual(self.found("apikey " + uuid, allow={uuid}), [])   # a listed example

    def test_a_uuid_run_on_into_more_hex_is_not(self):
        uuid = "deadbeef-0000-1111-2222-" + "333344445555"
        self.assertEqual(self.found("x" + uuid + "0"), [])

    def test_disassembly_and_decompiler_output_are_found(self):
        what = "disassembly or decompiler output (commit the tool that makes it, not its dump)"
        disasm = "0x04203c:  " + "4ff00008  mov.w\tr0, #8"   # the capstone line shape
        banner = "### FUNCTION 0x" + "04203c ###"            # the angr-decompiler banner
        self.assertIn(what, self.found(disasm))
        self.assertIn(what, self.found(banner))

    def test_an_inline_address_in_prose_is_not_disassembly(self):
        self.assertEqual(self.found("the start-cloud handler 0x2c204 has three callers"), [])
        self.assertEqual(self.found("0x2c204  if (*0x403e31 != 0)   // a note, not a dump"), [])

    def test_tokens_and_keys_are_found(self):
        key = "PRIVATE " + "KEY-----"   # not written whole: the scan would find this file
        for text, what in (("-----BEGIN " + key, "a private key"),
                           ("-----BEGIN OPENSSH " + key, "a private key"),
                           ("ghp_" + "a" * 36, "a GitHub token"),
                           ("AKIA" + "ABCDEFGHIJKLMNOP", "an AWS access key"),
                           ("token = cfat" + "_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8s9T0", "a Cloudflare API token"),
                           ("cfut" + "_" + "Z9y8X7w6V5u4T3s2R1q0-p_o9n8m7", "a Cloudflare API token")):
            self.assertIn(what, self.found(text), text)

    def test_cloudflare_tokens_prefix_alone_is_not_a_token(self):
        for text in ("tokens begin cfat" + "_ or cfut" + "_", "cfat" + "_short", "xcfat" + "_" + "a" * 30):
            self.assertEqual(self.found(text), [], text)


class OwnValueTests(Guarded):
    def test_a_value_is_found_whole_not_inside_a_longer_one(self):
        s = scanner(own={"998877": "a device's MAC", "Fake-Home-Wifi": "a Wi-Fi name"})
        s.text("a:1", "the device tasmota-998877")                       # whole: found
        s.text("b:1", "hash 1f9988779e")                               # inside hex: not
        s.text("c:1", "FAKE-HOME-WIFI")                                # any case
        self.assertEqual(sorted(f.where for f in s.findings), ["a:1", "c:1"])

    def test_values_are_learnt_from_this_computer(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            device = root / "captures/devices/58-cf-79-99-88-77"
            (device / "runs/1").mkdir(parents=True)
            (device / "device.json").write_text(json.dumps({"mac": "58:cf:79:99:88:77", "ewelink_id": "1000fake99"}))
            (device / "runs/1/autoflash-state.json").write_text(json.dumps(
                {"inputs": {"device_ip": "10.9.8.7", "listen_ip": "192.168.60.10"}}))
            (root / "captures/settings.json").write_text(json.dumps({"ewelink_email": "someone@example.org"}))
            (root / ".env").write_text("EWELINK_PASSWORD=Fake-Passw0rd\n")
            (root / "tools/repo").mkdir(parents=True)
            (root / "tools/repo/.env.infra").write_text("# the project's\nCLOUDFLARE_SETTINGS_APPLY_TOKEN=fake-apply-token\n"
                                                        "ACCESS_ADMIN_EMAIL=owner@example.org\n", encoding="utf-8")
            (root / "tools/repo/leak-scan.local").write_text("# mine\nmy-router-name\n")
            (root / "emulator.env").write_text("EMULATOR_STATS_CLIENT_SECRET=fake-emulator-secret\n")
            with own_files_in(root), mock.patch.object(ls, "ALLOW_FILE", root / "none"):
                values = ls.own_values()
        self.assertEqual(values["58:cf:79:99:88:77"], "a device's MAC")
        self.assertEqual(values["998877"], "a device's MAC")
        self.assertIn("1000fake99", values)
        self.assertIn("someone@example.org", values)
        self.assertIn("Fake-Passw0rd", values)
        self.assertEqual(values["fake-apply-token"], "a value in .env.infra (CLOUDFLARE_SETTINGS_APPLY_TOKEN)")
        self.assertIn("owner@example.org", values)
        self.assertIn("my-router-name", values)
        self.assertEqual(values["fake-emulator-secret"],
                         "a value in the emulator suites' credentials (EMULATOR_STATS_CLIENT_SECRET)")
        self.assertIn("10.9.8.7", values)
        self.assertNotIn("192.168.60.10", values)   # the emulator's own network

    def test_values_are_learnt_from_what_a_release_before_2_4_0_kept_too(self):
        """captures/plugs/ and plug.json, where the tool has not run since to rename them."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            device = root / "captures/plugs/58-cf-79-99-88-77"
            (device / "runs/1").mkdir(parents=True)
            (device / "plug.json").write_text(json.dumps({"mac": "58:cf:79:99:88:77", "ewelink_id": "1000fake99"}))
            (device / "runs/1/autoflash-state.json").write_text(json.dumps({"inputs": {"plug_ip": "10.9.8.7"}}))
            with own_files_in(root), mock.patch.object(ls, "ALLOW_FILE", root / "none"):
                values = ls.own_values()
        self.assertEqual(values["58:cf:79:99:88:77"], "a device's MAC")
        self.assertIn("1000fake99", values)
        self.assertIn("10.9.8.7", values)

    def test_a_test_copys_made_up_mac_is_not_taken_for_a_devices(self):
        # copy_device.py names a test copy by a MAC made up for it, as the docs say,
        # the one every test uses; the real device it was copied from is still found.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, record in (("12-34-56-ab-cd-ef", {"mac": "12:34:56:ab:cd:ef", "test_copy_of": "58:cf:79:99:88:77"}),
                                 ("58-cf-79-12-34-56", {"mac": "58:cf:79:12:34:56", "test_copy_of": "58:cf:79:99:88:77"})):
                (root / "captures/devices" / name).mkdir(parents=True)
                (root / "captures/devices" / name / "device.json").write_text(json.dumps(record))
            with own_files_in(root), mock.patch.object(ls, "ALLOW_FILE", root / "none"):
                values = ls.own_values()
        self.assertNotIn("12:34:56:ab:cd:ef", values)
        self.assertEqual(values["58:cf:79:99:88:77"], "a device's MAC")   # the device it was copied from
        self.assertEqual(values["58:cf:79:12:34:56"], "a device's MAC")   # a copy's MAC a device could have

    def test_values_are_learnt_from_each_checkout(self):
        # The checkout scanned and the main checkout: either may keep them.
        with tempfile.TemporaryDirectory() as tmp:
            this, main = Path(tmp) / "this", Path(tmp) / "main"
            (this / "tools/repo").mkdir(parents=True)
            (this / "tools/repo/leak-scan.local").write_text("fake-worktree-router\n")
            (main / "captures/devices/58-cf-79-99-88-77").mkdir(parents=True)
            (main / ".env").write_text("EWELINK_PASSWORD=Fake-Passw0rd\n")
            (main / "tools/repo").mkdir(parents=True)
            (main / "tools/repo/leak-scan.local").write_text("fake-main-router\n")
            with own_files_in(this), mock.patch.object(ls, "CHECKOUTS", [this, main]), \
                    mock.patch.object(ls, "ALLOW_FILE", this / "none"):
                values = ls.own_values()
        self.assertEqual(values["fake-worktree-router"], "a value in tools/repo/leak-scan.local")
        self.assertEqual(values["fake-main-router"], "a value in tools/repo/leak-scan.local")
        self.assertEqual(values["Fake-Passw0rd"], "a value in .env (EWELINK_PASSWORD)")
        self.assertEqual(values["58:cf:79:99:88:77"], "a device's MAC")

    def test_a_device_in_captures_linked_from_a_worktree_is_read_once(self):
        # As the emulator suites' setup links a worktree's captures/devices to
        # the main checkout's: each backup is read, and hashed, once.
        with tempfile.TemporaryDirectory() as tmp:
            this, main = Path(tmp) / "this", Path(tmp) / "main"
            (main / "captures/devices/58-cf-79-99-88-77").mkdir(parents=True)
            (this / "captures").mkdir(parents=True)
            (this / "captures/devices").symlink_to(main / "captures/devices")
            read, read_bytes = [], Path.read_bytes

            def noting(path):
                read.append(path.name)
                return read_bytes(path)

            with own_files_in(this), mock.patch.object(ls, "CHECKOUTS", [this, main]), \
                    mock.patch.object(ls, "ALLOW_FILE", this / "none"), mock.patch.object(Path, "read_bytes", noting):
                values = ls.own_values()
        self.assertEqual(values["58:cf:79:99:88:77"], "a device's MAC")
        self.assertEqual(read.count("efuse.bin"), 1)

    def test_a_mac_in_a_file_as_six_bytes_either_way_round(self):
        s = scanner(own={"58cf79998877": "a device's MAC"})
        s.raw("a.bin", b"x" + bytes.fromhex("58cf79998877") + b"y")
        s.raw("b.bin", b"x" + bytes.fromhex("778899" "79cf58") + b"y")
        s.raw("c.bin", b"nothing here")
        self.assertEqual(sorted(f.where for f in s.findings), ["a.bin", "b.bin"])


@unittest.skipUnless(shutil.which("git"), "needs git")
class WorktreeTests(unittest.TestCase):
    """A scan finds the values kept in the files Git ignores both in the
    checkout it scans and in the main checkout: from a linked worktree too,
    and where the main checkout's git dir is kept elsewhere."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name).resolve()
        self.env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        self.env.update(HOME=str(self.top / "home"), GIT_CONFIG_NOSYSTEM="1", GIT_AUTHOR_NAME="a",
                        GIT_AUTHOR_EMAIL="a@example.com", GIT_COMMITTER_NAME="a", GIT_COMMITTER_EMAIL="a@example.com")

    def run_in(self, cwd, *command):
        return subprocess.run(command, cwd=cwd, env=self.env, capture_output=True, text=True, timeout=60)

    def with_the_scan(self, checkout):
        """CHECKOUT's own copy of the scan; what it imports, the repository's
        (each resolves its own folder from the real file)."""
        (checkout / "tools" / "repo").mkdir(parents=True)
        for folder in (ROOT / "tools").iterdir():
            if folder.is_dir() and folder.name != "repo":
                (checkout / "tools" / folder.name).symlink_to(folder)
        for module in (ROOT / "tools" / "repo").glob("*.py"):
            (checkout / "tools" / "repo" / module.name).symlink_to(module)
        (checkout / "tools" / "repo" / "leak_scan.py").unlink()
        shutil.copy(ROOT / "tools" / "repo" / "leak_scan.py", checkout / "tools" / "repo")

    def scan_a_commit_holding(self, checkout, text):
        (checkout / "issue.txt").write_text(text + "\n", encoding="utf-8")
        self.run_in(checkout, "git", "add", "issue.txt")
        self.run_in(checkout, "git", "commit", "-q", "-m", "an issue")
        return self.run_in(checkout, sys.executable, "-I", "tools/repo/leak_scan.py", "range", "HEAD~1..HEAD")

    def test_from_a_worktree_the_values_of_both_it_and_the_main_checkout_are_found(self):
        main, worktree = self.top / "main", self.top / "worktree"
        self.run_in(self.top, "git", "init", "-q", str(main))
        self.run_in(main, "git", "commit", "-q", "--allow-empty", "-m", "start")
        self.run_in(main, "git", "worktree", "add", "-q", "--detach", str(worktree))
        self.with_the_scan(worktree)
        (main / ".env").write_text("EWELINK_PASSWORD=Fake-Main-Passw0rd\n", encoding="utf-8")
        (main / "tools" / "repo").mkdir(parents=True)
        (main / "tools" / "repo" / "leak-scan.local").write_text("fake-main-router\n", encoding="utf-8")
        (worktree / "tools" / "repo" / "leak-scan.local").write_text("fake-worktree-router\n", encoding="utf-8")
        done = self.scan_a_commit_holding(worktree, "Fake-Main-Passw0rd\nfake-main-router\nfake-worktree-router")
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("issue.txt:1: a value in .env (EWELINK_PASSWORD)", done.stderr)
        self.assertIn("issue.txt:2: a value in tools/repo/leak-scan.local", done.stderr)
        self.assertIn("issue.txt:3: a value in tools/repo/leak-scan.local", done.stderr)

    def test_a_worktree_moved_without_git_has_its_values_found(self):
        # Its git dir still names where it was.
        main, worktree = self.top / "main", self.top / "worktree"
        self.run_in(self.top, "git", "init", "-q", str(main))
        self.run_in(main, "git", "commit", "-q", "--allow-empty", "-m", "start")
        self.run_in(main, "git", "worktree", "add", "-q", "--detach", str(worktree))
        moved = worktree.rename(self.top / "moved")
        self.with_the_scan(moved)
        (moved / "tools" / "repo" / "leak-scan.local").write_text("fake-moved-router\n", encoding="utf-8")
        done = self.scan_a_commit_holding(moved, "fake-moved-router")
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("issue.txt:1: a value in tools/repo/leak-scan.local", done.stderr)

    def test_a_main_checkouts_values_are_found_where_its_git_dir_is_kept_elsewhere(self):
        main = self.top / "main"
        self.run_in(self.top, "git", "init", "-q", "--separate-git-dir", str(self.top / "store.git"), str(main))
        self.run_in(main, "git", "commit", "-q", "--allow-empty", "-m", "start")
        self.with_the_scan(main)
        (main / "tools" / "repo" / "leak-scan.local").write_text("fake-main-router\n", encoding="utf-8")
        done = self.scan_a_commit_holding(main, "fake-main-router")
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("issue.txt:1: a value in tools/repo/leak-scan.local", done.stderr)


class FileNameTests(unittest.TestCase):
    def test_a_packet_capture_is_refused_by_its_name(self):
        s = scanner()
        s.filename("airkiss.pcap", "airkiss.pcap")
        s.filename("tools/beken/grab.PCAPNG", "tools/beken/grab.PCAPNG")
        s.filename("airkiss_replay.py", "airkiss_replay.py")   # a tool, not a capture
        self.assertEqual(sorted(f.where for f in s.findings),
                         ["airkiss.pcap", "tools/beken/grab.PCAPNG"])


class PatchTests(unittest.TestCase):
    def test_only_added_lines_are_looked_at_by_file_and_line(self):
        s = scanner(own={"Fake-Passw0rd": "a value in .env"})
        ls.scan_patch(s, "diff --git a/x.txt b/x.txt\n--- a/x.txt\n+++ b/x.txt\n@@ -1,2 +10,2 @@\n"
                         "-Fake-Passw0rd was here\n+fine\n+still Fake-Passw0rd\n", "")
        self.assertEqual([(f.where, f.what) for f in s.findings], [("x.txt:11", "a value in .env")])

    def test_a_line_after_a_file_without_a_last_newline_is_numbered_as_it_is(self):
        s = scanner(own={"Fake-Passw0rd": "a value in .env"})
        ls.scan_patch(s, "diff --git a/x.txt b/x.txt\n--- a/x.txt\n+++ b/x.txt\n@@ -1 +1 @@\n-{}\n"
                         "\\ No newline at end of file\n+Fake-Passw0rd\n\\ No newline at end of file\n", "")
        self.assertEqual([f.where for f in s.findings], ["x.txt:1"])

    def test_a_finding_stops_it_and_says_where_never_what(self):
        s = scanner(own={"Fake-Passw0rd": "a value in .env"})
        s.text("x.txt:1", "Fake-Passw0rd")
        with mock.patch("sys.stderr") as err:
            self.assertEqual(s.report(), 1)
        said = "".join(call.args[0] for call in err.write.call_args_list)
        self.assertIn("x.txt:1", said)
        self.assertNotIn("Fake-Passw0rd", said)

    def test_the_repository_as_it_stands_holds_nothing(self):
        # Shapes only, here: this computer's own values are the hooks' to find.
        s = scanner()
        s.allow = ls.allowed()
        ls.command_tree(s)
        self.assertEqual([(f.where, f.what) for f in s.findings], [])


if __name__ == "__main__":
    unittest.main()
