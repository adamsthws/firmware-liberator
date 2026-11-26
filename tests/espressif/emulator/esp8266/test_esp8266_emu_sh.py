"""esp8266-emu.sh: what it runs in the image, as whom, on what network, and
what it refuses - with a stand-in for docker that answers the image's label
and records each run."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
SCRIPT = ROOT / "tools" / "espressif" / "emulator" / "esp8266" / "esp8266-emu.sh"
IMAGE_SH = ROOT / "tools" / "espressif" / "emulator" / "esp8266" / "image.sh"

FAKE_DOCKER = """#!/bin/bash
# The image is labelled with the checkout's tag; every other call is recorded.
if [ "$1" = image ] && [ "$2" = inspect ]; then echo "$FAKE_TAG"; exit 0; fi
printf '%s\\n' "$*" >> "$FAKE_LOG"
"""


@unittest.skipUnless(shutil.which("bash") and shutil.which("sha256sum") and shutil.which("realpath"),
                     "needs bash, sha256sum and realpath")
class Esp8266EmuTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder)
        bin_dir = self.folder / "bin"
        bin_dir.mkdir()
        docker = bin_dir / "docker"
        docker.write_text(FAKE_DOCKER, encoding="utf-8")
        docker.chmod(0o755)
        self.log = self.folder / "docker.log"
        tag = subprocess.run(["bash", str(IMAGE_SH), "tag"], check=True, capture_output=True, text=True).stdout.strip()
        self.env = {**{k: v for k, v in os.environ.items() if k != "EMU_MAX_INSNS"}, "PATH": f"{bin_dir}:{os.environ['PATH']}", "FAKE_TAG": tag,
                    "FAKE_LOG": str(self.log), "AUTOFLASH_CAPTURES": str(self.folder / "captures")}
        # A flash to run, under the checkout as the container sees only that.
        self.inside = Path(tempfile.mkdtemp(dir=ROOT, prefix=".test-esp8266-emu-"))
        self.addCleanup(shutil.rmtree, self.inside)
        self.flash = self.inside / "flash.bin"
        self.flash.write_bytes(b"\xff" * 16)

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
                                       f"-v {ROOT}:/work -w /work autoflash-esp8266-emu bekensim {work} "
                                       f"-chip ESP8266 --with-boot --only-uart --control 0"])

    def test_a_limit_on_the_runs_length_is_passed_on(self):
        self.env["EMU_MAX_INSNS"] = "1000"
        self.assertEqual(self.emu("run", str(self.flash)).returncode, 0)
        self.assertIn("run --rm --init -e EMU_MAX_INSNS=1000 --name autoflash-esp8266-emu ", self.runs()[0])

    def test_an_instance_has_a_container_of_its_own(self):
        self.assertEqual(self.emu("--instance", "3", "run", str(self.flash)).returncode, 0)
        self.assertIn("--name autoflash-esp8266-emu-3 ", self.runs()[0])
        self.assertEqual(self.emu("--instance", "3", "stop").returncode, 0)
        self.assertEqual(self.runs()[1], "stop autoflash-esp8266-emu-3")
        for wrong in ("0", "100", "x"):
            with self.subTest(instance=wrong):
                done = self.emu("--instance", wrong, "run", str(self.flash))
                self.assertEqual(done.returncode, 2)
                self.assertIn("--instance takes 1-99", done.stderr)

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
        self.assertIn(f"-w /work -v {firmwares}:/firmwares:ro autoflash-esp8266-emu unittests esp8266_rom",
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

    def test_flash_writes_only_under_the_checkout(self):
        done = self.emu("flash", str(self.folder / "flash.bin"))
        self.assertEqual(done.returncode, 2)
        self.assertIn("not under this checkout", done.stderr)

    def test_with_no_command_it_says_what_it_does(self):
        done = self.emu()
        self.assertEqual(done.returncode, 2)
        self.assertIn("esp8266-emu.sh run [FLASH] [ARGS...]", done.stdout)


if __name__ == "__main__":
    unittest.main()
