"""beken-emu.sh hands the container its own process: a signal to the script - a
timeout's, a Ctrl-C - reaches the docker client and so the container, instead
of leaving both running behind a script that has gone."""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "tools" / "beken" / "emulator" / "beken-emu.sh"
ROOM = ROOT / "tools" / "repo" / "emulator-room.sh"
IMAGE_SH = ROOT / "tools" / "bekensim" / "image.sh"


@unittest.skipIf(shutil.which("bash") is None, "no bash")
class ContainerIsExecedTests(unittest.TestCase):
    def test_docker_runs_as_the_script_itself(self):
        # beken-emu.sh's container, and emulator-room.sh's emulator_container, which runs docker.
        found = [re.search(rf"^{name}\(\) \{{.*?^\}}", path.read_text(encoding="utf-8"), re.S | re.M).group(0)
                 for name, path in (("container", SCRIPT), ("emulator_container", ROOT / "tools/repo/emulator-room.sh"))]
        function = "\n".join(found)
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp, "docker")
            fake.write_text("#!/bin/sh\necho \"docker pid $$: $*\"\n", encoding="utf-8")
            fake.chmod(0o755)
            script = ("set -u\nROOT=%s FIRMWARES=%s/firmwares IMAGE=img PUBLIC_DUMP=dump.bin\n%s\n"
                      "echo \"shell pid $$\"\ncontainer python -c pass\necho \"still here\"\n"
                      % (tmp, tmp, function))
            done = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=60,
                                  env={**os.environ, "PATH": f"{tmp}:{os.environ['PATH']}"}, cwd=tmp)
        self.assertEqual(done.returncode, 0, done.stderr)
        shell, docker = re.search(r"shell pid (\d+)", done.stdout), re.search(r"docker pid (\d+)", done.stdout)
        self.assertEqual(shell.group(1), docker.group(1), done.stdout)
        self.assertNotIn("still here", done.stdout)


@unittest.skipIf(shutil.which("bash") is None, "no bash")
class DeviceDumpTests(unittest.TestCase):
    def dump(self, own):
        function = "\n".join(
            re.search(rf"^{name}\(\) \{{.*?^\}}", path.read_text(encoding="utf-8"), re.S | re.M).group(0)
            for path, name in ((ROOM, "in_checkout"), (SCRIPT, "device_dump")))
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.realpath(tmp)
            Path(root, "captures").mkdir()
            Path(root, "captures", "device.bin").touch()
            script = f"set -u\nROOT={root} PUBLIC_DUMP=dump.bin\n{function}\ndevice_dump\n"
            env = {**os.environ, "AUTOFLASH_BEKEN_EMU_FLASH": own.format(root=root)}
            if not own:
                del env["AUTOFLASH_BEKEN_EMU_FLASH"]
            return subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=60, env=env, cwd=tmp)

    def test_a_new_device_starts_from_the_public_dump(self):
        self.assertEqual(self.dump("").stdout.strip(), "/opt/beken-emulator/firmwares/dump.bin")

    def test_or_from_a_flash_under_the_checkout_as_the_container_sees_it(self):
        self.assertEqual(self.dump("{root}/captures/device.bin").stdout.strip(), "/work/captures/device.bin")

    def test_one_outside_the_checkout_is_refused(self):
        done = self.dump("/nowhere/device.bin")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("not under this checkout", done.stderr)


def english_locale():
    """A UTF-8 English locale this computer has, or None."""
    try:
        found = subprocess.run(["locale", "-a"], capture_output=True, text=True, timeout=10).stdout.split()
    except OSError:
        return None
    return next((name for name in found if name.lower() in ("en_gb.utf8", "en_us.utf8")), None)


@unittest.skipIf(shutil.which("bash") is None or english_locale() is None, "no bash or English locale")
class ImageTagTests(unittest.TestCase):
    """An emulator image's tag is the same on every computer: its files sorted
    by byte, not by the locale - an English one sorts UPSTREAM among the lower
    case names, C before them, and one computer's tag and the published image's
    did not match (seen setting up the S61's suite on other machines)."""

    def tags(self, script):
        found = []
        for locale in (english_locale(), "C"):
            done = subprocess.run([str(script), "tag"], capture_output=True,
                                  text=True, timeout=60, env={**os.environ, "LC_ALL": locale, "LANG": locale})
            self.assertEqual(done.returncode, 0, done.stderr)
            found.append(done.stdout.strip())
        return found

    def test_bekensims_images_tag_is_the_same_in_any_locale(self):
        english, c = self.tags(IMAGE_SH)
        self.assertEqual(english, c)

    def test_the_espressif_images_tag_is_the_same_in_any_locale(self):
        english, c = self.tags(ROOT / "tools" / "espressif" / "emulator" / "image.sh")
        self.assertEqual(english, c)


