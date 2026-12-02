"""The air around a device in an emulator, as its access points see it: the
home network's router, and a station on the device's own network - the
person's computer, joining the network the device raises when it cannot
reach its home one, or leaving it.

One interface (AccessPoint) for every engine to offer, so a check or a suite
drives it the same way whichever runs the device ("One access point, two
engines"):

- bekensim, the ESP8266's and the Beken emulator's engine: its control
  port's `router` and `station` commands (tools/bekensim/patches/0017 and
  0031), BekensimAccessPoint.
- The Espressif emulator's QEMU (lcgamboa's fork): its access point is the
  home network, and its own station joins the device's network as soon as it
  is on the air, and stays (lcgamboa/qemu #15), with no command to switch the
  router or take the station off yet; offering this interface is what it
  would take for the same checks to run there.
"""

from __future__ import annotations

from typing import Callable, Protocol


class AccessPoint(Protocol):
    # How many times the device's platform surveys the home network's access
    # points for a try at it that joins: once for the ESP8266's one access
    # point (plat_wifi_scan answering from the survey plat_wifi_home made),
    # or None where the platform makes no survey of its own to count.
    surveys: int | None

    def router(self, on: bool) -> None:
        """The home network's router on the air, or off it."""

    def station_join(self) -> None:
        """The station joins the device's own network afresh, as a computer
        does when the network is chosen from its Wi-Fi list."""

    def station_leave(self) -> None:
        """It leaves, as a computer taken back to another network: the device
        sees its station go, and the station only hears the network."""

    def station_heard(self) -> str | None:
        """The name of the device's own network while the station hears it."""

    def station_mac(self) -> str | None:
        """The station's MAC, or None where there is no station."""


class AccessPointError(RuntimeError):
    """The engine did not do what it was asked of its access points."""


class BekensimAccessPoint:
    """bekensim's access points, through `ask`: a line to its control port,
    and its answer back (beken-emu.sh's and esp8266-emu.sh's control)."""

    def __init__(self, ask: Callable[[str], str], surveys: int | None = None) -> None:
        self.ask = ask
        self.surveys = surveys

    def _do(self, command: str) -> None:
        answer = self.ask(command)
        if answer.strip() != "ok":
            raise AccessPointError(f"{command}: {answer.strip()}")

    def router(self, on: bool, password: str | None = None) -> None:
        """`password`, where given, named as it comes back on the air: bekensim's
        plain `router on` keeps the last it was given, and a new one restarts it."""
        self._do(("router on " + password if password else "router on") if on else "router off")

    def station_join(self) -> None:
        self._do("station join")

    def station_leave(self) -> None:
        self._do("station leave")

    def station(self) -> dict[str, str]:
        """What `station` answers: joining (0 or 1), its mac and the network
        it hears (the rest of the line, empty for none), or {} for no
        station."""
        answer = self.ask("station").strip()
        if not answer.startswith("ok "):
            return {}
        words, _, network = answer[3:].partition(" network=")
        return {**dict(word.split("=", 1) for word in words.split() if "=" in word), "network": network}

    def station_heard(self) -> str | None:
        return self.station().get("network") or None

    def station_mac(self) -> str | None:
        return self.station().get("mac") or None
