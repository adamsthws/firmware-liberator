"""Plans: what the device is to write, for the plan phase or the helper to
carry out.

The helper (tools/espressif/helper_protocol.py) carries out a plan step by
step over HTTP, on the routes from Sonoff's firmware to ESPHome and to
Tasmota. On the routes through the interim Tasmota (the moves from a converted
device), a few phases have a hand-written Berry program each, and every other
change of firmware is a few of the same moves - check the device is laid out as
expected, write some bytes and read them back, clear a region, restart - so
each is a plan, run by one Berry program (tools/espressif/safeboot/repartition/berry/plan.be.tmpl):

- the device checks its partition table and which slot it runs from first;
- a streamed write fetches one 4 KiB block at a time from this computer,
  writes it (skipping a block already right, so a resumed plan rewrites
  nothing it finished), reads it back, and sends what it read back here to be
  compared byte for byte;
- a whole write (the bootloader, a partition table, the boot selection) is
  fetched and checked in full before its first byte is written, so nothing
  waits on the network while the device cannot start, and the old bytes are
  put back if a sector does not read back right;
- an erase clears a region and checks it is clear;
- a copy moves bytes already on the device from one place to another, each
  sector read back, then the whole compared with where it came from - for
  what this computer does not have (the device's settings, say).

Each plan's data travels to the phase server on standard input, never as a
file: some holds the Wi-Fi password (an imprinted image) or the device's own
secrets (a Sonoff backup).

Complete last, the rule every plan keeps: what a plan makes the device start
is made whole only once all it needs is in place. A plan that writes an app
into a slot first clears the app's first sector (app_steps), so from its
first write the slot holds no app that verifies; it writes that sector last
of everything the app needs - its settings, identity, PHY data, its table
where its firmware reads one elsewhere, its own partitions - and only the
boot selection after it. A plan that changes the partition table writes the
table last, for the same reason. ESP-IDF's bootloader and the helper start or
select only an app that verifies: the helper takes any that does for the
power cut's fallback as it starts (archive/bridge/main/main.c's app_main), and
whatever it is - Sonoff's firmware, ESPHome, or on the moves from a converted
device the firmware it ran - it is then whole, never one missing its
settings. So the helper needs no list of the apps it may fall back to; what
the computer restarts it into is the computer's to check
(helper.fallback_is_sonoff).
"""

from __future__ import annotations

import binascii
import hashlib
import json
import struct
from dataclasses import dataclass, field

try:
    from tools.espressif.layouts import (
        HELPER_MOST, MOVER_AT, SONOFF_DUAL_OTA, TASMOTA_APP0, TASMOTA_NVS, TASMOTA_NVS_SIZE, TASMOTA_OTADATA,
        TASMOTA_SAFEBOOT, TASMOTA_TABLE_SHA256, TASMOTA_TABLES, TEMPORARY_OTADATA, Layout, tasmota_layout)
    from tools.espressif.sonoff_identity import SECTOR_AT as IDENTITY_AT
except ModuleNotFoundError:  # run as a script from tools/
    from layouts import (  # type: ignore[no-redef]
        HELPER_MOST, MOVER_AT, SONOFF_DUAL_OTA, TASMOTA_APP0, TASMOTA_NVS, TASMOTA_NVS_SIZE, TASMOTA_OTADATA,
        TASMOTA_SAFEBOOT, TASMOTA_TABLE_SHA256, TASMOTA_TABLES, TEMPORARY_OTADATA, Layout, tasmota_layout)
    from sonoff_identity import SECTOR_AT as IDENTITY_AT  # type: ignore[no-redef]

SECTOR = 0x1000
# The layouts: Sonoff's, which the ESPHome route keeps, and Tasmota's (layouts.TASMOTA_*).
SONOFF_TABLE_SHA256 = "f63f66bbf23b9e291c7eb5dcf24be820190dacf4bf52af515d9664526a4f4daf"
TABLE_ADDRESS = 0x8000
SONOFF_OTA = (0x20000, 0x210000)
SONOFF_OTADATA = 0x1D000
SONOFF_NVS_END = SONOFF_OTADATA
OTADATA_SIZE = 0x2000
# Whole writes are held in the device's memory while they are written: by the
# Berry plan phase, and by the helper, which takes no write larger
# (WRITE_LIMIT in archive/bridge/main/main.c, kept equal by a test).
WHOLE_LIMIT = 0x10000
# A real S60TPG wrote 810 KiB, reading every block back to this computer, in
# 36 s, and stops answering after 70-90 s busy; a plan keeps well inside that.
SECONDS_PER_BYTE = 36 / 810_000
BUSY_LIMIT = 55.0

class PlanError(ValueError):
    pass


@dataclass(frozen=True)
class Write:
    """`blob[start:start + length]` to `address`, the rest of its last sector erased."""
    blob: str
    address: int
    start: int = 0
    length: int | None = None  # to the end of the blob
    whole: bool = False


@dataclass(frozen=True)
class Erase:
    address: int
    length: int


