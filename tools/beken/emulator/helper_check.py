#!/usr/bin/env python3
"""The BK7238 helper's own checks, tried on the helper itself: its published
build (artifacts/firmware.json's beken.bk7238.bridge) staged in the download
slot of the public S61 dump, installed by the stock bootloader and run in the
Beken emulator (beken-emu.sh device), its endpoints and refusals tried over
the device's home Wi-Fi from this computer (firmware/helper/README.md says what
each should do). The checks every chip's helper passes are
tools/repo/helper_checks.py's, shared with the Espressif helper's.

    tools/beken/emulator/helper_check.py [--instance N] [--only GROUP...]

Each group on a device made afresh, started again on the same flash where a
check needs the device switched off and on, and stopped once its checks end:

- start: what it says, the protocol, the layout's refusals (only the download
  slot written), the free heap with 64 KiB writes in flight, the whole flash
  hashed without a watchdog restart, nothing changed outside the slot, and
  a restart asked again (/restart?again=1) starting the helper again;
- restart: ESPHome written into the slot as a plan writes it, the run's
  record, written complete, left as it is as the helper leaves and by the
  bootloader installing ESPHome, and the device's own sectors unchanged;
- verify: what the stock bootloader does with an RBL whose CRCs pass but
  whose firmware does not match its header's hash (docs/beken-research.md);
- wifi: details given that do not join, are refused, join and are heard, or
  join unheard (about twelve minutes);
- own: no Wi-Fi of Sonoff's saved: its own open network, its page there, and
  details given on it.

The instance is 81 unless given (--instance), claimed for this process and
refused where another runs it; the exit status is 0 only if every check
passed.
"""

from __future__ import annotations

import argparse
import contextlib
import dataclasses
import functools
import hashlib
import json
import re
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT), str(ROOT / "tools/beken/emulator")]

from tools.autoflash import helper_protocol, plans, run_record  # noqa: E402
from tools.autoflash import names as device_names  # noqa: E402
from tools.beken import backup, rbl, stock_app  # noqa: E402
from tools.beken.emulator import folders  # noqa: E402
from tools.repo import emulator_instances, fault_verdicts  # noqa: E402
from tools.repo.helper_checks import (  # noqa: E402
    AGAIN, NO_SUCH_NETWORK, NOT_JOINED, STARTED_BY, Device, logged, protocol_checks, raised_after, status_when)
import home_wifi  # noqa: E402
import stage_apply  # noqa: E402  (the slot's staging, as the device's stock updater leaves it)

BK_EMU = ROOT / "tools/beken/emulator/beken-emu.sh"
PINS = json.loads((ROOT / "artifacts/firmware.json").read_text(encoding="utf-8"))
DUMP = folders.FIRMWARES / "Sonoff_S61s_EUPlug_WBBK_01P_V1.3.bin"
# The device's home Wi-Fi, as device_bekensim.py puts it on the air.
HOME_SSID, HOME_PASSWORD = home_wifi.SSID, home_wifi.PASSWORD
# The layout (firmware/helper/libretiny/src/layout_libretiny.h).
BOOTLOADER_END, APP_AT, DOWNLOAD_AT, DOWNLOAD_END = 0x11000, 0x11000, 0x286000, 0x3E0000
RECORD_AT = DOWNLOAD_END - run_record.SIZE
# The sector holding the bootloader's FAL table, on the S61's bootloader.
TABLE_AT = 0xE000
# Where ESPHome keeps its preferences (devices/sonoff-s61/esphome.yaml's kvs).
ESPHOME_PREFERENCES = (0x3EE000, 0x3F6000)
# The least free heap a 64 KiB write may leave (the study's bar for keeping
# WRITE_LIMIT at 64 KiB on this chip).
HEAP_AT_LEAST = 32 * 1024
STARTS_WITHIN = 240
# How long the helper may take to be back on the home network once details
# given have not joined: their try, then straight back to the home network it
# was on (helper_core.c's try_given), with room to spare for an emulator far
# slower than a device.
BACK_WITHIN = 300
UNHEARD = int(re.search(r"^#define GIVEN_UNHEARD_MS (\d+)$", (ROOT / "firmware/helper/core/helper_core.c").read_text(
    encoding="utf-8"), re.MULTILINE).group(1)) / 1000


