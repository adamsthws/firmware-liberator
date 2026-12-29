"""Sonoff's settings met by every run, whichever step the run before was stopped
in: each family's steps after its backup carried out on its stand-in, stopped at
each write - before it, and part way through its first sector - with the device
left up or its power cut, then taken up by each run there can be (RUNS). None may
go by older settings than the device has, or had as they were written over, nor
say that it did. TABLE is where each has them from. The same of a move, whose device
had what the firmware it leaves had, and of an earlier release's installer replaced:
there a run may not know, but then says so. A made-up device throughout: no firmware
is here."""

import dataclasses
import shutil
import unittest
from types import SimpleNamespace
from unittest import mock

from tests.autoflash.routes.esp8266.test_esphome import EsphomeTestCase
from tests.autoflash.routes.esp8266.test_helper import LAYOUT as ESP8266, STOCK, boot_bin
from tests.autoflash.routes.espressif.test_helper import WRITE_RECORD, HelperTestCase
from tests.autoflash.routes.espressif.test_sonoff_firmware import app_image
from tests.autoflash.test_helper_protocol import StandIn, serve
from tests.autoflash.test_plans import tasmota_table
from tests.autoflash.test_sonoff_kept import MOTOR, esp8266_flash, flash_of, goes_off, nvs_flash
from tools.autoflash import helper_protocol, hostsys, kinds, motor, output, plans, records, run_record, setup_network, sonoff_kept
from tools.autoflash.routes.esp8266 import esphome as esp8266_esphome, helper as esp8266, tasmota as esp8266_tasmota
from tools.autoflash.routes.espressif import helper as espressif, images, installer, onward
from tools.autoflash.sonoff_kept import DEVICE, RECORD
from tools.autoflash.state import RunState
from tools.espressif import chips, esp8266_boot, esp8266_settings, flashmap, layouts, nvs_image

DRIVES = motor.drives   # stood in for by the family's own tests
OLD_RELAYS = {"deviceMode": 1, "pulse0State": False, "pulse0Time": 1000}
# The runs that can take a device up: the one that was stopped; a new one (--new) on its computer, which has its
# backup from before, of other settings; and on another computer, a new one with no backup or with such an old one,
# and the one stopped, carried on by the device's record.
RUNS = SAME, NEW, NONE, OLD, CARRIED = "the same", "new here", "elsewhere, no backup", "elsewhere, old backup", "carried on"


NO_RECORD, REFUSED = "no record", "refused"
SAID, NOT_KNOWN, WRONG = "by the record, and said", "not known, and said", "wrong"   # the last none may be
CELLS = {DEVICE: "d", RECORD: "r", NO_RECORD: "-", REFUSED: "x", SAID: "R", NOT_KNOWN: "?", WRONG: "!"}
STARTS = ESPHOME, TASMOTA, NOTHING = "ESPHome", "Tasmota", "nothing"
WRITTEN = "all of it written"   # and the installer's restart never sent


class Stopped(BaseException):
    """The computer gone, at a write."""


