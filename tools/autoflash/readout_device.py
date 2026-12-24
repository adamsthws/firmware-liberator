"""What every chip family's readout does on the device alike (readout_espressif,
readout_esp8266, readout_beken): the go-ahead asked, the memory read through
the reader, the backup kept, the wait for Sonoff's firmware to answer again,
and what a read gives (Read). Each family passes in what differs - the words
of its warning, its advice where a read fails - never a copy of the loop.

It knows nothing of the readout around it (readout.py), which imports it,
as each family's reader does: none of them imports readout.py.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, TypeVar, TYPE_CHECKING

from tools.autoflash import errors, hostsys, names, openbeken, output, prompts, records, runs, setup_network
from tools.autoflash.errors import Abort, NothingWritten
from tools.autoflash.routes.espressif import installer
from tools.beken import backup
from tools.checks.waits import wait_until
from tools.ewelink import discover_ewelink

if TYPE_CHECKING:
    from tools.autoflash.context import Context

T = TypeVar("T")

# What the run's record keeps, so a readout is never offered back as a conversion to finish:
# how far it got - "started", "sent" once an Espressif device has its reader, "read" once
# the device is back on Sonoff's firmware - and REPLACED while a Beken device's reader
# stands in place of Sonoff's firmware; LEFT where a readout stopped part way left that
# reader on the device, until this one has its go-ahead (readout.run_off_the_reader).
STATE_KEY = "readout"
REPLACED = "replaced"
LEFT = "left"
# The values of STATE_KEY from which a device may be left on this tool's firmware:
# an Espressif device's reader sent, a Beken device's in place of Sonoff's.
WROTE = ("sent", LEFT, REPLACED)
# Said by every family's readout when eWeLink has not shown the device online
# again in the time waited.
NOT_ONLINE_YET = "If the eWeLink app doesn't show it yet, switch it off and on once more."
# Every family's readout stopped as the reader was sent: the device fetched
# `served` of its `size` bytes and stopped, or was turned down (`why`) - or
# fetched none, never reaching this computer.
STOPPED_PART_WAY = ("the delivery stopped part way: the device fetched {served:,} of {size:,} bytes ({why}). It "
                    "keeps its Sonoff firmware: switch it off and on, wait until it shows online in the eWeLink "
                    "app, then run the readout again")
FETCHED_NONE = ("the device fetched 0 of {size:,} bytes: it never reached this computer to ask for them. It keeps "
                "its Sonoff firmware: run the readout again once it can, as said above")
# How many times the memory is read before the readout stops (read_tried).
READ_TRIES = 3
# Where the reader was read through, on the home network or its own: where an
# Espressif device's is restarted from (back_on_sonoff), and how long and how
# often (seconds) Sonoff's firmware is looked for once it is put back.
BRIDGE_HOST = "readout_bridge"
BACK_ON_SONOFF_WAIT, BACK_ON_SONOFF_EVERY = 300.0, 3.0
# The device's backup not kept, said by every family alike: a readout goes on
# without it, as what it sends is the anonymised copy.
NO_BACKUP = "    The device's MAC could not be told, so the flash read is not kept as a backup."


@dataclass
class Read:
    """What a family's reader gives of the device's whole memory, before
    anything is taken out: what readout.whole_manifest makes one manifest of,
    for every family alike. Where a family has nothing for a field, it says
    why beside the field it fills."""
    flash: bytes
    host: str                    # where the reader answered
    info: dict[str, str]         # what the reader said of itself and the chip, naming nothing: info.txt
    firmware: dict[str, Any]     # what every genuine readout of this model and version shares
    matches_device: bool | None  # the read checked against the device's own hash; None: not checkable
    layout: str | None = None    # the layout's key, where this tool names one
    table_sha256: str | None = None   # the partition table's sector's hash, where it is in the flash
    facts: list[str] = field(default_factory=list)   # what the flash and eFuses say of the chip
    identity_check: dict[str, Any] | None = None     # its outcomes alone, where a family has the check
    files: dict[str, bytes] = field(default_factory=dict)   # the family's own besides (efuse.bin, report.json)
    backup: Path | None = None   # where the device's backup is kept, None where it is not


def describe(device: dict[str, Any]) -> str:
    name = str(device.get("name") or "").strip() or str(device.get("deviceid") or "a device")
    return f"'{name}' ({device.get('productModel') or 'unknown model'})"


def record_mac(device: dict[str, Any]) -> str | None:
    """The hardware address eWeLink's record of `device` gives it, if any."""
    mac = hostsys.normalise_mac(str((device.get("params") or {}).get("staMac") or ""))
    return mac if records.MAC_RE.match(mac) else None


