# Adopting a device into Home Assistant

This guide is for any device the tool has converted to ESPHome. Home Assistant's
ESPHome builder finds the device on your network and offers to adopt it - but
not an S61, which you add to the builder by hand
([how](../devices/sonoff-s61/esphome.md#adopted-into-home-assistant)) until its
firmware is built on a LibreTiny with two fixes to its mDNS. If you
accept, the builder writes a short config for your device, with its name and your
Wi-Fi details. It adds no API key, as this project's ESPHome has none: Home
Assistant connects without one, and you can add one yourself
([Customising the config](#customising-the-config)). Everything else comes from
this project's config for your kind of device:

```yaml
packages:
  liberator.sonoff-s60: github://adamsthws/firmware-liberator/devices/sonoff-s60/esphome.yaml@v2.3.0
```

From then on you update the device from the builder. The tool does not update an
adopted device: it is your build now, and this project's would take away what you
changed and any key you added. It says so, and how to go back, if you run it on
one ([Changing firmware later](what-happens.md#changing-firmware-later)).

## Config versions are pinned

The `@v2.3.0` is the release of the config your device uses: the one its firmware
came from. A published release cannot change, so your device gets the same config
every time you build it, whatever changes in this project later. "Update all" in
the builder rebuilds that same config with the newer ESPHome it is offering.

## Taking a fix

Read what changed in [CHANGELOG.md](../CHANGELOG.md), change the `@v2.3.0` to
the newer release, and install.

A config can run code on the computer that builds it, so choosing a newer release
means trusting it with that computer as well as your device.

## Going back to this project's firmware

To stop using the builder for a device, run the tool with `--replace-own-build`. It
installs this project's ESPHome over your build, after telling you what you lose
and asking you to confirm.

You lose any changes in your config, and the device's API key if you gave it one.
If the device has a key, the tool asks for it, or you can give it with
`--esphome-api-key`; afterwards remove the device from Home Assistant and add it
again. Without a key, Home Assistant carries on with the device by itself. Either
way, delete its config from the builder. The tool can then update the device
again.

If you renamed the relay, it goes back to how it was before you renamed it, because
ESPHome saves a relay's state under its name. That may switch whatever the device
controls, so disconnect anything that should not be switched.

## Using your own config instead

Download your device's `esphome.yaml` from the release you are on (it is in
`devices/<device>/`). Save it in a folder beside your device's config, such as
`common/`, and point the `packages:` line at your copy:

```yaml
packages:
  liberator.sonoff-s60: !include common/sonoff-s60.yaml
```

Download the `devices/shared-esphome/` folder from the same release too, which
every device's config shares, and save it as `shared-esphome/` beside your
device's config, not in `common/`: your copy includes its files from the folder
above its own, as `../shared-esphome/base.yaml` and the rest.

The builder then downloads nothing from this project, and the copy is yours to
change.

## Customising the config

The config the builder wrote for your device is yours to edit. Anything you add
to it replaces the same setting in this project's config, and everything else
stays as it was. This example is for an S60, with four changes added: how often
its meter readings and energy are sent, in `substitutions:`, and three at the
end. That first needs the config from release 4.0.0 on: on 2.3.0, as here, it
changes nothing until you change the `@v2.3.0` to 4.0.0 or later.

```yaml
substitutions:
  name: esphome-abcdef
  friendly_name: esphome abcdef
  meter_report_interval: 30s
  energy_report_interval: 300s
packages:
  liberator.sonoff-s60: github://adamsthws/firmware-liberator/devices/sonoff-s60/esphome.yaml@v2.3.0
esphome:
  name: ${name}
  name_add_mac_suffix: false
  friendly_name: ${friendly_name}
api:
  encryption:
    key: "your device's own key"
wifi:
  ssid: !secret wifi_ssid
  password: !secret wifi_password
  # Added: a fixed address
  manual_ip:
    static_ip: 192.168.99.60
    gateway: 192.168.99.1
    subnet: 255.255.255.0
# Added: fewer log lines
logger:
  level: WARN
# Added: the relay's name
switch:
  - id: !extend relay
    name: "Lamp"
```

- **In a section**, such as `wifi:` or `logger:`, write only the settings you
  want to change.
- **In a list**, such as `switch:` or `sensor:`, use `!extend` with the `id` of
  the item you want to change. You will find the `id` in your device's
  `esphome.yaml`. Without `!extend`, ESPHome treats it as a new item and shows
  an error.
- **What a relay does when the power comes back** is its power-on state, a
  setting in Home Assistant (`Relay power-on state`), not its `restore_mode`:
  the project's config sets that, and one you add is overridden as the device
  starts.
- **`substitutions:`** sets your device's name, and how often a meter's
  readings are sent ([below](#sending-meter-readings-less-often)). The project's
  config uses no other substitutions, so you cannot change its other settings
  with them.

### Sending meter readings less often

Every device with a meter reads it every 2 seconds (an S61's voltage and
current each every 8, as its meter measures them in turn). Home Assistant
records each reading sent, so sending each one adds 43,200 rows a day for each
of the voltage, current and power. Those readings sit inside the meter's own
entry in the config, where `!extend` cannot reach them, so the config takes
these in your `substitutions:` instead, as the example above sets them. Only a
config from release 4.0.0 on reads them, so on an earlier one change the `@v` in
`packages:` too ([Taking a fix](#taking-a-fix)).

Their defaults, in
[`meter-report.yaml`](../devices/shared-esphome/meter-report.yaml), send a
steady voltage, current or power every 60 or 62 seconds (an S61's voltage and
current, new every 8 seconds, every 64), a change past its delta at once,
every reading for 12 seconds after the relay switches, and the energy every
minute. That is some 1,400 rows a day for each of the voltage, current and
power (an S61's voltage and current: 1,350), and a load switching on or off is
still sent as it happens.

| Substitution | Default | What it does |
|---|---|---|
| `meter_report_interval` | `60s` | How long a voltage, current or power goes unsent: the first reading once this long has passed since the last one it sent. A change a delta sends in between does not start it again. The power factor sent is the average over it. Readings come every 2 seconds, so `60s` sends one every 60 or 62 seconds, and `59900ms` one every 60. |
| `power_report_delta` | `"5"` | A power that has moved further than this from the last one a delta sent is sent at once, in W (VA and var for apparent and reactive power). |
| `power_report_floor` | `"3"` | A power under this is sent as 0, in W (VA and var for apparent and reactive power); `"0"` turns it off. Under a few watts a meter reads in jumps and flickers to exactly 0, so a small load would show as a string of small readings and zeros. The overload and the energy still use the real reading. The current is not floored. |
| `current_report_delta` | `"0.02"` | The same for a current, in A. |
| `voltage_report_delta` | `"2"` | The same for the voltage, in V. |
| `energy_report_interval` | `60s` | How often `Energy` and the daily, monthly, yearly and total energy are sent. The totals still count every reading, so a restart loses none not yet sent. `Energy` is sent with the first 2-second reading once this has passed: every 60 or 62 seconds. |

The floor is applied before a delta or the interval sees the power, so a load
under it stays at 0 and adds no rows beyond the interval's, and a load rising
past it is sent as soon as it is more than `power_report_delta` from 0. It is
3 W, as many ESPHome configs set it, above the readings a meter gives for
a load of a watt or two (the S61's smallest, two pulses, is 1.4 W). If you want
every small reading, set `power_report_floor: "0"`.

The screen of a POW Elite or POWCT shows the same power Home Assistant shows,
so it shows 0 under the floor too; with the floor at `"0"` it shows small loads.

To get every 2-second reading back, set `meter_report_interval: 1s`, under the
meter's 2 seconds, `power_report_floor: "0"`, and `power_report_delta`,
`current_report_delta` and `voltage_report_delta` each to `"1e9"`, which turns
a delta off: no meter reaches a change that large.

A delta of `"0"` sends every change, which is every reading, as the last digits
of a real reading change each time. Raise the deltas, or the interval, to send
less: with only `meter_report_interval: 30s` set, a steady load sends each
reading every 30 or 32 seconds, and a change past a delta still goes at once.
A change smaller than a delta waits for the interval, except right after the
relay switches: a switch is sent at once, and so is every reading for the 8
seconds after it. That catches what a delta cannot: a load switching off often
gives one small last reading (3.3 W, say) before the 0 W, and the 0 W is within
5 W of it; and a lamp of under 5 W switched on moves under 5 W. Both are shown
within seconds, not up to a minute later. A change smaller than a delta that
no switch caused, such as a standby load drifting by 1 W, waits for the
interval. The deltas are in watts, amps and volts, not a percentage, because
a standby load's readings jump about by a larger share of themselves than
they move
([what a real S60 read](../devices/sonoff-s60/esphome.md#a-standby-load-on-a-real-s60)).
Each reading sent is one the meter gave, never an average over the interval,
and stays within twice its delta of the meter's last.

The overload switches the relay off on every 2-second reading (on an S60 or
POW Elite, the average of the meter's readings over those 2 seconds), sent or
not, so these settings do not delay it. A POWCT or Dual R3, whose meter counts
no energy of its own, works its energy out from every 2-second reading of the
power too, sent or not, so its energy is the same at any interval. The
apparent power, reactive power and power factor an adopted device works out are
the one exception: they are worked out from the voltage, current and power as
sent, so a load changing by less than a delta, other than by a switch, is seen
by them up to an interval late.
Every entity keeps its name, so Home Assistant keeps its history.

Your changes stay when you move to a newer release. If one of them refers to
something that release no longer has, the builder shows an error.

A device adopted before 2.3.0 has a full copy of the config, which stays as it is
until you change it. To switch to the short config above, keep the name and key
from your copy, use your device's folder under [devices/](../devices/) in the
`packages:` line, and add only the settings you changed in your copy.