@dataclass(frozen=True)
class Copy:
    """`length` bytes already on the device, from `source` to `address`."""
    source: int
    address: int
    length: int


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def erased_sha256(length: int) -> str:
    return sha256(b"\xff" * length)


def padded(data: bytes) -> bytes:
    return data + b"\xff" * (-len(data) % SECTOR)


def head(blob: str) -> str:
    """The name of an app's first sector, written apart from the rest of it
    (app_steps), so its step has an event of its own (helper.phase)."""
    return f"{blob}_head"


def identity_steps(identity: bytes | None) -> tuple[list, dict[str, bytes]]:
    """The Sonoff identity's write, where there is one to keep (the sector
    sonoff_identity.py keeps), whole: (steps, blobs), none for None."""
    if identity is None:
        return [], {}
    if len(identity) != SECTOR:
        raise PlanError("the identity is not one sector")
    return [Write("identity", IDENTITY_AT, whole=True)], {"identity": identity}


def app_steps(blob: str, image: bytes, address: int) -> tuple[list, list, dict[str, bytes]]:
    """The steps that write the app `image`, called `blob`, at `address`,
    complete last (the module's rule): (first, last, blobs). `first` clears
    its first sector, then writes the rest of it; `last` writes that sector,
    once all the app needs is written between them."""
    if len(image) <= SECTOR:
        raise PlanError(f"{blob} is no app: it is not longer than a sector")
    return ([Erase(address, SECTOR), Write(blob, address + SECTOR, SECTOR)], [Write(head(blob), address)],
            {blob: image, head(blob): image[:SECTOR]})


