"""unattended-test.sh takes --instance=N as emu.sh does, 1-99; sends readouts to
the API Worker's own code, in a container of its own beside the emulator, unless
told --no-api; and runs the device as with LAN Control off if told
--no-lan-control."""

import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "tools" / "espressif" / "emulator" / "unattended-test.sh"
ROOM = ROOT / "tools" / "repo" / "emulator-room.sh"


@unittest.skipIf(shutil.which("bash") is None, "no bash")
class InstanceTests(unittest.TestCase):
    def run_script(self, *args):
        return subprocess.run(["bash", str(SCRIPT), *args], capture_output=True, text=True, timeout=60)

    def test_up_to_99_is_taken(self):
        for instance in ("1", "30", "31", "99"):
            # --keep with --save is refused next, before anything is started.
            done = self.run_script(f"--instance={instance}", "--keep", "--save=x")
            self.assertEqual(done.returncode, 2, instance)
            self.assertIn("--save turns the device off", done.stderr, instance)

    def test_others_are_refused(self):
        for instance in ("0", "05", "100", "x"):
            done = self.run_script(f"--instance={instance}", "--keep", "--save=x")
            self.assertEqual(done.returncode, 2, instance)
            self.assertIn("--instance=N", done.stdout, instance)  # the usage
            self.assertNotIn("--save turns the device off", done.stderr, instance)


class ApiTests(unittest.TestCase):
    """Seen: run on this computer, under its Node, the API was out of reach of
    the emulated computer wherever a firewall turned the emulators' network
    away, and every readout-all scenario failed as if nothing had been sent.
    Its container is emulator-room.sh's, which both emulators share."""

    def setUp(self):
        self.text = SCRIPT.read_text(encoding="utf-8")
        self.room = ROOM.read_text(encoding="utf-8")

    def test_the_api_runs_in_a_container_on_the_emulators_network(self):
        start = re.search(r'docker run -d --name "\$name" --network "\$network".*?\n(?:.*\\\n)*.*', self.room)
        self.assertIsNotNone(start, "the API's docker run")
        self.assertIn('"$LOCAL_API_IMAGE" node /website/api/local.mjs', start.group(0))
        self.assertIn('local_api_start "$api_name" "$network"', self.text)

    def test_its_image_is_pinned_by_digest(self):
        self.assertRegex(self.room, r"(?m)^LOCAL_API_IMAGE=node:22\.\d+\.\d+-[a-z-]+@sha256:[0-9a-f]{64}$")

    def test_nothing_runs_node_on_this_computer(self):
        for text in (self.text, self.room):
            for line in text.splitlines():
                code = line.split("#", 1)[0]
                if re.search(r"(^|[\s\"'])(\$\{AUTOFLASH_NODE[^}]*\}|node)[\"']?\s+\S*local\.mjs", code):
                    self.assertIn('"$LOCAL_API_IMAGE" node', code, line)

    def test_it_fetches_offered_files_from_the_stub_as_emu_shs_does(self):
        self.assertIn('AUTOFLASH_LOCAL_OTA_BASE=${AUTOFLASH_LOCAL_OTA_BASE:-http://$NAME} \\\n'
                      '        local_api_start "$api_name"', self.text)

    def test_readouts_go_to_it_unless_told_no_api(self):
        # Asked for: both sides of a readout seen here, the tool's and the API's.
        self.assertRegex(self.text, r"(?m)^emu_args=.* api=1$")
        self.assertIn("--no-api) api=0 ;;", self.text)
        # Kept unsent with --no-api even where emu.sh gave the emulator an API of its own.
        self.assertIn('stub_env+=(-e AUTOFLASH_READOUT_URL="${AUTOFLASH_READOUT_URL:-}")', self.text)

    def test_the_emulator_it_starts_has_no_api_of_its_own(self):
        # emu.sh's would outlive the run, which starts one afresh, its own.
        self.assertRegex(self.text, r"(?m)^emu_args=\(--detach --no-api\)")

    def test_no_api_is_in_its_usage(self):
        done = subprocess.run(["bash", str(SCRIPT), "--bogus"], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 2)
        self.assertIn("--no-api", done.stdout)

    def test_its_usage_is_its_whole_header(self):
        done = subprocess.run(["bash", str(SCRIPT), "--bogus"], capture_output=True, text=True, timeout=60)
        self.assertTrue(done.stdout.startswith("A whole conversion of the emulated device"), done.stdout)
        self.assertTrue(done.stdout.endswith("is a placeholder the stub ignores.\n"), done.stdout)


class AccountTests(unittest.TestCase):
    """A run sat through against the stub types its sign-in, as a person does
    and as the Beken emulator's attended runs do: given no account in
    advance, the tool asks for it. Seen: given the stub's, an S60's attended
    runs never asked, and its scenarios' answers to the sign-in were left
    optional, never typed."""
    text = SCRIPT.read_text(encoding="utf-8")

    def test_a_stub_run_with_answers_is_given_no_account(self):
        given = re.search(r'(?m)^elif \[ "\$stub" = 1 \] && \[ -n "\$answers_file" \]; then\n(?:    #.*\n)*(.*)\n',
                          self.text)
        self.assertIsNotNone(given, "a branch for a stub run with --answers")
        self.assertEqual(given.group(1).strip(), '${as_you[@]+"${as_you[@]}"} "$NAME" sh -c "umask 077 && : > $answers"')
        # Before the stub's placeholder account, which an unattended run is given.
        self.assertLess(given.start(), self.text.index("printf 'EWELINK_EMAIL=%s"))


