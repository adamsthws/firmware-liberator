#!/usr/bin/env python3
"""The emulated ESP8266 device on bekensim, as esp8266-emu.sh device runs it
(tools/repo/device-net.sh): the Beken emulator's supervisor
(tools/beken/emulator/device_bekensim.py), whose state folder's rules
(device_state.py) both devices follow alike, given the ESP8266's bekensim.

    python device.py --state DIR --flash FLASH --ssid NAME --password WORD --otp-mac MAC
                     --control-port PORT [--tap tap0] [--own-tap tap1] [--wifi-security KIND]

DIR/power switches it off and on, its flash kept; DIR/router switches its home
Wi-Fi's access point off and on and gives it a new password; the station on
the device's own network (--own-tap) hears it, its name in DIR/air/network,
and joins it while DIR/joins says "join"; DIR/buttons are pressed on its
control port, the board pulling its button up (PULLED_UP). What differs
from the Beken device's is its bekensim
(command): the chip, the flash its own (FLASH, written back as the firmware
writes it, each write in DIR/flash.journal), its chip's MAC (--otp-mac), and
the one control port PORT, which esp8266-emu.sh control and its stub reach.
An ESP8266 restarts within its run, from its loader (bekensim's patch 0006),
so a boot ends only when it is switched off, stopped, or halts; and Sonoff's
firmware needs no hooks, nor its board a meter.
"""
from __future__ import annotations

import argparse
import signal
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path[:0] = [str(ROOT / "tools/beken/emulator"), str(ROOT)]
import device_bekensim  # noqa: E402  (the supervisor, its state folder's rules device_state.py's)

# The pins held high, for bekensim's sake, not the S20's hardware: bekensim
# reads an ESP8266 pin never driven, or let go (`gpio N -`), as low, whatever
# pull-up the firmware sets, where a real board's pull-ups hold it high. So
# GPIO0, which every ESP8266 board pulls up, and the S20's button: Tasmota and
# Sonoff's 3.8.2 on an emulated S20 saw no press of a button let go so, nor of
# the first after one driven high as the boot's buttons were first followed
# (seen 2 December 2026). They are held high from power-on (bekensim's
# --gpio-input), and a button let go is driven high.
PULLED_UP = (0,)


class Device(device_bekensim.Device):
    """device_bekensim.Device, its bekensim the ESP8266's."""

    def __init__(self, state: Path, flash: Path, home: tuple[str, str], otp_mac: str, control_port: int,
                 tap: str = "tap0", own_tap: str | None = None, wifi_security: str | None = None):
        super().__init__(state, tap, own_tap, wifi_security, home)
        self.flash_path, self.otp_mac, self.control_port = flash, otp_mac, control_port

    def prepare(self) -> None:
        """Nothing to make: esp8266-emu.sh device puts the flash in place."""
        if not self.flash_path.exists():
            raise SystemExit(f"{self.flash_path}: no flash (esp8266-emu.sh device copies the test flash there)")

    def boot_port(self) -> int:
        return self.control_port

    def command(self, port: int) -> list[str]:
        _, password = self.router()
        command = [device_bekensim.BEKENSIM, str(self.flash_path), "-chip", "ESP8266", "--with-boot", "--only-uart",
                   "--flash-persist", "--flash-journal", str(self.state / "flash.journal"), "--wifi",
                   "--wifi-peer", "ap", "--wifi-ssid", self.ssid, "--wifi-pass", password, "--net-tap", self.tap,
                   "--control", str(port), "--otp-mac", self.otp_mac]
        for pin in PULLED_UP:
            command += ["--gpio-input", "%d:1" % pin]
        return command + self.air_and_clock()

    def follow_buttons(self, control: device_bekensim.Control, follower, now: float) -> None:
        """The buttons file's pins pressed and let go, as the Beken board's
        are, but let go to high: the board's pull-up (PULLED_UP)."""
        follower.follow(now, lambda pin: control.ask("gpio %d 0" % pin), lambda pin: control.ask("gpio %d 1" % pin))

    def write_hooks(self) -> None:
        """None: Sonoff's ESP8266 firmware comes online at its stub by itself."""

    def write_board(self) -> None:
        """None: the ESP8266 devices emulated have no meter for bekensim to model."""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--flash", type=Path, required=True)
    parser.add_argument("--ssid", required=True, help="the home Wi-Fi's name")
    parser.add_argument("--password", required=True, help="its password, as it begins")
    parser.add_argument("--otp-mac", required=True, help="the chip's own MAC (flash.py --otp-mac)")
    parser.add_argument("--control-port", type=int, required=True)
    parser.add_argument("--tap", default="tap0")
    parser.add_argument("--own-tap", help="a station on the device's own network, its traffic on this TAP device")
    parser.add_argument("--wifi-security", metavar="KIND",
                        help="what the home access point advertises: bekensim's --wifi-security, which checks it")
    args = parser.parse_args(argv)
    emulated = Device(args.state, args.flash, (args.ssid, args.password), args.otp_mac, args.control_port,
                      args.tap, args.own_tap, args.wifi_security)

    def stop(*_):
        emulated.stopping = True
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    emulated.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