@dataclass
class Plan:
    name: str                         # its step's report: plan-<name>-report.json
    title: str                        # what the progress line says it copies
    table_sha256: str                 # the layout the device must have
    # flash.current_ota() the plan phase checks the device reports; None where
    # nothing checks it - the helper, which refuses a write over its own image.
    running: int | None
    steps: list = field(default_factory=list)
    blobs: dict[str, bytes] = field(default_factory=dict)
    restart: bool = True

    # ---------------------------------------------------------------- checks
    def span(self, step: Write) -> tuple[int, int]:
        blob = self.blobs[step.blob]
        length = len(blob) - step.start if step.length is None else step.length
        return step.start, length

    def regions(self) -> list[tuple[int, int, object]]:
        found = []
        for step in self.steps:
            if isinstance(step, Write):
                _, length = self.span(step)
                found.append((step.address, step.address + len(padded(b"\0" * length)), step))
            else:
                found.append((step.address, step.address + step.length, step))
        return found

    def check(self) -> "Plan":
        if not self.name.isidentifier():
            raise PlanError(f"plan name {self.name!r} is not a plain word")
        for step in self.steps:
            if isinstance(step, Write):
                if step.blob not in self.blobs:
                    raise PlanError(f"{self.name}: no data called {step.blob}")
                start, length = self.span(step)
                if step.address % SECTOR or start % SECTOR:
                    raise PlanError(f"{self.name}: {step.blob} is not sector-aligned")
                if length <= 0 or start + length > len(self.blobs[step.blob]):
                    raise PlanError(f"{self.name}: {step.blob} slice is outside it")
                if step.whole and length > WHOLE_LIMIT:
                    raise PlanError(f"{self.name}: {step.blob} is too big to write whole")
            elif isinstance(step, Erase):
                if step.address % SECTOR or step.length % SECTOR or step.length <= 0:
                    raise PlanError(f"{self.name}: an erase is not sector-aligned")
            elif isinstance(step, Copy):
                if step.source % SECTOR or step.address % SECTOR or step.length % SECTOR or step.length <= 0:
                    raise PlanError(f"{self.name}: a copy is not sector-aligned")
            else:
                raise PlanError(f"{self.name}: unknown step {step!r}")
        regions = self.regions()
        for index, (start, end, a) in enumerate(regions):
            for later_start, later_end, b in regions[index + 1:]:
                # An app's first sector, cleared first and written last (app_steps):
                # the same sector, the erase before the write.
                cleared_first = isinstance(a, Erase) and isinstance(b, Write) and (start, end) == (later_start, later_end)
                if later_start < end and start < later_end and not cleared_first:
                    raise PlanError(f"{self.name}: {a} and {b} overlap")
        spans = sorted(regions, key=lambda region: region[0])
        if spans and (spans[0][0] < 0 or spans[-1][1] > 0x400000):
            raise PlanError(f"{self.name}: a step is outside the 4 MiB flash")
        for step in self.steps:
            if isinstance(step, Copy):
                if step.source + step.length > 0x400000:
                    raise PlanError(f"{self.name}: a copy is from outside the 4 MiB flash")
                if any(start < step.source + step.length and step.source < end
                       for start, end, _ in spans):
                    raise PlanError(f"{self.name}: a copy is from a region the plan writes")
        if self.busy_estimate() > BUSY_LIMIT:
            raise PlanError(f"{self.name}: about {self.busy_estimate():.0f} s of writing keeps the "
                            f"device busy past {BUSY_LIMIT:.0f} s; split it")
        return self

    def final_table_sha256(self) -> str:
        """The partition table the device has once the plan is done."""
        for step in self.steps:
            if isinstance(step, Write) and step.address == TABLE_ADDRESS:
                start, length = self.span(step)
                return sha256(self.blobs[step.blob][start:start + length])
        return self.table_sha256

    def busy_estimate(self) -> float:
        written = sum(self.span(step)[1] for step in self.steps if isinstance(step, Write))
        copied = sum(step.length for step in self.steps if isinstance(step, Copy))
        return (written + copied) * SECONDS_PER_BYTE

    def blocks(self) -> int:
        """4 KiB blocks fetched from this computer, for the progress line."""
        return sum(len(padded(b"\0" * self.span(step)[1])) // SECTOR
                   for step in self.steps if isinstance(step, Write))

    # ------------------------------------------------- what the device reports
    def expected(self) -> dict[str, str]:
        """What the device's report must say for each step, besides PASS."""
        found = {}
        for index, step in enumerate(self.steps):
            if isinstance(step, Write):
                start, length = self.span(step)
                found[f"step{index}"] = sha256(self.blobs[step.blob][start:start + length])
            elif isinstance(step, Copy):
                found[f"step{index}"] = "copied"  # bytes this computer does not have
            else:
                found[f"step{index}"] = "erased"
        return found

    def summary(self) -> list[dict[str, object]]:
        """The steps for the evidence: places, sizes and hashes, never bytes."""
        rows = []
        for step in self.steps:
            if isinstance(step, Write):
                start, length = self.span(step)
                rows.append({"write": step.blob, "address": f"0x{step.address:06X}",
                             "bytes": length, "whole": step.whole,
                             "sha256": sha256(self.blobs[step.blob][start:start + length])})
            elif isinstance(step, Copy):
                rows.append({"copy": f"0x{step.source:06X}", "to": f"0x{step.address:06X}",
                             "bytes": step.length})
            else:
                rows.append({"erase": f"0x{step.address:06X}", "bytes": step.length})
        return rows

    # ---------------------------------------------------------- the transfer
    def bundle(self) -> bytes:
        """The plan and its data as one stream, for the server's standard input."""
        header = {
            "name": self.name, "title": self.title, "table_sha256": self.table_sha256,
            "running": self.running, "restart": self.restart,
            "steps": [(["write", s.blob, s.address, s.start, s.length, s.whole]
                       if isinstance(s, Write) else
                       ["copy", s.source, s.address, s.length] if isinstance(s, Copy) else
                       ["erase", s.address, s.length])
                      for s in self.steps],
            "blobs": [[name, len(data)] for name, data in self.blobs.items()],
        }
        return json.dumps(header).encode("ascii") + b"\n" + b"".join(self.blobs.values())

    @classmethod
    def from_bundle(cls, stream: bytes) -> "Plan":
        line, _, rest = stream.partition(b"\n")
        try:
            header = json.loads(line)
            blobs, offset = {}, 0
            for name, size in header["blobs"]:
                blobs[name] = rest[offset:offset + size]
                offset += size
            if offset != len(rest):
                raise PlanError("the plan's data is not the length it says")
            kinds = {"write": Write, "copy": Copy, "erase": Erase}
            steps = [kinds[row[0]](*row[1:]) for row in header["steps"]]
            plan = cls(name=header["name"], title=header["title"],
                       table_sha256=header["table_sha256"], running=header["running"],
                       steps=steps, blobs=blobs, restart=header["restart"])
        except (ValueError, KeyError, TypeError) as exc:
            raise PlanError(f"not a plan: {exc}") from exc
        return plan.check()

    def berry(self) -> str:
        """The steps as a Berry list, for the template."""
        rows = []
        for step in self.steps:
            if isinstance(step, Write):
                start, length = self.span(step)
                data = self.blobs[step.blob][start:start + length]
                pad = len(padded(data)) - len(data)
                rows.append(
                    f'{{"op":"write","blob":"{step.blob}","addr":{step.address},'
                    f'"first":{start // SECTOR},"len":{length},"whole":{str(step.whole).lower()},'
                    f'"sha":"{sha256(data)}","pad":{pad},"padsha":"{erased_sha256(pad)}"}}')
            elif isinstance(step, Copy):
                rows.append(f'{{"op":"copy","src":{step.source},"addr":{step.address},'
                            f'"len":{step.length}}}')
            else:
                rows.append(f'{{"op":"erase","addr":{step.address},"len":{step.length},'
                            f'"sha":"{erased_sha256(step.length)}"}}')
        return "[\n  " + ",\n  ".join(rows) + "\n]"


# ------------------------------------------------------------------ the plans


