"""Official Tasmota on an ESP8266, from the installer where L1 left it
(routes/esp8266/helper.py): its files fetched and checked first (A5);
written raw by the installer, eboot last of all (W1); started, and on the
way through lite, its own update to the full build (W2); then set up as
every Tasmota the tool installs is (F4, routes/espressif/tasmota.py).

Tasmota is published to be written raw on an ESP8266: tasmota.bin is
Arduino's eboot in its first sector, then the app from 0x1000, which eboot
starts. So the installer writes it below the link it runs from, the app
complete last and sector 0 - until then Sonoff's boot.bin, after it eboot -
last of all (plans.esp8266_eboot_image). Two ways, by where the installer
is and how big the full build is (route_for):

- **direct** (C1): the installer at its high link, which boot.bin reached
  in its enhanced mode, and the full build ending below it: written whole.
- **via-lite** (option A): anywhere else - a boot.bin the probe was not run
  on, which left the installer in its user slot, or a full build grown past
  the high link - tasmota-lite.bin, which ends below user2, is written
  instead; lite then takes the full build, compressed, as its own update,
  once its quick-power-cycle erase has passed (esp8266_tasmota.update_wait).
  The installer in user1 (a device Sonoff's own update left running from
  user2, or a probe boot.bin fell back from) is in lite's way: it moves to
  user2 first, in the normal mode every boot.bin reads, over Sonoff's
  firmware there, which the backup holds.

A power cut bricks the device in one short window either way: from sector
0's erase to its last write, at the end of W1, nothing starts. Option A has
a second: lite's own update ends in eboot's copy of the full build over
0x0..0xA3000, inflated as it goes, which erases sector 0 first and keeps its
command in RTC memory - a cut in those seconds takes the command with it,
and what is left starts nothing (docs/espressif-research.md, the power-cut
table). Lite is given SetOption65 (settings_record), so its quick-power-cycle
erase, inside where the update is staged, never runs; F4 (step_configure)
puts Tasmota's default back on the full build.

Which way a run went, and why, goes into its report (ROUTE): a full build
outgrowing the high link shows there before anyone's device needs it.
"""

from __future__ import annotations

import time
from typing import Any, Callable, TYPE_CHECKING

from tools.autoflash import (device as tasmota_device, errors, helper_protocol, join, names, output, plans, prompts,
                             setup_network, tasmota_settings)
from tools.autoflash.errors import Abort, StoppedPartWay
from tools.autoflash.helper_protocol import Helper
from tools.autoflash.routes import helper_steps, resend
from tools.autoflash.routes.esp8266 import helper, identity, images
from tools.autoflash.routes.espressif import helper as espressif_helper, tasmota as espressif_tasmota
from tools.autoflash.routes.esp8266.helper import reach
from tools.autoflash.routes.helper_steps import facts, found_running, said_cut_off
from tools.autoflash.runs import ROOT
from tools.espressif import chips, esp8266_boot, esp8266_identity, esp8266_seal, esp8266_tasmota, tasmota_release
from tools.espressif.sonoff_identity import Identity, IdentityError

if TYPE_CHECKING:
    from tools.autoflash.context import Context

SECTOR = plans.SECTOR
CHIP = chips.ESP8266
# The run's record of which way Tasmota went on, for its report
# (report_data.esp8266_tasmota): the route, one of ROUTES; why, one of
# REASONS; and how far in front of the installer's high link the full build
# ends (negative where it runs past it).
ROUTE = "esp8266_tasmota"
ROUTES = ("direct", "via-lite")
REASONS = {
    # The installer at its high link, the full build ending below it.
    "fits": "the full build fits below the installer's high link",
    # L1 left the installer where Sonoff's updater put it (option A).
    "option-a": "the installer is not at its high link (option A)",
    # The full build ends past the high link: the high link is the build's to
    # move down, the helper's to shrink, before every run goes this way.
    "outgrown": "the full build ends past the installer's high link",
}


