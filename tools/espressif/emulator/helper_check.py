#!/usr/bin/env python3
"""The helper's own checks, tried on the helper itself: each chip's published
build (artifacts/firmware.json's bridge) started in the emulator's QEMU, with
no cloud and no stock firmware, and its endpoints and refusals tried over a
port QEMU forwards (archive/bridge/README.md says what each should do).

    tools/espressif/emulator/helper_check.py [esp32c3] [esp32]

The device is made up: ESPHome's bootloader, Sonoff's S60 table, the helper
in ota_1 and an empty ota_0 (so it has no fallback), and saved Wi-Fi for
QEMU's own open network, so the helper joins it as it would a home network.
Then, each on a device made afresh: what the Tasmota route needs of it (its
boot selection left alone, a restart onto a new table), the Wi-Fi in its
sector as a move sends it (helper_protocol.with_wifi), joined with no Wi-Fi
of Sonoff's saved, erased before a restart, and the helper fallen back to
with it gone raising its own network; the helper in app0 on Tasmota's table, as a move from Tasmota runs it,
restarting into Tasmota's safeboot written under it; and Wi-Fi details given to it (POST /wifi), which take about four
minutes.
Each chip runs in a container of its own, started again on the same flash
where a check needs the device switched off and on, and stopped once its
checks end; the exit status is 0 only if every check passed.
"""

from __future__ import annotations

import contextlib
import hashlib
import re
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from tools.autoflash import helper_protocol, imprint, kinds, plans  # noqa: E402
from tools.autoflash.routes.espressif.helper import RECORD_PAST_IMAGE  # noqa: E402
from tools.espressif import chips, flashmap, layouts, nvs_image, tasmota_release  # noqa: E402

IMAGE = "autoflash-emu"
MAC = "12:34:56:ab:cd:ef"
# QEMU's own open network, which its emulated Wi-Fi offers (lcgamboa's QEMU).
QEMU_NETWORK = b"PICSimLabWifi"
LAYOUT = layouts.SONOFF_DUAL_OTA
TABLE_END = plans.TABLE_ADDRESS + plans.SECTOR
STARTS_WITHIN = 120
# How long a request to the helper may take (Device.ask).
ASK_WITHIN = 60
# How long a group of checks keeps its emulator, past the helper starting:
# a container left running out lives no longer than this (emulator()).
CHECKS_WITHIN = 600
QEMU = {
    "esp32c3": ("qemu-system-riscv32 -machine esp32c3-picsimlab "
                "-global driver=nvram.esp32c3.efuse,property=drive,value=efuse "
                "-global driver=esp32c3.gpio,property=gpio_in,value=0x3fffff -net nic,model=esp32c3_wifi"),
    "esp32": ("qemu-system-xtensa -machine esp32-picsimlab "
              "-global driver=nvram.esp32.efuse,property=drive,value=efuse "
              "-global driver=esp32.gpio,property=strap_mode,value=0x12 "
              "-global driver=esp32.gpio,property=gpio_in,value=0xffffffff "
              "-global driver=esp32.gpio,property=gpio_in1,value=0xff -net nic,model=esp32_wifi"),
}


def flash_for(chip: chips.Chip) -> bytes:
    flash = bytearray(b"\xff" * 0x400000)
    bootloader = chip.file("bootloader").read_bytes()
    flash[chip.bootloader_at:chip.bootloader_at + len(bootloader)] = bootloader
    table = (ROOT / LAYOUT.table_file).read_bytes()
    flash[plans.TABLE_ADDRESS:plans.TABLE_ADDRESS + len(table)] = table
    wifi = nvs_image.build([
        nvs_image.Item("nvs.net80211", "sta.ssid", "blob",
                       struct.pack("<I", len(QEMU_NETWORK)) + QEMU_NETWORK.ljust(32, b"\0")),
        nvs_image.Item("nvs.net80211", "sta.pswd", "blob", b"\0" * 65)], LAYOUT.otadata - LAYOUT.nvs)
    flash[LAYOUT.nvs:LAYOUT.nvs + len(wifi)] = wifi
    selection = plans.otadata_selecting(1)
    flash[LAYOUT.otadata:LAYOUT.otadata + len(selection)] = selection
    app = chip.bridge_app()
    flash[LAYOUT.ota[1]:LAYOUT.ota[1] + len(app)] = app
    return bytes(flash)