@unittest.skipIf(shutil.which("bash") is None or shutil.which("flock") is None, "no bash or flock")
class ImageLockTests(unittest.TestCase):
    def test_the_lock_is_let_go_once_the_image_is_there(self):
        # Held on, the docker run exec'd next kept it for its whole run, and
        # every other emulator's start waited behind it (seen in the fault suite):
        # image.sh, which takes it, runs as a process of its own.
        function = re.search(r"^ensure\(\) \{.*?^\}", SCRIPT.read_text(encoding="utf-8"), re.S | re.M).group(0)
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "tools/bekensim").mkdir(parents=True)
            Path(tmp, "tools/bekensim/image.sh").write_text('#!/bin/bash\nexec 9>"$(dirname "$0")/lock"\nflock 9\n',
                                                            encoding="utf-8")
            Path(tmp, "tools/bekensim/image.sh").chmod(0o755)
            script = ("set -u\nROOT=%s IMAGE=img rebuild=\n%s\nensure\n"
                      "[ -e /proc/$$/fd/9 ] && echo held || echo free\n" % (tmp, function))
            done = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.stdout.strip(), "free", done.stderr)


@unittest.skipIf(shutil.which("bash") is None, "no bash")
class ComputerWifiTests(unittest.TestCase):
    """The computer's Wi-Fi stand-ins (computer/bin/): the networks on the air
    as device_state.py writes them, and joining the device's own over the tunnel."""

    BIN = ROOT / "tools" / "beken" / "emulator" / "computer" / "bin"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.air = self.tmp / "air"
        self.air.mkdir()
        (self.air / "home").write_text("HomeNet\n", encoding="utf-8")
        (self.air / "station").write_text("02:00:00:00:00:02\n", encoding="utf-8")
        self.calls = self.tmp / "calls"
        record = '#!/bin/sh\necho "$(basename "$0") $*" >> %s\n' % self.calls
        fakes = {"ip": record + "[ \"$*\" = '-4 route show default' ] && echo 'default via 198.18.61.254 dev eth0'\n"
                       "exit 0\n",
                 "iptables": record + "case \"$*\" in -D*) exit 1;; esac\n",
                 # udhcpc's lease, as its script is given it.
                 "busybox": record + 'for script; do :; done\n'
                            'interface=own0 ip=192.168.4.2 mask=24 router=192.168.4.1 sh "$script" bound\n'}
        for name, text in fakes.items():
            (self.tmp / name).write_text(text, encoding="utf-8")
            (self.tmp / name).chmod(0o755)
        self.joins = self.tmp / "joins"
        self.joins.write_text("", encoding="utf-8")
        self.env = {**os.environ, "PATH": f"{self.tmp}:{os.environ['PATH']}",
                    "AUTOFLASH_EMULATOR_AIR": str(self.air), "AUTOFLASH_WIFI_RUN": str(self.tmp / "run"),
                    "AUTOFLASH_EMULATOR_JOINS": str(self.joins)}

    def run_bin(self, *args):
        return subprocess.run(["bash", str(self.BIN / args[0]), *args[1:]], capture_output=True, text=True,
                              timeout=30, env=self.env)

    def visible(self):
        return self.run_bin("nmcli", "-t", "-f", "SSID", "device", "wifi", "list").stdout.split()

    def test_the_scan_lists_both_networks_and_one_just_gone_for_a_minute(self):
        (self.air / "network").write_text("esphome-abcdef\n", encoding="utf-8")
        self.assertEqual(sorted(self.visible()), ["HomeNet", "esphome-abcdef"])
        (self.air / "network").unlink()
        self.assertIn("esphome-abcdef", self.visible(), "a scan remembers it, as a real one does")
        (self.tmp / "run" / "scan-cache").write_text("0\n", encoding="utf-8")
        self.assertEqual(self.visible(), ["HomeNet"])
        self.assertNotEqual(self.run_bin("nmcli", "connection", "show").returncode, 0)

    def test_only_the_network_on_the_air_is_joined(self):
        done = self.run_bin("wifi", "join", "esphome-abcdef")
        self.assertEqual(done.returncode, 1)
        self.assertIn("No network 'esphome-abcdef' is on the air", done.stderr)
        self.assertFalse(self.calls.exists(), "nothing changed")

    def test_joined_through_the_tunnel_off_the_home_network_then_home_again(self):
        (self.air / "network").write_text("esphome-abcdef\n", encoding="utf-8")
        done = self.run_bin("wifi", "join")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("Joined esphome-abcdef; the device is at 192.168.4.1.", done.stdout)
        self.assertRegex(self.joins.read_text(encoding="utf-8"), r"^join \d", "the station told to join afresh")
        calls = self.calls.read_text(encoding="utf-8")
        self.assertIn("ip link add own0 type vxlan id 42 group 239.255.42.1 dev eth0 dstport 4789", calls)
        self.assertIn("ip link set own0 address 02:00:00:00:00:02", calls)
        self.assertIn(f"iptables -I OUTPUT 1 -o eth0 -m owner --uid-owner {os.getuid()} -j DROP", calls)
        self.assertIn("iptables -I OUTPUT 1 -o eth0 -p udp --dport 4789 -j ACCEPT", calls)
        self.assertIn("ip address add 192.168.4.2/24 dev own0", calls)
        self.assertIn("ip route replace default via 192.168.4.1 dev own0", calls)
        self.assertIn("Joined:   esphome-abcdef", self.run_bin("wifi").stdout)
        self.calls.unlink()
        done = self.run_bin("wifi", "home")
        self.assertEqual(done.returncode, 0, done.stderr)
        calls = self.calls.read_text(encoding="utf-8")
        self.assertIn("ip link del own0", calls)
        self.assertRegex(self.joins.read_text(encoding="utf-8"), r"^home \d", "the station told to leave")
        self.assertIn(f"iptables -D OUTPUT -o eth0 -m owner --uid-owner {os.getuid()} -j DROP", calls)
        self.assertIn("ip route replace default via 198.18.61.254 dev eth0", calls)
        self.assertIn("Joined:   the home network", self.run_bin("wifi").stdout)


