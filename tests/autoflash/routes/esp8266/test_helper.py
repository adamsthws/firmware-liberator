"""The ESP8266 route from Sonoff's firmware on the helper (N1, B4, L1, W0),
against a stand-in for the ESP8266 helper: the stand-in of
tests/autoflash/test_helper_protocol.py with its layer's rules
(firmware/helper/esp8266/main/layout_esp8266.c) - sector 0 boot.bin, the
SDK's parameters written a whole sector at a time and never the live copy,
the run's record and Wi-Fi sector in the tail, and /restart?into= only into
a link the boot parameter starts, where boot.bin then starts what it reads.
A made-up device and made-up images throughout: no firmware is here."""
import contextlib
import dataclasses
import hashlib
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.autoflash.routes.esp8266.test_images import LINKS, link_image
from tests.autoflash.routes.esp8266.test_stock import MAC, Esp8266TestCase
from tests.autoflash.test_helper_protocol import StandIn, serve
from tests.espressif.test_esp8266_identity import FACTORY
from tests.espressif.test_esp8266_record import FIELDS as EARLIER
from tests.espressif.test_esp8266_stores import KEY, SETTINGS, app
from tools.autoflash import errors, failures, helper_protocol, hostsys, kinds, output, plans, prompts, records, run_record, runs
from tools.autoflash.routes import helper_steps
from tools.autoflash.routes.espressif import images as espressif_images, installer
from tools.autoflash.routes.esp8266 import helper, images
from tools.autoflash.state import DONE, RunState
from tools.beken import aes
from tools.espressif import esp8266_boot, esp8266_record, esp8266_stores

SECTOR = plans.SECTOR
LAYOUT, FOUR_MB = images.LAYOUTS["esp8266-1m"], images.LAYOUTS["esp8266-4m"]
RECORD_AT = 0xF5000
VERSION = "1.7(made-up)"


def boot_bin(version: str = VERSION, size_map: int = 2) -> bytes:
    """A made-up sector 0 standing in for boot.bin: its header naming the
    size map, and the version line it prints."""
    sector = bytearray(b"\xff" * SECTOR)
    sector[:4] = bytes([0xE9, 1, 0, size_map << 4])
    line = esp8266_boot.BOOT_VERSION + version.encode() + b"\n"
    sector[0x100:0x100 + len(line)] = line
    return bytes(sector)


TESTED = {(VERSION, esp8266_boot.sector_hash(boot_bin())): 7}
# Sonoff's firmware as the stand-in holds it, whole.
STOCK = app(KEY)


class Esp8266StandIn(StandIn):
    """A 1 MB ESP8266 under boot.bin, the helper running from user2 where
    Sonoff's updater put it, Sonoff's 3.8.2 whole in user1 with its stores,
    its settings and its factory record.
    `enhanced`: whether boot.bin reads enhanced mode (one that does not reads
    the probe's parameter as its normal mode)."""

    def __init__(self, sector0: bytes = boot_bin()) -> None:
        super().__init__()
        self.chip = "esp8266"
        self.flash = bytearray(b"\xff" * LAYOUT.size)
        self.flash[:SECTOR] = sector0
        stock = app(KEY)
        self.flash[0x1000:0x1000 + len(stock)] = stock
        for at in esp8266_stores.SETTINGS:
            self.flash[at:at + SECTOR] = esp8266_stores.written(SETTINGS, KEY)
        for at in esp8266_stores.FACTORY:
            self.flash[at:at + SECTOR] = esp8266_stores.written(FACTORY, KEY)
        # Sonoff's user1 selected again, as the helper does as it starts
        # (layout_startup), so a power cycle starts Sonoff's firmware.
        param = esp8266_boot.normal(bytes([0, 0x87]) + bytes(SECTOR - 2), user2=False)
        param = param[:0x492] + bytes.fromhex(MAC.replace(":", "")) + param[0x498:]
        for copy in LAYOUT.params:
            self.flash[copy:copy + SECTOR] = param
        self.flash[LAYOUT.flag:LAYOUT.flag + 4] = bytes(4)
        self.links = dict(LINKS)
        self.running = LAYOUT.user2
        self.flash[self.running:self.running + 2] = b"\xea\x04"
        self.enhanced = True
        # Whether /info works out its fallback slot as the helper does
        # (fallback): off, "none" whatever the flash holds, for the tests
        # written before it said one. Its loader, eboot or boot.bin, is a
        # test's to say (eboot).
        self.tells_fallback = False
        self.eboot = lambda: False
        self.restarts: list[int] = []
        # The size map its flash is laid out by, as the helper read it from
        # boot.bin's header as it started, or was told it (layout_find,
        # layout_handler); None, not told, where eboot started it.
        self.size_map: int | None = sector0[3] >> 4
        self.chip_size = len(self.flash)
        self.limit = SECTOR
        self.erase_from = SECTOR   # sector 0, boot.bin, only ever written whole
        self.home = "home network: joined 192.0.2.50 (wpa2)\n"

    def table(self) -> str:
        return hashlib.sha256(self.flash[:SECTOR]).hexdigest()

    def live(self) -> int:
        return LAYOUT.params[0] if self.flash[LAYOUT.flag] == 0 else LAYOUT.params[1]

    def own_end(self) -> int:
        return RECORD_AT if self.running == self.links["high.bin"] else self.running + 0x50000

    def info(self) -> str:
        name = {at: file.removesuffix(".bin") for file, at in self.links.items()}[self.running]
        links = ", ".join(f"{file.removesuffix('.bin')} 0x{at:x}" for file, at in self.links.items())
        return (f"bridge 5.0.0\nchip: esp8266\n{self.layout_lines()}bootloader: 0x0 boot.bin\n"
                f"partition table: 0x0\npartition table sha256: {self.table()}\n"
                f"own image: 0x{self.running:x} to 0x{self.own_end():x}\nwrite limit: {self.limit}\n"
                f"run record: 0x{RECORD_AT:x}\nrunning slot: {name} at 0x{self.running:x}\n"
                f"links: {links}\n"
                f"fallback slot: {self.fallback_line()}\n")

    def layout_lines(self) -> str:
        """/info's lines on the flash (layout_info)."""
        chip = f"flash chip size: {self.chip_size}\n"
        if self.size_map is None:
            return f"{chip}size map: not told\n"
        size, user2 = esp8266_boot.SIZE_MAPS.get(self.size_map, (0, 0))
        if user2 != self.links["user2.bin"] or size > self.chip_size:
            return f"{chip}size map: {self.size_map}, not served\n"
        return f"flash size: {size}\n{chip}size map: {self.size_map}\nparameters: 0x{size - 3 * SECTOR:x}\n"

    def tell_layout(self, size_map: int) -> tuple[int, bytes]:
        size, user2 = esp8266_boot.SIZE_MAPS.get(size_map, (0, 0))
        if self.size_map not in (None, size_map) or user2 != self.links["user2.bin"] or size > self.chip_size:
            return helper_protocol.UNSAFE, b"Size map %d is not one this helper serves.\n" % size_map
        self.size_map = size_map
        return 200, b"size map: %d\n" % size_map

    def fallback(self) -> int | None:
        """Where the slot boot.bin starts next is, where it holds Sonoff's
        firmware whole and is not the one the helper runs from (work_out in
        layout_esp8266.c); None under eboot, or where it does not."""
        if not self.tells_fallback or self.eboot():
            return None
        live = self.live()
        start = esp8266_boot.chosen(bytes(self.flash[live:live + 8]), LAYOUT).start
        return start if start != self.running and bytes(self.flash[start:start + len(STOCK)]) == STOCK else None

    def fallback_line(self) -> str:
        at = self.fallback()
        names = {at: file.removesuffix(".bin") for file, at in self.links.items()}
        return "none" if at is None else f"{names.get(at, 'an image')} at 0x{at:x}"

    def efuse(self):
        return None

    def put(self, at: int, data: bytes) -> None:
        if SECTOR <= at < RECORD_AT:
            self.pin()
        self.flash[at:at + len(data)] = data

    def pin(self) -> None:
        """Before a write over what is not its own, and not in its tail, the
        helper's link made the next start (plat_before_write): a user link in
        normal mode, the high one in enhanced mode falling back to itself,
        written as a plan writes the parameters - the other copy, then the
        flag naming it - where it does not already say so."""
        live = self.live()
        param = bytes(self.flash[live:live + SECTOR])
        if self.running == self.links["high.bin"]:
            pinned = esp8266_boot.enhanced(param, self.running, self.running)
        else:
            pinned = esp8266_boot.normal(param, user2=self.running == LAYOUT.user2)
        if pinned[:8] == param[:8]:
            return
        other = LAYOUT.params[1] if live == LAYOUT.params[0] else LAYOUT.params[0]
        self.flash[other:other + SECTOR] = pinned
        self.flash[LAYOUT.flag:LAYOUT.flag + 4] = bytes([0 if other == LAYOUT.params[0] else 1, 0, 0, 0])

    def start_again(self) -> None:
        """Restarted for a moment, no request seeing it gone: what it was told
        of its layout is forgotten, and boot.bin's header read again."""
        self.size_map = None if self.eboot() else self.flash[3] >> 4

    def refusal(self, at: int, length: int, whole: bool, table: str) -> str | None:
        if self.size_map is None:
            return "The flash's size map is not told (POST /layout)."
        if at % SECTOR or not length or at + length > len(self.flash):
            return "not whole sectors inside the flash"
        if at < self.own_end() and self.running < at + length:
            return "reaches this helper's own image"
        if table != self.table():
            return "the table is another"
        if at >= LAYOUT.params[0] and (not whole or length != SECTOR or at == self.live()):
            return "The SDK's parameters are written a sector at a time, whole, never the live copy."
        return None

    def restart_into(self, at: int) -> tuple[int, bytes]:
        live = self.live()
        param = bytes(self.flash[live:live + 8])
        if esp8266_boot.chosen(param, LAYOUT).start != at or self.flash[at] != 0xEA:
            return helper_protocol.UNSAFE, b"The boot parameter does not start that.\n"
        if not self.enhanced:   # read in normal mode: the slot usr_bin names
            param = bytes([param[0], param[1] | 0x80]) + param[2:]
        self.running = esp8266_boot.chosen(param, LAYOUT).start
        self.start_again()
        self.restarts.append(self.running)
        return 200, b"Restarting.\n"


