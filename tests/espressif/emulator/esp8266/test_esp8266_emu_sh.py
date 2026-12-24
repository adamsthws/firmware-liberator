"""esp8266-emu.sh: what it runs in the image, as whom, on what network, and
what it refuses - with a stand-in for docker that answers the image's label
and records each run."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from tests.espressif.emulator.esp8266.test_flash import APP, donor
from tools.espressif import esp8266_stores as stores
from tools.espressif.emulator.esp8266 import flash


def built(instance: int = 4) -> bytes:
    """A test flash as flash.py builds it for an instance (the tests' 4), from
    made-up files."""
    return flash.built(donor(), APP, flash.made_up(instance))

ROOT = Path(__file__).resolve().parents[4]
SCRIPT = ROOT / "tools" / "espressif" / "emulator" / "esp8266" / "esp8266-emu.sh"
IMAGE_SH = ROOT / "tools" / "bekensim" / "image.sh"

FAKE_DOCKER = """#!/bin/bash
# The image is labelled with the checkout's tag, made for the processor Docker
# runs, and the device's network is there, laid out as a home network; every
# other call is recorded.
case "$*" in
    "version -f {{.Server.Arch}}"|"image inspect -f {{.Architecture}} "*) echo amd64; exit 0 ;;
    "image inspect "*) echo "$FAKE_TAG"; exit 0 ;;
esac
case "$*" in
    *IPRange*) echo 198.18.61.128/25; exit 0 ;;
    *Subnet*) echo 198.18.61.0/24; exit 0 ;;
    *'len .Containers'*) echo 0; exit 0 ;;
