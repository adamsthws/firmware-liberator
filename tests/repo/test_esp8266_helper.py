"""The helper's ESP8266 layer (firmware/helper/esp8266/): its C tests
(tests/repo/helper_core/esp8266_tests.c, the core with the layer's layout and
stock-settings rules on a made-up device), built and run here as
test_helper_core.py builds the other families'; its layout held to the
Python the tool and the emulator share (tools/espressif/esp8266_boot.py,
esp8266_stores.py, esp8266_record.py); and its packer (pack.py), on made-up images.  Nothing of
the RTOS SDK's: the image itself is built by build.sh in its container."""

from __future__ import annotations

import importlib.util
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

from tests.repo.test_helper_core import FLAGS, build, compiler
from tools.autoflash import helper_protocol, wifi_security
from tools.autoflash.routes.esp8266 import images
from tools.beken import aes
from tools.espressif import esp8266_boot, esp8266_image, esp8266_record, esp8266_stores

ROOT = Path(__file__).resolve().parents[2]
TESTS = ROOT / "tests/repo/helper_core"
CORE = ROOT / "firmware/helper/core"
LAYER = ROOT / "firmware/helper/esp8266"
# The layer as main/component.mk builds it, on a fake flash as large as the
# largest layout tried, its high link a place the build might give it.
DEFINES = ["-DFAKE_LAYER_SAYS_SIZE=1", "-DWRITE_LIMIT=0x1000", "-DHELPER_OWN_SHA256=1", "-DSERVER_STACK=4096",
           "-DWATCH_STACK=2560", "-DRESTART_STACK=1536", "-DHELPER_JOINS_WPA3=0", "-DHELPER_JOINS_PMF=0",
           "-DLINK_HIGH=0xAD000",
           "-DHELPER_STOCK=1"]
# A made-up key and the network 3.8.2's settings hold under it.
KEY = bytes(range(0x40, 0x60))
# Made up too, and no key: under it the first block of HOME's settings
# decrypts to `{"` all the same (test_a_false_key_begins_the_settings_right).
FALSE_KEY = (12138).to_bytes(32, "big")
HOME = ("Home-2G", "a made-up password")
OTHER = ("Other-2G", "another made-up password")

spec = importlib.util.spec_from_file_location("esp8266_pack", LAYER / "pack.py")
pack = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pack)


def boot_vectors() -> bytes:
    """Boot parameters with what esp8266_boot.chosen starts for each: normal
    mode for every usr_bin and boot_status, and enhanced mode either way."""
    out = b""
    for low in range(8):
        param = bytes([0xF8 | low, 0xE7]) + b"\xff" * 6
        out += param + struct.pack("<I", esp8266_boot.chosen(param, esp8266_boot.layout_of(2)).start)
    for status in (0, 4):
        param = bytes([0xF8 | status, 0x67]) + (0x1000).to_bytes(3, "little") + (0xA6000).to_bytes(3, "little")
        out += param + struct.pack("<I", esp8266_boot.chosen(param, esp8266_boot.layout_of(2)).start)
    return out


def normal_vectors() -> bytes:
    """Boot parameters of every version, each with what esp8266_boot.normal
    writes to start user1 and user2: the parameter, user2, 1 and what it
    wrote, or 0 and the parameter where it refuses the version."""
    out = b""
    for version in range(32):
        for b0, b1 in ((0xFD, version), (0xF8, 0xE0 | version)):
            param = bytes([b0, b1]) + b"\xff" * 6
            for user2 in (False, True):
                try:
                    out += param + bytes([user2, 1]) + esp8266_boot.normal(param, user2)
                except ValueError:
                    out += param + bytes([user2, 0]) + param
    return out


def size_maps() -> bytes:
    """Each size map a header can name: its number, then its flash's size and
    user2 as esp8266_boot.SIZE_MAPS has them, 0 where it has none."""
    return b"".join(struct.pack("<III", number, *esp8266_boot.SIZE_MAPS.get(number, (0, 0))) for number in range(16))


def settings_sector(body: bytes, fill: bytes = b"") -> bytes:
    """A settings store's sector whose record is `body`, bytes as they are,
    filled as it should be, or by `fill` as given."""
    sealed = aes.cbc_encrypt(KEY, esp8266_stores.IV, body + fill)
    if fill:   # whole blocks: the block cbc_encrypt fills it by left off
        sealed = sealed[:len(body + fill)]
    head = esp8266_stores.HEADER.pack(1, esp8266_stores.crc16_kermit(sealed), len(sealed))
    return (head + sealed + b"\0").ljust(esp8266_stores.SECTOR, b"\xff")