@unittest.skipIf(shutil.which("bash") is None, "no bash")
class ComputerHandOverTests(unittest.TestCase):
    """computer.sh, started as root, runs everything as your user with the
    right to move its own links and no more (setpriv's ambient capabilities)."""

    COMPUTER = ROOT / "tools" / "beken" / "emulator" / "computer.sh"

    def run_computer(self, known=True, **env):
        """computer.sh run with stand-ins: `known` whether the image has a user
        of your id already, else useradd makes one."""
        with tempfile.TemporaryDirectory() as tmp:
            calls, made = Path(tmp, "calls"), Path(tmp, "made")
            if known:
                made.touch()
            getent = (f'#!/bin/sh\n[ "$1" = group ] && exit 2\n[ -f {made} ] || exit 2\n'
                      "echo 'you:x:1001:1001::/home/you:/bin/sh'\n")
            for name, text in {"id": "#!/bin/sh\necho 0\n", "getent": getent,
                               "groupadd": f'#!/bin/sh\necho "groupadd $*" >> {calls}\n',
                               "useradd": f'#!/bin/sh\necho "useradd $*" >> {calls}\ntouch {made}\n',
                               "setpriv": f'#!/bin/sh\necho "$*" >> {calls}\n'}.items():
                Path(tmp, name).write_text(text, encoding="utf-8")
                Path(tmp, name).chmod(0o755)
            done = subprocess.run(["bash", str(self.COMPUTER), "tools/autoflash/cli.py", "run"], capture_output=True,
                                  text=True, timeout=30, env={**os.environ, "PATH": f"{tmp}:{os.environ['PATH']}", **env})
            return done, calls.read_text(encoding="utf-8") if calls.exists() else ""

    def test_root_hands_over_to_your_user_with_its_links_rights(self):
        done, calls = self.run_computer(HOST_UID="1000", HOST_GID="1000")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(calls, "--reuid=1000 --regid=1000 --clear-groups --inh-caps +net_admin,+net_raw "
                                "--ambient-caps +net_admin,+net_raw env HOME=/home/you "
                                f"{self.COMPUTER} tools/autoflash/cli.py run\n")

    def test_your_user_is_made_where_the_image_has_none_of_your_id(self):
        # A CI runner's user is 1001; the image has only its own 1000.
        done, calls = self.run_computer(known=False, HOST_UID="1001", HOST_GID="1001")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(calls.splitlines()[:2], ["groupadd -g 1001 you", "useradd -m -u 1001 -g 1001 -s /bin/bash you"])
        self.assertIn("--reuid=1001 --regid=1001", calls)
        self.assertIn("env HOME=/home/you", calls)

    def test_without_your_group_it_does_not_start(self):
        done, calls = self.run_computer(HOST_UID="1000")
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(calls, "")



