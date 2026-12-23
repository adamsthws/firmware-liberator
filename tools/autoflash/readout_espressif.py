"""A readout of an Espressif device the tool does not convert yet: one with a
chip there is a bridge for (an ESP32-C3 or a classic ESP32).

Its Sonoff updater is sent the bridge alone, wrapped under the firmware name
eWeLink gives the device: the bridge goes in the spare app slot, reads the
whole flash, and has already chosen Sonoff's slot again for the next start, so
switching the device off and on puts it back as it was, settings and pairing
kept. Only what was in the spare slot is lost (often the Sonoff version before
the last update).

The copy is anonymised (tools/espressif/scrub.py): its Wi-Fi passwords taken
out, as far as its settings show them, and its eWeLink identity and the
chip's MAC - in the flash and the eFuses alike (anonymise) - replaced by
made-up ones, so it still starts in the emulator as the device did. The copy
kept on the computer, as the device's Sonoff backup, is the device's own,
untouched.

Each stage leans on the conversion's own helpers: the bridge sent as the
conversion sends it (tools/espressif/serve_tasmota_ota.py), and found as it is
found (routes/espressif/installer.py). What an ESP8266's readout does alike -
the go-ahead, the read, the wait for Sonoff's firmware - is in
readout_device.py, which both use.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, TYPE_CHECKING

from tools.autoflash import firewall, hostsys, kinds, output, records, prompts, readout_device, safety_locks
from tools.autoflash.anonymise import MADE_UP_MAC, Taken
from tools.autoflash.errors import Abort, NothingWritten, StoppedPartWay
# Shared with an ESP8266's readout, here under their own names, as the
# conversion's tests and the fault suites reach them.
from tools.autoflash.readout_device import BRIDGE_HOST, Read, back_on_sonoff, find_bridge, read_tried  # noqa: F401
from tools.autoflash.routes import arrival
from tools.autoflash.routes.espressif import identity, images, installer
from tools.autoflash.runs import ROOT
from tools.espressif import app_desc, build_vendor_ota, chips, device_facts, dump_stock_flash, flashmap, scrub, serve_tasmota_ota
from tools.ewelink import firmware_name, ota_push
from tools.ewelink.get_device_key import CALLS

if TYPE_CHECKING:
    from tools.autoflash.context import Context

# The chips the bridge runs on, as a firmware name says them (firmware_name.chip_of).
BRIDGE_CHIPS = {"ESP32C3": chips.ESP32C3, "ESP32D0WD": chips.ESP32}
# What a readout must download of the firmware eWeLink offers (readout.Reader):
# nothing, as Sonoff's firmware stays where it is.
FETCHES_OFFERED = False


def learned_of(kind: kinds.Kind) -> firmware_name.Learned:
    """The firmware name a listed kind's own firmware has, where eWeLink's
    file does not say it: the one a conversion sends it under."""
    return firmware_name.Learned(kind.wrapper_model, firmware_name.chip_of(kind.wrapper_model),
                                 "this tool's list of devices")


def reads(learned: firmware_name.Learned, updates: list) -> chips.Chip | None:
    """The chip the bridge is sent for, by the firmware name; None where
    there is no bridge for it."""
    return BRIDGE_CHIPS.get(learned.chip)


def cannot(learned: firmware_name.Learned) -> str:
    """Why a device of a kind read in full, but for which reads finds
    nothing, is not read."""
    return f"there is no bridge for its chip ({learned.chip or 'not named'}) yet"


def left_with(kind: kinds.Kind, host: str, mac: str | None) -> None:
    """None: Sonoff's firmware is still in its own slot beside the reader, so
    nothing eWeLink offers is needed to go back (readout_beken.left_with)."""
    return None


def answers(host: str) -> bool:
    """Whether a reader a readout stopped part way left answers at `host`."""
    return installer.bridge_answers(host)


# What gets the device back on Sonoff's firmware where its memory could not
# be read (readout_device.read_tried): the reader sits in the spare slot, and
# Sonoff's firmware is still chosen for the next start.
ADVICE = "Switch it off and on: it starts its Sonoff firmware again"


def read(ctx: Context, chip: chips.Chip, name: str, version: str, device: dict[str, Any], *, known: bool = False,
         skippable: bool = False) -> Read:
    """Read the device's whole flash through the bridge (read_out), keep it as
    its Sonoff backup, and check its identity against the account's record
    while the flash is as read (identity.checked). `skippable`: one device of
    several, which its question may pass by."""
    flash, efuse, info, report = read_out(ctx, chip, name, version, str(device.get("deviceid") or ""),
                                          known=known, skippable=skippable)
    said = device_facts.parse_info(info) if info else {}
    try:
        saved, fresh = records.save_backup(flash, efuse, report, version, kind=readout_device.describe(device))
    except ValueError:   # no MAC in its eFuses to file it under
        saved, fresh = None, False
    return Read(flash, ctx.state.input(BRIDGE_HOST), info_of(info), firmware_of(flash), report.get("matches_device"),
                table_sha256=table_sha256(flash), facts=device_facts.lines(flash, efuse, said or None),
                # Before anything is taken out: whether its identity could be
                # rebuilt from its account record, sent as outcomes alone.
                identity_check=identity.checked(ctx, flash, efuse, device, chip),
                files={"efuse.bin": efuse, "report.json": json.dumps(report, indent=2).encode()},
                backup=readout_device.kept(saved, fresh))


def info_of(info: bytes | None) -> dict[str, str]:
    """What the bridge said of itself (its first line) and of the chip, as
    every family's info.txt has it: its name: value lines, none of which
    names the device (firmware/helper/core/helper_core.c, info_handler)."""
    if not info:
        return {}
    return {"bridge": info.decode("ascii", "replace").splitlines()[0].strip(), **device_facts.parse_info(info)}


def restore(ctx: Context, chip: chips.Chip, got: Read, device: dict[str, Any]) -> bool:
    """The device back on its Sonoff firmware (readout_device.back_on_sonoff):
    whether it answered again."""
    return back_on_sonoff(ctx)


# The MACs ESP-IDF derives from the base one in the eFuses, each the next:
# the soft access point's, Bluetooth's and Ethernet's.
DERIVED_MACS = 3


def _plus(mac: bytes, n: int) -> bytes:
    return ((int.from_bytes(mac, "big") + n) % (1 << 48)).to_bytes(6, "big")


def anonymise(ctx: Context, got: Read, taken: Taken) -> tuple[dict[str, bytes], int]:
    """The flash read, its Wi-Fi and eWeLink identity taken out
    (tools/espressif/scrub.py), and the chip's MAC made up throughout, in
    the flash and in the eFuses (flashmap.efuse_with_mac), the same made-up
    one in both, report.json's efuse_sha256 then the made-up eFuses'. Each
    value noted in `taken`; the files changed, and how many places were."""
    efuse = got.files["efuse.bin"]
    mac = bytes.fromhex(flashmap.mac_of_efuse(efuse).replace(":", ""))
    made = bytes.fromhex(MADE_UP_MAC.replace(":", ""))
    for n in range(DERIVED_MACS + 1):
        taken.mac(_plus(mac, n), _plus(made, n))
    out, blanked = scrub.wifi(got.flash, taken)
    out, replaced = scrub.identity(out, taken)
    efuse = flashmap.efuse_with_mac(efuse, MADE_UP_MAC)
    report = json.loads(got.files["report.json"])
    report["efuse_sha256"] = hashlib.sha256(efuse).hexdigest()
    return {"flash.bin": out, "efuse.bin": efuse, "report.json": json.dumps(report, indent=2).encode()}, \
        blanked + replaced + 1


# The bridge's own project name: in the spare slot, where a readout put it.
BRIDGE_PROJECT = "autoflash_bridge"


def firmware_of(flash: bytes) -> dict[str, Any]:
    """What every genuine readout of this model and firmware version shares,
    read before anything is taken out, for the website to tell readouts that
    agree from one that does not: its partition table and each Sonoff app's
    build. Not the owner's settings, nor what lies past an app in its slot,
    which differ from device to device."""
    try:
        # Each entry's flags only where set: a table without any digests as
        # it did before they were read, so the website, which hashes this,
        # still takes whole readouts from this tool and earlier ones of such
        # a table to agree; one with a flag set (the BASICR4's) is told apart
        # from a table that differs from it only there.
        table = [[p.label, p.type, p.subtype, p.offset, p.size, *([p.flags] if p.flags else [])]
                 for p in flashmap.partitions(flash)]
        slots = flashmap.app_slots(flash)
    except ValueError:
        return {}
    apps = []
    for slot in slots:
        image = flash[slot.offset:slot.offset + slot.size]
        described, built = app_desc.parse(image), app_desc.elf_sha256(image)
        if described and built and described["project"] != BRIDGE_PROJECT:
            apps.append({"project": described["project"], "version": described["version"], "elf_sha256": built})
    return {"table": hashlib.sha256(json.dumps(table).encode()).hexdigest(),
            "apps": sorted(apps, key=lambda app: app["elf_sha256"])}


def table_sha256(flash: bytes) -> str | None:
    """The SHA-256 of the partition table's sector as read, wherever the table
    is: for a device added from this readout, the hash its layout's table is
    held to (tools/espressif/layouts.py, Seen). Kept apart from firmware_of,
    which the website hashes to tell readouts that agree. None with no table."""
    try:
        return flashmap.table_sha256(flashmap.table_sector(flash))
    except ValueError:
        return None


def read_out(ctx: Context, chip: chips.Chip, name: str, version: str, device_id: str, *,
             known: bool = False, skippable: bool = False) -> tuple[bytes, bytes, bytes | None, dict]:
    """Send the bridge to the account's device `device_id`, wait for it, and
    read the whole flash through it. `known`: a kind the tool converts, which the bridge has run on before."""
    app = chip.bridge_app()
    wrapped = ctx.dir / "autoflash-bridge-readout.ota"
    wrapped.write_bytes(images.as_sent(ctx, "readout", build_vendor_ota.build_wrapper(
        app, version=build_vendor_ota.app_version(app), model=name)))
    readout_device.agreed(readout_device.beside_sonoff(known), skippable=skippable)
    port = firewall.choose_port(ctx, "delivery_port", firewall.DELIVERY_PORTS, "the firmware")
    # Before anything else: a rule a run stopped part way left is taken over
    # here, and removed as this run ends.
    firewall.ensure_firewall(ctx)
    device_ip = ctx.state.input("device_ip")
    if device_ip and installer.bridge_answers(device_ip):
        # A readout stopped part way left it there: read through it.
        output.say("The reader is on the device already, from a readout stopped part way.")
        ctx.state.set_input(readout_device.STATE_KEY, "sent")
        return read_through(ctx, device_ip)
    while True:
        with safety_locks.lifted(ROOT, "RECOVERY_LOCK"), CALLS.run():
            code = hostsys.run_tool(hostsys.python_script(
                "tools/espressif/serve_tasmota_ota.py",
                "--listen-ip", ctx.listen_ip(), "--listen-port", str(port),
                "--device-ip", ctx.state.input("device_ip"), "--firmware", str(wrapped),
                "--email", ctx.email(), "--region", ctx.ewelink_region(), "--expected-current-version", version,
                "--device-id", device_id,
                "--i-understand-stock-has-no-automatic-rollback", "--readout-model", name, unbuffered=True),
                interactive=True, env=ctx.helper_env())
        safety_locks.say_lock_back(ROOT, "RECOVERY_LOCK")
        if code != 0 and output.tool_said(ota_push.NOT_SENT):
            # Refused before the command went out - the device reporting another
            # version than when it was looked at, say: no reader is coming, so
            # none is waited for, nor its network joined, as the Beken readout
            # stops (readout_beken).
            said = [line.removeprefix("ERROR: ") for line in output.tool_problems()
                    if ota_push.NOT_SENT not in line]
            raise NothingWritten(f"the readout firmware was not sent: {'; '.join(said) or 'eWeLink did not take it'}"
                                 f". {ota_push.NOT_SENT}")
        if code == 0 or not output.tool_said(f"error {ota_push.BUSY}"):
            break
        # Turned down as it was asked: it fetches nothing, so no reader is
        # waited for. As the Beken readout: switched off and on, sent again.
        if prompts.UNATTENDED:
            raise Abort(arrival.BUSY)
        arrival.power_cycle(ctx, "The firmware was turned down", arrival.BUSY_LINES, "send it again")
        if not arrival.online_in_ewelink(ctx, device_id):
            raise Abort(arrival.BUSY)
    if code != 0 and output.tool_said(serve_tasmota_ota.NEVER_ASKED):
        # It asked for none of it - eWeLink's command turned down, or the
        # device never reached this computer: no reader is coming, as the
        # Beken readout stops (firewall.never_fetched).
        said = [line.removeprefix("ERROR: ") for line in output.tool_problems() if line.startswith("ERROR: ")]
        if said:
            raise StoppedPartWay(readout_device.STOPPED_PART_WAY.format(served=0, size=wrapped.stat().st_size,
                                                                 why="; ".join(said)))
        prompts.section("The firmware was not delivered", firewall.firewall_hint(ctx))
        raise StoppedPartWay(readout_device.FETCHED_NONE.format(size=wrapped.stat().st_size))
    ctx.state.set_input(readout_device.STATE_KEY, "sent")
    return read_through(ctx, find_bridge(ctx, sent=code == 0))


def read_through(ctx: Context, host: str) -> tuple[bytes, bytes, bytes | None, dict]:
    """The whole flash, efuses and what the bridge at `host` says of the chip."""
    moved = output.MovedShare("read")
    flash, efuse, report = read_tried(ctx, host, lambda at: dump_stock_flash.read_dump(at, moved), advice=ADVICE)
    for line in dump_stock_flash.summary(report):
        output.log_only(f"    {line}")
    return flash, efuse, dump_stock_flash.read_info(host), report