def route_for(plan: str | None, full: int, high: int) -> tuple[str, str]:
    """Which way Tasmota goes on, one of ROUTES, and why, one of REASONS:
    direct only from the high link (`plan`, L1's, "high"), the full build
    (`full` bytes, written whole sectors from 0) ending by it (`high`)."""
    if plan != "high":
        return "via-lite", "option-a"
    if len(plans.padded(b"\0" * full)) > high:
        return "via-lite", "outgrown"
    return "direct", "fits"


# What W1 writes on each route: the full build directly, else lite (its
# file's key in tasmota_release.ESP8266_FILES), and what it is called.
WRITTEN = {"direct": ("app", "official Tasmota"), "via-lite": ("lite", "official Tasmota lite")}


def tasmota_plan(route: str, image: bytes, settings: bytes, link: int, table_sha256: str,
                 layout: esp8266_boot.Layout, clear: tuple[int, ...] = (),
                 parameters: tuple[int, bytes] | None = None) -> plans.Plan:
    """The plan W1 writes Tasmota by on `route` (one of ROUTES): `image`, the
    file WRITTEN names for it, below the installer's `link`, with the
    settings record it starts on at Tasmota's settings place, the sectors
    `clear` names cleared first, its SDK's `parameters` where it needs them
    (helper.sdk_parameters), on a device laid out as `layout` whose
    table is `table_sha256` (plans.esp8266_eboot_image). PlanError where it
    cannot be written."""
    return plans.esp8266_eboot_image("tasmota", WRITTEN[route][1], image, settings,
                                     tasmota_release.ESP8266_SETTINGS_AT, link, table_sha256,
                                     flash_size=layout.size, clear=clear, parameters=parameters)


def official(name: str) -> bytes:
    """One of official Tasmota's ESP8266 files of the release pinned
    (tasmota_release.ESP8266_FILES' keys), fetched and checked
    (tasmota_release.pinned_file)."""
    try:
        return tasmota_release.pinned_file(CHIP, name)
    except tasmota_release.BundleError as exc:
        raise Abort(f"official Tasmota's files could not be fetched: {exc}. Nothing more has been written") from exc


def step_files(ctx: Context) -> dict[str, Any]:
    """A5 - official Tasmota's ESP8266 files of the release pinned, each
    fetched into the ESP8266's bundle folder and checked, and its settings
    template, before anything is written: a run that cannot have them stops
    while the device still runs its Sonoff firmware."""
    sizes = {name: len(official(name)) for name in tasmota_release.ESP8266_FILES}
    template, reason = tasmota_settings.load_template(ROOT, CHIP)
    if template is None:
        raise Abort(f"Tasmota's settings cannot be prepared: {reason}. Nothing has been written")
    output.say(f"    Official Tasmota {tasmota_release.tasmota_pin(CHIP)['version']} for the ESP8266: "
               + ", ".join(f"{tasmota_release.ESP8266_FILES[name]} {size:,} bytes" for name, size in sizes.items())
               + ", each as pinned.")
    return {"sizes": sizes}


def tasmota_at(host: str) -> bool:
    """Whether Tasmota answers at `host`: its own page, not the installer's."""
    return setup_network.is_tasmota_page(setup_network.page(host, timeout=3.0))


