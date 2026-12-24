# Sonoff TX 3-gang: research

What was found out about the TX 3-gang, the device eWeLink calls `TX3C`.
What it shares with the S20, whose route it takes, is in
[the S20's research](../sonoff-s20/research.md), what its firmware shares
with the Dual R2's in
[the Dual R2's build](../../docs/espressif-research.md#the-dual-r2s-build),
and what every ESP8266 Sonoff shares in
[espressif-research.md](../../docs/espressif-research.md).

## What it is

Sources seen (24 December 2026):

- [Itead's page for the TX series](https://itead.cc/product/sonoff-tx-series-wifi-smart-wall-switches/):
  one to three gangs, sold as T0 (EU, UK, US), T1 (EU, UK), T2 and T3 (EU, UK,
  US), "T1, T2 and T3 support 433MHz remote controller". Its output ratings,
  at AC 100-240 V, name one, two and three gangs `1C`, `2C` and `3C`:

  | | One-gang | Two-gang | Three-gang |
  |---|---|---|---|
  | EU | 2 A | 2 A a gang, 4 A in all | **1 A a gang, 3 A in all** |
  | UK, US | 2 A | 2 A a gang, 4 A in all | 2 A a gang, 6 A in all |

  [Sonoff's own page](https://sonoff.tech/product/smart-wall-switches/tx-series/)
  gives the T2 and T3 EU the same. Neither names a kind of load, or dimming.
  Itead's page [as the Internet Archive kept it on 26 January 2021](https://web.archive.org/web/20210126051723/https://www.itead.cc/sonoff-tx-series-wifi-smart-wall-switches.html)
  also said "Neutral Wire is required", and that the TX series "are not single
  wire wall switches"; today's does not say it either way.
- [Blakadder's templates](https://github.com/blakadder/templates/tree/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates)
  (at 30d9c9b1) for the TX three-gang: `sonoff_TX-T0US3C`, `sonoff_TX-T3EU3C`
  and `sonoff_TX-T3US3C`, each
  `"GPIO":[17,255,0,255,23,22,18,19,21,158,0,0,0],"FLAG":0,"BASE":30`, in
  Tasmota's format before 9.1. The T3 EU's page has photos, and says it was
  tested on the EU version; the T0 US's says GPIO0 is at R19 on version 1.x of
  the board and at R18 on 2.0.1, so there has been more than one.
- [`TEMPLATES.md` in Tasmota 16.0.0](https://github.com/arendst/Tasmota/blob/v16.0.0/TEMPLATES.md)
  carries those three, each
  `"GPIO":[32,1,0,1,226,225,33,34,224,576,0,0,0,0],"FLAG":0,"BASE":30`, and
  the earlier T1 UK and US three-gang's, which differ in GPIO2, free, and
  GPIO13, a plain inverted LED (320).
- Tasmota's own Sonoff T1 3CH module (`SONOFF_T13` in
  [`tasmota_template.h`, Tasmota 16.0.0](https://github.com/arendst/Tasmota/blob/v16.0.0/tasmota/include/tasmota_template.h),
  "Sonoff T1 3CH (ESP8285)"): the earlier T1's template.
- Tasmota's device pages (at
  [b52f59cd](https://github.com/tasmota/docs/tree/b52f59cd682eaab455c15b36df860493dd6d4b85/docs/devices)):
  `Sonoff-TX-Series.md`, "The boards are the same for all the series with only
  a difference in the T0 which has no RF chip";
  `Sonoff-TX-T0-Touch-1CH-2CH-3CH----US.md`, a board `T0US TOUCH v1.0`, its one-
  to three-gang "physically the same", an ESP8285, 1 MB, DOUT, set to the T1 3CH
  module; and `Sonoff-T1.md`, on the earlier T1
  ([below](#its-second-chip)), which says the TX US two- and three-gang's board
  is "different again".
- [ESPHome's page](https://github.com/esphome/esphome-devices/blob/a0dbbccd6f601c92c17ccdc2af97a0bb829eec94/src/docs/devices/Sonoff-T1-T2-T3/index.md)
  (at a0dbbccd), "Sonoff T1/T2/T3 Touch Wall Switch (R1)", whose "T3" is a
  three-gang; it does not name the TX series. Its page for the T1 R2 has no
  three-gang.
- [ESPurna's wiki](https://github.com/xoseperez/espurna/wiki/Hardware-Itead-Sonoff-T1)
  (at 4e8798ef), for the earlier T1.
- An owner's word in [Tasmota #5918](https://github.com/arendst/Tasmota/issues/5918)
  (15 July 2019): a TX EU three-gang, flashed and set to T1 3CH, "No issues what
  so ever".
- [SonoffLAN](https://github.com/AlexxIT/SonoffLAN/blob/5f376c25c89fcd7cd198d2e4b6fb5bb4a24a2a6c/DEVICES.md)
  (at 5f376c25): `TX3C`, UIID 8, three channels, on 3.8.0. Its code's comment
  for UIID 8 is "Sonoff T1 3CH" (`core/devices.py`).

The Homey eWeLink app (at 1ccba193) has no driver for a three-gang T1 or TX.
Not read: the FCC filings' manual and internal photos
([`2APN5T0US`](https://fccid.io/2APN5T0US) and
[`2APN5T2T3US`](https://fccid.io/2APN5T2T3US)), as fccid.io refused them
(HTTP 403). Its grant notes were read: each had a change granted in December
2021, on the T0US part of the LED circuit taken out and a connector's pins
rewired, on the T2T3US a chip replaced outside the radio.

So the pins are sourced for a TX three-gang. That a device eWeLink calls `TX3C`
is one rests on the name, and on SonoffLAN giving it three channels. Which of
the T0 to T3 it is, in which size, no source says; every one of them may be.

## Its pins

Touch panels 1 to 3 GPIO0, GPIO9 and GPIO10; relays 1 to 3 GPIO12, GPIO5 and
GPIO4; LED GPIO13, inverted; GPIO1 and GPIO3 free. The three TX templates, the
T1's templates and module, ESPHome's page and ESPurna's wiki agree on each.

Two things differ between sources:

- **Which panel is the second.** Tasmota's page for the earlier T1 has GPIO9 go
  low for the third touch panel and GPIO10 for the second, where every other
  source has them the other way. It does not say on what board. Sonoff's
  firmware switches GPIO5 from GPIO9 and GPIO4 from GPIO10, as the tool's
  Tasmota and ESPHome do: whichever panel is on which line, it switches the
  relay it switched before.
- **GPIO13.** The TX templates make it Tasmota's Wi-Fi LED (576), the T1's a
  plain LED (320), which Tasmota lights with the relays, or on its T1 modules
  while all are off
  ([`support_tasmota.ino`](https://github.com/arendst/Tasmota/blob/v16.0.0/tasmota/tasmota_support/support_tasmota.ino#L1370-L1376)).
  The kind has the TX templates'. With it so, their module (30) and the Sonoff
  Basic the kind's template is on (1) do the same: that code is the one place
  in Tasmota 16.0.0 that treats a T1 module otherwise (searched for
  `SONOFF_T13`).

The TX 2-gang's templates have the plain LED, and GPIO2 free: apart from those
and the third panel and relay, the pins are the same.

## Its second chip

Tasmota's page for the earlier T1
([`Sonoff-T1.md`](https://github.com/tasmota/docs/blob/b52f59cd682eaab455c15b36df860493dd6d4b85/docs/devices/Sonoff-T1.md))
has a Silabs EFM8BB1 beside the ESP8285, wired, it says, to:

- the touch chip's three outputs, and the radio's, a SYN470R;
- the panels' three LEDs, and a buzzer;
- the ESP8285's GPIO0, GPIO9 and GPIO10, and its reset;
- the three relays, whose state is set on the ESP8285's GPIO12, GPIO5 and GPIO4.

By that page it "ties the signal line for each button low, for the full
duration of the keypress". It pairs a 433 MHz remote itself, on Tasmota as on
Sonoff's firmware: a panel held about 7 seconds, one beep, then the remote's
button; two beeps to forget one. How long it holds a line for a remote's code,
no source says.

No source names such a chip on a TX board. That the T1, T2 and T3 of the TX
series have one, reading the remotes, is taken from their radio and from their
lines being the T1's. A T0 has no radio, and what reads its panels no source
says.

GPIO15 that page leaves unknown, with perhaps a pull-down alone on it, and
GPIO14 no source mentions.

## Touches nobody made

**The T1.** [Tasmota #5449](https://github.com/arendst/Tasmota/issues/5449) (337
comments, March 2019 to March 2022) has owners of T1s whose relays switched with
nobody near, about every 6 to 8 hours on one: Tasmota's log shows a button's
press, and the switch beeps as for a long touch. Most are US three-gangs; there
are one- and two-gangs too, some EU ones, and a one-gang with ESP Easy. Not all
do it: one owner had four of fourteen.

- **On Sonoff's firmware too, less often.** Several had none on it, two over two
  weeks or so. But one owner's untouched three-gang
  [switched after four days](https://github.com/arendst/Tasmota/issues/5449#issuecomment-502887538), and two untouched switches of theirs
  [did later](https://github.com/arendst/Tasmota/issues/5449#issuecomment-546822501); another owner's three-gang did it while linked to
  eWeLink ([no Tasmota on it](https://github.com/arendst/Tasmota/issues/5449#issuecomment-533512766)).
- **What owners blamed:** the touch chip's sensitivity (some changed its
  capacitor, which cured some and not others), radio interference, the power
  supply and Tasmota's version. With the glass off it stopped, for all but one
  who tried.
- **Tasmota's author** put it down to the switch, as the second chip's beep
  shows it saw the touch as well, made an option against it (below), and later
  wrote that the issue was closed ["concluding it's a hardware issue"](https://github.com/arendst/Tasmota/issues/5449#issuecomment-524073976).
- **Tasmota 8.1.** From March 2020 seven owners wrote that it had ended with
  8.1, one of them on [14 switches](https://github.com/arendst/Tasmota/issues/5449#issuecomment-602284726); what changed there none says.

**The TX.** Few reports, and mixed:

- A T3 EU did it [on Sonoff's firmware from day one](https://github.com/arendst/Tasmota/issues/5449#issuecomment-816212363), every 30
  minutes, and less often on Tasmota 9.3.1; the remedy below made it better, not
  gone.
- A T3 US three-gang stopped for some days when moved to another room,
  [then did it again](https://github.com/arendst/Tasmota/issues/5449#issuecomment-534984455); with Tasmota 8.1 its owner wrote that it had
  ended.
- A T2 EU one-gang and two-gang did it on Tasmota and
  [not on Sonoff's firmware](https://github.com/arendst/Tasmota/issues/5449#issuecomment-546611381).
- Five T2 US three-gangs [had none](https://github.com/arendst/Tasmota/issues/5449#issuecomment-545766449) on Tasmota, the first over six
  weeks, nor had [another owner's](https://github.com/arendst/Tasmota/issues/5449#issuecomment-553132208) T2 EU one-gang and two-gang when
  just fitted, nor "several T3s" [since 8.1](https://github.com/arendst/Tasmota/issues/5449#issuecomment-816271908).
- T2 three-gangs did it several times a day until
  [Tasmota 8.1](https://github.com/arendst/Tasmota/issues/5449#issuecomment-600025100), their owner says.
- [#8420](https://github.com/arendst/Tasmota/issues/8420) (May 2020): a TX T3
  with three panels on Tasmota 8.2.0 did it, and
  [no more with 8.3](https://github.com/arendst/Tasmota/issues/8420#issuecomment-629679933).

None is of Tasmota 16, or of ESPHome.

**The lost settings were not shown to be a long touch's.** One owner in #5449
found a switch ["gone back to a sonoff basic"](https://github.com/arendst/Tasmota/issues/5449#issuecomment-500099134). Tasmota's author
saw the same on their own, and [found it to be](https://github.com/arendst/Tasmota/issues/5449#issuecomment-500137609) many restarts in a
row from an exception, which syslog and the clock's update caused and which
[was fixed](https://github.com/arendst/Tasmota/issues/5449#issuecomment-500205249) then. In
[#5917](https://github.com/arendst/Tasmota/issues/5917) (June 2019) T1 two- and
three-gangs with syslog on lost theirs too. The author first suspected a long
touch and named `SetOption1` and `SetOption13`, but the owner
[had both set already](https://github.com/arendst/Tasmota/issues/5917#issuecomment-499066268).
No T1 or TX is reported to have held a line for 40 seconds.

**Tasmota's remedy.** The option its author made for this is `SetOption40`, a
tenth of a second for each 1: [with `SetOption1 1` and `SetOption13 0`](https://github.com/arendst/Tasmota/issues/5449#issuecomment-503507144),
`SetOption40 10` drops a touch held for more than a second. Tasmota's T1 page
says to try `ButtonDebounce` and `SetOption40`, and gives no values. Owners had
far fewer touches with it, one with 15 switches a light "perhaps once in two
weeks", ["not 100%"](https://github.com/arendst/Tasmota/issues/5449#issuecomment-545742476). `ButtonDebounce` at 100 to 500 made them rarer
for some, not gone; one who first thought 500 a cure
[wrote later that it was not](https://github.com/arendst/Tasmota/issues/5449#issuecomment-500043843).

The tool gives this device none of these: they are for an owner whose switch
does it, as `SetOption1 1` has a price. In Tasmota 16.0.0
([`support_button_v4.ino`](https://github.com/arendst/Tasmota/blob/v16.0.0/tasmota/tasmota_support/support_button_v4.ino))
it stops the six presses that run `WifiConfig 2` as well as the hold that runs
`Reset 1`. Then the way to a setup network is seven quick power cycles, which
erase the flash from Tasmota's settings on, Rule3 and the device's kept Sonoff
identity with them (`UpdateQuickPowerCycle` and `SettingsErase(3)` in
[`settings.ino`](https://github.com/arendst/Tasmota/blob/v16.0.0/tasmota/tasmota_support/settings.ino);
read, not run).

**A line held 40 seconds** (`IMMINENT_RESET_FACTOR` times `SetOption32`) on that
code runs `Reset 1`, which clears Rule3 with the rest. So it does on every device
the tool puts on Tasmota's Sonoff Basic module, unless given `SetOption1 1`; the
tool leaves it so here, as no report shows a T1 or TX doing it by itself. That a
line held over 4 seconds (`SetOption32`) switches nothing, and that two or three
presses of the first button switch relay 2 or 3, are Tasmota's defaults too.

On Tasmota's Sonoff 4CH Pro module, which the
[4CH Pro R2](../sonoff-4chpror2/research.md#its-second-chip) has for its second
chip, a press of a second or more switches a relay twice. No source puts a T1
or TX on it.

## Its Sonoff firmware

[First stages sent in](../../docs/espressif-research.md#learning-the-firmware-name)
from TX3Cs (seen 24 December 2026) show the firmware model `PSF-B04-GL` on
3.5.1 and 3.7.6, offered 3.8.2. A first stage gives the model, the version and
the file offered, nothing of the board or the app it runs. SonoffLAN's issues
have TX3Cs of other owners: on `PSF-B04-GL`
[3.4.0](https://github.com/AlexxIT/SonoffLAN/issues/141) and
[3.4.1](https://github.com/AlexxIT/SonoffLAN/issues/401) (2020 and 2021), and one
on [3.8.0](https://github.com/AlexxIT/SonoffLAN/issues/1618) (2025), UIID 8,
whose log does not give its firmware model.

The 3.8.2 is the two files FlashDumps publishes as
`SONOFF_Dual-R2-TwoGang_(FWSWES-0485)_ESP8266_v3.8.2_user1.bin` and
`..._user2.bin` (`B04_USER1` and `B04_USER2` in
[`flash.py`](../../tools/espressif/emulator/esp8266/flash.py)), the Dual R2's
own build ([the Dual R2's research](../sonoff-dualr2/research.md#its-sonoff-firmware-and-flash)).
Two earlier apps of that build are public: a 3.5.1 and a 3.4.1
([the TX 2-gang's research](../sonoff-tx2c/research.md#its-sonoff-firmware)).
Whether the 3.5.1 is byte for byte what a TX3C reporting 3.5.1 runs is not known.

**Its fourth channel.** That build drives four outputs whatever the device, the
fourth GPIO15 from GPIO14
([the Dual R2's build](../../docs/espressif-research.md#the-dual-r2s-build)).
The TX3Cs in those SonoffLAN issues report four outlets, the fourth off in each
log; SonoffLAN shows three. The templates leave both pins unused, so as far as
sources show it switches nothing on a three-gang. Whether eWeLink's app shows a
fourth switch was not looked into.

## Its flash

No TX3C's whole flash is published. So the test copy is the default, the
S26R2's public flash (`DONOR` in `flash.py`), with the 3.8.2 above in user1, as
for every kind with no public flash of its own; its factory record is made to
name `PSF-B04-GL`, the model the app names.
FlashDumps' two-gang wall switch, whose app the second check runs, is on that
firmware too, but which product it is has not been settled
([its flash](../sonoff-tx2c/research.md#its-flash)).

## In the emulator

The ESP8266 emulator's check (`tools/repo/emulator_check.py sonoff-tx3c`)
builds its test copy with `flash.py --device sonoff-tx3c`: the S26R2's public
flash with the 3.8.2 above in user1, its identity made up, its factory record
naming `PSF-B04-GL`, its account at the stub naming the product `TX3C` and the
model `PSF-B04-GL`, and the stub offering it both halves of that 3.8.2, as
eWeLink does. Its `uiid` is -1 there; a real one's 8 was not exercised.

Seen on 24 December 2026, the whole check passed on two emulators, its exit
status 0, all ten results passing:

- **The readout.** The tool, run unattended on a computer on the device's
  Wi-Fi, took it as a TX 3-gang (its summary naming it `TX3C 3.8.2`), read it
  out from Sonoff's 3.8.2 and restarted it into that firmware, which came back
  online at the stub by itself; the readout it kept was whole, and that copy,
  started as it is on the chip it is sealed for, ran Sonoff's firmware.
- **The conversions.** ESPHome and Tasmota each started on it with the pins
  above, each run passing its end-of-run checks and its report saying the
  Sonoff identity was kept, and the backup the tool took first put Sonoff's
  firmware back.
- **Its first touch panel** (GPIO0) switched relay 1 (GPIO12) on every firmware
  each way ended on.

**On 3.5.1**, a version some TX3Cs report, the check was run again the same day
(`AUTOFLASH_ESP8266_EMU_STOCK_APP` to
[`check.py`](../../tools/espressif/emulator/esp8266/check.py)) with the two-gang
wall switch's 3.5.1 as the app the device runs, its user1 taken whole from
FlashDumps' flash (451,300 bytes, SHA-256 `bdd5d9db...56ec`), the stub still
offering 3.8.2. It passed whole, exit status 0, all ten results passing as
above, the readout's summary naming it `TX3C 3.5.1` and each conversion's run
saying `From: Sonoff 3.5.1`.

**Each panel's line, by hand.** The check presses the first panel alone. On the
same test copy, the same day, each line was held low for a time on each
firmware, and the relays' pins read:

| Held low | Sonoff's 3.8.2 | This project's ESPHome | Tasmota, as the tool sets it up | Tasmota with the remedy above |
|---|---|---|---|---|
| GPIO0, 0.3 s | GPIO12 switched as it was let go | as it went low | after it was let go | after it was let go |
| GPIO9, 0.3 s | GPIO5, as it was let go | as it went low | after it was let go | after it was let go |
| GPIO10, 0.3 s | GPIO4, as it was let go | as it went low | after it was let go | after it was let go |
| GPIO14, 0.3 s | GPIO15, as it was let go | nothing | nothing | not tried |
| GPIO0, 3 s | not tried | once, as it went low | once, after it was let go | nothing, nor GPIO9 or GPIO10 |
| GPIO0, 6 s | not tried | not tried | nothing | not tried |
| GPIO0, 50 s | not tried | once, as it went low | `Reset 1` | nothing, its settings and Rule3 as before, not restarted |

`Reset 1` said "Reset and Restarting" on its serial port, put its settings back
to their defaults, and had its own open network up in place of the home Wi-Fi.
On Tasmota as the tool sets it up, two quick presses of GPIO0 switched relay 2
and three relay 3. That six open its setup network, and do not with the remedy,
was not shown: pressed so in the emulator, they did not open it without the
remedy either, but switched relay 1.

The script that pressed them on Sonoff's firmware and on ESPHome ended with exit
status 1: its next step, a run from ESPHome to Tasmota, failed within seconds,
and why was not kept. The check's own run to Tasmota starts from Sonoff's
firmware, and so did the script that pressed them on Tasmota, which ended 0.

The emulator puts the touch panels and relays on the pins above, so their
switching shows the firmware follows those pins, nothing about a real TX3C's
board, and the emulator has no second chip nor radio. The readouts were kept,
not sent, so the check did not show them reaching the readout service.

## Questions still open

- Whether a device eWeLink calls `TX3C` is the TX three-gang the sources
  describe, with its pins, and which of the T0 to T3, in which size, and which
  board: a real one's readout, or a photo of its board and label, would say.
- Whether a TX board has the T1's second chip, how long it holds a line for a
  remote's code, and whether touches nobody made still happen on Tasmota 16 or
  on this project's ESPHome.
- Whether the tool's installer goes into its 3.4.0, 3.4.1, 3.7.6 and 3.8.0 as
  into 3.5.1 and 3.8.2.
- Whether a real TX3C's boot.bin and flash chip are the S26R2's, and whether it
  starts the ESPHome and Tasmota the tool installs: the emulator has neither its
  ESP8285 nor its flash chip.