def helper_rbl() -> bytes:
    return (ROOT / PINS["beken"]["bk7238"]["bridge"]["file"]).read_bytes()


def esphome_rbl() -> bytes:
    return (ROOT / PINS["beken"]["sonoff-s61"]["esphome"]["file"]).read_bytes()


@functools.cache
def dump_mac() -> str:
    """The device's Wi-Fi MAC, which its names are made from: the public
    dump's factory record's (backup.flash_mac), read once."""
    return backup.flash_mac(DUMP.read_bytes())


def interim_name() -> str:
    """The name the helper goes by, at home and on its own network
    (names.interim_name)."""
    return device_names.interim_name(dump_mac())


def flash_with(image: bytes, wifi: bool = True) -> bytes:
    """The public dump with `image` staged in its download slot, as Sonoff's
    updater leaves it, and the home Wi-Fi in its stock store unless not."""
    flash = bytearray(DUMP.read_bytes())
    credentials = {"wifi-ssid": HOME_SSID.encode(), "wifi-pass": HOME_PASSWORD.encode()} if wifi else None
    return bytes(stage_apply.stage(flash, image, credentials))


class Emulated:
    """Instance N of the Beken emulator, its state its own (folders.state)."""

    def __init__(self, n: int) -> None:
        self.n = n
        self.name = f"autoflash-beken-emu-{n}"
        self.state = folders.state(n)
        self.started: subprocess.Popen | None = None
        self.serial_from = 0

    def fresh(self, flash: bytes) -> None:
        self.stop()
        folders.clear(self.state)
        self.state.mkdir(parents=True)
        (self.state / "flash.bin").write_bytes(flash)
        for switch in ("power", "router"):
            (self.state / switch).write_text("on\n", encoding="utf-8")

    def run(self, *args: str, timeout: float = 120) -> subprocess.CompletedProcess:
        return subprocess.run([str(BK_EMU), "--instance", str(self.n), *args], capture_output=True, text=True,
                              timeout=timeout)

    def start(self) -> None:
        """Switched on, as beken-emu.sh device starts it; its serial log read
        from here on. It never reaches eWeLink's stub, which the command waits
        for, so it is left to wait while the device runs."""
        self.serial_from = len(self.serial())
        log = open(self.state.parent / f"helper-check-{self.n}.log", "a", encoding="utf-8")  # noqa: SIM115
        self.started = subprocess.Popen([str(BK_EMU), "--instance", str(self.n), "device"], stdout=log,
                                        stderr=subprocess.STDOUT)
        deadline = time.time() + 60
        while not self.running():
            if time.time() > deadline:
                raise TimeoutError(f"{self.name} did not start: {log.name}")
            time.sleep(1)

    def running(self) -> bool:
        return bool(subprocess.run(["docker", "ps", "-q", "--filter", f"name=^{self.name}$"], capture_output=True,
                                   text=True).stdout.strip())

    def stop(self) -> None:
        """Switched off: its flash kept as it was left (device_bekensim.py)."""
        subprocess.run(["docker", "stop", "-t", "30", self.name], capture_output=True)
        if self.started is not None:
            self.started.wait(60)
            self.started = None

    def exec(self, *command: str) -> str:
        return subprocess.run(["docker", "exec", self.name, *command], capture_output=True, text=True).stdout

    def address(self) -> str | None:
        return fault_verdicts.device_address(self.exec("cat", "/run/autoflash-beken-emu/leases"),
                                             self.exec("cat", "/run/autoflash-beken-emu/dnsmasq.log"))

    def dhcp_names(self) -> list[str]:
        """The names the device asked its router's DHCP for, in order, repeats
        folded, as every suite reads them (fault_verdicts.dhcp_names)."""
        return fault_verdicts.dhcp_names(self.exec("cat", "/run/autoflash-beken-emu/dnsmasq.log"), dump_mac())

    def serial(self) -> bytes:
        try:
            return (self.state / "serial.log").read_bytes()
        except OSError:
            return b""

    def said(self) -> bytes:
        """What its serial port said since it was last started."""
        return self.serial()[self.serial_from:]

    def flash(self) -> bytes:
        return (self.state / "flash.bin").read_bytes()

    def air(self, name: str) -> str:
        try:
            return (self.state / "air" / name).read_text(encoding="utf-8").strip()
        except OSError:
            return ""

    def helper(self, within: float = STARTS_WITHIN) -> Device:
        """The helper, once it answers on the home Wi-Fi."""
        deadline = time.time() + within
        while time.time() < deadline:
            address = self.address()
            if address:
                device = Device(address)
                try:
                    if device.ask("/status")[0] == 200:
                        return device
                except OSError:
                    pass
            time.sleep(3)
        raise TimeoutError(f"the helper did not answer within {within:.0f} s; see {self.state / 'serial.log'}")

    @contextlib.contextmanager
    def on(self):
        """Switched on until the block ends."""
        self.start()
        try:
            yield
        finally:
            self.stop()


