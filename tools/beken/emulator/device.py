#!/usr/bin/env python3
"""The emulated Beken device: on until switched off, through every firmware it
is converted to and back, as beken-emu.sh device runs it (device-net.sh).

    python device.py --state DIR [--tap tap0] [--own-tap tap1]

Its flash is DIR/flash.bin: the public dump the first time, with the home
Wi-Fi's details added to its store, as a device provisioned in the app has
them; from then on what the device left there. Each boot starts from the
bootloader, which applies an image waiting in the download slot as a real
device's does, and every restart the firmware asks for is a boot of its own,
from the flash as it was left.

Sonoff's firmware needs the emulator's help to come online
(cloud_online.StockHooks), at places found in the app that starts
(stock_points.py): an app they cannot be found in is another firmware, which
is left alone.

Its board (board.py) gives it a power meter, which measures a load while
the relay is on, and its button, held down while DIR/buttons names its pin
(tools/repo/emulator_buttons.py).

DEVICE_TRACE=ADDR,ADDR (hex) logs each call there to the serial output.
DEVICE_WALL_CLOCK=0 lets the device's time run ahead of the wall's
(hold_to_wall).

The power switch is DIR/power: "off" stops the device and keeps its flash,
"on" starts it again (beken-emu.sh power). The home Wi-Fi's access point is
switched by DIR/router, read as the device runs (beken-emu.sh router): "off"
takes it off the air, "on" brings it back, "on PASSWORD" with another
password, as a router given a new one - a device on the old one cannot join.

With --own-tap, a station is on the air too, joining the network the device
raises of its own (ESPHome's when it cannot join the home one), its traffic
on that TAP device: the computer's Wi-Fi there (computer/bin/wifi). What the
station sees is written to DIR/air/: `network`, the name of the device's own
network while it is on the air, and `station`, the MAC the computer takes
there; and `home`, the home Wi-Fi's name while its access point is on. Each
time the computer joins that network or goes home it writes DIR/joins (`wifi
join`, `wifi home`): the station joins it only while the computer is on it,
afresh at each join, as a laptop does when its network is chosen (one it had
joined earlier may have been raised again since, forgetting it), and leaves
it when the computer goes home. It hears it all the while, as a laptop lists
a network it is not on; a device has a client on its network only while one
has joined it. The
serial output is DIR/serial.log, and what the emulator's Wi-Fi and network
did - each peer joining, a lease, a frame refused - DIR/net.log.
"""
from __future__ import annotations

import argparse
import os
import signal
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent), str(HERE.parents[2])]   # the emulator's modules, the Beken tools, the checkout
import board  # noqa: E402
import cloud_online  # noqa: E402  (needs the emulator image)
import stage_apply  # noqa: E402
import stock_points  # noqa: E402
from src.emulator import SLOW_TICK_INSNS, SLOW_TICK_MS  # noqa: E402  (the device's clock)
from src.main import build_emulator  # noqa: E402
from unicorn import UC_HOOK_CODE  # noqa: E402
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3  # noqa: E402

SSID, PASSWORD = cloud_online.SSID, cloud_online.PW
APP_ENTRY = stock_points.APP_BASE
# Whose board it is (board.py): the dump's, or the device's whose flash it
# starts from (AUTOFLASH_BEKEN_EMU_FLASH_DEVICE, beken-emu.sh).
KIND = os.environ.get("AUTOFLASH_BEKEN_EMU_FLASH_DEVICE") or "sonoff-s61"
PEER_MAC = b"\x02\x00\x00\x00\x00\x01"
# The computer's Wi-Fi on the device's own network: the station's MAC, which the
# computer's end of that network takes (DIR/air/station).
STATION_MAC = b"\x02\x00\x00\x00\x00\x02"