class Cuts:
    """What each family's test has: `device`, its stand-in; `ctx`; and of its own: `truth`, whether the run goes by
    the settings as the device has or had them; `change`, them changed in Sonoff's firmware; `power_cut`; `steps`,
    each and what carries it out, those `only` tried."""

    def writes(self, step, at=None, torn=False):
        """`step` carried out, stopped at its write `at` where given, `torn` once its first sector is half erased: what
        each write was, by the event of the plan's step it is in, or the run's record."""
        made, real, phase = [], helper_protocol.Helper._request, [""]

        def request(helper, path, data=None, *args, **kwargs):
            kind, _, query = path.partition("?")
            if kind in ("/write", "/erase"):
                where = int(query.partition("at=")[2].partition("&")[0], 0)
                if at == len(made):
                    if torn:
                        self.half_erased(where)
                    raise Stopped
                made.append("the record" if where in self.record_places() else phase[0])
            return real(helper, path, data, *args, **kwargs)

        def event(_name, **fields):
            phase[0] = fields.get("phase", phase[0])
        output.event.side_effect = event
        with mock.patch.object(helper_protocol.Helper, "_request", request), \
                mock.patch.object(helper_protocol.Helper, "restart", side_effect=Stopped):
            try:
                step()
            except Stopped:
                pass
        self.ended = phase[0]
        return made

    def half_erased(self, where):
        self.device.flash[where:where + 0x800] = b"\xff" * 0x800

    def record_places(self):
        at = helper_protocol.record_place(helper_protocol.parse_info(self.device.info()))
        return at, at + run_record.SECTOR

    def snapshot(self):
        kept = {name: value.copy() if isinstance(value, (bytearray, set)) else value for name, value in vars(self.device).items()}
        folder = self.tmp / "as-left"
        shutil.rmtree(folder, ignore_errors=True)
        shutil.copytree(self.devices, folder)
        return kept, folder, self.ctx.state.path.read_bytes(), (self.settings, self.boot)

    def restore(self, kept):
        attributes, folder, state, (self.settings, self.boot) = kept
        for name, value in attributes.items():
            setattr(self.device, name, value.copy() if isinstance(value, (bytearray, set)) else value)
        shutil.rmtree(self.devices)
        shutil.copytree(folder, self.devices)
        self.ctx.state.path.write_bytes(state)
        self.ctx.state = RunState(self.ctx.state.path)

    def met_by(self, run, step):
        """Where `run` has the settings from, as the step's own first lines leave it; the settings held to the truth."""
        kept, mine = self.snapshot(), self.ctx.state
        if run in (NONE, OLD, CARRIED):
            shutil.rmtree(self.devices)
            self.devices.mkdir()
        if run == OLD:
            self.backed_up()
        if run != SAME:
            (self.tmp / "another").exists() and shutil.rmtree(self.tmp / "another")
            self.ctx.state = RunState.open(self.tmp / "another")
            for key, value in {"device_kind": self.kind.key, "device_mac": mine.input("device_mac"), "source": "installer",
                               "firmware": self.firmware[step]}.items():
                self.ctx.state.set_input(key, value)
            if run == CARRIED:
                record = self.family.record_of(self.host)
                if record is None:   # stopped before it was first written, or erased since with the installer
                    self.ctx.state = mine
                    self.restore(kept)
                    return NO_RECORD
                run_record.take(self.ctx, record, "installer")
            self.record_first()   # as the backup step or the installer's check does, before it knows the settings
            self.family.hold_settings(self.ctx)
        self.family.before_writing_over(self.ctx, self.reached())
        found = WRONG
        with self.subTest(run=run):
            motor.note_doubt(self.ctx)
            found = self.judged(motor.left_to_say(self.ctx) + sonoff_kept.left_to_say(self.ctx))
        self.ctx.state = mine
        self.restore(kept)
        return found

    def reached(self):
        return helper_protocol.Helper(self.host)

    def judged(self, said):
        """Where the run has them from, held to the truth, `said` what its end says of them."""
        self.assertTrue(self.truth(), "goes by other settings than the device has")
        self.assertEqual(said, [], "nothing older gone by")
        return sonoff_kept.source(self.ctx)

    def asked(self, step):
        """All a run asks the device, and what it is held to: alike, each run does alike."""
        record, _ = self.record_places()
        spans = [*sonoff_kept.spans(self.kind), (record, run_record.SIZE), *((at, plans.SECTOR) for at in self.apps)]
        return (step, self.device.info(), repr(self.settings), *(bytes(self.device.flash[at:at + size]) for at, size in spans))

    def table(self):
        """Each write of each step, and where each of RUNS has the settings from (d the device, r its record, - no
        record of the run there to carry it on by), the run stopped before that write and in it, the device left up and
        its power cut; or what the device starts, where that is not the installer. Of a write in many parts, the
        first's and the last's, `/` between them where they differ."""
        rows, met = {}, {}
        first, *_ = self.steps
        for step, carried_out in self.steps.items():
            if step not in self.only and step != first:
                continue
            before = self.snapshot()   # each step but the first as the first left the device
            self.ctx.state.set_input("firmware", self.firmware[step])
            names = self.writes(carried_out)
            if step not in self.only:
                continue
            self.restore(before)
            for at, name in enumerate([*names, WRITTEN]):
                if 0 < at < len(names) - 1 and names[at - 1] == name == names[at + 1]:
                    continue
                for torn in (False, True) if name != WRITTEN else (False,):
                    for power in (False, True):
                        self.ctx.state.set_input("firmware", self.firmware[step])
                        self.writes(carried_out, at, torn)
                        starts = self.power_cut() if power else None
                        with self.subTest(step=step, write=name, torn=torn, power_cut=power):
                            asked = self.asked(step)
                            found = starts or met.get(asked) or "".join(CELLS[self.met_by(run, step)] for run in RUNS)
                            met[asked] = found if not starts else met.get(asked)
                            cell = rows.setdefault((step, name), [[] for _ in range(4)])[2 * torn + power]
                            if found not in cell:
                                cell.append(found)
                        self.restore(before)
            if step == first:
                self.writes(carried_out)
        return "".join(f"{step} {name:28}{'  '.join(f'{chr(47).join(cell):12}' for cell in cells).rstrip()}\n"
                       for (step, name), cells in rows.items())

    def assertNoneOlder(self, table):
        """For a device whose table is another's but for which write is which: every run by the device or its record."""
        cells = {cell for line in table.splitlines() for part in line[31:].split() for cell in part.split("/")}
        self.assertLessEqual(cells, {"ddddd", "dddd-", "drrrr", "drrr-", *STARTS})


