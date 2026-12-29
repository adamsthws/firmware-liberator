#!/usr/bin/env python3
"""The firmware each device ends on, converted on its emulator: the same check
for every device the tool converts, so a new one has it by being added.

    python -I tools/repo/emulator_check.py list [--changed-since COMMIT]
        as JSON, the devices to check and the emulator image each needs: those a
        change since COMMIT could affect, or every one that has something to run
        from (NOTHING_TO_RUN names those that have not); a device with a motor
        mode once more for each of its motor copies (--motor), and one whose
        Sonoff firmware has interlock once more with it set (--interlock)
    .venv/bin/python -I tools/repo/emulator_check.py DEVICE [--instances N,M]
        its check: each final firmware installed, then each device taken to the
        other (a Beken one then back to Sonoff's), two ways side by side (a way goes on as soon as its own run is
        done), on the two emulators numbered, else on the first two free here,
        claimed while it runs (emulator_cap.chosen), so checks started
        at once on one computer never share one; they need the cores for them
        (cpu_load.EMULATOR_CORES), which it warns of. Nothing here needs a secret or an
        account: an Espressif device starts from its public dump on the
        cloud stub (public_dump.DUMPS, or UPDATES on another's), an S61 from
        upstream's public dump, and a Beken device with no public dump from a
        flash rebuilt from the S61's and its official update file
        (rebuilt_flash): one whose file is not published, by hand, from your
        copy named in AUTOFLASH_BEKEN_EMU_OFFICIAL (OFFICIAL_FILES), as list
        leaves it out. A Beken device the tool only reads out is read out,
        and a conversion of it turned down. An ESP8266 device runs the Sonoff app published for
        its model on an S26R2's public dump, or the one flash.DONORS names
        for it, its own or a near device's, read out first, then each final
        firmware installed and taken back to Sonoff's
        (tools/espressif/emulator/esp8266/check.py). On the firmware each
        way ends on, the device's button and wall switches are pressed, each
        to switch its relay (Device.inputs_problem), a fan set to each
        of its speeds (Device.fan_problem), a radio chip on its serial
        line told to learn a code (Device.radio_problem), a light a chip on
        its serial line drives switched (light_problem), a dry contact seen
        to follow its relay until it is separated (ContactDevice.problem),
        and a latching relay's coils seen pulsed as it is switched
        (LatchingDevice.problem); a Beken device's relay that two pins work
        is held to Sonoff's steps on them (PullInDevice.problem). A device whose Sonoff firmware's inching the
        tool carries across (Kind.inching) has some set there first, as the
        eWeLink app sets it (taken_in_app), and must have it on every firmware
        after, where its relay must then go off by itself
        (InchingDevice.problem); an ESP8266 or Beken device must report it back
        on Sonoff's too. One of its ways reads the device out first, with
        another setting then, which its Sonoff backup has and no conversion
        may carry (BEFORE_READOUT), and that backup must be at its end as the
        readout left it. A device not ready yet is checked too where
        it has a check, asked for by its key (CHECKED), though list leaves it
        out until it is ready.
    .venv/bin/python -I tools/repo/emulator_check.py DEVICE --motor [COPY] [--instances N,M]
        the same for a device with a motor mode, from its test copy set up to
        drive a motor (public_dump.MOTOR_COPIES: calibrated, its travel timed,
        its outputs reversed and its wall switches hold to run and swapped;
        one-button, its wall switches each one push-button): each firmware it
        ends on then shown set to the travel, direction and wall switches
        carried across, driving the motor that way, its outputs never on
        together and both off after a power cut, and the motor moved and
        stopped by its wall switches, as they are set, and its button
        (motor_problem); the first firmware of each way then set to another
        travel, direction and wall switches (moved_setup), which the next must
        carry across; Tasmota there then given a rule of its owner's in Rule1
        and the tool run on it again, which must leave the rule as it is
        (owner_rule_problem)
    .venv/bin/python -I tools/repo/emulator_check.py DEVICE --interlock [--instances N,M]
        the same for a device whose Sonoff firmware has interlock
        (Kind.interlock), with that set there in place of inching, which that
        firmware clears as it is turned on: on each firmware it must have it,
        no two relays on together, one with a time set go off by itself all
        the same, and every relay be off after a power cut
        (InterlockDevice.interlock_problem)
    .venv/bin/python -I tools/repo/emulator_check.py DEVICE --back [--instances N]
        an Espressif device with a public dump taken to Tasmota, its own
        partitions behind its app slots (Layout.after_slots) written over as
        Tasmota's filesystem may write them, then back to Sonoff's firmware,
        after which they must be as its test copy has them (back_problem)
"""

from __future__ import annotations

import argparse
import contextlib
import dataclasses
import itertools
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import IO

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tools.autoflash import (dry_contact, esphome, inching, interlock, kinds, motor as motor_setup,  # noqa: E402
                             openbeken, restart, tasmota_rules)
from tools.espressif import layouts  # noqa: E402
from tools.repo import cpu_load, emulator_buttons, emulator_cap, emulator_stats, emulator_stops  # noqa: E402

# Each family's emulator (Kind.family's): the image a device's job waits for,
# as its workflow publishes it, and the variable that says where the tool
# pulls it from. The Beken and ESP8266 devices both run on bekensim's.
BEKENSIM = {"image_workflow": "bekensim-emulator-image.yml", "image_tag": "tools/bekensim/image.sh tag",
            "image_name": "autoflash-bekensim-emu", "published_variable": "AUTOFLASH_BEKENSIM_EMU_PUBLISHED"}
EMULATORS = {
    "espressif": {"image_workflow": "emulator-image.yml", "image_tag": "tools/espressif/emulator/image.sh tag",
                  "image_name": "autoflash-emu", "published_variable": "AUTOFLASH_EMU_PUBLISHED"},
    "beken": BEKENSIM,
    "esp8266": BEKENSIM,
}
# The emulator a family's devices run on, where it is kept outside the
# family's folder: the Beken and ESP8266 emulators' is bekensim.
ENGINE_FOLDERS = {"beken": ("tools/bekensim/",), "esp8266": ("tools/bekensim/",)}
# What every device's conversion runs on, whichever changed: devices/shared-esphome/
# is in every device's ESPHome.
SHARED = ("tools/autoflash/", "tools/ewelink/", "tools/checks/", "devices/shared-esphome/",
          "tools/repo/emulator_check.py", "artifacts/", ".github/workflows/emulator-check.yml")
LOGS = ROOT / "captures/emulation/device-check"
# Devices with nothing for an emulator to run: no public dump, nor a flash to
# rebuild from an official update file. A device is here by decision:
# tests/repo/test_emulator_check.py fails on one that has neither something to
# run from nor a place here.
NOTHING_TO_RUN: set[str] = set()
# Beken devices whose official update file is not published
# (public_copies.UNPUBLISHED), by the file's SHA-256: checked by hand from a
# copy of it named in OFFICIAL_SETTING, which must be that file, and given no
# job by list, as CI has none.
# The Orb Socket Type E's is not known: it runs from the Type F's.
OFFICIAL_FILES = dict.fromkeys(("sonoff-ws01tpf-e", "sonoff-ws01tpe-e"),
                               "e24405ad2d1b154fc35063909020c91c458182c37085944fc9c9bf40daf596b9")
OFFICIAL_SETTING = "AUTOFLASH_BEKEN_EMU_OFFICIAL"
# The Beken device whose public dump gives a rebuilt flash its bootloader,
# radio data and settings (rebuilt_flash).
REBUILT_FROM = "sonoff-s61"
# That dump, as upstream BekenEmulator publishes it and beken-emu.sh dump
# fetches it into folders.FIRMWARES, by its name and SHA-256.
S61_DUMP = ("Sonoff_S61s_EUPlug_WBBK_01P_V1.3.bin", "0f858068b7b6c4107119e6afdf7a6eb05349234e726028602dbcf63b92ad6df3")
# An Espressif device's two ways, each a final firmware then the other, the
# first read out before them, where its Sonoff firmware has a setting the
# conversion carries (check_public_dump).
READOUT = "readout"
ESPRESSIF_WAYS = ((READOUT, "tasmota", "esphome"), ("esphome", "tasmota"))


def affected(kind: kinds.Kind, changed: list[str]) -> bool:
    """Whether a change to these paths could change how `kind` converts."""
    family = kinds.chip_maker(kind)
    # A chip's folder holds what every device on it shares.
    own = (f"devices/{kind.key}/", f"devices/{kind.chip}/", f"tools/{family}/", *ENGINE_FOLDERS.get(kind.family, ()),
           *SHARED)
    return any(path.startswith(own) for path in changed)


def changed_since(commit: str) -> list[str] | None:
    """The paths changed since `commit`; None where git cannot say, as for a
    first push, whose `before` is all zeros."""
    found = subprocess.run(["git", "-C", str(ROOT), "diff", "--name-only", commit, "HEAD"],
                           capture_output=True, text=True, check=False)
    return found.stdout.split() if found.returncode == 0 else None


def jobs(changed: list[str] | None) -> list[dict[str, str]]:
    """Each device's check, and beside it a device with a motor mode's motor
    checks (public_dump.MOTOR_COPIES) and that of one with interlock
    (Kind.interlock), one job each: each runs on a runner of its own, so none
    waits for another. `name` tells them apart."""
    from tools.espressif.emulator import public_dump
    found = []
    for kind in kinds.READY:
        if kind.key in NOTHING_TO_RUN or kind.key in OFFICIAL_FILES or (changed is not None
                                                                        and not affected(kind, changed)):
            continue
        family = kinds.chip_maker(kind)
        job = {"device": kind.key, "name": kind.key, "family": family, **EMULATORS[kind.family]}
        found += [job, *({**job, "motor": copy, "name": f"{kind.key} motor{'' if copy == 'motor' else ' ' + copy}"}
                         for copy in public_dump.MOTOR_COPIES.get(kind.key, ())),
                  *([{**job, "interlock": "interlock", "name": f"{kind.key} interlock"}] if kind.interlock else [])]
    return found


# What Tasmota's filesystem is taken to have written over the device's own
# partitions behind its app slots, before it goes back to Sonoff's firmware.
TASMOTA_WROTE = 0x42


def written_over(flash: bytes, stock: bytes, layout) -> bytes:
    """`flash`, a device on Tasmota, with TASMOTA_WROTE over each sector of its
    own partitions behind its app slots still as its test copy `stock` has it.
    A sector Tasmota has written is its filesystem's (LittleFS, which erases a
    block before it uses one, so never reads one it has not written) and is
    left as it is: written over, the filesystem is spoilt and formatted again
    as Tasmota starts, and Tasmota's settings, a file there, go with it."""
    flash = bytearray(flash)
    for _, offset, size in layout.after_slots:
        for at in range(offset, offset + size, layouts.SECTOR):
            end = min(at + layouts.SECTOR, offset + size)
            if flash[at:end] == stock[at:end]:
                flash[at:end] = bytes([TASMOTA_WROTE]) * (end - at)
    return bytes(flash)


def unstopped(kind: kinds.Kind, instance: int, way: Callable[[], int]) -> int:
    """`way()`, a check's on Espressif emulator `instance`, failed too where
    the emulator stopped by itself at any moment of it (emulator_stops), as a
    way on bekensim is (the Beken suite's check_way)."""
    from tools.espressif.emulator import public_devices
    stops = emulator_stops.Stops(lambda: public_devices.serial_log(instance), emulator_stops.of_qemu)
    stops.begin()
    try:
        failed = way()
    finally:   # of a way that raised too, as what may have ended it
        for why in stops.look():
            print(f"FAIL  {kind.key}: the emulator stopped by itself: {why}", flush=True)
    return 1 if stops.look() else failed


def check_back(kind: kinds.Kind, instance: int) -> int:
    """An Espressif device from its public dump, on the cloud stub, taken to
    Tasmota, then back to Sonoff's firmware (back_problem)."""
    from tools.espressif.emulator import fault_suite, public_dump, public_devices

    public_dump.make(kind.key)
    dump = public_dump.recipe(kind.key)
    stub = ("--stub-cloud", f"--device={dump.mac}")
    folder = LOGS / f"{kind.key}-back"
    saved = f"check-{kind.key}-{instance}-back"
    try:
        converted, said = public_devices.run(instance, None, "tasmota", saved, folder / f"{instance}-tasmota.log",
                                             kind=kind, extra=(*stub, "--fresh"))
        print(f"{'PASS' if converted else 'FAIL'}  {kind.key} from Sonoff's to tasmota: {said}", flush=True)
        if not converted:
            return 1
        layout = layout_of(kind)
        stock = public_dump.built(dump)[0]
        flash = written_over((public_devices.SAVED / saved / "flash.bin").read_bytes(), stock, layout)
        (public_devices.SAVED / saved / "flash.bin").write_bytes(flash)
        converted, said = public_devices.run(instance, saved, "sonoff", None, folder / f"{instance}-sonoff.log",
                                             kind=kind, extra=(*stub, "--keep"))
        problem = back_problem(stock, instance, layout) if converted else None
        print(f"{'PASS' if converted and not problem else 'FAIL'}  {kind.key} on tasmota to Sonoff's: "
              f"{said}{', but ' + problem if problem else ''}", flush=True)
        if converted and not problem:
            print(f"PASS  {kind.key} back on Sonoff's has its partitions behind its slots as before: "
                  f"{', '.join(label for label, _, _ in layout.after_slots) or 'it has none'}", flush=True)
        return 0 if converted and not problem else 1
    finally:
        subprocess.run(["docker", "stop", fault_suite.name(instance)], capture_output=True, check=False)
        subprocess.run(["rm", "-rf", str(public_devices.SAVED / saved)], check=False)


def layout_of(kind: kinds.Kind):
    from tools.autoflash.routes.espressif import images
    return images.layout_of(kind)


def back_problem(stock: bytes, instance: int, layout) -> str | None:
    """What of the device's own partitions behind its app slots, on emulator
    `instance` back on Sonoff's firmware, is not as its test copy `stock` has
    them; None if all is."""
    from tools.espressif.emulator import fault_suite
    flash = (fault_suite.EMU / f"state-{instance}" / "flash.bin").read_bytes()
    differ = [label for label, offset, size in layout.after_slots
              if flash[offset:offset + size] != stock[offset:offset + size]]
    return f"{', '.join(differ)} not as before" if differ else None