def odd_settings(block: bool) -> bytes:
    """Settings whose strings hold brackets, quotes, backslashes, bytes that
    are no UTF-8 and control characters; with `block`, as long as whole
    blocks, so their fill is one more."""
    body = (b'{"a":[1,{"b":"]}"}],"staSsid":"Home\\"}]{\\\\","staPwd":"a \\\\\\"}password","otaSeq":"\xff\x01{","c":"')
    return settings_sector(body + b"x" * (-(len(body) + 2) % 16 + (0 if block else 5)) + b'"}')


# Settings that end four bytes short of whole blocks, and two fills that are
# none for them: a byte of it another, and one longer than a block.
FILLED = b'{"staSsid":"Home-2G","staPwd":"a password"}'
FILLED += b" " * (-(len(FILLED) + 4) % aes.BLOCK)
BAD_FILLS = {"spoilt": b"\x04\x03\x04\x04", "long": b"\x14" * 20}


def earlier_record(ssid: str, password: str) -> bytes:
    """A copy of Sonoff's earlier record holding a network, the rest made up."""
    fields = {**dict.fromkeys(esp8266_record.TEXTS, "x"), **dict.fromkeys(esp8266_record.MACS, "12:34:56:ab:cd:ef"),
              **dict.fromkeys(esp8266_record.NUMBERS, 1)}
    return esp8266_record.written({**fields, "staSsid": ssid, "staPwd": password})


def stock_app(key: bytes = KEY) -> bytes:
    """A 3.8.2-shaped ea app: one IROM segment, then an e9 part whose DRAM
    segment carries `key` among other words, sealed."""
    irom = struct.pack("<II", 0x40201010, 16) + b"\0" * 16
    data = b"\x11" * 64 + key + b"\x22" * 60
    e9 = bytes([0xE9, 1, 0, 0x20]) + struct.pack("<I", 0x40100004) + struct.pack("<II", 0x3FFE8000, len(data)) + data
    image = bytes([0xEA, 0x04, 0, 0x20]) + struct.pack("<III", 0x40100004, 0, len(irom)) + irom + e9
    return esp8266_image.sealed(image + b"\0" * (16 - len(image) % 16) + bytes(4))


VERSION = "9.8.7"


def e9_image(link: int, version: str = VERSION) -> bytes:
    """A made-up e9 image as esptool makes one for `link`: two flash segments
    first, the second its read-only data, opening with an app description
    carrying `version`; then two RAM ones, its checksum, and a digest after."""
    description = (struct.pack("<I", 0xABCD5432) + b"\0" * 12 + version.encode().ljust(32, b"\0") +
                   b"helper".ljust(32, b"\0"))
    segments = [(0x40200010 + link, b"\x01" * 40), (0x40200010 + link + 48, description),
                (0x3FFE8000, b"\x03" * 20), (0x40100000, b"\x04" * 12)]
    out = bytes([0xE9, len(segments), 3, 0x20]) + struct.pack("<I", 0x40100004)
    for address, data in segments:
        out += struct.pack("<II", address, len(data)) + data
    out += b"\0" * (15 - len(out) % 16) + b"\xaa"
    return out + b"\x5a" * 32


