"""A conversion's record of itself, kept on the device while the helper runs
there, part way: what a computer with no record of the run needs to carry it
on - the kind of device, the firmware it is going to, the options the run
took, and whether a backup of Sonoff's firmware was taken - and what tells the
record is this device's. Never the Wi-Fi, an eWeLink identity or anything else
private: the device's MAC only as its SHA-256, enough to tell the record is the
device's.

As the helper leaves for what the run wrote, its record is written once more,
"complete" (COMPLETE): from then on it is the run's history, which no run
carries on. It stays where the helper kept it until something writes over
it: in a Beken device's download slot, whose end Sonoff's updater keeps, a
later run's helper finds it. On an ESP32 a helper sent on a move from ESPHome
may find it too, as ESPHome's update need not erase all of it
(docs/espressif-research.md), and tells that it is old by ESPHome having run
since (routes/espressif/helper.esphome_has_run). On a move from Tasmota there
is none.

Where each family keeps it is its own (routes/espressif/helper.py,
routes/beken/helper.py); the format is shared. PLACES sectors, written in
turn, each whole:

    [0:8]    magic       b"AFRUNREC"
    [8:10]   format      FORMAT; a later one is a later release's
    [10:12]  length      of the payload
    [12:16]  sequence    one more than the sector before's
    [16:16+length]       the payload: Record as compact JSON (UTF-8)
    then     SHA-256 of all before it; 0xff to the sector's end.

All little-endian. A new record goes into the sector not holding the latest,
so a power cut as it is written leaves the one before whole: the record is
the latest valid sector's, or none - never part of one.

OpenBeken's driver goes by a record too (tools/beken/openbeken/drv_autoflash.c):
one of a run to OpenBeken tells its first start that the device comes from
Sonoff's firmware, whose Wi-Fi it then takes. It marks the record in the sector's
last bytes, which are none of the record's, so that no later start takes it again.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import re
import struct
from typing import Any, Callable, Iterable, TYPE_CHECKING

from tools.autoflash import __version__, kinds, output
from tools.autoflash.errors import Abort

if TYPE_CHECKING:
    from tools.autoflash.context import Context

MAGIC = b"AFRUNREC"
FORMAT = 1
SECTOR = 0x1000
PLACES = 2
SIZE = PLACES * SECTOR
HEADER = struct.Struct("<8sHHI")
DIGEST = 32
PAYLOAD_MOST = SECTOR - HEADER.size - DIGEST
# The options a run records, each a choice a fresh run cannot make again by
# itself: a Dual R3's motor setup (motor.Setup's fields), from Sonoff's settings;
# the inching the firmware a move left had (inching.NOTED); the SHA-256 of an
# ESPHome build of the person's own (--esphome); Sonoff's settings the run read
# before it wrote over them (sonoff_kept.to_json), which no other has any more; and
# whether the firmware a move left told it if the device drives a motor (motor.TOLD). An
# option a release does not know it leaves out as it reads a record, where a field
# of Record it does not know would have it take the record for none.
SONOFFS = "sonoff_settings"
MOTOR_TOLD = "motor_told"
OPTIONS = ("motor", "inching", "esphome_build", SONOFFS, MOTOR_TOLD)
# The run's input on a computer that carries on a run by the device's record:
# the record's own facts (run, begun, backup_taken, sonoff_whole, came_from).
CARRIED = "carried_from_record"
# What a run that moves a device from a firmware this tool installs came from,
# by the source it began from: the rest began from Sonoff's firmware.
MOVED_FROM = {"esphome": "esphome", "tasmota": "tasmota", "safeboot": "tasmota", "untemplated": "tasmota",
              "committed": "tasmota", "openbeken": "openbeken"}
# The run's input, where the device told what it ran before the helper and
# neither the run nor a record did (routes/espressif/helper.came_from).
CAME_FROM = "came_from"
# A record's status: the run under way, or done, the helper gone (of_run's complete).
RUNNING, COMPLETE = "running", "complete"
# What a run says of a record it does not carry on, one of a run that is over
# (found_on) or one left out as the person asked otherwise (to_carry_on): the
# Beken fault suite's stale scenarios look for them.
OVER = "the record of a run that is over"
LEFT_OUT = "begun on another computer, is left out"


class LaterFormat(ValueError):
    """A record in a format this release does not know: a later release's."""


