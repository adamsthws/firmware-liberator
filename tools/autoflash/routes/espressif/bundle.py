"""The firmware bundle: the pinned official Tasmota files, checked before a
run starts and built again when this version cannot use the one there. The
routes from Sonoff's firmware need these alone (OFFICIAL,
tools/espressif/tasmota_release.py); a route through the hub registers the
bundle that adds its interim Tasmota and startup firmware (hub.FULL, in
KINDS), and the run's A5 says which its route takes (KIND_INPUT), so that every
bundle built again later is of the same kind.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, TYPE_CHECKING

from tools.autoflash import hostsys, kinds, output, prompts, records, run_record, runs, safety_locks
from tools.espressif import chips
from tools.autoflash.errors import Abort
from tools.autoflash.runs import ROOT
from tools.espressif.tasmota_release import BundleError, build_official, earlier_release, load_manifest
from tools.espressif.tasmota_release import validate_official

if TYPE_CHECKING:
    from tools.autoflash.context import Context


DEFAULT_MANIFEST = Path("captures/safeboot-recovery-migration/manifest.json")


@dataclass(frozen=True)
class Kind:
    """A kind of bundle: how one is built in a folder (output, release, chip)
    and checked (manifest path, current_only), its manifest returned."""
    build: Callable[[Path, dict[str, Any] | None, chips.Chip], Any]
    validate: Callable[[Path, bool], dict[str, Any]]


OFFICIAL = Kind(build=lambda output, release, chip: build_official(output=output, chip=chip, release=release),
                validate=lambda path, current_only: validate_official(path, current_only=current_only))
# Each kind by its name; the hub adds its own.
KINDS: dict[str, Kind] = {"official": OFFICIAL}
# The run's input naming the kind its route takes, set at A5.
KIND_INPUT = "bundle_kind"


def kind_of(ctx: Context) -> Kind:
    """The kind of bundle the run's route takes (KIND_INPUT): official, unless said."""
    return KINDS[ctx.state.input(KIND_INPUT) or "official"]


def manifest_of(chip: chips.Chip) -> Path:
    """Where the bundle for a device of `chip` goes."""
    return (records.CAPTURES / chip.bundle / "manifest.json").resolve()


def default_manifest(ctx: Context) -> Path:
    """Where the bundle for this run's device's chip goes, unless --manifest said."""
    return manifest_of(chips.of(kinds.of_run(ctx.state).chip))


def step_check(ctx: Context, kind: str = "official") -> dict[str, Any]:
    """A5 - offline preconditions, building the bundle of `kind` (KINDS) if
    there is none; and on a move to Sonoff's firmware with no backup on this
    computer, Sonoff's firmware fetched and checked before the move sends the
    helper (sonoff.firmware_to_hand). Writes nothing to the device."""
    ctx.state.set_input(KIND_INPUT, kind)
    try:
        manifest = kind_of(ctx).validate(ctx.manifest_path, True)
    except ValueError as exc:
        if ctx.manifest_path != default_manifest(ctx):
            raise Abort(f"the bundle at {ctx.manifest_path} cannot be used: {exc}") from exc
        manifest = make_bundle(ctx, problem=None if not ctx.manifest_path.exists() else str(exc))
    else:
        # Nothing is asked about Wi-Fi here: the details are read off the device
        # at E1, and the bundle is rebuilt then if they are for another network.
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
    output.say("both safety locks in place")

    for phase in ("preflight", "stage", "commit", "restore"):
        report = ctx.evidence / f"{phase}-report.json"
        if report.exists():
            output.say(f"note: existing {phase} evidence in {ctx.evidence}")
    mac = ctx.state.input("device_mac")
    if runs.run_firmware(ctx.state) == "sonoff" and runs.run_source(ctx.state) in run_record.MOVED_FROM \
            and not (mac and records.find_backup(mac)):
        from tools.autoflash.routes.espressif import sonoff   # it builds on the route's modules
        sonoff.firmware_to_hand(ctx)
    return {"mode": manifest.get("migration_mode", "official")}


def make_bundle(ctx: Context, problem: str | None) -> dict[str, Any]:
    """Build the bundle in place.  Asks nothing: the Wi-Fi is added at E1."""
    prompts.section("Prepare the firmware bundle", quiet=True, body=[
        *(["The existing bundle cannot be used:", f"  {problem}", ""] if problem else []),
        "This downloads the official Tasmota files and checks each one against",
        "its pinned fingerprint. It is done once; later devices reuse it.",
        "",
        "Your Wi-Fi details are not needed for this. Later in the run they are",
        "read off the device and written into an in-memory copy of the small",
        "temporary firmware, which has to rejoin your Wi-Fi by itself.",
    ])
    kind = kind_of(ctx)
    try:
        kind.build(ctx.manifest_path.parent, release_on_the_device(ctx), chips.of(kinds.of_run(ctx.state).chip))
    except BundleError as exc:
        raise Abort(f"the firmware bundle could not be prepared: {exc}") from exc
    output.say("Bundle ready.")
    return kind.validate(ctx.manifest_path, False)


def make_bundle_of_this_release(ctx: Context) -> bool:
    """The bundle built again of the release this version pins, for a device
    that finished a conversion on an earlier one and is updated from it
    (tasmota.prepare_update).  False, the bundle as it was, when it cannot
    be: the conversion is done whatever this finds."""
    try:
        kind_of(ctx).build(ctx.manifest_path.parent, None, chips.of(kinds.of_run(ctx.state).chip))
    except (BundleError, OSError) as exc:
        output.say(f"This release's Tasmota could not be fetched, so the device is left on its own: {exc}")
        return False
    return True


def release_on_the_device(ctx: Context) -> dict[str, Any] | None:
    """The official release pinned before whose app a run past F2 put on the
    device, as the bundle that installed it holds it; None for the one pinned
    now, or before F2. A bundle built again must be of that release: its
    Safeboot is G1's, its files are H1's check. One 1.2.0 made, from another
    startup firmware, is built again (the fault suite's legacy-v1.2.0 at H1)."""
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
    carried on, so that G1's Safeboot and H1's check are that release's; the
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
        kind_of(ctx).build(ctx.manifest_path.parent, earlier, chip)
    except (BundleError, OSError) as exc:
        raise Abort(f"the files of Tasmota {earlier['version']}, which the device runs, could not be "
                    f"fetched: {exc}") from exc


def bundle_of_this_version(ctx: Context) -> None:
    """A run carried on past A5 has its bundle checked, as A5 checks it, and
    built again if this version cannot use it: one an earlier version made
    before the firmware the tool installs changed, which every phase server
    refuses (docs/updating-firmware.md). Until F2, nothing on the device depends
    on it - the startup firmware it pins is the published one with the same
    Wi-Fi, written in again when next needed (adopt_wifi), and a step whose
    checks were made with the old one does them again (of_this_bundle). From
    F2 the device runs the official app the bundle holds, and the Safeboot G1
    writes, and H1's check, must be that release's: a bundle of a release
    pinned before is kept, or built again of it (release_on_the_device), and
    the device ends on it."""
    if not ctx.state.is_done("A5") or ctx.manifest_path != default_manifest(ctx):
        return
    try:
        kind_of(ctx).validate(ctx.manifest_path, not ctx.state.is_done("F2"))
    except (ValueError, OSError) as exc:
        make_bundle(ctx, problem=str(exc))