class EspressifCuts(Cuts, HelperTestCase):
    """The Dual R3 in motor mode, its backup from before in relay mode."""
    kind, family, sonoffs = kinds.SONOFF_DUALR3, espressif, 0
    only = ("D5", "S1", "I1")
    firmware = {"D5": "tasmota", "S1": "tasmota", "I1": "esphome"}

    def setUp(self):
        super().setUp()
        self.devices = self.tmp / "devices"
        self.devices.mkdir()
        self.layout = layouts.of(self.kind.layout)
        self.device = StandIn(self.layout)
        server, self.host = serve(self.device)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.boot, info = 1, self.device.info
        self.device.info = lambda: info().replace("boot id: 0a1b2c3d4e5f6071", f"boot id: {self.boot:016x}").replace(
            "chip: esp32c3", f"chip: {self.kind.chip}")
        self.device.bootloader_at = chips.of(self.kind.chip).bootloader_at
        at, self.published = self.device.bootloader_at, images.published_bootloader(chips.of(self.kind.chip))[:plans.SECTOR]
        self.device.flash[at:at + plans.SECTOR] = self.STARTED_BY
        self.app = app_image("esp32_fw")
        self.esphome = app_image("esphome")
        self.device.running, self.device.selected = 1 - self.sonoffs, self.sonoffs
        self.device.others = {self.sonoffs}
        own = self.layout.ota[self.device.running]
        self.device.own = (own, own + 0x90000)
        self.slot(self.sonoffs, self.app)
        self.change(self.FIRST)
        safeboot = bytes([0xE9]) + b"\x5a" * (self.layout.ota[0] - plans.TASMOTA_SAFEBOOT + 2 * plans.SECTOR)
        bundle = {"safeboot": safeboot, "target_table": tasmota_table()}
        for patch in (mock.patch.object(motor, "drives", DRIVES), mock.patch.object(espressif, "write_record", WRITE_RECORD),
                      mock.patch.object(espressif, "load_manifest", return_value={}),
                      mock.patch.object(espressif, "artifact_bytes", side_effect=lambda _path, _manifest, name: bundle[name]),
                      mock.patch.object(espressif, "on_tasmota_safeboot", return_value=False),
                      mock.patch.object(espressif.time, "sleep"), mock.patch.object(sonoff_kept.time, "sleep"),
                      mock.patch.object(chips.Chip, "bridge_app", return_value=b"\xe9 the helper"),
                      mock.patch.object(setup_network, "upload_to_bridge", side_effect=self.uploaded),
                      mock.patch.object(images, "esphome_image", return_value=self.esphome)):
            patch.start()
            self.addCleanup(patch.stop)
        self.ctx.manifest_path = self.ctx.firmware_given = None
        self.ctx.args = SimpleNamespace(no_backup=False, wifi=False, new=False)
        self.ctx.state.set_input("device_kind", self.kind.key)
        self.backed_up()
        self.apps = self.layout.ota
        self.steps = {"D5": lambda: espressif.step_bootloader(self.ctx), "S1": lambda: self.at("S1", espressif.step_tasmota_layout),
                      "I1": lambda: self.at("I1", espressif.step_esphome_install)}

    def at(self, name, step):
        self.ctx.running_step = name
        return step(self.ctx)

    STARTED_BY = b"Sonoff's".ljust(plans.SECTOR, b"\0")

    def started_by(self):
        """The first sector of its bootloader."""
        return bytes(self.device.flash[self.device.bootloader_at:self.device.bootloader_at + plans.SECTOR])

    def slot(self, number, app):
        at = self.layout.ota[number]
        self.device.flash[at:at + len(app)] = app

    def uploaded(self, app, host, progress):
        """The installer sent to its other slot, over Sonoff's app, and started there."""
        self.slot(1 - self.device.running, app.ljust(len(self.app), b"\0"))
        self.device.running = 1 - self.device.running
        self.device.others, self.device.selected = set(), 1 - self.device.running
        own = self.layout.ota[self.device.running]
        self.device.own = (own, own + 0x90000)
        self.boot += 1

    def backed_up(self):
        folder = records.backup_dir(self.ctx.state.input("device_mac"))
        folder.mkdir(parents=True)
        (folder / "flash.bin").write_bytes(nvs_flash(OLD_RELAYS))
        (folder / "efuse.bin").write_bytes(b"")

    def flash_with(self, settings):
        return nvs_flash(settings)

    def change(self, settings):
        self.settings, flash = settings, self.flash_with(settings)
        partition = flashmap.nvs(flash)
        data = flash[partition.offset:partition.offset + partition.size].ljust(self.layout.nvs_size, b"\xff")
        self.device.flash[self.layout.nvs:self.layout.nvs + self.layout.nvs_size] = data[:self.layout.nvs_size]

    FIRST, CHANGED = MOTOR, {**MOTOR, "calibrate_time": 27000, "motorSwMode": 1}

    def truth(self):
        return motor.drives(self.ctx) and motor.motor_setup(self.ctx) == motor.sonoff_setup(self.settings).over(motor.DEFAULT)

    def record_first(self):
        espressif.write_record(self.ctx, helper_protocol.Helper(self.host))

    def half_erased(self, where):
        super().half_erased(where)
        for slot, start in enumerate(self.layout.ota):
            if where == start:
                self.device.others.discard(slot)

    def verifies(self, slot):
        at = self.layout.ota[slot]
        return next((name for name, app in (("sonoff", self.app), ("esphome", self.esphome))
                     if bytes(self.device.flash[at:at + len(app)]) == app), None)

    def power_cut(self):
        """The device started again as its bootloader and the installer do (platform_espidf.c's app_main): Sonoff's
        firmware where that is the next start - its settings changed there, and the installer sent once more, which
        erases its slot whole - else the installer, which takes the other slot's app for its fallback where it
        verifies. What starts where that is neither."""
        self.boot += 1
        if self.started_by() != self.STARTED_BY and self.started_by() != self.published:
            return NOTHING   # the one moment no order of writes makes safe
        if self.device.table() != self.layout.table_sha256:
            return TASMOTA if self.device.table() == plans.TASMOTA_TABLE_SHA256 else NOTHING
        peer = 1 - self.device.running
        if self.device.selected == peer and self.verifies(peer) == "sonoff":
            self.change(self.CHANGED)
            at = self.layout.ota[self.device.running]
            self.device.flash[at:at + self.layout.slot_size] = b"\xff" * self.layout.slot_size
        elif self.device.selected == peer and self.verifies(peer):
            return ESPHOME
        self.device.others = {peer} if self.verifies(peer) else set()
        self.device.selected = peer if self.verifies(peer) else self.device.running
        return None

    def test_each_run_goes_by_the_settings_the_device_has_or_had(self):
        self.assertEqual(self.table(), TABLE["espressif"])


