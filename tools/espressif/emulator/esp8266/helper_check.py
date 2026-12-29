#!/usr/bin/env python3
"""The ESP8266 helper's own checks, tried on the helper itself in the ESP8266
emulator: the build a run sends (images.build: the published one, or the one
AUTOFLASH_ESP8266_HELPER_BUILD names) sent a test device on Sonoff's firmware
as eWeLink sends an update (esp8266-emu.sh upgrade), so it starts as a run's
does, on the home Wi-Fi Sonoff's firmware saved. The checks every chip's helper
passes, and how a group of them is run, are tools/repo/helper_checks.py's.

    tools/espressif/emulator/esp8266/helper_check.py [--instance N] [--only GROUP...]

- retry: its tries of the home network from its own, the home network's
  router off: none while the station on its own network is joined, one once
  it has left, and back on the home network with the router on, its one
  access point surveyed once for that try (helper_checks.own_network_retry_checks,
  the router and the station through bekensim's control port:
  access_point). About seventeen minutes.
- layout: on a flash laid out for 4 MB (size map 4), the POW R2's: the
  parameters found at its end, Sonoff's firmware chosen again there, the
  whole of it read and hashed, another map refused, and the device back online
  on Sonoff's firmware after a restart; then started by eboot, as the way back
  starts it: nothing written until it is told the layout, and written past
  1 MB and at the parameters once it is; and a boot.bin that names another map
  put right.
- record: on a flash that keeps Sonoff's earlier settings record, the B1's:
  the home network joined from it, and the device back online on Sonoff's
  firmware after a restart; and with the record's word spoilt, its own
  network raised.

Each device starts afresh, from this instance's test flash (made first where
there is none) or, for the last two, one made for the check, and is stopped
once its checks end. The instance is 81
unless given, claimed for this process and refused where another runs it;
the exit status is 0 only if every check passed.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))

from tools.autoflash import helper_protocol, plans, records  # noqa: E402
from tools.autoflash.routes.esp8266 import helper as routes_helper, images, sonoff, tasmota  # noqa: E402
from tools.espressif import esp8266_boot, esp8266_record  # noqa: E402
from tools.espressif.emulator.esp8266 import flash  # noqa: E402
from tools.ewelink.stub_cloud import stub_server  # noqa: E402
from tools.repo import access_point, helper_checks  # noqa: E402
from tools.repo.helper_checks import OWN_NETWORK, Device, Found, recorder, wait_logged  # noqa: E402

# How long the device may take to come online at its stub, and the helper
# to join the home network once sent (the update's fetch is about 15 s).
ONLINE_WITHIN, JOINED_WITHIN = 600, 600
# The stub's line as the device is online there (check.ONLINE's).
ONLINE = stub_server.ROLE.format("device").encode()
JOINED = b"joined the home network"
# How many times the ESP8266's helper surveys the home network for a try
# that joins: once, its one access point (access_point.AccessPoint.surveys).
SURVEYS = 1
# The firmware models whose flash each group is made as (flash.py --model): one
# laid out for 4 MB, and one that keeps the earlier record and stays online on
# a 1 MB flash.
FOUR_MB_MODEL, RECORD_MODEL = "PSC-B67-GL", "PSF-BLB-GL"
FOUR_MB = images.LAYOUTS["esp8266-4m"]


class Emulated(helper_checks.Emulated):
    """Instance N of the ESP8266 emulator, through esp8266-emu.sh."""

    SCRIPT = ROOT / "tools/espressif/emulator/esp8266/esp8266-emu.sh"

    def __init__(self, n: int) -> None:
        super().__init__(n)
        self.state = records.CAPTURES / f"emulation/esp8266/state-{n}"
        self.air = access_point.BekensimAccessPoint(self.ask, surveys=SURVEYS)

    def done(self, *args: str, timeout: float = 300) -> str:
        """esp8266-emu.sh ARGS, which must succeed: what it printed."""
        finished = self.run(*args, timeout=timeout)
        if finished.returncode:
            raise OSError(f"esp8266-emu.sh {' '.join(args)}: {(finished.stderr or finished.stdout).strip()[-300:]}")
        return finished.stdout

    def ask(self, command: str) -> str:
        """A line to bekensim's control port, its answer back."""
        return self.run("control", *command.split()).stdout.strip()

    def read(self, name: str) -> bytes:
        try:
            return (self.state / name).read_bytes()
        except OSError:
            return b""

    def serial(self) -> bytes:
        return self.read("serial.log")

    def file(self, name: str, data: bytes = b"") -> Path:
        """This instance's file `name` beside its state, `data` written to it
        where given."""
        path = self.state.parent / f"helper-check-{self.n}-{name}"
        if data:
            path.write_bytes(data)
        return path

    def made(self, model: str) -> Path:
        """`model`'s test flash, made for this instance."""
        path = self.file("flash.bin")
        self.done("flash", "--model", model, str(path), timeout=1800)
        return path

    def start(self, made: Path | None = None) -> None:
        """Afresh from the flash `made`, else this instance's test flash,
        online at its stub, then sent the helper, which joins the home
        network."""
        if made is None and not (self.state.parent / f"flash-{self.n}.bin").exists():
            self.done("flash", timeout=1800)
        self.fresh(*([made] if made else []))
        self.online(0)
        sent = images.build(images.LAYOUTS["esp8266-1m"])
        started = len(self.serial())
        self.done("upgrade", *(str(self.file(name, sent.links[name].data)) for name in (images.USER1, images.USER2)),
                  sent.version)
        self.joined(started)

    def fresh(self, *flash_file: Path) -> None:
        """A new device, its state cleared, from `flash_file`, else this
        instance's test flash."""
        self.stop()
        self.stops.replaced()   # its serial log goes with its state
        self.done("--fresh", "device", *map(str, flash_file), timeout=1800)

    def online(self, start: int) -> None:
        """Waits until Sonoff's firmware is online at the stub, from `start`
        in its log."""
        if wait_logged(lambda: self.read("stub.log"), ONLINE, start, within=ONLINE_WITHIN)[0] < 0:
            raise TimeoutError(f"the device never came online at its stub ({self.state}/stub.log)")

    def joined(self, start: int = 0) -> Device:
        """The helper, once it has joined the home network, from `start` in the
        device's serial output."""
        at = wait_logged(self.serial, JOINED, start, within=JOINED_WITHIN)[0]
        if at < 0:
            raise TimeoutError(f"the helper never joined the home network ({self.state}/serial.log)")
        wait_logged(self.serial, b"\n", at, within=10)
        return Device(re.match(JOINED + rb": ([0-9.]+)", self.serial()[at:]).group(1).decode())

    def stop(self) -> None:
        self.run("stop")