@unittest.skipIf(shutil.which("bash") is None or shutil.which("awk") is None, "no bash or awk")
class ComputerClosesItsConnectionsTests(unittest.TestCase):
    """computer.sh, once its command ends, stays until that command's
    connections are closed, as a person's computer does (seen: a run's
    computer gone with an upload open left an ESP8266's Tasmota serving
    nothing for minutes); the command gets its Ctrl-C, stdin and exit status
    as with exec, and a TERM to the shell. Run as your user, its system's
    files stood in for."""

    CLOSING = "   1: 3E3DA8C6:CA9E 3B3DA8C6:0050 04 0000782D:00000000 01:00000020 00000000  1000 0 1 1\n"

    def run_computer(self, *command, tcp="", close_within=None, stdin=None, signal_after=None):
        with tempfile.TemporaryDirectory() as tmp:
            text = (ROOT / "tools/beken/emulator/computer.sh").read_text(encoding="utf-8")
            Path(tmp, "roots.crt").write_text("roots\n", encoding="utf-8")
            Path(tmp, "ca.crt").write_text("ca\n", encoding="utf-8")
            table = Path(tmp, "tcp")
            table.write_text("  sl  local_address rem_address   st\n" + tcp, encoding="utf-8")
            for real, stand_in in (("/etc/ssl/certs/ca-certificates.crt", f"{tmp}/roots.crt"),
                                   ("/device/ca.crt", f"{tmp}/ca.crt"), ("/tmp/ca-bundle.pem", f"{tmp}/bundle.pem"),
                                   ("/proc/net/tcp", str(table))):
                self.assertIn(real, text)
                text = text.replace(real, stand_in)
            if close_within is not None:
                self.assertIn("CLOSE_WITHIN=30\n", text)
                text = text.replace("CLOSE_WITHIN=30\n", f"CLOSE_WITHIN={close_within}\n")
            Path(tmp, "computer.sh").write_text(text, encoding="utf-8")
            Path(tmp, "python").write_text(f"#!/bin/sh\nexec {sys.executable} \"$@\"\n", encoding="utf-8")
            Path(tmp, "python").chmod(0o755)
            env = {**{k: v for k, v in os.environ.items() if k != "HOST_UID"},
                   "PATH": f"{tmp}:{os.environ['PATH']}", "TABLE": str(table)}
            started = time.monotonic()
            # Ctrl-C as the container's shell has it, not as this test's
            # process may: one started ignoring it cannot reset it (seen under
            # tests/run.py, where a test before had left it ignored).
            process = subprocess.Popen(["bash", f"{tmp}/computer.sh", *command], stdin=subprocess.PIPE,
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env,
                                       preexec_fn=default_ctrl_c)
            if signal_after:
                time.sleep(signal_after[1])
                process.send_signal(signal_after[0])
            out, err = process.communicate(stdin, timeout=60)
            return process.returncode, out, err, time.monotonic() - started

    def test_it_ends_with_its_command_where_nothing_is_closing(self):
        code, out, err, _ = self.run_computer("-c", "import sys; print(sys.stdin.read()); sys.exit(3)", stdin="typed")
        self.assertEqual((code, out.strip()), (3, "typed"), err)

    def test_it_stays_while_a_connection_is_closing(self):
        # The command's connection in FIN-WAIT-1, closed a second after it ends.
        script = ("import os, subprocess, sys; "
                  "subprocess.Popen(['sh', '-c', 'sleep 1; echo \"  sl  st\" > ' + os.environ['TABLE']])")
        code, _, err, took = self.run_computer("-c", script, tcp=self.CLOSING)
        self.assertEqual(code, 0, err)
        self.assertGreaterEqual(took, 1.0)
        self.assertEqual(err, "")

    def test_it_stays_no_longer_than_its_bound(self):
        code, _, err, took = self.run_computer("-c", "pass", tcp=self.CLOSING, close_within=1)
        self.assertEqual(code, 0)
        self.assertGreaterEqual(took, 1.0)
        self.assertIn("connections still closing after 1 s", err)

    def test_its_command_gets_ctrl_c_and_a_term_to_the_shell(self):
        import signal
        handled = "import signal, sys; sys.exit(0 if signal.getsignal(signal.SIGINT) is signal.default_int_handler else 9)"
        self.assertEqual(self.run_computer("-c", handled)[0], 0)
        waits = ("import signal, sys, time; signal.signal(signal.SIGTERM, lambda *_: sys.exit(7)); "
                 "print('ready', flush=True); time.sleep(30)")
        code, out, err, took = self.run_computer("-c", waits, signal_after=(signal.SIGTERM, 1.0))
        self.assertEqual((code, out.strip()), (7, "ready"), err)
        self.assertLess(took, 20)

def default_ctrl_c():
    """Ctrl-C and Ctrl-\\ at their defaults, in a child about to start."""
    import signal
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    signal.signal(signal.SIGQUIT, signal.SIG_DFL)


def checkout(tmp):
    """What beken-emu.sh needs of this checkout, copied under `tmp`."""
    for name in ("tools/beken/emulator/beken-emu.sh", "tools/beken/emulator/folders.py",
                 "tools/bekensim/UPSTREAM", "tools/repo/emulator-room.sh", "tools/repo/copy_checkout.py"):
        Path(tmp, name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, Path(tmp, name))
    # Its image there already: image.sh a stand-in.
    Path(tmp, "tools/bekensim/image.sh").write_text("#!/bin/sh\n", encoding="utf-8")
    Path(tmp, "tools/bekensim/image.sh").chmod(0o755)


