"""An update the local stub offers a device, as eWeLink offers its latest
firmware: its version and its files by the names eWeLink gives them. Kept
apart from firmware.py, which makes one for an Espressif device, so the
Beken stub (tools/beken/emulator/cloud_stub.py) takes it with nothing else.
"""

from __future__ import annotations

from dataclasses import dataclass

FILE_NAME = "user1.bin"
# An ESP8266's update is two files, each linked for one of its two app slots:
# the device fetches the one for the slot it is not running from.
OTHER_SLOT_NAME = "user2.bin"
# Where an ESP8266's update is offered from a folder (firmware.read_slots),
# the file naming the version its two files are in.
VERSION_NAME = "version"


@dataclass(frozen=True)
class Update:
    version: str
    data: bytes
    other_slot: bytes | None = None   # an ESP8266's user2.bin, `data` its user1.bin

    def files(self) -> dict[str, bytes]:
        """Each file the update is, by the name eWeLink gives it."""
        return {FILE_NAME: self.data, **({OTHER_SLOT_NAME: self.other_slot} if self.other_slot is not None else {})}