Found = list[tuple[str, bool, str]]


def recorder(found: Found):
    def check(name: str, passed: bool, said: bytes = b"") -> None:
        found.append((name, passed, said.decode("utf-8", "replace").strip()[:300] if isinstance(said, bytes)
                      else str(said)[:300]))
    return check


def changed(before: bytes, after: bytes, start: int, end: int) -> list[str]:
    """The sectors of [start, end) that differ."""
    return [f"0x{at:x}" for at in range(start, end, plans.SECTOR)
            if before[at:at + plans.SECTOR] != after[at:at + plans.SECTOR]]


def outside_the_slot(before: bytes, after: bytes, *, also: tuple[int, int] | None = None) -> list[str]:
    """What differs outside the download slot and the app partition, which the
    bootloader writes as it installs - and `also`, a region another firmware
    writes of its own."""
    regions = [(0, BOOTLOADER_END), (DOWNLOAD_END, 0x400000)]
    found = [at for start, end in regions for at in changed(before, after, start, end)]
    return [at for at in found if not also or not also[0] <= int(at, 16) < also[1]]


def start_checks(emulated: Emulated) -> Found:
    found: Found = []
    check = recorder(found)
    staged = flash_with(helper_rbl())
    emulated.fresh(staged)
    with emulated.on():
        device = emulated.helper()
        # Its address taken before the helper's next look at the link (each second).
        status = status_when(device, b"home network: joined", within=10)
        check("it says its name and that it joined the home network",
              status.startswith(b"bridge 5.") and b"home network: joined" in status, status)
        check(f"it is on the home network as {interim_name()}, from its MAC",
              interim_name() in emulated.dhcp_names(),
              " ".join(emulated.dhcp_names()).encode())
        log = emulated.said()
        check("it says in its log what started it", STARTED_BY in log, log[log.find(STARTED_BY):][:60])
        table = protocol_checks(device, check, table_at=TABLE_AT, free_at=0x300000, own_start=APP_AT)
        lines = device.info()
        check("/info: chip bk7238", lines.get("chip") == "bk7238", lines.get("chip", "").encode())
        check("/info names the bootloader's FAL table sector, as on the dump", lines.get("partition table") == "0xe000"
              and table == hashlib.sha256(DUMP.read_bytes()[TABLE_AT:TABLE_AT + plans.SECTOR]).hexdigest(),
              lines.get("partition table", "").encode())
        check("/info: its own image is the app partition", helper_protocol.own_image(lines) == (APP_AT, DOWNLOAD_AT),
              lines.get("own image", "").encode())
        check("/info: the download slot", lines.get("download slot") == "download at 0x286000, 0x15a000 bytes",
              lines.get("download slot", "").encode())
        check("/info: the run's record at the slot's last two sectors",
              helper_protocol.record_place(lines) == RECORD_AT, lines.get(helper_protocol.RECORD_LINE, "").encode())
        check("/info: the most a write holds", helper_protocol.write_limit(lines) == plans.WHOLE_LIMIT
              and lines.get(helper_protocol.WRITE_LIMIT_LINE) == str(plans.WHOLE_LIMIT),
              lines.get(helper_protocol.WRITE_LIMIT_LINE, "").encode())
        check("/info: nothing whole in the slot, no fallback", lines.get("fallback slot") == "none",
              lines.get("fallback slot", "").encode())
        check("/efuse is not served (404)", device.ask("/efuse")[0] == 404)
        check("/update is not served (404)", device.ask("/update", b"\0" * 100)[0] == 404)
        data = bytes(range(256)) * 16
        for name, at, length, whole in (("the bootloader", 0x0, plans.SECTOR, True),
                                        ("the FAL table's sector", TABLE_AT, plans.SECTOR, True),
                                        ("just before its own image", 0x10000, plans.SECTOR, False),
                                        ("the factory record", DOWNLOAD_END, plans.SECTOR, True),
                                        ("OpenBeken's settings sector", 0x3E1000, plans.SECTOR, False),
                                        ("the stock store", 0x3E2000, plans.SECTOR, True),
                                        ("the stock system store", 0x3F6000, plans.SECTOR, False),
                                        ("across the slot's end", DOWNLOAD_END - plans.SECTOR, 2 * plans.SECTOR,
                                         False)):
            code, said = device.write(at, (data * 2)[:length], table, whole=whole)
            check(f"a write of {name} refused", code == helper_protocol.UNSAFE, said)
        for name, at in (("its own image's last sector", DOWNLOAD_AT - plans.SECTOR), ("the factory record",
                                                                                      DOWNLOAD_END)):
            code, said = device.erase(at, plans.SECTOR, table)
            check(f"an erase of {name} refused", code == helper_protocol.UNSAFE, said)
        code, said = device.write(DOWNLOAD_AT, data, table)
        check("a write just after its own image, the slot's first sector, taken", code == 200, said)
        device.erase(DOWNLOAD_AT, plans.SECTOR, table)
        code, said = device.write(RECORD_AT, b"\2" * run_record.SIZE, table)
        check("the run's record written whole into the slot's last sectors", code == 200, said)
        check("restart refused with nothing whole in the slot", device.ask("/restart", b"")[0] == helper_protocol.UNSAFE)
        block = bytes((i * 7) & 0xFF for i in range(plans.WHOLE_LIMIT))
        for offset in range(0, 4 * plans.WHOLE_LIMIT, plans.WHOLE_LIMIT):
            code, said = device.write(0x300000 + offset, block, table)
            if code != 200:
                check("64 KiB writes taken", False, said)
        lines = device.info()
        least = int(lines.get("least free heap", "0"))
        check(f"the least free heap with 64 KiB writes made and Wi-Fi up is {HEAP_AT_LEAST} or more "
              f"(free {lines.get('free heap')}, least {least})", least >= HEAP_AT_LEAST, b"")
        whole_began = time.time()
        code, whole = device.ask("/flash-sha256")
        whole_took = time.time() - whole_began
        starts = emulated.said().count(b"LibreTiny v")
        # Last, as it restarts: with nothing whole in the slot, the bootloader
        # installs nothing and starts it again, as after a power cut.
        again, said_again = device.ask("/restart?again=1", b"")
        deadline = time.time() + STARTS_WITHIN
        while time.time() < deadline and emulated.said().count(b"LibreTiny v") == starts:
            time.sleep(5)
        # Back once /status answers again, each ask's failure caught, and at
        # least one banner since: that it started again is the check, not how
        # many times the serial log says so.
        status = status_when(emulated.helper(), b"bridge 5.", within=STARTS_WITHIN)
    after = emulated.flash()
    check("restart asked again goes ahead with nothing whole in the slot, as switching the device off and on would",
          again == 200 and said_again == AGAIN, said_again)
    check("and the helper starts again, as after a power cut", emulated.said().count(b"LibreTiny v") >= starts + 1
          and status.startswith(b"bridge 5."), status)
    check(f"the whole flash hashed on the device ({whole_took:.0f} s), as it is",
          code == 200 and whole.decode().strip() == hashlib.sha256(after).hexdigest(), whole)
    check("no restart of its own while checked (the watchdog quiet)", starts == 1, str(starts).encode())
    moved = outside_the_slot(staged, after)
    check("nothing changed outside the slot and the app partition", moved == [], " ".join(moved).encode())
    return found