@unittest.skipUnless(compiler(), "no C compiler here")
class LayerTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory(prefix="esp8266-helper-")
        self.addCleanup(work.cleanup)
        self.work = Path(work.name)
        (self.work / "boot-vectors.bin").write_bytes(boot_vectors())
        (self.work / "normal-vectors.bin").write_bytes(normal_vectors())
        (self.work / "size-maps.bin").write_bytes(size_maps())
        (self.work / "stock-app.bin").write_bytes(stock_app())
        (self.work / "stock-app-false-key.bin").write_bytes(stock_app(FALSE_KEY + KEY))
        (self.work / "stock-app-false-key-alone.bin").write_bytes(stock_app(FALSE_KEY))
        (self.work / "stock-settings-odd.bin").write_bytes(odd_settings(block=False))
        (self.work / "stock-settings-block.bin").write_bytes(odd_settings(block=True))
        for name, fill in BAD_FILLS.items():
            (self.work / f"stock-settings-fill-{name}.bin").write_bytes(settings_sector(FILLED, fill))
        (self.work / "stock-record.bin").write_bytes(earlier_record(*HOME))
        (self.work / "stock-record-full.bin").write_bytes(
            earlier_record("a network's name of 32 bytes ...", "p" * 64))
        settings = {"staSsid": HOME[0], "staPwd": HOME[1], "otaFlag": 1}
        (self.work / "stock-settings.bin").write_bytes(esp8266_stores.written(settings, KEY))
        other = {"staSsid": OTHER[0], "staPwd": OTHER[1], "otaFlag": 1}
        (self.work / "stock-settings-other.bin").write_bytes(esp8266_stores.written(other, KEY))
        (self.work / "wifi-home.bin").write_bytes(helper_protocol.wifi_sector(*HOME))

    def test_a_false_key_begins_the_settings_right(self):
        body = (self.work / "stock-settings.bin").read_bytes()[esp8266_stores.HEADER.size:]
        first = aes.decrypt_block(aes.expand_key(FALSE_KEY), body[:aes.BLOCK])
        self.assertTrue(first.startswith(b'{"'), first)

    def test_the_settings_with_a_wrong_fill_are_none_to_the_tool_either(self):
        for name in BAD_FILLS:
            sector = (self.work / f"stock-settings-fill-{name}.bin").read_bytes()
            with self.subTest(fill=name), self.assertRaises(ValueError):
                esp8266_stores.find_key(stock_app(), sector)

    def test_the_core_on_an_esp8266_sonoffs_layout(self):
        source = TESTS / "esp8266_tests.c"
        program = self.work / "esp8266_tests"
        command = [*FLAGS, f"-I{CORE}", f"-I{LAYER / 'main'}", *DEFINES, str(source), str(TESTS / "fake_platform.c"),
                   str(TESTS / "sha256.c"), str(CORE / "helper_own_sha256.c"), "-o", str(program)]
        done = build(compiler(), command, "esp8266_tests")
        self.assertEqual(done.returncode, 0, done.stderr)
        ran = subprocess.run([str(program), str(self.work)], capture_output=True, text=True, timeout=180)
        failed = [line for line in ran.stdout.splitlines() if line.startswith("not ok")]
        self.assertEqual(failed, [], ran.stderr[-2000:])
        self.assertEqual(ran.returncode, 0, ran.stdout[-2000:] + ran.stderr[-2000:])
        listed = len(re.findall(r"^    TEST\(", source.read_text(encoding="utf-8"), re.MULTILINE))
        self.assertIn(f"{listed} tests, 0 failed", ran.stdout)


def defines(path: Path) -> dict[str, str]:
    return dict(re.findall(r"^#define (\w+) (\S+)", path.read_text(encoding="utf-8"), re.MULTILINE))


class LayoutAlikeTests(unittest.TestCase):
    """layout_esp8266.h's places, as the Python the tool and the emulator
    share has them."""

    def setUp(self):
        self.found = defines(LAYER / "main/layout_esp8266.h") | defines(LAYER / "main/stock_esp8266.c")

    def value(self, name: str) -> int:
        return int(self.found[name], 0)

    def test_the_links_are_every_layouts_slots(self):
        # The size maps and the parameters: the C tests, from size-maps.bin.
        self.assertEqual(self.value("LINK_USER1"), esp8266_boot.USER1)
        for name, layout in images.LAYOUTS.items():
            with self.subTest(layout=name):
                self.assertEqual(self.value("LINK_USER2"), layout.user2)

    def test_the_earlier_record_is_esp8266_records(self):
        self.assertEqual((self.value("EARLIER_WORD_AT"), self.value("EARLIER_WORD")),
                         (esp8266_record.WORD_AT, esp8266_record.WORD))
        self.assertEqual((self.value("EARLIER_SSID_AT"), self.value("EARLIER_PASSWORD_AT")),
                         (esp8266_record.TEXTS["staSsid"][0], esp8266_record.TEXTS["staPwd"][0]))

    def test_the_stock_settings_are_esp8266_stores(self):
        self.assertEqual(self.value("STOCK_SETTINGS_AT"), esp8266_stores.SETTINGS[0])

    def test_every_link_ends_where_the_record_begins(self):
        self.assertEqual(self.value("RECORD_AT"), pack.LINKS_END)
        # As the tool checks a build before sending it (routes/esp8266/images.py).
        self.assertEqual((self.value("RECORD_AT"), self.value("LINK_MOST")), (images.RECORD_AT, images.LINK_MOST))
        self.assertLessEqual(self.value("LINK_USER2") + self.value("LINK_MOST"), self.value("RECORD_AT"))

    def test_the_wifi_sector_is_the_one_the_tool_writes(self):
        self.assertEqual(len(helper_protocol.wifi_sector(*HOME)), 0x1000)


