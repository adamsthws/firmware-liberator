"""What Sonoff's firmware keeps in a device's flash of the settings a conversion
carries across: each relay's inching (inching.py), interlock (interlock.py), and
a motor's setup (motor.py). And those as the device has them now, which a run
goes by.

Only what those read is taken out of the flash: of a JSON object the keys each
names, of an ESP8266's record and the ais SDK's the bytes esp8266_settings.py and
ais_records.py read, of a Beken's value the entry outlet_settings.py does. The rest of
Sonoff's settings hold the Wi-Fi password and the device's eWeLink keys.

A device's first Sonoff backup is its original, never taken again, so a setting
changed in the eWeLink app since is not in it. So each conversion from Sonoff's
firmware reads the sectors that hold the settings (spans) through the installer,
once Sonoff's firmware no longer runs and before anything is written over them,
unless the run has just taken the backup itself (hold). They are parsed in
memory, and only what Kept has goes into the run's record on this computer
(KEPT), so nothing is filed that could be taken for the backup, nor anything
private. The backup is only ever read here.

Until a step writes over Sonoff's firmware, switching the device off and on
starts it again, and its settings can be changed once more before the run is
carried on. So the settings are held to one start of the installer (its boot id),
and each step that writes over that firmware asks again: another start, and they
are read again.

What was read goes into the device's own record of the run too (run_record.SONOFFS),
which each of those steps writes before anything else. So once the settings are written
over, a run begun anew, or one on another computer, has them from there (RECORD).

Whether they are whole on the device, so may be read, is each family's to say
(hold's `whole`), and is not whether its Sonoff firmware is, so that a backup may
be taken: ESPHome's bootloader is written over Sonoff's with the settings left as
they were. Where they may not be, the device's record is gone by, else what this
computer knows from before, else nothing; and the end of the run says so of all but
the record (left_to_say, motor.doubt). A read that fails stops the run: it never
goes on with older settings for that.
"""

from __future__ import annotations

import json
import struct
import time
from typing import TYPE_CHECKING, Any, Callable, NamedTuple, TypeVar

from tools.autoflash import errors, helper_protocol, kinds, output, records, run_record, runs
from tools.autoflash.helper_protocol import Helper, HelperError, Refused
from tools.beken import ef40, outlet_settings
from tools.espressif import ais_records, esp8266_settings, layouts

if TYPE_CHECKING:
    from tools.autoflash.context import Context

T = TypeVar("T")

# The run's input that keeps what it goes by: where it is from (SOURCES), the
# start of the installer it was so at (its boot id), and what was found (Kept, as
# to_json has it); or why nothing was (GONE, TOO_OLD).
KEPT = "sonoff_settings"
# Where a run has Sonoff's settings from: read off the device; the backup it has
# just taken itself; the device's record of an earlier run, which read them; an
# earlier backup, or what this computer remembers of a motor's; or nowhere.
DEVICE, BACKUP, RECORD, EARLIER, NONE = SOURCES = ("device", "backup", "record", "earlier backup", "none")
# What a run's report says besides (report_data.settings_read): read off the
# device, and a motor's in it not understood, so that older ones were gone by, or none.
NOT_UNDERSTOOD = "not understood"
REPORTED = (*SOURCES, NOT_UNDERSTOOD)
# What the log calls each.
WHERE = {DEVICE: "read off the device", BACKUP: "in the backup just taken", RECORD: "in the device's record of its run",
         EARLIER: "in its earlier Sonoff backup", NONE: "not known"}
# A Dual R3's settings as this computer's last conversion of it found them, in
# device.json: a later move goes by them, not by an older backup (motor.py).
REMEMBERED = "sonoff_motor"
# Tries at reading them, the installer reached afresh before each after the
# first, and how long between (s).
TRIES, PAUSE = 3, 5.0
# The longest a value is as JSON, of a setting that firmware keeps: a number or a
# word. One longer is kept as NOT_KEPT, which no reader takes for a setting, as the
# device's record has one sector for all of it.
VALUE_MOST, NOT_KEPT = 24, "?"

NOT_READ = "Sonoff's settings could not be read off the device ({why}), and this run carries them across, so "
# The same of a move, which carries none of them (motor.asks_record).
MOTOR_NOT_READ = ("whether the device drives a motor could not be read off its record of the run ({why}), and this run goes "
                  "by it, so ")
# Where Sonoff's firmware is seen whole: the installer goes back to it.
STILL_SONOFFS = ("nothing has been written over Sonoff's firmware: run this again, or switch the device off and on to go "
                 "back to Sonoff's firmware")