def check_public_dump(kind: kinds.Kind, instances: list[int], motor: str = "") -> int:
    """An Espressif device from its public dump, on the cloud stub: with
    `motor`, that test copy of it that drives a motor, each firmware then put
    to motor_problem; in relay mode, the firmware each way ends on to
    espressif_inputs_problem, and each firmware first, on a kind whose inching
    is carried across, to inching_problem. The way that begins with a readout
    has other settings as it is read out - another time, or relay mode - than
    those set after it, which the conversion must carry, and its Sonoff backup
    must be at its end as the readout left it."""
    from tools.espressif.emulator import fault_suite, public_dump, public_devices
    from tools.repo import fault_verdicts

    public_dump.make(kind.key, motor)
    dump = public_dump.recipe(kind.key, motor)
    stub = ("--stub-cloud", f"--device={dump.mac}")

    folder = LOGS / (f"{kind.key}-{motor}" if motor else kind.key)
    # What each firmware is to be set to: what the copy's Sonoff settings say.
    carried = motor_setup.sonoff_setup(json.loads(getattr(dump, "settings", None) or "{}")).over(
        motor_setup.DEFAULT)
    ways = [way if kind.inching or motor else tuple(firmware for firmware in way if firmware != READOUT)
            for way in ESPRESSIF_WAYS]
    emulator_stats.began(folder, family=kind.family, suite="check", device=kind.key, total=sum(map(len, ways)),
                         planned=sum(map(len, ways)), cloud="stub", workers=len(instances))

    def read_out(instance: int, log: Path) -> tuple[dict[str, str], motor_setup.Setup] | None:
        """The device read out with the settings it was given, then given those to
        carry, all said: its backup's files as the readout left them, and what
        a motor is set to; None where a part of it failed."""
        began = time.time()
        problem = public_devices.read_out(instance, folder / f"{instance}-{READOUT}.log", stub)
        taken = fault_verdicts.backup_files(records_of(instance))
        problem = problem or (None if taken else "no Sonoff backup was kept")
        print(f"{'FAIL' if problem else 'PASS'}  {kind.key} on Sonoff's read out{': ' + problem if problem else ''}",
              flush=True)
        emulator_stats.check_run(folder, family=kind.family, device=kind.key, route=f"sonoff>{READOUT}",
                                 passed=not problem, seconds=round(time.time() - began), cloud="stub")
        if problem:
            return None
        problem, kept = (motor_in_app(instance, dump, log) if motor else
                         (params_in_app(instance, dump.deviceid, log, inching_params(kind, GOES_OFF)), {}))
        print(f"{'FAIL' if problem else 'PASS'}  {kind.key} on Sonoff's then given "
              f"{f'a motor, {kept}' if motor else 'another inching'}{': ' + problem if problem else ''}", flush=True)
        return None if problem else (taken, motor_setup.sonoff_setup(kept).over(motor_setup.DEFAULT))

    def way(instance: int, firmwares: tuple[str, ...]) -> int:
        saved, before, wanted, taken = None, None, carried, None
        goes_off = GOES_OFF if kind.inching and not motor else None
        reads_out = firmwares[0] == READOUT
        if goes_off or reads_out:
            log = folder / f"{instance}-{'motor' if motor else 'inching'}.log"
            problem = on_sonoffs(instance, dump.mac, log) or params_in_app(
                instance, dump.deviceid, log, RELAYS_PARAMS if motor else
                inching_params(kind, BEFORE_READOUT if reads_out else GOES_OFF))
            if problem:
                print(f"FAIL  {kind.key} on Sonoff's given {'relay mode' if motor else 'inching'}: {problem}", flush=True)
                return 1
            if reads_out:
                found = read_out(instance, log)
                if found is None:
                    return 1
                (taken, wanted), firmwares = found, firmwares[1:]
        for firmware in firmwares:
            # In relay mode a run leaves the device running, to be looked at
            # and for the way's next run; a motor's is kept for that.
            last = firmware == firmwares[-1] and not motor
            keep = f"check-{kind.key}-{instance}-{firmware}" if motor else None
            log = folder / f"{instance}-{firmware}.log"
            began = time.time()
            converted, said = public_devices.run(instance, saved, firmware, keep, log, kind=kind,
                                               extra=(*stub, *(() if before or goes_off or taken else ("--fresh",)),
                                                      *(() if motor else ("--keep",))))
            start = f"on {before}" if before else "from Sonoff's"
            print(f"{'PASS' if converted else 'FAIL'}  {kind.key} {start} to {firmware}: {said}", flush=True)
            emulator_stats.check_run(folder, family=kind.family, device=kind.key,
                                     route=f"{before or 'sonoff'}>{firmware}",
                                     passed=converted, seconds=round(time.time() - began), cloud="stub")
            if not converted:
                return 1
            if not motor and not last:
                # The next starts from one that has started afresh on this.
                power_cut(instance)
            if goes_off:
                goes_off = min(goes_off, INCHING_LONGEST.get(firmware, goes_off))
                problem = inching_problem(kind, instance, firmware, goes_off, last,
                                          folder / f"{instance}-{firmware}-inching.log")
                done = f"off after {goes_off / 1000:g} s" + (
                    f"; and given {SHORT_INCHING / 1000:g} s, off by itself, seen on its pin" if last else
                    ", after a power cut")
                print(f"{'FAIL' if problem else 'PASS'}  {kind.key} on {firmware} has its inching: "
                      f"{problem or done}", flush=True)
                if problem:
                    return 1
            if last:
                problem = espressif_inputs_problem(kind, instance, firmware)
                if problem != NO_INPUTS:
                    print(f"{'FAIL' if problem else 'PASS'}  {kind.key} on {firmware} follows its button"
                          f"{' and wall switches' if board_inputs(kind)['switches'] else ''}: "
                          f"{problem or 'each press and each change switched its relay'}", flush=True)
                if problem not in (None, NO_INPUTS):
                    return 1
                look = pins_look(kind)
                if look:
                    problem = pins_problem(kind, instance, firmware, folder / f"{instance}-{firmware}-{look}.log")
                    does, done = PINS_LOOKS[look]
                    print(f"{'FAIL' if problem else 'PASS'}  {kind.key} on {firmware} {does}: {problem or done}",
                          flush=True)
                    if problem:
                        return 1
            if motor:
                # Where another firmware follows, this one is then set to
                # moved_setup and kept so, for the next to carry across from
                # it rather than from the backup.
                then = moved_setup(wanted) if firmware != firmwares[-1] else None
                problem = motor_problem(instance, keep, firmware, stub, folder / f"{instance}-{firmware}-motor.log",
                                        wanted, then, board_inputs(kind))
                done = f"set to {described(wanted)}, its outputs interlocked, both off after a power cut, moved " \
                       "and stopped by its wall switches so and its button" + \
                       (f"; then set to {described(then)}" if then else "")
                print(f"{'FAIL' if problem else 'PASS'}  {kind.key} on {firmware} drives its motor: "
                      f"{problem or done}", flush=True)
                if problem:
                    return 1
                wanted = then or wanted
                if firmware == "tasmota" and then:
                    # The tool's rule written over, its wall switches as they
                    # were carried first.
                    wanted = dataclasses.replace(wanted, switches=carried.switches)
                    problem = owner_rule_problem(instance, keep, stub, folder / f"{instance}-{firmware}-owner.log",
                                                 wanted, board_inputs(kind))
                    print(f"{'FAIL' if problem else 'PASS'}  {kind.key} on tasmota keeps a rule of its owner's in "
                          f"Rule1, run again: {problem or 'set to ' + described(wanted) + ', moved by its switches'}",
                          flush=True)
                    if problem:
                        return 1
            saved, before = keep, firmware
        if taken:
            problem = fault_verdicts.backup_changed(records_of(instance), taken)
            print(f"{'FAIL' if problem else 'PASS'}  {kind.key}: "
                  f"{problem or 'its Sonoff backup is as the readout left it'}", flush=True)
            return 1 if problem else 0
        return 0

    try:
        return sum(public_devices.side_by_side([lambda i=instance, w=firmwares: unstopped(kind, i, lambda: way(i, w))
                                                for firmwares, instance in zip(ways, instances)]))
    finally:
        for instance in instances:
            subprocess.run(["docker", "stop", fault_suite.name(instance)], capture_output=True, check=False)
        print(emulator_stats.send(folder), flush=True)
        for instance in instances:
            for firmware in ("tasmota", "esphome"):
                subprocess.run(["rm", "-rf", str(public_devices.SAVED / f"check-{kind.key}-{instance}-{firmware}")],
                               check=False)


# How long the emulated meter takes to show a change: one CSE7761 reading
# (update_interval, 2 s, in devices/sonoff-dualr3/esphome*.yaml), and as long
# again and more for an emulator under load, whose CSE7761 replies come late.
METER_SHOWS = 8.0
# How many times Tasmota is asked its relays' states, a second apart, after
# each move.
TASMOTA_LOOKS = 5
# How long Tasmota is given to run a Backlog of a few commands before the next
# command restarts it (s), as it runs one each 200 ms (SetOption34), and to
# begin a restart it was given a template for, about 2 s after.
TASMOTA_BACKLOG = 5.0
# How long an emulated device switched off is given to be off (s).
OFF_WITHIN = 30.0
# How long a device switched off and on is given to answer again.
BACK_WITHIN = 240.0
# How long a firmware asked to move the motor is given to start it: Tasmota's
# shutter first waits for it to stop (ShutterMotorStop, 0.5 s), as ESPHome's
# script does (run_motor).
STARTS_WITHIN = 10.0
# What MotorDevice.moving says of a firmware that did not answer.
UNANSWERED = "unanswered"
# How long both outputs must be off before the motor turns round (s), as
# devices/sonoff-dualr3/esphome-motor.yaml's run_motor and Tasmota's shutter
# (ShutterMotorStop) wait, and how much less may be seen: the board reads a
# motor's pins every hundredth of a second (COIL_POLL), later under load.
MOTOR_STOPS, SEEN_LATE = 0.5, 0.05
# What Tasmota's wait is made for its wall switches pressed within it (s): its
# presses must each be HELD long enough to be seen under load, which three in
# half a second are not.
LONG_STOP = 3.0
# How long Tasmota's motor has run as it is restarted, in the check's travel a
# tenth of it, how long the restart is given before it is asked anything (s),
# and how far from where it was the shutter may then say it is (of 100).
RUN_BEFORE_RESTART, RESTART_TAKES, KEPT_WITHIN = 6.0, 12.0, 3
# The travel an update is begun in, and how long its connection is then held
# (s): past the travel's end.
HELD_TRAVEL, UPDATE_HELD = 5.0, 8.0
# How far from the travel's end the motor may be seen to stop (s), and how far
# from where its outputs took it the cover may say it is (of 1).
ENDS_WITHIN, PLACED_WITHIN = 0.6, 0.12
# How old the position a power cut leaves may be (s): written each second.
SAVED_WITHIN = 3.0
# Run inside the emulator, beside the device: its cover asked each of ways, a
# second apart, then at once an update begun, or its connection stalled after
# the handshake, and held. Prints when it was so and when it was let go.
HOLD_UPDATE = """
import socket, sys, time, urllib.request
sys.path.insert(0, "/state/work")
from tools.autoflash import esphome_ota
host, begun, ways, held = sys.argv[1], sys.argv[2] == "begun", sys.argv[3].split(","), float(sys.argv[4])
for way in ways:
    time.sleep(0 if way == ways[0] else 1)
    urllib.request.urlopen(urllib.request.Request(f"http://{host}/cover/Motor/{way}", data=b""), timeout=10).read()
with socket.create_connection((host, esphome_ota.port_for("espressif")), 10) as conn:
    conn.settimeout(10)
    if begun:
        esphome_ota._begin(conn, bytes(65536), esphome_ota.APP, 10, None, None)
    else:
        esphome_ota._open(conn, None, None)
    print(time.monotonic(), flush=True)
    time.sleep(held)
print(time.monotonic())
"""
# How long after the last of a few quick commands the pins are read (s): past
# every wait one of them could have left behind, two of MOTOR_STOPS.
TURNS_SETTLE = 2.5
# The travel times the check sets first (seconds), through each firmware's own
# setting for them: closing twice opening's, so that the move back from where
# the open left the motor outlasts every look at its outputs - closing from 10%
# at the same speed ended within them once, the check reading its outputs
# after the motor had stopped (docs/emulator.md#a-motor).
TRAVEL_OPEN, TRAVEL_CLOSE = 60, 120
# What the check sets the first firmware of a way to once it has checked it,
# for the next to carry across (moved_setup): a travel time no test copy has.
MOVED_TRAVEL = 7.0


def moved_setup(carried: motor_setup.Setup) -> motor_setup.Setup:
    """What the first firmware of a way is set to, as a person would set
    theirs, before the device is taken to the other: MOVED_TRAVEL each way,
    the other way round from `carried`, its wall switches the next of
    SWITCH_MODES and swapped the other way, so that the next firmware having
    it can only have come from the firmware before, not from the backup."""
    modes = motor_setup.SWITCH_MODES
    return motor_setup.Setup(MOVED_TRAVEL, MOVED_TRAVEL, not carried.reversed,
                             modes[(modes.index(carried.switches) + 1) % len(modes)], not carried.swapped)


def described(setup: motor_setup.Setup) -> str:
    """A setup as a check's line says it."""
    return (f"{setup.open:g} s and {setup.close:g} s, {'' if setup.reversed else 'not '}reversed, wall switches "
            f"{motor_setup.ESPHOME_SWITCH_MODES[setup.switches].lower()}{', swapped' if setup.swapped else ''}")


def board_inputs(kind: kinds.Kind) -> dict[str, tuple[int, ...]]:
    """An Espressif device's buttons and wall switches, as its board has them."""
    from tools.espressif.emulator import board
    return board.inputs(kind)


# What espressif_inputs_problem says of a device with no button nor wall switch.
NO_INPUTS = "nothing to press"


def espressif_inputs_problem(kind: kinds.Kind, instance: int, firmware: str) -> str | None:
    """What is wrong with how `kind`, on `firmware` in Espressif emulator
    `instance`, left running by its run, follows its button and wall switches
    (Device.inputs_problem); None if nothing, NO_INPUTS for a device with
    neither. The emulator is stopped after, but where nothing is wrong and
    the device's pins are to be looked at next (pins_problem)."""
    from tools.espressif.emulator import board, fault_suite
    container, kept = fault_suite.name(instance), False
    try:
        pins = board.inputs(kind)
        if not any(pins.values()):
            return NO_INPUTS
        device = Device(f"127.0.0.1:{8080 + instance}", firmware)
        if not device.answers():
            return "the device did not answer after its run"
        problem = device.inputs_problem(board.buttons(container), pins)
        kept = problem is None and pins_look(kind) is not None
        return problem
    finally:
        if not kept:
            subprocess.run(["docker", "stop", container], capture_output=True, check=False)


# The inching the check sets in Sonoff's firmware (ms): the longest that all
# that keep it take (inching.FORMS), so that no relay goes off while the check
# looks at anything else. And what a firmware has of that, where it has no
# such time (inching.pulse_time): the next then has that too, as a move takes
# what the firmware it leaves has.
GOES_OFF = 3_599_500
INCHING_LONGEST = {"tasmota": 3_599_000}
# The time set as a device is read out, before GOES_OFF is (ms): its Sonoff
# backup has it from then on, and no conversion after may carry it.
BEFORE_READOUT = 1_800_000
# The time a Beken's relay is left with on a firmware a move then takes it from
# (ms), for the next to have: another than those set in Sonoff's, and longer too
# than the move.
MOVED_INCHING = 2_700_000
# The time each relay is then given, to be seen to go off by itself (ms); how
# much longer it may take, on a computer under load (s); and the least of it
# it must be seen on, as its coming on may be seen late (of 1).
SHORT_INCHING, OFF_LATE, SEEN_ON = 2_000, 10.0, 0.5
# How long after a firmware answers again its relays are watched (s): each puts
# its relays as it starts them before it answers.
BACK_SETTLES = 5.0
# Run inside an emulator, in the checkout argv names first: each of the params
# given of the device it names next set through the stub, as eWeLink's app sets
# them. Prints the stub's answer to each, the device's own error
# (stub_server.set_params).
SET_PARAMS = """
import json, sys
sys.path.insert(0, sys.argv[1])
from tools.ewelink.get_device_key import API, api_json, login_session
region, session = login_session("stub@autoflash-stub.test", "stub", "+44", "eu")
for params in sys.argv[3:]:
    print(api_json(API[region] + "/v2/device/thing/status", timeout=30, headers={"Authorization": "Bearer " + session["at"]},
                   body=json.dumps({"type": 1, "id": sys.argv[2], "params": json.loads(params)}).encode())["error"])
"""


def inching_params(kind: kinds.Kind, width: int) -> dict:
    """The params that have each relay of `kind`'s own go off `width` ms after
    it comes on, as its Sonoff firmware takes them, and reports them
    (docs/espressif-research.md#inching): one relay's by itself where it takes
    its switch so, and with no way to go where it can only go off. An ESP8266's
    build for one relay takes the two by themselves, and the four-channel one
    every channel's, those with no relay here off, as it starts them."""
    from tools.ewelink.stub_cloud import stub_server
    shape = inching.FORMS[kind.inching].shape
    if shape and shape.channels == 1:
        return {"pulse": "on", "pulseWidth": width}
    if shape:
        return {"pulses": [{"outlet": n, "pulse": "on", "width": width} if n + 1 in inching.relays(kind) else
                           {"outlet": n, "pulse": "off", "width": 1000} for n in range(shape.channels)]}
    way = {} if kind.inching == "off only" else {"switch": "off"}
    if kind.stock_model in stub_server.ONE_SWITCH:
        return {"pulseConfig": {"pulse": "on", "pulseWidth": width, **way}}
    return {"pulses": [{"outlet": relay - 1, "pulse": "on", "width": width, **way} for relay in inching.relays(kind)]}


# Interlock's params, as the four-channel build takes and reports them; and as
# it is before it is turned on, which a readout's backup has.
INTERLOCK_PARAMS, NO_INTERLOCK_PARAMS = {"lock": 1}, {"lock": 0}
# A Dual R3's work mode, its relays and a motor (docs/espressif-research.md).
# Turned to its relays, its firmware puts the motor's own settings back to its
# defaults, so each is given again once it is a motor's (motor_in_app).
RELAYS_PARAMS, MOTOR_PARAMS = {"workMode": 1}, {"workMode": 2}
# What eWeLink calls the motor's settings a motor copy has (public_dump.MOTOR_COPIES),
# but its travel, which the firmware times itself, told to calibrate.
MOTOR_NAMES = {"motorDriverReverse": "outputReverse", "motorSwMode": "motorSwMode", "motorKeyReverse": "motorSwReverse"}
# How long that is given (s): the motor run for 2 s, then to one end, to the
# other and back, at 8 s each way, some 35 s, and as long again and more for a
# computer under load. And how many times it is told to: told as it had just
# been turned to a motor, the firmware took it and did nothing (seen once), so
# it is given MODE_SETTLES first (s).
CALIBRATES_WITHIN, CALIBRATION_TRIES, MODE_SETTLES = 90.0, 3, 5.0


def taken_in_app(container: str, checkout: str, env: dict[str, str], deviceid: str, params: Sequence[dict],
                 out: IO[str]) -> str | None:
    """`params`, one after another, set on Sonoff's firmware as the eWeLink app
    sets them (SET_PARAMS), in the emulator `container`, with this checkout at
    `checkout` there and `env` for its stub; what is wrong where the device does
    not take them all within BACK_WITHIN: 504 until it is on eWeLink. Each
    answer is in `out`."""
    texts, started = [json.dumps(each) for each in params], time.monotonic()
    while True:
        # As the run's own user: root would leave files in the emulator's
        # folder that nobody else can delete.
        said = subprocess.run(["docker", "exec", "-u", f"{os.getuid()}:{os.getgid()}",
                               *(word for name, value in env.items() for word in ("-e", f"{name}={value}")),
                               container, "python3", "-c", SET_PARAMS, checkout, deviceid, *texts],
                              stdout=subprocess.PIPE, stderr=out, text=True, check=False).stdout.split()
        out.write(f"{time.monotonic() - started:7.1f} s  {', '.join(texts)}: {' '.join(said) or 'no answer'}\n")
        out.flush()
        if said == ["0"] * len(texts):
            return None
        if time.monotonic() - started > BACK_WITHIN:
            return f"it was not taken ({' '.join(said) or 'no answer'})"
        time.sleep(3)


def on_sonoffs(instance: int, mac: str, log: Path) -> str | None:
    """The test copy `mac` started afresh on Sonoff's firmware in Espressif
    emulator `instance`, on the cloud stub, for a run to carry on with; what is
    wrong where it does not start."""
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "w", encoding="utf-8") as out:
        if subprocess.run([str(ROOT / "tools/espressif/emulator/emu.sh"), "--stub-cloud", "--detach", "--no-api", "--fresh",
                           f"--device={mac}", f"--instance={instance}"],
                          stdout=out, stderr=subprocess.STDOUT, check=False).returncode:
            return f"its emulator did not start ({log})"
    return None


def params_in_app(instance: int, deviceid: str, log: Path, *params: dict) -> str | None:
    """`params`, one after another, each once the one before is taken, set in
    the eWeLink app on Sonoff's firmware in Espressif emulator `instance`
    (taken_in_app); what is wrong where one is not taken. Each answer is
    added to `log`."""
    from tools.espressif.emulator import fault_suite
    with open(log, "a", encoding="utf-8") as out:
        return next(filter(None, (taken_in_app(fault_suite.name(instance), "/state/work", fault_suite.STUB_ENV, deviceid,
                                               [each], out) for each in params)), None)


