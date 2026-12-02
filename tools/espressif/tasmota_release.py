"""Official Tasmota, as every route to it takes it: the release firmware.json
pins (its files, where each is published, and the ones pinned before), the
partition table a conversion writes, the bundle those files are kept in on
this computer (its manifest, each file checked by its SHA-256), and the
official bundle built and checked from them (build_official,
validate_official), the one bundle every route takes.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import ssl
import struct
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any, Iterable

try:
    from tools.autoflash import hostsys, output
    from tools.espressif import chips, esp8266_identity, layouts
    from tools.espressif.analyze_vendor_ota import parse_esp_image
    from tools.ewelink.get_device_key import INSPECTED
except ModuleNotFoundError:  # run as a script from tools/espressif
    from autoflash import hostsys, output  # type: ignore[no-redef]
    import chips  # type: ignore[no-redef]
    import esp8266_identity  # type: ignore[no-redef]
    import layouts  # type: ignore[no-redef]
    from analyze_vendor_ota import parse_esp_image  # type: ignore[no-redef]
    from get_device_key import INSPECTED  # type: ignore[no-redef]


FLASH_SIZE = 0x400000
SECTOR_SIZE = 0x1000
TABLE_OFFSET = 0x8000
TABLE_SIZE = 0x1000
TABLE_DATA_SIZE = 0xC00
PARTITION_ENTRY_SIZE = 32
PARTITION_MAGIC = 0x50AA
MD5_MAGIC = 0xEBEB

# Tasmota's own table, in its factory image: devices converted before the
# identity was kept have it (target_table).
OFFICIAL_TABLE_SHA256 = layouts.TASMOTA_OFFICIAL_TABLE_SHA256
TARGET_TABLE_SHA256 = layouts.TASMOTA_TABLE_SHA256

OFFICIAL_PARTITIONS = (
    ("nvs", 0x01, 0x02, 0x009000, 0x005000, 0x0),
    ("otadata", 0x01, 0x00, 0x00E000, 0x002000, 0x0),
    ("safeboot", 0x00, 0x00, 0x010000, 0x0D0000, 0x0),
    ("app0", 0x00, 0x10, 0x0E0000, 0x2D0000, 0x0),
    ("spiffs", 0x01, 0x82, 0x3B0000, 0x050000, 0x0),
)
# The table a conversion writes: Tasmota's, its filesystem one sector shorter,
# and that sector at the top of the flash a data partition of its own, where
# the device's Sonoff identity is kept (tools/espressif/sonoff_identity.py). Its
# subtype is one of those ESP-IDF leaves for custom data; nothing Tasmota does
# reads or writes it.
IDENTITY_PARTITION = ("sonoff", 0x01, 0x40, 0x3FF000, 0x001000, 0x0)
TARGET_PARTITIONS = (*OFFICIAL_PARTITIONS[:4], ("spiffs", 0x01, 0x82, 0x3B0000, 0x04F000, 0x0),
                     IDENTITY_PARTITION)
# Either is a Tasmota layout this tool converted to.
TASMOTA_TABLES = layouts.TASMOTA_TABLES
# Where Tasmota's layout keeps its safeboot and its app, and the most each holds.
SAFEBOOT_OFFSET = layouts.TASMOTA_SAFEBOOT
SAFEBOOT_SIZE = 0xD0000
APP0_OFFSET = layouts.TASMOTA_APP0
APP0_SIZE = 0x2D0000

# The official Tasmota release a converted device ends on, as firmware.json pins
# it: tools/repo/update_firmware.py writes it, docs/updating-firmware.md says when.
# The files come from the release's own page on GitHub, which keeps them as
# they were released (tasmota/install, where they were taken from up to 15.6.0,
# folds its history away).
FIRMWARE = json.loads(
    (Path(__file__).resolve().parents[2] / "artifacts" / "firmware.json").read_text(encoding="utf-8")
)
OFFICIAL_TASMOTA = FIRMWARE["espressif"]["esp32c3"]["tasmota"]
OFFICIAL_TASMOTA_VERSION = OFFICIAL_TASMOTA["version"]


def release_urls(release: dict[str, Any]) -> dict[str, str]:
    """Where each file of an official release (firmware.json's, now or before) is."""
    base = f"https://github.com/arendst/Tasmota/releases/download/{release['tag']}"
    return {name: f"{base}/{file['name']}" for name, file in release["files"].items()}


OFFICIAL_URLS = release_urls(OFFICIAL_TASMOTA)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def partition_tuple(entry: dict[str, Any]) -> tuple[str, int, int, int, int, int]:
    return (
        entry["label"],
        entry["type"],
        entry["subtype"],
        entry["offset"],
        entry["size"],
        entry["flags"],
    )


def parse_partition_sector(sector: bytes) -> dict[str, Any]:
    """Decode and validate a complete 4 KiB ESP-IDF partition-table sector."""
    if len(sector) != TABLE_SIZE:
        raise ValueError(f"partition sector must be exactly {TABLE_SIZE} bytes")

    entries: list[dict[str, Any]] = []
    md5_offset: int | None = None
    stored_md5: bytes | None = None
    for offset in range(0, TABLE_DATA_SIZE, PARTITION_ENTRY_SIZE):
        entry = sector[offset : offset + PARTITION_ENTRY_SIZE]
        magic = struct.unpack_from("<H", entry)[0]
        if magic == PARTITION_MAGIC:
            _, ptype, subtype, part_offset, size, raw_label, flags = struct.unpack(
                "<HBBII16sI", entry
            )
            label = raw_label.split(b"\0", 1)[0].decode("ascii", errors="strict")
            entries.append(
                {
                    "label": label,
                    "type": ptype,
                    "subtype": subtype,
                    "offset": part_offset,
                    "size": size,
                    "end": part_offset + size,
                    "flags": flags,
                }
            )
            continue
        if magic == MD5_MAGIC:
            if entry[2:16] != b"\xff" * 14:
                raise ValueError("partition MD5 entry has invalid reserved bytes")
            md5_offset = offset
            stored_md5 = entry[16:32]
            break
        raise ValueError(f"unexpected partition-table magic 0x{magic:04x} at 0x{offset:x}")

    if not entries:
        raise ValueError("partition table contains no entries")
    if md5_offset is None or stored_md5 is None:
        raise ValueError("partition table has no MD5 entry")
    calculated_md5 = hashlib.md5(sector[:md5_offset]).digest()
    if stored_md5 != calculated_md5:
        raise ValueError("partition table MD5 does not validate")
    if any(value != 0xFF for value in sector[md5_offset + 32 :]):
        raise ValueError("partition table reserved/padding bytes are not erased")

    validate_partition_bounds(entries)
    return {
        "entries": entries,
        "entry_count": len(entries),
        "md5_offset": md5_offset,
        "stored_md5": stored_md5.hex(),
        "calculated_md5": calculated_md5.hex(),
        "sha256": sha256_bytes(sector),
    }


def validate_partition_bounds(entries: Iterable[dict[str, Any]]) -> None:
    ordered = sorted(entries, key=lambda entry: entry["offset"])
    previous_end = TABLE_OFFSET + TABLE_SIZE
    for entry in ordered:
        start = entry["offset"]
        end = entry["end"]
        if start < previous_end:
            raise ValueError(f"partition {entry['label']} overlaps a previous region")
        if end <= start or end > FLASH_SIZE:
            raise ValueError(f"partition {entry['label']} exceeds 4 MiB flash")
        if entry["type"] == 0 and start % 0x10000:
            raise ValueError(f"app partition {entry['label']} is not 64 KiB aligned")
        if entry["type"] == 1 and start % SECTOR_SIZE:
            raise ValueError(f"data partition {entry['label']} is not sector aligned")
        previous_end = end


def require_exact_partitions(
    report: dict[str, Any], expected: Iterable[tuple[str, int, int, int, int, int]]
) -> None:
    actual = tuple(partition_tuple(entry) for entry in report["entries"])
    wanted = tuple(expected)
    if actual != wanted:
        raise ValueError(f"partition entries differ\nactual={actual!r}\nexpected={wanted!r}")


def require_target_table(report: dict[str, Any]) -> None:
    """The table this tool converts to, with the identity's sector, as a
    bundle must hold it: the one S1 writes and H1 checks, with the reviewed
    bytes. A bundle an earlier version made (2.3.0's, before the identity was
    kept) holds Tasmota's own, which this version cannot use: A5 builds the
    bundle again (bundle.step_check). A device converted onto Tasmota's own
    is still taken as converted (H1, layouts.TASMOTA_TABLES)."""
    if tuple(partition_tuple(entry) for entry in report["entries"]) == OFFICIAL_PARTITIONS:
        raise ValueError("its table is Tasmota's own, without the sector that keeps the device's Sonoff "
                         "identity, as an earlier version made it")
    require_exact_partitions(report, TARGET_PARTITIONS)
    if report["sha256"] != TARGET_TABLE_SHA256:
        raise ValueError("target table differs from the reviewed one")


def partition_sector(entries: Iterable[tuple[str, int, int, int, int, int]]) -> bytes:
    """A partition table's sector holding `entries`, its MD5 record after them,
    as ESP-IDF writes one: target_table(partition_sector(OFFICIAL_PARTITIONS))
    is the table a conversion writes, made where no factory image is at hand."""
    data = bytearray(b"\xff" * SECTOR_SIZE)
    offset = 0
    for label, ptype, subtype, start, size, flags in entries:
        struct.pack_into("<HBBII16sI", data, offset, PARTITION_MAGIC, ptype, subtype, start, size,
                         label.encode("ascii").ljust(16, b"\0"), flags)
        offset += PARTITION_ENTRY_SIZE
    data[offset:offset + 32] = struct.pack("<H", MD5_MAGIC) + b"\xff" * 14 + hashlib.md5(data[:offset]).digest()
    return bytes(data)


def target_table(official: bytes) -> bytes:
    """The table a conversion writes (TARGET_PARTITIONS), from Tasmota's own as
    its factory image has it: the filesystem's entry shortened, the identity's
    added after it, the MD5 made again - and checked against the reviewed one."""
    report = parse_partition_sector(official)
    require_exact_partitions(report, OFFICIAL_PARTITIONS)
    if report["sha256"] != OFFICIAL_TABLE_SHA256:
        raise ValueError("that is not Tasmota's official partition table")
    table = bytearray(official)
    spiffs = (len(OFFICIAL_PARTITIONS) - 1) * PARTITION_ENTRY_SIZE
    struct.pack_into("<I", table, spiffs + 8, TARGET_PARTITIONS[4][4])
    label, kind, subtype, offset, size, flags = IDENTITY_PARTITION
    entry = struct.pack("<HBBII16sI", PARTITION_MAGIC, kind, subtype, offset, size,
                        label.encode("ascii"), flags)
    md5_at = len(TARGET_PARTITIONS) * PARTITION_ENTRY_SIZE
    table[md5_at - PARTITION_ENTRY_SIZE:md5_at] = entry
    table[md5_at:md5_at + PARTITION_ENTRY_SIZE] = struct.pack("<H", MD5_MAGIC) + b"\xff" * 14 + bytes(16)
    table[md5_at + 16:md5_at + 32] = hashlib.md5(table[:md5_at]).digest()
    require_exact_partitions(parse_partition_sector(bytes(table)), TARGET_PARTITIONS)
    if sha256_bytes(bytes(table)) != TARGET_TABLE_SHA256:
        raise ValueError("the table with the identity's entry differs from the reviewed one")
    return bytes(table)


def manifest_chip(manifest: dict[str, Any]) -> chips.Chip:
    """The chip a bundle is for. One built before there were two is an ESP32-C3's."""
    return chips.of(manifest.get("chip", chips.ESP32C3.key))


def tasmota_pin(chip: chips.Chip) -> dict[str, Any]:
    """The official release pinned for `chip`."""
    return OFFICIAL_TASMOTA if chip is chips.ESP32C3 else chip.pin("tasmota")


def official_release(release: dict[str, Any] | None = None, chip: chips.Chip = chips.ESP32C3) -> dict[str, str]:
    """The official release a bundle is made for, as its manifest names it:
    the one pinned now, or `release`, one pinned before."""
    release = release or tasmota_pin(chip)
    return {"tag": release["tag"], "tasmota_commit": release["commit"]}


def earlier_release(manifest: dict[str, Any]) -> dict[str, Any] | None:
    """The official release the tool installed before this one whose files a
    bundle holds (firmware.json keeps each, by its files' hashes): a run that
    installed it finishes with that bundle, its app and Safeboot a pair."""
    artifacts = manifest.get("artifacts")
    if not isinstance(artifacts, dict):
        return None
    for earlier in tasmota_pin(manifest_chip(manifest)).get("earlier", []):
        if all(isinstance(artifacts.get(name), dict)
               and (artifacts[name].get("size"), artifacts[name].get("sha256")) == (file["size"], file["sha256"])
               for name, file in earlier["files"].items()):
            return earlier
    return None


def validate_native_image(data: bytes, maximum_size: int, label: str,
                          chip: chips.Chip = chips.ESP32C3) -> dict[str, Any]:
    if len(data) > maximum_size:
        raise ValueError(f"{label} is too large: {len(data)} > {maximum_size}")
    report = parse_esp_image(data)
    if report["chip_id"] != chip.chip_id:
        raise ValueError(f"{label} does not target {chip.label}")
    if not report["checksum_valid"]:
        raise ValueError(f"{label} has an invalid ESP checksum")
    if report["sha256_valid"] is False:
        raise ValueError(f"{label} has an invalid appended SHA-256")
    if report["trailing_bytes"]:
        raise ValueError(f"{label} has {report['trailing_bytes']} trailing bytes")
    return report


def load_manifest(path: Path) -> dict[str, Any]:
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"could not load manifest {path}: {exc}") from exc
    if manifest.get("schema") != 1:
        raise ValueError("unsupported migration manifest schema")
    return manifest


