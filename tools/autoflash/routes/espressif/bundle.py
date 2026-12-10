"""The firmware bundle: the pinned official Tasmota files
(tools/espressif/tasmota_release.py), checked before a run starts and built
again when this version cannot use the one there.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, TYPE_CHECKING

from tools.autoflash import hostsys, kinds, output, prompts, records, run_record, runs, safety_locks
from tools.espressif import chips
from tools.autoflash.errors import Abort
from tools.autoflash.runs import ROOT
from tools.espressif.tasmota_release import BundleError, build_official, earlier_release, load_manifest
from tools.espressif.tasmota_release import validate_official

if TYPE_CHECKING:
    from tools.autoflash.context import Context


DEFAULT_MANIFEST = Path("captures/safeboot-recovery-migration/manifest.json")


def manifest_of(chip: chips.Chip) -> Path:
    """Where the bundle for a device of `chip` goes."""
    return (records.CAPTURES / chip.bundle / "manifest.json").resolve()


def default_manifest(ctx: Context) -> Path:
    """Where the bundle for this run's device's chip goes, unless --manifest said."""
    return manifest_of(chips.of(kinds.of_run(ctx.state).chip))


def step_check(ctx: Context) -> dict[str, Any]:
    """A5 - offline preconditions, building the bundle if there is none;
    and on a move to Sonoff's firmware with no backup on this computer,
    Sonoff's firmware fetched and checked before the move sends the helper
    (sonoff.firmware_to_hand), or on a run begun on the installer, fetched
    before it is reached (sonoff.fetched_first). Writes nothing to the
    device."""
    try:
        manifest = validate_official(ctx.manifest_path, current_only=True)
    except ValueError as exc:
        if ctx.manifest_path != default_manifest(ctx):
            raise Abort(f"the bundle at {ctx.manifest_path} cannot be used: {exc}") from exc
        manifest = make_bundle(ctx, problem=None if not ctx.manifest_path.exists() else str(exc))
    else:
        output.say("bundle and pinned artifacts: OK")

    problems = hostsys.check_sha256sums(ROOT / "artifacts" / "SHA256SUMS")
    if problems:
        raise Abort("this project's firmware files do not check out (" + "; ".join(problems)
                    + "): update the tool, or download it again")
    output.say("published artifact checksums: OK")

    safety_locks.restore_left_locks(ROOT)
    for lock in safety_locks.NAMES:
        if not safety_locks.in_place(ROOT, lock):
            raise Abort(f"{lock} is not in place; refusing to start from an unsafe state")
    output.say("safety lock in place")

    mac = ctx.state.input("device_mac")
    backed_up = bool(mac and records.find_backup(mac))
    from tools.autoflash.routes import source   # it reads the routes, which build on this module
    from tools.autoflash.routes.espressif import sonoff   # it builds on the route's modules
    if runs.run_firmware(ctx.state) == "sonoff" and runs.run_source(ctx.state) in run_record.MOVED_FROM \
            and not backed_up:
        sonoff.firmware_to_hand(ctx)
    elif source.fetches_first(ctx, backed_up):
        sonoff.fetched_first(ctx)
    return {"mode": manifest.get("migration_mode", "official")}


# The startup firmware a release before 4.0.0 kept in the bundle, your Wi-Fi
# password written into it, before it kept that copy in memory only.
EARLIER_STARTUP_FIRMWARE = "{prefix}-safeboot-recovery.bin"


def forget_earlier_startup_firmware() -> bool:
    """Delete the startup firmware an earlier release left in either chip's
    bundle, with the Wi-Fi password written in; True if there was one."""
    found = False
    for chip in chips.ALL:
        path = chip.bundle_file(EARLIER_STARTUP_FIRMWARE.format(prefix=chip.tasmota_prefix))
        if path.exists():
            path.unlink()
            found = True
    return found


def make_bundle(ctx: Context, problem: str | None) -> dict[str, Any]:
    """Build the bundle in place.  Asks nothing."""
    prompts.section("Prepare the firmware bundle", quiet=True, body=[
        *(["The existing bundle cannot be used:", f"  {problem}", ""] if problem else []),
        "This downloads the official Tasmota files and checks each one against",
        "its pinned fingerprint. It is done once; later devices reuse it.",
    ])
    try:
        build_official(output=ctx.manifest_path.parent, chip=chips.of(kinds.of_run(ctx.state).chip),
                       release=release_on_the_device(ctx))
    except BundleError as exc:
        raise Abort(f"the firmware bundle could not be prepared: {exc}") from exc
    output.say("Bundle ready.")
    return validate_official(ctx.manifest_path, current_only=False)


def make_bundle_of_this_release(ctx: Context) -> bool:
    """The bundle built again of the release this version pins, for a device
    that finished a conversion on an earlier one and is updated from it
    (tasmota.prepare_update).  False, the bundle as it was, when it cannot
    be: the conversion is done whatever this finds."""
    try:
        build_official(output=ctx.manifest_path.parent, chip=chips.of(kinds.of_run(ctx.state).chip))
    except (BundleError, OSError) as exc:
        output.say(f"This release's Tasmota could not be fetched, so the device is left on its own: {exc}")
        return False
    return True


def release_on_the_device(ctx: Context) -> dict[str, Any] | None:
    """The official release pinned before whose app a run past F2 put on the
    device, as the bundle that installed it holds it; None for the one pinned
    now, or before F2. A bundle built again must be of that release: its
    files are H1's check."""
    if not ctx.state.is_done("F2"):
        return None
    try:
        return earlier_release(load_manifest(ctx.manifest_path))
    except (ValueError, OSError):
        return None


def bundle_of_the_release_running(ctx: Context, version: str) -> None:
    """Official Tasmota found on the device at F2 already, `version` its own
    word for it: where that is a release pinned before - a run taken on with
    --new from one an earlier version left past its F2 - the bundle built
    again of that release, as release_on_the_device keeps one for a run
    carried on, so that H1's check is that release's; the
    device is updated after (runner.bring_up_to_date). Not a bundle of the
    person's own (--manifest)."""
    chip = chips.of(kinds.of_run(ctx.state).chip)
    earlier = next((release for release in chip.pin("tasmota").get("earlier", [])
                    if version.split("(")[0] == release["version"]), None)
    if earlier is None or ctx.manifest_path != default_manifest(ctx):
        return
    try:
        if earlier_release(load_manifest(ctx.manifest_path)) == earlier:
            return
    except (ValueError, OSError):
        pass
    try:
        build_official(output=ctx.manifest_path.parent, chip=chip, release=earlier)
    except (BundleError, OSError) as exc:
        raise Abort(f"the files of Tasmota {earlier['version']}, which the device runs, could not be "
                    f"fetched: {exc}") from exc


def bundle_of_this_version(ctx: Context) -> None:
    """A run carried on past A5 has its bundle checked, as A5 checks it, and
    built again if this version cannot use it: one an earlier version made
    before the firmware the tool installs changed (docs/updating-firmware.md).
    Until F2, nothing on the device depends on it. From F2 the device runs
    the official app the bundle holds, and H1's check must be that
    release's: a bundle of a release pinned before is kept, or built again
    of it (release_on_the_device), and the device ends on it."""
    if not ctx.state.is_done("A5") or ctx.manifest_path != default_manifest(ctx):
        return
    try:
        validate_official(ctx.manifest_path, current_only=not ctx.state.is_done("F2"))
    except (ValueError, OSError) as exc:
        make_bundle(ctx, problem=str(exc))
