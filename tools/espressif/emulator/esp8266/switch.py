#!/usr/bin/env python3
"""An emulated ESP8266 device on Sonoff's firmware switched on or off, as the
eWeLink app switches it: signed in to its local stub's account, the update
sent on the app's WebSocket, which the stub passes to the device.

    python3 -I switch.py ROUTER CA on|off

ROUTER and CA are upgrade.py's. esp8266-emu.sh switch runs it in the device's
container. It does not wait for the device's answer: one whose light a second
chip drives (Kind.serial_light) answers only once that chip has.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 3 or args[2] not in ("on", "off"):
        print(__doc__, file=sys.stderr)
        return 2
    sys.path.insert(0, str(ROOT))
    from tools.espressif.emulator.esp8266 import upgrade
    region, session, device = upgrade.signed_in(*args[:2])
    from tools.ewelink import relay

    ws = relay.app_socket(region, session)
    try:
        relay.send_update(ws, device, {"switch": args[2]})
    finally:
        ws.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
