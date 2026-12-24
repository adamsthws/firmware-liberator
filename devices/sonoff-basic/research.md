# Sonoff Basic: research

What was found out about the first Sonoff Basic, the device eWeLink calls
`BASIC`. What it shares with the S20, whose route it takes, is in
[the S20's research](../sonoff-s20/research.md), and what every ESP8266 Sonoff
shares in [espressif-research.md](../../docs/espressif-research.md).

## Which Basic it is

Sonoff has sold several switches as a Basic. Sources seen on 24 December 2026:

- **The first**, Itead's "Sonoff" ([its page in 2017](https://web.archive.org/web/20170704235028/https://www.itead.cc/wiki/Sonoff),
  at the Internet Archive; Itead's own wiki did not answer), later sold as the
  [Sonoff Basic](https://web.archive.org/web/20190213160404/https://sonoff.itead.cc/en/products/sonoff/sonoff-basic).
  [Blakadder](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_basic)
  calls it "the one that started it all", replaced by the BASICR2, and
  ESPHome's page and Tasmota's call it the R1.
- **The R2**, an ESP8285 on another board from about November 2018, and **the
  R3**, another ESP8285, by
  [Tasmota's page](https://github.com/tasmota/docs/blob/dc2bfeba90730a20db764ee22aeda3bd748a5d58/docs/devices/Sonoff-Basic.md).
  The [BASICR2](../sonoff-basicr2/README.md) is a device of its own here; its
  firmware calls itself `PSF-B01-GL`.

**eWeLink's `BASIC` on `ITA-GZ1-GL` is taken to be the first.** No source says
so outright. It rests on:

- the firmware model: [SonOTA](https://github.com/mirko/SonOTA/blob/40dba7c099c419bf1edfbfd19dfa87036698dc36/sonota.py),
  written for the first Sonoffs, takes `ITA-GZ1-GL` for a device that names no
  model, and a public flash, its page showing a Sonoff Basic
  ([below](#a-public-flash)), names it;
- [SonoffLAN's list](https://github.com/AlexxIT/SonoffLAN/blob/5f376c25c89fcd7cd198d2e4b6fb5bb4a24a2a6c/DEVICES.md),
  which has `Basic`, UIID 14, apart from `BASICR2`, `Basic2` and `BASIC_R3`,
  UIID 1. Logs posted to it show `Basic`, UIID 14, on `ITA-GZ1-GL`
  [3.4.0](https://github.com/AlexxIT/SonoffLAN/issues/167) and
  [3.5.0](https://github.com/AlexxIT/SonoffLAN/issues/573).

**Neither name is the Basic's alone:**

- **`BASIC` on another firmware.** The same logs show a `BASIC`, UIID 1, on
  [`PSF-BD1-GL` 3.5.0](https://github.com/AlexxIT/SonoffLAN/issues/167),
  the MINI's firmware model, in an issue about a Basic R3, and one on
  [`PSF-B01-GL` 3.5.0](https://github.com/AlexxIT/SonoffLAN/issues/362), the
  BASICR2's. Which boards they are is not known. The tool counts either as a
  device it has not seen, as its firmware is not this device's
  (`Kind.on_its_firmware` in [`kinds.py`](../../tools/autoflash/kinds.py)): a
  readout of it is its first stage alone, and nothing is sent to it.
- **`ITA-GZ1-GL` on another device.** The same firmware model is reported by
  devices eWeLink calls `SONOFF`, which
  [is no product's name](../README.md#devices-listed-without-a-kind), and, in
  [one recorded answer of eWeLink's](https://github.com/FastyBird/miniserver/blob/ce403021e8dd5ed7124332f64899e9a04c776bc9/src/FastyBird/Connector/Sonoff/tests/fixtures/API/response/cloud_api_get_family_things.json),
  by a "Slampher RF". So only the product model says a device is a Basic.

## Its board and pins

Itead published [the schematic](https://web.archive.org/web/20190219230438/https://www.itead.cc/wiki/images/f/ff/Sonoff-Schematic.pdf)
on its page for the Sonoff, now at the Internet Archive (its SHA-256
`273afcb4...eb31`, the same file as
[a copy from its older wiki](https://web.archive.org/web/20230128152936/https://wiki.iteadstudio.com/images/f/f8/Sonoff-Schmatic.pdf)).
Read off it:

| Pin | What is on it |
|---|---|
| GPIO0 | the button, to ground |
| GPIO12 | the relay, through a transistor, on while it is high, and the red half of the LED with it |
| GPIO13 | the other half of the LED, lit while it is low |
| GPIO14 | pin 5 of the serial header, beside 3.3 V, RX, TX and ground |

- **The chip** is an ESP8266 with a separate 25Q80 flash, 8 Mbit, 1 MB.
- **The relay** is an HK32F-G-005-HS. No datasheet of it was read. Itead's page
  rates the Sonoff "Max current: 10A", "Max Wattage: 2200 watts", "90-250v AC".
- The schematic draws a 433 MHz receiver and an EFM8BB1 chip beside it too:
  Itead's page for the [Sonoff RF](../sonoff-rf/research.md#its-second-chip)
  gave the same file. The page for the Sonoff names no radio: that a Basic's
  board leaves them out is inferred.

[Blakadder's template](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_basic),
which [Tasmota 16.0.0's `TEMPLATES.md`](https://github.com/arendst/Tasmota/blob/v16.0.0/TEMPLATES.md)
carries too, gives the same button, relay and LED, with GPIO1, 3 and 14 free,
and is the tool's. Tasmota's own Sonoff Basic module (`tasmota_template.h`)
has the same three. ESPHome has no page for the first Basic by itself: its
[page for a light switch made of one](https://github.com/esphome/esphome-devices/blob/a0dbbccd6f601c92c17ccdc2af97a0bb829eec94/src/docs/devices/Sonoff-Basic-DIY-light/index.md)
has the relay and the LED on those pins, the LED inverted, and GPIO14 "on a pin
header on the PCB".

Not read: letscontrolit.com's page, behind a check for bots, and Tinkerman's,
no longer at the address tried.

## Its Sonoff firmware

First stages sent in show `BASIC`s with the firmware model `ITA-GZ1-GL`, on
1.6.0, 3.4.0, 3.5.0 (from three senders) and 3.8.1, and eWeLink offering
3.8.1. Both halves of that offer are byte for byte the files FlashDumps
publishes, at the commit `public_dump.COMMIT` pins (4d355660), as
`eWeLink_ITA-GZ1-GL_(FWSW-01)_ESP8266_v3.8.1_user1.bin` and `..._user2.bin`
(compared by SHA-256, 24 December 2026; `ITA_USER1` and `ITA_USER2` in
[`flash.py`](../../tools/espressif/emulator/esp8266/flash.py)).

**It is the S20's 3.8.2 under another version.** Set beside that, half by half,
12 of its 452,580 bytes differ, in the same places in both halves:

- the version, `3.8.1` for `3.8.2`;
- the time it was built, 1 September 2025 at 15:40:09 for 15:35:39, four and a
  half minutes after the 3.8.2;
- the image's checksum byte and its CRC-32, which follow from those.

So what is known of the S20's 3.8.2 holds of it: its updater's limit for a slot
([the update path](../../docs/espressif-research.md#the-update-path)), which it
is 18,460 bytes under, its CA, its stores and
[its chip seal](../../docs/espressif-research.md#the-chip-seal-esp8266). Both
name two models, `PSA-B01-GL` and `ITA-GZ1-GL`, and take a device whose
factory record names either.

**No 3.x of this build before 3.8.1 was found published**, so none was run:
not in FlashDumps, at 4d355660 or at bac3548c, its latest on 24 December 2026,
nor by GitHub's search of code, issues and repositories, or the web's. Earlier
ones are: FlashDumps' 1.8.1 (`eWeLink_PSA-B01_(FWSW-01)_...`), the 1.6.0 below,
and a pair of update files of 1.5.5 for `ITA-GZ1-GL`. All three keep
[Sonoff's earlier record](../../docs/espressif-research.md#sonoffs-earlier-record-esp8266),
and the tool sends nothing to a device on one.

## A public flash

[andreaskuster's repository](https://github.com/andreaskuster/Original-Sonoff-Firmware/tree/8bd0f9a179393fa954bcc0a14bba321792bd862c)
(at 8bd0f9a1, January 2019) holds a whole flash, `image1M.bin` (SHA-256
`01d9ab47...e02d`), its page showing a Sonoff Basic. Read on 24 December 2026:

- **user1** holds Sonoff's 1.6.0, 406,644 bytes; **user2** is erased.
- It names `ITA-GZ1-GL` in its settings, at 0x78067, which it keeps in clear, in
  [Sonoff's earlier record](../../docs/espressif-research.md#sonoffs-earlier-record-esp8266)
  and not the stores the tool reads. So it cannot be the emulator's test copy,
  which needs those stores.
- The Wi-Fi network in those settings is no owner's: its name and password are
  both built into Sonoff's firmware (both are in the 1.6.0 and the 3.8.1).
- **boot.bin** is 1.6, one this project's
  [probe](../../docs/espressif-research.md#probing-an-unknown-bootbin-esp8266) was run
  on, its header `e9 03 03 20`: DOUT, the 1 MB map with two 512 KB slots. The
  S26R2's, which the test copy has, is 1.7.

It was run in the emulator the same day, made an S20 with a made-up identity
([the S20's research](../sonoff-s20/research.md#on-sonoffs-earlier-versions)).
On 1.6.0 the tool sends it nothing. Updated to the S20's 3.8.2 through its own
updater, it came back still paired, its settings now in the stores the tool
reads and its boot.bin still 1.6, and was then read out whole and back on its
Sonoff firmware. That is the way a `BASIC` on 1.6.0 goes, but for its product
model, its firmware model and the 3.8.1 eWeLink offers it, which differs from
that 3.8.2 as [above](#its-sonoff-firmware).

## In the emulator

The ESP8266 emulator's check (`tools/repo/emulator_check.py sonoff-basic`)
builds its test copy with `flash.py --device sonoff-basic`: the S26R2's public
flash with the 3.8.1 above in user1, its identity made up and its factory
record naming `ITA-GZ1-GL`, its account at the stub naming the product `BASIC`,
and the stub offering it both halves of that 3.8.1, as eWeLink offers a
`BASIC`. Its `uiid` is -1 there; a real one's 14, by SonoffLAN's list, was not
exercised.

Seen on 24 December 2026, the whole check passed on two emulators, its exit
status 0, all ten results passing:

- **The readout.** The tool, run unattended on a computer on the device's
  Wi-Fi, took it as a Basic (its summary naming it `BASIC 3.8.1`), read it out
  from Sonoff's 3.8.1 and restarted it into that firmware, which came back
  online at the stub by itself; the readout it kept was whole, and that copy,
  started as it is on the chip it is sealed for, ran Sonoff's firmware.
- **The conversions.** ESPHome and Tasmota each started on it with the pins
  above, each run passing its end-of-run checks, and the backup the tool took
  first put Sonoff's firmware back.
- **Its button.** The emulator's button (GPIO0) switched its relay (GPIO12) on
  every firmware each way ended on.

**On another build's 3.4.1.** Real ones report 3.4.0 and 3.5.0, which are not
published for this build. So the check was run again the same day on another
build's app of a version between those two, which names no model of its own and
so reports the one its factory record names, `ITA-GZ1-GL`
(`AUTOFLASH_ESP8266_EMU_STOCK_APP` to
[`check.py`](../../tools/espressif/emulator/esp8266/check.py)): the 3.4.1 of the
Dual R2's build (`FWSWES-0485`), which FlashDumps publishes as the 4CH Pro's
(`dbd9ac4d...6ba7`), the stub still offering 3.8.1. It passed whole, its exit
status 0, all ten results passing as above: the readout's summary named it
`BASIC 3.4.1` and each conversion's run said `From: Sonoff 3.4.1`. That build
drives four relays, GPIO12 from GPIO0 among them. So this shows the tool taking
a `BASIC` that is on a version of that age, its updater and its stores, as it
does one on 3.8.1; it does not show the Basic's own 3.4.0 or 3.5.0.

**A `BASIC` on `PSF-B01-GL`.** The S26R2's 3.8.2 on that test copy, its account
at the stub naming the product `BASIC`, was read out as a device the tool has not
seen: its first stage alone, complete, with nothing asked and no update command
sent.

The emulator puts the button and relay on the pins above, so their switching
shows the firmware follows those pins, nothing about a real Basic's board. The
readouts were kept, not sent, so the checks did not show one reaching the
readout service.

## Questions still open

- Whether a real `BASIC` is the first Basic's board: a photo of its board and
  of its label would say.
- Whether a real one's boot.bin is the 1.6 of the public flash, on which only a
  readout was run, and whether it starts the ESPHome and Tasmota the tool
  installs: the emulator has neither its
  ESP8266 nor its flash chip.
- Whether the installer goes into its 3.4.0 and 3.5.0 as into 3.8.1.
- What the devices eWeLink calls `BASIC` on `PSF-B01-GL` and `PSF-BD1-GL` are.