def motor_in_app(instance: int, dump, log: Path) -> tuple[str | None, dict]:
    """A Dual R3 in relay mode on Sonoff's firmware in Espressif emulator
    `instance` set to drive a motor in the eWeLink app, as its motor copy
    `dump` does (public_dump.MOTOR_COPIES), its travel timed by that firmware
    on the emulated motor (board.Motor), which it may find a little short: what
    is wrong where it then does not keep the copy's other settings, and those
    it keeps."""
    from tools.autoflash import sonoff_kept
    from tools.espressif.emulator import board, fault_suite
    wanted = json.loads(dump.settings)

    def kept() -> dict:
        flash = (fault_suite.EMU / f"state-{instance}" / "flash.bin").read_bytes()
        return sonoff_kept.readable(lambda: sonoff_kept.motor_in(flash)) or {}

    def until(done: Callable[[dict], bool], within: float) -> dict:
        deadline = time.monotonic() + within
        while not done(found := kept()) and time.monotonic() < deadline:
            time.sleep(1)
        return found

    def on_board(command: str) -> None:
        subprocess.run(["docker", "exec", fault_suite.name(instance), "sh", "-c", command], capture_output=True, check=True)
    problem = params_in_app(instance, dump.deviceid, log, MOTOR_PARAMS)
    if not problem and wanted.get("motorCalibrate"):
        file = board.RUN / board.Motor.FILE
        on_board(f"echo {wanted['calibrate_time'] / 1000:g} > {file}")
        try:
            time.sleep(MODE_SETTLES)
            for _ in range(CALIBRATION_TRIES):
                problem = params_in_app(instance, dump.deviceid, log, {"calibration": 1})
                if problem or (found := until(lambda has: has.get("motorCalibrate") is True, CALIBRATES_WITHIN)).get(
                        "motorCalibrate"):
                    break
            else:
                problem = f"it did not calibrate its motor: {found}"
        finally:
            on_board(f"rm -f {file}")
    problem = problem or params_in_app(instance, dump.deviceid, log, *(
        {name: int(wanted[key])} for key, name in MOTOR_NAMES.items() if key in wanted))
    if problem:
        return problem, {}
    asked = {key: value for key, value in wanted.items() if key in motor_setup.SONOFF_KEYS and key != "calibrate_time"}
    found = until(lambda has: asked.items() <= has.items(), BACK_WITHIN)
    return None if asked.items() <= found.items() else f"it keeps {found}, not {asked}", found


def power_cut(instance: int) -> None:
    """The device in Espressif emulator `instance` switched off and on again."""
    from tools.espressif.emulator import fault_suite
    subprocess.run(["docker", "exec", fault_suite.name(instance), fault_suite.DEVICE_CMD, "restart"],
                   capture_output=True, check=False)


def inching_problem(kind: kinds.Kind, instance: int, firmware: str, width: int, timed: bool, log: Path) -> str | None:
    """What is wrong with the inching `kind` has on `firmware` in Espressif
    emulator `instance`, left running (InchingDevice.problem); None if
    nothing. What it saw is in `log`."""
    from tools.espressif.emulator import board, fault_suite
    with open(log, "w", encoding="utf-8") as out:
        began = time.monotonic()

        def note(text: str) -> None:
            out.write(f"{time.monotonic() - began:7.1f} s  {text}\n")
            out.flush()
        device = InchingDevice(f"127.0.0.1:{8080 + instance}", firmware, note, board.relay_pins(kind),
                               lambda: board.output_changes(fault_suite.name(instance)))
        time.sleep(0 if timed else TASMOTA_BACKLOG)   # after a power cut, one that answers is the one started since
        if not device.answers():
            return "the device did not answer"
        return device.problem(inching.relays(kind), width, timed)


def setting_problem(kind: kinds.Kind, address: str, firmware: str, log: Path) -> str | None:
    """What is wrong where `kind`, on `firmware` at `address`, says its relays
    have not the inching last set in Sonoff's firmware, GOES_OFF; None where
    they have. Not timed: that its relays then go off is the check's to see
    (InchingDevice.problem). What it said is in `log`."""
    with open(log, "a", encoding="utf-8") as out:
        def note(text: str) -> None:
            out.write(f"{time.strftime('%T')} {text}\n")
        device = InchingDevice(address, firmware, note, {}, list, inching.has_way(kind))
        if not device.answers():
            return "the device did not answer"
        return device.problem(inching.relays(kind), min(GOES_OFF, INCHING_LONGEST.get(firmware, GOES_OFF)), timed=False)


def records_of(instance: int) -> Path:
    """The tool's records of the devices it ran on in Espressif emulator
    `instance` (fault_verdicts.records_under)."""
    from tools.espressif.emulator import fault_suite
    from tools.repo import fault_verdicts
    return fault_verdicts.records_under(fault_suite.EMU / f"state-{instance}" / "work")


# What pins_problem looks at (pins_look), and finds right, as the check's line
# says each.
PINS_LOOKS = {
    "contact": ("has its dry contact follow its relay",
                "by its button, over the network and after each power cut, and back to it after a double press or "
                "switched by itself; and not once separated, nor after a power cut then; each seen on its pins"),
    "coils": ("pulses its latching relay",
              "by its button, over the network and after each power cut, the coil driven last the one for what it was "
              "last told, neither left on nor both on together"),
}


def pins_look(kind: kinds.Kind) -> str | None:
    """What of `kind`'s relay its pins are to show (PINS_LOOKS): the dry
    contact that follows it, its coils with it where it latches; the coils
    alone of any other that does; None for neither."""
    from tools.espressif.emulator import board
    return "contact" if kind.contact_follows else "coils" if "on" in board.relay_pins(kind) else None


def pins_problem(kind: kinds.Kind, instance: int, firmware: str, log: Path) -> str | None:
    """What is wrong with how `kind`'s relay, on `firmware` in Espressif
    emulator `instance`, left running, drives its pins: its dry contact
    (ContactDevice.problem), or its coils (LatchingDevice.problem); None if
    nothing. What it saw is in `log`. The emulator is stopped after."""
    from tools.espressif.emulator import board, fault_suite
    container = fault_suite.name(instance)
    try:
        with open(log, "w", encoding="utf-8") as out:
            began = time.monotonic()

            def note(text: str) -> None:
                out.write(f"{time.monotonic() - began:7.1f} s  {text}\n")
                out.flush()
            pins = board.relay_pins(kind)
            device = (ContactDevice if kind.contact_follows else LatchingDevice)(
                f"127.0.0.1:{8080 + instance}", firmware, note, pins, lambda: board.outputs(container))
            button = board.inputs(kind)["buttons"][0]
            return device.problem(
                lambda: device.press(board.buttons(container), button),
                lambda: subprocess.run(["docker", "exec", container, fault_suite.DEVICE_CMD, "restart"],
                                       capture_output=True, check=False),
                lambda: board.buttons(container).press(button, DOUBLE_PRESS, times=2))
    finally:
        subprocess.run(["docker", "stop", container], capture_output=True, check=False)


def motor_problem(instance: int, saved: str, firmware: str, stub: tuple[str, ...], log: Path,
                  wanted: motor_setup.Setup = motor_setup.DEFAULT, then: motor_setup.Setup | None = None,
                  pins: dict[str, tuple[int, ...]] | None = None) -> str | None:
    """What is wrong with how the device kept as `saved`, on `firmware`, drives
    its motor; None if nothing. It is started again from where the run left
    it, left running (--keep) for this, and stopped after: it is set to the
    travel times and direction `wanted`; each output on alone moves the motor
    one way (the emulated meter shows that output's load, and no other) -
    output 2 opening where reversed; asked the other way while moving, the
    first is off before the second is on; and, one on, a power cut leaves
    both off; and its wall switches and button on `pins` move it and stop it
    (MotorDevice.inputs_problem); and it is turned round faster than it can
    stop, on ESPHome over the network (MotorDevice.turns_problem), on Tasmota
    by its wall switches (MotorDevice.presses_problem); and a Tasmota's
    restarted as it moves (MotorDevice.restart_problem), and an ESPHome's
    update held as it does (MotorDevice.update_problem). With `then`, the
    firmware is then set to it through its own settings, seen to keep it
    through a power cut, and the device kept as `saved` again so, for the next
    conversion to start from. What it saw is in `log`, after the run's own
    output."""
    from tools.espressif.emulator import fault_suite, public_devices
    container = fault_suite.name(instance)
    power_cut = lambda: subprocess.run(["docker", "exec", container, fault_suite.DEVICE_CMD, "restart"],  # noqa: E731
                                       capture_output=True, check=False)
    try:
        with open(log, "w", encoding="utf-8") as out:
            subprocess.run([str(public_devices.UNATTENDED), f"--instance={instance}", f"--from={saved}", *stub,
                            "--keep", "--", "--firmware", firmware], stdout=out, stderr=subprocess.STDOUT, check=False)
        with open(log, "a", encoding="utf-8") as out:
            began = time.monotonic()

            def note(text: str) -> None:
                out.write(f"{time.monotonic() - began:7.1f} s  {text}\n")
                out.flush()
            device = MotorDevice(f"127.0.0.1:{8080 + instance}", firmware, note)
            if not device.answers():
                return "the device did not answer after its run"
            problem = device.problem(power_cut, wanted)
            if not problem and pins:
                from tools.espressif.emulator import attended_engine, board
                buttons, numbers = board.buttons(container), board.relay_pins(kinds.find("sonoff-dualr3"))
                relays = (numbers["1"], numbers["2"])
                changes = lambda: board.output_changes(container)   # noqa: E731
                problem = device.inputs_problem(buttons, pins, wanted)
                if not problem and firmware == "tasmota":
                    soft = lambda on: subprocess.run(   # noqa: E731
                        ["docker", "exec", container, *(("touch",) if on else ("rm", "-f")),
                         str(board.RUN / board.SOFT_RESETS)], capture_output=True, check=True)
                    problem = device.presses_problem(buttons, pins["switches"], changes, relays, wanted) \
                        or device.restart_problem(soft, changes, relays)
                elif not problem:
                    hold = lambda *what: subprocess.run(   # noqa: E731
                        ["docker", "exec", container, "python3", "-c", HOLD_UPDATE, attended_engine.DEVICE, *what],
                        capture_output=True, text=True, check=False)
                    problem = device.turns_problem(changes, relays, wanted) \
                        or device.update_problem(hold, changes, relays, wanted)
            if problem or then is None:
                return problem
            problem = device.set_to(then, power_cut)
            if problem:
                return problem
            keep_as(instance, saved)
            return None
    finally:
        subprocess.run(["docker", "stop", container], capture_output=True, check=False)


def keep_as(instance: int, saved: str) -> None:
    """The device on emulator `instance` kept as `saved`, as
    unattended-test.sh --save keeps a device: switched off, its flash as it
    was once QEMU, told to end, is gone, and so writes to it no more."""
    from tools.espressif.emulator import fault_suite, public_devices
    device = lambda what: subprocess.run(   # noqa: E731
        ["docker", "exec", fault_suite.name(instance), fault_suite.DEVICE_CMD, what],
        capture_output=True, text=True, check=False).stdout
    device("off")
    started = time.monotonic()
    while re.search(r"^Power: +on$", device("status"), re.MULTILINE):
        if time.monotonic() - started > OFF_WITHIN:
            raise RuntimeError(f"emulator {instance}'s device was still on {OFF_WITHIN:g} s after it was switched off")
        time.sleep(0.1)
    shutil.copyfile(fault_suite.EMU / f"state-{instance}" / "flash.bin", public_devices.SAVED / saved / "flash.bin")


# A rule of the owner's own, which the tool must leave as it is: one that
# shows it ran, Var1 set at each start.
OWNER_RULE = "ON System#Boot DO Var1 1 ENDON"


def is_owners(rule: dict | None) -> bool:
    """Whether a rule set holds OWNER_RULE, on."""
    return rule is not None and rule.get("State") == "ON" \
        and tasmota_rules.normalised(str(rule.get("Rules", ""))) == tasmota_rules.normalised(OWNER_RULE)


def owner_rule_problem(instance: int, saved: str, stub: tuple[str, ...], log: Path, wanted: motor_setup.Setup,
                       pins: dict[str, tuple[int, ...]]) -> str | None:
    """What is wrong where the device kept as `saved`, on Tasmota, is given a
    rule of the owner's (OWNER_RULE) in Rule1, over the tool's if it was
    there, and the tool run again on it; None if nothing. Its wall switches
    then read as none of the tool's modes, or as hold to run without its rule,
    so it carries them across from the Sonoff backup, the rest from Tasmota:
    `wanted`. It is to set them so, a rule they need in
    another rule set, leaving Rule1 as the owner wrote it, running; the
    switches on `pins` then move the motor as `wanted`. The device is kept as
    `saved` again, for the next conversion to read its rule where the tool
    put it. What it saw is in `log`."""
    from tools.espressif.emulator import board, fault_suite, public_devices
    container = fault_suite.name(instance)
    run = [str(public_devices.UNATTENDED), f"--instance={instance}", f"--from={saved}", *stub, "--keep", "--",
           "--firmware", "tasmota"]
    try:
        with open(log, "w", encoding="utf-8") as out:
            began = time.monotonic()

            def note(text: str) -> None:
                out.write(f"{time.monotonic() - began:7.1f} s  {text}\n")
                out.flush()
            device = MotorDevice(f"127.0.0.1:{8080 + instance}", "tasmota", note)
            subprocess.run(run, stdout=out, stderr=subprocess.STDOUT, check=False)
            if not device.answers():
                return "the device did not answer after its run"
            # Asked until seen taken: asked once, it was not once, and the
            # tool's rule then read as written over the owner's.
            started = time.monotonic()
            while True:
                device.tasmota(f"Backlog Rule1 {OWNER_RULE}; Rule1 1")
                time.sleep(TASMOTA_BACKLOG)
                rules = device.settings(*tasmota_rules.RULE_SETS)
                note(f"the owner's rule given: {rules}")
                if is_owners(rules["Rule1"]):
                    break
                if time.monotonic() - started > BACK_WITHIN:
                    return "Tasmota did not take the owner's rule"
            keep_as(instance, saved)
            subprocess.run(["docker", "stop", container], capture_output=True, check=False)
            subprocess.run(run, stdout=out, stderr=subprocess.STDOUT, check=False)
            if not device.answers():
                return "the device did not answer after the run again"
            rules = device.settings(*tasmota_rules.RULE_SETS)
            note(f"after the run again: {rules}, Var1 {device.tasmota('Var1')}")
            if not is_owners(rules["Rule1"]):
                return f"the owner's rule in Rule1 is now {rules['Rule1']}"
            if device.tasmota("Var1").get("Var1") != "1":
                return "the owner's rule did not run"
            found = device.until_set(wanted)
            if found != wanted:
                return f"with the owner's rule in Rule1, the motor is set to {found}, not {wanted}"
            # Pressed with the travel the motor checks set, a move outlasting
            # the presses, then set back for the next to carry across.
            problem = device.set_travel(wanted) or device.inputs_problem(board.buttons(container), pins, wanted)
            if problem:
                return problem
            device.tasmota(f"Backlog {motor_setup.TASMOTA_OPEN} {wanted.open:g}; "
                           f"{motor_setup.TASMOTA_CLOSE} {wanted.close:g}")
            found = device.until_set(wanted)
            if found != wanted:
                return f"set back to {wanted}, the motor is set to {found}"
            keep_as(instance, saved)
            return None
    finally:
        subprocess.run(["docker", "stop", container], capture_output=True, check=False)


# How long a firmware is given to show what a press or a wall switch did (s),
# asked every LOOK_EVERY.
SHOWS_WITHIN, LOOK_EVERY = 6.0, 0.25
# How long a fan is given to have a speed's relays on (s): from a stop, some
# firmware starts it at another speed for 5 s, as Sonoff's own does.
FAN_SHOWS_WITHIN = 15.0
# How long after a press shows before the next: more than Tasmota waits for a
# second press of a double press (SetOption13 off), so each is a press of its own.
BETWEEN_PRESSES = 1.5
# How long a press is held where a quick one (emulator_buttons.PRESS) is not
# enough (s). OpenBeken reads its buttons each 25 ms tick and takes a level
# once it has held 75 ms across them (BTN_DEBOUNCE_MS); in the Beken emulator
# a press of 80 ms of the device's time switched the relay and one of 50 ms
# did not, so a 0.1 s press, a little shorter in the device's time while it
# is busy, now and then went unseen. Its long press starts at 1 s. Tasmota
# samples a button every 10 ms on a timer (ButtonProbe) and takes a level once
# it has held for its ButtonDebounce, 50 ms by default, both ways: a 0.1 s
# press reads as pressed for about 0.1 s. But it acts on that reading only
# from its loop (ButtonHandler), and with dynamic Sleep 50 a loop lasts 50 ms
# or its work, whichever is longer: once a loop's work passes about 100 ms, a
# 0.1 s press can fall between two looks. The POWCT is the only device with
# both a display (TM1621) and a CSE7761 meter, and its Tasmota in the
# emulator missed every 0.1 s press, in two runs, where the other devices'
# took it. As OpenBeken's, a press as long as a finger's; its long press
# starts at 4 s (SetOption32). A press Tasmota misses says its LoadAvg
# (tasmota_load), how long its loops take. Sonoff's firmware on a Beken device
# (the Orb Socket's 1.0.4) missed a 0.1 s press in about half the checks, and
# none of 0.3 s.
HELD = {"openbeken": 0.3, "tasmota": 0.3, "sonoff": 0.3}
# How long after a push button is let go its relay is read again, to see the
# release switched nothing (s): well past Tasmota's switch debounce
# (SwitchDebounce, 50 ms) and a loop, and ESPHome's 10 ms filter. A switch
# that toggles on each change shows the press's toggle at once and undoes it
# only after its debounce.
PUSH_SETTLES = 1.0
# How long a wall switch pressed as a push-button is held before it is let go
# (s): long enough to see that the motor waits for it to be let go.
SWITCH_HELD = 1.0
# What an RF bridge's radio chip is sent to learn a code: start, learn, stop.
# Tasmota's SonoffBridgeLearn (xdrv_06_snfbridge.ino) and ESPHome's
# RFBridgeComponent::learn (rf_bridge.cpp) both write it.
RADIO_LEARN = bytes.fromhex("aaa155")
# What Tasmota answers RfKey<n> 2: as it sends that frame, or while it still
# learns from the last, as a request sent again finds it.
TASMOTA_LEARNS = ("Start learning", "Learning active")
# What a light's chip is told as the light is switched (Kind.serial_light): a
# line of text, ended by ESC. Sonoff's own firmware, Tasmota's SnfL1SetChannels
# (xlgt_05_sonoff_l1.ino) and the L1's esphome.yaml each write it, with more
# or less beside the switch.
LIGHT_LINE = re.compile(rb'AT\+UPDATE="sequence":"\d+",[^\x1b\r\n]*"switch":"(on|off)"[^\x1b\r\n]*\x1b')
# How the check switches such a light: off first, as it may be on, so that
# each of the last three is a change whatever it was. How long after each (s):
# Tasmota gives the chip 0.2 s to take a line, and 0.9 s before its first.
LIGHT_SWITCHES, LIGHT_PAUSE = (False, True, False, True), 2.0
# Then switched again with no wait between: a firmware may leave out all but
# the last, which it must send, however soon after the line before.
LIGHT_QUICK = (False, True, False)


