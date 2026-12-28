"""An ESP8266 device's Sonoff identity, wherever it is
(tools/espressif/esp8266_identity.py): kept on its way to Tasmota or ESPHome
(W1, I1), and found again on its way back to Sonoff's firmware (R1) - laid
out and named as the Espressif route's routes/espressif/identity.py, whose
switches (SIMULATE_NONE) and account lookup (account_record) it shares.

Where the Espressif route keeps it in a sector of its own at the top of the
flash, an ESP8266 keeps it in the settings of the firmware it runs
(esp8266_identity: Tasmota's Rule3, the top of ESPHome's preferences), as no
sector of its 1 MB outlasts both firmwares' updates; so it is read there:
through Tasmota (kept_in_settings), or through the installer, from every
sector either keeps its settings in (in_settings).
"""

from __future__ import annotations

import struct
from typing import Any, Callable, TYPE_CHECKING

from tools.autoflash import output, records
from tools.autoflash.device import DeviceError
from tools.autoflash.routes.espressif import identity as espressif_identity
from tools.espressif import esp8266_boot, esp8266_identity, esp8266_record, esp8266_seal
from tools.espressif.sonoff_identity import Identity, IdentityError
from tools.ewelink.get_device_key import dispatch_server

if TYPE_CHECKING:
    from tools.autoflash.context import Context

# Sonoff's app slot on a 1 MB flash, as far as its updater writes it.
STOCK_SLOT = 0x73000


def slot_apps(flash: bytes) -> list[bytes]:
    """What either user slot of a whole flash holds, as far as Sonoff's
    updater writes it: where Sonoff's app is, whichever slot."""
    return [flash[slot:slot + STOCK_SLOT] for slot in (esp8266_boot.USER1, esp8266_boot.layout(flash).user2)]


def from_flash(flash: bytes) -> Identity | None:
    """The identity in a whole flash: in Sonoff's stores, read under the key
    the app in either user slot carries, or in the earlier record where it
    keeps that instead (esp8266_record.kept); None where there is none."""
    apps = slot_apps(flash)
    if esp8266_record.kept(flash, apps) == esp8266_record.RECORD:
        return esp8266_identity.from_earlier(flash)
    return esp8266_identity.from_stores(flash, *apps)


def chips(ctx: Context, chip: int | None = None) -> frozenset[int]:
    """This device's chip ids: the one its MAC makes, the one of the MAC its
    run is filed under (its chip's, where a repeater shows its own), and
    `chip`, the one the installer says, where given. Several where they
    differ, so that a record made on any is one it may keep; flash_of then
    refuses the chip that is not the MAC's."""
    macs = {ctx.state.input("device_mac"), records.mac_of_run(ctx.dir)} - {None}
    return frozenset({*(esp8266_seal.chip_id(str(mac)) for mac in macs), *([chip] if chip is not None else [])})


def its_own(ctx: Context, found: Identity | None, chip: int | None = None) -> Identity | None:
    """`found` where it may be this device's: None, said, where the MAC its
    factory record names (esp8266_identity.chip_of) makes another chip id
    than this device's MAC, or than `chip`, the one the installer says. A
    Tasmota configuration restored from another device carries that
    device's Rule3, and with it its identity: written here, this device
    would go back to Sonoff's firmware as the other, its id and key the
    other's. One whose record names no MAC is taken: nothing says it is
    another's. (An ESP32's record names no MAC: its frame_params holds
    none, so the Espressif route has nothing to hold one to.)"""
    if found is None:
        return None
    made_on, here = esp8266_identity.chip_of(found), chips(ctx, chip)
    if made_on is None or not here or made_on in here:
        return found
    output.tell("    The Sonoff identity the device keeps is another device's (its MAC names another chip), from "
                "settings restored from that device, say: it is not used.")
    return None


