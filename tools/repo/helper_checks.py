"""What both families' helper checks share: the helper reached over HTTP, and
the checks of its protocol that hold on every chip, whatever its layout
(tools/espressif/emulator/helper_check.py, tools/beken/emulator/helper_check.py).
Each family's own checks - where its layout lets a write go - stay beside its
emulator."""

from __future__ import annotations

import hashlib
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Callable

from tools.autoflash import helper_protocol, plans

# How long a request to the helper may take (Device.ask).
ASK_WITHIN = 60
# What the helper says as it starts, on its serial port, of the network it is
# on: its own raised, with no Wi-Fi details; or the home network joined.
OWN_NETWORK, JOINING = b"AP ready", b"joining the home network"
# The helper's first line as it starts, what started the chip after it
# (app_main on ESP-IDF, setup on LibreTiny): a restart nobody asked for says
# what it was.
STARTED_BY = b"started by "
# The helper's line as details given do not join (helper_core.c's try_given).
NOT_JOINED = b"the Wi-Fi details given did not join"
# What the helper answers POST /restart?again=1 with, the restart a power
# cycle would make (helper_core.c's restart_handler).
AGAIN = b"Restarting, as switching the device off and on would.\n"
# Wi-Fi details no network has (POST /wifi).
NO_SUCH_NETWORK = {"ssid": "autoflash-no-such-network", "password": "a made-up password"}

Check = Callable[[str, bool, bytes], None]


class Device:
    def __init__(self, host: str) -> None:
        self.base = f"http://{host}"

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

    def erase(self, at: int, length: int, table: str) -> tuple[int, bytes]:
        return self.ask(f"/erase?at={at:#x}&len={length:#x}&table={table}", b"")

    def cut_off_write(self, at: int, data: bytes, table: str) -> tuple[int, bytes]:
        """A write whose body stops half way, this side closing its end: the
        helper's answer, by its status."""
        host, _, port = self.base.removeprefix("http://").partition(":")
        sha = hashlib.sha256(data).hexdigest()
        with socket.create_connection((host, int(port or 80)), timeout=ASK_WITHIN) as sock:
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


