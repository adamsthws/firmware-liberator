"""Plans: what the device is to write, for the helper to carry out.

The helper (tools/autoflash/helper_protocol.py) carries out a plan step by
step over HTTP, on every Espressif route: from Sonoff's firmware to ESPHome
and to Tasmota, and the moves from a converted device. Every change of
firmware is a few of the same moves - check the device is laid out as
expected, write some bytes and check them, clear a region - so each is a
plan:

- a write sends its bytes a block at a time, skipping a block already right,
  so a resumed plan rewrites nothing it finished, and each is checked by its
  SHA-256 on the device;
- a whole write (the bootloader, a partition table, the boot selection) is
  sent and checked in full before its first byte is written, so nothing
  waits on the network while the device cannot start;
- an erase clears a region and checks it is clear.

Complete last, the rule every plan keeps: what a plan makes the device start
is made whole only once all it needs is in place. A plan that writes an app
into a slot first clears the app's first sector (app_steps), so from its
first write the slot holds no app that verifies; it writes that sector last
of everything the app needs - its settings, identity, PHY data, its table
where its firmware reads one elsewhere, its own partitions - and only the
boot selection after it. A plan that changes the partition table writes the
table last, for the same reason. ESP-IDF's bootloader and the helper start or
select only an app that verifies: the helper takes any that does for the
power cut's fallback as it starts (app_main in
firmware/helper/espidf/main/platform_espidf.c), and
whatever it is - Sonoff's firmware, ESPHome, or on the moves from a converted
device the firmware it ran - it is then whole, never one missing its
settings. So the helper needs no list of the apps it may fall back to; what
the computer restarts it into is the computer's to check
(helper.fallback_is_sonoff).

A Beken device keeps the rule by the same app_steps (download_slot): its
stock bootloader installs whatever whole rt_ota image it finds in its
download slot, on any start, and a plan writes that image's first sector, its
header, last. Until then the bootloader installs nothing and the helper
starts again; once it is written the next start installs the new firmware,
all it needs being that image, as every firmware reads its Wi-Fi and
calibration from the stock store no plan writes. download_slot is any
family's slot whose image's header, written last, is what makes the device
start it; each family checks its image as its own loader will (Beken's:
routes/beken/images.installable).

An ESP8266 device keeps the rule by the same app_steps (esp8266_link): the
helper writes its next link beside the one it runs from, that link's first
sector last, and only then the boot parameter that names it, in the SDK's
parameters, as the stock updater sets it - the copy the flag does not name
written whole, then the flag naming it (esp8266_selecting). Until the flag
the device starts the link the helper runs from; after it, the new one, and
where that will not load, boot.bin goes back to the one it came from.

Every plan is bounded by the flash of the device it is for (Plan.flash_size).
"""

from __future__ import annotations

import binascii
import hashlib
import struct
from dataclasses import dataclass, field
from typing import Callable

try:
    from tools.espressif.layouts import (
        HELPER_MOST, SONOFF_DUAL_OTA, TASMOTA_APP0, TASMOTA_NVS, TASMOTA_NVS_SIZE, TASMOTA_OTADATA,
        TASMOTA_SAFEBOOT, TASMOTA_TABLE_SHA256, Layout, tasmota_layout)
    from tools.espressif.sonoff_identity import SECTOR_AT as IDENTITY_AT
    from tools.espressif import esp8266_image
except ModuleNotFoundError:  # run as a script from tools/
    from layouts import (  # type: ignore[no-redef]
        HELPER_MOST, SONOFF_DUAL_OTA, TASMOTA_APP0, TASMOTA_NVS, TASMOTA_NVS_SIZE, TASMOTA_OTADATA,
        TASMOTA_SAFEBOOT, TASMOTA_TABLE_SHA256, Layout, tasmota_layout)
    from sonoff_identity import SECTOR_AT as IDENTITY_AT  # type: ignore[no-redef]
    import esp8266_image  # type: ignore[no-redef]