class Esp8266HelperTestCase(Esp8266TestCase):
    def setUp(self):
        super().setUp()
        self.serve(Esp8266StandIn())
        for patch in (mock.patch.object(output, "say"), mock.patch.object(output, "tell"),
                      mock.patch.object(output, "log_only"), mock.patch.object(output, "event"),
                      mock.patch.object(output, "progress"), mock.patch.object(output, "progress_clear"),
                      mock.patch.object(helper_protocol, "TRY_AGAIN_AFTER", 0),
                      mock.patch.object(helper.time, "sleep"),
                      mock.patch.object(esp8266_boot, "PROBE_TESTED", TESTED),
                      mock.patch.object(installer, "reach_bridge", side_effect=lambda ctx, **_: self.host),
                      mock.patch.object(helper_steps, "wait_for_installer"),
                      # The stand-in answers on this computer: no neighbour to ask.
                      mock.patch.object(hostsys, "mac_of", return_value=None)):
            patch.start()
            self.addCleanup(patch.stop)
        self.ctx = self.context(firmware="tasmota", stock_version="3.8.2")
        self.ctx.finder = mock.Mock(poll=lambda: self.host)
        self.ctx.set_device_ip = lambda address: self.ctx.state.set_input("device_ip", address)
        self.ctx.held_wifi = lambda: None

    def serve(self, device):
        self.device = device
        server, self.host = serve(device)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

    def run_step(self, step, run, spoil=None):
        """`run`, the step `step`, with --simulate-bad-image `spoil` or none."""
        self.ctx.running_step = step
        self.before = (self.device.requests.count(("POST", "/write")), len(self.device.writes))
        with mock.patch.object(espressif_images, "SPOIL_STEP", spoil):
            return run(self.ctx)

    def refused_as_spoilt(self):
        """How many writes the stand-in refused in the last run_step, their
        bytes not those their SHA-256 named: posted, not written."""
        posted, written = self.before
        return self.device.requests.count(("POST", "/write")) - posted - (len(self.device.writes) - written)


class SdkParametersTests(unittest.TestCase):
    def test_a_flash_laid_out_larger_gives_its_own_for_the_first_megabytes_end(self):
        its_own = b"P" * 3 * SECTOR
        device = mock.Mock(read_checked=mock.Mock(return_value=its_own))
        with mock.patch.object(helper, "layout_of", return_value=FOUR_MB):
            self.assertEqual(helper.sdk_parameters(None, device), (0xFD000, its_own))
        device.read_checked.assert_called_once_with(0x3FD000, 3 * SECTOR)

    def test_a_1_mb_flash_has_them_there_already_and_is_not_read(self):
        device = mock.Mock()
        with mock.patch.object(helper, "layout_of", return_value=LAYOUT):
            self.assertIsNone(helper.sdk_parameters(None, device))
        device.read_checked.assert_not_called()


