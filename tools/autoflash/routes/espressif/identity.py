"""The device's Sonoff identity, wherever it is (tools/espressif/sonoff_identity.py):
kept on its way to Tasmota or ESPHome (S1, I1; K1 from the hub, hub.py's),
taken off Tasmota's layout as it leaves (L1), and found again on its way back
to Sonoff's firmware (R1).
"""

from __future__ import annotations

from typing import Any, Callable, TYPE_CHECKING

from tools.autoflash import hostsys, kinds, output, plans, records, report_data
from tools.espressif import chips, flashmap, identity_check, sonoff_identity
from tools.espressif.layouts import TASMOTA_OFFICIAL_TABLE_SHA256 as OFFICIAL_TABLE_SHA256
from tools.espressif.sonoff_identity import Identity, IdentityError
from tools.ewelink.get_device_key import dispatch_server
from tools.autoflash.routes.espressif import images

if TYPE_CHECKING:
    from tools.autoflash.context import Context
    from tools.espressif.layouts import Layout


# Why a device whose firmware is Sonoff's ais SDK (kinds.Kind.ais_sdk) goes
# back to Sonoff's firmware only from its backup.
AIS_SDK = ("its Sonoff firmware keeps its identity in records of its own, which this tool keeps only "
           "in the device's backup")


# Testing (cli.py --simulate-no-identity): a device that keeps no Sonoff identity
# - in its settings or its sector - and is in no eWeLink account, as one
# another tool converted and that was then removed from the app.
SIMULATE_NONE = False


def from_backup(ctx: Context) -> Identity | None:
    """The identity in the device's Sonoff backup on this computer."""
    mac = ctx.state.input("device_mac")
    backup = records.find_backup(mac) if mac else None
    if backup is None:
        return None
    try:
        flash = (backup.directory / "flash.bin").read_bytes()
        partition = flashmap.nvs(flash)
        return sonoff_identity.from_nvs(flash[partition.offset:partition.offset + partition.size])
    except (OSError, ValueError, KeyError):
        return None


def from_settings(ctx: Context, layout: Layout) -> Identity | None:
    """The identity in the settings of a device on Sonoff's layout, read through
    the Berry Tasmota: Sonoff's own, kept by ESPHome, or put there as it left
    Tasmota. A read that fails raises: a device that did not answer may keep one."""
    if SIMULATE_NONE:
        return None
    return sonoff_identity.from_nvs(ctx.device.read_nvs(layout.nvs, layout.nvs_size))


def kept_in_sector(ctx: Context) -> Identity | None:
    """The identity in the sector at the top of the device's flash, read
    through the Berry Tasmota (in_sector), found by what the sector says it
    is, whatever the table: on Tasmota's layout the table's entry for it may
    have gone with a reflash, which is said. A read that fails raises, as
    from_settings."""
    if SIMULATE_NONE:
        return None
    device = ctx.device
    identity = in_sector(device.read_region)
    if identity is not None and device.sha_region(plans.TABLE_ADDRESS, plans.SECTOR) == OFFICIAL_TABLE_SHA256:
        output.say("    The device's partition table no longer has the entry for the sector that")
        output.say("    keeps its Sonoff identity (Tasmota written over it whole, say), but the")
        output.say("    sector itself is there.")
    return identity


def in_sector(read: Callable[[int, int], bytes]) -> Identity | None:
    """The identity in the sector at the top of the flash, as `read(at,
    length)` reads the device - through the Berry Tasmota, or the helper -
    if the sector holds one whole (its checksum says). On Sonoff's layout it
    is the end of ota_1, past any firmware written there: the updates that
    bring a device back to the hub write only as far as their image, so it is
    still there when the startup firmware has wiped the settings (its
    persist-settings.patch), or once S1 has written Tasmota's over Sonoff's."""
    header = read(sonoff_identity.SECTOR_AT, sonoff_identity.HEADER.size)
    if header[:len(sonoff_identity.MAGIC)] != sonoff_identity.MAGIC:
        return None
    length = sonoff_identity.HEADER.unpack(header)[2]
    return sonoff_identity.from_sector(header + read(sonoff_identity.SECTOR_AT + len(header),
                                                     min(length, sonoff_identity.SECTOR_SIZE - len(header))))


def account_record(ctx: Context, identity: Identity | None = None, mac: str | None = None) -> dict[str, Any] | None:
    """The device's record in its eWeLink account: by its id where that is known,
    else by its Wi-Fi MAC (`mac`, else the run's), which the record carries."""
    if SIMULATE_NONE:
        return None
    devices = ctx.account_devices() or []
    mac = hostsys.normalise_mac(str(mac or ctx.state.input("device_mac") or ""))
    for device in devices:
        params = device.get("params") or {}
        if (identity and device.get("deviceid") == identity.deviceid) or (
                mac and params.get("staMac") and hostsys.normalise_mac(str(params["staMac"])) == mac):
            return device
    return None


def from_account(ctx: Context, kind: kinds.Kind) -> Identity | None:
    """The identity rebuilt from the device's eWeLink account record."""
    device = account_record(ctx)
    if device is None:
        return None
    try:
        return sonoff_identity.from_account(device, dispatch_server(ctx.ewelink_region()),
                                            encrypted=images.chip_of(kind).key == "esp32")
    except IdentityError as exc:
        output.tell(f"    The device's eWeLink record cannot rebuild its identity: {exc}.")
        return None


def checked(ctx: Context, flash: bytes, efuse: bytes | None, device: dict[str, Any],
            chip: chips.Chip) -> dict[str, Any]:
    """Whether the identity in `flash` could be rebuilt from the account's
    record `device` (tools/espressif/identity_check.py), as from_account
    would: its outcomes alone, which go in the log too. Worked out here, on
    the flash as read; nothing of either leaves the computer."""
    found = identity_check.check(flash, device, efuse=efuse, dispatch=dispatch_server(ctx.ewelink_region()),
                                 encrypted=chip.key == "esp32")
    output.log_only(f"    {identity_check.describe(found)}")
    return found


def check_backup(ctx: Context, flash: bytes, efuse: bytes) -> None:
    """The identity check (checked) on the backup C3 has just taken, for the
    run's report, where the run is signed in to the device's eWeLink account,
    found by the MAC its chip gives: a run that is not asks eWeLink nothing."""
    if not getattr(getattr(ctx, "ewelink", None), "held", None):
        return
    device = account_record(ctx, mac=flashmap.mac_of_efuse(efuse))
    if device is not None:
        ctx.state.set_input(report_data.IDENTITY_CHECK,
                            checked(ctx, flash, efuse, device, images.chip_of(kinds.of_run(ctx.state))))