class EntryTests(unittest.TestCase):
    def test_the_cache_is_turned_on_at_the_size_the_build_was_made_for(self):
        # SOC_CACHE_SIZE is the SDK's (rom_functions.h), 16 KB unless
        # CONFIG_SOC_FULL_ICACHE: the heap the build gives IRAM to
        # 0x4010C000 is then not the cache's.
        entry = (LAYER / "main/entry_esp8266.c").read_text(encoding="utf-8")
        calls = re.findall(r"^\s*Cache_Read_Enable\(([^)]*)\);", entry, re.MULTILINE)
        self.assertEqual(calls, ["0, 0, SOC_CACHE_SIZE"])
        self.assertIn('#include "esp8266/rom_functions.h"', entry)


class PlatformTests(unittest.TestCase):
    """What the host tests cannot try, as platform_esp8266.c is the SDK's own:
    that the layout is found, bounds the SDK, and can be told."""

    def setUp(self):
        source = (LAYER / "main/platform_esp8266.c").read_text(encoding="utf-8")
        self.source = re.sub(r"/\*.*?\*/", "", source, flags=re.DOTALL)

    def body(self, signature: str) -> str:
        """The function's body, between its braces at the line's start."""
        found = re.search(rf"^{re.escape(signature)}\n{{\n(.*?)^}}", self.source, re.MULTILINE | re.DOTALL)
        self.assertIsNotNone(found, signature)
        return found.group(1)

    def test_the_layout_is_found_before_anything_goes_by_it(self):
        # Its link first, then its layout, then Sonoff's slot chosen by it,
        # and only then the core and its web server.
        calls = ("layout_running = APP_OFFSET;", "layout_find(spi_flash_get_id());", "layout_startup();",
                 "core_start();", "start_web_server()")
        start = self.body("void app_main(void)")
        self.assertEqual([start.count(call) for call in calls], [1] * len(calls))
        self.assertEqual(sorted(calls, key=start.index), list(calls))

    def test_the_sdk_is_bound_to_the_layouts_size(self):
        self.assertEqual(self.body("void layout_bound(uint32_t size)").split(),
                         ["g_rom_flashchip.chip_size", "=", "size;"])

    def test_the_layout_is_told_by_a_post_beside_the_cores_routes(self):
        server = self.body("static bool start_web_server(void)")
        self.assertIn('s_routes[core_route_count] = (hp_route){"/layout", true, layout_handler};', server)
        self.assertIn("return hs_start(s_routes, core_route_count + 1, HTTP_PORT);", server)
        # `true` is a POST.
        http = (CORE / "helper_http.h").read_text(encoding="utf-8")
        self.assertRegex(http, r"typedef struct {\s*const char \*uri;\s*bool post;[^}]*hp_handler handler;\s*} hp_route;")


class WifiAbilityTests(unittest.TestCase):
    """The helper joins no network an ESP8266 final cannot (WPA2-PSK at most:
    no SAE, no protected management frames), so having joined proves the
    final can join again (main/component.mk says why that matters)."""

    def setUp(self):
        self.config = (LAYER / "sdkconfig.defaults").read_text(encoding="utf-8")
        # The code alone, its comments left out.
        code = "\n".join(path.read_text(encoding="utf-8") for path in sorted((LAYER / "main").glob("*.[ch]")))
        self.source = re.sub(r"/\*.*?\*/|//[^\n]*", "", code, flags=re.DOTALL)

    def test_the_build_leaves_sae_out(self):
        self.assertIn("CONFIG_ESP8266_WIFI_ENABLE_WPA3_SAE=n\n", self.config)
        self.assertEqual(re.findall(r"^CONFIG_\w*(?:WPA3|SAE|PMF|ENTERPRISE|WPS)\w*=y", self.config, re.MULTILINE), [])
        self.assertTrue((LAYER / "patches/0001-wpa_supplicant-without-sae.patch").exists())
        self.assertIn("-DHELPER_JOINS_WPA3=0", (LAYER / "main/component.mk").read_text(encoding="utf-8"))

    def test_the_build_says_it_joins_no_network_requiring_protected_management_frames(self):
        # The core then says such a network at once (GIVEN_PMF_REQUIRED), and
        # never tries it.
        self.assertIn("-DHELPER_JOINS_PMF=0", (LAYER / "main/component.mk").read_text(encoding="utf-8"))
        self.assertIn("-DHELPER_JOINS_PMF=0", DEFINES)

    def test_the_helper_joins_what_the_finals_join_and_no_more(self):
        # Every ESP8266 final joins neither, as the helper is built.
        for (firmware, chip), entry in wifi_security.JOINS.items():
            if chip == "esp8266":
                with self.subTest(firmware=firmware):
                    self.assertEqual((entry.wpa3_only, entry.pmf_required), (False, False))

    def test_the_station_asks_for_no_protected_management_frames_or_more_than_wpa2(self):
        self.assertNotIn("pmf_cfg", self.source)
        self.assertEqual(re.findall(r"WIFI_AUTH_(?:WPA3\w*|WPA2_WPA3\w*|WPA2_ENTERPRISE)|esp_wifi_sta_wpa2_ent\w*|"
                                    r"threshold\.authmode", self.source), [])