class Device:
    """A device on Tasmota, OpenBeken or ESPHome, through its web page at
    `address`: its relays, and how it takes the board's buttons and wall
    switches as the emulator presses them (emulator_buttons)."""

    # The page that answers once the firmware is up.
    PAGES = {"esphome": "/"}

    def __init__(self, address: str, firmware: str, note=lambda text: None) -> None:
        self.address, self.firmware, self.note = address, firmware, note

    def get(self, path: str, post: bool = False, errors: bool = False) -> str | int | None:
        """The page at `path`; None where no answer came within 10 s, or
        where it answered an HTTP error - with `errors`, the error's status
        instead (404), as an answer all the same."""
        # Tasmota answers a page but its first only to a request whose Referer
        # names it, as a browser's does.
        request = urllib.request.Request(f"http://{self.address}{path}", data=b"" if post else None,
                                         headers={"Referer": f"http://{self.address}/"})
        try:
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=10) as reply:
                return reply.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as error:
            return error.code if errors else None
        except OSError:
            return None

    def tasmota(self, command: str) -> dict:
        body = self.get("/cm?" + urllib.parse.urlencode({"cmnd": command}))
        try:
            found = json.loads(body) if body else {}
        except ValueError:
            return {}
        return found if isinstance(found, dict) else {}

    def press(self, buttons: emulator_buttons.Buttons, pin: int) -> None:
        """The button on `pin` pressed and let go, held as long as the
        firmware needs to see it (HELD)."""
        buttons.press(pin, HELD.get(self.firmware, emulator_buttons.PRESS))

    def tasmota_load(self) -> str:
        """On Tasmota, how long its loops take, said after a press it did not
        act on: its LoadAvg (Status 11, as its STATE telemetry gives it each
        TelePeriod) is a running average of 100 x a loop's work over its Sleep,
        so 200 at Sleep 50 is loops of about 100 ms, long enough to miss a
        0.1 s press (HELD). "" elsewhere, or where it does not answer."""
        if self.firmware != "tasmota":
            return ""
        state = self.tasmota("Status 11").get("StatusSTS")
        load, sleep = (state.get("LoadAvg"), state.get("Sleep")) if isinstance(state, dict) else (None, None)
        if not isinstance(load, int) or not isinstance(sleep, int) or sleep <= 0:
            return ""
        return f" (Tasmota's LoadAvg {load}: loops of about {load * sleep / 100:.0f} ms)"

    def answers(self, within: float = BACK_WITHIN) -> bool:
        started = time.monotonic()
        while time.monotonic() - started < within:
            if self.get(self.PAGES.get(self.firmware, "/cm?cmnd=Power")):
                return True
            time.sleep(3)
        return False

    def relay(self, n: int) -> bool | None:
        """Whether relay `n` (1 the first) is on, as the firmware says; None
        where it cannot be read. Tasmota and OpenBeken name a single relay
        POWER, more POWER1, POWER2..."""
        if self.firmware == "esphome":
            body = self.get("/switch/" + urllib.parse.quote("Relay" if n == 1 else f"Relay {n}"))
            try:
                value = json.loads(body)["value"] if body else None
            except (ValueError, KeyError, TypeError):
                return None
            return value if isinstance(value, bool) else None
        states = self.tasmota(f"Power{n}")
        state = states.get(f"POWER{n}", states.get("POWER") if n == 1 else None)
        return state == "ON" if state in ("ON", "OFF") else None

    def relay_becomes(self, n: int, wanted: bool | None = None) -> bool | None:
        """Relay `n` once it reads `wanted` - with None, once it reads at all,
        as a firmware busy with the last change may not answer - or as it last
        read after SHOWS_WITHIN."""
        found = None
        for _ in range(int(SHOWS_WITHIN / LOOK_EVERY)):
            found = self.relay(n)
            if found is wanted or (wanted is None and found is not None):
                break
            time.sleep(LOOK_EVERY)
        return found

    def inputs_problem(self, buttons: emulator_buttons.Buttons, pins: dict[str, tuple[int, ...]]) -> str | None:
        """What is wrong with how the device's relays follow its inputs; None
        if nothing: its first button pressed toggles the first relay, each
        press; each wall switch toggles its own relay each time it changes,
        closed and opened again (the Dual R3's S1 and S2); each switch that is
        a push button ("pushed": the Dual R2's header) toggles its own relay
        each press, once: as it is pressed, and still so PUSH_SETTLES after
        it is let go."""
        steps = [(pin, 1, "press") for pin in pins["buttons"][:1]] * 2
        steps += [(pin, n, how) for n, pin in enumerate(pins["switches"], 1) for how in ("close", "open")]
        steps += [(pin, n, "push") for n, pin in enumerate(pins.get("pushed", ()), 1) for _ in range(2)]
        for pin, relay, how in steps:
            what = {"press": "its button pressed", "close": f"wall switch {relay} closed",
                    "open": f"wall switch {relay} opened", "push": f"push button {relay} pressed"}[how]
            before = self.relay_becomes(relay)
            if before is None:
                return f"relay {relay} could not be read before {what}"
            if how in ("press", "push"):
                self.press(buttons, pin)
            else:
                {"close": buttons.hold, "open": buttons.release}[how](pin)
            after = self.relay_becomes(relay, not before)
            if after is None or after == before:
                found = "could not be read" if after is None else f"stayed {'on' if before else 'off'}"
                load = self.tasmota_load() if how in ("press", "push") and after == before else ""
                return f"relay {relay} {found} with {what} (GPIO{pin}){load}"
            if how == "push":
                time.sleep(PUSH_SETTLES)
                if self.relay(relay) != after:
                    return f"relay {relay} switched back as push button {relay} was let go (GPIO{pin})"
            time.sleep(BETWEEN_PRESSES)
        return None

    def set_fan(self, speed: int) -> int | None:
        """The fan set to `speed`, 0 off: Tasmota's FanSpeed, ESPHome's fan
        named Fan. The HTTP status of the answer, 200 where it is a page (as
        a Tasmota without the command answers too); None where none came."""
        if self.firmware == "esphome":
            answer = self.get("/fan/Fan/" + (f"turn_on?speed_level={speed}" if speed else "turn_off"),
                              post=True, errors=True)
        else:
            answer = self.get("/cm?" + urllib.parse.urlencode({"cmnd": f"FanSpeed {speed}"}), errors=True)
        return 200 if isinstance(answer, str) else answer

    def fan(self) -> int | None:
        """The fan's speed as the firmware says, 0 off; None where it cannot
        be read."""
        if self.firmware != "esphome":
            speed = self.tasmota("FanSpeed").get("FanSpeed")
            return speed if isinstance(speed, int) else None
        body = self.get("/fan/Fan")
        try:
            found = json.loads(body) if body else {}
        except ValueError:
            return None
        state, level = (found.get("state"), found.get("speed_level")) if isinstance(found, dict) else (None, None)
        if state == "OFF":
            return 0
        return level if state == "ON" and isinstance(level, int) and level > 0 else None

    def fan_problem(self, kind: kinds.Kind, lines: Callable[[], dict[int, bool] | None]) -> str | None:
        """What is wrong with how the firmware drives `kind`'s fan; None if
        nothing. Set to each of its speeds (Kind.fan_speeds: the relays on at
        each, by number, off first) in turn, then off - the request sent
        again while no answer comes, refused or timed out, until BACK_WITHIN
        has passed since the first; an HTTP error answered fails at once - it
        must say that speed and have exactly that speed's relays on -
        `lines`: whether each of the fan's relays is on, by number, as the
        emulator reads its pins, None where it cannot - within
        FAN_SHOWS_WITHIN of the answer; and relay 1, which is not the fan's, must stay as it
        was, read until it answers."""
        speeds = kind.fan_speeds
        light = self.relay_becomes(1)
        if light is None:
            return "relay 1 could not be read before the fan was set"
        for speed in (*range(1, len(speeds)), 0):
            wanted = {n: n in speeds[speed] for n in kind.fan_relays}
            started = time.monotonic()
            # Past get's 10 s timeout, so a request that timed out is sent again.
            while (answer := self.set_fan(speed)) is None:
                if time.monotonic() - started > BACK_WITHIN:
                    return f"set to speed {speed}, the request never got through"
                time.sleep(LOOK_EVERY)
            if answer != 200:
                return f"set to speed {speed}, the firmware answered HTTP {answer}"
            started = time.monotonic()
            while True:
                said, found = self.fan(), lines()
                if said == speed and found == wanted:
                    break
                if time.monotonic() - started > FAN_SHOWS_WITHIN:
                    on = "its relays could not be read" if found is None else (
                        "relays " + ", ".join(str(n) for n in kind.fan_relays if found[n]) + " on"
                        if any(found.values()) else "none of its relays on")
                    return f"set to speed {speed}, the fan said {'nothing' if said is None else f'speed {said}'}, {on}"
                time.sleep(LOOK_EVERY)
            after = self.relay_becomes(1, light)
            if after != light:
                how = "could not be read" if after is None else "changed"
                return f"relay 1 {how} as the fan was set to speed {speed}"
        return None

    def learn(self) -> str | int | None:
        """The device asked to learn a radio code: Tasmota's RfKey1 2,
        ESPHome's button named Learn. The page answered, or an HTTP error's
        status; None where no answer came."""
        if self.firmware == "esphome":
            return self.get("/button/Learn/press", post=True, errors=True)
        return self.get("/cm?" + urllib.parse.urlencode({"cmnd": "RfKey1 2"}), errors=True)

    def radio_problem(self, show: Callable[[], None], sent: Callable[[], bytes]) -> str | None:
        """What is wrong with how the firmware tells the radio chip on its
        serial line to learn a code; None if nothing. Asked to (learn) - again
        while no answer comes, until BACK_WITHIN has passed; an HTTP error, or
        a Tasmota that says it is not learning, fails at once - it must have
        sent RADIO_LEARN: `sent`, its serial output since before it was
        asked, read once `show` has had the emulator write out what it holds,
        for at most SHOWS_WITHIN."""
        started = time.monotonic()
        while (answer := self.learn()) is None:
            if time.monotonic() - started > BACK_WITHIN:
                return "asked to learn a code, the request never got through"
            time.sleep(LOOK_EVERY)
        if isinstance(answer, int):
            return f"asked to learn a code, the firmware answered HTTP {answer}"
        if self.firmware == "tasmota" and not any(said in answer for said in TASMOTA_LEARNS):
            return f"asked to learn a code, Tasmota answered {answer.strip()[:80]}"
        show()
        started = time.monotonic()
        while RADIO_LEARN not in sent():
            if time.monotonic() - started > SHOWS_WITHIN:
                return f"asked to learn a code, it sent no {RADIO_LEARN.hex(' ')} on its serial line"
            time.sleep(LOOK_EVERY)
        return None

    def switch_light(self, on: bool) -> str | int | None:
        """The device's light switched: Tasmota's Power1, ESPHome's light named
        Light. The page answered, or an HTTP error's status; None where no
        answer came."""
        word = "on" if on else "off"
        if self.firmware == "esphome":
            return self.get(f"/light/Light/turn_{word}", post=True, errors=True)
        return self.get("/cm?" + urllib.parse.urlencode({"cmnd": f"Power1 {word}"}), errors=True)


def light_problem(switch: Callable[[bool], str | int | None], show: Callable[[], None],
                  sent: Callable[[], bytes]) -> str | None:
    """What is wrong with how a firmware tells the chip on its serial line that
    drives its light (Kind.serial_light) of its switching; None if nothing.
    Switched as LIGHT_SWITCHES says by `switch` (Device.switch_light, say) -
    again while no answer comes, until BACK_WITHIN has passed; an HTTP error
    fails at once - it must have sent a LIGHT_LINE for each change, in that
    order: `sent`, its serial output since before the first, read once `show`
    has had the emulator write out what it holds, for at most SHOWS_WITHIN. A
    line sent again is one. Of LIGHT_QUICK, switched after with no wait, it
    must have sent the last, whatever it sent of the others."""
    for on, pause in [(on, LIGHT_PAUSE) for on in LIGHT_SWITCHES] + [(on, 0) for on in LIGHT_QUICK]:
        what = f"its light switched {'on' if on else 'off'}"
        started = time.monotonic()
        while (answer := switch(on)) is None:
            if time.monotonic() - started > BACK_WITHIN:
                return f"{what}, the request never got through"
            time.sleep(LOOK_EVERY)
        if isinstance(answer, int):
            return f"{what}, the firmware answered HTTP {answer}"
        time.sleep(pause)
    time.sleep(LIGHT_PAUSE)
    show()
    # Each word is one or more lines the same: on, off, on, then off at the
    # end, with or without the quick off and on before it.
    slow, quick = ([b"on" if on else b"off" for on in part] for part in (LIGHT_SWITCHES[1:], LIGHT_QUICK))
    wanted = [slow + quick[-1:], slow + quick]
    started = time.monotonic()
    while True:
        told = [word for word, _ in itertools.groupby(LIGHT_LINE.findall(sent()))]
        if any(told[-len(words):] == words for words in wanted):
            return None
        if time.monotonic() - started > SHOWS_WITHIN:
            said = b", ".join(told).decode() or "nothing"
            return ("its light switched off, on, off and on, then off, on and off at once, "
                    f"it told the chip on its serial line {said}")
        time.sleep(LOOK_EVERY)


class SonoffDevice(Device):
    """A Beken device on Sonoff's firmware, which has no page: its relay as
    the device last told its stub, kept in `reported` (cloud_stub.remember)."""

    def __init__(self, reported: Path) -> None:
        super().__init__("", "sonoff")
        self.reported = reported

    # How long it is given, once online, to tell its stub its relay's state (s):
    # it is taken to be online a second or so before it does.
    SETTLES = 10.0

    def answers(self, within: float = BACK_WITHIN) -> bool:
        time.sleep(self.SETTLES)
        return self.relay_becomes(1) is not None

    def inputs_problem(self, buttons: emulator_buttons.Buttons, pins: dict[str, tuple[int, ...]]) -> str | None:
        """As every firmware's, its button pressed once before: in the
        emulator the Orb Socket's 1.0.4 takes no notice of the first press
        after it starts, however long (devices/sonoff-ws01tpf-e/research.md)."""
        for pin in pins["buttons"][:1]:
            self.press(buttons, pin)
            time.sleep(BETWEEN_PRESSES)
        return super().inputs_problem(buttons, pins)

    def relay(self, n: int) -> bool | None:
        try:
            (device,) = json.loads(self.reported.read_text(encoding="utf-8")).values()
            state = {item["outlet"]: item["switch"] for item in device["params"]["switches"]}.get(n - 1)
        except (OSError, ValueError, KeyError, TypeError):
            return None
        return state == "on" if state in ("on", "off") else None


# How many times LatchingDevice presses a button whose press switched nothing,
# or whose double press was not taken as one, and MotorDevice wall switches
# whose presses Tasmota did not all see.
PRESSES = 3
# How long each press of a double press is held, and let go before the second
# (s): Tasmota's two within its DOUBLE_CLICK_WINDOW, 500 ms.
DOUBLE_PRESS = 0.2
# When a latching relay is switched, over, and back (s): each left ESPHome's
# relay the other way, or its coil undriven, while a pulse was half a second
# and ended by a timer of its own (3.3.0's devices/sonoff-th-elite/esphome.yaml).
QUICK = ((0.0, 0.2, 0.25), (0.0, 0.3, 0.43))


