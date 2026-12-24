# Sonoff 4CH Pro R2: research

What was found out about the 4CH Pro R2, the device eWeLink calls
`4CHPROR2`. What it shares with the S20, whose route it takes, is in
[the S20's research](../sonoff-s20/research.md), what its firmware shares
with the Dual R2's in
[the Dual R2's build](../../docs/espressif-research.md#the-dual-r2s-build),
and what every ESP8266 Sonoff shares in
[espressif-research.md](../../docs/espressif-research.md).

## What it is

Sources seen (23 December 2026), each with the revision it names:

- [Blakadder's template](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_4CH_Pro)
  (at 30d9c9b1): "Sonoff 4CH Pro (R2)",
  `{"NAME":"Sonoff 4CH Pro","GPIO":[17,255,255,255,23,22,18,19,21,56,20,24,0],"FLAG":0,"BASE":23}`,
  in Tasmota's format before 9.1, on the Sonoff 4CH Pro module: buttons 1
  to 4 GPIO0, 9, 10 and 14, relays 1 to 4 GPIO12, 5, 4 and 15, LED GPIO13
  inverted, GPIO1 to GPIO3 free.
- Tasmota's own list of templates,
  [`TEMPLATES.md` in Tasmota 16.0.0](https://github.com/arendst/Tasmota/blob/v16.0.0/TEMPLATES.md),
  has "Sonoff 4CH Pro (R2)",
  `{"NAME":"Sonoff 4CH Pro","GPIO":[32,1,1,1,226,225,33,34,224,320,35,227,0,0],"FLAG":0,"BASE":23}`:
  the same pins.
- [ESPHome's page for the 4CH Pro R2](https://github.com/esphome/esphome-devices/blob/a0dbbccd6f601c92c17ccdc2af97a0bb829eec94/src/docs/devices/Sonoff-4CH-Pro-R2/index.md)
  (at a0dbbccd): the same buttons, each toggling its relay as it is
  pressed, relays and LED, board `esp01_1m`; "Using the Status LED on the
  4CH Pro may cause relay 4 to activate on power up".
- Tasmota's device page,
  [`Sonoff-4CH-Pro.md`](https://github.com/tasmota/docs/blob/b52f59cd682eaab455c15b36df860493dd6d4b85/docs/devices/Sonoff-4CH-Pro.md)
  (tasmota/docs at b52f59cd): the 4CH Pro, no revision named, has "both an
  ESP8285 and an STM32". On the R2, GPIO0 is brought out to a small pad
  beside the ESP8285, and it suggests S6 at 0 to start it in its flashing
  mode. Its switch settings for normal use, and that interlock and inching
  work with Tasmota, are for the 4CH Pro, no revision named. It ends with a
  warning, no revision named either: the 4CH Pro "is subject to radio
  frequency disturbances with random activation of the buttons". It names
  the receiver a SYN470R and the chip it feeds an STM32F030C6, a second
  source for that chip, and says how to cut the line between them.
- Tasmota's issues: in
  [#2021](https://github.com/arendst/Tasmota/issues/2021) (2018) two owners
  of the R2, its board marked `sonoff_4ch_pro_R2 V1.0 2017-11-10`, flash
  Tasmota on it, one naming module 23, Sonoff 4CH Pro, as the one to choose;
  its ESP8285 is soldered to the main board, not on a module as the first
  4CH Pro's.
- [ESPurna's wiki](https://github.com/xoseperez/espurna/wiki/Hardware-Itead-Sonoff-4CH-Pro---R2)
  (at 4e8798ef), for the 4CH Pro and the R2: "a secondary chip that forwards
  commands to the main ESP8285"; inching lasts 0.25 to 4 seconds on the
  first, 1 to 16 on the R2.
- [Nick Deacon's firmware for the STM32](https://github.com/nickdeacon/PIR-Lighting-controller/tree/a424f9797819bccc82279e59d63d8dc6a2d9369e)
  (at a424f979, January 2020), for the "Sonoff CH4 Pro2", an STM32F030C6T6,
  written from the schematic he says Sonoff publishes
  ([below](#its-second-chip)).
- The [user guide](https://wiki.kewl.org/_media/tools:4ch_pro.pdf), "Sonoff
  4CH Pro (R2)", as a wiki keeps it: the switches S6, K5 and K6, S5 to clear
  the learnt remotes, any button held for 7 seconds to pair it.
- [SonoffLAN's device list](https://github.com/AlexxIT/SonoffLAN/blob/5f376c25c89fcd7cd198d2e4b6fb5bb4a24a2a6c/DEVICES.md)
  (at 5f376c25): `4CH Pro`, UIID 4, no `4CHPROR2`.
- The [Homey eWeLink app's driver](https://github.com/Maxmudjon/com.maxmudjon.ewelink/blob/1ccba19324e904fe04afb7568d182b01cb994f04/drivers/sonoff-4ch-pro/driver.js)
  (at 1ccba193) takes `4CH Pro` and `4CHPROR2` as one device: four channels,
  each with its inching. It is the one source seen that names `4CHPROR2`.

Itead's schematic for the first 4CH Pro was found on 24 December 2026, as
[the Internet Archive kept it](https://web.archive.org/web/20201201045700/https://www.itead.cc/wiki/File:Sonoff_4ch_pro-Schedmatic.pdf)
(dated 27 April 2017): its ESP8285 a module, `PSF-A85`, and an STM32F030C6 between
it and all else, as [Nick Deacon's firmware](#its-second-chip) has the R2's:
the case's buttons, the SYN470R, S6, K5 and K6 go to the STM32 alone, `KEY1` to
`KEY4` from it to GPIO0, 9, 10 and 14, `PASS_RELAY1` to `PASS_RELAY4` to it from
GPIO12, 5, 15 and 4, and the relays are the STM32's to drive. It numbers GPIO15's
line 3 and GPIO4's 4, where the templates have them the other way; but its own
relay names do not follow the channels' (`RELAY_K1` drives channel 2's), so that
alone does not say which channel each is. Whether the R2's board is wired the
same it does not show.

Not read: Itead's wiki page for the 4CH Pro, which its shop's address leads
to and which did not answer; the R2's schematic, not found; Sonoff's product
page, which turned the request away. The FCC's records, as fccid.io gives
them, have none under `2APN54CHPROR2`; those for `2AE2J-4CH` (Itead, "Sonoff 4CH
Pro-WiFi&RF; Smart Switch", 4 July 2017, before the R2's board) hold
internal photos, which were not read, and a schematic that is not public.

So the pins are sourced, by sources that name the R2. That a device eWeLink
calls `4CHPROR2` has that board rests on the name.

The 4CH Pro R3 has the same pins, and its template is on the same module
([its research](../sonoff-4chpror3/research.md#what-it-is)). What differs, by
the sources, is how the modes are set: with S6, K5 and K6 on the R2's board,
in the eWeLink app on the R3.

## Its second chip

The ESP8285 neither reads the case's buttons nor drives the relays. Nick
Deacon's firmware for the R2's STM32 names each of its pins (`Lighting.ioc`):

- in from the case's buttons, `KEY_S1` to `KEY_S4`, a button on the board
  (`BTN`), the switches S6 (`LOCK`) and K5 and K6 (`SW1` to `SW8`), and the
  radio's data;
- in from the ESP8285, `PASS_RELAY1` to `PASS_RELAY4`, its relay lines;
- out to the ESP8285, `KEY1` to `KEY4`, its button lines;
- out to the relays, `RELAY_K1` to `RELAY_K4`.

That firmware is Deacon's own, so it shows the wiring, not what Sonoff's in
that chip does, and it does not use all of it (`Src/main.c`): it reads K5 and
K6, for modes and delays of its own, but not S6, which it only sets up as an
input; and it sets the four button lines high as it starts, then drives
`KEY1` alone, low while the button on the board is pressed. It switches a
relay on while the ESP8285's line for it is high.

Tasmota's author, of the first 4CH Pro
([Tasmota #565](https://github.com/arendst/Tasmota/issues/565), July 2017):
the buttons "are fed through the microcontroller", and "inching and interlock
use button presses to update esp8285 relay status". With S6 and K5 at 1 it
worked on Tasmota's module for the 4CH; in interlock and inching the button
lines were "not as expected" by it, so he made the Sonoff 4CH Pro module, on
which an owner wrote "hard inching works flawlessly (K5/1-4 all on)". By the
R2's user guide, and by Tasmota's author in the same issue, K5 at 1 is
self-locking, not inching, so which mode that owner ran is unclear.

**Relays that switch by themselves.** A remote's code comes to the ESP8285 as
a button's press too, and
[Tasmota #2192](https://github.com/arendst/Tasmota/issues/2192) has 4CH Pros
whose relays switch with nobody pressing anything:

- An R2 on Tasmota 8.3.1 (June 2020), its log showing what it shows for a
  press. Clearing the learnt remotes stopped it. In July 2021 its owner wrote
  that it had started again, about once a minute, with a pool's heat pump on
  it, and with the MQTT broker off too; they cleared the remotes again, which
  had stopped it for 12 hours by their next comment, and wrote that "there is
  no reliable way to fix it".
- An R2 (February 2019) whose relay 1 switched each time an alarm's motion
  sensor saw someone: the sensor had been learnt as a remote, and forgetting
  it stopped it.
- The 4CH Pros of the issue's opener (2018 and 2019), no revision named, one
  with wall switches wired to its buttons: clearing the remotes did not cure
  it, nor did filters on those wires.

**Tasmota's module.** The kind's template is on the Sonoff 4CH Pro module
(`tasmota_base`, `TASMOTA_4CHPRO` in
[`kinds.py`](../../tools/autoflash/kinds.py)), as Blakadder's is: a template's
`BASE` is the module Tasmota runs its code for
([the iFan02's research](../sonoff-ifan02/research.md#tasmotas-ifan02-module)).
In [`support_button_v4.ino`](https://github.com/arendst/Tasmota/blob/v16.0.0/tasmota/tasmota_support/support_button_v4.ino)
(16.0.0) that module switches a relay as its button's line goes low, and
again as it goes high if that is a second or more later. It counts no
presses and times no hold, so no line held low, however long, runs `Reset 1`,
nor do many presses run `WifiConfig`; held for 50 seconds in the emulator, it
did not ([below](#in-the-emulator)).

On the Sonoff Basic module, which most kinds' templates are on, a button
held 40 seconds by default runs `Reset 1`, which puts every setting back to
its default, Rule3 with them, where the tool keeps the device's Sonoff
identity; and a relay switches only once the window for a second press has
closed. Until F4 gives Tasmota its template, while a conversion has Tasmota
lite and then the full build on their own defaults (W1, W2), the module is
Sonoff Basic, and its button 1 is GPIO0: a line held 40 seconds in that
window would reset it (inferred from the code and from the hold on that
module [below](#in-the-emulator), not seen in the window).

**How long the STM32 holds a line** is known only from owners' logs:

- With a button held by hand, the line of a 4CH Pro of no stated revision
  went low for up to 13 seconds, then high and low again while the button was
  still held ([Tasmota #2946](https://github.com/arendst/Tasmota/issues/2946),
  2018).
- With nobody pressing, the R2 of June 2020 above, its S6 at 0 and its K5 all
  at 1, had a line go low and high again within one second of the log, up to
  three times in a second. The module switched the relay once for each, not
  again as the line went high, so each was shorter than a second.
- The same R2's log of July 2021 has button 4's line go low, then high a
  second later, three times, the relay switched at each end. That does not
  show pulses of a second: its owner says, in the same comment, that they had
  tried a "Debounce" of 1000, and that it switched less often after.
  If that is `ButtonDebounce`, in milliseconds, Tasmota then reads the line
  once a second, so it logs a short pulse as a second long and switches the
  relay twice on it (read in `support_button.ino` of 8.3.1 and 9.5.0). They
  do not say whether the log was taken before that change or after, nor on
  which Tasmota.

So pulses under a second were seen on an R2, and ones of a second or more
may have been. How long they are in inching, no log of an R2 shows.

**Sonoff's firmware** switches a relay as its button's line is let go, not
as it goes low: seen in the emulator (23 December 2026) on 3.8.2 and on the
4CH Pro's 3.4.1, GPIO0 held low for 0.3, 2 and 4 seconds switching GPIO12
once each time, as it was let go, and held 10 seconds, past the 7 that start
pairing, not at all. So on GPIO0 one pulse of up to 4 seconds is one change.
GPIO9, held for the same times straight after, answered otherwise on both
versions: 0.3 seconds switched nothing in the 4 seconds watched, 2 seconds
switched GPIO5 only 1.4 to 1.5 seconds after it was let go, 4 seconds as it
was let go, and 10 seconds not at all. Those holds came after GPIO0's 10
seconds, and whether that had a part in it was not looked into.

**This project's ESPHome** switches a relay as its button's line goes low,
as ESPHome's page for the R2 does: once for each pulse, whatever its length.
Tasmota's module switches twice on a pulse of a second or more, where this
ESPHome switches once. The two so agree on a short pulse alone, and which is
right for a long one, no source says.

## Its Sonoff firmware

[First stages sent in](../../docs/espressif-research.md#learning-the-firmware-name)
from 4CHPROR2s (seen 23 December 2026) show some reporting `PSF-B04-GL`
3.4.1 and some 3.8.2, each offered 3.8.2. A first stage gives the model, the
version and the file offered, nothing of the board, its Wi-Fi or the app it
runs; and eWeLink offers firmware by model name, so its offer says nothing
of them either.

The files offered are the two FlashDumps publishes as
`SONOFF_Dual-R2-TwoGang_(FWSWES-0485)_ESP8266_v3.8.2_user1.bin` and
`..._user2.bin` (`B04_USER1` and `B04_USER2` in
[`flash.py`](../../tools/espressif/emulator/esp8266/flash.py)), the same
SHA-256 each (`5efdd3b3...285c` and `64db151c...32ce`): the test copy below
runs the 3.8.2 eWeLink offers a 4CHPROR2.

That build is one fixed four-channel build for every device on `PSF-B04-GL`:
it switches GPIO12 from GPIO0, GPIO5 from GPIO9, GPIO4 from GPIO10 and
GPIO15 from GPIO14
([the Dual R2's build](../../docs/espressif-research.md#the-dual-r2s-build)).
Its 3.4.1 is public too, as FlashDumps'
`eWeLink_Sonoff-4CH-Pro_(FWSWES-0485)_ESP8266_v3.4.1_user1.bin` (SHA-256
`dbd9ac4d...6ba7`), which names no model
([the 4CH Pro R3's research](../sonoff-4chpror3/research.md#its-sonoff-firmware)).
Its file name says the 4CH Pro, not which revision; whether it is byte for
byte what a 4CHPROR2 reporting 3.4.1 runs is not known.

## Its flash

No 4CHPROR2's whole flash is published, nor any 4CH Pro's. So the test copy
is the default, the S26R2's public flash (`DONOR` in `flash.py`), with the
3.8.2 above in user1, as for every kind with no public flash of its own; its
factory record is made to name `PSF-B04-GL`, the model the app names.

## In the emulator

The ESP8266 emulator's check (`tools/repo/emulator_check.py sonoff-4chpror2`)
builds its test copy with `flash.py --device sonoff-4chpror2`: the S26R2's
public flash with the 3.8.2 above in user1, its identity made up, its factory
record naming `PSF-B04-GL`, its account at the stub naming the product
`4CHPROR2` and the model `PSF-B04-GL`, and the stub offering it both halves
of that 3.8.2, as eWeLink does. The S26R2's factory record gives its `uiid`
as -1, which the test copy keeps; what a real 4CHPROR2's is, no source says
(SonoffLAN's list gives 4 to `4CH Pro`), and 4 was not exercised.

Seen on 23 December 2026, the whole check passed on two emulators, its exit
status 0, all ten results passing:

- **The readout.** The tool, run unattended on a computer on the device's
  Wi-Fi, took it as a 4CH Pro R2 (its summary naming it `4CHPROR2 3.8.2`),
  read it out from Sonoff's 3.8.2 and restarted it into that firmware, which
  came back online at the stub by itself; the readout it kept was whole, and
  that copy, started as it is on the chip it is sealed for, ran Sonoff's
  firmware. The emulator's button 1 (GPIO0) switched relay 1 (GPIO12) each
  time it was pressed after.
- **The conversions.** ESPHome and Tasmota each started on it with the pins
  above, Tasmota on its Sonoff 4CH Pro module, each run passing its
  end-of-run checks and its report saying the Sonoff identity was kept, and
  the backup the tool took first put Sonoff's firmware back. Button 1
  switched relay 1 on every firmware each way ended on.

**On 3.4.1**, the other version 4CHPROR2s report, the check was run again the
same day (`AUTOFLASH_ESP8266_EMU_STOCK_APP` to
[`check.py`](../../tools/espressif/emulator/esp8266/check.py)) with the 4CH
Pro's 3.4.1 above as the app the device runs, the stub still offering 3.8.2.
It passed whole, exit status 0, all ten results passing as above, the
readout's summary naming it `4CHPROR2 3.4.1` and each conversion's run saying
`From: Sonoff 3.4.1`: the tool's installer goes into a device on that 3.4.1
through Sonoff's updater as on 3.8.2, with no update to 3.8.2 first.

**A button line held low.** On the test copy converted to Tasmota, the same
day, GPIO0 was held low on the emulator, by hand and not by the check:

| Held for | On the Sonoff 4CH Pro module | The same template on Sonoff Basic |
|---|---|---|
| 0.4 s | relay 1 switched once | switched once |
| 3 s | switched as it went low, and again as it was let go | switched once, as it was let go |
| 50 s | the same, its settings kept, not restarted | `Reset 1`: "Reset and Restarting" on its serial port, its settings back to their defaults, its home Wi-Fi gone and its own open network up |

So the module is what keeps a line held low from resetting Tasmota, with
`SetOption1` off as by default.

The check presses the first button alone, on each firmware: buttons 2 to 4
(GPIO9, GPIO10, GPIO14) and relays 2 to 4 (GPIO5, GPIO4, GPIO15) were not
pressed nor read in it. The emulator puts the buttons and relays on the pins
above, so their switching shows the firmware follows those pins, nothing
about a real 4CHPROR2's board, and the emulator has no second chip, radio
nor mode switches. The readouts were kept, not sent, so the check did not
show them reaching the readout service.

So the tool reads out and converts a device eWeLink calls a 4CHPROR2 as it
does the Dual R2, on the S26R2's flash, from both versions 4CHPROR2s report.
What it does not show is a 4CHPROR2's own flash, boot.bin and flash chip, or
its board: its second chip, buttons, relays and LED, and whether they are
where the sources put them.

## Questions still open

- Whether a device eWeLink calls `4CHPROR2` has the board the sources
  describe, with its pins: a real one's readout, or a photo of its board,
  would say.
- What the STM32 does with the button lines in interlock and inching, whether
  its pulses are ever a second or longer, where Tasmota's module switches
  twice and this project's ESPHome once, and so whether a relay on either
  keeps in step with it in those modes. In interlock a relay left on that
  should have gone off matters most, as with a motor on two of them.
- Whether the status LED switches relay 4 on as the device starts, as
  ESPHome's page says.
- Whether the tool's installer goes into a real 4CHPROR2 through Sonoff's
  updater as into the emulator's 3.4.1 and 3.8.2: no 4CHPROR2's flash has
  been read.
- Whether a real 4CHPROR2's boot.bin and flash chip are the S26R2's, and
  whether it starts the ESPHome and Tasmota the tool installs: the emulator
  has neither its ESP8285 nor its flash chip.
