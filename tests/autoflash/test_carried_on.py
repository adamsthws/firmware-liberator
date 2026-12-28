"""A run carried on is for its own device: where another has that one's address
since, nothing goes to the other - not a request, a password or a firmware -
whichever step the run stopped at, on every family (routes.hold_to_its_device).
Run by the run's own loop (runner.run_steps), each connection the tool opens
noted and refused."""
import contextlib
import itertools
import re
import shutil
import socket
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tools.autoflash import (context, credentials, detect, failures, firewall, handover, hostsys, join, kinds, output, prompts,
                             records, routes, runner, runs, safety_locks, unlock)
from tools.autoflash.routes import source
from tools.autoflash.routes.beken import onward
from tools.autoflash.routes.esp8266 import sonoff as esp8266_sonoff
from tools.autoflash.routes.espressif import bundle, tasmota
from tools.autoflash.state import RunState

KINDS = {"espressif": kinds.SONOFF_S60, "beken": kinds.SONOFF_S61, "esp8266": kinds.SONOFF_S20}


class CarriedOnCase(unittest.TestCase):
    MAC, OTHER = "12:34:56:ab:cd:ef", "12:34:56:ab:01:02"
    OLD, NEW, HERE = "192.0.2.137", "192.0.2.50", "192.0.2.110"

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.clock, self.network, self.asked, self.told = 50000.0, {}, [], []
        self.runs_, self.own_network = None, None   # what any device here answers as; the network one raises
        self.addCleanup(routes.apply_target, "tasmota", "sonoff")

        def sleep(seconds):
            self.clock += seconds

        def connect(address, *_args, **_named):
            self.asked.append((address[0], getattr(self.ctx, "running_step", None)))
            raise ConnectionRefusedError("refused")

        def ping(host, *_args):
            if not isinstance(host, str):
                raise TypeError(f"no address to ping: {host!r}")   # as ping's command line does
            return host in self.network

        def identify(_ctx, host):
            self.asked.append((host, "identify"))
            return self.runs_ if host in self.network else None
        here = mock.patch.object
        for patch in (here(records, "CAPTURES", self.root), here(records, "DEVICES", self.root / "devices"),
                      here(runs, "CURRENT_POINTER", self.root / "current"),
                      mock.patch.multiple(output._s, after_stage=output._s.after_stage),   # stages begun and ended here
                      here(prompts, "UNATTENDED", True), here(prompts, "answered_unattended"),
                      here(prompts, "find_ssid", side_effect=lambda *_args, **_named: self.own_network),
                      here(output, "say"), here(output, "show"), here(output, "progress"),
                      here(output, "tell", side_effect=self.told.append),
                      here(output, "working", side_effect=lambda *_args, **_named: contextlib.nullcontext()),
                      here(time, "sleep", side_effect=sleep), here(time, "monotonic", side_effect=lambda: self.clock),
                      here(socket, "create_connection", side_effect=connect),
                      here(socket.socket, "connect", side_effect=connect),
                      here(hostsys, "neighbour_table", side_effect=lambda: dict(self.network)),
                      here(hostsys, "ping_ok", side_effect=ping), here(prompts, "ping_ok", side_effect=ping),
                      here(hostsys, "sweep", side_effect=lambda _near: dict(self.network)),
                      here(hostsys, "lan_networks", return_value={self.HERE: 24}),
                      here(hostsys, "local_ip_towards", return_value=self.HERE),
                      here(hostsys, "run_tool", return_value=1),
                      here(firewall, "choose_port", return_value=8088), here(firewall, "ensure_firewall"), here(firewall, "close_firewall_rules"),
                      here(bundle, "bundle_of_this_version"), here(safety_locks, "restore_left_locks"), here(runs, "hold_device"),
                      here(credentials, "get", return_value=None), here(credentials, "web_password", return_value="made-up"),
                      here(unlock, "identify", side_effect=identify),
                      here(detect, "answers_as_tasmota", return_value=False),
                      here(detect, "converted_devices", side_effect=self.found),
                      here(onward, "serve_to_device", side_effect=lambda _ctx, _image, _what, fetch, *_args, **_named:
                           fetch(f"http://{self.HERE}:8088/firmware.rbl")),
                      here(join.DeviceFinder, "these_networks", return_value=[self.HERE])):
            patch.start()
            self.addCleanup(patch.stop)

    def found(self, *_args, **_named):
        """The network searched: each device on it, as what `runs_` says."""
        return [detect.Found(host, self.runs_, mac) for host, mac in self.network.items() if mac and self.runs_]

    def run_of(self, family, source_, firmware, done=(), **inputs):
        shutil.rmtree(self.root / "devices", ignore_errors=True)
        runs_dir = self.root / "devices" / self.MAC.replace(":", "-") / records.RUNS
        earlier = RunState.open(runs_dir / "earlier")   # which says the device's kind, as what one runs part way does not
        earlier.set_input("device_kind", KINDS[family].key)
        state = RunState.open(runs_dir / "run")
        for key, value in {"device_kind": KINDS[family].key, "source": source_, "firmware": firmware,
                           "device_ip": self.OLD, "device_mac": self.MAC, **inputs}.items():
            state.set_input(key, value)
        for step in done:
            state.mark(step, "done")
        return state

    def carry_on(self, state, device_ip=None):
        """The run `state` carried on: its exit code."""
        self.asked.clear()
        self.told.clear()
        given = dict.fromkeys(("device_mac", "firmware", "email", "web_user", "web_password", "esphome_ota_password",
                               "esphome_web_user", "esphome_web_password", "esphome_api_key", "listen_ip"))
        self.ctx = None
        self.ctx = context.Context(SimpleNamespace(run=runs.run_name(state.path.parent), command="run", new=False,
                                                   device_ip=device_ip, manifest=bundle.DEFAULT_MANIFEST,
                                                   dry_run=False, **given))
        self.ctx.consented = True
        self.ctx.remember_wifi("made-up", "made-up-1")
        return runner.run_steps(self.ctx)

    def to(self, host):
        return [asked for asked in self.asked if asked[0] == host]


