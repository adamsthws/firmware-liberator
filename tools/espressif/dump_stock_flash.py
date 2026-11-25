#!/usr/bin/env python3
"""Image a stock device's whole flash through the bridge (research only).

Reads the flash chip from the bridge's read-only `GET /flash` and its eFuse read registers from
`GET /efuse`, checks the dump is complete and well formed, and reports what
each application slot holds and which one otadata selects.

The dump holds the device's Wi-Fi password and eWeLink keys in cleartext. It is
written only under captures/ (never committed), readable by you alone.

tools/espressif/flash_readout.py does the whole readout and uses this; run this alone
only to read again from a readout bridge that is already on a device:

    python3 tools/espressif/dump_stock_flash.py --host <bridge address>
"""

from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import re
import os
import struct
import sys
import time
import urllib.error
import urllib.request
import zlib
from pathlib import Path
from typing import Any, Callable

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.espressif.analyze_vendor_ota import parse_esp_image  # noqa: E402
from tools.autoflash import records  # noqa: E402
from tools.autoflash.errors import NETWORK_ERRORS  # noqa: E402
from tools.espressif import flashmap, helper_protocol  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
PARTITION_TABLE = 0x8000
PARTITION_MAGIC = 0x50AA
MD5_MAGIC = 0xEBEB
APP_DESC_MAGIC = 0xABCD5432
# esp_app_desc_t follows the image header (24) and first segment header (8).
APP_DESC_OFFSET = 32
OTA_SECTOR = 0x1000
OTA_STATES_REJECTED = {3, 4}  # ESP_OTA_IMG_INVALID, ESP_OTA_IMG_ABORTED
# How a bridge names itself: "bridge v5" up to v5, "bridge 4.4.1" from then on.
BRIDGE_ID = rb"bridge (?:v\d+|\d+\.\d+\.\d+)"


def table_offset(flash: bytes) -> int:
    """Where the dump's partition table is: 0x8000, or 0xC000 for firmware built
    so (the BASICR4's); 0x8000 when neither holds one."""
    try:
        return flashmap.table_at(flash)
    except ValueError:
        return PARTITION_TABLE


def parse_partition_table(flash: bytes) -> tuple[list[dict[str, Any]], bool]:
    """Partition entries, and whether the table's MD5 record matches them."""
    entries: list[dict[str, Any]] = []
    start = cursor = table_offset(flash)
    while cursor + 32 <= start + 0xC00:
        magic = struct.unpack_from("<H", flash, cursor)[0]
        if magic != PARTITION_MAGIC:
            break
        _, ptype, subtype, offset, size, label, flags = struct.unpack_from("<HBBII16sI", flash, cursor)
        entries.append({
            "label": label.split(b"\0", 1)[0].decode("ascii", "replace"),
            "type": ptype, "subtype": subtype, "offset": offset, "size": size, "flags": flags,
        })
        cursor += 32
    md5_ok = (
        struct.unpack_from("<H", flash, cursor)[0] == MD5_MAGIC
        and flash[cursor + 16 : cursor + 32] == hashlib.md5(flash[start:cursor]).digest()
    )
    return entries, md5_ok


def app_description(image: bytes) -> dict[str, str] | None:
    """The esp_app_desc_t fields that say what an application is."""
    if len(image) < APP_DESC_OFFSET + 256:
        return None
    if struct.unpack_from("<I", image, APP_DESC_OFFSET)[0] != APP_DESC_MAGIC:
        return None

    def text(start: int, size: int) -> str:
        field = image[APP_DESC_OFFSET + start : APP_DESC_OFFSET + start + size]
        return field.split(b"\0", 1)[0].decode("ascii", "replace")

    return {
        "version": text(16, 32), "project": text(48, 32),
        "time": text(80, 16), "date": text(96, 16), "idf": text(112, 32),
    }


def build_sha256(image: bytes) -> str | None:
    """The SHA-256 of the ELF an app was built from (esp_app_desc_t's
    app_elf_sha256), the same in every device running that build."""
    if len(image) < APP_DESC_OFFSET + 176 or struct.unpack_from("<I", image, APP_DESC_OFFSET)[0] != APP_DESC_MAGIC:
        return None
    return image[APP_DESC_OFFSET + 144:APP_DESC_OFFSET + 176].hex()


