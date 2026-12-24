# Sonoff iFan04

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-ifan04.json)](README.md)

## Where it stops

The device eWeLink calls `IFAN04` reports Sonoff's firmware `PSF-BFB-GL`, a
build of its own (`FWFAN-FB85`), of which eWeLink offers it 3.6.1. The tool
takes it the S20's way: its routes to Tasmota and to ESPHome, and back to
Sonoff's firmware, are the [S20's](../sonoff-s20/README.md#where-it-stops),
with this device's own template and ESPHome. No real one has been converted,
and of real ones only a first stage has been sent in.

**Know this first:**

- **Switch the fan and the light off before you start**, and do not count on
  either while the tool works, a readout included. In the emulator a fan that
  was on [ran on at its speed](research.md#the-pins-while-the-tool-works)
  through a whole readout, with nothing to switch it off but the power until
  Sonoff's firmware was back.
- **Timers and schedules set in eWeLink stop** with Sonoff's firmware when the
  device is converted, and so do eWeLink's scenes that use it.
- **Its remote is expected to go on working** after a conversion, with no
  pairing again: a second chip keeps it, and the tool changes nothing it keeps.
  That was not tried with a remote ([more](#its-remote)).
- **The light may not come on with a wall switch any more.** Sonoff's firmware,
  as it comes, lights it each time the power comes on; Tasmota and ESPHome put
  it back as it last was ([how to have it lit](#when-the-power-comes-on)).

**Its fan's relays are driven as Sonoff's firmware drives them**, which was
read from Sonoff's own app and seen on its pins in the emulator: this project's
ESPHome step for step, and Tasmota at each speed but for one case that
[leaves a relay on that Sonoff's lets go](#its-speeds).

**A readout is wanted**, and leaves the device on Sonoff's firmware
([`docs/readouts.md`](../../docs/readouts.md)): the tool's installer goes into
the device's spare app slot through Sonoff's own updater, as Sonoff's updates
do, reads the whole flash, checks the device will start its Sonoff firmware
next (choosing it again where it would not), and restarts it into it, settings
and pairing kept. The copy sent in has the Wi-Fi, the eWeLink identity and the
MACs taken out, as the S20's has, and all of it is erased but its firmware, the
settings the tool knows and the chip's own parameters, as that firmware has
code to keep a Wi-Fi password in clear
([why](../../docs/espressif-research.md#the-ifan04s-build)). **It holds no code
of your remote**: the second chip keeps that itself.

That was shown in the emulator ([how](research.md#in-the-emulator)), on a test
copy that is not an iFan04's own flash: the 3.6.1 eWeLink offers an `IFAN04`,
on the S26R2's published flash, with its account at the stub naming its product
`IFAN04`; and again with the 3.5.0 of a real iFan04-H. There it also went to
Tasmota and to ESPHome and back from each. The 3.6.0 a real one reports was not
found published, and was not run. The emulator does not show the device's
hardware: its relays, its capacitors, its second chip or a motor.

## The device

A ceiling fan and light controller, which goes in the fan's canopy: the light
on one relay, the fan on three, which give it three speeds, a buzzer, and a
433 MHz remote, the RM433. Its Sonoff firmware is started by Sonoff's boot.bin
rather than a partition table, as the S20's
([how its update works](../../docs/espressif-research.md#the-update-path)).

It is sold as the **iFan04-L**, for 100 to 120 V, and the **iFan04-H**, for 220
to 240 V. They differ in their capacitors, by
[Blakadder's pages](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_iFan04-H).
No source shows eWeLink telling them apart, so neither does the tool: Sonoff's
one app drives both alike, and so does what the tool installs.

| | |
|---|---|
| Chip | ESP8285, as [an owner's Tasmota](https://github.com/arendst/Tasmota/discussions/16402) says of an iFan04-H |
| Firmware name | none: an ESP8266 update file has no wrapper |
| Flash | 1 MB, inside the chip |
| Stock model | `PSF-BFB-GL`, which FlashDumps names for the iFan03 too: only eWeLink's product model says a device is an iFan04 |
| Product models | `IFAN04` |
| Light | GPIO9 (relay 1), on while the pin is low |
| Fan | GPIO14, GPIO12 and GPIO15 (relays 2 to 4), through one capacitor, through another, and directly |
| Rating | light 3 A at most, fan 2 A, by [Itead's page](https://itead.cc/product/sonoff-ifan03-wi-fi-ceiling-fan-and-light-controller/); on an iFan04-L it gives the light 150 W of LED or 360 W of filament lamps, and on an iFan04-H no such figure (read 24 December 2026) |
| Buzzer | GPIO10, sounding while the pin is low |
| Remote | a second chip, on the serial line: GPIO1 (out) and GPIO3 (in), 9600 baud |
| Status LED | GPIO13, inverted |
| Button | GPIO0 |

Pins from the iFan04-L and iFan04-H templates in
[Tasmota 16.0.0's TEMPLATES.md](https://github.com/arendst/Tasmota/blob/v16.0.0/TEMPLATES.md),
which are the same, on Tasmota's own iFan03 module (`"BASE":71`). Blakadder's
pages have the same in Tasmota's older numbering. The Tasmota template in
[`kinds.py`](../../tools/autoflash/kinds.py) is that template whole, under the
name the tool gives it; the kinds' test holds it to Tasmota's. Sonoff's own app
drives those pins so in the emulator
([more](research.md#its-pins)). None was checked on a real one by this project.

### Its speeds

Each speed is a set of relays. Relay 4 puts the motor straight on the mains;
relays 2 and 3 each do it through a capacitor, which slows it:

| Speed | Relay 2 | Relay 3 | Relay 4 |
|---|---|---|---|
| Off | off | off | off |
| 1 | on | off | off |
| 2 | on | on | off |
| 3 | off | off | on |

**From a stop, the fan runs at speed 2 for 5 seconds first**, whatever speed you
ask for, on Sonoff's firmware and on both of these: that is how it starts
turning. **Tasmota leaves that out as the power comes on**: it puts the relays
straight back as they were, so a fan last at speed 1 starts on relay 2 alone,
where Sonoff's firmware and this project's ESPHome never start it so
([how to have it stay off instead](#when-the-power-comes-on)). Going to or from
speed 3 takes about half a second, with a capacitor's relay on beside relay 4
meanwhile.

- **ESPHome** does each of those steps as Sonoff's firmware does, and nothing in
  it can switch one of the three relays alone.
- **Tasmota** has the same relays on at each speed, with one exception: set to 3
  straight from 1, its 16.0.0 leaves relay 2 on beside relay 4 until the next
  change. The fan runs at full speed all the same, through relay 4, and Sonoff's
  firmware has the same two on for half a second there. That it does no harm is
  inferred, not tried. A power cut then brings the same two back. Set 2 first,
  or off, and it does not happen.
- **On Tasmota, set the fan with `FanSpeed` alone**, never with `Power2`,
  `Power3` or `Power4`: those switch one relay each, in combinations Sonoff's
  firmware never leaves on.

**On an iFan04-H, speed 2 may be nearly as fast as 3.** Its owners say so in
[Tasmota's discussion](https://github.com/arendst/Tasmota/discussions/16402),
and Tasmota has a setting for them (`Option_A8` on a free pin) that puts relay 3
on alone at speed 2. The tool does not set it, as Sonoff's firmware never leaves
that relay on alone ([more](research.md#its-speeds-by-source)). If you do,
that is your own choice for your own motor.

### Its remote

The second chip hears the RM433 and keeps which remotes it has learnt itself; it
tells the ESP8285 only which button was pressed. The tool never changes what that
chip keeps, so a remote paired before is expected to work after. Text does reach
that chip's line during a conversion, from the installer's log and from Tasmota's
until it has its template. That it does no harm is inferred, not tried
([why](research.md#the-remote-and-the-second-chip)). In the emulator, given what
that chip says for a button:

| Button | Tasmota | ESPHome |
|---|---|---|
| Fan off, low, medium, high | the fan set so | the fan set so, with a beep |
| Light | the light switched over | the light switched over |
| Buzzer | the beep turned on or off (`SetOption67`), off to begin with | the beep turned on or off (`Buzzer`), on to begin with |

Not every button was tried: on Tasmota high alone, on ESPHome all but fan off and
medium. The rest is what Tasmota's driver and the config do. No remote was used.
To pair one, its owners switch the power off and on and press a button of the
remote within 5 seconds, by
[one's notes](https://github.com/rh1rich/esphome-ifan04/blob/6f7fd9466384accba6b3227c7aac5cf8627a4e11/README.md),
whatever the ESP8285 runs. The remote's Wi-Fi button does nothing on either
firmware.

### When the power comes on

As it comes, Sonoff's firmware has the light on and the fan off each time the
power comes on: with a wall switch in front of the device, that switch lights
it. After a conversion both are as they last were. To have the light come on:

- **ESPHome:** set `Relay power-on state` to `On`, and `Fan power-on state` to
  `Off` if the fan should stay off.
- **Tasmota:** in its console, type these three, the first two as
  [Blakadder's page for the iFan03](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_ifan03)
  gives them:

  ```text
  PowerOnState 0
  Rule1 on power1#boot do backlog fanspeed 0; power1 1 endon
  Rule1 1
  ```

  The light then comes on with the power and the fan stays off, seen in the
  emulator. It takes all three: with the rule alone, the fan was started as it
  last was for about half a second, then switched off. `PowerOnState 0` alone
  leaves both off. Keep to `Rule1` or `Rule2`, as the tool keeps the device's
  Sonoff identity in `Rule3`.

**On Tasmota a fan that was on starts again without its 5 seconds at speed 2**, as
it left off: relay 2 alone at speed 1, or relays 2 and 4 where it was set
[from 1 straight to 3](#its-speeds). Whether a motor starts turning on relay 2
alone was not tried. `PowerOnState 0` keeps it off until you set it.

## Files

- **Tasmota**: the official release, given the template in
  [`tools/autoflash/kinds.py`](../../tools/autoflash/kinds.py): Tasmota's own
  for the iFan04, on its iFan03 module (`TASMOTA_IFAN03`), whose driver gives the
  fan its speeds, hears the remote and keeps Tasmota's log off that chip's line.
  `Power` switches the light; `FanSpeed 0` to `3` sets the fan.
- **ESPHome**: [`esphome.yaml`](esphome.yaml), the light as a relay (`Relay`)
  and the fan (`Fan`) with three speeds, each with a power-on state and a
  countdown, and the remote, built on Arduino's core into one image, eboot then
  the app, which the installer writes raw as on the S20. Its flash mode is DOUT,
  as Sonoff's own boot.bin on a real iFan04-H is set. What it reports, and where
  it sits in the flash, in [`esphome.md`](esphome.md).
- **Flash layout**: Sonoff's 1 MB one under boot.bin, two app slots of
  512 KB, as the S20's; the tool reads where each part is from the device
  (`LAYOUTS` in
  [`tools/autoflash/routes/esp8266/images.py`](../../tools/autoflash/routes/esp8266/images.py)).
- **Calibration**: none, as it has no meter.
- **Back to Sonoff** (`--firmware sonoff` on a device the tool converted):
  the installer writes back the backup the tool took first, the device's
  whole flash; with no backup, Sonoff's firmware as eWeLink offers it, with
  the identity the device keeps, as on the S20
  ([`routes/esp8266/sonoff.py`](../../tools/autoflash/routes/esp8266/sonoff.py)).
- **How it is converted**: through this tool's installer, on the ESP8266's
  own route
  ([`tools/autoflash/routes/esp8266/`](../../tools/autoflash/routes/esp8266/__init__.py)).
  [`docs/adding-a-device.md`](../../docs/adding-a-device.md) says how a device
  is added.
- **Research**: what was found out about it, in [`research.md`](research.md).
