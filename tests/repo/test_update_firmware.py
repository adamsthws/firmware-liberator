"""tools/repo/update_firmware.py: what an ESPHome build is given besides its config."""
import argparse
import dataclasses
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.espressif.test_esp8266_image import eboot_image
from tools.espressif import layouts
from tools.espressif.emulator import public_dump
from tools.repo import release_notes, update_firmware as uf

ROOT = Path(__file__).resolve().parents[2]


class EsphomeInternalsTests(unittest.TestCase):
    def check(self, sources: dict[str, str]):
        def cat(*args):
            return sources[args[-1].removeprefix(f"{uf.ESPHOME_SOURCE}/")]
        with mock.patch.object(uf, "docker", side_effect=cat):
            uf.check_esphome_internals("esphome@sha256:d")

    def test_each_line_gone_from_esphomes_source_stops_the_build_saying_what_rests_on_it(self):
        whole = {name: "\n".join(needles) for name, (needles, _) in uf.ESPHOME_INTERNALS.items()}
        self.check(whole)
        for name, (needles, rests) in uf.ESPHOME_INTERNALS.items():
            for needle in needles:
                with self.subTest(name=name, needle=needle), \
                        self.assertRaisesRegex(uf.UpdateError, re.escape(f"'{needle}': {rests} must be checked")):
                    self.check({**whole, name: whole[name].replace(needle, "")})


class SavePinsTests(unittest.TestCase):
    def test_a_pin_moved_past_the_wpa3_tables_check_is_said(self):
        pins = json.loads(uf.FIRMWARE_JSON.read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "firmware.json"
            with mock.patch.object(uf, "FIRMWARE_JSON", path), mock.patch("builtins.print") as printed:
                uf.save_pins(pins)
                printed.assert_not_called()
                pins["espressif"]["esp32"]["tasmota"]["version"] = "16.1.0"
                uf.save_pins(pins)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), pins)
        said = [call.args[0] for call in printed.call_args_list]
        self.assertEqual(len(said), 1, said)
        self.assertTrue(said[0].startswith("Wi-Fi: Tasmota on the esp32: the Wi-Fi table"), said[0])
        self.assertIn("check the entry again", said[0])


class IncludedFilesTests(unittest.TestCase):
    def test_a_configs_includes_are_listed(self):
        config = "esphome:\n  name: x\n  includes:\n    - a.h\n    - b.h\n  on_boot:\n    - priority: 1\n"
        self.assertEqual(uf.included(config), ["a.h", "b.h"])
        self.assertEqual(uf.included("esphome:\n  name: x\n"), [])

    def test_a_system_header_is_not_a_file_to_copy(self):
        # The S60's ESPHome includes <nvs.h>: its build stopped, the header
        # looked for beside the config.
        config = "esphome:\n  name: x\n  includes:\n    - <nvs.h>\n    - a.h\n"
        self.assertEqual(uf.included(config), ["a.h"])
        s60 = (ROOT / "devices/sonoff-s60/esphome.yaml").read_text(encoding="utf-8")
        self.assertIn("    - <nvs.h>\n", s60)
        self.assertEqual(uf.included(s60), ["../shared-esphome/base.yaml", "../shared-esphome/wifi-esp32.yaml",
                                            "../shared-esphome/relay.yaml", "../shared-esphome/inching.yaml",
                                            "../shared-esphome/meter-report.yaml", "../shared-esphome/energy-totals.yaml",
                                            "../shared-esphome/power-reading.yaml", "../shared-esphome/overload.yaml",
                                            "../shared-esphome/derived-power.yaml"])

    def test_a_package_included_is_a_file_to_copy_once(self):
        config = ("packages:\n  a: !include {file: ../p.yaml, vars: {relay: relay}}\n"
                  "  b: !include {file: ../p.yaml, vars: {relay: relay_2}}\n")
        self.assertEqual(uf.included(config), ["../p.yaml"])

    def test_a_package_included_whole_is_a_file_to_copy_too(self):
        self.assertEqual(uf.included("packages:\n  base: !include ../shared-esphome/base.yaml\n"),
                         ["../shared-esphome/base.yaml"])

    def test_a_config_with_crlf_line_endings_includes_its_files_too(self):
        crlf = "esphome:\r\n  includes:\r\n    - ../r.h\r\npackages:\r\n  base: !include ../shared/b.yaml\r\n"
        self.assertEqual(uf.included(crlf), ["../r.h", "../shared/b.yaml"])
        self.assertEqual(uf.included("a: !include {file: x.yaml, vars: {}}\r\n"), ["x.yaml"])

    def test_a_build_copies_the_files_a_crlf_config_and_a_crlf_shared_file_include(self):
        config = 'esphome:\r\n  name: device\r\n  project:\r\n    version: "1.0.0"\r\n  includes:\r\n    - ../r.h\r\n' \
                 'packages:\r\n  base: !include ../shared/b.yaml\r\n'
        given = self.build_with(config, {"r.h": "hdr", "shared/b.yaml": "x:\r\n  includes:\r\n    - c.h\r\n",
                                         "shared/c.h": "deep"})
        self.assertEqual((given["r.h"], given["c.h"]), ("hdr", "deep"))
        self.assertIn("!include b.yaml", given["esphome.yaml"])

    def build_with(self, config: str, files: dict[str, str]):
        """build() of `config`, in devices/chip/ with `files` (paths from
        devices/), docker stood in for: the build folder's files."""
        with tempfile.TemporaryDirectory() as tmp:
            devices, work = Path(tmp) / "devices", Path(tmp) / "work"
            (devices / "chip").mkdir(parents=True)
            work.mkdir()
            config_path = devices / "chip" / "esphome.yaml"
            config_path.write_text(config, encoding="utf-8")
            for name, text in files.items():
                (devices / name).parent.mkdir(parents=True, exist_ok=True)
                (devices / name).write_text(text, encoding="utf-8")

            def compiled(*args):
                out = work / ".esphome/build/device/build"
                (out / "bootloader").mkdir(parents=True)
                (out / "firmware.ota.bin").write_bytes(b"app")
                (out / "bootloader" / "bootloader.bin").write_bytes(b"boot")
            with mock.patch.object(uf, "docker", side_effect=compiled), mock.patch("builtins.print"):
                uf.build("builder", config_path, "1.0.0", work)
            return {path.name: path.read_text(encoding="utf-8") for path in work.iterdir() if path.is_file()}

    CONFIG = 'esphome:\n  name: device\n  project:\n    version: "1.0.0"\n  includes:\n    - ../r.h\n'

    def test_a_shared_include_is_built_beside_the_config_by_its_own_name(self):
        given = self.build_with(self.CONFIG, {"r.h": "shared", "chip/r.h": "not this"})
        self.assertEqual(given["r.h"], "shared")
        self.assertEqual(uf.included(given["esphome.yaml"]), ["r.h"])

    def test_a_shared_package_is_built_beside_the_config_by_its_own_name(self):
        config = self.CONFIG + "packages:\n  a: !include {file: ../p.yaml, vars: {relay: relay}}\n"
        given = self.build_with(config, {"r.h": "shared", "p.yaml": "switch: []\n"})
        self.assertEqual(given["p.yaml"], "switch: []\n")
        self.assertIn("!include {file: p.yaml, vars: {relay: relay}}", given["esphome.yaml"])

    def test_a_libretiny_build_has_its_shared_package_beside_it_too(self):
        with tempfile.TemporaryDirectory() as tmp:
            devices, work = Path(tmp) / "devices", Path(tmp) / "work"
            (devices / "chip").mkdir(parents=True)
            work.mkdir()
            (devices / "p.yaml").write_text("switch: []\n", encoding="utf-8")
            config_path = devices / "chip" / "esphome.yaml"
            config_path.write_text('esphome:\n  name: s61\n  project:\n    version: "1.0.0"\n'
                                   "packages:\n  a: !include {file: ../p.yaml, vars: {relay: relay}}\n",
                                   encoding="utf-8")
            with mock.patch.object(uf, "docker", side_effect=OSError("built")), mock.patch("builtins.print"):
                with self.assertRaisesRegex(OSError, "built"):
                    uf.build_libretiny("builder", config_path, "1.0.0", work)
            self.assertEqual((work / "p.yaml").read_text(encoding="utf-8"), "switch: []\n")
            self.assertIn("!include {file: p.yaml,", (work / "esphome.yaml").read_text(encoding="utf-8"))

    def test_what_a_shared_file_includes_is_built_beside_it_too(self):
        # wifi-bk72xx.yaml's ef40.h, named from where that file is.
        config = self.CONFIG + "packages:\n  wifi: !include ../shared/w.yaml\n"
        given = self.build_with(config, {"r.h": "shared", "shared/w.yaml": "esphome:\n  includes:\n    - e.h\n",
                                         "shared/e.h": "header"})
        self.assertEqual(given["e.h"], "header")
        self.assertIn("  wifi: !include w.yaml\n", given["esphome.yaml"])

    def test_includes_are_named_from_the_folder_given(self):
        with tempfile.TemporaryDirectory() as tmp:
            work, source = Path(tmp) / "work", Path(tmp) / "devices" / "chip"
            source.mkdir(parents=True)
            work.mkdir()
            (source.parent / "r.h").write_text("shared", encoding="utf-8")
            config_path = work / "esphome.yaml"   # a copy, changed, as the attended suite builds
            config_path.write_text(self.CONFIG, encoding="utf-8")
            with mock.patch.object(uf, "docker", side_effect=OSError("built")), mock.patch("builtins.print"):
                with self.assertRaisesRegex(OSError, "built"):
                    uf.build("builder", config_path, "1.0.0", work, beside=source)
            self.assertEqual((work / "r.h").read_text(encoding="utf-8"), "shared")

    def test_one_not_there_stops_the_build(self):
        with self.assertRaisesRegex(uf.UpdateError, r"includes \.\./r\.h, which is not there"):
            self.build_with(self.CONFIG, {})


