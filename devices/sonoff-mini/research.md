# Sonoff MINI: research

What was found out about the MINI, the device eWeLink calls `MINI`. What it
shares with the S20, whose route it takes, is in
[the S20's research](../sonoff-s20/research.md), and what every ESP8266
Sonoff shares in [espressif-research.md](../../docs/espressif-research.md).

## What it is

Sources seen (23 December 2026):

- [Blakadder's template for the Sonoff Mini](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_mini)
  (at 30d9c9b1, added 22 July 2019, its model given as Itead's item number
  `IM190416001`): `{"NAME":"Sonoff Mini","GPIO":[17,0,0,0,9,0,0,0,21,56,0,0,255],"FLAG":0,"BASE":1}`,
  in Tasmota's format before 9.1: button GPIO0, Switch1 GPIO4, relay GPIO12,
  LED GPIO13 inverted, GPIO16 free. Its table of pins calls GPIO4 "S2
  (external switch input)", GPIO12 "Relay and red LED", GPIO13 "Blue LED",
  GPIO16 "OTA jumper pin", and the terminal S1 ground. It names no chip.
- Tasmota's own list of templates,
  [`TEMPLATES.md` in Tasmota 16.0.0](https://github.com/arendst/Tasmota/blob/v16.0.0/TEMPLATES.md),
  carries the same template in Tasmota's later format:
  `{"NAME":"Sonoff Mini","GPIO":[32,0,0,0,160,0,0,0,224,320,0,0,1,0],"FLAG":0,"BASE":1}`.
  Tasmota has no module of its own for it.
- [Tasmota's page for the Sonoff Mini](https://github.com/tasmota/docs/blob/dc2bfeba90730a20db764ee22aeda3bd748a5d58/docs/devices/Sonoff-Mini.md)
  (at dc2bfeba) has the same table, and
  [a photo of both sides of the board](https://user-images.githubusercontent.com/3912017/66733148-dfc3d300-ee5e-11e9-8715-87c8ecb844a7.jpg)
  with those pins written on it. The board is marked `MINI V1.2` and
  `2019.06.25`, its two jumper pins `OTA`. Its one large chip bears
  Espressif's logo, its type too faint to read, and no flash chip is seen
  beside it, as with an ESP8285, whose flash is inside it.
- [ESPHome's page for the Sonoff Mini Relay](https://github.com/esphome/esphome-devices/blob/a0dbbccd6f601c92c17ccdc2af97a0bb829eec94/src/docs/devices/Sonoff-Mini-Relay/index.md)
  (at a0dbbccd, model `IM190416001`) has the same table of pins, and two
  configs, for the boards `esp8285` and `esp01_1m`. Both switch the relay
  over as GPIO4 goes on and as it goes off.
- [A maker's page on the SonOff Mini](https://f1atb.fr/home-automation/esp8266/sonoff-mini-esp-easy-2/)
  (f1atb.fr) names the ESP8285 and gives the same pins, but has the LED on
  GPIO13 lit at 1, so not inverted, and says the Mini R2 of 2021 lost the
  GPIO16 pins and the outside antenna.
  [Another](https://arduinoplusplus.wordpress.com/2019/08/27/home-automation-domotics-and-sonoff-mini/)
  (27 August 2019) names the ESP8285 too, with the relay on "GPIO10 (D12)":
  its own D number and every other source say GPIO12.
- SonoffLAN, at 5f376c25:
  [its device list](https://github.com/AlexxIT/SonoffLAN/blob/5f376c25c89fcd7cd198d2e4b6fb5bb4a24a2a6c/DEVICES.md)
  has `MINI`, UIID 1, one channel, on 3.8.0, and
  [its tests](https://github.com/AlexxIT/SonoffLAN/blob/5f376c25c89fcd7cd198d2e4b6fb5bb4a24a2a6c/tests/test_entity.py)
  a device with the product model `MINI`, the firmware model `PSF-BD1-GL`,
  version 3.3.0 and UIID 1, as the first stages have the two models.
- [NotEnoughTech's review of the Sonoff Mini](https://notenoughtech.com/review/sonoff-mini/)
  gives it 10 A, an external antenna and a switch loop on 3.3 V logic, its
  eWeLink firmware taking the switch by "edge detection" with no option to
  change that.
- [Itead's page](https://itead.cc/product/sonoff-mini/), at the MINI's
  address, is now the MINIR2's, which it calls an upgrade of the MINI. It
  gives the MINIR2 three triggering modes for its wall switch: pulse, for push
  buttons; edge, for two-way (SPDT) switches; and following, for switches
  marked on and off and dry contacts. It does not say the MINI has them
  ([its wall switch](#its-wall-switch)).
- Not read: the FCC's filings under Sonoff's grantee code (fccid.io) turned
  the fetch away. No page of Sonoff's own for the MINI was found: itead.cc's
  and sonoff.tech's addresses for it now lead to the MINIR2's. No schematic
  of its board was found.

**The Mini R2.** A device eWeLink calls `MINIR2` is not taken for a MINI.
Whether eWeLink calls any Mini R2 `MINI` is not known
([open](#questions-still-open)). [Blakadder's template for it](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_MINIR2)
has the MINI's button, switch, relay and LED, on the same pins, but for the
LED, which is not inverted there.

## Its Sonoff firmware

First stages sent in show MINIs with the firmware model `PSF-BD1-GL`, on
3.3.0, 3.6.0, 3.7.6, 3.8.0 and 3.8.1, and eWeLink offering 3.8.1. Both halves
of that offer are byte for byte the files FlashDumps publishes, at the commit
`public_dump.COMMIT` pins (4d355660), as
`SONOFF_Mini-R2_(FWSW-01DIY85)_ESP8266_v3.8.1_user1.bin` and `..._user2.bin`
(compared by SHA-256, 23 December 2026; `BD1_USER1` and `BD1_USER2` in
[`flash.py`](../../tools/espressif/emulator/esp8266/flash.py)):

- 464,276 bytes each, each naming `PSF-BD1-GL` alone and the build
  `FWSW-01DIY85`, on Espressif's SDK of 12 June 2019;
- with the stores' key and the `ca-17727.cer` the S20's 3.8.2 has.

They fit their slots: a half may be at most 0x73000 (471,040) bytes, Sonoff's
updater's own limit
([the update path](../../docs/espressif-research.md#the-update-path)), so
6,764 are spare. Neither the installer nor the kept Sonoff identity shares
that room: a readout puts the installer in the other slot, and a conversion
keeps the identity in the final firmware's own settings.

**One earlier app is public**: the 3.6.0 in user1 of a Mini R2's whole flash
([below](#its-flash)). Searched for others, by name, at 4d355660 and at
bac3548c, FlashDumps' latest on 23 December 2026: its ESP8266 dumps and its
eWeLink update files. No 3.3.0, 3.7.6 or 3.8.0 of this build is there, and
none was run.

## DIY mode

Sonoff's DIY mode gives the MINI, the Basic R3 and the RF R3 an HTTP API on
the local network in place of eWeLink, with an update call of its own
([Itead's protocol pages](https://github.com/itead/Sonoff_Devices_DIY_Tools/tree/cb05718fba871a33bd431d4bc6936a2527b6bc00),
at cb05718f). The tool uses none of it. What bears on the tool:

- A device in DIY mode is not connected to eWeLink, which the tool sends the
  installer through: it can neither be read out nor converted until it is
  back in eWeLink mode.
- New, it is in eWeLink mode. On 3.3.0 to 3.4.0 the jumper on GPIO16, read as
  low, chooses DIY mode; take it out, with the device off the mains, to go
  back. From 3.5.0 on, it is chosen while setting up Wi-Fi, by the page at
  `http://10.10.7.1/`, with no jumper.
- Changing from one mode to the other clears the user's settings, so the
  device is paired with eWeLink again after it.

The 3.8.1 still holds the DIY mode's paths (`/ap_diy`, `/zeroconf/`). DIY
mode was not tried in the emulator.

## Its pins

Button GPIO0, wall switch GPIO4 (between S2 and S1, which is ground), relay
GPIO12, LED GPIO13 inverted, GPIO16 the jumper's: the sources above agree, but
for two points. One maker's page misprints the relay's pin, and f1atb.fr has
the LED not inverted, against Blakadder's template and ESPHome's page. The
tool's Tasmota template is Blakadder's, as Tasmota's list has it.

Sonoff's own firmware uses the same pins in the emulator, on 3.8.1 and on
3.6.0: it makes GPIO12 and GPIO13 outputs, and GPIO0 and GPIO4 each switch
GPIO12 ([below](#its-wall-switch)).

### Its wall switch

Sonoff's firmware, with no switch mode set, switches the relay over each time
the switch changes, closed or opened. Seen in the emulator on 23 December
2026, with GPIO4 held low and let go on Sonoff's firmware, 3.8.1 and 3.6.0
alike, and GPIO12 read after each: closed, on; opened, off, three times over;
and with a push of 0.3 s, on and off again. This is the "edge detection" of
the review above.

Tasmota does the same with a Switch1 on its default `SwitchMode` 0, `TOGGLE`,
and so does ESPHome's page for it. So the tool leaves Tasmota on that, and
its ESPHome toggles the relay on each change, as on the
[MINI Extreme](../sonoff-minir4/README.md): a rocker works on as it did on
Sonoff's firmware left on that.

**It may be set otherwise in eWeLink.** Both halves of the 3.8.1, and the
Mini R2 dump's 3.6.0, name two settings, `swMode` and `swCtrlReverse`; that
dump's stored settings hold neither. Itead's page (above) gives the MINIR2,
whose dump is of the MINI's build, three triggering modes: pulse, edge and
following. That `swMode` chooses among them, and that a MINI has them, is
inferred: neither was tried, and NotEnoughTech's review of the MINI (above)
found no such option. The tool reads neither setting, so a conversion does
not carry a mode set there across: it is set again on the new firmware
([how](README.md#the-device)).

## Its flash

No MINI's whole flash is published. FlashDumps has a Mini R2's
(`IoT/ESP8266/Sonoff-Mini-R2.bin`, at 4d355660, `MINIR2_DONOR` in `flash.py`),
read with the tool's own `esp8266_stores` on 23 December 2026:

- **user1** (`0x1000`) holds Sonoff's 3.6.0, 453,380 bytes, of the build
  `FWSW-01DIY85`, which names no model; **user2** (`0x81000`) is erased.
- **Its factory record** names `device_model` `PSF-BD1-GL`, the MINI's, and
  has no `uiid`. Its settings hold no account: it was waiting to be paired.
  The Wi-Fi network they name is no owner's: its name and password are both
  built into Sonoff's firmware (both are in the 3.6.0 and the 3.8.1).
- **boot.bin**, its first sector, is byte for byte the S26R2 dump's: its
  header `e9 03 03 20`, DOUT, the 1 MB map with two 512 KB slots.
- **Its [chip seal](../../docs/espressif-research.md#the-chip-seal-esp8266)**
  binds the flash chip `5E 32 14`, a 1 MB one, as the S26R2 dump's does.

The emulator's test copy is built on this flash (`DONORS`), as the public one
nearest a MINI's: the same firmware build and model. It is not a MINI's own.

## In the emulator

The ESP8266 emulator's check (`tools/repo/emulator_check.py sonoff-mini`)
builds its test copy with `flash.py --device sonoff-mini`: the Mini R2's
public flash with the 3.8.1 above in user1, its identity made up, its account
at the stub naming the product `MINI` and the model `PSF-BD1-GL`, and the
stub offering it both halves of that 3.8.1, as eWeLink offers a MINI.

Seen on 23 December 2026, the whole check passed on two emulators, its exit
status 0, all ten results passing:

- **The readout.** The tool, run unattended on a computer on the device's
  Wi-Fi, took it as a MINI (its summary naming it `MINI 3.8.1`), read it out
  from Sonoff's 3.8.1 and restarted it into that firmware, which came back
  online at the stub by itself; the readout it kept was whole, and that copy,
  started as it is on the chip it is sealed for, ran Sonoff's firmware.
- **The conversions.** ESPHome and Tasmota each started on it with the pins
  above, each run passing its end-of-run checks and its report saying the
  Sonoff identity was kept, and the backup the tool took first put Sonoff's
  firmware back.
- **Its button and its wall switch.** The emulator's button (GPIO0) switched
  its relay (GPIO12) on every firmware each way ended on. Its wall switch
  (GPIO4), closed and opened, switched the relay each time on Tasmota and on
  ESPHome; on Sonoff's firmware the check presses the button alone, and the
  switch was tried by hand ([above](#its-wall-switch)).

**On 3.6.0.** Real ones report earlier versions too, so the check was run
again the same day with the Mini R2's own 3.6.0 as the app the device runs
(`AUTOFLASH_ESP8266_EMU_STOCK_APP` to
[`check.py`](../../tools/espressif/emulator/esp8266/check.py)), taken whole
from its flash's user1, the stub still offering 3.8.1. It passed whole, its
exit status 0, all ten results passing as above: the readout's summary named
it `MINI 3.6.0` and each conversion's run said `From: Sonoff 3.6.0`. So the
tool's installer goes into a device on 3.6.0 through Sonoff's updater as on
3.8.1, with no update to 3.8.1 first.

The emulator puts the button, switch and relay on the pins above, so their
switching shows the firmware follows those pins, nothing about a real MINI's
board. The readouts were kept, not sent, so the checks did not show one
reaching the readout service.

## Questions still open

- Whether a real MINI's boot.bin and flash chip are the Mini R2's, and
  whether it starts the ESPHome and Tasmota the tool installs: the emulator
  has neither its chip nor its flash.
- Whether the installer goes into 3.7.6 and 3.8.0, which real ones report, as
  into 3.6.0 and 3.8.1: no app of those versions is published.
- Which way 3.3.0, which real ones report too, keeps the Wi-Fi and the
  identity: none is published. So the tool turns down one on it, as any ESP8266
  device [on a version before 3.4.0](../../docs/espressif-research.md#sonoffs-earlier-record-esp8266),
  and says to update it in the eWeLink app first.
- What `swMode` and `swCtrlReverse` do, and whether a MINI can be set in
  eWeLink to Itead's pulse or following mode.
- Whether eWeLink calls any Mini R2 `MINI`. By Blakadder's template it would
  switch as a MINI does, its LED alone the other way round.
