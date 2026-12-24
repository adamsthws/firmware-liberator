"""Sending an eWeLink device new firmware: the one way its stock firmware takes
any, and the first write of every conversion.

The cloud passes the device an `upgrade` command naming where to fetch the file
and its SHA-256; the device fetches it from this computer in ranges and checks
it, then installs it and restarts.  deliver() does the whole exchange for one
device: signs in to the owner's eWeLink account, finds the device, waits for it to
be online, opens the cloud's WebSocket as the app does, serves the file to the
device's address alone, sends the command and watches the delivery.  The file
is whatever the device's updater takes - an ESP32-C3 app wrapped for the S60
(tools/espressif/serve_tasmota_ota.py checks one), a FOTA container for the
S61 (tools/beken/fota_wrap.py) - and is checked before it comes here.  An
ESP8266 device is offered one file for each app slot, each linked for its own
(user1.bin, user2.bin), and fetches the one for the slot it is not running
from: a file per name.
"""

from __future__ import annotations

import hashlib
import http.server
import json
import re
import socket
import sys
import threading
import time
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping

if __package__ in (None, ""):  # run as a script: the repository root, for `tools.`
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.autoflash.output import MovedShare  # noqa: E402
from tools.ewelink.get_device_key import Account, EwelinkError, get_devices, select_device, wait_for_turn  # noqa: E402
from tools.ewelink.relay import app_socket  # noqa: E402
from tools.ewelink.websocket_minimal import WebSocket, WebSocketError  # noqa: E402


# The body is sent in pieces this size, and a device may take this long to take
# the next one (seconds).
PIECE = 16 * 1024
SEND_STALL = 60.0
# How an ESP8266's own HTTP update says which device asks (Arduino's
# ESP8266HTTPUpdate): its station MAC address.
MAC_HEADER = "x-ESP8266-STA-MAC"


@dataclass
class Request:
    """One request of the device's, as FirmwareServer answered it: the path
    asked for, the status, and of a file sent, its `size`, how much of it was
    `sent`, whether the device then closed the connection itself (`closed`,
    looked for by a server that serves `once` only), and whether it is over
    (`ended`)."""
    path: str
    status: int = 0
    size: int = 0
    sent: int = 0
    closed: bool = False
    ended: threading.Event = field(default_factory=threading.Event)

    @property
    def whole(self) -> bool:
        """Whether all of the file was sent."""
        return self.sent == self.size > 0