@unittest.skipIf(shutil.which("bash") is None, "no bash")
class OptionTests(unittest.TestCase):
    """beken-emu.sh spells the jobs it shares with emu.sh as emu.sh does:
    --instance N, --fresh, --rebuild."""

    def run_script(self, *args, before=None, lease=""):
        """beken-emu.sh ARGS, run in a copy of its checkout in a temporary
        directory, so what it does to captures/ is done there; Docker a fake
        that says what it was asked, and gives the device LEASE (a line of its
        router's leases), and ui_proxy.py one that says how it was started."""
        with tempfile.TemporaryDirectory() as tmp:
            checkout(tmp)
            calls = Path(tmp, "calls")
            Path(tmp, "bin").mkdir()
            Path(tmp, "bin", "docker").write_text(
                '#!/bin/sh\necho "$*" >> %s\ncase "$*" in *leases*) echo "%s" ;; esac\n' % (calls, lease),
                encoding="utf-8")
            Path(tmp, "bin", "python3").write_text(
                '#!/bin/sh\ncase "$*" in *ui_proxy.py*) echo "ui_proxy $*" >> %s; exit 0 ;; esac\nexec %s "$@"\n'
                % (calls, sys.executable), encoding="utf-8")
            for tool in ("docker", "python3"):
                Path(tmp, "bin", tool).chmod(0o755)
            if before:
                before(Path(tmp))
            done = subprocess.run(["bash", str(Path(tmp, SCRIPT.relative_to(ROOT))), *args], capture_output=True,
                                  text=True, timeout=60, env={**os.environ, "PATH": f"{tmp}/bin:{os.environ['PATH']}"},
                                  cwd=tmp)
            self.left = sorted(str(path.relative_to(tmp)) for path in Path(tmp, "captures").rglob("*"))
            router = Path(tmp, "captures/emulation/beken/state/router")
            self.router = router.read_text(encoding="utf-8") if router.exists() else None
            return done, calls.read_text(encoding="utf-8") if calls.exists() else ""

    def test_the_router_switch_is_the_devices_state_file(self):
        before = lambda tmp: Path(tmp, "captures/emulation/beken/state").mkdir(parents=True)
        for args, written in ((("off",), "off\n"), (("on",), "on\n"), (("on", "new-pass-1"), "on new-pass-1\n")):
            done, calls = self.run_script("router", *args, before=before)
            self.assertEqual((done.returncode, self.router), (0, written), done.stderr)
            self.assertEqual(calls, "", "nothing asked of Docker")
        done, _ = self.run_script("router", "up", before=before)
        self.assertEqual((done.returncode, self.router), (2, None))
        self.assertIn("router off, or on [PASSWORD]", done.stderr)

    def test_an_instance_is_its_own_device(self):
        done, calls = self.run_script("--instance", "2", "ui")
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertIn("exec autoflash-beken-emu-2 ", calls)

    def test_an_instance_out_of_range_is_refused(self):
        for instance in ("0", "100", "x"):
            done, calls = self.run_script("--instance", instance, "device")
            self.assertEqual(done.returncode, 2, instance)
            self.assertIn("1-99", done.stderr)
            self.assertEqual(calls, "", instance)

    def test_the_page_is_on_a_port_no_espressif_emulator_takes(self):
        # 8080+N is the Espressif emulator N's page, 8088 the tool's own bridge.
        for args, port in ((("ui",), "8200"), (("--instance", "9", "ui"), "8209"),
                           (("--instance", "99", "ui"), "8299")):
            done, calls = self.run_script(*args, lease="1 2 192.0.2.60 openbeken-abcdef *")
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertIn(f"--listen 127.0.0.1:{port}", calls, args)

    def test_instances_go_up_to_99(self):
        done, calls = self.run_script("--instance", "99", "ui")
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertIn("exec autoflash-beken-emu-99 ", calls)

    def test_fresh_is_for_device_alone(self):
        done, calls = self.run_script("--fresh", "power", "on")
        self.assertEqual(done.returncode, 2)
        self.assertIn("--fresh is for device", done.stderr)
        self.assertEqual(calls, "")

    def test_instance_is_not_for_test(self):
        # test has no device of its own: the option would be dropped quietly.
        done, calls = self.run_script("--instance", "2", "test")
        self.assertEqual(done.returncode, 2)
        self.assertIn("--instance is not for test", done.stderr)
        self.assertEqual(calls, "")

    def test_the_old_spellings_are_gone(self):
        for args in (("reset",), ("ensure", "--rebuild"), ("--bogus", "device")):
            done, calls = self.run_script(*args)
            self.assertEqual(done.returncode, 2, args)
            self.assertIn("--instance N", done.stdout, args)
            self.assertEqual(calls, "", args)

    def test_an_earlier_checkouts_folders_are_moved_on_first_use(self):
        def old(tmp):
            Path(tmp, "captures/emulation/s61/autoflash-s61-2").mkdir(parents=True)
            Path(tmp, "captures/emulation/s61/autoflash-s61-2/flash.bin").write_bytes(b"device")
        done, _calls = self.run_script("--instance", "2", "ui", before=old)
        self.assertIn("s61/autoflash-s61-2 to beken/state-2", done.stderr)
        self.assertEqual(self.left, ["captures/emulation", "captures/emulation/beken",
                                     "captures/emulation/beken/state-2", "captures/emulation/beken/state-2/flash.bin"])

    def test_the_accounts_other_devices_go_to_its_stub_as_every_bekensim_devices_do(self):
        # emulator-room.sh's stub_others: tests/repo/test_emulator_room.py.
        self.assertIn('stub_others "$DEVICE_STATE"', SCRIPT.read_text(encoding="utf-8"))

    def ensure(self, rebuild=""):
        """What ensure() asks bekensim's image.sh."""
        function = re.search(r"^ensure\(\) \{.*?^\}", SCRIPT.read_text(encoding="utf-8"), re.S | re.M).group(0)
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "tools/bekensim").mkdir(parents=True)
            Path(tmp, "tools/bekensim/image.sh").write_text('#!/bin/sh\necho "bekensim image.sh $*"\n', encoding="utf-8")
            Path(tmp, "tools/bekensim/image.sh").chmod(0o755)
            script = f"set -u\nROOT={tmp} IMAGE=img rebuild={rebuild}\n{function}\nensure"
            done = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=60)
            self.assertEqual(done.returncode, 0, done.stderr)
            return done.stdout.splitlines()

    def test_its_image_is_bekensims(self):
        self.assertEqual(self.ensure(), ["bekensim image.sh ensure img"])

    def test_rebuild_reaches_image_sh(self):
        self.assertEqual(self.ensure("--rebuild"), ["bekensim image.sh ensure img --rebuild"])

    def test_its_image_is_autoflash_bekensim_emu_or_the_one_named(self):
        script = SCRIPT.read_text(encoding="utf-8")
        found = re.search(r"^IMAGE=.*\n", script, re.M).group(0)
        for given, image in (({}, "autoflash-bekensim-emu"), ({"AUTOFLASH_BEKENSIM_EMU_IMAGE": "mine"}, "mine")):
            env = {name: value for name, value in os.environ.items() if name != "AUTOFLASH_BEKENSIM_EMU_IMAGE"}
            done = subprocess.run(["bash", "-c", f"{found}echo $IMAGE"], capture_output=True,
                                  text=True, timeout=60, env={**env, **given})
            self.assertEqual(done.stdout.strip(), image, done.stderr)

    def run_with_image(self, *args):
        """beken-emu.sh ARGS, its image there already: what Docker was asked."""
        def before(tmp):
            Path(tmp, "captures/emulation/beken/firmwares").mkdir(parents=True)
            Path(tmp, "captures/emulation/beken/firmwares/Sonoff_S61s_EUPlug_WBBK_01P_V1.3.bin").touch()
            Path(tmp, "captures/dump.bin").touch()
            # Its home network there already, laid out as home_network makes it.
            Path(tmp, "bin", "docker").write_text(
                '#!/bin/sh\necho "$*" >> %s\ncase "$*" in\n'
                '  *IPRange*) echo 198.18.61.128/25 ;;\n  *Subnet*) echo 198.18.61.0/24 ;;\nesac\n' % Path(tmp, "calls"),
                encoding="utf-8")
        # The computer's room not waited for (wait_for_room).
        with mock.patch.dict(os.environ, {"AUTOFLASH_EMULATOR_MEMINFO": "/nonexistent"}):
            return self.run_script(*args, before=before)

    def test_the_device_runs_device_net_sh_on_bekensims_image(self):
        done, calls = self.run_with_image("device")
        run = next(line for line in calls.splitlines() if line.startswith("run -d"))
        self.assertIn("--entrypoint bash autoflash-bekensim-emu /work/tools/repo/device-net.sh", run)
        self.assertNotIn("DEVICE_ENGINE", run)

    def test_its_home_access_point_advertises_the_kind_given(self):
        done, calls = self.run_with_image("--wifi-security", "mixed", "device")
        run = next(line for line in calls.splitlines() if line.startswith("run -d"))
        self.assertIn("-e DEVICE_WIFI_SECURITY=mixed", run)
        done, calls = self.run_with_image("device")
        self.assertNotIn("DEVICE_WIFI_SECURITY", next(line for line in calls.splitlines() if line.startswith("run -d")))
        done, calls = self.run_with_image("--wifi-security", "open", "device")
        self.assertEqual((done.returncode, calls), (2, ""))
        self.assertIn("wpa2, mixed or wpa3 (the home Wi-Fi has a password)", done.stderr)

    def test_another_kind_is_for_device_alone(self):
        # As --fresh is: elsewhere it would be quietly ignored.
        for args in (("router", "off"), ("power", "on"), ("ui",)):
            done, calls = self.run_with_image("--wifi-security", "mixed", *args)
            self.assertEqual((done.returncode, calls), (2, ""), args)
            self.assertIn("--wifi-security is for device", done.stderr)

    def test_run_is_bekensim_on_the_dump(self):
        done, calls = self.run_with_image("run", "captures/dump.bin", "--trace-pc", "0x10000")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(len(calls.splitlines()), 1, calls)
        self.assertIn("--entrypoint bekensim", calls)
        self.assertTrue(calls.strip().endswith(
            "autoflash-bekensim-emu /work/captures/dump.bin --with-boot -chip BK7238 --only-uart --trace-pc 0x10000"),
            calls)
        self.assertEqual(calls.count("--entrypoint"), 1, "bekensim's alone, not python as well")

    def test_python_is_given_on_bekensims_image_which_runs_none(self):
        done, calls = self.run_with_image("python", "-c", "pass")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("--entrypoint python", calls)
        self.assertTrue(calls.strip().endswith("autoflash-bekensim-emu -c pass"), calls)

    def test_test_is_bekensims_own_tests_as_the_esp8266_emulator_runs_them(self):
        def before(tmp):
            script = Path(tmp, "tools/espressif/emulator/esp8266/esp8266-emu.sh")
            script.parent.mkdir(parents=True)
            script.write_text('#!/bin/sh\necho "esp8266-emu.sh $*" >> %s\n' % Path(tmp, "calls"), encoding="utf-8")
            script.chmod(0o755)
        for args, asked in ((("test", "gpio_button"), "esp8266-emu.sh test gpio_button\n"),
                            (("--rebuild", "test"), "esp8266-emu.sh --rebuild test\n")):
            done, calls = self.run_script(*args, before=before)
            self.assertEqual((done.returncode, calls), (0, asked), done.stderr)