# Where it is not, or a Beken device's, which the installer replaced.
NO_MORE_WRITTEN = ("nothing more has been written: run this again, or with --new --firmware sonoff to go back to "
                   "Sonoff's firmware")
TRYING_AGAIN = "    Sonoff's settings could not be read off the device ({why}): trying again."
MOTOR_TRYING_AGAIN = "    The device's record of its run could not be read ({why}): trying again."
# Why a run has only what was known before, and what it says then.
GONE = "Sonoff's settings could no longer be read off the device"
TOO_OLD = "an earlier release's installer was on the device, which could not read Sonoff's settings"
ONLY_KNOWN = "For {what} this run had only {by} to go by, as {why}: check it is still as you want."


class Kept(NamedTuple):
    """What a kind's Sonoff firmware keeps: its relays' settings, by the form
    it has them in (inching.FORMS), as a JSON object's named keys, or as a
    record's bytes; and a motor's (motor.SONOFF_KEYS). None for what
    the kind has not, or what could not be read."""
    relays: dict[str, Any] | bytes | None = None
    motor: dict[str, Any] | None = None


def to_json(kept: Kept) -> dict[str, Any]:
    """`kept` as a run's record has it, on this computer and on the device."""
    return {"relays": kept.relays.hex() if isinstance(kept.relays, bytes) else kept.relays, "motor": kept.motor}


def from_json(found: Any) -> Kept | None:
    """The same read back; None for anything else."""
    def read() -> Kept | None:
        relays, motor = found["relays"], found["motor"]
        if not (isinstance(relays, (dict, str, type(None))) and isinstance(motor, (dict, type(None)))):
            return None
        return Kept(bytes.fromhex(relays) if isinstance(relays, str) else relays, motor)
    return readable(read)


def of_flash(kind: kinds.Kind, flash: bytes) -> Kept:
    """What the kind's Sonoff firmware keeps in its `flash`, a Beken device's
    own data alone (records.BEKEN_REGION)."""
    return Kept(readable(lambda: relays_in(kind, flash)) if kind.inching else None,
                readable(lambda: motor_in(flash)) if kind.motor_mode else None)


def readable(read: Callable[[], T | None]) -> T | None:
    """What `read` finds; None where what it reads is cut short, or is not as
    that firmware writes it."""
    try:
        return read()
    except (ValueError, LookupError, TypeError, struct.error):
        return None


def relays_in(kind: kinds.Kind, flash: bytes) -> dict[str, Any] | bytes | None:
    """The relays' settings, by the kind's form."""
    from tools.autoflash import inching   # it builds on this module
    form = inching.FORMS[kind.inching]
    if form.shape:
        record = esp8266_settings.newest(flash, form.shape)
        return record and esp8266_settings.alone(record, form.shape)
    if form.state:
        return named(inching.sonoff_settings(form, flash), inching.setting_names(form))
    if form.key:
        value = outlet_settings.kept(flash)
        return None if value is None else outlet_settings.alone(value)
    record = inching.outlets_record(flash)
    return None if record is None else ais_records.outlets_alone(record)


def motor_in(flash: bytes) -> dict[str, Any] | None:
    """A motor's settings, and whether the device drives one."""
    from tools.autoflash import motor   # it builds on this module
    return named(motor.sonoff_settings(flash), motor.SONOFF_KEYS)


def named(settings: dict[str, Any] | None, keys: tuple[str, ...]) -> dict[str, Any] | None:
    """`settings` cut down to `keys`, each a number or a word (VALUE_MOST);
    None for none."""
    return None if settings is None else {
        key: settings[key] if len(json.dumps(settings[key])) <= VALUE_MOST else NOT_KEPT for key in keys if key in settings}


def in_backup(ctx: Context) -> Kept:
    """What the device's Sonoff backup on this computer has; nothing without
    a backup, or one that cannot be read."""
    backup = earlier(ctx)
    if backup is None:
        return Kept()
    try:
        flash = (backup.directory / (records.BEKEN_BACKUP_BIN if backup.family == "beken" else "flash.bin")).read_bytes()
    except OSError:
        return Kept()
    return of_flash(kinds.of_run(ctx.state), flash)