class FirmwareHandler(http.server.BaseHTTPRequestHandler):
    """Serve the wrapped Tasmota binary, including Range request support."""
    server_version = "TasmotaOTA/1.0"
    protocol_version = "HTTP/1.1"  # keep-alive by default
    # The device holds its keep-alive connection open after the last range. With
    # no idle limit the handler waits on it forever, and shutdown() - which
    # waits for the handler - never returns.
    timeout = 10

    def log_message(self, fmt, *args):
        # Successful range requests become one progress line on a terminal;
        # anything else - refusals, errors - is always printed in full.
        if self.server.live and len(args) > 1 and str(args[1]).startswith("2"):
            return
        self.server.end_progress()
        self.server.say(f"  [{self.client_address[0]}] {fmt % args}")

    def _empty_response(self, status: int) -> None:
        self.asked.status = status
        self.send_response(status)
        self.send_header("Content-Length", "0")
        self.send_header("Connection", "close")
        self.end_headers()

    def do_GET(self):
        path = urllib.parse.urlsplit(self.path).path
        self.asked = Request(path)
        if self.client_address[0] != self.server.device_ip:
            self._empty_response(403)
            return
        self.server.last_asked = time.monotonic()
        self.server.requests.append(self.asked)
        try:
            self._answer(path)
        finally:
            self.asked.ended.set()

    def _answer(self, path: str) -> None:
        if not self.server.is_for(self.headers.get(MAC_HEADER)):
            self._empty_response(403)
            return
        if not self.server.offers(path.lstrip("/")):
            self._empty_response(404)
            return

        fw: bytes = self.server.files[path.lstrip("/")]
        total = len(fw)

        range_hdr = self.headers.get("Range", "")
        if range_hdr:
            try:
                lo, hi = parse_single_range(range_hdr, total)
            except ValueError:
                self.asked.status = 416
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{total}")
                self.send_header("Content-Length", "0")
                self.send_header("Connection", "close")
                self.end_headers()
                return
            chunk = fw[lo:hi + 1]
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {lo}-{hi}/{total}")
        else:
            lo, hi = 0, total - 1
            chunk = fw
            self.send_response(200)

        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(chunk)))
        self.send_header("Accept-Ranges", "bytes")
        for name, value in self.server.headers.items():
            self.send_header(name, value)
        if self.server.once:
            self.send_header("Connection", "close")
            # Little kept waiting on this computer, so what is counted as
            # sent has all but reached the device.
            self.connection.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, PIECE)
        self.asked.status, self.asked.size = 206 if range_hdr else 200, len(chunk)
        self.end_headers()
        # Sent a piece at a time, each counted once it is out, so a download
        # cut off part way says how far it got. A device may pause between
        # pieces to write its flash: longer than the idle limit (timeout).
        self.connection.settimeout(self.server.stall)
        self.server.moved(0, len(chunk))
        for start in range(0, len(chunk), PIECE):
            piece = chunk[start:start + PIECE]
            if self.server.once and self.server.stopped:
                raise ConnectionAbortedError("the server was stopped part way through it")
            self.wfile.write(piece)
            self.asked.sent += len(piece)
            self.server.moved(self.asked.sent, len(chunk))
            self.server.bytes_served += len(piece)
            self.server.served(fw).append((lo + start, lo + start + len(piece) - 1))
            self.server.last_asked = time.monotonic()
        if self.server.once:
            # The device closes the connection once it has read it all and
            # judged it; one gone meanwhile never does, and the wait ends in
            # an error (FirmwareServer.handle_error).
            self.asked.closed = not self.connection.recv(1)
        self.connection.settimeout(self.timeout)
        if self.server.live:
            unique, total = self.server.fetched()
            sys.stdout.write(f"\r  Delivered {unique:,} of {total:,} bytes "
                             f"({100 * unique // total}%)   ")
            sys.stdout.flush()
            self.server.progress_shown = True
        else:
            self.server.say(f"  Served {path} bytes {lo:,}-{hi:,} ({len(chunk):,} bytes)")


class FirmwareServer(http.server.ThreadingHTTPServer):
    # Connections are handled on their own threads, so the accept loop - and
    # with it shutdown() - is never stuck behind an open connection.
    daemon_threads = True
    block_on_close = False

    def __init__(self, addr, firmware: bytes | Mapping[str, bytes], device_ip: str, say: Callable[[str], None] = print,
                 names: tuple[str, ...] = ("user1.bin", "user2.bin"), live: bool | None = None, *,
                 headers: Mapping[str, str] | None = None, mac: str | None = None, once: bool = False,
                 stall: float = SEND_STALL, moved: Callable[[int, int], None] = lambda _sent, _size: None):
        """`headers`: sent with each file besides its own. `mac`: the
        device's, for one that says its own as it asks (MAC_HEADER), another
        being refused. `once`: a file is sent to the first request for one
        alone, any after it answered 404, the device's closing of the
        connection is waited for (Request.closed), and a transfer under way
        as the server is stopped is cut off there: a run stopped part way
        would otherwise see it installed. `stall`: how long the
        device may take over each piece, and over closing it. `moved`: told
        how much of a file has gone, and its size, as it begins (0) and
        after each piece."""
        super().__init__(addr, FirmwareHandler)
        self.headers = dict(headers or {})
        self.mac = mac
        self.once = once
        self.stall = stall
        self.moved = moved
        self.stopped = False
        self._unserved = threading.Semaphore(1)   # with `once`: the one serving there is
        self.requests: list[Request] = []   # the device's, in the order they came
        # The file served under each name: `firmware` under each of `names`
        # (the stock updater's by default), or a file per name (files_of).
        self.files = files_of(firmware, names)
        self.names = frozenset(self.files)
        self.device_ip = device_ip
        self.say = say
        self.bytes_served = 0
        # The ranges served of each file, by its bytes: one file under two
        # names is one file fetched, whichever name each range was asked by.
        self.ranges: dict[bytes, list[tuple[int, int]]] = {}
        self.last_asked = 0.0  # when the device last asked for or took anything
        # One updating progress line on a terminal; full per-request lines in
        # logs and tests, and to `say` whenever live is False (a caller that
        # keeps the terminal to itself, as Autoflash does).
        self.live = sys.stdout.isatty() if live is None else live
        self.progress_shown = False

    def handle_error(self, request, client_address) -> None:
        # One line, to `say`, not socketserver's traceback on the screen: a
        # request the device abandoned - its Wi-Fi gone a moment as it
        # downloads, say - is expected, and it asks again for what it lacks.
        error = sys.exc_info()[1]
        self.say(f"  [{client_address[0]}] request dropped: {type(error).__name__}: {error}")

    def shutdown(self) -> None:
        self.stopped = True
        super().shutdown()

    def is_for(self, mac: str | None) -> bool:
        """Whether a request that says it is from the hardware address `mac`
        is the device's: one that says none, or where the device's is not
        known, is told by its address alone."""
        return mac is None or self.mac is None or mac.strip().lower() == self.mac.lower()

    def offers(self, name: str) -> bool:
        """Whether `name` is sent to the request asking for it now: with
        `once`, to the first alone."""
        return name in self.names and (not self.once or self._unserved.acquire(blocking=False))

    def end_progress(self) -> None:
        if self.progress_shown:
            sys.stdout.write("\n")
            self.progress_shown = False

    def served(self, file: bytes) -> list[tuple[int, int]]:
        """The ranges of `file` served so far, to add to."""
        return self.ranges.setdefault(file, [])

    def fetched(self) -> tuple[int, int]:
        """How many bytes of the file the device fetches have reached it, each
        counted once, and that file's size: of the file most of has, where
        there are several (each slot's)."""
        return max(((covered(ranges), len(file)) for file, ranges in self.ranges.items()),
                   default=(0, max(map(len, self.files.values()))))

    def unique_bytes_served(self) -> int:
        return self.fetched()[0]


