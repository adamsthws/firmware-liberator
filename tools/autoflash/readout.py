"""A readout: a copy of a device's whole memory, to help add a device this tool
does not convert yet, sent with its owner's consent to firmwareliberator.com.

Nothing is converted. A readout comes in two stages. The first is only ever
read: what the device and eWeLink say it is, and the firmware eWeLink offers
it, fetched as Sonoff's own updater would fetch it; nothing is sent to the
device. A device the tool has not seen, or one on another firmware now,
gets that alone. The second reads its whole memory, and only on a listed kind
whose status says it is proven not to leave the device unable to start (kinds.Status.reads_out), under the firmware
name that kind's own firmware has, or, where it has none, on the model that
firmware calls itself (listed_as): an Espressif device through the bridge,
which leaves Sonoff's firmware where it is (readout_espressif.py); an ESP8266
device through this tool's installer, beside Sonoff's firmware in the same
way (readout_esp8266.py); a Beken device through a readout OpenBeken, which
puts Sonoff's firmware back (readout_beken.py). Each family's reader is one
Reader, chosen by the family of the device's kind (READERS), and read in
full the same way for every family (read_in_full): read, put back on its
Sonoff firmware, then anonymised and searched for anything left
(tools/autoflash/anonymise.py) before anything is sent.

This is what both share: the device found in the eWeLink account and on the
network, what it reports, and the readout packed, offered and sent - for one
device, or for every device in the account the tool does not convert, each
read and sent on its own (run_all), so the website can turn down one it has
enough readouts of.
"""

from __future__ import annotations

import copy
import hashlib
import io
import json
import lzma
import os
import re
import secrets
import tarfile
import threading
import time
import urllib.error
from dataclasses import dataclass
import urllib.request
from pathlib import Path
from typing import Any, Callable, Iterable, Protocol, TYPE_CHECKING

from tools.autoflash import __version__, account, anonymise, detect, hostsys, kinds, openbeken, output, records, prompts
from tools.autoflash import errors, failures, firewall, proof_of_work, readout_beken, readout_esp8266, readout_espressif, runs
from tools.autoflash import report
# What every family's reader shares, named here too, as the rest of the tool
# and its tests know them.
from tools.autoflash.readout_device import (  # noqa: F401
    FETCHED_NONE, LEFT, NOT_ONLINE_YET, REPLACED, STATE_KEY, STOPPED_PART_WAY, WROTE, Read, answering_ids, describe,
    device_at, own_mac, record_mac)
from tools.autoflash import report_upload, signup
from tools.autoflash.errors import Abort, Finished, NothingWritten
from tools.autoflash.routes import arrival
# How a device's readout ended (Became.outcome): its report's result, sent as
# each readout ends (report_upload.send_readout), and on the screen's at the end.
from tools.autoflash.report_data import (
    ACCEPTED, CANCELLED, CRASHED, FAILED, KEPT, NOT_NEEDED as UNNEEDED, NOT_READ, SKIPPED,
    WEBSITE_FULL, device_hash, question_word)
from tools.ewelink import discover_ewelink, firmware_name, offered_firmware

if TYPE_CHECKING:
    from tools.autoflash.context import Context

# Where readouts go: a Worker of their own, apart from the website's, with a
# private store behind it: the project's API (website/api/index.js). Its
# questions, /wanted and /notify, and first stages sent as links, /offers,
# are beside it (light_post).
UPLOAD_URL = "https://api.firmwareliberator.com/v1/readout"
OFFERS = "/offers"
# The most offers one request to /offers carries, and its most bytes (the
# API's OFFERS_PER_REQUEST and OFFERS_MAX_BYTES); and the cloud they come
# from, the only one the tool knows.
OFFERS_PER_REQUEST = 50
OFFERS_MAX_BYTES = 32 * 1024
CLOUD = "ewelink"
# The work each readout carries, as the Worker asks it (its PROOF_BITS); and
# the lighter work of /wanted and /notify (LIGHT_PROOF_BITS).
PROOF_BITS = 24
LIGHT_PROOF_BITS = 20
FORMAT = 1
# How long send() waits, each time the website says too many at once (it
# takes two a minute from one address), before sending again: short tries, so
# it goes as soon as the limit lets it, for up to a minute and a half.
RATE_WAITS = (15.0,) * 6
# What becomes of a device whose readout would add nothing, or that comes
# once the website has taken all it can today.
NOT_NEEDED = "not needed: the website has what it needs of this device already."
FULL_TODAY = "not read out: the website has taken all the readouts it can today. Try again tomorrow."
# The website's store of readouts is full, until its maintainer makes room.
STORE_FULL = "not read out: the website cannot take more readouts for now. Try again in a few weeks."
LIMIT_TODAY = "not read out: the website takes 20 readouts a day from one place. Try again tomorrow."
# What send() gives for a readout the website has enough of already.
ENOUGH = "none needed: enough readouts of this device are in already"

# The stage lines a readout may show on screen, in order, as a conversion shows
# its route's steps - not the readout's two stages above, which are what it
# reads. The first is the account's, once; the rest are each device's,
# numbered again for each device of several (run_all), and only those it has:
# one read only in the first stage has nothing to read or restore, so those
# are never shown (skip). A readout a run turns into (from_run) has done the
# first as that run's stage 2, and numbers on from there.
STAGES = (
    ("account", "Querying eWeLink for devices"),
    ("locate", "Locating the device on your network"),
    ("probe", "Probing the device"),
    ("fetch", "Fetching the eWeLink firmware"),
    ("read", "Reading the device's memory"),
    ("restore", "Restoring Sonoff's firmware"),
    ("save", "Saving the readout"),
)
# The number this readout's first stage, "account", takes (lay_out_stages).
_first_stage = 1
# The numbers the device's stages have taken so far, by key, each the next.
_numbered: dict[str, int] = {}
# The key of the stage under way, for where a readout stopped (Became.step):
# None before the first, and once a device's readout ends.
_under_way: str | None = None

# The question asked where the device is not found (report_data.questions).
NOT_FOUND = "The device was not found on this network. Its address"


def lay_out_stages(first: int = 1) -> None:
    """Number the readout's stages from `first` - 2 in a run's readout, whose
    stage 2 found the account's devices (from_run) - its names' column as
    wide as the longest, or the run's, where that is wider."""
    global _first_stage, _under_way
    _first_stage, _under_way = first, None
    _numbered.clear()
    output.set_stage_width(max(output.stage_width(), *(len(name) for _, name in STAGES)),
                           max(output.most_stages(), first + len(STAGES) - 1))


def begin(key: str) -> None:
    """The readout's stage `key` under way, the one before it ended first."""
    global _under_way
    output.stage_end("complete")
    _under_way = key
    number = _first_stage if key == "account" else _numbered.setdefault(key, _first_stage + 1 + len(_numbered))
    output.stage_begin(number, dict(STAGES)[key])


def skip(key: str) -> None:
    """The readout's stage `key` passed over: nothing for it to do, so no line
    for it on the screen, and no number - the log says it was passed over."""
    output.log_only(f"--- {dict(STAGES)[key]}: not needed")


def stopped_by_ctrl_c(ctx: Context) -> str:
    """What a readout stopped by Ctrl-C ends by saying. An Espressif device's
    reader sits beside Sonoff's firmware, which switching the device off and on
    starts again; a Beken device's stands in its place, and only the readout
    run again (readout_beken.read_out) - or a conversion (readout_beken.put_back)
    - puts Sonoff's firmware back."""
    if ctx.state.input(STATE_KEY) in (LEFT, REPLACED):
        return "Stopped with Ctrl-C. Run the readout again: it puts Sonoff's firmware back."
    if ctx.state.input(STATE_KEY) == "read":
        return ("Stopped with Ctrl-C. Sonoff's firmware was put back on the device: if the eWeLink app doesn't show "
                "it online in a few minutes, switch it off and on.")
    return "Stopped with Ctrl-C. If it was being read, switch it off and on to go back to Sonoff."


class Unsent(Abort):
    """A readout made but not sent: `why`, in words someone can act on
    (website_problem), and the file it is kept in to send later."""

    def __init__(self, why: str, path: Path) -> None:
        # Named as the run's log is under the report: from the checkout.
        super().__init__(f"the readout could not be sent: {why}. It is kept in {runs.display_path(path)}: send "
                         "it later with this tool's readout --send")
        self.why, self.path = why, path


def website_problem(exc: BaseException) -> str:
    """Why the website could not be reached, said so someone can act on it
    (errors.plainly); the error itself goes to the log."""
    output.log_only(f"    The website could not be reached: {type(exc).__name__}: {exc}")
    return errors.plainly(exc, "the website")


def tell_failed(ctx: Context, exc: BaseException) -> None:
    """A readout that failed, as it ends: why, then - where any device was
    read out - the readout's report and the way to open an issue (end). Where
    one left unsent is kept, to send later, is the log's to say (docs/readouts.md)."""
    if isinstance(exc, Unsent):
        output.tell(f"The readout could not be sent: {exc.why}.")
        output.log_only(f"It is kept, to send later with this tool's readout --send: {exc.path}")
    else:
        output.tell(f"FAILED: {exc}")
    if readouts(ctx):
        end(ctx, "", failed=True)


class WebsiteFull(NothingWritten):
    """The website has taken all the readouts it can, today or until its store
    has room: a readout of every device ends there, the rest not read. `said`:
    what the run is still to say of the device it came at (run_off_the_reader)."""
    said = ""


@dataclass(frozen=True)
class Wanted:
    """The website's answer to /wanted: whether a readout would add anything,
    why not ("enough", "held", "full" for the day or "store-full"), which
    offered files it holds, and how a first stage sends them: "files", or
    "links" (each file's link and SHA-256 alone, to /offers), as the website
    is set to take them."""
    wanted: bool
    why: str = ""
    held: frozenset[str] = frozenset()
    send: str = "files"