class LatchingDevice(Device):
    """A device on Tasmota or ESPHome whose relay latches, switched through
    its page, its pins read by `outputs` (board.outputs), `pins` saying which
    is which (board.relay_pins). Such a relay cannot be read, so what was
    driven last must be what the firmware says it is. ContactDevice has a
    relay of either sort, and a dry contact beside it."""

    # What the device's own page calls each, on ESPHome and on Tasmota.
    NAMES = {"relay": ("Relay", "Power1")}

    def __init__(self, address: str, firmware: str, note, pins: dict[str, int],
                 outputs: Callable[[], list[int]]) -> None:
        super().__init__(address, firmware, note)
        self.outputs = outputs
        self.contact: int | None = None
        self.relay_pin, self.coils = pins.get("1"), (pins["on"], pins["off"]) if "on" in pins else ()

    def switch(self, what: str, on: bool) -> None:
        """`what` (NAMES) switched on or off over the network."""
        self.note(f"{what} asked {'on' if on else 'off'}")
        esphome, tasmota = self.NAMES[what]
        if self.firmware == "esphome":
            self.get(f"/switch/{urllib.parse.quote(esphome)}/turn_{'on' if on else 'off'}", post=True)
        else:
            self.tasmota(f"{tasmota} {'ON' if on else 'OFF'}")

    def wrong(self, relay: bool, contact: bool) -> str | None:
        """What is not as it should be now: the relay as the firmware says it
        and, where it has a pin of its own, on it; the contact, if there is
        one, on its pin; and a latching relay's two coils never both on since
        the start, nor either now: a pulse under way is over by the next look
        (become); and the one driven last the one for `relay`."""
        history = self.outputs()
        if not history:
            return "the pins could not be read"
        if self.coils and any(all(pins >> coil & 1 for coil in self.coils) for pins in history):
            return "both of the latching relay's coils were on together"
        if any(history[-1] >> coil & 1 for coil in self.coils):
            return "a coil of the latching relay was left on"
        state = {True: "on", False: "off", None: "not read"}
        said, pin = self.relay(1), None if self.relay_pin is None else bool(history[-1] >> self.relay_pin & 1)
        found = contact if self.contact is None else bool(history[-1] >> self.contact & 1)
        self.note(f"relay {state[said]}{'' if pin is None else f' (GPIO{self.relay_pin} {state[pin]})'}"
                  f"{'' if self.contact is None else f', contact GPIO{self.contact} {state[found]}'}; "
                  f"pins {', '.join(f'{pins:#x}' for pins in history[-4:])}")
        if said is not relay or pin not in (None, relay) or found is not contact:
            shown = f"the relay {state[said]}{'' if pin is None else f' (its pin {state[pin]})'}"
            return f"{shown}, not {state[relay]}" if self.contact is None else \
                f"{shown} and the contact {state[found]}, not {state[relay]} and {state[contact]}"
        driven = [pins for pins in history if any(pins >> coil & 1 for coil in self.coils)]
        if self.coils and not (driven and driven[-1] >> self.coils[0 if relay else 1] & 1):
            return f"the coil driven last was {'the other one' if driven else 'not seen'}"
        return None

    def switch_fast(self, states: list[bool], times: tuple[float, ...]) -> None:
        """The relay switched to each of `states` in turn on ESPHome, at
        `times`, down one connection: one for each comes too late."""
        self.note(f"the relay asked {', '.join('on' if on else 'off' for on in states)} at {times} s")
        host, port = self.address.split(":")
        with socket.create_connection((host, int(port)), timeout=10) as conn:
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            began = time.monotonic()
            for at, on in zip(times, states):
                time.sleep(max(0.0, began + at - time.monotonic()))
                conn.sendall(f"POST /switch/Relay/turn_{'on' if on else 'off'} HTTP/1.1\r\nHost: {host}\r\n"
                             "Content-Length: 0\r\n\r\n".encode("ascii"))
            time.sleep(BETWEEN_PRESSES)

    def fast_problem(self) -> str | None:
        """What is wrong with where a latching relay ends, switched fast
        (QUICK): the coil driven last must be the last command's, and the
        contact as it says. Both ways round."""
        for times, on in ((times, on) for times in QUICK for on in (True, False)):
            self.switch("relay", not on)
            found = self.become("the relay switched over the network", not on, not on)
            if found:
                return found
            time.sleep(BETWEEN_PRESSES)   # its pulse done
            self.switch_fast([on, not on, on], times)
            found = self.become(f"the relay switched {'on, off and on' if on else 'off, on and off'} within "
                                f"{times[-1]} s", on, on)
            if found:
                return found
        return None

    def become(self, what: str, relay: bool, contact: bool, within: float = SHOWS_WITHIN) -> str | None:
        """What is wrong `within` seconds after `what`, and still so
        PUSH_SETTLES later: a contact to stay as it was is given as long to
        move as one to follow."""
        started = time.monotonic()
        while (found := self.wrong(relay, contact)) and time.monotonic() - started < within:
            time.sleep(LOOK_EVERY)
        if not found:
            time.sleep(PUSH_SETTLES)
            found = self.wrong(relay, contact)
        return found and f"{what}: {found}"

    def cut(self, power_cut: Callable[[], object], what: str, relay: bool, contact: bool) -> str | None:
        """What is wrong after a power cut, `what` the message's name for it."""
        # What was just switched is saved within a second (SaveData 1).
        time.sleep(BETWEEN_PRESSES)
        self.note("a power cut")
        power_cut()
        time.sleep(TASMOTA_BACKLOG)
        if not self.answers():
            return f"{what}: the device did not answer"
        return self.become(what, relay, contact, BACK_WITHIN)

    def pressed(self, press: Callable[[], None], on: bool) -> None:
        """The button pressed, to switch the relay `on`: again where Tasmota
        missed it (HELD), as inputs_problem judges its button, and this what
        its pins do once the relay has switched."""
        for _ in range(PRESSES):
            self.note("its button pressed")
            press()
            if self.relay_becomes(1, on) is on:
                return
            self.note(f"the relay did not switch{self.tasmota_load()}")

    def switched_problem(self, press: Callable[[], None]) -> str | None:
        """What is wrong as the run left the relay, or once it is switched
        over and back by the button, then over the network."""
        on = self.relay_becomes(1)
        if on is None:
            return "the relay could not be read"
        found = self.become("after the run", on, on)
        for wanted in (not on, on):
            if found:
                return found
            self.pressed(press, wanted)
            found = self.become("its button pressed", wanted, wanted)
            time.sleep(BETWEEN_PRESSES)
        for wanted in (not on, on):
            if found:
                return found
            self.switch("relay", wanted)
            found = self.become("the relay switched over the network", wanted, wanted)
        return found

    def problem(self, press: Callable[[], None], power_cut: Callable[[], object],
                press_twice: Callable[[], object]) -> str | None:
        """What is wrong with how the relay's coils are pulsed (wrong); None if
        nothing: switched (switched_problem), after a power cut with it on and
        with it off, and last, on ESPHome, switched fast. No button is
        pressed twice here: a double press is ContactDevice's."""
        found = self.switched_problem(press)
        for on in (True, False):
            if found:
                return found
            self.switch("relay", on)
            found = self.become("the relay switched over the network", on, on) \
                or self.cut(power_cut, "after a power cut", on, on)
        # Tasmota's own pulse is Tasmota's to prove.
        if not found and self.firmware == "esphome":
            found = self.fast_problem()
        return found


class ContactDevice(LatchingDevice):
    """A device on Tasmota or ESPHome whose relay 2 is a dry contact that
    follows relay 1 (kinds.Kind.contact_follows), which latches or has a pin
    of its own."""

    # What has the contact follow is a rule on Tasmota, found by its text.
    NAMES = {**LatchingDevice.NAMES, "contact": ("Dry contact", "Power2"),
             "following": ("Dry contact follows relay", "")}

    def __init__(self, address: str, firmware: str, note, pins: dict[str, int],
                 outputs: Callable[[], list[int]]) -> None:
        super().__init__(address, firmware, note, pins, outputs)
        self.contact = next(pin for number, pin in pins.items() if number not in ("1", "on", "off"))

    def switch(self, what: str, on: bool) -> None:
        if self.firmware == "esphome" or self.NAMES[what][1]:
            super().switch(what, on)
            return
        self.note(f"{what} asked {'on' if on else 'off'}")
        rules = {name: self.tasmota(name).get(name) for name in tasmota_rules.RULE_SETS}
        for name in tasmota_rules.owned(dry_contact.RULE_FEATURE, rules):
            self.tasmota(f"{name} {int(on)}")

    def double_presses(self) -> set[str]:
        """The lines of Tasmota's log, as its console page holds it, that say
        it took two presses for one double press: each with its time."""
        log = self.get("/cs?c2=0")
        return set(re.findall(r"[\d:.]+ BTN: Button1 multi-press 2\b", log)) if isinstance(log, str) else set()

    def pressed_twice(self, press_twice: Callable[[], object]) -> str | None:
        """The button pressed twice, on Tasmota again until it says it was a
        double press; what is wrong where it never did. ESPHome has none:
        there each press switches the relay."""
        for _ in range(PRESSES):
            before = self.double_presses() if self.firmware == "tasmota" else set()
            self.note("its button pressed twice")
            press_twice()
            time.sleep(BETWEEN_PRESSES)
            if self.firmware != "tasmota" or self.double_presses() - before:
                return None
            self.note(f"not taken as a double press{self.tasmota_load()}")
        return f"its button pressed twice was never a double press{self.tasmota_load()}"

    def problem(self, press: Callable[[], None], power_cut: Callable[[], object],
                press_twice: Callable[[], object]) -> str | None:
        """What is wrong with how the contact follows the relay; None if
        nothing. Following: by the button, over the network, and after a
        power cut with the relay on and with it off, the two left apart first
        where the firmware lets them be (Tasmota), so that only following
        puts it right; and the contact back as the relay is after a double
        press, which on Tasmota toggles it, and switched by itself. Then
        separated: the relay leaves it, and it the relay, a power cut keeps
        them separated and the contact starts as the firmware has it; then
        following again; and last, on ESPHome, a latching relay switched fast."""
        if self.firmware == "tasmota":
            self.tasmota("WebLog 3")   # its button's lines, on its console page (double_presses)
        found = self.switched_problem(press)
        for on in (True, False):
            if found:
                return found
            self.switch("relay", on)
            found = self.become("the relay switched over the network", on, on)
            for asked in (not on, on):
                self.switch("contact", asked)
                found = found or self.become("the contact switched by itself", on, on)
            found = found or self.pressed_twice(press_twice)
            if found:
                return found
            # As it was, unless one press of the two was missed, and the other
            # switched it over: the contact must be as it is either way.
            on = bool(self.relay_becomes(1))
            found = self.become("its button pressed twice", on, on)
            self.switch("following", False)
            self.switch("contact", not on)
            self.switch("following", True)
            found = found or self.cut(power_cut, "after a power cut", on, on)
        if not found:
            # Off, whichever way a double press missed left it.
            self.switch("relay", False)
            found = self.become("the relay switched over the network", False, False)
        if found:
            return found
        self.switch("following", False)
        self.switch("relay", True)
        found = self.become("separated, the relay switched", True, False)
        if found:
            return found
        self.switch("contact", True)
        self.switch("relay", False)
        found = self.become("separated, the relay switched off", False, True) \
            or self.cut(power_cut, "separated, after a power cut", False, self.firmware == "tasmota")
        if found:
            return found
        self.switch("contact", False)
        self.pressed(press, True)
        found = self.become("separated, after a power cut its button pressed", True, False)
        if found:
            return found
        self.switch("following", True)
        for on in (False, True):
            self.switch("relay", on)
            found = found or self.become("following again, the relay switched", on, on)
        # Tasmota's own pulse is Tasmota's to prove.
        if not found and self.coils and self.firmware == "esphome":
            found = self.fast_problem()
        return found


# A relay whose coil two pins drive, one to pull it in and one to hold it, in
# the steps of Sonoff's outlet driver, 30 ms each: the pull-in pin, the hold pin
# too, then the hold pin alone (devices/sonoff-basic-1gs/research.md). What its
# pins may show, in seconds of the device's time: how long the pull-in pin is on
# (Sonoff's 56 to 70 ms); how short a step is taken to be, so that one looks this
# far apart do not show was not there; how far apart looks may be, before what a
# pin did between them is not known; and how soon after a start the first is.
PULL_IN_LEAST, PULL_IN_MOST = 0.040, 0.120
STEP_LEAST, LOOKS_APART, FIRST_LOOK = 0.015, 0.030, 0.200
# How many times PullInDevice does a thing over whose pins were not seen well.
PULL_IN_TRIES = 6


class NotSeen(Exception):
    """The looks at the pins are too far apart to say what they did."""


def pull_in_problem(looks: list[tuple[float, int]], pull_in: int, hold: int, times: tuple[int, int], on: bool,
                    started: bool = False) -> str | None:
    """What is wrong with how the pins `pull_in` and `hold` drove a relay over
    `looks` (device seconds, pins high), one start's; None if nothing: pulled
    in from the least to the most of `times`, each time whole (above), the
    pull-in pin on at no other time, the hold pin alone on while the relay is,
    and the relay `on` or off at the end. `started`: the looks are from the
    device's start, when neither pin may be on. Raises NotSeen where nothing
    seen is wrong and what was not seen may be."""
    if not looks:
        raise NotSeen("the pins could not be read")
    if started and looks[0][0] > FIRST_LOOK:
        raise NotSeen(f"first looked at {looks[0][0]:.2f} s after the start")
    unseen: list[str] = []

    def hidden(steps: int, gap: float, wrong: str) -> str | None:
        """`wrong`, where looks `gap` apart would have shown the `steps` skipped."""
        if gap < steps * STEP_LEAST:
            return wrong
        unseen.append(f"{wrong}, by looks {gap * 1000:.0f} ms apart")
        return None

    def lasted(first: int, last: int, over: bool) -> str | None:
        """What is wrong with how long the pull-in pin was on, seen so from look
        `first` to `last`; `over`, off by the next."""
        least = looks[last][0] - looks[first][0]
        if least > PULL_IN_MOST:
            return (f"the pull-in pin (P{pull_in}) was " + (f"on for {least * 1000:.0f} ms" if over else "left on"))
        if not over:
            unseen.append("the looks ended as it was pulled in")
            return None
        most = looks[last + 1][0] - looks[first - 1][0]
        if most < PULL_IN_LEAST:
            return f"the pull-in pin (P{pull_in}) was on for {most * 1000:.0f} ms at most"
        if least < PULL_IN_LEAST or most > PULL_IN_MOST:
            unseen.append(f"the pull-in pin was on for {least * 1000:.0f} to {most * 1000:.0f} ms")
        return None

    def problem() -> str | None:
        states = [(bool(pins >> pull_in & 1), bool(pins >> hold & 1)) for _, pins in looks]
        pulling, holding, both, off = (True, False), (False, True), (True, True), (False, False)
        if states[0][0] or (started and states[0] != off):
            return "a pin was on before the relay was switched"
        pulls, since = 0, 0
        for at in range(1, len(looks)):
            before, now, gap = states[at - 1], states[at], looks[at][0] - looks[at - 1][0]
            if gap > LOOKS_APART:
                unseen.append(f"two looks were {gap * 1000:.0f} ms apart")
            if now == before:
                continue
            wrong = None
            if now == pulling:
                pulls, since = pulls + 1, at
                if before == both:
                    wrong = "the hold pin went off with the pull-in pin still on"
            elif now == both:
                if before == off:
                    pulls, since = pulls + 1, at
                    wrong = hidden(1, gap, "the hold pin came on with the pull-in pin")
                elif before == holding:
                    pulls, since = pulls + 1, at
                    wrong = hidden(2, gap, "the pull-in pin came on with the relay held already")
            elif before[0]:
                wrong = lasted(since, at - 1, over=True)
                if before == pulling and not wrong:
                    wrong = hidden(1, gap, "the hold pin did not come on while the pull-in pin was on")
            elif now == holding:
                pulls += 1
                wrong = hidden(2, gap, "the hold pin came on with no pull-in")
            if wrong:
                return f"{wrong} (P{pull_in} pulls in, P{hold} holds), {looks[at][0]:.3f} s after the device started"
        if states[-1][0]:
            return lasted(since, len(looks) - 1, over=False)
        if states[-1][1] is not on:
            return f"the relay was left {'on' if states[-1][1] else 'off'}, not {'on' if on else 'off'}"
        if not times[0] <= pulls <= times[1]:
            return f"the relay was pulled in {pulls} times, not {' to '.join(map(str, sorted(set(times))))}"
        return None

    found = problem()
    if found is None and unseen:
        raise NotSeen(unseen[0])
    return found