# The device's time is the emulator's count of instructions, not the wall's.
# Busy, the emulated CPU runs slower than the chip; idle, the emulator skips
# the firmware's idle loop, and its time ran up to five times the wall's while
# the firmware waited: ESPHome's five minutes of safe mode were over in one.
# So it is held to the wall's (DEVICE_WALL_CLOCK=0 lets it run free, to compare):
# never ahead of it, and once behind, after a busy stretch, catching up no more
# than CATCH_UP seconds, as a chip's would not have fallen behind at all.
WALL_CLOCK = os.environ.get("DEVICE_WALL_CLOCK", "") != "0"
CATCH_UP = 1.0
# The least the device's time is held back by at once, in seconds: a sleep
# for each 0.2 ms chunk would cost more than the chunk.
HOLD_AT_LEAST = 0.01
# How often net.log has the device's time beside the wall's, in wall seconds.
CLOCK_LOG_EVERY = 60.0
# How often a boot is looked at (its power, its router, the air, a restart),
# in seconds.
LOOK_EVERY = 0.5


def trace(mu, address: int) -> None:
    """Log each call at `address` (DEVICE_TRACE): its first four arguments - as
    strings where they point at one - and where it returns to."""
    def text(value: int) -> str:
        try:
            raw = bytes(mu.mem_read(value, 32)).split(b"\0")[0]
        except Exception:
            return "%#x" % value
        return repr(raw.decode()) if raw and all(32 <= c < 127 for c in raw) else "%#x" % value

    def called(uc, at, size, user):
        args = [text(uc.reg_read(r)) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)]
        print("[trace] %#x(%s) from %#x" % (at, ", ".join(args), uc.reg_read(UC_ARM_REG_LR)), flush=True)
    mu.hook_add(UC_HOOK_CODE, called, None, address, address)


def hold_to_wall(emu, seconds_per_insn: float, log, hold: bool = True, clock=time.monotonic,
                 sleep=time.sleep) -> None:
    """Wire the wall's time into `emu`'s pacing, between each chunk of
    instructions (as board.attach does): the device's time held to it while
    `hold` (WALL_CLOCK), and both logged every CLOCK_LOG_EVERY seconds, from
    the boot on."""
    pacing = emu._pacing
    started = None      # (the device's time, the wall's) at the first chunk
    held = None         # the same, moved on as the device falls behind for good
    logged = 0.0

    def paced(state):
        nonlocal started, held, logged
        pacing(state)
        device, wall = state.insn_count * seconds_per_insn, clock()
        if started is None:
            started = held = (device, wall)
            logged = wall
        ahead = (device - held[0]) - (wall - held[1])
        if hold and ahead >= HOLD_AT_LEAST:
            sleep(ahead)
        elif ahead < -CATCH_UP:
            held = (held[0], held[1] - ahead - CATCH_UP)
        if wall - logged >= CLOCK_LOG_EVERY:
            logged = wall
            log("[clock] the device's time %.1f s, the wall's %.1f s" % (device - started[0], wall - started[1]))

    emu._pacing = paced


class NetLog:
    """The emulator's Wi-Fi and network lines, to a file as they come, each
    timed: kept in memory, a long run's grew without end."""

    def __init__(self, path: Path):
        self.file = open(path, "a", encoding="utf-8", buffering=1)

    def append(self, line: object) -> None:
        self.file.write("%s %s\n" % (time.strftime("%H:%M:%S"), line))


def write(path: Path, text: str) -> None:
    """`path` holding `text`, whole for any reader at any moment."""
    part = path.with_suffix(".part")
    part.write_text(text, encoding="utf-8")
    os.replace(part, path)