@said_cut_off
def step_write(ctx: Context) -> dict[str, Any]:
    """W1 - official Tasmota written by the installer below the link it runs
    from (route_for: the full build from the high link, else lite), with
    the settings it starts on - the network the installer joined, as every
    final firmware the tool installs is given, the name every firmware part
    way goes by, its radio kept awake, the device's Sonoff identity as its
    Rule3 (helper.identity_kept), and for lite SetOption65 - at
    Tasmota's settings place, any record an earlier Tasmota left where
    Tasmota would read it instead cleared first (stale_settings); the
    app complete last and eboot's sector 0 last of all
    (plans.esp8266_eboot_image), the run's record complete, then the
    installer's restart, after which eboot starts Tasmota. Done again
    before that sector, it writes only what is not right yet; once Tasmota
    answers, nothing. Nothing is written over Sonoff's firmware without the
    backup, or the person's choice to go without one."""
    if found_running(ctx, tasmota_at):
        output.say("The device already runs Tasmota; there is nothing to write again.")
        return {"already_written": True}
    if not helper.backed_up_or_waived(ctx):
        raise helper.stopped_without_backup(ctx)
    found = images.build(helper.layout_of(ctx))
    high = found.links[images.HIGH].at
    full = official("app")
    route, reason = route_for((ctx.state.input(helper.BOOT) or {}).get("plan"), len(full), high)
    room = high - len(plans.padded(full))
    ctx.state.set_input(ROUTE, {"route": route, "reason": reason, "room": room})
    installer = reach(ctx)
    info = installer.info()
    running = helper_protocol.slot_address(info)
    if route == "direct" and running != high:
        raise Abort(f"the device is not laid out as this tool expects: the installer runs from "
                    f"{helper.link_name(info)}, not its high link, which the full Tasmota is written from. Nothing of "
                    "Tasmota has been written: run this again with --new")
    if running == esp8266_boot.USER1:
        installer = helper.into_user2(ctx, installer, info, found, "Tasmota lite")
        info = installer.info()
        running = helper_protocol.slot_address(info)
    file, title = WRITTEN[route]
    image = full if route == "direct" else official(file)
    output.say(f"    {title[0].upper()}{title[1:]}, as {'it fits' if route == 'direct' else 'the route goes'}: "
               f"{REASONS[reason]}.")
    found, kept = helper.identity_kept(ctx, installer)
    stale = stale_settings(installer)
    if stale:
        output.say(f"    Clearing an earlier Tasmota's settings at {', '.join(f'0x{at:x}' for at in stale)}, which "
                   "Tasmota would start on instead.")
    try:
        plan = tasmota_plan(route, image, settings_record(ctx, installer, info, lite=route != "direct",
                                                          identity=found),
                            running, facts(info)[2], helper.layout_of(ctx), clear=stale,
                            parameters=helper.sdk_parameters(ctx, installer))
    except (plans.PlanError, IdentityError) as exc:   # IdentityError: the identity too long for Rule3
        raise Abort(f"{title} cannot be written: {exc}. Nothing of it has been written") from exc
    done = helper_steps.install(ctx, installer, plan, "tasmota", "Tasmota")
    return {**done, "route": route, "reason": reason, "room": room, "image": len(image), **kept}


def settings_record(ctx: Context, installer: Helper, info: dict[str, str], lite: bool = False,
                    identity: Identity | None = None) -> bytes:
    """Tasmota's settings record for the ESP8266, as the Espressif route
    builds it (espressif_helper.tasmota_settings_record), given the network
    the installer joined (helper.joined_wifi): written raw where Tasmota
    reads its settings first, not in an NVS. For `lite`, its quick-power-
    cycle reset off too (tasmota_settings.no_power_cycle_reset), so the erase
    it makes would not take a sector of its own update. With the device's
    Sonoff `identity` as the text of its Rule3, left off
    (esp8266_identity.tasmota_rule), which Tasmota keeps through its updates
    and settings saves, lite's included. Built in memory: it holds the
    password."""
    record = espressif_helper.tasmota_settings_record(ctx, CHIP, helper.joined_wifi(ctx, installer, info))
    if identity is not None:
        record = tasmota_settings.with_crc(esp8266_identity.tasmota_rule(record, identity))
    return tasmota_settings.no_power_cycle_reset(record) if lite else record


# Every sector Tasmota on a 1 MB ESP8266 reads for its settings as it starts
# (SettingsLoad, tasmota_support/settings.ino in 16.0.0): its EEPROM sector,
# ESP8266_SETTINGS_AT, where W1 writes the record, then SETTINGS_LOCATION
# (0xFA000) and the CFG_ROTATES - 1 below it, to 0xF4000. It takes the one
# with the highest save_flag of those it finds whole.
SETTINGS_SLOTS = esp8266_identity.SETTINGS_SECTORS
# What W1 never clears, whatever it holds, a checksum that matches or not:
# the installer's tail (its run's record and Wi-Fi sector, from
# images.RECORD_AT) and Sonoff's chip seal, which binds the backup to its chip
# (esp8266_seal.AT). By address, not by content: a record of this run's that
# happened to pass Tasmota's checksum is still this run's.
NEVER_CLEARED = (*range(images.RECORD_AT, esp8266_seal.AT, SECTOR), esp8266_seal.AT)