SECTOR = 0x1000
# The layouts: Sonoff's, which the ESPHome route keeps, and Tasmota's (layouts.TASMOTA_*).
SONOFF_TABLE_SHA256 = "f63f66bbf23b9e291c7eb5dcf24be820190dacf4bf52af515d9664526a4f4daf"
TABLE_ADDRESS = 0x8000
OTADATA_SIZE = 0x2000
# Whole writes are held in the helper's memory while they are written, and it
# takes no write larger (WRITE_LIMIT in firmware/helper/core/helper_core.h, kept equal
# by a test).
WHOLE_LIMIT = 0x10000
# The flash a plan is bounded by, where it says no other: every Espressif
# layout's and the BK7238's 4 MiB (Layout.flash_size, on Beken).
FLASH_SIZE = 0x400000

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
    name: str                         # in its steps' events (helper.phase)
    title: str                        # what the progress line says it copies
    table_sha256: str                 # the layout the device must have
    steps: list = field(default_factory=list)
    blobs: dict[str, bytes] = field(default_factory=dict)
    # The write that makes the device start what the plan wrote, complete last:
    # before it, the helper hashes every step again (Helper.run). On Espressif
    # the partition table, where the bootloader reads which app starts.
    commits_at: int = TABLE_ADDRESS
    # Where a write makes the device's partition table new, so the steps after
    # it name that table to the helper: TABLE_ADDRESS on Espressif's plans
    # that write one, None on every other plan (a Beken plan's table is the
    # stock bootloader's, which no plan writes). An address, 0 among them: only
    # None says no table is written.
    new_table_at: int | None = None
    # The device's flash, which no step may reach past.
    flash_size: int = FLASH_SIZE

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
        if spans and (spans[0][0] < 0 or max(end for _, end, _ in spans) > self.flash_size):
            size = (f"{self.flash_size // 0x100000} MiB" if self.flash_size % 0x100000 == 0
                    else f"{self.flash_size // 1024} KiB")
            raise PlanError(f"{self.name}: a step is outside the {size} flash")
        return self

    def blocks(self) -> int:
        """4 KiB blocks fetched from this computer, for the progress line."""
        return sum(len(padded(b"\0" * self.span(step)[1])) // SECTOR
                   for step in self.steps if isinstance(step, Write))


# ------------------------------------------------------------------ the plans


def bootloader(bootloader_image: bytes, *, table_sha256: str = SONOFF_TABLE_SHA256,
               address: int = 0, table_copy: bytes | None = None) -> Plan:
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
        name="bootloader", title="the bootloader", table_sha256=table_sha256,
        steps=steps, blobs=blobs, new_table_at=TABLE_ADDRESS,
    ).check()