def covered(ranges: list[tuple[int, int]]) -> int:
    """How many bytes `ranges` (first, last) cover, each counted once."""
    if not ranges:
        return 0
    merged = 0
    lo, hi = sorted(ranges)[0]
    for next_lo, next_hi in sorted(ranges)[1:]:
        if next_lo <= hi + 1:
            hi = max(hi, next_hi)
        else:
            merged += hi - lo + 1
            lo, hi = next_lo, next_hi
    return merged + hi - lo + 1


def files_of(firmware: bytes | Mapping[str, bytes], names: tuple[str, ...]) -> dict[str, bytes]:
    """The file served under each name: `firmware` under each of `names`, or,
    given a file per name, those, each name the file it is served under."""
    return dict(firmware) if isinstance(firmware, Mapping) else dict.fromkeys(names, firmware)


def parse_single_range(value: str, total: int) -> tuple[int, int]:
    """Parse the one explicit byte range supported by the stock updater."""
    if not value.startswith("bytes=") or "," in value:
        raise ValueError("unsupported Range header")
    bounds = value[6:].split("-")
    if len(bounds) != 2 or not bounds[0]:
        raise ValueError("range start is required")
    try:
        lo = int(bounds[0])
        hi = int(bounds[1]) if bounds[1] else total - 1
    except ValueError as exc:
        raise ValueError("non-numeric Range header") from exc
    if lo < 0 or hi < lo or lo >= total or hi >= total:
        raise ValueError("range is outside the firmware body")
    return lo, hi


# Never printed: they identify the account, the device or the network; nor
# what an RF bridge says of its remotes and sensors, each key of which starts
# with CLOUD_RADIO: a code (rfVal), when one was last heard (rfTrig0...).
CLOUD_PRIVATE_KEYS = {"apikey", "deviceid", "at", "ssid", "bssid", "ip", "mac", "staMac", "userAgent"}
CLOUD_RADIO = "rf"


def describe_cloud(message: dict[str, Any], seq: str) -> str | None:
    """One plain line for a cloud message during delivery, or None to stay quiet.

    The upgrade reply, the device going offline or coming back, and what the device
    reports about itself are what matter here; account and device identifiers
    are never printed.
    """
    action = message.get("action")
    params = message.get("params") if isinstance(message.get("params"), dict) else {}
    if message.get("sequence") == seq and action is None:
        error = message.get("error", 0)
        return "Cloud: upgrade command accepted" if error == 0 else f"Cloud: upgrade command rejected (error {error})"
    if action == "sysmsg" and "online" in params:
        return ("Cloud: the device is back online" if params["online"]
                else "Cloud: the device went offline - expected while it restarts to install")
    shown = {key: value for key, value in params.items() if isinstance(value, (str, int, float, bool))
             and key not in CLOUD_PRIVATE_KEYS and not key.startswith(CLOUD_RADIO)}
    if action == "update":
        return f"Cloud: the device reported {json.dumps(shown, sort_keys=True)}" if shown else None
    if action is None and message.get("error", 0) == 0:
        return None  # replies to the cloud's own keep-alives
    detail = f" {json.dumps(shown, sort_keys=True)}" if shown else ""
    error = f" error {message['error']}" if message.get("error") else ""
    return f"Cloud: {action or 'message'}{error}{detail}"