@unittest.skipIf(shutil.which("bash") is None or shutil.which("git") is None, "no bash or git")
class ComputerApiTests(unittest.TestCase):
    """The computer's readouts go to the API's own code in a container beside
    the device, one a device, so both sides of a readout are seen here; with
    --no-api, kept unsent. Docker a fake that says what it was asked."""

    def run_computer(self, *options, api_running=False, readout_url=None, ota_base=None):
        with tempfile.TemporaryDirectory() as tmp:
            checkout(tmp)
            shutil.copy2(ROOT / "tools/beken/emulator/computer.sh", Path(tmp, "tools/beken/emulator/computer.sh"))
            git = ["git", "-C", tmp, "-c", "user.name=t", "-c", "user.email=t@example.com"]
            subprocess.run([*git, "init", "--quiet"], check=True)
            subprocess.run([*git, "add", "."], check=True)
            state = Path(tmp, "captures/emulation/beken/state")
            state.mkdir(parents=True)
            (state / "ca.crt").write_text("ca\n", encoding="utf-8")
            calls = Path(tmp, "calls")
            Path(tmp, "bin").mkdir()
            Path(tmp, "bin", "docker").write_text(
                '#!/bin/sh\necho "$*" >> %s\n'
                'case "$*" in\n'
                '  "run -d "*) echo "with AUTOFLASH_LOCAL_OTA_BASE=$AUTOFLASH_LOCAL_OTA_BASE" >> %s ;;\n'
                '  "network inspect -f {{range .IPAM.Config}}{{.IPRange}}{{end}} "*) echo 198.18.61.128/25 ;;\n'
                '  "network inspect -f {{range .IPAM.Config}}{{.Subnet}}{{end}} "*) echo 198.18.61.0/24 ;;\n'
                '  "ps -q --filter name=^autoflash-beken-emu-api$") %s ;;\n'
                '  "logs "*) echo "API on 0.0.0.0:8080" ;;\n'
                '  "inspect --type container -f {{.State.Running}} "*) echo true ;;\n'
                # The device runs a while: the watcher's last calls come after the script's.
                '  "wait "*) sleep 1 ;;\n'
                '  "inspect --type container -f {{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}} "*) echo 192.0.2.7 ;;\n'
                'esac\n' % (calls, calls, "echo abc123" if api_running else ":"), encoding="utf-8")
            Path(tmp, "bin", "docker").chmod(0o755)
            done = subprocess.run(["bash", str(Path(tmp, SCRIPT.relative_to(ROOT))), *options, "computer", "x.py"],
                                  capture_output=True, text=True, timeout=60,
                                  env={**{name: value for name, value in os.environ.items()
                                          if name not in ("AUTOFLASH_READOUT_URL", "AUTOFLASH_LOCAL_OTA_BASE")},
                                       "PATH": f"{tmp}/bin:{os.environ['PATH']}",
                                       **({"AUTOFLASH_READOUT_URL": readout_url} if readout_url else {}),
                                       **({"AUTOFLASH_LOCAL_OTA_BASE": ota_base} if ota_base else {})})
            self.assertEqual(done.returncode, 0, done.stderr)
            asked = calls.read_text(encoding="utf-8").splitlines()
            started = next((n for n, line in enumerate(asked)
                            if line.startswith("run -d --name autoflash-beken-emu-api")), None)
            if started is not None:
                # The API's watcher (local_api_goes_with) runs on after the script,
                # calling docker, which writes here: the folder, taken away while it
                # still did, was not empty. Its last call is the API's removal - after
                # the start, as the script removes one left from before it starts one.
                def removed() -> bool:
                    after = calls.read_text(encoding="utf-8").splitlines()[started + 1:]
                    return "rm -f autoflash-beken-emu-api" in after
                deadline = time.monotonic() + 30
                while not removed() and time.monotonic() < deadline:
                    time.sleep(0.05)
                self.assertTrue(removed())
            return asked, next(line for line in asked if line.startswith("run --rm -i"))

    def test_by_default_its_readouts_go_to_the_api_beside_the_device(self):
        asked, computer = self.run_computer()
        api = next(line for line in asked if line.startswith("run -d --name autoflash-beken-emu-api"))
        self.assertIn("--network autoflash-beken-emu ", api)
        self.assertIn("node /website/api/local.mjs 0.0.0.0 8080 /api", api)
        self.assertIn("-e AUTOFLASH_READOUT_URL=http://192.0.2.7:8080/v1/readout", computer)
        # An offer's files sent as links are fetched from the device's stub, on the router.
        self.assertIn("with AUTOFLASH_LOCAL_OTA_BASE=http://198.18.61.1", asked)

    def test_an_ota_base_given_is_where_the_api_fetches_offered_files(self):
        asked, _ = self.run_computer(ota_base="http://192.0.2.9:8088")
        self.assertIn("with AUTOFLASH_LOCAL_OTA_BASE=http://192.0.2.9:8088", asked)

    def test_a_second_computer_finds_the_first_ones_api(self):
        # One a device: a second readout finds the first's, as on the website.
        asked, computer = self.run_computer(api_running=True)
        self.assertFalse([line for line in asked if line.startswith("run -d")])
        self.assertIn("-e AUTOFLASH_READOUT_URL=http://192.0.2.7:8080/v1/readout", computer)

    def test_the_computer_starts_as_root_with_the_air_the_router_and_its_rights(self):
        _, computer = self.run_computer()
        state = "captures/emulation/beken/state"
        self.assertIn("--user 0:0", computer)
        self.assertIn("--cap-add NET_ADMIN", computer)
        self.assertRegex(computer, rf"-v \S+/{state}/joins:/device/joins")
        self.assertIn(f"-e HOST_UID={os.getuid()} -e HOST_GID={os.getgid()}", computer)
        self.assertRegex(computer, rf"-v \S+/{state}/air:/device/air:ro")
        self.assertRegex(computer, rf"-v \S+/{state}/router:/device/router -e AUTOFLASH_EMULATOR_ROUTER=/device/router")

    def test_a_readout_address_given_is_where_its_readouts_go(self):
        # As unattended-test.sh takes it: the attended suite's api_down scenarios.
        for options in ((), ("--no-api",)):
            with self.subTest(options=options):
                _, computer = self.run_computer(*options, readout_url="http://127.0.0.1:9/v1/readout")
                self.assertIn("-e AUTOFLASH_READOUT_URL=http://127.0.0.1:9/v1/readout ", computer)

    def test_no_api_keeps_its_readouts_unsent(self):
        asked, computer = self.run_computer("--no-api")
        self.assertFalse([line for line in asked if "local.mjs" in line])
        self.assertIn("-e AUTOFLASH_READOUT_URL= ", computer)


