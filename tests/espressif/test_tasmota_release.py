"""tools/espressif/tasmota_release.py: official Tasmota's files, fetched for
a bundle, tried again through a passing trouble (hostsys.download), and the
bundle of them alone."""
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools.espressif import chips, tasmota_release as migration

ROOT = Path(__file__).resolve().parents[2]
LOCAL = ROOT / "captures" / "safeboot-recovery-migration"
# Official Tasmota's files of the release pinned now, as a run left them.
FILES = {name: LOCAL / f"tasmota32c3{suffix}" for name, suffix in
         (("factory", ".factory.bin"), ("safeboot", "-safeboot.bin"), ("app", ".bin"))}
PINS = migration.official_pins(chips.ESP32C3)
HAVE_OFFICIAL = all(path.exists() and hashlib.sha256(path.read_bytes()).hexdigest() == PINS[name]["sha256"]
                    for name, path in FILES.items())


partition_sector = migration.partition_sector


class TargetTableTests(unittest.TestCase):
    def test_the_table_written_is_tasmotas_with_the_identitys_sector(self):
        from tools.espressif import layouts
        official = partition_sector(migration.OFFICIAL_PARTITIONS)
        self.assertEqual(migration.sha256_bytes(official), migration.OFFICIAL_TABLE_SHA256)  # as the factory image has it
        table = migration.target_table(official)
        self.assertEqual(migration.sha256_bytes(table), migration.TARGET_TABLE_SHA256)
        entries = {e["label"]: e for e in migration.parse_partition_sector(table)["entries"]}
        self.assertEqual((entries["spiffs"]["offset"], entries["spiffs"]["end"]), (0x3B0000, 0x3FF000))
        self.assertEqual((entries["sonoff"]["type"], entries["sonoff"]["subtype"], entries["sonoff"]["offset"],
                          entries["sonoff"]["end"]), (0x01, 0x40, 0x3FF000, 0x400000))
        # Everything else as Tasmota has it.
        self.assertEqual(migration.parse_partition_sector(table)["entries"][:4],
                         migration.parse_partition_sector(official)["entries"][:4])
        for other in (partition_sector(migration.TARGET_PARTITIONS), layouts.SONOFF_DUAL_OTA.table):
            with self.assertRaisesRegex(ValueError, "partition entries differ|official"):
                migration.target_table(other)


class TasmotaTableTests(unittest.TestCase):
    """A bundle's table (validate_official) is either Tasmota table this tool
    converts to: a device converted before the identity's sector was added
    has Tasmota's own."""

    def test_either_reviewed_table_is_taken(self):
        for partitions in (migration.TARGET_PARTITIONS, migration.OFFICIAL_PARTITIONS):
            with self.subTest(entries=len(partitions)):
                migration.require_tasmota_table(migration.parse_partition_sector(partition_sector(partitions)))

    def test_any_other_is_refused(self):
        changed = tuple(entry if entry[0] != "spiffs" else (*entry[:4], 0x040000, 0)
                        for entry in migration.OFFICIAL_PARTITIONS)
        with self.assertRaisesRegex(ValueError, "partition entries differ"):
            migration.require_tasmota_table(migration.parse_partition_sector(partition_sector(changed)))


class DownloadTests(unittest.TestCase):
    def test_the_official_files_are_fetched_through_the_retrying_download(self):
        with mock.patch.object(migration.hostsys, "download", return_value=b"file") as fetched:
            self.assertEqual(migration.download("https://example.invalid/file"), b"file")
        self.assertEqual(fetched.call_args.args[0].full_url, "https://example.invalid/file")
        self.assertIs(fetched.call_args.kwargs["say"], migration.output.detail)


class RequireOfficialTests(unittest.TestCase):
    def manifest(self):
        return {"official_release": migration.official_release(),
                "artifacts": {name: dict(pin) for name, pin in PINS.items()}}

    def test_the_official_files_alone_are_enough(self):
        self.assertIsNone(migration.require_official_artifacts(self.manifest(), current_only=True))

    def test_a_file_other_than_the_pinned_one_is_refused(self):
        manifest = self.manifest()
        manifest["artifacts"]["app"]["sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "app sha256 differs"):
            migration.require_official_artifacts(manifest)
        del manifest["artifacts"]["safeboot"]
        with self.assertRaisesRegex(ValueError, "no pinned safeboot"):
            migration.require_official_artifacts(manifest)

    def test_another_release_is_refused(self):
        manifest = self.manifest()
        manifest["official_release"] = {"tag": "v0.0.0", "tasmota_commit": "0" * 40}
        with self.assertRaisesRegex(ValueError, "identity differs"):
            migration.require_official_artifacts(manifest)


@unittest.skipUnless(HAVE_OFFICIAL, "official Tasmota's pinned files are not on this computer")
class BuildOfficialTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.out = Path(directory.name) / "bundle"
        by_url = {url: FILES[name].read_bytes() for name, url in
                  migration.release_urls(migration.tasmota_pin(chips.ESP32C3)).items()}
        patch = mock.patch.object(migration, "download", side_effect=lambda url: by_url[url])
        patch.start()
        self.addCleanup(patch.stop)
        self.quiet = mock.patch.object(migration.output, "detail")
        self.quiet.start()
        self.addCleanup(self.quiet.stop)

    def test_it_holds_the_official_files_and_checks_out(self):
        manifest_path = migration.build_official(self.out, chips.ESP32C3)
        manifest = migration.validate_official(manifest_path, current_only=True)
        self.assertEqual(set(manifest["artifacts"]), {"factory", "safeboot", "app", "target_table"})
        self.assertEqual(manifest["official_release"], migration.official_release())

    def test_a_file_changed_after_is_found(self):
        manifest_path = migration.build_official(self.out, chips.ESP32C3)
        app = self.out / "tasmota32c3.bin"
        app.write_bytes(b"\0" + app.read_bytes()[1:])
        with self.assertRaisesRegex(ValueError, "app SHA-256 changed"):
            migration.validate_official(manifest_path)

    def test_a_failed_download_leaves_no_manifest(self):
        with mock.patch.object(migration, "download", side_effect=OSError("offline")), \
                self.assertRaisesRegex(migration.BundleError, "could not download"):
            migration.build_official(self.out, chips.ESP32C3)
        self.assertFalse((self.out / "manifest.json").exists())


if __name__ == "__main__":
    unittest.main()
