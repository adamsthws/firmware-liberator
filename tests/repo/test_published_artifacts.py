import re
import unittest

from tools.espressif.safeboot.safeboot_migration import (
    PINNED_ARTIFACTS,
    PUBLISHED_BLUETOOTH_FILE,
    PUBLISHED_BLUETOOTH_SOURCE_COMMIT,
    sha256_bytes,
    validate_native_image,
)


class PublishedArtifactTests(unittest.TestCase):
    def test_bluetooth_image_is_the_reviewed_upstream_build(self):
        image = PUBLISHED_BLUETOOTH_FILE.read_bytes()
        pinned = PINNED_ARTIFACTS["bluetooth"]

        self.assertEqual(len(image), pinned["size"])
        self.assertEqual(sha256_bytes(image), pinned["sha256"])
        report = validate_native_image(image, 0x1F0000, "published Bluetooth")
        self.assertTrue(report["chip_is_esp32_c3"])
        self.assertIn(b"bluetooth", image)
        self.assertIn(
            PUBLISHED_BLUETOOTH_SOURCE_COMMIT[:7].encode("ascii"),
            image,
        )

    def test_the_run_installs_the_pinned_bridge(self):
        from tools.autoflash.routes.espressif.installer import BRIDGE_OTA
        from tools.autoflash.runs import ROOT
        line = f"{sha256_bytes((ROOT / BRIDGE_OTA).read_bytes())}  {BRIDGE_OTA.name}"
        self.assertIn(line, (ROOT / "artifacts" / "SHA256SUMS").read_text().splitlines())

    def test_the_bridge_carries_one_version_everywhere(self):
        import re
        from tools.espressif import chips
        from tools.espressif.analyze_vendor_ota import analyze
        from tools.espressif.build_vendor_ota import app_version
        from tools.autoflash.routes.espressif.installer import BRIDGE_OTA
        from tools.autoflash.runs import ROOT
        source = (ROOT / "archive/bridge/main/main.c").read_text()
        project = (ROOT / "archive/bridge/CMakeLists.txt").read_text()
        version = re.search(r'#define BRIDGE_VERSION "([^"]+)"', source).group(1)
        self.assertEqual(re.search(r'set\(PROJECT_VER "([^"]+)"\)', project).group(1), version)
        self.assertIn(f"-{version}.ota", BRIDGE_OTA.name)
        for chip in chips.ALL:
            self.assertEqual(chip.pin("bridge")["version"], version, chip.label)
            self.assertIn(version, chip.pin("bridge")["file"], chip.label)
        wrapped = (ROOT / BRIDGE_OTA).read_bytes()
        report = analyze(wrapped)
        self.assertEqual(report["wrapper"]["header_version"], version)
        self.assertEqual(report["wrapper"]["record_version"], version)
        self.assertEqual(app_version(wrapped[100:]), version)
        self.assertIn(f"bridge {version}\n".encode(), wrapped)

    def test_the_bridge_can_back_up_the_stock_flash(self):
        from tools.autoflash.routes.espressif.installer import BRIDGE_OTA
        from tools.autoflash.runs import ROOT
        wrapped = (ROOT / BRIDGE_OTA).read_bytes()
        self.assertIn(b"/flash\0", wrapped)
        self.assertIn(b"/efuse\0", wrapped)
        self.assertIn(b"/update\0", wrapped)

    def test_each_chips_helper_fits_in_front_of_tasmotas_app(self):
        # Built for size (archive/bridge/sdkconfig.defaults), so a route can run
        # it at 0x20000 while Tasmota's app at 0xE0000 is still in place, with
        # its Wi-Fi sector and the run's record past it.
        from tools.autoflash import plans
        from tools.espressif import chips, helper_protocol, layouts
        for chip in chips.ALL:
            with self.subTest(chip.label):
                self.assertLessEqual(len(plans.padded(chip.bridge_app())) + helper_protocol.TAIL, layouts.HELPER_MOST)

    def test_each_chips_helper_writes_and_checks_what_it_writes(self):
        # The helper's endpoints, in each chip's build (archive/bridge/README.md).
        from tools.espressif import chips
        for chip in chips.ALL:
            app = chip.bridge_app()
            for words in (b"/write\0", b"/erase\0", b"partition table sha256", b"own image"):
                with self.subTest(chip.label, words=words):
                    self.assertIn(words, app)

    def test_each_chips_bridge_says_what_a_backup_cannot(self):
        from tools.espressif import chips
        from tools.autoflash.runs import ROOT
        for chip in chips.ALL:
            image = (ROOT / chip.pin("bridge")["file"]).read_bytes()
            self.assertIn(b"/info\0", image, chip.label)
            self.assertIn(b"chip revision: ", image, chip.label)
            self.assertIn(b"gpio levels:", image, chip.label)

    def test_info_only_reads(self):
        # No pin is set, nothing is written, and nothing of the network or the
        # device's identity is in reach of what it says.
        import re
        from tools.autoflash.runs import ROOT
        source = (ROOT / "archive/bridge/main/main.c").read_text(encoding="utf-8")
        start = source.index("static void info_add(")
        code = re.sub(r"/\*.*?\*/", "", source[start:source.index("/* Plain-text state for the host")], flags=re.DOTALL)
        self.assertNotRegex(code, r"gpio_(set|reset|config|pull|output|input_enable)|gpio_ll_|REG_WRITE|REG_SET|"
                                  r"PIN_INPUT_|esp_flash_(write|erase)|esp_partition_(write|erase)|nvs_|esp_ota_(set|begin)")
        self.assertNotRegex(code, re.compile(r"wifi|ssid|password|mac\b|unique", re.IGNORECASE))

    def test_each_chips_bridge_says_its_fallback_as_it_is_now(self):
        # An upload pins the bridge before erasing the peer: one cut off leaves no
        # fallback from then on, which a flag set at start-up did not see, so the
        # page and every route read otadata as they answer.
        import re
        from tools.espressif import chips
        from tools.autoflash.runs import ROOT
        source = (ROOT / "archive/bridge/main/main.c").read_text(encoding="utf-8")
        self.assertNotIn("s_no_fallback", source)
        for handler in ("root_handler", "info_handler", "status_handler", "restart_handler"):
            body = re.search(rf"static esp_err_t {handler}\(httpd_req_t \*req\)\n\{{.*?\n\}}\n", source, re.DOTALL)
            self.assertIn("fallback_slot()", body[0], handler)
        for chip in chips.ALL:
            image = (ROOT / chip.pin("bridge")["file"]).read_bytes()
            self.assertTrue(b"The stock slot no longer holds firmware that can start" in image, chip.label)

    def test_on_a_table_at_0xc000_an_upload_copies_it_where_tasmota_reads_it_first(self):
        # The BASICR4's: Tasmota, ESPHome and their bootloader read 0x8000. The
        # copy comes before anything is erased, written as every table is, its
        # first entry last, so that 0x8000 holds no table until the copy is
        # whole; until then a write names the table at 0xC000.
        import re
        from tools.espressif import chips
        from tools.autoflash.runs import ROOT
        source = (ROOT / "archive/bridge/main/main.c").read_text(encoding="utf-8")

        def body(name):
            return re.search(rf"^static \w+ \*?{name}\(.*?\n\}}\n", source, re.MULTILINE | re.DOTALL)[0]

        self.assertNotIn("refuse_on_later_table", source)
        update = body("update_handler")
        self.assertLess(update.index("copy_later_table()"), update.index("upload(req)"))
        self.assertIn("put_sectors(TABLE_AT, table,", body("copy_later_table"))
        self.assertIn("put_sector(at + offset,", body("put_sectors"))
        put = body("put_sector")
        self.assertIn("at == TABLE_AT ? sizeof(esp_partition_info_t) : 0", put)
        self.assertLess(put.index("data + first, at + first"), put.index("data, at, first"))
        self.assertIn("flash_digest(table_in_use(), SECTOR, found)", body("writable"))
        self.assertIn("CONFIG_SPI_FLASH_DANGEROUS_WRITE_ALLOWED=y",
                      (ROOT / "archive/bridge/sdkconfig.defaults").read_text(encoding="utf-8").splitlines())
        for chip in chips.ALL:
            image = (ROOT / chip.pin("bridge")["file"]).read_bytes()
            self.assertIn(b"Could not copy the partition table to 0x8000. Nothing was erased.", image, chip.label)
            self.assertIn(b"partition table at 0x%x also at 0x%x", image, chip.label)
            self.assertNotIn(b"only reading it. Nothing was written.", image, chip.label)

    def test_every_handler_fits_the_servers_table(self):
        # Beyond max_uri_handlers registering fails, and the bridge stops at start-up.
        import re
        from tools.autoflash.runs import ROOT
        source = (ROOT / "archive/bridge/main/main.c").read_text(encoding="utf-8")
        handlers = source.count("httpd_register_uri_handler(server, ")
        self.assertLessEqual(handlers, int(re.search(r"config\.max_uri_handlers = (\d+);", source)[1]))

    def test_the_published_startup_firmware_saves_the_wifi(self):
        from tools.espressif import chips
        from tools.espressif.safeboot.safeboot_migration import published_recovery_file, published_recovery_sha256
        for chip in chips.ALL:
            image = published_recovery_file(chip).read_bytes()
            self.assertEqual(sha256_bytes(image), published_recovery_sha256(chip))
            self.assertIn(b"Autoflash recovery Wi-Fi defaults active", image)
            self.assertIn(b"Autoflash recovery: Wi-Fi settings saved for the next firmware", image)
            # The version that wipes NVS and reads the record back before saying so.
            self.assertIn(b"Autoflash recovery: settings not saved, read-back failed", image)
            # Named as the tool, not one device, on the network and in its log.
            self.assertIn(b"autoflash-recovery-%4X", image)
            self.assertNotIn(b"S60 recovery", image)
            self.assertNotIn(b"s60-recovery", image)