def restart_checks(emulated: Emulated) -> Found:
    """ESPHome written as a plan writes it, the run's record in the tail,
    complete as the computer writes it before the helper leaves, then POST
    /restart: the record left as it is, by the helper and by the bootloader
    installing ESPHome, which then erases the image from the slot's start
    and leaves the slot's end as it was (docs/beken-research.md)."""
    found: Found = []
    check = recorder(found)
    staged = flash_with(helper_rbl())
    emulated.fresh(staged)
    esphome = esphome_rbl()
    with emulated.on():
        device = emulated.helper()
        table = device.info()["partition table sha256"]
        helper = helper_protocol.Helper(device.base.removeprefix("http://"))
        made_up = run_record.Record(kind="sonoff-s61", firmware="esphome", chip="bk7238", flash_size=0x400000,
                                    mac_sha256="00" * 32, run="0123456789ab", begun="2026-11-26",
                                    table_sha256=table, status=run_record.COMPLETE)
        record = run_record.encode(made_up, 1).ljust(run_record.SIZE, b"\xff")
        helper.write(RECORD_AT, record, table)
        first, last, blobs = plans.app_steps("esphome", esphome, DOWNLOAD_AT)
        plan = plans.Plan(name="esphome", title="ESPHome", table_sha256=table, steps=first + last, blobs=blobs,
                          commits_at=DOWNLOAD_AT).check()
        helper.run(plan)
        lines = device.info()
        check("with ESPHome whole in the slot, it is the fallback",
              lines.get("fallback slot") == f"download at 0x286000, 0x{len(esphome):x} bytes",
              lines.get("fallback slot", "").encode())
        _, status = device.ask("/status")
        check("/status no longer says nothing but the helper would start", b"fallback: none" not in status, status)
        code, said = device.ask("/restart", b"")
        check("restart into the download slot taken",
              code == 200 and said == b"Restarting into download at 0x00286000.\n", said)
        deadline = time.time() + STARTS_WITHIN
        esphome_name = device_names.converted_name(dump_mac(), device_names.ESPHOME_PREFIX)
        while time.time() < deadline and esphome_name not in emulated.dhcp_names():
            time.sleep(5)
        log = emulated.said()
        check("the record left as it is as the helper leaves", b"run record" not in log, b"")
        check("no Wi-Fi sector to clear: this helper has none", b"Wi-Fi details cleared" not in log, b"")
        version = rbl.header(esphome).version
        check(f"the bootloader installed ESPHome from the slot ({version})", f"->{version})".encode() in log,
              log[log.find(b"[I/OTA] OTA firmware"):][:200])
        check(f"ESPHome started and joined the home Wi-Fi as {esphome_name}",
              esphome_name in emulated.dhcp_names(), " ".join(emulated.dhcp_names()).encode())
    after = emulated.flash()
    check("the record still there once ESPHome is installed, the run's history",
          after[RECORD_AT:DOWNLOAD_END] == record, after[RECORD_AT:RECORD_AT + 64])
    moved = outside_the_slot(staged, after, also=ESPHOME_PREFERENCES)
    check("nothing changed outside the slot and the app partition but ESPHome's preferences", moved == [],
          " ".join(moved).encode())
    return found