# What no run says: a stop nobody foresaw, or an option or a value of the tool's own that brings no device back.
NEVER_SAID = r"something unexpected|device_ip|--device-ip|\b(at|from) None\b"


class AnothersAddressTests(CarriedOnCase):
    def setUp(self):
        super().setUp()
        self.wrong = []
        app = self.root / "official.bin"
        app.write_bytes(b"made-up")
        official = mock.patch.object(tasmota, "official_app", return_value=app)
        official.start()
        self.addCleanup(official.stop)
        for name in ("say", "show", "log_only"):   # everything said, but what nobody reads
            patch = mock.patch.object(output, name, side_effect=lambda text="", *_args, **_named: self.wrong.append(text)
                                      if re.search(NEVER_SAID, str(text)) else None)
            patch.start()
            self.addCleanup(patch.stop)

    def stopped_at_every_step(self, family):
        """Each step of each route of `family`, a run stopped before it and one cut off in it: its state as it is
        carried on, and the subtest it is."""
        module = routes.FAMILIES[family]
        for source_, firmware in itertools.product(module.SOURCES, module.FIRMWARES):
            try:
                steps = [name for name, _, _ in routes.steps_for(firmware, source_, module)]
            except ValueError:
                continue   # no such route
            if source_ == firmware:
                continue   # nor this one: A3 refuses it
            for step in steps:
                for status in ("pending", "attempted") if step in module.DESTRUCTIVE_STEPS else ("pending",):
                    state = self.run_of(family, source_, firmware, steps[:steps.index(step)], stock_version="1.0.0")
                    if status == "attempted":
                        state.mark(step, status)
                    yield self.subTest(source=source_, to=firmware, step=step, status=status), state

    def carried_on(self, state):
        """Its exit code, None where it stopped to ask; nothing asked of no address, nor said of one."""
        self.wrong.clear()
        code = None
        with contextlib.suppress(prompts.NoOneToAnswer):
            code = self.carry_on(state)
        self.assertEqual(self.to(None) + self.to("None") + self.to(self.HERE), [])
        self.assertEqual(self.wrong + [said for said in self.told if re.search(NEVER_SAID, said)], [])
        return code

    def its_own_is_found_where_it_moved(self, family):
        for about, state in self.stopped_at_every_step(family):
            with about:
                self.network = {self.OLD: self.OTHER, self.NEW: self.MAC}
                self.carried_on(state)
                self.assertEqual(self.to(self.OLD), [])
                self.assertEqual(self.ctx.state.input("device_ip"), self.NEW)

    def its_own_gone_nothing_goes_to_the_other(self, family):
        for about, state in self.stopped_at_every_step(family):
            with about:
                self.network = {self.OLD: self.OTHER}
                left_part_way = source.left_part_way_by(state)
                code = self.carried_on(state)
                self.assertEqual(self.to(self.OLD), [])
                self.assertNotEqual(code, 0)   # never done, its device never seen
                said = " ".join(self.told)
                self.assertIn(f"nother device has {self.OLD} now, and this run's, MAC {self.MAC}, does not", said)
                # Part way, it may be up on its own network, which its steps look for.
                self.assertEqual(self.ctx.state.input("device_ip"), None if left_part_way else self.OLD)
                if not left_part_way:
                    self.assertEqual((code, self.asked), (2, []))
                    self.assertEqual(failures.classify(said), "device-no-answer")

    def its_own_off_the_run_stops(self, family):
        for about, state in self.stopped_at_every_step(family):
            with about:
                self.network = {}
                code = self.carried_on(state)
                if not state.is_done("K1"):   # seen on its new firmware by then: its backup, which B4 takes, can wait
                    self.assertNotEqual(code, 0)

    def test_its_own_is_found_where_it_moved_espressif(self):
        self.its_own_is_found_where_it_moved("espressif")

    def test_its_own_is_found_where_it_moved_esp8266(self):
        self.its_own_is_found_where_it_moved("esp8266")

    def test_its_own_is_found_where_it_moved_beken(self):
        self.its_own_is_found_where_it_moved("beken")

    def test_its_own_gone_nothing_goes_to_the_other_espressif(self):
        self.its_own_gone_nothing_goes_to_the_other("espressif")

    def test_its_own_gone_nothing_goes_to_the_other_esp8266(self):
        self.its_own_gone_nothing_goes_to_the_other("esp8266")

    def test_its_own_gone_nothing_goes_to_the_other_beken(self):
        self.its_own_gone_nothing_goes_to_the_other("beken")

    def test_its_own_off_the_run_stops_espressif(self):
        self.its_own_off_the_run_stops("espressif")

    def test_its_own_off_the_run_stops_esp8266(self):
        self.its_own_off_the_run_stops("esp8266")

    def test_its_own_off_the_run_stops_beken(self):
        self.its_own_off_the_run_stops("beken")

    def test_gone_nobody_is_asked_to_go_ahead(self):
        for family, firmware, step in (("beken", "openbeken", "E1"), ("beken", "sonoff", "E2"),
                                       ("espressif", "sonoff", "X3"), ("esp8266", "sonoff", "X3")):
            with self.subTest(family=family, step=step), mock.patch.object(handover, "consent_to_leave") as asked, \
                    mock.patch.object(esp8266_sonoff, "checked_before_sending"):
                self.network = {self.OLD: self.OTHER}
                steps = [name for name, _, _ in routes.steps_for(firmware, "esphome", routes.FAMILIES[family])]
                state = self.run_of(family, "esphome", firmware, steps[:steps.index(step)])
                state.mark(step, "attempted")
                self.carried_on(state)
                asked.assert_not_called()
                self.assertEqual((self.ctx.last_failed_step, self.ctx.last_failure_class), (step, "device-no-answer"))
                # One the device can show finished is still for it to say.
                self.assertEqual(self.ctx.state.status(step), "attempted" if step in
                                 routes.FAMILIES[family].ATTEMPTED_EVIDENCE else "failed")

    def test_the_search_for_its_device_is_said(self):
        self.network = {self.NEW: self.MAC}
        with mock.patch.object(output, "working", side_effect=lambda *_args, **_named: contextlib.nullcontext()) as said:
            self.carry_on(self.run_of("beken", "outdated", "esphome"))
        self.assertIn(mock.call("Looking for this run's device on your network..."), said.call_args_list)

    def test_the_address_given_by_hand_is_not_taken_for_another_devices_run(self):
        self.network = {self.OLD: self.OTHER, self.NEW: self.MAC}
        state = self.run_of("beken", "outdated", "esphome")
        self.assertEqual(self.carry_on(state, device_ip=self.OLD), 2)
        self.assertEqual(self.asked, [])
        self.assertRegex(self.told[0], "given with --device-ip, is another device than this run's.*add --new")
        self.assertEqual(failures.classify(self.told[0]), "bad-option")
        self.carry_on(state, device_ip=self.NEW)
        self.assertIn((self.NEW, "U1"), self.asked)

    def test_the_address_given_is_looked_at_though_its_answer_to_a_ping_is_lost(self):
        self.network = {self.OLD: self.OTHER}
        with mock.patch.object(hostsys, "ping_ok", return_value=False):
            self.assertEqual(self.carry_on(self.run_of("beken", "outdated", "esphome"), device_ip=self.OLD), 2)
        self.assertEqual(self.asked, [])

    def test_this_computer_at_its_address_now_it_is_looked_for(self):
        # This computer's own address is in its table with no MAC.
        self.network = {self.HERE: None, self.NEW: self.MAC}
        self.carry_on(self.run_of("beken", "outdated", "esphome", device_ip=self.HERE))
        self.assertEqual(self.to(self.HERE), [])
        self.assertIn((self.NEW, "U1"), self.asked)

    def test_where_its_own_answers_or_no_mac_is_seen_it_goes_on_as_before(self):
        # None seen: on another network, or through a VPN. A repeater may show its own MAC: the one the run
        # recorded then, the device's own only in the chip, and filed by that.
        for mac in (self.MAC, None):
            for given in (None, self.OLD):
                with self.subTest(mac=mac, given=given):
                    self.network = {self.OLD: mac}
                    state = self.run_of("beken", "outdated", "esphome")
                    before = dict(state.data["inputs"])
                    self.carry_on(state, device_ip=given)
                    self.assertIn((self.OLD, "U1"), self.asked)
                    self.assertEqual({key: self.ctx.state.input(key) for key in before}, before)
                    self.assertIsNone(self.ctx.state.input(source.CHOSEN))