@dataclass(frozen=True)
class Batch:
    """A readout of one device among several in one run (run_all). `over`:
    the readouts ended before it, as (how it is reported, why), and only a
    reader left on it is still to be put back (put_back_alone)."""
    over: tuple[str, str] | None = None


# What a device not read for its Sonoff version alone (kinds.Kind.too_old)
# needs, said as the run ends (Became.too_old): updated, where eWeLink offers
# it a version the tool reads; first off this tool's installer, where a
# readout stopped part way left it there, as the eWeLink app cannot reach it.
TOO_OLD = "Its memory was not read: Sonoff's firmware {version} is too old for this tool"
UPDATE_FIRST = TOO_OLD + ". Update it in the eWeLink app, then run the readout again."
OFF_THE_INSTALLER_FIRST = (TOO_OLD + ". It is on this tool's installer now: switch it off and on to start its Sonoff "
                           "firmware, update it in the eWeLink app, then run the readout again.")
NO_UPDATE = TOO_OLD + ", and eWeLink offers it no newer one the tool can read, so this tool cannot read this device."
# What a device not back on its Sonoff firmware still needs, said as the run ends.
SWITCH_OFF_AND_ON = "Switch the device off and on once more: it then starts its Sonoff firmware again."
# ... and a Beken device whose reader still stands in for Sonoff's firmware
# (REPLACED), which switched off and on starts the reader again.
RUN_AGAIN = "Run the readout again: it puts Sonoff's firmware back on the device."
# ... and one left on it whose readout the person did not go ahead with.
STILL_ON_READER = ("The device is still on the readout firmware, in place of Sonoff's. Run the readout again, and go "
                   "ahead when it asks: it puts Sonoff's firmware back.")


def still_to_do(ctx: Context, back: bool) -> str:
    """What a device read out still needs, said as the run ends: nothing
    where its Sonoff firmware answered again."""
    if back:
        return ""
    return RUN_AGAIN if ctx.state.input(STATE_KEY) == REPLACED else SWITCH_OFF_AND_ON

@dataclass
class Became:
    """One device's readout: filled in as it goes (run), and how it ended,
    for its report (report_data.readout_payload) and the screen's at the end.
    `name` and `detail` are for the screen alone - the device's name in the
    account, and the reference it was sent under - never for a report."""
    name: str
    product: str = ""
    model: str = ""
    version: str = ""
    whole: bool | None = None   # its whole memory read; False: what it and eWeLink say alone
    outcome: str = NOT_READ
    detail: str = ""            # the firmware it runs now, the reference, or why it was kept
    back: bool = True           # its Sonoff firmware answered again
    mac: str | None = None      # for its report's device hash, as a conversion's sends
    error: str | None = None    # how a failed one failed (failures.classify)
    step: str | None = None     # the stage (STAGES) one stopped, failed or crashed in
    question: str | None = None   # the question one was stopped at (report_data.QUESTION_WORDS)
    stock_check: str | None = None   # what the check of Sonoff's firmware found (arrival.still_on_sonoff)
    identity_check: dict[str, Any] | None = None   # its outcomes alone (tools/espressif/identity_check.py)
    put_back: dict[str, Any] | None = None   # one left on the reader: how it was put back (readout_beken.PUT_BACK)
    report_id: str | None = None   # its report's, once kept to send (report_upload.send_readout)
    too_old: str = ""           # what to say of one not read for its Sonoff version alone (too_old_says)
    size_map: int | None = None   # one turned down for its flash's layout: the map found (kinds.FLASH_SIZE_MAP)
    settings_kept: str | None = None   # one turned down for what its firmware keeps them in (kinds.SETTINGS_KEPT)
    update_offered: str | None = None   # ... and whether eWeLink offers it a newer one (kinds.UPDATES_OFFERED)

    @classmethod
    def of(cls, device: dict[str, Any], **ended: Any) -> Became:
        """A readout of the account's `device`, as far as its record says."""
        return cls(describe(device), product=str(device.get("productModel") or ""),
                   model=str((device.get("extra") or {}).get("model") or ""), **ended)


# The outcomes of a readout that stopped part way, whose report says where (Became.step).
STOPPED = (CANCELLED, FAILED, CRASHED)
# Each outcome as the report on the screen says it (report_fields), in this order.
SAID = {ACCEPTED: "Accepted", UNNEEDED: "Not needed", KEPT: "Not sent", WEBSITE_FULL: "Website full",
        SKIPPED: "Skipped", NOT_READ: "Not read out", CANCELLED: "Stopped",
        FAILED: "Failed", CRASHED: "Crashed"}
# The report's right-hand column (report.report_screen).
REPORT_RIGHT = ("Devices", "Accepted", "Not needed", "Not sent")


def named(item: Became) -> str:
    """A device as the report on the screen names it: its model and firmware
    version alone, kept together on a row (no-break spaces)."""
    return "\u00a0".join(part for part in (item.product or item.model or "unknown", item.version) if part)


def report_fields(done: list[Became]) -> list[tuple[str, str]]:
    """The readout's report for the screen, as (label, value): the tool and
    this computer, and how many devices were read out, how many the website
    accepted, how many it did not need, and how many were kept unsent, where
    any were. How it ended is the line above it (end), and each device's
    under it (report_devices)."""
    fields = [
        (report.VERSION, __version__),
        ("OS", report.computer_description()),
        ("Python", report.python_description()),
        ("Devices", str(len(done))),
        ("Accepted", str(sum(item.outcome == ACCEPTED for item in done))),
        ("Not needed", str(sum(item.outcome == UNNEEDED for item in done))),
    ]
    kept = sum(item.outcome == KEPT for item in done)
    if kept:
        fields.append(("Not sent", str(kept)))
    return [(label, report.answer(value)) for label, value in fields]


def report_devices(done: list[Became]) -> list[tuple[str, str]]:
    """The devices under the report, as (label, value), as short as can be:
    each by its model and firmware version, under how it ended, each model and
    version once however many were read out. What else became of each is in
    the log."""
    listed = []
    for outcome, label in SAID.items():
        these = dict.fromkeys(named(item) for item in done if item.outcome == outcome)
        if these:
            listed.append((label, ", ".join(these)))
    return listed


def end(ctx: Context, said: str, failed: bool = False) -> None:
    """The end of a readout, as a conversion's: what the person is still to do
    (`said`), then the report - one for every device read out in the sitting -
    and the links to support the project; or for one that `failed`, the way to
    open an issue in their place (report.ask_for_an_issue)."""
    done = readouts(ctx)
    # Made before anything of it is said, a wait shown while it is, as a
    # conversion's report is (report.invite_report).
    # A second Ctrl-C there cuts nothing that matters: made again after it.
    made = report.generating(lambda: (report_fields(done), report_devices(done)))
    fields, devices = made or (report_fields(done), report_devices(done))
    output.tell("")
    # How it ended, above the report, as a conversion's says: one that failed
    # has its FAILED line above already, even with a device read before it.
    if not failed and any(item.outcome in (ACCEPTED, KEPT) for item in done):
        output.show("Readout complete!", output.GREEN)
    elif not failed:
        output.show("Nothing was read out.")
    if said:
        for line in said.splitlines():
            output.tell(line)
    output.tell("")
    for line in report.report_screen(fields, right=REPORT_RIGHT, below=devices, balance=False):
        output.tell(line)
    if failed:
        # The report's id of the device that failed, as a conversion's that did.
        report_id = next((item.report_id for item in done if item.outcome in (FAILED, CRASHED)), None)
        copy = report.report_screen(fields, report.CLIPBOARD_COLUMNS, right=REPORT_RIGHT, balance=False,
                                    below=[*devices, *([(report.REPORT_ID, report_id)] if report_id else [])])
        report.ask_for_an_issue(report.clipboard_text(copy), report_id)
    else:
        report.hold_out_hat()


def readouts(ctx: Context) -> list[Became]:
    """This sitting's readouts so far, one for each device, in the order read."""
    if getattr(ctx, "readouts", None) is None:
        ctx.readouts = []
    return ctx.readouts


def became_of(ctx: Context, device: dict[str, Any]) -> Became:
    """`device`'s readout in this sitting's: the last, or a new one where run()
    made none (it never began)."""
    done = readouts(ctx)
    if not done or done[-1].name != describe(device):
        done.append(Became.of(device))
    return done[-1]


def became(ctx: Context) -> Became:
    """The readout under way (run), or one of its own for offer() called alone."""
    return getattr(ctx, "readout", None) or Became("")


def upload_url() -> str | None:
    """Where to send it: AUTOFLASH_READOUT_URL when set (a test's own server),
    else the website - but never from an unattended run, nor the website from
    an emulator (hostsys.site_url), which would send a test's flash as a
    device's."""
    given = os.environ.get("AUTOFLASH_READOUT_URL")
    if not given and prompts.UNATTENDED:
        return None
    return hostsys.site_url(given, UPLOAD_URL)


