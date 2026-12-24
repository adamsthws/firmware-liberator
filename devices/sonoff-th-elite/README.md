# Sonoff TH Elite 20A

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-th-elite.json)](README.md)

## Testing

**Once converted, the relay no longer follows the temperature or humidity.**
Sonoff's auto mode is part of Sonoff's firmware, and your limits are not
carried across. If a heater, a boiler, a cooler or anything else it must not
leave on is wired to it, read
[what to do first](#auto-mode-stops-with-sonoffs-firmware) before you convert
it or read it out.

**In the emulator:** it converts, from a public dump of a stock one, to Tasmota
and to ESPHome and back to Sonoff's firmware. On each, the dry contact's pin
follows the main relay until you separate them, and goes back to it when it is
switched by itself or the button is pressed twice
([how](#the-dry-contact-follows-the-main-relay)). The emulator has none of its
hardware, so its wiring below is what its sources say, not what was seen.

**Worth checking:** whether the relay, dry contact, display, sensor, button and
LEDs work,
and whether a run leaving Tasmota came through its temporary layout table.

## The device

Sonoff's thermostat switch with a socket for a sensor and a display, the
**THR320D**. Its stock model, below, is also the [THR316D's](../sonoff-th-elite-16a/README.md)
and the [THR316's](../sonoff-thr316/README.md), which are wired otherwise: the
tool converts a device eWeLink calls a THR320D, and no other of them.

| | |
|---|---|
| Chip | ESP32 |
| Firmware name | `FWSW-E32THR3-THR3-ESP32D0WDV3` |
| Flash | 4 MB |
| Stock model | `SN-ESP32D0-THR3-01` |
| Main relay | latching: a pulse on GPIO22 turns it on, on GPIO19 off. **Both on together overheats the device** |
| Dry contact | GPIO4 |
| LEDs | GPIO16, GPIO15, GPIO13, inverted |
| Display | TM1621: CS GPIO17, data GPIO5, read GPIO23, write GPIO18 |
| Sensor socket | data GPIO25, power GPIO27 |
| Button | GPIO0, active low |

Pins from [ESPHome's page](https://devices.esphome.io/devices/sonoff-thr320d/)
and [Blakadder's template](https://templates.blakadder.com/sonoff_THR320D.html),
which agree but for the main relay's two pins: ESPHome's page has GPIO19 turn
it on, while the template, as Tasmota reads a latching pair (`Relay_b2`, the
higher, for on), has GPIO22. Sonoff's own firmware pulses GPIO22 for on
([below](#which-relay-sonoffs-firmware-drives)), so the template is right, and
this project's ESPHome follows it.

### Which relay Sonoff's firmware drives

Sonoff's firmware is the same for the THR320D, the
[THR316D](../sonoff-th-elite-16a/README.md) and the
[THR316](../sonoff-thr316/README.md), which has no display and no dry contact.
It drives every model's pins on every switch, with no pin read to tell them
apart:

- **On**: GPIO21 high, the THR316D's and THR316's relay; GPIO22 high, then low again a
  moment later, the THR320D's latching relay; GPIO4 high; GPIO16, the relay's
  LED, low.
- **Off**: GPIO21 low; GPIO19 high, then low again; GPIO4 low; GPIO16 high.

The pulse ends on a one-shot timer, `timerFor20ASw`: of 30 FreeRTOS ticks in
1.0.2, 75 in 1.3.0. A tick is a millisecond: in the emulator, its pins read
every 2 ms (24 December 2026), eleven pulses on each lasted 28 to 39 ms on
1.0.2, but for two longer, and 73 to 97 ms on 1.3.0. This project's ESPHome
pulses for 75 ms, and Tasmota for 40 unless you set `SetOption45`. At start-up
the firmware does the same from the state it kept. Each board has only its own
relay fitted, so the other's pins drive nothing.

GPIO4, the dry contact, is on whenever the main relay is on and off whenever it
is off. The firmware sets it in the same few instructions, and nowhere else:
of the calls of its two pin functions, those for GPIO4 are in the relay's
switch and in the start-up alone (1.0.2 and 1.3.0, read on 23 December 2026),
so it is never switched by itself. The published template and ESPHome page make
it a relay of its own; this project has it
[follow the main relay](#the-dry-contact-follows-the-main-relay), as Sonoff's
firmware does.

This was read in the code of the public dump's 1.0.2 and of eWeLink's 1.3.0
update (`public_copies.py`'s file): the relay's switch, which sets each pin
through the same two functions (`gpio_set_level` with 1 or 0), and the
timer's callback, which lowers GPIO22 after on and GPIO19 after off. The one
`gpio_config` at start-up sets GPIO4, 13, 16, 19, 21, 22 and 27 as outputs.
The switch branches on nothing but the state asked for: no input pin chooses
a model, as GPIO21 and GPIO23 do in the POW Elite's firmware
([its page](../sonoff-pow-elite/README.md#which-relay-sonoffs-firmware-drives)).
1.2.0 is not published, and was not read.

A real unit agrees: an owner found GPIO22 pulses its relay on and GPIO19 off
([devices.esphome.io #1462](https://github.com/esphome/devices.esphome.io/pull/1462),
for a unit they call a THR320). ESPHome's device page for the THR320D had the
two the other way round since March 2024, when the relays' `inverted` setting
was taken out without swapping the pins; this project's ESPHome config had
followed it until 2026.10.0-5. The page's fix was sent upstream
([Fixes sent upstream](../../docs/upstream-contributions.md#the-th-elite-20as-main-relay)).

### Where its auto mode runs

Sonoff's help page for the two models
([THR316D/THR320D](https://help.sonoff.tech/docs/thr316-20d)) has auto mode
switch the device at the temperature or humidity you set, turned on and off by
pressing the device's button twice, with a green LED on it for on. Both
versions of its firmware read name a process for it, `autoControlProcess`, and
the settings `autoControl`, `autoControlEnabled` and `autoConfigs`; the public
dump of a THR320D, on 1.0.2, has `autoConfigs` in the settings it keeps on the
device. So the firmware on the device runs it. This was read in the names the
firmware holds (23 December 2026), not seen at work, and Sonoff's page does
not say whether auto mode goes on without Wi-Fi.

## The dry contact follows the main relay

On Tasmota and on this project's ESPHome the dry contact is switched with the
main relay, as on Sonoff's firmware
([how this is known](#which-relay-sonoffs-firmware-drives)), so what is wired
to it is switched after a conversion as before it: by the button, over the
network, by a countdown, and as the device starts after a power cut. What is
wired to its NC and COM terminals is on while the main relay is off.

It still shows a switch of its own, `Power2` on Tasmota and `Dry contact` on
ESPHome. Switched there while it follows, it goes back to the main relay's
state: at once on ESPHome, and on Tasmota within a tenth of a second.

The contact moves just after the main relay: on the TH Elite 20A's ESPHome as
the pulse that switches the relay ends, 75 ms after it began, while the relay's
LED changes as it begins; on Tasmota within a tenth of a second of the pulse.

**Pressing the button twice** no longer switches auto mode, which stops with
Sonoff's firmware ([more](#auto-mode-stops-with-sonoffs-firmware)):

- **On Tasmota**, a double press leaves the main relay as it is and switches
  the dry contact over and back, for less than a tenth of a second: Tasmota's
  button toggles the second relay on a double press, and the rule puts it back.
  In the emulator it was over for about 50 ms each time, and for about 10 ms
  on the TH Elite 16A. If what is on the contact must not see even that, do
  not press the button twice.
- **On ESPHome** each press switches the main relay, so two switch it, and the
  contact with it, over and back.

To separate the two, so that each is switched only by itself:

- **On Tasmota**, type `Rule1 0` in its console. The tool puts a rule there
  that has the contact follow; `Rule1` shows it, and `Rule1 1` switches it on
  again, from the next time either is switched. Separated, the contact is
  switched by `Power2` and by a double press of the button, stays as it was
  last switched, and comes back so after a power cut, unless you set
  `PowerOnState` otherwise. Put a rule of your own in `Rule2` or `Rule3`:
  written to `Rule1`, it takes this one's place.
- **On ESPHome**, switch `Dry contact follows relay` off, in Home Assistant or
  on the device's page. Separated, the contact is switched by `Dry contact`
  alone, and is off after every restart. Switched on again, it goes to the main
  relay's state at once.

If `Rule1` held a rule of yours when the tool gave it, it is in the first of
`Rule2` and `Rule3` that was empty: type that one's name instead. If all three
held rules of yours, it gave none, and said so at the end of the run.

Your choice is kept over a restart, but not carried across when you take the
device from one of the two firmwares to the other: look at it there before you
connect what is on the contact.

**If you converted yours before 4.0.0**, its two outputs are apart, as they
were in earlier releases, and stay so: neither running the tool again nor an
update of Tasmota or ESPHome ties them together. To have the contact follow,
switch `Dry contact follows relay` on in the updated ESPHome or, on a Tasmota
whose `Rule1` is empty, type this in its console (or with `Rule2` or `Rule3`,
if that is the empty one, in both places). The same joins them on a Tasmota
that lost its template and was given it back by a later run, which writes no
rule and says at its end that the two are apart:

```
Backlog Rule1 ON Power1#Boot DO Power2 %value% ENDON ON Power1#State DO Power2 %value% ENDON ON Power2#State DO Power2 %power1% ENDON; Rule1 1
```

## Auto mode stops with Sonoff's firmware

In eWeLink's auto mode the device switches as the temperature or humidity
passes the limits you set
([Sonoff's help page](https://help.sonoff.tech/docs/thr316-20d)). Sonoff's
firmware on the device does that ([how this is known](#where-its-auto-mode-runs)).
On Tasmota and on this project's ESPHome nothing does until you set it up, so
however hot or cold it gets:

- **The main relay stays as it was last switched**, on or off. It is a
  latching one, so it should hold its position with no power too (inferred
  from its kind, not seen).
- **The dry contact stays with it**: it follows the main relay, as on Sonoff's
  firmware, until you separate the two
  ([how](#the-dry-contact-follows-the-main-relay)). What is wired to its NC and
  COM terminals is on while the main relay is off.

What to do:

- **Before you convert it**, disconnect a heater, a cooler or anything else it
  must not leave on, from the main relay and from the dry contact, and note
  your limits. During the run nothing follows the temperature, and at its end
  the tool switches the main relay over and back, to check it, and the dry
  contact moves with it
  ([when](../../docs/what-happens.md#at-the-end)).
- **After it**, set up your own rule, in Home Assistant or in Tasmota's own
  rules, for the main relay, which the dry contact follows, and see it work
  before you connect the load again. Tasmota reads no sensor until you give
  GPIO25 yours, on its web page under Configuration, then Module.
- **When Home Assistant or your Wi-Fi is down**, a rule in Home Assistant does
  nothing, and the main relay and the dry contact stay as they are, on or off.
- **After a power cut**, the main relay comes back as it was last switched, so
  a heater that was on comes on again
  ([more](../../docs/what-happens.md#after-a-power-cut)). To have it come back
  off, type `PowerOnState 0` in Tasmota's console, or set
  `Relay power-on state` to `Off` on ESPHome. A latching relay that was on
  may still be on until the firmware has started and switched it off
  (inferred). The dry contact comes back as the main relay does, on both
  firmwares. Separated from it, it comes back as it was last switched on
  Tasmota, unless you set `PowerOnState` otherwise, and on ESPHome it is off
  after every restart.
- **For a heater**, do not count on any such rule alone: keep a thermostat or
  a cut-out of its own on it.
- **Before a readout**, disconnect the load too: nothing follows the
  temperature while the tool's reading program runs, and what the relay and
  the dry contact do meanwhile is not known. A readout that stops part way
  takes longer, so leave the load off until eWeLink shows the device online
  again ([if one stops](../../docs/readouts.md#what-happens-to-your-device)).
- **After a readout, or a return to Sonoff's firmware**, check in the eWeLink
  app that auto mode is on, with your limits, before you connect the load
  again: whether it comes back by itself is not known.

## Inching

Inching set in the eWeLink app - the relay switches itself off a set time after it
comes on, or on after it goes off - is carried across **from Sonoff's firmware to
Tasmota**, and the end of the run says so. It is not carried across to ESPHome:
set it there yourself, with `Relay inching`.
[What happens to your device](../../docs/what-happens.md#inching) says how to set
and change it, and what the run says of a time it cannot carry.

Two things are this device's own:

- **The dry contact goes on following the main relay** when it switches itself.
- **If auto mode was on**, a relay set to come on by itself is not carried across,
  and the end of the run says so: auto mode stops with Sonoff's firmware
  ([more](#auto-mode-stops-with-sonoffs-firmware)), so a heater would come back on
  with nothing to turn it off. One set to go off by itself is carried across.

## Files

- **Tasmota**: the official release, unchanged, given the template in
  [`tools/autoflash/kinds.py`](../../tools/autoflash/kinds.py).
- **ESPHome**: [`esphome.yaml`](esphome.yaml); [`esphome.md`](esphome.md) says
  what it reports.
- **Flash layout**: its own
  ([`artifacts/sonoff-th-elite-partition-table.bin`](../../artifacts/README.md)),
  with smaller app slots, so it runs a smaller Tasmota part way through. Its
  first app slot leaves no room in front of Tasmota for the small firmware that
  moves a device off it. So a TH Elite leaving Tasmota, for ESPHome or for
  Sonoff's firmware, spends a short time on a temporary layout table, and always
  goes through the full Tasmota that writes its own table back. A power cut then
  does no harm: run the tool again and it carries on.
- **Calibration**: none, as it has no meter.
- **Back to Sonoff**: the tool writes back the device's own backup, taken before
  anything of Sonoff's is written over; without it, Sonoff's official firmware for
  it, with the identity the device keeps or your eWeLink account holds
  ([how](../../docs/what-happens.md#changing-firmware-later)). Whether auto
  mode comes back with it is not known: check it in the eWeLink app, with your
  limits, before you connect the load again
  ([more](#auto-mode-stops-with-sonoffs-firmware)).
- **How it is converted**: as the S60 is ([`docs/what-happens.md`](../../docs/what-happens.md)),
  with the firmware for its chip. [`docs/adding-a-device.md`](../../docs/adding-a-device.md)
  says how a device is added.