def _artifact_data(manifest_path: Path, name: str, artifact: dict[str, Any]) -> bytes:
    try:
        return (manifest_path.parent / artifact["file"]).read_bytes()
    except OSError as exc:
        raise ValueError(f"could not read {name} artifact: {exc}") from exc


def artifact_bytes(
    manifest_path: Path, manifest: dict[str, Any], name: str
) -> bytes:
    """Read one already-verified manifest artifact."""
    try:
        artifact = manifest["artifacts"][name]
    except KeyError as exc:
        raise ValueError(f"manifest has no {name} artifact") from exc
    data = _artifact_data(manifest_path, name, artifact)
    if len(data) != artifact["size"]:
        raise ValueError(f"{name} size changed")
    if sha256_bytes(data) != artifact["sha256"]:
        raise ValueError(f"{name} SHA-256 changed")
    return data


def download(url: str) -> bytes:
    """The file at `url`, tried again through a passing trouble on the way
    (hostsys.download): a run stopped by one has to be started again by hand."""
    request = urllib.request.Request(url, headers={"User-Agent": "AutoflashMigrationPrep/1"})
    return hostsys.download(request, timeout=60, say=output.detail)


def obtain(path: Path | None, url: str, destination: Path, what: str | None = None,
           pin: dict[str, Any] | None = None) -> bytes:
    """An official file, the one fetch and check every route's take: from
    `path` where one is given, else from `url`, kept at `destination`.
    Where `pin` (firmware.json's) is given, one kept there as pinned already
    is taken as it is, and one fetched that is not the file pinned is
    refused and not kept; without it, the bundle's manifest checks it after
    (validate_official). BundleError, saying `what` could not be had (the
    destination's name by default), where it cannot be read or fetched."""
    if pin is not None:
        try:
            kept = destination.read_bytes()
        except OSError:
            kept = b""
        if as_pinned(kept, pin):
            return kept
    try:
        data = path.read_bytes() if path is not None else download(url)
    except OSError as exc:
        what = what or destination.name
        if isinstance(getattr(exc, "reason", None), ssl.SSLCertVerificationError):
            raise BundleError(f"could not download {what}: " + INSPECTED.format(what="GitHub's")) from exc
        raise BundleError(f"could not download {what}: {exc}") from exc
    source = str(path.resolve()) if path is not None else url
    if pin is not None and not as_pinned(data, pin):
        raise BundleError(f"{destination.name} from {source} is not the file this release pins")
    destination.parent.mkdir(parents=True, exist_ok=True)
    private_write(destination, data)
    output.detail(f"Pinned {destination.name}: {len(data):,} bytes from {source}")
    return data


