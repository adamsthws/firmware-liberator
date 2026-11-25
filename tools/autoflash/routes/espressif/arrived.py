"""The device on its new firmware, once a route has written it, whatever
wrote it - the helper from Sonoff's firmware, the hub, or the mover as an
update (M1): ESPHome started, on the Wi-Fi, given its factory calibration
and, where it drives a motor, seen to run the motor's build (I2); or
Sonoff's firmware back (R2). As routes/beken/arrived.py is a Beken device's
on its new firmware.
"""

from __future__ import annotations

import time
from typing import Any, TYPE_CHECKING

from tools.autoflash import esphome, esphome_ota, join, kinds, motor, names, output, wifi
from tools.autoflash.errors import Abort
from tools.autoflash.routes import arrival
from tools.autoflash.routes.arrival import NotBack, until_back

if TYPE_CHECKING:
    from tools.autoflash.context import Context


# ESPHome installed as an update (to the mover) confirms itself only after a
# minute running (safe_mode's boot_is_good_after); restarted before then, the
# bootloader takes the device back to what it ran before.
ESPHOME_CONFIRMS_AFTER = 70.0


def step_esphome_check(ctx: Context, wait: float = 180.0) -> dict[str, Any]:
    """I2 - ESPHome started from what was written, and joined the home Wi-Fi;
    then given the device's factory calibration, where its backup has it."""
    result = wait_for_esphome(ctx, wait)
    result["meter"] = calibrate_esphome_meter(ctx)
    result.update(esphome_motor(ctx))
    return result


def esphome_motor(ctx: Context) -> dict[str, Any]:
    """A device that drives a motor seen to run the motor's build (its cover),
    and the person told what is left to do; nothing for one in relay mode.
    The person's own build (--esphome) is theirs to have made safe."""
    if not motor.drives(ctx):
        return {}
    motor.log_sonoff_motor(ctx)
    if ctx.esphome_firmware:
        output.tell("    The device drives a motor, and runs your own ESPHome: make sure it never has both "
                    "outputs on together.")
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
    (step_esphome_check).

    ESPHome sent to the mover as an update (from Tasmota) is not confirmed
    until it has run a minute: a power cut before then takes the device back to
    the mover, which is then sent ESPHome again.  So it is waited out, and the
    device is only done once ESPHome is there for good.
    """
    host = ctx.state.input("device_ip")
    if not host:
        raise Abort("the device's address is not known")
    as_update = ctx.state.is_done("M1")  # through the mover, not written from the hub (I1)

    def look(_restarted: bool) -> dict[str, Any]:
        output.say("Waiting for the device to start ESPHome and join your Wi-Fi...")
        started = time.monotonic()
        first_seen = None
        resent = 0
        own_network = join.OwnNetworkWatch(names.esphome_networks(ctx))
        while time.monotonic() - started < wait + ESPHOME_CONFIRMS_AFTER * as_update:
            host = ctx.state.input("device_ip")
            if esphome.is_esphome(host):
                if first_seen is None:
                    first_seen = time.monotonic()
                    output.say(f"    ESPHome answered at {host} after {first_seen - started:.0f}s.")
                    if as_update:
                        output.say("    Waiting a minute while it confirms itself, so a power cut now")
                        output.say("    cannot take it back...")
                if not as_update or time.monotonic() - first_seen >= ESPHOME_CONFIRMS_AFTER:
                    return {"seconds": round(first_seen - started, 1), "resent": resent}
            elif as_update and esphome_ota.probe(host) is not None:
                # Back on the mover: ESPHome restarted before it had confirmed itself.
                first_seen = None
                resent += 1
                if resent > 2:
                    raise Abort("the device keeps going back to the startup firmware instead of starting "
                                "ESPHome: switch it off and on, then try again")
                output.say("    The device went back to the mover: ESPHome restarted before it had")
                output.say("    confirmed itself. Sending ESPHome again...")
                from tools.autoflash.routes.espressif import mover   # the route to the mover, which builds on this
                mover.step_esphome_from_mover(ctx)
                started = time.monotonic()
                continue
            else:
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
                return {"seconds": round(time.monotonic() - started, 1), "resent": resent,
                        "set_up_through": "its own network"}
        except join.BackByItself:
            return {"seconds": round(time.monotonic() - started, 1), "resent": resent}
        raise NotBack

    # Not back: the person asked to switch it off and on, as the Beken route's K2 does.
    return until_back(ctx, look, "ESPHome", (
        "ESPHome was written and checked, but has not answered on your Wi-Fi within "
        "three minutes - most likely it cannot join it, and its own network "
        f"({names.esphome_network_hint(ctx)}) is not to be seen either. Switch the device off and "
        "on, and try again"))


def step_sonoff_check(ctx: Context, wait: float = arrival.SONOFF_WAIT) -> dict[str, Any]:
    """R2 - Sonoff's firmware started, on the Wi-Fi it had and back in eWeLink,
    as the Beken route's K3 finds it (arrival.back_on_sonoff)."""
    return arrival.back_on_sonoff(ctx, wait=wait)