class ReachTests(Esp8266HelperTestCase):
    """The installer reached with its writes spoilt where a test asks for the
    step under way's (--simulate-bad-image): the ESP8266's alone."""

    def test_its_writes_are_spoilt_once_where_the_step_under_way_is_asked(self):
        self.ctx.running_step = "W1"
        data = bytes(range(256)) * 4
        with mock.patch.object(espressif_images, "SPOIL_STEP", "W1"):
            reached = helper.reach(self.ctx)
            spoilt, again = reached.as_sent(data), reached.as_sent(data)
        self.assertEqual([at for at in range(len(data)) if spoilt[at] != data[at]], [len(data) // 2])
        self.assertEqual(again, data)
        self.assertEqual(self.ctx.state.data["captures"]["W1.spoilt"], 1)

    def test_its_writes_go_whole_without_the_flag_or_for_another_steps(self):
        self.ctx.running_step = "W1"
        data = bytes(range(256))
        for spoil in (None, "I1"):
            with self.subTest(spoil=spoil), mock.patch.object(espressif_images, "SPOIL_STEP", spoil):
                self.assertEqual(helper.reach(self.ctx).as_sent(data), data)
        self.assertNotIn("W1.spoilt", self.ctx.state.data.get("captures", {}))

    def test_only_the_steps_it_claims_have_their_writes_spoilt(self):
        # --simulate-bad-image names W1, I1 and R1 on an ESP8266: any other
        # step's writes - L1's moves of the installer itself, N1's record -
        # go as they are, asked or not.
        from tools.autoflash.routes import esp8266 as routes
        self.assertEqual(helper.SPOILT_WRITES, ("W1", "I1", "R1"))
        steps = {name for firmware in routes.FIRMWARES for source in routes.SOURCES if source != firmware
                 for name, _, _ in routes.steps_for(firmware, source)}
        self.assertLessEqual(set(helper.SPOILT_WRITES), steps)
        for step in sorted(steps - set(helper.SPOILT_WRITES)):
            self.ctx.running_step = step
            with self.subTest(step=step), mock.patch.object(espressif_images, "SPOIL_STEP", step):
                self.assertIsNone(helper.reach(self.ctx).as_sent)

    def test_the_shared_reach_spoils_nothing(self):
        # A Beken device's steps spoil their images themselves (as_written).
        self.ctx.running_step = "W1"
        with mock.patch.object(espressif_images, "SPOIL_STEP", "W1"):
            self.assertIsNone(helper_steps.reach(self.ctx).as_sent)


class LaidOutTests(Esp8266HelperTestCase):
    """The installer held to the kind's layout, and told it where eboot
    started it, as every step reaches it."""

    def refused(self, why: str) -> None:
        """reach stopping the run, `why`, nothing read or written."""
        self.device.requests.clear()
        with self.assertRaisesRegex(errors.Abort, why) as stopped:
            helper.reach(self.ctx)
        self.assertEqual({path for _, path in self.device.requests} - {"/status", "/info", "/layout"}, set())
        self.assertEqual(failures.class_of(stopped.exception), "unexpected-layout")

    def test_started_by_eboot_it_is_told_the_kinds_before_anything_is_written(self):
        self.device.size_map = None
        with self.assertRaisesRegex(helper_protocol.Refused, "size map is not told"):
            helper_protocol.Helper(self.host).write(RECORD_AT, b"x" * SECTOR, self.device.table())
        installer_now = helper.reach(self.ctx)
        self.assertEqual(self.device.size_map, LAYOUT.size_map)
        installer_now.write(RECORD_AT, b"x" * SECTOR, self.device.table())
        # Under boot.bin it says its own: nothing told, there or once told.
        self.device.requests.clear()
        helper.reach(self.ctx)
        self.assertNotIn(("POST", "/layout"), self.device.requests)

    def test_one_laid_out_otherwise_stops_the_run_and_its_map_is_kept_for_the_report(self):
        with mock.patch.dict(images.LAYOUTS, {"esp8266-1m": FOUR_MB}):   # the S20, were it such a kind
            self.refused("not laid out as this tool expects a Sonoff S20 to be: the installer says size map 2, where "
                         "it should say 4. Nothing more has been written: the device stays on the installer, and "
                         "neither .* nor running this again changes that. Please open an issue with this run's log")
            self.assertEqual(self.ctx.state.input(kinds.FLASH_SIZE_MAP), 2)
            self.device.tells_fallback = True
            self.refused("switch the device off and on to go back to its Sonoff firmware$")
        helper.reach(self.ctx)
        self.assertIsNone(self.ctx.state.input(kinds.FLASH_SIZE_MAP), "laid out as its kind's now")
        self.device.size_map = 5
        self.refused("says size map 5, not served, where it should say 2")
        self.assertEqual(self.ctx.state.input(kinds.FLASH_SIZE_MAP), 5)

    def test_one_it_is_told_and_does_not_serve_stops_the_run(self):
        self.device.size_map = None
        with mock.patch.dict(images.LAYOUTS, {"esp8266-1m": FOUR_MB}):   # on a 1 MB chip
            self.refused("the installer refused it .*Nothing more has been written: the device stays on the installer. "
                         "Switch it off and on, then run this again; if it stops here again, please open an issue")
        self.assertIsNone(self.ctx.state.input(kinds.FLASH_SIZE_MAP))

    def test_one_that_restarts_once_told_is_a_transfer_cut_off_never_laid_out_otherwise(self):
        self.device.size_map = None
        told = self.device.tell_layout
        with mock.patch.object(self.device, "eboot", lambda: True), mock.patch.object(
                self.device, "tell_layout", lambda size_map: (told(size_map), self.device.start_again())[0]), \
                self.assertRaises(errors.CutOff) as stopped:
            helper.reach(self.ctx)
        self.assertEqual(failures.class_of(stopped.exception), "upload-cut")
        self.assertIsNone(self.ctx.state.input(kinds.FLASH_SIZE_MAP))
        helper.reach(self.ctx)   # as the step tried again reaches it
        self.assertEqual(self.device.size_map, LAYOUT.size_map)

    def test_its_links_and_parameters_are_the_layouts_and_one_that_says_nothing_of_it_is_not_this_tools(self):
        for line, other in (("user2 0x81000", "user2 0x101000"), ("parameters: 0xfd000", "parameters: 0x1fd000")):
            with self.subTest(other), mock.patch.object(
                    self.device, "info", lambda line=line, other=other: Esp8266StandIn.info(self.device).replace(
                        line, other)):
                self.refused("not laid out as this tool expects")
        with mock.patch.object(self.device, "info", lambda: Esp8266StandIn.info(self.device).replace("size map", "x")):
            self.refused("does not say how, so it is not the one this tool sends")


class PlansMade(contextlib.ExitStack):
    """While in use, each plan `makers` (each a module and the name of a plan
    maker in it) make, and each plan the helper carries out
    (helper_steps.run_plan), in order."""

    def __init__(self, *makers: tuple[object, str]) -> None:
        super().__init__()
        self.makers, self.made, self.ran = makers, [], []

    def __enter__(self) -> "PlansMade":
        super().__enter__()
        run = helper_steps.run_plan

        def running(ctx, helper_now, plan):
            self.ran.append(plan)
            return run(ctx, helper_now, plan)
        self.enter_context(mock.patch.object(helper_steps, "run_plan", side_effect=running))
        for module, name in self.makers:
            self.enter_context(mock.patch.object(module, name, side_effect=self.keeping(getattr(module, name))))
        return self

    def keeping(self, maker):
        """`maker`, each plan it makes kept in `made`."""
        def making(*args, **kwargs):
            self.made.append(maker(*args, **kwargs))
            return self.made[-1]
        return making

    def ran_as_made(self) -> list[str] | None:
        """The names of the plans carried out, where each is the very plan a
        maker made, in the same order; None where one is not."""
        if len(self.ran) != len(self.made) or any(ran is not made for ran, made in zip(self.ran, self.made)):
            return None
        return [plan.name for plan in self.ran]


class RecordTests(Esp8266HelperTestCase):
    """A run found on the installer by the device's own record of it
    (source.installer_left_by): read back as the ESP8266's helper says it,
    held to the chip, its MAC told without /efuse."""

    def setUp(self):
        super().setUp()
        chip = int(MAC.replace(":", "")[6:], 16)
        original = self.device.info
        self.device.info = lambda: original() + f"chip id: 0x{chip:06x}\nflash id: 0x1440ef\n"

    def record(self):
        return run_record.latest(bytes(self.device.flash[RECORD_AT:RECORD_AT + run_record.SIZE]))

    def plant(self, **claims) -> run_record.Record:
        info = helper_protocol.Helper(self.host).info()
        planted = dataclasses.replace(helper_steps.this_record(self.ctx, info, LAYOUT.size), **claims)
        self.device.flash[RECORD_AT:RECORD_AT + SECTOR] = run_record.encode(planted, 1)
        return planted

    def test_the_run_finds_an_esp8266_installers_record_its_own_way(self):
        from tools.autoflash.routes import source
        self.assertIs(source.installer_routes(self.host), helper)

    def test_read_back_its_mac_from_the_neighbour_table_or_else_the_sdks_parameters(self):
        helper.keep_record(self.ctx, helper.reach(self.ctx))
        mine = self.record()[2]
        # On its own network: the station MAC in the live parameters, its last
        # three bytes the chip id /info says.
        self.assertEqual(helper.record_of(self.host), mine)
        with mock.patch.object(hostsys, "mac_of", return_value=MAC):
            self.assertEqual(helper.record_of(self.host), mine)
        with mock.patch.object(hostsys, "mac_of", return_value="12:34:56:00:00:01"):
            self.assertIsNone(helper.record_of(self.host))
        self.assertIn("another device's MAC", output.tell.call_args.args[0])

    def test_its_mac_is_read_wherever_a_layout_keeps_the_parameters_told_which_or_not(self):
        installer, said = helper_protocol.Helper(self.host), {"chip id": f"0x{MAC.replace(':', '')[6:]}"}
        self.device.size_map = None   # started by eboot
        with mock.patch.object(helper, "chip_mac", return_value=None):
            self.assertEqual(helper.installer_mac(installer, said), MAC)
            ours = self.device.flash[LAYOUT.params[0]:LAYOUT.size]
            self.device.flash[LAYOUT.params[0]:LAYOUT.size] = b"\xff" * len(ours)
            with self.assertRaisesRegex(ValueError, "MAC could not be told"):   # a 1 MB chip: nowhere else to look
                helper.installer_mac(installer, said)
            self.device.flash += b"\xff" * (FOUR_MB.size - LAYOUT.size)
            self.device.flash[FOUR_MB.params[0]:] = ours
            self.assertEqual(helper.installer_mac(installer, said), MAC)
            # Another chip's, as a flash moved from one: not taken.
            with self.assertRaisesRegex(ValueError, "MAC could not be told"):
                helper.installer_mac(installer, {"chip id": "0x000001"})

    def test_written_on_an_installer_that_restarted_since_it_was_told_its_layout(self):
        # Under eboot, as L2 and X3 write it: told again, and written.
        self.device.eboot = lambda: True
        self.device.start_again()
        installer = helper.reach(self.ctx)
        self.device.start_again()
        helper.keep_record(self.ctx, installer)
        self.assertEqual(self.device.size_map, LAYOUT.size_map)
        self.assertIsNotNone(self.record())

    def test_not_written_it_never_stops_the_run_nor_is_the_layout_told_for_another_refusal(self):
        installer = helper.reach(self.ctx)
        self.device.requests.clear()
        with mock.patch.object(self.device, "refusal", return_value="refused as asked"):
            helper.keep_record(self.ctx, installer)
        self.assertNotIn(("POST", "/layout"), self.device.requests)
        self.device.eboot = lambda: True
        self.device.start_again()
        for asked in ("info", "tell_layout"):   # gone as it is asked, or as it is told
            with self.subTest(asked=asked), mock.patch.object(
                    helper_protocol.Helper, asked, side_effect=helper_protocol.NoAnswer("gone")):
                helper.keep_record(self.ctx, installer)
        self.assertIsNone(self.record())

    def test_no_mac_to_be_told_the_record_is_left_out_and_said(self):
        helper.keep_record(self.ctx, helper.reach(self.ctx))
        self.device.info = lambda: Esp8266StandIn.info(self.device) + "chip id: 0x000001\n"
        self.assertIsNone(helper.record_of(self.host))
        self.assertIn("MAC cannot be told", output.tell.call_args.args[0])

    def test_one_of_another_chip_or_over_is_left_out_and_a_later_format_stops_the_run(self):
        self.plant(chip="esp32c3")
        self.assertIsNone(helper.record_of(self.host))
        self.assertIn("written for a esp32c3", output.tell.call_args.args[0])
        self.plant(status=run_record.COMPLETE)
        self.assertIsNone(helper.record_of(self.host))
        self.assertIn(run_record.OVER, output.log_only.call_args.args[0])
        sector = bytearray(run_record.encode(self.plant(), 1))
        sector[8] = run_record.FORMAT + 1
        end = run_record.HEADER.size + int.from_bytes(sector[10:12], "little")
        sector[end:end + 32] = hashlib.sha256(bytes(sector[:end])).digest()
        self.device.flash[RECORD_AT:RECORD_AT + SECTOR] = sector
        with self.assertRaisesRegex(errors.Abort, "format"):
            helper.record_of(self.host)

    def test_carried_on_it_is_taken_unless_asked_otherwise(self):
        planted = self.plant()
        self.ctx.firmware_given = None
        self.assertEqual(helper.record_on(self.ctx, self.host), planted)
        self.ctx.firmware_given = "esphome"
        self.assertIsNone(helper.record_on(self.ctx, self.host))

    def test_it_restarts_into_sonoff_only_where_it_names_a_fallback_slot(self):
        self.assertFalse(helper.restarts_into_sonoff(self.host))   # says none
        self.device.tells_fallback = True
        self.assertTrue(helper.restarts_into_sonoff(self.host))   # Sonoff's user1, selected
        self.device.flash[0x1000:0x2000] = b"\xff" * SECTOR
        self.assertFalse(helper.restarts_into_sonoff(self.host))   # written over
        self.assertFalse(helper.restarts_into_sonoff("127.0.0.1:1"))   # nothing answering


class InstallerCheckTests(Esp8266HelperTestCase):
    def test_n1_finds_it_on_its_link_and_writes_the_runs_record(self):
        result = helper.step_installer_check(self.ctx)
        self.assertEqual((result["version"], result["link"]), ("5.0.0", "user2"))
        record = run_record.latest(bytes(self.device.flash[RECORD_AT:RECORD_AT + run_record.SIZE]))[2]
        self.assertEqual(record.status, run_record.RUNNING)

    def test_n1_refuses_another_chip_or_a_sector_0_not_boot_bin(self):
        self.device.chip = "esp32"
        with mock.patch.object(self.device, "info", lambda: Esp8266StandIn.info(self.device).replace(
                "chip: esp8266", "chip: esp32")), self.assertRaisesRegex(errors.Abort, "not the Sonoff S20's esp8266"):
            helper.step_installer_check(self.ctx)
        # A readout's own check says its own words (it never meets an
        # installer under eboot that it sent).
        with mock.patch.object(self.device, "info", lambda: Esp8266StandIn.info(self.device).replace(
                "boot.bin", "eboot")), self.assertRaisesRegex(errors.Abort, "sector 0 holds no boot.bin"):
            helper.checked(self.ctx, helper.reach(self.ctx))

    def under_eboot(self, running: int) -> str:
        """N1's stop on the installer under eboot at `running`, and how many
        restarts it asked for, nothing written."""
        self.device.running = running
        self.device.flash[running:running + 2] = b"\xea\x04"
        writes = len(self.device.writes)
        with mock.patch.object(self.device, "info", lambda: Esp8266StandIn.info(self.device).replace(
                "boot.bin", "eboot")), self.assertRaises(errors.Abort) as stopped:
            helper.step_installer_check(self.ctx)
        self.assertEqual(self.device.writes[writes:], [])
        return str(stopped.exception)

    def test_under_eboot_at_0x1000_it_is_the_way_back_s_own_and_nothing_is_restarted(self):
        said = self.under_eboot(0x1000)
        self.assertIn("part way back to its Sonoff firmware", said)
        self.assertIn("run this again with --firmware sonoff to finish", said)
        self.assertNotIn("switch the device off and on", said)
        self.assertNotIn(("POST", "/restart"), self.device.requests)

    @contextlib.contextmanager
    def earlier_runs(self, *made):
        """This computer's earlier runs of the device, oldest first: each the
        firmware it went to and the steps it began, as runs.py keeps them."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = []
            for number, (firmware, began) in enumerate(made):
                state = RunState.open(Path(tmp) / str(number))
                state.set_input("device_kind", "sonoff-s20")
                state.set_input("firmware", firmware)
                for step in began:
                    state.mark(step, DONE)
                paths.append(Path(tmp) / str(number))
            self.ctx.dir = Path(tmp) / "now"
            with mock.patch.object(runs, "run_directories", return_value=paths), \
                    mock.patch.object(records, "mac_of_run", return_value=MAC):
                yield

    def test_under_eboot_away_from_0x1000_what_was_written_is_started_and_the_run_stops(self):
        # W1 or I1 wrote its firmware whole, eboot last, and the run stopped
        # before its restart: restarted now, to be run again from it.
        for running in (LAYOUT.user2, 0xAD000):
            with self.subTest(running=running), self.earlier_runs():
                restarts = self.device.requests.count(("POST", "/restart"))
                said = self.under_eboot(running)
                self.assertIn("started now, nothing written. Run this again with --new to carry on from it", said)
                self.assertEqual(self.device.requests.count(("POST", "/restart")), restarts + 1)

    def test_under_eboot_the_other_firmware_written_needs_sonoffs_back_first(self):
        with self.earlier_runs(("esphome", ("N1", "L1", "I1"))):
            said = self.under_eboot(0xAD000)
        self.assertIn("ESPHome was written whole before this run", said)
        self.assertIn("Going on to Tasmota needs Sonoff's firmware back first (run this again with --new "
                      "--firmware sonoff)", said)

    def test_under_eboot_the_firmware_written_is_the_last_run_to_write_ones(self):
        # A run in between that wrote nothing - stopped at N1's own restart,
        # unattended - asked for Tasmota, as this run does: ESPHome is written.
        with self.earlier_runs(("esphome", ("N1", "L1", "I1")), ("tasmota", ("A5",))):
            said = self.under_eboot(0xAD000)
        self.assertIn("ESPHome was written whole before this run", said)

    def test_n1_on_a_run_begun_on_the_installer_does_not_wait_for_it_to_start(self):
        # It runs already, maybe up on its own network: reach finds it there.
        self.ctx.state.set_input("source", "installer")
        helper.step_installer_check(self.ctx)
        helper_steps.wait_for_installer.assert_not_called()
        self.ctx.state.set_input("source", "sonoff")
        helper.step_installer_check(self.ctx)
        helper_steps.wait_for_installer.assert_called_once_with(self.ctx, helper.STARTS_WITHIN)


class BackupTests(Esp8266HelperTestCase):
    def test_b4_keeps_the_whole_flash_once_with_what_boot_bin_is(self):
        result = helper.step_backup(self.ctx)
        self.assertEqual(result, {"outcome": "saved", "stage_outcome": "complete"})
        kept = records.find_backup(MAC)
        self.assertEqual(kept.family, "esp8266")
        # As it was read: the run's record written after it, in the tail.
        self.assertEqual((kept.directory / "flash.bin").read_bytes()[:RECORD_AT], bytes(self.device.flash[:RECORD_AT]))
        manifest = json.loads((kept.directory / records.ESP8266_MANIFEST).read_text(encoding="utf-8"))
        self.assertEqual((manifest["boot_version"], manifest["station_mac"], manifest["images"]),
                         (VERSION, MAC, ["0x1000", "0x81000"]))
        self.assertEqual(self.ctx.state.input(helper.BOOT),
                         {"version": VERSION, "sha256": esp8266_boot.sector_hash(boot_bin()), "plan": None,
                          "reason": None})
        record = run_record.latest(bytes(self.device.flash[RECORD_AT:RECORD_AT + run_record.SIZE]))[2]
        self.assertTrue(record.backup_taken)
        # A run again reads nothing: the first backup is the original.
        self.device.flash[0x1000] = 0
        self.ctx.state.set_input("stock_backup", None)
        self.assertEqual(helper.step_backup(self.ctx)["outcome"], "existing")
        self.assertNotEqual((kept.directory / "flash.bin").read_bytes(), bytes(self.device.flash))

    def test_b4_reads_no_more_than_the_helper_takes_at_once(self):
        # Seen in the emulator: a read of 0x20000 bytes or more stalled part
        # way and left the helper answering nothing.
        from tools.espressif import dump_stock_flash
        with mock.patch.object(dump_stock_flash, "read_range", wraps=dump_stock_flash.read_range) as read:
            self.assertEqual(helper.step_backup(self.ctx)["outcome"], "saved")
        self.assertEqual({call.args[2] for call in read.call_args_list}, {helper.READ_RANGE})
        self.assertEqual(read.call_count, LAYOUT.size // helper.READ_RANGE)

    def test_a_larger_flashs_hash_is_waited_for_longer(self):
        # Seen in the emulator on a busy computer: 4 MB took over a minute.
        self.device.flash += b"\xff" * (FOUR_MB.size - LAYOUT.size)
        self.device.chip_size = FOUR_MB.size
        for size_map, minutes in ((2, 1), (4, 4)):
            self.device.size_map, waits = size_map, []
            asked = helper_protocol.Helper.sha256

            def sha256(helper_now, at, length, waits=waits, asked=asked):
                waits.append((length, helper_now.timeout))
                return asked(helper_now, at, length)
            size = esp8266_boot.SIZE_MAPS[size_map][0]
            with self.subTest(size=size), mock.patch.object(helper_protocol.Helper, "sha256", sha256):
                flash, whole = helper.read_flash_checked(self.host, {})
            self.assertEqual((len(flash), whole), (size, plans.sha256(flash)))
            self.assertEqual(waits[-1], (size, 60.0 * minutes))
            self.assertEqual({wait for _, wait in waits[:-1]}, {60.0})

    def test_a_read_on_reads_again_only_what_sonoffs_firmware_wrote_meanwhile(self):
        from tools.espressif import dump_stock_flash
        kept = {}
        helper.read_flash(self.host, kept)
        self.device.flash[RECORD_AT] ^= 0xFF
        with mock.patch.object(helper_protocol.Helper, "read_checked", autospec=True,
                               side_effect=helper_protocol.Helper.read_checked) as read:
            self.assertEqual(helper.read_flash(self.host, kept), bytes(self.device.flash))
        self.assertEqual([call.args[1] for call in read.call_args_list],
                         [RECORD_AT // helper.READ_RANGE * helper.READ_RANGE])
        # One that changed after its own check is found by the whole's hash,
        # and what is kept read on from all the same.
        with mock.patch.object(helper.plans, "sha256", return_value="0" * 64), \
                self.assertRaises(dump_stock_flash.IncompleteDump):
            helper.read_flash(self.host, kept)
        self.assertEqual(helper.read_flash(self.host, kept), bytes(self.device.flash))

    def test_after_the_first_move_there_is_no_backup_to_take(self):
        self.ctx.state.mark("L1", DONE)
        self.assertEqual(helper.step_backup(self.ctx)["outcome"], "not taken")
        self.assertIsNone(records.find_backup(MAC))

    def test_a_flash_read_short_of_the_layouts_size_is_not_kept(self):
        # A wrong /info size: what it reads lacks the chip seal at 0xF8000
        # and the SDK's parameters, and would be no way back.
        with self.assertRaisesRegex(ValueError, "524,288 bytes, not the 1,048,576"):
            helper.flash_facts(bytes(self.device.flash[:0x80000]), LAYOUT.size)
        with mock.patch.object(self.device, "info", lambda: Esp8266StandIn.info(self.device).replace(
                f"flash size: {LAYOUT.size}", "flash size: 524288")), self.assertRaisesRegex(
                    errors.Abort, "not laid out as this tool expects"):
            helper.step_backup(self.ctx)
        self.assertNotIn(("GET", "/flash"), self.device.requests)
        self.assertIsNone(records.find_backup(MAC))

    def test_the_backup_is_filed_under_the_chips_mac_as_the_installer_answers_with_it(self):
        chip = "12:34:56:00:00:01"
        with mock.patch.object(hostsys, "mac_of", return_value=chip) as asked:
            self.assertEqual(helper.step_backup(self.ctx)["outcome"], "saved")
        asked.assert_called_once_with(self.host)
        kept = records.find_backup(chip)
        self.assertIsNotNone(kept)
        self.assertIsNone(records.find_backup(MAC), "not eWeLink's, nor the SDK parameters' station MAC")
        manifest = json.loads((kept.directory / records.ESP8266_MANIFEST).read_text(encoding="utf-8"))
        self.assertEqual((manifest["mac"], manifest["station_mac"]), (chip, MAC))
        said = " ".join(str(call.args[0]) for call in output.say.call_args_list)
        self.assertIn(f"eWeLink reported {MAC} for the device; its chip says {chip}, which is used.", said)

    def test_a_run_named_for_another_device_never_takes_its_backup(self):
        # --device-mac: that device and no other - never filed under the chip
        # read and gone on with, as eWeLink's misreported MAC is.
        from tools.autoflash import failures
        chip = "12:34:56:00:00:01"
        self.ctx.device_mac_given = MAC
        with mock.patch.object(hostsys, "mac_of", return_value=chip), \
                mock.patch("tools.autoflash.join.on_a_device_network", return_value=False), self.assertRaisesRegex(
                errors.Abort, f"MAC {chip}, not on {MAC}, the one given with --device-mac") as stopped:
            helper.step_backup(self.ctx)
        self.assertEqual(failures.classify(str(stopped.exception)), "unsafe-state")
        self.assertIsNone(records.find_backup(chip))
        self.assertIsNone(records.find_backup(MAC))

    def test_on_its_own_network_the_backup_is_filed_under_the_mac_ewelink_reported(self):
        # Its own network's address answers from its access point, whose MAC
        # is not the chip's: none is asked there.
        with mock.patch.object(hostsys, "mac_of", return_value="12:34:56:00:00:02") as asked:
            self.assertIsNone(helper.chip_mac(helper.setup_network.SETUP_HOST))
            asked.assert_not_called()
            self.assertEqual(helper.chip_mac(self.host), "12:34:56:00:00:02")
        with mock.patch.object(helper, "chip_mac", return_value=None):
            self.assertEqual(helper.step_backup(self.ctx)["outcome"], "saved")
        self.assertIsNotNone(records.find_backup(MAC))


class OtherFormTests(Esp8266HelperTestCase):
    """B4 on a device whose Sonoff firmware keeps its settings in the other
    form than its kind's (Kind.sonoff_keeps)."""

    def of_kind(self, keeps: str) -> None:
        patch = mock.patch.object(kinds, "of_run", return_value=dataclasses.replace(kinds.SONOFF_S20, sonoff_keeps=keeps))
        patch.start()
        self.addCleanup(patch.stop)

    def refused(self, found: str) -> None:
        writes = len(self.device.writes)
        with self.assertRaisesRegex(errors.Abort, "keeps its settings in a form this tool does not expect on a Sonoff "
                                    f"S20. Nothing has been written over it: .*{helper.OTHER_FORM_NEXT[found]}$") as raised:
            helper.step_backup(self.ctx)
        self.assertEqual(failures.class_of(raised.exception), "unexpected-firmware")
        self.assertEqual(self.ctx.state.input(kinds.SETTINGS_KEPT), found)
        self.assertLessEqual({at for at, _, _ in self.device.writes[writes:]}, set(range(RECORD_AT, images.TAIL_END)))
        self.assertIsNone(records.find_backup(MAC), "updated, it is backed up as it is then")

    def test_a_kind_that_keeps_the_stores_with_the_record_stops_and_goes_on_once_updated(self):
        stores = bytes(self.device.flash)
        self.device.flash[:] = earlier()
        self.refused(esp8266_record.RECORD)
        self.device.flash[:] = stores
        self.assertEqual(helper.step_backup(self.ctx)["outcome"], "saved")
        self.assertIsNone(self.ctx.state.input(kinds.SETTINGS_KEPT))

    def test_a_kind_that_keeps_the_record_with_the_stores_stops(self):
        self.of_kind(esp8266_record.RECORD)
        self.refused(esp8266_record.STORES)

    def test_one_in_its_kinds_form_is_kept(self):
        self.of_kind(esp8266_record.RECORD)
        self.device.flash[:] = earlier()
        self.assertEqual(helper.step_backup(self.ctx)["outcome"], "saved")

    def test_one_in_neither_form_is_kept_as_before(self):
        for at in (*esp8266_stores.SECTORS, esp8266_record.FLAG):
            self.device.flash[at:at + SECTOR] = b"\xff" * SECTOR
        self.assertEqual(helper.step_backup(self.ctx)["outcome"], "saved")

    def test_a_run_going_back_to_sonoffs_firmware_is_not_held_to_it(self):
        self.ctx.state.set_input("firmware", "sonoff")
        self.device.flash[:] = earlier()
        self.assertEqual(helper.step_backup(self.ctx)["outcome"], "saved")


class InstallerBackupTests(Esp8266HelperTestCase):
    """B4 on a run begun on the installer (a stopped run left it there): the
    device's Sonoff backup only ever a read of a flash whose Sonoff firmware
    is whole, and one kept never written again."""

    def setUp(self):
        super().setUp()
        self.ctx.state.set_input("source", "installer")

    def test_no_fallback_slot_named_nothing_is_read_and_it_is_not_taken(self):
        with mock.patch.object(helper, "read_flash", side_effect=AssertionError("read")):
            self.assertEqual(helper.step_backup(self.ctx)["outcome"], "not taken")
        self.assertIsNone(records.find_backup(MAC))

    def test_a_fallback_slot_named_the_flash_is_read_and_kept(self):
        self.device.tells_fallback = True
        self.assertEqual(helper.step_backup(self.ctx)["outcome"], "saved")
        kept = records.find_backup(MAC)
        self.assertEqual((kept.directory / "flash.bin").read_bytes()[:RECORD_AT], bytes(self.device.flash[:RECORD_AT]))

    def test_the_slot_named_holding_no_sonoff_image_in_the_bytes_read_fails_and_the_run_stops(self):
        with mock.patch.object(self.device, "fallback", return_value=LAYOUT.user2), \
                self.assertRaises(errors.Abort):
            helper.step_backup(self.ctx)
        self.assertEqual(self.ctx.state.input("backup_outcome"), "failed")
        self.assertIsNone(records.find_backup(MAC))
        self.assertIn("holds no whole Sonoff image", output.tell.call_args.args[0])

    def test_with_a_backup_here_it_is_existing_and_the_file_unchanged(self):
        self.device.tells_fallback = True
        helper.step_backup(self.ctx)
        kept = records.find_backup(MAC).directory / "flash.bin"
        before = hashlib.sha256(kept.read_bytes()).hexdigest()
        self.device.tells_fallback = False
        self.device.flash[0x1000] = 0
        self.ctx.state.set_input("stock_backup", None)
        self.assertEqual(helper.step_backup(self.ctx)["outcome"], "existing")
        self.assertEqual(hashlib.sha256(kept.read_bytes()).hexdigest(), before)

    def test_begun_on_sonoffs_firmware_an_installer_naming_no_fallback_is_backed_up_as_ever(self):
        # One whose boot parameter it cannot read names none, though Sonoff's
        # firmware is whole: only a run begun on the installer asks.
        self.ctx.state.set_input("source", "sonoff")
        self.assertEqual(helper.step_backup(self.ctx)["outcome"], "saved")
        flash = bytes(self.device.flash)
        self.assertEqual(helper.keep_backup(self.ctx, self.host, flash), "saved")   # a readout's, as ever


class FreshLinkTests(Esp8266HelperTestCase):
    """L1 in a run begun on the installer: it reads where the installer is,
    as its run has no state of its own, and writes only what is not right."""

    def setUp(self):
        super().setUp()
        self.ctx.state.set_input("source", "installer")
        self.ctx.state.set_input("backup_outcome", "not taken")

    def test_at_the_high_link_it_writes_nothing(self):
        self.device.running = 0xAD000
        self.device.flash[0xAD000:0xAD002] = b"\xea\x04"
        writes = len(self.device.writes)
        self.assertEqual(helper.step_link(self.ctx)["plan"], "high")
        self.assertEqual([at for at, _, _ in self.device.writes[writes:] if not RECORD_AT <= at < images.TAIL_END], [])

    def test_in_user1_after_its_move_it_goes_on_to_the_high_link(self):
        self.device.running = 0x1000
        self.device.flash[0x1000:0x1002] = b"\xea\x04"
        self.assertEqual(helper.step_link(self.ctx)["plan"], "high")
        self.assertEqual(self.device.restarts, [0xAD000])

    def test_on_a_boot_bin_not_probed_it_is_option_a(self):
        self.device.flash[0x100] ^= 1
        self.assertEqual(helper.step_link(self.ctx)["plan"], "option-a")
        self.assertEqual(self.device.restarts, [])


class BackupNeededTests(Esp8266HelperTestCase):
    """Nothing writes over Sonoff's firmware on an ESP8266 without its backup,
    unless the person chose to go without one: the way back without it rests
    on eWeLink still offering Sonoff's firmware (helper.NO_WAY_BACK)."""

    FALLBACK = "fallback slot: user1 at 0x1000\n"

    def setUp(self):
        super().setUp()
        patch = mock.patch.object(self.device, "info", lambda: Esp8266StandIn.info(self.device).replace(
            "fallback slot: none\n", self.FALLBACK))
        patch.start()
        self.addCleanup(patch.stop)
        self.ctx.state.mark("N1", DONE, result=helper.step_installer_check(self.ctx))

    def failing_reads(self):
        return mock.patch.object(helper, "read_flash", side_effect=OSError("made-up read failure"))

    def test_unattended_a_failed_backup_stops_before_l1_sonoff_untouched(self):
        with self.failing_reads(), mock.patch.object(prompts, "UNATTENDED", True), \
                mock.patch.object(installer, "backup_failed", side_effect=AssertionError("not asked")), \
                self.assertRaises(errors.Abort) as stopped:
            helper.step_backup(self.ctx)
        said = str(stopped.exception)
        # Every family's stop (installer.stopped_without_backup): a power
        # cycle offered, as N1 found Sonoff's firmware the installer's
        # fallback, and where each is as N1 found them.
        self.assertEqual(said, str(installer.stopped_without_backup(helper.NO_WAY_BACK, True, "user2", "user1")))
        self.assertIn("nothing was written over Sonoff's firmware (the installer is in user2, Sonoff's firmware in "
                      "user1): switch the device off and on to go back to Sonoff's firmware", said)
        self.assertIsNone(errors.TRANSIENT_RE.search(said), "not tried again as the network's")
        self.assertEqual(self.ctx.state.input("backup_outcome"), "failed")
        self.assertIsNone(self.ctx.state.input(installer.WITHOUT_BACKUP), "nobody chose to go on without")
        writes = len(self.device.writes)
        with self.assertRaisesRegex(errors.Abort, "switch the device off and on"):
            helper.step_link(self.ctx)
        self.assertEqual((len(self.device.writes), self.device.restarts), (writes, []), "no L1 plan ran")
        self.assertEqual(self.device.running, LAYOUT.user2)

    def test_where_the_installer_did_not_say_its_slot_none_is_named(self):
        # Kept as None at N1, not as the words shown for it: the stop names
        # Sonoff's slot alone, never "an unknown link".
        info = Esp8266StandIn.info(self.device).replace("fallback slot: none\n", self.FALLBACK)
        unsaid = "".join(line for line in info.splitlines(keepends=True) if not line.startswith("running slot:"))
        with mock.patch.object(self.device, "info", lambda: unsaid):
            result = helper.step_installer_check(self.ctx)
        self.assertEqual((result["link"], result["sonoff_in"]), (None, "user1"))
        self.ctx.state.mark("N1", DONE, result=result)
        said = str(helper.stopped_without_backup(self.ctx))
        self.assertEqual(said, str(installer.stopped_without_backup(helper.NO_WAY_BACK, True)))
        self.assertNotIn(helper.UNKNOWN_LINK, said)

    def test_a_failed_backup_with_no_choice_made_writes_nothing_at_l1(self):
        self.ctx.state.set_input("backup_outcome", "failed")
        writes = len(self.device.writes)
        with self.assertRaisesRegex(errors.Abort, re.escape(helper.NO_WAY_BACK)):
            helper.step_link(self.ctx)
        self.assertEqual((len(self.device.writes), self.device.restarts), (writes, []))

    def test_attended_carry_on_without_a_backup_lets_l1_run(self):
        with self.failing_reads(), mock.patch.object(installer, "backup_failed", return_value=installer.BACKUP_WITHOUT):
            self.assertEqual(helper.step_backup(self.ctx)["outcome"], "failed")
        self.assertEqual(helper.step_link(self.ctx)["plan"], "high")

    def test_no_backup_lets_l1_run(self):
        self.ctx.args.no_backup = True
        self.assertEqual(helper.step_backup(self.ctx)["outcome"], "not wanted")
        self.assertEqual(helper.step_link(self.ctx)["plan"], "high")
        self.assertIsNone(records.find_backup(MAC))


class LinkTests(Esp8266HelperTestCase):
    def setUp(self):
        super().setUp()
        helper.step_backup(self.ctx)

    def test_a_probed_boot_bin_takes_the_installer_to_its_high_link_through_user1(self):
        result = helper.step_link(self.ctx)
        high = LINKS["high.bin"]
        self.assertEqual(self.device.restarts, [0x1000, high], "user1 first: the high link overlaps user2")
        self.assertEqual((result["plan"], result["reason"], result["link"]), ("high", "probed", f"0x{high:x}"))
        self.assertEqual(self.ctx.state.input(helper.BOOT)["plan"], "high")
        for name, at in LINKS.items():
            if name != "user2.bin":
                data = (self.tmp / "build" / name).read_bytes()
                self.assertEqual(bytes(self.device.flash[at:at + len(data)]), data, name)
        # The network it joins with, from Sonoff's own settings in the backup, in its Wi-Fi sector.
        wifi_at = RECORD_AT + run_record.SIZE
        self.assertEqual(bytes(self.device.flash[wifi_at:wifi_at + SECTOR]),
                         helper_protocol.wifi_sector(SETTINGS["staSsid"], SETTINGS["staPwd"]))
        # The flag last of each move, after the copy it names.
        flag = [index for index, (at, _, _) in enumerate(self.device.writes) if at == LAYOUT.flag]
        self.assertEqual(len(flag), 2)
        self.assertEqual(self.device.writes[-1][0], LAYOUT.flag)
        # Done again, it finds the installer there already, and writes nothing.
        writes = len(self.device.writes)
        self.assertEqual(helper.step_link(self.ctx)["plan"], "high")
        self.assertEqual(len(self.device.writes), writes)

    def test_its_moves_are_never_sent_spoilt(self):
        # --simulate-bad-image L1 is no step's image the helper refuses.
        self.assertEqual(self.run_step("L1", helper.step_link, spoil="L1")["plan"], "high")
        self.assertEqual(self.refused_as_spoilt(), 0)
        self.assertNotIn("L1.spoilt", self.ctx.state.data.get("captures", {}))

    def test_l1_carries_out_the_plans_its_makers_make(self):
        with PlansMade((helper, "link_plan"), (helper, "link_start_plan")) as made:
            helper.step_link(self.ctx)
        self.assertEqual(made.ran_as_made(), ["user1", "user1_start", "high", "high_start"])

    def test_from_user1_it_goes_straight_to_the_high_link(self):
        self.device.running = 0x1000
        self.assertEqual(helper.step_link(self.ctx)["plan"], "high")
        self.assertEqual(self.device.restarts, [LINKS["high.bin"]])

    def test_a_boot_bin_that_falls_back_to_user1_is_option_a_said_so(self):
        # Every boot.bin the probe runs on reads enhanced mode
        # (docs/espressif-research.md): user1 coming up is its fallback, the
        # high link not loaded.
        self.device.enhanced = False
        result = helper.step_link(self.ctx)
        self.assertEqual((result["plan"], result["reason"]), ("option-a", "fell-back"))
        self.assertIn("fell back to user1", helper.REASONS["fell-back"])
        self.assertEqual(self.device.restarts, [0x1000, 0x1000])

    def test_a_boot_bin_the_probe_was_not_run_on_is_option_a_and_nothing_is_written(self):
        self.device.flash[:SECTOR] = boot_bin("1.7(unlisted)")
        writes = len(self.device.writes)
        result = helper.step_link(self.ctx)
        self.assertEqual((result["plan"], result["reason"], result["link"]), ("option-a", "unlisted", "0x81000"))
        self.assertEqual([at for at, _, _ in self.device.writes[writes:] if not RECORD_AT <= at < RECORD_AT + run_record.SIZE],
                         [], "nothing but the run's record")
        self.assertEqual(self.device.restarts, [])
        boot = self.ctx.state.input(helper.BOOT)
        self.assertEqual((boot["version"], boot["sha256"], boot["plan"], boot["reason"]),
                         ("1.7(unlisted)", esp8266_boot.sector_hash(boot_bin("1.7(unlisted)")), "option-a",
                          "unlisted"))

    def test_why_the_probe_is_not_run(self):
        param = esp8266_boot.normal(bytes([0, 0x87]) + bytes(6), user2=True)
        self.assertIsNone(helper.not_probed(boot_bin(), param))
        self.assertEqual(helper.not_probed(boot_bin("1.6"), param), "unlisted")
        self.assertEqual(helper.not_probed(b"\xff" * SECTOR, param), "unlisted")
        self.assertEqual(helper.not_probed(boot_bin(), bytes([4, 0x86]) + bytes(6)), "parameter")
        self.assertEqual(helper.not_probed(boot_bin(size_map=4), param), "layout")
        self.assertEqual(set(helper.REASONS), {"probed", "fell-back", "unlisted", "parameter", "layout"})


class PlanMakerTests(unittest.TestCase):
    """The plans a move of the installer makes, each by a function of its own
    from plain data, as the move made them before."""
    TABLE = "ab" * 32

    def test_a_link_plan_writes_the_link_and_its_wifi_sector(self):
        link = images.Link("user1.bin", 0x1000, link_image(1))
        wifi = (RECORD_AT + run_record.SIZE, helper_protocol.wifi_sector("home-wifi", "made-up-password"))
        self.assertEqual(helper.link_plan("user1", link, 0x51000, wifi, self.TABLE, LAYOUT),
                         plans.esp8266_link("user1", "the installer's user1 link", link.data, 0x1000, 0x51000,
                                            self.TABLE, installable=images.installable, wifi=wifi,
                                            flash_size=LAYOUT.size))

    def test_a_link_start_plan_makes_the_parameter_naming_the_link_live(self):
        now = bytes(Esp8266StandIn().flash[LAYOUT.params[0]:LAYOUT.params[0] + 3 * SECTOR])
        param = esp8266_boot.normal(helper.live_copy(now), user2=False)
        self.assertEqual(helper.link_start_plan("user1", now, param, self.TABLE, LAYOUT),
                         plans.esp8266_selecting("user1_start", "the boot parameter naming the installer's user1 link",
                                                 LAYOUT.params[0], now, param, self.TABLE, flash_size=LAYOUT.size))


def settings_with(byte: bytes, field: str) -> bytes:
    """The stand-in's flash, the setting `field` starting with `byte`, as
    another firmware could have left it."""
    flash = bytearray(Esp8266StandIn().flash)
    whole = json.dumps(SETTINGS, separators=(",", ":")).encode()
    body = whole.replace(f'"{field}":"'.encode(), f'"{field}":"'.encode() + byte)
    assert body != whole, field
    body = aes.cbc_encrypt(KEY, esp8266_stores.IV, body)
    sector = esp8266_stores.HEADER.pack(1, esp8266_stores.crc16_kermit(body), len(body)) + body + b"\0"
    for at in esp8266_stores.SETTINGS:
        flash[at:at + SECTOR] = sector.ljust(SECTOR, b"\xff")
    return bytes(flash)


def earlier(first_live: bool = True) -> bytes:
    """The stand-in's flash as a Sonoff firmware up to 3.0.1 keeps it: the
    earlier record (EARLIER) in one copy, the other erased, and no stores."""
    flash = bytearray(Esp8266StandIn().flash)
    for at in (*esp8266_stores.SECTORS, esp8266_record.FLAG):
        flash[at:at + SECTOR] = b"\xff" * SECTOR
    at = esp8266_record.COPIES[0 if first_live else 1]
    flash[at:at + SECTOR] = esp8266_record.written(EARLIER)
    flash[esp8266_record.FLAG] = 0 if first_live else 0xFF
    return bytes(flash)


class EarlierRecordTests(Esp8266HelperTestCase):
    """Sonoff's earlier record read through the installer: the identity to keep, and the Wi-Fi."""

    def test_the_identity_and_the_wifi_are_read_from_whichever_copy_is_live(self):
        for first_live in (True, False):
            with self.subTest(first_live=first_live):
                self.device.flash[:] = earlier(first_live)
                installer = helper.reach(self.ctx)
                found, where = helper.identity_for_helper(self.ctx, installer)
                self.assertEqual((found.deviceid, where), (EARLIER["deviceid"], "its own stores"))
                self.assertEqual(helper.joined_wifi(self.ctx, installer, installer.info()),
                                 (EARLIER["staSsid"], EARLIER["staPwd"]))

    def test_its_wifi_is_read_from_a_backup_too_and_a_byte_not_utf8_spoils_its_own_text_alone(self):
        self.assertEqual(helper.stock_wifi(earlier()), (EARLIER["staSsid"], EARLIER["staPwd"]))
        flash = bytearray(earlier())
        flash[esp8266_record.COPIES[0] + 32] = 0xE9
        name, password = helper.stock_wifi(bytes(flash))
        self.assertEqual((name, helper.is_text(password)), (EARLIER["staSsid"], False))


class JoinedWifiTests(Esp8266HelperTestCase):
    """The Wi-Fi the installer is on, for its next link and the firmware to
    come: read where it can be, else asked for."""
    TYPED = ("typed-wifi", "typed-password")

    def setUp(self):
        super().setUp()
        self.ctx.wifi = mock.Mock(return_value=self.TYPED)

    def joined(self, flash=None):
        if flash is not None:
            self.device.flash[:] = flash
        installer = helper.reach(self.ctx)
        return helper.joined_wifi(self.ctx, installer, installer.info())

    def test_it_is_read_where_another_setting_is_not_utf8(self):
        self.assertEqual(self.joined(settings_with(b"\xe9", "sapSsid")), (SETTINGS["staSsid"], SETTINGS["staPwd"]))
        self.ctx.wifi.assert_not_called()

    def test_it_is_asked_for_saying_why_where_it_cannot_be_read_or_written(self):
        erased = bytearray(Esp8266StandIn().flash)
        for at in esp8266_stores.SETTINGS:
            erased[at:at + SECTOR] = b"\xff" * SECTOR
        for flash, why in ((bytes(erased), helper.WIFI_NOT_READ),
                           (settings_with(b"\xe9", "staSsid"), helper.WIFI_NAME_NOT_TEXT),
                           (settings_with(b"\xe9", "staPwd"), helper.WIFI_PASSWORD_NOT_TEXT)):
            with self.subTest(why[0]):
                self.assertEqual(self.joined(flash), self.TYPED)
                self.ctx.wifi.assert_called_once_with(why=why)
                self.ctx.wifi.reset_mock()

    def test_it_is_asked_for_with_wifi_whatever_can_be_read(self):
        self.ctx.args.wifi = True
        self.assertEqual(self.joined(), self.TYPED)
        self.ctx.wifi.assert_called_once()
        # Typed once a run.
        self.ctx.held_wifi = lambda: self.TYPED
        self.assertEqual(self.joined(), self.TYPED)
        self.ctx.wifi.assert_called_once()


class WifiTests(unittest.TestCase):
    def test_a_wifi_sector_is_read_back_as_the_network_it_holds(self):
        sector = helper_protocol.wifi_sector("home-wifi", "made-up-password")
        self.assertEqual(helper.from_wifi_sector(sector), ("home-wifi", "made-up-password"))
        self.assertIsNone(helper.from_wifi_sector(b"\xff" * SECTOR))
        self.assertIsNone(helper.from_wifi_sector(sector[:-1] + b"\0"))

    def test_sonoffs_network_is_read_from_its_settings_with_its_apps_key(self):
        flash = bytearray(Esp8266StandIn().flash)
        self.assertEqual(helper.stock_wifi(bytes(flash)), (SETTINGS["staSsid"], SETTINGS["staPwd"]))
        flash[0x1000:0x2000] = b"\xff" * SECTOR
        self.assertIsNone(helper.stock_wifi(bytes(flash)))

    def test_a_byte_that_is_not_utf8_spoils_only_the_setting_it_is_in(self):
        self.assertEqual(helper.stock_wifi(settings_with(b"\xe9", "sapSsid")),
                         (SETTINGS["staSsid"], SETTINGS["staPwd"]))
        name, password = helper.stock_wifi(settings_with(b"\xe9", "staPwd"))
        self.assertEqual((name, helper.is_text(name), helper.is_text(password)), (SETTINGS["staSsid"], True, False))

    def test_the_wifi_sector_follows_the_runs_record(self):
        self.assertEqual(helper.wifi_sector_at({"run record": "0xf5000"}), 0xF5000 + run_record.SIZE)
        with self.assertRaisesRegex(errors.Abort, "how its memory is laid out"):
            helper.wifi_sector_at({})


if __name__ == "__main__":
    unittest.main()