def artifact_record(filename: str, data: bytes, source: str) -> dict[str, Any]:
    return {
        "file": filename,
        "size": len(data),
        "sha256": sha256_bytes(data),
        "source": source,
    }


# ----------------------------------------------------------- the bundle itself
# Each official file of a bundle, by its name there.
OFFICIAL_FILES = ("factory", "safeboot", "app")


def private_write(path: Path, data: bytes) -> None:
    """`data` written to `path` whole or not at all, readable by this user alone."""
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            if hasattr(os, "fchmod"):  # absent on Windows before Python 3.13
                os.fchmod(stream.fileno(), 0o600)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        # On Windows a virus scanner or indexer opening the file just written
        # makes replacing it fail for a moment: wait that out.
        for attempt in range(50):
            try:
                os.replace(temporary, path)
                break
            except PermissionError:
                if sys.platform != "win32" or attempt == 49:
                    raise
                time.sleep(0.1)
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass


class BundleError(ValueError):
    pass


def official_files(output_dir: Path, chip: chips.Chip, release: dict[str, Any] | None = None,
                   factory: Path | None = None, safeboot: Path | None = None,
                   app: Path | None = None) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """The official release's files fetched into `output_dir` (or taken from
    `factory`, `safeboot`, `app`), each checked, and the table a conversion
    writes made from the factory image's: their manifest records, the images'
    reports and the table's. The release pinned now, or `release`, one pinned
    before: a run past F2 has its app on the device, and ends on it."""
    factory_path = output_dir / f"{chip.tasmota_prefix}.factory.bin"
    safeboot_path = output_dir / f"{chip.tasmota_prefix}-safeboot.bin"
    app_path = output_dir / f"{chip.tasmota_prefix}.bin"
    urls = release_urls(release or tasmota_pin(chip))
    what = "the official release files"
    factory_bytes = obtain(factory, urls["factory"], factory_path, what)
    safeboot_bytes = obtain(safeboot, urls["safeboot"], safeboot_path, what)
    app_bytes = obtain(app, urls["app"], app_path, what)
    try:
        images = {"safeboot": validate_native_image(safeboot_bytes, SAFEBOOT_SIZE, "Safeboot", chip),
                  "app": validate_native_image(app_bytes, APP0_SIZE, "normal Tasmota", chip)}
    except ValueError as exc:
        raise BundleError(str(exc)) from exc
    if factory_bytes[SAFEBOOT_OFFSET : SAFEBOOT_OFFSET + len(safeboot_bytes)] != safeboot_bytes:
        raise BundleError("standalone Safeboot differs from the factory image payload")
    if factory_bytes[APP0_OFFSET : APP0_OFFSET + len(app_bytes)] != app_bytes:
        raise BundleError("standalone Tasmota differs from the factory image payload")
    if len(factory_bytes) != APP0_OFFSET + len(app_bytes):
        raise BundleError("factory image has unexpected bytes before/after app0")
    # Tasmota's own table, with the entry for the sector that keeps the
    # device's Sonoff identity (target_table).
    try:
        table = target_table(factory_bytes[TABLE_OFFSET : TABLE_OFFSET + TABLE_SIZE])
    except ValueError as exc:
        raise BundleError(f"the factory image's partition table: {exc}") from exc
    table_report = parse_partition_sector(table)
    require_exact_partitions(table_report, TARGET_PARTITIONS)
    table_path = output_dir / "target-partition-table.bin"
    table_path.write_bytes(table)
    artifacts = {
        "factory": artifact_record(factory_path.name, factory_bytes,
                                   str(factory.resolve()) if factory else urls["factory"]),
        "safeboot": artifact_record(safeboot_path.name, safeboot_bytes,
                                    str(safeboot.resolve()) if safeboot else urls["safeboot"]),
        "app": artifact_record(app_path.name, app_bytes, str(app.resolve()) if app else urls["app"]),
        "target_table": artifact_record(table_path.name, table, str(factory_path)),
    }
    return artifacts, images, table_report


