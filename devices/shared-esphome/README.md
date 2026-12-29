# What every device's ESPHome shares

Each device's `esphome.yaml` holds only what is its own: its pins, its meter,
its buttons, its display. Everything a device has because it is a device of
this project, or because it has a relay or a meter, is here, and each config
includes it under `packages:`. A change here reaches every device at once, and
a device added later gets all of it by including the same files.

| File | What it gives | Included |
|---|---|---|
| [`base.yaml`](base.yaml) | The API (with `autoflash_wifi`), updates, the web page, Wi-Fi (kept awake: `power_save_mode: none`) and the device's own network, the clock, the `WiFi Signal` sensor, and the network it started on saved so that it stays | by every device |
| [`wifi-esp32.yaml`](wifi-esp32.yaml) | The network to start on, from the placeholders the conversion tool writes into the image | by every Espressif device |
| [`wifi-bk72xx.yaml`](wifi-bk72xx.yaml) | The network to start on, from the stock firmware's store, read with [`ef40.h`](ef40.h) | by every Beken device |
| [`relay.yaml`](relay.yaml) | A relay's power-on state (`Off`, `On`, `Last state`), its state written to flash as it switches, and its countdown | once for each relay |
| [`inching.yaml`](inching.yaml) | A relay's inching: the time after which it switches itself back, and which way (`Turn off` or `Turn on`) | once for each relay of an ESP32 or Beken device whose Sonoff firmware is known to keep it (`inching` in `tools/autoflash/kinds.py`) |
| [`inching-store.yaml`](inching-store.yaml) | One saved value for every relay's inching and the interlock, as an ESP8266 has room for no more beside the device's Sonoff identity | once by each ESP8266 device whose Sonoff firmware is known to keep inching |
| [`inching-packed.yaml`](inching-packed.yaml) | A relay's inching kept there: the time after which it switches itself off | once for each relay of such a device |
| [`interlock.yaml`](interlock.yaml) | `Interlock`, only one relay on at a time, kept there too | once by each device whose Sonoff firmware has it (`interlock` in `tools/autoflash/kinds.py`) |
| [`latching-relay.yaml`](latching-relay.yaml) | A latching relay's two coils, each pulsed in one call that an update cannot come between, never both on | once by each device converted with such a relay |
| [`pull-in-relay.yaml`](pull-in-relay.yaml) | A relay whose coil two pins drive: pulled in by one, held by the other, in the steps of Sonoff's firmware, taken in one call that an update cannot come between, so that the pull-in pin is never left on | once by each device whose Sonoff firmware works its relay so (`pull_in` in `tools/beken/emulator/board.py`) |
| [`dry-contact.yaml`](dry-contact.yaml) | A dry contact that follows the relay, as Sonoff's firmware has it, and the setting that separates them | once by each device whose contact Sonoff's firmware switches with its relay (`contact_follows` in `tools/autoflash/kinds.py`) |
| [`fan.yaml`](fan.yaml) | A fan's power-on state, as a relay's (`On` at the speed it last ran at, full speed if it never ran), what it was written to flash as it changes, and its countdown | once for each fan |
| [`meter-report.yaml`](meter-report.yaml) | How often a meter's readings are sent: substitutions for its voltage, current and power and for the files below, which the owner's own config can set, and when a relay of the device last switched (`meter_switched_at`), after which every reading is sent for 12 s | once by each device with a meter |
| [`energy-totals.yaml`](energy-totals.yaml) | A meter's daily, monthly, yearly and total energy, kept through restarts and updates | once for each meter channel |
| [`power-reading.yaml`](power-reading.yaml) | A meter channel's real power, as it reads it, handed over by the power's filters: what the overload, the energy of a meter with none of its own, and the derived readings read | once for each meter channel |
| [`overload.yaml`](overload.yaml) | The relay switched off when its load stays over a threshold the owner sets, written to flash as it is set | once for each meter that measures its relay's own load |
| [`derived-power.yaml`](derived-power.yaml) | A meter's apparent power, reactive power and power factor, worked out every 2 s from its voltage, current and power | once for each meter channel |

What each file takes, in `vars:`, is at its top. The S60's config shows them
all in use:

```yaml
packages:
  base: !include ../shared-esphome/base.yaml
  wifi: !include ../shared-esphome/wifi-esp32.yaml
  relay: !include {file: ../shared-esphome/relay.yaml, vars: {relay: relay, name: "Relay", default: "true", countdown: "Countdown"}}
  inching: !include {file: ../shared-esphome/inching.yaml, vars: {relay: relay, name: "Relay", held: "id(overload_held).state"}}
  meter_report: !include ../shared-esphome/meter-report.yaml
  energy: !include {file: ../shared-esphome/energy-totals.yaml, vars: {energy: energy, id_end: "", name_end: ""}}
  power_reading: !include {file: ../shared-esphome/power-reading.yaml, vars: {id_end: ""}}
  overload: !include {file: ../shared-esphome/overload.yaml, vars: {relay: relay, id_end: "", name_end: "", max: "4000", default: "3500"}}
  derived: !include {file: ../shared-esphome/derived-power.yaml, vars: {voltage: voltage, current: current, id_end: "", name_end: ""}}
```

A meter whose voltage, current and power are each averaged over 2 s, as a
CSE7766's are, hands each of its readings to `derived-power.yaml` before they
are averaged, as the S60's and POW Elite's do: its voltage's and power's
filters set `id(derived_frame)[0]` and `[1]`, and its current's, the meter's
last, runs `id(derived_reading).execute(i)`. ESPHome starts each average at a
moment of its own, and worked out from the three averages, a load that changes
within them would read as reactive. Any other meter's last readings are taken
as they are, once each is new.

