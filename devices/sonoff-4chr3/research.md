# Sonoff 4CH R3: research

What was found out about the 4CH R3, the device eWeLink calls `4CHR3`.
What it shares with the S20, whose route it takes, is in
[the S20's research](../sonoff-s20/research.md), what its firmware shares
with the Dual R2's in
[the Dual R2's build](../../docs/espressif-research.md#the-dual-r2s-build),
and what every ESP8266 Sonoff shares in
[espressif-research.md](../../docs/espressif-research.md).

## What it is

Sources seen (24 December 2026):

- [Blakadder's template `sonoff_4CHR3`](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_4CHR3)
  (at 30d9c9b1), "Sonoff 4CHR3", model M0802010003, added 12 July 2020,
  `{"NAME":"Sonoff 4CHR3","GPIO":[17,255,255,255,23,22,18,19,21,56,20,24,0],"FLAG":0,"BASE":7}`,
  in Tasmota's format before 9.1.
  [Its picture](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/assets/device_images/sonoff_4CHR3.webp)
  shows the label: "4CH", "Model: 4CHR3", "Input: AC 100-240V 16A Max",
  "Output: AC 100-240V 10A/Gang 16A/Total", FCC ID `2APN54CHR3`; and the
  terminals, `L` marked In, `L1` to `L4` marked Out, and `N`.
- [`TEMPLATES.md` in Tasmota 16.0.0](https://github.com/arendst/Tasmota/blob/v16.0.0/TEMPLATES.md)
  carries it, `Sonoff 4CHR3`,
  `{"NAME":"Sonoff 4CHR3","GPIO":[32,1,1,1,226,225,33,34,224,320,35,227,0,0],"FLAG":0,"BASE":7}`.
- Tasmota's own Sonoff 4CH module (`SONOFF_4CH` in
  [`tasmota_template.h`, Tasmota 16.0.0](https://github.com/arendst/Tasmota/blob/v16.0.0/tasmota/include/tasmota_template.h),
  "Sonoff 4CH (ESP8285)") has the same pins, its comments giving each relay's
  pin that relay's LED too. Its
  [device page](https://github.com/tasmota/docs/blob/b52f59cd682eaab455c15b36df860493dd6d4b85/docs/devices/Sonoff-4CH.md)
  (tasmota/docs at b52f59cd) says the 4CH, its R2 and its R3 "use the same
  configuration but have slightly different boards", the R3's marked
  `4CH R3 V1.1`.
- NotEnoughTech,
  [Sonoff 4CH & 4CHPRO joins R3 revision](https://notenoughtech.com/home-automation/sonoff-4ch-4chpro-joins-r3-revision/)
  (2 July 2020), "Further probing reveals" relays GPIO12, 5, 4 and 15 and
  buttons GPIO0, 9, 10 and 14 for channels 1 to 4; the ESP8285 on the main
  board; 10 A a channel, 16 A the device.
- An owner's ESPHome for a 4CHR3 in
  [a Home Assistant forum thread](https://community.home-assistant.io/t/sonoff-4chpro-r3/1015033)
  (June 2026): the same relays and buttons, `status_led` on GPIO13 inverted,
  board `esp8285`.
- [Itead's page for the two R3s](https://itead.cc/product/sonoff-4ch-r3-pro-r3/):
  the 4CHR3 100-240 V AC, 10 A and 2200 W a gang, 16 A and 3500 W in all; the
  4CHPROR3 9-23 V DC too, 10 A a gang, 40 A in all, "dry contact", and "an
  additional function for RF control". On both, self-locking, interlock and
  inching (0.5 to 3600 seconds) are set in eWeLink.
- Sonoff's own page and guide for them,
  [as the Internet Archive kept it on 6 August 2020](https://web.archive.org/web/20200806200222/https://sonoff.tech/product/wifi-diy-smart-switches/4chr3-4chpror3),
  as today's turned the request away (HTTP 429). Of the 4CHR3: it needs a
  neutral wire; 10 A a gang and **15 A** in all, 3500 W; "Can it work with
  inductive loads? It's not recommended. The rush current will destroy the
  device."; "Can it learn 433MHz RF remote controllers? No, it can't."; with
  interlock on, inching does nothing. The same guide has a wiring diagram for
  an AC motor above that answer.
- SonoffLAN issue
  [#1111](https://github.com/AlexxIT/SonoffLAN/issues/1111) (February 2023):
  one account's `4CHR3` and `4CHPROR3`, two products, each UIID 4 with four
  channels, both 3.5.1, before their owner updated the firmware in eWeLink. Its
  log does not give their firmware model.

Not read: the FCC filing's user manual, label and internal photos
([`2APN54CHR3`](https://fccid.io/2APN54CHR3), granted 1 August 2019), as
fccid.io refused them (HTTP 403); and CNX Software's article on the R3s, which
refused too (HTTP 403). ESPHome's device pages (at a0dbbccd) have none for it,
nor has the Homey eWeLink app (at 1ccba193) a driver that takes `4CHR3`.

So the pins are sourced, by sources that name the 4CHR3, which is the name on
the device itself and eWeLink's. No source shows a board beside its product
model in an eWeLink account.

## No second chip

The 4CH Pros have an STM32 or another second chip that reads a 433 MHz
receiver, and on the R2 the buttons and the relays too
([the 4CH Pro R2's research](../sonoff-4chpror2/research.md#its-second-chip)).
The 4CHR3 takes no remotes, and no source seen names a second chip on it. Its
board was not seen: the FCC's photos would show it.

**The module the template is on.** So the kind's template is not on Tasmota's
Sonoff 4CH Pro module, which switches a relay again as a button is let go after a
second or more, for that chip's presses. Blakadder's is on the Sonoff 4CH module
(7). No code in Tasmota 16.0.0 names that module but the table that gives its
pins (searched for `SONOFF_4CH`, and for each place `module_type` is compared),
so with the pins in the template it does as Sonoff Basic (1), which the kind's
is on, as most are. Its gestures and `Reset 1` on a button held 40 seconds are
that module's
([`support_button_v4.ino`](https://github.com/arendst/Tasmota/blob/v16.0.0/tasmota/tasmota_support/support_button_v4.ino)),
as [the 4CH Pro R3's research](../sonoff-4chpror3/research.md#its-second-chip)
has them. No report seen has a 4CHR3's button line held low with nobody at it,
so its Tasmota is given no option against that.

## Its Sonoff firmware

A [first stage sent in](../../docs/espressif-research.md#learning-the-firmware-name)
from a 4CHR3 (seen 24 December 2026) shows the firmware model `PSF-B04-GL` on
3.8.2, offered 3.8.2. A first stage gives the model, the version and the file
offered, nothing of the board or the app it runs.

The 3.8.2 is the two files FlashDumps publishes as
`SONOFF_Dual-R2-TwoGang_(FWSWES-0485)_ESP8266_v3.8.2_user1.bin` and
`..._user2.bin` (`B04_USER1` and `B04_USER2` in
[`flash.py`](../../tools/espressif/emulator/esp8266/flash.py)), the Dual R2's
own build ([the Dual R2's research](../sonoff-dualr2/research.md#its-sonoff-firmware-and-flash)).
It carries eWeLink's inching settings (`pulses`, `pulseWidth`) and an interlock
(`lock`), strings read from its user1
([what they do](#interlock-and-inching)). A conversion to Tasmota carries
both, from the backup; one to ESPHome neither.

## Its flash

No 4CHR3's whole flash is published. So the test copy is the default, the
S26R2's public flash (`DONOR` in `flash.py`), with the 3.8.2 above in user1, as
for every kind with no public flash of its own; its factory record is made to
name `PSF-B04-GL`, the model the app names.

## In the emulator

The ESP8266 emulator's check (`tools/repo/emulator_check.py sonoff-4chr3`)
builds its test copy with `flash.py --device sonoff-4chr3`: the S26R2's public
flash with the 3.8.2 above in user1, its identity made up, its factory record
naming `PSF-B04-GL`, its account at the stub naming the product `4CHR3` and the
model `PSF-B04-GL`, and the stub offering it both halves of that 3.8.2, as
eWeLink does. Its `uiid` is -1 there; a real one's 4 was not exercised.

Seen on 24 December 2026, the whole check passed on two emulators, its exit
status 0, all ten results passing:

- **The readout.** The tool, run unattended on a computer on the device's
  Wi-Fi, took it as a 4CH R3 (its summary naming it `4CHR3 3.8.2`), read it
  out from Sonoff's 3.8.2 and restarted it into that firmware, which came back
  online at the stub by itself; the readout it kept was whole, and that copy,
  started as it is on the chip it is sealed for, ran Sonoff's firmware.
- **The conversions.** ESPHome and Tasmota each started on it with the pins
  above, each run passing its end-of-run checks and its report saying the
  Sonoff identity was kept, and the backup the tool took first put Sonoff's
  firmware back.
- **Its first button** (GPIO0) switched relay 1 (GPIO12) on every firmware
  each way ended on.

**On 3.4.1**, the check was run again the same day
(`AUTOFLASH_ESP8266_EMU_STOCK_APP` to
[`check.py`](../../tools/espressif/emulator/esp8266/check.py)) with the 3.4.1 of
that build FlashDumps publishes as the 4CH Pro's
([which](../sonoff-4chpror3/research.md#its-sonoff-firmware)) as the app the
device runs, the stub still offering 3.8.2. It passed whole, exit status 0, all
ten results passing as above, the readout's summary naming it `4CHR3 3.4.1` and
each conversion's run saying `From: Sonoff 3.4.1`. No 4CHR3 is known to report
3.4.1: it is an earlier app of its build, not one of its own versions seen.

**Each button's line, by hand.** The check presses the first button alone. On the
same test copy, the same day, each line was held low for a time on each
firmware, and the relays' pins read:

| Held low | Sonoff's 3.8.2 | This project's ESPHome | Tasmota, as the tool sets it up |
|---|---|---|---|
| GPIO0, 0.4 s | GPIO12 switched as it was let go | as it went low | as it was let go |
| GPIO9, 0.4 s | GPIO5, as it was let go | as it went low | as it was let go |
| GPIO10, 0.4 s | GPIO4, as it was let go | as it went low | as it was let go |
| GPIO14, 0.4 s | GPIO15, as it was let go | as it went low | as it was let go |
| GPIO0, 3 s | not tried | once, as it went low | once, as it was let go |
| GPIO0, 6 s | not tried | once, as it went low | nothing |

On Tasmota two quick presses of GPIO0 switched relay 2, three relay 3 and four
relay 4. That six open its setup network and that 40 seconds run `Reset 1` was
not tried on this copy: on Tasmota's Sonoff Basic module both were seen on
[the Sonoff RF's](../sonoff-rf/research.md#what-a-remote-does-after-a-conversion).

The emulator puts the buttons and relays on the pins above, so their switching
shows the firmware follows those pins, nothing about a real 4CHR3's board. The
readouts were kept, not sent, so the check did not show them reaching the
readout service.

## Interlock and inching

Tried in the emulator on 24 December 2026, on the test copy above, set through
the stub as the eWeLink app sets them. What Sonoff's 3.8.2 does with each is in
[the Dual R2's build](../../docs/espressif-research.md#its-interlock-and-inching):
interlock lets only one of all four relays be on, which is also what
[Sonoff's guide](https://web.archive.org/web/20200806200222/https://sonoff.tech/product/wifi-diy-smart-switches/4chr3-4chpror3)
says of the 4CHPROR3's.

**Where they are kept.** In clear, in a record of 44 bytes for each change, a relay
switched included, written in slots in turn in the two sectors at 0x7C000 and
0x7D000, with 0x7E000 saying which is the newest. How the firmware finds it, and
what a power cut during a save leaves, is in
[the ESP8266 builds' inching](../../docs/espressif-research.md#inching-and-interlock-on-the-esp8266-builds).
A record holds:

| Bytes | What |
|---|---|
| 0 to 3 | each channel's power-on state: 0 off, 1 on, 2 as it was |
| 4 to 7 | each relay's state, 1 on |
| 8 | an earlier version's one inching for all four channels, 1 on; 0 in every record seen |
| 9 to 11 | not used |
| 12 to 15 | its time in milliseconds; 1000 in every record seen |
| 16 to 19 | each channel's inching, 1 on |
| 20 to 35 | each channel's inching time in milliseconds, four bytes each, the lowest first |
| 36 | interlock, 1 on |
| 37 to 43 | `FF` |

Each was read by setting it and looking for what changed. The first record in
each sector is the S26R2's own, of another shape.

**As the power returns** (28 December 2026), a relay with inching is off, whatever
its power-on state, and with interlock every relay is:

| Set | On as the power went | On after |
|---|---|---|
| channel 1 power-on state on, inching 5 s; channel 2 on; channel 3 as it was, inching 60 s | relay 3 | relay 2 alone |
| interlock | relay 3 | none |

**In a readout.** On four test copies, the pins read about five times a second
from the readout's start until 40 seconds after it ended:

| Set | On as it began | During the readout, and after |
|---|---|---|
| interlock | relay 1, or 2 | the same relay on throughout, no other; interlock on after, by its record and by the buttons |
| inching, 3 s on relay 4 | relay 1 | relay 1 on throughout; inching on after, relay 4 off by itself about 3 s after its button |
| inching, 240 s on relay 4 | relays 1 and 4 | both on throughout, and relay 4 still on 570 s after it was switched on; switched off and on again by its button, it went off after 240 s |

So the settings are kept, and Sonoff's firmware does not count again the time of
a relay it finds on as it starts. The installer switches no relay. But the
emulator keeps its pins as they were through a restart, driven and high, which a
real chip may not, so none of this shows what a real relay does then. After a
power cut, each channel's power-on state being off, every relay was off, and both
settings still held.

**On Tasmota**, on the test copy as the tool converted it, the outputs read on
GPIO12, 5, 4 and 15:

| Typed | Relays 1, 2, 3, 4 and 1 switched on in turn |
|---|---|
| nothing, as converted | 1 to 4 all on together |
| `Backlog Interlock 1,2,3,4; Interlock 1` | one on at a time, each going off as the next came on |
| `Backlog Interlock 1,2; Interlock 1` | 1 and 2 never on together, 3 and 4 on beside either |

The buttons kept to it as the network did, and it held after a power cut, after
which the relay last on came back on. `PulseTime3 130` switched relay 3 off about
30 seconds after it came on.

## Questions still open

- Whether the board of a device eWeLink calls `4CHR3` is the one the sources
  describe, and has no second chip: a real one's readout, or a photo of its
  board, would say.
- Whether the status LED switches relay 4 on as the device starts, as
  ESPHome's page says of the 4CH Pro R2. The owner's ESPHome above uses that
  LED, and does not mention it.
- What a real one's relays do as it restarts for a readout, and after it.
- Whether the tool's installer goes into its 3.5.1 and 3.6.0 as into 3.4.1 and
  3.8.2.
- Whether a real 4CHR3's boot.bin and flash chip are the S26R2's, and whether it
  starts the ESPHome and Tasmota the tool installs: the emulator has neither its
  ESP8285 nor its flash chip.