def answering_ids(report: dict[str, Any]) -> dict[str, str]:
    """{device id: address} of each answer in an eWeLink discovery report."""
    found: dict[str, str] = {}
    for packet in report.get("packets", []):
        for record in packet.get("records", []):
            if record.get("type") == "TXT":
                for value in record.get("value") or []:
                    if str(value).startswith("id="):
                        found.setdefault(str(value)[3:], str(packet["source"]))
    return found


def own_mac(host: str) -> str | None:
    """The MAC that a Beken device left on a readout's reader has in its own
    factory record, read through the reader. It tells the device where this
    computer's neighbour table cannot: behind a router, which gives none, or
    a Wi-Fi extender, which may give its own. None where no such reader
    answers at `host`, or that record could not be read."""
    if not openbeken.is_readout(host):
        return None
    try:
        return hostsys.normalise_mac(backup.mac_from(lambda start, size: openbeken.read_flash(host, start, size)))
    except (ValueError, *openbeken.NO_ANSWER) as exc:
        output.log_only(f"    The device's own MAC could not be read: {type(exc).__name__}: {exc}")
        return None


def same_device(device: dict[str, Any], mac: str | None) -> bool | None:
    """Whether the account's `device` is the one whose MAC is `mac`: by the MAC
    eWeLink's record gives it, else by this computer's record of `mac`, which
    names its eWeLink id. None where neither says."""
    listed = record_mac(device)
    if not mac or listed:
        return listed == mac if mac else None
    known = str(records.read_device(mac).get("ewelink_id") or "")
    return known == str(device.get("deviceid") or "") if known else None


# What the owner of a device on the reader that is not known to be the
# account's can do.
LEFT_ALONE = ("Nothing was put on it. Run the readout again with the eWeLink account that device is in, on the "
              "computer that its first readout ran on")


def device_at(address: str, devices: list[dict[str, Any]]) -> dict[str, Any]:
    """The account's device at `address` (--device-ip): the one whose MAC
    answers there, or is the one a device on a readout's reader there holds
    (own_mac, same_device); else the one answering eWeLink's discovery there;
    else the one device the account holds, unless it is known to be another."""
    mac = hostsys.mac_of(address)
    at = hostsys.normalise_mac(mac) if mac else None
    match = [device for device in devices if same_device(device, at)]
    own = None if match else own_mac(address)
    if own:
        at = own
        match = [device for device in devices if same_device(device, at)]
    if not match:
        try:
            here = answering_ids(discover_ewelink.discover(6.0, None, address))
        except OSError:
            here = {}
        match = [device for device in devices if str(device.get("deviceid")) in here]
    if not match and len(devices) == 1 and same_device(devices[0], at) is None:
        match = list(devices)  # one device in the account, and nothing says it is not the one at this address
    if not match:
        raise Abort(f"could not tell which device in the eWeLink account is at {address}: "
                    "its hardware address is none the account gives, and it answered no discovery"
                    + (f". It is on the readout firmware, left by a readout stopped part way. {LEFT_ALONE}"
                       if own else ""))
    return match[0]


def beside_sonoff(known: bool) -> list[str]:
    """The warning before a reader goes in beside Sonoff's firmware: an
    Espressif device's, and an ESP8266's. No word against a power cut, as a
    Beken device's has: the reader goes in the spare firmware slot, and
    Sonoff's firmware is still there whenever it is switched off and on.
    `known`: a kind the tool converts, which the reader has run on before."""
    return [
        "Only reads the device; its Sonoff firmware, settings and pairing stay.",
        "A small reader goes in its spare firmware slot, replacing what is there.",
        "At the end you switch it off and on, and it starts its Sonoff firmware.",
        *([] if known else [
            "New to this tool: if the reader cannot start, it may need a serial cable.",
            "Only go ahead with a device you can afford to lose."]),
    ]


def agreed(lines: list[str], *, skippable: bool) -> None:
    """The person's go-ahead before a reader is sent, `lines` the family's
    warning. NothingWritten where one of several (`skippable`) is skipped."""
    output.transient_begin()
    prompts.warning_box("Before going on", lines)
    if not prompts.require_word(prompts.CONSENT_WORD, skip=skippable):
        raise NothingWritten("skipped as asked, nothing was sent to it")
    output.transient_end()