class EspressifCutsInSonoffsOtherSlot(EspressifCuts):
    """The same, the installer in ota_0, which S1 moves to ota_1 first, over Sonoff's firmware there."""
    sonoffs, only = 1, ("S1",)

    def test_each_run_goes_by_the_settings_the_device_has_or_had(self):
        self.assertNoneOlder(self.table())


class Basicr4Cuts(EspressifCutsInSonoffsOtherSlot):
    """The BASICR4, whose table D5 copies, and whose settings S1's safeboot goes over; inching carried."""
    kind, sonoffs, only = kinds.SONOFF_BASICR4, 0, ("D5", "S1")
    FIRST, CHANGED = 5000, 7000   # its relay goes off after so long (ms)

    def flash_with(self, settings):
        return flash_of(self.kind, settings)

    def backed_up(self):
        super().backed_up()
        (records.backup_dir(self.ctx.state.input("device_mac")) / "flash.bin").write_bytes(flash_of(self.kind, 3000))

    def truth(self):
        return goes_off(self.kind, sonoff_kept.found(self.ctx)) == {1: self.settings}


class MayNotKnow:
    """A device whose first computer alone may know what it has: what no other run is told, it says so of."""

    def judged(self, said):
        doubt = self.ctx.state.input(motor.DOUBT)
        if not said:
            self.assertTrue(self.truth(), "goes by other settings than the device had, and says nothing")
            return self.told_by()
        self.assertIsNotNone(doubt, "it does not say so of its motor")
        if doubt[1] == RECORD:
            self.assertTrue(self.truth(), "the device's record has other settings than it had")
            return SAID
        return NOT_KNOWN

    def told_by(self):
        return sonoff_kept.source(self.ctx)

    def record_first(self):
        installer.keep_record(self.ctx, self.host)