def esphome_beside_helper(image: bytes, layout: Layout, running: int, identity: bytes | None = None) -> Plan:
    """The Sonoff identity, where there is one to keep (the sector
    sonoff_identity.py keeps); then ESPHome into the slot the helper does not
    run from - Sonoff's, which the helper's C2 left alone - complete last (app_steps):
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
    return Plan(name="esphome", title="ESPHome", table_sha256=layout.table_sha256,
                steps=steps, blobs=blobs).check()


def tasmota_beside_helper(safeboot: bytes, settings: bytes, table: bytes, layout: Layout,
                          identity: bytes | None = None) -> Plan:
    """Tasmota's layout, written over Sonoff's by the helper running from
    ota_1 (it copies itself there first where it ran from ota_0): the Sonoff
    identity, where there is one to keep (the sector sonoff_identity.py
    keeps); official Safeboot at TASMOTA_SAFEBOOT, over Sonoff's settings,
    boot selection and ota_0; Tasmota's settings (an NVS built on this computer, with the Wi-Fi);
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
    return Plan(name="tasmota", title="Tasmota's safeboot and layout", table_sha256=layout.table_sha256, steps=steps,
                blobs=blobs, new_table_at=TABLE_ADDRESS).check()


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
    (the sector sonoff_identity.py keeps); `settings`, all Sonoff's layout
    keeps in front of its boot selection (from Layout.low: the settings, and on a BASICR4 the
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
        Plan(name=names[0], title=title, table_sha256=sha256(tasmota_table),
             steps=[*head, *first], blobs=app_blobs).check(),
        Plan(name=names[1], title=f"{title} and Sonoff's layout", table_sha256=sha256(tasmota_table),
             steps=[*rest, *needs, *last, Write("otadata", layout.otadata, whole=True),
                    Write("table", TABLE_ADDRESS, whole=True)],
             blobs={name: data for name, data in blobs.items() if name != "identity"},
             new_table_at=TABLE_ADDRESS).check(),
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
    helper restarts into the safeboot once it verifies (platform_espidf.c's
    plat_next_start)."""
    if not tasmota_layout(tasmota_table):
        raise PlanError("that is not a Tasmota layout a move goes from")
    if len(settings) != TASMOTA_NVS_SIZE:
        raise PlanError("Tasmota's settings are not the size of its NVS")
    if TASMOTA_SAFEBOOT + len(padded(safeboot)) > TASMOTA_APP0:
        raise PlanError("Safeboot does not fit in front of Tasmota's app")
    first, last, blobs = app_steps("safeboot", safeboot, TASMOTA_SAFEBOOT)
    return Plan(name="tasmota", title="Tasmota's safeboot", table_sha256=sha256(tasmota_table),
                steps=[*first, Write("settings", TASMOTA_NVS), *last, Erase(TASMOTA_OTADATA, OTADATA_SIZE)],
                blobs={**blobs, "settings": settings}).check()


def download_slot(name: str, title: str, image: bytes, slot: tuple[int, int], table_sha256: str, *,
                  installable: Callable[[str, bytes], None], flash_size: int = FLASH_SIZE) -> Plan:
    """A device's next firmware, `image`, written into the slot its loader
    starts or installs it from: `slot` being where that begins and where
    what the image may not reach begins (the run's record past it, on
    Beken), complete last (app_steps): the header's sector cleared first and
    written last. That write is the one that makes the device start it
    (commits_at), so the helper hashes the rest again before it. Nothing
    else is written. Each family checks its image first as its own loader
    will (`installable`, raising PlanError, never left out), as one refused
    there would sit in the slot: on Beken, routes/beken/images.installable,
    the image whole as the bootloader installs it from the download slot,
    which alone writes the app partition."""
    installable(title, image)
    start, end = slot
    if start + len(padded(image)) > end:
        raise PlanError(f"{title} does not fit the download slot in front of the run's record")
    first, last, blobs = app_steps(name, image, start)
    return Plan(name=name, title=title, table_sha256=table_sha256, steps=[*first, *last], blobs=blobs,
                commits_at=start, flash_size=flash_size).check()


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
    the helper, in the slot it does not run from; then the boot selection
    set to it. The restart is the caller's.

    Complete last (the module's rule): the first plan clears the app's first
    sector, so the slot holds no app that verifies from there on, and writes
    the first half of the rest; the second writes the rest of it, then all
    Sonoff's firmware needs beside it as the backup has it - its settings and
    any partitions in front of them (the BASICR4's), its PHY data, its own
    partitions behind the app slots (Layout.after_slots, the BASICR4's fctry,
    where Tasmota's filesystem went) and, where its firmware reads its table
    elsewhere (the BASICR4's, at 0xC000, which Tasmota's settings may have
    taken), its table there - and only then the app's first sector, and the
    boot selection. The app is split across two plans (halves). The
    bootloader stays as it is: Sonoff's firmware starts under Sonoff's or
    ESPHome's, and a table at TABLE_ADDRESS stays. A power cut anywhere leaves
    the device starting the firmware it ran, on the same table, or Sonoff's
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
        name="sonoff_app", title="Sonoff's firmware", table_sha256=layout.table_sha256, steps=first_half, blobs={"sonoff": app},
    ).check()
    second = Plan(
        name="sonoff_rest", title="Sonoff's firmware and settings", table_sha256=layout.table_sha256,
        steps=[*second_half, Write("settings", layout.low), Write("phy", layout.phy, whole=True), *behind, *elsewhere,
               *last, select],
        blobs=blobs,
    ).check()
    return [first, second]


def esp8266_selecting(name: str, title: str, at: int, now: bytes, param: bytes, table_sha256: str, *,
                      flash_size: int) -> Plan:
    """The plan that makes `param` an ESP8266's live SDK parameters - its
    first bytes the boot parameter boot.bin starts by - given `now`, the
    parameters as read from `at`: their two copies and the flag sector.
    The copy the flag does not name is written whole, then the flag naming
    it, as the SDK writes them and the helper refuses any other way
    (plat_may_write in firmware/helper/esp8266/main/layout_esp8266.c): its
    first byte 0 names the first copy, anything else the second, and its
    first word is written last, the commit. A cut leaves the choice before or
    the one after, never half of one.

    A plan of its own, made from the parameters as they are once what it
    names is written (esp8266_link): before a write over what is not its
    own, the helper makes its own link the next start (plat_before_write),
    which may make the other copy live, so one read before that write can
    name the copy then live, which the helper refuses."""
    if len(now) != 3 * SECTOR or len(param) != SECTOR:
        raise PlanError("the SDK's parameters are two copies and a flag, a sector each")
    other = 0 if now[2 * SECTOR] != 0 else 1
    flag = bytes([other, 0, 0, 0]).ljust(SECTOR, b"\xff")
    return Plan(name=name, title=title, table_sha256=table_sha256,
                steps=[Write("parameters", at + other * SECTOR, whole=True),
                       Write("parameter_flag", at + 2 * SECTOR, whole=True)],
                blobs={"parameters": param, "parameter_flag": flag}, commits_at=at + 2 * SECTOR,
                flash_size=flash_size).check()


def esp8266_link(name: str, title: str, image: bytes, link: int, end: int, table_sha256: str, *,
                 installable: Callable[[str, bytes], None], wifi: tuple[int, bytes] | None = None,
                 flash_size: int) -> Plan:
    """A link of the ESP8266 helper, `image`, written at `link` by the helper
    running from another, complete last (app_steps): its first sector
    cleared first and written last, the commit, before which the helper
    hashes the rest again; the Wi-Fi sector it joins with before it where
    one is given (`wifi`: where, and its bytes, as
    helper_protocol.wifi_sector makes them). Nothing here makes the device
    start it: esp8266_selecting does that after, from the parameters as this
    plan leaves them. `end` is where what the image may not reach begins;
    `installable` checks the image as boot.bin will (raising PlanError). The
    restart into it is the caller's (POST /restart?into=)."""
    installable(title, image)
    if link + len(padded(image)) > end:
        raise PlanError(f"{title} does not fit at 0x{link:x}, in front of 0x{end:x}")
    first, last, blobs = app_steps(name, image, link)
    head: list = []
    if wifi is not None:
        head, blobs["wifi"] = [Write("wifi", wifi[0], whole=True)], wifi[1]
    return Plan(name=name, title=title, table_sha256=table_sha256, steps=[*head, *first, *last],
                blobs=blobs, commits_at=link, flash_size=flash_size).check()


# An Arduino image's magic (esptool's ESP_IMAGE_MAGIC), which eboot's sector
# and the app behind it each start with.
E9 = 0xE9


def eboot_then_app(title: str, image: bytes) -> None:
    """`image` as Arduino's eboot runs one written raw (Tasmota's
    tasmota.bin, ESPHome's firmware.bin): eboot's sector, then an app at
    0x1000, as esp8266_image.eboot_then_app reads them. PlanError otherwise:
    written, eboot would start nothing."""
    if not esp8266_image.eboot_then_app(image):
        raise PlanError(f"{title} is not eboot's sector then an app at 0x{SECTOR:x}")


def esp8266_eboot_image(name: str, title: str, image: bytes, settings: bytes | None, settings_at: int | None,
                        end: int, table_sha256: str, *, flash_size: int, clear: tuple[int, ...] = (),
                        parameters: tuple[int, bytes] | None = None) -> Plan:
    """Firmware an ESP8266 runs under Arduino's eboot, `image`, as it is
    published to be written raw (Tasmota's tasmota.bin): eboot's sector,
    then the app from 0x1000, which eboot starts; written by the helper
    running from a link at or past `end`, which it must end before, with the
    settings it starts on, a sector at `settings_at`. Complete last, twice
    over: the app as app_steps writes one, its first sector cleared first
    and written after its settings; then sector 0, eboot, last of all and
    whole, its first bytes last (plat_write_last in
    firmware/helper/esp8266/main/layout_esp8266.c). That is the commit, the
    table made new (commits_at, new_table_at): until it, Sonoff's boot.bin
    starts the helper the boot parameter names, whatever is half written
    below it; after it, eboot starts the app, which is whole by then. The
    restart is the caller's (POST /restart, on the new table). Each sector
    of `clear` is erased first: a record the firmware would read in place of
    `settings`. Without `settings`, none is written: ESPHome's are its
    preferences, its Wi-Fi in its image (imprint.py), given only to keep
    the device's Sonoff identity (esp8266_identity.esphome_settings).
    `parameters`, where given, is where the firmware's SDK looks for its own
    and what is written there (routes/esp8266/helper.sdk_parameters)."""
    eboot_then_app(title, image)
    if len(padded(image)) > end:
        raise PlanError(f"{title} ends at 0x{len(padded(image)):x}, past 0x{end:x}, where the helper runs")
    if settings is not None and len(settings) != SECTOR:
        raise PlanError(f"{title}'s settings are not one sector")
    first, last, blobs = app_steps(name, image[SECTOR:], SECTOR)
    written = [] if settings is None else [Write("settings", settings_at, whole=True)]
    if parameters is not None:
        written.append(Write("parameters", parameters[0]))
    return Plan(name=name, title=title, table_sha256=table_sha256,
                steps=[*(Erase(at, SECTOR) for at in clear), *first, *written, *last, Write("eboot", 0, whole=True)],
                blobs={**blobs, **({} if settings is None else {"settings": settings}),
                       **({} if parameters is None else {"parameters": parameters[1]}), "eboot": image[:SECTOR]},
                commits_at=0, new_table_at=0, flash_size=flash_size).check()


def esp8266_restore(name: str, title: str, backup: bytes, ranges: list[tuple[int, int]], head_at: int,
                    table_sha256: str, *, flash_size: int) -> Plan:
    """An ESP8266's own backup written back over `ranges` (start, end), by the
    helper running from a link none of them reaches: what Sonoff's firmware
    needs, its app in the slot whose first sector is `head_at` complete
    last (app_steps' rule: that sector cleared first and written once all
    the rest is), its commit. The helper sends only what is not right yet.
    Neither sector 0 nor the SDK's parameters are among `ranges`: each is a
    plan of its own (esp8266_boot_bin, esp8266_selecting), as each decides
    what starts."""
    if len(backup) != flash_size:
        raise PlanError(f"{title}: the backup is not the whole flash")
    if not any(start <= head_at < end for start, end in ranges):
        raise PlanError(f"{title}: its app's first sector at 0x{head_at:x} is not written back")
    steps: list = [Erase(head_at, SECTOR)]
    for start, end in ranges:
        if start < SECTOR or end > flash_size or start % SECTOR or end % SECTOR or start >= end:
            raise PlanError(f"{title}: 0x{start:x} to 0x{end:x} is not whole sectors past sector 0")
        for low, high in ((start, min(end, head_at)), (max(start, head_at + SECTOR), end)):
            if low < high:
                steps.append(Write("backup", low, low, high - low))
    steps.append(Write(head(name), head_at))
    return Plan(name=name, title=title, table_sha256=table_sha256, steps=steps,
                blobs={"backup": backup, head(name): backup[head_at:head_at + SECTOR]}, commits_at=head_at,
                flash_size=flash_size).check()


def esp8266_boot_bin(name: str, title: str, sector0: bytes, table_sha256: str, *, flash_size: int) -> Plan:
    """An ESP8266's sector 0 written whole, its first bytes last
    (plat_write_last): Sonoff's boot.bin back from its backup over eboot,
    the table made new. Until it, eboot starts what is at 0x1000; after it,
    boot.bin starts what the boot parameter names. The brick window: a power
    cut while it is written leaves nothing that starts."""
    if len(sector0) != SECTOR or sector0[0] != E9:
        raise PlanError(f"{title} is not a loader's sector")
    return Plan(name=name, title=title, table_sha256=table_sha256, steps=[Write(name, 0, whole=True)],
                blobs={name: sector0}, commits_at=0, new_table_at=0, flash_size=flash_size).check()
