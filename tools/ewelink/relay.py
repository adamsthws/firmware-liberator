"""A device's relay switched through eWeLink, as the app switches it: the only
way to reach it on Sonoff's firmware without its LAN key.  check_relay()
switches it to the other state and back, each confirmed by the device's
answer to it, reading its meter after each as the app does, so a run back
to Sonoff's firmware ends with the relay proved as a run to another
firmware does (autoflash's report).  answers() asks the device for nothing it
changes, to know it is there.

The readings are asked for over eWeLink's HTTP API (ask_readings), not on
the app's socket: seen against the real cloud, an S60 sent uiActive on the
socket was sent nothing - eWeLink answered it itself, error 0 within 25 ms,
and nothing went down the device's connection - while the same uiActive set
over the API went to the device at once, and its readings came back on the
app's socket as an update (docs/cloud-stub.md).  Each sends in a turn of the run's own in the
fault suite (get_device_key.cloud_turn), and an update sent outside one is
refused there (send_update).

A device can go from eWeLink part way through the check, its connection
closed, and come back a few seconds on: the check waits for it (once_back)
and puts its relay back, or reads its meter again, once the relay is seen
still as switched (relay_check.check_switches).
"""

from __future__ import annotations

import json
import re
import socket
import time
from typing import Any, Callable, Iterator, TypeVar

from tools.checks.relay_check import RelayAccess, RelayCheck, Waited, check_switches
from tools.checks.waits import wait_until
from tools.ewelink.get_device_key import (API, APP_ID, TOKEN_REFUSED, Account, EwelinkError, SessionEnded, api_json,
                                          cloud_turn, get_devices, in_turn, select_device)
from tools.ewelink.probe_ota_command import WS_DISPATCH, nonce
from tools.ewelink.websocket_minimal import WebSocket, WebSocketError

# How long the device may take to report a switch it was sent (seconds).
SWITCH_WAIT = 15.0
# How long a device that dropped off eWeLink part way through the check may take
# to come back, for its relay to be put back as it was or its meter read
# (seconds; looked for every BACK_PAUSE). Seen in the emulator: Sonoff's S60
# firmware closing its connection 2 ms after it had confirmed a switch, back
# 15 s later, so the switch back reached no one; and its POW Elite and POWCT
# firmware closing it as it sent its readings, before answering the asking for
# them, about 21 s after opening it, so eWeLink (the stub) answered 504.
BACK_WAIT, BACK_PAUSE = 60.0, 5.0
# A device's answer to an update it does not take: error 400, which eWeLink
# passes on (the DualR3's to uiActive, seen on the stub only, which answers
# ask_readings with it). eWeLink's own for a device not there is 504, and any
# other but 0 is taken for that too (DeviceGone).
REFUSED = 400
# How long a device asked for its readings may take to send them (seconds).
READING_WAIT = 10.0
# How long the app asks a device to keep sending its readings, as it asks as
# its page opens (seconds).
UI_ACTIVE = 60
# Readings already waiting when they are asked for were sent before the meter
# had settled: read off for this long (seconds) and passed over.
STALE_READ = 0.1


# What eWeLink not reached, or answering nothing usable, raises.
NOT_REACHED = (EwelinkError, WebSocketError, OSError, KeyError, ValueError)


class DeviceGone(EwelinkError):
    """The device, or the app's socket, went from eWeLink as its readings were
    asked for (read_meter)."""


def app_socket(region: str, session: dict[str, Any]) -> WebSocket:
    """The cloud's WebSocket, signed in as the app: what carries a command to
    the device and the device's reports back."""
    dispatch = api_json(WS_DISPATCH[region], headers={"Authorization": "Bearer " + session["at"]})
    ws = WebSocket.connect(dispatch["domain"], int(dispatch["port"]))
    now = time.time()
    ws.send_json({
        "action": "userOnline", "at": session["at"], "apikey": session["user"]["apikey"],
        "appid": APP_ID, "nonce": nonce(), "ts": int(now), "userAgent": "app",
        "sequence": str(int(now * 1000)), "version": 8,
    })
    handshake = ws.receive_json(timeout=10)
    if handshake.get("error", 0) != 0:
        ws.close()
        if handshake.get("error") in TOKEN_REFUSED:
            raise SessionEnded("eWeLink ended the sign-in (cloud WebSocket)")
        raise EwelinkError("Cloud WebSocket authentication failed")
    return ws