def read_tried(ctx: Context, host: str, read: Callable[[str], T], *, advice: str, tries: int = READ_TRIES,
               waiting: str = "Reading the device's memory - about a minute...",
               failed: str = "the device's memory could not be read",
               failure: str | None = None) -> T:
    """read(host), the device's memory read through the reader there, tried
    `tries` times, `waiting` shown meanwhile. Abort where none comes through: `failed`, why, and the
    family's `advice` - what gets the device back on its Sonoff firmware,
    which differs by how the reader went in - its class `failure` where given."""
    ctx.state.set_input(BRIDGE_HOST, host)   # where it is restarted from, once read
    problem, last = "", None
    # Its start an event, which the fault suites time a fault in the read
    # from, and in the run's log, which a wait on screen is not.
    output.event("phase", phase="read")
    output.log_only("Reading the device's memory...")
    with output.working(waiting):
        for _ in range(tries):
            try:
                got = read(host)
            except OSError as exc:
                output.log_only(f"    The read: {type(exc).__name__}: {exc}")
                problem, last = errors.plainly(exc, "the device", errors.CHECK_DEVICE), exc
                if tries > 1:
                    output.say(f"    The read did not come through: {problem}")
                continue
            output.event("phase", phase="read-done")
            return got
    raise Abort(f"{failed}: {problem}. {advice}", failure=failure) from last


def kept(directory: Path | None, fresh: bool) -> Path | None:
    """What a family's backup came to, said alike: kept now, where; kept
    from before, nothing to say; or not kept (NO_BACKUP), the readout going
    on without it. Where it is."""
    if directory is None:
        output.tell(NO_BACKUP)
    elif fresh:
        output.say(f"    Kept on this computer too, in {runs.display_path(directory)}: private, as it holds")
        output.say("    your Wi-Fi password. Going back to Sonoff's firmware later can use it.")
    return directory


def find_bridge(ctx: Context, *, sent: bool, starts_within: float = 120.0) -> str:
    """Where the bridge answers: on the home network, looked for there for
    `starts_within` seconds, or on its own once this computer has joined it.
    Abort if the device went back to Sonoff instead."""
    output.say("Waiting for it to start...")
    address = installer.bridge_on_home_network(ctx, timeout=starts_within)
    if address:
        return address
    if installer.bridge_answers(setup_network.SETUP_HOST):
        return setup_network.SETUP_HOST
    if installer.back_on_sonoff(ctx):
        raise Abort("the device is still on its Sonoff firmware, so nothing was read: "
                    + ("it took the reader but did not start it. " if sent else
                       "the reader was not delivered. ")
                    + "It works as before")
    network = prompts.find_ssid(names.bridge_networks(ctx)) or names.our_setup_network(ctx)
    installer.ask_to_join_bridge(network, what="reader")
    def gone_back() -> bool:
        return installer.back_on_sonoff(ctx)

    found = installer.wait_for_bridge(ctx, network.split()[0], gone_back=gone_back)
    if found is None:
        # On its network, as a conversion's installer: given the Wi-Fi there,
        # it joins it, and the read goes over that.
        found = installer.give_installer_wifi(ctx, network.split()[0], gone_back=gone_back) or setup_network.SETUP_HOST
    if found == installer.BACK_ON_SONOFF:
        raise Abort("the device went back to its Sonoff firmware before it could be read. It works as before")
    return found


def came_back(answered: bool, said: str, not_yet: str = NOT_ONLINE_YET) -> bool:
    """The end of every family's wait for Sonoff's firmware, said alike:
    `said` where it answered, else `not_yet`. Whether it answered."""
    output.progress_clear()
    if answered:
        output.event("phase", phase="back-done")
        output.say(said)
    else:
        output.tell(f"    {not_yet}")
    return answered


def back_on_sonoff(ctx: Context) -> bool:
    """The device back on its Sonoff firmware: restarted by the bridge (4.4.6),
    else switched off and on by the person, and waited for. Whether Sonoff's
    firmware answered: an Espressif device's, and an ESP8266's."""
    host = ctx.state.input(BRIDGE_HOST)
    # On its own network, the person has their usual Wi-Fi to join again anyway.
    if host and host != setup_network.SETUP_HOST and installer.restart_into_sonoff(ctx, host):
        ctx.state.set_input(STATE_KEY, "read")
        return came_back(True, "    It is back on its Sonoff firmware.")
    output.transient_begin()
    output.event("phase", phase="back")
    with output.asking_to_switch_now(key=True):
        prompts.section("Read. Now put it back on its Sonoff firmware", [
            "Switch it off for five seconds, then on (a wall switch at its breaker).",
            "If this computer joined the device's network, rejoin your usual Wi-Fi.",
        ])
    prompts.wait_for_key(f"{prompts.PRESS_ANY_KEY} once it is switched back on")
    output.transient_end()

    def back(waited: float) -> bool | None:
        if installer.back_on_sonoff(ctx):
            return True
        output.progress(f"waiting for its Sonoff firmware... {waited:.0f}s")
        return None
    with output.working("Waiting for its Sonoff firmware to answer..."):
        answered = wait_until(back, BACK_ON_SONOFF_WAIT, BACK_ON_SONOFF_EVERY) is not None
    if answered:
        ctx.state.set_input(STATE_KEY, "read")
    return came_back(answered, "    It is back on its Sonoff firmware.")