class Device:
    """The device's state folder and what it follows there, for both engines:
    this one's on the Python emulator, and device_bekensim.py's, which gives
    the hooks (switch_router to device_seconds) its own way."""

    def __init__(self, state: Path, tap: str, own_tap: str | None = None):
        self.state, self.tap, self.own_tap = state, tap, own_tap
        self.flash_path = state / "flash.bin"
        self.power_path = state / "power"
        self.router_path = state / "router"
        self.air = state / "air"
        self.home = self.station = None   # the access point, and the station on the device's own network
        self.emu = self.thread = None     # the boot running, and its thread
        self.resets = 0                   # its emulator's resets as it started
        self.router_was: tuple[bool, str] | None = None
        self.joins_path = state / "joins"
        self.joins_was: str | None = None
        self.stopping = False
        self.netlog = NetLog(state / "net.log")

    def prepare(self) -> None:
        """The flash, the first time: the dump with the Wi-Fi in its store."""
        if self.flash_path.exists():
            return
        flash = bytearray(Path(cloud_online.DUMP).read_bytes())
        stage_apply.stage(flash, None, {"wifi-ssid": SSID, "wifi-pass": PASSWORD})
        part = self.flash_path.with_suffix(".part")
        part.write_bytes(flash)
        os.replace(part, self.flash_path)

    def powered(self) -> bool:
        try:
            return self.power_path.read_text(encoding="utf-8").strip() != "off"
        except OSError:
            return True

    def router(self) -> tuple[bool, str]:
        """Whether the home Wi-Fi's access point is on, and its password."""
        try:
            words = self.router_path.read_text(encoding="utf-8").split(maxsplit=1)
        except OSError:
            words = []
        on = not words or words[0] != "off"
        return on, (words[1].strip() if on and len(words) > 1 else PASSWORD.decode())

    def follow_router(self) -> None:
        """The access point as DIR/router has it, once the boot has it on the
        air: off the air, or on with its password (switch_router)."""
        now = self.router()
        if now == self.router_was:
            return
        on, password = now
        if self.router_was is not None:
            print("[device] the home Wi-Fi is %s" % (("on, its password " + repr(password)) if on else "off"),
                  flush=True)
        self.switch_router(on, password, self.router_was is not None and on and password != self.router_was[1])
        if on:
            write(self.air / "home", SSID.decode() + "\n")
        else:
            (self.air / "home").unlink(missing_ok=True)
        self.router_was = now

    def follow_air(self) -> None:
        """DIR/air/network: the device's own network's name while the station
        hears it, and gone when it does not; and the station on it while the
        computer is (DIR/joins), joined afresh each time the computer joins."""
        if not self.own_tap:
            return
        try:
            joins = self.joins_path.read_text(encoding="utf-8")
        except OSError:
            joins = ""
        if joins != self.joins_was:
            self.station_join(joins.startswith("join"), self.joins_was is not None)
        self.joins_was = joins
        heard = self.heard()
        network = self.air / "network"
        if heard:
            write(network, heard + "\n")
        else:
            network.unlink(missing_ok=True)

    def watch(self) -> str:
        """Why the boot ends, looked at every LOOK_EVERY seconds once the router
        and the air are followed: stopped, switched off, restarted or halted,
        the first of them that holds, in that order. (An engine whose device
        has gone may raise OSError following them: device_bekensim.py's.)"""
        logged = started = time.monotonic()
        while True:
            time.sleep(LOOK_EVERY)
            self.follow_router()
            self.follow_air()
            if self.stopping:
                return "stopped"
            if not self.powered():
                return "switched off"
            if self.reset_seen():
                return "restarted"
            if not self.still_running():
                return "halted"
            if time.monotonic() - logged >= CLOCK_LOG_EVERY:
                logged = time.monotonic()
                seconds = self.device_seconds()
                if seconds is not None:
                    self.netlog.append("[clock] the device's time %.1f s, the wall's %.1f s"
                                       % (seconds, logged - started))

    # Each engine's own: here the Python emulator's, in-process.

    def switch_router(self, on: bool, password: str, renewed: bool) -> None:
        """The access point on the air with `password`, or off it. A new one
        (`renewed`) restarts it, as a router's does: every device joined to it
        has to join again."""
        if renewed:
            self.home.set_on_air(False)
        self.home.passphrase = password
        self.home.set_on_air(on)

    def station_join(self, joining: bool, again: bool) -> None:
        """The station joining the device's own network, or leaving it: afresh
        on a join after the first look, as a computer forgets it."""
        self.station.set_joining(joining)
        if joining and again:
            self.station.device_reset()

    def heard(self) -> str | None:
        """The device's own network's name while the station hears it."""
        bss = self.station.bss
        return bss["ssid"] if bss is not None else None

    def reset_seen(self) -> bool:
        return self.emu.reset_count != self.resets

    def still_running(self) -> bool:
        return self.thread.is_alive()

    def device_seconds(self) -> float | None:
        """The device's time, for the [clock] line; None where the engine logs
        it itself (hold_to_wall, here)."""
        return None

    def save(self, emu) -> None:
        flash = bytes(emu.physical_flash if emu.physical_flash is not None else emu.raw_flash)
        part = self.flash_path.with_suffix(".part")
        part.write_bytes(flash)
        os.replace(part, self.flash_path)

    def stock_points(self, flash: bytes):
        """Where the help goes in the app `flash` holds, as the bootloader has
        just left it, or None if that is another firmware than Sonoff's."""
        try:
            return stock_points.find(stock_points.app_of_flash(flash))
        except stock_points.PointError as exc:
            self.netlog.append("[device] no help for this app: %s" % exc)
            return None

    def boot(self):
        emu = build_emulator(str(self.flash_path), chip="BK7238", with_boot=True, only_uart=True,
                             save_decrypted=False, wifi=True, log=self.netlog.append)
        emu.flash_writethrough = True
        emu.setup()
        board.attach(emu, KIND, state=self.state)
        hold_to_wall(emu, SLOW_TICK_MS / 1000 / SLOW_TICK_INSNS, self.netlog.append, WALL_CLOCK)
        emu.net_sink = self.netlog.append
        self.home = emu.attach_wifi_peer(role="ap", ssid=SSID.decode(), passphrase=PASSWORD.decode(), channel=1,
                                         peer_mac=PEER_MAC, tap=self.tap)
        self.router_was = None
        self.air.mkdir(exist_ok=True)
        self.follow_router()
        self.joins_was = None
        if self.own_tap:
            self.station = emu.attach_wifi_peer(role="sta", channel=1, peer_mac=STATION_MAC, tap=self.own_tap)
            write(self.air / "station", ":".join("%02x" % b for b in STATION_MAC) + "\n")
        ca = (self.state / "ca.crt").read_bytes()
        hooks = cloud_online.StockHooks(emu, SSID, PASSWORD, ca, cloud_online.FORCE_AT, self.netlog)
        hooks.active = False

        def app_starts(mu, address, size, user):
            points = self.stock_points(bytes(emu.physical_flash if emu.physical_flash is not None else emu.raw_flash))
            hooks.active = points is not None
            if hooks.active:
                hooks.attach(points)
                hooks.boot()
            print("[device] the app starts: %s" % ("Sonoff's firmware" if hooks.active else "another firmware"),
                  flush=True)
        emu.mu.hook_add(UC_HOOK_CODE, app_starts, None, APP_ENTRY, APP_ENTRY)
        for address in filter(None, os.environ.get("DEVICE_TRACE", "").split(",")):
            trace(emu.mu, int(address, 16))
        return emu

    def run_once(self) -> None:
        """One boot, until the firmware restarts, the power goes off or the
        container stops; the flash kept as it was left."""
        emu = self.emu = self.boot()
        self.thread = threading.Thread(target=emu.run, daemon=True)
        self.thread.start()
        self.resets = emu.reset_count
        why = self.watch()
        emu.stop()
        self.thread.join(10)
        self.save(emu)
        emu.close_network()
        self.home = self.station = self.emu = self.thread = None
        (self.air / "network").unlink(missing_ok=True)
        print("[device] %s; its flash is kept" % why, flush=True)
        if why == "halted":
            time.sleep(5)   # not round again at once, should it halt at every boot

    def run(self) -> None:
        self.prepare()
        while not self.stopping:
            if not self.powered():
                time.sleep(0.5)
                continue
            self.run_once()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--tap", default="tap0")
    parser.add_argument("--own-tap", help="a station on the device's own network, its traffic on this TAP device")
    parser.add_argument("--prepare", action="store_true", help="only make the flash, the first time")
    args = parser.parse_args(argv)
    device = Device(args.state, args.tap, args.own_tap)
    if args.prepare:
        device.prepare()
        return 0

    def stop(*_):
        device.stopping = True
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    device.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