def relay_state(params: dict[str, Any]) -> bool | None:
    """Whether the relay is on, from a device's params: a single switch
    (switch), or outlet 0 of a list of them (switches, as the S61 has)."""
    switches = params.get("switches")
    if isinstance(switches, list):
        for outlet in switches:
            if isinstance(outlet, dict) and outlet.get("outlet", 0) == 0 and outlet.get("switch") in ("on", "off"):
                return outlet["switch"] == "on"
        return None
    value = params.get("switch")
    return value == "on" if value in ("on", "off") else None


def motor_mode(params: dict[str, Any]) -> bool:
    """Whether a device's params say it drives a motor (a DualR3's
    workMode 2): it then reports no relay, and refuses a switch with 400."""
    return params.get("workMode") == 2


def switch_params(params: dict[str, Any], on: bool) -> dict[str, Any]:
    """The params that switch the relay, in the shape the device reports it."""
    word = "on" if on else "off"
    if isinstance(params.get("switches"), list):
        return {"switches": [{"switch": word, "outlet": 0}]}
    return {"switch": word}


def may_send() -> None:
    """Refuse anything sent to the device outside a turn of the run's own in
    the fault suite, with its device on eWeLink (cloud_turn): every emulated
    device is the same eWeLink device, and one sent outside it reaches
    another run's."""
    if not in_turn():
        raise EwelinkError("not sent: no turn of the run's own with its device on eWeLink (cloud_turn)")


def send_update(ws: WebSocket, device: dict[str, Any], params: dict[str, Any]) -> str:
    """Send the device an update, as the app does; its sequence, which the
    answer to it carries. Only where it may be sent (may_send)."""
    may_send()
    seq = str(int(time.time() * 1000))
    ws.send_json({"action": "update", "deviceid": device["deviceid"], "apikey": device["apikey"],
                  "userAgent": "app", "sequence": seq, "params": params})
    return seq


def command(ws: WebSocket, device: dict[str, Any], params: dict[str, Any], *, wait: float = SWITCH_WAIT,
            taken: Callable[[dict[str, Any]], bool] = lambda msg: False,
            answers: tuple[int, ...] = (0,)) -> bool:
    """Send the device an update, as the app does; True once it has answered
    it with an error in `answers` (0, it took it), or sent what `taken` accepts."""
    seq = send_update(ws, device, params)
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        try:
            msg = ws.receive_json(timeout=max(0.1, deadline - time.monotonic()))
        except socket.timeout:
            break
        if msg.get("sequence") == seq:
            return msg.get("error", 0) in answers
        if msg.get("deviceid") == device["deviceid"] and taken(msg):
            return True
    return False


def switch(ws: WebSocket, device: dict[str, Any], on: bool, *, wait: float = SWITCH_WAIT) -> bool:
    """Switch the relay on or off; True once the device has taken it: its
    answer to the command (error 0), which the S61 gives without reporting
    its new state, or a report of that state."""
    return command(ws, device, switch_params(device.get("params") or {}, on), wait=wait,
                   taken=lambda msg: isinstance(msg.get("params"), dict) and relay_state(msg["params"]) is on)


# A reading sent as text: a plain number, in the unit itself.
TEXT_READING = re.compile(r"-?\d+(?:\.\d+)?", re.ASCII)


def volts_or_watts(sent: Any) -> float | None:
    """A voltage or power as a device sent it, in volts or watts: a whole
    number is hundredths, as Sonoff's S60 and S61 firmware send it (23022 is
    230.22 V); text is the unit itself, as its ESP8266 firmware sends it
    ("0.00" from a POW R2's 3.7.1, "56" from a POW's 2.6.1, both seen in the
    emulator).  None for anything else."""
    if isinstance(sent, str):
        return float(sent) if TEXT_READING.fullmatch(sent) else None
    return sent / 100 if isinstance(sent, int) and not isinstance(sent, bool) else None


def reading(params: dict[str, Any]) -> dict[str, float] | None:
    """A device's readings from a report of them, in volts and watts
    (volts_or_watts).  None for a report without them."""
    values = {name: value for name, key in (("Voltage", "voltage"), ("Power", "power"))
              if (value := volts_or_watts(params.get(key))) is not None}
    return values or None


