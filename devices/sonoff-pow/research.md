# Sonoff POW: research

What was found out about the first POW, the device eWeLink calls `POW`
(December 2026). It is not converted, nor read out in full: nothing here has
been seen on a real one. What every ESP8266 Sonoff shares is in
[espressif-research.md](../../docs/espressif-research.md).

## Its Sonoff firmware

A first stage sent in shows a POW whose firmware calls itself `PSC-B01-GL`,
offered 2.6.1 of the build `FWSW-01P`, which FlashDumps publishes
([the files](../../docs/espressif-research.md#the-pows-build)). No other
version of that build was found published, nor a whole flash of a first POW.
(FlashDumps' `ESP8266_WS_04H1-aka-_Sonoff_POW_R2.bin` is the POW R2's, another
build, `FWSW-01P76` 3.5.0, with the encrypted stores.)

It is an `ea` image as the other ESP8266 Sonoffs' are, on NONOS SDK
2.2.0(f28eaf2), and names no model: `PSC-B01-GL` is only in the device's own
settings. It keeps those in
[Sonoff's earlier record](../../docs/espressif-research.md#sonoffs-earlier-record-esp8266),
in clear, which neither this tool nor its installer reads. Unlike the S20's or
the BASICR2's, a POW cannot be updated past it: 2.6.1 is what eWeLink offers.

What it keeps besides, read from its code (user1, disassembled as
[espressif-research.md](../../docs/espressif-research.md#tools-and-methods)
says):

- **The [chip seal](../../docs/espressif-research.md#the-chip-seal-esp8266)**
  is the later firmware's, checked as it starts (`0x40230a6c`): with one made
  for another flash chip, the emulated device restarted after `factory?` at
  every start.
- **Its meter's record**: 20 bytes at 0x7C000 or 0x7D000, 0x7E000 saying which.
  Two numbers, `A` and `B`, then three words, one of them the relay's last
  state. The app's own values are `A` 11.34 and `B` 0; `AT+PARAM_A=` and
  `AT+PARAM_B=` set them over the serial line, in the factory's mode. Whether
  Itead set them for each device is not known.
- **An energy history above the first megabyte**: records in the sectors from
  0x100000 on (its code at `0x4023ebac`).

## Its flash is larger than its schematic says

In the emulator 2.6.1 wrote its history at 0x105000, 0x109000 and 0x10B000. On
a 1 MB flash it did not stay up: it came online, then a loop over the
history's dates never ended and the SDK's watchdog restarted it, every start.
On a 2 MB one it stayed online for the 3.5 minutes watched. So a real POW
on 2.6.1 has a flash chip larger than 1 MB (inferred), though Itead's
schematic names a `25Q80`, a 1 MB part. Every ESP8266 device this tool knows
has 1 MB, and its installer is built for that. Which size the POW's boot
header names is not known; [the POW R2's public flash](../sonoff-powr2/research.md#its-flash)
names a 4 MB map.

## Its board

From [Itead's schematic](http://web.archive.org/web/20201020005821/https://www.itead.cc/wiki/images/5/52/Sonoff_POW_Schematic.pdf),
as the Wayback Machine holds it (Itead's own wiki did not answer on 24
December 2026):

| Pin | What |
|---|---|
| GPIO0 | the button |
| GPIO5 | the meter's SEL, through an inverting transistor |
| GPIO12 | the relay, and the red LED |
| GPIO13 | the meter's CF1 (voltage or current) |
| GPIO14 | the meter's CF (power) |
| GPIO15 | a second LED, lit when high |

The chip is an ESP8266, the meter an HLW8012 with a 0.001 Ω shunt and a 2351:1
divider. **The low-voltage side's ground is tied to the live wire**, so the
board is never to be touched, nor a serial adapter connected, with the mains
on. [Blakadder's page](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_Pow)
says the same, and cites Itead's recall of 1 March 2017 of units made in
December 2016 and January 2017.

[Tasmota 16.0.0's template](https://github.com/arendst/Tasmota/blob/v16.0.0/TEMPLATES.md)
has the same pins:
`{"NAME":"Sonoff Pow","GPIO":[32,0,0,0,0,2592,0,0,224,2656,2688,288,0,0],"FLAG":0,"BASE":6}`.
[ESPHome's page](https://github.com/esphome/esphome-devices/tree/a0dbbccd6f601c92c17ccdc2af97a0bb829eec94)
(`Sonoff-POW-R1`) does too, but gives the LED on GPIO15 as inverted, against
the schematic. The S20's template would make GPIO13 an LED: a POW taken for an
S20 would lose its voltage and current.

## Its meter

2.6.1 measures power alone. It drives GPIO12 and GPIO15 and takes an interrupt
on GPIO0 and GPIO14; GPIO5 and GPIO13 it touches only on its factory's test
commands. It reports the power as text, in watts (`"power":"56"`), with
`oneKwh` and `hundredDaysKwh`, and no voltage or current.

In the emulator, 5 pulses a second on GPIO14 were reported as 56 W: 11.34 W
for each hertz, its `A`. By their defaults Tasmota takes 12.53 W for each hertz
and ESPHome 10.34, so the three disagree by about ten per cent on the same
pulses until calibrated.

## In the emulator

Tried on 24 December 2026 on a 2 MB test flash: the S26R2's public one with
2.6.1 in user1, and the settings record made from the firmware's code, as no
POW's flash is public. (The public flashes of other Sonoffs on 1.6.0 to 3.0.1,
found after, are laid out as that record was.)

- It joined the home Wi-Fi the record named, registered at the stub as
  `PSC-B01-GL` 2.6.1, stayed up and reported its power.
- On a 1 MB test flash, as `esp8266-emu.sh flash --model PSC-B01-GL` builds
  it, it registered with its record's id, key and model, and again 47 seconds
  later, as one that [does not stay up](#its-flash-is-larger-than-its-schematic-says).
- With 0x7C000 to 0x7EFFF erased as it started, it wrote its meter's record with
  `A` and `B` still erased bytes, which are no number: it does not put its own
  11.34 and 0 there. A test of its power needs both written first.
- Sonoff's updater took this tool's installer into user2 and started it. The
  installer found no Wi-Fi it could read, and raised its own network. The
  run was stopped there.

## Questions still open

- A real POW's flash: its size, the size its boot header names, its boot.bin,
  and whether `A` and `B` differ from 11.34 and 0.
- Whether its flash is laid out as the POW R2's, on which the tool's installer
  [could not put Sonoff's firmware back](../sonoff-powr2/research.md#in-the-emulator).
- What an HLW8012's real pulses read as on each firmware: the emulator was
  given a few a second, not a board's hundreds for the voltage.
- Versions of `FWSW-01P` before 2.6.1: people name
  [2.0.2 and 2.0.4](https://github.com/mirko/SonOTA/wiki) on a POW, and none is
  published.
