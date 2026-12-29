#!/usr/bin/env python3
"""A Beken device's output pins, followed closely enough to see a pin that is on
for some tens of milliseconds: the relay of a device whose coil two pins drive
(board.py's `pull_in`). fault_suite.py's PinLooks looks every 0.15 s, too
seldom for one.

Run in the device's container, from the checkout there, it asks
bekensim's control port for the device's time, then its output pins, over and
over down one connection: about every 4 ms of the device's time, the pins read
some 2 ms after the time given, more on a busy computer. It prints each look
and ends once its input does:

    US HEX    the device's time (us) and the pins driven high, a bit for each
    -         no device to ask: switched off, or between two starts

Trace is the other end, on this computer: the process, and its looks as they
come."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable

# The control port this boot has, named afresh at each (device_state.CONTROL_PORT).
CONTROL_PORT_FILE = "/state/control-port"
NONE = "-"
# This file in the device's container, which has the checkout at /work (beken-emu.sh).
IN_CONTAINER = "/work/tools/beken/emulator/pin_trace.py"


class Trace(threading.Thread):
    """The looks at the pins of the device in `container`, while it is entered."""

    def __init__(self, container: str) -> None:
        super().__init__(daemon=True)
        self.container = container
        # (device seconds, pins high) each; None where there was no device to ask.
        self.looks: list[tuple[float, int] | None] = []

    def run(self) -> None:
        for line in self.process.stdout:
            words = line.split()
            self.looks.append((int(words[0]) / 1e6, int(words[1], 16)) if len(words) == 2 else None)

    def mark(self) -> int:
        """Now, for `since`: the last look so far."""
        return max(0, len(self.looks) - 1)

    def since(self, mark: int) -> list[list[tuple[float, int]]]:
        """The looks from `mark`'s on, a list for each start of the device's."""
        return starts(self.looks[mark:])

    def __enter__(self) -> Trace:
        self.process = subprocess.Popen(["docker", "exec", "-i", self.container, "python3", "-I", "-u", IN_CONTAINER],
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        self.process.stdin.close()
        try:
            self.process.wait(timeout=30)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        self.join()
        self.process.stdout.close()


def starts(looks: list[tuple[float, int] | None]) -> list[list[tuple[float, int]]]:
    """`looks` as a list for each start of the device's: its time begins again
    at each."""
    found: list[list[tuple[float, int]]] = [[]]
    for look in looks:
        if look is None or (found[-1] and look[0] < found[-1][-1][0]):
            found.append([])
        if look is not None:
            found[-1].append(look)
    return [each for each in found if each]


def follow(say: Callable[[str], object], ended: Callable[[], bool]) -> None:
    """Each look said, until `ended`: a device gone said once."""
    gone = False
    while not ended():
        try:
            with open(CONTROL_PORT_FILE, encoding="utf-8") as named, \
                    socket.create_connection(("127.0.0.1", int(named.read())), timeout=5) as device, \
                    device.makefile("r", encoding="utf-8") as answers:
                device.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                while not ended():
                    # One at a time: of two asked together, TCP holds the second
                    # answer back some 40 ms, until the first is acknowledged.
                    device.sendall(b"status\n")
                    at = int(field(answers.readline(), "us"))
                    device.sendall(b"outputs\n")
                    say("%d %x" % (at, int(field(answers.readline(), "high"), 16)))
                    gone = False
        except (OSError, ValueError):
            if not gone:
                say(NONE)
            gone = True
            time.sleep(0.01)


def field(answer: str, name: str) -> str:
    """The value of `name` in the control port's `answer`."""
    found = [word.partition("=")[2] for word in answer.split() if word.startswith(name + "=")]
    if not found:
        raise ValueError(f"no {name} in {answer!r}")
    return found[0]


def main() -> None:
    def until_told() -> None:
        sys.stdin.read()
        os._exit(0)
    threading.Thread(target=until_told, daemon=True).start()
    follow(lambda look: print(look, flush=True), lambda: False)


if __name__ == "__main__":
    main()