@dataclasses.dataclass(frozen=True)
class Record:
    kind: str
    firmware: str
    chip: str
    flash_size: int
    mac_sha256: str
    run: str
    begun: str
    tool: str = __version__
    # The partition table's SHA-256 (an Espressif device's); None on a Beken one.
    table_sha256: str | None = None
    options: dict[str, Any] = dataclasses.field(default_factory=dict)
    # Whether a backup of Sonoff's firmware was read and checked, on the
    # computer that wrote this.
    backup_taken: bool = False
    # Whether Sonoff's firmware is still on the device whole, so a backup read
    # now is a full one: an Espressif device's until D5 begins.
    sonoff_whole: bool = True
    # The firmware the run began from: Sonoff's ("sonoff"), or on a move
    # the one it moves the device from (MOVED_FROM), when there was no
    # Sonoff firmware on it to be whole.
    came_from: str = "sonoff"
    # RUNNING, or COMPLETE once the helper has left for what the run wrote.
    status: str = RUNNING

    def merged(self, earlier: Record | None) -> Record:
        """This record, written over `earlier` of the same run (its run and
        when it began alike): a backup once taken stays taken, and Sonoff's
        firmware once changed stays changed. Another run's says nothing of
        this one's, but what it read of Sonoff's settings, or of a motor, where
        this one has not: written over, they may be nowhere else. One from
        before the device last ran Sonoff's firmware does no harm: they are
        read off it then, and are this run's. But a move's run knows what it
        left, and takes nothing of a run that was over before it, nor of one
        that came from another firmware, which was over too."""
        if earlier is None:
            return self
        same, moved = (earlier.run, earlier.begun) == (self.run, self.begun), self.came_from != "sonoff"
        merged = self
        if SONOFFS not in self.options and (earlier.kind, earlier.mac_sha256) == (self.kind, self.mac_sha256) \
                and (same or not moved or (earlier.status != COMPLETE and earlier.came_from == self.came_from)):
            theirs = {name: earlier.options[name] for name in (("motor",) if moved else ("motor", SONOFFS))
                      if name in earlier.options}
            merged = dataclasses.replace(self, options={**theirs, **self.options})
        return merged if not same else dataclasses.replace(
            merged, backup_taken=self.backup_taken or earlier.backup_taken,
            sonoff_whole=self.sonoff_whole and earlier.sonoff_whole)


def mac_sha256(mac: str) -> str:
    """A MAC as a record keeps it: the SHA-256 of its lower-case, colon form,
    however it was written (12:34:56:AB:CD:EF, 12-34-..., 123456abcdef)."""
    digits = re.sub(r"[^0-9a-f]", "", mac.lower())
    if len(digits) != 12:
        raise ValueError(f"not a MAC: {len(digits)} hex digits")
    return hashlib.sha256(":".join(digits[i:i + 2] for i in range(0, 12, 2)).encode("ascii")).hexdigest()


def encode(record: Record, sequence: int) -> bytes:
    """One sector holding `record`, numbered `sequence`."""
    unknown = set(record.options) - set(OPTIONS)
    if unknown:
        raise ValueError(f"a run record keeps no option {sorted(unknown)}")
    payload = json.dumps(dataclasses.asdict(record), sort_keys=True, separators=(",", ":")).encode("utf-8")
    if len(payload) > PAYLOAD_MOST:
        raise ValueError("the run record does not fit a sector")
    head = HEADER.pack(MAGIC, FORMAT, len(payload), sequence) + payload
    sector = head + hashlib.sha256(head).digest()
    return sector + b"\xff" * (SECTOR - len(sector))


