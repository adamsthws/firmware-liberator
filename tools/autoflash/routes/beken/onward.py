"""From one converted firmware to another, or back to Sonoff's: each firmware
takes the next as an update of its own kind, without the installer
(routes/beken/__init__.py says why).  OpenBeken fetches an rt_ota
image by URL into the download slot (O1, O2); an ESPHome on LibreTiny takes a UF2 carrying one through ESPHome's
OTA (E1, E2, and U1, this release's ESPHome to an earlier one; U3 is
OpenBeken's own update, this release's to an earlier one).  The stock bootloader
applies whichever is there on the restart that follows, and the new firmware
reads the device's Wi-Fi from the stock store.
"""

from __future__ import annotations

import threading
import time
from typing import Any, Callable, TYPE_CHECKING

from tools.autoflash import esphome, firewall, handover, join, kinds, openbeken, output
from tools.autoflash.errors import Abort, NothingWritten, StoppedPartWay
from tools.autoflash.routes.beken import images
from tools.beken import uf2
from tools.ewelink import ota_push

if TYPE_CHECKING:
    from tools.autoflash.context import Context

# OpenBeken fetches an image in a minute or two; it then restarts by itself.
FETCH_WAIT = 240.0
# A device that has asked for nothing this long after being told to fetch is
# stuck - OpenBeken whose last download was cut off (this computer stopped
# mid-download) refuses another until it restarts: restarted, and asked again.
FIRST_BYTE_WAIT = 30.0
IMAGE_NAME = "firmware.rbl"


def serve_to_device(ctx: Context, image: bytes, what: str, fetch: Callable[[str], None],
                  unstick: Callable[[], bool] | None = None) -> float:
    """Serve `image` to the device's address alone and have the device fetch it
    (`fetch(url)`), until it has every byte.  How long that took.  If it asks
    for nothing in FIRST_BYTE_WAIT, `unstick()` - a restart - and ask once more.
    A fetch that stops part way - a power cut, the Wi-Fi gone - is a stop the
    person can act on (StoppedPartWay, as stock.py's delivery's), not an error
    nobody foresaw: the device keeps the firmware it runs.

    Redoing a step a run before was cut off in, OpenBeken is restarted first:
    the fetch that run began may still be waiting, inside it, on a server gone
    with the run, and OpenBeken refuses another while one is under way - saying
    "OK" all the same - so the device would ask for nothing until restarted
    (seen in the Beken fault suite, on the interim firmware earlier releases
    went through, after FIRST_BYTE_WAIT). One
    whose ota_http says it would not start the fetch is restarted too."""
    device_ip = ctx.state.input("device_ip")
    listen_ip = ctx.listen_ip()
    port = firewall.choose_port(ctx, "delivery_port", firewall.DELIVERY_PORTS, what)
    firewall.ensure_firewall(ctx)
    # Each range it fetches is logged, not counted on screen: the stage line is the run's.
    server = ota_push.FirmwareServer((listen_ip, port), image, device_ip, say=output.say, names=(IMAGE_NAME,),
                                     live=False)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    started = time.monotonic()
    try:
        url = f"http://{listen_ip}:{port}/{IMAGE_NAME}"
        output.event("phase", phase="serving")
        output.say(f"Serving {what} to {device_ip} at {url}")
        if unstick and getattr(ctx, "running_step", None) in getattr(ctx, "redoing_interrupted", ()):
            # Explained under the stage's line while it lasts (output.working), as
            # the wait for a busy Tasmota is (join.wait_while_device_busy).
            with output.working("Restarting the device: the last run's fetch may still be under way...",
                                wait="fetch-under-way"):
                restarted = unstick()
            if restarted:
                unstick = None
        try:
            fetch(url)
        except openbeken.CommandError as refused:
            # OpenBeken that refuses a fetch while one is under way says so.
            if not unstick or refused.unknown:
                raise
            output.log_only(f"    OpenBeken would not start the fetch ({refused}).")
            with output.working("Restarting the device, then asking it again...", wait="fetch-refused"):
                restarted = unstick()
            if not restarted:
                raise NothingWritten(f"OpenBeken would not fetch {what}, and did not answer again after being "
                                     "restarted: switch it off and on, then try again",
                                     failure="device-no-answer") from refused
            unstick = None
            fetch(url)
        asked = time.monotonic()
        moved = output.MovedShare(what)
        while time.monotonic() - started < FETCH_WAIT:
            served = server.unique_bytes_served()
            if served == len(image):
                break
            if not served and unstick and time.monotonic() - asked > FIRST_BYTE_WAIT:
                output.progress_clear()
                with output.working("Nothing asked for yet - restarting the device, then asking again...",
                                    wait="nothing-asked"):
                    restarted = unstick()
                if not restarted:
                    raise NothingWritten(f"the device asked for nothing of {what}, and did not answer again "
                                         "after being restarted: switch it off and on, then try again",
                                         failure="device-no-answer")
                unstick = None
                fetch(url)
                started = asked = time.monotonic()
            output.progress(f"the device is fetching {what}: {100 * served // len(image)}%")
            moved(served, len(image))
            time.sleep(output.MOVED_POLL)
        else:
            raise StoppedPartWay(
                f"the delivery stopped part way: the device fetched {server.unique_bytes_served():,} of "
                f"{len(image):,} bytes of {what} in {FETCH_WAIT:.0f}s. It keeps the firmware it runs: switch it "
                "off and on, then try again")
    finally:
        output.progress_clear()
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
    seconds = round(time.monotonic() - started, 1)
    output.say(f"    The device has all of {what} after {seconds}s; it restarts to install it.")
    return seconds