# How long a device offline in eWeLink is waited for before the send is refused.
# After a send cut off part way, the device stays away about 300 s, then restarts
# by itself and is back some 18 s later (seen on the real cloud, 2026-11-06).
OFFLINE_WAIT = 330.0


def until_online(device: dict, look_again, *, sleep=time.sleep, say=print) -> dict:
    """`device` as eWeLink has it once it is online, or after OFFLINE_WAIT."""
    waited = 0.0
    while not device.get("online") and waited < OFFLINE_WAIT:
        if waited == 0:
            say(f"Device is offline in eWeLink; waiting up to {OFFLINE_WAIT:.0f}s for it to come back "
                "(after a send cut off part way it stays away about five minutes)...")
        sleep(10)
        waited += 10
        device = look_again()
    return device


# Said when a send failed before the upgrade command went out: the device was
# never asked to fetch the installer, so it never came - which the run must
# not blame on this computer's firewall (tools.autoflash.routes.espressif.installer.bridge_failure_advice).
NOT_SENT = "The upgrade command was not sent: nothing reached the device."
# Why a send stopped where eWeLink turned its command down, its error after
# it: the device was never asked, BUSY among them. Not a command sent again,
# which the first, still going, outweighs.
REJECTED = "Cloud rejected upgrade command"

# A command the device lost is not passed on again by eWeLink: seen after a power
# cut part way through the download, the device back online and nothing more asked
# for. It is sent again, this many times in all: when the device comes back and has
# not asked for the file after RESEND_SETTLE seconds, or, with the device online all
# along as far as eWeLink says and nothing asked for since the command, after
# RESEND_QUIET seconds: a command that never reached it. One that did, cut off
# part way, waits for the device to be back - sent again sooner, it went to a device
# still starting, a send wasted (seen on the S61). Only then: a device fetching is
# left alone, and it checks the file's SHA-256 whatever it is sent. A send again has RESEND_WAIT seconds, if the first's are nearly up.
COMMAND_SENDS = 3
RESEND_SETTLE = 8.0
RESEND_QUIET = 45.0
RESEND_WAIT = 60.0
# How long the device has to fetch the whole file once told to (deliver's
# `wait`, by default): the first window only, as each send again extends it
# to at least RESEND_WAIT from then.
FIRST_WAIT = 120.0


@dataclass
class Resending:
    """Whether a command sent has been lost, from what eWeLink says of the device
    and when the device last asked this computer for anything."""
    sent_at: float
    away: bool = False       # offline in eWeLink since the command
    back_at: float | None = None

    def heard(self, message: dict[str, Any], now: float) -> None:
        params = message.get("params") if isinstance(message.get("params"), dict) else {}
        if message.get("action") == "sysmsg" and "online" in params:
            self.away = not params["online"]
            self.back_at = now if params["online"] else None

    def lost(self, asked_at: float, now: float) -> bool:
        if self.back_at is not None and asked_at > self.back_at:
            self.back_at = None   # it came back and is fetching
        quiet = now - max(self.sent_at, asked_at)
        if self.back_at is not None:
            return quiet >= RESEND_SETTLE and now - self.back_at >= RESEND_SETTLE
        return not self.away and asked_at <= self.sent_at and quiet >= RESEND_QUIET


# A device's answer to an update while one cut off part way still holds its
# updater: refused until it is switched off and on (seen on the Beken S61; the
# S60, cut off, leaves eWeLink instead, so this is looked for whatever the device).
BUSY = 410


def busy(error: str | None) -> bool:
    """Whether a send was refused as the device being busy (BUSY)."""
    return bool(re.search(rf"\berror {BUSY}\b", error or ""))


