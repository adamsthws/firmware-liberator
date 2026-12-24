# Sonoff 4CH Pro R3: research

What was found out about the 4CH Pro R3, the device eWeLink calls
`4CHPROR3`. What it shares with the S20, whose route it takes, is in
[the S20's research](../sonoff-s20/research.md), what its firmware shares
with the Dual R2's in
[the Dual R2's build](../../docs/espressif-research.md#the-dual-r2s-build),
and what every ESP8266 Sonoff shares in
[espressif-research.md](../../docs/espressif-research.md).

## What it is

Sources seen (9 December 2026):

- [Blakadder's templates](https://github.com/blakadder/templates/tree/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates)
  (at 30d9c9b1): `sonoff_4CHPROR3`, "Sonoff 4CHPROR3", model M0802010004,
  added 12 July 2020,
  `{"NAME":"Sonoff 4CHPROR3","GPIO":[17,255,255,255,23,22,18,19,21,56,20,24,0],"FLAG":0,"BASE":23}`,
  in Tasmota's format before 9.1, on the Sonoff 4CH Pro module: button
  GPIO0, button 2 GPIO9, button 3 GPIO10, button 4 GPIO14, relay GPIO12,
  relay 2 GPIO5, relay 3 GPIO4, relay 4 GPIO15, LED GPIO13 inverted, GPIO1
  to GPIO3 free. Its page says the 4CHPROR3 "supports RF remotes
  independent from Tasmota, it is managed by a secondary MCU", and that the
  SYN470R receiver's output can be wired to the board's SDA pad, GPIO2, for
  Tasmota's own RF receiver; it links a NotEnoughTech video of flashing it,
  which was not watched. `sonoff_4CH_Pro` ("Sonoff 4CH Pro (R2)") and
  `sonoff_4CHR3` ("Sonoff 4CHR3", model M0802010003, the R3 without a
  radio, on the Sonoff 4CH module) give the same pins.
- Tasmota's own list of templates,
  [`TEMPLATES.md` in Tasmota 16.0.0](https://github.com/arendst/Tasmota/blob/v16.0.0/TEMPLATES.md),
  carries `Sonoff 4CHPROR3`,
  `{"NAME":"Sonoff 4CHPROR3","GPIO":[32,1,1,1,226,225,33,34,224,320,35,227,0,0],"FLAG":0,"BASE":23}`,
  and the same pins for the 4CH Pro (R2), the 4CH (R2) and the 4CHR3.
- Tasmota's own Sonoff 4CH Pro module (`SONOFF_4CHPRO` in
  [`tasmota_template.h`, Tasmota 16.0.0](https://github.com/arendst/Tasmota/blob/v16.0.0/tasmota/include/tasmota_template.h)),
  on its Sonoff 4CH module's pins ("Sonoff 4CH (ESP8285)"): the same. Its
  buttons are read their own way
  ([`support_button_v4.ino`](https://github.com/arendst/Tasmota/blob/v16.0.0/tasmota/tasmota_support/support_button_v4.ino),
  `SONOFF_4CHPRO == TasmotaGlobal.module_type`): a relay is switched as its
  button goes low, and again as it goes high if that is a second or more
  later.
- Tasmota's device page,
  [`Sonoff-4CH-Pro.md`](https://github.com/tasmota/docs/blob/b52f59cd682eaab455c15b36df860493dd6d4b85/docs/devices/Sonoff-4CH-Pro.md)
  (tasmota/docs at b52f59cd): the 4CH Pro has "Dual microcontroller, both
  an ESP8285 and an STM32", relays "isolated from mains", and modes
  (inching, interlocking) set by switches on the board; on the first 4CH
  Pro the "FW/IO0" button "is not directly connected to GPIO0". Its R3
  section: the R3 "has no any pad", so button 1 held for 3 seconds as the
  power comes on starts it in its flashing mode, or R21's pin grounded; and
  the SYN470R's output can be wired to GPIO2 for Tasmota's RF receiver. A
  warning at its end, naming no revision, says RF interference switches
  the buttons at random, and names U7, a SYN470R, and U8, an STM32F030C6,
  the line between them to cut.
- Tasmota's issues:
  [#11247](https://github.com/arendst/Tasmota/issues/11247) (March 2021,
  "Sonoff 4CHPROR3 not booting after module selection"), a board marked
  `SONOFF_4CH_PRO_R3 V1.0 2020-04-13`, and another person's of that marking
  running Tasmota 9.3.1.1 on the Sonoff 4CH Pro module;
  [#21793](https://github.com/arendst/Tasmota/issues/21793) (July 2024), a
  4CH Pro whose relays went off as soon as they were switched on, which a
  maintainer could not reproduce.
- NotEnoughTech,
  [Sonoff 4CH & 4CHPRO joins R3 revision](https://notenoughtech.com/home-automation/sonoff-4ch-4chpro-joins-r3-revision/)
  (2 July 2020): both R3s "driven by ESP8285 just like the R2 revision",
  the ESP8285 on the main board rather than a module; relays GPIO12, 5, 4
  and 15 and buttons GPIO0, 9, 10 and 14 for channels 1 to 4 on both; the
  4CH Pro R3's header has an SDA pin, found to be GPIO2; inching and
  interlocking are no longer on the board but set in the eWeLink app; the
  4CH Pro R3 takes Sonoff's 433 MHz remotes. It names no second chip.
- ESPHome's device pages (at
  [a0dbbccd](https://github.com/esphome/esphome-devices/tree/a0dbbccd6f601c92c17ccdc2af97a0bb829eec94/src/docs/devices)):
  [`Sonoff-4CH-Pro-R2`](https://github.com/esphome/esphome-devices/blob/a0dbbccd6f601c92c17ccdc2af97a0bb829eec94/src/docs/devices/Sonoff-4CH-Pro-R2/index.md)
  gives buttons GPIO0, 9, 10 and 14 toggling relays GPIO12, 5, 4 and 15 as
  they are pressed, status LED GPIO13 inverted, board `esp01_1m`, and says
  "Using the Status LED on the 4CH Pro may cause relay 4 to activate on
  power up". No page names the R3.
- A Home Assistant forum thread,
  [Sonoff 4chPro R3](https://community.home-assistant.io/t/sonoff-4chpro-r3/1015033)
  (June 2026): one person flashing ESPHome on a 4CH Pro R3 found its ESP8285
  a bare chip, GPIO0 hard to find; another gave a 4CH R3's config with the
  pins above. No one says ESPHome ran on a 4CH Pro R3.
- SonoffLAN's device list (at
  [5f376c25](https://github.com/AlexxIT/SonoffLAN/blob/5f376c25c89fcd7cd198d2e4b6fb5bb4a24a2a6c/DEVICES.md)):
  `4CH Pro`, UIID 4, tagged `4ch`, firmware 3.8.2, its local type `strip`.
  It has no `4CHPROR3` nor `4CHPROR2`, and names no board.
- The Homey eWeLink app (at
  [1ccba193](https://github.com/Maxmudjon/com.maxmudjon.ewelink/tree/1ccba19324e904fe04afb7568d182b01cb994f04/drivers),
  whose drivers name their product models): its `sonoff-4ch-pro` driver,
  four on/off channels and each channel's inching (`pulses`), takes the
  product models `4CH Pro` and `4CHPROR2`, not `4CHPROR3`.
- CNX Software,
  [Sonoff 4CHR3 is a 4-gang Wi-Fi Smart Switch with optional RF433 Connectivity](https://www.cnx-software.com/2020/05/05/sonoff-4chr3-is-a-4-gang-wi-fi-smart-switch-with-optional-rf433-connectivity/)
  (5 May 2020): the 4CHPROR3 adds 433 MHz to the 4CHR3, its modes chosen
  in the eWeLink app; it names no chip.
- The FCC's records, as [fccid.io](https://fccid.io/2APN54CHPROR3) gives
  them: `2APN54CHPROR3` (Shenzhen Sonoff Technologies' "4-gang Wi-Fi Smart
  Switch with RF Control", model 4CHPRO-R3), granted 15 January 2020, and
  granted again on 2 December 2021 at another output power, each as
  original equipment, each with internal photos, which were not read.

So the pins are sourced: Blakadder's template, named for the `4CHPROR3`,
Tasmota's list and module, and NotEnoughTech's look at the R3s agree, and
ESPHome's page for the R2 has the same. The R3 differs from the R2 in what
the sources say of its board, not its pins: no GPIO0 pad, and its modes set
in the app rather than by switches. (The R2's ESP8285 is on its main board
too, as an owner of one says; the first 4CH Pro's was on a module:
[the R2's research](../sonoff-4chpror2/research.md#what-it-is).) No source seen shows the board of a
device eWeLink calls `4CHPROR3`: that it is the board they describe rests
on that name, which Sonoff sells it under. Whether the FCC's grant of 2021
is another board, no source says.

## Its second chip

The 433 MHz receiver is read by a second chip, not the ESP8285: Blakadder's
page says so of the 4CHPROR3, and Tasmota's names it an STM32F030C6 on a
4CH Pro whose revision it does not give. NotEnoughTech's look at the R3s
names none. How it reaches the ESP8285 no source says: the 3.8.2 eWeLink
offers it holds no other chip's strings, nor does the 3.4.1 below, and the
3.8.2 switches the relays from the four button pins alone, so a remote that
switches a relay through the ESP8285 can do so only through those pins
(inferred, not seen). Tasmota's 4CH Pro module switches a
relay as its button is pressed, and again as it is let go after a second
or more: Tasmota's author made it for the first 4CH Pro, whose second chip
reads the buttons and presses the ESP8285's button lines for them, as the
R2's does too, which drives the relays as well
([the R2's research](../sonoff-4chpror2/research.md#its-second-chip)). No
source says what the R3's chip does.

**The module the template is on.** The kind's template is on that module
(`tasmota_base`, `TASMOTA_4CHPRO` in
[`kinds.py`](../../tools/autoflash/kinds.py)), as Blakadder's and Tasmota's
own list have it for the `4CHPROR3`. The other choice was the Sonoff Basic
module, which most kinds' templates are on, and which handles a button
otherwise (`ButtonHandler` in `support_button_v4.ino`,
[Tasmota 16.0.0](https://github.com/arendst/Tasmota/blob/v16.0.0/tasmota/tasmota_support/support_button_v4.ino)).
With `SetOption13` off, as Tasmota has it by default, it switches a relay
once the button is let go and the window for a second press has closed, not
as it is pressed; and with `SetOption1` off, also the default, a button held
`IMMINENT_RESET_FACTOR` (10) times the hold time (`SetOption32`, 4 seconds
by default), 40 seconds, runs `Reset 1`, which puts every setting back to its
default. The 4CH Pro module's branch of that code never runs it. Both were
seen in the emulator on 23 December 2026, on the 4CH Pro R2's test copy with
the same pins, GPIO0 held low for 50 seconds: on Sonoff Basic Tasmota ran
`Reset 1`, its settings back to their defaults and its home Wi-Fi gone, and on
the 4CH Pro module it kept them
([the R2's research](../sonoff-4chpror2/research.md#in-the-emulator)). The
Rule3 it keeps the device's Sonoff identity in is one of those settings, so
it goes with them (it was not read back after). Whether a real R3's second
chip ever holds a line low that long is not known; on this module it would
reset nothing. Until F4 gives Tasmota its template, while a conversion
has Tasmota on its own defaults (W1, W2), the module is Sonoff Basic
([the R2's research](../sonoff-4chpror2/research.md#its-second-chip)).

What the module costs, read from the same code: a line low for a second or
more switches the relay as it goes low and switches it back as it goes high,
where Sonoff Basic would switch it once at most; and it counts no presses
and times no hold, so a button has none of the gestures Tasmota gives one on
other modules (a hold's or several presses' own action, `WifiConfig` on six
presses). This project's ESPHome toggles a relay as its button is pressed, as
ESPHome's page for the R2 does, whatever it is held for: once on the pulse
that Tasmota's module switches twice on. Sonoff's own firmware, in the
emulator, switches once as GPIO0 is let go after up to 4 seconds, and not at
all after 10
([the Dual R2's build](../../docs/espressif-research.md#the-dual-r2s-build)).
So Tasmota and ESPHome agree on a short pulse alone, and which is right for a
long one on a real R3 no source says.

## Its Sonoff firmware

A first stage sent in from a 4CHPROR3 (seen 23 December 2026) shows it
reporting `PSF-B04-GL` 3.8.2, and eWeLink offering it that same version. A
first stage gives the model, the version and the file offered, nothing of
the board; as eWeLink offers firmware by model name, the offer says nothing
of it either. First stages from the 4CH Pro R2 show 3.4.1 on some and 3.8.2
on others.
The files offered are the two FlashDumps publishes as
`SONOFF_Dual-R2-TwoGang_(FWSWES-0485)_ESP8266_v3.8.2_user1.bin` and
`..._user2.bin` (`B04_USER1` and `B04_USER2` in
[`flash.py`](../../tools/espressif/emulator/esp8266/flash.py)), the same
SHA-256 each, so the 3.8.2 the test copy below runs is the one eWeLink
offers a 4CHPROR3: the Dual
R2's own build ([the Dual R2's research](../sonoff-dualr2/research.md#its-sonoff-firmware-and-flash)).

That build is one fixed four-channel build for every device on
`PSF-B04-GL`: it switches GPIO12 from GPIO0, GPIO5 from GPIO9, GPIO4 from
GPIO10 and GPIO15 from GPIO14, read from the firmware and seen in the
emulator ([the Dual R2's build](../../docs/espressif-research.md#the-dual-r2s-build)):
the 4CH Pro's buttons and relays. It carries eWeLink's inching settings
(`pulses`, `pulseWidth`) and an interlock (`lock`), strings read from its
user1 (9 December 2026), as NotEnoughTech says the R3's modes moved into
the app.

The public apps of that build, at the commit `public_dump.COMMIT` pins
(FlashDumps' update files and both app slots of its whole ESP8266 dumps,
at 4d355660) and at c904b24d, its latest on 9 December 2026, which adds
none: 3.8.2 above; 3.5.1, in user1 of FlashDumps' two-gang wall switch's
flash ([the TX 2-gang's research](../sonoff-tx2c/research.md#its-sonoff-firmware));
and 3.4.1, which FlashDumps publishes as the 4CH Pro's,
`eWeLink_Sonoff-4CH-Pro_(FWSWES-0485)_ESP8266_v3.4.1_user1.bin` (447,300
bytes, SHA-256 `dbd9ac4d...6ba7`), naming `FWSWES-0485` and 3.4.1 but no
model (strings read from it, 9 December 2026), which the Dual R2's public flash holds too.
Its file name says the 4CH Pro, not which revision.

## Its flash

No 4CHPROR3's whole flash is published, nor any 4CH Pro's. So the test copy
is the default, the S26R2's public flash (`DONOR` in `flash.py`), with the
3.8.2 above in user1, as for every kind with no public flash of its own;
its factory record is made to name `PSF-B04-GL`, the model the app names.

## In the emulator

The ESP8266 emulator's check (`tools/repo/emulator_check.py sonoff-4chpror3`)
builds its test copy with `flash.py --device sonoff-4chpror3`: the S26R2's
public flash with the 3.8.2 above in user1, its identity made up, its
factory record naming `PSF-B04-GL`, its account at the stub naming the
product `4CHPROR3` and the model `PSF-B04-GL`, and the stub offering it
both halves of that 3.8.2, as eWeLink offers the devices on `PSF-B04-GL`:
the Dual R2's build on the S26R2's flash, not a 4CH Pro's own. The S26R2's
factory record gives its `uiid` as -1, which the test copy keeps, so the
stub's account holds -1 for it (each test copy's record decoded with
`stub_device` in [`flash.py`](../../tools/espressif/emulator/esp8266/flash.py),
9 December 2026). What a real 4CHPROR3's is, no source says: SonoffLAN's
list gives 4 to the model it lists as `4CH Pro`, and has no `4CHPROR3`
([above](#what-it-is)); 4 was not exercised.

Seen on 23 December 2026, with the template on Tasmota's Sonoff 4CH Pro
module, the whole check passed on two emulators, its exit status 0, all ten
results passing, as it had on 9 December with the same pins on Sonoff Basic:

- **The readout.** The tool, run unattended on a computer on the device's
  Wi-Fi, took it as a 4CH Pro R3 (the run recorded `sonoff-4chpror3`, its
  summary naming it `4CHPROR3 3.8.2`), read it out from Sonoff's 3.8.2 and
  restarted it into that firmware, which came back online at the stub by
  itself; the readout it kept was whole, and that copy, started as it is on
  the chip it is sealed for, ran Sonoff's firmware. The emulator's button 1
  (GPIO0) switched relay 1 (GPIO12) each time it was pressed after.
- **The conversions.** ESPHome and Tasmota each started on it with the
  pins above, Tasmota on its Sonoff 4CH Pro module, each run passing its end-of-run checks and its report saying
  the Sonoff identity was kept (ESPHome's I1, Tasmota's W1 and F4), and the
  backup the tool took first put Sonoff's firmware back. The emulator's
  button 1 switched relay 1 on every firmware each way ended on. This
  ESPHome saves its four relays' states and power-on choices, so the
  identity's record has less room in its preferences than on a kind with
  fewer relays (`esphome_saved_entities` in
  [`kinds.py`](../../tools/autoflash/kinds.py), `esphome_room` in
  [`esp8266_identity.py`](../../tools/espressif/esp8266_identity.py)); the
  record fitted, and the report said it was kept.

**On 3.4.1.** Which version a 4CHPROR3 reports was not known on 9 December, so
the check was run that day too with the 4CH Pro's 3.4.1 above as the app the
device runs (`AUTOFLASH_ESP8266_EMU_STOCK_APP` to
[`check.py`](../../tools/espressif/emulator/esp8266/check.py)), the stub
still offering the 3.8.2 above. Of the public apps of that build, 3.4.1 is
the one published as the 4CH Pro's, and a version 4CHPROR2s'
first stages show; 3.5.1, a two-gang wall switch's, is no 4CH Pro's and was not
run. The first try stopped at once, nothing
sent: the 3.4.1 names no model of its own and reports the one its factory
record names, which on the test copy was still the S26R2 donor's
`PSF-B01-GL`, so the tool refused it as not the 4CH Pro R3's model, as it
should a device on another firmware. The test copy's record now names the
device's model where the app names none (`with_stores` in
[`flash.py`](../../tools/espressif/emulator/esp8266/flash.py)), as the
Dual R2's public flash on that 3.4.1 does (`PSF-B04-GL`). Run again, it
passed whole, its exit status 0, all ten results passing as above: the device reported `PSF-B04-GL`, the readout's
summary named it `4CHPROR3 3.4.1` and each conversion's run said
`From: Sonoff 3.4.1`, each conversion's report saying the Sonoff identity
was kept. It passed whole again on 23 December, with the template on the 4CH
Pro module, exit status 0, all ten results passing. So the tool's installer
goes into a device on that 3.4.1 through Sonoff's updater as on 3.8.2, with no
update to 3.8.2 first.

**A button line held low.** On this kind's test copy converted to Tasmota, on
23 December 2026, GPIO0 was held low on the emulator, by hand and not by the
check. Held 0.4 seconds, relay 1 switched once; 3 seconds, it switched as the
line went low and again as it was let go; 50 seconds, the same, and Tasmota
did not restart: its template, its home Wi-Fi, its boot count and the Rule3
that holds the device's Sonoff identity read the same after as before.

The check presses the first button alone, on each firmware: buttons 2 to 4
(GPIO9, GPIO10, GPIO14) and relays 2 to 4 (GPIO5, GPIO4, GPIO15) were not
pressed nor read. The emulator puts the buttons and relays on the pins
above, so their switching shows the firmware follows those pins, nothing
about a real 4CHPROR3's board, and the emulator has no second chip nor
radio. The readouts were kept, not sent, so the check did not show them
reaching the readout service.

So the tool reads out and converts a device eWeLink calls a 4CHPROR3 as it
does the Dual R2, on the S26R2's flash, from 3.4.1 as from 3.8.2. What it
does not show is a 4CHPROR3's own flash, boot.bin, flash chip and app, of
which a first stage gives only the version, or its board: its buttons, relays,
LED and second chip, and whether they are where the sources put them.

## Interlock and inching

**On Sonoff's firmware.** Sonoff's own page and guide for the two R3s,
[as the Internet Archive kept it on 6 August 2020](https://web.archive.org/web/20200806200222/https://sonoff.tech/product/wifi-diy-smart-switches/4chr3-4chpror3),
draws lights, a DC motor and an AC motor on the 4CHPROR3's outputs, both motors
with "Interlock mode should be activated", and says of the wiring for a motor
that one direction goes to channel 1 and the other to channel 2, or to the
channels you like; "Device must be set in interlock mode while connecting with
motor"; and "when interlock is activated, all four channels are in interlock
mode, it is impossible to set two channel with interlock while the other two
channel with self-locking mode". Both are set in the eWeLink app. The 3.8.2 does
as it says in the emulator
([what was seen](../../docs/espressif-research.md#its-interlock-and-inching)). The
tool reads neither setting, so neither goes with a conversion.

**On Tasmota**, on 24 December 2026, on this kind's test copy as the tool
converted it, its template on Tasmota's Sonoff 4CH Pro module, the outputs read
on GPIO12, 5, 4 and 15:

| Typed | Relays 1, 2, 3, 4 and 1 switched on in turn |
|---|---|
| nothing, as converted | 1 to 4 all on together |
| `Backlog Interlock 1,2,3,4; Interlock 1` | one on at a time, each going off as the next came on |
| `Backlog Interlock 1,2; Interlock 1` | 1 and 2 never on together, 3 and 4 on beside either |

The four button lines, each held low 0.4 seconds, kept to it as the network did,
and it held after a power cut, after which the relay last on came back on.
`PulseTime3 130` switched relay 3 off about 30 seconds after it came on.

None of this shows what the real device's second chip does with its relays.

## Questions still open

- Whether a device eWeLink calls `4CHPROR3` has the board the sources
  describe, with its pins, and whether the FCC's grant of December 2021 is
  another board: a real one's readout, or a photo of its board, would say;
  the FCC filing's internal photos, not read, may show it.
- How the second chip reaches the ESP8285, and whether it holds a button's
  pin low for a second or more, where Tasmota's module switches the relay
  twice and this project's ESPHome once ([above](#its-second-chip)), and so
  whether a relay on either keeps in step with it.
- Whether the status LED switches relay 4 on as the device starts, as
  ESPHome's page says of the R2.
- Whether the tool's installer goes into a real 4CHPROR3 through Sonoff's
  updater as into the emulator's 3.4.1 and 3.8.2: no 4CHPROR3's flash has
  been read.
- Whether a real 4CHPROR3's boot.bin and flash chip are the S26R2's, and
  whether it starts the ESPHome and Tasmota the tool installs: the emulator
  has neither its ESP8285 nor its flash chip.