class UpOnItsOwnNetworkTests(CarriedOnCase):
    """Its address another device's since, it could not join the Wi-Fi: found
    on the network of its own it raises, as before its address was dropped."""

    def test_it_is_set_up_through_it(self):
        for family, firmware, step, self.own_network in (("espressif", "esphome", "I2", "esphome-abcdef"),
                                                         ("esp8266", "esphome", "I2", "esphome-abcdef"),
                                                         ("esp8266", "tasmota", "W2", "tasmota-abcdef")):
            with self.subTest(family=family, step=step):
                self.network = {self.OLD: self.OTHER}
                steps = [name for name, _, _ in routes.steps_for(firmware, "sonoff", routes.FAMILIES[family])]
                self.carry_on(self.run_of(family, "sonoff", firmware, steps[:steps.index(step)]))
                self.assertIn(f"did not join {self.own_network} within", self.ctx.last_failure)   # asked to join it
                self.assertEqual(self.to(self.OLD), [])

    def test_tasmotas_is_offered_where_this_computer_cannot_see_it(self):
        self.network = {self.OLD: self.OTHER}
        steps = [name for name, _, _ in routes.steps_for("tasmota")]
        with mock.patch.object(prompts, "UNATTENDED", False), \
                mock.patch.object(prompts, "ask_choice", side_effect=prompts.NoOneToAnswer) as asked, \
                contextlib.suppress(prompts.NoOneToAnswer):
            self.carry_on(self.run_of("espressif", "sonoff", "tasmota", steps[:steps.index("F4")]))
        self.assertIn("It is showing its own Wi-Fi network", " ".join(asked.call_args.args[1]))
        self.assertEqual(self.to(self.OLD), [])


