#!/usr/bin/env python3
"""The emulated Beken device on bekensim (tools/bekensim/): on until switched
off, through every firmware it is converted to and back, as beken-emu.sh
device runs it (tools/repo/device-net.sh); its state folder's rules are
device_state.py's.

    python device_bekensim.py --state DIR [--tap tap0] [--own-tap tap1]

bekensim runs the device, a process a boot: its flash is DIR/flash.bin,
written back as the firmware writes it (--flash-persist), its own lines
DIR/net.log (--net-log) and its serial output this process's, DIR/serial.log.
This drives it on its control port (--control, the fork's device_control.h):
DIR/power switched off ends the
boot and the flash stays as it is; a restart the firmware asks for ends it
too (--end-at-reset, exit status 3), and the next boot starts from the
bootloader, as on a real device; the
router (DIR/router) is switched off and on and given a new password; the
station on the device's own network (--own-tap) hears it, its name in
DIR/air/network, and joins it only while the computer is on it (DIR/joins),
afresh each time. Its time is the wall's (--hold-clock) unless
DEVICE_WALL_CLOCK=0. DEVICE_TRACE=ADDR,ADDR logs the first call at each to
net.log ([EMU_PC]). Sonoff's firmware is helped online by the hooks
DIR/hooks.json holds (--hooks), made afresh for each boot from its flash
(stock_hooks.py); they say which app starts.

Its board is bekensim's meter (--board), from DIR/board.json, which this
writes from board.spec; its buttons, DIR/buttons, are pressed on the control
port every POLL.
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[2])]   # the emulator's modules, the checkout
import board  # noqa: E402  (the board's wiring and calibration)
import device_state  # noqa: E402  (the state folder's rules: the flash, power, router)
import stock_hooks  # noqa: E402
from tools.ewelink.stub_cloud import stub_server  # noqa: E402  (the one reader of the device's time)
from tools.repo import access_point, emulator_buttons  # noqa: E402

BEKENSIM = os.environ.get("BEKENSIM", "bekensim")
# The home access point's MAC (device_state.PEER_MAC).
HOME_MAC = ":".join("%02x" % b for b in device_state.PEER_MAC)
# How long a boot is given to end once switched off, in seconds.
STOPS_WITHIN = 10.0
# bekensim's exit status for a run that ended where the chip reset
# (--end-at-reset, the fork's run_outcome).
RESET = 3


def halted(status: int) -> str:
    """How a boot that ended by itself, not at the chip's reset, is said: with
    bekensim's exit status, but where it was told to end on its control port
    (0)."""
    return "halted (exit status %d)" % status if status else "halted"


def free_port() -> int:
    # Free as it is asked: another process could take it before bekensim
    # does, but nothing else in the device's container listens, and its own
    # network namespace is the device's alone.
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class Control:
    """bekensim's control port: a command a line, its answer a line."""

    def __init__(self, port: int, process: subprocess.Popen, within: float = 10.0):
        deadline = time.monotonic() + within
        while True:
            try:
                self.sock = socket.create_connection(("127.0.0.1", port), 1)
                break
            except OSError:
                if process.poll() is not None:
                    raise OSError("bekensim ended before its control port answered") from None
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.05)
        self.sock.settimeout(10)
        self.answers = self.sock.makefile("r", encoding="utf-8", newline="\n")

    def ask(self, command: str) -> str:
        self.sock.sendall((command + "\n").encode("utf-8"))
        answer = self.answers.readline()
        if not answer:
            raise OSError("bekensim's control port closed")
        return answer.rstrip("\n")

    def close(self) -> None:
        self.answers.close()
        self.sock.close()


