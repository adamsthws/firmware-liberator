# Sonoff iFan02: research

What was found out about the iFan02, the device eWeLink calls `IFAN02`.
What it shares with the S20, whose route it takes, is in
[the S20's research](../sonoff-s20/research.md), what its firmware shares
with the Dual R2's in
[the Dual R2's build](../../docs/espressif-research.md#the-dual-r2s-build),
and what every ESP8266 Sonoff shares in
[espressif-research.md](../../docs/espressif-research.md). The sources on
its board, its pins and its speeds are on [its page](README.md#the-device).

## What it is

A ceiling fan and light controller whose ESP8285 drives no relay: Itead's
schematic (23 November 2017) shows a GD32F130C8T6 driving the lamp's relay
and the fan's three through a ULN2003, from the ESP8285's GPIO12, GPIO5,
GPIO4 and GPIO15, and four key lines from it to the ESP8285, on GPIO0,
GPIO9, GPIO10 and GPIO14 ([its page](README.md#the-device), read
9 December 2026). Blakadder's template, Tasmota 16.0.0's TEMPLATES.md and
Tasmota's own module give those pins the same functions, and Tasmota's
driver, SonoffLAN and ESPHome's page the same three speeds over relays 2
to 4. No source names the board of a device eWeLink calls `IFAN02` other
than by that name, which Sonoff sells it under, so that it is the board
the schematic shows rests on the name.

## Tasmota's iFan02 module

Read in Tasmota 16.0.0 (10 December 2026):

- `SetModuleType` (`support.ino`) takes a template's `BASE` as the module
  while the template is in use (`Module 0`), so a template on `"BASE":44`,
  Tasmota's `SONOFF_IFAN02`, runs its iFan driver
  ([`xdrv_22_sonoff_ifan.ino`](https://github.com/arendst/Tasmota/blob/v16.0.0/tasmota/tasmota_xdrv_driver/xdrv_22_sonoff_ifan.ino),
  `IsModuleIfan`). Its `FanSpeed` command sets relays 2 to 4 from
  `kIFan02Speed` (`0x00`, `0x01`, `0x03`, `0x05`: relay 2; 2 and 3; 2 and
  4), and answers `{"FanSpeed":n}`, the speed it reads back from those
  relays (`GetFanspeed`). `Power0`, every relay at once, switches relay 1
  alone, leaving the fan's relays as they are (`ExecuteCommandPower` in
  `support_tasmota.ino`), and Tasmota's state gives `POWER1` and `FanSpeed`
  in place of relays 2 to 4. Four seconds after a start, it writes the light on and the fan
  off, then the state it wants, as the second chip "needs 3 seconds before
  accepting commands".
- Buttons 1 to 4 toggle relays 1 to 4 as on any module; the fan then reads
  as whatever speed its relays make.
- The driver is in Tasmota's full build (`USE_SONOFF_IFAN` in
  `my_user_config.h`), not in lite, which a conversion only passes through
  (W1, W2). `USE_SONOFF_IFAN_CONFIG`, which would read a fan table from
  Rule3, is off, and only the iFan03 reads it, so the Rule3 the tool keeps
  the device's Sonoff identity in is not read as one.
- Nothing else in the tool takes a template to be on the Sonoff Basic
  module: a template is found in place, and a converted Tasmota's kind
  told, by the template's name and `Module` answering 0
  (`template_in_place` in
  [`routes/espressif/tasmota.py`](../../tools/autoflash/routes/espressif/tasmota.py),
  `names_its_tasmota` in [`kinds.py`](../../tools/autoflash/kinds.py)).

So the kind's template is on that module (`tasmota_base`), and the tool's
end-of-run check, which switches relay 1 and reads it back, switches the
light alone; it leaves the fan as it is.

Blakadder's template is named `Sonoff iFan02`, the kind's own name, which
the tool also takes as a name an earlier release gave a kind's template
(`names_its_tasmota`): once the kind is ready, or in the emulator under
`AUTOFLASH_NOT_READY_YET` (`kinds.ALL`), a Tasmota someone installed with
it is taken for one the tool converted; while the kind is Readout wanted, a
released tool takes it for no kind. Nothing is done to it for that alone:
on the ESP8266 no route moves Tasmota to ESPHome, and back to Sonoff's
firmware a run needs the device's Sonoff identity, kept on it or in its
eWeLink record, and the person's go-ahead.

## Its second chip and SetOption1

On iFan02s running Tasmota, a power cut set WifiConfig to 2
([Tasmota issue #8996](https://github.com/arendst/Tasmota/issues/8996), as
Blakadder's page cites it), and `SetOption1 1` solved it: with the option
on, a button no longer runs WifiConfig or Reset
([`support_button_v4.ino`](https://github.com/arendst/Tasmota/blob/v16.0.0/tasmota/tasmota_support/support_button_v4.ino),
16.0.0). So the second chip's key lines can look to Tasmota like presses
held, or pressed many times, as the power comes back. A button held 40
seconds by default runs `Reset 1`, which puts every setting back to its
default, Rule3 with them, where the tool keeps the device's Sonoff identity.
The tool gives this kind's Tasmota `SetOption1 1` (`tasmota_options`), at
F4 with its template; Tasmota answers `SetOption1` as `ON` or `OFF`, which
F4 reads as 1 or 0 (`setting_value`). Before F4, while a conversion has
Tasmota lite and then the full build on their own defaults (W1, W2), the
option is off, and Tasmota's button 1 is GPIO0: on a real iFan02 the key
line there could run one of those commands in that window (inferred from
the code, not seen). No other device is given the option: it also limits
what a button's presses do, and the evidence is the iFan02's.

## Its ESPHome

[`esphome.yaml`](esphome.yaml) has the light as a relay, a switch named
`Relay` with [`relay.yaml`](../shared-esphome/relay.yaml), so that the
tool's detection and end-of-run check, which switch `/switch/Relay`, find
it as on every device; and the fan as a fan with three speeds over the
three lines, set from the table above, with
[`fan.yaml`](../shared-esphome/fan.yaml): a power-on state and a countdown,
as a relay's. Its key lines toggle as Tasmota's module's buttons do, once
the lines are written again four seconds after a start; how the second
chip reports its remote and button on them is inferred from Tasmota's
module, not seen.

ESPHome 2026.10.0's fan saves nothing under `restore_mode: NO_RESTORE`
(`Fan::save_state_` returns at once), but makes its preference whatever its
restore mode (`Fan::restore_state_`, called from the speed fan's `setup`):
that is a `FanRestoreState`, 11 bytes packed, three words and a checksum
word, in the preferences the device's Sonoff identity shares. So this
config takes the room of six saved entities: the light's state and
power-on choice, the fan's saved state and power-on choice, and the fan's
own, as two ([`test_esp8266_identity_room.py`](../../tests/repo/test_esp8266_identity_room.py)'s
`FAN_ROOM`; `esphome_saved_entities` in
[`kinds.py`](../../tools/autoflash/kinds.py)). The fan's saved state is
one number of its own, a word and a checksum word, as a select's choice is.

## Its Sonoff firmware

The first stages sent in from an iFan02 show it on `PSF-B04-GL`, with no
version. That model's firmware is the Dual R2's build, one four-channel
build for every device on it: it switches GPIO12, GPIO5, GPIO4 and GPIO15
from GPIO0, GPIO9, GPIO10 and GPIO14, read from the firmware and seen in
the emulator ([the Dual R2's build](../../docs/espressif-research.md#the-dual-r2s-build)),
and has no fan speeds. On an iFan02 those are the light's and the fan's
lines and the second chip's key lines, so the build would drive each fan
line on its own; that the second chip takes that, and that a real iFan02
runs this build at all, is read from the model it reports, not seen.
SonoffLAN's code gives the iFan02 four channels, which fits. The 3.8.2
eWeLink offers the devices on `PSF-B04-GL` is FlashDumps'
`SONOFF_Dual-R2-TwoGang_(FWSWES-0485)_ESP8266_v3.8.2_user1.bin` and
`..._user2.bin` (`B04_USER1` and `B04_USER2` in
[`flash.py`](../../tools/espressif/emulator/esp8266/flash.py)). Of the public
apps of that build ([the 4CH Pro R3's research](../sonoff-4chpror3/research.md#its-sonoff-firmware)),
3.4.1, which FlashDumps publishes as the 4CH Pro's, is the earliest; the
iFan02 is the oldest design on that model (its schematic is of 2017), so
it is the nearest public stand-in for one never updated. No FlashDumps file
at its pinned commit names the iFan02; its iFan03 and iFan04 file
(FWFAN-FB85) is another build.

## Its flash

No iFan02's whole flash is published. So the test copy is the default, the
S26R2's public flash (`DONOR` in `flash.py`), with the 3.8.2 above in
user1, as for every kind with no public flash of its own; its factory
record is made to name `PSF-B04-GL`, the model the app names.

## In the emulator

The ESP8266 emulator's check (`tools/repo/emulator_check.py sonoff-ifan02`)
builds its test copy with `flash.py --device sonoff-ifan02`: the S26R2's
public flash with the 3.8.2 above in user1, its identity made up, its
factory record naming `PSF-B04-GL`, its account at the stub naming the
product `IFAN02` and the model `PSF-B04-GL`, and the stub offering it both
halves of that 3.8.2. The S26R2's factory record gives its `uiid` as -1,
which the test copy keeps; a real iFan02's is 34 by SonoffLAN's code, not
exercised.

The emulator wires the template's buttons and reads its relays' pins; it
has no second chip. So the check shows each firmware follows and drives the
ESP8285's lines as the sources say, not that a real iFan02's light and fan
follow them. It presses key line 1 alone, on each firmware, for the light;
on Tasmota and ESPHome it also sets the fan to each speed and off, reading
relays 2 to 4 at their pins (`fan_problem` in
[`check.py`](../../tools/espressif/emulator/esp8266/check.py)). Sonoff's
build has no speeds, so on Sonoff's firmware the fan is not set.

Seen on 10 December 2026, the whole check passed on two emulators, its
exit status 0, all twelve results passing:

- **The readout.** The tool, run unattended on a computer on the device's
  Wi-Fi, took it as an iFan02 (its summary naming it `IFAN02 3.8.2`), read
  it out from Sonoff's 3.8.2 and restarted it into that firmware, which came
  back online at the stub by itself; the readout it kept was whole, and that
  copy, started as it is on the chip it is sealed for, ran Sonoff's
  firmware. The emulator's key line 1 (GPIO0) switched relay 1 (GPIO12)
  each time it was pressed after.
- **The conversions.** ESPHome and Tasmota each started on it with the
  pins above, each run passing its end-of-run checks, which switched the
  light, and its report saying the Sonoff identity was kept, and the backup
  the tool took first put Sonoff's firmware back. Key line 1 switched the
  light on every firmware each way ended on. On Tasmota and on ESPHome the
  fan, set to speeds 1, 2 and 3 and then off, said each speed and had
  exactly that speed's relays on at their pins, the light left as it was:
  Tasmota's `FanSpeed` ran, so its template was on its iFan02 module. F4
  found `SetOption1` answering `OFF`, gave it, and read it back as `ON`.
  This ESPHome's preferences take the room of six saved entities
  ([above](#its-esphome)); the identity's record fitted, and the report
  said it was kept.

Seen again on 10 December 2026, the check ran whole on 3.4.1 of that build
(`AUTOFLASH_ESP8266_EMU_STOCK_APP`), the user1 FlashDumps publishes as the
4CH Pro's, which names no model, the test copy's factory record naming
`PSF-B04-GL`, the stub offering 3.8.2: exit status 0, every result passing
as on 3.8.2, each run starting from Sonoff 3.4.1, the fan set to each speed
on Tasmota and ESPHome. Which version a real iFan02 runs is not known.

The fan step was shown to fail when what it checks is broken, each run once:
with the template put on Tasmota's Sonoff Basic module (`tasmota_base` 1),
Tasmota's fan failed, saying nothing when set to speed 1, `FanSpeed` not
being there; with speeds 2 and 3 swapped in the kind's `fan_speeds`, the
fan failed on both firmwares at speed 2, its relays not the table's.

Key lines 2 to 4 (GPIO9, GPIO10, GPIO14) were not pressed. The readout was
kept, not sent, so the check did not show it reaching the readout service.

## Questions still open

- Whether a device eWeLink calls `IFAN02` has the board Itead's schematic
  shows, and which version of `PSF-B04-GL` it runs: a real one's readout
  would say.
- What the second chip does with the ESP8285's lines: whether it follows
  their levels, as Tasmota's module and this project's ESPHome take it to,
  and what it does with a fan line switched alone, as Sonoff's four-channel
  build switches them.
- How the second chip reports its case button and radio remote on the key
  lines - presses, held levels, or not at all - and whether it holds one
  long enough, as the power comes on, for Tasmota to run `WifiConfig` or
  `Reset 1` before F4 gives it `SetOption1 1`.
- Whether it wants the lines written again once started, as Tasmota's
  driver does four seconds after a start.
- Whether a real iFan02's boot.bin and flash chip are the S26R2's, and
  whether it starts the ESPHome and Tasmota the tool installs: the emulator
  has neither its ESP8285 nor its flash chip.