def bootloader(bootloader_image: bytes, *, table_sha256: str = SONOFF_TABLE_SHA256,
               running: int | None = 1, address: int = 0, table_copy: bytes | None = None) -> Plan:
    """ESPHome's bootloader in place of whatever the device has, and nothing else:
    at `address`, where the device's chip looks for it (chips.Chip.bootloader_at).
    `table_copy`, the device's own table where its firmware reads it elsewhere
    (Layout.sonoff_table_at, the BASICR4's 0xC000), is written first at
    TABLE_ADDRESS, where ESPHome's bootloader reads it: Sonoff's bootloader
    reads only its own place, so a power cut between the two starts the device
    as before. The bytes are the table's, so the table the plan names holds."""
    steps, blobs = [Write("bootloader", address, whole=True)], {"bootloader": bootloader_image}
    if table_copy is not None:
        if len(table_copy) != SECTOR or sha256(table_copy) != table_sha256:
            raise PlanError("the table to copy is not the one the plan is for")
        steps.insert(0, Write("table", TABLE_ADDRESS, whole=True))
        blobs["table"] = table_copy
    return Plan(
        name="bootloader", title="the bootloader", table_sha256=table_sha256, running=running,
        steps=steps, blobs=blobs, restart=False,
    ).check()


def esphome(image: bytes, layout: Layout = SONOFF_DUAL_OTA) -> Plan:
    """ESPHome into ota_0 beside the Tasmota in ota_1; then the boot selection
    cleared, so the device starts ota_0, and a restart.  Until that clearing it
    still starts Tasmota."""
    return Plan(
        name="esphome", title="ESPHome", table_sha256=layout.table_sha256, running=1,
        steps=[Write("esphome", layout.ota[0]), Erase(layout.otadata, OTADATA_SIZE)],
        blobs={"esphome": image},
    ).check()


def esphome_beside_helper(image: bytes, layout: Layout, running: int, identity: bytes | None = None) -> Plan:
    """The Sonoff identity, where there is one to keep (keep_identity's
    sector); then ESPHome into the slot the helper does not run from -
    Sonoff's, which the helper's C2 left alone - complete last (app_steps):
    its first sector cleared, the rest, then that sector; then the boot
    selection set to ESPHome's slot, written whole. ESPHome verifies only
    once the identity is beside it, so the helper, which takes any app that
    verifies for its fallback as it starts, never falls back to an ESPHome
    without it. Until the selection the device starts the helper: it made
    itself the next start before its first write, so a power cut part way
    starts it again. The selection names the slot even for ota_0, where an
    erased one would start it too, so the helper can say where the device
    starts next and restart into it. The restart is the caller's (POST
    /restart)."""
    slot = 1 - running
    first, last, blobs = app_steps("esphome", image, layout.ota[slot])
    steps, kept = identity_steps(identity)
    blobs |= kept
    steps += [*first, *last, Write("otadata", layout.otadata, whole=True)]
    blobs["otadata"] = otadata_selecting(slot)
    return Plan(name="esphome", title="ESPHome", table_sha256=layout.table_sha256, running=None,
                steps=steps, blobs=blobs, restart=False).check()


def tasmota_beside_helper(safeboot: bytes, settings: bytes, table: bytes, layout: Layout,
                          identity: bytes | None = None) -> Plan:
    """Tasmota's layout, written over Sonoff's by the helper running from
    ota_1 (it copies itself there first where it ran from ota_0): the Sonoff
    identity, where there is one to keep (keep_identity's sector); official
    Safeboot at TASMOTA_SAFEBOOT, over Sonoff's settings, boot selection and
    ota_0; Tasmota's settings (an NVS built on this computer, with the Wi-Fi);
    Tasmota's boot selection cleared, so the device starts Safeboot; and the
    table, whole and last. The restart is the caller's (POST /restart).

    Sonoff's table stays in place until that last write, and with it the
    bootloader's view of the device: a power cut anywhere before it finds no
    app in ota_0 and no boot selection, and starts the helper in ota_1 again
    (Sonoff's bootloaders and ESPHome's alike, seen in the emulator). For
    that, Safeboot's sector over ota_0's start goes first, before the write that
    takes the boot selection: until then the selection starts the helper, and
    from then on ota_0 holds no app. Every write before the table is done again
    as it was, sending only what is not right yet. The table is one sector,
    erased then written with its first entry last (the helper's put_sector):
    a cut inside those few milliseconds leaves no table the bootloader takes,
    and nothing starts. That is the one moment of this plan no order of writes
    makes safe, as the table's write is on every route that changes it."""
    if sha256(table) != TASMOTA_TABLE_SHA256:
        raise PlanError("that is not the Tasmota layout this tool converts to")
    if len(settings) != TASMOTA_NVS_SIZE:
        raise PlanError("Tasmota's settings are not the size of its NVS")
    if TASMOTA_SAFEBOOT + len(padded(safeboot)) > TASMOTA_APP0:
        raise PlanError("Safeboot does not fit in front of Tasmota's app")
    other = layout.ota[0]
    start = other - TASMOTA_SAFEBOOT
    if not 0 < start < len(safeboot) - SECTOR:
        raise PlanError("Safeboot does not reach past the start of Sonoff's other slot")
    steps, blobs = identity_steps(identity)
    blobs |= {"safeboot": safeboot, "settings": settings, "table": table}
    steps += [
        # No app left in ota_0: the bootloader then starts the helper.
        Write("safeboot", other, start, SECTOR),
        Write("safeboot", TASMOTA_SAFEBOOT, 0, start),
        Write("safeboot", other + SECTOR, start + SECTOR),
        Write("settings", TASMOTA_NVS),
        Erase(TASMOTA_OTADATA, OTADATA_SIZE),
        Write("table", TABLE_ADDRESS, whole=True),
    ]
    return Plan(name="tasmota", title="Tasmota's safeboot and layout", table_sha256=layout.table_sha256,
                running=None, steps=steps, blobs=blobs, restart=False).check()


