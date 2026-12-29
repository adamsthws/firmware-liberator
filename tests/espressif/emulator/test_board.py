import io
import json
import socket
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.espressif.emulator.test_redact import after_an_earlier_release, under_an_earlier_release
from tools.autoflash import calibration, kinds
from tools.espressif.emulator import board
from tools.repo import emulator_stops

S60, POW_ELITE, DUALR3, POWCT = (board.find_kind(key) for key in
                                 ("sonoff-s60", "sonoff-pow-elite", "sonoff-dualr3", "sonoff-powct"))


def word(frame: bytes, at: int) -> int:
    return int.from_bytes(frame[at:at + 3], "big")


def esphome_reads(frame: bytes) -> dict[str, float]:
    """A CSE7766 frame as ESPHome's cse7766 reads it (esphome/components/cse7766)."""
    assert frame[0] in (0x55, 0xAA) or frame[0] & 0xF0 == 0xF0, frame[0]
    assert frame[1] == 0x5A and frame[23] == sum(frame[2:23]) & 0xFF
    assert not (frame[0] & 0xF0 == 0xF0 and frame[0] & 0xD), "a frame ESPHome drops"
    adj, readings = frame[20], {}
    if adj & 0x40:
        readings["voltage"] = word(frame, 2) / word(frame, 5)
    if frame[0] & 0xF0 == 0xF0 and frame[0] & 2:
        readings["power"] = 0.0
    elif adj & 0x10:
        readings["power"] = word(frame, 14) / word(frame, 17)
    if adj & 0x20:
        calculated = readings.get("power", 0.0) / readings.get("voltage", 1.0)
        readings["current"] = word(frame, 8) / word(frame, 11) if calculated > 0.05 else 0.0
    return readings


class WiringTests(unittest.TestCase):
    def test_each_meter_from_its_template(self):
        self.assertEqual(board.Wiring.of(S60), board.Wiring("cse7766", 7, None, (board.Channel(4),)))
        self.assertEqual(board.Wiring.of(POW_ELITE), board.Wiring("cse7766", 16, None, (board.Channel(13),)))
        # ESPHome's configs agree: the Dual R3's UART tx GPIO25, rx GPIO26, relays GPIO27 and GPIO14.
        self.assertEqual(board.Wiring.of(DUALR3),
                         board.Wiring("cse7761", 26, 25, (board.Channel(27), board.Channel(14))))

    def test_the_powct_clamp_is_not_switched_by_its_relay(self):
        wiring = board.Wiring.of(POWCT)
        self.assertEqual((wiring.chip, wiring.output_pin, wiring.input_pin), ("cse7761", 25, 26))
        self.assertTrue(wiring.current_transformer)
        self.assertEqual(wiring.channels[0].load(0), board.LOAD)
        self.assertEqual(wiring.channels[1].load(0xFFFFFFFF).watts, 0)

    def test_the_pow_elite_20as_load_is_as_the_coil_last_driven_put_its_latching_relay(self):
        kind, on, off = kinds.SONOFF_POW_ELITE_20A, 1 << 2, 1 << 4
        self.assertEqual(board.Wiring.of(kind), board.Wiring("cse7766", 16, None, (board.Channel(2),)))
        with tempfile.TemporaryDirectory() as run:
            the_board = board.Board("esp32", kind, Path(run), io.BytesIO())
            (channel,) = the_board.wiring.channels
            # Both coils at once move it neither way, and nor does another pin.
            for outputs, watts in ((0, 0), (on, 100), (0, 100), (1 << 18, 100), (off, 0), (0, 0), (on | off, 0),
                                   (on, 100), (on | off, 100), (off, 0)):
                the_board.note_outputs(outputs)
                with self.subTest(outputs=outputs):
                    self.assertEqual(channel.load(the_board.metered()).watts, watts)

    def test_the_powr316s_meter_and_relay_are_the_pow_elite_16as(self):
        self.assertEqual(board.Wiring.of(kinds.SONOFF_POWR316), board.Wiring.of(POW_ELITE))

    def test_no_meter_where_the_kind_has_none(self):
        for kind in kinds.EVERY:
            with self.subTest(kind=kind.key):
                self.assertEqual(board.Wiring.of(kind) is not None, kind.has_meter and kind.chip in board.SOCS)

    def test_no_meter_for_an_esp8266_whose_template_has_one(self):
        # The POW R2's CSE7766 on GPIO3, and the first POW's HLW8012, which QEMU never runs.
        self.assertIn(board.CSE7766_RX, kinds.SONOFF_POWR2.tasmota_gpio)
        for kind in (kinds.SONOFF_POWR2, kinds.SONOFF_POW):
            with self.subTest(kind.key):
                self.assertTrue(kind.has_meter)
                self.assertIsNone(board.Wiring.of(kind))