def verify_checks(emulated: Emulated) -> Found:
    """The question the study left open (U3): does the stock bootloader write
    the app before it finds that an image whose CRCs pass carries firmware
    other than its header's hash says? ESPHome's RBL, its header's raw hash
    changed and its CRC made again, staged over Sonoff's own app."""
    found: Found = []
    esphome = esphome_rbl()
    header = rbl.header(esphome)
    spoilt = dataclasses.replace(header, raw_hash=header.raw_hash ^ 0x1).pack() + esphome[rbl.HEADER:]
    staged = flash_with(spoilt)
    emulated.fresh(staged)
    with emulated.on():
        deadline = time.time() + STARTS_WITHIN
        while time.time() < deadline and b"[device] the app starts" not in emulated.said():
            time.sleep(5)
        time.sleep(20)
        log = emulated.said()
    after = emulated.flash()
    app_before = stock_app.unstripe(staged[APP_AT:DOWNLOAD_AT])
    app_after = stock_app.unstripe(after[APP_AT:DOWNLOAD_AT])
    written = app_before != app_after
    began = b"upgrade(" in log
    found.append(("the bootloader took up the image (its CRCs pass)", began,
                  log[log.find(b"[I/OTA]"):][:400].decode("utf-8", "replace")))
    found.append((f"what became of the app: {'written over' if written else 'left as it was'}; the log: "
                  + " | ".join(line.strip() for line in log.decode("utf-8", "replace").splitlines()
                               if "OTA" in line and ("verify" in line.lower() or "fail" in line.lower()
                                                     or "hash" in line.lower()))[:300], True, ""))
    starts = b"Sonoff's firmware" if b"the app starts: Sonoff's firmware" in log else b"another firmware"
    found.append((f"what started after: {starts.decode()}", True, ""))
    return found