def keep_identity(sector: bytes, layout: Layout = SONOFF_DUAL_OTA) -> Plan:
    """The sector that keeps the device's Sonoff identity, at the top of the flash
    (tools/espressif/sonoff_identity.py), written from the hub before the commit
    takes Sonoff's settings: on Sonoff's layout it is the end of ota_1, past the
    Berry Tasmota running there, or no partition's at all. From Sonoff's
    firmware to ESPHome the helper writes it with ESPHome (esphome_beside_helper)."""
    if len(sector) != SECTOR:
        raise PlanError("the identity is not one sector")
    return Plan(
        name="keep_identity", title="the device's Sonoff identity", table_sha256=layout.table_sha256,
        running=1, steps=[Write("identity", IDENTITY_AT, whole=True)], blobs={"identity": sector},
        restart=False,
    ).check()


def leave_tasmota(mover: bytes, table: bytes, layout: Layout = SONOFF_DUAL_OTA, *,
                  tasmota_table: str | None = None, settings: bytes | None = None) -> Plan:
    """From official Tasmota on Tasmota's layout to the mover on Sonoff's, or on
    the temporary table of a layout that needs one (Layout.temporary_table).

    The bootloader stays as it is: it may be a build of Tasmota's own, which
    starts the mover as well, and the full Tasmota has too little memory left
    to hold ESPHome's while it writes it. The hub writes it (D5), on a Tasmota
    that has room, and a route without the hub is only for a device that has it.

    Tasmota runs from app0 at 0xE0000, across both of Sonoff's app slots, but
    the mover fits in front of it, at 0x20000: Sonoff's ota_0.  With the
    region Sonoff's layout keeps its settings and boot selection in cleared,
    and Sonoff's partition table written last, the device starts the mover from
    ota_0.  The table is the one moment a power cut leaves a device that cannot
    start; it is one sector, written in a few milliseconds.

    `tasmota_table` is the table the device has: the one a conversion writes,
    or Tasmota's own on a device converted before the identity was kept.
    `settings`, an NVS holding the device's Sonoff identity, goes where Sonoff's
    layout keeps its settings, so that the next firmware has it as Sonoff's
    firmware kept it; the rest of that region is cleared.
    """
    if MOVER_AT + len(padded(mover)) > TASMOTA_APP0:
        raise PlanError("the mover does not fit in front of Tasmota")
    if sha256(table) != layout.leaving_sha256:
        raise PlanError("that is not Sonoff's partition table")
    tasmota_table = tasmota_table or TASMOTA_TABLE_SHA256
    if tasmota_table not in TASMOTA_TABLES:
        raise PlanError("that is not a Tasmota layout this tool converts to")
    blobs = {"mover": mover, "table": table}
    nvs, size = layout.leaving_nvs
    # On Sonoff's own table, the room up to its boot selection, its reserve too.
    room = size if layout.needs_temporary else layout.otadata - nvs
    clear: list = [Erase(nvs, MOVER_AT - nvs)]
    if settings:
        written = len(padded(settings))
        if written > room:
            raise PlanError("the settings do not fit where the next layout keeps them")
        blobs["settings"] = settings
        clear = [Write("settings", nvs), Erase(nvs + written, MOVER_AT - nvs - written)]
    return Plan(
        name="leave_tasmota", title="the mover", table_sha256=tasmota_table, running=0,
        steps=[Write("mover", MOVER_AT), *clear, Write("table", TABLE_ADDRESS, whole=True)],
        blobs=blobs,
    ).check()