class PackTests(unittest.TestCase):
    def test_an_ea_image_is_the_e9_files_flash_part_then_its_ram_part_sealed(self):
        e9 = e9_image(0x81000)
        image = pack.ea(e9, 0x81000)
        self.assertEqual(image[:2], b"\xea\x04")
        irom = struct.unpack_from("<I", image, 12)[0]
        self.assertEqual(irom % 16, 0)
        # The e9 file's bytes from 16: the first segment's data, then the
        # second's header and data, mapped where they lie.
        self.assertEqual(image[16:16 + 40 + 8 + 80], e9[16:16 + 40 + 8 + 80])
        part = image[16 + irom:]
        self.assertEqual(part[:2], bytes([0xE9, 2]))
        self.assertEqual(struct.unpack_from("<II", part, 8), (0x3FFE8000, 20))
        self.assertEqual(image, esp8266_image.sealed(image))
        crc = zlib.crc32(image[:-4])
        self.assertEqual(struct.unpack("<I", image[-4:])[0], crc ^ 0xFFFFFFFF if crc & 0x80000000 else crc + 1)

    def test_an_image_built_for_another_link_is_refused(self):
        with self.assertRaisesRegex(ValueError, "not linked for 0x1000"):
            pack.ea(e9_image(0x81000), 0x1000)

    def test_the_high_link_is_as_high_as_it_fits(self):
        self.assertEqual(pack.high_link(0x1000), pack.LINKS_END - 0x1000)
        self.assertEqual(pack.high_link(0x1001), pack.LINKS_END - 0x2000)
        self.assertEqual(pack.high_link(292628), 0xAD000)

    def test_the_build_record_names_each_file(self):
        with tempfile.TemporaryDirectory() as folder:
            built = Path(folder)
            high = pack.high_link(len(pack.ea(e9_image(0x81000), 0x81000)))
            for name, link in (("user1", 0x1000), ("user2", 0x81000), ("high", high)):
                (built / f"{name}.e9").write_bytes(e9_image(link))
            with open(os.devnull, "w", encoding="utf-8") as quiet:
                stdout, sys.stdout = sys.stdout, quiet
                try:
                    pack.main([str(built / "out"), *(str(built / f"{n}.e9") for n in ("user1", "user2", "high")),
                               hex(high)])
                finally:
                    sys.stdout = stdout
            record = json.loads((built / "out/build.json").read_text(encoding="utf-8"))
            files = {item["file"]: item for item in record["files"]}
            self.assertEqual(set(files), {"user1.bin", "user2.bin", "high.bin", "user1-e9.bin"})
            self.assertEqual(files["high.bin"]["link"], hex(high))
            self.assertEqual(record["version"], VERSION)
            self.assertEqual(files["user1-e9.bin"]["size"], len(e9_image(0x1000)))
            for name, item in files.items():
                self.assertEqual(item["size"], (built / "out" / name).stat().st_size)

    def test_links_carrying_different_versions_are_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            built = Path(folder)
            high = pack.high_link(len(pack.ea(e9_image(0x81000), 0x81000)))
            for name, link in (("user1", 0x1000), ("user2", 0x81000), ("high", high)):
                (built / f"{name}.e9").write_bytes(e9_image(link, "1.0.0" if name == "user2" else VERSION))
            with self.assertRaisesRegex(SystemExit, "different versions"):
                pack.main([str(built / "out"), *(str(built / f"{n}.e9") for n in ("user1", "user2", "high")),
                           hex(high)])

    def test_a_high_link_not_where_it_fits_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            built = Path(folder)
            for name, link in (("user1", 0x1000), ("user2", 0x81000), ("high", 0xB0000)):
                (built / f"{name}.e9").write_bytes(e9_image(link))
            with self.assertRaisesRegex(SystemExit, "it goes at"):
                pack.main([str(built / "out"), *(str(built / f"{n}.e9") for n in ("user1", "user2", "high")),
                           "0xb0000"])


if __name__ == "__main__":
    unittest.main()