def wifi_checks(emulated: Emulated) -> Found:
    """POST /wifi: refused where no network can have them; no network of that
    name; the home network's name with a wrong password; then its own details,
    joined and heard; then given again and nothing reaching it there, taken
    back. The password never in its log."""
    found: Found = []
    check = recorder(found)
    emulated.fresh(flash_with(helper_rbl()))
    wrong = {"ssid": HOME_SSID, "password": "not the home network's password"}
    with emulated.on():
        device = emulated.helper()
        code, said = device.ask("/wifi", b"ssid=" + b"x" * 33 + b"&password=")
        check("Wi-Fi details no network can have refused", code == helper_protocol.MALFORMED, said)
        for name, given, words in (("no network of that name", NO_SUCH_NETWORK, b"no network of that name"),
                                   ("the password refused", wrong, b"refused, the password may be wrong")):
            code, said = device.ask("/wifi", urllib.parse.urlencode(given).encode())
            check(f"details given ({name}) taken, to be tried", code == helper_protocol.TRYING, said)
            said = status_when(device, b"wifi given: not joined", b"home network: joined", within=BACK_WITHIN)
            check(f"details given ({name}) did not join, said why, the helper back with its own",
                  b"wifi given: not joined: " + words in said and b"home network: joined" in said, said)
        given = urllib.parse.urlencode({"ssid": HOME_SSID, "password": HOME_PASSWORD}).encode()
        code, said = device.ask("/wifi", given)
        check("the home network's details taken", code == helper_protocol.TRYING, said)
        said = status_when(device, b"wifi given: joined", within=BACK_WITHIN)
        check("and joined, kept once heard there", b"home network: joined" in said and b"wifi given: joined" in said,
              said)
        code, said = device.ask("/wifi", given)
        check("given again", code == helper_protocol.TRYING, said)
        time.sleep(UNHEARD + 30)   # nothing asked of it meanwhile
        log = emulated.said()
        taken_back = log.rfind(b"nothing reached the bridge with the Wi-Fi details given")
        check("joined where nothing reached it, taken back, its own network raised",
              taken_back > 0 and b"AP ready" in log[taken_back:], b"")
    log = emulated.said()
    until = log.rfind(b"nothing reached the bridge with the Wi-Fi details given")
    check("back on the home network once they did not join, its own not raised",
          NOT_JOINED in log and not raised_after(log[:until], NOT_JOINED), b"")
    check("the passwords given never logged", not logged(log, NO_SUCH_NETWORK["password"])
          and not logged(log, wrong["password"]) and not logged(log, HOME_PASSWORD), b"")
    return found