class PullInDevice(Device):
    """A device whose relay two pins drive, on any of its firmwares: each time
    it is switched, by all that switches it, its pins held to Sonoff's steps
    (pull_in_problem). `pins`: the pull-in pin and the hold pin. `trace`: the
    looks at them (pin_trace.Trace). `ask`: switches the relay over the network
    to each state it is given in turn, as fast as the firmware answers. `relay`:
    whether the firmware says it is on (Device.relay)."""

    def __init__(self, address: str, firmware: str, note, pins: tuple[int, int], trace,
                 ask: Callable[..., object] | None = None, relay: Callable[[int], bool | None] | None = None) -> None:
        super().__init__(address, firmware, note)
        self.pins, self.trace, self.ask, self.relay = pins, trace, ask or self.switch, relay or self.relay

    def switch(self, *states: bool) -> None:
        for on in states:
            if self.firmware == "esphome":
                esphome.set_switch(self.address, "Relay", on)
            else:
                self.tasmota(f"Power1 {'ON' if on else 'OFF'}")

    def level(self) -> bool | None:
        """Whether the relay is held now; None as it is pulled in, or unread."""
        look = self.trace.looks[-1] if self.trace.looks else None
        pull_in, hold = self.pins
        return None if look is None or look[1] >> pull_in & 1 else bool(look[1] >> hold & 1)

    def says(self, on: bool | None) -> bool:
        """Whether the firmware says the relay is `on` or off, as its pins do."""
        return on is not None and self.relay(1) is on

    def settles(self, on: bool, within: float = SHOWS_WITHIN) -> bool:
        """Whether the relay is held `on`, or let go, in time, and still so
        PUSH_SETTLES after."""
        started = time.monotonic()
        while self.level() is not on:
            if time.monotonic() - started > within:
                return False
            time.sleep(LOOK_EVERY)
        time.sleep(PUSH_SETTLES)
        return self.level() is on

    def described(self, looks: list[tuple[float, int]]) -> str:
        """Each change of the two pins, for the log."""
        shown = [(at, tuple(pin for pin in self.pins if high >> pin & 1)) for at, high in looks]
        changes = [each for before, each in zip([(0.0, None), *shown], shown) if each[1] != before[1]]
        gaps = sorted(after - at for (at, _), (after, _) in zip(looks, looks[1:]))
        return (", ".join(f"{at:.3f} {' '.join(f'P{pin}' for pin in pins) or 'none'}" for at, pins in changes) +
                (f"; {len(looks)} looks, half within {gaps[len(gaps) // 2] * 1000:.1f} ms of the last, the longest "
                 f"{gaps[-1] * 1000:.1f}" if gaps else ""))

    def done(self, what: str, act: Callable[[], object], was: bool, on: bool, times: tuple[int, int],
             within: float = SHOWS_WITHIN, started: bool = False) -> str | None:
        """What is wrong with what the pins do as `act` is done with the relay
        `was` on or off: to end `on` or off, pulled in from the least to the
        most of `times`; after the device's last start, where `act` has it
        `started` again. Done over, PULL_IN_TRIES times at most, where the looks
        do not say, or where the relay ends otherwise and the firmware says so
        too, as a request may be lost."""
        why = ""
        for _ in range(PULL_IN_TRIES):
            if self.level() is not was and not any((self.ask(was), self.settles(was))[1] for _ in range(PRESSES)):
                return f"{what}: before it, the relay did not go {'on' if was else 'off'}"
            mark = self.trace.mark()
            act()
            self.settles(on, within)
            starts = self.trace.since(mark)
            for looks in starts:
                self.note(f"{what}: {self.described(looks)}")
            if started and len(starts) < 2:
                why = "the device was not seen to start again"
                continue
            looks = starts[-1] if starts else []
            try:
                found = pull_in_problem(looks, *self.pins, times, on, started)
                if found and not started and self.level() is not on and self.says(self.level()) \
                        and not pull_in_problem(looks, *self.pins, (0, times[1]), not on):
                    # Its steps right: a request lost, or its button unheard.
                    raise NotSeen(f"it was left {'off' if on else 'on'}, as the firmware says")
            except NotSeen as exc:
                why = str(exc)
                self.note(f"{what}: done over: {why}")
                continue
            return found and f"{what}: {found}"
        return f"{what}: not seen in {PULL_IN_TRIES} tries: {why}"

    def problem(self, press: Callable[[], None], power_cut: Callable[[], object]) -> str | None:
        """What is wrong with how the pins drive the relay; None if nothing:
        switched over the network and by its button, told on while on, switched
        on and off as fast as the firmware answers, and after a power cut with
        it on, the last, which leaves it on."""
        once, none = (1, 1), (0, 0)
        return (self.done("switched on over the network", lambda: self.ask(True), False, True, once)
                or self.done("told on while on", lambda: self.ask(True), True, True, none)
                or self.done("switched off over the network", lambda: self.ask(False), True, False, none)
                or self.done("switched on by its button", press, False, True, once)
                or self.done("switched off by its button", press, True, False, none)
                or self.done("switched on, off and on at once", lambda: self.ask(True, False, True), False, True, (1, 2))
                or self.done("switched off, on and off at once", lambda: self.ask(False, True, False), True, False, (0, 1))
                or self.done("after a power cut", lambda: (time.sleep(LONG_STOP), power_cut()), True, True, once,
                             BACK_WITHIN, started=True))


class InchingDevice(Device):
    """A device on Tasmota, OpenBeken or ESPHome whose relays go off by
    themselves a time after they come on (tools/autoflash/inching.py): the time
    each is set to, and when `changes` says its pin was driven, `pins` saying
    which is which (board.output_changes and relay_pins, or on bekensim the
    Beken fault suite's PinLooks.seen and its suite's relay_pins). `way`: whether
    its ESPHome has each one's way beside its time (inching.has_way)."""

    def __init__(self, address: str, firmware: str, note, pins: dict[str, int],
                 changes: Callable[[], list[tuple[float, int]]], way: bool = True) -> None:
        super().__init__(address, firmware, note)
        self.pins, self.changes, self.way = pins, changes, way

    def has(self, relay: int) -> inching.Inching | None:
        """What the firmware says `relay` is set to; None where it does not."""
        if self.firmware == "esphome":
            return inching.esphome_inching(self.address, relay, self.way)
        if self.firmware == "openbeken":
            return inching.openbeken_running(SimpleNamespace(state=SimpleNamespace(input=lambda _: self.address)), relay)
        return inching.tasmota_running(SimpleNamespace(device=SimpleNamespace(command=self.tasmota)), relay)

    def carried(self, relay: int, width: int) -> inching.Inching | None:
        """What `relay` has once it is a time of `width` ms, or as it last was:
        a firmware busy with its start may not answer."""
        found = []
        self.seen(lambda: found.append(self.has(relay)) or found[-1] == inching.Inching(width))
        return found[-1]

    def give(self, relay: int, width: int) -> None:
        """`relay` given a time of `width` ms, none at 0: an OpenBeken as its
        startup command, which it runs only as it starts, so it is restarted."""
        if self.firmware == "esphome":
            esphome.set_number(self.address, inching.esphome_names(relay)[0], width / 1000)
        elif self.firmware == "openbeken":
            text = inching.openbeken_text(inching.Inching(width) if width else None)
            with contextlib.suppress(openbeken.CommandError, *openbeken.NO_ANSWER):   # read back all the same (takes)
                openbeken.command(self.address, f'StartupCommand "{text}"')
            restart.restart_openbeken(self.address)
        else:
            self.tasmota(f"PulseTime{relay} {inching.pulse_time(width)}")

    def switch(self, relay: int, on: bool) -> None:
        if self.firmware == "esphome":
            esphome.set_switch(self.address, inching.esphome_relay(relay), on)
        else:
            self.tasmota(f"Power{relay} {'ON' if on else 'OFF'}")

    def driven(self, relay: int, on: bool, since: float) -> float | None:
        """When `relay`'s pin, or a latching one's coil, first drove it `on`
        or off after `since`; None where it has not."""
        latching = "on" in self.pins
        pin = self.pins[("on" if on else "off") if latching else str(relay)]
        return next((at for at, pins in self.changes() if at > since and bool(pins >> pin & 1) is (on or latching)),
                    None)

    @staticmethod
    def seen(look: Callable[[], object], within: float = SHOWS_WITHIN):
        """What `look` finds, asked until it finds something or `within` ends."""
        started = time.monotonic()
        while not (found := look()) and time.monotonic() - started < within:
            time.sleep(LOOK_EVERY)
        return found

    def told(self, tell: Callable[[], object], look: Callable[[], object]):
        """What `look` finds once the firmware is told, again where a request
        may have been lost."""
        for _ in range(PRESSES):
            tell()
            if found := self.seen(look):
                return found
        return None

    def takes(self, relay: int, width: int) -> str | None:
        """What is wrong where `relay` does not take a time of `width` ms."""
        if self.told(lambda: self.give(relay, width), lambda: self.has(relay) == inching.Inching(width)):
            return None
        return f"relay {relay} did not take {width / 1000:g} s"

    def goes_off_problem(self, relay: int, left: int = 0) -> str | None:
        """What is wrong with how `relay` goes off by itself, given
        SHORT_INCHING and switched on; None if nothing. It is left with a time
        of `left` ms, or none set."""
        if not self.told(lambda: self.switch(relay, False), lambda: self.relay(relay) is False):
            return f"relay {relay} could not be switched off"
        problem = self.takes(relay, SHORT_INCHING)
        if problem:
            return problem
        changes = self.changes()
        if not changes:
            return "the pins could not be read"
        came_on = self.told(lambda: self.switch(relay, True), lambda: self.driven(relay, True, changes[-1][0]))
        if not came_on:
            return f"relay {relay} did not come on"
        time_set = SHORT_INCHING / 1000
        went_off = self.seen(lambda: self.driven(relay, False, came_on), time_set + OFF_LATE)
        self.note(f"relay {relay}, set to {time_set:g} s, " + (
            f"was on for {went_off - came_on:.2f} s" if went_off else "did not go off"))
        if not went_off:
            return f"relay {relay}, set to go off after {time_set:g} s, was still on {OFF_LATE:g} s after that"
        if went_off - came_on < time_set * SEEN_ON:
            return f"relay {relay}, set to go off after {time_set:g} s, did after {went_off - came_on:.2f} s"
        return self.takes(relay, left)

    def problem(self, relays: list[int], width: int, timed: bool, left: int = 0) -> str | None:
        """What is wrong with the inching of `relays`, each to go off `width`
        ms after it comes on; None if nothing. With `timed`, each is then
        seen to go off by itself, and left with a time of `left` ms, or none."""
        for relay in relays:
            found = self.carried(relay, width)
            self.note(f"relay {relay} has {found}")
            if found != inching.Inching(width):
                return f"relay {relay} is to go off after {width / 1000:g} s, and " + (
                    "the firmware did not say what it has" if found is None else "has no time set" if not found.width
                    else f"goes {'on' if found.on else 'off'} after {found.width / 1000:g} s")
        return next(filter(None, (self.goes_off_problem(relay, left) for relay in relays)), None) if timed else None


class InterlockDevice(InchingDevice):
    """One of whose relays only one may be on at a time
    (tools/autoflash/interlock.py), seen as `changes` looks at their pins: two
    on for less than the time between two looks may go unseen."""

    def interlocked(self, relays: list[int]) -> bool:
        """Whether the firmware says it has interlock for `relays`."""
        if self.firmware == "esphome":
            return esphome.entity(self.address, "switch", interlock.ESPHOME_INTERLOCK) is True
        return motor_setup.interlocked(self.tasmota("Interlock"), relays)

    def on(self, since: float) -> list[list[int]]:
        """The relays on at each look after `since`, each as it changed."""
        looks = [[int(n) for n, pin in self.pins.items() if pins >> pin & 1] for at, pins in self.changes() if at > since]
        return [relays for relays, _ in itertools.groupby(looks)]

    def alone_problem(self, relay: int) -> str | None:
        """What is wrong where `relay`, switched on, is not then on alone, and
        still so BETWEEN_PRESSES later."""
        since = time.monotonic()
        self.told(lambda: self.switch(relay, True), lambda: self.on(since)[-1:] == [[relay]])
        time.sleep(BETWEEN_PRESSES)
        seen = self.on(since)
        self.note(f"relay {relay} switched on, the relays on: {seen}")
        return None if seen[-1:] == [[relay]] else f"relay {relay} switched on, the relays on were then {seen[-1:]}"

    def together_problem(self) -> str | None:
        """What is wrong where any look found two relays on."""
        both = next((relays for relays in self.on(0) if len(relays) > 1), None)
        return both and f"relays {' and '.join(map(str, both))} were on together"

    def cut_problem(self, relay: int, power_cut: Callable[[], object]) -> str | None:
        """What is wrong where a relay is on after a power cut with `relay` on:
        long enough before it for a firmware to have saved that. `power_cut`
        says False where the device never went off."""
        time.sleep(SAVED_WITHIN)
        self.note(f"a power cut, relay {relay} on")
        if power_cut() is False:
            return "the device could not be switched off for a power cut"
        back = time.monotonic()
        if not self.answers():
            return "the device did not answer after a power cut"
        time.sleep(BACK_SETTLES)
        seen = self.on(back)
        self.note(f"after the power cut, the relays on: {seen}")
        return None if seen == [[]] else f"after a power cut the relays on were {seen or 'not read'}"

    def interlock_problem(self, relays: list[int], power_cut: Callable[[], object]) -> str | None:
        """What is wrong with the interlock of `relays`; None if nothing: the
        firmware has it; each switched on in turn is then on alone; the second,
        given a time, goes off by itself all the same (goes_off_problem); and a
        power cut leaves every one off, the firmware still with interlock: with
        the last on, as of several that would come on ESPHome has that one do so
        (interlock.yaml)."""
        for step in (lambda: None if self.seen(lambda: self.interlocked(relays)) else "it has no interlock",
                     *(lambda relay=relay: self.alone_problem(relay) for relay in relays),
                     lambda: self.goes_off_problem(relays[1]), lambda: self.alone_problem(relays[-1]),
                     lambda: self.cut_problem(relays[-1], power_cut),
                     lambda: None if self.seen(lambda: self.interlocked(relays)) else "after a power cut it has none"):
            wrong = step()
            if found := self.together_problem() or wrong:
                return found
        return None


def turned_wrong(changes: list[tuple[float, int]], relays: tuple[int, int], last: int | None) -> str | None:
    """What is wrong with how a motor's two outputs, on the pins `relays`, were
    switched: `changes` are the pins driven high as they changed, each with
    when (board.output_changes). One on at all; never both; one on only once
    the other has been off MOTOR_STOPS; and at the end the one on `last` on
    alone, or, for None, neither. None if nothing."""
    if not any(pins >> pin & 1 for _, pins in changes for pin in relays):
        return "neither output came on"
    ran, off_at = None, 0.0   # the output on last, and when it went off
    now: list[int] = []
    for at, pins in changes:
        before, now = now, [pin for pin in relays if pins >> pin & 1]
        if len(now) > 1:
            return "both outputs were on together"
        if before and now != before:
            ran, off_at = before[0], at
        if now and now != before and ran not in (None, now[0]) and at - off_at < MOTOR_STOPS - SEEN_LATE:
            return f"GPIO{now[0]} came on {at - off_at:.2f} s after GPIO{ran} went off"
    if now != ([] if last is None else [last]):
        return f"{f'GPIO{now[0]} was' if now else 'neither output was'} on at the end, not " \
               f"{'neither' if last is None else f'GPIO{last}'}"
    return None


def of_outputs(changes: list[tuple[float, int]], relays: tuple[int, int]) -> list[tuple[float, int]]:
    """The changes among `changes` of the pins `relays`, no other pin in them:
    a status LED blinks."""
    kept: list[tuple[float, int]] = []
    for at, pins in changes:
        pins &= sum(1 << pin for pin in relays)
        if not kept or pins != kept[-1][1]:
            kept.append((at, pins))
    return kept


def ran_for(changes: list[tuple[float, int]], pin: int) -> float:
    """How long `pin` was on in `changes` (s), off at the end."""
    return sum(after - at for (at, pins), (after, _) in zip(changes, changes[1:]) if pins >> pin & 1)