def read_signal(ctx: Context, leaving: str) -> int | None:
    """The Wi-Fi signal the firmware it is leaving reports - OpenBeken as
    Tasmota does (Status 11), ESPHome through its signal sensor - asked about
    if weak before the go-ahead, as from Sonoff's firmware (B1): every
    direction checks it while nothing is written."""
    # No rejoin at a weak reading, as leaving Tasmota has (the Espressif
    # routes' tasmota.signal_leaving): OpenBeken restarted joins by your
    # Wi-Fi's name, no BSSID given (HAL_ConnectToWiFi), leaving the choice
    # to the Beken SDK's supplicant, which ranks access points by signal as
    # for the installer (firmware/helper/libretiny) - unless its enhanced
    # fast connect (flag 51) is on, which joins the access point it saved.
    # That is read in OpenBeken's source only, never seen on a device or in
    # the emulator, so it is not relied on: WEAK_SIGNAL_MOVE["openbeken"]
    # asks you to switch it off and on instead.
    host = ctx.state.input("device_ip")
    signal = (join.device_signal(ctx.device) if leaving == "OpenBeken"
              else esphome.signal(host, ctx.esphome_key) if host else None)
    return join.note_signal(ctx, signal, [
        "Nothing has been written yet. After the change the device has to",
        "rejoin your Wi-Fi on its own; a weak signal makes that less certain."],
        firmware="openbeken" if leaving == "OpenBeken" else "esphome")


def step_openbeken_to_esphome(ctx: Context) -> dict[str, Any]:
    """O1 - ESPHome, fetched by OpenBeken into the download slot."""
    signal = read_signal(ctx, "OpenBeken")
    handover.consent_to_leave(ctx, "OpenBeken")
    return {**_fetch_esphome(ctx, "O1"), "signal_dbm": signal}


def _fetch_esphome(ctx: Context, step: str) -> dict[str, Any]:
    """ESPHome fetched by OpenBeken (O1), which restarts once it has it.
    Its uptime before (uptime_before) and when it had all of it (fetched_at):
    an OpenBeken started since did not take it (arrived.step_esphome_check)."""
    image, version = images.image(ctx, "esphome")
    host = ctx.state.input("device_ip")
    uptime = [(openbeken.info(host) or {}).get("uptime_s")]

    def unstick() -> bool:
        # Restarted to fetch it afresh: its uptime before is from then, or the
        # check after (arrived.step_esphome_check) takes this restart for its
        # bootloader refusing the image, and sends it again into a device
        # restarting to install it (seen in the Beken fault suite).
        restarted = openbeken.restart(host)
        uptime[0] = (openbeken.info(host) or {}).get("uptime_s") if restarted else None
        return restarted
    seconds = serve_to_device(ctx, images.as_sent(ctx, step, image), f"ESPHome {version}",
                            lambda url: openbeken.ota_http(host, url), unstick=unstick)
    return {"seconds": seconds, "version": version, "fetched_at": round(time.time()),
            **({"uptime_before": uptime[0]} if isinstance(uptime[0], int) else {})}