class Cse7766Tests(unittest.TestCase):
    def setUp(self):
        self.meter = board.Cse7766(board.Wiring.of(S60))

    def test_a_load_while_the_relay_is_on(self):
        reads = esphome_reads(self.meter.frame(1 << 4, 0.0))
        self.assertAlmostEqual(reads["voltage"], 230, delta=0.5)
        self.assertAlmostEqual(reads["power"], 100, delta=0.1)
        self.assertAlmostEqual(reads["current"], 100 / 230, delta=0.01)

    def test_none_while_it_is_off(self):
        frame = self.meter.frame(1 << 5, 0.0)   # another pin high, not the relay's
        self.assertEqual(frame[0], 0xF2)   # power cycle out of range
        reads = esphome_reads(frame)
        self.assertEqual((reads["power"], reads["current"]), (0.0, 0.0))
        self.assertAlmostEqual(reads["voltage"], 230, delta=0.5)

    def test_tasmota_takes_the_power_as_its_cycle_changes(self):
        # xnrg_02_cse7766.ino counts a power reading only once its cycle differs
        # from the first: so too in a firmware that reads only every other frame.
        cycles = [word(self.meter.frame(1 << 4, n * 0.055), 17) for n in range(40)]
        self.assertGreater(len(set(cycles[::2])), 1)
        self.assertGreater(len(set(cycles[1::2])), 1)

    def test_its_coefficients_are_none_of_tasmotas_defaults(self):
        frame = self.meter.frame(0, 0.0)
        chip = {"VoltageCal": word(frame, 2) // 100, "CurrentCal": word(frame, 8), "PowerCal": word(frame, 14) // 1000}
        for name, default in calibration.TASMOTA_DEFAULTS.items():
            self.assertNotEqual(chip[name], default, name)

    def test_its_pulses_count_the_energy(self):
        for n in range(101):
            frame = self.meter.frame(1 << 4, n * 0.1)
        wh = int.from_bytes(frame[21:23], "big") * board.Cse7766.POWER_COEFFICIENT / 1e6 / 3600
        self.assertAlmostEqual(wh, 100 * 10 / 3600, delta=0.002)


class MotorTests(unittest.TestCase):
    """A motor on the Dual R3's relays (GPIO27, GPIO14), each end 8 s from the
    other: what Sonoff's firmware calibrates its travel by."""

    RELAYS = (27, 14)
    FIRST, SECOND = 1 << 27, 1 << 14

    def test_it_draws_while_it_moves_and_nothing_at_its_end(self):
        motor = board.Motor(8.0)
        motor.moved(self.FIRST, self.RELAYS, 0.0)
        motor.moved(self.FIRST, self.RELAYS, 3.0)
        self.assertEqual(motor.drawing(self.FIRST, self.RELAYS), self.FIRST)
        motor.moved(self.FIRST, self.RELAYS, 4.5)   # halfway is 4 s from the end
        self.assertEqual(motor.position, 0.0)
        self.assertEqual(motor.drawing(self.FIRST | 1 << 25, self.RELAYS), 1 << 25)
        # The other way, it draws again, for the whole travel.
        motor.moved(self.SECOND, self.RELAYS, 4.5)
        motor.moved(self.SECOND, self.RELAYS, 12.4)
        self.assertEqual(motor.drawing(self.SECOND, self.RELAYS), self.SECOND)
        motor.moved(self.SECOND, self.RELAYS, 12.6)
        self.assertEqual(motor.drawing(self.SECOND, self.RELAYS), 0)

    def test_both_or_neither_on_it_stays(self):
        motor = board.Motor(8.0)
        for outputs in (0, self.FIRST | self.SECOND):
            motor.moved(outputs, self.RELAYS, 0.0)
            motor.moved(outputs, self.RELAYS, 5.0)
            self.assertEqual(motor.position, 0.5)

    def test_only_while_the_run_names_its_travel(self):
        with tempfile.TemporaryDirectory() as run:
            run = Path(run)
            self.assertIsNone(board.Motor.of(run, None))
            (run / "motor").write_text("8\n", encoding="utf-8")
            motor = board.Motor.of(run, None)
            self.assertEqual(motor.travel, 8.0)
            self.assertIs(board.Motor.of(run, motor), motor)
            (run / "motor").write_text("13", encoding="utf-8")
            self.assertEqual(board.Motor.of(run, motor).travel, 13.0)
            (run / "motor").write_text("none", encoding="utf-8")
            self.assertIsNone(board.Motor.of(run, motor))

    def test_the_meter_of_a_board_with_one_sees_its_end(self):
        with tempfile.TemporaryDirectory() as run:
            with_motor = board.Board("esp32", DUALR3, Path(run), io.BytesIO())
            self.assertEqual(with_motor.motor_relays(), self.RELAYS)
            with_motor.outputs = self.FIRST
            self.assertEqual(with_motor.metered(), self.FIRST)
            with_motor.motor = board.Motor(8.0, position=0.0)
            self.assertEqual(with_motor.metered(), 0)
            self.assertIsNone(board.Board("esp32c3", S60, Path(run), io.BytesIO()).motor_relays())


class Cse7761Tests(unittest.TestCase):
    """The exchange Tasmota's xnrg_19_cse7761.ino and ESPHome's cse7761 have with the chip."""

    def setUp(self):
        self.meter = board.Cse7761(board.Wiring.of(DUALR3))
        self.outputs = 0

    def write(self, register: int, value: int | None = None) -> bytes:
        frame = bytes([0xA5, register])
        if value is not None:
            frame += value.to_bytes(1 if value < 0xFF else 2, "big")
            frame += bytes([~sum(frame) & 0xFF])
        return self.meter.feed(frame, self.outputs, time.monotonic())

    def read(self, register: int, size: int) -> int:
        answer = self.write(register)
        self.assertEqual(len(answer), size + 1)
        self.assertEqual(answer[-1], ~(0xA5 + register + sum(answer[:-1])) & 0xFF)
        return int.from_bytes(answer[:-1], "big")

    def start(self, syscon: int) -> list[int]:
        self.write(0xEA, 0x96)
        self.assertEqual(self.read(0x00, 2), 0x0A04)
        coefficients = [self.read(0x70 + n, 2) for n in range(8)]
        self.assertEqual(self.read(0x6F, 2), ~(0xFFFF + sum(coefficients)) & 0xFFFF)
        self.write(0xEA, 0xE5)
        self.assertTrue(self.read(0x43, 1) & 0x10)
        self.write(0x80, syscon)
        self.write(0xEA, 0xDC)
        self.assertFalse(self.read(0x43, 1) & 0x10)
        return coefficients

    def test_the_firmwares_start_up(self):
        self.start(0xFF04)
        self.assertEqual(self.read(0x00, 2), 0xFF04)
        self.write(0x80, 0x1234)   # writes closed: not taken
        self.assertEqual(self.read(0x00, 2), 0xFF04)

    def test_each_channel_follows_its_relay(self):
        coefficients = self.start(0xFF04)
        volts = self.read(0x26, 3) / (0x400000 * 100 // coefficients[2])
        self.assertAlmostEqual(volts, 230, delta=0.1)
        self.assertLess(self.read(0x24, 3), 1600)   # under the firmwares' no-load threshold
        self.outputs = 1 << 27
        amps = self.read(0x24, 3) / ((0x800000 * 100 // coefficients[0]) * 10)
        watts = self.read(0x2C, 4) / (0x80000000 // coefficients[3])
        self.assertAlmostEqual(amps, 100 / 230, delta=0.001)
        self.assertAlmostEqual(watts, 100, delta=0.01)
        self.assertEqual(self.read(0x25, 3), 0)
        self.outputs = 1 << 14
        self.assertEqual(self.read(0x2C, 4), 0)
        self.assertGreater(self.read(0x2D, 4), 0)

    def test_it_answers_its_chip_id(self):
        # Sonoff's firmware asks 0x7F until it is the datasheet's ID, and
        # reads nothing else of the chip until then.
        self.assertEqual(self.read(0x7F, 3), 0x776110)

    def test_a_frame_with_a_wrong_checksum_is_ignored(self):
        self.start(0xFF04)
        self.write(0xEA, 0xE5)
        self.meter.feed(bytes([0xA5, 0x80, 0x12, 0x34, 0x00]), 0, 0.0)
        self.assertEqual(self.read(0x00, 2), 0xFF04)

    def test_the_powct_clamp_reads_at_its_own_scale_whatever_the_relay(self):
        self.meter = board.Cse7761(board.Wiring.of(POWCT))
        coefficients = self.start(0xFE00)
        amps = self.read(0x24, 3) / ((0x800000 * 100 // (coefficients[0] * 5)) * 10)
        self.assertAlmostEqual(amps, 100 / 230, delta=0.001)

    def test_a_gain_the_board_is_not_calibrated_at_reads_wrong(self):
        self.meter = board.Cse7761(board.Wiring.of(POWCT))
        coefficients = self.start(0xFF04)   # the Dual R3's 16x on a clamp's input
        amps = self.read(0x24, 3) / ((0x800000 * 100 // (coefficients[0] * 5)) * 10)
        self.assertAlmostEqual(amps, 16 * 100 / 230, delta=0.01)


class RoutingTests(unittest.TestCase):
    @staticmethod
    def registers(values: dict[int, int]):
        return lambda address: values.get(address, 0)

    def test_an_esp32c3_uart_through_the_matrix(self):
        # As Tasmota and Sonoff's firmware leave an S60: U1RXD from GPIO7.
        soc = board.SOCS["esp32c3"]
        read = self.registers({soc.in_sel + 4 * 9: 0x47})
        self.assertEqual(board.routing(soc, board.Wiring.of(S60), read), board.Routing(frozenset(), frozenset({1})))

    def test_an_esp32_uart_through_its_iomux_pin(self):
        # U2RXD's IOMUX pin is GPIO16, the POW Elite's meter: no matrix bit.
        soc = board.SOCS["esp32"]
        self.assertEqual(board.routing(soc, board.Wiring.of(POW_ELITE), self.registers({})).tells, {2})

    def test_both_ways_for_a_meter_that_is_asked(self):
        soc = board.SOCS["esp32"]
        read = self.registers({soc.in_sel + 4 * 14: 0x80 | 26, soc.out_sel + 4 * 25: 14})
        self.assertEqual(board.routing(soc, board.Wiring.of(DUALR3), read),
                         board.Routing(frozenset({0}), frozenset({0})))

    def test_the_relay_is_on_only_while_its_output_is_enabled(self):
        soc = board.SOCS["esp32c3"]
        self.assertEqual(board.relay_outputs(soc, self.registers({soc.gpio_out: 0x30, soc.gpio_enable: 0x20})), 0x20)


class OutputsTests(unittest.TestCase):
    def test_each_change_of_the_pins_is_kept_once_and_read_back(self):
        with tempfile.TemporaryDirectory() as run:
            the_board = board.Board("esp32", board.find_kind("sonoff-th-elite"), Path(run), io.BytesIO())
            for outputs in (0, 0, 1 << 22, 1 << 22, 1 << 4):
                the_board.note_outputs(outputs)
            kept = (Path(run) / board.OUTPUTS).read_text(encoding="ascii")
        with mock.patch.object(board.subprocess, "run", return_value=mock.Mock(stdout=kept)):
            self.assertEqual(board.outputs("autoflash-emu-3"), [0, 1 << 22, 1 << 4])
        with mock.patch.object(board.subprocess, "run", return_value=mock.Mock(stdout="")):
            self.assertEqual(board.outputs("autoflash-emu-3"), [])

    def test_the_th_elites_relays_and_their_contact(self):
        self.assertEqual(board.relay_pins(board.find_kind("sonoff-th-elite")), {"off": 19, "on": 22, "3": 4})
        self.assertEqual(board.relay_pins(board.find_kind("sonoff-th-elite-16a")), {"1": 21, "2": 4})
        # The TH Origin has the 16A's relay and no contact.
        self.assertEqual(board.relay_pins(board.find_kind("sonoff-thr316")), {"1": 21})

    def test_a_latching_relays_pins_and_a_motors_are_read_often_enough(self):
        for key, poll in (("sonoff-th-elite", board.Board.COIL_POLL), ("sonoff-dualr3", board.Board.COIL_POLL),
                          ("sonoff-pow-elite-20a", board.Board.COIL_POLL),
                          ("sonoff-th-elite-16a", board.Board.RELAY_POLL)):
            with self.subTest(key), tempfile.TemporaryDirectory() as run:
                self.assertEqual(board.Board("esp32", board.find_kind(key), Path(run), io.BytesIO()).relay_poll, poll)
        self.assertLess(board.Board.COIL_POLL, 0.03)   # the shortest: Sonoff's 1.0.2


class SoftResetTests(unittest.TestCase):
    """QEMU carries on across the chip's own reset only while asked to."""

    def test_the_file_coming_and_going_is_told_to_qemu_once_each(self):
        with tempfile.TemporaryDirectory() as run:
            the_board = board.Board("esp32", DUALR3, Path(run), io.BytesIO())
            the_board.qmp = mock.Mock()
            the_board.follow_resets()   # QEMU ends at a reset as it starts (-no-reboot)
            the_board.qmp.call.assert_not_called()
            for there, action in ((True, "reset"), (False, "shutdown")):
                (Path(run) / board.SOFT_RESETS).touch() if there else (Path(run) / board.SOFT_RESETS).unlink()
                the_board.follow_resets()
                the_board.follow_resets()
                the_board.qmp.call.assert_called_once_with({"execute": "set-action", "arguments": {"reboot": action}})
                the_board.qmp.reset_mock()


class SendTests(unittest.TestCase):
    def test_what_a_uart_has_not_taken_is_not_queued(self):
        """A firmware that reads late gets the meter's frames from now, not
        the ones it missed."""
        with tempfile.TemporaryDirectory() as tmp:
            the_board = board.Board("esp32c3", S60, Path(tmp), None)
            for server in (*the_board.listeners, the_board.monitor):
                self.addCleanup(server.close)
            conn, qemu_end = socket.socketpair()
            self.addCleanup(conn.close)
            self.addCleanup(qemu_end.close)
            the_board.uarts[1] = conn
            for n in range(100):
                the_board.send(frozenset({1}), bytes([n]) * 24)
            qemu_end.setblocking(False)
            held = qemu_end.recv(100000)
            self.assertLessEqual(len(held), board.Board.BACKLOG + 24)
            the_board.send(frozenset({1}), b"now")
            self.assertEqual(qemu_end.recv(100), b"now")

    def test_a_uart_that_is_never_read_stops_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            the_board = board.Board("esp32", POW_ELITE, Path(tmp), None)
            for server in (*the_board.listeners, the_board.monitor):
                self.addCleanup(server.close)
            unread, qemu_end = socket.socketpair()
            read, reader = socket.socketpair()
            self.addCleanup(lambda: [conn.close() for conn in (unread, qemu_end, read, reader)])
            the_board.uarts[2], the_board.uarts[0] = unread, read
            started = time.monotonic()
            for _ in range(20000):   # some 480 KB, more than a socket holds
                the_board.send(frozenset({2, 0}), bytes(24))
                reader.recv(4096)
            self.assertLess(time.monotonic() - started, 10)
            self.assertIs(the_board.uarts[2], unread)


class HeardTests(unittest.TestCase):
    def test_the_first_command_on_a_uart_routed_since_the_last_look_is_answered(self):
        """ESPHome resets a CSE7761 and reads it as it sets the UART's pins: the
        board, last looking before that, reads the routing again."""
        soc = board.SOCS["esp32"]
        registers = {soc.in_sel + 4 * 14: 0x80 | 25, soc.out_sel + 4 * 26: 14}   # the POWCT on UART0

        class Monitor:
            read = staticmethod(lambda address: registers.get(address, 0))

        with tempfile.TemporaryDirectory() as tmp:
            the_board = board.Board("esp32", POWCT, Path(tmp), io.BytesIO())
            for server in (*the_board.listeners, the_board.monitor):
                self.addCleanup(server.close)
            conn, qemu_end = socket.socketpair()
            self.addCleanup(conn.close)
            self.addCleanup(qemu_end.close)
            the_board.uarts[0], the_board.qmp = conn, Monitor()
            the_board.heard(0, bytes([0xA5, 0x00]))
            qemu_end.settimeout(1)
            self.assertEqual(qemu_end.recv(10), bytes([0x0A, 0x04, ~(0xA5 + 0x0A + 0x04) & 0xFF]))
            self.assertEqual(the_board.console.getvalue(), bytes([0xA5, 0x00]))


# A stand-in for QEMU: it connects to the board's sockets as -chardev and -mon
# say, answers QMP's xp from REGISTERS, prints what UART0 sends, and writes what
# its UART1 hears to the file named by its first argument.
FAKE_QEMU = textwrap.dedent("""
    import json, socket, sys, time
    out, args = sys.argv[1], sys.argv[2:]
    REGISTERS = json.loads(args[args.index("--registers") + 1])
    paths = [a.split("path=")[1] for a in args if a.startswith("socket,id=")]
    uarts = [socket.socket(socket.AF_UNIX) for _ in paths[:-1]]
    for conn, path in zip(uarts, paths):
        conn.connect(path)
    qmp = socket.socket(socket.AF_UNIX); qmp.connect(paths[-1])
    f = qmp.makefile("rwb")
    f.write(b'{"QMP": {}}\\n'); f.flush()
    uarts[0].sendall(b"boot line\\n")
    heard, end = b"", time.monotonic() + 3
    uarts[1].settimeout(0.05)
    qmp.settimeout(0.05)
    while time.monotonic() < end and len(heard) < 48:
        try:
            line = f.readline()
            if line:
                cmd = json.loads(line)
                text = cmd.get("arguments", {}).get("command-line", "")
                ret = "%s: %#010x" % (text.split()[-1], REGISTERS.get(str(int(text.split()[-1], 16)), 0)) if text else {}
                f.write(json.dumps({"return": ret}).encode() + b"\\n"); f.flush()
        except (socket.timeout, OSError):
            pass
        try:
            heard += uarts[1].recv(100)
        except socket.timeout:
            pass
    open(out, "wb").write(heard)
""")


class BoardTests(unittest.TestCase):
    def test_qemu_through_the_board(self):
        """The console reaches stdout, and an S60's UART1, routed from GPIO7,
        hears CSE7766 frames that read the load while GPIO4 is on."""
        soc = board.SOCS["esp32c3"]
        registers = {soc.in_sel + 4 * 9: 0x47, soc.gpio_out: 1 << 4, soc.gpio_enable: 1 << 4}
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)
            (run / "qemu.py").write_text(FAKE_QEMU, encoding="utf-8")
            result = subprocess.run(
                [sys.executable, "-I", board.__file__, "--chip", "esp32c3", "--kind", "sonoff-s60", "--run", tmp,
                 "--", sys.executable, "-I", str(run / "qemu.py"), str(run / "heard"),
                 "--registers", json.dumps({str(k): v for k, v in registers.items()})],
                capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, b"boot line\n")
            heard = (run / "heard").read_bytes()
            self.assertEqual(sorted(path.name for path in run.iterdir()), ["heard", "qemu.py"])
        start = heard.index(b"\x55\x5a")
        self.assertAlmostEqual(esphome_reads(heard[start:start + 24])["power"], 100, delta=0.1)

    def test_a_pow_elite_holds_gpio21_and_gpio23_low(self):
        # Sonoff's firmware 1.2.0 reads both to know its board: with every
        # input high it took the third board, drove a latching pair in the
        # emulator, never GPIO13, and read no load.
        with tempfile.TemporaryDirectory() as tmp:
            args = board.Board("esp32", board.find_kind("sonoff-pow-elite"), Path(tmp), None).qemu_args()
        self.assertIn("driver=esp32.gpio,property=gpio_in,value=0xff5fffff", args)
        self.assertIn("driver=esp32.gpio,property=gpio_in1,value=0xff", args)

    def test_a_powr316_holds_both_low_as_a_pow_elite_16a(self):
        # GPIO21 and GPIO23 low, as on a POW Elite 16A.
        with tempfile.TemporaryDirectory() as tmp:
            args = board.Board("esp32", board.find_kind("sonoff-powr316"), Path(tmp), None).qemu_args()
        self.assertIn("driver=esp32.gpio,property=gpio_in,value=0xff5fffff", args)

    def test_a_pow_elite_20a_holds_gpio21_low_and_leaves_gpio23_high(self):
        with tempfile.TemporaryDirectory() as tmp:
            args = board.Board("esp32", board.find_kind("sonoff-pow-elite-20a"), Path(tmp), None).qemu_args()
        self.assertIn("driver=esp32.gpio,property=gpio_in,value=0xffdfffff", args)

    def test_every_board_of_the_pow_elites_firmware_holds_gpio21_low(self):
        # GPIO21 high is a third board, which no kind is: a sibling added
        # without its board here would run as that.
        shared = [kind.key for kind in kinds.EVERY if kind.stock_model == kinds.SONOFF_POW_ELITE.stock_model]
        self.assertGreaterEqual(len(shared), 2)
        for key in shared:
            with self.subTest(kind=key):
                self.assertIn(21, board.HELD_LOW.get(key, ()))

    def test_other_boards_leave_the_inputs_as_device_supervisor_sets_them(self):
        for chip, kind in (("esp32c3", "sonoff-s60"), ("esp32", "sonoff-th-elite"), ("esp32", "sonoff-th-elite-16a"),
                           ("esp32", "sonoff-thr316")):
            with tempfile.TemporaryDirectory() as tmp:
                args = board.Board(chip, board.find_kind(kind), Path(tmp), None).qemu_args()
            self.assertFalse([arg for arg in args if "gpio_in" in arg], kind)

    def test_a_pin_above_31_is_held_in_the_second_word(self):
        self.assertEqual(board.input_levels(board.SOCS["esp32"], (33,)),
                         ["-global", "driver=esp32.gpio,property=gpio_in,value=0xffffffff",
                          "-global", "driver=esp32.gpio,property=gpio_in1,value=0xfd"])


class ButtonTests(unittest.TestCase):
    """Buttons and wall switches pressed while the firmware runs (emulator_buttons)."""

    def test_each_kinds_inputs_from_its_template(self):
        self.assertEqual(board.inputs(S60), {"buttons": (9,), "switches": (), "pushed": ()})
        self.assertEqual(board.inputs(DUALR3), {"buttons": (0,), "switches": (32, 33), "pushed": ()})
        # The Dual R2's header: switches in its template, push buttons (push_button_switches).
        from tools.autoflash import kinds
        self.assertEqual(board.inputs(kinds.SONOFF_DUALR2), {"buttons": (10,), "switches": (), "pushed": (0, 9)})

    def board(self, chip, kind, held=""):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        run = Path(folder.name)
        (run / "buttons").write_text(held, encoding="utf-8")
        the_board = board.Board(chip, kind, run, None)
        for server in (*the_board.listeners, the_board.monitor):
            self.addCleanup(server.close)
        return the_board

    def test_one_held_as_the_device_starts_is_held_from_its_start(self):
        args = self.board("esp32c3", S60, "9\n").qemu_args()
        self.assertIn("driver=esp32c3.gpio,property=gpio_in,value=0x3ffdff", args)
        args = self.board("esp32", POW_ELITE, "32\n").qemu_args()
        self.assertIn("driver=esp32.gpio,property=gpio_in,value=0xff5fffff", args)
        self.assertIn("driver=esp32.gpio,property=gpio_in1,value=0xfe", args)

    def test_each_change_sets_the_pin_through_the_monitor_as_it_runs(self):
        the_board = self.board("esp32", POW_ELITE)
        sent = []
        the_board.qmp = mock.Mock(call=sent.append)
        the_board.qmp.set_pin = lambda soc, pin, level: board.Qmp.set_pin(the_board.qmp, soc, pin, level)
        the_board.qemu_args()
        for now, held in ((1.0, "32\n23\n"), (2.0, "")):
            the_board.run.joinpath("buttons").write_text(held, encoding="utf-8")
            with mock.patch.object(board.time, "monotonic", return_value=now):
                the_board.follow_buttons()
        self.assertEqual([(command["arguments"]["property"], command["arguments"]["value"]) for command in sent],
                         [("gpio23", False), ("gpio32", False), ("gpio23", False), ("gpio32", True)],
                         "let go, the pin the board holds low stays low")
        self.assertEqual({command["execute"] for command in sent}, {"qom-set"})
        self.assertEqual({command["arguments"]["path"] for command in sent}, {"/machine/soc/gpio"})

    def test_the_file_is_followed_every_poll_in_a_loop_of_its_own_until_qemu_goes(self):
        # Followed in the relays' 0.1 s loop, a press lasted longer than held,
        # and the POW Elite's ESPHome took a quick press for a long one.
        the_board = self.board("esp32", POW_ELITE)
        the_board.qmp = mock.Mock()
        looks, slept = [], []
        def slept_then(seconds):
            slept.append(seconds)
            if len(slept) == 3:
                the_board.qmp = None
        with mock.patch.object(the_board, "follow_buttons", side_effect=lambda: looks.append(1)), \
                mock.patch.object(board.time, "sleep", side_effect=slept_then):
            the_board.press()
        self.assertEqual((len(looks), slept), (3, [board.emulator_buttons.POLL] * 3))
        self.assertLessEqual(board.emulator_buttons.POLL, 0.02)
        the_board.qmp = mock.Mock()
        with mock.patch.object(the_board, "follow_buttons", side_effect=OSError), \
                mock.patch.object(board.time, "sleep") as sleep:
            the_board.press()
        sleep.assert_not_called()

    def test_a_check_presses_them_through_the_containers_run_folder(self):
        with mock.patch.object(board.subprocess, "run") as ran:
            ran.return_value.stdout = "32\n"
            board.buttons("autoflash-emu-81").hold(9)
        read, write = ran.call_args_list
        self.assertEqual(read.args[0], ["docker", "exec", "autoflash-emu-81", "cat", "/run/autoflash-emu/buttons"])
        # Not on standard input, whose end docker exec -i once never passed on.
        self.assertEqual(write.args[0][:3], ["docker", "exec", "autoflash-emu-81"])
        self.assertNotIn("input", write.kwargs)
        self.assertEqual(write.args[0][-2:], ["/run/autoflash-emu/buttons", "9\n32\n"])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "buttons"
            subprocess.run(write.args[0][3:-2] + [str(path), "9\n32\n"], check=True)
            self.assertEqual(path.read_text(encoding="utf-8"), "9\n32\n")
            self.assertEqual([item.name for item in Path(folder).iterdir()], ["buttons"])

    def test_a_press_is_one_docker_exec_that_holds_it_by_the_containers_clock(self):
        # With one to press and another to let go, it lasted as long as a
        # loaded machine took to start the second: over 0.6 s at a load of 9.
        with mock.patch.object(board.subprocess, "run") as ran:
            board.buttons("autoflash-emu-81").press(9, 0.2, times=2)
        ((command,), how), = ran.call_args_list
        self.assertEqual(command[:4], ["docker", "exec", "autoflash-emu-81", "python3"])
        self.assertEqual(command[-4:], ["/run/autoflash-emu/buttons", "9", "0.2", "2"])
        self.assertTrue(how["check"], "a press never made is an error, not the firmware's")
        self.assertNotIn("input", how)
        # That command as the container runs it: held twice and let go between, what else was held kept.
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "buttons"
            path.write_text("32 9", encoding="utf-8")
            began = time.monotonic()
            subprocess.run([sys.executable, *command[4:-4], str(path), *command[-3:]], check=True)
            self.assertGreaterEqual(time.monotonic() - began, 3 * 0.2)
            self.assertEqual(path.read_text(encoding="utf-8"), "32\n")


class EndTests(unittest.TestCase):
    """How QEMU's end reaches the serial log, the supervisor's "restarted
    itself" line after it either way."""

    def end(self, qemu: str) -> subprocess.CompletedProcess:
        """board.py run on `qemu`, a Python program standing in for QEMU."""
        with tempfile.TemporaryDirectory() as run:
            return subprocess.run([sys.executable, "-I", "-B", str(Path(board.__file__)), "--chip", "esp32c3",
                                   "--run", run, "--", sys.executable, "-I", "-c", qemu],
                                  capture_output=True, text=True, timeout=60)

    def test_qemu_killed_as_the_kernel_kills_it_out_of_memory_says_so(self):
        # The emulator's cgroup at its cap kills its biggest process, QEMU,
        # with SIGKILL: once said nothing, and was taken for the device's own restart.
        done = self.end("import os, signal; os.kill(os.getpid(), signal.SIGKILL)")
        self.assertIn("QEMU was killed by SIGKILL, not a restart of the device's own", done.stderr)
        self.assertIn("memory cap", done.stderr)

    def test_qemu_that_exits_on_the_guests_reset_says_nothing(self):
        done = self.end("pass")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn("QEMU", done.stderr)

    def test_qemu_that_ends_by_itself_otherwise_says_so(self):
        # A crash or an error of QEMU's own, which the supervisor would call the device's restart.
        for code, said in (("import os, signal; os.kill(os.getpid(), signal.SIGABRT)", "was killed by SIGABRT"),
                           ("import sys; sys.exit(1)", "ended with exit status 1")):
            stderr = self.end(code).stderr
            self.assertIn(f"board: QEMU {said}, not a restart of the device's own\n", stderr)
            self.assertEqual(len(emulator_stops.of_qemu(
                f"{stderr}===== device restarted itself 2026-12-29 03:00:00 =====\n".encode())), 1, "and is judged by it")

    @unittest.skipUnless(sys.platform == "linux", "transparent huge pages are Linux's")
    def test_qemu_starts_with_transparent_huge_pages_off(self):
        # On a computer set to "always" they backed QEMU's sparsely touched heap
        # 2 MB at a time, over 100 MB more than a classic ESP32's run needed.
        done = self.end("import ctypes, sys; sys.exit(ctypes.CDLL(None).prctl(42, 0, 0, 0, 0))")
        self.assertEqual(done.returncode, 1, done.stderr)


class EarlierReleaseTests(unittest.TestCase):
    def test_it_starts_under_an_earlier_releases_tool(self):
        with tempfile.TemporaryDirectory() as temp:
            script = under_an_earlier_release("board.py", temp)
            done = subprocess.run([sys.executable, "-I", "-B", str(script), "--help"], capture_output=True,
                                  text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_it_starts_after_an_earlier_releases_tool(self):
        with tempfile.TemporaryDirectory() as temp:
            script = after_an_earlier_release("board.py", temp)
            done = subprocess.run([sys.executable, "-I", "-B", str(script), "--help"], capture_output=True,
                                  text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)


if __name__ == "__main__":
    unittest.main()