def unknown_devices(devices: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The account's devices of a kind this tool does not convert yet."""
    return [device for device in devices if account.account_device(device) is None]


class Reader(Protocol):
    """A chip family's whole readout (readout_espressif, readout_esp8266,
    readout_beken), each the same calls, so a readout treats the families
    alike (read_in_full). Where they differ, each says why beside it."""

    # Whether its reader stands in place of Sonoff's firmware until that is put
    # back, as a Beken device's does: a whole readout then downloads every file
    # eWeLink offers, held by the website or not, to put it back from, and one
    # left on a device is put back however its next readout ends
    # (run_off_the_reader). Such a reader has saved_stock and put_back too
    # (readout_beken). The others' sit beside Sonoff's firmware, which starts
    # again as the device is switched off and on.
    STANDS_IN: bool

    def learned_of(self, kind: kinds.Kind) -> firmware_name.Learned | None:
        """The firmware name a listed kind's own firmware has, where eWeLink's
        file did not say it; None to go by eWeLink's alone."""

    def reads(self, learned: firmware_name.Learned, updates: list[offered_firmware.Offered], kind: kinds.Kind) -> Any:
        """What reading the device, a `kind`, needs - the bridge's chip, the
        Sonoff firmware to put back, its flash's layout - or None where it
        cannot be read here."""

    def cannot(self, learned: firmware_name.Learned) -> str:
        """Why it cannot, where reads gave None."""

    def answers(self, host: str) -> bool:
        """Whether the reader a readout stopped part way left answers at `host`."""

    def read(self, ctx: Context, found: Any, name: str, version: str, device: dict[str, Any], *,
             known: bool = False, skippable: bool = False) -> Read:
        """The device's whole memory read, as it was, and kept as its backup
        where it can be (readout_device.kept)."""

    def restore(self, ctx: Context, found: Any, got: Read, device: dict[str, Any]) -> bool:
        """The device put back on its Sonoff firmware: whether it answered again."""

    def anonymise(self, ctx: Context, got: Read, taken: anonymise.Taken) -> tuple[dict[str, bytes], int]:
        """The flash read (flash.bin), and any file of the family's own it
        changes, with what is the device's and its owner's taken out, each
        value noted in `taken`; and how many places were changed."""


# Each chip family's reader, by the family a kinds.Kind names.
READERS: dict[str, Reader] = {"espressif": readout_espressif, "esp8266": readout_esp8266, "beken": readout_beken}


def listed_as(product: str, stock_model: str) -> kinds.Kind | None:
    """The kind listed, ready or not, for a device eWeLink knows as `product`,
    its firmware as `stock_model`. None too for one a kind's product model
    names on a firmware that is not the kind's (Kind.on_its_firmware): the
    tool has not seen it, and it gets the first stage alone."""
    kind = kinds.for_account(product, stock_model, among=kinds.EVERY)
    return kind if kind is not None and kind.on_its_firmware(stock_model) else None


def kind_of(device: dict[str, Any]) -> kinds.Kind | None:
    """The kind listed for the account's record of `device` (listed_as)."""
    return listed_as(str(device.get("productModel") or ""), str((device.get("extra") or {}).get("model") or ""))


# How long a device is looked for by its hardware address before its address
# is asked for, and how often: one sweep misses a device slow to answer ARP -
# its Wi-Fi asleep, or a busy computer's emulated one (seen: an S61 beside
# another emulator, missed by a sweep's 2.5 s) - as the conversion's own
# search looks again (join.locate_device).
LOOK_FOR = 30.0
LOOK_AGAIN = 5.0


def found_by_mac(mac: str, look_for: float = LOOK_FOR) -> str | None:
    """Where the hardware address `mac` is on this computer's networks, looked
    for again every LOOK_AGAIN seconds until `look_for` is up."""
    networks = sorted(hostsys.lan_networks())
    if not networks:
        return None
    started = time.monotonic()
    while True:
        found = hostsys.find_by_mac(mac, networks)
        if found or time.monotonic() - started >= look_for:
            return found
        time.sleep(LOOK_AGAIN)


def answering_at(device: dict[str, Any]) -> str | None:
    """Where `device` answers eWeLink's discovery with its id, or None."""
    wanted = str(device.get("deviceid") or "")
    output.say("Looking for it on your network...")
    try:
        report = discover_ewelink.discover(6.0, wanted={wanted})
    except OSError:
        report = {"packets": []}
    return answering_ids(report).get(wanted)


def locate(ctx: Context, device: dict[str, Any]) -> str:
    """The device's address on this network: where the hardware address its
    eWeLink record gives answers - or, for a record that gives none, where it
    answers eWeLink's discovery with its id - else typed by the person, and
    checked against that hardware address."""
    mac = record_mac(device)
    if mac:
        output.say("Looking for it on your network by its hardware address...")
        found = found_by_mac(mac)
    else:
        found = answering_at(device)
    if found:
        return found

    def check(address: str) -> list[str]:
        seen = hostsys.mac_of(address)
        # A Wi-Fi extender may answer with its own: one on a readout's reader says itself.
        if mac and seen and hostsys.normalise_mac(seen) != mac and own_mac(address) != mac:
            return [f"{address} is another device: its hardware address is not the one eWeLink has for yours."]
        return []
    output.transient_begin()
    address = prompts.ask_ipv4(
        NOT_FOUND,
        help_lines=["Its address is in your router's device list, or the eWeLink app's device info."],
        check=check)
    output.transient_end()
    return address


def run(ctx: Context, device: dict[str, Any], address: str | None = None, batch: Batch | None = None) -> str:
    """Read out the account's `device` and offer to send it. What the person
    is still to do, for the run to end by saying ("" for nothing): what
    became of it goes in the report at the end (readouts, report_fields).
    Abort before anything was sent to the device, or after, with what to do.
    In a `batch`, it is sent as it is made, unasked.

    Under the readout's stage lines (STAGES): the one under way when it stops
    ends as stopped, with what it showed left under it - or skipped, for one
    device of several passed by. Its report says which stage that was, and
    the question it was stopped at, if any (Became.step, Became.question)."""
    global _under_way
    ctx.readout = this = Became.of(device)
    ctx.readout_device_id = str(device.get("deviceid") or "")   # to read it out again (cli.what_next)
    readouts(ctx).append(this)
    _numbered.clear()   # its stages numbered on from the account's
    # Its own report, sent as it ends however it ends: one a readout.
    report_upload.begin_readout(ctx)
    started, waited = time.monotonic(), output.waited()
    # Each readout's own check of Sonoff's firmware, putting back, flash's layout and settings' form, never one before it.
    ctx.state.set_input(arrival.STOCK_CHECK, None)
    ctx.state.set_input(readout_beken.PUT_BACK, None)
    ctx.state.set_input(kinds.FLASH_SIZE_MAP, None)
    ctx.state.set_input(kinds.SETTINGS_KEPT, None)
    try:
        said = run_off_the_reader(ctx, device, address, batch)
    except NothingWritten as exc:
        if this.outcome == NOT_READ:
            # One of several passed by at its question; one alone not
            # confirmed there, which the person chose.
            this.outcome = SKIPPED if batch is not None else CANCELLED
            this.detail = this.detail or str(exc)
        output.stage_end("skipped" if batch is not None else "stopped")
        if isinstance(exc, WebsiteFull):
            exc.said = "\n".join(filter(None, (exc.said, this.too_old)))
        raise
    except (prompts.QuitRun, KeyboardInterrupt) as exc:
        this.outcome, this.question = CANCELLED, question_word(prompts.stopped_at(exc))
        output.stage_end("stopped")
        raise
    except Abort as exc:
        this.outcome, this.error = FAILED, failures.class_of(exc)
        output.stage_end("stopped")
        if this.too_old:   # the first stage not sent, say: its owner is still to do this
            output.tell(this.too_old)
        raise
    except BaseException:
        this.outcome = CRASHED
        output.stage_end("stopped")
        raise
    finally:
        if this.outcome in STOPPED:
            this.step = _under_way
        _under_way = None
        this.stock_check = ctx.state.input(arrival.STOCK_CHECK)
        this.put_back = ctx.state.input(readout_beken.PUT_BACK)
        this.size_map = ctx.state.input(kinds.FLASH_SIZE_MAP)
        this.settings_kept = ctx.state.input(kinds.SETTINGS_KEPT)
        report_upload.send_readout(ctx, this, time.monotonic() - started - (output.waited() - waited))
    output.stage_end("complete")
    return "\n".join(filter(None, (said, this.too_old)))


def too_old_says(kind: kinds.Kind, asked: account.Asked, on_installer: bool) -> str:
    """What its owner is told of a device not read as Sonoff's version on it
    is too old (kinds.Kind.too_old). `on_installer`: this tool's installer
    answers there, not its Sonoff firmware."""
    if kind.offered_too_old(asked.latest):
        said = NO_UPDATE.format(version=asked.version)
        return f"{said} {SWITCH_OFF_AND_ON}" if on_installer else said
    return (OFF_THE_INSTALLER_FIRST if on_installer else UPDATE_FIRST).format(version=asked.version)


def left_on_reader(device: dict[str, Any], ip: str) -> bool:
    """Whether a readout stopped part way left on `device`, at `ip`, a reader
    that stands in place of Sonoff's firmware (Reader.STANDS_IN). Asked again
    where an OpenBeken answers: the reader is one, and may have missed a look."""
    kind = kind_of(device)
    if kind is None or not READERS[kind.family].STANDS_IN:
        return False
    reader = READERS[kind.family]
    return reader.answers(ip) or (openbeken.is_openbeken(ip) and reader.answers(ip))


def run_off_the_reader(ctx: Context, device: dict[str, Any], address: str | None, batch: Batch | None) -> str:
    """_run, and the one place its every end passes: a device found on a reader
    that stands in place of Sonoff's firmware (LEFT), and not read out after
    all - the website turning it down, eWeLink not answering, no Sonoff
    firmware to read it out with, anything else - has its Sonoff firmware put
    back, and the run says so. Abort where it could not be: its owner is told
    it is still on the reader, and what to do. Only a person who says no at
    its question, or stops the run, leaves it there, and is told that.

    From the go-ahead on, the read itself puts it back, or says how
    (Reader.read, Reader.restore)."""
    global _under_way
    stopped: Exception | None = None
    said = ""
    try:
        said = _run(ctx, device, address, batch)
    except errors.Locked:
        raise   # asked for, and the readout done again
    except Exception as exc:   # noqa: BLE001 - raised again below, once the device is put back
        stopped = exc
    except prompts.QuitRun:
        if batch is None and ctx.state.input(STATE_KEY) == LEFT:
            output.tell(STILL_ON_READER)   # one of several: run_all says it
        raise
    if ctx.state.input(STATE_KEY) != LEFT or type(stopped) is NothingWritten:   # the latter: passed by as asked
        if stopped is not None:
            if ctx.state.input(STATE_KEY) == REPLACED and not isinstance(stopped, Abort):
                output.tell(RUN_AGAIN)   # an error the read has no words for
            raise stopped
        return said
    if stopped is not None:
        # Kept in the log whatever the putting back comes to.
        output.log_only(f"    The readout stopped: {type(stopped).__name__}: {stopped}")
    stage = _under_way
    output.stage_end("complete" if stopped is None or isinstance(stopped, WebsiteFull) else "stopped")
    begin("restore")
    problem, back = None, ""
    try:
        kind = kind_of(device)
        back = READERS[kind.family].put_back(ctx, ctx.state.require("device_ip")[0], kind)
    except (Abort, OSError, ValueError) as exc:
        problem, back = exc, str(exc)
    except BaseException as exc:
        if stopped is not None:
            raise exc from stopped
        raise
    if problem is None and ctx.state.input(STATE_KEY) != REPLACED:   # REPLACED: the reader started again
        ctx.state.set_input(STATE_KEY, "read")
        output.stage_end("complete")   # done, however the readout did
        _under_way = stage   # where a readout that failed did
    elif stopped is None or isinstance(stopped, Abort):
        # Why it stopped, once: eWeLink's failure may be what kept it from being put back too.
        first = f"{str(stopped).rstrip('.')}. " if stopped is not None and str(stopped) not in back else ""
        raise Abort(f"{first}{back[:1].upper() if first else back[:1]}{back[1:]}",
                    failure=failures.class_of(problem) if problem else "not-taken") from (problem or stopped)
    if isinstance(stopped, WebsiteFull):
        stopped.said = f"{describe(device)}: {back}"
    elif isinstance(stopped, Abort):
        raise Abort(f"{str(stopped).rstrip('.')}. {back}", failure=failures.class_of(stopped)) from stopped
    elif stopped is not None:
        output.tell(back)
    if stopped is not None:
        raise stopped
    return "\n".join(line for line in (said, back if batch is None else f"{describe(device)}: {back}") if line)


def _run(ctx: Context, device: dict[str, Any], address: str | None, batch: Batch | None) -> str:
    ctx.state.set_input(STATE_KEY, "started")
    # One the account says can have only the first stage is not looked for on
    # the network at all: that stage is eWeLink's to tell, so it works for a
    # device that answers no discovery (a Matter one, say), and asks nothing of it.
    first_only = not reads_out(device)
    ip = seen = None   # `seen`: where a first-stage device answered, for its MAC alone
    if address:
        skip("locate")
        ip, seen = (None, address) if first_only else (address, None)
    elif not first_only:
        begin("locate")
        ip = locate(ctx, device)
    elif record_mac(device) is None:
        # Its report names the device by its MAC, as a conversion's does, so
        # a readout and a later conversion of it are known as one: where
        # eWeLink's record gives none, looked for on the network - never
        # asked for, as this stage needs no address.
        begin("locate")
        seen = answering_at(device)
    else:
        skip("locate")
    if ip:
        ctx.state.set_input("device_ip", ip)
    looked_at = ip or seen
    begin("probe")
    # One on a reader that stands in place of Sonoff's firmware is known to be
    # this device before anything is put on it, or this computer's record of it
    # is written, which may be what tells (readout_beken.whose).
    on_reader = bool(ip) and left_on_reader(device, ip)
    own = readout_beken.whose(ip, device) if on_reader else None
    mac = own or (hostsys.mac_of(looked_at) if looked_at else None) or (device.get("params") or {}).get("staMac")
    if mac and records.MAC_RE.match(hostsys.normalise_mac(mac)):
        mac = hostsys.normalise_mac(mac)
        ctx.readout.mac = mac
        ctx.state.set_input("device_mac", mac)
        if batch is None:
            # Under the device's own folder, as a conversion's run is: its log, the
            # readout kept unsent, and the backup beside them.
            runs.file_device(ctx, mac, None)
        elif not first_only:
            # A run of several devices stays where it is; one written to is held
            # all the same, so no other run converts it meanwhile.
            runs.hold_device(ctx, mac)
        records.remember_device(mac, ewelink_name=str(device.get("name") or "").strip() or None,
                            ewelink_id=str(device.get("deviceid") or "") or None,
                            model=str(device.get("productModel") or "") or None)
    # Asked of eWeLink by its account id, once what answers at its address is
    # known to be Sonoff's firmware (runs_now). One on another firmware -
    # converted by this tool or by hand - has none of Sonoff's left to read,
    # but eWeLink's record of it and the firmware eWeLink offers it are still
    # its first stage.
    converted = runs_now(device, ip) if ip and not on_reader else None
    if on_reader:
        ctx.state.set_input(STATE_KEY, LEFT)   # once this run holds the device: another may be reading it
    if batch is not None and batch.over:
        ctx.readout.outcome, ctx.readout.detail = batch.over
        return ""
    if first_only or converted:
        asked = ask_first_stage(ctx, device)
    else:
        asked = account.ask_account(ctx, str(device.get("deviceid") or ""))
    ctx.readout.product = asked.product or ctx.readout.product
    ctx.readout.model = asked.model or ctx.readout.model
    ctx.readout.version = asked.version
    learned, problems = firmware_name.learn(asked.latest.get("offers") or [], asked.deviceid,
                                            asked.product, asked.model)
    for problem in problems:
        output.log_only(f"    Firmware name: {problem}")
    known = kinds.for_account(asked.product, asked.model)
    # Ready or not: a readout's second stage is for any kind listed whose status allows it.
    listed = listed_as(asked.product, asked.model)
    if listed is not None and listed.status.reads_out and (learned is None or not listed.wrapper_model):
        # A kind the tool knows: its own name for it, as a conversion sends.
        # An ESP8266 kind's always: its files name no firmware, so a name
        # learned is only the public file list's, by its product model, and may
        # be another device's (the HiLink TX1C's, for a TX1C).
        learned = READERS[listed.family].learned_of(listed)
    ctx.state.set_input("stock_version", asked.version)
    ctx.state.set_input("product_model", asked.product)
    whole = not converted and whole_readout(listed, learned)
    if whole and listed.too_old(asked.version):
        whole = False
        says = too_old_says(listed, asked, bool(ip) and READERS[listed.family].answers(ip))
        ctx.readout.too_old = says if batch is None else f"{ctx.readout.name}: {says}"
        ctx.readout.update_offered = listed.update_offered(asked.latest)
    # A Beken device a readout stopped part way left on its reader is still
    # read and put back where eWeLink now offers it nothing, a file of another
    # name (`instead`) or one reads turns down: from the file kept then, or
    # its backup's.
    left = (READERS[listed.family].saved_stock(ctx.readout.mac, listed)
            if ctx.state.input(STATE_KEY) == LEFT and listed is not None and listed.status.reads_out else None)
    instead = left is not None and not whole
    if instead:
        name = listed.wrapper_model
        learned, whole = firmware_name.Learned(name, firmware_name.chip_of(name), "the file kept on this computer"), True
    # Logged, as a conversion's is (account.py): the chooser named the device.
    prompts.section("What the device reported", [
        f"Model            {asked.model or 'not given'}",
        f"Product          {asked.product or 'not given'}",
        f"Firmware now     {asked.version}",
        f"Firmware name    {learned.name if learned else 'not learned'}",
    ], quiet=True)
    begin("fetch")
    # Before the firmware eWeLink offers it is fetched, anything is sent to it,
    # or the readout's own work is done: whether it would add anything at all,
    # and which of the files eWeLink offers it are held already.
    offers = asked.latest.get("offers") or []
    with output.working("Asking the website whether a readout of it is wanted..."):
        answer = ask_wanted(asked.product, asked.model, asked.version, "whole" if whole else "first",
                            offered_digests(offers), device_hash(ctx.readout.mac))
    if not answer.wanted:
        full = {"full": FULL_TODAY, "store-full": STORE_FULL, "limit": LIMIT_TODAY}.get(answer.why)
        ctx.readout.outcome, ctx.readout.detail = (WEBSITE_FULL, full) if full else (UNNEEDED, "")
        if full and batch is not None:
            raise WebsiteFull(full)
        if batch is not None:
            return ""
        # Said under the report's headline (end), not in the stage: told there,
        # it went with the stage's notes as the stage passed, and the person saw
        # only "Nothing was read out." - not why, nor when to try again.
        said = full or NOT_NEEDED
        return f"{said[0].upper()}{said[1:]}"
    manifest = {
        "format": FORMAT, "tool": __version__, "model": asked.product or "-", "stock_model": asked.model,
        "stock_version": asked.version, "brand": str(device.get("brandName") or ""),
        "uiid": (device.get("extra") or {}).get("uiid"),
        "firmware_name": learned.name if learned else "", "name_from": learned.source if learned else "",
        "chip": learned.chip if learned else "",
        # What it runs now, where that is not Sonoff's: eWeLink's record of
        # its version is then of the last Sonoff firmware it ran.
        **({"runs": converted} if converted else {}),
    }
    # The firmware eWeLink offers it as well: often another version than the
    # one it runs, so two to test against. Nothing is sent to the device for it.
    # Those the website holds already are left out - but by a reader that
    # needs them (Reader.STANDS_IN: a Beken device's puts Sonoff's own back).
    # The reader is its kind's: only a listed kind is read in full (whole_readout).
    reader = READERS[listed.family] if whole else None
    fetches = bool(reader and reader.STANDS_IN)
    # Where the website takes links, it is sent each file's link in place of
    # the file, which it fetches itself: a first stage to /offers
    # (sent_links), a whole readout in its manifest. Only links of the shape
    # known (offered_firmware.unlinked): a file with another is downloaded and
    # sent as in files, and a first stage with one goes as files whole, as an
    # offer must name every file. Nothing else is downloaded - but for a Beken
    # device read in full, as above. A file sent whose link is of another
    # shape names that link too, for review (offered_firmware.for_review),
    # never one naming the device or its owner (own_marks).
    unlinked = offered_firmware.unlinked(offers)
    held = getattr(getattr(ctx, "ewelink", None), "held", None)
    own = offered_firmware.own_marks(device, held[1] if isinstance(held, tuple) and len(held) == 2 else None,
                                     macs=(ctx.readout.mac,), ids=(asked.deviceid,))
    review = {str(item["digest"]).lower(): url for offer in offers for item in offer.get("binList") or []
              if (url := offered_firmware.for_review(item, own))}
    links = answer.send == "links" and (whole or not unlinked)
    as_links = links and not whole
    linked = [item for item in offered_firmware.links(offers) if item["sha256"] not in answer.held] if links else []
    by_link = {item["sha256"] for item in linked}
    updates, problems = [], []
    if not links or fetches or unlinked:
        with output.working("Downloading the firmware eWeLink offers it..."):
            updates, problems = offered_firmware.fetch(
                offers, asked.deviceid, skip=frozenset() if fetches else answer.held | by_link)
    for problem in problems:
        output.log_only(f"    Offered firmware: {problem}")
    sent = [item for item in updates
            if item.sha256 not in by_link and not (fetches and item.sha256 in answer.held)]
    # Each file sent named by its place in the readout, which the website
    # checks it against; each held already, fetched for a reader or not,
    # by its SHA-256 alone; each sent as a link by its path.
    manifest["offered"] = [{"file": f"offered/{item.name}", "version": item.version, "size": len(item.data),
                            "sha256": item.sha256, **({"url": review[item.sha256]} if item.sha256 in review else {})}
                           for item in sent]
    manifest["offered"] += [{"file": None, "version": item.version, "sha256": item.sha256, "held": True}
                            for item in updates if item not in sent and item.sha256 not in by_link]
    manifest["offered"] += held_offered(offers, answer.held, [item.sha256 for item in updates])
    manifest["offered"] += [{"file": None, "version": item["version"], "sha256": item["sha256"],
                             "link": item["path"]} for item in linked]
    if linked or any("url" in item for item in manifest["offered"]):
        manifest["cloud"] = CLOUD
    found = reader.reads(learned, updates, listed) if reader and not instead else None
    if found is None and left is not None:
        output.log_only("    Sonoff's firmware to put back: the file kept on this computer, not eWeLink's")
        found = left
    if found is not None:
        begin("read")
        files, back = read_in_full(ctx, reader, manifest, found, learned.name, asked.version, device,
                                   known=known is not None, skippable=batch is not None)
    else:
        skip("read")
        skip("restore")
        if converted:
            why = f"it runs {detect.NAMES[converted]} now, not Sonoff's firmware"
        elif learned is None:
            why = "its firmware name could not be learned"
        elif ctx.readout.too_old:
            why = f"Sonoff's firmware {asked.version} is too old for this tool, so nothing is sent to it"
        elif not whole:
            why = ("this tool has not proven a full readout safe on this device yet, so nothing is "
                   "sent to it: this readout is what it and eWeLink say, and the firmware eWeLink offers it")
        else:
            why = reader.cannot(learned)
        output.say(f"    Its memory cannot be read from here: {why}. The readout still helps.")
        manifest["read"] = ctx.readout.whole = False
        begin("save")
        if as_links:
            return sent_links(ctx, an_offer(asked.product, asked.model, asked.version, offers), batch)
        return offer(ctx, manifest, None, sent, batch=batch, device=device)
    ctx.readout.whole, ctx.readout.back = True, back
    begin("save")
    return offer(ctx, manifest, files, sent, back=back, batch=batch, device=device)


def whole_manifest(got: Read) -> dict[str, Any]:
    """What a readout's manifest says of the memory read, every family's in
    one shape (docs/readouts.md, "What is in one"): each field there for every
    family, None or empty where a family has nothing for it (Read says why).
    `firmware` and `layout` are what the website hashes to tell readouts that
    agree, so each family's `firmware` keeps the shape earlier readouts of it
    were hashed by."""
    return {"read": True, "layout": got.layout, "firmware": got.firmware, "table_sha256": got.table_sha256,
            "flash": {"size": len(got.flash), "sha256": hashlib.sha256(got.flash).hexdigest(),
                      "matches_device": got.matches_device},
            "device": got.info, "facts": got.facts, "identity_check": got.identity_check}


def read_in_full(ctx: Context, reader: Reader, manifest: dict[str, Any], found: Any, name: str, version: str,
                 device: dict[str, Any], *, known: bool = False,
                 skippable: bool = False) -> tuple[dict[str, bytes], bool]:
    """A device read in full, every family alike: read (Reader.read), put
    back on its Sonoff firmware (Reader.restore) before anything else can
    stop the readout, then anonymised (Reader.anonymise) and every file to
    send searched for what was taken out (anonymise.check). The files to
    offer, and whether its Sonoff firmware answered again; `manifest` filled
    in (whole_manifest). Abort, nothing sent, where the copy cannot be
    prepared or anything of the device is left in it."""
    got = reader.read(ctx, found, name, version, device, known=known, skippable=skippable)
    manifest.update(whole_manifest(got))
    became(ctx).identity_check = got.identity_check
    begin("restore")
    back = reader.restore(ctx, found, got, device)
    taken = anonymise.Taken()
    # The device's eWeLink id, as its account gives it: taken out and looked
    # for wherever the family's own scrub does not find it named.
    device_id = str(device.get("deviceid") or "")
    taken.value(device_id, anonymise.made_up(device_id), "an identity the account gives")
    try:
        scrubbed, changed = reader.anonymise(ctx, got, taken)
        files = {"info.txt": (json.dumps(got.info) + "\n").encode(), **got.files, **scrubbed}
        anonymise.check(files, taken)
    except ValueError as exc:   # anonymise.Missed among them, and a store that could not be written again
        raise Abort(f"the readout could not be prepared, so it was not sent: {exc}."
                    + (" Its backup is kept on this computer" if got.backup else ""), failure="preparation") from exc
    manifest["anonymised"] = changed
    return files, back


def held_offered(offers: list[dict[str, Any]], held: frozenset[str],
                 listed: Iterable[str] = ()) -> list[dict[str, Any]]:
    """A readout's manifest's entry for each file eWeLink offers that the
    website holds already, by its SHA-256 alone, but those `listed` already."""
    return [{"file": None, "version": version, "sha256": digest, "held": True}
            for digest, version in offered_digests(offers, versions=True)
            if digest in held and digest not in listed]


def runs_now(device: dict[str, Any], ip: str) -> str | None:
    """The firmware other than Sonoff's that `device` answers at `ip` with, as
    detect.NAMES has it (account.already_converting), or None for Sonoff's.
    Not asked of a reading program a readout stopped part way left on it -
    the bridge or installer, or a Beken device's readout OpenBeken - whose
    readout carries on (Reader.answers)."""
    kind = kind_of(device)
    if kind is not None and READERS[kind.family].answers(ip):
        return None
    try:
        account.already_converting(ip)
    except account.NotOnSonoff as exc:
        return exc.firmware
    return None


def reads_out(device: dict[str, Any]) -> bool:
    """Whether the account's record of `device` names a kind listed whose
    status allows a whole readout: only then can there be a second stage."""
    kind = kind_of(device)
    return kind is not None and kind.status.reads_out


def ask_first_stage(ctx: Context, device: dict[str, Any]) -> account.Asked:
    """What eWeLink says of `device`, by its id; where its cloud has no update
    record for it (one that never speaks to eWeLink's cloud itself, as a Matter
    device may not), what the account's record of it says, so the first stage
    still has something to send."""
    deviceid = str(device.get("deviceid") or "")
    try:
        return account.ask_account(ctx, deviceid)
    except Abort as exc:
        output.say(f"    eWeLink could not say what it runs ({exc}): the account's record of it is sent.")
        params = device.get("params") or {}
        return account.Asked(str(params.get("fwVersion") or ""),
                             str((device.get("extra") or {}).get("model") or ""),
                             str(device.get("productModel") or ""), [], {}, deviceid)


def whole_readout(listed: kinds.Kind | None, learned: firmware_name.Learned | None) -> bool:
    """Whether the device may be sent a program to read its whole memory: a
    listed kind whose status allows it, under the firmware name that kind's
    firmware has. A device with another name - a variant sharing its product
    model, a Matter version, say - is one the tool has not seen.

    The BASICR4 is why: its partition table is where earlier bridges did not
    look, and one sent to it would have stopped there, leaving it unable to
    start until it was opened (devices/sonoff-basicr4/README.md)."""
    return (listed is not None and listed.status.reads_out and learned is not None
            and learned.name == listed.wrapper_model)


# The large files read from the device are compressed with xz, about a quarter
# smaller than gzip on a real dump; the tar around them is not, so the API
# Worker reads its manifest, always first, without unpacking anything. The
# firmware eWeLink offers goes in as it is: the Worker checks each file against
# the SHA-256 the manifest gives it, which it cannot do through xz, before
# marking it held.
COMPRESSED = (".bin",)
NAME = "readout.tar"


def package(manifest: dict[str, Any], files: dict[str, bytes] | None = None,
            updates: list[offered_firmware.Offered] | tuple = ()) -> bytes:
    """The readout as sent: a tar of manifest.json first; the firmware eWeLink
    offers the device, under offered/, as it is; and `files` - the anonymised
    flash and its companions (flash.bin, efuse.bin, info.txt, report.json),
    already anonymised by the chip family that read them. Each of those .bin
    is xz-compressed (flash.bin.xz), so the tar stays readable without
    unpacking it."""
    out = {"manifest.json": json.dumps(manifest, indent=2).encode()}
    out.update({f"offered/{item.name}": item.data for item in updates})
    for name, data in (files or {}).items():
        compressed = name.endswith(COMPRESSED)
        out[name + ".xz" if compressed else name] = lzma.compress(data) if compressed else data
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w", format=tarfile.USTAR_FORMAT) as archive:
        for name, data in out.items():
            entry = tarfile.TarInfo(name)
            entry.size, entry.mtime = len(data), int(time.time())
            archive.addfile(entry, io.BytesIO(data))
    return buffer.getvalue()


# Devices, and readouts, one sign-up may name, as the website takes them
# (MAX_DEVICES, MAX_READOUTS).
NOTIFY_MOST = 20
# The email sign-up is sent as the tool exits, someone waiting on it: one
# quick try again (seconds), each try given less time than a question asked
# within a stage - one not sent goes at the next sitting's end
# (signup.PENDING), so a long wait now buys little.
NOTIFY_WAITS = (2,)
NOTIFY_TIMEOUT = 8.0


def offer(ctx: Context, manifest: dict[str, Any], files: dict[str, bytes] | None = None,
          updates: list[offered_firmware.Offered] | tuple = (), *, back: bool = True,
          batch: Batch | None = None, device: dict[str, Any] | None = None) -> str:
    """Make the readout and send it, unasked: the docs say what it holds, and
    a question here would only stop the readout part way. What the person is
    still to do. `files`: the anonymised flash and its companions, or None if
    not read. `back`: whether the device answered as its Sonoff firmware
    again. In a `batch` it is kept, if not sent, under `device`'s id."""
    data = package(manifest, files, updates)
    if batch is not None:
        return sent_in_batch(ctx, data, device or {}, back)
    path = ctx.dir / NAME
    path.write_bytes(data)
    os.chmod(path, 0o600)
    url = upload_url()
    if url is None:
        output.say(f"    Not sent from a test run: kept in {runs.display_path(path)}.")
        ended = became(ctx)
        ended.outcome, ended.detail = KEPT, "a test run"
        return still_to_do(ctx, back)
    return sent(ctx, data, url, path, back)


# How a first stage sent as links ends, by the website's answer for it.
LINKS_ENDED = {"taken": (ACCEPTED, ""), "have": (UNNEEDED, ""), "full": (WEBSITE_FULL, FULL_TODAY)}


def sent_links(ctx: Context, item: dict[str, Any], batch: Batch | None) -> str:
    """A first stage as the website asks for it (Wanted.send): its offer, each
    file's link and SHA-256 (an_offer), sent to /offers in place of the files,
    which the website fetches itself once enough readouts agree on them.
    Nothing is kept to send later. What the person is still to do."""
    try:
        with output.working("Sending the readout..."):
            result, why = send_offers([item])[1][0]
    except (OSError, ValueError) as exc:
        raise Abort(f"the readout could not be sent: {website_problem(exc)}") from exc
    if result not in LINKS_ENDED:   # "refused", why saying why
        raise Abort(f"the website turned the readout down: {why or result or 'no reason given'}")
    ended = became(ctx)
    ended.outcome, ended.detail = LINKS_ENDED[result]
    output.log_only(f"    The readout, as links: {ended.outcome}.")
    if ended.outcome == WEBSITE_FULL and batch is None:
        return f"{FULL_TODAY[0].upper()}{FULL_TODAY[1:]}"
    return ""


def sent(ctx: Context, data: bytes, url: str, path: Path, back: bool) -> str:
    """offer()'s readout sent to `url`; what the person is still to do. Its
    reference is the report's to say (became)."""
    try:
        reference = send(data, url)
    except (OSError, ValueError) as exc:
        keep_to_send(path)
        raise Unsent(website_problem(exc), path) from exc
    path.unlink(missing_ok=True)
    ended = became(ctx)
    ended.outcome, ended.detail = (UNNEEDED, "") if reference == ENOUGH else (ACCEPTED, reference)
    signup.sent_readout(ended.detail)
    output.log_only(f"    The readout: {ended.outcome}" + (f", reference {reference}." if ended.detail else "."))
    return still_to_do(ctx, back)


def sent_in_batch(ctx: Context, data: bytes, device: dict[str, Any], back: bool) -> str:
    """A readout made in a batch, sent; what the person is still to do with
    it (what became of it goes in the report: became). Kept, if not sent,
    under the device's id, beside the others."""
    path = ctx.dir / f"readout-{device.get('deviceid') or 'device'}.tar"
    url = upload_url()
    ended = became(ctx)
    todo = []
    if url is None:
        path.write_bytes(data)
        os.chmod(path, 0o600)
        output.say(f"    Not sent from a test run: kept in {runs.display_path(path)}.")
        ended.outcome, ended.detail = KEPT, "a test run"
    else:
        try:
            reference = send(data, url)
        except (OSError, ValueError) as exc:
            path.write_bytes(data)
            os.chmod(path, 0o600)
            keep_to_send(path)   # sent beside the next run: nothing for the person to do
            ended.outcome, ended.detail = KEPT, f"not sent: {website_problem(exc)}"
        else:
            ended.outcome, ended.detail = (UNNEEDED, "") if reference == ENOUGH else (ACCEPTED, reference)
            signup.sent_readout(ended.detail)
            output.log_only(f"    {ended.name}'s readout: {ended.outcome}"
                            + (f", reference {reference}." if ended.detail else "."))
    needed = still_to_do(ctx, back)
    if needed:
        todo.append(f"{ended.name}: {needed[0].lower()}{needed[1:]}")
    return "\n".join(todo)


def proof(data: bytes, now: float | None = None, bits: int | None = None,
          tick: Callable[[], None] | None = None) -> str:
    """The work the Worker asks of each readout, for its body: about 17
    million tries, some tens of seconds on a recent computer, but an older or
    smaller one may take minutes (proof_of_work.solve)."""
    return proof_of_work.solve(proof_of_work.body_subject(data), PROOF_BITS if bits is None else bits, now, tick)


def offered_digests(offers: list[dict[str, Any]], versions: bool = False) -> list[Any]:
    """The SHA-256 eWeLink gives each file it offers (its `digest`), or with
    `versions` (digest, version) pairs: what /wanted is told of the firmware."""
    found = []
    for offer in offers:
        for item in offer.get("binList") or []:
            digest = str(item.get("digest") or "").lower()
            if re.fullmatch(r"[0-9a-f]{64}", digest) and digest not in [d for d, _ in found]:
                found.append((digest, str(offer.get("version") or "")))
    return found if versions else [digest for digest, _ in found][:8]


def light_proof(body: bytes) -> str:
    """The lighter work /wanted, /notify and /offers ask of `body`, made here."""
    return proof(body, bits=LIGHT_PROOF_BITS)


def light_post(path: str, value: dict[str, Any], timeout: float = 15.0,
               waits: tuple[float, ...] = hostsys.SEND_WAITS,
               prove: Callable[[bytes], str] = light_proof) -> dict[str, Any]:
    """POST `value` to the website's `path` beside where readouts go, with the
    lighter work /wanted and /notify ask (`prove` makes it), tried again
    through a blip after each of `waits`; its JSON answer. OSError or
    ValueError when it cannot say."""
    url = upload_url()
    if url is None:
        raise OSError("not from a test run")

    def attempt() -> dict[str, Any]:
        # A random field of its own: two alike questions asked within one
        # second - or this one again, its first try having reached the
        # website before it was cut off - would otherwise carry the same
        # proof, which the website takes once.
        body = json.dumps({**value, "nonce": secrets.token_hex(8)}).encode()
        request = urllib.request.Request(url.rsplit("/", 1)[0] + path, data=body, method="POST", headers={
            "Content-Type": "application/json", "User-Agent": f"Autoflash/{__version__}",
            "X-Proof": prove(body)})
        with hostsys.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    return hostsys.again_after_passing(attempt, waits, f"Asking the website ({path})", output.log_only)


def ask_wanted(product: str, model: str, version: str, stage: str, firmware: list[str],
               device: str | None = None) -> Wanted:
    """Whether the website wants this readout: one of a product, firmware model
    and version, at `stage` ("first" or "whole"), that it has none like. Where
    it cannot say - unreachable, or an earlier website - the readout goes
    ahead, and the website decides once it is sent. `device`: its hash, as a
    report's (report_data.device_hash), so the website counts devices asked
    of, not questions."""
    if upload_url() is None:
        return Wanted(True)
    try:
        answer = light_post("/wanted", {"format": FORMAT, "model": product or "-", "stock_model": model or "-",
                                        "stock_version": version or "-", "stage": stage, "firmware": firmware,
                                        "device_hash": device})
    except (OSError, ValueError) as exc:   # an HTTPError is an OSError
        output.log_only(f"    Whether a readout is wanted: not answered ({exc}); it goes ahead.")
        return Wanted(True)
    held = frozenset(str(sha) for sha in answer.get("held") or [] if str(sha) in firmware)
    # An earlier website gives no `send`: it takes files.
    return Wanted(answer.get("wanted") is not False, str(answer.get("why") or ""), held,
                  "links" if answer.get("send") == "links" else "files")


def an_offer(product: str, model: str, version: str, offers: list[dict[str, Any]],
             own: tuple[str, ...] | None = None) -> dict[str, Any]:
    """One device's offer as /offers takes it: the device's model and
    firmware, never anything that names it, and each file eWeLink offers it
    by its link and SHA-256 (offered_firmware.links, given `own`: own_marks)
    - none where eWeLink offers nothing, which the website only counts."""
    return {"model": product or "-", "stock_model": model or "-", "stock_version": version or "-",
            "files": offered_firmware.links(offers, own)}


def offers_request(offers: list[dict[str, Any]]) -> dict[str, Any]:
    return {"format": FORMAT, "tool_version": __version__, "cloud": CLOUD, "offers": offers}


def in_requests(offers: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """`offers` in as few requests as the website takes: at most
    OFFERS_PER_REQUEST each, and OFFERS_MAX_BYTES with room for light_post's
    nonce."""
    requests: list[list[dict[str, Any]]] = []
    for item in offers:
        last = requests[-1] if requests else None
        if last is None or len(last) >= OFFERS_PER_REQUEST \
                or len(json.dumps(offers_request([*last, item])).encode()) > OFFERS_MAX_BYTES - 64:
            requests.append([item])
        else:
            last.append(item)
    return requests


def website_sends(prove: Callable[[bytes], str] = light_proof) -> str:
    """How the website takes offers now, asked with none (an empty /offers,
    which it counts nowhere): "links", or "files" - an earlier website, or one
    that cannot say, too. OSError or ValueError when it cannot be asked."""
    return "links" if light_post(OFFERS, offers_request([]), prove=prove).get("send") == "links" else "files"


def send_offers(offers: list[dict[str, Any]],
                prove: Callable[[bytes], str] = light_proof) -> tuple[str, list[tuple[str, str]]]:
    """Send offers (an_offer) to /offers, as many a request as it takes
    (in_requests), each with the light work /wanted asks: how the website
    takes them ("links" only where every answer said so; with "files" it kept
    none), and its answer for each, in order, as (result, why) - "taken",
    "have" (held already, or sent before), "full" (none more today) or
    "refused" (why says why). OSError or ValueError when it cannot say."""
    results: list[tuple[str, str]] = []
    sends = "links"
    for these in in_requests(offers):
        answer = light_post(OFFERS, offers_request(these), prove=prove)
        if answer.get("send") != "links":
            sends = "files"
        each = answer.get("offers")
        if not isinstance(each, list) or len(each) != len(these) or not all(isinstance(item, dict) for item in each):
            raise ValueError("the website did not answer for each offer")
        results += [(str(item.get("result") or ""), str(item.get("why") or "")) for item in each]
    return sends, results


def notify(email: str, devices: Iterable[tuple[str, str]], readouts: Iterable[str] = (), *,
           update: bool = False) -> bool:
    """Ask the website to email `email` as more devices are supported, and
    of these devices' changes ((product, firmware model) each): the owner's
    eWeLink account's, none where it was never seen; with `readouts`, the
    references of those they sent. `update`: a later sitting's, added only
    to an address confirmed already, never emailed if it is not. Whether it
    was taken; never raises."""
    named = [{"model": product, "stock_model": model or "-"} for product, model in dict.fromkeys(devices) if product]
    if upload_url() is None:
        return False
    try:
        with output.working("Updating your email sign-up..." if update else "Sending your email sign-up..."):
            light_post("/notify", {"format": FORMAT, "email": email, "devices": named[:NOTIFY_MOST],
                                   "readouts": list(dict.fromkeys(readouts))[:NOTIFY_MOST], "update": update},
                       timeout=NOTIFY_TIMEOUT, waits=NOTIFY_WAITS)
    except (OSError, ValueError) as exc:
        output.log_only(f"    Asking to be emailed: not taken ({exc}).")
        return False
    return True


def send(data: bytes, url: str = UPLOAD_URL, timeout: float = 120.0) -> str:
    """POST a readout; the reference the store gave it. One turned away as too
    many at once - the website takes two a minute from one address, which a
    readout of every device reaches - is sent again every 15 seconds, for up
    to a minute and a half, with the same work, good for 15 minutes. Those
    kept from before wait while it goes (send_kept)."""
    _own_sending.set()
    try:
        started = time.monotonic()
        # The puzzle (proof) keeps floods of readouts away from the website.
        with output.working("Preparing to send - a few seconds to a minute or two..."):
            work = proof(data, tick=lambda: output.progress(f"working on it... {time.monotonic() - started:.0f}s"))
        output.progress_clear()
        for wait in (*RATE_WAITS, None):
            try:
                return post(data, url, work, timeout)
            except urllib.error.HTTPError as exc:
                if exc.code != 429 or wait is None:
                    raise OSError(f"the website answered {exc.code}") from exc
                with output.working("The website takes two readouts a minute: sending it again shortly..."):
                    time.sleep(wait)
        raise AssertionError("unreachable: the last try returns or raises")
    finally:
        _own_sending.clear()


def busy_for_now(exc: Exception) -> bool:
    """A passing trouble (hostsys.passing) but too many at once (429), which
    whoever sends the readout waits out its own way: send() for a minute and
    a half, send_kept() until a later run."""
    return hostsys.passing(exc) and getattr(exc, "code", None) != 429


def post(data: bytes, url: str, work: str, timeout: float = 120.0) -> str:
    """POST a readout with its work, tried again through a blip on the way
    (hostsys.SEND_WAITS): the reference the store gave it, or ENOUGH. The
    website turning it away is an HTTPError, as urllib raises it; the same
    work goes each time, as the website takes it again within 15 minutes."""
    global _posted
    request = urllib.request.Request(url, data=data, method="POST", headers={
        "Content-Type": "application/x-tar", "User-Agent": f"Autoflash/{__version__}",
        "X-Proof": work})

    def attempt() -> dict[str, Any]:
        with hostsys.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    try:
        answer = hostsys.again_after_passing(attempt, hostsys.SEND_WAITS, "Sending the readout", output.log_only,
                                             passes=busy_for_now)
    finally:
        _posted = time.monotonic()
    if answer.get("enough"):
        return ENOUGH
    reference = str(answer.get("id") or "")
    if not reference:
        raise ValueError("the website gave no reference")
    return reference


# Readouts that could not be sent, one small file each naming where it is kept
# ({"path": ...}): sent beside a later run, as it starts (send_kept). Only
# these: one kept by a test run, which sends nothing, is never sent later.
TO_SEND = records.CAPTURES / "readouts-to-send"
# One being sent is claimed by its name's suffix, so a second run beside it
# leaves it be; one claimed longer ago than this was left by a run that ended
# part way, and is sent again.
SENDING = ".sending"
CLAIM_LASTS = 3600.0
# The website takes two readouts a minute from one address, and twenty a day:
# those kept from before go one every SEND_KEPT_PACE seconds, never while one
# of the run's own is being sent (send), nor sooner than that after it; the
# daily limit, or any other turning away for now, leaves the rest for a later
# run.
SEND_KEPT_PACE = 30.0
_posted = 0.0                      # when this process last sent a readout (time.monotonic)
_own_sending = threading.Event()   # set while one of the run's own is being sent
# What the website answers a readout it may take later: too many at once
# (429), its proof of work no longer good - made, then waited on - (403), or
# no more today, or not yet (5xx). Anything else it will never take.
FOR_NOW = (403, 429)


def to_send(path: Path) -> Path:
    """The entry that names the readout kept at `path` among TO_SEND."""
    return TO_SEND / f"{hashlib.sha256(str(path.resolve()).encode()).hexdigest()[:16]}.json"


def keep_to_send(path: Path) -> None:
    """A readout kept at `path` because it could not be sent: sent beside the
    next run (send_kept)."""
    TO_SEND.mkdir(parents=True, exist_ok=True)
    to_send(path).write_text(json.dumps({"path": str(path.resolve())}), encoding="utf-8")


def forget_to_send(path: Path) -> None:
    """The readout kept at `path`, sent: no later run sends it again."""
    for entry in (to_send(path), to_send(path).with_name(to_send(path).name + SENDING)):
        entry.unlink(missing_ok=True)


def kept_to_send(now: float | None = None) -> list[Path]:
    """The readouts to send, oldest first: each not claimed, or claimed by a
    run that ended part way."""
    if not TO_SEND.is_dir():
        return []
    now = time.time() if now is None else now
    found = []
    for path in [*TO_SEND.glob("*.json"), *TO_SEND.glob(f"*.json{SENDING}")]:
        try:
            made = path.stat().st_mtime
        except FileNotFoundError:   # claimed by another run as this one looked
            continue
        if not path.name.endswith(SENDING) or now - made > CLAIM_LASTS:
            found.append((made, path))
    return [path for _, path in sorted(found)]


def send_kept_beside() -> None:
    """Readouts kept unsent before, sent beside this run as it starts, never in
    its way. Not from the emulator: a readout one scenario kept would be sent
    in the next, which the suites count as one sent unwanted."""
    url = upload_url()
    if url is None or hostsys.emulated() or not kept_to_send():
        return
    report_upload.in_background(lambda: send_kept(url))


def wait_turn() -> None:
    """Until a readout kept from before may go: none of the run's own being
    sent, and SEND_KEPT_PACE since the last readout this process sent."""
    while _own_sending.is_set() or time.monotonic() < _posted + SEND_KEPT_PACE:
        time.sleep(1.0)


def send_kept(url: str) -> None:
    """Every kept readout sent to `url`, oldest first, paced (wait_turn), each
    forgotten, and its file deleted, once the website has it; turned away for
    now, it and the rest are left for a later run. One the website will
    never take - its format too old, say - is forgotten, its file left where
    it is, for readout --send. Each is claimed only as it is sent: one waited
    on as the tool exits is left for the next run as it was."""
    for entry in kept_to_send():
        waiting = entry.with_name(entry.name.removesuffix(SENDING))
        claimed = waiting.with_name(waiting.name + SENDING)
        try:
            path = Path(json.loads(entry.read_text(encoding="utf-8"))["path"])
        except FileNotFoundError:   # another run sent it meanwhile
            continue
        except (OSError, ValueError, KeyError) as exc:   # not one this tool wrote
            entry.unlink(missing_ok=True)
            output.log_only(f"Kept readouts: {waiting.name} forgotten ({type(exc).__name__}: {exc}).")
            continue
        try:
            data = path.read_bytes()
        except OSError as exc:   # its readout gone: nothing to send
            entry.unlink(missing_ok=True)
            output.log_only(f"Kept readouts: {path} forgotten ({type(exc).__name__}: {exc}).")
            continue
        wait_turn()
        work = report_upload.proof_of(report_upload.work_beside(proof_of_work.body_subject(data), PROOF_BITS))
        wait_turn()   # one of the run's own may have begun meanwhile
        try:
            os.replace(entry, claimed)
        except OSError:   # another run took it first
            continue
        os.utime(claimed)
        try:
            if not work:
                raise TimeoutError("its work was not made in time")
            reference = post(data, url, work)
        except urllib.error.HTTPError as exc:
            if exc.code in FOR_NOW or exc.code >= 500:   # a later run sends it
                os.replace(claimed, waiting)
                output.log_only(f"Kept readouts: {path} not sent this time: the website answered {exc.code}.")
                return
            claimed.unlink()
            output.log_only(f"Kept readouts: {path} turned away for good ({exc.code}): left for readout --send.")
            continue
        except (OSError, ValueError) as exc:
            os.replace(claimed, waiting)
            output.log_only(f"Kept readouts: {path} not sent this time: {type(exc).__name__}: {exc}")
            return
        path.unlink(missing_ok=True)
        claimed.unlink()
        signup.sent_readout("" if reference == ENOUGH else reference)
        output.log_only(f"Kept readouts: {path} sent" + ("" if reference == ENOUGH else f", reference {reference}") + ".")


# The question when the account holds several devices; its first option is
# every device. The attended suite answers it by this name.
CHOOSE = "Which device should be read out"


def choose(ctx: Context, devices: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The device to read out, or None for every device in the account
    (run_all), the option offered first where there are two or more. Every
    device takes in those the tool converts too, as one may run a firmware
    version the website has no readout of - new firmware is what a
    conversion meets unready. The rest are listed as the account lists them."""
    if len(devices) == 1:
        return devices[0]
    every = [f"Every device in the account ({len(devices)})"]
    output.transient_begin()
    index = prompts.ask_choice(CHOOSE,
                               [*every, *(describe(device) for device in devices)])
    output.transient_end()
    return None if index < len(every) else devices[index - len(every)]


def read_out_chosen(ctx: Context, devices: list[dict[str, Any]]) -> str:
    """The readout the owner chooses, of one device or of every one in the
    account; what the run ends by saying."""
    device = choose(ctx, devices)
    return run_all(ctx, devices) if device is None else run(ctx, device)


def run_all(ctx: Context, devices: list[dict[str, Any]]) -> str:
    """Read out each of `devices` in turn, sending each readout as it is made,
    on its own, so the website can turn down a device it has enough of. What
    the run ends by saying: what became of each.

    Each gets the readout it would alone: most only the first stage, which
    sends nothing to the device, done first so they are in before any full
    readout asks to go ahead; a full one still asks, s there passes the device
    by, and q quits, as everywhere. One that fails part way stops the rest, as
    it may need seeing to. However it ends before the last, one of the rest
    that a readout stopped part way left on its reader is put back
    (put_back_alone), or, the person having quit, said to be on it."""
    todo: list[str] = []
    try:
        read_out_each(ctx, devices, todo)
    except BaseException as exc:
        if not isinstance(exc, Abort):   # one says them itself
            for line in todo:
                output.tell(line)
        raise
    return "\n".join(todo)


def read_out_each(ctx: Context, devices: list[dict[str, Any]], todo: list[str]) -> None:
    """run_all's readouts, one after another, what the run is to end by saying
    added to `todo` as it goes."""
    ordered = sorted(devices, key=reads_out)
    account_only = copy.deepcopy(ctx.state.data["inputs"])
    for number, device in enumerate(ordered, 1):
        output.tell(f"Reading out {describe(device)} ({number} of {len(ordered)})...")
        as_before(ctx, account_only)
        left = ordered[number:]
        try:
            said = run(ctx, device, batch=Batch())
        except prompts.QuitRun:
            became_of(ctx, device).detail = "stopped as asked"
            readouts(ctx).extend(Became.of(other, detail="stopped as asked") for other in left)
            if ctx.state.input(STATE_KEY) == LEFT:
                todo.append(f"{describe(device)}: {STILL_ON_READER}")
            todo += still_on_reader(left)
            break
        except KeyboardInterrupt:
            todo += still_on_reader(left)
            raise
        except WebsiteFull as exc:
            became_of(ctx, device).outcome = WEBSITE_FULL
            todo += [exc.said] if exc.said else []
            for other in put_back_rest(ctx, left, account_only, (WEBSITE_FULL, str(exc)), todo):
                readouts(ctx).append(Became.of(other, outcome=WEBSITE_FULL, detail=str(exc)))
            break
        except NothingWritten as exc:
            this = became_of(ctx, device)
            this.detail = this.detail or str(exc)
            if ctx.state.input(STATE_KEY) == LEFT:
                todo.append(f"{describe(device)}: {STILL_ON_READER}")
        except errors.Locked:
            raise   # the device wants a secret: asked for, or the run stops saying how to give it
        except Abort as exc:
            if reads_out(device):
                # One that fails part way stops the rest: it may need seeing to.
                put_back_rest(ctx, left, account_only, (NOT_READ, "not read out"), todo)
                raise Abort("\n".join([f"{describe(device)}: {exc}", *todo,
                                        *([f"Not read out yet: {', '.join(map(describe, left))}."]
                                          if left else [])])) from exc
            became_of(ctx, device).detail = str(exc)
        except Exception:   # an error with no words of its own for what is left
            put_back_rest(ctx, left, account_only, (NOT_READ, "not read out"), todo)
            raise
        else:
            if said:
                todo.append(said)


def put_back_rest(ctx: Context, left: list[dict[str, Any]], inputs: dict[str, Any], over: tuple[str, str],
                  todo: list[str]) -> list[dict[str, Any]]:
    """Each of `left`, never come to, put back where it is on its reader
    (put_back_alone), what the run is to say of it added to `todo`; those
    that were not on one. Stopped with Ctrl-C, the ones after are only said."""
    others = []
    for number, other in enumerate(left, 1):
        try:
            said = put_back_alone(ctx, other, inputs, over)
        except KeyboardInterrupt:
            todo += still_on_reader(left[number:])
            raise
        if said is None:
            others.append(other)
        elif said:
            todo.append(said)
    return others


def still_on_reader(devices: list[dict[str, Any]]) -> list[str]:
    """What the run ends by saying of each of `devices` that a readout stopped
    part way left on its reader, the person having stopped the run: only
    said, nothing sent, and each looked for once (on_reader_at)."""
    return [f"{describe(device)}: {STILL_ON_READER}" for device in devices if on_reader_at(device, 0.0)]


def on_reader_at(device: dict[str, Any], look_for: float = LOOK_FOR) -> str | None:
    """Where `device` answers on a reader a readout stopped part way left in
    place of Sonoff's firmware (left_on_reader), looked for by its hardware
    address for `look_for` seconds; None where it does not, or could not be.
    Nothing is looked for but a kind such a reader goes on."""
    kind, mac = kind_of(device), record_mac(device)
    if kind is None or not kind.status.reads_out or not READERS[kind.family].STANDS_IN or mac is None:
        return None
    with output.working(f"Checking that {describe(device)} is not still on the readout firmware..."):
        address = found_by_mac(mac, look_for)
        return address if address and left_on_reader(device, address) else None


def put_back_alone(ctx: Context, device: dict[str, Any], inputs: dict[str, Any], over: tuple[str, str]) -> str | None:
    """`device`, never come to as the readouts of several ended (`over`: how
    and why), put back on Sonoff's firmware where a readout stopped part way
    left it on its reader: what the run ends by saying of it ("" for
    nothing), or None where it is not on one."""
    address = on_reader_at(device)
    if address is None:
        return None
    output.tell(f"Putting {describe(device)} back on its Sonoff firmware...")
    as_before(ctx, inputs)
    try:
        return run(ctx, device, address, Batch(over))
    except (Abort, OSError, ValueError) as exc:
        return f"{describe(device)}: {exc}"
    except Exception as exc:   # noqa: BLE001 - so the rest are still put back
        output.log_only(f"    Putting it back: {type(exc).__name__}: {exc}")
        return f"{describe(device)}: something unexpected went wrong. {RUN_AGAIN}"


def as_before(ctx: Context, inputs: dict[str, Any]) -> None:
    """The run's record given back the `inputs` it held before the first
    device's readout, for the next: whatever a device's readout set - where
    it is, its kind, how far it got, and what the conversion's steps it
    reuses set (an ESP8266's backup, boot.bin, the person's choice to go on
    without a backup) - is that device's, never the next's. Only this
    computer's firewall (firewall.INPUTS) is the run's, kept: its rules are
    removed as the run ends."""
    now = ctx.state.data["inputs"]
    ctx.state.data["inputs"] = {**copy.deepcopy(inputs), **{key: now[key] for key in firewall.INPUTS if key in now}}
    ctx.state.save()


def from_run(ctx: Context, devices: list[dict[str, Any]]) -> None:
    """A1's way out to a readout: run it, then end the run (errors.Finished).
    The run's stage 2, which found the account's devices, ends first, and the
    readout's stages carry on from 3: its first, the account's, is done."""
    output.stage_end("complete")
    lay_out_stages(first=2)
    ctx.readouts = []
    try:
        said = read_out_chosen(ctx, devices)
    except errors.Locked:
        # Not a readout ended: asked for and the stage done again (runner.run_unlocked),
        # or the run stopped saying how to give it.
        raise
    except (Abort, OSError, ValueError) as exc:
        if not readouts(ctx):
            raise   # none begun: the run's own failure, as any stage's
        # Ended as a readout on its own ends (cli.read_out), with its report:
        # not the run's too, nor the run's way to carry on, as nothing was
        # converted.
        tell_failed(ctx, exc)
        ctx.reported = True
        raise Finished("", code=1) from exc
    end(ctx, said)
    # Said already, with the report: the run has nothing more to say.
    raise Finished("")


def send_saved(path: Path) -> str:
    """readout --send: a readout kept from before. Its reference goes with
    the email sign-up, as one sent as it was made does."""
    url = upload_url()
    if url is None:
        raise Abort("readouts are not sent from a test run")
    try:
        reference = send(path.read_bytes(), url)
    except (OSError, ValueError) as exc:
        raise Abort(f"the readout could not be sent: {website_problem(exc)}") from exc
    forget_to_send(path)
    signup.sent_readout("" if reference == ENOUGH else reference)
    return reference