class EarlierInstallerCuts(MayNotKnow, EspressifCuts):
    """An earlier release's installer on the device, replaced over Sonoff's app, which is longer than this one: what is
    past it is still where the record goes."""
    only = firmware = {"C3": "tasmota", "S1": "tasmota"}

    def setUp(self):
        super().setUp()
        self.slot(1, app_image("autoflash_bridge"))
        self.device.earlier = 1   # the slot it runs from
        beyond = self.layout.ota[0] + 0x90000
        self.device.flash[beyond:beyond + 0x40000] = b"\x5a" * 0x40000
        for patch in (mock.patch.object(helper_protocol.Helper, "writes", lambda _: self.device.running != self.device.earlier),
                      mock.patch.object(espressif.dump_stock_flash, "read_dump",
                                        side_effect=lambda *_: (bytes(self.device.flash), b"", {}))):
            patch.start()
            self.addCleanup(patch.stop)
        bootloader = self.steps["D5"]
        self.steps = {"C3": lambda: (self.at("C3", espressif.reach), self.at("D5", lambda _: bootloader())), "S1": self.steps["S1"]}

    def reached(self):
        return espressif.reach(self.ctx)

    def asked(self, step):
        """And the record in the other slot, which this release's installer has there once it is sent again."""
        at = self.layout.ota[0] + 0x90000 + espressif.RECORD_PAST_IMAGE
        return *super().asked(step), self.device.earlier, bytes(self.device.flash[at:at + run_record.SIZE])

    def met_by(self, run, step):
        if self.device.running == self.device.earlier and run in (NONE, CARRIED):
            return REFUSED   # EARLIER_INSTALLER: with no backup here to replace it over
        return super().met_by(run, step)

    def verifies(self, slot):
        at = self.layout.ota[slot]
        return super().verifies(slot) or ("installer" if self.device.flash[at:at + 1] == b"\xe9" else None)

    def power_cut(self):
        """Whichever installer runs, it has the other start at the next power cut where that verifies (app_main)."""
        self.boot += 1
        if self.device.table() != self.layout.table_sha256:
            return TASMOTA if self.device.table() == plans.TASMOTA_TABLE_SHA256 else NOTHING
        peer = 1 - self.device.running
        if self.device.selected == peer and self.verifies(peer) == "installer":
            self.device.running, peer = peer, 1 - peer
            own = self.layout.ota[self.device.running]
            self.device.own = (own, own + 0x90000)
        self.device.selected = peer if self.verifies(peer) else self.device.running
        return None

    def uploaded(self, app, host, progress):
        """As an upload takes it: erased as far as what is sent, and no further."""
        super().uploaded(app, host, progress)
        if self.device.running == self.device.earlier:
            self.device.earlier = None   # this release's own, moved over it
        self.device.selected = 1 - self.device.running   # which it takes for no fallback: an installer too

    def test_each_run_goes_by_the_settings_the_device_has_or_had(self):
        self.assertEqual(self.table(), TABLE["an earlier installer"])


class MoveCuts(MayNotKnow, EspressifCuts):
    """A Dual R3 moved on from ESPHome, which an earlier run put there from Sonoff's firmware: that run's record outlasts
    the helper's upload in its second place, as on an ESP32, with what Sonoff's firmware had then. ESPHome has a motor's
    setup of its own since."""
    only = firmware = {"X3": "tasmota", "S1": "tasmota"}
    source, came_from = "esphome", "esphome"
    HAD = motor.Setup(41.0, 42.0, True, motor.ONE_BUTTON, False)   # None: two relays; NO_ANSWER: it does not say
    NO_ANSWER = "no answer"

    def setUp(self):
        super().setUp()
        bootloader, at = images.published_bootloader(chips.of(self.kind.chip)), self.device.bootloader_at
        self.device.flash[at:at + len(bootloader)] = bootloader
        self.left()
        self.ctx.state.set_input("source", self.source)
        self.note()
        first = next(iter(self.firmware))
        self.steps = {first: lambda: onward.first_answer(self.ctx, helper_protocol.Helper(self.host), self.source != "esphome"),
                      **{step: self.steps[step] for step in list(self.firmware)[1:]}}

    def note(self):
        had = None if self.HAD == self.NO_ANSWER else self.HAD is not None
        with mock.patch.object(motor, "running_motor", return_value=had), \
                mock.patch.object(motor, "running_setup", return_value=self.HAD), \
                mock.patch.object(motor.tasmota_rules, "read", return_value={}):
            motor.note_running(self.ctx, self.source)

    def left(self):
        """The device as the helper sent to ESPHome finds it."""
        self.slot(0, self.esphome)
        self.started(nvs_flash(MOTOR, nvs_image.Item(espressif.ESPHOME_NAMESPACE, "a", "blob", b"\1")))
        old = run_record.Record(
            kind=self.kind.key, firmware="esphome", chip=self.kind.chip, flash_size=len(self.device.flash), run="earlier",
            begun="2026-12-01", mac_sha256=run_record.mac_sha256(self.ctx.state.input("device_mac")),
            table_sha256=self.layout.table_sha256, sonoff_whole=False, status=run_record.COMPLETE, options={
                "motor": dataclasses.asdict(motor.sonoff_setup(MOTOR).over(motor.DEFAULT)),
                run_record.SONOFFS: sonoff_kept.to_json(sonoff_kept.of_flash(self.kind, nvs_flash(MOTOR)))})
        _, second = self.record_places()
        self.device.flash[second:second + run_record.SECTOR] = run_record.encode(old, 4)

    def started(self, flash):
        partition = flashmap.nvs(flash)
        data = flash[partition.offset:partition.offset + partition.size].ljust(self.layout.nvs_size, b"\xff")
        self.device.flash[self.layout.nvs:self.layout.nvs + self.layout.nvs_size] = data[:self.layout.nvs_size]

    def truth(self):
        self.assertNotEqual(self.HAD, self.NO_ANSWER, "nothing told it, and it says nothing")
        return motor.motor_setup(self.ctx) == self.HAD if self.HAD else not motor.drives(self.ctx)

    def told_by(self):
        self.assertIsNone(sonoff_kept.source(self.ctx), "a move goes by none of Sonoff's settings")
        return RECORD if run_record.carried(self.ctx) else DEVICE

    def test_each_run_goes_by_the_settings_the_device_has_or_had(self):
        self.assertEqual(self.table(), TABLE[f"a move from {self.source}"])


