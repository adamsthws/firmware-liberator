"""The attended suite's Espressif engine (tools/repo/attended_suite.py): an
S60's scenarios, in tools/espressif/emulator/attended/, run in the Espressif
emulator - the device made ready as `prep` says, then the tool run through
unattended-test.sh, the emulator started for the run and stopped after it.

What the harness asks of every engine (attended_suite.Engine) is here under
its own names; the rest - its `prep` actions, the locked ESPHome builds - is
this emulator's alone.
"""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from tools.autoflash import kinds, records
from tools.espressif.emulator import partition_wizard
from tools.repo import attended_common as common
from tools.repo import emulator_harness, emulator_stops
from tools.repo import saved_starts

ROOT = Path(__file__).resolve().parents[3]
SCENARIOS = ROOT / "tools/espressif/emulator/attended"
# The scenario keys this engine alone takes, and why (attended_suite.one_family_keys).
OWN_KEYS: dict[str, str] = {}
# The `prep` actions this engine does (prepare), and why the families
# without them have none (attended_suite.prep_actions).
PREPS = {
    "convert": "an S61 or an S20 starts from a device its family's fault suite's prep saved on the firmware "
               "instead (`start`)",
    "sudo forgets": "the emulated computer an S61 or an S20 is converted from has no sudo "
                    "(tools/bekensim/bekensim-emu.Dockerfile)",
    "tasmota password": "an S61 runs no Tasmota",
    "locked esphome": "this project's ESPHome is built with a web login and a key for an S60 alone (build_locked)",
    "partition wizard": "only an ESP32's Tasmota has a partition table to resize",
}
# Each key of its own that sets a variable on the run, and that variable: none.
KEY_VARIABLES: dict[str, str] = {}
# The API beside the emulator starts afresh for each run of a scenario.
API_KEPT_BETWEEN_RUNS = False
# Its scenarios run on a copy of a backed-up device, named by --device.
NEEDS_DEVICE = True

# The made-up key of the locked ESPHome builds (build_locked).
LOCKED_KEY = base64.b64encode(bytes(range(32))).decode()
LOCKED_LOGIN = ("admin", "test-login-1")
# The tool quit at its first question, for prep: and the email question it asks
# as it ends answered, or the run waits there until its --timeout.
QUIT_FIRST = [{"when": "Which device is this run for|Press any key", "type": "q\r"},
              {"when": "\\[[Yy]/n\\]", "type": "n\r"}]
# Where the S60 is (container/bin/wifi-root): no attended scenario moves it,
# as the fault suite's readdress does.
DEVICE = "192.168.60.50"


def device(mac: str | None) -> kinds.Kind:
    """The kind of device the scenarios run on: the copy's, by its record's
    product model (saved_starts.device_kind, refused where that names none)."""
    return saved_starts.device_kind(mac)


def product(mac: str | None) -> str:
    """The emulated device's product model, as eWeLink lists it: the copy's
    record's (as fault_suite.device_product() gives it), else its kind's."""
    return str(records.read_device(mac).get("product_model") or device(mac).example_product_model).upper()


def saved_start(start: str, mac: str | None) -> str:
    """The saved device `start` (a scenario's), as the fault suite's prep
    names it (saved_starts.name), by the device's kind and MAC."""
    return saved_starts.name(start, device(mac), mac)


def state(n: int) -> Path:
    """Emulator `n`'s state: the tool's records under work/captures/, and the
    API beside it in api/ (unattended-test.sh)."""
    return ROOT / "captures/emulation" / f"state-{n}"


def stops(n: int) -> emulator_stops.Stops:
    """Whether emulator `n` stops by itself in the scenario to be run there:
    what its serial log gains, as one is added to by every run on it."""
    found = emulator_stops.Stops(lambda: state(n) / "logs/uart.log", emulator_stops.of_qemu)
    found.begin()
    return found


def stop(n: int) -> None:
    """Emulator `n` stopped."""
    common.stop(f"autoflash-emu-{n}")