def step_openbeken_to_sonoff(ctx: Context) -> dict[str, Any]:
    """O2 - Sonoff's firmware, fetched by OpenBeken into the download slot:
    through the tool's OpenBeken driver, which checks the slot is the stock
    bootloader's before it fetches."""
    signal = read_signal(ctx, "OpenBeken")
    handover.consent_to_leave(ctx, "OpenBeken")
    kind = kinds.of_run(ctx.state)
    stock, version = images.stock_rbl(kind, ctx)
    host = ctx.state.input("device_ip")
    command = kind.openbeken_revert or "ota_http"

    def fetch(url: str) -> None:
        try:
            openbeken.command(host, f"{command} {url}")
        except openbeken.CommandError as exc:
            if "not a command" in str(exc):
                raise Abort(f"this OpenBeken has no {command}: it is not the one this tool installs on a "
                            f"{kind.name}, so where it would write Sonoff's firmware cannot be checked") from exc
            raise Abort(f"OpenBeken refused to fetch Sonoff's firmware: {exc}") from exc

    seconds = serve_to_device(ctx, stock, f"Sonoff's firmware {version}", fetch,
                            unstick=lambda: openbeken.restart(host))
    return {"seconds": seconds, "version": version, "signal_dbm": signal}


def step_esphome_to_openbeken(ctx: Context) -> dict[str, Any]:
    """E1 - OpenBeken, sent to ESPHome as an update: a UF2 carrying the image,
    which LibreTiny writes to the download slot."""
    signal = read_signal(ctx, "ESPHome")
    handover.consent_to_leave(ctx, "ESPHome")
    kind = kinds.of_run(ctx.state)
    image, version = images.image(ctx, "openbeken")
    data = uf2.write(image, name=f"openbeken-{kind.key}", version=version)
    seconds = handover.send_as_esphome_update(ctx, data, f"OpenBeken {version}")
    return {"seconds": seconds, "version": version, "signal_dbm": signal}


def step_esphome_to_sonoff(ctx: Context) -> dict[str, Any]:
    """E2 - Sonoff's firmware, sent to ESPHome as an update the same way."""
    signal = read_signal(ctx, "ESPHome")
    handover.consent_to_leave(ctx, "ESPHome")
    kind = kinds.of_run(ctx.state)
    stock, version = images.stock_rbl(kind, ctx)
    data = uf2.write(stock, name="sonoff-stock", version=version)
    seconds = handover.send_as_esphome_update(ctx, data, f"Sonoff's firmware {version}")
    return {"seconds": seconds, "version": version, "signal_dbm": signal}


def step_esphome_update(ctx: Context) -> dict[str, Any]:
    """U1 - this release's ESPHome, sent to the earlier release as an update
    the same way; the device's own store, with its Wi-Fi and calibration, is
    left as it is, so the new one reads them as the old one did."""
    kind = kinds.of_run(ctx.state)
    image, version = images.image(ctx, "esphome")
    data = uf2.write(image, name=f"esphome-{kind.key}", version=version)
    seconds = handover.send_as_esphome_update(ctx, data, f"ESPHome {version}")
    return {"seconds": seconds, "version": version}


def step_openbeken_update(ctx: Context) -> dict[str, Any]:
    """U3 - this release's OpenBeken, fetched by the earlier release into the
    download slot as O1 has it fetch ESPHome: its settings are kept, and its
    driver, finding the Wi-Fi set, imports nothing from the store again."""
    image, version = images.image(ctx, "openbeken")
    host = ctx.state.input("device_ip")
    seconds = serve_to_device(ctx, images.as_sent(ctx, "U3", image), f"OpenBeken {version}",
                            lambda url: openbeken.ota_http(host, url), unstick=lambda: openbeken.restart(host))
    return {"seconds": seconds, "version": version}