class MoveOfRelaysCuts(MoveCuts):
    """The same, ESPHome on it as two relays."""
    HAD = None

    def test_each_run_goes_by_the_settings_the_device_has_or_had(self):
        # Its record says that it was told, to the run it is; a new one, with no motor there to take, says it does not know.
        self.assertEqual(self.table(), TABLE["a move from esphome"].replace("R", "?"))


class MoveNotToldCuts(MoveCuts):
    """The same, ESPHome not answering what it is: no run knows, and each says so."""
    HAD = MoveCuts.NO_ANSWER

    def test_each_run_goes_by_the_settings_the_device_has_or_had(self):
        cells = {cell for line in self.table().splitlines() for part in line[31:].split() for cell in part.split("/")}
        self.assertLessEqual(cells, {"?????", "????-", *STARTS})


class MoveFromTasmotaCuts(MoveCuts):
    """A Dual R3 moved on from Tasmota, the helper in its app0 on its table: a power cut starts the helper again."""
    only = firmware = {"L2": "esphome", "I1": "esphome"}
    source = "tasmota"

    def left(self):
        self.device.on_tasmotas_table(tasmota_table())
        self.device.flash[layouts.TASMOTA_SAFEBOOT:layouts.TASMOTA_SAFEBOOT + 1] = b"\xe9"
        self.apps = (layouts.TASMOTA_SAFEBOOT, self.layout.ota[1])

    def power_cut(self):
        self.boot += 1
        if self.device.table() == self.layout.table_sha256:
            return ESPHOME
        return None if self.device.table() == plans.TASMOTA_TABLE_SHA256 else NOTHING


class MoveFromTasmotasSafebootCuts(MoveFromTasmotaCuts):
    """The same, found on Tasmota's safeboot, which cannot say what it is: no run knows, and each says so."""
    source, HAD = "safeboot", MoveCuts.NO_ANSWER

    def test_each_run_goes_by_the_settings_the_device_has_or_had(self):
        cells = {cell for line in self.table().splitlines() for part in line[31:].split() for cell in part.split("/")}
        self.assertLessEqual(cells, {"?????", "????-", *STARTS})