class PublishedESPHomeTests(unittest.TestCase):
    def test_the_esphome_image_is_pinned(self):
        from tools.autoflash.routes.espressif import images
        from tools.autoflash.runs import ROOT
        image = images.published_image()  # refuses a changed file
        line = f"{sha256_bytes(image)}  {images.IMAGE.name}"
        self.assertIn(line, (ROOT / "artifacts" / "SHA256SUMS").read_text().splitlines())

    def test_its_bootloader_is_pinned_and_comes_from_the_same_build(self):
        from tools.autoflash.routes.espressif import images
        from tools.autoflash.runs import ROOT
        bootloader = images.published_bootloader()  # refuses a changed or broken file
        line = f"{sha256_bytes(bootloader)}  {images.BOOTLOADER.name}"
        self.assertIn(line, (ROOT / "artifacts" / "SHA256SUMS").read_text().splitlines())
        # Named for the image whose build made it: this one's, or an earlier
        # one's, kept when a later build's differed (docs/updating-firmware.md).
        built = images.PINS["esp32c3"]["bootloader"]["version"]
        self.assertTrue(images.BOOTLOADER.name.endswith(f"-{built}.bin"), "named for its build")
        as_numbers = lambda version: tuple(int(part) for part in re.split(r"[.-]", version))  # noqa: E731
        self.assertLessEqual(as_numbers(built), as_numbers(images.PINS["sonoff-s60"]["esphome"]["version"]))

    def test_the_esphome_image_can_have_the_wifi_written_in(self):
        from tools.autoflash import imprint
        from tools.autoflash.routes.espressif import images
        image = images.published_image()
        validate_native_image(image, images.SLOT_SIZE, "published ESPHome")
        self.assertEqual(imprint.find_build_paths(image), [])
        written = images.image_for("Home", "a password")
        imprint.require_imprinted(written)
        self.assertEqual(len(written), len(image))

    def test_adopted_each_kinds_config_is_taken_as_a_package_of_a_release(self):
        # A package, so taking a fix is one line; of a release, never a branch,
        # so nothing pushed here later reaches an adopted device by itself. A
        # rebuilt config names the release it comes out in, which may be the
        # one to come (docs/updating-firmware.md), never one after it.
        from tools.autoflash import kinds
        from tools.autoflash.runs import ROOT
        from tools.repo.update_firmware import release_to_come
        coming = tuple(map(int, release_to_come((ROOT / "CHANGELOG.md").read_text(encoding="utf-8")).split(".")))
        for kind in kinds.ALL:
            config = (ROOT / "devices" / kind.key / "esphome.yaml").read_text(encoding="utf-8")
            found = re.search(r"(?m)^dashboard_import:\n  package_import_url: github://\S+@v(\d+)\.(\d+)\.(\d+)\n"
                              r"  import_full_config: false$", config)
            self.assertIsNotNone(found, kind.key)
            self.assertLessEqual(tuple(map(int, found.groups())), coming, kind.key)

    def test_each_kinds_esphome_page_says_how_adoption_works(self):
        from tools.autoflash import kinds
        from tools.autoflash.runs import ROOT
        for kind in kinds.ALL:
            page = (ROOT / "devices" / kind.key / "esphome.md").read_text(encoding="utf-8")
            self.assertIn("docs/home-assistant-adoption.md", page, kind.key)

    def test_the_esphome_config_has_no_passwords_and_can_be_adopted(self):
        from tools.autoflash.runs import ROOT
        config = (ROOT / "devices" / "sonoff-s60" / "esphome.yaml").read_text()
        for key in ("password:", "encryption:", "auth:", "key:"):
            self.assertNotIn(key, config.replace("password: !lambda", ""), key)
        self.assertIn("package_import_url: github://adamsthws/firmware-liberator/devices/sonoff-s60/esphome.yaml@v", config)
        # Its own includes are system headers (<...>): what it shares is in
        # devices/shared-esphome/, which adoption fetches with it
        for entry in include_entries(config):
            self.assertTrue(entry.startswith("<"), entry)

    def test_every_include_form_is_found(self):
        config = (
            "esphome:\n"
            "  includes: my.h\n"
            "  includes_c: [<nvs.h>, 'other.c']\n"
            "  includes:\n"
            "    - <nvs.h>\n"
            "    # a comment\n"
            "    - local.h  # trailing\n"
            "\n"
            "  on_boot:\n"
            "    - priority: 600\n"
        )
        self.assertEqual(list(include_entries(config)), ["my.h", "<nvs.h>", "other.c", "<nvs.h>", "local.h"])