def ask_readings(region: str, session: dict[str, Any], device: dict[str, Any]) -> int:
    """Ask the device to send its readings (uiActive), set over eWeLink's API
    as the app sets a device's params, which eWeLink passes on to the device
    (the module's docstring): the error eWeLink answers, 0 for asked. Only
    where it may be sent (may_send)."""
    may_send()
    answer = api_json(API[region] + "/v2/device/thing/status",
                      body=json.dumps({"type": 1, "id": device["deviceid"],
                                       "params": {"uiActive": UI_ACTIVE}}).encode("utf-8"),
                      headers={"Authorization": "Bearer " + session["at"], "Content-Type": "application/json",
                               "X-CK-Appid": APP_ID})
    if answer.get("error") in TOKEN_REFUSED:
        raise SessionEnded("eWeLink ended the sign-in: " + str(answer.get("msg", "token refused")))
    return int(answer.get("error", 0))


def device_reports(ws: WebSocket, device: dict[str, Any], wait: float) -> Iterator[dict[str, Any]]:
    """The params of each update the device itself sends on the app's socket
    within `wait`, as they come. The device's own says so (userAgent
    "device"): eWeLink passes one on as the device sends it, while what it says
    itself - its answer to an app, its record of the device, a device gone
    online or offline (sysmsg) - is no such update, nor is another app's."""
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        try:
            msg = ws.receive_json(timeout=max(0.1, deadline - time.monotonic()))
        except socket.timeout:
            break
        if (msg.get("deviceid") == device["deviceid"] and msg.get("action") == "update"
                and msg.get("userAgent") == "device" and isinstance(msg.get("params"), dict)):
            yield msg["params"]


def readings_sent(ws: WebSocket, device: dict[str, Any], wait: float) -> dict[str, float] | None:
    """The readings the device sends within `wait` (device_reports): None when
    none comes."""
    return next(filter(None, map(reading, device_reports(ws, device, wait))), None)


def read_meter(ws: WebSocket, region: str, session: dict[str, Any], device: dict[str, Any], *,
               wait: float = READING_WAIT) -> dict[str, float] | None:
    """The device's readings, asked for as the app asks as its page opens
    (ask_readings), which the device answers by sending them.  None when it
    sends none in `wait`: a device with no meter, or one refusing it (the
    DualR3).  DeviceGone when eWeLink says the device is not there, or the
    app's socket closes - but readings it sent as it went, already on the
    socket, are its answer (seen in the emulator: the reading, then the
    connection closed 2 ms later, then 504)."""
    try:
        readings_sent(ws, device, STALE_READ)
        asked = ask_readings(region, session, device)
        if asked == REFUSED:
            return None
        found = readings_sent(ws, device, wait if asked == 0 else STALE_READ)
    except (WebSocketError, OSError) as exc:
        raise DeviceGone(str(exc)) from None
    if found is None and asked != 0:
        raise DeviceGone(f"eWeLink answered {asked}")
    return found


def answers(*, account: Account, device_id: str) -> bool | None:
    """Whether the device answers through eWeLink now, or None when eWeLink
    cannot be reached.  The account's "online" does not say it: eWeLink
    keeps a device that went silent online until it has missed its
    heartbeats, minutes on, and passes it what is sent meanwhile to no one.
    Asked for its readings as the app asks as its page opens (ask_readings),
    which changes nothing on the device: any update it then sends
    (device_reports), or its refusal, is its answer - not eWeLink's to the
    asking. What the update holds does not matter: a meter's readings, a TH
    Elite's temperature, a motor's turning. Firmware with none of these mostly
    does not know the question and says nothing, so then asked to keep its
    LED's setting as it last reported it, which changes nothing either."""
    def ask(region: str, session: dict[str, Any]) -> bool:
        device = select_device(get_devices(region, session["at"]), device_id)
        ws = app_socket(region, session)
        try:
            asked = ask_readings(region, session, device)
            if asked == REFUSED or asked == 0 and any(True for _ in device_reports(ws, device, READING_WAIT)):
                return True
            led = (device.get("params") or {}).get("sledOnline")
            return command(ws, device, {"sledOnline": led}) if led in ("on", "off") else False
        finally:
            ws.close()

    try:
        with cloud_turn():
            return account.use(ask)
    except NOT_REACHED:
        return None