def own_table_from_temporary(sonoff_table: bytes, layout: Layout) -> Plan:
    """From the temporary table to the device's own, the Berry Tasmota running from
    ota_1, which both have in the same place.

    The settings Tasmota has stay where they are, the start of the larger NVS. The
    rest of that is cleared, or NVS would find the temporary ota_0 and boot
    selection there. The boot selection for ota_1 goes in first. The temporary
    one goes last of all but the table, after what it could start: a power cut
    between the two finds no selection and no ota_0, and the bootloader starts
    ota_1, the next valid slot. The table is written last, as ever.

    A layout whose settings start elsewhere (the BASICR4's, behind partitions
    of its own) has them copied there whole instead, over the temporary boot
    selection, PHY data and the start of ota_0, which the copy leaves no longer
    an app: a power cut part way finds no selection, and no ota_0 that is whole,
    and starts ota_1 on the temporary table, its settings still where they were.
    """
    if sha256(sonoff_table) != layout.table_sha256:
        raise PlanError("that is not Sonoff's partition table")
    nvs, size = layout.temporary_nvs
    if nvs == layout.nvs:
        settings = [Erase(MOVER_AT, layout.otadata - MOVER_AT)]
        cleared = [Erase(TEMPORARY_OTADATA, MOVER_AT - TEMPORARY_OTADATA)]
    else:
        settings, cleared = [Copy(nvs, layout.nvs, size)], []
    return Plan(
        name="own_table", title="the device's own memory layout", table_sha256=layout.temporary_sha256, running=1,
        steps=[
            Write("otadata", layout.otadata, whole=True),
            *settings,
            # Its phy data, and the start of its ota_0, which would look like an app.
            Erase(layout.phy, layout.ota[0] + SECTOR - layout.phy),
            *cleared,
            Write("table", TABLE_ADDRESS, whole=True),
        ],
        blobs={"otadata": otadata_selecting(1), "table": sonoff_table},
    ).check()


def sonoff_layout_back(sonoff_table: bytes, layout: Layout = SONOFF_DUAL_OTA) -> Plan:
    """From the interim layout a commit stopped part way leaves, back to Sonoff's.

    The commit moved Sonoff's settings, reserve, boot selection and PHY data to
    the end of ota_0 and pointed an interim table at them (safeboot_migration
    says why); Tasmota has run on them there since.  Copied back, and Sonoff's
    table written last, the device is as it was before the commit - with
    whatever Tasmota saved meanwhile - and the restart starts the same Tasmota
    from it.  A power cut before the table leaves the interim layout, as good
    as before; the table is the one sector a cut leaves unable to start.
    """
    if sha256(sonoff_table) != layout.table_sha256:
        raise PlanError("that is not Sonoff's partition table")
    return Plan(
        name="sonoff_layout", title="Sonoff's layout", table_sha256=layout.interim_sha256, running=1,
        steps=[Copy(layout.moved_low, layout.low, layout.low_size),
               Write("table", TABLE_ADDRESS, whole=True)],
        blobs={"table": sonoff_table},
    ).check()