def in_container(n: int, code: str, timeout: float = emulator_harness.DOCKER_TIMEOUT) -> str:
    """Python in emulator `n`'s container, as the tool runs there: a probe, given
    the harness's minute, unless the caller says `timeout` (WORK_TIMEOUT, for a call
    that does real work). Docker not answering is an error (DockerSilent, naming
    the call), which the run it is for fails on, said."""
    done = common.docker("exec", "-u", f"{os.getuid()}:{os.getgid()}", "-w", "/work", f"autoflash-emu-{n}",
                          "/opt/venv/bin/python", "-c", code, timeout=timeout)
    return (done.stdout + done.stderr).strip()


def sudo_forgets(n: int, stopped: threading.Event) -> None:
    """sudo remembering no password in emulator `n`, as soon as it is up. Where
    Docker does not answer, or is not installed, it is said, and the setting is not made: this runs
    in a thread of its own, which an error would end unheard."""
    try:
        while not stopped.is_set():
            if common.docker("exec", "-u", "root", f"autoflash-emu-{n}", "true").returncode == 0:
                common.docker("exec", "-u", "root", f"autoflash-emu-{n}", "sh", "-c",
                              'echo "Defaults timestamp_timeout=0" > /etc/sudoers.d/zz-no-cache'
                              " && chmod 440 /etc/sudoers.d/zz-no-cache")
                return
            time.sleep(0.5)
    except (emulator_harness.DockerSilent, OSError) as exc:   # OSError: Docker not installed
        print(f"attended: sudo was not made to forget its password in emulator {n}: {exc}", file=sys.stderr, flush=True)


# What makes this project's ESPHome locked (build_locked), as (what it
# follows, what goes after that, for "updates" alone): wherever in the
# device's config or the shared files it includes (devices/shared-esphome/)
# that is now - the device's own first.
LOCKED_EDITS = (("\napi:\n", f'  encryption:\n    key: "{LOCKED_KEY}"\n', False),
                ("\nweb_server:\n  version: 3\n",
                 f"  auth:\n    username: {LOCKED_LOGIN[0]}\n    password: {LOCKED_LOGIN[1]}\n", False),
                ("\nota:\n  - platform: esphome\n", "    encryption: {}\n", True))


def locked_sources(variant: str, into: Path) -> Path:
    """The S60's ESPHome config and the shared files it includes, copied into
    `into` as they lie in devices/ and locked (LOCKED_EDITS); the config's
    path. Each edit made where its line is, never left out: the web login
    and the updates' encryption moved to the shared files, and edits made
    to the device's config alone built an ESPHome with neither."""
    shutil.rmtree(into, ignore_errors=True)
    for folder in ("sonoff-s60", "shared-esphome"):
        shutil.copytree(ROOT / "devices" / folder, into / folder)
    config = into / "sonoff-s60/esphome.yaml"
    files = [config, *sorted((into / "shared-esphome").glob("*.yaml"))]
    for follows, edit, updates_only in LOCKED_EDITS:
        if updates_only and "updates" not in variant:
            continue
        holder = next((path for path in files if follows in path.read_text(encoding="utf-8")), None)
        if holder is None:
            raise ValueError(f"no {follows.strip().splitlines()[0]} in the S60's ESPHome config or the shared "
                             "files it includes to lock")
        holder.write_text(holder.read_text(encoding="utf-8").replace(follows, follows + edit, 1), encoding="utf-8")
    return config


# The emulator's Wi-Fi, which the locked build has written in (imprint.imprint).
LOCKED_WIFI = ("PICSimLabWifi", "")


def locked_builder() -> str:
    """The ESPHome builder image firmware.json pins for the S60's build."""
    pins = json.loads((ROOT / "artifacts/firmware.json").read_text(encoding="utf-8"))
    return next(entry["builder"] for entry in _entries(pins)
                if entry.get("config") == "devices/sonoff-s60/esphome.yaml" and entry.get("builder"))