def spans(kind: kinds.Kind) -> tuple[tuple[int, int], ...]:
    """The ranges of the flash (at, length) that hold them, whole sectors."""
    if kind.family == "beken":
        start, end = ef40.APP_STORE   # a value may be in any of its sectors
        return ((start, end - start),)
    if kind.family == "esp8266":
        start = esp8266_settings.SECTORS[0]   # both the record's sectors, and the one that says which is the newest
        return ((start, esp8266_settings.END - start),)
    layout = layouts.of(kind.layout)   # the settings, and the table that says where they are
    return (layout.sonoff_table_at, layouts.SECTOR), (layout.nvs, layout.nvs_size)


def of_device(kind: kinds.Kind, installer: Helper) -> Kept:
    """What the device has now, `spans` read through the installer, each part
    as the device's own hash of it says. HelperError where one cannot be."""
    start, size = records.BEKEN_REGION if kind.family == "beken" else (0, max(at + length for at, length in spans(kind)))
    flash = bytearray(b"\xff" * size)
    for at, length in spans(kind):
        flash[at - start:at - start + length] = helper_protocol.read_span(installer, at, length)
    return of_flash(kind, bytes(flash))


def carries(ctx: Context) -> bool:
    """Whether the run carries any of them: to another firmware than Sonoff's,
    of a kind that has any, and not a move, which carries what the firmware it
    leaves has."""
    kind = kinds.of_run(ctx.state)
    return (bool(kind.inching or kind.motor_mode) and runs.run_firmware(ctx.state) != "sonoff"
            and run_record.came_from_of(ctx.state) in (None, "sonoff"))


def hold(ctx: Context, reach: Callable[[], Helper], whole: Callable[[Helper], bool],
         record: Callable[[Helper], run_record.Record | None], installer: Helper | None = None, *,
         saved: bool) -> Helper | None:
    """The run held to the settings as the device has them now, read off it where
    they are not what the run has: called as the backup is done with, and by
    each step that writes over Sonoff's firmware, before it does. `reach` gives
    the installer (the family's), `whole` says whether Sonoff's settings are
    whole on the device, and `record` gives the device's record of a run,
    HelperError where either cannot be asked; `installer`, one reached already.
    `saved`: this run has just taken the backup, which is what the device has.
    The installer as last reached, for the caller to go on with; None where the
    run carries none, and nothing was asked of the device. A move carries none:
    but where nothing told whether it leaves a motor's firmware, the device's
    record is asked that (motor.asks_record)."""
    from tools.autoflash import motor   # it builds on this module
    if not (carries(ctx) or motor.asks_record(ctx)):
        return None
    if saved:
        keep(ctx, BACKUP, in_backup(ctx), None)
    why, seen_whole = "", False
    not_read, trying_again = (NOT_READ, TRYING_AGAIN) if carries(ctx) else (MOTOR_NOT_READ, MOTOR_TRYING_AGAIN)
    for attempt in range(TRIES):
        if attempt:
            output.say(trying_again.format(why=why))
            time.sleep(PAUSE)
        if attempt or installer is None:
            installer = reach()
        try:
            if not carries(ctx):
                motor.take_record(ctx, record(installer))
                return installer
            boot = helper_protocol.boot_of(installer.info())[0]
            held = ctx.state.input(KEPT) or {}
            if saved:
                keep(ctx, BACKUP, in_backup(ctx), boot)
            elif boot and held.get("boot") == boot:
                pass
            elif whole(installer):
                seen_whole, began = True, time.monotonic()
                output.event("phase", phase=output.SETTINGS_READ)
                keep(ctx, DEVICE, of_device(kinds.of_run(ctx.state), installer), boot)
                output.log_only(f"    Sonoff's settings read off the device for this run in {time.monotonic() - began:.1f} "
                                "s; a backup from before is left as it is.")
            else:
                gone(ctx, record(installer))
            return installer
        except (HelperError, Refused) as exc:
            if saved:   # no reason to stop: the next step asks again
                return installer
            why = str(exc)
    raise errors.CutOff(not_read.format(why=why) + (
        STILL_SONOFFS if seen_whole and kinds.of_run(ctx.state).family != "beken" else NO_MORE_WRITTEN))


