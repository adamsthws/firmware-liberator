# Sonoff TH10 R2: research

What was found out about the TH10 R2, the device eWeLink calls `TH10R2`. What
it shares with the TH16 R2 is in [that one's research](../sonoff-th16r2/research.md):
their Sonoff firmware, the published flash both test copies are built on, the
pins, the sensors and auto mode. What it shares with the S20, whose route it
takes, is in [the S20's research](../sonoff-s20/research.md), and what every
ESP8266 Sonoff shares in
[espressif-research.md](../../docs/espressif-research.md).

## What it is

Sources seen (24 December 2026), at the commits
[the TH16 R2's research](../sonoff-th16r2/research.md#what-it-is) names. Those
that give pins, and those that open the device, name the TH10 and the TH16
together, none of them an R2:

- **One template and one page for the two.** Blakadder has one template,
  "Sonoff TH10/TH16", Tasmota's `TEMPLATES.md` one line under that name,
  Tasmota's documentation one page for the TH, and ESPHome one page for the
  TH10 and TH16. So each gives the TH10 the TH16's pins: button GPIO0, relay
  GPIO12, LED GPIO13 inverted, the jack's data GPIO14.
- **The relay is what differs.**
  [Tinkerman's look inside a TH10 and a TH16](https://tinkerman.cat/post/sonoff-th10-th16-sensors-displays-actuators)
  (5 October 2016) says it is the only difference: "Hui Ke HK3FF-DC5V-SHG",
  "rated 10A", in the TH10, a Honfa HF152F-005-1HTQ in the TH16, each driven
  by GPIO12 through a transistor. The jack it describes is both devices'.
- **Its rating.** Blakadder's page: "TH10 has a relay rated to 10 amps and
  TH16 to 16 amps (Input voltage: 90~ 250V AC)". ESPHome's: "10A/16A smart WiFi
  switches".
  [CNX Software](https://www.cnx-software.com/2016/09/19/sonoff-th1016-wifi-relays-support-temperature-and-humidity-probes/)
  (September 2016) names the same relay for the TH10, "up to 10A (2200
  Watts)", and the TH16 "up to 16A (3500 Watts)".
- **Who names the R2.** SonoffLAN, at 5f376c25:
  [its device list](https://github.com/AlexxIT/SonoffLAN/blob/5f376c25c89fcd7cd198d2e4b6fb5bb4a24a2a6c/DEVICES.md)
  has `TH10R2`, UIID 15, on 3.5.0, with the comment "Sonoff TH16", and
  [its code](https://github.com/AlexxIT/SonoffLAN/blob/5f376c25c89fcd7cd198d2e4b6fb5bb4a24a2a6c/custom_components/sonoff/core/ewelink/__init__.py)
  a comment giving `TH10R2` that UIID. Neither gives pins, a relay or a board.
- Not read: Sonoff's own page for the TH10 and TH16, whose address now leads
  to the TH Elite's; Itead's wiki page, where CNX Software says its
  schematics are, which did not answer; and a copy of Sonoff's TH10 manual at
  a dealer's, which refused the fetch.

So no source says what the R2 changed, nor shows the board or the relay of a
device eWeLink calls `TH10R2`. That it is wired as the TH10 is, and that its
relay is rated 10 A, rest on its name; that it has the TH10's and TH16's pins
rests also on the firmware model it reports, which the published flash of one
of them names too.

## Its Sonoff firmware

A first stage sent in shows a `TH10R2` with the firmware model `PSA-BHA-GL`,
on 3.6.3, and eWeLink offering it 3.6.3: the files it offers a `TH16R2`, which
are the ones FlashDumps publishes
([the build](../sonoff-th16r2/research.md#its-sonoff-firmware)). A first stage
gives the model, the version and the file offered, nothing of the board, its
Wi-Fi or the app it runs. SonoffLAN's 3.5.0 is the version of the one earlier
app of this build that is public, in
[the published flash](../sonoff-th16r2/research.md#its-flash).

That firmware runs its auto mode on the device, as
[seen on the TH16 R2's test copy](../sonoff-th16r2/research.md#its-auto-mode).
What was seen there of auto mode, of the sensors on Tasmota and ESPHome, and
of a relay that was on during a readout was not tried again on this device's
own copy: both copies are built from the same flash and the same app, and the two
devices' Tasmota templates and ESPHome configs differ in their names alone.

## In the emulator

The ESP8266 emulator's check (`tools/repo/emulator_check.py sonoff-th10r2`)
builds its test copy with `flash.py --device sonoff-th10r2`: the public flash
of a TH10 or TH16 with the 3.6.3 in user1, its identity made up, its account
at the stub naming the product `TH10R2` and the model `PSA-BHA-GL`, and the
stub offering it both halves of that 3.6.3, as eWeLink offers a TH10R2. Its
`uiid` is -1 there; a real one's 15, by SonoffLAN's list, was not exercised.

Seen on 24 December 2026, the whole check passed on two emulators, its exit
status 0, all ten results passing:

- **The readout.** The tool, run unattended on a computer on the device's
  Wi-Fi, took it as a TH10 R2 (its summary naming it `TH10R2 3.6.3`), read it
  out from Sonoff's 3.6.3 and restarted it into that firmware, which came back
  online at the stub by itself; the readout it kept was whole, and that copy,
  started as it is on the chip it is sealed for, ran Sonoff's firmware.
- **The conversions.** ESPHome and Tasmota each started on it with the pins
  above, each run passing its end-of-run checks, with no reading from the empty
  jack, which fails nothing, and the backup the tool took first put Sonoff's
  firmware back, the Sonoff identity kept.
- **Its button.** The emulator's button (GPIO0) switched its relay (GPIO12) on
  every firmware each way ended on.

**On 3.5.0**, the check was run again the same day
(`AUTOFLASH_ESP8266_EMU_STOCK_APP` to
[`check.py`](../../tools/espressif/emulator/esp8266/check.py)) with the public
flash's own user1 as the app the device runs, the stub still offering 3.6.3.
It passed whole, its exit status 0, all ten results passing as above: the
readout's summary named it `TH10R2 3.5.0` and each conversion's run said
`From: Sonoff 3.5.0`.

The emulator puts the button and relay on the pins above, so their switching
shows the firmware follows those pins, nothing about a real TH10R2's board.
The readouts were kept, not sent, so the checks did not show one reaching the
readout service.

## Questions still open

- What the R2 changed, and whether a device eWeLink calls `TH10R2` has the
  TH10's pins and a 10 A relay: a photo of its board and of its label would
  say.
- Whether a real one's boot.bin and flash chip are the published flash's, and
  whether it starts the ESPHome and Tasmota the tool installs: the emulator has
  neither its ESP8266 nor its flash chip.
- Those the [TH16 R2's research](../sonoff-th16r2/research.md#questions-still-open)
  asks of its sensors, of its relay while the installer runs, and of auto mode
  coming back.