def from_backup(ctx: Context) -> Identity | None:
    """The identity in the device's Sonoff backup on this computer."""
    mac = ctx.state.input("device_mac")
    backup = records.find_backup(mac) if mac else None
    if backup is None or backup.family != "esp8266":
        return None
    try:
        return from_flash((backup.directory / "flash.bin").read_bytes())
    except (OSError, ValueError, IndexError, struct.error):   # a backup cut short, say
        return None


def kept_in_settings(ctx: Context) -> Identity | None:
    """The identity Tasmota keeps, read through Tasmota: the text of its
    Rule3 (esp8266_identity.TASMOTA_RULE), as the Espressif route reads its
    sector through Tasmota's Berry (kept_in_sector). None where Tasmota says
    no such rule (its "Command": "Unknown", a build without rules, as
    minimal) or the rule is empty; a read that fails, or an answer of any
    other shape, raises DeviceError: a device that did not answer as Tasmota
    does may keep one. Only the rule Tasmota
    runs on, where R1 reads every copy of its settings (in_settings), the
    copy Tasmota last saved among them: R1 finds what this finds, unless an
    older copy holds another of this device's records (then two differ,
    and R1 writes nothing) or the rule changed between the two. IdentityError
    where the rule holds two that differ."""
    if espressif_identity.SIMULATE_NONE:
        return None
    rule = esp8266_identity.TASMOTA_RULE_NAME
    said = ctx.device.command(rule)
    if isinstance(said, dict) and said.get("Command") == "Unknown":
        return None
    text = said.get(rule, {}).get("Rules") if isinstance(said, dict) and isinstance(said.get(rule), dict) else None
    if not isinstance(text, str):
        raise DeviceError(f"Tasmota did not say the device's Sonoff identity: its answer to {rule} holds no "
                          f"rule's text ({str(said)[:200]})")
    return esp8266_identity.find(text.encode())


def in_settings(read: Callable[[int, int], bytes], chips: frozenset[int] = frozenset()) -> Identity | None:
    """The identity in the settings Tasmota or ESPHome keep, as `read(at,
    length)` reads the device through the installer: every sector either
    keeps them in (esp8266_identity.SETTINGS_SPAN), each a whole record by
    its checksum. They outlast the installer going in as the firmware's own
    update, which is staged below them, and Tasmota's own move of its
    settings into its EEPROM sector as an update begins. With `chips`
    (chips()), one made on another chip is left out, another device's.
    IdentityError where two of them differ (esp8266_identity.find)."""
    if espressif_identity.SIMULATE_NONE:
        return None
    start, end = esp8266_identity.SETTINGS_SPAN
    return esp8266_identity.find(read(start, end - start), chips)


# eWeLink not reached to look the device up, and what a run going back says
# then: the Espressif route's, shared.
AccountUnreachable = espressif_identity.AccountUnreachable
not_to_be_had_now = espressif_identity.not_to_be_had_now


def account_record(ctx: Context, identity: Identity | None = None) -> dict[str, Any] | None:
    """The device's record in its eWeLink account (the Espressif route's
    account_record): by its id where that is known, else by its MAC.
    AccountUnreachable where eWeLink could not be reached to say."""
    return espressif_identity.account_record(ctx, identity)  # type: ignore[arg-type]


def from_account(ctx: Context) -> Identity | None:
    """The identity rebuilt from the device's eWeLink account record, its
    MACs the chip's, as this run knows it; AccountUnreachable where eWeLink
    could not be reached."""
    device = account_record(ctx)
    mac = ctx.state.input("device_mac")
    if device is None or not mac:
        return None
    try:
        return esp8266_identity.from_account(device, str(mac).lower())
    except IdentityError as exc:
        output.tell(f"    The device's eWeLink record cannot rebuild its identity: {exc}.")
        return None


def dispatch(ctx: Context) -> tuple[str, int]:
    """Where Sonoff's firmware on an ESP8266 asks which server to connect
    to, for the account's region: 3.8.2's eu-disp.coolkit.cc, where the
    ESP32's asks eu-dispd (dispatch_server); a stand-in's disp. name."""
    host, port = dispatch_server(ctx.ewelink_region())
    return host.replace("-dispd.", "-disp.", 1), port