def selected_ota_slot(otadata: bytes, slot_count: int) -> int | None:
    """The OTA slot otadata boots: the valid record with the highest sequence."""
    best = None
    for base in (0, OTA_SECTOR):
        seq, state, crc = struct.unpack_from("<I", otadata, base)[0], *struct.unpack_from("<II", otadata, base + 24)
        if seq in (0, 0xFFFFFFFF) or state in OTA_STATES_REJECTED:
            continue
        # ESP-IDF: esp_rom_crc32_le(UINT32_MAX, &ota_seq, 4).
        if zlib.crc32(struct.pack("<I", seq), 0xFFFFFFFF) != crc:
            continue
        best = seq if best is None else max(best, seq)
    return None if best is None or slot_count == 0 else (best - 1) % slot_count


def check(flash: bytes) -> dict[str, Any]:
    """Everything a dump has to show before it is worth keeping."""
    report: dict[str, Any] = {"size": len(flash), "sha256": hashlib.sha256(flash).hexdigest(),
                              "partition_table_at": f"0x{table_offset(flash):x}"}
    try:
        boot = parse_esp_image(flash[:table_offset(flash)])
        report["bootloader"] = {"checksum_valid": boot["checksum_valid"], "sha256_valid": boot["sha256_valid"]}
    except ValueError as exc:
        report["bootloader"] = {"error": str(exc)}

    entries, md5_ok = parse_partition_table(flash)
    report["partition_table_md5_valid"] = md5_ok
    report["partitions"] = []
    ota_slots = sorted((e for e in entries if e["type"] == 0 and 0x10 <= e["subtype"] <= 0x1F),
                       key=lambda e: e["subtype"])
    otadata = next((e for e in entries if e["type"] == 1 and e["subtype"] == 0), None)
    for entry in entries:
        item = {"label": entry["label"], "offset": f"0x{entry['offset']:06x}",
                "size": f"0x{entry['size']:06x}", "within_dump": entry["offset"] + entry["size"] <= len(flash)}
        if entry["type"] == 0 and item["within_dump"]:
            image = flash[entry["offset"] : entry["offset"] + entry["size"]]
            try:
                parsed = parse_esp_image(image)
                item["image_valid"] = parsed["checksum_valid"] and parsed["sha256_valid"] is not False
                item["app"] = app_description(image)
            except ValueError as exc:
                item["image_valid"] = False
                item["error"] = str(exc)
        report["partitions"].append(item)

    selected = None
    if otadata is not None and ota_slots:
        data = flash[otadata["offset"] : otadata["offset"] + otadata["size"]]
        index = selected_ota_slot(data, len(ota_slots))
        selected = ota_slots[index]["label"] if index is not None else None
    report["otadata_selects"] = selected
    return report


def fetch(host: str, path: str, timeout: float = 60.0) -> tuple[bytes, dict[str, str]]:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(f"http://{host}{path}", timeout=timeout) as response:
        return response.read(), dict(response.headers)


def write_private(path: Path, data: bytes) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)


def is_bridge(host: str) -> bool:
    """True when `host` answers as the bridge."""
    try:
        status, _ = fetch(host, "/status", timeout=5)
    except OSError:
        return False
    return re.match(BRIDGE_ID, status) is not None


def read_info(host: str, timeout: float = 10.0) -> bytes | None:
    """The bridge's GET /info; None from a bridge before 4.4.5, or one that does
    not answer as a bridge. Only the log needs it, so nothing here is an error."""
    try:
        body, _ = fetch(host, "/info", timeout=timeout)
    except (OSError, http.client.HTTPException, ValueError):
        return None
    return body if re.match(BRIDGE_ID, body) else None


class IncompleteDump(OSError):
    """The flash arrived short, so nothing from it is worth keeping; `at`,
    where a ranged read stopped, where it is known."""

    at: int | None = None


def read_table(host: str, timeout: float = 60.0, at: int = PARTITION_TABLE) -> bytes:
    """The sector at `at` - the device's partition table, where its firmware
    reads it - from the start of the bridge's `GET /flash`."""
    with urllib.request.urlopen(f"http://{host}/flash", timeout=timeout) as response:
        start = response.read(at + OTA_SECTOR)
    if len(start) != at + OTA_SECTOR:
        raise OSError("the flash stopped short of the partition table")
    return start[at:]