class Esp8266Cuts(Cuts, EsphomeTestCase):
    """The 4CH R3 with interlock on, its backup from before with it off."""
    kind, family, boot = kinds.SONOFF_4CHR3, esp8266, 0
    firmware = {"L1": "tasmota", "W1": "tasmota", "I1": "esphome"}
    only = ("L1", "W1", "I1")
    in_user1 = False   # where Sonoff's updater put the installer

    def setUp(self):
        with mock.patch.object(esp8266, "step_backup"):   # its own is taken here
            super().setUp()
        self.devices = self.tmp / "devices"
        shutil.rmtree(self.devices, ignore_errors=True)
        self.devices.mkdir()
        self.ctx.state.set_input("device_kind", self.kind.key)
        self.ctx.state.set_input("device_mac", "12:34:56:ab:cd:ef")
        self.ctx.state.set_input("backup_outcome", "existing")
        self.ctx.firmware_given = None
        self.ctx.args = SimpleNamespace(no_backup=False, wifi=False, new=False)
        self.device.tells_fallback = True
        self.device.eboot = lambda: bytes(self.device.flash[:plans.SECTOR]) != boot_bin()
        if self.in_user1:
            self.device.flash[ESP8266.user2:ESP8266.user2 + len(STOCK)] = STOCK
            self.device.flash[0x1000:0x1000 + len(STOCK)] = b"\xea\x04".ljust(len(STOCK), b"\0")
            self.device.running = 0x1000
            self.selects(ESP8266.user2)
        self.change(1)
        self.backed_up()
        for patch in (mock.patch.object(hostsys, "mac_of", return_value="12:34:56:ab:cd:ef"),
                      mock.patch.object(sonoff_kept.time, "sleep")):
            patch.start()
            self.addCleanup(patch.stop)
        self.apps = (0x1000, ESP8266.user2)
        self.steps = {"L1": lambda: esp8266.step_link(self.ctx), "W1": lambda: esp8266_tasmota.step_write(self.ctx),
                      "I1": lambda: esp8266_esphome.step_write(self.ctx)}

    def backed_up(self):
        folder = records.backup_dir("12:34:56:ab:cd:ef")
        folder.mkdir(parents=True)
        whole = bytearray(self.device.flash)
        whole[esp8266_settings.SECTORS[0]:esp8266_settings.END] = esp8266_flash(self.kind)[esp8266_settings.SECTORS[0]:]
        (folder / "flash.bin").write_bytes(whole)
        (folder / records.ESP8266_MANIFEST).write_bytes(b"{}")

    def change(self, lock):
        self.settings, start = lock, esp8266_settings.SECTORS[0]
        self.device.flash[start:esp8266_settings.END] = esp8266_flash(self.kind, lock=lock)[start:]

    def truth(self):
        found = sonoff_kept.found(self.ctx).relays
        return found is not None and esp8266_settings.settings(found, esp8266_settings.FOUR_CHANNELS).interlock is bool(self.settings)

    def record_first(self):
        esp8266.keep_record(self.ctx, helper_protocol.Helper(self.host))

    def selects(self, start):
        """The boot parameter naming a user slot, as the installer writes it as it starts (layout_startup)."""
        live = self.device.live()
        self.device.flash[live:live + plans.SECTOR] = esp8266_boot.normal(
            bytes(self.device.flash[live:live + plans.SECTOR]), user2=start == ESP8266.user2)

    def power_cut(self):
        """The device started again as boot.bin and the installer do: Sonoff's firmware where that is the next start -
        its settings changed there, and the installer sent once more, the record left as it was - else the installer,
        which selects Sonoff's again where that is whole in the other slot. What starts where eboot does."""
        if self.device.eboot():
            return NOTHING if self.device.flash[:1] == b"\xff" else self.firmware_written()
        live = self.device.live()
        start = esp8266_boot.chosen(bytes(self.device.flash[live:live + 8]), ESP8266).start
        if bytes(self.device.flash[start:start + len(STOCK)]) == STOCK:
            self.change(1 - self.settings)
            return None
        self.device.running = start
        self.device.start_again()
        for slot in (0x1000, ESP8266.user2):
            if slot != start and start != self.device.links["high.bin"] \
                    and bytes(self.device.flash[slot:slot + len(STOCK)]) == STOCK:
                self.selects(slot)
        return None

    def firmware_written(self):
        return ESPHOME if self.ctx.state.input("firmware") == "esphome" else TASMOTA

    def test_each_run_goes_by_the_settings_the_device_has_or_had(self):
        self.assertEqual(self.table(), TABLE["esp8266"])


class Esp8266CutsInUser1(Esp8266Cuts):
    """The same, the installer in user1, Sonoff's firmware in user2."""
    in_user1, only = True, ("L1",)

    def test_each_run_goes_by_the_settings_the_device_has_or_had(self):
        self.assertNoneOlder(self.table())


