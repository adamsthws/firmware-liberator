# Sonoff TX 2-gang: research

What was found out about the TX 2-gang, the device eWeLink calls `TX2C`.
What it shares with the S20, whose route it takes, is in
[the S20's research](../sonoff-s20/research.md), what its firmware shares
with the Dual R2's in
[the Dual R2's build](../../docs/espressif-research.md#the-dual-r2s-build),
and what every ESP8266 Sonoff shares in
[espressif-research.md](../../docs/espressif-research.md).

## What it is

Sources seen (9 December 2026):

- [Blakadder's templates](https://github.com/blakadder/templates/tree/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates)
  (at 30d9c9b1) for the TX series two-gang, `sonoff_TX-T0EU2C`,
  `sonoff_TX-T1EU2C`, `sonoff_TX-T2EU2C` and `sonoff_TX-T3EU2C` (titled
  "Sonoff TX T0 EU 2 Gang" to "T3", models `T0EU2C` to `T3EU2C`, each added
  6 November 2020), each
  `{"NAME":"Sonoff T1 TX 2CH","GPIO":[17,255,255,255,0,22,18,0,21,56,0,0,0],"FLAG":0,"BASE":29}`
  but for its name, in Tasmota's format before 9.1, on the Sonoff T1 2CH
  module: button GPIO0, button 2 GPIO9, relay GPIO12, relay 2 GPIO5, LED
  GPIO13 inverted, GPIO1 to GPIO3 free. No page names a board revision or
  shows the board. `sonoff_TX-T2UK2C` ("Sonoff TX T2 UK 2 Gang", added 3
  December 2021) gives the same in Tasmota's later format, but for GPIO13,
  an inverted PWM output (448) where the others have the inverted LED, its
  page saying it may be so "if you wish to manually dim it". Its older
  templates for the T1 EU, UK and US two-gang (`sonoff_T1_eu_2` and the
  like, undated) give the same as the TX ones.
- Tasmota's own list of templates,
  [`TEMPLATES.md` in Tasmota 16.0.0](https://github.com/arendst/Tasmota/blob/v16.0.0/TEMPLATES.md),
  carries those of the TX T0 to T3 EU two-gang and the earlier T1 EU, UK and
  US two-gang, each `{"NAME":"...","GPIO":[32,1,1,1,0,225,33,0,224,320,0,0,0,0],"FLAG":0,"BASE":29}`,
  and the T2 UK's with 448 on GPIO13. Its three-gang templates are wired
  otherwise (GPIO4 relay 3, GPIO10 button 3), as is its TX Ultimate, an
  ESP32.
- Tasmota's own Sonoff T1 2CH module (`SONOFF_T12` in
  [`tasmota_template.h`, Tasmota 16.0.0](https://github.com/arendst/Tasmota/blob/v16.0.0/tasmota/include/tasmota_template.h),
  "Sonoff T1 2CH (ESP8285)"): the same pins.
- Tasmota's device pages (at
  [b52f59cd](https://github.com/tasmota/docs/tree/b52f59cd682eaab455c15b36df860493dd6d4b85/docs/devices)):
  `Sonoff-TX-Series.md` says the TX series "comes with 4 versions T0, T1,
  T2, T3" and "The boards are the same for all the series with only a
  difference in the T0 which has no RF chip"; `Sonoff-T1.md`, on the
  earlier T1, describes several boards (UK touch boards 1.0, 1.1 and 2.0,
  EU boards of 2018), an ESP8285 beside a Silabs EFM8BB1 that reads the
  touch panels and radio, relays set on GPIO12, 5 and 4 and the touch
  panels read on GPIO0, 9 and 10, and says the TX US two- and three-gang's
  board "is different again from the original T1";
  `Sonoff-TX-T0-Touch-1CH-2CH-3CH----US.md` (June 2019, board
  `T0US TOUCH v1.0`, an ESP8285, 1 MB, DOUT) says the T0 US one- to
  three-gang boards are physically the same, and that the TX T1 templates
  work on it.
- ESPHome's device pages (at
  [a0dbbccd](https://github.com/esphome/esphome-devices/tree/a0dbbccd6f601c92c17ccdc2af97a0bb829eec94/src/docs/devices)):
  [`Sonoff-T1-T2-T3`](https://github.com/esphome/esphome-devices/blob/a0dbbccd6f601c92c17ccdc2af97a0bb829eec94/src/docs/devices/Sonoff-T1-T2-T3/index.md),
  "Touch Wall Switch (R1)", gives its two-gang ("T2") touch panels on GPIO0
  and GPIO9 switching GPIO12 and GPIO5, status LED GPIO13 inverted;
  [`Sonoff-T1-R2`](https://github.com/esphome/esphome-devices/blob/a0dbbccd6f601c92c17ccdc2af97a0bb829eec94/src/docs/devices/Sonoff-T1-R2/index.md)
  gives its two-gang the same touch panels and relays, touch panel 1
  switching GPIO12, though its table calls GPIO5 relay 1. Neither names the
  TX series.
- SonoffLAN's device list (at
  [5f376c25](https://github.com/AlexxIT/SonoffLAN/blob/5f376c25c89fcd7cd198d2e4b6fb5bb4a24a2a6c/DEVICES.md)):
  `TX2C`, UIID 7, tagged `2ch`, firmware 3.8.0, its local type `strip`;
  beside it `TX1C` (UIID 6, `1ch`) and `TX3C` (UIID 8, `3ch`), also on
  3.8.0. It names no board.
- The Homey eWeLink app (at
  [1ccba193](https://github.com/Maxmudjon/com.maxmudjon.ewelink/tree/1ccba19324e904fe04afb7568d182b01cb994f04/drivers),
  whose drivers name their product models) has no `TX2C`: its
  `sonoff-t1-2c` driver ("Sonoff T1 2C", two on/off channels) takes the
  product model `T1 2C`, and its `sonoff-t4-1c` driver takes `TX1C`.
- The FCC's records, as [fccid.io](https://fccid.io/2APN5T2T3US) gives
  them: `2APN5T2T3US` (Shenzhen Sonoff Technologies' "Wi-Fi Smart Wall
  Switch", model T2T3US) granted 29 December 2018, with a Class II
  permissive change granted 2 December 2021 for "a chip replacement of
  non-transmitter portions"; [`2APN5T0US`](https://fccid.io/2APN5T0US)
  (model T0US) granted 29 December 2018, its change of 20 December 2021
  taking out part of the LED indicator's circuit and wiring the J2 socket's
  pins in another order. Both list internal photos of 2018 and 2021, which
  were not read. No filing for an EU or UK model was looked for, as the FCC
  files US models.
- A Tasmota discussion,
  [#11090 "Sonoff TX T2EU"](https://github.com/arendst/Tasmota/discussions/11090)
  (February 2021), on flashing a T2 EU over serial, GPIO0 being "the
  Button1"; it gives no other pin. No teardown of a TX two-gang's board was
  found.

No source seen names the product model `TX2C` with a board: SonoffLAN
lists it with two channels, and that it is the TX series two-gang is read
from that and its name. Which of the T0 to T3 it is, and which board, no
source says. No other product model for a TX two-gang has been seen; the
Homey app's `T1 2C` is taken to be the earlier T1's.

## Its Sonoff firmware

[A first stage sent in](../../docs/espressif-research.md#learning-the-firmware-name)
shows a TX2C with the firmware model `PSF-B04-GL`, on version 3.8.0, the
version SonoffLAN's list gives it too. A first stage gives the device's
model name and its version, and asks nothing of the device: no app was
read off it, so that its 3.8.0 is a version of the Dual R2's build,
`FWSWES-0485`, is taken from its model name. eWeLink offers firmware by
model name, and offers the devices on `PSF-B04-GL` the same 3.8.2: the two
files FlashDumps publishes as
`SONOFF_Dual-R2-TwoGang_(FWSWES-0485)_ESP8266_v3.8.2_user1.bin` and
`..._user2.bin` (`B04_USER1` and `B04_USER2` in
[`flash.py`](../../tools/espressif/emulator/esp8266/flash.py)), the Dual
R2's own build ([the Dual R2's research](../sonoff-dualr2/research.md#its-sonoff-firmware-and-flash)).

That build is one fixed four-channel build for every device on
`PSF-B04-GL`: it switches GPIO12 from GPIO0, GPIO5 from GPIO9, GPIO4 from
GPIO10 and GPIO15 from GPIO14, read from the firmware and seen in the
emulator ([the Dual R2's build](../../docs/espressif-research.md#the-dual-r2s-build)).
On the pins above, the first two are touch panel 1 and relay 1, and touch
panel 2 and relay 2.

No 3.8.0 of that build is published. The public ones, at the commit
`public_dump.COMMIT` pins (FlashDumps' update files and both app slots of
its whole ESP8266 dumps, at 4d355660) and at c904b24d, its latest on 9
December 2026, which adds none: 3.8.2 above; 3.5.1, in user1 of
FlashDumps' `IoT/ESP8266/Sonoff-2gang-RF-WS-EU-2C.bin`, a two-gang wall
switch's whole flash (SHA-256 `4ed6448c...a18b`), whose app (451,300
bytes, SHA-256 `bdd5d9db...56ec`) names `PSF-B04-GL`, `FWSWES-0485` and
3.5.1 (strings read from it, 9 December 2026); and 3.4.1, the file
FlashDumps publishes as the 4CH Pro's, which the Dual R2's public flash
holds too.

## Its pins

From Blakadder's TX two-gang templates, which Tasmota's list and its own
Sonoff T1 2CH module have too: touch panel 1 GPIO0, touch panel 2 GPIO9,
relay 1 GPIO12, relay 2 GPIO5, LED GPIO13 inverted, GPIO1 to GPIO3 free.
ESPHome's pages for the earlier T1 two-gang give the same. The firmware it
reports switches relay 1 and relay 2 from those two touch panels' pins.

What is not known is whether a device eWeLink calls `TX2C` has the board
the sources describe: none names that product model, and the FCC records
hold changes to the T0US and T2T3US, granted in December 2021, that could
touch the LED and a connector's wiring. It has no meter. A readout leaves the device on
Sonoff's firmware, so the pins matter only once it is converted.

## Its flash

No TX2C's whole flash is published. FlashDumps' two-gang wall switch above
is on `PSF-B04-GL` too (its factory record's `uiid` -1, its chip seal bound
to flash id `51 40 14`), but which product it is has not been settled: its
file name says a two-gang EU switch with a radio, not a model. So the test
copy is the default, the S26R2's public flash (`DONOR` in `flash.py`), with
the 3.8.2 above in user1, as for every kind with no public flash of its
own; its factory record is made to name `PSF-B04-GL`, the model the app
names.

## In the emulator

The ESP8266 emulator's check (`tools/repo/emulator_check.py sonoff-tx2c`)
builds its test copy with `flash.py --device sonoff-tx2c`: the S26R2's
public flash with the 3.8.2 above in user1, its identity made up, its
factory record naming `PSF-B04-GL`, its account at the stub naming the
product `TX2C` and the model `PSF-B04-GL`, and the stub offering it both
halves of that 3.8.2, as eWeLink offers the devices on `PSF-B04-GL`: the
Dual R2's build on the S26R2's flash, not the Dual R2's own. The S26R2's
factory record gives its `uiid` as -1, which the test copy keeps, so the
stub's account holds -1 for it (the test copy's record decoded with
`stub_device` in [`flash.py`](../../tools/espressif/emulator/esp8266/flash.py),
9 December 2026). A real TX2C's is 7, by SonoffLAN's list
([above](#what-it-is)); 7 was not exercised.

Seen on 9 December 2026, the whole check passed on two emulators, its exit
status 0, all ten results passing:

- **The readout.** The tool, run unattended on a computer on the device's
  Wi-Fi, took it as a TX 2-gang (the run recorded `sonoff-tx2c`, its
  summary naming it `TX2C 3.8.2`), read it out from Sonoff's 3.8.2 and
  restarted it into that firmware, which came back online at the stub by
  itself; the readout it kept was whole, and that copy, started as it is on
  the chip it is sealed for, ran Sonoff's firmware. The emulator's touch
  panel 1 (GPIO0) switched relay 1 (GPIO12) each time it was pressed after.
- **The conversions.** ESPHome and Tasmota each started on it with the
  pins above, each run passing its end-of-run checks and its report saying
  the Sonoff identity was kept, and the backup the tool took first put
  Sonoff's firmware back. The emulator's touch panel 1 switched relay 1 on
  every firmware each way ended on.

**On 3.5.1.** A TX2C reports 3.8.0, of which no app is published, so the
check was run again the same day with the two-gang wall switch's 3.5.1
above as the app the device runs (`AUTOFLASH_ESP8266_EMU_STOCK_APP` to
[`check.py`](../../tools/espressif/emulator/esp8266/check.py)): its user1
taken whole from FlashDumps' flash, the stub still offering the 3.8.2
above. 3.5.1 was chosen over 3.4.1, the earliest published, as the nearer
to 3.8.0 and a two-gang wall switch's own. It passed whole, its exit status
0, all ten results passing as above: the readout's summary named it
`TX2C 3.5.1` and each conversion's run said `From: Sonoff 3.5.1`. So the
tool's installer goes into a device on that 3.5.1 through Sonoff's updater
as on 3.8.2, with no update to 3.8.2 first. It shows nothing of 3.8.0,
which was not run.

The check presses the first button alone, on each firmware: touch panel 2
(GPIO9) and relay 2 (GPIO5) were not pressed nor read. The emulator puts
the touch panels and relays on the pins above, so their switching shows
the firmware follows those pins, nothing about a real TX2C's board. The
readouts were kept, not sent, so the check did not show them reaching the
readout service.

So the tool reads out and converts a device eWeLink calls a TX2C as it does
the Dual R2, on the S26R2's flash, from 3.5.1 as from 3.8.2. What it does
not show is a TX2C's own flash, boot.bin, flash chip and app, as no app of
the 3.8.0 a TX2C reports is published and none was run, or its board: its
touch panels, relays and LED, and whether they are where the sources put
them.

## Questions still open

- Whether a device eWeLink calls `TX2C` is the TX two-gang the sources
  describe, with its pins, and which of the T0 to T3 and which board it is:
  a real one's readout, or a photo of its board, would say. The T0US's and
  T2T3US's FCC filings have internal photos of 2018 and 2021, not read,
  which may show what their 2021 changes did.
- What its 3.8.0 is, and whether the tool's installer goes into it through
  Sonoff's updater as into 3.5.1 and 3.8.2: no app of that version is
  published, and no TX2C's flash has been read.
- Whether a real TX2C's boot.bin and flash chip are the S26R2's, and
  whether it starts the ESPHome and Tasmota the tool installs: the
  emulator has neither its ESP8285 nor its flash chip.
- Which product FlashDumps' two-gang wall switch flash
  (`Sonoff-2gang-RF-WS-EU-2C.bin`) is, and so whether it could be the test
  copy in place of the S26R2's.