def device_sha256(host: str) -> str | None:
    """The SHA-256 of the whole flash as the bridge works it out on the device;
    None from a bridge older than 4.4.2, which cannot."""
    try:
        body, _ = fetch(host, "/flash-sha256", timeout=60)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise
    return body.decode("ascii", "replace").strip().lower()


# How much of the flash is read between progress reports.
READ_CHUNK = 0x10000


def read_flash(host: str, progress: Callable[[int, int], None] | None = None) -> bytes:
    """The whole flash from the bridge's `GET /flash`, as it streams, with
    `progress(done, of)` in bytes. A bridge streams the whole chip, with no
    way to begin part way, so a read cut off is said as such, with how far it
    got (IncompleteDump), for the caller to read again whole."""
    done = 0
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f"http://{host}/flash", timeout=300) as response:
            declared = int(response.headers.get("X-Flash-Size", "0"))
            chunks = []
            while chunk := response.read(READ_CHUNK):
                chunks.append(chunk)
                done += len(chunk)
                if progress:
                    progress(done, declared)
    except urllib.error.HTTPError:
        raise
    except NETWORK_ERRORS as exc:
        # http.client.IncompleteRead among them, which is no OSError: seen on a
        # real device at C3, it escaped the backup's own tries.
        raise IncompleteDump(f"the read was cut off after {done:,} bytes ({type(exc).__name__}: {exc})") from exc
    if declared == 0 or done != declared:
        raise IncompleteDump(f"received {done:,} of {declared:,} bytes")
    return b"".join(chunks)


# A helper (bridge 5.0.0 on) reads the flash a range at a time: each range is
# checked against the device's own hash of it, and read again alone where it
# came wrong, RANGE_TRIES times; one that still does not come is an
# IncompleteDump, and the ranges read so far are kept for the next read.
RANGE = 0x40000
RANGE_TRIES = 2


def read_range(helper: helper_protocol.Helper, at: int, length: int) -> bytes:
    """`length` bytes from `at`, as the device's own hash of them says they are."""
    problem = ""
    for _ in range(RANGE_TRIES):
        try:
            data = helper.read(at, length)
            if hashlib.sha256(data).hexdigest() == helper.sha256(at, length):
                return data
            problem = "it arrived other than the device has it"
        except (helper_protocol.HelperError, helper_protocol.Refused) as exc:
            problem = str(exc)
    stopped = IncompleteDump(f"the read stopped at 0x{at:x}: {problem}")
    stopped.at = at
    raise stopped


def read_ranges(helper: helper_protocol.Helper, kept: dict[int, bytes],
                progress: Callable[[int, int], None] | None = None) -> bytes:
    """The whole flash from `helper`, range by range, those in `kept` (at ->
    bytes, from a read cut off before) not read again, and each range read
    added to it."""
    try:
        size = int(helper.info().get("flash size", "0"))
    except (helper_protocol.HelperError, helper_protocol.Refused, ValueError) as exc:
        raise IncompleteDump(f"the helper did not say its flash size: {exc}") from exc
    if not size:
        raise IncompleteDump("the helper did not say its flash size")
    for at in range(0, size, RANGE):
        if at not in kept:
            kept[at] = read_range(helper, at, min(RANGE, size - at))
        if progress:
            progress(min(at + RANGE, size), size)
    return b"".join(kept[at] for at in range(0, size, RANGE))