def decode(sector: bytes) -> tuple[int, Record] | None:
    """A sector's record and its sequence, or None where it holds none whole.
    LaterFormat for a whole one of a format this release does not know."""
    if len(sector) < HEADER.size or sector[:len(MAGIC)] != MAGIC:
        return None
    _, version, length, sequence = HEADER.unpack_from(sector)
    end = HEADER.size + length
    if length > PAYLOAD_MOST or hashlib.sha256(sector[:end]).digest() != sector[end:end + DIGEST]:
        return None
    if version != FORMAT:
        raise LaterFormat(f"the device holds a record of its run in format {version}, which this release "
                          "does not read: carry the run on with the release that began it, or a later one")
    try:
        fields = json.loads(sector[HEADER.size:end].decode("utf-8"))
        return sequence, Record(**fields)
    except (ValueError, TypeError):
        return None


def latest(area: bytes) -> tuple[int, int, Record] | None:
    """The latest record in `area` (PLACES sectors) as (place, sequence,
    record), or None where none is whole."""
    found = [(place, *decoded) for place in range(PLACES)
             if (decoded := decode(area[place * SECTOR:(place + 1) * SECTOR])) is not None]
    return max(found, key=lambda entry: entry[1]) if found else None


def next_write(area: bytes, record: Record) -> tuple[int, bytes]:
    """Where in `area` `record` goes, and the sector: in the place not holding
    the latest, numbered after it, merged over it."""
    found = latest(area)
    if found is None:
        return 0, encode(record, 1)
    place, sequence, earlier = found
    return (place + 1) % PLACES * SECTOR, encode(record.merged(earlier), sequence + 1)


def to_write(area: bytes, record: Record) -> tuple[int, bytes] | None:
    """next_write's place and sector for `record` in `area`, or None where
    the latest record there says all it does already: a record is written
    only where it changes."""
    found = latest(area)
    if found is not None and record.merged(found[2]) == found[2]:
        return None
    return next_write(area, record)


def found_on(read_area: Callable[[], bytes], facts: Callable[[Record], dict[str, Any]],
             failures: tuple[type[BaseException], ...], *, over: bool = False) -> Record | None:
    """The run's record a device holds, its area read by `read_area`, checked
    against what the device says of itself (`facts`: mismatch's keywords,
    asked only once there is a record); None where there is none, where it
    could not be read (`failures`, logged; any other is the caller's), where it
    is a run's history (COMPLETE, logged) and not `over`, or where it is not this device's run to carry on,
    which is said. One of a later format stops the run. Each family's place
    and reads are its own (routes/espressif/helper.py,
    routes/beken/helper.py)."""
    try:
        found = latest(read_area())
        if found is not None and found[2].status == COMPLETE and not over:
            output.log_only(f"    The device holds {OVER} (to {found[2].firmware}, begun {found[2].begun}): there "
                            "is nothing of it to carry on.")
            return None
        said = facts(found[2]) if found is not None else {}
    except LaterFormat as exc:
        raise Abort(str(exc)) from exc
    except failures as exc:
        output.log_only(f"    The device's record of its run could not be read: {exc}")
        return None
    if found is None:
        return None
    why = mismatch(found[2], **said)
    if why:
        output.tell(f"    The device holds a record of a run that is not its own to carry on ({why}): "
                    "it is left out.")
        return None
    return found[2]


def to_carry_on(ctx: Context, record: Record | None) -> Record | None:
    """`record`, a run begun on another computer, if this run is to carry it
    on: not where the person asked otherwise - a fresh run (--new), or another
    firmware (--firmware) - which is said, the record left out and the run
    going on as one with no record (the device's own record still says what
    of Sonoff's firmware is whole, for the backup). A run's history
    (COMPLETE) is never carried on."""
    if record is None or record.status == COMPLETE:
        return None
    given = getattr(ctx, "firmware_given", None)
    asked = (f"--firmware {given}" if given and given != record.firmware else
             "--new" if getattr(getattr(ctx, "args", None), "new", False) else None)
    if asked is None:
        return record
    from tools.autoflash import motor, routes   # they build on this module's callers
    motor.take_record(ctx, record)   # what drives a motor does whatever the run
    output.tell(f"    The device's record of its conversion to {routes.FIRMWARES[record.firmware]}, {LEFT_OUT}: "
                f"{asked} was given.")
    return None