def retry_checks(emulated: Emulated) -> Found:
    found: Found = []
    emulated.start()
    helper_checks.own_network_retry_checks(emulated.serial, emulated.air, recorder(found))
    return found


def back_on_sonoff(emulated: Emulated, device: Device, check: helper_checks.Check) -> None:
    """The helper restarted into Sonoff's firmware in user1, which it chose
    again as it started, and that online at the stub again."""
    before = len(emulated.read("stub.log"))
    code, said = device.ask("/restart", b"")
    check("it restarts into Sonoff's firmware in user1", code == 200 and b"Restarting into user1" in said, said)
    try:
        emulated.online(before)
        back = True
    except TimeoutError:
        back = False
    check("the device is back online on Sonoff's firmware", back, emulated.serial()[-300:])


def layout_lines(info: dict[str, str]) -> str:
    return "; ".join(f"{line}: {info.get(line)}" for line in ("flash size", "flash chip size", "size map", "parameters"))


def layout_checks(emulated: Emulated) -> Found:
    found: Found = []
    check = recorder(found)
    emulated.start(emulated.made(FOUR_MB_MODEL))
    device = emulated.joined()
    info = device.info()
    says = {"flash size": str(FOUR_MB.size), "flash chip size": str(FOUR_MB.size), "size map": str(FOUR_MB.size_map),
            "parameters": f"0x{FOUR_MB.params[0]:x}"}
    check("/info says a flash laid out for 4 MB", says.items() <= info.items(), layout_lines(info))
    check("Sonoff's firmware in user1 is what a power cycle starts",
          info.get("fallback slot") == f"user1 at 0x{esp8266_boot.USER1:x}", info.get("fallback slot", ""))
    host = device.base.removeprefix("http://")
    whole, _ = routes_helper.read_flash_checked(host, {})
    check("the 4 MB read whole, by the device's own hash of it", len(whole) == FOUR_MB.size, str(len(whole)))
    if len(whole) != FOUR_MB.size:
        return found   # nothing after can be looked for in it
    live = whole[esp8266_boot.live_params(whole):][:8]
    check("the parameters at the flash's end start user1",
          esp8266_boot.chosen(live, FOUR_MB).start == esp8266_boot.USER1, live.hex())
    one_mb = images.LAYOUTS["esp8266-1m"]
    check("nothing is written where a 1 MB flash keeps them",
          set(whole[one_mb.params[0]:one_mb.size]) == {0xFF}, "")
    code, said = device.ask(f"/layout?map={one_mb.size_map}", b"")
    check("another map than its header's refused", code == helper_protocol.UNSAFE, said)
    back_on_sonoff(emulated, device, check)

    # As the way back starts it: Tasmota's eboot, then its e9 image, its Wi-Fi after it.
    e9 = images.build(one_mb).links[images.USER1_E9].data
    sent = sonoff.installer_upload(tasmota.official("app")[:plans.SECTOR], e9, *flash.public_dump.HOME_WIFI)
    emulated.fresh(emulated.file("eboot.bin", sent + whole[len(sent):]))
    device = emulated.joined()
    info = device.info()
    check("started by eboot, it says the layout is not told", info.get("size map") == helper_protocol.NOT_TOLD
          and "flash size" not in info and info.get("bootloader") == routes_helper.EBOOT, layout_lines(info))
    table, data = info.get("partition table sha256", ""), bytes(range(256)) * 16
    code, said = device.write(images.RECORD_AT, data, table)
    check("a write refused until it is told", code == helper_protocol.UNSAFE and b"not told" in said, said)
    code, said = device.erase(FOUR_MB.user2, plans.SECTOR, table)
    check("and an erase", code == helper_protocol.UNSAFE and b"not told" in said, said)
    code, said = device.ask(f"/flash?at={FOUR_MB.flag:#x}&len={plans.SECTOR:#x}")
    check("but its chip read to the end", code == 200 and said == whole[FOUR_MB.flag:], str(code))
    code, said = device.ask(f"/layout?map={FOUR_MB.size_map}", b"")
    check("the layout told", code == 200, said)
    other = esp8266_boot.other_params(whole)
    for what, at, all_of_it in (("the run's record", images.RECORD_AT, False), ("past 1 MB", 0x200000, False),
                                ("the parameters' other copy", other, True)):
        code, said = device.write(at, data, table, whole=all_of_it)
        check(f"{what} written then", code == 200 and b"written: 1 of 1" in said, said)
    code, said = device.ask(f"/layout?map={one_mb.size_map}", b"")
    check("another map refused once written by it", code == helper_protocol.UNSAFE, said)
    # boot.bin back, its header naming another map, then the right one: sector 0
    # is still to be written, and nothing else until it names the layout.
    for size_map in (one_mb.size_map, FOUR_MB.size_map):
        sector0 = bytearray(whole[:plans.SECTOR])
        sector0[3] = size_map << 4 | sector0[3] & 0x0F
        code, said = device.write(0, bytes(sector0), table, whole=True)
        check(f"boot.bin naming size map {size_map} written to sector 0", code == 200, said)
        table = plans.sha256(bytes(sector0))
        code, said = device.write(0x201000, data, table)
        if size_map == FOUR_MB.size_map:
            check("and all is written on", code == 200 and b"written: 1 of 1" in said, said)
        else:
            check("and nothing else", code == helper_protocol.UNSAFE and b"names size map" in said, said)
    return found