def read_dump(host: str, progress: Callable[[int, int], None] | None = None,
              kept: dict[int, bytes] | None = None) -> tuple[bytes, bytes, dict[str, Any]]:
    """The whole flash and the eFuse registers from a bridge at `host`, checked
    byte for byte against the device's own hash of its flash where it has one:
    from a helper range by range (read_ranges, `kept` carried from a read cut
    off before), from an earlier bridge whole. A helper's whole hash, after
    each range's, also finds a range kept from before that is not the device's
    now. `progress` is read_flash's. Any
    request cut off is an IncompleteDump."""
    helper = helper_protocol.Helper(host)
    try:
        ranged = helper.writes()
    except (helper_protocol.HelperError, helper_protocol.Refused):
        ranged = False
    flash = read_ranges(helper, {} if kept is None else kept, progress) if ranged else read_flash(host, progress)
    try:
        on_device = device_sha256(host)
        efuse, _ = fetch(host, "/efuse", timeout=10)
    except urllib.error.HTTPError:
        raise
    except NETWORK_ERRORS as exc:
        raise IncompleteDump(f"the device did not answer after the read ({type(exc).__name__}: {exc})") from exc
    received = hashlib.sha256(flash).hexdigest()
    if on_device is not None and on_device != received:
        raise IncompleteDump(f"what arrived (SHA-256 {received[:16]}...) is not what is on "
                             f"the device ({on_device[:16]}...)")
    report = check(flash)
    report["efuse_sha256"] = hashlib.sha256(efuse).hexdigest()
    # True: identical to the device's flash, by its own hash; None: not checkable.
    report["matches_device"] = True if on_device is not None else None
    return flash, efuse, report


def is_good(report: dict[str, Any]) -> bool:
    """Whether a dump is well formed enough to boot again, or to emulate."""
    return report["partition_table_md5_valid"] and report["otadata_selects"] is not None


def write_dump(out: Path, flash: bytes, efuse: bytes, report: dict[str, Any]) -> None:
    """Keep a dump in a new directory `out` that only this user can read."""
    out.mkdir(parents=True, mode=0o700)
    write_private(out / "flash.bin", flash)
    write_private(out / "efuse.bin", efuse)
    write_private(out / "report.json", (json.dumps(report, indent=2) + "\n").encode())


def summary(report: dict[str, Any]) -> list[str]:
    """What a dump holds, a line each: its size, the table, each partition."""
    lines = [f"{report['size']:,} bytes, SHA-256 {report['sha256']}",
             f"partition table at {report.get('partition_table_at', '0x8000')}, MD5: "
             f"{'valid' if report['partition_table_md5_valid'] else 'INVALID'}"]
    if "matches_device" in report:
        lines.append("byte for byte the same as the device's flash, by the device's own SHA-256"
                     if report["matches_device"] else "not checked against the device (bridge before 4.4.2)")
    for item in report["partitions"]:
        app = item.get("app")
        what = f"{app['project']} {app['version']} ({app['date']})" if app else item.get("error", "")
        valid = "" if "image_valid" not in item else (" valid" if item["image_valid"] else " INVALID")
        lines.append(f"{item['label']:<10} {item['offset']}{valid} {what}")
    lines.append(f"otadata boots: {report['otadata_selects']}")
    return lines


def save_dump(host: str, label: str, version: str | None = None) -> int:
    """Read, check and save one dump from the readout bridge at `host`.

    Kept under captures/flash-readout/, and as the device's Sonoff backup
    (tools/autoflash/records.py) if it has none yet.  0 when the dump is complete
    and well formed; nothing is kept from a short transfer.
    """
    print("Reading the whole flash (about a minute)...")
    try:
        flash, efuse, report = read_dump(host)
    except IncompleteDump as exc:
        print(f"Incomplete: {exc}. Nothing kept.", file=sys.stderr)
        return 1
    out = records.CAPTURES / "flash-readout" / f"{label}-{time.strftime('%Y%m%d-%H%M%S')}"
    write_dump(out, flash, efuse, report)

    print(f"Saved to {out.relative_to(ROOT)} (private: it holds the Wi-Fi password).")
    for line in summary(report):
        print(f"  {line}")
    if not is_good(report):
        return 1
    backup, saved = records.save_backup(flash, efuse, report, version)
    print(f"{'Kept as' if saved else 'It already has'} this device's Sonoff backup: {backup.relative_to(ROOT)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default="192.168.4.1")
    parser.add_argument("--label", default="stock", help="name for this dump, e.g. the stock version")
    args = parser.parse_args(argv)
    try:
        records.take_over_earlier_names()
    except records.EarlierNames as error:
        sys.exit(str(error))

    if not is_bridge(args.host):
        print(f"{args.host} is not the bridge.", file=sys.stderr)
        return 2
    code = save_dump(args.host, args.label)
    if code == 0:
        print("\nSwitch the device off and on: it boots its Sonoff firmware again.")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