def build_locked(variant: str) -> Path:
    """This project's S60 ESPHome with a web login and the made-up API key -
    taking only encrypted updates too, for "login and updates" - built as the
    published one is, with the emulator's Wi-Fi written in (locked_sources).
    Kept in captures/emulation/attended/ for the next run, named for all it
    was made from: its sources, the builder and what the imprint writes in."""
    import hashlib
    from tools.autoflash import imprint
    from tools.repo import update_firmware
    config = locked_sources(variant, common.RESULTS / "esphome-locked-source")
    release = re.search(r'version: "(.+?)"', config.read_text(encoding="utf-8")).group(1)
    image = locked_builder()
    made_from = hashlib.sha256()
    for part in (*(path.read_bytes() for path in sorted(config.parent.parent.rglob("*")) if path.is_file()),
                 image.encode(), *(each.encode() for each in LOCKED_WIFI), Path(imprint.__file__).read_bytes()):
        made_from.update(hashlib.sha256(part).digest())
    built = common.RESULTS / f"locked-{variant.replace(' ', '-')}-{release}-{made_from.hexdigest()[:12]}.ota.bin"
    if built.exists():
        return built
    # On the disk, not in /tmp - its ESP-IDF is gigabytes, and a small /tmp
    # filled up - and kept, so the next build has it.
    work = common.RESULTS / "esphome-build"
    work.mkdir(parents=True, exist_ok=True)
    app, _ = update_firmware.build(image.split("@")[0], config, release, work)
    built.parent.mkdir(parents=True, exist_ok=True)
    built.write_bytes(imprint.imprint(app, *LOCKED_WIFI))
    return built


def _entries(node: Any):
    """Every dict in firmware.json, however deep."""
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from _entries(value)
    elif isinstance(node, list):
        for value in node:
            yield from _entries(value)


def wrapper(n: int, scenario: dict[str, Any], *more: str, mac: str | None) -> list[str]:
    """unattended-test.sh on emulator `n`, as the scenario's run takes it."""
    readout = ["--readout"] if scenario.get("command") == "readout" else []
    return [str(ROOT / "tools/espressif/emulator/unattended-test.sh"), f"--instance={n}", f"--device={mac}",
            "--stub-cloud", *readout, *common.api_options(scenario), *more]


