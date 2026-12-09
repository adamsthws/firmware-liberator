"""This project's ESPHome on an ESP8266, from the installer where L1 left it
(routes/esp8266/helper.py): its image checked first, while nothing is
written - its own checks, that it ends below every link it may be written
from, and that it leaves room for its own update (A5); written raw by the
installer with the network the installer joined written into it, eboot last
of all (I1); then started and found on the Wi-Fi as on every Espressif
device (I2, routes/espressif/arrived.py).

ESPHome's image is Arduino's firmware.bin, eboot in its first sector and the
app from 0x1000, as Tasmota's tasmota.bin is, so it is written by the same
plan (plans.esp8266_eboot_image) the same way: the app complete last, sector
0 last of all - the one window in which a power cut leaves nothing that
starts. Its Wi-Fi is written into the image, as on every Espressif device
(imprint.py, devices/shared-esphome/wifi-esp32.yaml), not into a settings
record as Tasmota's; its preferences' sector is written only to keep the
device's Sonoff identity at its end (helper.identity_kept).

Where from (ROUTES): the installer's high link, which boot.bin reached in
its enhanced mode; or, where L1 left the installer in a user slot (option
A: a boot.bin the probe was not run on, or one it fell back from), user2,
below which ESPHome ends, as Tasmota lite is written from there. The
installer in user1 is in ESPHome's way, written from sector 0: it moves to
user2 first, in the normal mode every boot.bin reads, as on the way to
Tasmota lite (helper.into_user2). There is no ESPHome lite: an image that
does not end below user2 - the lower of the two links, L1 not having chosen
yet - or would leave its own update too little room, is refused at A5,
before the installer is even sent.
"""

from __future__ import annotations

from typing import Any, TYPE_CHECKING

from tools.autoflash import esphome, helper_protocol, imprint, kinds, output, plans
from tools.autoflash.errors import Abort
from tools.autoflash.routes import helper_steps
from tools.autoflash.routes.esp8266 import helper, images
from tools.autoflash.routes.espressif import images as espressif_images
from tools.autoflash.routes.esp8266.helper import reach
from tools.autoflash.routes.helper_steps import facts, found_running, said_cut_off
from tools.espressif import esp8266_boot, esp8266_identity

if TYPE_CHECKING:
    from tools.autoflash.context import Context

# The run's record of where ESPHome was written from, one of ROUTES (None
# until I1 knows), and how much room it left in front of that link - at A5,
# in front of user2, the lower of the two - for its report
# (report_data.esp8266_esphome): negative where it ends past it, and was
# refused.
ROOM = "esp8266_esphome"
# The installer's high link, or user2 (option A).
ROUTES = ("high", "user2")
# Where ESPHome's own update is staged, by the flash's size: in front of its
# linker script's _FS_start, from the top down, the update's length rounded
# up to a sector (components/ota/ota_backend_esp8266.cpp, begin), refused
# by it where that would reach into the app it runs, rounded up too. On
# 1 MB, eagle.flash.1m.ld, no filesystem: 0xFB000, its settings' sector,
# then the radio's calibration and the SDK's parameters
# (devices/sonoff-s20/research.md#esphome-in-the-flash). So the flash in
# front of 0xFB000 must hold the app and an update of the same size, which
# is all A5 can know of the next one: a larger one later has that much less.
UPDATE_END = {0x100000: 0xFB000}


def image_of(ctx: Context) -> bytes:
    """The ESPHome the run installs, its placeholders untouched: the person's
    own (--esphome), else the one this project publishes for the device,
    each checked as eboot will start it (espressif_images.check_app)."""
    kind = kinds.of_run(ctx.state)
    try:
        if ctx.esphome_firmware:
            image = ctx.esphome_firmware.read_bytes()
            espressif_images.check_app(image, ctx.esphome_firmware.name, espressif_images.chip_of(kind))
            return image
        return espressif_images.published_image(kind)
    except (espressif_images.ImageError, OSError) as exc:
        raise Abort(f"the ESPHome image cannot be used: {exc}. Nothing has been written") from exc


def update_span(flash_size: int, upload_size: int) -> tuple[int, int]:
    """Where ESPHome on an ESP8266 of `flash_size` bytes of flash stages an
    update of `upload_size` bytes, (start, end): the sectors in front of
    UPDATE_END that hold it. Abort where no place is known for it."""
    if flash_size not in UPDATE_END:
        raise Abort(f"ESPHome's own update has no known place on a {flash_size // 1024} KB ESP8266. Nothing has "
                    "been written", failure="preparation")
    end = UPDATE_END[flash_size]
    return end - len(plans.padded(b"\0" * upload_size)), end


def update_room(size: int, image: bytes) -> int:
    """How many bytes ESPHome's own update, the size of `image`, would leave
    spare between it (update_span) and the app it runs on an ESP8266 of
    `size` bytes of flash, written whole sectors: negative where it would
    not fit. Abort where no place is known for it."""
    return update_span(size, len(image))[0] - len(plans.padded(image))


def lowest_link(found: images.Build) -> tuple[int, str]:
    """The lower of the links ESPHome may be written from, user2's start or
    the installer's high link, and its name: what it must end below while
    L1 has not chosen."""
    return min((found.links[images.USER2].at, "user2's start"),
               (found.links[images.HIGH].at, "the installer's high link"))