def halves(name: str, image: bytes, address: int) -> tuple[list, list, list, dict[str, bytes]]:
    """The steps that write the app `image` at `address`, complete last
    (app_steps), its body split across two plans, as more than one plan may
    write: (first, second, last, blobs) - `first` clears its first sector and
    writes the first half of the rest, `second` the rest, `last` that sector."""
    (clear, body), last, blobs = app_steps(name, image, address)
    half = len(padded(image[:len(image) // 2]))
    return ([clear, Write(body.blob, body.address, body.start, half - body.start)],
            [Write(name, address + half, half, len(image) - half)], last, blobs)


def onto_sonoff_layout(names: tuple[str, str], title: str, app: bytes, layout: Layout, tasmota_table: bytes, *,
                       settings: bytes, phy: bytes | None = None, behind: dict[str, bytes] | None = None,
                       own_table: bool = False, identity: bytes | None = None) -> list[Plan]:
    """From Tasmota's layout to Sonoff's, by the helper running from Tasmota's
    app0 (TASMOTA_APP0), where Tasmota's safeboot took it: `app` - ESPHome, or
    Sonoff's own firmware - into Sonoff's ota_1, which lies past all the helper
    may be (layouts.HELPER_MOST), with all it needs; then Sonoff's table, whole
    and last. What it needs: the Sonoff identity, where there is one to keep
    (keep_identity's sector); `settings`, all Sonoff's layout keeps in front
    of its boot selection (from Layout.low: the settings, and on a BASICR4 the
    partitions in front of them); `phy`, its PHY data, or that sector cleared;
    `behind`, its own partitions behind the app slots by label (the BASICR4's
    fctry); with `own_table`, its table where its firmware reads it, on a
    layout that reads it elsewhere (Layout.sonoff_table_at: Sonoff's firmware
    does, ESPHome reads TABLE_ADDRESS); and the boot selection for ota_1.
    Complete last (the module's rule): the app's first sector is cleared
    first and written once all that is in place, then the selection, then
    the table. Two plans (`names`), as the app may be more than one writes.

    Tasmota's table stays in place until that last write, and with it the
    bootloader's view of the device: Tasmota's boot selection starts app0, the
    helper, and with none the bootloader starts the factory app, Tasmota's
    safeboot, if it verifies, else app0. The first write over that selection
    is the settings', which reach across it; so they are written from the
    safeboot's first sector on first, and only then in front of it: from then
    on the safeboot is no app, and a power cut anywhere starts the helper again
    (seen in the emulator, under Sonoff's and ESPHome's bootloaders), which
    writes it all again, sending only what is not right yet. Everything else
    lies outside both: Sonoff's ota_1 and its partitions behind it are inside
    Tasmota's app0, past the helper, or in its filesystem. The table is one
    sector, written with its first entry last (the helper's put_sector), the
    one moment no order of writes makes safe, as on every route that changes
    it."""
    if not tasmota_layout(tasmota_table):
        raise PlanError("that is not a Tasmota layout a move goes from")
    if len(settings) != layout.otadata - layout.low:
        raise PlanError("the settings are not all Sonoff's layout keeps in front of its boot selection")
    if not layout.low < TASMOTA_SAFEBOOT < layout.otadata:
        raise PlanError("Sonoff's settings do not reach across Tasmota's safeboot's first sector")
    address = layout.ota[1]
    if address - TASMOTA_APP0 < HELPER_MOST or len(app) > layout.slot_size:
        raise PlanError("the app does not fit in Sonoff's other slot, past the helper")
    first, rest, last, blobs = halves(names[0], app, address)
    front = TASMOTA_SAFEBOOT - layout.low
    blobs |= {"settings": settings, "settings_front": settings, "table": layout.table,
              "otadata": otadata_selecting(1)}
    head, kept = identity_steps(identity)
    blobs |= kept
    needs: list = [Write("settings", TASMOTA_SAFEBOOT, front), Write("settings_front", layout.low, 0, front)]
    if phy is None:
        needs.append(Erase(layout.phy, SECTOR))
    else:
        blobs["phy"] = phy
        needs.append(Write("phy", layout.phy, whole=True))
    for label, offset, _ in layout.after_slots:
        if behind and label in behind:
            blobs[label] = behind[label]
            needs.append(Write(label, offset))
    if own_table and layout.sonoff_table_at != TABLE_ADDRESS:
        blobs["own_table"] = layout.table
        needs.append(Write("own_table", layout.sonoff_table_at, whole=True))
    app_blobs = {name: blobs[name] for name in (names[0], *(["identity"] if head else []))}
    return [
        Plan(name=names[0], title=title, table_sha256=sha256(tasmota_table), running=None,
             steps=[*head, *first], blobs=app_blobs, restart=False).check(),
        Plan(name=names[1], title=f"{title} and Sonoff's layout", table_sha256=sha256(tasmota_table), running=None,
             steps=[*rest, *needs, *last, Write("otadata", layout.otadata, whole=True),
                    Write("table", TABLE_ADDRESS, whole=True)],
             blobs={name: data for name, data in blobs.items() if name != "identity"}, restart=False).check(),
    ]


def tasmota_under_helper(safeboot: bytes, settings: bytes, tasmota_table: bytes) -> Plan:
    """Tasmota again, where a move from Tasmota was left on the helper in
    Tasmota's app0, on Tasmota's own table, and Tasmota is chosen instead
    (helper.step_tasmota_layout): Tasmota's safeboot written again, complete
    last - its first sector cleared, the rest of it, Tasmota's settings (an
    NVS built on this computer, with the Wi-Fi), then that sector - and
    Tasmota's boot selection cleared last, so the bootloader starts the
    factory app, the safeboot, which takes official Tasmota into app0 over
    the helper (F2). Until then the selection, or with none the safeboot
    being no app, starts the helper again after a power cut, which writes
    this again. The restart is the caller's: with no slot beside it, the
    helper restarts into the safeboot once it verifies (main.c's
    restart_handler)."""
    if not tasmota_layout(tasmota_table):
        raise PlanError("that is not a Tasmota layout a move goes from")
    if len(settings) != TASMOTA_NVS_SIZE:
        raise PlanError("Tasmota's settings are not the size of its NVS")
    if TASMOTA_SAFEBOOT + len(padded(safeboot)) > TASMOTA_APP0:
        raise PlanError("Safeboot does not fit in front of Tasmota's app")
    first, last, blobs = app_steps("safeboot", safeboot, TASMOTA_SAFEBOOT)
    return Plan(name="tasmota", title="Tasmota's safeboot", table_sha256=sha256(tasmota_table), running=None,
                steps=[*first, Write("settings", TASMOTA_NVS), *last, Erase(TASMOTA_OTADATA, OTADATA_SIZE)],
                blobs={**blobs, "settings": settings}, restart=False).check()


def otadata_selecting(slot: int) -> bytes:
    """A boot selection that starts ota_<slot>, as ESP-IDF's otatool writes it."""
    sequence = slot + 1
    entry = struct.pack("<I20sII", sequence, b"\xff" * 20, 0xFFFFFFFF,
                        binascii.crc32(struct.pack("<I", sequence), 0xFFFFFFFF) & 0xFFFFFFFF)
    return padded(entry) + b"\xff" * SECTOR


# An app's project name, in its description, 80 bytes into the image: Sonoff's
# firmware's is SONOFF_PROJECT, ESPHome's, built with ESP-IDF, ESPHOME_PROJECT.
APP_PROJECT_AT, APP_PROJECT_END = 80, 112
SONOFF_PROJECT = b"esp32_fw"
ESPHOME_PROJECT = b"esphome"


def app_project(image: bytes) -> bytes:
    """The project name of the app `image` begins with."""
    return image[APP_PROJECT_AT:APP_PROJECT_END].split(b"\0")[0]


def stock_slot(backup: bytes, layout: Layout = SONOFF_DUAL_OTA) -> int:
    """Which of the backup's app slots holds Sonoff's own firmware: the one
    holding it, or, where both do - a device Sonoff's own update has updated
    keeps the release before in its other slot, as the S60TPG's public dump
    does - the one its boot selection starts, or with none, the first, as
    the bootloader takes it."""
    from tools.espressif.dump_stock_flash import selected_ota_slot   # it builds on this module
    found = [index for index, address in enumerate(layout.ota)
             if app_project(backup[address:address + APP_PROJECT_END]) == SONOFF_PROJECT]
    if len(found) > 1:
        selected = selected_ota_slot(backup[layout.otadata:layout.otadata + OTADATA_SIZE], len(layout.ota))
        found = [0 if selected is None else selected]
    if len(found) != 1:
        raise PlanError("the backup does not hold exactly one Sonoff firmware")
    return found[0]


def app_length(image: bytes) -> int:
    """How long the app at the start of `image` is, its checksum and hash included."""
    from .imprint import parse_esp_image
    return parse_esp_image(image)["parsed_image_size"]


def sonoff_app(backup: bytes, layout: Layout = SONOFF_DUAL_OTA) -> bytes:
    """Sonoff's own app, as long as it is, from the slot of the backup that
    holds it (stock_slot)."""
    address = layout.ota[stock_slot(backup, layout)]
    return backup[address:address + app_length(backup[address:address + layout.slot_size])]


def back_to_sonoff(backup: bytes, running: int, layout: Layout = SONOFF_DUAL_OTA) -> list[Plan]:
    """The device's own Sonoff firmware and settings, from its backup, beside
    the firmware the device runs (the Berry Tasmota, or the helper); then the
    boot selection set to it, and a restart.

    Complete last (the module's rule): the first plan clears the app's first
    sector, so the slot holds no app that verifies from there on, and writes
    the first half of the rest; the second writes the rest of it, then all
    Sonoff's firmware needs beside it as the backup has it - its settings and
    any partitions in front of them (the BASICR4's), its PHY data, its own
    partitions behind the app slots (Layout.after_slots, the BASICR4's fctry,
    where Tasmota's filesystem went) and, where its firmware reads its table
    elsewhere (the BASICR4's, at 0xC000, which Tasmota's settings may have
    taken), its table there - and only then the app's first sector, and the
    boot selection. The app is split across two plans as more than one phase
    may write. The bootloader stays as it is: Sonoff's firmware starts under
    Sonoff's or ESPHome's, and a table at TABLE_ADDRESS stays. A power cut anywhere leaves the
    device starting the firmware it ran, on the same table, or Sonoff's
    firmware whole, and this written again sending only what is not right yet.
    """
    table = backup[layout.sonoff_table_at:layout.sonoff_table_at + SECTOR]
    if len(backup) != 0x400000 or sha256(table) != layout.table_sha256:
        raise PlanError("that is not a backup of a device on Sonoff's layout")
    slot = stock_slot(backup, layout)
    if slot == running:
        raise PlanError("Sonoff's firmware belongs in the slot the device is running from")
    address = layout.ota[slot]
    app = sonoff_app(backup, layout)
    first_half, second_half, last, blobs = halves("sonoff", app, address)
    blobs |= {"settings": backup[layout.low:layout.otadata], "phy": backup[layout.phy:layout.phy + SECTOR]}
    elsewhere = []
    if layout.sonoff_table_at != TABLE_ADDRESS:
        blobs["table"] = table
        elsewhere = [Write("table", layout.sonoff_table_at, whole=True)]
    behind = []
    for label, offset, size in layout.after_slots:
        blobs[label] = backup[offset:offset + size]
        behind.append(Write(label, offset))
    if slot == 0:
        select = Erase(layout.otadata, OTADATA_SIZE)
    else:
        blobs["otadata"] = otadata_selecting(slot)
        select = Write("otadata", layout.otadata, whole=True)
    first = Plan(
        name="sonoff_app", title="Sonoff's firmware", table_sha256=layout.table_sha256,
        running=running, steps=first_half, blobs={"sonoff": app}, restart=False,
    ).check()
    second = Plan(
        name="sonoff_rest", title="Sonoff's firmware and settings", table_sha256=layout.table_sha256,
        running=running,
        steps=[*second_half, Write("settings", layout.low), Write("phy", layout.phy, whole=True), *behind, *elsewhere,
               *last, select],
        blobs=blobs,
    ).check()
    return [first, second]