def prepare(n: int, scenario: dict[str, Any], folder: Path, log, mac: str | None) -> list[str] | None:
    """The device as the scenario starts it, before its run: from where it says,
    then the tool quit at its first question with the emulator kept, for
    what `prep` does to the device. What the run starts the device from -
    where the scenario says, or nothing more, as prep left it - or None when
    prep could not be done."""
    start = scenario.get("start", "fresh")
    actions = [action for action in scenario.get("prep", []) if action != "sudo forgets"]
    first = ["--fresh"] if start == "fresh" else [f"--from={saved_start(start, mac)}"]
    if not actions:
        return first   # its run starts it, from where it says
    if actions[0][0] == "convert":
        # Converted first, unattended: a device saved on one firmware, wanted on another.
        code = subprocess.call(wrapper(n, {}, *first, "--timeout=40", "--", "--new", "--firmware",
                                       actions[0][1], mac=mac), stdout=log, stderr=subprocess.STDOUT)
        log.write(f"PREP converted to {actions[0][1]}: exit {code}\n")
        stop(n)
        actions, first = actions[1:], []
        if code != 0:
            return None
        if not actions:
            return []
    quit_first = folder / "quit-first.json"
    quit_first.write_text(json.dumps(QUIT_FIRST), encoding="utf-8")
    subprocess.call(wrapper(n, {}, *first, "--keep", "--timeout=8", f"--answers={quit_first}",
                            "--", "--new", mac=mac), stdout=log, stderr=subprocess.STDOUT)
    for action in actions:
        kind, value = action
        if kind == "tasmota password":
            for _ in range(12):   # the device may still be starting
                # As the tool sends Tasmota a command: a plain request was hung up on.
                said = in_container(n, "from tools.autoflash.device import Device; "
                                    f"print(Device('{DEVICE}').command('Backlog WebPassword {value}; Restart 1', "
                                    "timeout=20))")
                log.write(f"PREP tasmota password: {said}\n")
                if "Traceback" not in said:   # Backlog answers {}
                    break
                time.sleep(10)
            else:
                return None
            time.sleep(30)   # restarted: its settings saved
        elif kind == "locked esphome":
            image = build_locked(value)
            target = state(n) / "work/locked.ota.bin"
            shutil.copyfile(image, target)
            said = in_container(n, f"from tools.autoflash import esphome_ota; esphome_ota.upload('{DEVICE}', "
                                "open('locked.ota.bin', 'rb').read(), port=esphome_ota.port_for('espressif')); "
                                "print('sent')", timeout=common.WORK_TIMEOUT)   # real work: an hour
            target.unlink(missing_ok=True)
            log.write(f"PREP locked esphome ({value}): {said}\n")
            # A minute on its new release, or a power cut takes the device back to the one it had.
            time.sleep(90)
            check = in_container(n, "import urllib.request, urllib.error\ntry:\n urllib.request.urlopen("
                                 f"'http://{DEVICE}/', timeout=5); print(200)\n"
                                 "except urllib.error.HTTPError as e: print(e.code)\nexcept Exception: print('down')")
            log.write(f"PREP its page answers: {check}\n")
            if check != "401":
                return None
        elif kind == "partition wizard":
            # Its flash edited as it lies, the device off as --save keeps one.
            common.docker("exec", f"autoflash-emu-{n}", "/opt/autoflash-emu/bin/device", "off")
            # Not stop(n), which says a stop that fails and goes on: flash.bin is written below, which a
            # running emulator must not have under it.
            emulator_harness.stop(f"autoflash-emu-{n}")
            try:
                said = partition_wizard.apply(state(n) / "flash.bin", value * 1024)
            except ValueError as exc:   # not on a Tasmota layout: the prep failed, as any other's
                log.write(f"PREP partition wizard: {exc}\n")
                return None
            log.write(f"PREP partition wizard: {said}\n")
        else:
            raise ValueError(f"no such prep: {kind}")
    log.flush()
    stop(n)
    return []


def run(n: int, scenario: dict[str, Any], folder: Path, mac: str | None,
        environment: dict[str, str]) -> tuple[int, Path | None]:
    """The scenario on emulator `n`: its exit code, and where its recording is."""
    with common.harness_log(folder) as log:
        first = prepare(n, scenario, folder, log, mac)
        if first is None:
            stop(n)   # kept for what prep was to do
            return 125, None
        stopped = threading.Event()
        if "sudo forgets" in scenario.get("prep", []):
            threading.Thread(target=sudo_forgets, args=(n, stopped), daemon=True).start()
        command = wrapper(n, scenario, *first, f"--timeout={common.minutes(scenario)}",
                          f"--size={common.size(scenario)}", f"--answers={common.run_answers(scenario, folder)}",
                          "--", "--new", *scenario.get("args", []), mac=mac)
        code, said = common.run_logged(command, log, environment)
        stopped.set()
        stop(n)
    return code, recording(said)


def run_again(n: int, scenario: dict[str, Any], folder: Path, mac: str | None,
              environment: dict[str, str]) -> tuple[int, Path | None]:
    """The tool once more on emulator `n`'s device as the first run left it:
    no --new, so a run left unfinished is offered back."""
    again = common.again_of(scenario)
    with common.harness_log(folder) as log:
        command = wrapper(n, again, f"--timeout={common.minutes(again)}", f"--size={common.size(again)}",
                          f"--answers={common.run_answers(again, folder, 'again-answers-given.json')}", "--",
                          *again.get("args", []), mac=mac)
        code, said = common.run_logged(command, log, environment)
        stop(n)
    return code, recording(said)


def recording(said: str) -> Path | None:
    """Where a run's recording is, as unattended-test.sh says it."""
    where = re.search(r"On this computer: (\S+)", said)
    return ROOT / where.group(1) if where else None
