# Sonoff L1: research

What was found out about the L1, the device eWeLink calls `L1`. What it shares
with the S20, whose route it takes, is in
[the S20's research](../sonoff-s20/research.md), and what every ESP8266
Sonoff shares in [espressif-research.md](../../docs/espressif-research.md).

## What it is

Sources seen (24 December 2026):

- [Tasmota issue #4935](https://github.com/arendst/Tasmota/issues/4935), where
  owners who opened one worked out how it speaks: "they are 8285 based"; a
  Nuvoton microcontroller on the ESP's serial line drives the strip
  (Tasmota's author, from photos of the board); GPIO0 on no pad or button, so
  that flashing by wire needs a needle on the chip's own pin.
- Tasmota's own list of templates,
  [`TEMPLATES.md` in Tasmota 16.0.0](https://github.com/arendst/Tasmota/blob/v16.0.0/TEMPLATES.md):
  `{"NAME":"SonoffL1","GPIO":[0,3200,0,3232,0,0,0,0,0,320,0,0,0,0],"FLAG":0,"BASE":70}`:
  the serial line GPIO1 and GPIO3, LED GPIO13 inverted, the rest unused. It
  gives the L1 Lite and the Teopek Spider Z the same.
- [Blakadder's template](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_L1)
  (at 30d9c9b1) has the same pins in Tasmota's older numbering, on the same
  module. [Its L1 Lite's page](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_L1_Lite)
  says that one "uses the same "Spider Z" LED controller", with another strip
  and power supply.
- [Itead's page](https://itead.cc/product/sonoff-l1-smart-led-light-strip/)
  (not pinned: a shop's page): "Wi-Fi Controller Input DC 5-24V", "Wi-Fi
  Controller Power 144W", an infrared remote of 24 keys, 11 modes of which 4
  take a colour and speed, and a music mode.
- SonoffLAN's
  [device list](https://github.com/AlexxIT/SonoffLAN/blob/5f376c25c89fcd7cd198d2e4b6fb5bb4a24a2a6c/DEVICES.md)
  (at 5f376c25) has an `L1`, UIID 59, on 3.4.3, and its
  [`light.py`](https://github.com/AlexxIT/SonoffLAN/blob/5f376c25c89fcd7cd198d2e4b6fb5bb4a24a2a6c/custom_components/sonoff/light.py)
  its twelve modes by number, 1 a steady colour and 12 the music one.
- No page for it in ESPHome's device list
  ([at a0dbbccd](https://github.com/esphome/esphome-devices/tree/a0dbbccd6f601c92c17ccdc2af97a0bb829eec94/src/docs/devices))
  nor among Tasmota's own device pages
  ([at dc2bfeba](https://github.com/tasmota/docs/tree/dc2bfeba90730a20db764ee22aeda3bd748a5d58/docs/devices)).
- Not read: sonoff.tech's product page, which answers "not found". Not looked
  for: a schematic, the FCC's filings, or the printed manual.

None names the product model `L1` with a board: that it is the L1 they
describe is read from its name, and from SonoffLAN's list, which has the
product model and the name together.

### Its other chip

[Blakadder's page of what Tasmota cannot run on](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_unsupported/sonoff_L1.md)
(at 30d9c9b1): "Since April 2020 there are versions of the LED controller with
an unsupported chip by Altobeam", and "Previously L1 had an ESP8266 chip". It
gives no way to tell one from the outside. What such a one reports to eWeLink
was not found out. The two files eWeLink offers under `PSF-BTA-GL` are
ESP8266 apps, so a device with another chip is taken to report another model,
and the tool sends nothing to an `L1` that does (`Kind.on_its_firmware`).

## Its Sonoff firmware

A first stage sent in shows an `L1` with the firmware model `PSF-BTA-GL`, on
3.4.3, and eWeLink offering 3.4.3. Both halves of that offer are byte for byte
the files FlashDumps publishes, at the commit `public_dump.COMMIT` pins
(4d355660), as `SONOFF_L1-PSF-BTA-GL_(FWTRX-TA85)_ESP8266_v3.4.3_user1.bin`
and `..._user2.bin` (compared by SHA-256, 24 December 2026; `BTA_USER1` and
`BTA_USER2` in
[`flash.py`](../../tools/espressif/emulator/esp8266/flash.py)): 442,276 bytes
each. FlashDumps has no whole flash of an L1, nor another version of this
build; an earlier one of its line, `FWTRX-TA` 2.7.0, is for another product
and keeps [the earlier record](../../docs/espressif-research.md#sonoffs-earlier-record-esp8266),
which the tool does not read.

It is a go-between: it knows no light, colour or scene, but passes what
eWeLink says to the second chip as text, and what that chip says to eWeLink.
In the emulator, on the S26R2's flash, 3.4.3 (SDK 2.2.0 of 12 June 2019)
starts once, joins the home Wi-Fi and registers at the stub as `PSF-BTA-GL`
`3.4.3`. It then sends the second chip `AT+START`, twice, and stays up with
nothing answering. It answers the app's switch only once that chip has: with
none there, no answer came.

### What it keeps of yours

Read from its user1 build (24 December 2026), every place its own code calls
the SDK's erase and write, as the RF Bridge 433's was
([that build's table](../../docs/espressif-research.md#the-rf-bridge-433s-build)):

- Its settings and factory record are the encrypted stores every kind's are,
  under the S20's key, with the same fields.
- At 0x7C000 to 0x7E000, where the RF Bridge keeps its codes, this build has
  code to read and to write, but nothing was found that calls it.
- At 0x80000 it can leave **your timers**, in clear
  ([when, and which versions do](../../docs/espressif-research.md#its-timers-over-a-restart-esp8266)).
  A readout's copy has that sector erased, and one with anything left there is
  not sent.

It names no list of scenes or of remote keys, as the RF Bridge's `rfList`. A
colour or an effect you set is kept, if anywhere, in the second chip, which
the tool neither reads nor writes: a readout holds none of it.

## The second chip

The two speak in lines of text at 19200 baud, each ended by ESC. As seen by
owners on a logic analyser (issue #4935), and as Tasmota's driver
([`xlgt_05_sonoff_l1.ino`](https://github.com/arendst/Tasmota/blob/v16.0.0/tasmota/tasmota_xlgt_light/xlgt_05_sonoff_l1.ino)
in 16.0.0) has it:

- the ESP sends `AT+UPDATE="sequence":"1554682393798","switch":"on"`, or
  `colorR`, `colorG`, `colorB` (0 to 255), `bright` (1 to 100) and `mode`;
- the chip answers `AT+RESULT="sequence":"1554682393798"`, and later says its
  whole state as `AT+UPDATE="switch":"on","light_type":1,...`, as it does when
  the remote changes it;
- the ESP says `AT+SEND=ok` to each. Owners found the chip does not need it,
  so this project's ESPHome does not send it;
- the remote's power button held 5 seconds has the chip send
  `AT+SETTING=enterESPTOUCH`, which starts pairing on Sonoff's firmware. The
  driver acts on `RESULT` and `UPDATE` alone, and so does the ESPHome.

**Tasmota's driver runs only on its Sonoff L1 module**, so the kind's template
is on that (`TASMOTA_L1`). It drives mode 1, a steady colour, and mode 12, the
music mode (`L1MusicSync`), and no other. It switches Tasmota's serial port to
19200, with its log off it.

**What owners saw on Tasmota:**

- The remote works, and its changes show in Tasmota (#4935).
- On 8.5.1 and 9.0.0.2, colours crept to plain red, green or blue by
  themselves ([#9545](https://github.com/arendst/Tasmota/issues/9545)).
  Tasmota's author put it down to a newer firmware on the second chip
  answering a colour with a slightly different one, and changed the driver.
- On 9.3.1 and 9.4.0, one of two L1s took only on and off from Tasmota, the
  chip's lines arriving empty
  ([#12008](https://github.com/arendst/Tasmota/issues/12008)). Fixed in August
  2021 ([a6310780e](https://github.com/arendst/Tasmota/commit/a6310780ee665394edb5c9b570acef4155f1b6a8),
  [discussion #12930](https://github.com/arendst/Tasmota/discussions/12930)):
  Tasmota had sent `sensitive` and `speed` with every line, and since sends them
  only in the music mode. Owners with such a chip then had their colours back.
  16.0.0 has the fix, and this project's ESPHome sends neither.

**During a conversion the chip gets text it cannot read.** The ESP's own
start-up code prints on that line each time any firmware starts, Sonoff's
included, and Tasmota logs there at 115200 baud until it has its template, the
last step of a conversion. That this does the chip no harm is inferred: a line
for it starts `AT+` and ends in ESC at 19200, and L1s flashed with Tasmota by
wire have always run so until their module was set. The installer writes its
log there too, a line for each block it writes among others (seen in the
emulator), and reads nothing.

**It is not known to restart the ESP.** Sonoff's firmware knows an
`AT+WATCHDOG`, whose use was not found out. Tasmota's driver neither sends nor
answers it, and no report was found of an L1 on Tasmota restarted by its chip,
so the chip is taken to wait quietly while the installer reads.

## Its ESPHome

ESPHome 2026.10.0 has no component for this chip (its `sonoff_d1` is another
device's). Several people publish one of their own, such as
[ShonP40's](https://github.com/ShonP40/Sonoff-L1/tree/ae514f574c73241ef28d5d372d95c0d809b0cae4)
(at ae514f57), which has the effects too; none is used here, as every
converted device would then depend on it. The config instead uses ESPHome's
own `rgb` light, and twenty times a second keeps the chip and it the same. What
the chip has said sets the light. Where the light is then not as the chip was
last told or last said, the chip is told its whole state in one line, as
Tasmota's driver does, in mode 1. So what the chip said last is not told back to
it, and the two cannot chase each other's roundings as in #9545. What each does
is on [its page](esphome.md#what-it-reports).

The chip answers each line with its whole state, which can come after you have
changed the light again. So while a change of yours is not told yet, nothing the
chip says sets the light, and yours is told after. A line starts 280 ms after the
last one did at the soonest: up to 70 to send it, then the 200 Tasmota's driver
leaves the chip. Changes made meanwhile are left out but the last.

A light that restores its state saves 44 bytes of it, the room of six other
saved entities, which its Sonoff identity's room allows for
(`esphome_saved_entities`). The tool knows the firmware by its `comment`, as
there is no `Relay` switch to find.

## In the emulator

The ESP8266 emulator's check (`tools/repo/emulator_check.py sonoff-l1`) builds
its test copy with `flash.py --device sonoff-l1`: the S26R2's public flash
with the 3.4.3 above in user1, its identity made up, its account at the stub
naming the product `L1` and the model `PSF-BTA-GL`, and the stub offering it
both halves of that 3.4.3, as eWeLink offers an `L1`.

Seen on 24 December 2026, the whole check passed on two emulators, its exit
status 0, all ten results passing:

- **The readout.** The tool, run unattended on a computer on the device's
  Wi-Fi, took it as an L1, read it out from Sonoff's 3.4.3 and restarted it
  into that firmware, which came back online at the stub by itself; the
  readout it kept was whole, and that copy started as it is on the chip it is
  sealed for.
- **The conversions.** ESPHome and Tasmota each started on it, each run
  passing its end-of-run checks, which have no relay to switch here, and its
  report saying the Sonoff identity was kept, and the backup the tool took
  first put Sonoff's firmware back.
- **The second chip's line.** On each firmware a way ended on, the light was
  switched off, on, off and on - on Sonoff's through its app at the stub, on
  Tasmota and ESPHome through their pages - and the firmware sent
  `AT+UPDATE=` with that `switch`, ended by ESC, for each change; and switched
  off, on and off at once, it sent the last.

The check presses no button, as it has no relay to switch.

**What the check catches**, each change made once in a copy:

- With the kind's template on Tasmota's Sonoff Basic module, the way to
  Tasmota failed there: "it told the chip on its serial line nothing".
- With another word looked for (`power` in place of `switch`), it failed so on
  Sonoff's firmware and on ESPHome.

**What ESPHome makes of the chip's own lines** was tried by hand, the same
day. A line as the chip sends one for its remote was fed into the published
image's serial input (bekensim's `--uart1-rx`, held back by
`--uart1-rx-delay`): on, a colour of 200, 50, 0 and a brightness of 36. The
light then said that, and told the chip nothing back; switched off through its
page, it told the chip so, with that colour and brightness. bekensim feeds one
line a run, so the config was also built once with a text box in place of the
serial input, all else the same, and more lines typed into it. Each switch,
colour and brightness was the light's within 1.5 seconds, none told back to
the chip; an `AT+RESULT`, an `AT+SETTING`, a colour of 999, black and a
brightness of 0 changed nothing.

**That no change is lost to the chip's answers** was tried the same day, on the
config built with a stand-in for the chip in place of its serial line, which
answered each line with its `AT+RESULT` and its whole state 120, 220 or 350 ms
after the line began. For each: a second change made 20 to 400 ms after a first;
twenty changes in two seconds; one changed back while both answers were to
come; a line as for the remote, with no change waiting, and one as a change was
made. In all 72 tries the last change was the light's and the last told the
chip, the remote's was taken where none was waiting, and lines began 299 ms
apart at the soonest. An earlier form of the config, which told the chip 50 ms
after each change, lost the last change in 11 of the same 72 tries, and began
lines 64 ms apart.

The emulator has no second chip, and does not say which serial port a byte
left by, nor how fast. So this shows what each firmware says to such a chip,
not a strip lit, a remote heard, nor anything of a real board. The readouts
were kept, not sent, so the checks did not show one reaching the readout
service.

## Questions still open

- Anything with the second chip: the strip lit, the remote, the music mode, and
  whether what the ESP prints on its line as it starts troubles it.
- What an L1 with the Altobeam chip reports to eWeLink, and what an L1 Lite is
  called there.
- Whether a real one's boot.bin and flash chip are the S26R2's, and whether it
  starts the ESPHome and Tasmota the tool installs.
- What a strip shows when Tasmota, restarted with its light off, has it
  switched on: in the emulator it then told the chip `"switch":"on"` with a
  colour of 0, 0, 0, each time it was switched on until it was restarted. Its
  driver leaves the colour out of what it takes when the switch changes.
- What Sonoff's firmware drives GPIO14 high for, as it does in the emulator.