# Each line a write: the run stopped before it, the device left up; its power cut; stopped in it, left up; and its power
# cut. In each, RUNS in their order: d, the settings read off the device; r, taken from its record; -, no record of the
# run there to carry it on by, which is then begun anew. The one that was stopped has them from before.
# Of a move, d is what the firmware it left told, and r that by the record of the run carried on. R: a motor's setup by
# the device's record or by what this computer knew, and said to be; ?: not known, and said; x: an earlier release's
# installer runs again, which a computer with no backup does not replace.
TABLE = {"espressif": """\
D5 the record                  dddd-         dddd-         dddd-         dddd-
D5 bootloader-bootloader       ddddd         dddd-         ddddd         nothing
D5 all of it written           ddddd         dddd-
S1 tasmota-identity            ddddd         dddd-         ddddd         dddd-
S1 tasmota-safeboot            drrrr         ddddd/drrrr   drrrr         drrrr
S1 tasmota-settings            drrrr         drrrr         drrrr         drrrr
S1 tasmota-table               drrrr         drrrr         drrr-         nothing
S1 the record                  drrrr         Tasmota       drrrr         Tasmota
S1 all of it written           drrr-         Tasmota
I1 the record                  ddddd/drrrr   dddd-/ESPHome  ddddd/drrrr   dddd-/ESPHome
I1 esphome-identity            ddddd         dddd-         ddddd         dddd-
I1 esphome-erase               drrrr         ddddd         drrrr         drrrr
I1 esphome-esphome             drrrr         drrrr         drrrr         drrrr
I1 esphome-esphome_head        drrrr         drrrr         drrrr         drrrr
I1 esphome-otadata             drrrr         drrrr         drrrr         drrrr
I1 all of it written           drrr-         ESPHome
""", "esp8266": """\
L1 the record                  dddd-         dddd-         dddd-         dddd-
L1 user1-wifi                  ddddd         ddddd         ddddd         ddddd
L1 user1-erase                 ddddd         ddddd         drrrr         drrrr
L1 user1-user1                 drrrr         drrrr         drrrr         drrrr
L1 user1-user1_head            drrrr         drrrr         drrrr         drrrr
L1 user1_start-parameter_flag  drrrr         drrrr         drrrr         drrrr
L1 high-high                   drrrr         drrrr         drrrr         drrrr
L1 high-high_head              drrrr         drrrr         drrrr         drrrr
L1 high_start-parameters       drrrr         drrrr         drrrr         drrrr
L1 high_start-parameter_flag   drrrr         drrrr         drrrr         drrrr
L1 all of it written           drrrr         drrrr
W1 tasmota-erase               drrrr         drrrr         drrrr         drrrr
W1 tasmota-tasmota             drrrr         drrrr         drrrr         drrrr
W1 tasmota-settings            drrrr         drrrr         drrrr         drrrr
W1 tasmota-tasmota_head        drrrr         drrrr         drrrr         drrrr
W1 tasmota-eboot               drrrr         drrrr         drrr-         nothing
W1 the record                  drrr-         Tasmota       drrr-         Tasmota
W1 all of it written           drrr-         Tasmota
I1 the record                  drrrr/drrr-   drrrr/ESPHome  drrrr/drrr-   drrrr/ESPHome
I1 esphome-erase               drrrr         drrrr         drrrr         drrrr
I1 esphome-esphome             drrrr         drrrr         drrrr         drrrr
I1 esphome-settings            drrrr         drrrr         drrrr         drrrr
I1 esphome-esphome_head        drrrr         drrrr         drrrr         drrrr
I1 esphome-eboot               drrrr         drrrr         drrr-         nothing
I1 all of it written           drrr-         ESPHome
""", "an earlier installer": """\
C3 the record                  dR??-         dRx?x         dR??-         dRx?x
C3 bootloader-bootloader       drrrr         drxrx         drrrr         drxrx
C3 all of it written           drrrr         drxrx
S1 run-record                  drrrr         drxrx         drrrr         drxrx
S1 tasmota-identity            drrrr         drrrr         drrrr         drrrr
S1 tasmota-safeboot            drrrr         drrrr         drrrr         drrrr
S1 tasmota-settings            drrrr         drrrr         drrrr         drrrr
S1 tasmota-table               drrrr         drrrr         d???-         nothing
S1 the record                  drrrr         Tasmota       drrrr         Tasmota
S1 all of it written           drrr-         Tasmota
""", "a move from esphome": """\
X3 the record                  d???-         ESPHome       d???-         ESPHome
X3 all of it written           dRRRr         ESPHome
S1 tasmota-identity            dRRRr         ESPHome       dRRRr         ESPHome
S1 tasmota-safeboot            dRRRr         dRRRr         dRRRr         dRRRr
S1 tasmota-settings            dRRRr         dRRRr         dRRRr         dRRRr
S1 tasmota-table               dRRRr         dRRRr         d???-         nothing
S1 the record                  dRRRr         Tasmota       dRRRr         Tasmota
S1 all of it written           dRRR-         Tasmota
""", "a move from tasmota": """\
L2 the record                  d???-         d???-         d???-         d???-
L2 all of it written           dRRRr         dRRRr
I1 the record                  dRRRr/dRRR-   dRRRr/ESPHome  dRRRr/dRRR-   dRRRr/ESPHome
I1 esphome-identity            dRRRr         dRRRr         dRRRr         dRRRr
I1 esphome-esphome             dRRRr         dRRRr         dRRRr         dRRRr
I1 esphome_rest-esphome        dRRRr         dRRRr         dRRRr         dRRRr
I1 esphome_rest-settings       dRRRr         dRRRr         dRRRr         dRRRr
I1 esphome_rest-settings_front dRRRr         dRRRr         dRRRr         dRRRr
I1 esphome_rest-esphome_head   dRRRr         dRRRr         dRRRr         dRRRr
I1 esphome_rest-otadata        dRRRr         dRRRr         dRRRr         dRRRr
I1 esphome_rest-table          dRRRr         dRRRr         d???-         nothing
I1 all of it written           dRRR-         ESPHome
"""}


if __name__ == "__main__":
    unittest.main()
