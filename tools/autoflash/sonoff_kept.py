"""What Sonoff's firmware keeps in a device's flash of the settings a conversion
carries across: each relay's inching (inching.py), interlock (interlock.py), and
a motor's setup (motor.py).

Only what those read is taken out of the flash: of a JSON object the keys each
names, of an ESP8266's record and the ais SDK's the bytes esp8266_settings.py and
ais_records.py read, of a Beken's value the entry outlet_settings.py does. The rest of
Sonoff's settings hold the Wi-Fi password and the device's eWeLink keys.
"""

from __future__ import annotations

import struct
from typing import TYPE_CHECKING, Any, Callable, NamedTuple, TypeVar

from tools.autoflash import kinds, records
from tools.beken import outlet_settings
from tools.espressif import ais_records, esp8266_settings

if TYPE_CHECKING:
    from tools.autoflash.context import Context

T = TypeVar("T")


class Kept(NamedTuple):
    """What a kind's Sonoff firmware keeps: its relays' settings, by the form
    it has them in (inching.FORMS), as a JSON object's named keys, or as a
    record's bytes; and a motor's (motor.SONOFF_KEYS). None for what
    the kind has not, or what could not be read."""
    relays: dict[str, Any] | bytes | None = None
    motor: dict[str, Any] | None = None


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
    """`settings` cut down to `keys`; None for none."""
    return None if settings is None else {key: settings[key] for key in keys if key in settings}


def in_backup(ctx: Context) -> Kept:
    """What the device's Sonoff backup on this computer has; nothing without
    a backup, or one that cannot be read."""
    mac = ctx.state.input("device_mac")
    backup = records.find_backup(mac) if mac else None
    if backup is None:
        return Kept()
    try:
        flash = (backup.directory / (records.BEKEN_BACKUP_BIN if backup.family == "beken" else "flash.bin")).read_bytes()
    except OSError:
        return Kept()
    return of_flash(kinds.of_run(ctx.state), flash)


def found(ctx: Context) -> Kept:
    """What a run goes by."""
    return in_backup(ctx)