def model_of(device: dict[str, Any]) -> str:
    """The model eWeLink lists `device` as."""
    return (device.get("extra") or {}).get("model") or device.get("model") or device.get("productModel") or ""


@dataclass
class Delivery:
    """How a send went: whether the command went out, whether every byte of the
    file reached the device, how long it took, and what went wrong if it did.
    `size`: how big the file it fetched is (FirmwareServer.fetched), the
    largest offered where it fetched none."""
    sent: bool = False
    complete: bool = False
    seconds: float = 0.0
    bytes_served: int = 0
    size: int = 0
    error: str | None = None
    interrupted: bool = False


def deliver(*, account: Account, device_id: str,
            firmware: bytes | Mapping[str, bytes], version: str, listen_ip: str, listen_port: int, device_ip: str,
            names: tuple[str, ...] = ("user1.bin", "user2.bin"), wait: float = FIRST_WAIT,
            check_device: Callable[[dict[str, Any], str], None] | None = None,
            say: Callable[[str], None] = print, live: bool | None = None,
            event: Callable[..., None] | None = None,
            abandoned: Callable[[], bool] = lambda: False,
            served: Mapping[str, bytes] | None = None) -> Delivery:
    """Send `firmware` to the device `device_id` through eWeLink, as `version` of
    its model: one file under each of `names`, or a file per name, each with
    its own SHA-256 (files_of), of which the device fetches one.  `check_device(device, model)` may refuse the device (EwelinkError)
    once eWeLink says what it is; nothing is sent before it has passed.
    `live`: the progress line on the terminal (FirmwareServer). `event(name,
    **fields)`: told as it starts serving ("phase", phase="serving") and as it
    sends the command again ("resent", attempt=N) - autoflash's output.event.
    `abandoned()`: true once there is no one left to serve for - the tool that
    started serve_tasmota_ota.py gone (hostsys.parent_gone); serving stops.
    `served`, testing only (autoflash's --simulate-bad-image): the bytes
    served under each name in place of `firmware`'s, the command still
    naming `firmware`'s digests, so the device fetches other bytes than it
    is told to expect.
    Failures before the command goes out leave `sent` False: the device was
    never asked for anything.  Ctrl-C after every byte was served is a
    delivery completed; before, one interrupted."""
    result = Delivery()
    started = time.monotonic()
    server: FirmwareServer | None = None
    thread: threading.Thread | None = None
    ws: WebSocket | None = None
    try:
        # In the fault suite, every command in a turn of the run's own: one sent
        # outside it reaches another run's device (wait_for_turn).
        wait_for_turn("send")
        device = account.use(lambda region, session: select_device(get_devices(region, session["at"]), device_id))
        region, session = account.session()
        model = model_of(device)
        say(f"Device: {device.get('name')} ({model}, stock {(device.get('params') or {}).get('fwVersion')})")
        if check_device is not None:
            check_device(device, str(model))
        # Offline a while after a send cut off part way (this computer stopped
        # mid-download, say): the device keeps its firmware and comes back to
        # eWeLink in its own time - or, seen in the emulator, only once it is
        # switched off and on.  Waited for, not refused at once.
        listed = device
        device = until_online(device, lambda: select_device(get_devices(region, session["at"]), device_id),
                              say=say)
        if device is not listed and check_device is not None:
            # Checked again as it came back: what it said last, offline, need
            # not be what it says now (another version, say).
            model = model_of(device)
            check_device(device, str(model))
        if not device.get("online"):
            raise EwelinkError(
                "Device is offline in eWeLink; refusing to send - the upgrade command "
                "reaches the device only through eWeLink. If it has internet access, "
                "switch the device off and on (after a send cut off part way it can "
                "stay away from eWeLink until it restarts), then run this again"
            )
        ws = app_socket(region, session)

        files = files_of(firmware, names)
        digests = {name: hashlib.sha256(file).hexdigest() for name, file in files.items()}
        server = FirmwareServer((listen_ip, listen_port), files if served is None else files_of(served, names),
                                device_ip, say, live=live)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base_url = f"http://{listen_ip}:{listen_port}"
        if event is not None:
            event("phase", phase="serving")
        say(f"Serving only {device_ip} at {' and '.join(f'{base_url}/{name}' for name in files)}")
        for name, digest in digests.items():
            say(f"SHA-256 of {name} (complete file): {digest}")
        entries = [{"name": name, "downloadUrl": f"{base_url}/{name}", "digest": digests[name]} for name in files]


        def send_command(socket_to_cloud: WebSocket) -> str:
            sequence = str(int(time.time() * 1000))
            socket_to_cloud.send_json({
                "action": "upgrade", "deviceid": device["deviceid"],
                "apikey": device["apikey"], "userAgent": "app", "sequence": sequence,
                "params": {"model": model, "version": version, "binList": entries},
            })
            return sequence

        seq = send_command(ws)
        result.sent = True
        sends = 1
        resending = Resending(time.monotonic())
        say("\nUpgrade command sent with owner-controlled private-LAN URLs.")
        say(f"Waiting up to {wait:.0f}s for device to connect...")

        deadline = time.monotonic() + wait
        complete_at: float | None = None
        moved = MovedShare("firmware", event, listen_port) if event is not None else None
        while time.monotonic() < deadline:
            if moved is not None:
                moved(*server.fetched())
            if abandoned():
                server.end_progress()
                say("  The tool that started this has gone: stopped serving.")
                break
            # Delivery is checked first.  A quiet cloud socket must never delay
            # the exit: every byte may already be on the device.
            if fetched_whole(server):
                if complete_at is None:
                    complete_at = time.monotonic()
                    server.end_progress()
                    say("  Complete firmware byte coverage observed; allowing verification time.")
                elif time.monotonic() - complete_at >= 8:
                    break
            if ws is not None:
                try:
                    msg = ws.receive_json(timeout=0.5)
                    server.end_progress()
                    line = describe_cloud(msg, seq)
                    if line:
                        say(f"  {line}")
                    resending.heard(msg, time.monotonic())
                    # A send again refused is no worse than the first still going.
                    if sends == 1 and msg.get("sequence") == seq and msg.get("error", 0) != 0:
                        raise EwelinkError(f"{REJECTED}: error {msg['error']}")
                except socket.timeout:
                    pass
                except WebSocketError as exc:
                    # The device going offline for its reboot commonly closes
                    # the cloud stream. HTTP delivery must continue regardless.
                    server.end_progress()
                    say(f"  Cloud monitoring ended ({exc}); HTTP server remains active.")
                    try:
                        ws.close()
                    except OSError:
                        pass
                    ws = None
            else:
                time.sleep(0.25)
            now = time.monotonic()
            if (ws is not None and sends < COMMAND_SENDS and complete_at is None
                    and resending.lost(server.last_asked, now)):
                # In the fault suite the turn may have ended, "the device" back
                # on eWeLink being the next turn's: sent again only in a turn
                # of its own, on a socket opened afresh after the wait, and not
                # at all if the device asked for the file meanwhile.
                if wait_for_turn("send"):
                    ws.close()
                    ws = account.use(app_socket)
                    asked_meanwhile = server.last_asked >= now
                    now = time.monotonic()
                    deadline = max(deadline, now + RESEND_WAIT)
                    if asked_meanwhile:
                        resending = Resending(now)
                        continue
                sends += 1
                server.end_progress()
                say(f"  The device has not asked for the file: upgrade command sent again "
                    f"(attempt {sends} of {COMMAND_SENDS}).")
                if event is not None:
                    event("resent", attempt=sends)
                seq = send_command(ws)
                resending = Resending(now)
                deadline = max(deadline, now + RESEND_WAIT)
    except KeyboardInterrupt:
        # Ctrl-C after the whole image has been delivered is not a failure: the
        # device already has it and is rebooting.  Interrupting before that is.
        if server is not None and fetched_whole(server):
            say("\n  Interrupted after every byte was delivered; treating as complete.")
        else:
            result.interrupted = True
            result.error = "interrupted before the firmware was fully delivered"
    except (EwelinkError, WebSocketError, OSError, KeyError, json.JSONDecodeError) as exc:
        result.error = str(exc)
    finally:
        if ws is not None:
            ws.close()
        size = 0
        if server is not None:
            result.bytes_served, size = server.fetched()
            server.end_progress()
            server.shutdown()
            server.server_close()
        if thread is not None:
            thread.join(timeout=3)
    result.seconds = round(time.monotonic() - started, 1)
    result.size = size
    result.complete = result.bytes_served == size and size > 0
    return result


def fetched_whole(server: FirmwareServer) -> bool:
    """Whether every byte of the file the device fetches has reached it."""
    done, size = server.fetched()
    return done == size > 0