def record_checks(emulated: Emulated) -> Found:
    found: Found = []
    check = recorder(found)
    made = emulated.made(RECORD_MODEL)
    record_flash = made.read_bytes()
    check("the test flash keeps the earlier record", esp8266_record.holds(record_flash), "")
    emulated.start(made)
    check("the home network joined from the earlier record", True)
    back_on_sonoff(emulated, emulated.joined(emulated.serial().rfind(helper_checks.STARTED_BY)), check)

    # The helper in user2 as Sonoff's updater leaves it, both copies' word spoilt.
    user2 = images.build(images.LAYOUTS["esp8266-1m"]).links[images.USER2].data
    spoilt = bytearray(flash.on_user2(record_flash, user2))
    for at in esp8266_record.COPIES:
        spoilt[at + esp8266_record.WORD_AT] ^= 1
    emulated.fresh(emulated.file("spoilt.bin", bytes(spoilt)))
    raised, _ = wait_logged(emulated.serial, OWN_NETWORK, 0, within=JOINED_WITHIN)
    check("with the record's word spoilt, its own network raised", raised >= 0 and JOINED not in emulated.serial(),
          emulated.serial()[-300:])
    return found


GROUPS = {"retry": retry_checks, "layout": layout_checks, "record": record_checks}


def main(argv: list[str] | None = None) -> int:
    return helper_checks.group_main(argv, doc=__doc__, family="esp8266", chip="esp8266", label="esp8266", groups=GROUPS,
                                    emulated=Emulated,
                                    errors=(TimeoutError, OSError, access_point.AccessPointError))


if __name__ == "__main__":
    sys.exit(main())
