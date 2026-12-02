"""The hooks Sonoff's S61 firmware needs of bekensim to come online, as the
rules file bekensim reads (--hooks; tools/bekensim/'s src/hooks.h), at the
places stock_points.find finds in the app, each rule guarded by the code it
was made from, so it keeps still under any other firmware the device is
converted to. They are what the research drivers once put on the Python
emulator through Unicorn (archive/s61-research/cloud_online.py's StockHooks).

- gate: the integrity gate's compare said equal (its r0 0);
- wifi-ssid, wifi-pass: EasyFlash's read answered with the home Wi-Fi, as a
  provisioned device's store gives it (the S61 reads its Wi-Fi there, not
  from the app store ef40.provision seeds);
- trust-anchor: CoolKit's root, as the firmware is about to parse it,
  replaced by the stub's CA;
- cloud-prep, pair-trigger: FORCE_AT seconds into a boot, the cloud's flag
  set, then the two calls a device makes once paired by a phone;
- cloud-start: counted, each time the cloud is dialled;
- app-start: "[device] the app starts: Sonoff's firmware", or another
  firmware's line where none of them is there.

Timer 5's kick is not here: bekensim's Timer 5 counts its own period (the
fork's 0040), and its every-tick status reset the device by its watchdog.

The rules are made for each app this boot can start: the one there, and one
staged in the download slot, which the bootloader installs first.

Each rule's guard is the app's own bytes at its address, so the rules file
holds a few bytes of Sonoff's firmware: it is made at run time, into the
device's state folder under captures/, and never kept in the repository,
whose tests guard their rules with made-up bytes.
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent), str(HERE.parents[2])]   # the emulator's modules, the Beken tools, the checkout
import rebuild_dump  # noqa: E402
import stock_cloud  # noqa: E402  (the home Wi-Fi, the trigger's time, CoolKit's name)
import stock_points  # noqa: E402
from tools.beken import rbl  # noqa: E402

# The bytes a rule's code is checked by: enough that another firmware's code
# there is not them.
CODE_BYTES = 8
STARTS_SONOFF = "[device] the app starts: Sonoff's firmware"
STARTS_OTHER = "[device] the app starts: another firmware"
# An app stock_points finds no place in, and why.
NO_HELP = "[device] no help for this app: %s"


def code(app: bytes, address: int) -> str:
    offset = address - stock_points.APP_BASE
    return app[offset:offset + CODE_BYTES].hex()


def rules(points, app: bytes, *, ca_pem: bytes, suffix: str = "") -> list[dict]:
    """The rules for the app `app`, its places `points` (stock_points.find),
    the trust anchor swapped for `ca_pem`; each id ending in `suffix`."""
    def rule(name: str, at: int, do: list, code_from: int | None = None, **more) -> dict:
        made = {"id": name + suffix, "at": "%#x" % at, "code": code(app, at if code_from is None else code_from)}
        if code_from is not None:
            made["code_at"] = "%#x" % code_from
        return {**made, **more, "do": do}

    wifi = []
    for key, value in (("wifi-ssid", stock_cloud.SSID), ("wifi-pass", stock_cloud.PW)):
        # Its length in bytes, as EasyFlash gives it: a UTF-8 name's characters
        # are fewer, and the firmware, given that many, looked for a network
        # named by the name's first bytes alone, and never joined one.
        wifi.append(rule(key, points.ef_get_env_blob, [["write", "r1", "text:" + value.decode()],
                                                      ["write", "r3", "u32:%d" % len(value)],
                                                      ["set", "r0", len(value)], ["return"]],
                         **{"if": [["str", "r0", key]]}))
    ours = (ca_pem if ca_pem.endswith(b"\n") else ca_pem + b"\n") + b"\0"
    return [
        rule("app-start", stock_points.APP_BASE, [["log", "serial", STARTS_SONOFF]], code_from=points.after_memcmp),
        rule("gate", points.after_memcmp, [["set", "r0", 0]]),
        *wifi,
        rule("trust-anchor", points.x509_crt_parse, [["replace", "r1", "r2", "hex:" + ours.hex()]],
             **{"if": [["range", "r2", 1, stock_cloud.LONGEST_PEM],
                       ["der-contains", "r1", "r2", stock_cloud.COOLKIT_CN.decode()]]}),
        rule("cloud-start", points.ais_cloud_start, []),
        rule("cloud-prep", points.appfw_loop,
             [["log-str", "net", "*%#x+%#x" % (points.ctx_pointer, points.url_offset), 32,
               "[dispatch url (factory) = %s -> redirected to the stub]"],
              ["write", "%#x" % points.cloud_flag, "u8:1"]],
             once=True, since="app-start" + suffix, after_ms=round(stock_cloud.FORCE_AT * 1000)),
        rule("pair-trigger", points.appfw_loop,
             [["log", "net", "[pairing-success trigger]"],
              ["call", "%#x" % (points.lan_publish | 1), "%#x" % (points.start_cloud | 1)]],
             once=True, after="cloud-prep" + suffix),
    ]


def apps_this_boot(flash: bytes) -> list[bytes]:
    """The app in `flash`, and the one staged in its download slot (an RBL),
    which the bootloader installs before it starts it: the slot where the
    bootloader's partition table puts it, as app_of_flash finds the app."""
    apps = [stock_points.app_of_flash(flash)]
    slot = rebuild_dump.partitions(flash)["download"]
    staged = flash[slot.offset:slot.offset + slot.length]
    if staged[:len(rbl.MAGIC)] == rbl.MAGIC:
        try:
            apps.append(rbl.unpack(staged))
        except rbl.RblError:
            pass
    return apps


def hook_file(flash: bytes, *, ca_pem: bytes) -> tuple[dict, list[str]]:
    """The rules file for a boot of `flash` - each stock app's rules, once a
    build, and the line any other firmware's start gets - and why each other
    app gets none (stock_points' miss)."""
    made, starts, seen, misses = [], [], [], []
    for app in apps_this_boot(flash):
        try:
            points = stock_points.find(app)
        except stock_points.PointError as exc:
            misses.append(str(exc))
            continue
        suffix = "" if not seen else ".%d" % (len(seen) + 1)
        found = rules(points, app, ca_pem=ca_pem, suffix=suffix)
        unsuffixed = rules(points, app, ca_pem=ca_pem)
        if unsuffixed in seen:   # the same build twice: its rules once
            continue
        seen.append(unsuffixed)
        made += found
        starts.append("app-start" + suffix)
    made.append({"id": "app-start-other", "at": "%#x" % stock_points.APP_BASE, "unless": starts,
                 "do": [["log", "serial", STARTS_OTHER]]})
    return {"rules": made}, misses
