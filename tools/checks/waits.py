"""The wait for a device to answer, written once: wait_until asks a probe
again and again, a pause apart, until it gives something or the wait is
over. Every "wait for the device to come back" loop is one of these, each
with its own probe and budget. Waiting from a shell for a process to end, a
file or a line in a log is tools/repo/wait_until.py instead.
"""

from __future__ import annotations

import time
from typing import Callable, TypeVar

T = TypeVar("T")


def wait_until(probe: Callable[[float], T | None], within: float, every: float, *,
               clock: Callable[[], float] | None = None, first: float = 0.0,
               pause: Callable[[float], None] | None = None) -> T | None:
    """What probe(waited) first gives that is not None - `waited` the seconds
    since the wait began - asked every `every` seconds until `within` has
    passed, and always once; None where it gave nothing by then. `first`
    seconds are paused before the first ask, for a device that only starts
    to go once asked. `clock` is time.monotonic, or one that leaves out time
    spent elsewhere (get_device_key.own_time); `pause` is time.sleep, or one
    that watches something else meanwhile."""
    now = clock or time.monotonic
    rest = pause or time.sleep
    began = now()
    if first:
        rest(first)
    while True:
        waited = now() - began
        found = probe(waited)
        if found is not None:
            return found
        if now() - began >= within:
            return None
        rest(every)