def stale_settings(installer: Helper) -> tuple[int, ...]:
    """Where, below the record W1 writes, the flash holds a settings record
    Tasmota takes (tasmota_settings.taken): an earlier Tasmota's, which it
    would start on in place of W1's if its save count were higher. Those
    are cleared in W1's plan; nothing else there is, and never, whatever it
    holds, the installer's tail or the chip seal (NEVER_CLEARED). The
    backup holds all of it."""
    first = SETTINGS_SLOTS[-1]
    found = installer.read_checked(first, SETTINGS_SLOTS[0] + SECTOR - first)
    return tuple(at for at in sorted(SETTINGS_SLOTS[1:])
                 if at not in NEVER_CLEARED and tasmota_settings.taken(found[at - first:at - first + SECTOR]))


# How long Tasmota, its installer restarted, may take to answer on the home
# network: eboot starting it, then its join of the Wi-Fi with the record W1
# wrote, well under a minute in the emulator; and after its own update, the
# copy eboot makes of it first (about 80 sectors) too.
STARTS_WITHIN = 300.0
# Tasmota's build, as its version names it: 16.0.0(release-lite), or the
# full one's 16.0.0(release-tasmota).
LITE, FULL = "lite", "tasmota"
def build_of(ctx: Context) -> str | None:
    """Which official build the device runs (LITE, FULL), by its version;
    None where it answers none of them, or not at all, its address not known included."""
    if not ctx.state.input("device_ip"):
        return None
    try:
        version = ctx.device.firmware_version()
    except (tasmota_device.DeviceError, OSError):
        return None
    _, _, build = version.partition("(release-")
    build = build.partition(")")[0]
    return build if build in (LITE, FULL) else None


def answering(ctx: Context, builds: tuple[str, ...], what: str, still: str | None = None) -> str | None:
    """The build, of `builds`, once the device answers running it on the
    home network (resend.after_send); a Tasmota that raised its own network,
    not joining, given the Wi-Fi there, as F4 gives it
    (join.configure_device_wifi), and looked for again. None where it
    answers running `still`, the build an update was sent to, still,
    resend.STILL_THERE_AFTER on: the update did not take. Neither within
    STARTS_WITHIN, resend.Unseen: the run stops, or, after a send whose
    answer was lost, resend.until_taken restarts the device first."""
    while True:
        try:
            return resend.after_send(ctx, running(ctx, builds, what), STARTS_WITHIN, f"waiting for {what}",
                                     (lambda _address: build_of(ctx) == still) if still else None,
                                     f"{what} did not answer within {STARTS_WITHIN / 60:.0f} minutes")
        except join.OwnNetworkUp as up:
            output.tell(f"    {what} didn't join your Wi-Fi: setting it up via its network.")
            join.configure_device_wifi(ctx, up.network, join.NOT_JOINED)


# How long a device whose own network was seen is given to answer before that
# network is taken for its own: an ESP8266's SDK puts out its default network
# (names.default_network, ESP_ABCDEF) for a moment at every start, before
# Tasmota is on the Wi-Fi, and a computer lists a network for a minute after
# it goes. Seen in the ESP8266 emulator: the full build, started as lite's
# update on the via-lite route, joined the Wi-Fi within 5 s, yet its start's
# network was taken for its own, and the run set it up through a network
# gone at once - as runner.set_up_if_erased once took a Tasmota starting up.
OWN_NETWORK_SETTLE = 60.0


def running(ctx: Context, builds: tuple[str, ...], what: str) -> Callable[[str | None], str | None]:
    """The build of `builds` the device runs where it answers, for
    resend.looked_for; join.OwnNetworkUp where its own network has come up
    instead (join.OwnNetworkWatch), looked for from the first ask - and
    still listed, the device not answering as one of `builds`, once it has
    had OWN_NETWORK_SETTLE to start since it was first seen. Each ask
    returns at once meanwhile, so the look's own deadline and its prompts
    keep their time."""
    watch, began = join.OwnNetworkWatch(names.setup_networks(ctx)), time.monotonic()
    seen: list[float] = []   # when its network was first seen

    def runs(address: str | None) -> str | None:
        if address and (build := build_of(ctx)) in builds:
            return build
        now = time.monotonic()
        if not seen:
            if watch.up(now - began):
                seen.append(now)
            return None
        if not address and (build := build_of(ctx)) in builds:   # not found by its address: asked where it was
            return build
        if now - seen[0] >= OWN_NETWORK_SETTLE and (
                network := prompts.find_ssid(names.setup_networks(ctx), timeout=10)):
            raise join.OwnNetworkUp(what, network)
        return None
    return runs


