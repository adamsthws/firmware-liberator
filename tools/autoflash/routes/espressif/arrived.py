"""The device on its new firmware, once the helper has written it: ESPHome
started, on the Wi-Fi, given its factory calibration and the inching it had, and,
where it drives a motor, seen to run the motor's build (I2); or Sonoff's firmware
back (R2).
As routes/beken/arrived.py is a Beken device's on its new firmware.
"""

from __future__ import annotations

import time
from typing import Any, TYPE_CHECKING

from tools.autoflash import esphome, inching, interlock, join, kinds, motor, names, output, wifi
from tools.autoflash.errors import Abort
from tools.autoflash.routes import arrival
from tools.autoflash.routes.arrival import NotBack, until_back

if TYPE_CHECKING:
    from tools.autoflash.context import Context


# ESPHome installed as an update (U1) confirms itself only after a minute
# running (safe_mode's boot_is_good_after); restarted before then, the
# bootloader takes the device back to what it ran before.
ESPHOME_CONFIRMS_AFTER = 70.0


def step_esphome_check(ctx: Context, wait: float = 180.0) -> dict[str, Any]:
    """I2 - ESPHome started from what was written, and joined the home Wi-Fi;
    then given the device's factory calibration, where its backup has it, a
    motor's settings (esphome_motor), and the inching set in Sonoff's firmware
    (inching); interlock set there is said not to be (interlock)."""
    result = wait_for_esphome(ctx, wait)
    result["meter"] = calibrate_esphome_meter(ctx)
    result.update(esphome_motor(ctx))
    result.update(inching.set_up_esphome(ctx))
    result.update(interlock.set_up_esphome(ctx))
    return result


def esphome_motor(ctx: Context) -> dict[str, Any]:
    """A device that drives a motor seen to run the motor's build (its cover),
    and the person told what is left to do; nothing for one in relay mode.
    The person's own build (--esphome) is theirs to have made safe."""
    if not motor.drives(ctx):
        return {}
    motor.log_sonoff_motor(ctx)
    if ctx.esphome_firmware:
        motor.say_at_the_end(ctx, ["The device drives a motor, and runs your own ESPHome: make sure it never has "
                                   "both outputs on together."])
        return {"motor": "own build"}
    if not motor.esphome_motor(ctx.state.input("device_ip")):
        raise Abort("the device did not take ESPHome's build for its motor, and could have both its outputs on: "
                    "run the tool again before the motor is used")
    return motor.set_up_esphome(ctx)


def calibrate_esphome_meter(ctx: Context) -> dict[str, Any]:
    """The device's factory calibration, from its Sonoff backup, given to
    ESPHome, which uses it when Sonoff's NVS has none: on a device converted
    through Tasmota.  ESPHome reads the board's factor itself."""
    if not kinds.of_run(ctx.state).calibrated_as_s60:
        return {"skipped": "this device's ESPHome takes no factory calibration"}
    coefficients = wifi.backup_calibration(ctx)
    if coefficients is None:
        return {"skipped": "no factory calibration in a backup of the device"}
    host = ctx.state.input("device_ip")
    try:
        given = esphome.api_give_calibration(host, coefficients, key=ctx.esphome_key)
    except esphome.ApiLocked:
        given = False
    if not given:
        output.say("    ESPHome did not take the device's factory calibration from its backup")
        output.say("    (one older than 1.4.0, or whose API key is not known): the report says so.")
        return {"skipped": "ESPHome did not take it"}
    # Its sensor says what it made of it once the action has run.
    state = None
    for _ in range(10):
        state = esphome.calibration_state(host)
        if state and not state.startswith("missing"):
            break
        time.sleep(0.5)
    if state and state.startswith("from backup"):
        output.say("Gave ESPHome the device's factory calibration, from its Sonoff backup")
    return {"calibration": state}


def wait_for_esphome(ctx: Context, wait: float) -> dict[str, Any]:
    """ESPHome started from what was written, and joined the home Wi-Fi
    (step_esphome_check). Written by the helper (I1), it is selected as
    written, and confirms itself as it starts: nothing to wait out."""
    host = ctx.state.input("device_ip")
    if not host:
        raise Abort("the device's address is not known")

    def look(_restarted: bool) -> dict[str, Any]:
        output.say("Waiting for the device to start ESPHome and join your Wi-Fi...")
        started = time.monotonic()
        own_network = join.OwnNetworkWatch(names.esphome_networks(ctx))
        while time.monotonic() - started < wait:
            host = ctx.state.input("device_ip")
            # Not a lock to ask for (errors.Locked), a page wanting a web
            # login: this project's ESPHome has none, so one that does is
            # not it - what the device ran before, still there.
            if esphome.is_esphome(host):
                seen = time.monotonic() - started
                output.say(f"    ESPHome answered at {host} after {seen:.0f}s.")
                return {"seconds": round(seen, 1)}
            moved = ctx.finder.poll()
            if moved and moved != host:
                continue
            elapsed = time.monotonic() - started
            if join.on_a_device_network() or own_network.up(elapsed):
                break  # its own network up, or this computer joined it already: on through that
            output.progress(f"waiting for ESPHome... {elapsed:.0f}s")
            time.sleep(3)
        output.progress_clear()
        try:
            if join.set_up_through_own_network(ctx, "ESPHome", esphome.is_esphome, names.esphome_networks(ctx)):
                return {"seconds": round(time.monotonic() - started, 1), "set_up_through": "its own network"}
        except join.BackByItself:
            return {"seconds": round(time.monotonic() - started, 1)}
        raise NotBack

    # Not back: the person asked to switch it off and on, as the Beken route's K2 does.
    return until_back(ctx, look, "ESPHome", (
        "ESPHome was written and checked, but has not answered on your Wi-Fi within "
        "three minutes - most likely it cannot join it, and its own network "
        f"({names.esphome_network_hint(ctx)}) is not to be seen either. Switch the device off and "
        "on, and try again"))


def step_sonoff_check(ctx: Context, wait: float = arrival.SONOFF_WAIT) -> dict[str, Any]:
    """R2 - Sonoff's firmware started, on the Wi-Fi it had and back in eWeLink,
    as the Beken route's K3 finds it (arrival.wait_for_sonoff)."""
    return arrival.wait_for_sonoff(ctx, wait=wait)