def protocol_checks(device: Device, check: Check, *, table_at: int, free_at: int, own_start: int) -> str:
    """The checks every chip's helper passes, whatever its layout: reads, the
    refusals of a write badly formed or planned for another table, its bytes
    checked, written once and read back, erased, and of a restart into what is
    no link of its own; `free_at`, two sectors
    any write may reach, and the table's sector where the layout says.  The
    table's SHA-256, as a write names it."""
    code, page = device.ask("/")
    check("its page says it is UTF-8, as its form sends a Wi-Fi name", code == 200 and b"<meta charset=utf-8>" in page,
          b"")
    lines = device.info()
    table = lines.get("partition table sha256", "")
    check("/info says the flash size", lines.get("flash size") == str(0x400000), lines.get("flash size", "").encode())
    code, body = device.ask(f"/flash?at={table_at:#x}&len={plans.SECTOR:#x}")
    check("a ranged read", code == 200 and hashlib.sha256(body).hexdigest() == table, b"")
    code, body = device.ask(f"/flash-sha256?at={table_at:#x}&len={plans.SECTOR:#x}")
    check("a ranged hash", body.decode().strip() == table, body)
    check("a read past the flash refused", device.ask("/flash?at=0x3ff000&len=0x2000")[0] == helper_protocol.OUTSIDE,
          b"")
    check("a read beyond the flash refused", device.ask("/flash?at=0x800000&len=0x10")[0] == helper_protocol.OUTSIDE,
          b"")
    check("a range badly formed refused", device.ask("/flash?at=0x1000")[0] == helper_protocol.MALFORMED, b"")
    data = bytes(range(256)) * 16 + b"tail"
    limit = helper_protocol.write_limit(device.info())
    code, said = device.write(own_start + plans.SECTOR, data, table)
    check("a write over its own image refused", code == helper_protocol.UNSAFE, said)
    code, said = device.write(own_start + plans.SECTOR, b"\0" * limit, table)
    check("a refusal before the body is read arrives whole", code == helper_protocol.UNSAFE and said.startswith(b"0x"),
          said)
    code, said = device.write(free_at, data, "0" * 64)
    check("a write for another table refused", code == helper_protocol.UNSAFE, said)
    code, said = device.write(free_at, data, table, sha="1" * 64)
    check("bytes spoilt on the way refused", code == helper_protocol.SPOILT, said)
    code, said = device.cut_off_write(free_at, data, table)
    check("a write cut off part way said so", code == helper_protocol.CUT_OFF, said)
    code, said = device.write(free_at, data, table, sha="x" * 64)
    check("a write badly formed refused", code == helper_protocol.MALFORMED, said)
    code, said = device.write(0x3FF000, data + data, table)
    check("a write past the flash refused", code == helper_protocol.UNSAFE, said)
    code, said = device.write(0x800000, data, table)
    check("a write beyond the flash refused", code == helper_protocol.UNSAFE, said)
    code, said = device.write(free_at + 0x800, data, table)
    check("a write off a sector's start refused", code == helper_protocol.UNSAFE, said)
    code, said = device.write(free_at, b"\0" * (limit + 1), table)
    check("a write over the limit refused", code == helper_protocol.MALFORMED, said)
    code, said = device.write(free_at, data, table)
    check("a write", code == 200 and b"written: 2 of 2" in said, said)
    code, said = device.write(free_at, data, table)
    check("the same write again rewrites nothing", code == 200 and b"written: 0 of 2" in said, said)
    padded = plans.padded(data)
    _, body = device.ask(f"/flash-sha256?at={free_at:#x}&len={len(padded):#x}")
    check("it reads back, its last sector cleared", body.decode().strip() == hashlib.sha256(padded).hexdigest(), body)
    code, said = device.erase(free_at, 0x2000, table)
    check("an erase", code == 200 and b"erased: 2 of 2" in said, said)
    _, body = device.ask(f"/flash-sha256?at={free_at:#x}&len=0x2000")
    check("it is clear", body.decode().strip() == plans.erased_sha256(0x2000), body)
    check("an erase of nothing refused", device.erase(free_at, 0, table)[0] == helper_protocol.UNSAFE, b"")
    check("an erase not whole sectors refused", device.erase(free_at, 0x800, table)[0] == helper_protocol.UNSAFE, b"")
    check("an erase badly formed refused",
          device.ask(f"/erase?at={free_at:#x}&table={table}", b"")[0] == helper_protocol.MALFORMED, b"")
    _, status = device.ask("/status")
    home = helper_protocol.status_line(status.decode("utf-8", "replace"), helper_protocol.HOME)
    check(f"/status says what the network it is on asks, where it can tell ({home[1] if home else 'no line'})",
          home is not None and home[0].startswith("joined "), status)
    code, said = device.ask(f"/restart?into={own_start + plans.SECTOR:#x}", b"")
    check("a restart into what is no link of its own refused", code == helper_protocol.UNSAFE, said)
    code, said = device.ask("/restart?into=ota_0", b"")
    check("a restart into a link badly named refused", code == helper_protocol.MALFORMED, said)
    return table


def status_when(device: Device, *wanted: bytes, within: float) -> bytes:
    """/status once it says each of `wanted` at once, or the last it said
    within `within` s: the helper is away while it tries Wi-Fi details, or on
    its own network, and says what came of details given before it is back on
    the home network (helper_core.c's try_given)."""
    deadline, said = time.time() + within, b""
    while time.time() < deadline:
        try:
            code, said = device.ask("/status")
            if code == 200 and all(each in said for each in wanted):
                return said
        except OSError:
            pass
        time.sleep(3)
    return said


def logged(log: bytes, secret: str) -> bool:
    """Whether `secret` is in `log` as given or as a form sent it (POST
    /wifi's form encoding, or quoted in a URL)."""
    return any(form.encode() in log for form in
               {secret, urllib.parse.quote_plus(secret), urllib.parse.quote(secret)})


def raised_after(log: bytes, said: bytes, line: bytes = OWN_NETWORK) -> bool:
    """Whether `line` is in `log` after the first `said`: the helper's own
    network raised once something happened, not as it first started."""
    at = log.find(said)
    return at >= 0 and line in log[at + len(said):]