@unittest.skipIf(shutil.which("bash") is None, "no bash")
class ToolSettingsTests(unittest.TestCase):
    """A tool's settings (a research tool's DISPATCH, SSID, ...) are
    the NAME=VALUE arguments python and run are given first, as env takes them.
    Nothing else of the environment reaches the container: a SERVER or PASS set
    in a shell for something else once did, and changed what a tool did."""

    def docker(self, *args, **env):
        """What beken-emu.sh ARGS, run with ENV, gives the container: its
        settings (each -e but the script's own dump) and its command."""
        with tempfile.TemporaryDirectory() as tmp:
            checkout(tmp)
            firmwares = Path(tmp, "captures/emulation/beken/firmwares")
            firmwares.mkdir(parents=True)
            Path(firmwares, "Sonoff_S61s_EUPlug_WBBK_01P_V1.3.bin").touch()
            Path(tmp, "bin").mkdir()
            Path(tmp, "bin", "docker").write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n', encoding="utf-8")
            Path(tmp, "bin", "docker").chmod(0o755)
            done = subprocess.run(["bash", str(Path(tmp, SCRIPT.relative_to(ROOT))), *args], capture_output=True,
                                  text=True, timeout=60, cwd=tmp,
                                  env={**os.environ, **env, "AUTOFLASH_BEKENSIM_EMU_IMAGE": "img",
                                       "PATH": f"{tmp}/bin:{os.environ['PATH']}"})
        self.assertEqual(done.returncode, 0, done.stderr)
        given = done.stdout.splitlines()
        image = given.index("img")
        settings = [given[i + 1] for i in range(image) if given[i] == "-e"]
        settings.remove("AUTOFLASH_BEKEN_EMU_DUMP=/opt/beken-emulator/firmwares/Sonoff_S61s_EUPlug_WBBK_01P_V1.3.bin")
        return settings, given[image + 1:]

    def test_a_setting_reaches_the_tool(self):
        self.assertEqual(self.docker("python", "DISPATCH=http://192.0.2.1:80", "tool.py"),
                         (["DISPATCH=http://192.0.2.1:80"], ["tool.py"]))

    def test_one_set_empty_arrives_empty(self):
        # A setting given empty is not its default (a research tool's DISPATCH=, say).
        self.assertEqual(self.docker("python", "DISPATCH=", "tool.py"), (["DISPATCH="], ["tool.py"]))

    def test_several_arrive_in_order_spaces_and_all(self):
        self.assertEqual(self.docker("python", "SSID=My Net", "PASS=a=b", "SECS=40", "tool.py"),
                         (["SSID=My Net", "PASS=a=b", "SECS=40"], ["tool.py"]))

    def test_none_given_none_passed(self):
        self.assertEqual(self.docker("python", "tool.py"), ([], ["tool.py"]))

    def test_the_environment_does_not_reach_the_tool(self):
        self.assertEqual(self.docker("python", "SECS=5", "tool.py", SERVER="x", PASS="x", DISPATCH="x"),
                         (["SECS=5"], ["tool.py"]))

    def test_one_after_the_tool_is_the_tools_argument(self):
        self.assertEqual(self.docker("python", "tool.py", "SECS=5"), ([], ["tool.py", "SECS=5"]))
        self.assertEqual(self.docker("python", "-c", "x=1", "Y=2"), ([], ["-c", "x=1", "Y=2"]))
        self.assertEqual(self.docker("python", "SECS=5", "-c", "x=1"), (["SECS=5"], ["-c", "x=1"]))

    def test_a_setting_given_wins_over_the_scripts_own(self):
        # A dump of your own, in place of the public one the script names.
        settings, _command = self.docker("python", "AUTOFLASH_BEKEN_EMU_DUMP=/work/captures/own.bin", "tool.py")
        self.assertEqual(settings, ["AUTOFLASH_BEKEN_EMU_DUMP=/work/captures/own.bin"])

    def test_run_takes_them_before_its_dump(self):
        dump = "captures/emulation/beken/firmwares/Sonoff_S61s_EUPlug_WBBK_01P_V1.3.bin"
        settings, command = self.docker("run", "BK_MONITOR_RX=1", "SECS=", dump, "--wifi-peer", "auto", "X=1",
                                        PINS="0 2")
        self.assertEqual(settings, ["BK_MONITOR_RX=1", "SECS="])
        self.assertTrue(command[0].endswith("/" + dump), command)
        self.assertEqual(command[1:], ["--with-boot", "-chip", "BK7238", "--only-uart", "--wifi-peer", "auto", "X=1"])

    def test_run_without_a_dump_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            checkout(tmp)
            done = subprocess.run(["bash", str(Path(tmp, SCRIPT.relative_to(ROOT))), "run", "SECS=5"],
                                  capture_output=True, text=True, timeout=60, cwd=tmp)
        self.assertEqual(done.returncode, 2)
        self.assertIn("run needs a dump", done.stderr)


if __name__ == "__main__":
    unittest.main()