Every meter is read every 2 s, so that every device behaves alike: a CSE7766,
which gives twenty readings a second, as an average over 2 s; a CSE7761,
BL0937 or HLW8012, asked every 2 s (`update_interval: 2s`). A BL0937 or HLW8012
measures its voltage and its current in turn, skipping the first reading after each
switch, so on the S61 and the first POW each of those is new every 8 s. 2 s is
the rate every meter here manages; `meter-report.yaml` says how often the
readings are then sent.

Every metering channel includes `power-reading.yaml`: an internal template
sensor, `power_reading` (`power_reading_1`, `_2`), with no name, that the
power's filters publish each reading to with a lambda, after any calibration
and average and before the filters below. It is the channel's real power, as
the meter gives it, and every part that needs the power reads it: the
overload's threshold test (`overload.yaml`), the energy of a meter that gives
none of its own, and the derived readings of a meter that does not hand over
each reading (`derived-power.yaml`). None reads the power as sent, which is 0
under the floor, and none keeps a handover of its own.

Each voltage, current and power a meter's platform gives ends its filters with
the one `meter-report.yaml` names, after any calibration and averaging: sent at
once on a change past its delta, else once its interval has passed (a minute),
and always for 12 s after a relay of the device switches: a third branch sends
each reading while `millis() - meter_switched_at` is under the window. Each
relay switch of a device with a meter sets `meter_switched_at`, in its own
`on_state`, not through `relay.yaml`, which a device with no meter also
includes and which has no such global to set. They are
nested in the platform, where neither `!extend` nor a shared file can reach
them, so each device's config holds the filter itself.

A power's filters put one more just before that: a lambda that sends a power
under `power_report_floor` (3 W) as 0, after the handover to `power_reading`,
so the overload, the energy and the derived readings see the real reading, and
before the delta and the interval, so they see the value sent. Between the handover and
the floor the first POW's has an average of five readings: its HLW8012's pulses are worth
5.2 W each in 2 s, so one more or less would be sent as a change. The apparent and
reactive power of `derived-power.yaml` have it too; a current and a voltage
do not. The screen of a POW Elite or POWCT shows the power as sent, so it too
shows 0 under the floor.

A POWCT or Dual R3 has no energy of its own: its `integration` sensor adds up
`power_reading` (`power_reading_1`, `_2`), so the energy counts every reading
however seldom the power is sent. Each such device's own config holds the
integration, as it does its power's filters.

A meter's own energy sensor has no name: `energy-totals.yaml` counts each of
its readings into the totals, and sends a copy of it, named `Energy` (or
`Energy 1`, `Energy 2`), every `energy_report_interval`. Were the meter's own
held back to be sent, the totals would lose what it had counted since the
last one sent whenever the device restarts.

On an ESP8266 each value saved takes room the device's Sonoff identity shares
(`esphome_saved_words` in
[`kinds.py`](../../tools/autoflash/kinds.py)), and the four totals and their
date take 14 of its words. A config with too little room left leaves the
yearly total out, which gives back three: its own text takes the sensor away
and has the value behind it, which `energy-totals.yaml` still adds to, start
from 0 at each start. Home Assistant can work a year's energy out from the total.

```yaml
globals:
  - id: !extend energy_yearly_wh
    restore_value: false

sensor:
  - id: !remove energy_yearly
```

`inching.yaml` runs one script for each relay, from its `on_state` and as either
setting changes: it waits the time and switches the relay back, unless the relay
is where inching leaves it, and each run ends the one before. `held` is how a
relay its overload has just switched off is not brought back on: the overload
switches it off while its `overload_held` sensor is on, in the call that runs the
script, so the script sees it. The devices without it have no comment saying so,
as a comment changes a config's fingerprint and asks for a new build.

On an ESP8266 its two settings would take four words for each relay, too many beside
the device's Sonoff identity where there are three relays or more. So there
`inching-store.yaml` keeps every relay's time, 15 bits each, and interlock's one bit
in a single value, three words of eight bytes or, for a device with one relay, two of
four. The value is written to flash as a setting is changed and at no other time.
There is no direction: Sonoff's firmware for those devices has none, and there is no
room for one. A relay's `slot` in `inching-packed.yaml` is which 15 bits are its, so it
must not change once released, nor how the bits are used. The tool gives each relay the
time it had on Sonoff's firmware, and holds the same steps
([`inching.py`](../../tools/autoflash/inching.py), `packed`), so change them together.

`interlock.yaml` turns the gpio switches' own `interlock:` on and off: each relay's
switch names every relay in it, and `interlock_wait_time`, in the device's config.
Its `group` is the relays in C++, as a list cannot come from a package's variable.
ESPHome's own interlock waits only after it has turned a relay off itself, so one
turned on just after another was turned off, or while a third waits, came on at once,
within a twentieth of a millisecond in the emulator. `interlock_rest`, a switch
nobody sees, is one more for each relay to keep off: on from when any goes off until
the wait is over, so that the next always waits.

A device with two channels, as the Dual R3, includes a meter's files once for
each, with `id_end: "_1"` and `name_end: " 1"`, then `"_2"` and `" 2"`. A device a
file does not apply to says why beside its includes, as the POWCT's does for
overload: its clamp measures a circuit of its own, not the relay's load. Its
derived readings are of that circuit, as its power is, so it has those.

Home Assistant fetches this folder with a device's config when it adopts the
device, as the config's `../shared-esphome/` names it. If you keep a copy of a
device's config yourself, keep a copy of this folder with it
([how](../../docs/home-assistant-adoption.md#using-your-own-config-instead)).

`tests/repo/test_esphome_shared.py` holds every device's config to this: each
includes what applies to it, and none keeps a copy of its own of what is here.