def hold_before_replacing(ctx: Context, read: Callable[[], bytes | None], whole: Callable[[bytes], bool]) -> None:
    """The same before an earlier release's installer, which cannot write, is
    replaced over Sonoff's firmware: after that nothing tells whether the
    settings are whole. `read` gives the device's whole flash through it, all
    it can be asked for, None where it cannot read either; `whole` says whether
    Sonoff's firmware is in it, and so its settings."""
    if not carries(ctx):
        return
    why = ""
    for attempt in range(TRIES):
        if attempt:
            output.say(TRYING_AGAIN.format(why=why))
            time.sleep(PAUSE)
        try:
            flash = read()
        except OSError as exc:
            why = str(exc)
            continue
        if flash is not None and whole(flash):
            keep(ctx, DEVICE, of_flash(kinds.of_run(ctx.state), flash), None)
            output.log_only("    Sonoff's settings read off the device for this run, through the installer it had.")
        else:
            gone(ctx, None, TOO_OLD if flash is None else GONE)
        return
    raise errors.CutOff(NOT_READ.format(why=why) + NO_MORE_WRITTEN)


def keep(ctx: Context, source: str, kept: Kept, boot: str | None) -> None:
    """`kept`, from `source`, what the run goes by from now on: and that it came
    from Sonoff's firmware, where the run did not know, as one begun on the
    installer does not."""
    ctx.state.set_input(KEPT, {"from": source, "boot": boot, "found": to_json(kept)})
    if run_record.came_from_of(ctx.state) is None:
        ctx.state.set_input(run_record.CAME_FROM, "sonoff")
    if kept.motor is not None and ctx.state.input("device_mac"):
        records.remember_device(ctx.state.input("device_mac"), **{REMEMBERED: kept.motor})


def gone(ctx: Context, record: run_record.Record | None, why: str = GONE) -> None:
    """They cannot be read off the device, for `why`: the run goes by the
    device's `record` of the run that read them, where that is another's than
    this one, so later, or this one never read them; else by what it read
    before; else by what is known from before, where anything is."""
    from tools.autoflash import motor   # it builds on this module
    motor.take_record(ctx, record)
    if not carries(ctx):
        return   # a move's after all, as the device told it meanwhile
    theirs = None if record is None else from_json(record.options.get(run_record.SONOFFS))
    if theirs is not None and (now(ctx) is None or not run_record.its_own(ctx, record)):
        output.log_only("    Sonoff's settings are gone by as the device's record of its run has them.")
        keep(ctx, RECORD, theirs, None)
    elif now(ctx) is None:
        output.log_only(f"    None of Sonoff's settings are read off the device: {why}.")
        # The first reason stands: once that installer was replaced, they are gone.
        ctx.state.set_input(KEPT, {"from": NONE if earlier(ctx) is None else EARLIER,
                                   "why": (ctx.state.input(KEPT) or {}).get("why", why)})


def earlier(ctx: Context) -> records.Backup | None:
    """The device's Sonoff backup on this computer."""
    mac = ctx.state.input("device_mac")
    return records.find_backup(mac) if mac else None


def now(ctx: Context) -> Kept | None:
    """The settings as this run found them on the device, or in its record of
    the run that did; None where it has not."""
    return from_json((ctx.state.input(KEPT) or {}).get("found"))


def found(ctx: Context) -> Kept:
    """What the run goes by: the settings as it found them on the device, else
    as an earlier backup has them."""
    held = now(ctx)
    return in_backup(ctx) if held is None else held


def source(ctx: Context) -> str | None:
    """Where the run has them from, one of SOURCES; None for a run that carries
    none of them, or has not got so far."""
    return (ctx.state.input(KEPT) or {}).get("from")


def why(ctx: Context) -> str:
    """Why the run has not read them (GONE, TOO_OLD)."""
    return (ctx.state.input(KEPT) or {}).get("why", GONE)


def where(ctx: Context) -> str:
    """Where the run has them from, as the log says it."""
    return WHERE[source(ctx) or EARLIER]


def its_backup(ctx: Context) -> str:
    """The device's earlier backup, as the end of a run says it."""
    backup = earlier(ctx)
    return "its Sonoff backup" + (f" of {backup.taken}" if backup and backup.taken else "")


def left_to_say(ctx: Context) -> list[str]:
    """What a run says of the relays' settings it had to go by an earlier backup
    for: each one that it did, set there or not; [] where the backup said nothing
    either, which inching.py says. A motor's is motor.doubt's to say."""
    from tools.autoflash import inching, motor   # they build on this module
    if source(ctx) != EARLIER or motor.drives(ctx) or found(ctx).relays is None \
            or ctx.state.input(inching.OUTCOME) == inching.UNREAD[inching.NOT_READ]:
        return []
    what = "interlock and inching" if kinds.of_run(ctx.state).interlock else "inching"
    return [ONLY_KNOWN.format(what=what, by=its_backup(ctx), why=why(ctx))]