class Device(device_state.Device):
    """device_state.Device's state folder, its device bekensim on a control port."""

    def __init__(self, state: Path, tap: str, own_tap: str | None = None, wifi_security: str | None = None,
                 home: tuple[str, str] | None = None):
        super().__init__(state, tap, own_tap, home)
        self.hooks_path = state / "hooks.json"
        self.board_path = state / "board.json"
        self.wifi_security = wifi_security   # what the home access point advertises (--wifi-security)
        self.control: Control | None = None
        self._access_points: access_point.BekensimAccessPoint | None = None
        self.process: subprocess.Popen | None = None   # the boot's bekensim

    def command(self, port: int) -> list[str]:
        """The boot's bekensim, as the device's state has it now."""
        _, password = self.router()
        command = [BEKENSIM, str(self.flash_path), "-chip", "BK7238", "--with-boot", "--only-uart",
                   "--wifi-peer", "ap", "--wifi-ssid", self.ssid, "--wifi-pass", password,
                   "--wifi-mac", HOME_MAC, "--net-tap", self.tap, "--flash-persist",
                   "--net-log", str(self.state / "net.log"), "--control", str(port), "--end-at-reset"]
        command += self.air_and_clock()
        command += ["--hooks", str(self.hooks_path)]
        if self.board_path.exists():
            command += ["--board", str(self.board_path)]
        for address in filter(None, os.environ.get("DEVICE_TRACE", "").split(",")):
            command += ["--trace-pc", "0x" + address.removeprefix("0x")]
        return command

    def air_and_clock(self) -> list[str]:
        """What every chip's bekensim is given alike of the state's: the
        station on the device's own network (--own-tap), what the home access
        point advertises (--wifi-security), and the device's time held to the
        wall's (--hold-clock, device_state.WALL_CLOCK)."""
        options = []
        if self.own_tap:
            options += ["--own-tap", self.own_tap]
        if self.wifi_security:
            options += ["--wifi-security", self.wifi_security]
        if device_state.WALL_CLOCK:
            options.append("--hold-clock")
        return options

    @property
    def access_points(self) -> access_point.BekensimAccessPoint:
        """bekensim's router and station (access_point), on this boot's
        control port: one for each connection to it."""
        if self._access_points is None or self._access_points.ask != self.control.ask:
            self._access_points = access_point.BekensimAccessPoint(self.control.ask)
        return self._access_points

    # device_state.Device's hooks, on bekensim's control port.

    def switch_router(self, on: bool, password: str, renewed: bool) -> None:
        """The access point on the air, with `password`, or off it: the
        password named each time, as bekensim's plain `router on` keeps the
        last it was given and DIR/router's plain "on" is the router as it
        began. A password given restarts it."""
        self.access_points.router(on, password)

    def station_join(self, joining: bool, again: bool) -> None:
        """bekensim's station joins afresh at each `station join`."""
        (self.access_points.station_join if joining else self.access_points.station_leave)()

    def heard(self) -> str | None:
        return self.access_points.station_heard()

    def reset_seen(self) -> bool:
        return self.process.poll() == RESET

    def still_running(self) -> bool:
        return self.process.poll() is None

    def write_hooks(self) -> None:
        """DIR/hooks.json: the hooks Sonoff's firmware needs, for each stock
        app this boot can start (stock_hooks.py), the stub's CA its trust."""
        made, misses = stock_hooks.hook_file(self.flash_path.read_bytes(), ca_pem=(self.state / "ca.crt").read_bytes())
        for why in misses:
            self.netlog.append(stock_hooks.NO_HELP % why)
        device_state.write(self.hooks_path, json.dumps(made, indent=1) + "\n")

    def write_board(self) -> None:
        """DIR/board.json: the board of the device's kind (board.spec), its
        meter calibrated as the dump's factory trim; none for a kind with none."""
        made = board.spec(device_state.KIND)
        if made is None:
            self.board_path.unlink(missing_ok=True)
        else:
            device_state.write(self.board_path, json.dumps(made, indent=1) + "\n")

    def follow_buttons(self, control: Control, follower: emulator_buttons.Follower, now: float) -> None:
        """The buttons file's pins pressed and let go on the control port:
        driven low, then let go."""
        follower.follow(now, lambda pin: control.ask("gpio %d 0" % pin), lambda pin: control.ask("gpio %d -" % pin))

    def press_buttons(self, port: int, boot: subprocess.Popen, done: threading.Event) -> None:
        """The buttons followed every POLL, on a control connection of their
        own, for as long as the boot runs; a pin named as it starts held from
        its start."""
        try:
            control = Control(port, boot)
        except OSError:
            return
        follower = emulator_buttons.Follower(self.state / emulator_buttons.FILE)
        try:
            while not done.is_set() and boot.poll() is None:
                self.follow_buttons(control, follower, time.monotonic())
                done.wait(emulator_buttons.POLL)
        except OSError:
            pass
        finally:
            control.close()

    def start_buttons(self, port: int, boot: subprocess.Popen) -> threading.Event:
        done = threading.Event()
        threading.Thread(target=self.press_buttons, args=(port, boot, done), daemon=True).start()
        return done

    def run_once(self) -> str:
        """One boot, until the firmware restarts, the power goes off or the
        container stops; the flash kept as it was left (--flash-persist). How
        it ended, as said."""
        port = self.boot_port()
        self.router_was = self.joins_was = None
        self.air.mkdir(exist_ok=True)
        self.write_hooks()
        self.write_board()
        boot = self.process = subprocess.Popen(self.command(port), stdin=subprocess.DEVNULL)
        buttons = None
        control_port = self.state / device_state.CONTROL_PORT
        try:
            self.control = Control(port, boot)
            device_state.write(control_port, "%d\n" % port)
            buttons = self.start_buttons(port, boot)
            if self.own_tap:   # the MAC the computer takes there, as bekensim gives its station
                device_state.write(self.air / "station", self.access_points.station_mac() + "\n")
            self.follow_router()
            why = self.watch()
        except OSError as exc:   # its control port gone: the boot has ended
            if self.control is None and boot.poll() is not None:
                # Never answered: bekensim refused its options, its reason the
                # line before (a --wifi-security kind it has none of, say).
                self.stop_boot(boot)
                print("[device] bekensim refused how it was started (exit status %d): the line above says why"
                      % boot.returncode, flush=True)
                raise SystemExit(2) from None
            why = self.ended_by_itself(boot) or "lost (%s)" % exc
        finally:
            control_port.unlink(missing_ok=True)
            if buttons is not None:
                buttons.set()
            killed = self.stop_boot(boot)
            self.control = self._access_points = self.process = None
        if why in ("switched off", "stopped", "halted") and not killed and boot.returncode != RESET:
            # One that had stopped by itself as it was looked at to be switched
            # off, or stopped, says so all the same (tools/repo/emulator_stops.py).
            why = halted(boot.returncode) if boot.returncode else why
        (self.air / "network").unlink(missing_ok=True)
        self.networks.heard(None)   # off the air with the boot
        print("[device] %s; its flash is kept" % why, flush=True)
        if why.startswith("halted"):
            time.sleep(5)   # not round again at once, should it halt at every boot
        return why

    def ended_by_itself(self, boot: subprocess.Popen) -> str | None:
        """How a boot whose control port has gone ended, waited for, as its
        port closes a moment before it ends; None for one that has not."""
        try:
            boot.wait(STOPS_WITHIN)
        except subprocess.TimeoutExpired:
            return None
        return "restarted" if boot.returncode == RESET else halted(boot.returncode)

    def boot_port(self) -> int:
        """The control port a boot is given: a free one, named in DIR/control-port."""
        return free_port()

    def device_seconds(self) -> float | None:
        return stub_server.device_time(self.control.ask("status")) if self.control else None

    def stop_boot(self, boot: subprocess.Popen) -> bool:
        """The boot switched off (power off), its flash as it is; killed if it
        does not end. Whether it was."""
        killed = False
        if boot.poll() is None and self.control is not None:
            try:
                self.control.ask("power off")
            except OSError:
                pass
        try:
            boot.wait(STOPS_WITHIN)
        except subprocess.TimeoutExpired:
            boot.kill()
            boot.wait()
            killed = True
        if self.control is not None:
            self.control.close()
        return killed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--tap", default="tap0")
    parser.add_argument("--own-tap", help="a station on the device's own network, its traffic on this TAP device")
    parser.add_argument("--prepare", action="store_true", help="only make the flash, the first time")
    parser.add_argument("--wifi-security", metavar="KIND",
                        help="what the home access point advertises: bekensim's --wifi-security, which checks it")
    args = parser.parse_args(argv)
    emulated = Device(args.state, args.tap, args.own_tap, args.wifi_security)
    if args.prepare:
        emulated.prepare()
        return 0

    def stop(*_):
        emulated.stopping = True
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    emulated.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
