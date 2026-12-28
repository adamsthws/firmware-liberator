# Sonoff 4CH: research

What was found out about the 4CH, the device eWeLink calls `4CH`.
What it shares with the S20, whose route it takes, is in
[the S20's research](../sonoff-s20/research.md), what its firmware shares
with the Dual R2's in
[the Dual R2's build](../../docs/espressif-research.md#the-dual-r2s-build),
and what every ESP8266 Sonoff shares in
[espressif-research.md](../../docs/espressif-research.md).

## What it is

Sources seen (24 December 2026):

- [Blakadder's template `sonoff_4CH`](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_4CH)
  (at 30d9c9b1), "Sonoff 4CH (R2)",
  `{"NAME":"Sonoff 4CH","GPIO":[17,255,255,255,23,22,18,19,21,56,20,24,0],"FLAG":0,"BASE":7}`,
  in Tasmota's format before 9.1. Its page says the 4CH and the 4CH R2 "use the
  same configuration but have slightly different boards", and has photographs of
  an R2's, marked `Sonoff 4CH R2 V1.0.`
  ([one](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/assets/device_images/sonoff_4ch_r2_serial.webp),
  [another](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/assets/device_images/sonoff_4ch_r2_I00.webp)):
  no module but a bare chip on the main board, four relays each marked "10A
  250VAC", LEDs labelled `SLED`, `IO15`, `IO4`, `IO5` and `IO12`, and a button
  labelled `IO0`.
- [`TEMPLATES.md` in Tasmota 16.0.0](https://github.com/arendst/Tasmota/blob/v16.0.0/TEMPLATES.md)
  carries it, "Sonoff 4CH (R2)",
  `{"NAME":"Sonoff 4CH","GPIO":[32,1,1,1,226,225,33,34,224,320,35,227,0,0],"FLAG":0,"BASE":7}`.
- Tasmota's own Sonoff 4CH module (`SONOFF_4CH` in
  [`tasmota_template.h`, Tasmota 16.0.0](https://github.com/arendst/Tasmota/blob/v16.0.0/tasmota/include/tasmota_template.h),
  "Sonoff 4CH (ESP8285)"), and its
  [device page](https://github.com/tasmota/docs/blob/b52f59cd682eaab455c15b36df860493dd6d4b85/docs/devices/Sonoff-4CH.md)
  (tasmota/docs at b52f59cd), which gives the 4CH, its R2 and its R3 one
  configuration, and links photographs of a first 4CH, marked `Sonoff 4CH V1.1`:
  [its module](https://github.com/arendst/arendst.github.io/blob/5a70349973b53312a84658ff7356f11473776c46/media/sonoff4ch_pins.jpg),
  labelled `PSF-A04`, and [its buttons](https://github.com/arendst/arendst.github.io/blob/5a70349973b53312a84658ff7356f11473776c46/media/sonoff4ch_gpio0.jpg),
  labelled `FW/IO0`, `IO9`, `IO10` and `IO14`.
- [ESPHome's guide to the 4CH](https://github.com/esphome/esphome-docs/blob/0be12a282edb7a04bd1f8155cc183ae3d16ba084/devices/sonoff_4ch.rst)
  (esphome-docs at 0be12a28, the last before its device guides were taken out):
  buttons 1 to 4 GPIO0, 9, 10 and 14, relays 1 to 4 GPIO12, 5, 4 and 15, each
  "and red LED", the blue LED GPIO13, inverted; an ESP8285. It names no
  revision; its chip is "encased in an aluminium cover", so a module, and its
  first button is labelled `FW/IO0`, as the first 4CH's. ESPHome's device pages
  (at a0dbbccd) have the 4CH Pro R2 alone.
- **Itead's own.** Its
  [wiki page for the first 4CH](https://web.archive.org/web/20170619202132/https://www.itead.cc/wiki/Sonoff_4CH),
  as the Internet Archive kept it on 19 June 2017: "an ESP8285 WiFi module
  based" switch, 90 to 250 V AC, "Max current: 10A", "Max Power: 2200W", the
  live wire to `L-In`, each channel's to `L1` to `L4`. Its
  [drawing of the board](https://web.archive.org/web/20180106115401/https://www.itead.cc/wiki/File:Sonoff_4CH_hardware.png),
  `Sonoff 4CH V1.0`, uploaded on 16 December 2016: buttons `E-FW/IO0`, `IO9`,
  `IO10` and `IO14`; LEDs `SLED`, `IO15`, `IO4`, `IO5` and `IO12`; terminals
  `GROUND`, `L4`, `L3`, `L2`, `L1`, `L_IN` and `N`. The wiki listed a schematic
  too, but the Archive has its page and not the file, Itead's own site turned
  the request away (HTTP 429), and no other copy was found: it was not read. A
  corner of it is in
  [Tasmota's page on adding a sensor](https://github.com/tasmota/docs/blob/b52f59cd682eaab455c15b36df860493dd6d4b85/docs/Expanding-4CH.md).
- [Sonoff's page for the 4CH R2 and Pro R2](https://web.archive.org/web/20190823154000/https://sonoff.tech/product/wifi-diy-smart-switches/4ch-r2-pro-r2),
  as the Archive kept it on 23 August 2019: its
  [table of the two](https://web.archive.org/web/20190823154000im_/https://sonoff.tech/wp-content/uploads/2019/03/4chr2vs4chpror2.jpg)
  has "433MHz RF Remote" and "Interlock/self-locking/inching modes" on the Pro R2
  alone, and gives the 4CH R2 "1Way", the Pro R2 "2Way".
- SonoffLAN's list (at 5f376c25) has no `4CH`, and gives `4CH Pro` UIID 4. The
  Homey eWeLink app (at 1ccba193) has no driver that takes `4CH`.

So the pins are sourced for the first 4CH and for the R2, and are the same. That
a device eWeLink calls `4CH` is either rests on the name and on its firmware.

## Which one eWeLink calls 4CH

Public logs of eWeLink accounts, from SonoffLAN and an earlier Home Assistant
integration, give each device's product model, the maker's name and the firmware model:

| Product model | Maker | Firmware model | Version | Where |
|---|---|---|---|---|
| `4CH` | Sonoff | `PSF-B04-GL` | 3.4.1 | [#70](https://github.com/peterbuga/HASS-sonoff-ewelink/issues/70) (March 2019) |
| `4CH` | Sonoff | `PSF-B04-GL` | 3.4.1 | [SonoffLAN #448](https://github.com/AlexxIT/SonoffLAN/issues/448) (April 2021) |
| `4CH` | Sonoff | `PSF-B04-GL` | 3.3.0 | [#164](https://github.com/peterbuga/HASS-sonoff-ewelink/issues/164) (October 2019) |
| `4CH Pro` | Sonoff | `PSF-B04-GL` | 3.3.0 | #164, the same account |
| `Sonoff 4CH`, two | Maker | `PSF-A04-GL` | 2.7.1 | one of April 2019, not linked here, as it shows its owner's keys |

All are UIID 4, which tells none of them apart.

- **It is not a 4CH Pro.** #164's owner has "4 CH e 4 CH PRO", one of each, and
  eWeLink gives them two product models. SonoffLAN's list and the Homey app name
  the Pros `4CH Pro` and `4CHPROR2`, and first stages show `4CHPROR2` and
  `4CHPROR3`: none is a bare `4CH`.
- **It is not the R3**, which reports `4CHR3`
  ([its research](../sonoff-4chr3/research.md#its-sonoff-firmware)).
- **The first 4CH or the R2.** The first 4CH's module is a `PSF-A04`, and the two
  devices whose firmware calls itself `PSF-A04-GL` are called `Sonoff 4CH`, not
  `4CH`. The R2 has no module, and no source gives it a product model of its own
  (`4CHR2` was seen in none). So `4CH` on `PSF-B04-GL` is taken to be the R2. It
  is an inference: the photographs show one first 4CH and one R2, and a first
  4CH made later with another module would fit too.

If it is a first 4CH, nothing here changes: its pins are the same.

A `4CH` on another firmware model is found as this kind by its product model,
and counts as a device the tool has not seen.

## Its rating

- **The first 4CH**, by Itead's wiki: 10 A, 2200 W. Its
  [shop's page](https://web.archive.org/web/20170817131736/https://www.itead.cc/sonoff-4ch.html),
  as the Archive kept it on 17 August 2017, has it in one table with the others:
  "10A", "2200W", under it the 4CH Pro's "10A/Gang", "2200W/Gang". So the 4CH's
  reads as all four outputs together, which neither page says in words.
- **The R2**: each relay is marked "10A 250VAC". NotEnoughTech, on the R3
  ([2 July 2020](https://notenoughtech.com/home-automation/sonoff-4ch-4chpro-joins-r3-revision/)),
  says it "keeps the electrical properties" of the R2, 10 A a channel and 16 A
  the device. Sonoff's own figure for the R2 was not found: the specification
  under its page of 2019 is a one-gang switch's.
- **Inductive loads**: Sonoff's guide to the R3 does not recommend them
  ([the R3's research](../sonoff-4chr3/research.md#what-it-is)); for the 4CH and
  the R2 no word was found.

**Mains, not dry contacts.** Itead's drawing has one `L_IN` and one terminal for
each channel's output, where the 4CH Pro's relays each have three of their own,
`NC`, `NO` and common, by
[its schematic](https://web.archive.org/web/20201201045700/https://www.itead.cc/wiki/File:Sonoff_4ch_pro-Schedmatic.pdf).
An owner of 4CH Pros wrote in
[a forum thread](https://community.home-assistant.io/t/sonoff-4chpro-r3/1015033)
that the 4CH R2 "apparently" has dry contacts, but had none to look at.

## No second chip

The 4CH Pros have an STM32 or another second chip that reads a 433 MHz receiver,
and on the R2 the buttons and the relays too
([the 4CH Pro R2's research](../sonoff-4chpror2/research.md#its-second-chip)).
On the 4CH, Itead's drawing and the photographs name the buttons and the relays'
LEDs by the ESP8285's own pins, and show no second processor or receiver. The
photographs show most of each board, not all of it.

**The module the template is on.** So the kind's template is not on Tasmota's
Sonoff 4CH Pro module, which switches a relay again as a button is let go after a
second or more, for that chip's presses. Blakadder's is on the Sonoff 4CH module
(7), which no code in Tasmota 16.0.0 treats otherwise than Sonoff Basic (1),
which the kind's is on
([the 4CH R3's research](../sonoff-4chr3/research.md#no-second-chip)).

**Relays that switch by themselves** are reported of 4CHs with wires added to
their buttons, a change to the device:

- [Tasmota #3652](https://github.com/arendst/Tasmota/issues/3652) (August 2018
  to April 2020), an R2 whose buttons were wired to relays about 1.5 metres
  away: relay 1 switched by itself, Tasmota's log showing its button's line go
  low and high again within a second. Its owner moved to relay 4, later fitted a
  capacitor, which held for some months, then gave the device up. Two others
  wrote that they had the same, one with wires of 15 metres, one of 12 inches;
  they do not say of what device.
- Tasmota #6479 (September 2019), four 4CH "v2" with wall switches wired to
  their buttons through filters, which did it on Tasmota 6.6.0 and not on
  Sonoff's firmware. Its owner found that it stopped with the buttons left out
  of the template. It is not linked here, as its log names its owner's Wi-Fi.

The tool gives this device's Tasmota no option against it.

## Its Sonoff firmware

A [first stage sent in](../../docs/espressif-research.md#learning-the-firmware-name)
from a 4CH (seen 24 December 2026) shows the firmware model `PSF-B04-GL` on
3.4.0, offered 3.8.2. A first stage gives the model, the version and the file
offered, nothing of the board or the app it runs. The logs above have 3.4.1 and
3.3.0; the tool turns down a version before 3.4.0
([why](../../docs/espressif-research.md#sonoffs-earlier-record-esp8266)).

The 3.8.2 is the two files FlashDumps publishes as
`SONOFF_Dual-R2-TwoGang_(FWSWES-0485)_ESP8266_v3.8.2_user1.bin` and
`..._user2.bin` (`B04_USER1` and `B04_USER2` in
[`flash.py`](../../tools/espressif/emulator/esp8266/flash.py)), the Dual R2's
own build ([the Dual R2's research](../sonoff-dualr2/research.md#its-sonoff-firmware-and-flash)).
Its 3.4.1 is public too, as FlashDumps'
`eWeLink_Sonoff-4CH-Pro_(FWSWES-0485)_ESP8266_v3.4.1_user1.bin`; the public apps
of that build have no 3.4.0
([the 4CH Pro R3's research](../sonoff-4chpror3/research.md#its-sonoff-firmware)).

**Interlock and inching.** Sonoff's table of 2019 gives the R2 neither, but the
three `4CH`s in the logs report the settings for them (`pulses` and `lock`). So
eWeLink may offer them on a 4CH. A conversion to Tasmota carries both, one to
ESPHome neither. What each does, where the firmware keeps them and what a readout does
to them is in
[the 4CH R3's research](../sonoff-4chr3/research.md#interlock-and-inching), on the
same 3.8.2.

## Its flash

No 4CH's whole flash is published. So the test copy is the default, the S26R2's
public flash (`DONOR` in `flash.py`), with the 3.8.2 above in user1, as for every
kind with no public flash of its own; its factory record is made to name
`PSF-B04-GL`, the model the app names.

## In the emulator

The ESP8266 emulator's check (`tools/repo/emulator_check.py sonoff-4ch`)
builds its test copy with `flash.py --device sonoff-4ch`: the S26R2's public
flash with the 3.8.2 above in user1, its identity made up, its factory record
naming `PSF-B04-GL`, its account at the stub naming the product `4CH` and the
model `PSF-B04-GL`, and the stub offering it both halves of that 3.8.2, as
eWeLink does. Its `uiid` is -1 there; a real one's 4 was not exercised.

Seen on 24 December 2026, the whole check passed on two emulators, its exit
status 0, all ten results passing:

- **The readout.** The tool, run unattended on a computer on the device's
  Wi-Fi, took it as a 4CH (its summary naming it `4CH 3.8.2`), read it
  out from Sonoff's 3.8.2 and restarted it into that firmware, which came back
  online at the stub by itself; the readout it kept was whole, and that copy,
  started as it is on the chip it is sealed for, ran Sonoff's firmware.
- **The conversions.** ESPHome and Tasmota each started on it with the pins
  above, each run passing its end-of-run checks and its report saying the
  Sonoff identity was kept, and the backup the tool took first put Sonoff's
  firmware back.
- **Its first button** (GPIO0) switched relay 1 (GPIO12) on every firmware
  each way ended on.

**On 3.4.1**, a version a `4CH` in a public log has, the check was run again the
same day (`AUTOFLASH_ESP8266_EMU_STOCK_APP` to
[`check.py`](../../tools/espressif/emulator/esp8266/check.py)) with the 3.4.1
above, which FlashDumps publishes as the 4CH Pro's, as the app the device runs,
the stub still offering 3.8.2. It passed whole, exit status 0, all ten results
passing as above, the readout's summary naming it `4CH 3.4.1` and each
conversion's run saying `From: Sonoff 3.4.1`. Whether that is byte for byte what
a 4CH reporting 3.4.1 runs is not known; its 3.4.0 was not run.

**By hand**, on the same test copy, the same day, each button's line held low 0.4
seconds switched its own relay on Sonoff's 3.8.2 and on Tasmota: GPIO0 GPIO12,
GPIO9 GPIO5, GPIO10 GPIO4 and GPIO14 GPIO15. Its ESPHome, the 4CH R3's but for
its name, had the first pressed alone;
[the R3's](../sonoff-4chr3/research.md#in-the-emulator) had all four.

**Interlock and inching on Tasmota**: on that copy, with
`Backlog Interlock 1,2; Interlock 1`, switching relay 2 on switched relay 1 off,
and with `PulseTime3 130` relay 3 went off about 30 seconds after it came on. For
all four relays, `Interlock 1,2,3,4` was tried on the 4CH R3's, whose template
differs in its name alone.

The emulator puts the buttons and relays on the pins above, so their switching
shows the firmware follows those pins, nothing about a real 4CH's board. The
readouts were kept, not sent, so the check did not show them reaching the
readout service.

## Questions still open

- Whether a device eWeLink calls `4CH` is the R2, the first 4CH, or some of
  each: a real one's readout with a photo of its board and label would say.
- Whether the tool's installer goes into the 3.4.0 a `4CH` reports as into 3.4.1
  and 3.8.2.
- Whether the status LED switches relay 4 on as the device starts, as ESPHome's
  page says of the 4CH Pro R2.
- Whether a real 4CH's boot.bin and flash chip are the S26R2's, and whether it
  starts the ESPHome and Tasmota the tool installs: the emulator has neither its
  ESP8285 nor its flash chip.