# What the computer on the device's Wi-Fi does on its own network: joins it
# (computer/bin/wifi), reads the page, gives the home network's details.
ON_ITS_OWN_NETWORK = """
import json, subprocess, sys, urllib.parse, urllib.request
name, given = sys.argv[1], sys.argv[2].encode()
done = {"join": subprocess.run(["wifi", "join", name], capture_output=True, text=True).returncode}
with urllib.request.urlopen("http://192.168.4.1/", timeout=60) as answer:
    done["page"] = answer.read().decode("utf-8", "replace")
request = urllib.request.Request("http://192.168.4.1/wifi", data=given, method="POST")
with urllib.request.urlopen(request, timeout=60) as answer:
    done["wifi"] = answer.status
subprocess.run(["wifi", "home"], capture_output=True)
print(json.dumps(done))
"""


def own_checks(emulated: Emulated) -> Found:
    """No Wi-Fi of Sonoff's saved: it raises its own open network at once,
    named for its MAC; a computer joining it reads its page (UTF-8) and gives
    it the home network's details, which it joins."""
    found: Found = []
    check = recorder(found)
    emulated.fresh(flash_with(helper_rbl(), wifi=False))
    with emulated.on():
        deadline = time.time() + STARTS_WITHIN
        while time.time() < deadline and not emulated.air("network"):
            time.sleep(3)
        network = emulated.air("network")
        check(f"its own open network on the air, named {interim_name()}, from its MAC",
              network == interim_name(), network.encode())
        check("it said so", b"AP ready: " + network.encode() in emulated.said(), b"")
        given = urllib.parse.urlencode({"ssid": HOME_SSID, "password": HOME_PASSWORD})
        done = emulated.run("--no-api", "computer", "-c", ON_ITS_OWN_NETWORK, network, given, timeout=600)
        try:
            answers = json.loads(done.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            answers = {}
        page = answers.get("page", "")
        check("a computer joins it and reads its page, which says it is UTF-8",
              answers.get("join") == 0 and "<meta charset=utf-8>" in page and "<h2>Your Wi-Fi</h2>" in page,
              (done.stdout + done.stderr)[-300:].encode())
        check("the details given there taken", answers.get("wifi") == helper_protocol.TRYING, b"")
        device = emulated.helper(BACK_WITHIN)
        said = status_when(device, b"wifi given: joined", within=BACK_WITHIN)
        check("it joined the home network with them, on it as on its own network",
              b"home network: joined" in said and b"wifi given: joined" in said
              and network in emulated.dhcp_names(), said)
    return found


GROUPS = {"start": start_checks, "restart": restart_checks, "verify": verify_checks, "wifi": wifi_checks,
          "own": own_checks}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--instance", type=int, default=81, help="the emulator instance (default 81)")
    parser.add_argument("--only", nargs="+", choices=list(GROUPS), help="these groups alone")
    args = parser.parse_args(argv)
    emulator_instances.take("beken", args.instance)
    subprocess.run([str(BK_EMU), "dump"], check=True)
    emulated = Emulated(args.instance)
    passed = True
    for group in args.only or GROUPS:
        try:
            found = GROUPS[group](emulated)
        except (TimeoutError, OSError, helper_protocol.HelperError) as exc:
            found = [(f"{group}: {exc}", False, "")]
        finally:
            emulated.stop()
        for name, ok, said in found:
            print(f"bk7238 {group}: {'PASS' if ok else 'FAIL'}  {name}" + ("" if ok else f": {said}"), flush=True)
        passed &= all(ok for _, ok, _ in found)
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
