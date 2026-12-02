"""The emulated Beken device's state folder, and what a boot of it follows
there: its flash, its power switch, its home Wi-Fi's router, the station on
its own network, and why a boot ends. device_bekensim.py's Device runs it on
bekensim, giving the hooks at the end of Device on bekensim's control port.
Standard library only: no emulator here.
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent), str(HERE.parents[2])]   # the emulator's modules, the Beken tools, the checkout
import stage_apply  # noqa: E402
import stock_cloud  # noqa: E402
from tools.repo import access_point  # noqa: E402  (the record of the networks it put out)

SSID, PASSWORD = stock_cloud.SSID, stock_cloud.PW
# Whose board it is (board.py): the dump's, or the device's whose flash it
# starts from (AUTOFLASH_BEKEN_EMU_FLASH_DEVICE, beken-emu.sh).
KIND = os.environ.get("AUTOFLASH_BEKEN_EMU_FLASH_DEVICE") or "sonoff-s61"
# The home access point's MAC.
PEER_MAC = b"\x02\x00\x00\x00\x00\x01"
# The device's time held to the wall's (DEVICE_WALL_CLOCK=0 lets it run
# free, to compare): bekensim's --hold-clock.
WALL_CLOCK = os.environ.get("DEVICE_WALL_CLOCK", "") != "0"
# The state folder's file naming the boot's control port, while it runs:
# where the stub asks the device's time (cloud_stub.py), each TLS handshake
# timed by it.
CONTROL_PORT = "control-port"
# How often net.log has the device's time beside the wall's, in wall seconds.
CLOCK_LOG_EVERY = 60.0
# How often a boot is looked at (its power, its router, the air, a restart),
# in seconds.
LOOK_EVERY = 0.5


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
    """The device's state folder and what it follows there; the hooks at the
    end are the emulator's (device_bekensim.py)."""

    def __init__(self, state: Path, tap: str, own_tap: str | None = None, home: tuple[str, str] | None = None):
        self.state, self.tap, self.own_tap = state, tap, own_tap
        # The home Wi-Fi's name and password as it began: the Beken emulator's
        # (home_wifi.py), or another's (the ESP8266 emulator's flash.py --home-wifi).
        self.ssid, self.password = home or (SSID.decode(), PASSWORD.decode())
        self.flash_path = state / "flash.bin"
        self.power_path = state / "power"
        self.router_path = state / "router"
        self.air = state / "air"
        self.networks = access_point.NetworksPutOut.for_state(state)
        self.router_was: tuple[bool, str] | None = None
        self.joins_path = state / "joins"
        self.joins_was: str | None = None
        self.stopping = False
        self.netlog = NetLog(state / "net.log")

    def prepare(self) -> None:
        """The flash, the first time: the dump with the Wi-Fi in its store."""
        if self.flash_path.exists():
            return
        flash = bytearray(Path(stock_cloud.DUMP).read_bytes())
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
        return on, (words[1].strip() if on and len(words) > 1 else self.password)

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
            write(self.air / "home", self.ssid + "\n")
        else:
            (self.air / "home").unlink(missing_ok=True)
        self.router_was = now

    def follow_air(self) -> None:
        """DIR/air/network: the device's own network's name while the station
        hears it, and gone when it does not; DIR/air/networks_put_out, each
        network it put out that the station heard since the emulator started
        (access_point.NetworksPutOut); and
        the station on it while the computer is (DIR/joins), joined afresh
        each time the computer joins."""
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
        self.networks.heard(heard)
        network = self.air / "network"
        if heard:
            write(network, heard + "\n")
        else:
            network.unlink(missing_ok=True)

    def watch(self) -> str:
        """Why the boot ends, looked at every LOOK_EVERY seconds once the router
        and the air are followed: stopped, switched off, restarted or halted,
        the first of them that holds, in that order. (device_bekensim.py's
        hooks raise OSError following them once bekensim has gone.) Each look
        follows the air before it asks why the boot would end, so the last
        look before a boot is stopped hears what came on the air since the
        one before: a boot switched off or stopped runs until run_once stops
        it, and its station still hears a network then (bekensim's holds one
        3 s after its last beacon). A boot that ends by itself has taken its
        station with it."""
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

    # The emulator's own (device_bekensim.py).

    def switch_router(self, on: bool, password: str, renewed: bool) -> None:
        """The access point on the air with `password`, or off it; `renewed`,
        a new password, restarting it."""
        raise NotImplementedError

    def station_join(self, joining: bool, again: bool) -> None:
        """The station joining the device's own network, or leaving it."""
        raise NotImplementedError

    def heard(self) -> str | None:
        """The device's own network's name while the station hears it."""
        raise NotImplementedError

    def reset_seen(self) -> bool:
        raise NotImplementedError

    def still_running(self) -> bool:
        raise NotImplementedError

    def device_seconds(self) -> float | None:
        """The device's time, for the [clock] line; None where the emulator
        logs it itself."""
        return None
    def run(self) -> None:
        self.prepare()
        # The networks put out, as long as the router's DHCP log: from this start.
        self.networks.clear()
        ended = None   # how the last boot ended, as run_once said it
        while not self.stopping:
            if not self.powered():
                if ended not in (None, "switched off"):
                    # Switched off as the boot ended by itself - the firmware
                    # restarting, as ESPHome does once updated: off all the
                    # same, and said, as the fault suites wait for it.
                    print("[device] switched off; its flash is kept", flush=True)
                ended = "switched off"
                time.sleep(0.5)
                continue
            ended = self.run_once()
