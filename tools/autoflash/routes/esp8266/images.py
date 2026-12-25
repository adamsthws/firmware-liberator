"""The ESP8266 helper a device is sent, as its build made it
(firmware/helper/esp8266/build.sh): one source linked three times, each link
an `ea` image boot.bin starts - user1.bin and user2.bin, which Sonoff's own
updater writes into whichever app slot it is not running from, and high.bin,
which only the helper writes - and the build's record of them, build.json:
the helper's version, and each file's link, size and SHA-256. Every place
and size is read from that record, and each file is checked against it and
as boot.bin will take it, before anything is sent.

A run sends the build published in artifacts/, each file checked against
firmware.json, which pins it under espressif.esp8266.bridge as build.json
records it (tools/repo/update_firmware.py esp8266 bridge). HELPER_BUILD names
a build of your own instead, as build.sh wrote it, for working on the helper
before it is published.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from tools.autoflash import plans, run_record
from tools.autoflash.errors import Abort
from tools.autoflash.runs import ROOT
from tools.espressif import chips, esp8266_boot, esp8266_image

# A build of your own to send in place of the published one: the folder
# build.sh wrote, holding build.json.
HELPER_BUILD = "AUTOFLASH_ESP8266_HELPER_BUILD"
RECORD = "build.json"
# The links, by the file each is built into; and user1's as eboot starts it,
# an e9 image, which Tasmota or ESPHome takes as its own update on the way
# back to Sonoff's firmware (routes/esp8266/sonoff.py).
USER1, USER2, HIGH, USER1_E9 = "user1.bin", "user2.bin", "high.bin", "user1-e9.bin"
# Each kind's flash, by its Kind.layout: the size map boot.bin reads from
# sector 0's header, and with it where user2 and the SDK's parameters are:
# size map 2, 1 MB, the one the probe was run on (esp8266_boot.PROBE_SIZE_MAP);
# and size map 4, 4 MB, which moves the parameters to its own end and nothing
# else, so the installer's links are the same.
LAYOUTS = {"esp8266-1m": esp8266_boot.layout_of(2), "esp8266-4m": esp8266_boot.layout_of(4)}
# The one Tasmota and ESPHome are built for, on every device: whatever its
# flash's size, their SDK keeps its parameters at the end of the first megabyte.
BUILT_FOR = LAYOUTS["esp8266-1m"]
# The helper's layout (firmware/helper/esp8266/main/layout_esp8266.h, a test
# keeps them alike): where its run's record begins, which every link ends
# before, and the most a user link's image may be, past which on user1 the
# high link starts.
RECORD_AT = 0xF5000
LINK_MOST = 0x50000
# The longest user1's e9 image may be: started by eboot, the installer reads
# its Wi-Fi from the sector past that image only where it ends a sector short
# of LINK_MOST (the helper's layout_startup), so it is sent no longer.
E9_MOST = LINK_MOST - plans.SECTOR
# Where its tail - the record, then its Wi-Fi sector - ends (TAIL_END).
TAIL_END = RECORD_AT + run_record.SIZE + plans.SECTOR


@dataclass(frozen=True)
class Link:
    """One link of the helper: the file it is built into, where it is linked
    to start, and its bytes."""
    file: str
    at: int
    data: bytes


@dataclass(frozen=True)
class Build:
    """The helper's build: its version, its links by file, and where the
    links must end (the run's record past it)."""
    version: str
    links: dict[str, Link]
    links_end: int

    def link(self, at: int) -> Link:
        """The user link built to start at `at` (USER1 or USER2's)."""
        return next(link for link in self.links.values() if link.at == at and link.file != HIGH)


def installable(title: str, image: bytes) -> None:
    """`image` as boot.bin starts it from a user slot or by address: an `ea`
    image (ea 04), its last word the CRC-32 the SDK's tools seal it with
    (esp8266_image.sealed). PlanError otherwise: one boot.bin would not load
    would be tried, then passed over, and sit there."""
    if image[:2] != b"\xea\x04" or esp8266_image.sealed(image) != image:
        raise plans.PlanError(f"{title} is not an image boot.bin takes: no ea header, or its CRC-32 is not sealed")


def build(layout: esp8266_boot.Layout) -> Build:
    """The helper's build: the one HELPER_BUILD names, or else the one
    published (published). Checked as checked says: refused (Abort) before
    anything is sent where it is not as it must be."""
    where = os.environ.get(HELPER_BUILD)
    if not where:
        return published(layout)
    folder = Path(where)
    try:
        record = json.loads((folder / RECORD).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise Abort(f"the ESP8266 installer's build in {folder} cannot be used: {exc}") from exc
    return checked(record, lambda name: folder / name, RECORD, layout, f"build in {folder}")


def published(layout: esp8266_boot.Layout) -> Build:
    """The build published in artifacts/, as firmware.json pins it: its
    record, each file's link, size and SHA-256, under the ESP8266's bridge."""
    pin = chips.ESP8266.pins.get("bridge")
    if not pin:
        raise Abort(f"no installer image is published for the ESP8266 (artifacts/firmware.json): set {HELPER_BUILD} "
                    "to the folder firmware/helper/esp8266/build.sh wrote")
    try:
        record = {"version": pin["version"], "links_end": pin["links_end"],
                  "files": [{"file": name, **{key: entry[key] for key in ("link", "size", "sha256")}}
                            for name, entry in pin["files"].items()]}
    except (KeyError, TypeError, AttributeError) as exc:
        raise Abort(f"artifacts/firmware.json's ESP8266 installer cannot be used: no {exc}") from exc
    return checked(record, lambda name: ROOT / pin["files"][name]["file"], "firmware.json", layout,
                   "published build")


def checked(record: dict, path_of: Callable[[str], Path], pinned_by: str, layout: esp8266_boot.Layout,
            what: str) -> Build:
    """The build `record` (build.json's form) says, each file read from
    `path_of` its name and checked against the record (`pinned_by` names it)
    and as boot.bin takes it (installable), user1's and user2's links the
    layout's slots, the links ending before the run's record (RECORD_AT) and
    the high one past user1's helper (LINK_MOST), user1's e9 image no longer
    than E9_MOST: refused (Abort) otherwise,
    before anything is sent. `what` names the build in a refusal."""
    try:
        links = {}
        for entry in record["files"]:
            data = path_of(entry["file"]).read_bytes()
            if len(data) != entry["size"] or hashlib.sha256(data).hexdigest() != entry["sha256"]:
                raise Abort(f"{entry['file']} is not the file {pinned_by} records: refusing to send it")
            links[entry["file"]] = Link(entry["file"], int(entry["link"], 16), data)
        version, links_end = str(record["version"]), int(record["links_end"], 16)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise Abort(f"the ESP8266 installer's {what} cannot be used: {exc}") from exc
    found = Build(version, {name: links[name] for name in (USER1, USER2, HIGH, USER1_E9) if name in links}, links_end)
    if not {USER1, USER2, HIGH} <= found.links.keys():
        raise Abort(f"the ESP8266 installer's {what} cannot be used: it lacks a link, having "
                    f"{', '.join(links)}")
    if (found.links[USER1].at, found.links[USER2].at) != (esp8266_boot.USER1, layout.user2):
        raise Abort(f"the ESP8266 installer's {what} cannot be used: its user links are not where Sonoff's updater "
                    "writes them")
    if found.links_end > RECORD_AT:
        raise Abort(f"the ESP8266 installer's {what} cannot be used: its links end at 0x{found.links_end:x}, past "
                    f"the run's record at 0x{RECORD_AT:x}")
    if found.links[HIGH].at < esp8266_boot.USER1 + LINK_MOST:
        raise Abort(f"the ESP8266 installer's {what} cannot be used: its high link at 0x{found.links[HIGH].at:x} is "
                    f"not past user1's, which may reach 0x{esp8266_boot.USER1 + LINK_MOST:x}")
    e9 = found.links.get(USER1_E9)
    if e9 and len(e9.data) > E9_MOST:
        raise Abort(f"the ESP8266 installer's {what} cannot be used: its {USER1_E9} is {len(e9.data):,} bytes, over "
                    f"the {E9_MOST:,} past which the installer eboot starts would not find its Wi-Fi sector")
    for link in (found.links[name] for name in (USER1, USER2, HIGH)):
        try:
            installable(link.file, link.data)
        except plans.PlanError as exc:
            raise Abort(str(exc)) from exc
    return found