# Until arendst/Tasmota#25369 is in the pinned tasmota: tools/repo/upstream_integration/tasmota_25369_power_cycle_erase.py
# How long until_update_safe waits at most: Tasmota, answering, says an
# uptime past the erase within UPDATE_EARLIEST_UPTIMESEC of the first ask;
# one that says none, or starts again and again, would be waited for forever.
SAFE_WITHIN = 4 * esp8266_tasmota.UPDATE_EARLIEST_UPTIMESEC


def uptime_of(ctx: Context) -> int | None:
    """The uptime Tasmota says, None where it says none or does not answer;
    NeedsPassword where it wants its web password."""
    try:
        return ctx.device.uptime_seconds()
    except tasmota_device.NeedsPassword:
        raise
    except (tasmota_device.DeviceError, OSError):
        return None


def until_update_safe(ctx: Context) -> float:
    """Until Tasmota's quick-power-cycle erase, inside where its update is
    staged, has passed, by the uptime it says (esp8266_tasmota.update_wait;
    none said, the whole wait): how long it waited. Every upload of an
    update to a Tasmota that may have just started waits for it: one staged
    past that sector before the erase comes is copied over the app with the
    sector erased. Not said within SAFE_WITHIN, the run stops, nothing sent."""
    waited = 0.0
    while (left := esp8266_tasmota.update_wait(uptime_of(ctx) or 0)) > 0:
        if waited >= SAFE_WITHIN:
            raise Abort(f"Tasmota did not answer with an uptime past {esp8266_tasmota.UPDATE_EARLIEST_UPTIMESEC}s "
                        f"within {SAFE_WITHIN / 60:.0f} minutes, which an upload to it waits for: nothing was sent "
                        "to it, and running this tool again sends it again")
        output.say(f"    Waiting {left:.0f}s first: Tasmota clears a sector its update is staged over "
                   f"{esp8266_tasmota.TASMOTA_POWER_CYCLE_TIME}s after it starts.")
        time.sleep(left)
        waited += left
    return waited


# Until arendst/Tasmota#25367 is in the pinned tasmota: tools/repo/upstream_integration/tasmota_25367_upload_abort.py
def taker(ctx: Context, name: str, what: str, left: str) -> resend.Taker:
    """Tasmota, `name` ("Tasmota", "Tasmota lite"), as resend.until_taken
    sends `what` to it as its own update (L2's installer, W2's full build),
    saying `left` as the run stops: restarted
    (espressif_tasmota.restart_after_upload) after an upload it refused or
    that was cut - an upload of Tasmota's cut part way leaves the next
    refused, "Not enough space" or "Upload aborted"
    (docs/espressif-research.md); that refusal clears it, and the restart
    makes sure - and answering again (answering_again), the next send
    waiting for its quick-power-cycle erase, as every send does
    (until_update_safe). Safe: Arduino's updater stages an upload above the
    running app and sets eboot's copy only once a whole one is taken, so the
    device, restarted or switched off and on, starts the same Tasmota -
    lite, or the full build.

    The restart itself waits for no erase, nor needs to: it stages nothing,
    and the erase spoils only an update staged past it. Nor does it come
    soon enough after a start to count as a quick one: it follows a send,
    which waited for an uptime past the erase (until_update_safe), and the
    look after it, by when Tasmota has cleared its count of quick restarts
    (BOOT_LOOP_TIME, 10 s)."""
    return resend.Taker(name, what, left, restart=lambda: espressif_tasmota.restart_after_upload(ctx),
                        back=lambda: answering_again(ctx))