def room_left(ctx: Context, image: bytes, route: str | None, link: int) -> int:
    """How many bytes in front of `link` ESPHome ends, written whole sectors
    from 0 (negative past it), kept for the report with the route, where it
    is known."""
    room = link - len(plans.padded(image))
    ctx.state.set_input(ROOM, {"route": route, "room": room})
    return room


def step_files(ctx: Context) -> dict[str, Any]:
    """A5 - ESPHome's image checked before anything is written: ending below
    user2's start, or the high link were it lower, the links ESPHome may be
    written from, which L1 chooses only once the installer runs; and leaving
    room in front of 0xFB000 for an update of its own of the same size
    (update_room). One that does not is refused while the device still runs
    its Sonoff firmware."""
    image = image_of(ctx)
    layout = helper.layout_of(ctx)
    link, name = lowest_link(images.build(layout))
    room = room_left(ctx, image, None, link)
    if room < 0:
        raise Abort(f"the ESPHome image ({len(image):,} bytes) ends {-room:,} bytes past {name} at 0x{link:x}, "
                    "where it may be written from, so it cannot be installed on this device. Nothing has been "
                    "written", failure="preparation")
    spare = update_room(layout.size, image)
    if spare < 0:
        end = UPDATE_END[layout.size]
        raise Abort(f"the ESPHome image ({len(image):,} bytes) leaves its own update too little room: one the same "
                    f"size, staged in front of 0x{end:x}, would reach {-spare:,} bytes into it, so it cannot be "
                    "installed on this device. Nothing has been written", failure="preparation")
    output.say(f"    ESPHome for the ESP8266: {len(image):,} bytes, {room:,} bytes in front of {name}, "
               f"{spare:,} spare beside an update of its own.")
    return {"size": len(image), "room": room}


def esphome_plan(image: bytes, wifi: tuple[str, str], settings: bytes | None, link: int, table_sha256: str,
                 layout: esp8266_boot.Layout) -> plans.Plan:
    """The plan I1 writes ESPHome by: `image` with the network `wifi` (its
    name and password) written into it (imprint.py), below the installer's
    `link`, with `settings`, where given, at the sector that keeps the
    device's Sonoff identity, on a device laid out as `layout` whose table
    is `table_sha256` (plans.esp8266_eboot_image). ImprintError or PlanError
    where it cannot be written."""
    return plans.esp8266_eboot_image("esphome", "ESPHome", imprint.imprint(image, *wifi), settings,
                                     esp8266_identity.SETTINGS_AT, link, table_sha256, flash_size=layout.size)


@said_cut_off
def step_write(ctx: Context) -> dict[str, Any]:
    """I1 - ESPHome written by the installer from the link L1 left it at, its
    high link or user2 (ROUTES; from user1 it moves to user2 first,
    helper.into_user2), the network the installer joined written into it
    (helper.joined_wifi, imprint.py), the device's Sonoff identity kept at
    the end of its preferences (helper.identity_kept): the app complete
    last and eboot's sector 0 last of all (plans.esp8266_eboot_image), the
    run's record
    complete, then the installer's restart, after which eboot starts
    ESPHome. Done again before that sector, it writes only what is not right
    yet; once ESPHome answers, nothing. Nothing is written over Sonoff's
    firmware, nor the installer moved, without the backup, or the person's
    choice to go without one."""
    if found_running(ctx, esphome.is_esphome):
        output.say("The device already runs ESPHome; there is nothing to install again.")
        return {"already_installed": True}
    if not helper.backed_up_or_waived(ctx):
        raise helper.stopped_without_backup(ctx)
    found = images.build(helper.layout_of(ctx))
    high = found.links[images.HIGH].at
    installer = reach(ctx)
    info = installer.info()
    running = helper_protocol.slot_address(info)
    planned = (ctx.state.input(helper.BOOT) or {}).get("plan")
    links = (high, esp8266_boot.USER1, found.links[images.USER2].at)
    if (planned == "high") != (running == high) or running not in links:
        raise Abort(f"the device is not laid out as this tool expects: the installer runs from "
                    f"{helper.link_name(info)}, which ESPHome is not written from. Nothing of ESPHome has been "
                    "written: run this again with --new")
    if running == esp8266_boot.USER1:
        installer = helper.into_user2(ctx, installer, info, found, "ESPHome")
        info = installer.info()
        running = helper_protocol.slot_address(info)
    route = "high" if running == high else "user2"
    where = "the installer's high link" if route == "high" else "user2, where the installer runs"
    image = image_of(ctx)
    if room_left(ctx, image, route, running) < 0:
        raise Abort(f"the ESPHome image ends past {where}. Nothing of it has been written", failure="preparation")
    found, kept = helper.identity_kept(ctx, installer)
    try:
        wifi = helper.joined_wifi(ctx, installer, info)
        settings = None if found is None else esp8266_identity.esphome_settings(
            found, kinds.of_run(ctx.state).esphome_saved_entities)
        plan = esphome_plan(image, wifi, settings, running, facts(info)[2], helper.layout_of(ctx))
    except (imprint.ImprintError, plans.PlanError, esp8266_identity.IdentityError) as exc:
        raise Abort(f"ESPHome cannot be written: {exc}. Nothing of it has been written",
                    failure="preparation") from exc
    name = ctx.esphome_firmware.name if ctx.esphome_firmware else espressif_images.image_file(
        kinds.of_run(ctx.state)).name
    output.say(f"    {name}, with your Wi-Fi written in (in memory only), from {where}.")
    done = helper_steps.install(ctx, installer, plan, "esphome", "ESPHome")
    return {**done, "image": name, "size": len(image), "route": route, **kept}
