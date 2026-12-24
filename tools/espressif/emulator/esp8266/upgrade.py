#!/usr/bin/env python3
"""The update the local stub offers an emulated ESP8266 device, sent it as
the eWeLink app sends one when you tap Update: signed in to the stub's
account, the device's offer asked for, and the `upgrade` command naming its
files sent on the app's WebSocket. The device then fetches its other slot's
file from the stub and installs it.

    python3 -I upgrade.py ROUTER CA

ROUTER is the address the stub serves on (the device's router), CA the CA
it is trusted under. esp8266-emu.sh upgrade runs it in the device's container,
once it has put the update where the stub offers it from. It prints the
device's answer to the command, and fails where there is no offer or the
device refuses it.
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
# How long the device may take to answer the command (seconds).
ANSWER_WAIT = 30.0


def command(device: dict, offer: dict, apikey: str, sequence: str) -> dict:
    """The `upgrade` the app sends for `offer`, eWeLink's offer to `device`."""
    return {"action": "upgrade", "deviceid": device["deviceid"], "apikey": apikey, "userAgent": "app",
            "sequence": sequence, "params": {"model": offer.get("model", ""), "version": offer["version"],
                                             "binList": offer["binList"]}}


def answer_to(ws, sequence: str, wait: float = ANSWER_WAIT) -> dict:
    """The device's answer to the command `sequence` names, passed back by the
    stub: an answer naming it, or, as 3.8.2 answers, its update saying the
    update has started ({"error": 0} then). What else comes on the socket
    meanwhile is passed over."""
    end = time.monotonic() + wait
    while time.monotonic() < end:
        try:
            message = ws.receive_json(timeout=max(0.1, end - time.monotonic()))
        except TimeoutError:
            break
        if not isinstance(message, dict):
            continue
        if message.get("sequence") == sequence and "error" in message:
            return message
        params = message.get("params") if isinstance(message.get("params"), dict) else {}
        if message.get("action") == "update" and (params.get("only_device") or {}).get("ota") == "start":
            return {"error": 0}
    raise SystemExit("the device did not answer the upgrade command")


def signed_in(router: str, ca: str) -> tuple[str, dict, dict]:
    """The stub on `router`, trusted under `ca`, signed in to as the app: the
    account's region, its session, and its one device."""
    # Read as these modules are imported: the account API and the app's
    # dispatch at the stub, under its CA.
    os.environ["AUTOFLASH_EWELINK_API_BASE"] = f"https://{router}"
    os.environ["SSL_CERT_FILE"] = ca
    from tools.ewelink.get_device_key import get_devices, login_session

    # The stub takes any account; this is its placeholder one (docs/cloud-stub.md).
    region, session = login_session("stub@autoflash-stub.test", "stub", "+44", "eu")
    device, = get_devices(region, session["at"])
    return region, session, device


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    sys.path.insert(0, str(ROOT))
    region, session, device = signed_in(*args)
    from tools.ewelink.query_ota import latest_offer, ota_identity
    from tools.ewelink.relay import app_socket

    offers = latest_offer(region, session["at"], ota_identity(device)).get("offers") or []
    if not offers:
        raise SystemExit("the stub offers the device no update: esp8266-emu.sh upgrade puts one there")
    sequence = str(int(time.time() * 1000))
    ws = app_socket(region, session)
    try:
        ws.send_json(command(device, offers[0], session["user"]["apikey"], sequence))
        answer = answer_to(ws, sequence)
    finally:
        ws.close()
    print(json.dumps({key: answer[key] for key in ("error", "reason") if key in answer}))
    return 0 if answer.get("error") == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