class MotorDevice(Device):
    """A device on Tasmota or ESPHome that drives a motor, through its web page
    as the emulator's browser port gives it: each moved, which way its
    firmware says the motor is moving, and which outputs are on meanwhile."""

    PAGES = {"esphome": "/cover/Motor"}

    def set_travel(self, wanted: motor_setup.Setup) -> str | None:
        """The travel times set to TRAVEL_OPEN and TRAVEL_CLOSE, and seen set,
        the rest of `wanted` as it was, asked again while they are not: what
        is wrong where they never are. Taken as set unseen, an 8 s motor once
        opened fully before the first look Tasmota answered, and was still."""
        travel = dataclasses.replace(wanted, open=float(TRAVEL_OPEN), close=float(TRAVEL_CLOSE))
        started = time.monotonic()
        while True:
            if self.firmware == "tasmota":
                self.tasmota(f"Backlog {motor_setup.TASMOTA_OPEN} {TRAVEL_OPEN}; "
                             f"{motor_setup.TASMOTA_CLOSE} {TRAVEL_CLOSE}")
            else:
                for name, seconds in ((motor_setup.ESPHOME_OPEN, TRAVEL_OPEN),
                                      (motor_setup.ESPHOME_CLOSE, TRAVEL_CLOSE)):
                    self.get(f"/number/{urllib.parse.quote(name)}/set?value={seconds}", post=True)
            found = self.until_set(travel, within=15.0)
            if found == travel:
                return None
            if time.monotonic() - started > BACK_WITHIN:
                return f"set to {travel}, the motor is set to {found}"

    def move(self, way: str) -> None:
        """"open", "close" or "stop": Tasmota's relays switched as a person
        would - Power1 opens, Power2 closes - and its shutter stopped;
        ESPHome's cover asked."""
        if self.firmware == "tasmota":
            self.tasmota({"open": "Power1 ON", "close": "Power2 ON", "stop": "ShutterStop1"}[way])
        else:
            self.get(f"/cover/Motor/{way}", post=True)

    def moving(self) -> str | None:
        """Which way the firmware says the motor is moving, "open" or "close";
        None while it says it is still, UNANSWERED where it says nothing:
        Tasmota's shutter by its direction, ESPHome's cover by its current
        operation."""
        if self.firmware == "tasmota":
            shutter = self.tasmota("Status 10").get("StatusSNS", {}).get("Shutter1")
            self.note(f"Tasmota's shutter: {shutter}")
            if not isinstance(shutter, dict) or "Direction" not in shutter:
                return UNANSWERED
            return {1: "open", -1: "close"}.get(shutter["Direction"])
        try:
            cover = json.loads(self.get("/cover/Motor") or "{}")
        except ValueError:
            cover = {}
        self.note(f"ESPHome's cover: {cover}")
        if not isinstance(cover, dict) or "current_operation" not in cover:
            return UNANSWERED
        return {"OPENING": "open", "CLOSING": "close"}.get(cover["current_operation"])

    def outputs(self) -> tuple[bool, bool] | None:
        """Whether each output is on: on ESPHome, whose relays are the cover's
        own, as the emulated meter reads each channel's load, once it has had
        time to show it; on Tasmota, as it says it drives its relays - under
        Tasmota the emulated CSE7761 reads both channels' load while either
        relay is on (docs/emulator.md), so its meter cannot tell them apart.
        None where nothing can be read."""
        if self.firmware == "tasmota":
            states = self.tasmota("Power0")
            if "POWER1" not in states or "POWER2" not in states:
                return None
            found = (states["POWER1"] == "ON", states["POWER2"] == "ON")
        else:
            time.sleep(METER_SHOWS)
            readings = []
            for name in ("Power 1", "Power 2"):
                body = self.get("/sensor/" + urllib.parse.quote(name))
                try:
                    readings.append(float(json.loads(body)["value"]) >= 1.0)
                except (TypeError, ValueError, KeyError):
                    return None
            found = (readings[0], readings[1])
        self.note(f"outputs: {'on' if found[0] else 'off'}, {'on' if found[1] else 'off'}")
        return found

    def settled(self) -> tuple[bool, bool] | None:
        """The outputs once they have had time to settle: on Tasmota read a
        few times over, a second apart, both on at any one taken as both on."""
        if self.firmware != "tasmota":
            return self.outputs()
        seen = None
        for _ in range(TASMOTA_LOOKS):
            time.sleep(1)
            seen = self.outputs()
            if seen is None or all(seen):
                return seen
        return seen

    def driving(self, way: str) -> tuple[bool, bool] | str:
        """The outputs on while the firmware moves the motor `way`, just asked
        of it: a look counted only if the firmware says it moves that way after
        it too (one after the motor stopped finds both off), every look the
        same, and both on at any one taken as both on; Tasmota looked at
        TASMOTA_LOOKS times, a second apart, ESPHome's meter once. A look the
        firmware does not answer is not counted, and STARTS_WITHIN counts from
        its last answer: once it had answered, the emulated Tasmota was seen
        answering almost nothing for minutes. What is wrong instead: it never
        moved that way, or never answered within BACK_WITHIN."""
        asked = started = time.monotonic()
        while (now := self.moving()) != way:
            if time.monotonic() - asked > BACK_WITHIN:
                return f"the motor did not start to {way}" if now != UNANSWERED else "the firmware stopped answering"
            if now == UNANSWERED:
                started = time.monotonic()
            elif time.monotonic() - started > STARTS_WITHIN:
                return f"the motor did not start to {way}"
            # Both on before it starts counts too.
            if self.firmware == "tasmota" and self.outputs() == (True, True):
                return True, True
            time.sleep(0.5)
        counted: set[tuple[bool, bool]] = set()
        looks = 0
        while looks < (TASMOTA_LOOKS if self.firmware == "tasmota" else 1) \
                and time.monotonic() - asked < BACK_WITHIN:
            if self.firmware == "tasmota":
                time.sleep(1)
            found = self.outputs()
            if found is not None and all(found):
                return found
            now = self.moving()
            if found is None or now == UNANSWERED:
                continue
            if now != way:
                break
            looks += 1
            counted.add(found)
        if len(counted) > 1:
            return f"the outputs changed while it moved: {sorted(counted)}"
        return counted.pop() if counted else "the motor stopped before its outputs could be read"

    def move_at(self, steps: tuple[tuple[float, str], ...]) -> None:
        """ESPHome's cover asked each of `steps`, when (s) and "open", "close" or
        "stop", down one connection: one for each can come too late."""
        self.note(f"asked {', '.join(f'{way} at {at:g} s' for at, way in steps)}")
        host, port = self.address.split(":")
        with socket.create_connection((host, int(port)), timeout=10) as conn:
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            began = time.monotonic()
            for at, way in steps:
                time.sleep(max(0.0, began + at - time.monotonic()))
                conn.sendall(f"POST /cover/Motor/{way} HTTP/1.1\r\nHost: {host}\r\n"
                             "Content-Length: 0\r\n\r\n".encode("ascii"))
            time.sleep(TURNS_SETTLE)

    def note_pins(self, seen: list[tuple[float, int]], relays: tuple[int, int]) -> None:
        self.note("pins: " + (", ".join(
            f"{at - seen[0][0]:.2f} s " + ("+".join(f"GPIO{pin}" for pin in relays if pins >> pin & 1) or "off")
            for at, pins in seen) or "no change"))

    def position(self) -> float | None:
        """Where ESPHome's cover says it is, from 0, closed, to 1."""
        try:
            return float(json.loads(self.get("/cover/Motor") or "{}")["position"])
        except (ValueError, KeyError, TypeError):
            return None

    def rule_runs(self, since: int | None = None) -> int:
        """Where Tasmota's log is, by its own count of its lines
        (HandleConsoleRefresh), or, given where it was, how many times a rule
        ran for a wall switch since."""
        said = str(self.get(f"/cs?c2={since or 0}") or "")
        if since is not None:
            return len(re.findall(r"RUL: SWITCH\S+ performs", said))
        at = said.split("}1")[0]
        return int(at) if at.isdigit() else 0

    def presses_problem(self, buttons: emulator_buttons.Buttons, switches: tuple[int, ...],
                        changes: Callable[[], list[tuple[float, int]]], relays: tuple[int, int],
                        wanted: motor_setup.Setup) -> str | None:
        """What is wrong with where Tasmota's motor ends, its wall switches
        pressed while its shutter waits to turn round, the wait made LONG_STOP
        for them: started, stopped, asked the other way and, within the wait,
        the first switch again - which stops it - or, hold to run, the other
        switch let go. Neither output may be on at the end (turned_wrong),
        and Tasmota must say it is still, its rule run for each of the four.
        Whichever way it ran first. Pressed again, PRESSES times in all, only
        where its rule ran for fewer, however the motor ended: a press the
        emulated Tasmota never saw proves nothing, and may end as one undone
        does. The rule does not run for one undone either, so a Tasmota that
        undoes them is short every time."""
        self.tasmota(f"ShutterMotorStop {LONG_STOP * 1000:g}")
        try:
            for first, other in (switches, switches[::-1]):
                for _ in range(PRESSES):
                    found, ran = self.press_within(buttons, first, other, changes, relays, wanted)
                    if ran >= 4:
                        break
                    self.move("stop")
                if found or ran < 4:
                    return f"its wall switches pressed while it waits to turn round, GPIO{first} first: " \
                           f"{found or 'right'}, its rule run for {ran} of 4 presses"
        finally:
            self.move("stop")
            self.tasmota(f"ShutterMotorStop {MOTOR_STOPS * 1000:g}")
        return None

    def press_within(self, buttons: emulator_buttons.Buttons, first: int, other: int,
                     changes: Callable[[], list[tuple[float, int]]], relays: tuple[int, int],
                     wanted: motor_setup.Setup) -> tuple[str | None, int]:
        """What is wrong once `first` and `other` are pressed as
        presses_problem has them, and how many times the rule ran for them."""
        time.sleep(LONG_STOP)
        since, log = len(changes()), self.rule_runs()
        self.note(f"GPIO{first} pressed, GPIO{other} pressed within the wait")
        if wanted.switches == motor_setup.HOLD_TO_RUN:
            buttons.hold(first)
            time.sleep(BETWEEN_PRESSES)
            buttons.release(first)
            time.sleep(HELD["tasmota"])
            self.press(buttons, other)
        else:
            for pin, after in ((first, BETWEEN_PRESSES), (other, HELD["tasmota"]), (other, HELD["tasmota"]),
                               (first, 0.0)):
                self.press(buttons, pin)
                time.sleep(after)
        time.sleep(LONG_STOP + TURNS_SETTLE)
        seen, ran = of_outputs(changes()[since:], relays), self.rule_runs(log)
        self.note_pins(seen, relays)
        found = turned_wrong(seen, relays, None)
        if not found and (says := self.moving()) in ("open", "close"):
            found = f"Tasmota says {says}"
        self.note(f"its rule run for {ran} of 4 presses: {found or 'right'}")
        return found, ran

    def restart_problem(self, soft: Callable[[bool], object], changes: Callable[[], list[tuple[float, int]]],
                        relays: tuple[int, int]) -> str | None:
        """What is wrong with what Tasmota's motor does as Tasmota restarts by
        itself while it runs, the chip then keeping its pins as they were
        driven (`soft`, board.SOFT_RESETS), as Tasmota must say it did: its
        output goes off and stays off, whether Tasmota saves its settings first
        (Restart 1, as an update does) or not (Restart 99, as a crash does
        not); and, saved, its shutter says it is where it was."""
        soft(True)
        try:
            time.sleep(RUN_BEFORE_RESTART)   # the board looks for it once a second
            for command in ("Restart 1", "Restart 99"):
                way = "open" if (self.shutter_at() or 0) < 50 else "close"   # room to run
                self.note(f"asked to {way}, then {command}")
                self.move(way)
                if self.starts() != way:
                    return f"asked to {way} before {command}, the motor did not"
                time.sleep(RUN_BEFORE_RESTART)
                before, asked = self.shutter_at(), time.monotonic()
                self.tasmota(command)
                time.sleep(RESTART_TAKES)
                if not self.answers():
                    return f"the device did not answer after {command}"
                status = self.tasmota("Status 1").get("StatusPRM", {})
                after, seen = self.shutter_at(), of_outputs(changes(), relays)
                self.note(f"{status.get('RestartReason')}; the shutter at {before}, then {after}")
                self.note_pins([change for change in seen if change[0] >= asked], relays)
                if "Software reset" not in str(status.get("RestartReason")):
                    return f"{command} restarted it as {status.get('RestartReason')!r}, not by software"
                if seen[-1][1]:
                    return f"{command} as the motor ran left an output on"
                if len([at for at, _ in seen if at >= asked]) != 1:
                    return f"{command} as the motor ran switched its outputs more than off"
                if command == "Restart 1" and (None in (before, after) or abs(after - before) > KEPT_WITHIN):
                    return f"the shutter at {before} before {command}, {after} after"
        finally:
            soft(False)
        return None

    def shutter_at(self) -> int | None:
        """Where Tasmota's shutter says it is, 0 closed to 100 open."""
        shutter = self.tasmota("Status 10").get("StatusSNS", {}).get("Shutter1")
        return shutter.get("Position") if isinstance(shutter, dict) else None

    def update_problem(self, hold: Callable[..., subprocess.CompletedProcess],
                       changes: Callable[[], list[tuple[float, int]]], relays: tuple[int, int],
                       wanted: motor_setup.Setup) -> str | None:
        """What is wrong with what ESPHome's motor does as an update takes the
        device over, its travel made HELD_TRAVEL each way. Its connection
        stalled after the handshake, before ESPHome knows of an update: the
        output still off at the travel's end, and, stalled as it waits to turn
        round, the motor not taken to have moved. An update begun: the output
        off at once. The cover each time still, and where its outputs took it
        (ran_for). `hold` runs HOLD_UPDATE."""
        output = dict(zip(("open", "close"), reversed(relays) if wanted.reversed else relays))
        for name in (motor_setup.ESPHOME_OPEN, motor_setup.ESPHOME_CLOSE):
            self.get(f"/number/{urllib.parse.quote(name)}/set?value={HELD_TRAVEL:g}", post=True)
        self.move("close")
        time.sleep(HELD_TRAVEL + TURNS_SETTLE)
        for how, ways in (("stalled", "open"), ("begun", "close"), ("stalled", "close,open")):
            what = f"an update {how} as it was asked to {ways.replace(',', ', then to ')}"
            self.note(what)
            before, since = self.position(), len(changes())
            ran = hold(how, ways, f"{UPDATE_HELD:g}")
            if ran.returncode:
                return f"{what}: {ran.stderr.strip()[-200:]}"
            held_at, let_go = (float(line) for line in ran.stdout.split())
            time.sleep(TURNS_SETTLE)
            seen, after = of_outputs(changes()[since:], relays), self.position()
            self.note_pins(seen, relays)
            self.note(f"held from {held_at - seen[0][0]:.2f} s to {let_go - seen[0][0]:.2f} s; "
                      f"the cover at {before}, then {after}" if seen else "no output changed")
            found = turned_wrong(seen, relays, None)
            if found:
                return f"{what}: {found}"
            first, off = output[ways.split(",")[0]], seen[-1][0]
            ran_s = ran_for(seen, first)
            if ways == "open" and not (held_at < off < let_go and abs(ran_s - HELD_TRAVEL) < ENDS_WITHIN):
                return f"{what}: GPIO{first} was on for {ran_s:.2f} s of a {HELD_TRAVEL:g} s travel"
            if how == "begun" and off > held_at + ENDS_WITHIN:
                return f"{what}: GPIO{first} was on until {off - held_at:.2f} s after it began"
            if (says := self.moving()) in ("open", "close"):
                return f"{what}: the cover says {says}"
            moved = (ran_for(seen, output["open"]) - ran_for(seen, output["close"])) / HELD_TRAVEL
            if before is None or after is None or abs(min(max(before + moved, 0), 1) - after) > PLACED_WITHIN:
                return f"{what}: the cover says it is at {after}, from {before} and moved by {moved:.2f}"
        return None

    def turns_problem(self, changes: Callable[[], list[tuple[float, int]]], relays: tuple[int, int],
                      wanted: motor_setup.Setup) -> str | None:
        """What is wrong with where ESPHome's motor ends, turned round faster
        than it can stop: whichever way it ran first, turned round and back
        within the wait, turned round and stopped, and stopped then turned
        round at once. The last command must have its output (turned_wrong),
        and the cover say so. `changes` reads the pins, of which `relays` are
        outputs 1 and 2."""
        output = dict(zip(("open", "close"), reversed(relays) if wanted.reversed else relays))
        for first, other in (("open", "close"), ("close", "open")):
            for steps in (((0.0, first), (1.0, other), (1.2, first)), ((0.0, first), (1.0, other), (1.2, "stop")),
                          ((0.0, first), (1.0, "stop"), (1.1, other))):
                self.move("stop")
                time.sleep(BETWEEN_PRESSES)   # both off, longer than MOTOR_STOPS
                since = len(changes())
                self.move_at(steps)
                seen, last = of_outputs(changes()[since:], relays), steps[-1][1]
                self.note_pins(seen, relays)
                found = turned_wrong(seen, relays, output.get(last))
                if not found and (says := self.moving()) != (last if last in output else None):
                    found = f"the cover says {says or 'it is still'}"
                if found:
                    return f"asked {', '.join(f'{way} at {at:g} s' for at, way in steps)}: {found}"
        self.move("stop")
        return None

    def inputs_problem(self, buttons: emulator_buttons.Buttons, pins: dict[str, tuple[int, ...]],
                       wanted: motor_setup.Setup = motor_setup.DEFAULT) -> str | None:
        """What is wrong with how the motor follows the board's inputs, the
        travel as `problem` left it; None if nothing: its wall switches as
        `wanted` has them (switches_problem) - output 2 opening where
        reversed, as in `problem` - and the button pressed sets it moving one
        way, pressed again stops it, then the other way the same; never both
        outputs on. The outputs are read while the firmware says the motor
        moves (driving), the close twice the open's travel (TRAVEL_CLOSE)."""
        problem = self.switches_problem(buttons, pins["switches"], wanted)
        if problem:
            return problem
        pin, last = pins["buttons"][0], None
        for turn in ("", " a third time"):
            self.note(f"the button pressed{turn}")
            self.press(buttons, pin)
            way = self.starts()
            found = self.driving(way) if way else "the motor did not start"
            if isinstance(found, str) or found not in ((True, False), (False, True)):
                return f"its button (GPIO{pin}) pressed{turn}: {found}{self.tasmota_load() if not way else ''}"
            if way == last:
                return f"its button pressed{turn}: the motor started to {way} again, not the other way"
            last = way
            time.sleep(BETWEEN_PRESSES)
            self.note("the button pressed again")
            self.press(buttons, pin)
            problem = self.stops()
            if problem:
                return f"its button pressed again as the motor went to {way}: {problem}"
            time.sleep(BETWEEN_PRESSES)
        return None

    def switches_problem(self, buttons: emulator_buttons.Buttons, switches: tuple[int, ...],
                         wanted: motor_setup.Setup) -> str | None:
        """What is wrong with how the wall switches S1 and S2 on `switches`
        move the motor, as `wanted` sets them and as Sonoff's firmware was
        seen to (motor_setup.SWITCH_MODES), S1 opening and S2 closing, the
        other way round where swapped; None if nothing. Hold to run: each
        moves it its way while held and stops it let go. Push-buttons: each
        pressed - held SWITCH_HELD first, the motor still meanwhile, and let
        go - starts it its way, and either stops it. One push-button: each
        press goes on from the last - one way, stop, the other way, stop."""
        flip = bool(wanted.reversed) and self.firmware == "esphome"   # outputs by their pins, as in problem
        on = {"open": (not flip, flip), "close": (flip, not flip)}
        opener, closer = (switches[1], switches[0]) if wanted.swapped else (switches[0], switches[1])
        if wanted.switches == motor_setup.HOLD_TO_RUN:
            steps = [("hold", opener, "open"), ("release", opener, "stop"), ("hold", closer, "close"),
                     ("release", closer, "stop")]
        elif wanted.switches == motor_setup.PUSH_BUTTONS:
            steps = [("press", opener, "open"), ("press", closer, "stop"), ("press", closer, "close"),
                     ("press", opener, "stop")]
        else:
            steps = [("press", opener, "either"), ("press", closer, "stop"), ("press", opener, "other"),
                     ("press", closer, "stop")]
        last = None
        for how, pin, expect in steps:
            what = f"S{switches.index(pin) + 1} (GPIO{pin}) " + {"hold": "held", "release": "let go",
                                                                  "press": "pressed"}[how]
            self.note(what)
            if how == "press":
                buttons.hold(pin)
                time.sleep(SWITCH_HELD)
                early = self.moving() if expect != "stop" else None
                buttons.release(pin)
                if early in ("open", "close"):
                    return f"{what}: the motor started to {early} while it was held, not as it was let go"
            else:
                getattr(buttons, how)(pin)
            if expect == "stop":
                problem = self.stops()
                if problem:
                    return f"{what}: {problem}"
                continue
            way = self.starts() if expect in ("either", "other") else expect
            if way is None:
                return f"{what}: the motor did not start"
            if expect == "other" and way == last:
                return f"{what}: the motor started to {way} again, not the other way"
            found = self.driving(way)
            if isinstance(found, str) or found != on[way]:
                return f"{what} to {way}: {found}"
            last = way
        return None

    def starts(self) -> str | None:
        """Which way the motor starts to move within STARTS_WITHIN, as the
        firmware says; None if it does not."""
        started = time.monotonic()
        while (way := self.moving()) not in ("open", "close"):
            if time.monotonic() - started > STARTS_WITHIN:
                return None
            time.sleep(0.5)
        return way

    def stops(self) -> str | None:
        """What is wrong where the motor, just asked to stop, does not: the
        firmware saying it still moves after STARTS_WITHIN, or an output on
        once it says it is still; None if nothing."""
        started = time.monotonic()
        while (way := self.moving()) is not None:
            if time.monotonic() - started > STARTS_WITHIN:
                return "the motor did not stop" if way != UNANSWERED else "the firmware stopped answering"
            time.sleep(0.5)
        found = self.settled()
        return None if found == (False, False) else f"the outputs read {found}, not both off"

    def asked(self) -> SimpleNamespace:
        """This Tasmota as motor_setup's functions ask a device."""
        return SimpleNamespace(command=lambda text, timeout=None: self.tasmota(text))

    def setup(self, known: motor_setup.Setup | None = None) -> motor_setup.Setup:
        """The travel times, direction and wall switches the firmware is set
        to. On Tasmota, what `known` has already is not asked again, and left
        None: a slow emulated Tasmota was seen answering a request a minute,
        past each one's wait, and ten requests a round left too few rounds."""
        if self.firmware != "tasmota":
            return motor_setup.esphome_setup(self.address)
        asked = self.asked()
        kind = kinds.find("sonoff-dualr3")
        lacks = lambda *parts: known is None or any(getattr(known, part) is None for part in parts)   # noqa: E731
        travel = motor_setup.tasmota_travel(asked) if lacks("open", "close") else (None, None)
        reversed, swapped = (motor_setup.tasmota_wiring(asked, kind) if lacks("reversed", "swapped") else None) \
            or (None, None)
        return motor_setup.Setup(*travel, reversed, motor_setup.tasmota_switches(asked) if lacks("switches") else None,
                                 swapped)

    def set_to(self, setup: motor_setup.Setup, power_cut) -> str | None:
        """The firmware set to `setup` through its own settings, as a person
        would set theirs: Tasmota's travel times, wall switches' mode and its
        template's relays and switches (motor_setup.tasmota_template), which
        it restarts for; ESPHome's Open duration, Close duration, Reverse
        direction, Wall switches and Swap wall switches. What is wrong where
        it has not got them, before or after a power cut; None if nothing."""
        self.note(f"set to {setup}")
        if self.firmware == "tasmota":
            # Its wall switches' rule where the tool would put it.
            switches = motor_setup.tasmota_switch_commands(setup.switches,
                                                           self.settings(*tasmota_rules.RULE_SETS))
            if switches is None:
                return "Tasmota has no rule set free for its wall switches"
            # The template last: a new one on a Tasmota that runs its template
            # restarts it about a second later (CmndTemplate), and a Backlog
            # given after it lost all but its first commands (seen in the
            # emulator). Tasmota runs a Backlog on its own, a command at a time.
            self.tasmota("Backlog " + "; ".join([f"{motor_setup.TASMOTA_OPEN} {setup.open:g}",
                                                 f"{motor_setup.TASMOTA_CLOSE} {setup.close:g}", *switches]))
            time.sleep(TASMOTA_BACKLOG)
            template = motor_setup.tasmota_template(kinds.find("sonoff-dualr3"), bool(setup.reversed),
                                                    bool(setup.swapped))
            self.tasmota(f"Template {template}")
            self.tasmota("Module 0")
            # Its restart saves what it was given: a power cut before it, as
            # the template answered as taken, lost the template (seen).
            time.sleep(TASMOTA_BACKLOG)
            self.answers()
        else:
            for name, seconds in ((motor_setup.ESPHOME_OPEN, setup.open), (motor_setup.ESPHOME_CLOSE, setup.close)):
                self.get(f"/number/{urllib.parse.quote(name)}/set?value={seconds:g}", post=True)
            for name, on in ((motor_setup.ESPHOME_REVERSE, setup.reversed), (motor_setup.ESPHOME_SWAP, setup.swapped)):
                self.get(f"/switch/{urllib.parse.quote(name)}/{'turn_on' if on else 'turn_off'}", post=True)
            self.get(f"/select/{urllib.parse.quote(motor_setup.ESPHOME_SWITCHES)}/set?option="
                     f"{urllib.parse.quote(motor_setup.ESPHOME_SWITCH_MODES[setup.switches])}", post=True)
        found = self.until_set(setup)
        if found != setup:
            return f"set to {setup}, the motor is set to {found}"
        power_cut()
        found = self.until_set(setup)
        self.note(f"after a power cut, set to {found}")
        return None if found == setup else f"set to {setup}, after a power cut the motor is set to {found}"

    def until_set(self, setup: motor_setup.Setup, within: float = BACK_WITHIN) -> motor_setup.Setup:
        """What the firmware says the motor is set to, asked until it says
        `setup` or `within` has passed, each setting as it last answered for
        it: through a restart it answers nothing, then some settings before
        others, and a slow one was seen answering one request in three for
        minutes."""
        started = time.monotonic()
        found = self.setup()
        while found != setup and time.monotonic() - started < within:
            time.sleep(3)
            # What already reads as `setup` is not asked again.
            right = motor_setup.Setup(*(mine if mine == wanted else None for mine, wanted
                                        in zip(dataclasses.astuple(found), dataclasses.astuple(setup))))
            found = self.setup(right).over(found)
        return found

    def settings(self, *names: str) -> dict:
        """Each of Tasmota's settings `names`, None for one it never gave:
        one it did not answer for is asked again, until BACK_WITHIN has
        passed - just after a start, seen not answering for 10 s once it had
        answered others, which read as not set up."""
        found: dict = dict.fromkeys(names)
        started = time.monotonic()
        while True:
            for name in names:
                if found[name] is None:
                    found[name] = self.tasmota(name).get(name)
            if None not in found.values() or time.monotonic() - started > BACK_WITHIN:
                return found
            time.sleep(3)

    def problem(self, power_cut, wanted: motor_setup.Setup = motor_setup.DEFAULT) -> str | None:
        if self.firmware == "tasmota":
            settings = self.settings("Interlock", "ShutterRelay1", "ShutterMode", "PowerOnState", "SetOption0")
            if settings != {"Interlock": "ON", "ShutterRelay1": 1, "ShutterMode": 1, "PowerOnState": 0,
                            "SetOption0": "OFF"}:
                return f"Tasmota is not set up for its motor: {settings}"
        elif not self.get("/cover/Motor"):
            return "ESPHome has no cover"
        found = self.until_set(wanted)
        if found != wanted:
            return f"the motor is set to {found}, not {wanted}"
        problem = self.set_travel(wanted)
        if problem:
            return problem
        # Tasmota's relays by their numbers, which its template swaps over a
        # reversed motor's outputs; ESPHome's outputs by their pins, as metered.
        swapped = bool(wanted.reversed) and self.firmware == "esphome"
        for way, wanted_on in (("open", (True, False)), ("close", (False, True))):
            wanted_on = wanted_on[::-1] if swapped else wanted_on
            self.note(f"asked to {way}")
            self.move(way)   # closing while it opens: the second while the first is on
            found = self.driving(way)
            if isinstance(found, str):
                return f"asked to {way}, {found}"
            if found != wanted_on:
                return f"asked to {way}, output 1 is {'on' if found[0] else 'off'} and output 2 " \
                       f"{'on' if found[1] else 'off'}"
        if self.firmware == "tasmota":
            # Both asked for at once, as two wall switches could: never both.
            self.note("asked for both at once")
            self.tasmota("Backlog Power1 ON; Power2 ON")
            if self.settled() == (True, True):
                return "both outputs came on together"
        self.note("asked to open, then a power cut")
        self.move("open")
        time.sleep(2 * SAVED_WITHIN)
        there = self.position() if self.firmware == "esphome" else None
        power_cut()
        if not self.answers():
            return "the device did not answer after a power cut"
        # Just started, a firmware may answer before it can say what its
        # outputs are: ESPHome's meter reads nothing until its first reading,
        # which under load came after METER_SHOWS. Read again until it says.
        cut = time.monotonic()
        while (found := self.settled()) is None and time.monotonic() - cut < BACK_WITHIN:
            self.note("outputs not read yet")
            time.sleep(3)
        if found != (False, False):
            return f"after a power cut the outputs read {found}"
        if self.firmware == "esphome":
            kept = self.position()
            self.note(f"the cover at {there} before the power cut, {kept} after")
            if there is None or kept is None or abs(there - kept) * TRAVEL_OPEN > SAVED_WITHIN:
                return f"the cover at {there} before a power cut, {kept} after"
        return None


