# Sonoff S55: research

What was found out about the S55, the device eWeLink calls `S55R1`. What
it shares with the S20, whose route it takes, is in
[the S20's research](../sonoff-s20/research.md), what its firmware shares
with the S26R2's in
[the S26R2's research](../sonoff-s26r2/research.md#its-sonoff-firmware), and
what every ESP8266 Sonoff shares in
[espressif-research.md](../../docs/espressif-research.md).

## What it is

Sources seen (9 December 2026):

- [CNX Software](https://www.cnx-software.com/2019/08/20/sonoff-s55-waterproof-wifi-smart-sockets-are-offered-in-six-regional-variants/),
  20 August 2019: Itead's S55, an outdoor socket weatherproof to IP55, in
  six regional versions, `S55TPI` (AU, 10 A), `S55TPF` (DE, 16 A),
  `S55TPE` (FR, 16 A), `S55TPB` (US, 10 A), `S55TPD` (ZA, 10 A) and
  `S55TPG` (UK, 13 A), on 2.4 GHz Wi-Fi; it names no chip and shows no
  board. A reader's comment under it (Bob, 20 August 2019) links internal
  photos of its board on fccid.io, under FCC ID `2APN5-S55`: Shenzhen
  Sonoff Technologies' "Waterproof Wi-Fi Socket", model S55, granted
  20 September 2018 with internal and external photos, as search listings
  give it. The photos were not read: fccid.io and the FCC's own site
  refused the fetch.
- [Blakadder's template for the Sonoff S55](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_S55)
  (at 30d9c9b1, added 22 July 2019, its model given as Itead's item number
  `IM190313008`): `{"NAME":"Sonoff S55","GPIO":[17,255,0,255,255,0,0,0,21,56,0,0,0],"FLAG":0,"BASE":1}`,
  in Tasmota's format before 9.1: button GPIO0, relay GPIO12, LED GPIO13
  inverted, GPIO1, GPIO3 and GPIO4 free, on the Sonoff Basic module. Its
  page has no text besides, and no board photo.
- Tasmota's own list of templates,
  [`TEMPLATES.md` in Tasmota 16.0.0](https://github.com/arendst/Tasmota/blob/v16.0.0/TEMPLATES.md),
  "as of October 2026", carries the same template among its wall outlets,
  in Tasmota's later format: `{"NAME":"Sonoff S55","GPIO":[32,1,0,1,1,0,0,0,224,320,0,0,0,0],"FLAG":0,"BASE":1}`.
  Tasmota has no module of its own for the S55.
- [A Home Assistant forum thread, "Sonoff S55 with ESPHome?"](https://community.home-assistant.io/t/sonoff-s55-with-esphome/137081):
  on 30 October 2019 Mister-Espria "received my S55 and there is a blue
  led on them. I got everything working fine with this esphome config",
  board `esp01_1m`, relay GPIO12, button GPIO0, LED GPIO13 inverted; on
  20 September 2020 juicejuice "got this working here too", with the same
  relay, button and status LED. Those configs are not wholly independent
  of Blakadder's template: the LED on GPIO13 came into the thread in its
  second post, from someone without an S55 reading the Tasmota template.
  On 13 January 2025 mclaeys flashed ESPHome over serial, esptool
  writing to an ESP8266 (a screenshot of its output in post 11): holding
  the button at power-up left the LED off, where without it the device
  started and joined Wi-Fi, and once the serial lines were swapped the
  flash worked. That is the chip's
  boot mode, so on that later unit the button is on GPIO0, inferred from
  that. No one in the thread posted a board photo or a chip marking; the
  configs name ESP8266.
- SonoffLAN's device list (at
  [5f376c25](https://github.com/AlexxIT/SonoffLAN/blob/5f376c25c89fcd7cd198d2e4b6fb5bb4a24a2a6c/DEVICES.md)),
  the Homey eWeLink app (at
  [1ccba193](https://github.com/Maxmudjon/com.maxmudjon.ewelink/tree/1ccba19324e904fe04afb7568d182b01cb994f04/drivers),
  whose drivers name their product models), ESPHome's device pages (at
  [a0dbbccd](https://github.com/esphome/esphome-devices/tree/a0dbbccd6f601c92c17ccdc2af97a0bb829eec94/src/docs/devices))
  and FlashDumps (at the commit `public_dump.COMMIT` pins, 4d355660, and
  at c904b24d, its latest on 9 December 2026) have no S55.
  No teardown of its board was found.

No source seen names the product model `S55R1`, nor a revision of the S55:
the sources are about the S55, from 2019 to 2025. That a device eWeLink
calls `S55R1` is that S55 is read from its name. No other product model
for an S55 has been seen.

## Its Sonoff firmware

[A first stage sent in](../../docs/espressif-research.md#learning-the-firmware-name)
shows an S55R1 with the firmware model `PSF-B01-GL`, on version 3.3.0. A
first stage gives the device's model name and its version, and asks
nothing of the device: no app was read off it, so that its 3.3.0 is an
earlier version of the S26R2's build, `FWSW-0185`, is taken from its model
name. eWeLink offers firmware by model name, and every device on
`PSF-B01-GL` that reported an offer was offered the same 3.8.2: the two
files FlashDumps publishes as
`SONOFF_Basic-R2-S26_(FWSW-0185)_ESP8266_v3.8.2_user1.bin` and
`..._user2.bin` (`PSF_USER1` and `PSF_USER2` in
[`flash.py`](../../tools/espressif/emulator/esp8266/flash.py)), the S26R2's
own build ([the S26R2's research](../sonoff-s26r2/research.md#its-sonoff-firmware)).
That eWeLink offers the S55R1 that 3.8.2 is taken from its model name too.

No 3.3.0 of that build is published. The earliest public one, at the
commit `public_dump.COMMIT` pins (FlashDumps' update files and both app
slots of its whole ESP8266 dumps, at 4d355660), is
`IoT/zOTAz/eWeLink/eWeLink_Sonoff-Touch-EUC1_(FWSW-0185)_ESP8266_v3.5.0_user1.bin`
(SHA-256 `22dd51e0...f81e`, 443,860 bytes), which names `PSF-B01-GL`,
`FWSW-0185` and 3.5.0 (strings read from it, 9 December 2026); the
S26R2's public flash holds 3.5.1 in user1.

## Its pins

From Blakadder's template, which Tasmota's list carries too: button
GPIO0, relay GPIO12, LED GPIO13 inverted, GPIO1, GPIO3 and GPIO4 free.
The two ESPHome configs above give the same button, relay and LED. These
are the S20's button, relay and LED; the template leaves GPIO4 free where
the S20's leaves GPIO2, and the tool's Tasmota template follows it. They are
in keeping with the firmware the S55R1 reports: the other kinds on
`PSF-B01-GL` whose pages cite a source for their pins all have the S20's
button, relay and LED (GPIO0, GPIO12, GPIO13 inverted).

What is not known is whether a device eWeLink calls `S55R1` has the board
the sources describe: none names that product model. No source gives it a
meter, so the tool gives it none. A readout leaves the device on Sonoff's
firmware, so the pins matter only once it is converted.

## Its flash

No S55's whole flash is published. Its test copy is the default, the
S26R2's public flash (`DONOR` in `flash.py`), with the 3.8.2 above in
user1, as for every kind with no public flash of its own.

## In the emulator

The ESP8266 emulator's check (`tools/repo/emulator_check.py sonoff-s55r1`)
builds its test copy with `flash.py --device sonoff-s55r1`: the S26R2's
public flash with the 3.8.2 above in user1, its identity made up, its
account at the stub naming the product `S55R1` and the model
`PSF-B01-GL`, and the stub offering it both halves of that 3.8.2, as
eWeLink offers the devices on `PSF-B01-GL`.

Seen on 9 December 2026, the whole check passed on two emulators, its exit
status 0, all ten results passing:

- **The readout.** The tool, run unattended on a computer on the device's
  Wi-Fi, took it as an S55 (the run recorded `sonoff-s55r1`, its summary
  naming it `S55R1 3.8.2`), read it out from Sonoff's 3.8.2 and restarted
  it into that firmware, which came back online at the stub by itself; the
  readout it kept was whole, and that copy, started as it is on the chip it
  is sealed for, ran Sonoff's firmware. The emulator's button (GPIO0)
  switched its relay (GPIO12) each time it was pressed after.
- **The conversions.** ESPHome and Tasmota each started on it with the
  pins above, each run passing its end-of-run checks and its report saying
  the Sonoff identity was kept, and the backup the tool took first put
  Sonoff's firmware back. The emulator's button switched its relay on every
  firmware each way ended on.

**On 3.5.0.** An S55R1 reports 3.3.0, of which no app is published, so
the check was run again the same day with the earliest published app of
that build, 3.5.0, as the app the device runs
(`AUTOFLASH_ESP8266_EMU_STOCK_APP` to
[`check.py`](../../tools/espressif/emulator/esp8266/check.py)): the Sonoff
Touch EUC1's user1 above, taken whole, the stub still offering the 3.8.2
above. It passed whole, its exit status 0, all ten results passing as
above: the readout's summary named it `S55R1 3.5.0` and each conversion's
run said `From: Sonoff 3.5.0`. So the tool's installer goes into a device
on that 3.5.0 through Sonoff's updater as on 3.8.2, with no update to
3.8.2 first. It shows nothing of 3.3.0, which was not run.

The emulator puts the button and relay on the pins above, so their
switching shows the firmware follows those pins, nothing about a real
S55's board. The readout was kept, not sent, so the check did not show it
reaching the readout service.

So the tool reads out and converts a device eWeLink calls an S55R1 as it
does the S26R2, on the S26R2's flash, from 3.5.0 as from 3.8.2. What it
does not show is an S55's own flash, boot.bin, flash chip and app, as no
app of the 3.3.0 an S55R1 reports is published and none was run, or its
board: its button, relay and LED, and whether they are where the sources
put them.

## Questions still open

- Whether a device eWeLink calls `S55R1` is the S55 the sources describe,
  with its pins: a real one's readout, or a photo of its board, would say.
  The S55's FCC filing (`2APN5-S55`) has internal photos, not read, which
  may show the S55's board, though not that an `S55R1` has it.
- What its 3.3.0 is, and which way it keeps the Wi-Fi and the identity: no app
  of that version is published, and no S55's flash has been read. So the tool
  turns down one on it, as any ESP8266 device
  [on a version before 3.4.0](../../docs/espressif-research.md#sonoffs-earlier-record-esp8266),
  and says to update it in the eWeLink app first.
- Whether a real S55's boot.bin and flash chip are the S26R2's, and
  whether it starts the ESPHome and Tasmota the tool installs: the
  emulator has neither its ESP8285 nor its flash chip.