def official_manifest(chip: chips.Chip, release: dict[str, Any] | None, artifacts: dict[str, Any],
                      images: dict[str, Any], table_report: dict[str, Any]) -> dict[str, Any]:
    """A bundle's manifest of the official files alone (official_files)."""
    return {
        "schema": 1,
        "created_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "chip": chip.key,
        "official_release": official_release(release, chip),
        "target_table": table_report,
        "images": images,
        "artifacts": artifacts,
    }


def build_official(output: Path, chip: chips.Chip, release: dict[str, Any] | None = None) -> Path:
    """The bundle of official Tasmota's files alone, built in `output` and
    checked (validate_official): all the routes from Sonoff's firmware take
    (S1, F2, H1). Its manifest's path; BundleError, leaving no manifest that
    claims to be good, when any check fails."""
    folder = output.resolve()
    folder.mkdir(parents=True, exist_ok=True)
    os.chmod(folder, 0o700)
    manifest_path = folder / "manifest.json"
    manifest_path.unlink(missing_ok=True)   # a half-built bundle must never look valid
    manifest = official_manifest(chip, release, *official_files(folder, chip, release))
    private_write(manifest_path, (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8"))
    try:
        validate_official(manifest_path)
    except ValueError as exc:
        manifest_path.unlink(missing_ok=True)
        raise BundleError(f"generated manifest failed validation: {exc}") from exc
    return manifest_path


def official_pins(chip: chips.Chip, release: dict[str, Any] | None = None) -> dict[str, dict[str, Any]]:
    """The size and SHA-256 each official file of `release` (the one pinned
    now, by default) must have."""
    return {name: {"size": file["size"], "sha256": file["sha256"]}
            for name, file in (release or tasmota_pin(chip))["files"].items()}


def require_official_artifacts(manifest: dict[str, Any], current_only: bool = False) -> dict[str, Any] | None:
    """Refuse a bundle whose official files are not those firmware.json pins:
    the release pinned now, or (unless `current_only`) one pinned before,
    which is returned."""
    chip = manifest_chip(manifest)
    earlier = None
    if manifest.get("official_release") != official_release(chip=chip):
        earlier = None if current_only else earlier_release(manifest)
        if earlier is None:
            raise ValueError("manifest official-release identity differs from the reviewed frozen set")
    artifacts = manifest.get("artifacts")
    if not isinstance(artifacts, dict):
        raise ValueError("manifest has no artifact map")
    for name, expected in official_pins(chip, earlier).items():
        record = artifacts.get(name)
        if not isinstance(record, dict):
            raise ValueError(f"manifest has no pinned {name} artifact")
        for field in ("size", "sha256"):
            if record.get(field) != expected[field]:
                raise ValueError(f"{name} {field} differs from the reviewed frozen set")
    return earlier


def validate_official(manifest_path: Path, current_only: bool = False) -> dict[str, Any]:
    """A bundle's official files as firmware.json pins them, each unchanged on
    this computer, and its table one a conversion writes; returns the
    manifest. What else a bundle may hold is not looked at."""
    manifest = load_manifest(manifest_path)
    require_official_artifacts(manifest, current_only=current_only)
    for name in (*OFFICIAL_FILES, "target_table"):
        artifact_bytes(manifest_path, manifest, name)
    require_target_table(parse_partition_sector(artifact_bytes(manifest_path, manifest, "target_table")))
    return manifest



# ----------------------------------------------------------------- the ESP8266
# Official Tasmota's ESP8266 files, by their key in firmware.json: the full
# build and the lite one, each a whole flash's start as Tasmota publishes it
# (Arduino's eboot in its first sector, the app from 0x1000), and the full
# build compressed, which lite takes as its own update to it. When each is
# written: tools/autoflash/routes/esp8266/tasmota.py. They follow the release
# the ESP32-C3's do (tools/repo/update_firmware.py), and are fetched from that
# release's page into the ESP8266's bundle folder, never published here.
ESP8266_FILES = {"app": "tasmota.bin", "lite": "tasmota-lite.bin", "update": "tasmota.bin.gz"}
# Where Tasmota keeps its settings on a 1 MB ESP8266, the sector SettingsLoad
# reads first: EEPROM_LOCATION, the 1 MB link's _EEPROM_start, 0xFB000
# (tasmota/tasmota_support/settings.ino line 210 in 16.0.0, its flash map at
# lines 157-185). Its own update stages a new image below it, from the end
# of the app it runs (Arduino's Updater: the new image's size, rounded up to
# a sector, below _FS_start, which on 1 MB is the same 0xFB000). Where the
# identity a conversion keeps is too (esp8266_identity), so that one.
ESP8266_SETTINGS_AT = esp8266_identity.SETTINGS_AT


def as_pinned(data: bytes, pin: dict[str, Any]) -> bool:
    """Whether `data` is the file `pin` (firmware.json's) names, by its size and SHA-256."""
    return len(data) == pin["size"] and sha256_bytes(data) == pin["sha256"]


def pinned_file(chip: chips.Chip, name: str) -> bytes:
    """One file of the official release pinned for `chip` (firmware.json's
    `files`, by its key `name`), from its bundle folder on this computer
    (Chip.bundle_file), fetched from the release's page where it is not
    there, or not the file pinned; checked against the pin either way
    (obtain). BundleError where it cannot be had."""
    release = tasmota_pin(chip)
    pin = release["files"][name]
    return obtain(None, release_urls(release)[name], chip.bundle_file(pin["name"]), pin["name"], pin)