class BuildInputsTests(unittest.TestCase):
    """The fingerprint of what an ESPHome build was made from, and the check
    that a pinned build is of the configs in the tree."""

    CONFIG = ("esphome:\n  name: x\n  project:\n    name: p\n    version: \"1-1\"\n  includes:\n    - h.h\n"
              "dashboard_import:\n  package_import_url: github://o/r/devices/a/esphome.yaml@v1.0.0\n"
              "packages:\n  base: !include ../shared/base.yaml\n")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.write("devices/a/esphome.yaml", self.CONFIG)
        self.write("devices/a/h.h", "int a;\n")
        self.write("devices/shared/base.yaml", "packages:\n  wifi: !include wifi.yaml\n")
        self.write("devices/shared/wifi.yaml", "esphome:\n  includes:\n    - ef.h\n")
        self.write("devices/shared/ef.h", "int ef;\n")

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))

    def fingerprint(self):
        return uf.fingerprint_of(uf.config_reads(self.root / "devices/a/esphome.yaml", self.root), self.root)

    def test_it_is_the_same_whatever_the_line_endings(self):
        before = self.fingerprint()
        for name in ("devices/a/esphome.yaml", "devices/a/h.h", "devices/shared/base.yaml"):
            path = self.root / name
            path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
        self.assertEqual(self.fingerprint(), before)

    def test_it_does_not_change_with_the_version_or_the_release_adopted_from(self):
        before = self.fingerprint()
        self.write("devices/a/esphome.yaml", self.CONFIG.replace('"1-1"', '"2-3"').replace("@v1.0.0", "@v2.0.0"))
        self.assertEqual(self.fingerprint(), before)

    def test_it_changes_with_the_config_and_a_header_it_includes(self):
        before = self.fingerprint()
        self.write("devices/a/h.h", "int b;\n")
        header = self.fingerprint()
        self.write("devices/a/esphome.yaml", self.CONFIG + "logger:\n")
        self.assertEqual(len({before, header, self.fingerprint()}), 3)

    def test_it_changes_with_an_included_shared_file_and_what_that_includes(self):
        before = self.fingerprint()
        self.write("devices/shared/base.yaml", "packages:\n  wifi: !include wifi.yaml\n# more\n")
        shared = self.fingerprint()
        self.write("devices/shared/ef.h", "int ef2;\n")   # a header of a package of a package
        self.assertEqual(len({before, shared, self.fingerprint()}), 3)

    def test_what_a_build_records_is_the_staged_bytes_not_a_file_edited_since(self):
        before = self.fingerprint()
        with tempfile.TemporaryDirectory() as work:
            uf.staged(self.root / "devices/a/esphome.yaml", "1-1", Path(work))
            self.write("devices/shared/ef.h", "int edited_during_the_build;\n")   # the minutes in Docker
            recorded = uf.inputs_record("devices/a/esphome.yaml", self.root)["inputs_sha256"]
            self.assertEqual(recorded, before)
            self.assertNotEqual(recorded, self.fingerprint())   # the tree's check calls it stale
            self.assertEqual((Path(work) / "ef.h").read_text(encoding="utf-8"), "int ef;\n")

    def test_a_config_not_staged_here_has_no_inputs_to_record(self):
        uf.STAGED_READS.clear()
        with self.assertRaisesRegex(uf.UpdateError, "not staged"):
            uf.inputs_record("devices/a/esphome.yaml", self.root)

    def test_it_is_the_same_wherever_the_tree_is(self):
        before = self.fingerprint()
        with tempfile.TemporaryDirectory() as other:
            shutil.copytree(self.root / "devices", Path(other) / "devices")
            self.assertEqual(uf.fingerprint_of(uf.config_reads(Path(other) / "devices/a/esphome.yaml", Path(other)),
                                               Path(other)), before)

    def test_an_include_that_is_not_there_is_said(self):
        (self.root / "devices/shared/ef.h").unlink()
        with self.assertRaisesRegex(uf.UpdateError, "ef.h, which is not there"):
            self.fingerprint()

    def pins(self, **pin):
        return {"espressif": {"sonoff-a": {"esphome": {"config": "devices/a/esphome.yaml", "version": "1-1",
                                                       "esphome": "2026.10.0", **pin}}}}

    def test_a_build_of_the_trees_inputs_is_not_stale_and_one_before_a_change_is(self):
        pins = self.pins(inputs_sha256=self.fingerprint())
        self.assertEqual(uf.stale_inputs(pins, self.root), {})
        self.write("devices/shared/ef.h", "int changed;\n")
        stale = uf.stale_inputs(pins, self.root)
        self.assertEqual(list(stale), ["python3 tools/repo/update_firmware.py esphome 2026.10.0 --device sonoff-a"])
        self.assertIn("devices/a/esphome.yaml (1-1)", stale[next(iter(stale))][0])

    def test_a_build_with_no_fingerprint_is_stale(self):
        stale = uf.stale_inputs(self.pins(), self.root)
        self.assertIn("records no fingerprint", next(iter(stale.values()))[0])

    def test_the_s60s_command_names_no_device_and_a_devices_two_configs_share_one_command(self):
        build = {"config": "devices/a/esphome.yaml", "version": "1-1", "esphome": "2026.10.0"}
        pins = {"espressif": {"sonoff-s60": {"esphome": build},
                              "sonoff-b": {"esphome": build, "esphome-motor": build}}}
        stale = uf.stale_inputs(pins, self.root)
        self.assertEqual(sorted(stale), ["python3 tools/repo/update_firmware.py esphome 2026.10.0",
                                         "python3 tools/repo/update_firmware.py esphome 2026.10.0 --device sonoff-b"])
        self.assertEqual(len(stale["python3 tools/repo/update_firmware.py esphome 2026.10.0 --device sonoff-b"]), 2)

    def run_command(self, pins, warn):
        with mock.patch.object(uf, "load_pins", return_value=pins), mock.patch.object(uf, "ROOT", self.root), \
                mock.patch("builtins.print") as printed:
            code = uf.command_inputs(argparse.Namespace(warn=warn))
        return code, "\n".join(str(call.args[0]) for call in printed.call_args_list)

    def test_the_check_names_each_stale_device_and_its_command_and_fails_unless_warning(self):
        code, said = self.run_command(self.pins(), warn=False)
        self.assertEqual(code, 1)
        self.assertIn("devices/a/esphome.yaml (1-1)", said)
        self.assertIn("rebuild: python3 tools/repo/update_firmware.py esphome 2026.10.0 --device sonoff-a", said)
        self.assertEqual(self.run_command(self.pins(), warn=True)[0], 0)
        self.assertEqual(self.run_command(self.pins(inputs_sha256=self.fingerprint()), warn=False)[0], 0)

    def test_each_pinned_esphome_build_is_found_and_a_fingerprint_is_a_sha256(self):
        builds = uf.esphome_builds(uf.load_pins())
        labels = [build.label for build in builds]
        for owner in ("sonoff-s60", "sonoff-s61", "sonoff-dualr3", "sonoff-basic-1gs", "sonoff-ws01tpf-e"):
            self.assertIn(f"devices/{owner}/esphome.yaml", labels)
        self.assertIn("devices/sonoff-dualr3/esphome-motor.yaml", labels)
        for build in builds:
            if "inputs_sha256" in build.pin:   # a build that predates it has none, and is stale until rebuilt
                self.assertRegex(build.pin["inputs_sha256"], "^[0-9a-f]{64}$", build.label)