def mismatch(record: Record, *, chip: str, flash_size: int | None, mac: str | None,
             table: str | None = None, also: Iterable[str] = (), esphome_since: bool = False) -> str | None:
    """Why `record` is not this device's run to carry on, from what the
    device says of itself; None where it is. `table`: the SHA-256 of the
    device's partition table (None where the family has none), which must be
    the record's, or one of `also` the run may have written since.
    `esphome_since`: ESPHome has run on the device since, so the run was over."""
    kind = kinds.by_key(record.kind)
    if kind is None:
        return f"it names a kind of device ({record.kind}) this release does not convert"
    if record.chip != chip or kind.chip != chip:
        return f"it was written for a {record.chip}, and this device is a {chip}"
    if flash_size is not None and record.flash_size != flash_size:
        return f"it was written for {record.flash_size // 0x100000} MB of flash, and this device has " \
               f"{flash_size // 0x100000} MB"
    try:
        theirs = mac_sha256(mac) if mac else None
    except ValueError:
        theirs = None
    if record.mac_sha256 != theirs:
        return "it was written for another device's MAC"
    if table is not None and table not in {record.table_sha256, *also}:
        return "the device's partition table is not the one the run left"
    if esphome_since:
        return "ESPHome has run on the device since"
    return None


def of_run(ctx: Context, *, chip: str, flash_size: int, table_sha256: str | None = None,
           backup_taken: bool = False, sonoff_whole: bool = True, complete: bool = False) -> Record:
    """This run's record of itself, with the facts the device gave; COMPLETE
    where the helper is leaving (`complete`)."""
    from tools.autoflash import inching, motor, runs, sonoff_kept   # they build on the routes
    state = ctx.state
    options: dict[str, Any] = {}
    if motor.drives(ctx):
        options["motor"] = dataclasses.asdict(motor.motor_setup(ctx))
    if state.input(motor.TOLD):
        options[MOTOR_TOLD] = True
    if state.input(inching.NOTED) is not None:
        options["inching"] = state.input(inching.NOTED)
    if (kept := sonoff_kept.now(ctx)) is not None and sonoff_kept.carries(ctx):
        options[SONOFFS] = sonoff_kept.to_json(kept)
    if getattr(ctx, "esphome_firmware", None):
        options["esphome_build"] = hashlib.sha256(ctx.esphome_firmware.read_bytes()).hexdigest()
    carried = state.input(CARRIED) or {}
    run, begun = run_of(state)
    return Record(kind=kinds.of_run(state).key, firmware=runs.run_firmware(state), chip=chip,
                  came_from=came_from_of(state) or "sonoff",
                  flash_size=flash_size, mac_sha256=mac_sha256(state.require("device_mac")[0]),
                  run=run, begun=begun,
                  table_sha256=table_sha256, options=options,
                  # What the record carried on said, kept: the record may be
                  # written where none was (the helper moving), not over it.
                  backup_taken=backup_taken or bool(carried.get("backup_taken")),
                  sonoff_whole=sonoff_whole and carried.get("sonoff_whole", True),
                  status=COMPLETE if complete else RUNNING)


def run_of(state: Any) -> tuple[str, str]:
    """The run and when it began, as its record has them: those of the record
    it carries on, where it does."""
    carried = state.input(CARRIED) or {}
    return carried.get("run") or state.data["run_id"], carried.get("begun") or state.data["created_utc"][:10]


def its_own(ctx: Context, record: Record) -> bool:
    """Whether `record` is this run's."""
    return (record.run, record.begun) == run_of(ctx.state)


# What a run carried on by the device's record says, by what the record says
# of the backup: taken there, and whether Sonoff's firmware is still whole.
TAKEN_THERE = "Its full Sonoff backup is on the computer that began it."
NOT_TAKEN = "The computer that began it took no backup of its Sonoff firmware."
FROM_HERE = "From this computer, going back to Sonoff will need eWeLink."
WHOLE_HERE = "Sonoff's firmware is still whole on the device: this computer backs it up too."
PART_HERE = ("Sonoff's firmware is no longer whole on the device: this computer keeps what is still "
             "Sonoff's - its settings, identity and calibration - which cannot put Sonoff's firmware back, "
             "so going back to Sonoff from here would need eWeLink.")