class SavedDeviceTests(unittest.TestCase):
    text = SCRIPT.read_text(encoding="utf-8")

    def test_the_stubs_record_of_the_device_goes_with_it(self):
        # eWeLink keeps its record of a device however it is started again.
        self.assertIn('cp "$STATE/stub-reported.json" "$SAVED/$save/stub-reported.json"', self.text)
        self.assertIn('cp "$SAVED/$from/stub-reported.json" "$STATE/stub-reported.json"', self.text)
        self.assertIn('rm -f "$STATE/stub-reported.json"', self.text)   # not the last device's, if it has none
        emu = (SCRIPT.parent / "emu.sh").read_text(encoding="utf-8")
        self.assertIn('"$STATE/.flash-mode" "$STATE/stub-reported.json"', emu)   # --fresh: newly paired


class LanControlTests(unittest.TestCase):
    """--no-lan-control: the device as with LAN Control off in the app, its
    discovery answers and LAN port kept from the tool for that run alone."""
    text = SCRIPT.read_text(encoding="utf-8")

    def test_its_discovery_answers_and_lan_port_are_kept_from_the_tool(self):
        self.assertIn("--no-lan-control) lan_control=0 ;;", self.text)
        self.assertIn('"INPUT -s $DEVICE -p udp --sport 5353 -j DROP"', self.text)
        self.assertIn('"OUTPUT -d $DEVICE -p tcp --dport 8081 -j REJECT --reject-with tcp-reset"', self.text)
        # Taken off first, so a run without it, on an emulator kept running, has them.
        self.assertIn('while docker exec "$NAME" iptables -D $rule', self.text)

    @unittest.skipIf(shutil.which("bash") is None, "no bash")
    def test_it_is_in_the_usage(self):
        done = subprocess.run(["bash", str(SCRIPT), "--bogus"], capture_output=True, text=True, timeout=60)
        self.assertIn("--no-lan-control", done.stdout)


@unittest.skipIf(shutil.which("bash") is None, "no bash")
class AddressTests(unittest.TestCase):
    """The device waited for, and its LAN Control turned off, at the address
    its router gives it: seen, a run after the fault suite's readdress waited
    its two minutes for the device at the address it had moved from."""

    def address(self, docker):
        function = re.search(r"(?ms)^device_address\(\) \{.*?^\}", SCRIPT.read_text(encoding="utf-8")).group(0)
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "docker").write_text(f"#!/bin/sh\n{docker}\n", encoding="utf-8")
            Path(tmp, "docker").chmod(0o755)
            done = subprocess.run(["bash", "-c", f"{function}\ndevice_address autoflash-emu-1"],
                                  capture_output=True, text=True, timeout=30,
                                  env={**os.environ, "PATH": f"{tmp}:{os.environ['PATH']}"})
        return done.stdout.strip()

    def test_where_a_readdress_moved_it(self):
        self.assertEqual(self.address("echo 192.168.60.55"), "192.168.60.55")

    def test_where_it_starts_otherwise(self):
        self.assertEqual(self.address("exit 1"), "192.168.60.50")

    def test_both_the_wait_and_lan_control_use_it(self):
        text = SCRIPT.read_text(encoding="utf-8")
        self.assertIn('DEVICE=$(device_address "$NAME")', text)
        self.assertNotRegex(text, r"(?m)^DEVICE=192")


@unittest.skipIf(shutil.which("bash") is None, "no bash")
class StubHeardTests(unittest.TestCase):
    """A device started afresh against the stub waited for until the stub has
    heard it say its version, as eWeLink has a person's device before a run:
    seen, a classic ESP32 looked at a moment before it said its own, listed
    with the stub's guess, and the readout's sender then refused to send."""

    def heard(self, record: str | None, after: float = 0.0) -> tuple[int, float]:
        import time
        function = re.search(r"(?ms)^stub_heard_device\(\) \{.*?^\}", SCRIPT.read_text(encoding="utf-8"))
        self.assertIsNotNone(function, "unattended-test.sh's stub_heard_device")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "stub-reported.json")
            write = f"sleep {after}; printf '%s' '{record}' > {path} &" if record is not None else ""
            started = time.monotonic()
            done = subprocess.run(["bash", "-c", f"{function.group(0)}\n{write}\nstub_heard_device {path} 3 1"],
                                  capture_output=True, text=True, timeout=30)
            return done.returncode, time.monotonic() - started

    def test_its_version_said_ends_the_wait(self):
        code, took = self.heard('{"10000abcde": {"fwVersion": "1.2.0"}}', after=1)
        self.assertEqual(code, 0)
        self.assertLess(took, 3)

    def test_nothing_said_is_waited_for_its_limit_then_run_anyway(self):
        code, took = self.heard(None)
        self.assertEqual(code, 1)
        self.assertGreaterEqual(took, 3)
        code, _ = self.heard('{"10000abcde": {"model": "SN-ESP32D0-MINIR4-01"}}')
        self.assertEqual(code, 1, "heard, but not its version")

    def test_only_a_fresh_start_against_the_stub_waits(self):
        text = SCRIPT.read_text(encoding="utf-8")
        self.assertIn('[ "$1" != --fresh ] || fresh=1', text)
        self.assertIn('if [ "$stub" = 1 ] && [ "$fresh" = 1 ] && [ -z "$from" ] '
                      '&& ! stub_heard_device "$STATE/stub-reported.json" 60; then', text)
        # After the device is on the network, before the run starts.
        self.assertLess(text.index('until docker exec "$NAME" ping'), text.index('! stub_heard_device'))
        self.assertLess(text.index('! stub_heard_device'), text.index('echo "The emulated device is up'))


if __name__ == "__main__":
    unittest.main()