def efuse_for(chip: chips.Chip) -> bytes:
    # The ESP32-C3's bootloader wants revision 3 or later.
    return flashmap.esp32c3_efuse(MAC, 3) if chip is chips.ESP32C3 else flashmap.esp32_efuse(MAC)


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class Device:
    def __init__(self, port: int) -> None:
        self.base = f"http://127.0.0.1:{port}"

    def ask(self, path: str, data: bytes | None = None) -> tuple[int, bytes]:
        request = urllib.request.Request(self.base + path, data=data, method="POST" if data is not None else "GET")
        try:
            with urllib.request.urlopen(request, timeout=ASK_WITHIN) as answer:
                return answer.status, answer.read()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read()

    def write(self, at: int, data: bytes, table: str, whole: bool = False, sha: str | None = None):
        sha = sha or hashlib.sha256(data).hexdigest()
        return self.ask(f"/write?at={at:#x}&sha256={sha}&table={table}&whole={int(whole)}", data)

    def cut_off_write(self, at: int, data: bytes, table: str) -> tuple[int, bytes]:
        """A write whose body stops half way, this side closing its end: the
        helper's answer, by its status."""
        host, port = self.base.removeprefix("http://").split(":")
        sha = hashlib.sha256(data).hexdigest()
        with socket.create_connection((host, int(port)), timeout=ASK_WITHIN) as sock:
            sock.sendall(f"POST /write?at={at:#x}&sha256={sha}&table={table}&whole=0 HTTP/1.1\r\n"
                         f"Host: {host}\r\nContent-Length: {len(data)}\r\n\r\n".encode() + data[:len(data) // 2])
            sock.shutdown(socket.SHUT_WR)
            answer = b""
            while chunk := sock.recv(4096):
                answer += chunk
        status = answer.split(b" ", 2)[1] if answer.startswith(b"HTTP/") else b"0"
        return int(status), answer.partition(b"\r\n\r\n")[2]

    def info(self) -> dict[str, str]:
        _, info = self.ask("/info")
        return dict(line.split(": ", 1) for line in info.decode().splitlines()[1:] if ": " in line)


def checks(chip: chips.Chip, device: Device) -> list[tuple[str, bool, str]]:
    """Each check's name, whether it passed, and what the helper said."""
    found = []

    def check(name: str, passed: bool, said: bytes = b"") -> None:
        found.append((name, passed, said.decode("utf-8", "replace").strip()))

    code, page = device.ask("/")
    check("its page says it is UTF-8, as its form sends a Wi-Fi name", code == 200 and b"<meta charset=utf-8>" in page)
    lines = device.info()
    table = lines.get("partition table sha256", "")
    check("/info names the table", table == LAYOUT.table_sha256)
    check("/info says where the bootloader is, as chips.py does",
          lines.get("bootloader") == f"0x{chip.bootloader_at:x}", lines.get("bootloader", "").encode())
    check("/info says the flash size", lines.get("flash size") == str(0x400000))
    own_end = helper_protocol.own_image(lines)[1] or 0
    check("/info says the most a write holds", helper_protocol.write_limit(lines) == plans.WHOLE_LIMIT
          and lines.get(helper_protocol.WRITE_LIMIT_LINE) == str(plans.WHOLE_LIMIT),
          lines.get(helper_protocol.WRITE_LIMIT_LINE, "").encode())
    check("/info says where the run's record goes, past its image, its Wi-Fi sector and one more",
          helper_protocol.record_place(lines) == own_end + RECORD_PAST_IMAGE,
          lines.get(helper_protocol.RECORD_LINE, "").encode())
    code, body = device.ask(f"/flash?at={plans.TABLE_ADDRESS:#x}&len={plans.SECTOR:#x}")
    check("a ranged read", code == 200 and hashlib.sha256(body).hexdigest() == table)
    code, body = device.ask(f"/flash-sha256?at={plans.TABLE_ADDRESS:#x}&len={plans.SECTOR:#x}")
    check("a ranged hash", body.decode().strip() == table, body)
    check("a read past the flash refused", device.ask("/flash?at=0x3ff000&len=0x2000")[0] == helper_protocol.OUTSIDE)
    check("a read beyond the flash refused", device.ask("/flash?at=0x800000&len=0x10")[0] == helper_protocol.OUTSIDE)
    check("a range badly formed refused", device.ask("/flash?at=0x1000")[0] == helper_protocol.MALFORMED)
    data = bytes(range(256)) * 16 + b"tail"
    code, said = device.write(LAYOUT.ota[1] + plans.SECTOR, data, table)
    check("a write over its own image refused", code == helper_protocol.UNSAFE, said)
    code, said = device.write(LAYOUT.ota[1] + plans.SECTOR, b"\0" * plans.WHOLE_LIMIT, table)
    check("a refusal before the body is read arrives whole", code == helper_protocol.UNSAFE
          and said.startswith(b"0x"), said)
    code, said = device.write(0x100000, data, "0" * 64)
    check("a write for another table refused", code == helper_protocol.UNSAFE, said)
    code, said = device.write(0x100000, data, table, sha="1" * 64)
    check("bytes spoilt on the way refused", code == helper_protocol.SPOILT, said)
    code, said = device.cut_off_write(0x100000, data, table)
    check("a write cut off part way said so", code == helper_protocol.CUT_OFF, said)
    code, said = device.write(0x100000, data, table, sha="x" * 64)
    check("a write badly formed refused", code == helper_protocol.MALFORMED, said)
    code, said = device.write(0x7000, data, table)
    check("below the table, only whole", code == helper_protocol.UNSAFE, said)
    code, said = device.write(chip.bootloader_at, data, table)
    check("the bootloader written other than whole refused", code == helper_protocol.UNSAFE, said)
    code, said = device.write(chip.bootloader_at + plans.SECTOR, data, table, whole=True)
    check("below the table, only at the bootloader", code == helper_protocol.UNSAFE, said)
    over_the_table = b"\xff" * (plans.TABLE_ADDRESS + plans.SECTOR - chip.bootloader_at)
    code, said = device.write(chip.bootloader_at, over_the_table, table, whole=True)
    check("a bootloader running into the table refused", code == helper_protocol.UNSAFE, said)
    _, current = device.ask(f"/flash?at={plans.TABLE_ADDRESS:#x}&len={plans.SECTOR:#x}")
    code, said = device.write(plans.TABLE_ADDRESS, current, table, whole=True)
    check("the table written whole, the same bytes", code == 200 and b"written: 0 of 1" in said, said)
    code, said = device.write(plans.TABLE_ADDRESS, current, table)
    check("the table refused other than whole", code == helper_protocol.UNSAFE, said)
    _, up_to_the_table = device.ask(f"/flash?at={chip.bootloader_at:#x}&len={plans.TABLE_ADDRESS - chip.bootloader_at:#x}")
    code, said = device.write(chip.bootloader_at, up_to_the_table, table, whole=True)
    check("a bootloader right up to the table taken", code == 200 and b"written: 0 of" in said, said)
    code, said = device.write(0x3FF000, data + data, table)
    check("a write past the flash refused", code == helper_protocol.UNSAFE, said)
    code, said = device.write(0x800000, data, table)
    check("a write beyond the flash refused", code == helper_protocol.UNSAFE, said)
    code, said = device.write(0x100800, data, table)
    check("a write off a sector's start refused", code == helper_protocol.UNSAFE, said)
    code, said = device.write(0x100000, b"\0" * (plans.WHOLE_LIMIT + 1), table)
    check("a write over the limit refused", code == helper_protocol.MALFORMED, said)
    for name, at in (("just before", LAYOUT.ota[1] - plans.SECTOR), ("just after", own_end)):
        code, said = device.write(at, data[:plans.SECTOR], table)
        check(f"a write {name} its own image taken", code == 200, said)
        device.ask(f"/erase?at={at:#x}&len={plans.SECTOR:#x}&table={table}", b"")
    code, said = device.write(0x100000, data, table)
    check("a write", code == 200 and b"written: 2 of 2" in said, said)
    code, said = device.write(0x100000, data, table)
    check("the same write again rewrites nothing", code == 200 and b"written: 0 of 2" in said, said)
    padded = plans.padded(data)
    _, body = device.ask(f"/flash-sha256?at=0x100000&len={len(padded):#x}")
    check("it reads back, its last sector cleared", body.decode().strip() == hashlib.sha256(padded).hexdigest())
    code, said = device.ask(f"/erase?at=0x100000&len=0x2000&table={table}", b"")
    check("an erase", code == 200 and b"erased: 2 of 2" in said, said)
    _, body = device.ask("/flash-sha256?at=0x100000&len=0x2000")
    check("it is clear", body.decode().strip() == plans.erased_sha256(0x2000))
    check("an erase below the table refused",
          device.ask(f"/erase?at=0x7000&len=0x1000&table={table}", b"")[0] == helper_protocol.UNSAFE)
    check("an erase of nothing refused",
          device.ask(f"/erase?at=0x100000&len=0&table={table}", b"")[0] == helper_protocol.UNSAFE)
    check("an erase not whole sectors refused",
          device.ask(f"/erase?at=0x100000&len=0x800&table={table}", b"")[0] == helper_protocol.UNSAFE)
    _, settings = device.ask(f"/flash?at={TABLE_END:#x}&len={plans.SECTOR:#x}")
    code, said = device.ask(f"/erase?at={TABLE_END:#x}&len={plans.SECTOR:#x}&table={table}", b"")
    check("an erase from the table's end taken", code == 200, said)
    device.write(TABLE_END, settings, table)   # the saved Wi-Fi back, which it starts with
    check("an erase badly formed refused",
          device.ask(f"/erase?at=0x100000&table={table}", b"")[0] == helper_protocol.MALFORMED)
    bootloader = chip.file("bootloader").read_bytes()
    code, said = device.write(chip.bootloader_at, bootloader, table, whole=True)
    check("the bootloader written whole, the same bytes", code == 200 and b"written: 0 of" in said, said)
    check("restart refused with this helper the next start",
          device.ask("/restart", b"")[0] == helper_protocol.UNSAFE)
    return found


def put_app(device: Device, app: bytes, table: str) -> None:
    """`app` into ota_0, the slot the helper does not run from."""
    helper = helper_protocol.Helper(device.base.removeprefix("http://"))
    data = plans.padded(app)
    for offset in range(0, len(data), plans.WHOLE_LIMIT):
        helper.write(LAYOUT.ota[0] + offset, data[offset:offset + plans.WHOLE_LIMIT], table)


def selection_checks(chip: chips.Chip, work: Path) -> list[tuple[str, bool, str]]:
    """The helper, starting, makes ota_0 its fallback only once it holds a whole
    image that verifies, and is not the helper again: part of an app there (an
    upload or ESPHome cut off) is never started, nor the copy the helper left
    where it moved from. Then the bootloader and the table, written, leave the
    fallback as it is, as does one in the helper's own slot past its image (the
    run's record); a write above them elsewhere makes the helper the next start. The
    chip's first kind's ESPHome stands for an app other than the helper. The
    device switched off and on after each."""
    found = []
    app, helper = other_app(chip), chip.bridge_app()
    for name, data, fallback in (("part of an app in the peer slot is never selected", app[:len(app) // 2], "none"),
                                 ("the helper again in the peer slot is no fallback", helper, "none"),
                                 ("a whole app in the peer slot is selected as it starts", app, "ota_0")):
        (work / "flash.bin").write_bytes(flash_for(chip))
        with emulator(chip, work) as device:
            put_app(device, data, device.info()["partition table sha256"])
        with emulator(chip, work) as device:
            said = device.info().get("fallback slot", "")
            found.append((name, said.split(" ")[0] == fallback, said))
            if fallback != "none":
                table = device.info()["partition table sha256"]
                put_app(device, data, table)   # the same again: nothing written
                device.write(chip.bootloader_at, chip.file("bootloader").read_bytes(), table, whole=True)
                device.write(plans.TABLE_ADDRESS, (ROOT / LAYOUT.table_file).read_bytes(), table, whole=True)
                said = device.info().get("fallback slot", "")
                found.append(("the bootloader and the table written leave the fallback",
                              said.split(" ")[0] == fallback, said))
                # The run's record, in its own slot past its image (in_own_tail).
                own_end = helper_protocol.own_image(device.info())[1]
                device.write(own_end + plans.SECTOR, b"\2" * plans.SECTOR, table)
                said = device.info().get("fallback slot", "")
                found.append(("a write in its own slot past its image leaves the fallback",
                              said.split(" ")[0] == fallback, said))
                device.write(0x100000, b"\1" * plans.SECTOR, table)
                said = device.info().get("fallback slot", "")
                found.append(("a write makes the helper the next start first", said == "none", said))
    return found


def other_app(chip: chips.Chip) -> bytes:
    """An app that is not the helper, for the chip: its first kind's ESPHome,
    as published (its Wi-Fi placeholders left as they are)."""
    from tools.autoflash.routes.espressif import images
    kind = next(kind for kind in kinds.READY if kind.chip == chip.key)
    return images.published_image(kind)


def start(chip: chips.Chip, work: Path, within: float) -> tuple[str, int]:
    """The device on `work`'s flash started in a container of its own, its
    name and the port forwarded to the helper: as switched on. The container
    goes once it has run STARTS_WITHIN + `within` s, should nothing stop it.
    Its network only reaches this computer by that port (restrict=on): the
    container shares this computer's (--network host)."""
    port, name = free_port(), f"autoflash-helper-check-{chip.key}-{time.time_ns()}"
    qemu = (f"/opt/qemu/bin/{QEMU[chip.key]} -net user,restrict=on,hostfwd=tcp:127.0.0.1:{port}-:80 "
            "-L /opt/qemu/pc-bios -display none -no-reboot -serial file:/work/uart.log -monitor none "
            "-drive file=/work/flash.bin,if=mtd,format=raw -drive file=/work/efuse.bin,if=none,format=raw,id=efuse")
    subprocess.run(["docker", "run", "-d", "--rm", "--name", name, "--network", "host", "-v", f"{work}:/work",
                    "--entrypoint", "/usr/bin/timeout", IMAGE, str(int(STARTS_WITHIN + within)), *qemu.split()],
                   check=True, capture_output=True)
    return name, port


@contextlib.contextmanager
def emulator(chip: chips.Chip, work: Path, within: float = CHECKS_WITHIN):
    """The device on `work`'s flash, started, until the block ends: as switched
    on, then off, once its helper answers (start)."""
    name, port = start(chip, work, within)
    try:
        device = Device(port)
        deadline = time.time() + STARTS_WITHIN
        while True:
            try:
                if device.ask("/status")[0] == 200:
                    break
            except OSError:
                pass
            if time.time() > deadline:
                raise TimeoutError(f"the helper did not answer within {STARTS_WITHIN} s; see {work}/uart.log")
            time.sleep(2)
        yield device
    finally:
        subprocess.run(["docker", "stop", name], capture_output=True)


# What the helper says as it starts, on its serial port, of the network it is
# on: its own raised, with no Wi-Fi details; or the home network joined.
OWN_NETWORK, JOINING = b"AP ready", b"joining the home network"


def network_it_starts_on(chip: chips.Chip, work: Path) -> bytes:
    """What the helper says of its network as it starts on `work`'s flash
    (OWN_NETWORK or JOINING), off its serial port: its own network may not
    be reached from here. b"" where it says neither within STARTS_WITHIN."""
    (work / "uart.log").unlink(missing_ok=True)
    name, _ = start(chip, work, 0)
    try:
        deadline = time.time() + STARTS_WITHIN
        while time.time() < deadline:
            log = (work / "uart.log").read_bytes() if (work / "uart.log").exists() else b""
            for said in (OWN_NETWORK, JOINING):
                if said in log:
                    return said
            time.sleep(2)
        return b""
    finally:
        subprocess.run(["docker", "stop", name], capture_output=True)


def layout_checks(chip: chips.Chip, work: Path) -> list[tuple[str, bool, str]]:
    """What the Tasmota route needs of the helper, on a device as it starts:
    with no boot selection left and no app in the other slot, a write writes
    no selection (pin_self), as Safeboot's bytes are where Sonoff's was; and
    /restart, refused while nothing but the helper would start, restarts once
    another partition table is written (the new table's to choose)."""
    (work / "flash.bin").write_bytes(flash_for(chip))
    found = []
    with emulator(chip, work) as device:
        table = device.info()["partition table sha256"]
        spoilt = bytes(range(256)) * 32   # no selection in it
        device.write(LAYOUT.otadata, spoilt, table)
        code, said = device.write(0x100000, b"\1" * plans.SECTOR, table)
        _, now = device.ask(f"/flash?at={LAYOUT.otadata:#x}&len={len(spoilt):#x}")
        found.append(("with no selection and no other app, a write writes no selection",
                      code == 200 and now == spoilt, said))
        code, said = device.ask("/restart", b"")
        found.append(("restart refused while only the helper would start", code == helper_protocol.UNSAFE, said))
        other = layouts.SONOFF_TH_ELITE.table
        code, said = device.write(plans.TABLE_ADDRESS, other, table, whole=True)
        found.append(("another table written whole", code == 200, said))
        code, said = device.ask("/restart", b"")
        found.append(("restart on another table goes ahead", code == 200 and b"new partition table" in said, said))
    return found


# Wi-Fi details no network has (POST /wifi), and how long the helper may take
# to be back on the home network once they have not joined: their try, and its
# own network raised until it tries the home one again (HOME_RETRY_EVERY_MS).
NO_SUCH_NETWORK = {"ssid": "autoflash-no-such-network", "password": "a made-up password"}
BACK_WITHIN = 300
# How long details given that joined are kept with nothing reaching the helper.
UNHEARD = int(re.search(r"^#define GIVEN_UNHEARD_MS (\d+)$", (ROOT / "archive/bridge/core/helper_core.c").read_text(
    encoding="utf-8"), re.MULTILINE).group(1)) / 1000


# How long wifi_checks keeps its emulator: two waits for the helper to be
# back, the details kept unheard and the look after, and each request.
WIFI_ASKS = 7
WIFI_WITHIN = 2 * BACK_WITHIN + UNHEARD + 15 + WIFI_ASKS * ASK_WITHIN


def logged(log: bytes, secret: str) -> bool:
    """Whether `secret` is in `log` as given or as a form sent it (POST
    /wifi's form encoding, or quoted in a URL)."""
    return any(form.encode() in log for form in
               {secret, urllib.parse.quote_plus(secret), urllib.parse.quote(secret)})


def raised_after(log: bytes, said: bytes, line: bytes = b"AP ready") -> bool:
    """Whether `line` is in `log` after the first `said`: the helper's own
    network raised once something happened, not as it first started."""
    at = log.find(said)
    return at >= 0 and line in log[at + len(said):]


# The helper's line as details given do not join (helper_core.c's try_given).
NOT_JOINED = b"the Wi-Fi details given did not join"


def status_when(device: Device, wanted: bytes, within: float) -> bytes:
    """/status once it says `wanted`, or the last it said within `within` s:
    the helper is away while it tries Wi-Fi details, or on its own network."""
    deadline, said = time.time() + within, b""
    while time.time() < deadline:
        try:
            code, said = device.ask("/status")
            if code == 200 and wanted in said:
                return said
        except OSError:
            pass
        time.sleep(3)
    return said


def wifi_checks(chip: chips.Chip, work: Path) -> list[tuple[str, bool, str]]:
    """Wi-Fi details given (POST /wifi): refused where no network can have
    them; tried, and none joined, said on /status, the helper back on the home
    network with its own details after; then the home network's own, joined;
    then given again and nothing reaching it there (GIVEN_UNHEARD_MS), taken
    back and its own network raised. The password never in its log."""
    (work / "flash.bin").write_bytes(flash_for(chip))
    found = []
    with emulator(chip, work, WIFI_WITHIN) as device:
        code, said = device.ask("/wifi", b"ssid=" + b"x" * 33 + b"&password=")
        found.append(("Wi-Fi details no network can have refused", code == helper_protocol.MALFORMED, said))
        code, said = device.ask("/wifi", urllib.parse.urlencode(NO_SUCH_NETWORK).encode())
        found.append(("Wi-Fi details taken, to be tried", code == helper_protocol.TRYING, said))
        said = status_when(device, b"wifi given: not joined", BACK_WITHIN)
        found.append(("details that did not join said why, the helper back with its own",
                      b"wifi given: not joined: no network of that name" in said, said))
        given = urllib.parse.urlencode({"ssid": QEMU_NETWORK.decode(), "password": ""}).encode()
        code, said = device.ask("/wifi", given)
        found.append(("the home network's details taken", code == helper_protocol.TRYING, said))
        said = status_when(device, b"wifi given: joined", BACK_WITHIN)
        found.append(("and joined", b"home network: joined" in said and b"wifi given: joined" in said, said))
        code, said = device.ask("/wifi", given)
        found.append(("given again", code == helper_protocol.TRYING, said))
        time.sleep(UNHEARD + 15)   # nothing asked of it meanwhile
        # Its own network up again, where it stays: the emulator's own station
        # joins it once it is on the air (lcgamboa/qemu #15), and this computer
        # does not reach it there. Its log says so.
        log = (work / "uart.log").read_bytes()
        taken_back = log.rfind(b"nothing reached the bridge with the Wi-Fi details given")
        found.append(("joined where nothing reached it, taken back, its own network raised",
                      taken_back > 0 and b"AP ready" in log[taken_back:], ""))
    log = (work / "uart.log").read_bytes()
    found.append(("its own network raised once they did not join", raised_after(log, NOT_JOINED), ""))
    found.append(("the password given never logged", not logged(log, NO_SUCH_NETWORK["password"]), ""))
    return found


def wifi_sector_checks(chip: chips.Chip, work: Path) -> list[tuple[str, bool, str]]:
    """The helper as a move sends it, its Wi-Fi sector trailing it
    (helper_protocol.with_wifi), on a device with no Wi-Fi of Sonoff's
    saved, as on one moved from Tasmota, an app beside it to restart into:
    its image the published one, byte for byte; it joins the network in the
    sector, as it would Sonoff's; a restart erases the sector first, read
    back clear (helper_core.c's core_clear_wifi_sector); and started again with it gone
    - the firmware it restarted into not starting, the bootloader falling
    back to the helper - it raises its own network."""
    flash = bytearray(flash_for(chip))
    flash[LAYOUT.nvs:LAYOUT.otadata] = b"\xff" * (LAYOUT.otadata - LAYOUT.nvs)
    published = chip.bridge_app()
    sent = helper_protocol.with_wifi(published, QEMU_NETWORK.decode(), "")
    flash[LAYOUT.ota[1]:LAYOUT.ota[1] + len(sent)] = sent
    other = other_app(chip)
    flash[LAYOUT.ota[0]:LAYOUT.ota[0] + len(other)] = other
    (work / "flash.bin").write_bytes(bytes(flash))
    found = []
    with emulator(chip, work, BACK_WITHIN) as device:
        said = status_when(device, b"home network: joined", BACK_WITHIN)
        found.append(("its Wi-Fi in the sector past its image, joined with none of Sonoff's saved",
                      b"home network: joined" in said, said))
        start_at, end = helper_protocol.own_image(device.info())
        _, digest = device.ask(f"/flash-sha256?at={start_at:#x}&len={len(published):#x}")
        found.append(("its image the published one, byte for byte",
                      digest.decode().strip() == hashlib.sha256(published).hexdigest(), digest))
        code, said = device.ask("/restart", b"")
        found.append(("a restart into the app beside it taken", code == 200, said))
        time.sleep(5)   # it erases, answers, then restarts: QEMU ends there (-no-reboot)
    flash = bytearray((work / "flash.bin").read_bytes())
    found.append(("the Wi-Fi sector erased before the restart, read back clear",
                  flash[end:end + plans.SECTOR] == b"\xff" * plans.SECTOR and
                  b"Wi-Fi details cleared" in (work / "uart.log").read_bytes(), ""))
    # The bootloader falling back to the helper, as it does where the firmware
    # restarted into fails: the helper selected again.
    flash[LAYOUT.otadata:LAYOUT.otadata + plans.OTADATA_SIZE] = plans.otadata_selecting(1)
    (work / "flash.bin").write_bytes(bytes(flash))
    said = network_it_starts_on(chip, work)
    found.append(("fallen back to, with no Wi-Fi details left, it raises its own network", said == OWN_NETWORK,
                  said))
    return found


def not_the_helper(chip: chips.Chip) -> bytes:
    """An app that verifies and is not the helper, small enough for Tasmota's
    safeboot slot, where ESPHome is not: the helper, its project named
    another (plans.APP_PROJECT_AT), its checksum and hash made again."""
    app = bytearray(chip.bridge_app())
    app[plans.APP_PROJECT_AT:plans.APP_PROJECT_END] = b"autoflash-check".ljust(
        plans.APP_PROJECT_END - plans.APP_PROJECT_AT, b"\0")
    return imprint.repair_image(bytes(app))


def tasmota_checks(chip: chips.Chip, work: Path) -> list[tuple[str, bool, str]]:
    """The helper where a move from Tasmota runs it: in app0 on Tasmota's
    table, its Wi-Fi sector trailing it, with no slot beside it. With Tasmota chosen
    again (plans.tasmota_under_helper), /restart is refused while the factory
    slot holds no app, and goes ahead into it - Tasmota's safeboot - once one
    is written there and the boot selection cleared."""
    table = tasmota_release.target_table(tasmota_release.partition_sector(tasmota_release.OFFICIAL_PARTITIONS))
    flash = bytearray(b"\xff" * 0x400000)
    bootloader = chip.file("bootloader").read_bytes()
    flash[chip.bootloader_at:chip.bootloader_at + len(bootloader)] = bootloader
    flash[plans.TABLE_ADDRESS:plans.TABLE_ADDRESS + len(table)] = table
    selection = plans.otadata_selecting(0)
    flash[layouts.TASMOTA_OTADATA:layouts.TASMOTA_OTADATA + len(selection)] = selection
    app = helper_protocol.with_wifi(chip.bridge_app(), QEMU_NETWORK.decode(), "")
    flash[layouts.TASMOTA_APP0:layouts.TASMOTA_APP0 + len(app)] = app
    (work / "flash.bin").write_bytes(bytes(flash))
    found = []
    with emulator(chip, work, BACK_WITHIN) as device:
        status_when(device, b"home network: joined", BACK_WITHIN)
        sha = plans.sha256(table)
        code, said = device.ask("/restart", b"")
        found.append(("on Tasmota's table, restart refused with no app in its safeboot slot",
                      code == helper_protocol.UNSAFE, said))
        helper = helper_protocol.Helper(device.base.removeprefix("http://"))
        safeboot = plans.padded(not_the_helper(chip))
        for offset in range(0, len(safeboot), plans.WHOLE_LIMIT):
            helper.write(layouts.TASMOTA_SAFEBOOT + offset, safeboot[offset:offset + plans.WHOLE_LIMIT], sha)
        helper.erase(layouts.TASMOTA_OTADATA, plans.OTADATA_SIZE, sha)
        code, said = device.ask("/restart", b"")
        found.append(("with its safeboot written and the boot selection cleared, restarts into it",
                      code == 200 and b"0x00010000" in said, said))
    return found


def run(chip: chips.Chip, work: Path) -> bool:
    (work / "flash.bin").write_bytes(flash_for(chip))
    (work / "efuse.bin").write_bytes(efuse_for(chip))
    try:
        with emulator(chip, work) as device:
            found = checks(chip, device)
        found += selection_checks(chip, work)
        found += layout_checks(chip, work)
        found += wifi_sector_checks(chip, work)
        found += tasmota_checks(chip, work)
        found += wifi_checks(chip, work)
    except TimeoutError as exc:
        print(f"{chip.label}: {exc}")
        return False
    for check, passed, said in found:
        print(f"{chip.label}: {'PASS' if passed else 'FAIL'}  {check}" + ("" if passed else f": {said}"))
    return all(passed for _, passed, _ in found)


def main() -> int:
    wanted = [chips.of(key) for key in sys.argv[1:]] or list(chips.ALL)
    subprocess.run([str(ROOT / "tools/espressif/emulator/image.sh"), "ensure", IMAGE], check=True)
    passed = True
    for chip in wanted:
        with tempfile.TemporaryDirectory(prefix="helper-check-") as work:
            passed &= run(chip, Path(work))
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