MOVED_THERE = ("It was moved from {firmware}, so it held no Sonoff firmware to back up: a backup of it is on the "
               "computer that first converted it, if any.")


def take(ctx: Context, record: Record, source: str) -> None:
    """A run with no record of its own of the device carried on as the
    device's record says (source.py): its kind, firmware and options, from
    `source` (what the family's firmware part way is called)."""
    state = ctx.state
    esphome_build = record.options.get("esphome_build")
    given = getattr(ctx, "esphome_firmware", None)
    if esphome_build and (given is None or hashlib.sha256(given.read_bytes()).hexdigest() != esphome_build):
        raise Abort("this conversion was begun with an ESPHome build of its own (--esphome): carry it on "
                    "with the same file")
    state.set_input("device_kind", record.kind)
    state.set_input("firmware", record.firmware)
    if updating(record):
        # Carried on as the update it is - its firmware's own settings kept
        # (T2 and U5, or I1 beside the helper) - never as a move to it.
        from tools.autoflash import routes   # it builds on this module's callers
        from tools.autoflash.routes import update
        state.set_input("source", "outdated")
        state.set_input(update.BOOTLOADER, True)
        state.set_input("update_to", routes.family_of(state).published_version(kinds.of_run(state), record.firmware))
    else:
        state.set_input("source", source)
    from tools.autoflash import motor   # it builds on the routes
    motor.take_record(ctx, record)
    if record.options.get(MOTOR_TOLD):
        state.set_input(motor.TOLD, True)
    if "inching" in record.options:
        from tools.autoflash import inching   # it builds on this module
        state.set_input(inching.NOTED, record.options["inching"])
    state.set_input(CARRIED, {"run": record.run, "begun": record.begun, "tool": record.tool,
                              "backup_taken": record.backup_taken, "sonoff_whole": record.sonoff_whole,
                              "came_from": record.came_from})
    from tools.autoflash import routes   # it builds on this module's callers
    firmware = routes.FIRMWARES[record.firmware]
    output.log_only(f"    The device's own record of its run: to {firmware}, begun {record.begun} on another "
                    "computer. Carrying it on from here.")
    if updating(record):
        output.tell(f"    Carrying on its update of {firmware}, begun on another computer.")
        return
    output.tell(f"    Carrying on its conversion to {firmware}, begun on another computer.")
    if record.came_from in routes.FIRMWARES and record.came_from != "sonoff":
        output.tell(f"    {MOVED_THERE.format(firmware=routes.FIRMWARES[record.came_from])}")
    else:
        output.tell(f"    {TAKEN_THERE if record.backup_taken else NOT_TAKEN}")
    output.log_only(f"    {WHOLE_HERE if record.sonoff_whole else PART_HERE}")
    if not record.sonoff_whole:
        output.tell(f"    {FROM_HERE}")


def came_from_of(state: Any) -> str | None:
    """What the device ran before the firmware part way, where the run knows:
    the record it carries on says, or the device told it (CAME_FROM), or the
    run began from it - Sonoff's firmware, one a move leaves (MOVED_FROM), or
    on an update through the helper the firmware it updates, which it is
    going to again (an updating record: updating). None for a run begun part
    way that knows none of these."""
    from tools.autoflash import runs   # it builds on the routes
    source = runs.run_source(state)
    return ((state.input(CARRIED) or {}).get("came_from") or state.input(CAME_FROM) or MOVED_FROM.get(source)
            or (runs.run_firmware(state) if source == "outdated" else None)
            or ("sonoff" if source == "sonoff" else None))


def updating(record: Record) -> bool:
    """Whether `record` is an update's through the helper (the routes'
    UPDATE_THROUGH_HELPER): it came from the firmware it goes to, as no
    move or conversion does."""
    return record.came_from == record.firmware


def carried(ctx: Context) -> dict[str, Any] | None:
    """What the device's record said of a run this computer carries on by it."""
    return ctx.state.input(CARRIED)
