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
its meter readings are sent, in `substitutions:`, and three at the end. That
first needs the config from release 4.0.0 on: on 2.3.0, as here, it changes
nothing until you change the `@v2.3.0` to 4.0.0 or later.

```yaml
substitutions:
  name: esphome-abcdef
  friendly_name: esphome abcdef
  meter_report_interval: 30s
  power_report_delta: "5"
  current_report_delta: "0.05"
  voltage_report_delta: "2"
  energy_report_interval: 60s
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

A device with a meter sends its voltage, current and power each time the meter
gives them, every second or every few seconds, whether or not they changed, and
Home Assistant records each: hundreds of thousands of rows a day for one device.
Those readings sit inside the meter's own entry in the config, where `!extend`
cannot reach them, so the config takes these in your `substitutions:` instead,
as the example above sets them. Only a config from release 4.0.0 on reads them,
so on an earlier one change the `@v` in `packages:` too
([Taking a fix](#taking-a-fix)). Their defaults, in
[`meter-report.yaml`](../devices/shared-esphome/meter-report.yaml), send what
was sent before, but a POWCT's `Energy`: every 6 seconds where it was every 2.

| Substitution | What it does |
|---|---|
| `meter_report_interval` | The longest a voltage, current or power goes unsent: once this long has passed since the last reading sent, the next is sent. The power factor sent is the average over it. |
| `power_report_delta` | A power that has moved further than this from the last one sent is sent at once, in W (VA and var for apparent and reactive power). `"0"` sends every change. |
| `current_report_delta` | The same for a current, in A. |
| `voltage_report_delta` | The same for the voltage, in V. |
| `energy_report_interval` | How often `Energy` and the daily, monthly, yearly and total energy are sent. The totals still count every reading, so a restart loses none not yet sent. `Energy` is sent no more often than the meter gives it: every 5 seconds, or with each power reading on a POWCT or Dual R3. |

With the example's settings, a steady load sends each reading every 30 seconds,
and a load switching on or off is still sent at once. Each reading sent is one
the meter gave, never an average over the interval, and stays within twice its
delta of the meter's last. The overload switches the relay off on every reading
the meter gives, sent or not, so these settings do not delay it. A POWCT or Dual
R3, whose meter counts no energy of its own, works its energy out from the power
as sent: with a power delta set, it can stray by up to twice the delta in Wh for
each hour, though a load that only wanders either side of a reading evens out.
Every entity keeps its name, so Home Assistant keeps its history.

Your changes stay when you move to a newer release. If one of them refers to
something that release no longer has, the builder shows an error.

A device adopted before 2.3.0 has a full copy of the config, which stays as it is
until you change it. To switch to the short config above, keep the name and key
from your copy, use your device's folder under [devices/](../devices/) in the
`packages:` line, and add only the settings you changed in your copy.