def answering_again(ctx: Context) -> bool:
    """Whether Tasmota, restarted, answers again within STARTS_WITHIN."""
    def back(_host: str) -> bool:
        try:
            return ctx.device.uptime_seconds() is not None
        except tasmota_device.NeedsPassword:
            raise   # back, asking for a password: said, not waited out
        except (tasmota_device.DeviceError, OSError):
            return False
    try:
        join.wait_for(ctx, back, "Tasmota", timeout=STARTS_WITHIN)
    except errors.Locked:
        raise   # back, asking for a password: said, not taken for silence
    except Abort:
        return False
    return True


# Said where lite did not take the full build: it stages an update above
# itself, so runs on.
LITE_LEFT = "It keeps running lite, and running this tool again sends it again"


def update_to_full(ctx: Context) -> float:
    """Tasmota lite's own update to the full build: tasmota.bin.gz uploaded
    to its page, as any Tasmota takes an update by hand, once its uptime
    says its quick-power-cycle erase, inside where the update is staged, has
    passed (until_update_safe: the safety net beside the SetOption65 its
    record has), before every send - lite may have just started again, after
    a cut; then the full build answering, eboot having copied it over lite.
    Refused, or cut with lite answering still, lite is restarted (taker)
    and sent it again; not taken - lite answering still - sent it again;
    cut and answering as neither, restarted - switched off and on by the
    person where it does not answer - and looked for again
    (resend.until_taken), as the installer is at L2; refused or not taken on
    the last send, the run stops, lite running as before. How long the first
    send waited."""
    update = official("update")
    output.event("phase", phase="tasmota-update")
    waits: list[float] = []

    def send() -> None:
        waits.append(until_update_safe(ctx))
        output.say("    Uploading the full Tasmota to Tasmota lite, as its own update...")
        ctx.device.upload_image(tasmota_release.ESP8266_FILES["update"], update, timeout=resend.ANSWER_WITHIN)

    resend.until_taken(taker(ctx, "Tasmota lite", "the full Tasmota", LITE_LEFT), send,
                       lambda: answering(ctx, (FULL,), "the full Tasmota", still=LITE))
    return waits[0]


def step_configure(ctx: Context) -> dict[str, Any]:
    """F4 - set up as every Tasmota the tool installs (the Espressif route's
    step_configure), then Tasmota's default quick-power-cycle reset back
    (SetOption65 0), which lite's record turned off (settings_record): the
    full build runs now, its own update done. The Espressif route's F4
    rebuilds Tasmota's settings from its defaults (Reset 4), Rule3 with
    them, so the device's Sonoff identity W1 kept there is read first
    (identity.kept_in_settings) and kept in the run's state (KEPT_IDENTITY)
    before the reset - done again after it, it is read from there, else
    from this computer's latest run of the device that kept it, else from
    the backup on this computer (kept_elsewhere), and kept in the run's
    state so too - and put back after (keep_in_rule), then dropped from the
    state. A read that fails, where neither holds
    it, stops the step before the reset, as it may be the only copy there
    is (kept_before_reset)."""
    kept = kept_before_reset(ctx)
    result = espressif_tasmota.step_configure(ctx)
    answer = command(ctx, f"SetOption65 {POWER_CYCLE_RESET_DEFAULT}", "putting its quick-power-cycle reset back")
    if not isinstance(answer, dict) or answer.get("SetOption65") not in ("OFF", "0", 0):
        raise Abort(f"Tasmota did not take its quick-power-cycle reset back ({answer}); it is safe to do this step "
                    "again")
    kept_in_rule = keep_in_rule(ctx, kept)
    ctx.state.set_input(KEPT_IDENTITY, None)
    return {**result, "power_cycle_reset": "default", **kept_in_rule}


