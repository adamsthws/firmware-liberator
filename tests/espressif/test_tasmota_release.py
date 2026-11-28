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
    """A bundle's table (validate_official) is the one this tool converts to,
    with the identity's sector: S1 writes it and H1 checks it."""

    def test_the_table_with_the_identitys_sector_is_taken(self):
        migration.require_target_table(migration.parse_partition_sector(
            migration.target_table(partition_sector(migration.OFFICIAL_PARTITIONS))))

    def test_tasmotas_own_as_an_earlier_version_kept_it_is_refused(self):
        with self.assertRaisesRegex(ValueError, "Tasmota's own, without the sector"):
            migration.require_target_table(migration.parse_partition_sector(
                partition_sector(migration.OFFICIAL_PARTITIONS)))

    def test_any_other_is_refused(self):
        changed = tuple(entry if entry[0] != "spiffs" else (*entry[:4], 0x040000, 0)
                        for entry in migration.TARGET_PARTITIONS)
        with self.assertRaisesRegex(ValueError, "partition entries differ"):
            migration.require_target_table(migration.parse_partition_sector(partition_sector(changed)))

    def test_a_bundle_made_by_2_3_0_is_one_this_version_cannot_use(self):
        # Seen in the fault suite: update>esphome:U1:cancel-switch, a device
        # converted by 2.3.0 run to Tasmota, stopped at S1 ("not the Tasmota
        # layout this tool converts to") on every run, A5 having taken the
        # bundle 2.3.0 made, its table Tasmota's own. Made-up official files,
        # pinned as the real ones are.
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            files = {"factory": b"factory", "safeboot": b"safeboot", "app": b"app",
                     "target_table": partition_sector(migration.OFFICIAL_PARTITIONS)}
            for name, data in files.items():
                (folder / name).write_bytes(data)
            manifest = {"schema": 1, "chip": chips.ESP32C3.key, "official_release": migration.official_release(),
                        "artifacts": {name: migration.artifact_record(name, data, name) for name, data in files.items()}}
            (folder / "manifest.json").write_text(migration.json.dumps(manifest), encoding="utf-8")
            pins = {name: {"size": len(files[name]), "sha256": migration.sha256_bytes(files[name])}
                    for name in migration.OFFICIAL_FILES}
            with mock.patch.object(migration, "official_pins", return_value=pins):
                with self.assertRaisesRegex(ValueError, "Tasmota's own"):
                    migration.validate_official(folder / "manifest.json", current_only=True)
                files["target_table"] = migration.target_table(files["target_table"])
                (folder / "target_table").write_bytes(files["target_table"])
                manifest["artifacts"]["target_table"] = migration.artifact_record("target_table", files["target_table"],
                                                                                  "target_table")
                (folder / "manifest.json").write_text(migration.json.dumps(manifest), encoding="utf-8")
                self.assertEqual(migration.validate_official(folder / "manifest.json", current_only=True), manifest)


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


class Esp8266FileTests(unittest.TestCase):
    """The ESP8266's files of the release pinned (pinned_file): kept in its
    bundle folder, fetched where missing or not as pinned. Made-up files."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.data = b"\xe9" + b"made-up tasmota" * 100
        release = {"version": "16.0.0", "tag": "v16.0.0", "commit": "c" * 40,
                   "files": {"app": {"name": "tasmota.bin", "size": len(self.data),
                                     "sha256": hashlib.sha256(self.data).hexdigest()}}}
        from tools.autoflash import records
        for patch in (mock.patch.object(records, "CAPTURES", Path(directory.name)),
                      mock.patch.object(migration, "tasmota_pin", return_value=release),
                      mock.patch.object(migration.output, "detail")):
            patch.start()
            self.addCleanup(patch.stop)
        self.path = chips.ESP8266.bundle_file("tasmota.bin")

    def test_one_missing_is_fetched_from_the_releases_page_and_kept(self):
        with mock.patch.object(migration, "download", return_value=self.data) as fetched:
            self.assertEqual(migration.pinned_file(chips.ESP8266, "app"), self.data)
        fetched.assert_called_once_with("https://github.com/arendst/Tasmota/releases/download/v16.0.0/tasmota.bin")
        self.assertEqual(self.path.read_bytes(), self.data)
        self.assertEqual(self.path.parent.name, "tasmota-esp8266")
        with mock.patch.object(migration, "download", side_effect=AssertionError("not fetched again")):
            self.assertEqual(migration.pinned_file(chips.ESP8266, "app"), self.data)

    def test_one_kept_that_is_not_the_file_pinned_is_fetched_again(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_bytes(self.data[:-1] + b"\0")
        with mock.patch.object(migration, "download", return_value=self.data):
            self.assertEqual(migration.pinned_file(chips.ESP8266, "app"), self.data)
        self.assertEqual(self.path.read_bytes(), self.data)

    def test_a_download_not_the_file_pinned_is_refused_and_not_kept(self):
        with mock.patch.object(migration, "download", return_value=self.data + b"\0"), \
                self.assertRaisesRegex(migration.BundleError, "not the file this release pins"):
            migration.pinned_file(chips.ESP8266, "app")
        self.assertFalse(self.path.exists())
        with mock.patch.object(migration, "download", side_effect=OSError("made-up network failure")), \
                self.assertRaisesRegex(migration.BundleError, "could not download tasmota.bin: made-up"):
            migration.pinned_file(chips.ESP8266, "app")

    def test_the_esp8266_is_a_chip_of_its_own_outside_the_espressif_routes(self):
        self.assertIs(chips.of("esp8266"), chips.ESP8266)
        self.assertNotIn(chips.ESP8266, chips.ALL)
        self.assertEqual((chips.ESP8266.config_version, chips.ESP8266.chip_id), (0, None))


if __name__ == "__main__":
    unittest.main()