def check_relay(*, account: Account, device_id: str,
                say: Callable[[str], None] = print) -> RelayCheck | None:
    """Switch the device's relay to the other state and back, reading its meter
    after each confirmed switch (relay_check.check_switches): whether each
    switch was confirmed, and the readings, or None when it could not be
    tried (eWeLink not reached, the device offline, or no relay state in its
    record). One turn for all of it (cloud_turn).

    A device gone from eWeLink as its meter is read - an error for the asking
    (DeviceGone), or no readings from a meter that has sent some - is waited
    for (once_back) and read again; its relay's state is then eWeLink's record
    of it. A switch back not confirmed is sent again as the device comes back
    (switch_back), whatever ended the check."""
    try:
        with cloud_turn():
            device = account.use(lambda region, session: select_device(get_devices(region, session["at"]), device_id))
            region, session = account.session()
            was_on = relay_state(device.get("params") or {})
            if was_on is None or not device.get("online"):
                say(f"    The device's relay cannot be switched through eWeLink "
                    f"({'it is offline' if was_on is not None else 'its record gives no relay state'}).")
                return None
            link = AppLink(region, session)
            waited = Waited()
            sent = False   # the meter has sent readings in this check

            def read() -> dict[str, float] | None:
                nonlocal sent
                try:
                    found = read_meter(link.socket(), region, session, device)
                    if found is not None or not sent:   # none from a meter that sent some: gone
                        sent = sent or found is not None
                        return found
                    why = "no readings"
                except DeviceGone as exc:
                    why = str(exc)
                link.close()
                say(f"    The device went from eWeLink as its meter was read ({why}): "
                    "reading it again once it is back...")
                found = once_back(region, session, lambda ws, _left: read_meter(ws, region, session, device))
                if found is None:
                    say(f"    The device did not answer through eWeLink again within {BACK_WAIT:.0f}s, "
                        "so its meter was not read.")
                else:
                    waited.mark()
                return found

            def state() -> bool | None:
                return relay_state(select_device(get_devices(region, session["at"]), device_id).get("params") or {})

            def put_back(on: bool) -> bool:
                link.close()   # switch_back opens its own, as the device comes back
                return switch_back(region, session, device, on, say)
            try:
                return check_switches(RelayAccess(switch=lambda on: link.switch(device, on), state=state, read=read,
                                                  say=say, lost=NOT_REACHED, put_back=put_back, waited=waited),
                                      was_on)
            finally:
                link.close()
    except NOT_REACHED as exc:
        say(f"    The relay could not be switched through eWeLink: {exc}")
        return None


class AppLink:
    """The app's socket for a check, opened when it is first needed and again
    after it was closed - the device gone, or the socket - so one that will
    not open stops nothing but what needed it."""

    def __init__(self, region: str, session: dict[str, Any]) -> None:
        self.region, self.session = region, session
        self.ws: WebSocket | None = None

    def socket(self) -> WebSocket:
        if self.ws is None:
            self.ws = app_socket(self.region, self.session)
        return self.ws

    def switch(self, device: dict[str, Any], on: bool) -> bool:
        """switch() on this socket: False, the socket closed, where it would
        not open or broke as the switch was sent."""
        try:
            return switch(self.socket(), device, on)
        except (EwelinkError, WebSocketError, OSError):
            self.close()
            return False

    def close(self) -> None:
        if self.ws is not None:
            self.ws.close()
            self.ws = None


Found = TypeVar("Found")


def once_back(region: str, session: dict[str, Any],
              attempt: Callable[[WebSocket, float], Found | None]) -> Found | None:
    """What `attempt(ws, left)` gives once the device answers through eWeLink
    again, tried every BACK_PAUSE on a new app socket - the device's
    connection, or the app's, may have gone - within BACK_WAIT (`left`, the
    seconds still to go); None if it gives nothing by then."""
    def tried(waited: float) -> Found | None:
        try:
            ws = app_socket(region, session)
            try:
                return attempt(ws, BACK_WAIT - waited)
            finally:
                ws.close()
        except (EwelinkError, WebSocketError, OSError):
            return None
    return wait_until(tried, BACK_WAIT, BACK_PAUSE, first=BACK_PAUSE)


def switch_back(region: str, session: dict[str, Any], device: dict[str, Any], on: bool,
                say: Callable[[str], None]) -> bool:
    """The relay put back as it was, once the device answers through eWeLink again
    (once_back): a check leaves the device as it found it.  Sent again on a new
    connection each time, as the device's own may have gone: a switch to the
    state it is in changes nothing."""
    say("    The switch back was not confirmed: sending it again as the device comes back...")
    if once_back(region, session,
                 lambda ws, left: switch(ws, device, on, wait=min(SWITCH_WAIT, max(1.0, left))) or None):
        say("    The relay is back as it was.")
        return True
    say("    The relay could not be put back as it was: check it in the eWeLink app.")
    return False