def kept_before_reset(ctx: Context) -> Identity | None:
    """The identity F4 puts back after its Reset 4 (step_configure): what
    Tasmota's Rule3 holds, where it is this device's (identity.its_own),
    else what is kept elsewhere (kept_elsewhere) -
    either kept in the run's state first (KEPT_IDENTITY), so this run holds
    it however often it stops after. Only a read that answered goes on
    with none of them: Abort, safe to do again, where the read failed -
    Tasmota not answering, or two records in Rule3 that differ - and nothing
    else holds the identity, as the reset would erase the only copy."""
    try:
        kept = identity.its_own(ctx, identity.kept_in_settings(ctx))
    except (tasmota_device.DeviceError, OSError, IdentityError, StoppedPartWay) as exc:   # the last: no address
        kept = kept_elsewhere(ctx)
        if kept is None:
            raise Abort(f"Tasmota did not say the device's Sonoff identity its {esp8266_identity.TASMOTA_RULE_NAME} "
                        f"keeps ({exc}), which its settings' reset would erase; nothing has been changed, and it "
                        "is safe to do this step again") from exc
    if kept is None:
        kept = kept_elsewhere(ctx)
    if kept is not None:
        ctx.state.set_input(KEPT_IDENTITY, esp8266_identity.tasmota_text(kept).decode())
    return kept


def kept_elsewhere(ctx: Context) -> Identity | None:
    """The identity F4 kept before a Reset 4 that has since cleared Rule3:
    this run's state (KEPT_IDENTITY, F4 cut off after the reset and done
    again); else the latest of this computer's runs of the device to keep
    it (source.device_runs: a run stopped there, then others begun anew on
    the Tasmota it left without its template, stopped before their own F4
    kept it); else the backup's. None where none holds it."""
    from tools.autoflash.routes import source   # it builds on the families' routes
    found = esp8266_identity.find(str(ctx.state.input(KEPT_IDENTITY) or "").encode())
    for run in () if found else source.device_runs(ctx):
        found = esp8266_identity.find(str(run.input(KEPT_IDENTITY) or "").encode())
        if found:
            break
    return found or identity.from_backup(ctx)


# Where F4 keeps the device's Sonoff identity, as its record, between reading
# it from Rule3 and putting it back after Tasmota's Reset 4 clears it
# (step_configure): on this computer only, as its backup is.
KEPT_IDENTITY = "sonoff_identity_record"


def command(ctx: Context, text: str, what: str) -> Any:
    """Tasmota's answer to `text`; Abort, saying `what` it was for, where it
    does not answer: the step is safe to do again."""
    try:
        return ctx.device.command(text, timeout=espressif_tasmota.SLOW_COMMAND)
    except (tasmota_device.DeviceError, OSError) as exc:
        raise Abort(f"Tasmota has not answered on your Wi-Fi to the command {what} ({exc}); it is safe to do this "
                    "step again") from exc


def keep_in_rule(ctx: Context, kept: Identity | None) -> dict[str, Any]:
    """The device's Sonoff identity `kept` put back as the text of Tasmota's
    Rule3, left off (esp8266_identity.TASMOTA_RULE), and read back; what the
    report says of it. None to keep, nothing is sent."""
    if kept is None:
        return {"identity_kept": False}
    command(ctx, esp8266_identity.tasmota_command(kept), "keeping the device's Sonoff identity")
    try:
        taken = identity.kept_in_settings(ctx) == kept
    except (tasmota_device.DeviceError, OSError, IdentityError):
        taken = False
    if not taken:
        raise Abort(f"Tasmota did not take the device's Sonoff identity as its {esp8266_identity.TASMOTA_RULE_NAME}; "
                    "it is safe to do this step again")
    return {"identity_kept": True}


# Tasmota's own SetOption65, APP_DISABLE_POWERCYCLE in my_user_config.h:
# false, the reset after quick power cycles on.
POWER_CYCLE_RESET_DEFAULT = 0


def step_started(ctx: Context) -> dict[str, Any]:
    """W2 - Tasmota started and on the Wi-Fi; on the way through lite, then its
    own update to the full build (update_to_full). Done again, it finds the
    full build already, or lite, which it updates."""
    started = time.monotonic()
    build = answering(ctx, (LITE, FULL), "Tasmota")
    result: dict[str, Any] = {"seconds": round(time.monotonic() - started, 1), "started": build}
    if build == LITE:
        result["waited"] = update_to_full(ctx)
    output.say(f"    The full Tasmota answered at {ctx.device.host} "
               f"({ctx.device.firmware_version()}).")
    return result