def include_entries(config):
    """Yield each entry of every includes: and includes_c: key in an ESPHome config."""
    lines = config.splitlines()
    for i, line in enumerate(lines):
        match = re.match(r"(\s*)includes(?:_c)?:(.*)$", line)
        if not match:
            continue
        indent, value = len(match.group(1)), match.group(2).split(" #")[0].strip()
        if value:
            for item in value.strip("[]").split(","):
                yield item.strip().strip("'\"")
            continue
        for following in lines[i + 1:]:
            text = following.strip()
            if not text or text.startswith("#"):
                continue
            if len(following) - len(following.lstrip()) <= indent and not text.startswith("- "):
                break
            yield text.removeprefix("- ").split(" #")[0].strip().strip("'\"")


class ESPHomeImageCheckTests(unittest.TestCase):
    def test_a_factory_image_or_another_chip_is_refused(self):
        from tools.autoflash.routes.espressif import images
        image = bytearray(images.published_image())
        factory = bytearray(image)
        factory[32:36] = b"\x50\x00\x00\x00"  # a bootloader's description, not an app's
        with self.assertRaisesRegex(images.ImageError, "factory"):
            images.check_app(bytes(factory), "firmware.factory.bin")
        other = bytearray(image)
        other[12] = 0  # ESP32
        with self.assertRaisesRegex(images.ImageError, "ESP32-C3"):
            images.check_app(bytes(other), "firmware.ota.bin")
        with self.assertRaisesRegex(images.ImageError, "app slot"):
            images.check_app(bytes(image) + b"\0" * images.SLOT_SIZE, "big.bin")


class PublishedFilesAreInGitTests(unittest.TestCase):
    def test_every_pinned_file_is_tracked(self):
        # .gitignore leaves out *.bin and *.ota but for each published one by
        # name; one not named passes every test here and is missing from a clone.
        import shutil
        import subprocess
        from tools.autoflash.runs import ROOT
        if shutil.which("git") is None or not (ROOT / ".git").exists():
            self.skipTest("not a Git checkout")
        pinned = [f"artifacts/{line.split()[1]}" for line in (ROOT / "artifacts" / "SHA256SUMS").read_text().splitlines()
                  if line.strip()]
        tracked = set(subprocess.run(["git", "ls-files", "--", *pinned], cwd=ROOT, check=True,
                                     capture_output=True, text=True).stdout.split())
        self.assertEqual([path for path in pinned if path not in tracked], [])


if __name__ == "__main__":
    unittest.main()