esac
printf '%s\\n' "$*" >> "$FAKE_LOG"
"""
# The Python with `cryptography` (AUTOFLASH_PY): each call recorded.
FAKE_PY = """#!/bin/bash
[ "$1" = -c ] && exit 0
printf 'py %s\\n' "$*" >> "$FAKE_LOG"
"""


@unittest.skipUnless(shutil.which("bash") and shutil.which("sha256sum"), "needs bash and sha256sum")
class Esp8266EmuTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder)
        bin_dir = self.folder / "bin"
        bin_dir.mkdir()
        docker = bin_dir / "docker"
        docker.write_text(FAKE_DOCKER, encoding="utf-8")
        docker.chmod(0o755)
        python = bin_dir / "python"
        python.write_text(FAKE_PY, encoding="utf-8")
        python.chmod(0o755)
        self.log = self.folder / "docker.log"
        tag = subprocess.run(["bash", str(IMAGE_SH), "tag"], check=True, capture_output=True, text=True).stdout.strip()
        self.captures = self.folder / "captures"
        self.env = {**{k: v for k, v in os.environ.items() if k != "EMU_MAX_INSNS"},
                    "PATH": f"{bin_dir}:{os.environ['PATH']}", "FAKE_TAG": tag, "FAKE_LOG": str(self.log),
                    "AUTOFLASH_CAPTURES": str(self.captures), "AUTOFLASH_PY": str(python)}
        # A flash to run, under the checkout as the container sees only that.
        self.inside = Path(tempfile.mkdtemp(dir=ROOT, prefix=".test-esp8266-emu-"))
        self.addCleanup(shutil.rmtree, self.inside)
        self.flash = self.inside / "flash.bin"
        self.flash.write_bytes(b"\xff" * 16)
        # The stub's CA, as esp8266-emu.sh flash makes it.
        self.ca = self.captures / "emulation" / "esp8266" / "stub-cloud"
        self.ca.mkdir(parents=True)
        for name in ("ca.crt", "ca.key"):
            (self.ca / name).write_text(name, encoding="utf-8")

    def emu(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(["bash", str(SCRIPT), *args], env=self.env, capture_output=True, text=True,
                              timeout=60, stdin=subprocess.DEVNULL)

    def runs(self) -> list[str]:
        return self.log.read_text(encoding="utf-8").splitlines() if self.log.exists() else []

    def test_run_boots_the_flash_from_its_loader_on_no_network_as_you(self):
        done = self.emu("run", str(self.flash), "--control", "0")
        self.assertEqual(done.returncode, 0, done.stderr)
        user = f"{os.getuid()}:{os.getgid()}"
        work = f"/work/{self.flash.relative_to(ROOT)}"
        self.assertEqual(self.runs(), [f"run --rm --init --name autoflash-esp8266-emu --network none -u {user} "
                                       f"-v {ROOT}:/work -w /work autoflash-bekensim-emu bekensim {work} "
                                       f"-chip ESP8266 --with-boot --only-uart --otp-mac 12:34:56:e3:8e:00 "
                                       "--control 0"])

    def test_a_device_starts_on_its_home_network_from_its_kept_flash(self):
        self.flash.write_bytes(built())
        done = self.emu("--instance", "4", "device", str(self.flash))
        self.assertEqual(done.returncode, 0, done.stderr)
        state = self.captures / "emulation" / "esp8266" / "state-4"
        self.assertEqual((state / "flash.bin").read_bytes(), self.flash.read_bytes())
        run = next(line for line in self.runs() if line.startswith("run -d"))
        for part in ("--name autoflash-esp8266-emu-4 --network autoflash-esp8266-emu-4 --cap-add NET_ADMIN "
                     "--device /dev/net/tun", f"-v {ROOT}:/work:ro", f"-v {state}:/state",
                     "-e DEVICE_FAMILY=esp8266", "-e DEVICE_FLASH=/state/flash.bin",
                     "-e DEVICE_SSID=home-wifi", "-e DEVICE_PASSWORD=made-up-password",
                     "-e DEVICE_OTP_MAC=12:34:56:e3:8e:04",
                     "--entrypoint bash autoflash-bekensim-emu /work/tools/repo/device-net.sh"):
            self.assertIn(part, run)
        self.assertIn("its router at 198.18.61.1", done.stderr)
        self.assertNotIn("DEVICE_WIFI_SECURITY", run)            # WPA2, bekensim's default
        # Its stub's leaf, for that router, under the CA its flash trusts.
        self.assertEqual((state / "stub-cloud" / "ca.crt").read_text(encoding="utf-8"), "ca.crt")
        self.assertIn(f"py -I {ROOT}/tools/ewelink/stub_cloud/make_ca.py --out-dir {state}/stub-cloud --rsa "
                      "--router-ip 198.18.61.1", self.runs())
        # Its record at the stub, from its flash.
        self.assertEqual(json.loads((state / "stub-device.json").read_text(encoding="utf-8"))["deviceid"],
                         flash.made_up(4).deviceid)
        # Its runs by hand sent as an ESP8266's, its device unnamed but by
        # AUTOFLASH_ESP8266_EMU_FLASH_DEVICE, as the Beken emulator's
        # (emulator_stats.MANUAL_DEVICES gives the family's); the station on its own network
        # joining whatever it raises until a computer starts (emulated_computer),
        # as helper_check.py, which starts none, needs.
        self.assertEqual(json.loads((state / "emulator-stats.json").read_text(encoding="utf-8")),
                         {"family": "esp8266", "device": "", "cloud": "stub"})
        self.assertTrue((state / "joins").read_text(encoding="utf-8").startswith("join "))
        # Started again, it carries on from the flash it kept, not the one given.
        (state / "flash.bin").write_bytes(b"written by the device")
        self.assertEqual(self.emu("--instance", "4", "device", str(self.flash)).returncode, 0)
        self.assertEqual((state / "flash.bin").read_bytes(), b"written by the device")
        # --fresh: the device as new.
        self.assertEqual(self.emu("--instance", "4", "--fresh", "device", str(self.flash)).returncode, 0)
        self.assertEqual((state / "flash.bin").read_bytes(), self.flash.read_bytes())

    def test_a_device_taken_for_another_kind_is_named_so_at_its_stub(self):
        # The S20 on the S26R2's app (check.py): its account names its product S20.
        self.flash.write_bytes(built())
        self.env["AUTOFLASH_ESP8266_EMU_FLASH_DEVICE"] = "sonoff-s20"
        done = self.emu("--instance", "4", "device", str(self.flash))
        self.assertEqual(done.returncode, 0, done.stderr)
        state = self.captures / "emulation" / "esp8266" / "state-4"
        self.assertEqual(json.loads((state / "stub-device.json").read_text(encoding="utf-8"))["productModel"], "S20")
        self.assertEqual(json.loads((state / "emulator-stats.json").read_text(encoding="utf-8"))["device"], "sonoff-s20")

    def test_the_power_switch_and_the_router_are_its_state_files(self):
        # As the Beken emulator's (device_switch), which the supervisor follows.
        state = self.captures / "emulation" / "esp8266" / "state-4"
        state.mkdir(parents=True)
        for args, name, written in ((("power", "off"), "power", "off\n"), (("power", "on"), "power", "on\n"),
                                    (("router", "off"), "router", "off\n"),
                                    (("router", "on", "new-pass-1"), "router", "on new-pass-1\n")):
            done = self.emu("--instance", "4", *args)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual((state / name).read_text(encoding="utf-8"), written, args)
        self.assertEqual(self.runs(), [], "nothing asked of Docker")
        done = self.emu("--instance", "4", "power", "half")
        self.assertEqual(done.returncode, 2)
        self.assertIn("power off, on or cycle", done.stderr)

    def test_no_api_is_for_computer_alone(self):
        done = self.emu("--no-api", "device", str(self.flash))
        self.assertEqual(done.returncode, 2)
        self.assertIn("--no-api is for computer", done.stderr)

    def test_a_computer_with_no_device_running_is_refused(self):
        done = self.emu("--instance", "4", "computer")
        self.assertEqual(done.returncode, 1)
        self.assertIn("No device yet: start it first (esp8266-emu.sh --instance 4 device)", done.stderr)

    def test_a_flash_made_for_another_instances_chip_is_refused(self):
        # A real chip's MAC and its flash's never differ.
        self.flash.write_bytes(built(3))
        done = self.emu("--instance", "4", "device", str(self.flash))
        self.assertEqual(done.returncode, 1)
        self.assertIn("autoflash-esp8266-emu-4: its flash was made for another instance's chip", done.stderr)
        self.assertIn("esp8266-emu.sh --instance 4 flash builds this one's", done.stderr)
        state = self.captures / "emulation" / "esp8266" / "state-4"
        self.assertIn("not instance 4's chip's (12:34:56:e3:8e:04)", (state / "stub.log").read_text(encoding="utf-8"))
        self.assertFalse((state / "stub-device.json").exists())
        self.assertFalse(any(line.startswith("run -d") for line in self.runs()))

    def test_a_devices_default_flash_is_its_instances(self):
        done = self.emu("--instance", "4", "device")
        self.assertEqual(done.returncode, 2)
        self.assertIn("emulation/esp8266/flash-4.bin: no such flash (esp8266-emu.sh --instance 4 flash builds",
                      done.stderr)

    def test_a_command_goes_to_the_running_devices_control_port(self):
        self.assertEqual(self.emu("--instance", "4", "control", "router", "off").returncode, 0)
        recorded = "\n".join(self.runs())   # its program has lines of its own
        self.assertTrue(recorded.startswith("exec -i autoflash-esp8266-emu-4 python3 -I -c "), recorded)
        self.assertTrue(recorded.endswith(" 7000 router off"), recorded)

    def test_a_limit_on_the_runs_length_is_passed_on(self):
        self.env["EMU_MAX_INSNS"] = "1000"
        self.assertEqual(self.emu("run", str(self.flash)).returncode, 0)
        self.assertIn("run --rm --init -e EMU_MAX_INSNS=1000 --name autoflash-esp8266-emu ", self.runs()[0])

    def test_an_instance_has_a_container_of_its_own(self):
        self.assertEqual(self.emu("--instance", "3", "run", str(self.flash)).returncode, 0)
        self.assertIn("--name autoflash-esp8266-emu-3 ", self.runs()[0])
        self.assertEqual(self.emu("--instance", "3", "stop").returncode, 0)
        self.assertEqual(self.runs()[1], "stop -t 30 autoflash-esp8266-emu-3")
        self.assertIn("network rm autoflash-esp8266-emu-3", self.runs())
        for wrong in ("0", "100", "x"):
            with self.subTest(instance=wrong):
                done = self.emu("--instance", wrong, "run", str(self.flash))
                self.assertEqual(done.returncode, 2)
                self.assertIn("--instance needs a number, 1-99", done.stderr)

    def test_a_flash_outside_the_checkout_or_missing_is_refused(self):
        outside = self.folder / "flash.bin"
        outside.write_bytes(b"\xff")
        done = self.emu("run", str(outside))
        self.assertEqual(done.returncode, 2)
        self.assertIn("not under this checkout", done.stderr)
        done = self.emu("run", str(self.inside / "none.bin"))
        self.assertEqual(done.returncode, 2)
        self.assertIn("esp8266-emu.sh flash builds the test one", done.stderr)
        self.assertEqual(self.runs(), [])

    def test_test_runs_the_forks_unit_tests_beside_the_firmware_they_read(self):
        firmwares = self.folder / "captures" / "emulation" / "esp8266" / "firmwares"
        firmwares.mkdir(parents=True)
        for name in ("BK7238_Tuya_IHSENO_HAZ_IR_V3_T1-3S_0.0.5.bin", "BK7231N_Tuya_LSC_GLS_A60_CBLC5_1.6.0.bin",
                     "OpenBK7252_QIO_1.18.300.bin", "BK7231T_Tuya_1G_Switch_WB3S-IPEX_1.0.4.bin",
                     "BK7231Q_Tuya_MOES_Relay_WA2_1.1.3.bin"):
            (firmwares / name).touch()
        done = self.emu("test", "esp8266_rom")
        self.assertEqual(done.returncode, 0, done.stderr)
        run = self.runs()[0]
        self.assertIn(f"-w /work -v {firmwares}:/firmwares:ro autoflash-bekensim-emu unittests esp8266_rom",
                      run)

    def test_test_fetches_the_firmware_missing_from_upstream_first(self):
        git = Path(self.env["PATH"].split(":")[0]) / "git"
        git.write_text('#!/bin/bash\nprintf \'git %s\\n\' "$*" >> "$FAKE_LOG"\n[ "$3" = fetch ] && exit 1\nexit 0\n',
                       encoding="utf-8")
        git.chmod(0o755)
        done = self.emu("test")
        self.assertNotEqual(done.returncode, 0)   # the fetch failed: nothing run
        sparse = next(line for line in self.runs() if "sparse-checkout" in line)
        self.assertIn("/firmwares/OpenBK7252_QIO_1.18.300.bin", sparse)
        self.assertIn("https://github.com/openshwprojects/BekenEmulator.git",
                      next(line for line in self.runs() if "remote add" in line))
        self.assertFalse(any("unittests" in line for line in self.runs()))

    def test_a_device_with_no_sonoff_app_starts_with_no_record_at_the_stub(self):
        # A flash already converted: nothing to read the account record from.
        converted = bytearray(built())
        converted[flash.USER1:flash.USER1 + flash.SLOT_LIMIT] = b"\xe9" + b"\xff" * (flash.SLOT_LIMIT - 1)
        self.flash.write_bytes(bytes(converted))
        done = self.emu("--instance", "4", "device", str(self.flash))
        self.assertEqual(done.returncode, 0, done.stderr)
        state = self.captures / "emulation" / "esp8266" / "state-4"
        self.assertFalse((state / "stub-device.json").exists())
        self.assertFalse((state / "stub-device.json.part").exists())
        self.assertIn("no Sonoff app", (state / "stub.log").read_text(encoding="utf-8"))
        self.assertTrue(any(line.startswith("run -d") for line in self.runs()))

    def test_a_record_that_cannot_be_read_otherwise_stops_the_device(self):
        # A Sonoff app whose factory record lacks its model: not a flash with
        # no record, but one this cannot read.
        out = bytearray(built())
        key = stores.find_key(out[flash.USER1:flash.USER1 + flash.SLOT_LIMIT],
                              out[stores.SETTINGS[0]:stores.SETTINGS[0] + stores.SECTOR])
        factory = stores.read(out[stores.FACTORY[0]:stores.FACTORY[0] + stores.SECTOR], key)
        del factory["device_model"]
        for at in stores.FACTORY:
            out[at:at + stores.SECTOR] = stores.written(factory, key)
        self.flash.write_bytes(bytes(out))
        done = self.emu("--instance", "4", "device", str(self.flash))
        self.assertEqual(done.returncode, 1)
        self.assertIn("autoflash-esp8266-emu-4: its record at the stub could not be read from its flash", done.stderr)
        state = self.captures / "emulation" / "esp8266" / "state-4"
        self.assertIn("KeyError: 'device_model'", (state / "stub.log").read_text(encoding="utf-8"))
        self.assertFalse((state / "stub-device.json").exists())
        self.assertFalse((state / "stub-device.json.part").exists())
        self.assertFalse(any(line.startswith("run -d") for line in self.runs()))

    def test_a_devices_stub_lists_the_accounts_other_devices_given_and_none_after(self):
        # As the Beken emulator's (emulator-room.sh stub_others): an attended
        # readout of every device in an account.
        self.flash.write_bytes(built())
        state = self.captures / "emulation" / "esp8266" / "state-4"
        listed = self.folder / "mixed.json"
        listed.write_text("[1]", encoding="utf-8")
        self.env["AUTOFLASH_EMU_STUB_OTHERS"] = str(listed)
        self.assertEqual(self.emu("--instance", "4", "device", str(self.flash)).returncode, 0)
        self.assertEqual((state / "stub-others.json").read_text(encoding="utf-8"), "[1]")
        del self.env["AUTOFLASH_EMU_STUB_OTHERS"]
        self.assertEqual(self.emu("--instance", "4", "device", str(self.flash)).returncode, 0)
        self.assertFalse((state / "stub-others.json").exists(), "an earlier start's cleared")

    def test_a_devices_home_access_point_advertises_the_kind_given(self):
        self.flash.write_bytes(built())
        done = self.emu("--instance", "4", "--wifi-security", "mixed", "device", str(self.flash))
        self.assertEqual(done.returncode, 0, done.stderr)
        run = next(line for line in self.runs() if line.startswith("run -d"))
        self.assertIn("-e DEVICE_WIFI_SECURITY=mixed", run)
        done = self.emu("--instance", "4", "--wifi-security", "open", "device", str(self.flash))
        self.assertEqual(done.returncode, 2)
        self.assertIn("wpa2, mixed or wpa3 (the home Wi-Fi has a password)", done.stderr)

    def test_a_kind_is_for_device_alone(self):
        # As --fresh is: elsewhere it would be quietly ignored.
        for args in (("router", "off"), ("power", "on"), ("stop",)):
            done = self.emu("--instance", "4", "--wifi-security", "mixed", *args)
            self.assertEqual(done.returncode, 2, args)
            self.assertIn("--wifi-security is for device", done.stderr)
            self.assertEqual(self.runs(), [], args)

    def test_a_device_with_no_ca_made_is_refused(self):
        shutil.rmtree(self.ca)
        self.flash.write_bytes(built(0))
        done = self.emu("device", str(self.flash))
        self.assertEqual(done.returncode, 2)
        self.assertIn("no CA (esp8266-emu.sh flash makes it)", done.stderr)

    def test_flash_makes_the_ca_and_a_flash_trusting_it(self):
        # flash.py, which fetches its files, recorded and not run; the
        # script's own one-liners (a path resolved) run.
        python3 = Path(self.env["PATH"].split(":")[0]) / "python3"
        python3.write_text(f"#!/bin/bash\ncase \"$1 $2\" in \"-I -c\") exec {sys.executable} \"$@\" ;; esac\n"
                           "printf 'python3 %s\\n' \"$*\" >> \"$FAKE_LOG\"\n", encoding="utf-8")
        python3.chmod(0o755)
        out = self.inside / "built.bin"
        done = self.emu("flash", str(out))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.runs(), [f"py -I {ROOT}/tools/ewelink/stub_cloud/make_ca.py --out-dir {self.ca} --rsa",
                                       f"python3 -I {SCRIPT.parent}/flash.py --instance 0 --trust-ca {self.ca}/ca.crt "
                                       f"{out}"])
        # Another instance's, by default its own, and another Sonoff app's.
        app = self.inside / "user1.bin"
        app.write_bytes(b"\xea")
        self.env["AUTOFLASH_CAPTURES"] = str(self.inside / "captures")
        ca = self.inside / "captures" / "emulation" / "esp8266" / "stub-cloud"
        done = self.emu("--instance", "2", "flash", "--app", str(app))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.runs()[-1], f"python3 -I {SCRIPT.parent}/flash.py --instance 2 --app {app} "
                                          f"--trust-ca {ca}/ca.crt {ca.parent}/flash-2.bin")
        # The device asked for: its own Sonoff app (flash.py --device).
        self.env["AUTOFLASH_ESP8266_EMU_FLASH_DEVICE"] = "sonoff-s26"
        done = self.emu("--instance", "2", "flash")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.runs()[-1], f"python3 -I {SCRIPT.parent}/flash.py --instance 2 --device sonoff-s26 "
                                          f"--trust-ca {ca}/ca.crt {ca.parent}/flash-2.bin")
        done = self.emu("flash", "--app", str(self.inside / "none.bin"))
        self.assertEqual(done.returncode, 2)
        self.assertIn("--app needs a Sonoff app's file", done.stderr)
        # A firmware model's release, whatever device is asked for.
        done = self.emu("--instance", "2", "flash", "--model", "PSF-BLB-GL", "--user2")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.runs()[-1], f"python3 -I {SCRIPT.parent}/flash.py --instance 2 --model PSF-BLB-GL "
                                          f"--user2 --trust-ca {ca}/ca.crt {ca.parent}/flash-2.bin")
        done = self.emu("flash", "--model")
        self.assertEqual(done.returncode, 2)
        self.assertIn("--model needs a firmware model", done.stderr)
        # A readout's copy: its own app, whatever device is asked for.
        done = self.emu("--instance", "2", "flash", "--readout", str(self.flash))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.runs()[-1], f"python3 -I {SCRIPT.parent}/flash.py --instance 2 --readout {self.flash} "
                                          f"--trust-ca {ca}/ca.crt {ca.parent}/flash-2.bin")
        done = self.emu("flash", "--readout", str(self.inside / "none.bin"))
        self.assertEqual(done.returncode, 2)
        self.assertIn("--readout needs a readout's copy of the flash", done.stderr)
        # Sonoff's firmware in user2, and a boot.bin not probed: passed on as they are.
        done = self.emu("--instance", "2", "flash", "--user2", "--unprobed")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.runs()[-1], f"python3 -I {SCRIPT.parent}/flash.py --instance 2 --device sonoff-s26 "
                                          f"--user2 --unprobed --trust-ca {ca}/ca.crt {ca.parent}/flash-2.bin")
        done = self.emu("--instance", "2", "flash", "--readout", str(self.flash), "--unprobed", str(self.inside / "o.bin"))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.runs()[-1], f"python3 -I {SCRIPT.parent}/flash.py --instance 2 --readout {self.flash} "
                                          f"--unprobed --trust-ca {ca}/ca.crt {self.inside}/o.bin")

    def test_instances_can_share_one_chip(self):
        # AUTOFLASH_ESP8266_EMU_CHIP: instance 3's chip for instance 4, its
        # OTP's MAC and the identity its flash is built and read by; its
        # container, network and state its own.
        # flash.py's build recorded, not run, as in the test above; the rest real.
        python3 = Path(self.env["PATH"].split(":")[0]) / "python3"
        python3.write_text(f"#!/bin/bash\ncase \"$*\" in *--trust-ca*) ;; *) exec {sys.executable} \"$@\" ;; esac\n"
                           "printf 'python3 %s\\n' \"$*\" >> \"$FAKE_LOG\"\n", encoding="utf-8")
        python3.chmod(0o755)
        self.env.update(AUTOFLASH_ESP8266_EMU_CHIP="3", AUTOFLASH_CAPTURES=str(self.inside / "captures"))
        done = self.emu("--instance", "4", "flash")
        self.assertEqual(done.returncode, 0, done.stderr)
        ca = self.inside / "captures" / "emulation" / "esp8266" / "stub-cloud"
        self.assertEqual(self.runs()[-1], f"python3 -I {SCRIPT.parent}/flash.py --instance 3 --trust-ca {ca}/ca.crt "
                                          f"{ca.parent}/flash-4.bin")
        self.env["AUTOFLASH_CAPTURES"] = str(self.captures)
        self.flash.write_bytes(built(3))
        done = self.emu("--instance", "4", "device", str(self.flash))
        self.assertEqual(done.returncode, 0, done.stderr)
        state = self.captures / "emulation" / "esp8266" / "state-4"
        self.assertEqual(json.loads((state / "stub-device.json").read_text(encoding="utf-8"))["deviceid"],
                         flash.made_up(3).deviceid)
        run = next(line for line in self.runs() if line.startswith("run -d"))
        for part in ("--name autoflash-esp8266-emu-4 --network autoflash-esp8266-emu-4 ", f"-v {state}:/state",
                     f"-e DEVICE_OTP_MAC={flash.otp_mac(3)}"):
            self.assertIn(part, run)
        self.assertEqual(self.emu("--instance", "4", "run", str(self.flash)).returncode, 0)
        self.assertIn("--name autoflash-esp8266-emu-4 ", self.runs()[-1])
        self.assertIn(f"--otp-mac {flash.otp_mac(3)}", self.runs()[-1])
        # The first instance's chip, 0, for another; never one that is no instance's.
        self.env["AUTOFLASH_ESP8266_EMU_CHIP"] = "0"
        self.assertEqual(self.emu("--instance", "4", "run", str(self.flash)).returncode, 0)
        self.assertIn(f"--otp-mac {flash.otp_mac(0)}", self.runs()[-1])
        for wrong in ("100", "x", "-1", "07"):
            with self.subTest(chip=wrong):
                self.env["AUTOFLASH_ESP8266_EMU_CHIP"] = wrong
                done = self.emu("--instance", "4", "run", str(self.flash))
                self.assertEqual(done.returncode, 2)
                self.assertIn("AUTOFLASH_ESP8266_EMU_CHIP needs an instance's number, 0-99", done.stderr)

    def test_upgrade_offers_the_files_and_sends_the_command(self):
        one, two = self.inside / "one.bin", self.inside / "two.bin"
        one.write_bytes(b"one")
        two.write_bytes(b"two")
        done = self.emu("--instance", "4", "upgrade", str(one), str(two), "9.0.0")
        self.assertEqual(done.returncode, 0, done.stderr)
        offered = self.captures / "emulation" / "esp8266" / "state-4" / "stub-update"
        self.assertEqual([(offered / name).read_bytes() for name in ("user1.bin", "user2.bin", "version")],
                         [b"one", b"two", b"9.0.0\n"])
        self.assertEqual(self.runs(), [f"exec -u {os.getuid()}:{os.getgid()} -e OPENSSL_CONF=/state/stub-cloud/openssl.cnf "
                                       "autoflash-esp8266-emu-4 python3 -I /work/tools/espressif/emulator/esp8266/upgrade.py "
                                       "198.18.61.1 /state/stub-cloud/ca.crt"])
        self.assertEqual(self.emu("upgrade", str(one), str(self.inside / "none.bin"), "9.0.0").returncode, 2)

    def test_switch_sends_the_device_the_apps_switch(self):
        self.assertEqual(self.emu("--instance", "4", "switch", "on").returncode, 0)
        self.assertEqual(self.runs(), [f"exec -u {os.getuid()}:{os.getgid()} -e OPENSSL_CONF=/state/stub-cloud/openssl.cnf "
                                       "autoflash-esp8266-emu-4 python3 -I /work/tools/espressif/emulator/esp8266/switch.py "
                                       "198.18.61.1 /state/stub-cloud/ca.crt on"])
        self.assertEqual(self.emu("switch").returncode, 2)

    def test_flash_writes_only_under_the_checkout(self):
        done = self.emu("flash", str(self.folder / "flash.bin"))
        self.assertEqual(done.returncode, 2)
        self.assertIn("not under this checkout", done.stderr)

    def test_with_no_command_it_says_what_it_does(self):
        done = self.emu()
        self.assertEqual(done.returncode, 2)
        self.assertIn("esp8266-emu.sh run [FLASH] [ARGS...]", done.stdout)
        self.assertIn("esp8266-emu.sh flash --readout COPY [--unprobed] [OUT]", done.stdout)
        self.assertIn("flash.py --sealed-for COPY", done.stdout)   # the chip a copy starts on as it is


@unittest.skipIf(shutil.which("bash") is None or shutil.which("git") is None, "no bash or git")
class ComputerTests(unittest.TestCase):
    """esp8266-emu.sh computer: the Beken emulator's computer
    (tools/beken/emulator/computer.sh), set up as both bekensim emulators'
    are (emulated_computer), on the device's network, trusting its stub's CA.
    Docker a fake that says what it was asked."""

    def run_computer(self, *options):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("tools/espressif/emulator/esp8266/esp8266-emu.sh", "tools/repo/emulator-room.sh",
                         "tools/repo/copy_checkout.py", "tools/bekensim/UPSTREAM"):
                Path(tmp, name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ROOT / name, Path(tmp, name))
            Path(tmp, "tools/bekensim/image.sh").write_text("#!/bin/sh\n", encoding="utf-8")
            Path(tmp, "tools/bekensim/image.sh").chmod(0o755)
            git = ["git", "-C", tmp, "-c", "user.name=t", "-c", "user.email=t@example.com"]
            subprocess.run([*git, "init", "--quiet"], check=True)
            subprocess.run([*git, "add", "."], check=True)
            state = Path(tmp, "captures/emulation/esp8266/state-4")
            (state / "stub-cloud").mkdir(parents=True)
            (state / "stub-cloud" / "ca.crt").write_text("ca\n", encoding="utf-8")
            calls = Path(tmp, "calls")
            Path(tmp, "bin").mkdir()
            Path(tmp, "bin", "docker").write_text(
                '#!/bin/sh\necho "$*" >> %s\n'
                'case "$*" in\n'
                '  "ps -q --filter name=^autoflash-esp8266-emu-4$") echo abc123 ;;\n'
                '  "network inspect -f {{range .IPAM.Config}}{{.IPRange}}{{end}} "*) echo 198.18.61.128/25 ;;\n'
                '  "network inspect -f {{range .IPAM.Config}}{{.Subnet}}{{end}} "*) echo 198.18.61.0/24 ;;\n'
                '  "logs "*) echo "API on 0.0.0.0:8080" ;;\n'
                '  "inspect --type container -f {{.State.Running}} "*) echo true ;;\n'
                '  "inspect --type container -f {{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}} "*) echo 192.0.2.7 ;;\n'
                'esac\n' % calls, encoding="utf-8")
            Path(tmp, "bin", "docker").chmod(0o755)
            done = subprocess.run(["bash", str(Path(tmp, "tools/espressif/emulator/esp8266/esp8266-emu.sh")),
                                   "--instance", "4", *options, "computer", "x.py"],
                                  capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL,
                                  env={**{name: value for name, value in os.environ.items()
                                          if name not in ("AUTOFLASH_READOUT_URL", "AUTOFLASH_CAPTURES")},
                                       "PATH": f"{tmp}/bin:{os.environ['PATH']}"})
            self.assertEqual(done.returncode, 0, done.stderr)
            asked = calls.read_text(encoding="utf-8").splitlines()
            if "--no-api" not in options:
                # The API's watcher outlives the script (emulator-room.sh's local_api_goes_with): its last
                # call is waited for, or it writes `calls` into the folder as it is removed (seen).
                deadline = time.monotonic() + 30
                while not self.api_gone(asked) and time.monotonic() < deadline:
                    time.sleep(0.05)
                    asked = calls.read_text(encoding="utf-8").splitlines()
                self.assertTrue(self.api_gone(asked), asked)
            joins = (state / "joins").read_text(encoding="utf-8")
            return asked, next(line for line in asked if line.startswith("run --rm -i")), joins, str(state)

    @staticmethod
    def api_gone(asked):
        """Whether the API's watcher has waited for the computer and removed the API: its last call."""
        waited = [at for at, line in enumerate(asked) if line.startswith("wait ")]
        return bool(waited) and "rm -f autoflash-esp8266-emu-4-api" in asked[waited[-1]:]

    def test_the_computer_is_the_beken_emulators_on_the_devices_network(self):
        _, computer, joins, state = self.run_computer("--no-api")
        for part in ("--network autoflash-esp8266-emu-4 ",
                     f"-v {state}/stub-cloud/ca.crt:/device/ca.crt:ro",
                     f"-v {state}/stub-cloud/openssl.cnf:/device/openssl.cnf:ro -e OPENSSL_CONF=/device/openssl.cnf",
                     f"-v {state}/power:/device/power -e AUTOFLASH_EMULATOR_POWER=/device/power",
                     f"-v {state}/joins:/device/joins", f"-v {state}/air:/device/air:ro",
                     "-e AUTOFLASH_EWELINK_API_BASE=https://198.18.61.1 --entrypoint bash",
                     "-e AUTOFLASH_NOT_READY_YET=1", "-e AUTOFLASH_READOUT_URL= ",
                     f"--user 0:0 -v {state}/work:/work -w /work autoflash-bekensim-emu "
                     "/work/tools/beken/emulator/computer.sh x.py"):
            self.assertIn(part, computer)
        # It starts on the home network: the station on the device's own leaves it.
        self.assertEqual(joins, "")

    def test_its_readouts_go_to_the_api_beside_the_device(self):
        asked, computer, _, _ = self.run_computer()
        api = next(line for line in asked if line.startswith("run -d --name autoflash-esp8266-emu-4-api"))
        self.assertIn("--network autoflash-esp8266-emu-4 ", api)
        self.assertIn("-e AUTOFLASH_READOUT_URL=http://192.0.2.7:8080/v1/readout", computer)


if __name__ == "__main__":
    unittest.main()
