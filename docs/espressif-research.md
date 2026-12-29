# Espressif research

What is known about the ESP32 and ESP32-C3 devices the tool converts or
might, and how it was found, so you need not repeat the work.
[device-research.md](device-research.md) lists the rest, by chip family and by
device; [Beken research](beken-research.md) is laid out the same way.

"Emulator" below means the device ran under QEMU against the stub cloud
([emulator.md](emulator.md)); nothing here ran on a real device unless it says
so. Having no relays, meters, buttons or screens, the emulator cannot prove a
device's wiring. The legal footing for studying the firmware is
in [legal.md](legal.md#studying-and-emulating-the-firmware).

## Devices

| Device | Chip | Layout | Firmware name | Source of the firmware | In the emulator |
|---|---|---|---|---|---|
| S60TPG | ESP32-C3 | S60 style | `FWSW-E32S60-S60-ESP32C3FN4` | whole dump | converts both ways |
| POW Elite (POWR316D) | ESP32 | S60 style | `FWSW-E32POWP-POWPRO-ESP32D0WDV3` | whole dump | converts both ways, and back |
| POW Elite 20A (POWR320D) | ESP32 | not known | `FWSW-E32POWP-POWPRO-ESP32D0WDV3`, the POW Elite's | the POW Elite's update file, on its flash, on a POWR320D's board | a conversion turned down, though told to convert all the same it goes to Tasmota and ESPHome and between them; its readout whole and the device left on Sonoff's firmware, also after a power cycle ([where it stops](../devices/sonoff-pow-elite-20a/README.md#where-it-stops)) |
| POWR316 (POW Origin) | ESP32 | not known | `FWSW-E32POWP-POWPRO-ESP32D0WDV3`, the POW Elite's, assumed | the POW Elite's update file, on its flash, on a POWR316D's board | a conversion turned down, its readout whole and the device left on Sonoff's firmware, also after a power cycle ([where it stops](../devices/sonoff-powr316/README.md#where-it-stops)) |
| POWCT | ESP32 | S60 style | `FWSW-E32POWCT-POWCT-ESP32D0WDV3` | whole dump | converts both ways |
| TH Elite (THR320D) | ESP32 | TH style | `FWSW-E32THR3-THR3-ESP32D0WDV3` | whole dump | converts both ways |
| TH Elite 16A (THR316D) | ESP32 | not known | `FWSW-E32THR3-THR3-ESP32D0WDV3`, the TH Elite's | the TH Elite's update file (1.3.0), on its flash | comes online at the stub; a conversion turned down, its readout whole and the device left on Sonoff's firmware, also after a power cycle ([where it stops](../devices/sonoff-th-elite-16a/README.md#where-it-stops)) |
| TH Origin 16A (THR316) | ESP32 | not known | `FWSW-E32THR3-THR3-ESP32D0WDV3`, the TH Elite's | the TH Elite's update file (1.3.0), and its dump's own 1.0.2, on its flash | a conversion turned down, its readout whole and the device left on Sonoff's firmware, also after a power cycle; taken all the same, converts to either firmware and to the other ([where it stops](../devices/sonoff-thr316/README.md#where-it-stops)) |
| Dual R3 | ESP32 | TH style | `FWSWES-E32DR3-DUALR3-ESP32D0WDV3` | update file, on the TH Elite's flash | converts both ways |
| NSPanel | ESP32 + PSRAM | S60 style, no `reserve` | `FWPNL-E32NSP-NSPANEL-ESP32D0WDV3` | whole dump | boots; rejects a one-record file at the header ([why](../devices/sonoff-nspanel/research.md#the-nspanel-wants-three-records)) |
| BASICR4 | ESP32-C3 | its own ([below](#flash-and-layouts)), table at 0xC000 | `FWSW-E32R4-BASICR4-ESP32C3` | update file, on the S60's flash laid out on a real one's table | converts both ways, and back ([how](#converting-a-table-at-0xc000)) |
| MINIR4 | ESP32 (+ PSRAM, by its firmware's name) | S60 style | `FWSW-E32R4-MINIR4-ESP32D0WDR2V3` | update file | converts both ways, and back; 1.0.1's pair record too ([below](#sonoffs-ais-sdk)) |
| M5 1C, 2C, 3C (not Matter) | ESP32 | unknown | `FWSWES-E32T5-T5-ESP32D0WDV3` | update file | goes quiet, never starts its Wi-Fi |

The stock model a firmware gives itself is `E32-MSW-NX` on the NSPanel,
`E32-2SW-P0` on the Dual R3 and `ESP32D0-MSW-T5` on the M5. The POW Elite
shares its stock model with the POW Elite 20A (POWR320D), which is wired
differently, and with the POWR316, the POW Elite without its display, and
the TH Elite shares its own with the THR316D, and with the THR316, the
THR316D without its display and dry contact, so a device kind in the tool
can let the eWeLink product model decide which it is. Each also shares its
firmware (the POWR316 is taken to: its firmware's name has not been seen),
which tells them apart only on the POW Elite: 1.2.0 reads GPIO21 and GPIO23
at start-up and drives one model's relay or the other's, with its limits;
GPIO21 high is a third board, latching, with limits of 26 A and 6250 W,
which no device listed here is
([how](../devices/sonoff-pow-elite/README.md#which-relay-sonoffs-firmware-drives)).
That firmware knows no board without the display, so it cannot tell a
POWR316 from a POWR316D: on it a POWR316 has the POWR316D's board, both pins
low.
The TH Elite's drives every model's pins on every switch, the THR316D's and
THR316's GPIO21, the THR320D's latching pair and the Elites' dry contact, with
no pin read
([how](../devices/sonoff-th-elite/README.md#which-relay-sonoffs-firmware-drives)).

### Locked devices

Reported locked, with secure boot and flash encryption, are the
[MINIR4M](https://www.elektroda.com/news/news4160452.html), the M5's Matter
versions ([M5-3C-80W](https://www.elektroda.com/rtvforum/topic4125389.html),
whose public dump is encrypted and so unusable) and the MINI-D. The MINIR4M's
update file (1.2.0) and the MINI-2GS's (1.1.2) are each signed for secure
boot: the app image ends in a 4 KB signature block (`E7 02`, ESP-IDF's secure
boot v2), so the device takes only images Sonoff signed. No update of a device
this tool converts has one (the BASICR4's, MINIR4's, POW Elite's, Dual
R3's and M5's were looked at).

The [MINI ONE PM](../devices/sonoff-mini-1gsp/README.md)'s update, 1.0.7 as
eWeLink offered it to the one readout of it, cannot be looked at so: it is a
FOTA container named `SN-ESP32C6-MINI1GSP-01` (an ESP32-C6, by its name)
whose payload is not a plain ESP image. The first 64 KiB of it measure a
Shannon entropy of 8.00 bits per byte, where a plain ESP32 app measures
about 5.5, so it is encrypted or compressed. Which, and so whether the
device is locked, is not known.

Matter is not itself the lock (the S61 carries a full Matter stack, and its
updater checks integrity only): Espressif's secure boot on an ESP32 Matter
build is, and any of these shows it before anything is written:

- the partition labels `esp_secure_cert`, `nvs_matter` or `fctry`, though not
  alone: a BASICR4 has all three, unused, and is not locked (the bridge ran on
  it and read its flash out in the clear);
- a signature block after the app image in its update file, as above;
- `secure boot v2` or `flash encryption is enabled` in a serial boot log;
- `Download mode is disabled` with GPIO0 held low;
- a dump with no readable partition table.

Each backup logs the fuses too ([below](#what-a-backup-logs)).

## Flash and layouts

| Partition | S60 style | TH style | Locked Matter | BASICR4 (table at `0xc000`) |
|---|---|---|---|---|
| `esp_secure_cert` | | | `0xf000`, `0x2000` | `0xd000`, `0x2000` |
| `nvs_matter`, `nvs_matter_bkp` | | | `0x11000`, `0x17000` | `0x10000`, `0x16000`, `0x6000` each |
| `nvs` | `0x9000`, `0x10000` | `0x9000`, `0x40000` | `0x1d000`, `0xf000` | `0x1c000`, `0x10000` |
| `reserve` | `0x19000`, `0x4000` | | | |
| `otadata` | `0x1d000`, `0x2000` | `0x49000`, `0x2000` | `0x2c000`, `0x2000` | `0x2c000`, `0x2000` |
| `phy_init` | `0x1f000`, `0x1000` | `0x4b000`, `0x1000` | `0x2e000`, `0x1000` | `0x2e000`, `0x1000` |
| `ota_0` | `0x20000`, `0x1f0000` | `0x60000`, `0x1a9000` | `0x30000`, `0x1e0000` | `0x30000`, `0x1e0000` |
| `ota_1` | `0x210000`, `0x1f0000` | `0x210000`, `0x1a9000` | `0x210000`, `0x1e0000` | `0x210000`, `0x1e0000` |
| `fctry` | | | `0x3f0000`, `0x6000` | `0x3f0000`, `0x6000` |

All four are 4 MB, with `ota_1` at `0x210000`. A table can hold more than one
NVS partition, as the BASICR4's does: the firmware's settings are in the one
labelled `nvs` (`flashmap.nvs()`), and a readout keeps only the settings it
lists of every one (`scrub.py`). They are a pattern to guess
from, not to assume: the Dual R3, first guessed S60 style, showed TH style in a
real one's boot log. So after its backup a device's table is compared, by hash,
with the one its kind expects, and a run that finds another stops before
anything of Sonoff's is written over.

These layouts were seen on real units:
[the Dual R3's boot log](https://community.home-assistant.io/t/help-with-flashing-sonoff-dual-r3-please/297547?page=2)
(stock by its labels and IDF 4.1, though the poster does not say it was never
flashed),
[the MINIR4's layout](https://github.com/smeso/esp32-ptm216b) (since read out
of three real ones, on 1.0.1 and 1.2.0: the S60's table, byte for byte) and
[the MINI-D's boot log](https://community.home-assistant.io/t/can-you-flash-a-sonoff-mini-d/932312).
No stock table was found for the BASICR4, the non-Matter M5 or the Dual R3
Lite.

### The Dual R3's work mode

The Dual R3 drives two relays or a motor (Sonoff's curtain motor mode), which its firmware (1.6.1)
keeps as `deviceMode` in its user settings (the JSON in NVS namespace
`user_usual`, key `content`) and reports it to eWeLink as `workMode`: 1 is
relays (it then loads each relay's saved state), 2 is a motor, and 3 is a third
mode not looked into. Finding no `deviceMode` at start-up, or one outside 1 to
3, it writes 2 and runs as a motor, refusing every switch from eWeLink with
error 400. A `workMode` update through eWeLink changes the mode, and to relays also puts
the motor's own settings (below) back to its defaults, `calibrate_time` alone kept: turned
to a motor again, it is an uncalibrated one, not reversed, its wall switches push-buttons
(seen in the emulator, 29 December 2026). This was read
in the firmware's start-up and `workMode` handler and seen in the emulator;
[SonoffLAN](https://github.com/AlexxIT/SonoffLAN) also treats workMode 2 on a
Dual R3 (uiid 126) as a cover. The firmware resets all its user settings,
`deviceMode` 2 among them, when it registers with an account other than the
one its `user_unusual` settings name (`finalUserApikey`).

Beside `deviceMode`, the user settings' keys include the motor's own:
`calibrate_time`, `motorCalibrate`, `calibrateWay`, `motorLocation`,
`limitCurrent`, `motorDriverReverse`, `motorKeyReverse` and `motorSwMode`.
eWeLink's `motorTurn` (0 stop, 1 open, 2 close), `location` and `currLocation`
(0 closed, 100 open) are how SonoffLAN drives it; the firmware also takes
`outputReverse`, `motorSwReverse`, `motorSwMode` and `calibration`, and
reports `calibState`. What they mean was seen in the emulator, driving the
stock firmware through the cloud stub and reading its output pins through
QEMU's monitor:

- **`outputReverse`, kept as `motorDriverReverse`, swaps the outputs.** Not
  reversed, `motorTurn` 1 (open) drove GPIO27 (output 1) and 2 (close) GPIO14
  (output 2); after `outputReverse` 1, which the firmware saved at once as
  `motorDriverReverse` true, open drove GPIO14 and close GPIO27. An
  uncalibrated motor ran until stopped.
- **`calibrate_time` is the travel in milliseconds**, one time for both ways.
  `calibration` 1 starts the firmware's own calibration by the motor's current:
  it runs the motor open for 2 s, measures its current and keeps half of it as
  `limitCurrent`, then closes until the current falls below that - the motor's
  limit switch has opened - opens fully and closes fully, timing each full
  travel. With [the emulator's motor](emulator.md#a-motor) at 8 s each way it
  kept `calibrate_time` 8000; at 13 s, 12000; both with `motorCalibrate` true,
  `calibrateWay` false and `calibState` 1 reported. It notices the end a second
  or two late and takes that off, so its time is a little short of the real
  one, never long. Its start-up code takes `calibrate_time` as the travel only
  with `motorCalibrate` true, and moves the motor by 10000/`calibrate_time`
  hundredths of a percent each millisecond (FreeRTOS ticks, 1 kHz, read in its
  calibration handler).
- **`motorSwMode` is how the wall switches are read, and `motorSwReverse`,
  kept as `motorKeyReverse`, swaps them.** Seen in the emulator, closing and
  opening S1 (GPIO32) and S2 (GPIO33) through
  [the board's buttons file](emulator.md#buttons-and-wall-switches), the
  motor uncalibrated, and reading the outputs; each mode set through
  `motorSwMode` and taken at once:
  - **2, push-buttons**, the firmware's own default for a motor (a test copy
    started in motor mode reported `motorSwMode` 2, `motorSwReverse` 0): a
    switch acts as it is let go, however long it was held. S1 opens, S2
    closes, and either while the motor runs stops it, whichever way it runs.
  - **3, hold to run**: the motor opens while S1 is closed and closes while
    S2 is, and stops as it is let go, or while both are closed; let one of
    the two go and the other runs it again.
  - **1, one push-button** on either input: each press, acted on as it is let
    go, goes open, stop, close, stop in turn, on from the way it last ran.
  - **`motorSwReverse` 1** has S1 close and S2 open in modes 2 and 3, as its
    handler's flag, read in the disassembly, suggested. In mode 1, where
    either switch does the same, it changes nothing.

  The button (GPIO0), pressed briefly, did nothing in motor mode.

So the tool carries `calibrate_time` as both travel times, only with
`motorCalibrate` true and the time in `TRAVEL_RANGE`, `motorDriverReverse`
as the direction, and `motorSwMode` and `motorKeyReverse` as the wall
switches' mode and way round, and logs the rest
([the device's page](../devices/sonoff-dualr3/README.md#a-motor)). Until it
answers the chip ID at register `0x7F` (`0x776110`), the firmware reads
nothing else of the CSE7761: the emulated meter answers it, and only then did
the firmware measure at all.

The emulator's Dual R3 runs on the TH Elite's settings, which have no
`deviceMode`, so [public_dump.py](../tools/espressif/emulator/public_dump.py)
gives it `{"init":"true","deviceMode":1}` (the firmware adds its other
defaults) and makes the test copy's account the stub's, keeping the mode.
That a Dual R3 comes in relay mode is assumed: its factory's setting is not
known. A second test copy is given `{"init":"true","deviceMode":2}`, a
motor's (`public_dump.py --motor`); started on it, the firmware wrote the
motor's own keys as `calibrate_time` 0, `motorCalibrate` false,
`motorLocation` 0, `limitCurrent` 0 and both reverses false: an uncalibrated
motor's, seen in the emulator. A third (`--motor calibrated`) is given a
motor calibrated at 8 s with its outputs reversed, as the firmware keeps one,
its wall switches hold to run (`motorSwMode` 3) and swapped
(`motorKeyReverse` true); a fourth (`--motor one-button`) `motorSwMode` 1.

#### The Dual R3's inching

As two relays, its firmware (1.6.1) can switch each off a set time after it
comes on, eWeLink's inching. Set through [the cloud stub](cloud-stub.md) as the
app sets it, `{"pulses": [{"outlet": 0, "pulse": "on", "width": 3000}]}`, and
watched on the relays' pins in the emulator on 24 December 2026:

- **Where it is kept**: in the user settings beside `deviceMode`, at once, as
  `pulse0State` and `pulse1State` (true or false) and `pulse0Time` and
  `pulse1Time` (milliseconds), 0 for output 1. The firmware writes false and 1000
  for each where it finds none, so none ever set is that. One cleared is false
  with its time kept, and does nothing.
- **What it takes**: 500 to 3,600,000 ms, in steps of 500. Any other whole
  number, or text, is refused with error 400 and changes nothing; 1500.5 was
  taken as 1500.
- **It only switches off.** A relay coming on went off its time later, to within
  0.05 s, over the network, by its wall switch and at power-on, each relay by its
  own time; the other, with none set, stayed on. One switched off stayed off. A
  `switch` sent with `pulse`, as other devices have a direction, was taken,
  not kept, and changed nothing. Setting it on a relay that was on switched that
  relay off at once.
- **The time starts again** when a relay that is on is told to come on, and
  whole after a power cut, where the relay's power-on state has it on.
- **It has no interlock.** `lock` 1 is answered with error 0, as any name it
  does not know is (`interlock` was too), but it is not kept or reported, clears
  no inching, and both relays were on together after it.

Its button did nothing in relay mode, held for 0.06 to 1.2 s or pressed twice,
where S1 and S2 switched their relays.

Tasmota's `PulseTime` does the same, from its source (`SetPulseTimer`, 16.0.0):
the time starts as the relay comes on, again when it is told to while on, and at
power-on for a relay then on. Its value is tenths of a second up to 111, and above
that the seconds and 100, up to 65535: so 11.5 s, and any half second after 12 s,
has no value, and the tool gives the longest that is not longer, 11.1 s for 11.5.

What other firmware keeps is [below](#inching).

#### Tasmota restarted while its motor runs

Read in Tasmota 16.0.0's source and ESP-IDF 5.5's, and seen in the emulator on
the output pins, the chip reset as a real one's software resets it
([how](emulator.md#a-motor)), opening for 4 s before `Restart 1`:

- **The pins outlive the restart.** `esp_restart_noos` (ESP-IDF's
  `port/soc/esp32/system_internal.c`), which a crash ends in too, resets the
  ESP32's processors, its radios, timers, SPI and UARTs, not its GPIO. That a
  real one keeps them is from this source alone.
- **`SetOption0 1`**, Tasmota's default, saves each relay's state as it
  restarts (`SettingsSaveAll`) and puts it back (`SetPowerOnState`, which goes
  by `PowerOnState` after a power-on alone). The output stayed on, `POWER1` ON,
  the shutter's `Direction` 0 and its position the one before the move;
  `ShutterStop1` did nothing, as it stops only a shutter that moves, and only
  `Power1 0` ended it. Restarted into its safeboot (`Restart 3`, as an update
  does), the output stayed on there too, and nothing could end it: the
  safeboot, built as Tasmota's minimal firmware is, has no `Power` command,
  nor any but the few an update needs.
- **`SetOption0 0` alone** has Tasmota take every relay for off and write no
  pin: the output stayed on with `POWER1` OFF, and neither `ShutterStop1` nor
  `Power1 0` ended it, as the shutter has Tasmota skip a switch that changes
  nothing (`skip_relay_change`).
- **A rule on `System#Save`**, which runs as the settings are saved, stopped
  the shutter before the restart, and its position was saved. With
  `SetOption0 1` the output then came on again as Tasmota started, 3 s on: the
  relays' states are saved before the rule runs. With `SetOption0 0` it stayed
  off, into the safeboot too. A command the rule gives through `Backlog` would
  come too late. The same event runs at `SaveData`, given or asked, whose
  answer is then the rule's command's: the tool reads `SaveData` from `Status`.
- **The second after `System#Save`**: Tasmota saves with `restart_flag` at 2 and
  restarts a second later (`Every250mSeconds` in `support_tasmota.ino`), doing
  what it is told meanwhile. Told to open 0.1 s after the output went off, it
  switched it on again half a second later, and `Restart 1`'s `System#Init`
  line ended it 3.6 s after that. After `Restart 3` nothing would, by its
  source. No simple line in a rule closes this: `ShutterLock1` would, but
  `System#Save` runs at `SaveData` as well, and the shutter would then stay
  locked until the next restart.
- **After `Restart 99`**, which saves nothing, `gpio.digital_write` in a rule on
  `System#Init` switched the pins off 0.6 s into Tasmota's start.
- **What else `SetOption0` does**: nothing but save and restore the relays'
  states. The shutter keeps its position in a file of its own, written as it
  stops, not as it moves. `PowerOnState 0` needs no state saved.

### Inching

What each firmware keeps of eWeLink's inching, and does with it, set through
[the cloud stub](cloud-stub.md) as the app sets it and watched on the relays' pins
in the emulator on 24 December 2026. [`inching.py`](../tools/autoflash/inching.py)'s
`FORMS` has each form, and carries it to Tasmota and ESPHome.

| Firmware run | Its settings | Kept as | Takes | Switches |
|---|---|---|---|---|
| S60 1.2.0; POW Elite 1.0.0 and 1.2.0; POWCT 1.1.1 | `pulses`: `outlet`, `pulse`, `width`, `switch` | user settings: `pulse0state`, `pulse0time`, `pulse0action` (1 on, 2 off) | 500 to 3,599,500 ms | off or on |
| TH Elite 1.0.2 and 1.3.0 | `pulseConfig`: `pulse`, `pulseWidth`, `switch` | the same | the same | off or on |
| BASICR4 1.1.0, MINIR4 1.2.0 (the ais SDK) | `pulses`, as the S60's | the record `outlets`, `conf` | 500 to 86,399,500 ms | off or on |
| NSPanel 1.3.2, two relays | `pulses`, without `switch` | user settings: `pulse0State`, `pulse0Time`, and `pulse1...` | 500 to 3,600,000 ms | off |
| Dual R3 1.6.1, two relays | [above](#the-dual-r3s-inching) | the same | the same | off |

- **`switch` is what the relay goes to by itself**, so inching has two ways. `off`:
  the relay goes off that long after it comes on, and one switched off stays off.
  `on`: it comes on that long after it goes off, and one switched on stays on. Both
  over the network and by the button, within 0.1 s. A firmware that takes `switch`
  refuses `pulses` without it (error 400).
- **Set while the relay is the other way**, it switches back that time later; on the
  NSPanel, as on the Dual R3, at once.
- **After a power cut** the time starts as the firmware starts. One that goes off
  does so where the power-on state had it come on. One that comes on does so that
  long after the start where its power-on state is off, and at once where that is
  on. With the last state kept and the relay off as the power went, it came on that
  long after too, but once stayed off on the S60's 1.2.0.
- **Told to come on while on**, the relay's time starts again on the BASICR4, the
  MINIR4 and the NSPanel, as on Tasmota, and does not on the S60, POW Elite, POWCT
  and TH Elite.
- **The user settings** are the JSON in the NVS namespace `user_usual`, key
  `content`. The POWCT's has inching in `channel_params`, key `content`, beside them,
  so the tool looks in both, and says it could not read a backup with it in neither.
- **None ever set** is `false`, 500 and 2 (the NSPanel's `false` and 1000), written
  by the firmware itself; one cleared is `false`, with the time and action it was
  cleared with.
- **Other times**: whole steps of 500 ms alone. The S60's refuses any other, 1500.5
  taken as 1500, but keeps `false` and 0 for a time of 0, below 0 or no number. The
  ais SDK's takes 700 as 500 and 1501 as 1500.
- **The ais record** is 68 bytes: the magic `0x55AA` and version 1, as its other
  records, then 8 bytes for each of four outlets - inching in the second (0 none, 1
  goes off, 2 comes on) and its time in the last four, little-endian - and 8 for
  each one's power-on state and its delay. Four real ones read out, a BASICR4 and
  three MINIR4s, 1.0.1 among them, hold a record of this layout with none set
  (500 ms). They have no user settings: the test copies' are their donors', and say
  nothing of this. That the four entries are outlets is inferred: both have one.
- **The TH Elite's dry contact** moved with its relay each time, and **auto mode**
  (`autoEnable` 1 in the user settings) kept inching as it was, both ways: with no
  sensor in the emulator, the two were not seen to meet.
- **The S60's overload protection comes first**: a relay it had turned off refused
  to come on (error 400), and inching set to bring it on did not.
- **Interlock**: `lock` is refused, or not answered, on the kinds with one relay.
- **The M5's** firmware (1.3.0) names `pulse%dState`, `pulse%dTime` and
  `pulse%daction`. Its test copy never starts its Wi-Fi, so it could not be tried,
  and nothing is read of it.

The ESP8266's firmware keeps it otherwise
([below](#inching-and-interlock-on-the-esp8266-builds)).

The firmware is the same for the POW Elite 20A and the POWR316 as for the POW Elite
16A's 1.2.0, and for the TH Elite 16A and the TH Origin 16A as for the TH Elite
20A's.

On Tasmota, one that goes off is `PulseTime`
([how it counts](#the-dual-r3s-inching)). One that comes on is that with
`PowerOnState 5`, from its source (`SetPulseTimer`, `SetPowerOnState`, 16.0.0): each
relay is off as the power comes back, and one with a `PulseTime` comes on that long
after it goes off, after the power comes back, and after `PulseTime` is given. It is
what Sonoff's does with its power-on state off. What differs:

- It is one setting for every relay, so the tool gives it only to a device with no
  other relay of its own. The TH Elites' second has no `PulseTime` and follows the
  first.
- It brings a relay back on that Tasmota's own limits (`MaxPower`) turned off. The
  tool sets none.
- On a TH with auto mode on, a heater would come back on with no thermostat, so the
  tool leaves that one out.

Set in Sonoff's firmware on the test copies of the S60, the POW Elites, the
POWR316, the POWCT, the TH Elites, the TH Origin 16A, the BASICR4 and the MINIR4,
which were then converted, each relay switched itself back on Tasmota within 0.3 s
of its time, over the network, by its button and after a power cut (24 December
2026), but once a second late, as a MINIR4 started in a busy emulator. Most were at
3 s, both ways but on the POWR316 and the TH Origin 16A, which were tried going off;
30.5 s became 30, 12.5 became 12 and 11.5 became 11.1. The TH Elites' dry contact
followed each time, and an S60 with none set stayed on. The tool run again kept
times changed in Tasmota since. The NSPanel's is inferred from the Dual R3's, whose form
it has: no NSPanel can be converted yet.

#### Sonoff's settings read off the device

A conversion reads what it carries across off the device, as the first backup may be
older than what the app was last used to change
([`sonoff_kept.py`](../tools/autoflash/sonoff_kept.py), `spans`): on an ESP32 the
partition table's sector and the NVS partition its settings are in, on an ESP8266 the
three sectors its relays' record is in. The installer runs then, so nothing writes
there meanwhile. The settings do not say whether they are still whole: a partition
half erased still reads, and an ESP32 converted to ESPHome keeps its NVS partition with
what Sonoff's firmware left in it. What says so is **Sonoff's app being what the
installer would restart into**: it is only while it verifies whole and the installer has
written nothing past the partition table since it started.

| Step | What it writes, in order | Sonoff's settings |
|---|---|---|
| D5 (ESP32) | the record, a BASICR4's table copied to `0x8000`, the bootloader | left as they were |
| S1 (ESP32) | the record; the installer into the other slot, where it runs in the first; the identity; the first sector of safeboot in the first slot, which takes Sonoff's app; safeboot from `0x10000`; the rest of it; Tasmota's settings; its boot selection cleared; the table | under safeboot's second write and Tasmota's settings, once Sonoff's app is gone |
| I1 (ESP32) | the record, the identity, the first sector of Sonoff's app cleared, ESPHome, that sector, the boot selection | never written; ESPHome uses the partition once it starts |
| L1 (ESP8266) | the record, the installer's Wi-Fi, its next link with that link's first sector cleared first, the boot parameter | never written, but Sonoff's app is gone from the first link over it on |
| W1, I1 (ESP8266) | the record, any stale Tasmota settings cleared, the first sector of the app, the image from below, its settings, that sector, eboot | under the image, where that is long enough |

So Sonoff's app is always gone before anything is written where the settings are
(`plans.py` orders the writes), and a way back writes that app's first sector last. A cut
in any write leaves the app either whole, the settings with it, or not, and then they are
not read: after the identity, or in all of I1, that is on the safe side.

- **A backup asks more.** It needs Sonoff's firmware whole, bootloader and all, so D5's
  record of the run ends that, while the settings may be read until S1 or I1 writes. The
  record alone would not do for either: it is in the installer's slot, which Sonoff's
  updater erases as it takes the installer again. Until S1 or I1 writes, a power cut
  starts Sonoff's firmware, D5 done or not, as the bootloader's sectors are written
  without making the installer the next start (`plat_before_write` in the helper).
- **After that, the device's record has them.** The run writes what it read there before
  each of those steps writes anything else, or the step stops. So a run begun anew, here
  or on another computer, has them from the record. ESPHome written whole and never
  started is told from a device that has run it by the settings themselves, where
  ESPHome keeps its own (`esphome_has_run`): a move is never given an earlier
  conversion's record.
- **An earlier release's installer** gives only the whole flash, and has no such record.
  Where this release's takes its place, over Sonoff's app, the flash is read through it
  first, about a minute; one from before 4.4.2 cannot be read, and the run says so. The
  upload erases only as far as this release's image, so what is left of Sonoff's longer app
  is cleared for the record, as D5 clears it, once that app is no longer whole.
- **A move carries none of them**, only whether the firmware it left had the device drive a
  motor. The record says whether that firmware told it, so that a computer that carries
  the move on says the same of it at the end.

`tests/autoflash/test_settings_after_a_cut.py` stops each step at each write, the device
left up or its power cut, and has every run there can be take it up: its `TABLE` is what
each then goes by, on a move and with an earlier release's installer too.

Read in the emulator (29 December 2026), each part checked against the device's own
SHA-256 of it: an S60's 68 KiB in 0.5 s, a Dual R3's 260 KiB in 2.3 s, and an S20's
12 KiB in 0.4 s. Set anew in Sonoff's firmware after a readout, each was then converted
with what it had last: inching on the S60 and the S20, interlock on the 4CH R3, and
motor mode, its outputs reversed and its wall switches hold to run on the Dual R3. The
backup's files had the same SHA-256 before and after.

#### Inching on ESPHome

ESPHome has none of its own. `devices/shared-esphome/inching.yaml` adds it to the
devices above: a time and a way for each relay, and one script that waits and
switches the relay back. Watched on the relays' pins in the emulator on 24
December 2026, with ESPHome 2026.10.0 on the S60, the Dual R3 (both relays), the TH
Elite and the MINIR4:

- **It kept its time** within 0.2 s, both ways, at 0.5, 3 and 11.5 s, over the
  network, by the button and by the Dual R3's and MINIR4's wall switches. 0.3,
  3,599.5 and 86,399.5 s were taken and read back; 86,400 was refused. The Dual R3's
  two relays ran at once, one each way, and the TH Elite's dry contact went with
  its relay until it was separated.
- **After a power cut** it started whole, with each power-on state both ways. A
  setting was kept with the power cut 0.4 s after it was made; without the write to
  flash that waits for ESPHome's next loop, it was lost.
- **The overload comes first**, as on Sonoff's S60: with a load over the threshold
  (the S60 and both of the Dual R3's channels), a relay set to come on by itself
  went off after 5 s and stayed off until it was switched, as the script sees the
  overload's sensor on. Without that look, it came back on after its time, and went
  off and on again for as long as the load was there. After a power cut it does
  come on: ESPHome does not keep that its overload tripped.
- **An update**: ESPHome takes the whole of one in one call of its loop, 6 to 11 s
  here and longer over a weak signal, in which no time ends. Left alone, a relay
  with 25 s to run stayed as it was until the restart, then ran the 25 s over again.
  So a time running ends as the update begins, sent by the tool or to the device's
  own page. A connection to the update service that stalls before the update begins
  holds the device up too, with nothing to end the time then
  (`devices/sonoff-dualr3/esphome-motor.yaml` says for how long).
- **Told to come on while on**, it does not start its time again, as on Sonoff's S60:
  ESPHome drops a state that is not new. With the Wi-Fi away it ran on, and a
  `Countdown` that switched the relay started its time as any switch does.
- **A firmware keeps its settings while the device is on another**: on an S60 taken
  from ESPHome to Tasmota, back, and to Tasmota again (25 December 2026), Tasmota
  still had the `PulseTime1` it was given the first time, though inching had been
  turned off on ESPHome since. So the tool gives each relay none where it had none,
  and puts a `PowerOnState 5` left from then back to 3.

#### Inching and interlock on ESPHome on an ESP8266

ESPHome's preferences on an ESP8266 are 512 bytes, which the device's Sonoff identity
shares ([where](#keeping-the-identity-on-an-esp8266)), so
[three shared files](../devices/shared-esphome/README.md) keep every relay's time and
interlock in one value. Watched on 28 December 2026 with ESPHome 2026.10.0 on the test
copies of the S20, the Dual R2, the TX 3-gang and the 4CH R3, by an emulator built to write down each change of
a pin as the firmware makes it, in the device's own microseconds (a patch to
`EspMachine::mmio_write`, not kept here):

- **The times**: 0.3 to 5.5 s ended within 0.5 ms of what was set, over the network,
  by a button and with every relay's running at once. 0.3, 3,599.5 and 16,335.5 s were
  taken and read back; 12.3 s was kept as 12.
- **What is written**: a setting is in flash with the power cut 0.1 s after it was
  made, interlock too. Set again to what it was, it wrote nothing, nor did 70 s of
  nothing changing, nor a power cut with each relay's power-on state `On`.
- **No two relays were ever on together with interlock on**: each relay in turn over
  the network and by its button, every pair of buttons pressed in the same moment with
  none, the one and the other on before, all four at once, 120 requests with presses
  among them, interlock turned on with every relay on, each power-on state after a
  power cut, and an update sent with a relay on.
- **All are off for 49 ms or more before the next comes on.** ESPHome's own
  `interlock_wait_time` alone did not do that: it waits only where turning a relay on
  has just turned another off, so one turned on while a third waited came on 0.04 ms
  after the first went off, 18 times in 42, and one turned on right after another was
  turned off does not wait at all, by its source (`GPIOSwitch::write_state`). A
  relay's contact takes some milliseconds to open. `interlock.yaml` closes this.
- **The last told on ends on**: told on and then the first one back, or told off again
  before its wait was over, the relay between never came on.
- **As the device starts** the relays are off until the one that is to come on does,
  once. Of more than one, that is the last.
- **The identity's record** was whole after each part.

### Moving a device from ESPHome or Tasmota

From release 4.0.0 a device the tool converted - or any device on ESPHome on
Sonoff's layout, or on Tasmota on a layout of Tasmota's that keeps its boot
selection, safeboot, `app0` and settings where Tasmota's own does
(`layouts.tasmota_layout`) - moves to another firmware through the helper,
as from Sonoff's firmware: the helper sent to the firmware it runs, as that
firmware takes any update, its Wi-Fi in a sector sent trailing it, then
ESPHome's bootloader (D5) and the next firmware, planned on the computer
(`tools/autoflash/routes/espressif/onward.py`, `helper.py`). The helper's
record of the run is written as it first answers, saying the device held no
Sonoff firmware, so a computer that finds it carries the move on and keeps
only what tells the device apart.

From ESPHome (X3), on Sonoff's layout, ESPHome's update writes the helper
into the slot ESPHome does not run from, selects it and restarts. As at C2,
the helper selects the slot it came from - ESPHome, whole - for the next
start until its first write past the table, so a power cut before then
starts ESPHome, and the run sends the helper again
(`installer.resend_if_gone_back`). From there every way is the one from
Sonoff's firmware: to Tasmota, S1, the helper moving to `ota_1` first where
it landed in `ota_0` (over ESPHome); back to Sonoff's firmware, R1, beside
the helper, which moves out of Sonoff's own slot first where it is there.

From Tasmota (L2), on Tasmota's table, Tasmota is switched to its safeboot,
which writes the helper into `app0` at `0xE0000` over Tasmota and starts it,
as it takes Tasmota's own updates: any image that begins as an app and fits.
There is no slot beside it, so nothing to fall back to and none to pin over:
a power cut after it starts the helper again (`pin_self` finds the boot
selection naming itself). The helper never reaches `0x210000`
(`layouts.HELPER_MOST`), so the next firmware goes into Sonoff's `ota_1`
there, on every layout, with Sonoff's layout around it, and Sonoff's table
last (`plans.onto_sonoff_layout`):

1. the Sonoff identity, where there is one to keep, at `0x3FF000`;
2. the app's first sector cleared, then the rest of it - ESPHome, or Sonoff's
   own firmware from the backup, in `ota_1` whichever slot it ran from: an
   ESP-IDF app is mapped through the MMU, so runs from either;
3. all Sonoff's layout keeps in front of its boot selection, from the
   safeboot's first sector (`0x10000`) on first, then in front of it - for
   ESPHome an NVS holding the identity; for
   Sonoff's firmware its settings from the backup - over Tasmota's settings,
   boot selection and safeboot;
4. PHY data (cleared for ESPHome), the partitions behind the slots (a
   BASICR4's fctry) and, for Sonoff's firmware on a BASICR4, its table at
   `0xC000`;
5. the app's first sector, then the boot selection for `ota_1`;
6. Sonoff's table at `0x8000`, whole, its first entry last.

Tasmota's table stands until that last write. With Tasmota's boot selection
whole the bootloader starts `app0`, the helper; with it spoilt, the factory
app, Tasmota's safeboot, where it verifies, else `app0`. Step 3's first write
is the first over that selection, and it begins at the safeboot's first
sector, so from it the safeboot is no app (seen in the study's images, under
Sonoff's and ESPHome's bootloaders). A cut anywhere starts the helper again,
which writes on, sending only what is not right yet; the table's sector is
the one moment no order of writes makes safe (`test_helper.py` models each
cut). Nothing goes at `0x20000`, so no layout needs a temporary table: on a
TH-style layout, with its `ota_0` at `0x60000`, there is too little room in
front of `app0` for a firmware, which is why earlier releases left Tasmota
through one.

Chosen Tasmota again from the helper on Tasmota's table (a move cut off, run
again with `--new`, or put back where Sonoff's firmware cannot be put
together once Sonoff's layout is begun over Tasmota's safeboot), it writes
Tasmota's safeboot and settings again, the safeboot's first sector last,
then clears Tasmota's boot selection, which starts the safeboot
(`plans.tasmota_under_helper`); its table stays. Its safeboot still whole -
its first sector still an app's start (`helper.tasmota_safeboot_whole`) -
the helper hands the device back to it instead (T2), Tasmota's own settings
kept, and it takes official Tasmota as an update does (U5).

Where the helper finds itself on a Tasmota table no move goes from
(`onward.first_answer`), it writes nothing: with no app slot beside it,
wherever its app0 is, it clears the table's own boot selection and restarts
into the safeboot, which the bootloader then starts; with one, it runs on, and
its page takes an image of Tasmota's into that slot.

**An upload cut part way leaves the next refused.** Seen in the emulator
(`tasmota>esphome:L2:double-outage-30`): with the home network cut twice
while the helper was uploaded to Tasmota's safeboot, the next upload was
refused, "Not enough space", although the helper fits `app0`; the run after
it converted with no restart in between. Read from Tasmota 16.0.0's
`tasmota/tasmota_xdrv_driver/xdrv_01_9_webserver.ino` (inferred, not traced
on a device), the cause is a latched upload error, so real devices are
affected too, Tasmota's own app as well as its safeboot:

1. `HandleUploadLoop` (line 3545) returns at once when
   `HttpCheckPriviledgedAccess` fails. Its Referer check (lines 787-807)
   matches the Referer against the device's own address, which, off its
   Wi-Fi, is no longer the one the upload names, so the cut upload's
   abort clean-up (line 3798: `Update.end()`) never runs and the update
   stays begun.
2. The next upload's first block calls `Update.begin` (line 3682), which
   fails as one is running, and sets `Web.upload_error = 2`, "Not enough
   space". A cut connection with the Wi-Fi kept likely latches 7, "Upload
   aborted", the same way (line 3797).
3. The error is cleared only by `HandleUploadDone` (line 3504), which a cut
   upload never reaches, or by `UPLOAD_FILE_START` (line 3571), which comes
   after the early return for an error already set (line 3553). So the next
   upload is refused at once with that error; that refusal clears it, and
   its `Update.end()` (line 3555) the update begun.

The tool restarts the safeboot (`Restart 1`, `tasmota.safeboot_taker`)
and sends again on any refusal, within its three sends - official Tasmota
at F2, the helper at L2 (`resend.until_taken`) - so a refusal of
this kind costs a restart, and only a refusal on the last send stops the
run, the safeboot restarted then too, so neither F2's upload by hand nor
the next run's first send meets what it latched. An ESP8266's Tasmota is
sent nothing through its upload page: at L2 and W2 it fetches the image
from this computer
([what Tasmota checks of an update](#what-tasmota-checks-of-an-update-esp8266)),
and is restarted after one it refused or that was cut all the same, which
ends its own tries at it. Read
from the Tasmota fork of the Arduino core it is built with (2.7.8, its
`Updater.cpp` and `eboot.c` the same as core 2.7.4's), the restart is safe:
`UpdaterClass::begin` stages an upload in the free space above the running
app (lines 128-176) and refuses while one is begun (lines 77-82); eboot's
copy command is written only by `UpdaterClass::end` for a whole image that
checks out (lines 297-308), and a cut or refused upload's `end()` (lines
216-221) or error (`_setError`, line 543) clears what was begun; with no
command, eboot starts the app at 0x1000 as before (`eboot.c` lines 213-222
and 254-256). So the device, restarted or switched off and on, runs the
same Tasmota. A fix upstream could
clear `Web.upload_error` as an upload starts, before that early return, and
not let the Referer check skip the abort clean-up; not offered yet.

After a send whose answer was lost - an upload cut part way, as far as the
tool can tell - Tasmota, or its safeboot, found answering still is
restarted before the next send (`resend.until_taken`): the restart clears
the error the cut latched, which the next would otherwise meet as a
refusal. Seen in the emulator at the Espressif route's L2 before it did, one
cut spent all three sends: the cut send, the refusal it latched, and the
send taken. Now a cut costs one send and one restart. ESPHome latches no
such error (below), and has no restart to ask for, so it is sent again as
it is.

Every step that sends an image as an update - official Tasmota to its
safeboot at F2 (and as T1, U5 and F4 send it, `tasmota.install_official`),
L2 and X3 on either chip family, and the ESP8266's W2 - goes through the
one loop in `tools/autoflash/routes/resend.py`, so each sends, restarts and
stops alike. After a send whose answer was lost, or one taken, it looks for what
it sent (the installer, or the full build at W2, `resend.after_send`), and
finding the firmware it sent to answering still a minute into that look
(`resend.STILL_THERE_AFTER`), sends again; a send none of which reached the
device (its connection refused, or closed before the image's first block,
`esphome_ota.Unsent`) is sent again without a look, and so is one the device
is known not to have whole (`resend.NOT_WHOLE`), as an ESP8266's Tasmota that
fetched part of it. A send taken, its
answer come, and the device back on what it was sent to, is sent again too.
Where the look after a send whose answer was lost finds neither what it
sent nor what it was sent to, a Tasmota taker is restarted
(`resend.Taker.restart`, `tasmota.restart_after_upload`): asked to
(`Restart 1`), or, where it does not answer, the person asked to switch the
device off and on - safe by then, a whole look on: until a whole image is
taken the device starts the safeboot again, and on an ESP8266 the Tasmota
it ran - and looked for again, once; seen not to have restarted, it is
restarted again before the next send. Not found then either - or found as
neither after a send taken, whose answer came, and which nothing is
restarted for - the run stops, or at L2 and X3 asks the person to join the
installer's own network, as before (`helper.reach`).
Before, the ESP8266's L2 took a lost answer for a send taken, waiting for
the installer and stopping where it never came, and at W2 a lost answer
stopped the step, to be done again by the next run; and a device found as
neither stopped every step.

A send given up is not closed: its connection is held open
(`device.HOLD_SECONDS`), for a reason of its own (a request closed
unanswered can wedge Tasmota's web server for good). The next send never
meets it on Tasmota. Its web server serves one connection at a
time - Arduino's `WebServer::handleClient` takes one `_currentClient` and
reads an upload's whole body, calling Tasmota's `HandleUploadLoop` for each
block, before it accepts another - so the firmware sent to answers the look
as itself only once the last upload is over there, and the loop sends again
after a lost answer only on that, or after a restart. ESPHome's update
service is no web server, and that rule is not its: there the next send
finds the service held by the update before until ESPHome gives it up
(`esphome_ota.Busy`), and waits that out (`handover.wait_out_lost_update`).

F2 had a loop of its own inside another: each upload tried up to three
times, the safeboot restarted after a refusal or any error at all but the
last, inside up to three rounds of upload and look - up to nine uploads and
six restarts - and only an upload's error was left to the person to upload
by hand. On the shared loop, an upload whose answer has not come within two
minutes in all (`resend.ANSWER_WITHIN`, the wait for the POST's reply), as
one did once in the fault matrix, is a send whose answer was lost like any
other: looked for, and sent again from a restart where the safeboot answers
still. Three sends at most, as at L2. Seen in the emulator before the
restart after a cut (`sonoff>tasmota:F2:outage-180`, on an S60): the first
upload stalled and was given up after 120 s, the safeboot answered still,
the second was refused "Not enough space", and the third, after a restart,
was taken. With the restart, the same scenario took two uploads and no
refusal, on an S60 and a POW Elite. Every F2 fault scenario with a spoilt
image, a changed packet, the device switched off, the network cut or two
of those (`badimage`, `corrupt`, `deviceoff`, `outage`, `double`, on both
routes to Tasmota, on an S60 and a POW Elite) converted in one run, none
left to the person; on a sample of them again, and of L2's, with the
restart after a cut, three uploads at most (the doubles), where four before,
and no refusal after a cut. Kept off through the wait and the look
(`deviceoff-600`, at F2 and L2 on both routes, on both devices), the device
was asked for by the run - "switch it off and on - it is safe now" -
switched on, found back on the safeboot, sent the image again and
converted, in the one run. The
safeboot refuses a spoilt official Tasmota as "Upload failed. Enable
logging 3", once it has the whole image. Only a refusal, a lost answer or a send none of which went is sent
again; any other error stops the step at once. Once the loop gives up
(`resend.GaveUp`, its cause the last send's error), or the safeboot does
not answer again once restarted, F2 alone still has a last resort: the
person is asked to upload official Tasmota through the safeboot's own
page, as before; the installer's steps have none, a failed move being
started again by the next run.

ESPHome, the X3 side, is sent the installer again within the run too, with
no restart: ESPHome has none the tool can ask for, and needs none. Its
update component drops an update it refused at once, and one cut part way
once its wait for the rest is over (`esphome_ota.DEVICE_DATA_TIMEOUT`), the
next send waiting that out (`handover.wait_out_lost_update`). Seen in the
emulator before this change, `esphome>tasmota:X3:badimage-once`: ESPHome
refused the spoilt installer ("finishing the update failed"), the run
stopped, and the next run, two seconds later, sent it and ESPHome took it,
not restarted in between. It writes nothing of an update over the app it
runs - into its other slot on an ESP32, staged above the app on an ESP8266
- so it runs on as it was.

**The Wi-Fi it is sent.** The helper's image is the published one, byte for
byte, on every device, so the computer can tell it by its SHA-256
(`onward.published_helper`). The Wi-Fi a move gives it goes in the sector
past its image, in the same upload, trailing the image padded to a whole
sector (`helper_protocol.with_wifi`): checked by its own SHA-256 as the helper
starts, it joins with it as it would with Sonoff's. Both updaters write the
bytes past the image as they are: seen in the emulator, the helper sent by an
ESPHome update and by Tasmota's safeboot each joined the home network with
none of Sonoff's Wi-Fi saved. The helper's own move into its other slot on a
move from ESPHome sends the sector along too. As its last act before every
restart it makes itself (`POST /restart`, or into a copy of itself it took),
the helper erases the sector and reads it back clear, or does not restart:
an erase on SPI NOR flash leaves nothing of what was there, so the firmware
it starts never finds the password, and needs no image of its own to clear
it. It does not clear the sector as it starts, as a helper started again
after a crash or a power cut rejoins the network with it: so a crash, a
brownout or a power cut part way through a run can leave the details in the
helper's slot until that slot is written over. Should that firmware not start and the
bootloader fall back to the helper, which still verifies, it finds no Wi-Fi
and raises its own network, onto which the run walks the person as ever
(`helper_check.py`). The run's record is kept: it holds nothing private, and
a computer carrying the run on needs it.

**A record written as an earlier helper left can outlast a move from ESPHome.**
ESPHome 2026.10.0 erases its other slot 64 KB at a time ahead of what it writes
(`next_erase_end` in its `ota_backend.h`), so up to the next 64 KB of the slot past
what it is sent: the helper's image and its Wi-Fi sector. The record is two
sectors past the image, in two places of a sector each. The slots of every
Sonoff layout begin on a 64 KB boundary, so what is left goes by the chip alone.
For the helper 5.0.0, from its slot's start:

| Chip | Sent | Erased | The record's two places |
|---|---|---|---|
| ESP32-C3 | to `0xA5000` | to `0xB0000` | `0xA6000`, `0xA7000`: both erased |
| ESP32 | to `0x9E000` | to `0xA0000` | `0x9F000`, erased; `0xA0000`, left as it was |

A helper of another size changes both rows. Seen so in the emulator
(29 December 2026), read through the helper as X3 had sent it, before it wrote:
on an S60 both places were clear, and on a Dual R3 the first was, while the
second still held the conversion's record, complete, with Sonoff's settings as
that run had read them.

So no record is taken for the run's own by its being there. ESPHome opens a
namespace of its own, `esphome`, in the device's settings as it starts, before
anything else (`open` in its `esp32/preferences.cpp`). The tool writes none, and
none was in any of 81 backups of Sonoff's settings taken in the emulator. Where
ESPHome is whole beside the helper and that namespace is there, the record of a
run that did not come from ESPHome is of one that was over (`esphome_has_run` in
`routes/espressif/helper.py`), and is left out. On a move from
Tasmota there is no record there to find.

**Another Tasmota layout.** Read through the helper, any table of a Tasmota
with its safeboot is taken where its boot selection is at `0xE000`, its
safeboot at `0x10000`, `app0` at `0xE0000` and its settings at `0x9000`, as
the plans write them (`layouts.TASMOTA_RELIED_ON`); its other partitions are
no matter, a move off it writing Sonoff's layout over all. Tasmota is asked
before anything is written (`onward.tasmota_layout_fits`); from its
safeboot, which cannot say, the helper reads it once it runs, and on any
other it clears that table's own boot selection and restarts into the
safeboot (`helper.hand_back_to_safeboot`), whose page takes Tasmota back,
saying plainly that the layout is not supported.

**Going back to Sonoff's firmware with no backup here.** R1 puts it together
from Sonoff's official firmware and the identity the device keeps, or its
eWeLink account's record of it. On a move, A5 checks that identity is to be
had - read off Tasmota, the device an ESPHome of this tool's or one a run
here kept it on (`sonoff.identity_counted_on`), or the account's record -
and stops otherwise, then fetches and checks that firmware, all before the
helper is sent (`sonoff.firmware_to_hand`); one that
cannot be fetched then, or at R1, is tried again, then the run stops - never a
reason to switch firmware. Where it cannot be put together at all
(`sonoff.put_back`): ESPHome still whole beside the helper, the firmware the
device came from, is restarted into; Tasmota, which the helper took the
place of, is handed back to its safeboot with its settings kept where
nothing of Sonoff's is written over it yet, or else written again; and a
device part way from Sonoff's firmware, or
a BASICR4, whose identity only its backup on the first computer holds, stops
and asks - stop, or Tasmota or ESPHome here. With no record of the run (one
given another firmware), what it came from is read off the device: Tasmota's
table under the helper, or the app its fallback holds.

**Updates and the bootloader.** An update of this tool's ESPHome (U1) or
Tasmota (U5) stays on the firmware's own updater, unless this release's
ESPHome bootloader is newer than the device's - one this tool published
before it (`images.EARLIER_BOOTLOADERS`, oldest first): then it goes through
the helper, which alone writes one (X3 or L2, D5, then ESPHome beside it, or
Tasmota's safeboot started again with its settings kept and the update
uploaded to it). A bootloader the tool never published, Sonoff's or another
tool's, is not taken for older: nothing says what it is, and one that starts
the firmware is kept rather than written for an update, its one write no
order makes safe. Tasmota hashes its bootloader on the device; ESPHome cannot,
so the computer's records of the D5 that wrote it say. Every release so far
has published the same bootloader for each chip, so no update brings one yet.

A run an earlier release left part way - on the mover, the startup firmware
or the interim Tasmota - is not carried on (`source.EARLIER_PART_WAY`): a
device every release finished on ESPHome or Tasmota moves, a device left
between them is finished with the release that began it. In the emulator,
`emulator_check.py` moved the S60, the BASICR4, the
POW Elite, the POWCT, the TH Elite and the Dual R3 each way, and back to
Sonoff's firmware from Tasmota (`--back`), each move in about a minute.

### One bootloader

Every device ends with ESPHome's bootloader, whatever it came from: D5 writes
it on every route, from Sonoff's firmware and on every move from ESPHome or
Tasmota, whatever bootloader the device's converter left. The installer
(bridge 5.0.0, the helper) writes it itself, whole, read back and the old
one put back on a mismatch; a bootloader already ESPHome's is left as it is
(`helper.step_bootloader`). Seen in the emulator: an S60's
Sonoff bootloader (ESP-IDF 4.4.2) replaced by ESPHome's and read back equal,
and the device then starting ESPHome under it. An ESP-IDF 5.3 app may write
the bootloader and the table only when built with
`CONFIG_SPI_FLASH_DANGEROUS_WRITE_ALLOWED`; without it ESP-IDF aborts such a
write. The helper allows them only whole, for the table it was planned for.

### What starts under which bootloader

Seen in the emulator, from images put together by hand (the device's
bootloader region, its table and published firmware, nothing of Sonoff's
settings), on an S60, a POW Elite and a TH Elite:

- ESPHome (ESP-IDF 5.5), Tasmota's official Safeboot 16.0.0 and the helper
  all start under Sonoff's own bootloaders (ESP-IDF 4.4.2 on the S60,
  4.1.1 on the POW Elite), from either slot, on both layouts. ESPHome's
  bootloader is there for ESPHome's rollback and for one bootloader on every
  device, not to start anything.
- Sonoff's bootloader falls forward to `ota_1` when `ota_0` and the boot
  selection are both no longer valid, and so does ESPHome's: a power cut while
  anything is written from 0x10000 to `ota_0`'s end, the helper in `ota_1`,
  starts the helper again.
- On Tasmota's layout, with its boot selection and its Safeboot spoilt and the
  helper in `app0` at 0xE0000, both bootloaders start the helper.

### When ESPHome marks itself valid

Read in ESPHome 2026.10.0's source: an ESP32 build has rollback on by
default (`enable_ota_rollback` under `esp32: framework: advanced:`), as long
as it has OTA and `safe_mode`, which OTA brings in; it then sets
`CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE` and `USE_OTA_ROLLBACK`. With that,
it does not mark itself valid as it starts (`esp32/hal.cpp`), only once
`safe_mode` takes the boot as good - `boot_is_good_after`, a minute by
default, or a clean shutdown first (`boot_is_good_on_shutdown`) - or as an
OTA update begins (`ota_backend_esp_idf.cpp`); and `safe_mode` marks it only
where the slot it runs from is the one selected to start
(`confirm_app_image_`). ESP-IDF's `esp_ota_mark_app_valid_cancel_rollback`
then writes the selection's state as valid, whatever it was.

The boot selection the helper writes at I1 (`plans.otadata_selecting`) has
no state (`ESP_OTA_IMG_UNDEFINED`, as ESP-IDF's otatool writes it), which
ESPHome's bootloader takes as valid: ESPHome's first start is never rolled
back to the helper, even if it fails within that minute. Written as new
(`ESP_OTA_IMG_NEW`), a first start that failed would fall back to the
helper.

The tool keeps it without a state, for these reasons, worked out from the
source above rather than tried:

- Any restart within ESPHome's first minute rolls back, not only a failed
  start: the bootloader marks a selection that is still pending as aborted
  at the next start, whatever ended the last. A power cut then, or the
  person switching the device off and on as a run sometimes asks, would put
  the helper back, and I2 would have to tell that from a failure and write
  the selection again.
- It would protect one start only. The helper, started again, makes ESPHome
  its fallback as it starts (as it does Sonoff's firmware), and ESP-IDF writes
  that selection with no state, as the helper is built without rollback; the
  next start after that is ESPHome's, unprotected.
- ESPHome already has a way back of its own: after ten starts in a row each
  ended within a minute, it starts in safe mode, with its update service, so
  a device whose ESPHome will not stay up can still be sent another.
- The Tasmota route has no selection to mark: Tasmota's table, written last,
  starts official Safeboot from its factory slot, and Safeboot selects
  Tasmota itself once it has taken it.

### Official Safeboot keeps the radio awake by SetOption127

Read in Tasmota 16.0.0's source (commit `1c2173927cdf`), and its flag seen
loaded in the emulator, on both chips: official Safeboot reads its settings
record from NVS (`SettingsLoad`) and honours `SetOption127` (`flag5`,
`wifi_no_sleep`) as Tasmota does: `WiFiSetSleepMode` in `support_wifi.ino`
sets no sleep when it is on, at each join (`WifiBegin`). Nothing in a
Safeboot build removes that, and nothing there turns sleep back on (only
Bluetooth's drivers do, left out of a Safeboot). Without the flag, a record
with Tasmota's defaults (`Sleep 50`) keeps modem sleep on for the whole
upload; a Safeboot with no record at all runs with sleep 0, which also means
no modem sleep, as `SettingsDefault` is not called there. A Safeboot cannot
change either at run time: `Sleep`, `SetOption` and `Status` are left out
(`support_command.ino`, `FIRMWARE_MINIMAL`), and `WifiNoSleep`, which is
kept, takes effect only at the next join. So a Safeboot that is to take an
upload awake needs the flag in the record before it starts, as
`tasmota_settings.awake` sets it. In the emulator, records built on the
computer with and without the flag made Safeboot answer `WifiNoSleep` ON and
OFF; that the radio then stays out of modem sleep rests on the source, as the
emulator does not model power saving.

### SetOption56 and a hidden network

Read in Tasmota 16.0.0's source (commit `1c2173927cdf`; 15.6.0's is the same
here), for the ESP32 and the ESP8266 alike, as `support_wifi.ino` serves
both. With `SetOption56` on (`flag3.use_wifi_scan`) and no BSSID set,
`WifiCheckIp` never calls `WifiBegin` by the network's name: it only starts
a scan (`Wifi.scan_state = 1`), and `WifiBeginAfterScan` joins the strongest
access point whose SSID matches one Tasmota has, or nothing. The scan is
`WiFi.scanNetworks(true)`, and both Arduino cores' `show_hidden` defaults to
false, so a hidden network is never in it: Tasmota on one with the option on
rescans for ever, and cannot be reached to turn it off. Its `WifiScan`
command makes the same call from the same function (`scan_state` 6 to 8),
so a network `WifiScan` lists is one the start-up scan finds too.
`WifiScan 1` starts it, answering `Scanning`, or `Busy` while another scan
runs; `WifiScan` answers `Scanning` until it is done, a step a second, then
the networks, strongest first, keys `NET1`... with `SSId`, or
`No networks found`, for about a minute before the results are dropped. A
reply nearing Tasmota's response buffer is cut short, so on a crowded band
a weak network may be missing from the list. `network_visible` in
`tools/autoflash/routes/espressif/tasmota.py` reads it so; a network not
listed is taken as hidden, which leaves `SetOption56` off.

Seen in the Espressif emulator, on an S60 converted to Tasmota 16.0.0:
`WifiScan` answered `Scanning` twice, two seconds apart, then listed the
emulator's three open access points, its own network among them; restarted
with `SetOption56` on, Tasmota logged `Connecting to AP1 ... (Strongest)`
4.5 s into its start and joined, where without it it had logged no BSSId.
With the access points switched off as its scan started (`device router
off`), `WifiScan` answered `No networks found`, and the tool left the
setting off. The emulator cannot hide a network's name, so a hidden network
itself rests on the source.

On the ESP8266 the same commands serve: `Status`, `SetOption` and `WifiScan`
are in every build but Tasmota minimal (`support_command.ino`, under
`#ifndef FIRMWARE_MINIMAL`), lite included. Seen in the ESP8266 emulator
(official 16.0.0 on the S26R2 test flash, the tool's L2,
`tools/autoflash/routes/esp8266/sonoff.py`, run with every reading taken
as weak): `WifiScan` listed the home network, `SetOption56` went on, and
Tasmota, restarted, logged `Connecting to AP1 ... (Strongest)` 4.3 s into
its start and answered within 13 s of being asked to restart; the signal
was read again and `SetOption56` put back off. Tasmota minimal answered
`{"Command":"Unknown","Input":"STATUS 11"}`, so the signal was not read and
Tasmota was not restarted.

How soon Tasmota is back after `Restart 1`, seen in the Espressif emulator
on an S60 on Tasmota 16.0.0, timed by the tool's own waits: answering again
on a new boot 11 to 15 s after it was asked (a plain restart 11.4 s,
`Reset 4` 13 to 15 s, the template's restart 15 s). Not timed on a real
device. `GONE_WITHIN` in `tools/autoflash/restart.py` and
`MISSED_AS_RESTART_WITHIN` in `tools/autoflash/device.py` are set with it
in mind.

### Tasmota's layout written by the helper

From release 4.0.0, from Sonoff's firmware to Tasmota, the helper writes
Tasmota's layout at S1 (`plans.tasmota_beside_helper`), running from `ota_1`;
where Sonoff's firmware ran from `ota_1` it lands in `ota_0` and moves itself
first, with `POST /update` of its own app. Its writes, in order:

1. the Sonoff identity, at `0x3FF000`;
2. one sector of Safeboot, over `ota_0`'s start, so no app is left there;
3. the rest of Safeboot, from 0x10000, over Sonoff's settings, its boot
   selection and PHY data, and the rest of `ota_0`;
4. Tasmota's settings, an NVS built on the computer, at 0x9000;
5. Tasmota's boot selection, at 0xE000, cleared;
6. every step hashed again, then Tasmota's table, whole, its first entry last.

Until the table, Sonoff's table stands: with the boot selection spoilt and no
app in `ota_0`, Sonoff's bootloader and ESPHome's start the helper in
`ota_1` (seen in the study's images, at 10, 50 and 100% of the write over
0x10000), and every write is done again as it was. Writing the other slot's
first sector before the selection is what makes that so: written the other
way round, a cut between the two leaves the selection spoilt and Sonoff's
firmware whole in `ota_0`, which the bootloader then starts on settings half
written over (`tests/autoflash/test_plans.py` models each cut). The table's
own sector is the moment that cannot be made safe, as on every route that
writes one.

Seen in the emulator on an S60 copy, the helper moved itself first: a boot
selection the helper wrote again before a later block (its earlier rule, to
make itself the next start before every write) landed in Safeboot's bytes at
0x1D000, already checked, and the device then started nothing. ESP-IDF's
`esp_ota_get_boot_partition` takes a spoilt selection for the first app slot,
not for none, so the helper now writes a selection only where the slot it
names, or that first one, holds an app that verifies (`pin_self`), and the
computer hashes every step again before the table.

### Converting a table at 0xC000

The BASICR4's bootloader and app read its partition table at 0xC000
([how this was found](#sonoffs-ais-sdk)). Where a program looks is built into
it (`CONFIG_PARTITION_TABLE_OFFSET`), not passed on by the bootloader, and
everything the tool installs is built for 0x8000: official Tasmota and its
Safeboot, ESPHome and its bootloader, and the bridge. Tasmota put
in a slot under Sonoff's bootloader would find no table and restart for ever.
Custom builds for 0xC000 would work too, but not as the official images, and
Tasmota's Partition Wizard would write a table nothing reads.

So the table is copied: the whole sector at 0xC000 written to 0x8000, which
Sonoff's bootloader and app never read, and read back. On either route it is
the first write of D5's plan, before ESPHome's bootloader, which reads 0x8000
(`plans.bootloader`'s `table_copy`), and the bridge's `/update` makes it
first too. Either way the helper writes the
table's first entry last ([the bridge](../firmware/helper/README.md)), and a
write names the table at 0xC000 until one is at 0x8000 too, the same bytes.
From then on the device has the
same table in both places, and the conversion is the usual one, by the
`sonoff-basicr4` layout in [`layouts.py`](../tools/espressif/layouts.py),
whose `sonoff_table_at` says where Sonoff's firmware reads it. What the flash
holds at each step, and what a power cut there leaves:

| Step | 0x8000 | 0xC000 | Starts after a power cut |
|---|---|---|---|
| Stock, installer, backup (C2, C3) | blank | the table | Sonoff's firmware: the bridge chooses it as it starts |
| The copy (D5, before the bootloader) | blank, then the table; its first entry is written last | the table | the installer or Sonoff's firmware; an installer started again takes 0xC000's, finding no table at 0x8000 until the copy is whole |
| ESPHome's bootloader (D5) and on | the table | the table, read by nothing | as on any device |
| Tasmota's layout (S1) | Tasmota's table, written last | Tasmota's settings, written by S1 | as on any device |

On the way to ESPHome, 0xC000 stays as it was. On the way to Tasmota, S1
writes Tasmota's settings over the range the stale copy was in, and
Safeboot over the Matter partitions and Sonoff's settings behind it. Going back to Sonoff's firmware writes the table back at 0xC000 from the
device's backup, with everything in front of its boot selection
(`plans.back_to_sonoff`); the copy at 0x8000 stays, read by ESPHome's
bootloader, which starts Sonoff's firmware as it does on any device. The
copy fits: on a real one the bootloader ends at 0x4D70 and 0x8000-0xBFFF is
blank ([its whole layout](#flash-and-layouts)).

Leaving Tasmota, it takes its own layout as every device does
([above](#moving-a-device-from-esphome-or-tasmota)): the next firmware in
`ota_1`, its settings, the Matter partitions in front of them and the table
at 0xC000 written back from the backup on the way back to Sonoff's firmware,
and cleared, but for the identity, on the way to ESPHome, which reads its
table at 0x8000.
Its `fctry`, behind its apps, is where Tasmota's filesystem goes: going back
to Sonoff's firmware writes it back from the backup (`Layout.after_slots`),
with the settings and before the boot selection, as it does the Matter
partitions in front of them.

Its firmware keeps its eWeLink identity in records of its own
([below](#sonoffs-ais-sdk)), not the `frame_params` the tool keeps in the
identity sector or rebuilds from the account (`kinds.Kind.ais_sdk`): it goes
back to Sonoff's firmware from its backup alone.

## A device's identity and stores

A device's eWeLink identity is a few entries of Sonoff's NVS, 300 to 550
bytes: `frame_params/content` and `data_backups/content` on every Espressif
device, `productId/productId` on the S60, and `channel_params/content` and
`PID/content` on the POWCT. The POW Elite's cached eWeLink server certificates
(`wss_ca1` to `wss_ca4`, about 5.9 KB) are not identity, nor are the Wi-Fi
(`nvs.net80211`, and `frame_params`' `ssid` and `passwd`), histories, logs and
radio calibration. Two that are not the device's identity name its owner:
`user_unusual`'s `finalUserApikey` is the key of their eWeLink account, and
`nvs.net80211`'s `sta.apinfo` holds the last five networks the device was on,
140 bytes each: the name's length (4 bytes), the name (32), the password from
36 (65), the access point's MAC at 101 and the PMK at 107 (32). One it left
long ago can be there and nowhere else. The S60's
stores, key by key, are in [cloud-stub.md](cloud-stub.md#its-identity-in-nvs).

On a real S60, `frame_params.deviceid` is the account record's `deviceid`;
`frame_params.apikey`, `encrypt_key` (where there is one) and
`data_backups.apikey` are its `devicekey`; and `model` and `uiid` are
`extra.model` and `extra.uiid`. The record lacks `sha256` (64 hex digits),
`init`, the dispatch server and port, and the Wi-Fi. So
`sonoff_identity.from_account` rebuilds `frame_params` and `data_backups` from
the record, with the account region's dispatch server (`eu-dispd.coolkit.cc`),
`encrypt_key` and `is_encrypt` on a classic ESP32 as their dumps have them,
and no `sha256`.

In the emulator the S60's firmware 1.2.0 registers and reports its state the
same with `sha256` as it was, without it, and as 64 zeros, and with
`frame_params` cut to `init`, `uiid`, `deviceid`, `apikey` and `model` and no
`productId`, `data_backups` or user settings: `sha256` is sent neither in
dispatch nor in `register`. Whether the real eWeLink accepts a device rebuilt
this way has not been tried.

Whether the rebuild is a real device's own, field by field, is measured on
people's devices by the identity check
([`identity_check.py`](../tools/espressif/identity_check.py)): a readout,
and a conversion's backup taken while signed in, compare the flash as read
with what `from_account` rebuilds from its account record, on the person's
computer, and send for each field (`ESF_FIELDS`) only `yes`, `no`, `missing`
or `unknown` ([what is sent](what-the-tool-sends.md#the-identity-check)).
Beside the fields `from_account` fills, it says whether the device has
`productId`, `channel_params` and `PID`, which the rebuild leaves out, and
whether the device matches in every field the rebuild writes
(`rebuild_whole_matches`); a field the device holds and the rebuild leaves
out is told on its own line but not counted there. The admin view tallies the
outcomes by model.
A readout of the emulated S60 (its public dump, against the stub's account
record) gave `yes` for every field `from_account` fills but `encrypt_key`
and `is_encrypt`, which the S60's `frame_params` holds too
([cloud-stub.md](cloud-stub.md#its-identity-in-nvs)) and the rebuild gives
only a classic ESP32. An S60 still goes online rebuilt without them (above),
so they are told as `no` but leave `rebuild_whole_matches` `yes`.

The ESPHome route keeps Sonoff's layout and NVS, identity included; the Tasmota
route shrinks the NVS to 20 KB, losing it. So the tool keeps the identity in a
sector of its own at `0x3FF000` ([its
format](technical-details.md#an-espressif-device-on-tasmota)), which in the
emulator fared so:

| What | S60 | POW Elite |
|---|---|---|
| Stock to Tasmota: the sector holds the identity, the table its entry, Tasmota boots, its filesystem (316 KB) takes a file | yes | yes |
| A Tasmota OTA update through its safeboot (`Upgrade 1`) | kept | |
| `Reset 1`, `Reset 2`, `Reset 5`, `Reset 6` | kept | |
| The filesystem formatted (first two blocks erased; Tasmota made it again) | kept | |
| The filesystem filled up | kept | |
| Tasmota's factory image written from `0x0` | kept; the table's entry gone, found by its magic | |
| Partition Wizard (v16.0.0, loaded by hand) | offers "Resize FS to max" by 4 KB; that drops the entry, and filling the filesystem then wrote over the sector | |
| The filesystem grown over the sector (Wizard as in #25241, deletion confirmed): 200 rewrites of a 200-byte file | kept | |
| The same, an 8 KB file rewritten | written over at the 10th rewrite (about 80 KB); after another restart, kept for 12 | |
| Back to Sonoff, no backup, from the kept identity: online with its own id and key | yes, after the factory image too | yes |
| Back to Sonoff, no backup, identity from the account record alone | yes | yes |
| Tasmota to ESPHome: the identity in ESPHome's settings, the sector kept | yes | |
| Stock to ESPHome: Sonoff's settings kept, the sector written too | yes | |
| From either ESPHome back to Sonoff, no backup: online with its own id and key | yes, from the sector | |
| TH Elite stock to Tasmota (sector kept; `0x3FF000` is in no partition of its layout) | yes | |

The Partition Wizard counts the `sonoff` area as free, looking for unallocated
flash past the last *filesystem* partition, not the last partition.
Its "Resize FS to max" first removes every non-app partition after the
filesystem (`remove_partition_after_last_fs`, in `resize_max_flash_size_k`),
whatever the flash size; its other resize, needing the filesystem last, is not
offered. A fix that asks first is proposed upstream,
[arendst/Tasmota#25241](https://github.com/arendst/Tasmota/pull/25241)
([what it changes](upstream-contributions.md#smaller-fixes-found-along-the-way)).

Once the filesystem covers the sector, the sector goes well before the
filesystem is full: LittleFS has no table of free blocks, and after each mount
starts allocating at a block picked from its metadata's checksums, moving
forward through every free block and wrapping round, so all 80 blocks are used
in turn whatever is stored. Small files live inside the directory's own blocks
and move nothing, which is why the 200 rewrites above left the sector alone;
one larger file, such as an extension, a script or a web page, can reach it.
Until then the tool still finds the sector by its header.

Once the `sonoff` entry is gone the filesystem is the last partition, and the
Wizard offers its other resize too ("Resize FS"), which shortens `app0` and
moves the filesystem's start down, never into the firmware there. The
boot selection, the safeboot, the start of `app0` and the settings stay where
Tasmota's own table has them (`layouts.TASMOTA_RELIED_ON`), so a move from
such a Tasmota goes ahead (`layouts.tasmota_layout`). Once a file's data has
filled the sector, its header and checksum say it holds no identity, and
nothing takes it for one: going back to Sonoff's firmware with no backup
rebuilds the identity from your eWeLink account's record, or with none there
hands the device back to Tasmota; a BASICR4, whose identity is only in its
backup (`identity.AIS_SDK`), stops as Sonoff's firmware is chosen, nothing
written, saying to finish on the computer that holds the backup or to choose
Tasmota or ESPHome, and a run of it found on the installer asks which.
`tools/espressif/emulator/partition_wizard.py` makes such a device, as the
Wizard's own code (`partition_wizard.be`) does both resizes; the unit tests
of each step hold this (`WizardResizedTests` in
`tests/autoflash/routes/espressif/test_helper.py`), and the attended scenario
`tasmota-repartitioned-to-sonoff` saw it in the emulator on the S60's test copy:
its Tasmota's table resized so, a file's data over the sector, and no backup, the
installer went in through Tasmota's safeboot, the identity was rebuilt from the
stub's account record (the run's log says `Identity: EWeLink account`), and
Sonoff's firmware came online with it.

The last 4 KB of `app0`, at `0x3AF000` just in front of the filesystem, was
tried and is not used. On Tasmota's layout it would be better: the filesystem
keeps its 320 KB, the Wizard's only offer there ("Resize FS") refuses every
size ("last `app` partition has no firmware"), and after a factory image only
an update of 0x2D0000 bytes reaches it, as Tasmota's page upload stops 4 KB
short of `app0`'s end. But on Sonoff's layout, which earlier releases took
every device through, `0x3AF000` was inside the Tasmota they ran from
`ota_1` part way through a run (an ESP32-C3's ended at `0x3C92C0`, a
classic ESP32's at `0x377230`). On the S60, writing the identity there
damaged the running image, and every way back wrote that image over it
again, so going back fell back on the eWeLink account.

The sector at the end of `ota_1` survives, as updates erase only as far as
their image: Arduino's `Update` by the size it began with, ESP-IDF's
`esp_ota_begin` the whole partition only for size 0 or unknown, and ESPHome
2026.10.0 up to the next 64 KB past the image. The settings did not, on
earlier releases' moves: the startup firmware they ran wiped NVS when it
found no Tasmota settings there. So R1 reads the identity from the
sector, else from Sonoff's settings, and the tool keeps the sector on the way
to ESPHome too.

Both of the Espressif route's ways keep it: S1 writes the sector on the way
to Tasmota, I1 on the way to ESPHome (and Sonoff's settings stay there too),
and going back reads the sector first whichever firmware the device left
(`identity_for_helper`), as the table above saw from either.

### Keeping the identity on an ESP8266

An ESP8266 Sonoff keeps its identity in its factory record (`deviceid`,
`factory_apikey`, `device_model`, `uiid` and its MACs, about 200 bytes of
JSON, [its stores](#the-chip-seal-esp8266)), or up to 3.0.1 as the same
fields but `uiid` in [the earlier record](#sonoffs-earlier-record-esp8266),
which the tool keeps alike; its settings record holds the
Wi-Fi, the dispatch address and the key of the account it is paired to
(`userApikey`). On a 1 MB flash no sector outlasts both the firmwares the
tool installs, read in Tasmota 16.0.0's source and ESPHome 2026.10.0's:

| Where | What writes or erases it |
|---|---|
| From the app's end to 0xFAFFF | every update: Arduino's updater and ESPHome's stage one there, from 0xFB000 down (Tasmota's `Upgrade`, ESPHome's OTA) or from the app's end up (Tasmota's upload page), then eboot copies it over the app |
| 0xF3000 | Tasmota's quick-power-cycle counter, erased 8 s after each start ([above](#room-for-an-update-of-tasmota-esp8266)) |
| 0xF4000 to 0xFB000 | Tasmota's settings: each save to the next of eight (`SettingsSave`, `settings.ino` line 729), all but 0xFB000 erased as they are made anew, by `Reset 1` say (line 781) |
| 0xFB000 | under Sonoff's firmware, the radio's calibration; under Tasmota and ESPHome, never the radio's: Tasmota's EEPROM sector, where its settings go as an update begins (`SettingsSave(1)`, `xdrv_01_9_webserver.ino` line 3605, `support_tasmota.ino` lines 1405 and 1742); ESPHome's preferences, the sector erased and written at every save (`preferences.cpp` lines 215-217) |
| 0xFC000 | the radio's calibration under Tasmota and ESPHome, which the SDK writes as it calibrates; under Sonoff's firmware, Espressif's init data ([below](#radio-calibration-on-an-esp8266)) |
| 0xFD000 to 0xFF000 | the SDK's parameters: a save erases one copy and writes about 1,180 bytes, then erases the flag sector and writes 32 (seen in the ESP8266 emulator's flash journal) |
| All of these | Tasmota's `Reset 2`, `5` and `6` erase from the app's end to the end of the flash, its seven quick power cycles from 0xF3000, and `Reset 3` from 0xFC000 (`SettingsErase`, line 881) |

So the tool keeps it in the settings of the firmware it installs, each of
which keeps them through its own updates and saves. It is the same record an
ESP32 keeps in its `sonoff` sector, made and read by the same code
(`tools/espressif/sonoff_identity.py`), not padded to a sector: `SonoffID`,
a version, the length and CRC-32 of what follows, then the entries as JSON.
An ESP32's are its NVS entries, their bytes in hex (version 1, as every
sector written before); an ESP8266's is one, the factory record, kept as
JSON itself (version 2), which in hex would not fit ESPHome's room. A
made-up S20's record in the tests is 227 bytes
(`tests/espressif/test_esp8266_identity.py` measures each count given here).
It is found by what it says it is, wherever it is. Besides what it holds,
the chips differ in where it is kept
(`tools/espressif/esp8266_identity.py`), in what going back writes from it -
Sonoff's encrypted stores, the firmware eWeLink offers and a chip seal
(below), where an ESP32's goes back into an NVS partition with Sonoff's
official firmware - and in what is counted on when going back is chosen
(below):

- **On Tasmota, as its Rule3's text**, the rule left off: `SonoffID:`, then
  the record in URL-safe base64 without padding, so no space, `+` or `=`
  that a command could take for something else - 312 characters for the
  tests' made-up S20, of the 511 a rule holds. W1 writes it into the
  settings record Tasmota starts on. Tasmota keeps a rule under 512 bytes as
  plain text (`SetRule`, `xdrv_10_rules.ino` line 342) and its whole
  settings record through every save, rotation and update, lite's included;
  `Rule3` shows it. `Reset 1`, `2`, `5` or `6`, or a Rule3 of your own,
  replaces it. With no web password set, anyone on your network can read it
  with `Rule3` - your device's id and its factory key, which is also its LAN
  key (`lanPwd`, what eWeLink's app uses to control it on your network once
  it is back on Sonoff's firmware) - as they could already flash the device.
  Set a Tasmota web password, and don't post a Tasmota configuration backup,
  as it holds Rule3 too.
- **On ESPHome, as its bytes at the end of the 512 bytes of its
  preferences.** I1 writes the sector with the record ending at byte 512 (0xFB200,
  `ESPHOME_BYTES`), the rest erased - so any preferences an ESPHome on the
  device saved before, a relay's state say, start again from their
  defaults. ESPHome reads all 128 words as it starts and writes all of
  them back at each save (`preferences.cpp` lines 161 and 217), each
  preference taking the next words in the order it is made; this
  project's ESPHome for the S20 takes 232 bytes, 58 words (two Wi-Fi records
  of 26, and a value word and a checksum word each for its relay's state, its
  power-on choice and its [inching](#inching-and-interlock-on-esphome-on-an-esp8266)),
  as seen in the emulator; one with more relays, four words more for each after
  the first, and one more for their inching and interlock, kept in eight bytes, as
  seen of the Dual R2's, the TX 3-gang's and the 4CH R3's. A value takes its bytes rounded up to words and one word more
  for its checksum (`preference_words`), so an energy total, a double, takes
  three. Seen on 24 December 2026 in the emulator, on a build of the shared
  files a device with one relay and a meter includes, its totals set by a
  line of its own: each total's three words and their date's two were where
  ESPHome's source puts them, their checksums right, and the next preference
  made was at word 72; built with the yearly total not saved
  ([how](../devices/shared-esphome/README.md)), at word 69, with a 228-byte
  record behind it whole after ESPHome had written the sector. The record
  ends at 0x200, and the tool refuses one that would reach into what that
  device's kind's ESPHome takes (`esphome_own`, from the kind's
  `esphome_saved_words` in `tools/autoflash/kinds.py`; what is left is
  `esphome_room`). `tests/repo/test_esp8266_identity_room.py` holds each
  kind's count to what its config saves, and a build stops where ESPHome's
  source no longer counts so (`ESPHOME_INTERNALS` in
  `tools/repo/update_firmware.py`). ESPHome's factory reset, a build without
  `restore_from_flash` (64 words), or one saving more than its kind's count
  replaces it.
- **A meter's totals would wear that sector.** ESPHome on an ESP8266 has the
  one sector, erased and written whole at each save that changes a value
  (`sync` in `preferences.cpp`), not spread over several as an ESP32's
  store is. The totals change for as long as a load draws power, so at
  `base.yaml`'s `flash_write_interval` of a minute that is up to 1,440
  erases a day, where flash chips of this sort are commonly rated for about
  100,000 of a sector: some ten weeks of a load always on. Read from the
  source and worked out. The identity is in the same sector. So the POW's and the
  POW R2's configs write them once an hour, 24 erases a day, which is over eleven years.
- **A relay that switches wears it too**, on every ESP8266 device: `relay.yaml`
  has its state written as it switches, or a power cut would bring back an older
  one. Each switch, on or off, is one erase, and takes along whatever totals have
  changed. On and off ten times a day comes to 100,000 in some thirteen years, or
  six with the POW R2's totals beside it; every five minutes, in under a year;
  every minute, in ten weeks. An overload threshold or a power-on state
  is written as it is set. Told what it is already, a relay writes nothing.
  Worked out in the same way.

A5, on the way back with no backup, reads Rule3 through Tasmota: only the
rule Tasmota runs on, as an ESP8266's Tasmota has no Berry to read its flash
with, as an ESP32's sector is read. R1 reads every settings sector, 0xF4000
to 0xFC000, through the installer - the installer, sent as either firmware's
update, is staged below them - the copy Tasmota last saved among them, so it
finds what A5 found unless an older copy holds another record made on the
device's chip, or the rule was changed between the two. Two whole records
that differ stop the way back, nothing written: neither can be taken for the
device's. One whose factory record's MAC names another chip than the
device's is another device's - a Tasmota configuration restored from another
S20 carries its Rule3 - and is passed over at the choice, A5 and R1
(`identity.its_own`, `identity.chips`), R1 taking the device's own from an
older copy where there is one; an ESP32's record names no MAC, so has
nothing to be held to. R1, cut off and run again, also reads Sonoff's
factory store through the installer, which it wrote the first time, before
the account's record. Where the device keeps none, the account's record
rebuilds it (`esp8266_identity.from_account`): `deviceid`, `devicekey` as
`factory_apikey`, `extra`'s `model` and `uiid`, and the MACs from the chip,
the soft AP's with the locally administered bit set. A5 keeps the SHA-256 of
the Sonoff firmware it checked, and R1 writes no other. eWeLink not reached
to look the device up stops the run to be tried again, never taken for a
device not in the account.

Unlike the Espressif route, going back from ESPHome counts on no identity
it cannot read before the installer goes in: the tool takes the S20's
firmware only from eWeLink, which offers it only by the device's id (not
yet from the copy FlashDumps publishes, [below](#the-update-path): bw issue
`fw-liberator-arj`), so with no record in the account the run stops at A5,
nothing written.

**What going back with no backup writes** (`sonoff.rebuilt_from`): what a
backup holds of what Sonoff's firmware needs, the rest erased, which R1 then
writes as it writes a backup. Each piece but the identity and the app is
public or the device's own, the same bytes as the S26R2's public dump holds
where it has them:

- Espressif's `boot_v1.7.bin` (ESP8266 Non-OS SDK v3.0.5), the same as the
  S26R2's but for header bytes 2 and 3, set to the device's own flash mode
  and speed (eboot's, as its updater wrote it) and size map 2;
- Sonoff's app as eWeLink offers it the device, its user1 file, checked to
  be an `ea` image that names the device's model and carries the key its
  stores are kept under, known by its SHA-256 (`esp8266_stores.key_in`): the
  S26R2's 3.8.2 and the S20's carry the same;
- both copies of each store, written under that key: the factory record,
  and settings holding the run's Wi-Fi, the dispatch address
  (`eu-disp.coolkit.cc` for the account's region, as 3.8.2 asks it), the
  account record's key as `userApikey` and the device's own as `lanPwd`;
- the chip seal made for the chip id and flash id the installer says, once
  that chip id is the one the device's MAC makes, as a backup is held to
  it, its filler erased (`esp8266_seal.sealed`);
- Espressif's `esp_init_data_default_v08.bin` at 0xFC000;
- a boot parameter naming user1 in normal mode, the SDK's parameters
  otherwise erased.

Seen in the ESP8266 emulator (2 December 2026), on the S26R2 test flash made
for its instance: such a flash - nothing of the donor but the app - booted
3.8.2, which joined the home Wi-Fi, registered at the stub with the device's
id and key, and sent `update`, `date` and `query`. Each piece was taken out
in turn first, on the donor's flash: the seal's filler, 0x7A000 to 0x7FFFF
(Sonoff's own small records and its copy of its CA, which it writes again),
0xFB000 (the old SDK's calibration) and the SDK's parameters (but the boot
parameter) each erased, and boot.bin Espressif's, it got as far; the SDK's
own parameters erased with the rest it did too.

Then end to end, on the S20's own 3.8.2 (`flash --app`, the S26R2's flash
around it), Tasmota and ESPHome side by side, each converted, updated and
saved again, then taken back by a run with no backup and no record of the
conversion on its computer (the folder it keeps its devices' records in
gone):

- **Tasmota.** W1 kept the identity in Rule3; F4's `Reset 4` cleared it,
  and F4 put it back, read first. Then 15 settings saves (`SaveData 1`
  after each change, `SaveCount` 19 to 36), and two updates through its
  upload page - the full build to `tasmota-minimal.bin.gz`, then minimal to
  `tasmota.bin.gz` (the full build's own leaves too little room for itself,
  [above](#room-for-an-update-of-tasmota-esp8266)) - and all eight copies of
  its settings, 0xF4000 to 0xFB000, held it whole in Rule3.
- **ESPHome.** I1 wrote the record at the end of its preferences; its
  relay switched three times (each kept at its next save) and an update of
  its own, the sector erased and written 16 times in all, and the record
  was whole, from 0x133 to 0x200, ESPHome's own preferences ending at 0xE0
  (56 words).
- **Back, no backup.** A5 read Rule3 through Tasmota and checked the file
  the stub offered the device (the S20's 3.8.2, its CA the stub's, as the
  emulated device's must be); L2 and X3 sent the installer; R1 found the
  record in the settings, put the flash together and wrote it, boot.bin
  last; each came up on Sonoff's firmware, registered at the stub with its
  own id and key, and R2 found it back.

Those runs kept the factory record in a text format of its own. Again with
the record shared with the ESP32 (2 December 2026), each way once:

- **Tasmota.** Rule3 held `SonoffID:` and 304 characters of base64 (313 of
  its 511, 198 free: the emulated device's id and MACs, not the tests'),
  which decoded to the device's identity; after three settings saves four
  copies of the settings held it whole, at 0xF4C00, 0xF9C00, 0xFAC00 and
  0xFBC00. Back with no backup, A5 read it through Tasmota and R1 from the
  settings, and the device came online at the stub.
- **ESPHome.** The record's 228 bytes ended its preferences, 0x11C to 0x200,
  60 of the 288 bytes past ESPHome's own spare. Back with no backup, A5
  checked the firmware against the account's record, as it cannot read
  through ESPHome, R1 found the record in the settings and wrote the flash
  from it, and the device came online at the stub.

Once more (3 December 2026), with another device's record refused, each
way back with no backup and no record of the conversion on the computer:

- **Tasmota** and **ESPHome** went back as before - A5 from Rule3, or the
  account's record through ESPHome, R1 from the settings - Sonoff's factory
  store then holding the device's own id, and each came online.
- **Another S20's identity in Rule3**, as a configuration restored from it
  would put there: the device on Tasmota, its record in four copies of the
  settings, `Rule3` was given another S20's record (another id, key and
  MAC), and Tasmota saved it into a fifth copy, the one it then ran on. The
  choice and A5 said the identity the device keeps is another device's and
  took the account's record; R1 left the other's out and took the
  device's own from the older copies. Sonoff's factory store went back
  holding the device's own id, the other's in none of its stores, and the
  device came online at the stub with its own id, the other's never heard.

### Radio calibration on an ESP8266

Sonoff's firmware keeps the radio's calibration in the sector at 0xFB000,
where Tasmota and ESPHome keep their settings. Your device's own radio
data is not at risk from that, because neither of them keeps it there.

**Where each firmware keeps it** (1 MB flash, size map 2):

| Firmware | Calibration (628 bytes) | Init data (128 bytes) | Source |
|---|---|---|---|
| Sonoff 3.8.2, NONOS SDK 2.2.0 | 0xFB000, "`rf cal sector: 251`" in its serial log | 0xFC000 | the log, and the S26R2's public dump: data up to byte 627 at 0xFB000, up to byte 127 at 0xFC000, the rest of each sector erased |
| Tasmota 16.0.0 (Arduino core 2.7.8, SDK 2.2.x) | 0xFC000: `user_rf_cal_sector_set` returns `chip_size / 4096 - 4` | compiled in, handed to the SDK in place of a flash read (`spoof_init_data`) | [`tasmota/Arduino` 2.7.8, `core_esp8266_phy.cpp`](https://github.com/tasmota/Arduino/blob/2.7.8/cores/esp8266/core_esp8266_phy.cpp) lines 335-338 and 306-313; the core is `platform-espressif8266` 2026.09.00's (`platform.json`) |
| ESPHome 2026.10.0 (Arduino core 3.1.2, SDK 3.0.5) | 0xFC000: `rf_cal = flash_size - 0x4000` in the partition table `user_pre_init` registers | as above, a flash read of 0xFB000 that is spoofed, never made | [`esp8266/Arduino` 3.1.2, `core_esp8266_main.cpp`](https://github.com/esp8266/Arduino/blob/3.1.2/cores/esp8266/core_esp8266_main.cpp) lines 449-476 and 518-520; `core_esp8266_phy.cpp` lines 346-350; core 3.1.2 is ESPHome's `RECOMMENDED_ARDUINO_FRAMEWORK_VERSION` (`esphome/components/esp8266/__init__.py` line 255) |
| The installer (ESP8266 RTOS SDK `89a3f254b6`) | none: `CONFIG_ESP_PHY_CALIBRATION_AND_DATA_STORAGE=n` and `CONFIG_ESP_PHY_INIT_DATA_IN_PARTITION=n` (`firmware/helper/esp8266/sdkconfig.defaults`), so it calibrates in full at each start (`components/esp8266/source/phy_init.c`, the `#else` branch of `esp_phy_init`) and keeps nothing | compiled in | the same files |

Both Arduino cores say so in their comments: "RF_CAL = size - 0x4000"
and the init data is "a one time read of 128 bytes of data that is
provided by a spoofed flash read" (`core_esp8266_main.cpp` lines 449-455);
they place a read-only overlay for it at the EEPROM address (0xFB000)
that the SDK never reads from flash. So 0xFB000 is the radio's under
Sonoff's firmware only, and 0xFC000 the radio's under Tasmota and ESPHome.

**What is in it, and when it is written.** The SDK is a closed library
(`libmain.a`), so this is read from the cores and the dump, not from its
code. The sector holds the block the radio's calibration makes, 628 bytes
(the dump's, and the 3.1.2 core's comment "RC_CAL", `core_esp8266_phy.cpp`
line 315). The cores' init data sets byte 114 (`rf_cal_use_flash`) to 1:
take the calibration from flash and redo only the transmit-power part
(lines 283-288). Unproven: which starts write the sector, and what the SDK
does with a block it does not accept, such as another firmware's. Both cores
run on chips whose sector is blank or holds another firmware's data, as
every chip first flashed with them, and those come up, which suggests a
block the SDK does not accept is calibrated again; it was not seen on a real
device.

**What lives at 0xFB000 after each conversion.**

| After | At 0xFB000 | Who writes it |
|---|---|---|
| Sonoff's firmware | 628 bytes of calibration | the SDK |
| Tasmota | its EEPROM sector: a settings copy, as an update begins (`SettingsSave(1)`) and when no flash rotation is active; the first of its eight slots | the tool writes the settings (W1), Tasmota rewrites them |
| ESPHome | its 512 bytes of preferences, with the identity record at their end, ending at 0xFB200 | the tool writes it (I1), ESPHome erases and writes the sector at each save |

An update staged through either firmware ends at 0xFB000 and is written
from there down, so it never reaches that sector. The installer's own
sectors, 0xF5000 and the one past it (`RECORD_AT`), are below it too.

**Verdict.** No route can corrupt the radio's calibration, the identity
record or a firmware's settings by this overlap, as far as the sources
show:

- **Sonoff to Tasmota, or to ESPHome.** The tool writes 0xFB000, which
  held Sonoff's calibration, so Sonoff's copy is gone. The new firmware
  keeps its own at 0xFC000, where Espressif's init data stood, which that
  firmware does not read from flash. The SDK makes its calibration afresh,
  as on a flash never used. Nothing is lost that the running firmware reads.
- **Tasmota to ESPHome, and back.** Both keep it at 0xFC000. Tasmota's
  `Reset 3` erases from 0xFC000 (`SettingsErase`), which takes the
  calibration too: the radio is calibrated at the next start. Their SDKs differ (2.2.x and
  3.0.5); whether one takes the other's block or makes its own is not read from source.
  The block is 628 bytes in both the dump and the core's comment.
- **Back to Sonoff, with or without a backup.** R1 writes every sector from
  0x1000 up to the SDK's parameters (`restore_ranges`). With a backup,
  0xFB000 and 0xFC000 return as they were (calibration and init data of
  that chip). With none, 0xFB000 is erased and the init data written at
  0xFC000 (`flash_of`): Sonoff's SDK finds no calibration to read.
  Seen in the ESP8266 emulator (2 December 2026, above): it starts.

**What the emulator does not show.** Its radio is not real: the PHY
table is trapped
(`tools/bekensim/patches/0002-esp8266-phy-table-and-analog-i2c.patch`) and
the emulated analog blocks answer as the ROM's calibration would not have
run, so no calibration is made or checked there. It shows that the sectors are
written and read, not that a real radio calibrates, or how it behaves
with a sector the SDK does not accept.

**What is unproven, and a way to prove it.** On a real S20 (ask before
any), read 0xFB000 and 0xFC000 before and after each of the routes, and
read the serial log of the first start after each for a calibration
message. A change to the tool is not recommended: no overlap was found.

## Sonoff's ais SDK

The BASICR4's firmware (1.1.0, ESP-IDF 4.4.2) and the MINIR4's are on a newer
Sonoff SDK than the S60's, with `ais_*` components (`ais_factory`, `ais_ota`,
`ais_colink`) where the S60's are `esf_*`. As read from the BASICR4's update
file (its RISC-V code disassembled), it differs in what an emulated device
needs:

- **The partition table is at 0xC000**
  ([how a conversion copes](#converting-a-table-at-0xc000)): its
  `load_partitions` maps sector 0 and adds 0xC000 where the S60's adds 0x8000.
  On the S60's flash it found no table, `nvs_flash_init` returned
  `ESP_ERR_NOT_FOUND` and `espInit` aborted. The MINIR4's real table is at
  0x8000 (its `nvs` starts at 0x9000);
  [`flashmap.py`](../tools/espressif/flashmap.py) finds a table at either.
- **Its identity and Wi-Fi are records of its own**, not `frame_params`
  ([`ais_records.py`](../tools/espressif/ais_records.py) reads both). Each is a
  blob `info`: the magic `0x55AA` and a version, then NUL-padded text at fixed
  places. A readout's [`scrub.py`](../tools/espressif/scrub.py) takes the
  Wi-Fi and identity out, by their places, and blanks a record of an unknown
  version whole after its header.

  The **factory record** (namespace `factory`, 178 bytes, version 1 on both)
  holds the eWeLink identity the device registers with. It is written at the
  factory by `AT+LICENSE_WRITE`, from a license whose fields hash to its
  `sha256_check`; without one the firmware stays in `factory mode`.
  `aisFactoryLoadInfo` checks only the magic and version.

  Whether the record can be rebuilt from the device's eWeLink account record
  is not known yet: whether its `deviceid` is the account's, its
  `factory_apikey` the account's `devicekey`, its `device_model` and `uiid`
  the account's `extra.model` and `extra.uiid`, whether `sha256_check` is
  worked out again from the fields as read, its MACs the chip's own (the
  soft AP's one more), and whether a record rebuilt from those is the
  device's byte for byte. The identity check (`AIS_FIELDS` in
  [`identity_check.py`](../tools/espressif/identity_check.py)) answers each
  from people's readouts and backups, as outcomes alone. Until they show it
  can, the tool takes these devices back to Sonoff's firmware only from their
  backup.

  | Offset | Field | Size |
  |---|---|---|
  | 0 | magic `0x55AA`, version `1` | 2 + 2 |
  | 4 | chip MAC, `%02X` six times | 16 |
  | 20 | `device_model` (must be the firmware's own, `SN-ESP32C3-BASICR4-01`) | 32 |
  | 52 | `deviceid` | 16 |
  | 68 | `factory_apikey` | 40 |
  | 108, 126 | `sta_mac`, `sap_mac` | 18 each |
  | 144 | `uiid` (138 on both, by SonoffLAN's list) | u16 |
  | 146 | SHA-256 of `factory_apikey`, `sta_mac`, `sap_mac`, `device_model`, the uiid in decimal, `deviceid` and the chip MAC, run together | 32 |

  The **pair record** (namespace `pair`) holds the Wi-Fi the device was paired
  with, which makes it paired, and where it finds eWeLink. Two versions are
  known:

  | Field | Version 1: 142 bytes (the BASICR4's 1.1.0) | Version 1: 110 bytes (the MINIR4's 1.0.1) | Version 2: 176 bytes (the MINIR4's 1.2.0) |
  |---|---|---|---|
  | magic, version | 0, 2 + 2 | 0, 2 + 2 | 0, 2 + 2 |
  | dispatch port | 4, u16 | 4, u16 | 4, u16 |
  | dispatch host | 6, 32 | 6, 32 | 6, 65 |
  | SSID | 38, 33 | 38, 33 | 71, 33 |
  | password | 71, 65 | 71, 33 | 104, 65 |
  | not read | 136, 6 | 104, 6 | 169, 7 |

  Version 1's places were read from the BASICR4's code (`aisPairLoadInfo`, and
  the cloud connection and Wi-Fi join that read the record). Version 2's come
  from an emulated MINIR4 given a version 1 record holding a made-up password,
  which it wrote again as version 2 (`pair info data ver too old` ...
  `pair save info data ok` on its serial port): the host got 65 bytes, the
  SSID was seen at 71, and the password at 104, NUL-padded, also logged as
  `pair info: ssid[...] pwd[...]`. The password's 65 bytes are as in version 1;
  only one over 64 characters could show whether the field runs on into the
  7 bytes after it, which were 0.

  The record's two MACs, `sta_mac` and `sap_mac`, are not always the chip's
  own: they can be no kin of the one in its eFuses, so a readout makes each up
  by its place.

  **The account's key, and the LAN's.** The key of the eWeLink account the
  device is paired to is in the 44-byte `info` of namespace `ewelink_device`
  (the BASICR4) or `device` (the MINIR4): magic and version, then its 36
  characters from byte 4. `lan`'s `conf`, 46 bytes, holds a flag at 4 and the
  device's own `factory_apikey` from 5. Both were told by their form and by
  comparing the keys: the account's is not the device's.

  The MINIR4's 1.0.1 keeps a version 1 of its own, 110 bytes, seen in a real
  one's readout. Its places were seen in the emulator, its firmware taken
  from that readout onto a test copy with a made-up identity. 1.0.1 joined
  the emulator's network named at 38 and came online through the host at 6
  and port at 4; with a 5-character password at 71 it never joined that
  open network, and with 71 empty it did. 1.2.0, which eWeLink offers such
  a device, takes the record too: given 110 bytes of version 1, each byte
  different, it wrote version 2 with the SSID from 38, the password from 71,
  and the 6 bytes after its password from 104 on, so the password has 33 bytes (a
  password of up to 32 characters) and 6 bytes follow it, as the size says.

  **The pair record is where the network is, and nowhere else.** Three real
  MINIR4s, read out on 1.0.1 and 1.2.0, had no `nvs.net80211` at all, where
  ESP-IDF keeps a station's network and where the installer looked for it,
  so bridge 4.4.7 raised its own network on them. The helper (5.0.0) reads
  the pair record, of each layout above, where `nvs.net80211` holds no
  network (`layout_ais_pair_wifi` in
  [`layout_espidf.c`](../firmware/helper/espidf/main/layout_espidf.c)): with
  that change, a real MINIR4's installer joined its home network by itself.
  The BASICR4's firmware is the same SDK, its record version 1, and is read
  the same way. The emulator's test copies of both keep the network in the
  pair record alone, without their donor's `nvs.net80211`
  ([`public_dump.py`](../tools/espressif/emulator/public_dump.py)), so that
  their conversions go through it, as the helper's serial log shows
  (`stock Wi-Fi read from the ais pair record`).
- **It boots in normal mode only when nobody answers** the `factory?` it sends
  three times on its serial port with `factory!`, as a production jig would.
- **Its settings' namespaces** share only `phy` and Bluetooth's
  `bt_config.conf` with the S60's: `factory`, `pair`, `pair_bkp`,
  `pair_run_param`, `ewelink_device` (`device` on the MINIR4), `lan`,
  `outlets`, `remote`, `scene` and `slisaon`. The donor's `frame_params` and
  the rest mean nothing to it.
- **Its dispatch** is `GET https://<host>:<port>/dispatch/device`, with no body,
  through `esp_http_client` with the pinned CA. Its handler copies only a reply
  under 128 bytes and not chunked, then needs `error` 0, and `IP`
  and `port` as strings (with no `port` it leaves the port out), and makes
  `wss://<IP>[:<port>]/api/ws`. A reply it cannot parse leaves that URL empty,
  and its connection loop silently dispatches again every 2 seconds, as it did
  for JSON with spaces: **its parser takes only compact JSON** (`"error":0`,
  not `"error": 0`).
- **It turns down an EC CA** where it pins eWeLink's RSA one (`unknown_ca`).
- **The MINIR4 puts `-v1` into its dispatch host** (`-v1%s`), and **connects by
  dispatch's `domain`**, checking the certificate against it, which ESP-IDF
  4.4's mbedTLS cannot do for an IP address
  ([how the stub answers](cloud-stub.md#where-other-devices-firmware-differs)).
  Both were found in its 1.2.0's serial log, showing each step of its cloud
  connection (`http request: ...`, `Get WsUri OK!`,
  `WEBSOCKET_EVENT_DISCONNECTED`); the BASICR4's 1.1.0 says nothing past
  `normal mode`.
- **Its identity cannot be rebuilt from the account yet.** Going back to
  Sonoff's firmware with no backup, an S60's identity is rebuilt from its
  eWeLink account's record (`sonoff_identity.from_account`); a BASICR4's
  factory record is not, so with no backup on the computer it stops and asks
  instead. What would show it can be: a real BASICR4's factory record compared,
  field by field, with its account's entry for it - `deviceid`, the
  `factory_apikey` against the account's `devicekey`, the model, the uiid and
  the two MACs - and its `sha256_check` worked out again from those fields
  alone. Matching, a record built from the account would be the one the
  firmware takes.
- **No secure boot or flash encryption** code is in its app or the S60's:
  neither has the `secure_boot` or `flash_encrypt` strings such a build holds.
  Its updater (`ais_ota`) accepts the wrapped bridge (`"error": 0`).
- **It turns down updates while overheating.** A `TEMPERATURE_CHECK` task reads
  ADC1 channel 3 (GPIO3) through `esp_adc_cal`, in millivolts: at start-up 3
  readings 300 ms apart, over 12 rounds, and later 10 readings a second apart.
  When all are under 580 mV it posts `TEMP_EVENT` 0, whose handler sets a flag
  (`0x3fca0649` in 1.1.0) and an LED pattern (13); while the flag is set,
  `upgrade` gets `"error": 407`. Low meaning hot points to an NTC divider
  to ground; no published pin map names GPIO3. Neither the Tasmota template
  nor the ESPHome config the tool installs reads it, so a converted BASICR4
  would lose this protection. The emulated ADC
  read 0 V, and with no eFuse calibration 0 mV, so the emulator gives the
  device room temperature (`adc_readings` in
  [`kinds.py`](../tools/autoflash/kinds.py)) and every emulated ESP32-C3 the
  calibration real ones carry
  ([how](../tools/espressif/emulator/README.md#the-fork-patchespatch)).
- **The MINIR4 and PSRAM.** Its firmware's name ends in `ESP32D0WDR2V3`,
  an ESP32 with 2 MB of PSRAM in its package, and its app is built for
  PSRAM (`firmware_findings` flags it). The three real ones read out say
  otherwise: each an ESP32 revision 3.1 whose eFuses give the package as
  D0WD, with no PSRAM in it; a PSRAM chip of its own on the board was not
  looked for. On those, the installer, the interim Tasmota of a conversion
  and ESPHome all ran as on any device. In the emulator, its 1.2.0 started
  with no PSRAM given once in 13 starts, each other one restarting itself
  just after `User App Startup`, so its kind keeps `psram_mb`. Tasmota there,
  given that PSRAM, wrote its flash with no `Cache disabled but cached memory
  region accessed` panic, which another build of the emulator showed on
  every flash write.
- **Flash size, and other Sonoff ESP32-C3 builds.** By their image headers the
  BASICR4's, S60's and MINIR4's apps are all for 4 MB of flash (the BASICR4's
  at 80 MHz, the S60's at 40 MHz), so the table did not move for a larger
  flash. The other published Sonoff ESP32-C3 update files, the MINI-2GS's,
  MINI-DIM's and MINIR4M's, are Matter OTA images (magic `0x1BEEF11E`, with
  Sonoff's 100-byte wrapper inside and the app 178 or 330 bytes in) built with
  ESP-IDF 5, whose `load_partitions` differs, so their table's place is not
  known. 0xC000 is ESP-IDF's place for a table when the bootloader needs more
  than 32 KB (secure boot, flash encryption) and the default in Espressif's
  Matter SDK. A real BASICR4's bootloader ends at 0x4D70, and its table has the
  Matter SDK's partitions, unused, so it was built from Sonoff's Matter-era
  project rather than for a larger bootloader.

On the classic ESP32, only the NSPanel's firmware reads its ADC: it alone links
`esp_adc_cal`, for its room thermistor (GPIO38, ADC1 channel 2), and only
reports the reading. The other classic firmwares' strings show neither
`esp_adc_cal` nor a temperature check, which cannot rule out a raw read, but
the POW Elite, POWCT, TH Elite and Dual R3 convert both ways in the emulator as
it is. These firmwares are built on ESP-IDF v4.1.1, by their
app descriptions or source paths. The emulator's classic ADC reads 0 and its
eFuses carry no calibration
([why](../tools/espressif/emulator/README.md#the-fork-patchespatch)). With
neither a measured reference voltage (block 0) nor two points (block 3),
`esp_adc_cal` uses the reference the firmware passes, so a raw 0 reads as the
attenuation's offset, 75 to 142 mV on ADC1, not 0 mV. The emulated NSPanel
then sends eWeLink `"temperature": -2`, with no other effect seen
([the NSPanel's research](../devices/sonoff-nspanel/research.md#its-room-temperature)).
A Beken device's ADC is in
[Beken research](beken-research.md#the-factory-record-at-0x3e0000-mac-and-radio-calibration).

## No restart command

Sonoff's firmware has no command that only restarts the device, over the
eWeLink cloud or the local network: a device on it that stops answering must
be switched off and on by hand. Every other firmware a conversion leaves
a device on part way can be restarted by the tool
([`restart.py`](../tools/autoflash/restart.py)).

This was read from the strings and app image segments of a copy of the S60's
stock 1.2.0, not disassembled:

- **The cloud.** The WebSocket's `action` values, listed together at file
  offset `0x39a84`, are the whole set: `register`, `update`, `upgrade`, `date`,
  `notify`, `addNotify`, `deleteNotify`, `testNotify`, `resetDispatch` and
  `redirect`. Only `upgrade` restarts the device, after writing new firmware;
  `resetDispatch` and `redirect` reconnect a connected one to the cloud.
- **The local network.** eWeLink's LAN control, `/zeroconf/` on port 8081,
  announced as `_ewelink._tcp`, takes the cloud's `params` (`switch`, `pulse`,
  `startup` and so on). Its routes go through a framework, not string
  compares, so strings cannot list them all; none is a restart.
- **Nowhere else.** No `reboot` or `restart` is a command key or value in the
  image: the only such strings are ESP-IDF's crash, watchdog and update logs.
  A factory reset (the button, or `AT+RESET=` on the serial port) wipes the
  pairing and settings.

The `params` key `reset` (`0x26514`) was not traced to its handler; listed
with the energy keys (`startups`, `totalKwh`, `getEventLog`), it is most likely
the energy counters' reset. Settling it, or listing every LAN route, takes
disassembly of the handlers, a few hours each, and neither can turn up a
restart command, as there is no such token. The S61's firmware is
[the same](beken-research.md#no-restart-command).

## The update path

A stock device takes its conversion as an update: an app inside Sonoff's
100-byte wrapper, which must name the device's own firmware
([below](#learning-the-firmware-name)).

The emulator cannot run Sonoff's official update file, as every Sonoff app it
runs has Bluetooth start-up skipped and the stub's CA swapped in, so the stub
offers the device's own app, changed the same way, as eWeLink's latest
([the update offer](cloud-stub.md#the-stub-server)); fetching, unwrapping and
checking it is the same code as against eWeLink.

### Learning the firmware name

In the emulator the POW Elite read 100 bytes of a file whose wrapper named
another firmware, reported `ota: fail` and stayed on Sonoff's firmware, so a
wrong name costs nothing, but names vary too much to guess. On eWeLink's
real server:

| Asked | Answer | Tried on |
|---|---|---|
| `ota/query` with the device's current version | no offer | S60 |
| `ota/query` with its own id and version `0.0.1` | its latest firmware | S60, S61 |
| its own id, with another model | its own firmware: the model is ignored | S60 |
| a made-up id, with any model | an unrelated file (3.5.0, and 3.8.1 by November 2026): never use one | |
| another made-up id | another release (3.8.2): ids like these are likely real devices' | |
| its own id, asked again | the same link | S60 |
| a list of entries in one query | one offer each, naming its `deviceid`; at most 30 (`"deviceInfoList" must contain less than or equal to 30 items`) | S60 |
| an empty id | error 400 | |
| no `deviceid` at all, by model alone | error 400, `deviceid` is required | |
| the older `/api/user/ota/query` | HTTP 503: no longer answered | |
| GET on the offered URL as given | empty 400 | S60 |
| GET with `?deviceid=<its id>&ts=1&sign=0` | the file; the signature is not checked, and a `Range` is answered | S60, S61 |
| the same with a made-up id | the file: the id is not checked either, only that there is one | an ESP8266's file |

So a file's link alone fetches it, with no account and no device: the link's
path carries a random 32-character token, the same for every file of one
release and for every device, which cannot be worked out from the file: two
Sonoff Basics were sent the same link
([Tasmota #476](https://github.com/arendst/Tasmota/issues/476)), and three
other people posted that link's token. Links last: one published in
2017, for an ESP8266 device's firmware 1.5.5, still gave both files in November
2026, each matching the SHA-256 eWeLink sent with it. A link itself comes only
from a signed-in query naming a real device's id; a link names no device, so
passing one on gives away no more than the file does.

Not every token is 32 characters: an NSPanel's link posted in 2024
([forum.ewelink.cc](https://forum.ewelink.cc/t/nspanel-v1-3-1-stuck-on-upgrading-in-app/9207))
carries 64 hex, and the same server gives its file the same way.
`offered_firmware.LINK_PATH` takes either. An NSPanel Pro, an Android panel,
updates from another tree (`global-otadl2bsy.coolkit.cc/<channel>/rom/<n>/`),
with no token; such a link is sent as a file, never as a link.

A link names its server by address (`http://<address>:8088/ota/rom/...`), and
a Cloudflare Worker cannot fetch it as given: Cloudflare refuses a request to
a bare address (`error code: 1003`). By name it can, port 8088 included. Every
region's server, `<region>-otadl.coolkit.cc` (`.cn` for China), gave both
files tried, each first offered on a different address, so any one name serves
any link's path.

An ESP8266 device's file has no such wrapper, but for
[the ZBBridge's](#the-zbbridges-file-and-updater): it starts with the chip's own
image header (`ea 04`), so nothing at its start names the firmware. The 2017
file holds its version (`1.5.5`) as a string, but not its model, which it
reads from the device and sends as `"model":"%s"`: one ESP8266 file can serve
several models.

So the only name learned for an ESP8266 device is one in the public files'
names, found by its product model, and it can be another device's. On 24
December 2026 that list gave `TX1C` the HiLink TX1C's `HWA-X31-GL`,
`RFBRIDGE433` `FWRF-BG85` and `S26R1` `FWSW-01`, and no other ESP8266 kind's
product a name. The tool goes by none of them: it tells an ESP8266 kind by the
product model and the model the firmware calls itself (`readout.listed_as`).
Every other kind the tool reads in full was given its own name or none.

An ESP8266 device's update comes as two files, `user1.bin` and `user2.bin`:
the same app linked for each half of a 1 MB flash (`0x1000` and `0x81000`),
in the SDK's `ea` image format, each ending with Espressif's CRC-32. The
device fetches only the one for the half it is not running from. In the
3.8.2 build for the S20 (`PSA-B01-GL`, which also names `ITA-GZ1-GL`), read
from its update file:

- `downloadUrl` must start `http://`; any host and port is taken, port 80
  when none is given. The file is fetched in ranges (`Range: bytes=`), each
  answer `206 Partial Content` with a `Content-Range` giving the total.
- A file larger than `0x73000` bytes (471,040) is refused, though each half
  is larger: the device keeps its settings just past each half's limit.
- `digest` is the SHA-256 of the half as read back from flash after the
  write, as 64 lower-case hex digits, compared exactly. Nothing else of the
  file is checked: no signature, model or version inside it.
- Its cloud connection checks the server's certificate against a CA of
  CoolKit's own, carried in the image and kept in a flash sector, so a
  stand-in cloud needs that CA swapped, as for an ESP32 device's firmware.

The S26R2's public dump, which ran 3.5.1 from user1, holds the boot
parameter `fc e7` (usr_bin 0, boot_status set, version 7, normal mode) in
both copies of the SDK's parameters, the second live: its flag sector
starts `01 ff ff ff`, then `aa 55 aa 55` and 24 bytes more. The emulator's
test flash built as after an update to user2 (`flash.py --user2`) writes
the S26R2's 3.8.2 user2 file at `0x81000`, the live copy with `fd e7`
(usr_bin 1) to the other copy, and the flag sector's first byte naming it,
its check of that copy with it, the rest as it was, user1's app left in place. boot_v1.7 then prints `jump
to run user2 @ 81000`, and the 3.8.2 there registers at the stub and holds
its WebSocket as user1's does (seen 9 December 2026).

One version is more than one build. Sonoff's 3.8.2 for the S20 (452,580
bytes a half) and the 3.8.2 FlashDumps publishes for the Basic R2 and the S26R2
(`FWSW-0185`, 452,612 bytes; its `Sonoff_S26.bin` donor is an S26R2, going by
its firmware model) are the same source built minutes apart on 1
September 2025, as their build stamps show: the S20's names `PSA-B01-GL` and
`ITA-GZ1-GL`, the S26R2's `PSF-B01-GL` (readouts sent in show product `S26R2`
with that firmware model), and their code differs too: the
S20's checks the device's [chip seal](#the-chip-seal-esp8266) as it starts,
the S26R2's does not. Readouts sent in show the original S26, the S26R1 and
the SV on the S20's `PSA-B01-GL`, with product model `S26`, `S26R1` and `SV`
where real S20s' carry `S20`: only the product model tells them apart. The app
checks the model stored in the device against the names it holds
(`ERROR FORMAT:fields device_model no match`), so the build to give a device
is its own model's: the ESP8266 emulator's S26R2 runs the S26R2's, its
S20, S26 and SV the S20's (`flash.py --device`), its factory record naming
`PSA-B01-GL`, and its Dual R2 the Dual R2's ([below](#the-dual-r2s-build)).

The S20's build is public. FlashDumps publishes it, at the commit
`public_dump.COMMIT` pins, as `SONOFF_S26R1-SV_(FWSW-01)_ESP8266_v3.8.2_user1.bin`
and `..._user2.bin`: compared on 8 December 2026, each is byte for byte the
file eWeLink offered an S20 (the same SHA-256, which `PSA_USER1` and
`PSA_USER2` in
[`flash.py`](../tools/espressif/emulator/esp8266/flash.py) pin), and both name
`PSA-B01-GL`, `ITA-GZ1-GL` and the build `FWSW-01`. eWeLink's offer to an
original S26 or an SV has not been compared: the readouts sent in for them
were already on 3.8.2 and held no offered file, so that they get the same
file rests on their firmware model and version. No whole dump of an S20,
an original S26, an S26R1 or an SV is public: FlashDumps' `Sonoff_S26.bin`,
the emulator's donor, is an S26R2's (above).

The S26R2's build is public too, both halves:
`SONOFF_Basic-R2-S26_(FWSW-0185)_ESP8266_v3.8.2_user1.bin` and
`..._user2.bin` (`PSF_USER1` and `PSF_USER2` in `flash.py`), each naming
`PSF-B01-GL` alone. A readout sent in for a TX1C, product model `TX1C` on
`PSF-B01-GL` 3.8.2, held the two files eWeLink offered it: compared on 8
December 2026, each is byte for byte the published file, so eWeLink offers
the TX1C the Basic R2's and S26's build. Every device whose firmware calls
itself `PSF-B01-GL` that reported an offer to the tool, whatever version it
was on, was offered that same 3.8.2 (offers compared by their hashes, 9
December 2026), so the devices on `PSF-B01-GL` share one release: the two
public files. A first stage sent in for a G1, a switch Itead says reaches
eWeLink over GPRS with no Wi-Fi needed, shows it on `PSF-B01-GL` 2.6.0
offered those same two files: eWeLink offers by model name, not by board
([its page](../devices/sonoff-g1/README.md#the-device)). Earlier versions of the build carry
the same names: FlashDumps' `eWeLink_Sonoff_Basic_R2_ESP8285_1mb.bin`
is a Basic R2's whole flash on 3.7.6 of `FWSW-0185`
([the Basic R2's research](../devices/sonoff-basicr2/research.md#its-flash)), and its
`eWeLink_Sonoff-Touch-EUC1_(FWSW-0185)_ESP8266_v3.5.0_user1.bin`, a Touch's
3.5.0, names `PSF-B01-GL` too. FlashDumps' `Sonoff_S26.bin` itself is on
3.5.1, waiting to be paired
([the S26R2's research](../devices/sonoff-s26r2/research.md#its-flash)).

### The first Basic's firmware

First stages of the first Sonoff Basic (product model `BASIC`) show its
firmware calling itself `ITA-GZ1-GL`, the second name in the S20's build
(`FWSW-01`), on 1.6.0, 3.4.0, 3.5.0 and 3.8.1. eWeLink offers it 3.8.1, not the
S20's 3.8.2. FlashDumps publishes it, at the commit `public_dump.COMMIT` pins,
as `eWeLink_ITA-GZ1-GL_(FWSW-01)_ESP8266_v3.8.1_user1.bin` and `..._user2.bin`
(`ITA_USER1` and `ITA_USER2` in
[`flash.py`](../tools/espressif/emulator/esp8266/flash.py)): byte for byte the
two files offered (compared 24 December 2026). They are the S20's 3.8.2 but for
12 bytes of each half: the version, the time it was built, four and a half
minutes after it, and the image's checksum and CRC-32. So what is said here of
the S20's 3.8.2 holds of it. On 1.6.0 it keeps
[the earlier record](#sonoffs-earlier-record-esp8266), and is to be updated in
the eWeLink app first. A device whose firmware calls itself `ITA-GZ1-GL` is not
always a Basic ([the Basic's research](../devices/sonoff-basic/research.md#which-basic-it-is)).

One is the Sonoff RF (product model `RF`), the Basic with a 433 MHz receiver:
its first stages show 1.6.0 and 3.5.0, and eWeLink offers it the same 3.8.1. That
app knows nothing of a remote, and writes no code of one: every place its own
code calls the SDK's erase and write was read
([what it writes where](../devices/sonoff-rf/research.md#where-a-remotes-code-is-kept)).

### The Dual R2's build

Another build of 3.8.2, `FWSWES-0485`, serves a group of devices whose
firmware calls itself `PSF-B04-GL`: the Dual R2 (product model `DUALR2`) and
each other device whose page gives that as its stock model
([the list of devices](../devices/README.md)).
FlashDumps publishes it, at the commit `public_dump.COMMIT` pins, as
`SONOFF_Dual-R2-TwoGang_(FWSWES-0485)_ESP8266_v3.8.2_user1.bin` and
`..._user2.bin` (456,884 bytes each, `B04_USER1` and `B04_USER2` in
[`flash.py`](../tools/espressif/emulator/esp8266/flash.py)): each names
`PSF-B04-GL` alone, and holds the same `ca-17727.cer` and the stores' key
the S20's does. Offers reported to the tool show eWeLink offering a real
Dual R2 on `PSF-B04-GL` exactly these two files, and other devices on that
model the same 3.8.2 (each one's research says so); none was reported for an
iFan02. On the iFan02 a second chip, a GD32F130C8T6, drives the relays
from the ESP8285's lines
([its page](../devices/sonoff-ifan02/README.md#the-device)), the fan's
three as its speeds, which this build has none of: the tool gives it
Tasmota's own iFan02 module and an ESPHome with a fan
([its research](../devices/sonoff-ifan02/research.md#tasmotas-ifan02-module)).
On the 4CH Pro R2 a second chip, an STM32, does the like, for four plain
relays ([its research](../devices/sonoff-4chpror2/research.md#its-second-chip)).
On the earlier T1, by Tasmota's page, one presses the ESP8285's button lines
([the TX 3-gang's research](../devices/sonoff-tx3c/research.md#its-second-chip)).

One build serves them all, and it has served them all before: a real Dual
R2's whole flash is public (`IoT/ESP8266/ESP8285_WS-05H1-aka-Sonoff_Dual_R2.bin`,
`DUALR2_DONOR`), on 3.4.1, and its user1 is byte for byte the file FlashDumps
publishes as the 4CH Pro's 3.4.1
(`eWeLink_Sonoff-4CH-Pro_(FWSWES-0485)_ESP8266_v3.4.1_user1.bin`). That
flash, read on 9 December 2026:

- its boot.bin is the S26R2 dump's, byte for byte (`e9 03 03 20`: DOUT, a
  1 MB map 2), with the same sectors in use;
- its [chip seal](#the-chip-seal-esp8266) is bound to a flash chip with
  JEDEC id `5E 32 14` (1 MB), as the S26R2 dump's is;
- its factory record names `PSF-B04-GL` and holds **no `uiid`**, a field
  newer records hold; its settings hold a Wi-Fi name but no account
  (`userApikey`): it was not paired;
- its user2 is erased.

A third public flash, `IoT/ESP8266/Sonoff-2gang-RF-WS-EU-2C.bin`, a 2-gang
wall switch on 3.5.1, also names `PSF-B04-GL` and `FWSWES-0485`, its
factory `uiid` -1, its seal bound to flash id `51 40 14`. Which product it
is has not been settled. Its user1's 3.5.1 is the app the TX 2-gang's and
the TX 3-gang's second emulator checks ran
([the TX 2-gang's research](../devices/sonoff-tx2c/research.md#in-the-emulator)).

The 3.8.2 holds no STM32 or other second chip's strings, as Tasmota's page
says the Dual R2 has none: both relays are driven by the ESP8285.

It is a fixed four-channel build, whatever the device, read from the
firmware (its disassembly, [below](#tools-and-methods)) and seen in the
emulator. As it starts it makes GPIO4, 5, 12, 13 and 15 outputs with
nothing read first that could tell one device from another (user1's
`0x40233297` to `0x40233338`), and it reports four outlets to eWeLink
(`0x40230bbb`). It reads its factory record's `uiid`, taking -1 where the
field is missing (`0x4023684c`), and never writes it; the `uiid` plays no
part in the pins. On the Dual R2's own flash in the ESP8266 emulator (9
December 2026) each of four buttons switched one output, as Blakadder's
template for the 4CH Pro has them: GPIO0 GPIO12, GPIO9 GPIO5, GPIO10 GPIO4
and GPIO14 GPIO15; the same with a `uiid` of 2 written into its factory
record. So on a Dual R2, whose relays are on GPIO12 and GPIO5, the header's
two button pins are relay 1's and relay 2's buttons, and the case's button
(GPIO10) drives GPIO4, where Tasmota's map of the Dual R2 has no relay
([the Dual R2's research](../devices/sonoff-dualr2/research.md#which-pins-sonoffs-firmware-switches)).
None of this has been seen on a real Dual R2.

It switches a relay as the button is let go, not as it is pressed: GPIO0
held low in the emulator for 0.3, 2 and 4 seconds switched GPIO12 once each
time, as it was let go, and held for 10 seconds not at all, on 3.8.2 and on
the 4CH Pro's 3.4.1 alike (23 December 2026). GPIO9, held for the same times
after GPIO0's 10 seconds, switched GPIO5 as it was let go after 4 seconds, but
only 1.4 to 1.5 seconds later after 2, and after 0.3 not in the 4 seconds
watched; whether the hold before had a part in that was not looked into.

#### Its interlock and inching

It has both, for its four channels, whatever the device, and reports them to
eWeLink as `lock` and `pulses`. Set through the cloud stub as the app sets them
(24 December 2026, 3.8.2, on the S26R2's flash):

- **`lock` 1**: only one of the four outputs is on. Each button pressed switched
  its own output on and the one before off, within the tenth of a second or so
  between two readings of the pins. Setting it switched every output off.
- **`pulses`**: each channel's inching, on or off, and its `width` in
  milliseconds. With 3000 on channel 4, GPIO15 went off about 3 seconds after its
  button switched it on.
- **Not both**: setting `lock` cleared the inching, and the times and power-on
  states with it, and `pulses` sent with `lock` on was refused (error 400)
  ([the rest](#inching-and-interlock-on-the-esp8266-builds)).

Both held after a power cut, which left each relay with either off. Where it keeps
them is [below](#inching-and-interlock-on-the-esp8266-builds), and what a readout does to
them in
[the 4CH R3's research](../devices/sonoff-4chr3/research.md#interlock-and-inching).
A conversion sets both up on Tasmota or this
project's ESPHome.

### The MINI's build

Sonoff's firmware for the MINI is another build, `FWSW-01DIY85`, which calls
itself `PSF-BD1-GL`; eWeLink offers a MINI its 3.8.1. FlashDumps publishes it,
at the commit `public_dump.COMMIT` pins, as
`SONOFF_Mini-R2_(FWSW-01DIY85)_ESP8266_v3.8.1_user1.bin` and `..._user2.bin`
(464,276 bytes each, `BD1_USER1` and `BD1_USER2` in
[`flash.py`](../tools/espressif/emulator/esp8266/flash.py)): byte for byte the
two files offered to MINIs whose first stages were sent in (compared 23
December 2026). It holds the same `ca-17727.cer` and the stores' key the S20's
does. A real Mini R2's whole flash is public too, on this build's 3.6.0, its
factory record naming `PSF-BD1-GL` (`MINIR2_DONOR`): the MINI's test copy is
built on it. This build drives one relay, GPIO12, from its button on GPIO0 and
from a wall switch on GPIO4, each time that changes, as seen in the emulator
with no switch mode set ([the MINI's research](../devices/sonoff-mini/research.md)).

### The TH16's build

Sonoff's firmware for the TH10 and TH16 is another build, `FWSW-01TH`, which
calls itself `PSA-BHA-GL`; eWeLink offers a TH16R2 and a TH10R2 its 3.6.3.
FlashDumps publishes it, at the commit `public_dump.COMMIT` pins, as
`SONOFF_TH10-TH16_(FWSW-01TH)_ESP8266_v3.6.3_user1.bin` and `..._user2.bin`
(458,308 bytes each, `BHA_USER1` and `BHA_USER2` in
[`flash.py`](../tools/espressif/emulator/esp8266/flash.py)): byte for byte the
two files offered to TH16R2s whose first stages were sent in (compared 23
December 2026). It holds the same `ca-17727.cer` as the S20's. A real TH10's or
TH16's whole flash is public too, on this build's 3.5.0, its factory record
naming `PSA-BHA-GL` (`TH_DONOR`): the test copies of the kinds on this build
are built on it (`DONORS`). This build drives one relay, GPIO12, from its
button on GPIO0, and by itself in eWeLink's auto mode, as seen in the emulator
([the TH16 R2's research](../devices/sonoff-th16r2/research.md)).

### The RF Bridge 433's build

Sonoff's firmware for the RF Bridge 433 is another build, `FWRF-BG85`, which
calls itself `PSF-BRA-GL`; eWeLink offers an `RFBRIDGE433` its 3.6.2.
FlashDumps publishes it, at the commit `public_dump.COMMIT` pins, as
`SONOFF_RFBridge433_(FWRF-BG85)_ESP8266_v3.6.2_user1.bin` and `..._user2.bin`
(446,452 bytes each, `BRA_USER1` and `BRA_USER2` in
[`flash.py`](../tools/espressif/emulator/esp8266/flash.py)): byte for byte the
two files offered to one whose first stage was sent in (compared 23 December
2026). It keeps its stores under the S20's key. It drives no relay and
reports none.

It keeps the codes of the remotes and sensors it learnt in its flash, in
clear, and says them to eWeLink as it comes online; with none kept, it asks
eWeLink for its list (`rfList`), as seen in the emulator
([the RF Bridge 433's research](../devices/sonoff-rfbridge433/research.md#where-it-keeps-the-remotes)).
What 3.6.2 writes there was read from its user1 build (23 December
2026), every place its own code calls the SDK's erase and write:

| Where | What |
|---|---|
| 0x78000, 0x79000 | the settings, and at 0x7A000 which of the two is live |
| 0x7C000, 0x7D000 | the learnt codes: after 4 bytes, 64 slots of 20, each a flag, 18 hexadecimal digits and a 0; at 0x7E000 which of the two is live |
| 0x7F000 | its CA |
| 0x80000 | a table of eight entries, each with up to three texts: its timers, by the code around it. Read as it starts after a restart of its own, then erased. The code that writes it is there, but nothing was found that calls it |
| 0xF8000 to 0xFAFFF | the chip seal and the factory record |
| the other app slot | an update |

The SDK writes its own sectors: its radio calibration at 0xFB000, and its
parameters from 0xFD000. Of the other versions real ones
report (3.5.0, 3.6.0, 3.6.1) no app was found published, so where and how they
keep the codes is not known, nor whether a timer's text can hold one.

So a readout's copy of a flash of this model has no part read for codes: all
of it is erased but what is known by its place on any model - boot.bin, the apps,
the stores (written again), the seal's word, the radio's calibration and the
SDK's sectors - and a copy with anything else in it is not sent (`_known_places`
in [`esp8266_scrub.py`](../tools/espressif/esp8266_scrub.py)). What other models
keep at 0x7C000 to 0x7FFFF goes too. The stores are
written again with only the fields it knows, as on any model. An app is kept only where it is no
longer than its slot and ends in its own CRC-32, as every Sonoff app and every
build of the installer to hand did (36 images, on their own and in whole
flashes, a few of them the emulator's, whose CRC its builder makes; 23 December
2026): one that does not is erased, or, where it is the one
the device starts, the copy is not sent. Nor is any ESP8266 device's where the
flash is not the size its header says, which is what says where the SDK's
parameters are, or is not laid out as every kind's (`_held` there). What
is kept could hold a code only if a version not seen writes one into it.

That covers what a Tasmota it ran before kept too: its learnt keys are raw
bytes in its settings (`rf_code`, in 0xF4000 to 0xFBFFF), so 0xFB000 is kept only
where it has the shape of the radio's calibration (`_is_calibration`).

### The L1's build

Sonoff's firmware for the L1 light strip is another build, `FWTRX-TA85`, which
calls itself `PSF-BTA-GL`; eWeLink offers an `L1` its 3.4.3. FlashDumps
publishes it, at the commit `public_dump.COMMIT` pins, as
`SONOFF_L1-PSF-BTA-GL_(FWTRX-TA85)_ESP8266_v3.4.3_user1.bin` and
`..._user2.bin` (442,276 bytes each, `BTA_USER1` and `BTA_USER2` in
[`flash.py`](../tools/espressif/emulator/esp8266/flash.py)): byte for byte the
two files offered to one whose first stage was sent in (compared 24 December
2026). It keeps its stores under the S20's key. It drives no light itself: it
passes what eWeLink says to a second chip on its serial line, as text
(`AT+UPDATE=`), and what that chip says to eWeLink. What it says there, and
what it keeps, is in
[the L1's research](../devices/sonoff-l1/research.md#its-sonoff-firmware).

### The iFan04's build

Sonoff's firmware for the iFan03 and iFan04 is another build, `FWFAN-FB85`,
which calls itself `PSF-BFB-GL`; eWeLink offers an `IFAN04` its 3.6.1.
FlashDumps publishes it, at the commit `public_dump.COMMIT` pins, as
`SONOFF_iFan03-iFan04_(FWFAN-FB85)_ESP8266_v3.6.1_user1.bin` and
`..._user2.bin` (456,532 bytes each): byte for byte the two files offered to
one whose first stage was sent in (compared 24 December 2026). It keeps its
stores under the S20's key. How it switches a fan's three relays, and what the
second chip tells it, is in
[the iFan04's research](../devices/sonoff-ifan04/research.md).

What it writes where was read from its code (24 December 2026), every place
its own code calls the SDK's erase and write, in 3.6.1 and in the 3.5.0 of a
real iFan04-H's whole flash. That flash is public but not linked: it holds
its device's eWeLink key.

| Where | What |
|---|---|
| 0x78000, 0x79000 | the settings, and at 0x7A000 which of the two is live |
| 0x7C000 to 0x7EFFF | a record in clear, written again in the next place each time it changes: each output's power-on choice, whether it was on, and a count of its starts (`startup0` to `startup4`, `last_sw_sta0` to `last_sw_sta4`, `repower_times`), as seen on that real flash and in the emulator |
| 0x7F000 | its CA |
| 0x80000 | [its timers](#its-timers-over-a-restart-esp8266): the 3.5.0 calls the code that writes them, as other builds' 3.5.0 do, and in 3.6.1 nothing was found that does |
| 0xF8000 to 0xFAFFF | the chip seal and the factory record |
| the other app slot | an update |

**It keeps no code of a remote.** The second chip learns the remotes, and
tells the ESP8266 only which button was pressed: neither version's names a
list of remotes, as the RF Bridge 433's does (`rfList`), and nothing they
write there comes from that chip's frames but what a press switched.

**It has code to keep a Wi-Fi network there, in clear.** Both versions hold a
function that writes a network's name and password into that record (`ewSsid`,
`ewPwd`), which nothing in either calls. A 3.6.0, which a real one reports, was
found published nowhere, and an update keeps what is in the record already. So
a readout's copy of a flash of this model is treated as the RF Bridge 433's
is: all of it erased but what is known to hold nothing of its owner's
(`IN_CLEAR` and `_known_places` in
[`esp8266_scrub.py`](../tools/espressif/esp8266_scrub.py)).

### The POW's build

Sonoff's firmware for the first POW is another build, `FWSW-01P`, the
device's settings naming it `PSC-B01-GL`; eWeLink offers a POW its 2.6.1.
FlashDumps publishes it, at the commit `public_dump.COMMIT` pins, as
`eWeLink_Sonoff-Pow_(FWSW-01P)_ESP8266_v2.6.1_user1.bin` and
`..._user2.bin` (426,980 bytes each): byte for byte the two files offered to
a POW whose first stage was sent in (compared 24 December 2026). Though the
newest offered, it still keeps
[the earlier record](#sonoffs-earlier-record-esp8266), and it keeps an energy
history above the first megabyte of flash. The POW is the one kind that keeps that
record (`sonoff_keeps`), so no version of it is too old to be read out. What it keeps
where, and how its
meter is read, is in [the POW's research](../devices/sonoff-pow/research.md).

### The POW R2's build

Sonoff's firmware for the POW R2 is another build again, `FWSW-01P76`, the
device's settings naming it `PSC-B67-GL`; eWeLink offers a `POWR2` its 3.7.1.
FlashDumps publishes it, at the commit `public_dump.COMMIT` pins, as
`SONOFF_POW-R2_(FWSW-01P76)_ESP8266_v3.7.1_user1.bin` and `..._user2.bin`
(458,148 bytes each): byte for byte the two files offered to a POW R2 whose
first stage was sent in (compared 24 December 2026). Unlike the first POW's, it
keeps the stores this tool reads.

A public flash on its 3.5.0 names size map 4, 4 MB, the only one read here that
does: user2 is where the 1 MB devices' is, but the SDK's parameters, Sonoff's
start-up choice among them, are at 0x3FD000. This tool's
installer goes by the flash's own map
([how](../firmware/helper/esp8266/README.md#the-flashs-layout)): on a 4 MB copy
in the emulator it chose Sonoff's firmware again there, and the device was back
online on 3.7.1 after its restart (24 December 2026). Every way the S20 goes is
the same on it but for two things. The boot.bin probe was run on size map 2 alone
(`PROBE_SIZE_MAP` in `tools/espressif/esp8266_boot.py`), so the installer stays
where Sonoff's updater put it, and writes from there (option A). And Tasmota and
ESPHome, built for 1 MB, have their SDK look for its parameters at 0xFD000, where
this flash has nothing: Tasmota then put out a network named `ESP-ABCDEF`, its SDK's
own default, as it first started (seen in the emulator), where on the S20 it finds
Sonoff's `ESP_ABCDEF`. So W1 and I1 write the device's own three sectors there too
(`sdk_parameters` in `tools/autoflash/routes/esp8266/helper.py`). Above the first
megabyte 3.7.1 keeps records, taken to be its energy history. It also keeps a
calibration for its meter in the flash. All of it, and how its check went, is in
[the POW R2's research](../devices/sonoff-powr2/research.md).

The POWR3's 1.2.1 (`FWSW_01P76OYO`, `PSF-P76-R3`) and a 3.6.4 of
`FWSW_01P761MB85` (`PSF-B67-GL`), both at that commit too, have the same
factory commands for a meter's calibration (`AT+C76...`). Nothing more of them
was read.

### The B1's build

Sonoff's firmware for the B1 bulb is another build, `FWLED-LB85`, the device's
settings naming it `PSF-BLB-GL`; eWeLink offers a B1 its 2.6.0. FlashDumps
publishes it, at the commit `public_dump.COMMIT` pins, as
`eWeLink_B1_(FWLED-LB85)_ESP8266_v2.6.0_user1.bin` and `..._user2.bin`
(420,164 bytes each): byte for byte the two files offered to a B1 whose first
stage was sent in (compared 24 December 2026). As the POW's, it is the newest
offered and still keeps [the earlier record](#sonoffs-earlier-record-esp8266).

Seen of it in the emulator (24 December 2026), on a test flash:

- Online, it reports `state` and `channel0` to `channel4`, with no `switch` and
  no `sledOnline`. It takes the app's asking for readings (`uiActive`) and
  reports nothing for it. So the tool cannot yet tell that a B1 on it answers
  through eWeLink: it asks for readings, then for the LED's setting to be kept
  (`answers` in [`relay.py`](../tools/ewelink/relay.py)). Asked to keep its
  `state` as reported, it answered.
- With no network of its record's name in reach it looks for it for about
  a minute, then restarts, on a flash as built and on a readout's copy alike.
- Once it has run, the SDK's parameters name its own network `ITEAD-` and the
  device id, where the SDK had put a name made from the MAC.

### Inching and interlock on the ESP8266 builds

Every Sonoff ESP8266 build seen that drives a relay, but the first POW's, keeps
[inching](#inching) in its flash, in clear, and the four-channel one interlock too.
Each was set through
[the cloud stub](cloud-stub.md) as the app sets it, and watched in the emulator on
its pins and in its flash; and how each finds its record was read from its code
([how](#tools-and-methods)) (28 December 2026).
[`esp8266_settings.py`](../tools/espressif/esp8266_settings.py) reads it the same
way, from a backup, or off the device as a conversion does, which carries both to
Tasmota or ESPHome ([how it is read](#sonoffs-settings-read-off-the-device))
([`inching.py`](../tools/autoflash/inching.py), [`interlock.py`](../tools/autoflash/interlock.py)).

| Model | Set in the emulator | Read in code or on a public flash | Its record (`Shape` there) |
|---|---|---|---|
| `PSA-B01-GL`, `ITA-GZ1-GL` | 3.8.2, 3.8.1 | | `SWITCH` |
| `PSF-B01-GL` | 3.8.2, 3.5.1 | 3.7.6, 3.5.1 | `SWITCH` |
| `PSF-BD1-GL` | 3.8.1 | 3.6.0 | `SWITCH`, in a longer record |
| `PSA-BHA-GL` | 3.6.3 | 3.5.0 | `THERMOSTAT` |
| `PSC-B67-GL` | 3.7.1, on its 4 MB flash | 3.5.0 | `METER` |
| `PSF-B04-GL` | 3.8.2, 3.4.1 | 3.5.1, 3.4.1 | `FOUR_CHANNELS` |
| `PSC-B01-GL` | 2.6.1 | 2.6.1 | none: it has no inching, and its power-on state is elsewhere ([where](../devices/sonoff-pow/research.md#what-261-keeps-of-what-you-set)) |

That the versions between are alike is inferred. A size map of 5 or more, whose
user2 is further up, was seen on no device, and where such a one keeps its record
is not known. The iFan04's build keeps neither
([its research](../devices/sonoff-ifan04/research.md#interlock-and-inching)).

- **What it takes**: 500 to 3,600,000 ms, in steps of 500; 250, 1234, 0,
  3,600,500 and 86,399,500 are refused (error 400). It only switches off: a relay
  went off 2.9 to 3.0 s after it came on, 3000 set. A build with one relay takes
  `pulse` and `pulseWidth`; the four-channel one `pulses` and `lock`.
- **One relay has no interlock.** `lock` sent to each such build tried was
  answered with error 0, and nothing in its record changed.
- **Turning interlock on clears inching.** `lock` 1 takes every channel's
  inching off, sets each time to 1000 and each power-on state to off, and
  switches every relay off. While it is on, `pulses` and `configure` (the
  power-on states) are refused (error 400), and `lock` 0 brings nothing back. So
  a record has one or the other, never both.
- **A relay with inching is off as the power returns**, on every build but the
  MINI's: whatever its power-on state, on, or as it was with the relay on as the
  power went, it stays off; and with interlock on every relay is. Seen on the
  3.8.2 of `PSA-B01-GL`, `PSF-B01-GL` and `PSF-B04-GL`, the TH16's 3.6.3 and the
  POW R2's 3.7.1. The same relay with no inching came on.
- **The MINI's comes on and its time starts whole**, as [the ESP32
  kinds'](#inching) does, with either power-on state: its 3.8.1's code starts the
  time there, and 10 s set, the relay went off about 12 s after it came on.

**Where the record is.** At 0x7C000 or 0x7D000, on the 4 MB flash too, and the
first byte of 0x7E000 says which: 0 the first, anything else the second, blank too.
The places in each record are in `esp8266_settings.py`. Its length differs by
version, the places do not. The MINI's has room for two texts after them, 32 and
64 bytes at 22 and 54, the sizes of a network's name and password: so the reader
gives a record only as far as its settings go.

- **A build with one relay** erases the sector that is not the newest, writes the
  record there, erases 0x7E000 and writes its byte. A change of `pulse` and
  `pulseWidth` together is two such saves on some builds, the time in the second.
- **The four-channel build** goes round 10 slots of 400 bytes in each of the two
  sectors, and 20 of 200 in 0x7E000, one for each save, with no erase but as a
  sector's slots start again. A save writes the record, in the sector that does
  not hold the newest; a mark for its slot, four zero bytes near the sector's end;
  the byte that says the sector; and a mark for that. As it starts it goes by the
  marks alone: the last in 0x7E000 names a byte, the byte a sector, and that
  sector's own last mark the record. With no mark it takes the first slot, so it
  starts from what a one-relay build left, and it skips a slot that is not blank.
- **A mark half written is no mark**, as the code compares all four bytes.
- **A setting never set is all ones**, and is off. The firmware takes a value it
  does not write for a default: any inching but 1 for off, and a time it would
  refuse for 500 ms on a build with one relay, and for no inching and 1000 on the
  four-channel one. The reader does not follow it there: it refuses the record.
- **The four-channel record has an earlier version's inching too**, one for all
  four channels, at bytes 8 and 12: where byte 8 is 1 as the firmware starts, it
  gives each channel inching with that time and clears it. Read from the code of
  3.4.1, 3.5.1 and 3.8.2, and seen on 3.8.2, given a record so. None of the
  three sets it, by their code: it was not found which did.
- **The `SWITCH` builds from 3.7.6 hold the four-channel code too**, and save
  through it at one place, a flag in byte 20 cleared (read of the S20's), but
  never read what it saves: given a newer record so marked, each one-relay build
  tried went by its first slot (seen).

**The power cut at each write of a save**, by the emulator's
[`cut-at`](../tools/espressif/emulator/esp8266/README.md#handling-it-while-it-runs),
an erase once done and a program half way. The flash as each cut left it was read
by `esp8266_settings.py`, then the firmware started from it, and the two said the
same each time:

| Build | Cuts | What the firmware had after |
|---|---|---|
| `PSA-B01-GL` 3.8.2, `PSF-BD1-GL` 3.8.1, `PSC-B67-GL` 3.7.1 | 8 each: 4 writes, twice | the settings before until 0x7E000 was erased, then those of the sector it names |
| `PSA-BHA-GL` 3.6.3 | 4 | the same |
| `PSF-B04-GL` 3.8.2 and 3.4.1 | 4 each | the settings before, the last mark half written too |
| `PSF-B04-GL` 3.8.2, as a record's sector starts again, and as 0x7E000 does | 5 each | the settings before; but as 0x7E000 does, those just saved once its byte was written |

With 0x7E000 erased the second sector is read, whichever is the newer: so a cut
there can lose the change, or keep it. Each record is whole either way.

**Carried to Tasmota** (28 December 2026). Set in Sonoff's firmware as the app sets
them, on a test copy the tool then converted, and watched on the relays' pins on
Tasmota 16.0.0, read about seven times a second:

| Test copy | Set | On Tasmota |
|---|---|---|
| S20, TH16 R2, MINI, POW R2 | 3 s | `PulseTime1 30`: off about 3 s after it came on, over the network and by its button; the MINI's by its wall switch too |
| 4CH R3 | 2, 3, 4 and 3,600 s on relays 1 to 4 | each its own; relay 4 still on when it was looked at |
| Dual R2, on its own public flash with 3.8.2 | 3 s on channel 2, 4 s on 3 | relay 2 goes off, relay 1 stays on; channel 3 has no relay there and is left |
| 4CH R3 on 3.8.2 and 3.4.1, TX 3-gang | interlock | one of its relays on at a time, over the network and by its buttons; every one off after a power cut, interlock kept |
| 4CH R3 | interlock, then `PulseTime2 30` typed | relay 2 took relay 1 off, and went off about 3 s later |

After a power cut a relay that was on with `PulseTime` came back on, and went off once
the whole time had passed again.

**Carried to ESPHome** (28 December 2026). The same way, on this project's ESPHome
2026.10.0, each setting read back from its page:

| Test copy | Set | On ESPHome |
|---|---|---|
| S20, TH16 R2, MINI, POW R2 | 3 s | `Relay inching` 3: off about 3 s after it came on, over the network and by its button; the MINI's by its wall switch too |
| 4CH R3 | 2, 3, 4 and 3,600 s on relays 1 to 4 | each its own; relay 4 still on when it was looked at |
| Dual R2 | 3 s on channel 2, 4 s on 3 | relay 2 goes off, relay 1 stays on; channel 3 has no relay there and is left |
| 4CH R3, TX 3-gang | interlock | each power-on state `Off`, then `Interlock` on: one relay on at a time, over the network and by its buttons; every one off after a power cut, interlock kept |
| S20 with 3 s, 4CH R3 with interlock, each given an ESPHome from before it had the settings (`--esphome`) | as said | the run ends as converted and says it gives no setting for it; the power-on states are left as they were |

A relay with inching that was on as the power went came back on, and went off once the
whole time had passed again, as on Tasmota. With the tool stopped as it gave the 4CH R3
either setting, some of it was given and `Interlock` still off, and the tool run again
gave the rest; with the device's power cut as it was given interlock, the same run went
on and gave the rest once the device was back.

### The ZBBridge's file and updater

The first Zigbee bridge (`ZBBRIDGE`, which calls itself `ZBG-AB0-GL`) is an
ESP8266 beside a Zigbee radio, a Silicon Labs EFR32MG21. eWeLink offers it
1.7.0, one file of 855,152 bytes (SHA-256 `baac57deaa3e...`), which FlashDumps
publishes, at the commit `public_dump.COMMIT` pins, as
`SONOFF_ZBBridge_ESP8266-EFR32MG21_v1.7.0_user1.bin` and, the same bytes,
`..._user2.bin`. What follows was read from that file and its app's code on 24
December 2026; none of it was run, nor seen on a real one.

**The file** starts, unlike other ESP8266 devices' ([above](#learning-the-firmware-name)),
with a wrapper: an older form of the ESP32 devices', with the same 76-byte
records, but little-endian and with no version of its own:

| Offset | What |
|---|---|
| 0 | 2, the wrapper's version, then 2, its count of records, then two zeros |
| 4 | the CRC-32 of those four bytes |
| 8, 84 | the records: a name (32 bytes), a version (16), where its part starts, its length, its CRC-32, the CRC-32 of the record's 60 bytes before that, and 12 zeros |

| Record | Version | Starts | Length | What it is |
|---|---|---|---|---|
| `ncp.bin` | 1.16 | 160 | 317,756 | the radio's firmware, a [Silicon Labs GBL file](https://github.com/SiliconLabs/gecko_sdk/blob/8a2efd2cb191cb250fd4c1e655b16b8a80be1997/platform/bootloader/parser/gbl/btl_gbl_format.h) whose header says it is encrypted (AES-CCM) and signed (ECDSA) |
| `host.bin` | 1.7.0 | 318,172 | 537,236 | the ESP8266's app, an `ea` image ending in its own CRC-32 |

Every CRC-32 in it is right. Nothing in the wrapper is a signature, and it
names no device.

**The app** says `Firmware ONLY supports ESP8266!!!` and `OS SDK ver:
2.0.0(e271380) compiled @ Mar 30 2018`: Espressif's RTOS SDK, where the other
ESP8266 Sonoffs read here are on the NONOS one. Its header names flash size map
5, 2 MB as two halves of 1 MB, so user2 is at 0x101000
(`SIZE_MAPS` in [`esp8266_boot.py`](../tools/espressif/esp8266_boot.py)), and
its updater writes to sector 0x1 or 0x101 to match (`0x4023e0bb`). Each half
then runs at the same address, which is why one file does for both. The app
alone is larger than half of a 1 MB flash.

**Its updater** (its task at `0x4023d4a8`) reads the file's first 8 bytes,
goes on only if the first is 2 and the CRC-32 is right, then checks each
record. It finds its two parts by the names `ncp.bin` and `host.bin`, and stops
if either is not there, so a bare app, or a wrapper with the app alone, is
turned down. It compares the radio record's version with the one the radio
says it runs, two numbers, and fetches and sends the radio's part only where the
file's is higher; else it goes straight to the app (`0x4023d90e`). It writes the
app to the other half and checks its CRC-32 as read back (`0x4023d2d8`).

**What it keeps.** Its app holds neither the key nor the field names of
[the stores](#a-devices-identity-and-stores) this tool reads, nor the word that
ends [the earlier record](#sonoffs-earlier-record-esp8266). The one store of
its own found is 248 bytes at 0xFB000, 0xFC000 and 0xFD000, kept by the SDK's
own call for it, two copies and a sector saying which is live, and saved as
they are in memory, not encrypted (`0x4023c584`). That is the end of its first
half, clear of an app in it. What of the Wi-Fi, id and key is there was not
worked out.

**So a route looks possible, but is not this tool's as it stands.** A file
whose `ncp.bin` record has a version no higher than the radio's should leave
the radio as it is, by that code, and carry an installer as its `host.bin`. It
would need the wrapper, an installer built for 2 MB with user2 at 0x101000
(the installer serves no flash laid out so), and where the device's
Wi-Fi and identity are kept. How versions 1.3.0 and 1.4.1, which some report,
take a file was not seen: neither is published.

### Sonoff's earlier record (ESP8266)

Sonoff's ESP8266 firmware has kept a device's Wi-Fi and identity in two
ways. Up to 3.0.1, one packed record holds them **in clear**; from 3.4.0 on,
the encrypted stores do ([`esp8266_stores.py`](../tools/espressif/esp8266_stores.py)),
and both a conversion and a readout, with their installer, read the Wi-Fi and
the identity from whichever a flash keeps. A kind says which its newest
Sonoff firmware keeps (`sonoff_keeps` in
[`kinds.py`](../tools/autoflash/kinds.py)). One that keeps the record goes back
to Sonoff's firmware from the device's own backup alone
(`back_from_backup_alone`): with none on the computer, a record would have to be
made from the identity kept, some of its bytes are not understood, and no real
device's has been read. A device whose flash holds the other form than its
kind's goes no further (`other_form` in
[`helper.py`](../tools/autoflash/routes/esp8266/helper.py)), and its report
says which. Found on 24 December 2026 in
every build below: which each keeps is told by whether its app carries the
stores' key and the names of their fields, and those marked "run" kept it so
in the emulator, joining the network their record named and registering at the
stub with its id and key.

| Version | Build | Keeps | Where it is published |
|---|---|---|---|
| 1.5.5 | for `ITA-GZ1-GL` | the record, run | a pair of update files, still served where a log posted in 2017 says, each with the SHA-256 it gives; not linked, as the log shows what may be someone's keys, device ids and Wi-Fi name |
| 1.6.0 | for `ITA-GZ1-GL` | the record, run | a whole flash, [andreaskuster](https://github.com/andreaskuster/Original-Sonoff-Firmware) at 8bd0f9a1 |
| 1.8.1 | `FWSW-01`, the S20's | the record, run | FlashDumps |
| 2.6.0 | `FWSW-01` | the record, run | an S26's whole flash, public but not linked: one beside it holds its owner's Wi-Fi |
| 2.6.0 | `FWSW-0185`, the BASICR2's | the record, run | two whole flashes, published beside that S26's, so not linked |
| 2.6.0 | `FWLED-LB85`, the B1's | the record, run | FlashDumps |
| 2.6.1 | `FWSW-0185` | the record, run | [a link posted in 2019](https://github.com/mirko/SonOTA/issues/164), which still gives both files |
| 2.6.1 | `FWSW-01P`, the POW's | the record, run | FlashDumps |
| 2.7.0 | `FWTRX-TA` | the record, run | FlashDumps |
| 2.9.0 | `FWSW-0185` | the record, run | a whole flash, [anson-vandoren](https://github.com/anson-vandoren/sonoff_firmware) at e2a3bb2f |
| 3.0.1 | `FWSW-0185` | the record, run | whole flashes, the same place |
| 3.0.1 | `FWSW-01`, for `PSA-B11-GL` | the record, run | FlashDumps |
| 3.4.0 | `FWLED-LA85` | the stores, run | FlashDumps |
| 3.4.1 to 3.8.2 | every one FlashDumps publishes | the stores; several run | FlashDumps |

**No public build of 3.1 to 3.3 was found**, nor of 2.0 to 2.5 (searched:
FlashDumps at the pinned commit and at bac3548c, GitHub's code, issues and
repositories, and the web), so which of the two 3.1 to 3.3 keep is not known.
Real devices are on 3.3.0: first stages sent in show
[an S55R1](../devices/sonoff-s55r1/research.md#its-sonoff-firmware) and
[MINIs](../devices/sonoff-mini/research.md#its-sonoff-firmware) on it.
A few builds number their versions their own way: the POWR3's 1.2.1 keeps the
stores, and the HiLink TX1C's 1.1.0, a camera's 1.1.2 and an EVVboard's 1.3.0
hold the record's word and none of the stores' names. A door opener's 3.5.0
(`FWDB-DB85`) has the stores' names, but not the key this tool knows.

**The record** is at 0x78000 or 0x79000, the first byte of 0x7A000 saying
which is live (0 the first); a save writes the other copy, then that byte.
Read from the POW's 2.6.1 (its loader at `0x40230710`, its saver at
`0x40230814`), and found laid out so on the public flashes on 1.6.0, 2.6.0,
2.9.0 and 3.0.1:

| Offset | What |
|---|---|
| 0, 32 | the home Wi-Fi's name and password (the SDK's `station_config`) |
| 103 | the model, as `PSF-B01-GL` |
| 124, 135 | the device id, and its key |
| 172, 178 | the station's MAC and the soft AP's, the factory's, which on these flashes are not the chip's own, in the SDK's parameters |
| 184 | the soft AP's address, 10.10.7.1 |
| 196 | the SDK's `softap_config`: `ITEAD-<device id>`, `12345678` |
| 0x130 | the word `0x17EAD000`, once the factory has written it |
| 0x134, 0x168 | the dispatch server's name, and its port |
| 0x16C | its address once resolved, then bytes not understood |

It is 0x1C0 bytes on 2.6.1. On 1.6.0's flash it ends at 0x174, the rest of its
sector erased. 2.9.0's and 3.0.1's run to 0x21C: at 0x1E2 is a text of 36
characters, on these flashes the device's key once more (in five of the six
copies; the sixth, not the live one, has none), and at 0x215 a 1. What it is on
a paired device is not known: it may be the account's key.
In a readout's copy `esp8266_scrub.py` writes both copies again from their
fields, made up, and leaves nothing of what follows them. Tried by hand (24 December 2026) on
the four public flashes, and on each made 4 MB: none of what they had held was
found again by a search of its own. Scrubbed, the two from one network differ in
the first character of the key, which a made-up value keeps, the last state of
the relay, the radio's calibration and one byte in the sector that says which
parameters are live, and in nothing else. The copies on 2.9.0
and 3.0.1, started as they are in the emulator on the chip they name, put up
their own network once, then looked for the made-up one. 1.6.0's was not shown, as the
emulator's ROM lacks a function it calls (below). Test copies on the B1's 2.6.0
and the POW's 2.6.1, scrubbed, then made another emulated device (`flash.py
--readout`), came online at the stub on their own firmware. A readout takes one of a
POW alone, whose newest version keeps the record: run whole in the emulator on 29
December 2026 ([what was looked for in its copy](../devices/sonoff-pow/research.md#the-check)).
Any other kind on a version before 3.4.0 is turned down.
[`esp8266_record.py`](../tools/espressif/esp8266_record.py) reads and writes it,
and says which of the two a flash keeps. The records of the
public flashes on 1.6.0, 2.9.0 and 3.0.1, read and written again by it, came out
byte for byte the same up to 0x170, what is not understood after it left out. There is no factory record at 0xF9000 or 0xFA000: both sectors are
erased. What the device sets as it runs is at 0x7C000 to 0x7E000, and the
CA it trusts at 0x7F000, on 1.6.0 and later.

1.6.0 to 3.0.1 also leave the home Wi-Fi **in the SDK's own parameters**,
in clear: its name and password in the station's fields and in the first of
the networks the SDK keeps, exactly where
[`esp8266_sdk.py`](../tools/espressif/esp8266_sdk.py) has them (`STATION`,
`SAVED`). Sonoff's 3.8.2 does not write them, and does not
clear them either: they were still there after an update to it. The network's PMK
is there twice, at 0x78 and at 0x3E4 of each copy (`PMKS`): made again from
the name and password on the public flashes on 1.6.0, 2.9.0 and 3.0.1, it is what
both hold. Two more things there name the owner or the device (read off the same
four flashes): at 0xAA (`LAST_BSSID`) the MAC of the router they last joined,
which no other field held, the same on the two flashes from one network; and at
0x115 the key of the device's own network, made from its name,
`ITEAD-<device id>`, and `12345678`, so the device id can be found from it by
trying ids.
Every other byte of the two copies was one of a few on all nine public flashes
of 1 MB read and on the emulator's (`REST`), and none of them differed between
two devices on one version. The chip's own MAC is at 0x492 on 2.9.0 and 3.0.1;
on 1.6.0, whose SDK is 2.0.0, that place is erased.

**The SDK checks the first 32 bytes of each copy**, up to 16 of the network's
name among them: the last sector holds, where the SDK wrote it, `aa 55 aa 55`,
how often it has been written, the two lengths, then for each copy one byte, 0xEF
XOR each of the 32, worked out from those flashes, where it held for each of
the 16 copies that have one. Where it does not hold, the SDK says `system param
error, use last saved param!`: so on scrubbed copies of the flashes on 2.9.0 and
3.0.1, started in the emulator, until the scrub made it again, and not since.
Those 32 bytes begin with the boot parameter, so whoever changes the choice of
slot must see to the check. Sonoff's own updater leaves it right: it writes the
other copy, then the last sector with both checks (its writes seen in the
emulator, on the S20's 3.8.2). The installer, and each plan the tool makes for it,
erases the last sector whole and writes its first word alone, so no check is
left, wrong or right. Tried in the emulator on 3.8.2, on 2.6.0 and on 3.7.1 laid
out for 4 MB, two bits of the live copy's boot parameter changed that boot.bin does
not read (24 December 2026): with the check right or erased, Sonoff's firmware
says nothing and is online; with it wrong it says the line above, and is online
too, from the slot boot.bin chose. 2.6.0 then writes the check itself, right;
the other two leave the sector as it is.

**An update to 3.8.2 turns the record into the stores.** Each of 1.6.0,
2.6.0 (both builds), 2.6.1, 2.9.0 and 3.0.1, on a public flash above, its
identity made up, was sent its model's 3.8.2 as the eWeLink app sends one
(`esp8266-emu.sh upgrade`), took it through its own updater, and came back
online as 3.8.2 with its own id and key: still paired. Both copies of the
settings and of the factory record were then sound, holding the same Wi-Fi,
id, key and model, and the record gone. 3.4.0, started on a flash
holding the record, turned it into the stores the same way. The settings
an update leaves can hold erased bytes in `otaSeq` and `otaVer`, which no JSON
reader takes; the next update command, the tool's installer among
them, writes them properly.

**What a readout of a device on such a version did** (24 December 2026, run on
1.6.0, 2.6.0 and 2.9.0 in the emulator):

- Sonoff's updater took the update command and put the installer in the spare
  slot, which started, chose Sonoff's firmware again for the next start,
  found no Wi-Fi it could read, and raised its own open network. After about
  200 seconds the tool asked for that network to be joined.
- Switched off and on there, the device started its Sonoff firmware, online
  with its own id and key, and the readout stopped, saying so.
- With the network joined, on 2.6.0, the whole flash was read and kept
  as the backup on the computer; then the scrub refused it ("no app on the
  device holds the key its stores are kept under"), so **nothing of it was
  sent**: the API beside the emulator was asked only whether a readout was
  wanted, by model and version. The device came back paired once
  switched off and on. The scrub then refused each of the seven public
  flashes read here that hold the record, for the same reason.
- Once updated to 3.8.2, the one on 2.6.0 was read out whole, the copy
  holding none of its Wi-Fi, id, keys or MAC.

So the tool now sends nothing to an ESP8266 device on a version before 3.4.0, but a POW
(`sonoff_from` in [`kinds.py`](../tools/autoflash/kinds.py)), and tells its
owner to update it first, or, where eWeLink offers it nothing from 3.4.0 on, that
the tool cannot read it. That turns down those on 3.3.0 too. In the emulator, the same day, a readout of the ones
on 1.6.0, 2.6.0 and 2.9.0 ended after its first stage, saying so, with no update
command sent and the spare slot as it was; each, then updated to 3.8.2, was read
out whole, and was back online with its own id and key.

**The [chip seal](#the-chip-seal-esp8266) is not on every flash.** It is on those
on 1.6.0, on 2.6.0 of `FWSW-01` and on 2.9.0. On the four of `FWSW-0185` on 2.6.0
and 3.0.1 its sector is erased: those versions start without it, and so did
3.8.2 of that build after an update.

**How these were run.** The emulator's flash builder makes such a flash for the
POW's 2.6.1 and the B1's 2.6.0 (`esp8266-emu.sh flash --model`,
[how](../tools/espressif/emulator/esp8266/README.md#the-flash-it-boots)).
With the first byte of 0x7A000 naming a copy that was erased, neither came online
in five minutes, and each erased the sound copy too. Each public flash had its owner's values replaced before it
was started: the id, key, MACs, network and server in each copy of the record,
the SDK's parameters and every other place they were found, the CA the stub's,
the chip seal made for the emulated chip. bekensim's ROM lacks one function
the builds on NONOS SDK 2.0.0 (1.5.5, 1.6.0, 1.8.1) call as their radio
starts, `uart_div_modify` (`0x400039d8`): those three ran with the one
address in the app that names it changed to a `ret.n` of the app's own.

### Its timers over a restart (ESP8266)

Some versions of Sonoff's ESP8266 firmware write the timers you made in
eWeLink to their flash, in clear, in the sector at 0x80000, between the two
app slots. Read from the published builds' code (24 December 2026), and seen
in the emulator on the L1's 3.4.3:

- **When.** With no connection to eWeLink the firmware counts seconds, and
  after a number it draws as it starts, 1,800 to 3,600, restarts itself. Just
  before, it writes the sector: the time, its table of eight timers, and up to
  three texts for each, such as what it does (`{"switch":"on"}`).
- **Then.** As it starts after a restart of its own (the SDK's reason 4) it
  reads the sector and erases it. After any other start, such as a power cut's,
  it leaves it, so timers can stay there: until its next restart of its own.
- **Which versions.** The published builds from 1.8.1 to 3.5.0 whose code has
  that table call what writes it, the L1's 3.4.3 and the 4CH Pro's 3.4.1 among
  them; when they do was read in the L1's alone. In those from 3.6.1 on, and
  in the POWR3's 1.2.1, nothing was found that calls it, though they still read
  the sector as they start.

In the emulator the stub gave a 3.4.3 two made-up timers, and its home Wi-Fi was
switched off. 58 minutes later it wrote the sector, both timers' `do` in clear
there, and the emulator was stopped as it did. The scrub's copy of that flash
had the sector erased and neither text anywhere.

A device's readout, on any ESP8266 kind, therefore has that sector erased in the
copy it sends, whatever is there, and a copy with anything left in it is not
sent (`TIMERS` in
[`esp8266_scrub.py`](../tools/espressif/esp8266_scrub.py)). Nothing is lost by
it: a start needs none of it, and asks eWeLink for its timers. No app reaches
it, as neither slot does.

### What a restart keeps (ESP8266)

Most of an ESP8266's restarts reset nothing but the processor: they are a jump
to the start of its mask ROM, `0x40000080`. What the ROM and the SDKs do not
set themselves is then as the firmware before left it.

| Restart | What it is | Peripherals |
|---|---|---|
| `system_restart` (NONOS), `esp_restart` (RTOS), the software watchdog's, a fatal exception's | a jump | kept |
| The hardware watchdog's | a reset | reset |
| Power off and on, the reset pin | a reset | reset |

- **Espressif's own table** has the GPIOs unchanged after a fatal exception, a
  software watchdog reset and a software reset, and changed after the rest, and
  says the ROM's `rst cause` stays what it was after a software one
  ([ESP8266 Reset Causes](https://www.espressif.com/sites/default/files/documentation/esp8266_reset_causes_and_common_fatal_exception_causes_en.pdf),
  tables 1-1 and 1-2).
- **The SDKs' code**, read from their libraries (28 December 2026): NONOS
  2.2.1's `system_restart_local` and ESP8266_RTOS_SDK v3.4's `esp_restart`
  stop the Wi-Fi, wait for the UARTs, turn the interrupts and the flash cache
  off and call `0x40000080`. Neither writes DPORT0 (`0x3ff00000`, whose low
  five bits choose what raises the non-maskable interrupt: 15 for FRC1's, 1
  for the MAC's) nor stops FRC1. Both set and clear bits `0x7500` of
  `0x3ff00018`; what those reset is not documented.
- **The mask ROM's code**
  ([a listing](https://github.com/trebisky/esp8266/blob/master/reverse/bootrom/boot.txt)):
  at each start it turns every interrupt but the non-maskable one off, sets its
  own vectors, fills its data RAM from `0x3fffc000` and zeroes the rest of it up
  to `0x3fffeb30`, then sets UART0 (`uartAttach`, `Uart_Init`), an interrupt
  already enabled there kept so. It touches neither DPORT0 nor FRC1.
- **So an interrupt can outlive its firmware, and does no harm in the ROM or a
  loader:** the ROM's own vector for the non-maskable one, at `0x40000020`, is a
  single `rfi 3`, which returns at once. The next firmware meets it once it
  sets its own vectors. NONOS's handler then ignores one from the MAC, with
  no function set, and leaves DPORT0 at 15: seen in the emulator each time
  Sonoff's 3.8.2 was restarted into from the installer, and it ran on.
- **What a firmware kept in the ROM's RAM does not outlive it**, though the RTOS
  SDK's heap reaches there (`_bss_end` to `0x40000000`,
  [`esp_heap_init.c`](https://github.com/espressif/ESP8266_RTOS_SDK/blob/v3.4/components/heap/port/esp8266/esp_heap_init.c)).

All of this is read from code and documents and seen in the emulator, whose
restarts did not do as the ROM does until its
[patches 0041 and 0042](../tools/bekensim/README.md#the-esp8266s-mask-rom-emulated);
none of it was measured on a chip. The installer needs nothing cleared before
it restarts into Sonoff's firmware by it. Not known is a non-maskable
interrupt in the moment between a NONOS app setting its vectors and zeroing its
variables: its handler would call what the firmware before left there. None came
then in the emulator.

### The chip seal (ESP8266)

Sonoff's ESP8266 firmware keeps a sector at `0xF8000` that binds the flash to
its chip, read in the S20's 3.8.2 and found in the S26R2's dump (seen 28
November 2026). Its bytes 7, 170, 1700 and 1709 (`0x6A4`, `0x6AD`) hold, high
byte first, a word: the chip id (`system_get_chip_id`, the OTP MAC's last
three bytes) XOR the flash chip's JEDEC id as `spi_flash_get_id` answers it
(capacity, type, maker: `0x14xxxx` for 1 MB). The rest of the sector is
filler. The S26R2's dump holds its own chip's word, a 1 MB flash's id under its
MAC.

- **The S20's 3.8.2 checks it at start**, right after printing `factory?`:
  on a mismatch it spins (`j .`, at `0x402307fe` in its user1 build) until
  the SDK's software watchdog restarts it, and it never gets to its Wi-Fi.
  Each restart is the same: boot.bin, `jump to run user1`, `factory?` three
  times, a restart about 250 million instructions in, with the SDK's
  exception frame (`exccause 4`, reason 3, a soft watchdog reset) naming that
  loop.
- **The POW R2's 3.7.1 checks it at start too**: with a seal made for another
  flash chip's id, it started three times over and never reached its Wi-Fi
  (seen 24 December 2026).
- **The S26R2's 3.8.2 checks it only later**, on one path, and starts either
  way; Sonoff's 3.5.1 on the S26R2's dump has the same check.

So an S20's flash runs only on its own chip and flash chip: written to
another module, a backup of it does not start Sonoff's 3.8.2 until the seal
is made again for that chip. The emulator's flash builder makes the seal for
the emulated chip (its OTP MAC) and bekensim's flash (`0x1440EF`), as
`flash.py`'s `chip_sealed`. `factory?` is only the last line printed before
the check: it checks nothing itself.

**The flash chip may be larger than the flash is laid out for.** The seal holds
the id of the chip, not of the layout: a 1 MB layout on a 2 MB chip is sealed
with a `0x15xxxx` id. So this tool reads a seal as whole where its flash id's
capacity is the layout's size or more, up to the largest an ESP8266 is laid out
for (`flash_id` in `tools/espressif/esp8266_seal.py`). That any Sonoff was made
so is inferred, not seen.

**A device may have no seal**, the whole sector erased, as four public flashes
of `FWSW-0185` ([above](#sonoffs-earlier-record-esp8266)): its Sonoff firmware
ran so, and its backup has nothing to hold to the chip. The way back
(`backup_refusal` in `routes/esp8266/sonoff.py`) takes such a backup where the
chip id is the one the device's MAC makes: the id kept with the backup before
anything is sent, the one the installer says before anything is written. A
sector erased in part is a seal that does not match, and is turned down. Seen in
the emulator on 24 December 2026, on the BASICR2's test copy with the sector
erased: converted to Tasmota from 3.8.2 and back, it came back online on Sonoff's
firmware, its button switching its relay, the sector still erased.

**A readout's copy is sealed for a chip of its own.** The scrub
(`tools/espressif/esp8266_scrub.py`) makes the seal again for the made-up MAC
with the device's own flash chip, which it reads by the MAC in the SDK's
parameters alone (another's, a router's say, can seem to give a chip's id), and
gives the SDK's parameters and the
factory record the same MAC, so everything Sonoff's firmware reads as it
starts names one chip, and it is no real one. A seal still made for the
device's chip would give the device's MAC away, since the chip id is half of
it. So the copy cannot start on the device it came from, unlike an ESP32's,
whose firmware binds nothing to its chip. Seen in the ESP8266 emulator on 8
December 2026, the S20's 3.8.2 on the S26R2's public flash put through the
scrub:

- on the emulated chip of the instance the flash was built for, it restarted
  after `factory?` over and over - boot.bin started it three times in 600
  million instructions (seen again 9 December) - never reaching its Wi-Fi;
  `--trace-pc 0x402307fe` showed it at the seal's spin;
- byte for byte on a chip whose OTP holds the made-up MAC, it started once,
  put its Wi-Fi up as that MAC (`mode : sta(...)`) and scanned for its
  network: the SDK took its parameters with the MAC changed;
- with the seal made for the same MAC but another 1 MB flash chip's id, it
  restarted over and over again;
- made a device of an emulator instance again (`flash.py --readout`, which
  remakes the seal for the instance's chip and bekensim's flash), it started
  on that instance's chip.

The emulator check starts the copy a readout kept on the chip it is sealed
for, as the first of these runs did. Seen on 9 December 2026, the S20's, the
S26's and the SV's whole checks each passed with that step, the kept copy
starting once and putting its Wi-Fi up as the made-up MAC. With the scrub's
seal made to keep the device's word, the step failed: the copy sealed for no
chip, and, with that test taken out so the copy was started, restarted twice
as Sonoff's firmware started.

A copy read in the emulator holds bekensim's flash id, so it starts there as
it is; one read from a real device holds its own flash chip's, which
bekensim does not answer, so it starts in the emulator only made a device
([the emulator's README](../tools/espressif/emulator/esp8266/README.md)).

An ESP8266 device keeps its settings and its factory record as JSON, each in
a sector of its own, twice: the settings (`staSsid`, `staPwd`, the dispatch
address `distorHost` and `distorPort`, the LAN key `lanPwd`, its own
network's name `sapSsid`, ...) at `0x78000` and `0x79000`, the factory
record (`deviceid`, `factory_apikey`, `sta_mac`, `sap_mac`, `device_model`,
`uiid`) at `0xF9000` and `0xFA000`. It reads the second copy where that is
sound, else the first: with both sound but holding different networks, the
S26R2's 3.8.2 joined the second's in the emulator, and with the second spoilt,
the first's. A sector holds a 1, the CRC-16/KERMIT of
the body, the body's length, then the body: the JSON, PKCS#7-padded and
encrypted AES-256-CBC with a zero IV under a key every device's firmware
carries in its data, then a 0. The S26R2's 3.8.2 and the S20's carry the same
key. `tools/espressif/esp8266_stores.py` reads and writes them,
finding the key in the app. A device not yet paired has a network in
`staSsid` but no `distorHost`, and starts in SmartConfig; given a dispatch
address, it joins its network and dials it.

**A key that is none.** The key is found by trying each 32 bytes of the app's
data on a store. Until 24 December 2026 the tool took the first under which the
store's first block starts `{"`, which is 16 bits, so one try in 65,536 passes
by chance; and that block holds the first four letters of the Wi-Fi's name, so
which names it goes wrong for differs from app to app. Tried on the update files
and whole flashes FlashDumps publishes:

- **In an app that has no key**: with the settings of the S26R2's public flash,
  one and the same 32 bytes were taken for the key in the B1's 2.6.0, the Dual's
  1.2.0, a 2.7.0 (`FWTRX-TA`) and a 3.0.1 (`PSA-B11-GL`).
- **Before the key in an app that has it**: 330 to 540 different runs of 32
  bytes come before it in each model's app the tool knows. Of 1,500
  network names put into the S26R2's 3.8.2's settings, 15 found a wrong key first. On such a network the tool could not read the Wi-Fi or the
  identity off the device, and a readout's copy had its stores erased, as
  records that do not read, with nothing in them known to be searched for
  (tried on the S26R2's and the BASICR2's public flashes, their identity made
  up).

`esp8266_stores.find_key` now takes a key only where the whole store decrypts to
a JSON object under it: none is found in those four, and every app that has the
key gives the one it gave. **The installer's own search**
([`stock_esp8266.c`](../firmware/helper/esp8266/main/stock_esp8266.c)) checks the
whole store too, by its strings, its brackets and its fill; it went by the first
block alone, and with such a wrong key before the right one found no Wi-Fi and
raised its own open network.
Seen in the emulator on the S26R2's 3.8.2 (24 December 2026), whose app has the
key as the 763rd of 2,970 runs of 32 bytes: with settings that the 453rd begins
right, the build before raised its own network, and this one joined the home
network. With settings that no run before the key begins right, both joined it
10.5 s after they started, by the chip's own clock, the check of the whole store
costing about 0.01 s.

**Settings that are not all UTF-8.** A real device's public flash has a byte in
its settings that is not. The tool reads the Wi-Fi from such settings all the
same (`stock_wifi` in
[`helper.py`](../tools/autoflash/routes/esp8266/helper.py)), to give the
installer's next link and the firmware to come. Where the Wi-Fi's own name or
password holds the byte, which this tool cannot write into either, it says so
and asks for the Wi-Fi, as it does where it can read none, and with `--wifi`.
Shown in the emulator (24 December 2026) on a test copy on the iFan04's 3.6.1, a
byte `E9` put into its own network's name, which that firmware kept through a
start: the tool as it was stopped as the installer was to move (L1), and as it
is it converted the copy to Tasmota. Given `--wifi` on such a copy of the
S26R2's, it asked for the Wi-Fi there, once, and went on to ESPHome with what
was typed. A readout's copy has such settings
erased, once what they name is read, so that the rest of the copy can be
searched for it.

Paired, 3.8.2 asks `eu-disp.coolkit.cc` on port 443 over TLS 1.2, its
pinned `ca-17727.cer` (712 bytes) the trust anchor, offering RSA key
exchange only (`0x003d`, `0x0035`, `0x003c`, `0x002f`, and RSA-PSK suites):
a stand-in cloud's certificate must be RSA. With no answer it tries four
times, then also a fixed address of its own, leaves the network and joins
it again, over and over. It also enters modem sleep once joined
(`pm open,type:2`): it says so to its access point with the PM bit of a
null-data frame, and wakes with another without it, never with a PS-Poll,
so what the access point holds for it while it dozes reaches it as it wakes.

Seen against the local stub in the ESP8266 emulator (3.8.2 for the S26R2):

- **Its CA slot** is the name `ca-17727.cer` in 32 bytes, the DER's length
  (a 16-bit word), then the DER, in a slot that size in the app's flash
  part; the firmware keeps the same three in its sector at `0x7F000`. The
  app's last word is the SDK's CRC-32 over the rest (`gen_appbin.py`), so an
  app changed is sealed again. `flash.py --trust-ca` puts the stub's RSA CA
  there.
- **Its dispatch** is `POST /dispatch/device`, its body
  `{"accept":"ws;%u","version":%u,"ts":%u,"deviceid":...,"apikey":...,"model":...,"romVersion":...}`;
  of the answer it reads `IP` and `port`, not `domain`.
- **It registers with its own key** (`factory_apikey`) as `apikey`, and takes
  an answer only carrying the key of the account it is paired to
  (`userApikey` in its settings), as eWeLink's answer does: one echoing its
  own key it does not take, and it sends `register` again every second or
  two. Taken, it sends `update`, `date` and `query` (`TZ`, `timers`) and
  stays online, its connection held across its modem sleep.
- **An `upgrade` command** is answered by an `update` of
  `{"only_device":{"ota":"start"}}`, not by an answer naming the command.
  It fetches its other slot's file in 4,096-byte ranges, asking for each on
  the same connection: one closed after each range costs it seconds a range,
  and a download taking minutes fails part way (it leaves its network,
  joins again and answers the command with error 404). Kept open, the 449 KB
  file came in about two minutes in the emulator.
- **What it installs** may be an ESP8266_RTOS_SDK v3 app: the SDK's
  `CONFIG_ESP8266_OTA_FROM_OLD` file (its bootloader at `0x1000`, partition
  table at `0x5000`, app at `0x7000`, one file for either slot, ending with
  the SDK's CRC-32). Written to user2 and started there by boot_v1.7, its
  bootloader copies itself, the table and the app down to `0x1000` and
  starts the app.

`tools/ewelink/firmware_name.py` uses this at stage 5, reading only the file's
first bytes. Where eWeLink offers nothing, it falls back on the names in public
update files' filenames
([FlashDumps](https://github.com/openshwprojects/FlashDumps) `IoT/zOTAz`), and
gives a name only when exactly one fits: that finds all 13 kinds, none
wrongly. A file for a run of gangs, such as the M5's `M5-1C-3C`, counts as each
gang's (`M5-2C-86`), unless a file names the device itself, as `M5-3C-80W`'s
does.

A wrapper starts `03 01`, byte 1 is its record count, and its 76-byte records
start at `0x18`. An NSPanel file has 3 names, an SPM 2. A Beken file has the
same wrapper inside its
[FOTA container](beken-research.md#the-fota-download-container).

### What Tasmota checks of an update (ESP8266)

Read in Tasmota 16.0.0 and its Arduino core (2.7.8), then tried in the
ESP8266 emulator on the full build and on lite (24 December 2026):

- **Of an upload to its web page, nothing past the first byte and the flash
  size in the header.** The page (`HandleUploadLoop`) never calls
  `Update.setMD5`, and with no MD5 expected `UpdaterClass::end` goes on to set
  eboot's copy command. eboot checks nothing either: not the staged image,
  and of a compressed one not its CRC-32, while a stream that fails to
  decode fails only once sector 0 is erased and written. The fault suite's
  changed packet, its checksum made good, was taken whole
  (`UPL: Successful`), and the installer eboot started restarted by its
  watchdog over and over, answering nothing: only a serial cable recovers a
  device so. A spoilt image does not always stop there: one installer with a
  wrong byte in it started and ran. Lite took a changed `tasmota.bin.gz` too:
  the full build inflated from it had one byte of its app wrong, and ran; in
  another run 35 bytes, and it stopped as it started, every time.
- **Of an update from a URL, its MD5, where the server gives one.**
  `ESP8266HTTPUpdate` takes it from the answer's `x-MD5` header, and
  `UpdaterClass::end` compares it with the bytes that came before the copy
  command is set. An image with one byte changed, and a whole one with
  another's digest, were refused, Tasmota running on and nothing written at
  0x0; the same changed image with no header was taken. The header and the
  check are in the cores back to 2.3.0 (2016), read at their tags; those
  before 2.7 compare the digest as text, so it is sent in lower case.

So L2 and W2 have Tasmota fetch the image from this computer
(`routes/esp8266/own_update.py`), served to the device's address alone, once,
with that header. The device then has to reach the computer, as it does to
fetch the installer from Sonoff's firmware (B2); where it cannot, the run
stops with Tasmota as it was. What Tasmota does of itself, seen in the
emulator, shapes the rest:

- **It tries again.** Refused, it asked again within 5 s, 9 requests in all
  for a `.bin`, the last 4 for `<url>.gz`, and 6 for a `.bin.gz`. What it says
  of an update is its last failure alone, so a refusal is told by its asking
  again, never by what it says.
- **It reads `OtaUrl` afresh for each try.** Another address given while it
  was still trying was fetched from and installed, with no digest to check
  it by. So the address your Tasmota had is put back only once Tasmota has
  restarted since it was told to update, told by its boot count: its clock
  falls behind while an update blocks it, so its uptime does not tell.
- **It cannot be given an empty `OtaUrl`.** One it was built with is
  (`OTA_URL` is `""` in `my_user_config.h`, for a build you make yourself
  that names none), but `OtaUrl` with nothing after it only says what it is
  (`CmndOtaUrl` in 16.0.0). `OtaUrl 1` gives the build's own, so an empty one
  comes back so; on an official Tasmota that kept an empty one from an
  earlier build, it gives the official address, and the run says so. Both
  seen in the emulator (25 December 2026), the first on 16.0.0 with the
  address it was built with taken out.
- **It asks for a `-minimal` build for want of room, or for another flash
  size**: refused as too big, and refused for the flash size the image's
  first bytes name (`HTTP_UE_BIN_FOR_WRONG_FLASH`), which a packet changed on
  its way can alter. Where it has the room, the run takes it for a refusal
  and sends the image again. Read from the source, not seen.
- **Cut part way, it waits.** It answers nothing for 24 s by its own clock,
  8 s three times over, as if it were off; 6 to 8 minutes in the emulator,
  whose clock runs slow meanwhile. A restart asked for at once went
  unanswered, so the run waits until it answers. So does a run begun anew
  after one stopped there, which finds nothing that answers
  (`source.wait_out_blocked`): by the last run's record it knows what the
  device ran, and does not take it for one on Sonoff's firmware.
- **It gives up on an address nobody is at** after 94 s, and on a port
  nothing listens on after 22 s.
- **An earlier Tasmota is no different, but for one that takes no installer
  at all.** From 9.5.0 (core 2.7.4) the installer was taken, and a spoilt one
  refused and sent again. 8.1.0 refused a spoilt one too, then turned the
  good one down after it had it whole, saying "Not compatible" and not
  asking again; its upload page turned the same installer down in the same
  words. The run stops with Tasmota as it was; update such a Tasmota first.
- **A web password changes nothing**: the run's commands go with it, and
  Tasmota's request for the image needs none.
- **The expected MD5 stays set until it restarts**, so an upload by hand of
  another image is refused until then. The run restarts Tasmota wherever it
  leaves it running after an update it was told to make.

### Room for an update of Tasmota (ESP8266)

On the way back from Tasmota to Sonoff's firmware, L2 has the Tasmota your
device runs take the installer as its own update
(`sonoff.step_helper_from_tasmota`). Whether it fits depends on how big
that Tasmota is. Read from the source, and seen in the ESP8266 emulator
([below](#tasmotas-own-update-from-a-build-too-big-esp8266)):

- **Where an update is staged.** From a URL, the Arduino core stages it to end
  at `_FS_start`, 0xFB000 on 1 MB (no file system: its settings' sector),
  and refuses one that would start before the running app's end, each
  rounded up to a sector (2.7.4's `Updater.cpp` lines 120-143, `Esp.cpp`
  line 616). An upload to the web page is staged from a sector past the
  app's end up instead, as Tasmota begins it with
  `Update.begin((ESP.getFreeSketchSpace() - 0x1000) & ~0xFFF)`
  (`xdrv_01_9_webserver.ino` line 3681), so has a sector less.
- **The rule.** An update fits if its length is at most
  0xFB000 − round_up(app end, 0x1000) (`esp8266_tasmota.upgrade_room`). The
  compressed bytes are staged, as sent: eboot inflates a `.bin.gz` as it
  copies.
- **The numbers.** The installer as L2 sends it (eboot's sector, user1's
  `e9` image padded to a sector, the Wi-Fi sector;
  `sonoff.installer_upload_size`) is 307,200 bytes for the pinned installer
  5.0.0, whose `e9` image is 298,496 bytes, staged from 0xB0000 to 0xFB000.
  An `e9` image may be at most 323,584 bytes (`images.E9_MOST`: past that
  the installer would not find its Wi-Fi sector, and its build is refused),
  331,776 sent. The pinned `tasmota.bin` 16.0.0 (667,056 bytes) leaves
  360,448: 53,248 to spare for the pinned installer. The raw installer is
  refused by a build over 720,896 bytes. At W2, `tasmota.bin.gz` (469,152
  bytes) is staged from 0x88000 to 0xFB000, above lite.
  Of the official 16.0.0 builds, by their release assets' sizes:

  | Build | Bytes | Room for an update | The installer (307,200) |
  |---|---|---|---|
  | `tasmota-minimal.bin` | 373,376 | 651,264 | fits |
  | `tasmota-display.bin` | 628,160 | 397,312 | fits |
  | `tasmota-knx.bin` | 663,472 | 364,544 | fits |
  | `tasmota.bin` (pinned) | 667,056 | 360,448 | fits |
  | `tasmota-ir.bin` | 682,768 | 344,064 | fits |
  | `tasmota-sensors.bin` | 739,088 | 286,720 | refused |
  | `tasmota-zbbridge.bin` | 791,408 | 233,472 | refused |

  `tasmota-zbbridge.bin` is a 2 MB build (its header's size nibble 3), for
  the Sonoff ZBBridge, not built for a 1 MB device: in the emulator, on 1 MB,
  it never started, its SDK repeating `[E]sec 1fd error` (its settings
  sector at 0x1FD000, past the flash's end). sensors is the largest official
  1 MB build.

- **What L2 says where there is too little.** Before it sends anything it
  reads the room from Tasmota's Status 4 (`StatusMEM.Free`, in KB, is
  `ESP.getFreeSketchSpace() / 1024`, `support_command.ino` line 1035), says
  it beside the installer's size, and points to Tasmota's own update from
  the official build's URL (`sonoff.no_room`). A Tasmota that does not say
  its room asks for its `-minimal` build in the installer's place where it
  has too little, which stops the run with the same advice. Uploading
  `tasmota-minimal.bin.gz` through the page, the earlier advice, fits above
  a build of up to 757,760 bytes only, and needs the file fetched by hand.
- **A gzip installer would be the better fallback.** Compressed, the
  installer is about 212 KB (estimated: user1's `e9` image alone gzips to
  209,732 bytes), so it fits above a build of up to about 811,000 bytes,
  sensors and zbbridge included. Since `tasmota-minimal.bin.gz` is larger,
  minimal never fits where the gzip installer does not, and minimal adds a
  second time eboot copies over sector 0 - a second window in which a
  power cut leaves nothing that starts. The gzip installer adds none: it is
  inflated in the copy that happens anyway.
- **Before building it,** two checks: the eboot that inflates is your
  device's own, from the Tasmota it runs, not the one L2 sends
  (`PINNED_EBOOT`), so confirm every eboot of the Tasmota versions the route
  accepts inflates (core 2.7.x's does), sending raw where one cannot; and
  keep the wait for the quick-power-cycle erase (`until_update_safe`) before
  each send, since a gzip installer above a large build stages across
  0xF3000.

#### Tasmota's own update from a build too big (ESP8266)

Tasmota's `Upgrade` (on its Firmware Upgrade page, under "Use web server",
the "OTA Url" field and "Start upgrade") falls back to Tasmota minimal by
itself where the build it fetches does not fit (`support_tasmota.ino`
lines 1403-1520 in 16.0.0): refused for room (`HTTP_UE_TOO_LESS_SPACE`), it
sets `RtcSettings.ota_loader` and tries again with the minimal file's URL,
made from the OTA URL by replacing the file name from its last `-`, or its
extension, with `-minimal` (`tasmota.bin.gz` becomes
`tasmota-minimal.bin.gz`, `tasmota-sensors.bin.gz` the same). Minimal,
started, finds `ota_loader` still set in RTC memory (`OTA: Propagating
upload`, line 1664) and fetches the OTA URL itself. Its `Upgrade` stages
top-down, so a fetched file fits where its length, rounded up to a sector,
is at most the free sketch space, `Free` × 1024, with no spare sector.

Seen in the ESP8266 emulator (1 December 2026), official 16.0.0 builds on
the S26R2 test flash at 1 MB, the files served over plain HTTP from the
device's router under `/tasmota/release/`, as ota.tasmota.com lays them out,
by the name `ota.tasmota.com` (its DNS answers every name with the router),
on port 8000:

- From `tasmota-sensors` (Status 4 `Free` 280: room for an upload 282,624),
  a 307,200-byte upload, the installer's size, was refused "Not enough
  space" (`UPL:` 11 s in). `Upgrade 1` with the OTA URL
  `.../tasmota/release/tasmota.bin.gz`: `UPL: .../tasmota.bin.gz`, then 2 s
  later `UPL: .../tasmota-minimal.bin.gz`, `Upgrade: Successful.
  Restarting`, eboot's copy (`@cp:0`), `Tasmota Version
  16.0.0(release-minimal)`, `OTA: Propagating upload`, `UPL:
  .../tasmota.bin.gz`, a copy again, and `16.0.0(release-tasmota)`, its
  settings kept (`CFG: Loaded from flash at FB`, the same Wi-Fi and name).
  About 2 minutes from `Upgrade 1` to the official build answering, two
  restarts, the web page answering on minimal between them. Then `Free`
  352, and the same 307,200-byte upload was taken (`UPL: Successful 307200
  bytes`). The same from the pinned `tasmota.bin` to `tasmota-sensors.bin.gz`
  and to `tasmota-zbbridge.bin.gz`: minimal first, then the build asked for.
- The minimal file is fetched from the same server, beside the one asked
  for: a local server must offer `tasmota-minimal.bin.gz` too. The device
  needs nothing else from the internet.
- `https://ota.tasmota.com/...` fails at once, six tries then `Upgrade:
  Failed HTTP error: connection lost`: ESP8266 Tasmota fetches over plain
  HTTP only (`WiFiClient`, line 1505). Its default OTA URL is
  `http://ota.tasmota.com/tasmota/release/tasmota.bin.gz` (Status shows
  it), the URL `sonoff.no_room` names (`sonoff.OFFICIAL_OTA_URL`).
- Read from the source, not seen: where even `tasmota-minimal.bin.gz`
  (263,670 bytes, 266,240 rounded) does not fit, a build leaving `Free`
  under 260 KB (over about 761,000 bytes; no official 1 MB build), the
  update fails and nothing changes; such a build needs a smaller Tasmota
  written over serial.

It is not built: the pinned Tasmota leaves the pinned installer room, and
the route installs only that one. It is to be built if a bump of either
pin, or reports from devices on larger builds, show the need. A unit test
holds each pin to the other (`tests/repo/test_firmware_pins.py`,
`Esp8266InstallerRoomTests`: the installer as a run reads it, from
`artifacts/`), failing when less than 16 KB would be left to spare, and
`tools/repo/update_firmware.py` refuses a bump of either that leaves too
little room: `esp8266 tasmota` a Tasmota leaving too little for the pinned
installer, `esp8266 bridge` an installer that no longer fits above the
pinned Tasmota.

## Starting an app at any link (ESP8266)

Seen in the ESP8266 emulator, with Sonoff's boot_v1.7 from the S26R2's dump
and a throw-away ESP8266_RTOS_SDK v3.4 station (not the helper) packed in
the `ea` format (`tools/espressif/esp8266_image.py`):

- **boot.bin starts an RTOS v3 app at user1 (0x1000) and user2 (0x81000)**
  in normal mode, and at another address (0xA6000 was tried) in enhanced
  mode (`tools/espressif/esp8266_boot.py` sets both). The app's entry is a
  shim: boot.bin leaves no address in `a2` and the flash cache off, so it
  turns the cache on (the ROM's `Cache_Read_Enable(0, 0, 1)`, the first
  megabyte mapped), reads the magic at its own link and calls the SDK's
  `call_start_cpu` with the `e9` part's address. Without that call the
  emulator stops at its first read of its own flash (`flash cache
  disabled`), which the chip could not read either.
- **Who turns the flash cache on:** the chip starts with it off, and
  Sonoff's boot.bin and Arduino's eboot load what they start through SPI
  reads, never turning it on. Sonoff's 3.8.2 (from user1) and Tasmota each
  call `Cache_Read_Enable(0, 0, 1)` first thing, from their own IRAM. The RTOS
  SDK v3.4 bootloader sets the cache's register itself before it starts its
  app, which then calls the ROM's `Cache_Read_Disable` and `Cache_Read_Enable`
  around each flash write. All four boot in the emulator, its cache off
  until then.
- **Its third argument is the cache's size** (ESP8266_RTOS_SDK's
  `SOC_CACHE_SIZE`: 1 for 32 KB, 0 for 16 KB). The NONOS firmwares' 1 fits
  their 32 KB of IRAM. The throw-away shim's `(0, 0, 1)` chose 32 KB for an
  RTOS v3.4 app built for 16 KB, whose heap runs to 0x4010C000: on the chip
  the cache takes 0x40108000 to 0x4010BFFF from under it. The emulator now
  stops at the first access there (`IRAM 0x40108000-0x4010bfff is the flash
  cache's`); the helper's entry passes `SOC_CACHE_SIZE`.
- **The IROM block is the `e9` file's bytes from 16 on**, the headers between
  its flash segments kept: esptool's segments are mapped in place, so the
  second one's data lies 8 bytes past the address its header names. Taken
  as segments and joined, every string was 4 or 8 bytes off. The block is
  padded so the `e9` part starts 16-aligned, as gen_appbin.py's are.
- **Building it:** each link is a build of its own, the app's own objects
  rebuilt too (`APP_OFFSET` is also a C macro). Assertions disabled
  (`ASSERTIONS_DISABLE`) take the SDK's start-up with them: its
  `assert(xTaskCreate(...))` is compiled out, and nothing runs; `SILENT`
  keeps it. With no NVS partition `esp_mac_init` fails unless NVS is
  stubbed, opens succeeding and reads finding nothing: the MAC then comes
  from the OTP. Kconfig switches, SAE compiled out and that stub: 290 KB.
- **An image that will not load** (a spoilt magic) is tried four times in
  all, counted `5a5a5a01`, `5a5a5a02`, then "reboot to try backup bin":
  in normal mode the other user slot starts, in enhanced mode the fallback
  address.
- **The flag choosing the live parameter copy is its first byte**: 0 names
  the first copy, anything else the second, so an erased flag names the
  second (0xFE000 on 1 MB). A change writes the copy not live, erases the
  flag's sector, then writes the flag word. Its commit point depends on the
  direction. From the second copy to the first (flag 1 to 0) it is the
  flag's first byte written 0: a cut half way through the word, that byte
  already 0, starts the new copy, which is whole by then. From the first to
  the second (0 to 1) it is the erase: the erased flag already names the new
  copy. Both directions were cut (below).
- **A write that ends on a page's end is followed by a program of no bytes**
  at the next address. The RTOS SDK's `spi_flash_program`
  (`components/spi_flash/src/spi_flash.c`) programs what remains after the
  whole pages without asking whether anything does. So the emulator's flash
  journal has, after the flag's sector, the flash's last, a line at the flash's
  very end: `program 0x400000 0` on 4 MB, `program 0x100000 0` on 1 MB. It is the
  installer's, and writes nothing. A real flash chip takes a page program with no data
  after its address for no program at all (inferred, not tried).
- **Tasmota's shape:** from 0xA6000, `tasmota.bin` 16.0.0 (full) written
  from 0x2000 on, then its 0x1000 sector, then sector 0 with its first 8
  bytes last: eboot starts Tasmota, which takes the OTP's MAC. From user2
  the full image cannot be written so: it reaches 0xA2DB0, over user2.
  `tasmota-lite.bin` 16.0.0 (519,376 B, to 0x7ECD0) can, the same way, with
  only boot.bin's normal mode under it: the route for a boot.bin not known.
- **eboot's copy rewrites sector 0 first.** Tasmota's own update ends in
  one: it stages the new image, leaves eboot a command in RTC memory (copy
  it to 0x0, Arduino's `eboot_command.h`) and restarts. eboot then erases
  and writes each sector from 0x0 up, its own first, prints `@cp:0` and
  starts what it copied, inflating a `.bin.gz` as it goes. Tasmota lite
  16.0.0 updated itself so to `tasmota.bin.gz` 16.0.0 from the router
  (`Upgrade 1`): staged from 0x88000 to 0xFA8A0, the journal shows sector 0
  erased and written before any other, and the full build started, the
  flash then equal to `tasmota.bin`. A way back from Tasmota through its
  own update therefore has a window from its start: a power cut takes the
  command with RTC memory, and what is left until the copy ends starts
  nothing.
- **Tasmota's power-cycle counter lies in that staging area.** Its flash
  map (`tasmota/tasmota_support/settings.ino`, "Next 32k is overwritten by
  OTA") puts the counter at `SETTINGS_LOCATION - CFG_ROTATES`, 0xF3000 on
  1 MB, below its settings, and an update can be staged across it:
  `Upgrade` stages down from the last of them (0xFB000), so always across
  it, a web upload up from the running app's end ([room for an update](#room-for-an-update-of-tasmota-esp8266)). A boot it counts writes 4 bytes there as it starts, and at
  `POWER_CYCLE_TIME` (8 s, `tasmota/include/tasmota.h` line 216) of uptime
  `UpdateQuickPowerCycle(false)` (settings.ino line 240, called from
  `support_tasmota.ino` line 1136) erases the sector. Once an update has
  succeeded, Tasmota restarts into eboot's copy only some 4 s later
  (`restart_flag = 5`, support_tasmota.ino line 1533). An update whose
  staging has passed 0xF3000 when the erase comes, before that restart,
  loses that sector of its image, and eboot copies the damage over the app.
  Seen in the emulator: lite 16.0.0 updating to minimal as Wi-Fi joined,
  about 4 s after boot, lost 0x54000 to 0x55000 of the image; the minimal
  build stopped at its first instructions. That run's logs were not kept.
  Started 30 s after boot, the update was whole. The rule is in
  `tools/espressif/esp8266_tasmota.py`: `update_wait` says how long to wait
  by the uptime Tasmota reports, and L2 and W2 wait so
  (`own_update.until_update_safe`). Tasmota itself does not wait, in 16.0.0 or in its
  development branch (66adc85b, 27 November 2026), where `Upgrade` goes
  ahead whatever the uptime; `SetOption65 1`, which turns the counter off,
  avoids it too. Not reported upstream yet. To reproduce on a 1 MB device
  on Tasmota lite: serve `tasmota-minimal.bin` on the local network, then
  `Backlog OtaUrl http://SERVER/tasmota-minimal.bin; Rule1 ON
  Wifi#Connected DO Upgrade 1 ENDON; Rule1 1`, and power the device off and
  on. If the download ends before 8 s of uptime and the restart comes
  after it (a fast local server), the image is damaged; in the emulator the
  device then started nothing.

Power cut at each write ([cut-at](../tools/espressif/emulator/esp8266/README.md#handling-it-while-it-runs)),
then started again:

| Moving | Cut at | What starts |
|---|---|---|
| user2 to user1, flag 1 to 0 | a body block | user2 |
| | the other parameter copy, half written | user2 |
| | the flag sector erased | user2 (the erased flag names the second copy, the old one) |
| | the flag word, half written | user1 (the new copy) |
| user1 to 0xA6000, flag 1 to 0 | a body block | user1 |
| | the other parameter copy | user1 |
| | the flag word, half written | 0xA6000 |
| user1 to 0xA6000, flag 0 to 1 | the other parameter copy, half written | user1 |
| | the flag sector erased | 0xA6000 (the erased flag names the second copy, the new one) |
| | the flag word, half written | 0xA6000 |
| 0xA6000 to Tasmota | 0x1000 erased | 0xA6000 |
| | a body block | 0xA6000 |
| | the 0x1000 sector, half written | 0xA6000 |
| | sector 0 erased | nothing: the brick window |
| | sector 0's body, half written | nothing |
| | sector 0's first 8 bytes, half written | nothing |
| user2 to Tasmota lite | 0x1000 erased | user2 |
| | a body block | user2 |
| | the 0x1000 sector, half written | user2 |
| | sector 0 erased | nothing: the brick window |
| | sector 0's body, half written | nothing |
| | sector 0's first 8 bytes, half written | nothing |
| Tasmota lite to full, eboot's copy to 0x0 | sector 0 erased, its first write | nothing |
| | the 0x1000 sector, half written | nothing: eboot restarts over and over, its command gone |
| Tasmota back to Sonoff, eboot's copy of the installer | sector 0 erased | nothing |
| | the installer's user2 link, a body block | the installer, under eboot, at 0x1000 |
| | sector 0 erased, boot.bin going back | nothing: the brick window |
| | the backup's body, from user2 | the installer in user2 |
| | the last flag word, half written | Sonoff's firmware, whole |
| | power off as the backup's boot parameter is written, Sonoff's app whole | the installer in user2, then Sonoff's firmware; no password left |
| Tasmota back to Sonoff, Sonoff's firmware in user2 | the run's record after boot.bin, half written | Sonoff's firmware, whole; no password left |

Until sector 0, boot.bin still starts the app the parameters name, whatever
is half written at 0x1000: it checks only the image it starts.

The fault suite cuts each write a conversion makes in the same way, each
sequence of writes once, on the first route that makes it - a write one
route's run makes and another's finds right already on a route that makes
it (`CUT_ON`), which the walk holds it to
([testing.md](testing.md#the-esp8266-fault-suite)): the table below is its
own, each row a part and its scenario (`ROUTE:STEP<part>`, each kind of cut
one scenario: `@erased`, `@during`, `@last`). Its addresses come from the
routes' plans and the pinned images; what the routes write besides - Sonoff's
updater at B2, the installer's pins of its own link, the run's record, the
staged uploads and eboot's copies - was read from the flash journals of
fault-free runs in the emulator (December 2026), each route's walked
against the table by the suite's `prep`. "What starts" is what the suite's
runs showed (9 December 2026, one scenario of each kind named); a row "not
run yet" has not been run.

| Moving | Cut at | What starts | Scenario |
|---|---|---|---|
| Sonoff's updater, the installer into user2 | updater-body (during) | not run yet | `sonoff>tasmota:B2updater-body` |
|  | updater-parameters (during): the SDK programs only its parameters' 1180 bytes, from the copy's first byte, where the cut is | not run yet | `sonoff>tasmota:B2updater-parameters` |
|  | updater-flag (erased, during) | not run yet | `sonoff>tasmota:B2updater-flag` |
|  | start_pin-flag (erased, last) | @last (the 4-byte first word, the second change of the flag after the SDK's): PASS | `sonoff>tasmota:B2start_pin-flag` |
| the run's record, as the installer first answers | record (during) | not run yet | `sonoff>tasmota:N1record` |
| the installer from user2 to user1 | user1-wifi (during) | not run yet | `sonoff>tasmota:L1user1-wifi` |
|  | user1_pin-flag (erased, last) | not run yet | `sonoff>tasmota:L1user1_pin-flag` |
|  | user1-erase (erased) | not run yet | `sonoff>tasmota:L1user1-erase` |
|  | user1-user1 (during) | not run yet | `sonoff>tasmota:L1user1-user1` |
|  | user1-user1_head (erased, during) | not run yet | `sonoff>tasmota:L1user1-user1_head` |
| the parameter naming user1 | user1_start-parameter_flag (erased, during, last) | not run yet | `sonoff>tasmota:L1user1_start-parameter_flag` |
| the installer from user1 to its high link | high-erase (erased) | not run yet | `sonoff>tasmota:L1high-erase` |
|  | high-high (during) | not run yet | `sonoff>tasmota:L1high-high` |
|  | high-high_head (erased, during) | not run yet | `sonoff>tasmota:L1high-high_head` |
| the probe's parameter | high_start-parameters (during) | not run yet | `sonoff>tasmota:L1high_start-parameters` |
|  | high_start-parameter_flag (erased, during, last) | @erased (the erased flag names the copy before) and @during (the sector half written, its first word not yet): user1, the installer, and the run converted: PASS | `sonoff>tasmota:L1high_start-parameter_flag` |
| Tasmota from the high link | tasmota_pin-parameters (during) | not run yet | `sonoff>tasmota:W1tasmota_pin-parameters` |
|  | tasmota_pin-flag (erased, last) | not run yet | `sonoff>tasmota:W1tasmota_pin-flag` |
|  | tasmota-erase (erased) | not run yet | `sonoff>tasmota:W1tasmota-erase` |
|  | tasmota-tasmota (during) | not run yet | `sonoff>tasmota:W1tasmota-tasmota` |
|  | tasmota-settings (during) | not run yet | `sonoff>tasmota:W1tasmota-settings` |
|  | tasmota-tasmota_head (erased, during) | not run yet | `sonoff>tasmota:W1tasmota-tasmota_head` |
|  | tasmota-eboot (erased, during, last), in the sector 0 from its erase to its first bytes window | @erased: nothing - bekensim's loader refuses the flash (`invalid ESP image magic`): EXPECTED-BRICK | `sonoff>tasmota:W1tasmota-eboot` |
| ESPHome from the high link | esphome_pin-parameters (during) | not run yet | `sonoff>esphome:I1esphome_pin-parameters` |
|  | esphome_pin-flag (erased, last) | not run yet | `sonoff>esphome:I1esphome_pin-flag` |
|  | esphome-erase (erased) | not run yet | `sonoff>esphome:I1esphome-erase` |
|  | esphome-esphome (during) | not run yet | `sonoff>esphome:I1esphome-esphome` |
|  | esphome-settings (during) | not run yet | `sonoff>esphome:I1esphome-settings` |
|  | esphome-esphome_head (erased, during) | not run yet | `sonoff>esphome:I1esphome-esphome_head` |
|  | esphome-eboot (erased, during, last), in the sector 0 from its erase to its first bytes window | not run yet | `sonoff>esphome:I1esphome-eboot` |
| Tasmota lite from user2 | tasmota_pin-flag (erased, last) | not run yet | `unprobed>tasmota:W1tasmota_pin-flag` |
|  | tasmota-erase (erased) | not run yet | `unprobed>tasmota:W1tasmota-erase` |
|  | tasmota-tasmota (during) | not run yet | `unprobed>tasmota:W1tasmota-tasmota` |
|  | tasmota-settings (during) | not run yet | `unprobed>tasmota:W1tasmota-settings` |
|  | tasmota-tasmota_head (erased, during) | not run yet | `unprobed>tasmota:W1tasmota-tasmota_head` |
|  | tasmota-eboot (erased, during, last), in the sector 0 from its erase to its first bytes window | not run yet | `unprobed>tasmota:W1tasmota-eboot` |
| lite updating itself to the full build | stage (during) | @during: lite again; the run sent the full build again, which did not join the Wi-Fi at first; converted by the next run: PASS | `unprobed>tasmota:W2stage` |
|  | copy-sector0 (erased, during), in the eboot's copy of a staged update window | not run yet | `unprobed>tasmota:W2copy-sector0` |
|  | copy-app (during), in the eboot's copy of a staged update window | not run yet | `unprobed>tasmota:W2copy-app` |
|  | copy-last (during), in the eboot's copy of a staged update window | not run yet | `unprobed>tasmota:W2copy-last` |
| ESPHome from user2 | esphome_pin-flag (erased, last) | not run yet | `unprobed>esphome:I1esphome_pin-flag` |
|  | esphome-erase (erased) | not run yet | `unprobed>esphome:I1esphome-erase` |
|  | esphome-esphome (during) | not run yet | `unprobed>esphome:I1esphome-esphome` |
|  | esphome-settings (during) | not run yet | `unprobed>esphome:I1esphome-settings` |
|  | esphome-esphome_head (erased, during) | not run yet | `unprobed>esphome:I1esphome-esphome_head` |
|  | esphome-eboot (erased, during, last), in the sector 0 from its erase to its first bytes window | not run yet | `unprobed>esphome:I1esphome-eboot` |
| Tasmota taking the installer as its update | stage (during) | @during: Tasmota again, the installer sent again: PASS; kept off (`deviceoff-600`), the run asked for the switch and converted in that run: PASS | `tasmota>sonoff:L2stage` |
|  | copy-sector0 (erased, during), in the eboot's copy of a staged update window | not run yet | `tasmota>sonoff:L2copy-sector0` |
|  | copy-app (during), in the eboot's copy of a staged update window | not run yet | `tasmota>sonoff:L2copy-app` |
|  | copy-last (during), in the eboot's copy of a staged update window | not run yet | `tasmota>sonoff:L2copy-last` |
| back to Sonoff's: the installer to user2, boot.bin back | user2-wifi (during) | not run yet | `tasmota>sonoff:R1user2-wifi` |
|  | user2-erase (erased) | not run yet | `tasmota>sonoff:R1user2-erase` |
|  | user2-user2 (during) | not run yet | `tasmota>sonoff:R1user2-user2` |
|  | user2-user2_head (erased, during) | not run yet | `tasmota>sonoff:R1user2-user2_head` |
|  | user2_start-parameters (during) | not run yet | `tasmota>sonoff:R1user2_start-parameters` |
|  | user2_start-parameter_flag (erased, during, last) | not run yet | `tasmota>sonoff:R1user2_start-parameter_flag` |
|  | boot_bin-boot_bin (erased, during, last), in the sector 0 from its erase to its first bytes window | not run yet | `tasmota>sonoff:R1boot_bin-boot_bin` |
| back to Sonoff's: the backup, its parameter | sonoff-erase (erased) | not run yet | `tasmota>sonoff:R1sonoff-erase` |
|  | sonoff-backup (during) | not run yet | `tasmota>sonoff:R1sonoff-backup` |
|  | sonoff-sonoff_head (erased, during) | not run yet | `tasmota>sonoff:R1sonoff-sonoff_head` |
|  | sonoff_start-parameters (during) | not run yet | `tasmota>sonoff:R1sonoff_start-parameters` |
|  | sonoff_start-parameter_flag (erased, during, last) | not run yet | `tasmota>sonoff:R1sonoff_start-parameter_flag` |
| ESPHome taking the installer as its update | stage (during) | not run yet | `esphome>sonoff:X3stage` |
|  | copy-app (erased, during), in the eboot's copy of a staged update window | @erased: nothing - eboot, its copy's command gone, prints its error over and over: EXPECTED-BRICK | `esphome>sonoff:X3copy-app` |
|  | copy-last (during), in the eboot's copy of a staged update window | not run yet | `esphome>sonoff:X3copy-last` |
| Sonoff's updater, the installer into user1 (Sonoff's firmware in user2) | updater-body (during) | not run yet | `sonoff2>tasmota:B2updater-body` |
|  | updater-parameters (during) | not run yet | `sonoff2>tasmota:B2updater-parameters` |
|  | updater-flag (erased, during) | @erased: PASS | `sonoff2>tasmota:B2updater-flag` |
|  | start_pin-flag (erased, last) | not run yet | `sonoff2>tasmota:B2start_pin-flag` |
| the installer from user1 to its high link, over Sonoff's firmware in user2 | high-wifi (during) | not run yet | `sonoff2>tasmota:L1high-wifi` |
|  | high_pin-flag (erased, last) | not run yet | `sonoff2>tasmota:L1high_pin-flag` |
|  | high-erase (erased) | not run yet | `sonoff2>tasmota:L1high-erase` |
|  | high-high (during) | not run yet | `sonoff2>tasmota:L1high-high` |
|  | high-high_head (erased, during) | not run yet | `sonoff2>tasmota:L1high-high_head` |
| the probe's parameter, the flag the other way | high_start-parameters (during) | not run yet | `sonoff2>tasmota:L1high_start-parameters` |
|  | high_start-parameter_flag (erased, during, last) | not run yet | `sonoff2>tasmota:L1high_start-parameter_flag` |
| the installer from user1 into user2 (option A) | user2-wifi (during) | not run yet | `unprobed2>tasmota:W1user2-wifi` |
|  | user2_pin-flag (erased, last) | not run yet | `unprobed2>tasmota:W1user2_pin-flag` |
|  | user2-erase (erased) | not run yet | `unprobed2>tasmota:W1user2-erase` |
|  | user2-user2 (during) | not run yet | `unprobed2>tasmota:W1user2-user2` |
|  | user2-user2_head (erased, during) | not run yet | `unprobed2>tasmota:W1user2-user2_head` |
|  | user2_start-parameter_flag (erased, during, last) | not run yet | `unprobed2>tasmota:W1user2_start-parameter_flag` |
| back to Sonoff's in user2, in one stage | sonoff-erase (erased) | not run yet | `tasmota2>sonoff:R1sonoff-erase` |
|  | sonoff-backup (during) | not run yet | `tasmota2>sonoff:R1sonoff-backup` |
|  | sonoff-sonoff_head (erased, during) | not run yet | `tasmota2>sonoff:R1sonoff-sonoff_head` |
|  | sonoff_start-parameters (during) | not run yet | `tasmota2>sonoff:R1sonoff_start-parameters` |
|  | sonoff_start-parameter_flag (erased, during, last) | not run yet | `tasmota2>sonoff:R1sonoff_start-parameter_flag` |
|  | boot_bin-boot_bin (erased, during, last), in the sector 0 from its erase to its first bytes window | not run yet | `tasmota2>sonoff:R1boot_bin-boot_bin` |
| back to Sonoff's from a stopped L1, the installer in user1: to user2 first, under boot.bin | user2-erase (erased) | not run yet | `stopped-user1>sonoff:R1user2-erase` |
|  | user2-user2_head (erased, during) | not run yet | `stopped-user1>sonoff:R1user2-user2_head` |
|  | user2_start-parameter_flag (erased, during, last) | not run yet | `stopped-user1>sonoff:R1user2_start-parameter_flag` |
| back to Sonoff's in user1 from the high link, under boot.bin: the pin, the backup, its parameter | sonoff_pin-parameters (during) | not run yet | `stopped-high>sonoff:R1sonoff_pin-parameters` |
|  | sonoff_pin-flag (erased, last) | not run yet | `stopped-high>sonoff:R1sonoff_pin-flag` |
|  | sonoff-erase (erased) | not run yet | `stopped-high>sonoff:R1sonoff-erase` |
|  | sonoff-backup (during) | not run yet | `stopped-high>sonoff:R1sonoff-backup` |
|  | sonoff-sonoff_head (erased, during) | not run yet | `stopped-high>sonoff:R1sonoff-sonoff_head` |
|  | sonoff_start-parameters (during) | not run yet | `stopped-high>sonoff:R1sonoff_start-parameters` |
|  | sonoff_start-parameter_flag (erased, during, last) | not run yet | `stopped-high>sonoff:R1sonoff_start-parameter_flag` |
| back to Sonoff's in user2 from user1, under boot.bin: the backup, its parameter | sonoff-erase (erased) | not run yet | `stopped2-user1>sonoff:R1sonoff-erase` |
|  | sonoff-backup (during) | not run yet | `stopped2-user1>sonoff:R1sonoff-backup` |
|  | sonoff-sonoff_head (erased, during) | not run yet | `stopped2-user1>sonoff:R1sonoff-sonoff_head` |
|  | sonoff_start-parameter_flag (erased, during, last) | not run yet | `stopped2-user1>sonoff:R1sonoff_start-parameter_flag` |
| back to Sonoff's in user2 from the high link: to user1 first, the pin, under boot.bin | user1_pin-parameters (during) | not run yet | `stopped2-high>sonoff:R1user1_pin-parameters` |
|  | user1_pin-flag (erased, last) | not run yet | `stopped2-high>sonoff:R1user1_pin-flag` |
|  | user1-erase (erased) | not run yet | `stopped2-high>sonoff:R1user1-erase` |
|  | user1-user1_head (erased, during) | not run yet | `stopped2-high>sonoff:R1user1-user1_head` |
|  | user1_start-parameters (during) | not run yet | `stopped2-high>sonoff:R1user1_start-parameters` |
|  | user1_start-parameter_flag (erased, during, last) | not run yet | `stopped2-high>sonoff:R1user1_start-parameter_flag` |
|  | sonoff_start-parameters (during), Sonoff's parameter after the backup: written here, the copy already right on `stopped2-user1>sonoff` (its journal: the flag alone) | not run yet | `stopped2-high>sonoff:R1sonoff_start-parameters` |
| back to Sonoff's in user2 from user2: to user1 first, under boot.bin | user1-erase (erased) | not run yet | `stopped2-user2>sonoff:R1user1-erase` |
|  | user1-user1_head (erased, during) | not run yet | `stopped2-user2>sonoff:R1user1-user1_head` |
|  | user1_start-parameter_flag (erased, during, last) | not run yet | `stopped2-user2>sonoff:R1user1_start-parameter_flag` |
| back from W1 written and never restarted, the installer at the high link: boot.bin first | boot_bin-boot_bin (erased, during, last), in the sector 0 from its erase to its first bytes window | not run yet | `written-high>sonoff:R1boot_bin-boot_bin` |
| back from W1 written and never restarted, the installer in user2: boot.bin first | boot_bin-boot_bin (erased, during, last), in the sector 0 from its erase to its first bytes window | not run yet | `written-user2>sonoff:R1boot_bin-boot_bin` |

### Back to Sonoff's firmware from where a stopped run left the installer (ESP8266)

A conversion stopped in or after L1, W1 or I1 leaves the installer running
over a flash whose Sonoff firmware is written over, in one of a handful of
layouts. The way back (R1, `tools/autoflash/routes/esp8266/sonoff.py`)
takes nothing from the run or the route: it reads, each time, before it
plans, the installer's `/info` (the loader in sector 0, the link it runs
from and its own image, its fallback slot), the SDK's parameters (what the
live boot parameter starts, `esp8266_boot.chosen`), and of what is written
back the slot Sonoff's firmware goes into. One function of those
(`back_stages`) says what is written, and refuses any layout it does not
list, nothing written.

First, where the installer names a fallback slot - sector 0 boot.bin, the
live parameter starting a slot other than its own that holds a whole `ea`
image, CRC checked, that is not the installer (`work_out` in
`layout_esp8266.c`) - Sonoff's firmware is whole and what starts next:
R1 only restarts into it, nothing written, no backup needed. That is
also R1 stopped between writing boot.bin or its boot parameter back and
its restart.

Otherwise one rule: where the installer's own image overlaps the slot
Sonoff's firmware goes into, it moves to the other user link first (its
link, the parameter naming it in normal mode, the restart into it), then
writes.

| Loader | Installer at | Sonoff's into | Left by | What R1 writes |
|---|---|---|---|---|
| boot.bin | user2 | user1 | option A: W1 or I1 part written | the backup into user1, then the parameter |
| boot.bin | the high link | user1 | L1 done, or W1 or I1 part written | the backup into user1 from the high link (all but the link to the record), then the parameter |
| boot.bin | user1 | user2 | Sonoff's in user2: L1's high link begun | the backup into user2, then the parameter |
| boot.bin | user1 | user1 | L1's first move done | a move to user2, then as the first row |
| boot.bin | user2 | user2 | Sonoff's in user2, option A: W1's move into user2 | a move to user1, then as the third row |
| boot.bin | the high link | user2 | Sonoff's in user2: L1 done | a move to user1, then as the third row |
| eboot | 0x1000 | user1 | the way back's own (L2, X3) | a move to user2, boot.bin back before its restart, then the backup and the parameter |
| eboot | 0x1000 | user2 | the way back's own | the backup, the parameter, boot.bin last |
| eboot | user2 or the high link | either | W1 or I1 done to sector 0, the restart never made | with the backup: boot.bin back first, then as under boot.bin from that link; with none, nothing |

A move never overlaps the link it is made from: the user links are at most
`LINK_MOST` long and the high link starts past user1's, so a move into user2
is made from user1 alone. Under boot.bin sector 0 is never written: it is
the device's own boot.bin already. With no backup on this computer, what is
put together in its place carries Espressif's boot.bin 1.7, left unwritten
there too, and the boot parameter made live is the device's own, set to
user1 in normal mode (`esp8266_boot.normal`, as a readout sets it), not the
1.7 form. Under eboot away from 0x1000, boot.bin goes back first only where
the live parameter names the link the installer runs from (it pinned itself
there before W1 or I1 wrote, and the backup's boot.bin is the one that
started it there); after that one write boot.bin starts the installer again,
whatever is cut next. With no backup there, nothing is written: the
installer is restarted into the firmware W1 or I1 wrote whole, and the way
back then goes from that firmware, as from any converted device (the
maintainer's choice: Espressif's 1.7 was never seen to start that link).

The brick windows, by layout:

- **Under boot.bin: none**, backup or not. Each move writes a link
  complete last, then the parameter (`esp8266_selecting`: the copy not
  live, whole, then the flag, its first word last); the restore writes
  Sonoff's app's first sector last, then the parameter the same way;
  before its first write over what is not its own, the installer pins its
  own link as the next start. A cut anywhere starts the installer again,
  or, once the parameter names it, Sonoff's firmware whole.
- **Under eboot at 0x1000**: the way back's own two, eboot's copy at L2 or
  X3 and boot.bin in R1.
- **Under eboot at user2 or the high link, with the backup: one**, boot.bin
  over eboot, one sector, its first bytes last. Sonoff's firmware needs
  boot.bin in sector 0; the other way - restart into the written firmware
  and go back from it - costs two, one of them eboot's copy of a whole
  upload.

Before this, R1's one layout test let through the installer at its high
link with Sonoff's firmware to go into user2: the restore would have left
the installer's own image out of the middle of Sonoff's app, as
`esp8266_restore` checks only the app's first sector. No route reached it
until the route from the installer; it is now a move to user1 first.

## Probing an unknown boot.bin (ESP8266)

A Sonoff whose boot.bin is not Sonoff's boot_v1.7 gets option A, which writes
no boot parameter. The probe can let it take C1 instead: one parameter that,
read in enhanced mode, starts the helper's high link, falling back to the
helper's own, and read in normal mode names the helper's own slot
(`tools/espressif/esp8266_boot.py`, `probe`). Whichever link comes up says
which mode the boot.bin read (`probe_outcome`).

Every boot.bin in Espressif's two SDK repositories on GitHub,
ESP8266_NONOS_SDK and ESP8266_RTOS_SDK, was run in the emulator on the S26R2's
flash, with the throw-away apps of the section above: boot_v1.2, 1.6 and 1.7
from ESP8266_NONOS_SDK (commit 90c641efe), 1.3(b3), 1.4(b1) and 1.5 from
ESP8266_RTOS_SDK (commits ec75c85f9, 7824323c0, dba89f9ab), fetched at run
time. Earlier SDKs' downloads (boot_v1.1, and builds of 1.2 and later that
differ from these) were not tried: the probe's gate, which knows each
image tried by its hash, keeps them out. Sonoff's boot.bin is the published 1.7. Each parameter carried
the boot.bin's own version number: a boot.bin from 1.3 to 1.6 that finds
another rewrites the parameter to its own version and user1 before it starts
anything.

| boot.bin (the version it prints) | Normal mode | User1 broken | Enhanced mode | Its start broken | The probe |
|---|---|---|---|---|---|
| 1.2 | user1, user2 | nothing starts | refused: "error user bin flag" | - | refused, nothing starts |
| 1.3(b3) | user1, user2 | "backup boot failed", nothing starts | 0xA6000 | the fallback | enhanced, from user1 and user2 |
| 1.4(b1) | user1, user2 | "backup boot failed", nothing starts | 0xA6000 | the fallback | enhanced, from user1 and user2 |
| 1.5 | user1, user2 | user2 | 0xA6000 | the fallback | enhanced, from user1 and user2 |
| 1.6 | user1, user2 | user2 | 0xA6000 | the fallback | enhanced, from user1 and user2 |
| 1.7(5d6f877) | user1, user2 | user2, after four tries | 0xA6000 | the fallback, after four tries | enhanced, from user1 and user2 |

boot_v1.2 keeps the slot in the parameter's whole low nibble (0 user1, 1
user2) and refuses anything else, the probe's enhanced bit included, so on
it the probe starts nothing. The probe therefore runs only on a boot.bin
whose version string is one in this table but 1.2 and whose sector 0 is the
image tried (by its hash, the header's flash settings left out), on a 1 MB
flash (size map 2, the one layout tried), with a parameter of its own
version (`PROBE_TESTED`, `start_plan`); any other, or none readable, gets
option A.

Sonoff's boot.bin ends well inside its sector: on the S26R2's public dump
sector 0's last bytes, `0xFF0` to `0xFFF`, are `0xFF`, padding the image
does not reach. The emulator's test flash with its last byte made `0x00`
(`flash.py --unprobed`) is a boot.bin the probe was not run on, its hash
none in `PROBE_TESTED` (`start_plan` gives option A), and it starts Sonoff's
3.8.2 from user1 as before, which comes online at its stub (seen 9 December
2026).

## Reading a network's security on the ESP8266

The ESP8266 helper (`firmware/helper/esp8266/`) says what the home network
asks for from what its access points advertise. Two ways were tried in the
ESP8266 emulator, on ESP8266_RTOS_SDK v3.4, against an access point
advertising WPA2, mixed (WPA2 and WPA3) and WPA3 alone:

- **The SDK's scan** (`wifi_ap_record_t.authmode`) tells WPA3 apart only when
  SAE is built in. With `CONFIG_ESP8266_WIFI_ENABLE_WPA3_SAE=n`, as the
  helper is built, it reported `WIFI_AUTH_WPA2_PSK` for all three. With SAE
  built in it reported `WIFI_AUTH_WPA2_PSK`, `WIFI_AUTH_WPA2_WPA3_PSK` and
  `WIFI_AUTH_WPA3_PSK`, but the image was 67 KB larger (361,648 bytes
  against 294,784): the high link would start at 0x9D000, below full
  Tasmota's end.
- **The beacon's RSN element**, heard in promiscuous mode, reads all three,
  and open, apart. The SDK passes a promiscuous callback at most 112 bytes
  of a frame (`wifi_promiscuous_pkt_t`). In the order the standard gives a
  beacon's elements, the RSN element follows the name, the rates, the
  channel, the TIM, the country, the ERP and the extended rates; with the
  smallest of each, it ends 96 bytes plus the name's length into the frame
  for WPA2 or WPA3 alone, 100 plus it for WPA2/WPA3. It is whole for a name
  of up to 16 or 12 characters, and less where a router sends more before
  it. The emulator's access point sends the elements a router does, a
  country among them ([patch 0022](../tools/bekensim/patches/0022-wifi-ap-security-kinds.patch)):
  named `home-wifi`, its WPA2 and mixed frames are 161 and 165 bytes, the
  RSN element at byte 83 and whole; named with 30 characters, the RSN
  element is at byte 104 and cut
  ([its README](../tools/espressif/emulator/esp8266/README.md#known-gaps)).

So the helper reads the RSN element, and one cut short is unknown. On the
ESP8266 that is safe: the helper joins with what the finals join with
(WPA2-PSK at most, no SAE, no protected management frames), so its having
joined proves the final can, and the reading only gives the reason
(`firmware/helper/esp8266/README.md`).

## What a backup logs

`tools/espressif/device_facts.py` logs the chip and its revision, secure boot,
flash encryption, the flash size, the partition table (an entry's flags too
where any are set, as on the BASICR4's `esp_secure_cert`, flagged encrypted),
and each app's version, ESP-IDF and firmware name, on screen too when the
table is not a known one. A classic ESP32's eFuse file cannot tell revision 2
from 3, so from the file alone it logs "at least".

The run also asks the installer's `GET /info` once, logging the exact chip
revision in place of "at least", then `Installer says` lines with the chip and
its cores, whether its flash is embedded, the flash chip's JEDEC id and real
size, the running and fallback slots, PSRAM, and input pin levels; an installer
before 4.4.5, or one that does not answer, costs the run only these lines. Two
have limits:

- **PSRAM.** The fuses say whether PSRAM is in the chip's package. A separate
  PSRAM chip is not looked for, as that would drive pins a board without one
  may use for something else, so "no" does not mean the device has none. An
  ESP32-C3 cannot have any.
- **Pin levels** are read from the chip's input registers, changing nothing.
  Pins whose input is off (`gpio input off`) read 0 whatever is on them, so
  they are named, not read; the flash chip's pins (6 to 11 on a classic ESP32,
  12 to 17 on an ESP32-C3) are left out. A level is a moment's snapshot in the
  installer, with the board's own pull-ups and whatever the stock firmware left
  behind, not a pin map.

In the emulator the answer comes back whole, but QEMU has no pads or revision
register: every pin's input is off, leaving `gpio levels` empty, and a classic
ESP32 says revision 0.0. A real chip's answer has not been seen.

## Tools and methods

- **The emulator**: [emulator.md](emulator.md).
- **Scripts**: those in [`tools/espressif/`](../tools/espressif/README.md),
  each described there, and in `tools/ewelink/`: `firmware_name.py`
  ([above](#learning-the-firmware-name)), the stub's `stub_cloud/firmware.py`
  ([above](#the-update-path)) and `firmware_findings.py` (what Sonoff's
  firmware says of its hardware, a detector each).
- **Reading an update file's code**, as the BASICR4's was: strip the 100-byte
  wrapper, split the ESP image into its segments (load address and bytes), make
  each an ELF with `riscv32-esp-elf-objcopy -I binary -O
  elf32-littleriscv -B riscv --rename-section .data=.text,code,alloc,load,contents`,
  then disassemble it with `riscv32-esp-elf-objdump -d --adjust-vma=<its address>`.
  The DROM segment (`0x3c...`) holds the strings, naming each `lui`/`addi`
  pair's address. An aborting `ESP_ERROR_CHECK` names its file, line and
  function; the line, in `a2` of its call to `_esp_error_check_failed`, finds
  the call. The table's place is the constant `load_partitions` adds after
  `spi_flash_mmap(0, 0x1000, ...)` (`lui a5,0x8` or `0xc`), and the app
  description (the first segment's start) gives the ESP-IDF version.
  PlatformIO's toolchain (`~/.platformio/packages/toolchain-riscv32-esp`) has
  both tools.
- **Reading an ESP8266 app's code**, as the Dual R2's 3.8.2 was: split the
  `ea` image into its IROM part, loaded at `0x40201010` for user1, and the
  `e9` image after it, whose segments `esp8266_image.parse` reads; then
  disassemble each as raw bytes with an Xtensa objdump at its load address
  (`objdump -D -b binary -m xtensa --adjust-vma=0x40201010`, from
  PlatformIO's `toolchain-xtensa-esp-elf`). A pin's set-up writes its
  IO_MUX register (`0x600008xx`), then `gpio_output_set` with its bit.
- **Watching a running emulated device** with gdb, not restarting it
  ([the emulator's README](../tools/espressif/emulator/README.md#debugging)).
- **Finding why an ESP8266 firmware loops at start**, as the
  [chip seal](#the-chip-seal-esp8266) was found: boot it in the ESP8266
  emulator with `EMU_MAX_INSNS` set, find the last thing it prints,
  disassemble from there to what it reads next, and give that address to
  bekensim's `--trace-pc` (`esp8266-emu.sh run FLASH --trace-pc 0x402307fe`),
  which says when the firmware gets there.

## Questions still open

- What the M5 waits for after `factory?`. Neither input pin levels nor
  eWeLink's model number for it (160 to 162) moved it, and the only whole M5
  dump published is the encrypted Matter one ([above](#locked-devices)), with
  nothing to compare.
- Whether the real eWeLink accepts a device whose identity was
  [rebuilt from its account record](#a-devices-identity-and-stores).
- Whether a real device's identity is what its account record rebuilds, on
  each model, and whether an ais SDK device's factory record can be rebuilt
  at all: the [identity check](#a-devices-identity-and-stores) gathers it,
  model by model.
- How a Dual R3 out of the box is set to
  [relay mode](#the-dual-r3s-work-mode), and what its work mode 3 is.
- What GPIO3, the BASICR4's [temperature input](#sonoffs-ais-sdk), is wired to.
- What a real chip's installer answers to `GET /info`
  ([what a backup logs](#what-a-backup-logs)).
- Where a ZBBridge keeps its Wi-Fi, id and key, which boot.bin it has, and
  whether its updater leaves the radio alone for a record of the same version,
  as [its code reads](#the-zbbridges-file-and-updater).
- Whether the MINI ONE PM's update is encrypted or only compressed, and so
  whether the device is [locked](#locked-devices).