class BridgeInputsTests(unittest.TestCase):
    """The fingerprint of what a chip's bridge was built from, by the mechanism
    of the ESPHome builds' (BuildInputsTests): the same check, message and command."""

    CHIPS = tuple(uf.HELPER_BUILDS)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for chip in self.CHIPS:
            for name in uf.helper_build(chip).inputs:
                if name.startswith("firmware/helper/") and "." not in Path(name).name:   # a folder
                    self.write(f"{name}/source.c", f"int {Path(name).name};\n")
                    self.write(f"{name}/README.md", "prose\n")
                    self.write(f"{name}/.pio/build/out.o", "object\n")
                else:
                    self.write(name, f"{name}\n")
        for name in uf.OWN_SHA256:
            self.write(name, f"{name}\n")

    def write(self, name, text, mode=None):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
        if mode:
            path.chmod(mode)

    def fingerprint(self, chip):
        return uf.fingerprint_of(uf.helper_reads(chip, self.root), self.root)

    def pins(self, chips=CHIPS, **pin):
        pins = {}
        for family, chip in chips:
            pins.setdefault(family, {})[chip] = {"bridge": {"version": "5.0.0", **pin}}
        return pins

    def test_every_chips_bridge_is_found_by_its_pin(self):
        found = [build.label for build in uf.helper_builds(self.pins())]
        self.assertEqual(sorted(found), sorted(f"{chip} bridge" for _family, chip in self.CHIPS))
        self.assertEqual(uf.helper_builds({"espressif": {"esp32": {"tasmota": {}}}}), [])

    def test_a_change_to_a_source_flips_the_bridge_to_stale_and_the_command_is_the_chips(self):
        for chip in self.CHIPS:
            with self.subTest(chip=chip):
                pins = self.pins([chip], inputs_sha256=self.fingerprint(chip))
                self.assertEqual(uf.stale_inputs(pins, self.root), {})
                self.write("firmware/helper/core/source.c", f"int changed_for_{chip[1]};\n")
                stale = uf.stale_inputs(pins, self.root)
                self.assertEqual(list(stale), [f"python3 tools/repo/update_firmware.py {chip[1]} bridge"])
                self.assertEqual(stale[next(iter(stale))], [f"{chip[1]} bridge (5.0.0) was built from other inputs"])

    def test_a_bridge_with_no_fingerprint_is_stale(self):
        stale = uf.stale_inputs(self.pins([uf.BRIDGE_ESP8266]), self.root)
        self.assertIn("records no fingerprint", next(iter(stale.values()))[0])

    def test_line_endings_and_what_a_build_does_not_read_do_not_count(self):
        for chip in self.CHIPS:
            before = self.fingerprint(chip)
            for path in self.root.glob("firmware/helper/*/source.c"):
                path.write_bytes(path.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
            self.write("firmware/helper/core/README.md", "other prose\n")
            self.write("firmware/helper/core/.pio/build/out.o", "other object\n")
            self.write("firmware/helper/espidf/sdkconfig.autoflash-bridge", "generated\n")
            self.assertEqual(self.fingerprint(chip), before, chip)

    def test_a_chip_takes_the_core_and_its_own_folder_and_no_other_chips(self):
        espidf, esp8266 = uf.BRIDGE_ESP32, uf.BRIDGE_ESP8266
        before = {chip: self.fingerprint(chip) for chip in self.CHIPS}
        self.write("firmware/helper/esp8266/source.c", "int other;\n")
        self.assertEqual(self.fingerprint(espidf), before[espidf])
        self.assertNotEqual(self.fingerprint(esp8266), before[esp8266])
        self.write("firmware/helper/core/source.c", "int other_core;\n")
        for chip in self.CHIPS:
            self.assertNotEqual(self.fingerprint(chip), before[chip], chip)

    def test_a_host_value_a_build_is_given_counts_for_that_chip_and_no_other(self):
        # The ESP32-C3's wrapper size and model; the BK7238's compile time and RBL header time.
        c3, bk = uf.BRIDGE_ESP32C3, uf.BRIDGE_BK7238
        before = {chip: self.fingerprint(chip) for chip in self.CHIPS}
        changes = ((uf.build_vendor_ota, "WRAPPER_SIZE", 101, c3), (uf, "BRIDGE_WRAPPER_MODEL", "FWSW-OTHER", c3),
                   (uf, "SOURCE_DATE_EPOCH", "1", bk), (uf, "RBL_TIMESTAMP", 1, bk))
        for target, name, value, owner in changes:
            pins = self.pins([owner], inputs_sha256=before[owner])
            with self.subTest(name):
                self.assertEqual(uf.stale_inputs(pins, self.root), {})
                with mock.patch.object(target, name, value):
                    self.assertEqual(list(uf.stale_inputs(pins, self.root)),
                                     [f"python3 tools/repo/update_firmware.py {owner[1]} bridge"])
                    for chip in self.CHIPS:
                        self.assertEqual(self.fingerprint(chip) == before[chip], chip != owner, chip)

    def test_the_core_own_sha256_is_an_input_of_the_esp8266_alone(self):
        before = {chip: self.fingerprint(chip) for chip in self.CHIPS}
        for name in uf.OWN_SHA256:
            self.write(name, "edited\n")
        for chip in self.CHIPS:
            self.assertEqual(self.fingerprint(chip) == before[chip], chip != uf.BRIDGE_ESP8266, chip)
            staged = {path.name for path in uf.helper_input_files(chip, self.root)}
            self.assertEqual(any(Path(name).name in staged for name in uf.OWN_SHA256), chip == uf.BRIDGE_ESP8266)

    def test_the_wrappers_parameters_are_the_values_it_is_built_with(self):
        self.assertEqual(uf.beken_parameters(), {"source_date_epoch": uf.SOURCE_DATE_EPOCH,
                                                 "rbl_timestamp": str(uf.RBL_TIMESTAMP)})
        self.assertEqual(uf.wrapper_parameters(), {"wrapper_size": str(uf.build_vendor_ota.WRAPPER_SIZE),
                                                   "wrapper_model": uf.BRIDGE_WRAPPER_MODEL})
        self.assertEqual(uf.BRIDGE_WRAPPER_MODEL, uf.build_vendor_ota.DEFAULT_MODEL)

    def test_a_chip_with_no_bridge_build_is_an_error_not_a_default(self):
        for read in (uf.helper_input_files, uf.helper_parameters, uf.helper_reads):
            with self.subTest(read.__name__), self.assertRaisesRegex(uf.UpdateError, "no bridge build"):
                read(("espressif", "esp9999"), self.root)

    def test_an_input_that_is_not_there_is_said(self):
        (self.root / "devices/shared-esphome/ef40.h").unlink()
        with self.assertRaisesRegex(uf.UpdateError, "devices/shared-esphome/ef40.h is read by the bridge's build"):
            self.fingerprint(uf.BRIDGE_BK7238)

    def test_what_a_build_records_is_the_staged_bytes_not_a_file_edited_since(self):
        chip = uf.BRIDGE_ESP8266
        self.write("tools/repo/emulator-room.sh", "#!/bin/sh\n", mode=0o755)
        before = self.fingerprint(chip)
        with tempfile.TemporaryDirectory() as work:
            uf.stage_inputs(chip, Path(work), self.root)
            self.write("firmware/helper/core/source.c", "int edited_during_the_build;\n")   # the minutes in Docker
            recorded = uf.inputs_record(uf.bridge_name(chip), self.root)["inputs_sha256"]
            self.assertEqual(recorded, before)
            self.assertNotEqual(recorded, self.fingerprint(chip))   # the tree's check calls it stale
            self.assertEqual((Path(work) / "firmware/helper/core/source.c").read_text(encoding="utf-8"),
                             "int core;\n")
            self.assertTrue((Path(work) / "tools/repo/emulator-room.sh").stat().st_mode & 0o100)   # still runs
            self.assertFalse((Path(work) / "firmware/helper/esp8266/README.md").exists())

    def test_a_bridge_not_staged_here_has_no_inputs_to_record(self):
        uf.STAGED_READS.clear()
        with self.assertRaisesRegex(uf.UpdateError, "not staged"):
            uf.inputs_record(uf.bridge_name(uf.BRIDGE_BK7238), self.root)

    def test_the_check_names_each_stale_bridge_and_its_command_in_one_report_with_the_esphome_builds(self):
        pins = self.pins()
        pins["espressif"]["sonoff-a"] = {"esphome": {"config": "devices/a/esphome.yaml", "version": "1-1",
                                                     "esphome": "2026.10.0"}}
        self.write("devices/a/esphome.yaml", "esphome:\n  name: x\n")
        with mock.patch.object(uf, "load_pins", return_value=pins), mock.patch.object(uf, "ROOT", self.root), \
                mock.patch("builtins.print") as printed:
            code = uf.command_inputs(argparse.Namespace(warn=False))
            warned = uf.command_inputs(argparse.Namespace(warn=True))
        said = "\n".join(str(call.args[0]) for call in printed.call_args_list)
        self.assertEqual((code, warned), (1, 0))
        for _family, chip in self.CHIPS:
            self.assertIn(f"{chip} bridge (5.0.0) records no fingerprint of its inputs", said)
            self.assertIn(f"rebuild: python3 tools/repo/update_firmware.py {chip} bridge", said)
        self.assertIn("devices/a/esphome.yaml (1-1)", said)

    def test_the_trees_inputs_are_all_there_and_a_fingerprint_pinned_is_a_sha256(self):
        pins = uf.load_pins()
        for chip in self.CHIPS:
            self.assertTrue(uf.helper_input_files(chip), chip)
        for build in uf.helper_builds(pins):
            if "inputs_sha256" in build.pin:   # a build that predates it has none, and is stale until rebuilt
                self.assertRegex(build.pin["inputs_sha256"], "^[0-9a-f]{64}$", build.label)
        self.assertEqual(len(uf.helper_builds(pins)), len(self.CHIPS))

    def test_the_esp8266_scripts_find_the_files_they_take_in_the_staged_copy(self):
        # build.sh sources a script from the tree it is in, and pack.py imports from
        # tools/: both are found in the staged copy, which holds nothing else. (That the
        # build is run from the copy is Esp8266BridgeTests's.)
        with tempfile.TemporaryDirectory() as work:
            staged = Path(work)
            uf.stage_inputs(uf.BRIDGE_ESP8266, staged)
            script = (staged / uf.ESP8266_BRIDGE_DIR / "build.sh").read_text(encoding="utf-8")
            self.assertIn('. "$ROOT/tools/repo/emulator-room.sh"', script)
            self.assertTrue((staged / "tools/repo/emulator-room.sh").is_file())
            found = subprocess.run(
                [sys.executable, "-I", "-c", "import sys; sys.path.insert(0, sys.argv[1]); import pack; "
                 "print(pack.esp8266_image.__file__)", str(staged / uf.ESP8266_BRIDGE_DIR)],
                capture_output=True, text=True, check=False)
            self.assertEqual(found.returncode, 0, found.stderr)
            self.assertTrue(Path(found.stdout.strip()).is_relative_to(staged), found.stdout)


class ChipRowsTests(unittest.TestCase):
    """A chip's parts published (update_firmware.py esp32c3 bridge, ...): each
    changed file's row in artifacts/README.md made to say it, as the other
    commands' are, where it once was left to be written by hand (seen: the
    ESP32 bridge's row left with the hash of a build before)."""

    OLD = {"file": "artifacts/autoflash-bridge-esp32-5.0.0.bin", "sha256": "a" * 64, "size": 1}
    NEW = {"file": "artifacts/autoflash-bridge-esp32-5.0.0.bin", "sha256": "b" * 64, "size": 2}
    ROW = f"| `autoflash-bridge-esp32-5.0.0.bin` | The bridge | `{'a' * 64}` |\n"

    def test_only_a_pin_of_a_file_has_a_row(self):
        # A pin of a source's hash alone, no file, is none (seen: KeyError in the real firmware.json).
        bare = {"file": "artifacts/x.bin", "sha256": "c" * 64}
        sections = {"esp32": {"bridge": self.NEW, "note": "x", "source": {"sha256": "d" * 64}, "x": bare}}
        self.assertEqual(uf.file_pins(sections), [self.NEW, bare])

    def test_an_earlier_builds_row_says_the_new_file_and_one_with_none_is_said(self):
        renamed = dict(self.NEW, file="artifacts/autoflash-bridge-esp32-5.0.1.bin")
        readme, missing = uf.with_rows("# Files\n" + self.ROW, {"esp32": {"bridge": renamed}}, lambda name: False)
        self.assertEqual(readme, "# Files\n" + self.ROW.replace("5.0.0", "5.0.1").replace("a" * 64, "b" * 64))
        self.assertEqual(missing, [])
        # One with its row already passed over, the rest still looked at.
        has_row = {"file": "artifacts/other.bin", "sha256": "c" * 64}
        readme, _ = uf.with_rows("| `other.bin` | x | `" + "c" * 64 + "` |\n" + self.ROW,
                                 {"esp32": {"other": has_row, "bridge": renamed}}, lambda name: False)
        self.assertIn("autoflash-bridge-esp32-5.0.1.bin", readme)
        # Not another part's row, nor one whose file is still there (kept for runs begun before).
        other = {"esp32c3": {"bridge": dict(renamed, file="artifacts/autoflash-bridge-esp32c3-5.0.1.ota")}}
        self.assertEqual(uf.with_rows("# Files\n" + self.ROW, other, lambda name: False),
                         ("# Files\n" + self.ROW, ["autoflash-bridge-esp32c3-5.0.1.ota"]))
        self.assertEqual(uf.with_rows("# Files\n" + self.ROW, {"esp32": {"bridge": renamed}}, lambda name: True),
                         ("# Files\n" + self.ROW, ["autoflash-bridge-esp32-5.0.1.bin"]))

    def test_rows_follow_the_pins_not_what_this_command_changed(self):
        # A part failing after the one before it saved its pins: run again, nothing
        # changes, and that one's row was left saying the file before.
        renamed = dict(self.NEW, file="artifacts/autoflash-bridge-esp32-5.0.1.bin")
        with tempfile.TemporaryDirectory() as tmp:
            readme = Path(tmp) / "README.md"
            readme.write_text(self.ROW, encoding="utf-8")
            pins = {"espressif": {"esp32": {"bridge": dict(renamed)}}}
            with mock.patch.object(uf, "ARTIFACTS_README", readme), mock.patch.object(uf, "load_pins", return_value=pins), \
                    mock.patch.object(uf, "save_pins"), mock.patch.dict(uf.ESP32_PARTS, {"bridge": lambda found: None}), \
                    mock.patch.object(uf, "left_to_do"):
                uf.command_chip(argparse.Namespace(command="esp32", parts=["bridge"], table_from=[]))
            self.assertEqual(readme.read_text(encoding="utf-8"),
                             self.ROW.replace("5.0.0", "5.0.1").replace("a" * 64, "b" * 64))

    def test_a_row_left_behind_by_a_build_before_is_made_right(self):
        # The same file built again: no change of pin to follow, the row wrong all the same.
        self.assertEqual(uf.with_pinned_hashes(self.ROW + "| `other.bin` | x | `" + "c" * 64 + "` |\n",
                                               {"esp32": {"bridge": self.NEW, "note": "x"}}),
                         self.ROW.replace("a" * 64, "b" * 64) + "| `other.bin` | x | `" + "c" * 64 + "` |\n")

    def test_a_chips_command_writes_the_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            readme = Path(tmp) / "README.md"
            readme.write_text(self.ROW, encoding="utf-8")
            pins = {"espressif": {"esp32": {"bridge": dict(self.OLD)}}}

            def bridge(found):
                found["espressif"]["esp32"]["bridge"] = dict(self.NEW)
            with mock.patch.object(uf, "ARTIFACTS_README", readme), mock.patch.object(uf, "load_pins", return_value=pins), \
                    mock.patch.object(uf, "save_pins"), mock.patch.dict(uf.ESP32_PARTS, {"bridge": bridge}), \
                    mock.patch.object(uf, "left_to_do"):
                uf.command_chip(argparse.Namespace(command="esp32", parts=["bridge"], table_from=[]))
            self.assertIn("b" * 64, readme.read_text(encoding="utf-8"))


class ESP32BootloaderTests(unittest.TestCase):
    """The classic ESP32's bootloader built again from its own config, with the
    builder that made the published one, and kept only as that one."""

    PUBLISHED = b"published bootloader"

    def setUp(self):
        self.pin = {"file": "artifacts/esphome-esp32-bootloader-1.2.0.bin", "config": "devices/esp32/gone.yaml",
                    "version": "1.2.0", "builder": "esphome@sha256:x", "sha256": uf.sha256_bytes(self.PUBLISHED)}
        self.pins = {"espressif": {"esp32": {"bootloader": dict(self.pin)}}}
        self.builds = []

    def bootloader(self, built):
        def build(builder, config_path, version, workdir):
            self.builds.append((builder, config_path, version))
            return b"app", built
        with tempfile.TemporaryDirectory() as cache, mock.patch.object(uf, "build", build), \
                mock.patch.object(uf, "BUILD_CACHE", Path(cache)):
            uf.esp32_bootloader(self.pins)

    def test_the_published_one_built_again_is_pinned_to_its_config(self):
        self.bootloader(self.PUBLISHED)
        self.assertEqual(self.builds, [("esphome@sha256:x", ROOT / uf.ESP32_BOOTLOADER_CONFIG, "1.2.0")])
        self.assertEqual(self.pins["espressif"]["esp32"]["bootloader"], dict(self.pin, config=uf.ESP32_BOOTLOADER_CONFIG))

    def test_another_is_refused_and_the_pin_left_as_it_was(self):
        with self.assertRaisesRegex(uf.UpdateError, "not the published"):
            self.bootloader(b"another")
        self.assertEqual(self.pins["espressif"]["esp32"]["bootloader"], self.pin)

    def test_its_config_is_at_the_published_ones_version(self):
        config = (ROOT / uf.ESP32_BOOTLOADER_CONFIG).read_text(encoding="utf-8")
        published = json.loads((ROOT / "artifacts/firmware.json").read_text(encoding="utf-8"))
        self.assertEqual(uf.config_version(config), published["espressif"]["esp32"]["bootloader"]["version"])


class RetireTests(unittest.TestCase):
    """What no part publishes any more taken out of artifacts/ (RETIRED): its
    files, pins, SHA256SUMS lines, .gitignore exceptions and README rows, and
    nothing else."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = root = Path(folder.name)
        uf.git("init", "-q", cwd=root)
        (root / "artifacts").mkdir()
        self.files = {name: f"artifacts/{name}" for name in ("kept.bin", "old.bin", "older.bin", "unpinned.bin")}
        for file in self.files.values():
            (root / file).write_bytes(b"x")
        (root / "artifacts" / "SHA256SUMS").write_text(
            "".join(f"{'a' * 64}  {name}\n" for name in self.files), encoding="utf-8")
        (root / ".gitignore").write_text("*.bin\n" + "".join(f"!{file}\n" for file in self.files.values()),
                                         encoding="utf-8")
        (root / "artifacts" / "README.md").write_text(
            "# Files\n\n" + "".join(f"| `{name}` | x | `{'a' * 64}` |\n" for name in self.files) + "\nProse.\n",
            encoding="utf-8")
        self.pins = {"espressif": {"chip": {
            "kept": {"file": self.files["kept.bin"], "sha256": "a" * 64},
            "gone": {"file": self.files["old.bin"], "sha256": "a" * 64,
                     "earlier": [{"file": self.files["older.bin"], "sha256": "a" * 64}]},
            "pinned_by_url": {"url": "https://example.invalid/x.bin", "sha256": "a" * 64}}}}
        for name, value in (("ROOT", root), ("SHA256SUMS", root / "artifacts" / "SHA256SUMS"),
                            ("GITIGNORE", root / ".gitignore"), ("ARTIFACTS_README", root / "artifacts" / "README.md")):
            mock.patch.object(uf, name, value).start()
        mock.patch.dict(uf.RETIRED, {"chip": ("gone", "pinned_by_url")}).start()
        mock.patch.dict(uf.RETIRED_FILES, {"chip": (self.files["unpinned.bin"],)}).start()
        self.addCleanup(mock.patch.stopall)

    def test_each_retired_file_goes_with_its_pin_line_exception_and_row(self):
        gone = uf.retire(self.pins, "chip")
        self.assertEqual(sorted(gone), sorted(self.files[name] for name in ("old.bin", "older.bin", "unpinned.bin")))
        self.assertEqual(list(self.pins["espressif"]["chip"]), ["kept"])
        self.assertEqual([path.name for path in (self.root / "artifacts").glob("*.bin")], ["kept.bin"])
        for path in ("artifacts/SHA256SUMS", ".gitignore", "artifacts/README.md"):
            text = (self.root / path).read_text(encoding="utf-8")
            self.assertIn("kept.bin", text, path)
            for name in ("old.bin", "older.bin", "unpinned.bin"):
                self.assertNotIn(name, text, path)
        self.assertTrue((self.root / "artifacts/README.md").read_text(encoding="utf-8").endswith("\nProse.\n"))
        self.assertIn("*.bin\n", (self.root / ".gitignore").read_text(encoding="utf-8"))

    def test_done_again_it_takes_nothing_and_writes_nothing(self):
        uf.retire(self.pins, "chip")
        sums = self.root / "artifacts" / "SHA256SUMS"
        sums.write_text("changed by hand\n", encoding="utf-8")
        self.assertEqual(uf.retire(self.pins, "chip"), [])
        self.assertEqual(sums.read_text(encoding="utf-8"), "changed by hand\n")

    def test_another_chips_are_left_alone(self):
        self.assertEqual(uf.retire(self.pins, "other"), [])
        self.assertIn("gone", self.pins["espressif"]["chip"])

    def assert_not_retired(self, named):
        before = json.loads(json.dumps(self.pins))
        with self.assertRaises(uf.UpdateError) as raised:
            uf.retire(self.pins, "chip")
        self.assertEqual(str(raised.exception), f"still named, so not retired: {named}")
        self.assertEqual(self.pins, before)
        self.assertEqual(sorted(path.name for path in (self.root / "artifacts").glob("*.bin")), sorted(self.files))

    def test_a_file_another_pin_names_is_not_retired(self):
        self.pins["espressif"]["other"] = {"part": {"earlier": [{"file": self.files["older.bin"]}]}}
        self.assert_not_retired("artifacts/older.bin (named by firmware.json's espressif.other.part.earlier.0.file)")

    def test_a_file_code_under_tools_names_is_not_retired(self):
        for path in ("tools/autoflash/uses.py", uf.SELF, "docs/history.md"):
            (self.root / path).parent.mkdir(parents=True, exist_ok=True)
            (self.root / path).write_text('FILE = "unpinned.bin"\n', encoding="utf-8")
            uf.git("add", path, cwd=self.root)
        # This module names what it retires, and a page may tell its history.
        self.assert_not_retired("artifacts/unpinned.bin (named by tools/autoflash/uses.py)")



class RetiredTests(unittest.TestCase):
    def test_the_real_ones_are_out_of_artifacts_already(self):
        # What the published pins and files are now: nothing retired is left.
        pins = json.loads((ROOT / "artifacts" / "firmware.json").read_text(encoding="utf-8"))
        for chip, keys in uf.RETIRED.items():
            self.assertFalse(set(keys) & set(pins["espressif"][chip]), chip)
        for files in uf.RETIRED_FILES.values():
            for file in files:
                self.assertFalse((ROOT / file).exists(), file)
                self.assertNotIn(f"  {Path(file).name}\n",
                                 (ROOT / "artifacts" / "SHA256SUMS").read_text(encoding="utf-8"))


class ESPHomeRebuildTests(unittest.TestCase):
    """An ESPHome build again on the release pinned, in a made-up checkout: one no
    release has published keeps its version, and every device's config, built or
    not, is adopted from the release to come."""

    RELEASE = "2099.1.0"
    BUILT = "2099-01-02 00:00:00 +0000"
    CONFIG = ('esphome:\n  name: esphome\n  project:\n    name: x.{key}\n    version: "{version}"\n'
              'dashboard_import:\n  package_import_url: github://someone/repo/devices/{key}/esphome.yaml@v2.0.0\n')
    # Each build's pin: its section in firmware.json, and its file.
    BUILDS = {"sonoff-s60": ("espressif", "artifacts/esphome-sonoff-s60-imprintable-{version}.bin"),
              "sonoff-pow-elite": ("espressif", "artifacts/esphome-sonoff-pow-elite-imprintable-{version}.bin"),
              "sonoff-s61": ("beken", "artifacts/esphome-sonoff-s61-{version}.rbl")}
    BOOTLOADER = "artifacts/esphome-sonoff-s60-bootloader-1.2.0.bin"

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = root = Path(folder.name)
        (root / "artifacts").mkdir()
        version = f"{self.RELEASE}-2"
        pins = {"espressif": {"esp32c3": {}}, "beken": {}}
        rows, sums = [], []
        for key, (family, pattern) in self.BUILDS.items():
            file = pattern.format(version=version)
            (root / file).write_bytes(b"the build before")
            pins[family][key] = {"esphome": {
                "file": file, "config": f"devices/{key}/esphome.yaml", "version": version, "esphome": self.RELEASE,
                "esp_idf": "5.5.9", "libretiny": "9.9.9", "built": "2099-01-01 00:00:00 +0000",
                "earlier_builds": ["2098-12-01 00:00:00 +0000"], "size": 16, "sha256": "a" * 64}}
            rows.append(f"| `{Path(file).name}` | {key} | `{'a' * 64}` |")
            sums.append(f"{'a' * 64}  {Path(file).name}")
        for name, file in (("bootloader", self.BOOTLOADER),):
            (root / file).write_bytes(name.encode())
            pins["espressif"]["esp32c3"][name] = {"file": file, "version": "1.2.0", "esphome": self.RELEASE,
                                                  "esp_idf": "5.5.9"}
        (root / "artifacts" / "firmware.json").write_text(json.dumps(pins), encoding="utf-8")
        (root / "artifacts" / "README.md").write_text("\n".join(rows) + "\n", encoding="utf-8")
        (root / "artifacts" / "SHA256SUMS").write_text("\n".join(sums) + "\n", encoding="utf-8")
        (root / ".gitignore").write_text("".join(f"!{pins[family][key]['esphome']['file']}\n"
                                                 for key, (family, _) in self.BUILDS.items()), encoding="utf-8")
        (root / "NOTICES.md").write_text(f"`{pins['espressif']['sonoff-pow-elite']['esphome']['file']}` is built.\n",
                                         encoding="utf-8")
        (root / "CHANGELOG.md").write_text("# Changelog\n\n## 3.0.0\n\n- First.\n\n## 2.0.0\n\n- Old.\n",
                                           encoding="utf-8")
        # A device not ready yet: no build, nothing pinned, its config all the same adopted.
        for key in (*self.BUILDS, "sonoff-nspanel"):
            (root / "devices" / key).mkdir(parents=True)
            (root / "devices" / key / "esphome.yaml").write_text(self.CONFIG.format(key=key, version=version),
                                                                encoding="utf-8")
        for name, value in (("ROOT", root), ("FIRMWARE_JSON", root / "artifacts" / "firmware.json"),
                            ("SHA256SUMS", root / "artifacts" / "SHA256SUMS"), ("GITIGNORE", root / ".gitignore"),
                            ("BUILD_CACHE", root / "build"), ("CHANGELOG", root / "CHANGELOG.md"),
                            ("ARTIFACTS_README", root / "artifacts" / "README.md"), ("NOTICES", root / "NOTICES.md")):
            mock.patch.object(uf, name, value).start()
        image = f"app {self.RELEASE}-2 x.sonoff-s61 {self.RELEASE} autoflash_wifi {self.BUILT}".encode()
        board = {"flash": {"download": f"0x{uf.uf2.DOWNLOAD_OFFSET:06X}+0x{uf.uf2.DOWNLOAD_SIZE:X}"}}
        self.published = mock.patch.object(uf, "published_by_a_release", return_value=False).start()
        for name, value in (("released", False), ("stable_release", {"tag_name": self.RELEASE}),
                            ("esphome_builder", "esphome@sha256:d"), ("check_esphome_internals", None),
                            ("build", (f"app {self.BUILT}".encode(), b"bootloader")),
                            ("check_esphome_app", {"esp_idf": "5.5.9"}),
                            ("inputs_record", {"inputs_sha256": "0" * 64}),   # builds stood in for: none staged
                            ("build_libretiny", (image, board, "9.9.9")), ("check_rbl", image)):
            mock.patch.object(uf, name, return_value=value).start()
        mock.patch.object(uf.shutil, "which", return_value="/usr/bin/docker").start()
        self.addCleanup(mock.patch.stopall)

    def run_main(self, *argv):
        with mock.patch("builtins.print"):
            self.assertEqual(uf.main(["esphome", self.RELEASE, *argv]), 0)
        return json.loads((self.root / "artifacts" / "firmware.json").read_text(encoding="utf-8"))

    def esphome_pin(self, pins, key):
        return pins[self.BUILDS[key][0]][key]["esphome"]

    def test_one_never_released_keeps_its_version_and_its_file(self):
        for key, argv in (("sonoff-s60", ["--no-docs"]), ("sonoff-s61", ["--device", "sonoff-s61", "--no-docs"]),
                          ("sonoff-pow-elite", ["--device", "sonoff-pow-elite", "--no-docs"])):
            with self.subTest(key):
                pin = self.esphome_pin(self.run_main(*argv), key)
                file = self.BUILDS[key][1].format(version=f"{self.RELEASE}-2")
                self.assertEqual((pin["version"], pin["file"]), (f"{self.RELEASE}-2", file))
                self.assertNotEqual((self.root / file).read_bytes(), b"the build before")
                config = (self.root / "devices" / key / "esphome.yaml").read_text(encoding="utf-8")
                self.assertIn(f'version: "{self.RELEASE}-2"', config)
                # No device has the build replaced: a released tool never installed it.
                self.assertEqual((pin["built"], pin["earlier_builds"]), (self.BUILT, ["2098-12-01 00:00:00 +0000"]))
                sums = (self.root / "artifacts" / "SHA256SUMS").read_text(encoding="utf-8")
                self.assertIn(f"{pin['sha256']}  {Path(file).name}", sums)

    def test_a_device_with_a_motor_mode_has_each_config_built_at_its_own_version(self):
        # The Dual R3's motor build first published beside its own, at its
        # version: the device answers its release alike whichever it runs.
        version, folder = f"{self.RELEASE}-2", self.root / "devices" / "sonoff-dualr3"
        folder.mkdir(parents=True)
        for name in ("esphome.yaml", "esphome-motor.yaml"):
            (folder / name).write_text(self.CONFIG.format(key="sonoff-dualr3", version="2099.1.0-1")
                                       .replace("esphome.yaml@", f"{name}@"), encoding="utf-8")
        file = f"artifacts/esphome-sonoff-dualr3-imprintable-{version}.bin"
        (self.root / file).write_bytes(b"the build before")
        pins = json.loads((self.root / "artifacts" / "firmware.json").read_text(encoding="utf-8"))
        pins["espressif"]["sonoff-dualr3"] = {"esphome": {
            **pins["espressif"]["sonoff-pow-elite"]["esphome"], "file": file,
            "config": "devices/sonoff-dualr3/esphome.yaml"}}
        (self.root / "artifacts" / "firmware.json").write_text(json.dumps(pins), encoding="utf-8")
        with mock.patch.object(uf.kinds, "find", return_value=uf.kinds.SONOFF_DUALR3):
            section = self.run_main("--device", "sonoff-dualr3", "--no-docs")["espressif"]["sonoff-dualr3"]
        motor = section[uf.kinds.MOTOR_ESPHOME]
        self.assertEqual((motor["version"], motor["file"], motor["config"]),
                         (version, f"artifacts/esphome-sonoff-dualr3-motor-imprintable-{version}.bin",
                          "devices/sonoff-dualr3/esphome-motor.yaml"))
        self.assertEqual(section["esphome"]["version"], version)
        self.assertIn(f'version: "{version}"', (folder / "esphome-motor.yaml").read_text(encoding="utf-8"))
        self.assertIn("devices/sonoff-dualr3/esphome-motor.yaml@v3.0.0\n",
                      (folder / "esphome-motor.yaml").read_text(encoding="utf-8"))

    def test_one_a_release_published_takes_the_next_version(self):
        self.published.return_value = True
        pin = self.esphome_pin(self.run_main("--device", "sonoff-pow-elite", "--no-docs"), "sonoff-pow-elite")
        self.assertEqual(pin["version"], f"{self.RELEASE}-3")
        self.assertEqual(pin["earlier_builds"], ["2098-12-01 00:00:00 +0000", "2099-01-01 00:00:00 +0000"])

    def test_one_never_released_writes_no_changelog_line_of_its_own(self):
        for key, argv, texts in (("sonoff-s60", [], "esphome_doc_texts"),
                                 ("sonoff-s61", ["--device", "sonoff-s61"], "beken_esphome_doc_texts")):
            with self.subTest(key), mock.patch.object(uf, texts, return_value=({}, None)) as written:
                self.run_main(*argv)
            self.assertFalse(written.call_args.kwargs["changelog"], key)

    def test_the_version_is_raised_only_when_asked(self):
        for key, argv, texts in (("sonoff-s60", [], "esphome_doc_texts"),
                                 ("sonoff-s61", ["--device", "sonoff-s61"], "beken_esphome_doc_texts")):
            for asked in ([], ["--raise-version"]):
                with self.subTest(key, asked=asked), mock.patch.object(uf, texts, return_value=({}, None)) as written:
                    self.run_main(*argv, *asked)
                self.assertEqual(written.call_args.kwargs["raise_version"], bool(asked), key)

    def test_another_espressif_devices_row_and_notice_say_its_build(self):
        pin = self.esphome_pin(self.run_main("--device", "sonoff-pow-elite"), "sonoff-pow-elite")
        readme = (self.root / "artifacts" / "README.md").read_text(encoding="utf-8")
        self.assertIn(f"| `{Path(pin['file']).name}` | sonoff-pow-elite | `{pin['sha256']}` |", readme)
        self.assertIn(f"`{pin['file']}`", (self.root / "NOTICES.md").read_text(encoding="utf-8"))

    def test_every_build_folded_writes_no_changelog_line(self):
        commands = {name: mock.Mock(return_value=0)
                    for name in ("command_esphome", "command_esphome_beken", "command_esphome_kind")}
        with mock.patch.multiple(uf, **commands), mock.patch.object(uf, "changelog_with") as line:
            self.run_main("--every-device")
        line.assert_not_called()

    def test_every_openbeken_build_folded_writes_no_changelog_line(self):
        with mock.patch.object(uf, "command_openbeken", return_value=0), \
                mock.patch.object(uf, "openbeken_pinned", return_value="1.18.320"), \
                mock.patch.object(uf, "changelog_with") as line, mock.patch("builtins.print"):
            self.assertEqual(uf.main(["openbeken", "1.18.320", "--every-device"]), 0)
        line.assert_not_called()

    def test_every_devices_config_is_adopted_from_the_release_to_come(self):
        # The release workflow holds every config to its tag, a device's not ready yet too.
        self.run_main("--device", "sonoff-pow-elite", "--no-docs")
        for key in (*self.BUILDS, "sonoff-nspanel"):
            config = (self.root / "devices" / key / "esphome.yaml").read_text(encoding="utf-8")
            self.assertIn(f"devices/{key}/esphome.yaml@v3.0.0\n", config, key)


class AdoptionReleaseTests(unittest.TestCase):
    def test_only_the_configs_name_the_release_they_are_adopted_from(self):
        # Each ESPHome build moves every config's package_import_url, and
        # nothing else, to the release to come: a page or test naming that
        # release would be left behind by the next. One shows a release
        # already out, as an example; an image keeps the release it was built at.
        tags = release_notes.adoption_tags()
        self.assertTrue(tags)
        tracked = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True,
                                 check=True).stdout.splitlines()
        left = []
        for name in tracked:
            if name.startswith("artifacts/") or Path(name).match(uf.kinds.ESPHOME_CONFIGS):
                continue
            try:
                text = (ROOT / name).read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue   # a picture, a file deleted and not yet committed
            left += [f"{name}: @{tag}" for tag in tags if f"@{tag}" in text]
        self.assertEqual(left, [])


class RaiseVersionTests(unittest.TestCase):
    """The changelog's line goes under the release to come; the tool's version
    is raised to it only with --raise-version, as the weekly update asks:
    pushing main with a new version releases it, so an update made by hand
    leaves it and says so."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.changelog, self.version_file = root / "CHANGELOG.md", root / "__init__.py"
        # 3.1.0 being worked on: its section written, the version not raised yet.
        self.changelog.write_text("# Changelog\n\n## 3.1.0\n\n- First.\n\n## 3.0.0\n\n- Old.\n", encoding="utf-8")
        self.version_file.write_text('"""The tool."""\n\n__version__ = "3.0.0"\n', encoding="utf-8")
        for name, value in (("CHANGELOG", self.changelog), ("VERSION_FILE", self.version_file)):
            mock.patch.object(uf, name, value).start()
        mock.patch.object(uf, "released", return_value=False).start()
        mock.patch.object(uf.shutil, "which", return_value="/usr/bin/docker").start()
        self.addCleanup(mock.patch.stopall)

    def version(self):
        return uf.VERSION.search(self.version_file.read_text(encoding="utf-8")).group(1)

    def test_without_it_the_line_is_written_and_the_version_left(self):
        texts = {}
        self.assertEqual(uf.changelog_with("Second.", texts), "3.1.0")
        self.assertIn("## 3.1.0\n\n- First.\n- Second.\n", texts[uf.CHANGELOG])
        self.assertNotIn(uf.VERSION_FILE, texts)
        self.assertEqual(uf.version_left(texts), ["tools/autoflash/__init__.py is still at 3.0.0: raising it to "
                                                  "3.1.0 and pushing main releases 3.1.0"])

    def test_with_it_the_version_is_raised_and_nothing_left(self):
        texts = {}
        uf.changelog_with("Second.", texts, raise_version=True)
        self.assertIn('\n__version__ = "3.1.0"\n', texts[uf.VERSION_FILE])
        self.assertEqual(uf.version_left(texts), [])

    def test_nothing_is_left_once_the_version_names_the_release(self):
        self.version_file.write_text('__version__ = "3.1.0"\n', encoding="utf-8")
        texts = {}
        uf.changelog_with("Second.", texts)
        self.assertEqual(uf.version_left(texts), [])
        self.assertEqual(uf.version_left({}), [])

    def every_device(self, project, *argv):
        """An every-device update, each device's own build stood in for: what
        it printed."""
        printed = []
        builds = {name: mock.Mock(return_value=0) for name in
                  ("command_esphome", "command_esphome_beken", "command_esphome_kind", "command_openbeken")}
        with mock.patch.object(uf, "stable_release", return_value={"tag_name": "2099.1.0"}), \
                mock.patch.object(uf, "built_versions", side_effect=[{"a": "1"}, {"a": "2"}]), \
                mock.patch.multiple(uf, **builds), \
                mock.patch("builtins.print", side_effect=lambda *a, **k: printed.append(" ".join(map(str, a)))):
            self.assertEqual(uf.main([project, "2099.1.0", "--every-device", *argv]), 0)
        return "\n".join(printed)

    def test_every_devices_update_raises_the_version_only_when_asked(self):
        for project, name in (("esphome", "ESPHome"), ("openbeken", "OpenBeken")):
            with self.subTest(project):
                self.version_file.write_text('__version__ = "3.0.0"\n', encoding="utf-8")
                printed = self.every_device(project)
                self.assertEqual(self.version(), "3.0.0")
                self.assertIn("tools/autoflash/__init__.py is still at 3.0.0", printed)
                self.assertIn(f"- {name} moved to", self.changelog.read_text(encoding="utf-8"))
                printed = self.every_device(project, "--raise-version")
                self.assertEqual(self.version(), "3.1.0")
                self.assertNotIn("still at", printed)

    def test_the_weekly_update_asks_for_it_on_each_update(self):
        workflow = (ROOT / ".github/workflows/firmware-update.yml").read_text(encoding="utf-8")
        calls = [line for line in workflow.splitlines()
                 if any(f"update_firmware.py {project} " in line for project in ("tasmota", "esphome", "openbeken"))]
        self.assertEqual(len(calls), 3, calls)
        for call in calls:
            self.assertIn(" --raise-version ", call)

    def test_each_update_takes_it(self):
        for project in ("tasmota", "esphome", "openbeken"):
            seen = []
            with mock.patch.object(uf, f"command_{project}", side_effect=lambda args: seen.append(args.raise_version) or 0):
                uf.main([project, "--raise-version"])
                uf.main([project])
            self.assertEqual(seen, [True, False], project)


class PublishableTests(unittest.TestCase):
    """What the firmware-update workflow's publish job pushes: the build job's
    commit, made running the releases' own tools, changing only what an update does."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.repo = Path(folder.name)
        uf.git("init", "-q", cwd=self.repo)
        self.files({"tools/autoflash/__init__.py": '"""The tool."""\n\n__version__ = "2.4.0"\n',
                    "artifacts/firmware.json": "{}\n", "tools/repo/lint.py": "print()\n"})
        self.base = self.commit()

    def files(self, files):
        for path, text in files.items():
            (self.repo / path).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / path).write_text(text, encoding="utf-8")

    def commit(self):
        uf.git("add", "-A", cwd=self.repo)
        uf.git("-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false",
               "commit", "-q", "--allow-empty", "-m", "c", cwd=self.repo)
        return uf.git("rev-parse", "HEAD", cwd=self.repo)

    def test_an_update_as_the_workflow_makes_one_is_publishable(self):
        self.files({"artifacts/firmware.json": '{"new": 1}\n', "artifacts/x-1.bin": "x",
                    "devices/sonoff-s60/esphome.yaml": "a: 1\n", "devices/sonoff-s60/esphome.md": "#\n",
                    "CHANGELOG.md": "## 2.4.1\n", "NOTICES.md": "n\n", ".gitignore": "!artifacts/x-1.bin\n",
                    "tools/autoflash/__init__.py": '"""The tool."""\n\n__version__ = "2.4.1"\n'})
        self.assertEqual(uf.unpublishable(self.base, self.commit(), cwd=self.repo), [])

    def test_code_is_not(self):
        self.files({"tools/repo/lint.py": "import os\n", "devices/sonoff-s60/hook.py": "x\n"})
        problems = uf.unpublishable(self.base, self.commit(), cwd=self.repo)
        self.assertEqual(sorted(problems), ["devices/sonoff-s60/hook.py: an update never changes it",
                                            "tools/repo/lint.py: an update never changes it"])

    def test_the_version_file_only_by_its_version(self):
        self.files({"tools/autoflash/__init__.py": '"""The tool."""\nimport os\n__version__ = "2.4.1"\n'})
        problems = uf.unpublishable(self.base, self.commit(), cwd=self.repo)
        self.assertEqual(problems, ["tools/autoflash/__init__.py: '-' is more than the version",
                                    "tools/autoflash/__init__.py: '+import os' is more than the version"])

    def test_only_one_commit_on_main(self):
        self.files({"artifacts/firmware.json": "{}\n{}\n"})
        self.commit()
        self.files({"artifacts/firmware.json": "{}\n{}\n{}\n"})
        self.assertEqual(uf.unpublishable(self.base, self.commit(), cwd=self.repo),
                         [f"{uf.git('rev-parse', 'HEAD', cwd=self.repo)} is not one commit on {self.base}"])


class TablesTests(unittest.TestCase):
    """esp32 tables: each layout's table published as a real device's sector,
    byte for byte, never one built from a list of its entries."""

    def setUp(self):
        self.published = {}
        publish = mock.patch.object(uf, "publish", side_effect=lambda section, key, file, data, record:
                                    self.published.__setitem__(file, data))
        # A public dump stood in for by a flash holding the table published
        # from it, where that dump has it.
        fetched = mock.patch.object(public_dump, "fetched", side_effect=self.dump)
        publish.start(), fetched.start()
        self.addCleanup(mock.patch.stopall)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    @staticmethod
    def dump(dump):
        key = next(key for key, each in public_dump.DUMPS.items() if each is dump)
        flash = bytearray(b"\xff" * 0x10000)
        flash[0x8000:0x9000] = layouts.of(key).table
        return bytes(flash)

    def given(self, data: bytes) -> Path:
        path = self.folder / "flash.bin"
        path.write_bytes(data)
        return path

    def test_each_is_published_as_it_was_byte_for_byte(self):
        uf.esp32_tables({})
        self.assertEqual(self.published, {layout.table_file: (ROOT / layout.table_file).read_bytes()
                                          for layout in layouts.ALL if layout is not layouts.SONOFF_DUAL_OTA})

    def test_a_readouts_whole_flash_gives_the_table_where_its_firmware_reads_it(self):
        flash = bytearray(b"\xff" * 0x20000)
        flash[0xC000:0xD000] = layouts.SONOFF_BASICR4.table
        uf.esp32_tables({}, {"sonoff-basicr4": self.given(bytes(flash))})
        self.assertEqual(self.published[layouts.SONOFF_BASICR4.table_file], layouts.SONOFF_BASICR4.table)

    def test_a_table_built_from_its_entries_with_a_flag_lost_is_refused(self):
        # The BASICR4's once was: esp_secure_cert's encrypted flag left out.
        rows = tuple((*row[:5], 0) for row in public_dump.BASICR4_TABLE.partitions)
        rebuilt = public_dump.Table(0xC000, rows).sector()
        parse = uf.parse_partition_sector(rebuilt)  # a sound table, but not the real one
        self.assertTrue(parse["entries"])
        with self.assertRaisesRegex(uf.UpdateError, "not the one read from a real device"):
            uf.esp32_tables({}, {"sonoff-basicr4": self.given(rebuilt)})
        self.assertEqual(self.published, {})

    def test_a_stand_in_that_differs_from_the_real_table_is_refused(self):
        rows = tuple((*row[:5], 0) for row in public_dump.BASICR4_TABLE.partitions)
        with mock.patch.object(public_dump, "BASICR4_TABLE", public_dump.Table(0xC000, rows)), \
                mock.patch.dict(public_dump.UPDATES, {"sonoff-basicr4": dataclasses.replace(
                    public_dump.UPDATES["sonoff-basicr4"], table=public_dump.Table(0xC000, rows))}):
            with self.assertRaisesRegex(uf.UpdateError, "stand-in table"):
                uf.esp32_tables({})

    def test_a_sector_that_is_no_sound_table_is_refused(self):
        table = bytearray(layouts.SONOFF_BASICR4.table)
        table[0x400] = 0  # past the MD5 record, where all is erased
        with self.assertRaisesRegex(uf.UpdateError, "no sound partition table"):
            uf.esp32_tables({}, {"sonoff-basicr4": self.given(bytes(table))})

    def test_a_layout_not_known_is_refused(self):
        with self.assertRaisesRegex(uf.UpdateError, "no such layout"):
            uf.esp32_tables({}, {"sonoff-example": self.given(b"")})

    def test_table_from_is_key_equals_file(self):
        self.assertEqual(uf.table_from("sonoff-basicr4=a/flash.bin"), ("sonoff-basicr4", Path("a/flash.bin")))
        with self.assertRaises(argparse.ArgumentTypeError):
            uf.table_from("flash.bin")


class BluetoothTests(unittest.TestCase):
    """No helper build has Bluetooth (update_firmware.without_bluetooth): the
    tool never uses it, and on the BK7238 the SDK's BLE erased the
    bootloader. Each family's configuration leaves it out, and a build whose
    configuration as built has it, or does not say, is refused."""

    def refused(self, text):
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "config"
            if text is not None:
                config.write_text(text, encoding="utf-8")
            for line in (uf.ESPIDF_NO_BLUETOOTH, uf.LIBRETINY_NO_BLUETOOTH):
                try:
                    uf.without_bluetooth(config, line, "the bridge")
                except uf.UpdateError:
                    continue
                return False
            return True

    def test_a_build_with_bluetooth_is_refused(self):
        self.assertTrue(self.refused("CONFIG_BT_ENABLED=y\n"))
        self.assertTrue(self.refused("// CFG_SUPPORT_BLE = 1\n#define CFG_SUPPORT_BLE 1\n"))
        self.assertTrue(self.refused(None))
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "sdkconfig.autoflash-bridge"
            config.write_text("CONFIG_IDF_TARGET=\"esp32c3\"\n# CONFIG_BT_ENABLED is not set\n", encoding="utf-8")
            uf.without_bluetooth(config, uf.ESPIDF_NO_BLUETOOTH, "the bridge")
            config.write_text("#ifdef CFG_SUPPORT_BLE\n#undef CFG_SUPPORT_BLE\n#endif\n#define CFG_SUPPORT_BLE 0\n",
                              encoding="utf-8")
            uf.without_bluetooth(config, uf.LIBRETINY_NO_BLUETOOTH, "the bridge")

    def test_each_familys_configuration_leaves_it_out(self):
        espidf = (ROOT / "firmware/helper/espidf/sdkconfig.defaults").read_text(encoding="utf-8").splitlines()
        self.assertIn("CONFIG_BT_ENABLED=n", espidf)
        libretiny = (ROOT / "firmware/helper/libretiny/platformio.ini").read_text(encoding="utf-8")
        self.assertRegex(libretiny, r"\ncustom_options\.sys_config#h =\n(    \S+\n)*    CFG_SUPPORT_BLE=0\n")


class Esp8266TasmotaTests(unittest.TestCase):
    """Official Tasmota's ESP8266 files checked as the route writes them
    (check_esp8266_tasmota). Made-up files of the right shapes."""

    @staticmethod
    def files(lite: int = 0x7E000, app: int = 0xA2000) -> dict[str, bytes]:
        import gzip
        full = eboot_image(app, 1)
        return {"app": full, "lite": eboot_image(lite, 2), "update": gzip.compress(full)}

    def test_the_pinned_shapes_pass(self):
        uf.check_esp8266_tasmota(self.files())

    def test_lite_must_end_below_user2(self):
        with self.assertRaisesRegex(uf.UpdateError, "past user2 at 0x81000"):
            uf.check_esp8266_tasmota(self.files(lite=0x81010))

    def test_each_image_is_eboot_then_an_app(self):
        files = self.files()
        files["lite"] = b"\xea" + files["lite"][1:]
        with self.assertRaisesRegex(uf.UpdateError, "tasmota-lite.bin is not eboot's sector"):
            uf.check_esp8266_tasmota(files)

    def test_the_update_is_the_full_build_compressed(self):
        files = self.files()
        files["update"] = files["lite"]
        with self.assertRaisesRegex(uf.UpdateError, "not gzip"):
            uf.check_esp8266_tasmota(files)
        import gzip
        files["update"] = gzip.compress(files["lite"])
        with self.assertRaisesRegex(uf.UpdateError, "is not tasmota.bin compressed"):
            uf.check_esp8266_tasmota(files)

    def test_lite_has_room_to_stage_the_update_before_its_settings(self):
        import gzip
        import random
        files = self.files()
        # A full build that does not compress: its update takes as much room as it.
        noise = bytearray(eboot_image(0x7E000, 0))
        noise[0x1020:-16] = random.Random(1).randbytes(0x7E000 - 0x1020 - 16)
        files["app"], files["update"] = bytes(noise), gzip.compress(bytes(noise))
        with self.assertRaisesRegex(uf.UpdateError, "no room to stage tasmota.bin.gz"):
            uf.check_esp8266_tasmota(files)

    def test_lites_web_page_stages_the_update_a_sector_past_lites_end(self):
        import gzip
        from tools.espressif import esp8266_tasmota
        files = self.files(lite=0x81000)
        room = esp8266_tasmota.upload_room(0x81000)
        # A full build that does not compress (stored), its update a byte past
        # the room: it would fit only without Tasmota's sector short of free space.
        app = room - 0x1000
        while len(gzip.compress(eboot_image(app, 0), compresslevel=0)) <= room:
            app += 16
        files["app"] = eboot_image(app, 0)
        files["update"] = gzip.compress(files["app"], compresslevel=0)
        self.assertLessEqual(len(files["update"]), room + 0x1000)
        with self.assertRaisesRegex(uf.UpdateError, "no room to stage tasmota.bin.gz"):
            uf.check_esp8266_tasmota(files)
        files["app"] = eboot_image(app - 16, 0)
        files["update"] = gzip.compress(files["app"], compresslevel=0)
        uf.check_esp8266_tasmota(files)

    def test_the_full_build_must_leave_the_pinned_installer_room(self):
        from tools.autoflash.routes.esp8266 import sonoff
        from tools.espressif import esp8266_tasmota
        # The longest build that leaves the pinned installer's upload, and a sector more.
        app = esp8266_tasmota.UPLOAD_END - esp8266_tasmota.UPLOAD_GAP - sonoff.pinned_installer_upload_size()
        uf.check_esp8266_tasmota(self.files(app=app))
        with self.assertRaisesRegex(uf.UpdateError, r"^tasmota.bin: .* short of the installer's .*: see "
                                    r"docs/espressif-research.md, 'Room for an upload to Tasmota \(ESP8266\)'"):
            uf.check_esp8266_tasmota(self.files(app=app + 16))

    def test_it_follows_the_esp32c3s_release_and_pins_each_file(self):
        files = self.files()
        names = {f"https://github.com/arendst/Tasmota/releases/download/v16.0.0/{name}": files[key]
                 for key, name in uf.ESP8266_FILES.items()}
        pins = {"espressif": {"esp32c3": {"tasmota": {"version": "16.0.0", "tag": "v16.0.0", "commit": "c" * 40}}}}
        with mock.patch.object(uf, "download", side_effect=names.__getitem__), mock.patch("builtins.print"):
            uf.esp8266_tasmota(pins)
        pinned = pins["espressif"]["esp8266"]["tasmota"]
        self.assertEqual((pinned["version"], pinned["tag"], pinned["commit"]), ("16.0.0", "v16.0.0", "c" * 40))
        self.assertEqual({key: (file["name"], file["size"]) for key, file in pinned["files"].items()},
                         {key: (name, len(files[key])) for key, name in uf.ESP8266_FILES.items()})
        self.assertIs(uf.OTHER_CHIPS_TASMOTA["esp8266"], uf.esp8266_tasmota)
        self.assertEqual(uf.CHIP_FAMILY["esp8266"], "espressif")


class Esp8266ESPHomeTests(unittest.TestCase):
    """The S20's ESPHome, on an ESP8266: built on Arduino (build_arduino),
    checked as what it is (check_esp8266_esphome) and against the installer's
    high link where its build is named, and published as the other Espressif
    devices' are, in a made-up checkout."""

    RELEASE = "2099.1.0"
    VERSION = f"{RELEASE}-1"
    PROJECT = "liberator.sonoff-s20"

    def image(self, extra: bytes = b"") -> bytes:
        from tests.autoflash.test_imprint import placeholder_payload
        from tests.espressif.test_esp8266_image import elf2bin
        return elf2bin(app_rodata=placeholder_payload() + f"{self.VERSION}\0{self.PROJECT}\0{self.RELEASE}\0"
                       "autoflash_wifi\0 2099-01-02 00:00:00 +0000\0".encode() + extra)

    def test_it_is_built_by_the_command_of_the_other_espressif_devices(self):
        self.assertIs(uf.esphome_command(uf.kinds.SONOFF_S20), uf.command_esphome_kind)

    def test_a_build_as_meant_passes(self):
        uf.check_esp8266_esphome(self.image(), "the build", [self.VERSION.encode(), self.PROJECT.encode()])

    def test_what_the_build_was_to_hold_is_held(self):
        with self.assertRaisesRegex(uf.UpdateError, "does not hold 'liberator.other'"):
            uf.check_esp8266_esphome(self.image(), "the build", [b"liberator.other"])

    def test_one_with_the_builders_paths_or_no_placeholders_is_refused(self):
        with self.assertRaisesRegex(uf.UpdateError, "paths from the computer"):
            uf.check_esp8266_esphome(self.image(b"/home/someone/x.cpp\0"), "the build", [])
        from tests.espressif.test_esp8266_image import elf2bin
        with self.assertRaisesRegex(uf.UpdateError, "no untouched Wi-Fi placeholders"):
            uf.check_esp8266_esphome(elf2bin(), "the build", [])

    def test_one_not_intact_is_refused(self):
        changed = bytearray(self.image())
        changed[-40] ^= 0xFF
        with self.assertRaisesRegex(uf.UpdateError, "fails its own integrity check"):
            uf.check_esp8266_esphome(bytes(changed), "the build", [])

    def test_its_build_is_read_from_arduinos_output_with_the_cores_version(self):
        with tempfile.TemporaryDirectory() as folder:
            workdir, config = Path(folder), Path(folder) / "devices" / "esphome.yaml"
            config.parent.mkdir()
            config.write_text('esphome:\n  name: esphome\n  project:\n    name: x\n    version: "1"\n', encoding="utf-8")
            out = workdir / ".esphome" / "build" / "esphome" / ".pioenvs" / "esphome"
            out.mkdir(parents=True)
            (out / "firmware.bin").write_bytes(b"the image")
            (out / "build.ninja").write_text("cc -I/config/.esphome/arduino8266/frameworks/3.1.2-esphome.3/cores "
                                             "-I/config/.esphome/arduino8266/frameworks/3.1.2-esphome.3/tools\n",
                                             encoding="utf-8")
            with mock.patch.object(uf, "docker") as docker, mock.patch("builtins.print"):
                self.assertEqual(uf.build_arduino("esphome@sha256:d", config, "2099.1.0-1", workdir),
                                 (b"the image", "3.1.2-esphome.3"))
            self.assertIn("compile", docker.call_args.args)

    def room(self, size: int, user2: int = 0x81000, high: int = 0xAD000) -> str:
        from tools.autoflash.routes.esp8266 import images as esp8266_images
        found = esp8266_images.Build("5.0.0", {esp8266_images.USER2: esp8266_images.Link("user2.bin", user2, b""),
                                               esp8266_images.HIGH: esp8266_images.Link("high.bin", high, b"")},
                                     0xF5000)
        with mock.patch.dict(uf.os.environ, {esp8266_images.HELPER_BUILD: "/a/build"}), \
                mock.patch.object(esp8266_images, "build", return_value=found):
            return uf.esp8266_room(uf.kinds.SONOFF_S20, b"x" * size, "the build")

    def test_the_room_in_front_of_user2_and_beside_its_own_update_is_said(self):
        said = self.room(0x6E000)
        self.assertIn("77,824 bytes to spare in front of user2's start at 0x81000", said)
        self.assertIn(f"{0xFB000 - 2 * 0x6E000:,} bytes spare beside an update of its own", said)

    def test_the_high_link_is_held_to_where_it_is_the_lower(self):
        self.assertIn("4,096 bytes to spare in front of the installer's high link at 0x70000",
                      self.room(0x6F000, high=0x70000))

    def test_one_that_ends_past_user2_is_refused(self):
        from tools.autoflash.routes.esp8266 import esphome as esp8266_esphome
        # On 1 MB its own update binds first; past user2 alone with more room for it.
        with mock.patch.object(esp8266_esphome, "UPDATE_END", 0x200000), \
                self.assertRaisesRegex(uf.UpdateError, "ends at 0x82000, past user2's start at 0x81000"):
            self.room(0x81001, high=0x200000)

    def test_one_its_own_update_would_not_fit_beside_is_refused(self):
        with self.assertRaisesRegex(uf.UpdateError, "ends at 0x7e000, too far for an update of its own.*0xfb000"):
            self.room(0x7D001)

    def test_with_no_installers_build_named_the_published_ones_links_are_held_to(self):
        with mock.patch.dict(uf.os.environ, {}, clear=True):
            said = uf.esp8266_room(uf.kinds.SONOFF_S20, b"x" * 0x1000, "the build")
        self.assertIn("bytes to spare in front of user2's start at 0x81000", said)

    def test_it_is_published_as_the_other_espressif_devices_are(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "artifacts").mkdir()
            (root / "devices" / "sonoff-s20").mkdir(parents=True)
            (root / "devices" / "sonoff-s20" / "esphome.yaml").write_text(
                'esphome:\n  name: esphome\n  project:\n    name: liberator.sonoff-s20\n    version: "0"\n'
                "dashboard_import:\n  package_import_url: github://someone/repo/devices/sonoff-s20/esphome.yaml@v2.0.0\n",
                encoding="utf-8")
            (root / "artifacts" / "firmware.json").write_text(json.dumps({"espressif": {}}), encoding="utf-8")
            for name in ("SHA256SUMS", "README.md"):
                (root / "artifacts" / name).write_text("", encoding="utf-8")
            (root / ".gitignore").write_text("!artifacts/firmware.json\n", encoding="utf-8")
            (root / "CHANGELOG.md").write_text("# Changelog\n\n## 3.0.0\n\n- First.\n", encoding="utf-8")
            image = self.image()
            with mock.patch.multiple(uf, ROOT=root, FIRMWARE_JSON=root / "artifacts" / "firmware.json",
                                     SHA256SUMS=root / "artifacts" / "SHA256SUMS", GITIGNORE=root / ".gitignore",
                                     BUILD_CACHE=root / "build", CHANGELOG=root / "CHANGELOG.md"), \
                    mock.patch.object(uf, "released", return_value=False), \
                    mock.patch.object(uf, "published_by_a_release", return_value=False), \
                    mock.patch.object(uf, "stable_release", return_value={"tag_name": self.RELEASE}), \
                    mock.patch.object(uf, "esphome_builder", return_value="esphome@sha256:d"), \
                    mock.patch.object(uf, "check_esphome_internals"), \
                    mock.patch.object(uf, "build_arduino", return_value=(image, "3.1.2-esphome.3")) as built, \
                    mock.patch.object(uf, "build") as esp_idf_build, \
                    mock.patch.object(uf, "inputs_record", return_value={"inputs_sha256": "0" * 64}), \
                    mock.patch.object(uf.shutil, "which", return_value="/usr/bin/docker"), \
                    mock.patch("builtins.print"):
                self.assertEqual(uf.main(["esphome", self.RELEASE, "--device", "sonoff-s20", "--no-docs"]), 0)
            esp_idf_build.assert_not_called()
            self.assertEqual(built.call_args.args[1:3], (root / "devices/sonoff-s20/esphome.yaml", self.VERSION))
            pin = json.loads((root / "artifacts" / "firmware.json").read_text(encoding="utf-8"))["espressif"]["sonoff-s20"]["esphome"]
            file = f"artifacts/esphome-sonoff-s20-imprintable-{self.VERSION}.bin"
            self.assertEqual((pin["file"], pin["version"], pin["esphome"], pin["arduino"], pin["config"]),
                             (file, self.VERSION, self.RELEASE, "3.1.2-esphome.3", "devices/sonoff-s20/esphome.yaml"))
            self.assertNotIn("esp_idf", pin)
            self.assertEqual(pin["built"], "2099-01-02 00:00:00 +0000")
            self.assertEqual((root / file).read_bytes(), image)
            self.assertIn(f"{pin['sha256']}  {Path(file).name}", (root / "artifacts" / "SHA256SUMS").read_text(encoding="utf-8"))
            self.assertIn(f"!{file}\n", (root / ".gitignore").read_text(encoding="utf-8"))
            config = (root / "devices" / "sonoff-s20" / "esphome.yaml").read_text(encoding="utf-8")
            self.assertIn(f'version: "{self.VERSION}"', config)
            self.assertIn("esphome.yaml@v3.0.0\n", config)


class Esp8266BridgeTests(unittest.TestCase):
    """`esp8266 bridge`: build.sh's build checked as a run checks it, then
    each link published and pinned under the chip's bridge as the build
    records it. Made-up images; build.sh is not run."""

    @staticmethod
    def stage(chip, dest):
        """Stands in for staging: the build's Dockerfile, which the SDK's commit is read from."""
        (dest / "firmware/helper/esp8266").mkdir(parents=True)
        (dest / "firmware/helper/esp8266/build.Dockerfile").write_bytes(
            (ROOT / "firmware/helper/esp8266/build.Dockerfile").read_bytes())

    def publish(self, version: str = "5.0.0", e9: int | None = 296_288, app: int = 667_056) -> tuple[Path, dict]:
        """`e9`, the length of the build's user1-e9.bin; `app`, of the pinned
        Tasmota's full build (16.0.0's, leaving 356,352 bytes for an upload)."""
        from tests.autoflash.routes.esp8266.test_images import write_build
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        (root / "artifacts").mkdir()
        tasmota = {"version": "16.0.0", "files": {"app": {"name": "tasmota.bin", "size": app}}}
        (root / "artifacts" / "firmware.json").write_text(json.dumps({"espressif": {"esp8266": {"tasmota": tasmota}}}),
                                                          encoding="utf-8")
        (root / "artifacts" / "SHA256SUMS").write_text("", encoding="utf-8")
        (root / ".gitignore").write_text("!artifacts/firmware.json\n", encoding="utf-8")

        def build(command, **_kwargs):
            cache = root / "build"
            self.assertEqual(command, [str(cache / "bridge-esp8266" / uf.ESP8266_BRIDGE_DIR / "build.sh"),
                                       str(cache / "bridge-esp8266-out")])   # the staged script, not the tree's
            out = Path(command[1])
            out.mkdir(parents=True)
            self.files = write_build(out, e9=e9)
            record = json.loads((out / "build.json").read_text(encoding="utf-8"))
            (out / "build.json").write_text(json.dumps({**record, "version": version}), encoding="utf-8")
            return subprocess.CompletedProcess(command, 0, "", "")

        with mock.patch.multiple(uf, ROOT=root, FIRMWARE_JSON=root / "artifacts" / "firmware.json",
                                 SHA256SUMS=root / "artifacts" / "SHA256SUMS", GITIGNORE=root / ".gitignore",
                                 FIRMWARE_BUILD_CACHE=root / "build"), \
                mock.patch.object(uf.subprocess, "run", side_effect=build), \
                mock.patch.object(uf, "bridge_version", return_value="5.0.0"), \
                mock.patch.object(uf, "stage_inputs", side_effect=self.stage), \
                mock.patch.object(uf, "inputs_record", return_value={"inputs_sha256": "0" * 64}), \
                mock.patch("builtins.print"):
            pins = uf.load_pins()
            uf.esp8266_bridge(pins)
        return root, pins

    def test_each_link_is_published_and_pinned_as_its_build_records_it(self):
        root, pins = self.publish()
        pin = pins["espressif"]["esp8266"]["bridge"]
        self.assertEqual((pin["version"], pin["links_end"]), ("5.0.0", "0xf5000"))
        self.assertRegex(pin["rtos_sdk"], r"^[0-9a-f]{40}$")
        sums = (root / "artifacts" / "SHA256SUMS").read_text(encoding="utf-8")
        for name, data in self.files.items():
            entry = pin["files"][name]
            self.assertEqual(entry["file"], f"artifacts/autoflash-bridge-esp8266-5.0.0-{name}")
            self.assertEqual((root / entry["file"]).read_bytes(), data)
            self.assertIn(f"{entry['sha256']}  {Path(entry['file']).name}\n", sums)
            self.assertIn(f"!{entry['file']}\n", (root / ".gitignore").read_text(encoding="utf-8"))
        self.assertEqual(pin["files"]["high.bin"]["link"], "0xad000")
        self.assertEqual(len(uf.file_pins(pins["espressif"])), len(self.files))

    def test_a_build_at_another_version_than_the_cores_is_refused(self):
        with self.assertRaisesRegex(uf.UpdateError, "says 5.0.1, not the core's 5.0.0"):
            self.publish(version="5.0.1")

    def test_a_build_that_does_not_serve_every_layout_there_is_is_refused(self):
        from tools.autoflash.routes.esp8266 import images
        from tools.espressif import esp8266_boot
        with mock.patch.dict(images.LAYOUTS, {"esp8266-1m1m": esp8266_boot.layout_of(5)}), self.assertRaisesRegex(
                uf.UpdateError, "for esp8266-1m1m, cannot be used: its user links are not where"):
            self.publish()

    def test_a_build_whose_upload_at_l2_the_pinned_tasmota_leaves_no_room_for_is_refused(self):
        # tasmota-sensors 16.0.0 leaves 282,624 bytes; the upload is eboot's
        # sector, the e9 image padded to a sector, then the Wi-Fi sector.
        self.publish(e9=282_624 - 2 * 4096, app=739_088)
        with self.assertRaisesRegex(uf.UpdateError, r"^the ESP8266 bridge 5.0.0: Tasmota's 739,088-byte build "
                                    r"leaves 282,624 bytes .* 4,096 short of the installer's 286,720 .*: see "
                                    r"docs/espressif-research.md, 'Room for an upload to Tasmota \(ESP8266\)'"):
            self.publish(e9=282_624 - 2 * 4096 + 1, app=739_088)

    def test_a_build_without_user1s_e9_image_is_refused(self):
        with self.assertRaisesRegex(uf.UpdateError, "has no user1-e9.bin"):
            self.publish(e9=None)

    def test_a_build_whose_e9_image_is_past_where_the_installer_finds_its_wifi_is_refused(self):
        from tools.autoflash.routes.esp8266 import images
        self.publish(e9=images.E9_MOST, app=0)
        with self.assertRaisesRegex(uf.UpdateError, "user1-e9.bin is 323,585 bytes, over the 323,584"):
            self.publish(e9=images.E9_MOST + 1, app=0)


class SettingsTemplateTests(unittest.TestCase):
    """A chip's settings template from the record its Tasmota saved as it first
    started (settings_template): its network taken out, published under its
    chip's name, refused for another chip family or release. Made-up records."""

    def record(self, config_version: int, version: int | None = None) -> bytes:
        from tools.autoflash import tasmota_settings as ts
        record = bytearray(ts.SIZE)
        record[0:2] = ts.CFG_HOLDER.to_bytes(2, "little")
        record[8:12] = (version or ts.TEMPLATE_VERSION).to_bytes(4, "little")
        record[ts.CONFIG_VERSION] = config_version
        return ts.with_text(ts.with_crc(bytes(record)), ts.SET_STASSID1, "home-wifi")

    def publish(self, record: bytes, chip):
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.object(uf, "FIRMWARE_BUILD_CACHE", Path(folder)), \
                mock.patch.object(uf, "publish") as published:
            (Path(folder) / f"template-{chip.key}.bin").write_bytes(record)
            uf.settings_template({"espressif": {}}, chip)
        return published.call_args.args

    def test_the_esp8266s_is_published_under_its_name_with_no_network(self):
        from tools.autoflash import tasmota_settings as ts
        from tools.espressif import chips
        section, key, name, template, _ = self.publish(self.record(0), chips.ESP8266)
        self.assertEqual((key, name), ("settings_template", "artifacts/tasmota-settings-template-esp8266-15.6.0.0.bin"))
        self.assertEqual(ts.text(template, ts.SET_STASSID1), "")
        self.assertEqual(ts.problems(template, chips.ESP8266.config_version), [])
        self.assertIs(uf.ESP8266_PARTS["template"], uf.esp8266_template)

    def test_a_record_of_another_chip_family_or_release_is_refused(self):
        from tools.espressif import chips
        with self.assertRaisesRegex(uf.UpdateError, "not usable: it is for chip family 1"):
            self.publish(self.record(1), chips.ESP8266)
        with self.assertRaisesRegex(uf.UpdateError, "not usable: it is from Tasmota 16.0.0.0"):
            self.publish(self.record(0, 0x10000000), chips.ESP8266)


if __name__ == "__main__":
    unittest.main()