class NoFirmwareChosenTests(CarriedOnCase):
    """One stopped before its firmware was chosen: what its device runs is
    asked again, of that device alone."""

    CHOOSES = "needs to be told which firmware"   # how one unattended stops at the choice, its device found

    def setUp(self):
        super().setUp()
        kind = mock.patch.object(source, "tasmota_kind", return_value=KINDS["espressif"].key)
        kind.start()
        self.addCleanup(kind.stop)

    def stopped_at(self, network, address=CarriedOnCase.OLD, found_on="tasmota", device_ip=None, **inputs):
        """What the run carried on says."""
        self.network = network
        state = self.run_of("espressif", found_on, None, ["A0"], device_ip=address, **inputs)
        self.carry_on(state, device_ip)
        return " ".join(self.told)

    def test_off_it_is_never_taken_for_one_on_sonoffs_firmware(self):
        for found_on in ("tasmota", "installer"):
            for network in ({}, {self.OLD: self.OTHER}, {"192.0.2.99": self.OTHER}):
                for address in (self.OLD, None):
                    for unattended in (True, False):
                        with self.subTest(found_on=found_on, network=network, address=address, unattended=unattended), \
                                mock.patch.object(prompts, "UNATTENDED", unattended), \
                                mock.patch.object(prompts, "ask_choice", side_effect=AssertionError):
                            self.runs_ = "tasmota"   # the other: never taken either
                            said = self.stopped_at(network, address, found_on)
                            self.assertRegex(said, "nothing answers at" if address and self.OLD not in network else
                                             f"this run's device, MAC {self.MAC}, does not answer on your network")
                            self.assertIn(failures.classify(said), ("device-no-answer", "device-not-found"))
                            self.assertEqual(self.ctx.state.input("source"), found_on)
                            self.assertEqual(self.ctx.state.input("device_mac"), self.MAC)
                            self.assertNotIn((self.OLD, "identify"), self.asked if self.OLD in network else [])

    def test_wherever_it_is_now_it_is_the_one_taken(self):
        self.runs_ = "tasmota"
        for network, address in (({self.OLD: self.MAC}, self.OLD), ({self.NEW: self.MAC}, self.OLD),
                                 ({self.OLD: self.OTHER, self.NEW: self.MAC}, self.OLD),
                                 ({self.OLD: self.OTHER, self.NEW: self.MAC}, None)):
            with self.subTest(network=network, address=address):
                self.assertIn(self.CHOOSES, self.stopped_at(network, address))
                self.assertEqual((self.ctx.state.input("device_mac"), self.ctx.state.input("device_ip")),
                                 (self.MAC, next(host for host, mac in network.items() if mac == self.MAC)))
                self.assertEqual(self.to(self.OLD) if self.OTHER in network.values() else [], [])

    def test_found_the_backup_goes_by_the_chips_mac_though_a_repeater_showed_its_own(self):
        self.runs_ = "tasmota"
        self.assertIn(self.CHOOSES, self.stopped_at({self.NEW: self.MAC}, None, chosen_mac=self.MAC))
        source.refuse_another_than_named(self.ctx, "12:34:56:00:00:01")   # stops nothing

    def test_the_device_given_by_its_address_is_the_one_taken(self):
        for self.runs_ in ("tasmota", "sonoff"):
            with self.subTest(runs=self.runs_):
                self.assertIn(self.CHOOSES, self.stopped_at({self.NEW: self.OTHER, self.OLD: self.MAC},
                                                            device_ip=self.NEW, chosen_mac=self.MAC))
                self.assertEqual((self.ctx.state.input("device_mac"), self.ctx.state.input(source.CHOSEN)),
                                 (self.OTHER, None))

    def test_up_on_its_own_network_it_is_found_there(self):
        self.own_network = "autoflash-recovery-CDEF"
        with mock.patch.object(source, "last_run", return_value="conversion"), \
                mock.patch.object(source.names, "installer_networks", return_value=(self.own_network,)):
            for address in (self.OLD, None):
                with self.subTest(address=address):
                    self.assertIn(self.CHOOSES, self.stopped_at({self.OLD: self.OTHER}, address, "installer"))
                    self.assertEqual(self.ctx.state.input("source"), "installer")
                    self.assertEqual(self.to(self.OLD), [])


if __name__ == "__main__":
    unittest.main()
