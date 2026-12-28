# Sonoff TH16 R2: research

What was found out about the TH16 R2, the device eWeLink calls `TH16R2`. What
it shares with the S20, whose route it takes, is in
[the S20's research](../sonoff-s20/research.md), and what every ESP8266
Sonoff shares in [espressif-research.md](../../docs/espressif-research.md).

## What it is

Sources seen (23 December 2026). Those that give pins, the first five, name the
TH10 and TH16, none of them an R2:

- [Blakadder's template for the Sonoff TH10/TH16](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_TH)
  (at 30d9c9b1): `{"NAME":"Sonoff TH","GPIO":[17,255,0,255,255,0,0,0,21,56,255,0,0],"FLAG":0,"BASE":4}`,
  in Tasmota's format before 9.1: button GPIO0, relay GPIO12, LED GPIO13
  inverted, GPIO1, 3, 4 and 14 for their owner to choose. Its page is about
  "Ver 2.0 (year 2017/2018/2019) based on ESP8266", 10 A for the TH10 and 16 A
  for the TH16, its jack on GPIO14.
- Tasmota's own list of templates,
  [`TEMPLATES.md` in Tasmota 16.0.0](https://github.com/arendst/Tasmota/blob/v16.0.0/TEMPLATES.md),
  carries the same template in Tasmota's later format:
  `{"NAME":"Sonoff TH","GPIO":[32,1,0,1,1,0,0,0,224,320,1,0,0,0],"FLAG":0,"BASE":4}`.
- [Tasmota's page for the TH](https://github.com/tasmota/docs/blob/b52f59cd682eaab455c15b36df860493dd6d4b85/docs/devices/Sonoff-TH.md)
  (at b52f59cd) says the same of the version, the chip and the jack, and that
  a "PCB Ver 2.1" has a fifth pin beside its serial ones, GPIO2.
- [ESPHome's page for the TH10/TH16](https://github.com/esphome/esphome-devices/blob/a0dbbccd6f601c92c17ccdc2af97a0bb829eec94/src/docs/devices/Sonoff-TH10/index.md)
  (at a0dbbccd): button GPIO0, "Relay and Red LED" GPIO12, "Blue Status LED"
  GPIO13, sensor GPIO14, for the board `esp01_1m`.
- [Tinkerman's look inside a TH10 and a TH16](https://tinkerman.cat/post/sonoff-th10-th16-sensors-displays-actuators):
  the relay (a Honfa HF152F-005-1HTQ in the TH16) switched by GPIO12 through a
  transistor, an LED following it, another on GPIO13, and the jack's 3.3 V,
  ground and GPIO14, with a 5 kOhm pull-up (two of 10 kOhm). A pad can bring
  GPIO4 to the jack's fourth contact, but is not fitted.
- [CNX Software's review of a TH16](https://www.cnx-software.com/2016/11/04/sonoff-pow-and-sonoff-th16-wifi-relays-review-part-1-the-hardware/)
  (November 2016) has an ESP8266 on the bottom of the board, beside a PCB
  antenna. It names no revision nor flash chip.
- SonoffLAN, at 5f376c25, names both R2s:
  [its device list](https://github.com/AlexxIT/SonoffLAN/blob/5f376c25c89fcd7cd198d2e4b6fb5bb4a24a2a6c/DEVICES.md)
  has `TH10R2`, UIID 15, on 3.5.0, its comment "Sonoff TH16", and
  [its code](https://github.com/AlexxIT/SonoffLAN/blob/5f376c25c89fcd7cd198d2e4b6fb5bb4a24a2a6c/custom_components/sonoff/core/devices.py)
  `TH16R2` beside UIID 15.
  [Its tests](https://github.com/AlexxIT/SonoffLAN/blob/5f376c25c89fcd7cd198d2e4b6fb5bb4a24a2a6c/tests/test_entity.py)
  have a device with the product model `TH16`, the firmware model
  `PSA-BHA-GL`, version 3.4.0 and UIID 15.
- [eWeLink's protocol for UIID 15](https://github.com/CoolKit-Technologies/eWeLink-API/blob/269c470f60223b5d342ddf8a62e979ceaa113134/en/UIIDProtocol.md)
  (CoolKit's, at 269c470f), "Thermostat Retrofit Parts": one switch, a sensor
  and the auto mode ([below](#its-auto-mode)).
- [The TH16's specifications](https://www.sielcosistemi.com/download/sonoff_th16_specifications.pdf),
  as a dealer publishes them: 16 A, 3500 VA, 90 to 250 V AC, with Sonoff's
  Si7021 and DS18B20 sensors.
- Not read: Itead's wiki page for the TH10/16, where CNX Software says its
  schematics are, did not answer, and no copy of a schematic was found; the
  FCC's filings under Sonoff's grantee code, as fccid.io turned the fetch
  away; and Sonoff's page for it, whose address now leads to the TH Elite's.

So no source says what the R2 changed, and none shows the board of a device
eWeLink calls `TH16R2`. That it is wired as the TH10 and TH16 are rests on its
name, and on the firmware model it reports, which is theirs too.

## Its Sonoff firmware

First stages sent in show TH16R2s with the firmware model `PSA-BHA-GL`, on
3.4.1 and on 3.6.3, and eWeLink offering 3.6.3. A first stage gives the model,
the version and the file offered, nothing of the board, its Wi-Fi or the app
it runs. Both halves of that offer are byte for byte the files FlashDumps
publishes, at the commit `public_dump.COMMIT` pins (4d355660), as
`SONOFF_TH10-TH16_(FWSW-01TH)_ESP8266_v3.6.3_user1.bin` and `..._user2.bin`
(compared by SHA-256, 23 December 2026; `BHA_USER1` and `BHA_USER2` in
[`flash.py`](../../tools/espressif/emulator/esp8266/flash.py)): 458,308 bytes
each, each naming `PSA-BHA-GL` alone and the build `FWSW-01TH`, on Espressif's
SDK of 12 June 2019, with the CA `ca-17727.cer`.

They fit their slots: a half may be at most 0x73000 (471,040) bytes, Sonoff's
updater's own limit
([the update path](../../docs/espressif-research.md#the-update-path)), so
12,732 are spare. Neither the installer nor the kept Sonoff identity shares
that room.

`PSA-BHA-GL` is not the TH16 R2's alone: a `TH16` reports it in SonoffLAN's
tests, `TH10R2`s in first stages sent in, and the published flash below names
it. Only the product model tells them apart.

**One earlier app is public**: the 3.5.0 in user1 of that flash. Searched for
others, by name, at 4d355660: FlashDumps' ESP8266 dumps and its eWeLink update
files. No 3.4.1 of this build is there, so none was run. Its
`eWeLink_TH-20_(FWSW-01TH85)_ESP8266_v3.5.0` files are another build, naming
another model, `PSF-BHA-GL`.

## Its flash

FlashDumps' `IoT/ESP8266/ESP8266_WS_03H1-aka-_Sonoff_TH10slash16.bin` (SHA-256
`42107526...1df4`, `TH_DONOR` in `flash.py`) is a TH10's or TH16's whole flash:
its name does not say which, nor a revision. The name gives it as a "WS 03H1"
first, which may be another seller's name for the device: an article on
elektroda.com about a WS-03H1 did not answer, so was not read. Read with the
tool's own `esp8266_stores` on 23 December 2026:

- **It is 1 MB twice.** The file is 2 MB, its second half byte for byte its
  first, as a 1 MB chip answers when it is read past its end. Its boot.bin's
  header has the 1 MB map with two 512 KB slots, and its chip seal a 1 MB
  chip. The test copy takes one half (`one_flash`).
- **user1** (`0x1000`) holds Sonoff's 3.5.0, 453,524 bytes, naming
  `PSA-BHA-GL` and `FWSW-01TH`; **user2** (`0x81000`) is erased.
- **Its factory record** names `device_model` `PSA-BHA-GL`, its `uiid` `-1`, as
  the S26R2 dump's does. Its settings hold no account: it was waiting to be
  paired. The Wi-Fi network they name is no owner's: its name and password are
  both built into Sonoff's firmware (both are in the 3.5.0 and the 3.6.3).
- **boot.bin**, its first sector, is the S26R2 dump's but for one byte, the
  flash mode in its header: `e9 03 00 20`, QIO, where the S26R2's is DOUT. The
  tool leaves that byte out as it compares boot.bins (`sector_hash` in
  [`esp8266_boot.py`](../../tools/espressif/esp8266_boot.py)), so it takes this
  one as Sonoff's `boot_v1.7`, as the S20's.
- **Its [chip seal](../../docs/espressif-research.md#the-chip-seal-esp8266)**
  binds the flash chip `85 60 14`, a 1 MB one.

The emulator's test copy is built on this flash (`DONORS`), the only public one
on this firmware.

## Its pins

Button GPIO0, relay GPIO12, LED GPIO13 inverted, the jack's data GPIO14: every
source above that gives pins agrees. The tool's Tasmota template is
Blakadder's, as Tasmota's list has it, but for its module. That one is on
Sonoff TH (`"BASE":4`), which in 16.0.0's
[`tasmota_template.h`](https://github.com/arendst/Tasmota/blob/v16.0.0/tasmota/include/tasmota_template.h)
is Sonoff Basic's own template (`TMP_SONOFF_BASIC`), and no driver there asks
for it; so the tool's is on Sonoff Basic, as the S20's is.

**The relay is a plain one**, not a latching one as in the
[TH Elite 20A](../sonoff-th-elite/README.md): the sources give it one pin.
Sonoff's 3.6.3 drives it so in the emulator (23 December 2026): GPIO12 went
high with one press of the button on GPIO0 and stayed high, low with the next.

## Its sensors

Sonoff sold three for the jack
([Tasmota's page](https://github.com/tasmota/docs/blob/b52f59cd682eaab455c15b36df860493dd6d4b85/docs/devices/Sonoff-TH.md)):
an Si7021, an AM2301 and a DS18B20. eWeLink's protocol has the device say
which is plugged in (`sensorType`). Its Si7021 is not the bare part, which
speaks I²C: a small chip beside it answers on one wire, much as an AM2301 does.
What differs is the pulse that asks for a reading, 0.5 ms for that one and 1 ms
or more for an AM2301
([ESPHome's `dht.cpp`](https://github.com/esphome/esphome/blob/2026.10.0/esphome/components/dht/dht.cpp)),
so a firmware has to be told which it is. A DS18B20 speaks another protocol
altogether, 1-Wire.

- **Tasmota** is left to be told. Its template can name one sensor for a pin,
  which would be wrong for owners of the others, so GPIO14 stays free in it,
  as in Blakadder's and as the TH Elites' is, and its owner picks the sensor.
  Seen in the emulator on the converted test copy (23 December 2026): `GPIO`
  gave GPIO14 as free, and `Status 10` no sensor; `GPIO14 1248`, `1216` and
  `1312` each restarted Tasmota with SI7021, AM2301 and DS18x20 there, its
  module still the tool's, and `Status 10` then had a section for the first
  two, its readings `null` with nothing on the jack, and none for the third.
- **ESPHome** is built for one: the Si7021, as the TH Elites' is, and one of
  the two the TH16's specifications name.
  `AUTO_DETECT`, ESPHome's own choice between two kinds, tries an AM2301's
  pulse once at the start and, where it fails, stays on a DHT11's for good, so
  it would not find an Si7021. With nothing on the jack, in the emulator, its
  temperature and humidity read `NA` and its LED blinked, going on and off about
  every 1.5 seconds, as ESPHome's status LED does for a component's warning.

## Its auto mode

eWeLink's protocol has the device itself do it: in `deviceType` `temperature`
or `humidity`, it switches its relay as the reading passes the `targets` it was
given. Seen in the emulator on 3.6.3 (23 December 2026), where nothing is on
the jack and that firmware reports a DS18B20 at 0.0 °C: given auto mode with
limits of 24 and 25 °C, on below and off above, it switched GPIO12 on within a
second and reported it, with no other command.

**Its inching beside it** (28 December 2026, 3.6.3, 4 s set): the relay auto mode
switched on was still on 10 and 20 s later. Switched off and on again by the button,
or told to come on through the stub, it went off 4 s after, auto mode still in the
record (byte 16, its limits after it). So a conversion to Tasmota, where nothing but
its owner switches the relay, is given the time as from any other device.

Tasmota and this project's ESPHome have nothing of the kind set up, so after a
conversion the relay follows no temperature, which the device's page says in
bold. The tool does not read the limits, nor carry them across.

As it starts, 3.6.3 asks eWeLink for `targets`, `mainSwitch` and `deviceType`
(its query at the stub, which answers none of them), so a device back on
Sonoff's firmware may get its auto mode back from its account. That was not
seen.

**In a readout**, the relay was on as it began (startup setting `off`): GPIO12
stayed high while the installer ran, and Sonoff's firmware came back reporting
the relay on. The emulator keeps its pins through a restart, so this does not
show what a real relay does then.

## In the emulator

The ESP8266 emulator's check (`tools/repo/emulator_check.py sonoff-th16r2`)
builds its test copy with `flash.py --device sonoff-th16r2`: the public flash
above with the 3.6.3 in user1, its identity made up, its account at the stub
naming the product `TH16R2` and the model `PSA-BHA-GL`, and the stub offering
it both halves of that 3.6.3, as eWeLink offers a TH16R2. Its `uiid` is -1
there; a real one's 15, by the sources above, was not exercised.

Seen on 23 December 2026, the whole check passed on two emulators, its exit
status 0, all ten results passing:

- **The readout.** The tool, run unattended on a computer on the device's
  Wi-Fi, took it as a TH16 R2 (its summary naming it `TH16R2 3.6.3`), read it
  out from Sonoff's 3.6.3 and restarted it into that firmware, which came back
  online at the stub by itself; the readout it kept was whole, and that copy,
  started as it is on the chip it is sealed for, ran Sonoff's firmware.
- **The conversions.** ESPHome and Tasmota each started on it with the pins
  above, each run passing its end-of-run checks, with no reading from the empty
  jack, which fails nothing, and its report saying the Sonoff identity was
  kept, and the backup the tool took first put Sonoff's firmware back. The
  probe found that the public flash's boot.bin starts the installer's high
  link, as the S20's does.
- **Its button.** The emulator's button (GPIO0) switched its relay (GPIO12) on
  every firmware each way ended on.

**On 3.5.0**, the one earlier app published, the check was run again the same
day (`AUTOFLASH_ESP8266_EMU_STOCK_APP` to
[`check.py`](../../tools/espressif/emulator/esp8266/check.py)) with the public
flash's own user1, taken whole, as the app the device runs, the stub still
offering 3.6.3. It passed whole, its exit status 0, all ten results passing as
above: the readout's summary named it `TH16R2 3.5.0` and each conversion's run
said `From: Sonoff 3.5.0`. So the tool's installer goes into a device on 3.5.0
through Sonoff's updater as on 3.6.3, with no update to 3.6.3 first.

The emulator puts the button and relay on the pins above, so their switching
shows the firmware follows those pins, nothing about a real TH16R2's board. The
readouts were kept, not sent, so the checks did not show one reaching the
readout service.

## Questions still open

- What the R2 changed, and whether a device eWeLink calls `TH16R2` has the
  pins the sources give the TH10 and TH16: a real one's readout, or a photo of
  its board, would say.
- Whether a real one's boot.bin and flash chip are the published flash's, and
  whether it starts the ESPHome and Tasmota the tool installs: the emulator has
  neither its ESP8266 nor its flash chip.
- Whether the installer goes into 3.4.1, which some report, as into 3.5.0 and
  3.6.3: no 3.4.1 is published.
- Whether each sensor is read on Tasmota and on ESPHome as its page says: the
  emulator has no sensor on the jack.
- What a real relay does while the installer runs, and whether auto mode comes
  back by itself after a readout or a return to Sonoff's firmware.