def rebuilt(kind: kinds.Kind) -> bool:
    """Whether a Beken device's check starts from a rebuilt flash: any but the
    S61, whose public dump it is rebuilt from."""
    return kind.family == "beken" and kind.key != REBUILT_FROM


def rebuilt_flash(kind: kinds.Kind, official: bytes | None = None) -> Path:
    """The whole stock flash of a device with no public dump, as rebuild_dump.py
    makes it from the public S61 dump (beken-emu.sh dump fetched it) and the
    device's official update file (`official`, else fetched here), each
    checked against its pinned hash. Both are Sonoff's, and so is the flash
    made from them: it is kept in captures/ only. Made again at each check, in
    a second or two, so it is never older than what it is made from."""
    import hashlib

    from tools.autoflash.routes import public_copies
    from tools.beken import rebuild_dump
    from tools.beken.emulator import folders

    name, digest = S61_DUMP
    dump = (folders.FIRMWARES / name).read_bytes()
    if hashlib.sha256(dump).hexdigest() != digest:
        raise SystemExit(f"{folders.FIRMWARES / name} is not the public dump this tool pins")
    try:
        flash = rebuild_dump.rebuild(dump, official if official is not None else public_copies.fetch(kind))
    except public_copies.Unavailable as exc:
        raise SystemExit(f"{exc}.") from exc
    out = folders.REBUILT / f"{kind.key}.bin"
    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_name(f"{out.name}.{os.getpid()}.part")
    part.write_bytes(flash)
    part.replace(out)   # whole, for a check already started from it
    print(f"{kind.name}: a whole flash rebuilt from the public S61 dump and its official update file, "
          f"in {out.relative_to(ROOT)}.", flush=True)
    return out


def official_file(kind: kinds.Kind) -> bytes:
    """The update file of a device whose file is not published, from the copy
    OFFICIAL_SETTING names, which must be the one OFFICIAL_FILES pins."""
    import hashlib

    given = os.environ.get(OFFICIAL_SETTING, "")
    if not given:
        raise SystemExit(f"The {kind.name}'s update file is not published: name your copy of it in {OFFICIAL_SETTING}.")
    try:
        data = Path(given).read_bytes()
    except OSError as exc:
        raise SystemExit(f"{given} cannot be read: {exc.strerror}.") from exc
    if hashlib.sha256(data).hexdigest() != OFFICIAL_FILES[kind.key]:
        raise SystemExit(f"{given} is not the {kind.name}'s update file this tool pins.")
    return data


def check_beken(kind: kinds.Kind, numbers: list[str]) -> int:
    """A Beken device: the S61 from upstream's public dump, any other from its
    rebuilt flash, on the emulators `numbers` gives (--instances N,M), else on
    free ones the suite claims. Its logs are kept as an Espressif device's are
    (LOGS)."""
    official = official_file(kind) if kind.key in OFFICIAL_FILES else None   # before anything starts
    subprocess.run([str(ROOT / "tools/beken/emulator/beken-emu.sh"), "dump"], check=True)
    env = {name: value for name, value in os.environ.items() if name != "AUTOFLASH_BEKEN_EMU_FLASH"}
    env["AUTOFLASH_BEKEN_EMU_SUITE_DIR"] = str(LOGS / kind.key)
    if rebuilt(kind):
        env["AUTOFLASH_BEKEN_EMU_FLASH"] = str(rebuilt_flash(kind, official))
        env["AUTOFLASH_BEKEN_EMU_FLASH_DEVICE"] = kind.key   # whose runs its emulator stats are
    return subprocess.call([str(ROOT / "tools/beken/emulator/fault_suite.py"), "check", *numbers], env=env)


def check_esp8266(kind: kinds.Kind, numbers: list[str], interlock_set: bool = False) -> int:
    """An ESP8266 device, on its own Sonoff app, on the emulators `numbers`
    gives (--instances N,M), else on free ones the check claims, as a Beken
    device's, named to it as the Beken suite is told its device
    (tools/espressif/emulator/esp8266/check.py), with `interlock_set` that in
    place of inching. Its logs are kept as every device's are (LOGS)."""
    env = {**os.environ, "AUTOFLASH_ESP8266_EMU_SUITE_DIR": str(LOGS / f"{kind.key}{'-interlock' * interlock_set}"),
           "AUTOFLASH_ESP8266_EMU_FLASH_DEVICE": kind.key,
           "AUTOFLASH_ESP8266_EMU_INTERLOCK": "1" if interlock_set else ""}
    return subprocess.call([sys.executable, "-I", str(ROOT / "tools/espressif/emulator/esp8266/check.py"), *numbers],
                           env=env)


# The devices a check can be asked for: every one the tool converts, and those
# not ready yet that it reads out, whose routes are built and proven in the
# emulator first: the ESP8266's (tools/autoflash/routes/esp8266/__init__.py),
# the Espressif ones, converted as the ready ones are, and the Beken ones, read
# out and turned down (the Beken fault_suite.READ_OUT_WAYS). Those are run by
# hand: list, which CI's jobs come from, has only the ready ones.
CHECKED = kinds.READY + tuple(kind for kind in kinds.NOT_READY_YET if kind.status.reads_out)
# The emulators a device's check runs side by side: one for each way.
SIDE_BY_SIDE = len(ESPRESSIF_WAYS)


def check_device(kind: kinds.Kind, instances: list[int] | None, motor: str = "", interlock_set: bool = False) -> int:
    """`kind`'s check on `instances`, else on free ones: chosen here, or by the
    suite run for it, which claims them for as long as it runs."""
    short = cpu_load.cores_short([kind.chip] * SIDE_BY_SIDE)
    if short:
        print(short, flush=True)
    numbers = ["--instances", ",".join(map(str, instances))] if instances else []
    if kinds.chip_maker(kind) == "beken":
        return check_beken(kind, numbers)
    if kind.family == "esp8266":
        return check_esp8266(kind, numbers, interlock_set)
    claimed = emulator_cap.chosen("espressif", instances, SIDE_BY_SIDE, chip=kind.chip)
    return check_public_dump(kind, claimed, motor)


def main(argv: list[str] | None = None) -> int:
    emulator_stats.mark("check")   # its runs not taken for ones by hand
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("device", help="list, or a device's key")
    parser.add_argument("--changed-since", help="list: only what a change since this commit could affect")
    parser.add_argument("--instances", help="the emulators to use, two (one with --back), such as 3,4 "
                                             "(default: the first free here)")
    parser.add_argument("--motor", nargs="?", const="motor", default="", choices=("motor", "calibrated", "one-button"),
                        help="a test copy of the device that drives a motor (public_dump.MOTOR_COPIES)")
    parser.add_argument("--interlock", action="store_true",
                        help="the device with interlock set in Sonoff's firmware in place of inching")
    parser.add_argument("--back", action="store_true",
                        help="to Tasmota and back to Sonoff's firmware, on the first emulator (check_back)")
    args = parser.parse_args(argv)
    if args.device == "list":
        print(json.dumps(jobs(changed_since(args.changed_since) if args.changed_since else None)))
        return 0
    kind = next((kind for kind in CHECKED if kind.key == args.device and kind.key not in NOTHING_TO_RUN), None)
    if kind is None:
        parser.error(f"no such device: {args.device}; list says which there are")
    if (args.motor or args.back) and kind.family == "esp8266":
        parser.error(f"--motor and --back are not for {kind.key}: its check is the ESP8266 emulator's")
    if args.motor and not kind.motor_mode:
        parser.error(f"{kind.key} has no motor mode")
    if args.interlock and not kind.interlock:
        parser.error(f"{kind.key}'s Sonoff firmware has no interlock")
    if args.back:
        from tools.espressif.emulator import public_dump
        if kinds.chip_maker(kind) != "espressif" or kind.key not in {**public_dump.DUMPS, **public_dump.UPDATES}:
            parser.error(f"--back is for an Espressif device with a public dump, not {kind.key}")
    given = [int(n) for n in args.instances.split(",")] if args.instances else None
    if given is not None and len(given) != (1 if args.back else SIDE_BY_SIDE):
        parser.error(f"--instances needs {'one' if args.back else SIDE_BY_SIDE}, such as {'3' if args.back else '3,4'}")
    missing = missing_packages(kind)
    if missing:
        print(missing, file=sys.stderr)
        return 2
    if kind.family == "espressif" and not kind.ready:   # turned down in the emulator too, unless told
        os.environ["AUTOFLASH_NOT_READY_YET"] = "1"
    if args.back:
        instance = emulator_cap.chosen("espressif", given, 1, chip=kind.chip)[0]
        return unstopped(kind, instance, lambda: check_back(kind, instance))
    return check_device(kind, given, args.motor, args.interlock)


# What an Espressif device's check needs beyond the standard library: ESP-IDF's
# NVS generator, which its public dump is made with (public_dump, through
# rewrite_nvs and sanitise_device) and emu.sh asks for too. In requirements/ci.txt.
ESPRESSIF_PACKAGES = ("esp_idf_nvs_partition_gen",)


def missing_packages(kind: kinds.Kind) -> str | None:
    """What to install for `kind`'s check, said before anything is made: a
    package missing stopped one part way through making its public dump, a
    traceback for an answer. None where nothing is missing."""
    import importlib.util
    lacking = [name for name in ESPRESSIF_PACKAGES if kind.family == "espressif"
               and importlib.util.find_spec(name) is None]
    if not lacking:
        return None
    return (f"The {kind.key} check needs {', '.join(lacking)}, which {sys.executable} lacks. Run it with the "
            f"checkout's .venv, made as CI makes it:\n    python3 -m venv .venv && .venv/bin/pip install "
            "--require-hashes --no-deps -r requirements/ci.txt\n    .venv/bin/python -I tools/repo/emulator_check.py "
            f"{kind.key}")


if __name__ == "__main__":
    sys.exit(main())
