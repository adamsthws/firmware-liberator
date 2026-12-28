# Plan: inching on the Beken devices (fw-liberator-o97)

Planned against `main` at 5f3584bec, on 28 December 2026. Nothing was committed or
pushed. Paths are relative to the repository. What was tried was tried in the Beken
emulator on a test machine: on the public S61s dump, and on test copies rebuilt
from it and each device's update file (`rebuild_dump.py`). No real device and no
received readout was looked at, and every identifier below is made up.

How sure each finding is, is said by one of three words:

- **Tried**: done in the emulator for this plan, the result seen.
- **Read**: read from code, or from the public S61s dump (another person's
  device, published, which `emulator_check.S61_DUMP` pins).
- **Inferred**: neither; the reason is given.

The kinds are `sonoff-s61`, `sonoff-basic-1gs`, `sonoff-ws01tpf-e` and
`sonoff-ws01tpe-e`. Each has one relay, so interlock does not apply and is left
out. No device is added.

## Verdict

It can be carried, both ways, to OpenBeken and to ESPHome, and the design is small.

- **Sonoff's side holds no surprise.** All four firmwares tried keep inching in
  one place, in clear, as JSON: the EasyFlash value `outlet&conf`, under `pulses`.
  Each does it either way, 0.5 s to 86,399.5 s in steps of 0.5 s. The Basic Gen5's
  does too, which nothing had confirmed.
- **As the power returns the time starts whole**, as on the ESP32 kinds, not as
  on most ESP8266 builds: the relay is put as its power-on state says, and the
  time then runs.
- **The reader exists already.** `ef40.live` gives the value the firmware itself
  would find, a save cut at any of its writes included: at each of the 13 writes
  of a save on three of the firmwares and at 11 of them on the fourth, the reader
  and the firmware said the same.
- **ESPHome needs no new file.** The ESP32's `inching.yaml` builds and runs on a
  Beken as it is: its preferences have 32 KB of their own, so the packed store is
  not needed. The S61's image grows by 1,536 bytes.
- **OpenBeken needs no new image.** It has no setting for this, but its own
  commands do it, kept in its startup command, which is empty on every OpenBeken
  the tool installs and can be set and read back over the network.
- **Less than expected**: no new firmware code, no change to the installer, no
  new store, and three ESPHome images rebuilt. One new module of about 40 lines
  reads the backup.

## 1. Findings

### 1.1 The kinds, and each firmware version there is a file of

| Kind | Firmware name | Version | Run as | Inching |
|---|---|---|---|---|
| S61 | `FWSW-01-S61-BK7238` | 1.0.2 | the public dump itself | **tried**: either way |
| S61 | the same | 1.1.0 | rebuilt from its public update file | **tried**: either way |
| Basic Gen5 | `FWSW-01-BASICR5-BK7238` | 1.0.4 | rebuilt from its public update file | **tried**: either way |
| Orb Socket Type F | `FWSW-01-WS01-BK7238` | 1.0.4 | rebuilt from its update file, which is not published | **tried**: either way |
| Orb Socket Type E | not seen | not seen | - | **inferred** from the Type F's, whose firmware it is taken to run (`devices/sonoff-ws01tpe-e/research.md`) |

The rebuilt copies run on the S61's bootloader and settings, so each shows what
its firmware does, not what a real device's store holds.

Real devices have reported versions that no file was found of: an S61's 1.0.3 and
1.0.8, a Basic Gen5's 1.0.0 and 1.0.2 (their pages). Those were not tried.

### 1.2 What it takes

Set through the stub as the app sets it, `{"pulses": [{"outlet": 0, "pulse": "on",
"switch": "off", "width": 3000}]}`. **Tried on all four**, with the same answer to
each of 29 sets of params on each:

| Sent | Answer | Kept |
|---|---|---|
| `width` 500, 1000, 3000, 3,599,500, 3,600,000, 3,600,500, 86,399,500 | error 0 | as sent |
| `width` 250, 0, 1234, 700, -500, 86,400,000, 86,400,500, 4,294,967,296 | error 400 | what was there before |
| `width` 1500.5 | error 0 | 1500 |
| `width` `"3000"`, as text | error 0 | 3000 |
| no `switch` | error 400 | what was there before |
| `switch` `"on"` | error 0 | `"switch":"on"` |
| `switch` another word (`"sideways"`) | error 0 | `"switch":"off"` |
| `pulse` `"off"`, `switch` `"on"` | error 0 | `"pulse":"off"`, `"switch":"off"`, the width sent: clearing it puts the way back |
| `pulse` another word (`"maybe"`) | error 0 | `"pulse":"off"` |
| `outlet` 1 | error 400 | what was there before |
| `pulses` an empty list | error 0 | `"pulse":"off"`, `"switch":"off"`, `"width":0` |
| `pulse` and `pulseWidth`, `pulseConfig`, `lock` (other firmwares' names) | no answer in 6 s | what was there before |

So: 500 to 86,399,500 ms, a whole number of 500 ms. These are the limits of the
ESP32 kinds on Sonoff's ais SDK (`inching.FORMS["ais"]`), but 700 is refused here
where that takes it as 500.

### 1.3 What it does

**Tried on all four**, the relay's pin polled about 25 times a second (the times
below are good to about 0.1 s). On the Basic Gen5's Sonoff firmware the pin that
tells is P24, not P26 ([1.9](#19-found-on-the-way)).

| Set | Done | Seen |
|---|---|---|
| none | switched on over the network | stays on |
| 3 s to go off | switched on over the network | off 3.0 s after it came on |
| the same | switched off | stays off |
| the same | its button | on, off 3.0 s later |
| 6 s to go off | on, told to come on again about 2.5 s later | off 8.5 to 9.0 s after it first came on, about 6 s after it was told again: **the time starts again** |
| 6 s to go off | on, button (off) 1.5 s later, button again (on) | off 6.0 s after the last press |
| none, relay on | set to 3 s to go off | off 3.4 s after the setting was sent |
| 3 s to come on | switched off over the network | on 3.0 s after it went off |
| the same | switched on | stays on |
| the same | off by its button | on 3.0 s later |
| none, relay off | set to 3 s to come on | on 3.3 s after the setting was sent |
| 5 s to come on, running | cleared 2 s in | stays off |

The first press of the button after a start was not counted, on the S61's two
versions and the Orb Socket's, as the Orb Socket's page says; the Basic Gen5's
was not looked at for it.

### 1.4 As the power returns

**Tried on all four**, each of the twelve cases below, the time set to 20 s. Seconds are
since the chip started; Sonoff's firmware puts the relay as its power-on state
says about 1.5 s in.

| Power-on state | Relay at the cut | No inching | 20 s to go off | 20 s to come on |
|---|---|---|---|---|
| off | on | off | off | off, on at 21.7 s |
| on | off | on at 1.5 s | on at 1.5 s, off at 21.7 s | on at 1.5 s |
| as it was (`stay`) | on | on at 1.5 s | on at 1.5 s, off at 21.8 s | on at 1.5 s |
| as it was | off | off | off | off, on at 21.8 s |

So the relay is first put as its power-on state says, and inching then acts on
where that leaves it, its time whole. This is what the ESP32 kinds do
(`docs/espressif-research.md`, "Inching") and what Tasmota, this project's ESPHome
and OpenBeken (1.6) do. It is not what most ESP8266 builds do. Nothing differed
between the four.

### 1.5 What is stored, and which copy the firmware takes

**Where** (read on the public dump, tried on all four): the app store, EasyFlash
V4, in the table's `NVS` partition (`scrub.STORE`), key `outlet&conf`, a JSON
value in clear of 157 or 158 bytes:

```
{"configure":[{"outlet":0,"startup":"off","enableDelay":0,"width":35000}],"pulses":[{"outlet":0,"pulse":"off","switch":"off","width":500}],"offBrightness":50}
```

- `pulse` is whether it is on, `switch` what the relay goes to by itself, `width`
  the time in ms. None ever set is `off`, `off`, 500, which the firmware writes
  itself (tried: with the key taken out of the store, it wrote that as it
  started).
- **No other key changes** as inching is set (tried: the store's values compared
  before and after the 29 sets of 1.2).
- **It is saved at once**, each change one EasyFlash save.
- The relay's last state is another key, `outlet&info`.

**One save's writes** (tried; the emulator's journal of the flash, which is
programmed in pages of 32 bytes). EasyFlash never changes a value in place: it
appends a node and marks the one before. A node is 8 status bytes, a 20-byte
header, the name and the value. The writes of one save of `outlet&conf`, in
order:

1. the old node marked "being replaced" (one status byte);
2. the new node marked "begun";
3. its header, its name, its value (10 or 11 programs of a page);
4. the new node marked "written";
5. the old node marked "deleted".

That is 13 programs. This is the order of EasyFlash's public source (`set_env`,
`create_env_blob`, `del_env` in `ef_env.c`), and a model of it gave the pages of
every save watched.

**Which copy is the newest.** The firmware takes the node marked "written". With
none, it takes one marked "being replaced", and writes it out again as it starts
(EasyFlash's `check_and_recovery_env_cb` and `move_env`, read). `ef40.live` does
the same, and is what `scrub.py` and the ESPHome configs' `ef40.h` already go by.

**The power cut at each write of a save** (tried), by the control port's `cut-at
program:ADDRESS:N`, a program cut half way. The flash as each cut left it was
read with `ef40.live`, then the firmware started from it and what it reported was
held against that:

| Firmware | Cuts that came | The setting before | The new one | The reader and the firmware |
|---|---|---|---|---|
| S61 1.0.2 | 11 of the 13 writes | after ten of them | after the last | the same, 11 of 11 |
| S61 1.1.0 | 13 | after writes 1 to 11 | after 12 and 13 | the same, 13 of 13 |
| Basic Gen5 1.0.4 | 13 | after writes 1 to 12 | after 13 | the same, 13 of 13 |
| Orb Socket 1.0.4 | 13 | after writes 1 to 11 | after 12 and 13 | the same, 13 of 13 |

Before the new node is marked "written" the firmware has the setting before; from
then on the new one. A cut at write 12, the mark itself, left it written or not
by where in its page the mark lay, as the emulator writes the first half of a
program it cuts; the reader and the firmware went the same way each time. No cut
left a half-written value that either took. On the S61's 1.0.2 two writes were
not cut: the trial's first form placed them a few bytes off, and those cuts never
came.

**What the firmware makes of a value no app sends** (tried on the Basic Gen5's
1.0.4 and the S61's 1.0.2, alike, the value written into a copy of the store by hand,
`ef40.build`, and the firmware started on it):

| Written as `pulses` | The firmware reported | Switched on, the relay |
|---|---|---|
| no `outlet&conf` at all; a value that is not JSON; one cut short | `off`, `off`, 500, and wrote a whole value of its own | stays on |
| no `pulses` in the value | `off`, `off`, 500, and wrote it | stays on |
| an empty list | `off`, `off`, 0 | stays on |
| `outlet` 1 alone | `off`, `off`, 0 | stays on |
| `pulse` `"maybe"` | `off`, `off`, 3000 | stays on |
| `width` 1234 | `on`, `off`, 1234 | off 1.2 s later |
| `width` 0 | `on`, `off`, 0 | off at once |
| no `width` | `on`, `off`, 0 | off at once |
| `width` 86,400,000 | `on`, `off`, 86,400,000 | on for as long as it was watched |
| `width` `"3000"`, as text | `on`, `off`, 3000 | off 3.0 s later |
| `switch` `"sideways"` | `on`, `off`, 3000 | off 3.0 s later |
| no `switch` | `on`, `on`, 3000 | came on by itself as it started |

So the firmware checks a value as the app sends it, not as it reads it back: what
is in the store, it acts on. A time that is no whole number of 500 ms, or 0, can
only be there if something other than the app wrote it.

**The firmware's own code for this was not read.** The five functions that name
`pulses` were found in the S61's 1.0.2 (their literal pools are at `0x3a530`,
`0x3a870`, `0x3acfc`, `0x3b0b8` and `0x3b994` of the app), but not read through:
EasyFlash's messages are compiled out, so its functions cannot be found by what
they say, and its limits on the time are not in the code as plain numbers. What
stands in for it: the store's format, which is EasyFlash V4's as its public
source writes it; the order of a save's writes; the 50 cuts above; and the
values written by hand.

**So, for the reader** (2.1):

- **Could not be read**: no backup, or one whose store holds no `outlet&conf`
  that EasyFlash would find. A device that ran Sonoff's firmware always has one
  (it writes it as it starts), so this is a backup that is not whole.
- **Not understood**: a value that is not this JSON, or whose first outlet's
  `pulse`, `switch` or `width` is not one the firmware writes. Never guessed, even
  where the firmware itself falls back to something.
- **None set**: `pulse` `off`, whatever its width.

### 1.6 OpenBeken

Read in its source at the commit `artifacts/firmware.json` pins (`app_commit`,
release 1.18.320), and **tried** on the S61's image as the tool installs it
(1.18.320-3), converted by the tool from the S61's 1.1.0. The text below was
then given on the Basic Gen5's image (1.18.320-2) and the Orb Socket's
(1.18.320-1) too, each device converted by the tool: switched on over the network
and by its button, each relay went off 3.0 s later.

- **It has no setting for this** (read: no `PulseTime`, no inching, in
  `docs/commands.md` or the source). Its own way is two commands: a change
  handler on the relay's channel that starts a timer
  (`addChangeHandler`, `addRepeatingEventUID`: `cmnds/cmd_eventHandlers.c`,
  `cmd_repeatingEvents.c`). Both are in the tool's image (`ENABLE_OBK_SCRIPTING`
  and the base commands, `obk_config.h`, and tried).
- **Neither is kept by itself**: handlers and timers are in memory. What is kept
  is the **startup command**, 1,568 bytes of its config
  (`mainConfig_t.initCommandLine`), run as a script at each start after the
  channels are put as their start values say (`Main_Init_BeforeDelay_Unsafe`,
  then `Main_Init_AfterDelay_Unsafe`). `autoexec.bat` in its LittleFS is the
  other place; the startup command needs no file system and is read over the
  network.
- **Nothing uses that place today**: the tool's driver sets Wi-Fi, names, pins,
  calibration and the start value, never the startup command, and it was empty
  on the device as converted (tried: `/api/info`'s `startcmd` was `""`).
- **How it is set and read back**: `StartupCommand "TEXT"` on `/api/cmnd`
  (`openbeken.command`) sets it; `/api/info`'s `startcmd` gives it back whole
  (`openbeken.info`). `StartupCommand ""` empties it. All tried.
- **The text** (tried, each line of the table below). For 3 s to go off, on
  channel 1, which is the relay's on all three tables (`relay_channel`):

  ```
  backlog alias autoflash_inching addRepeatingEventUID 3 1 9461 setChannel 1 0; addChangeHandler Channel1 == 1 autoflash_inching; addChangeHandler Channel1 == 0 cancelRepeatingEvent 9461; if $CH1==1 then autoflash_inching
  ```

  The alias is the timer, by an id of its own, so that starting it again ends the
  one before. The first handler starts it as the relay comes on, the second ends
  it as the relay goes off, and the `if` starts it for a relay that is on already
  as OpenBeken starts. To come on instead, 0 and 1 change places. The alias is
  there because a command with spaces cannot be the `if`'s without quotes, and
  quotes cannot be inside `StartupCommand`'s own.
- **An alias cannot be given again, and a handler cannot be taken away**
  (`CMD_CreateAliasHelper` refuses a name in use; there is no command to remove
  one handler: read). So a changed text acts only after a restart. A restart
  asked for with `reboot` took 17 s in the emulator, each of six times.

| Startup command | Done | Seen |
|---|---|---|
| 3 s to go off | switched on over the network (`POWER ON`) | off 3.0 s after it came on |
| the same | on, off 1.3 s later, on again | off 3.0 s after the last: the earlier time did not end it |
| the same | on, told to come on again 1.8 s later | off 3.0 s after it first came on: **the time does not start again** |
| the same | its button | on, off 3.0 s later |
| the same | button three times, 1.7 s apart | off 3.0 s after the last press |
| 20 s to go off | on, the power cut 4 s later | on again as it started (its start value is "as it was"), off 20.3 s after that |
| 0.5 s to go off | switched on | off 0.5 s later |
| 86,399.5 s | switched on | the timer listed with `interval 86399.500000` |
| 3 s to come on | restarted with the relay off | on 3.9 s after it started |
| the same | switched off | on 3.0 s later |
| the same | switched on, then off by its button | stays on; on 3.0 s after the button |
| 10 s to come on | off, the power cut 1 s later | on 10.8 s after it started |
| emptied, restarted | switched on | stays on |

- **Its limits**: any number of seconds from 0.001 up (`MIN_REPEATING_INTERVAL`),
  a `float`, counted down by the time since the last quick tick (read). Half a
  second and 86,399.5 s were taken (tried). How exact a long time is, is not
  known: at 65,536 s and above a `float` cannot hold a step of 25 ms exactly, so
  a time of many hours may run a few percent long (inferred from that arithmetic,
  not tried: it would take a day).
- **Whatever switches the relay starts it** (tried: network, button, the start
  value as the power returns), as the handler is on the channel.
- **It survives a power cut once saved.** The config is saved a moment after a
  change: set and cut 0.3 s later, the text was lost; cut 1.5 s, 4 s and 8 s
  later, kept (tried). A `reboot` saved it each time.
- **An owner's own later settings.** The startup command is one text. If the
  owner has written one, the tool's would replace it. The design does not write
  then (2.3).

### 1.7 ESPHome on a Beken

**Tried**: the S61's `esphome.yaml` with one more line, the ESP32's file as it is:

```yaml
  inching: !include {file: ../shared-esphome/inching.yaml, vars: {relay: relay, name: "Relay", held: "id(overload_held).state"}}
```

built with ESPHome 2026.10.0 on LibreTiny 1.13.0 by `update_firmware.py esphome
2026.10.0 --device sonoff-s61`, and installed by the tool on a device it had
converted to OpenBeken (O1).

- **The image**: 511,120 bytes, where the image without it is 509,584: 1,536
  more, with 906,096 bytes to spare in the download slot. Its sections: 734,856
  bytes of code, 52,316 of data and zeroed memory.
- **The preferences**: FlashDB in a partition of their own, 32,768 bytes at
  `0x3ee000` (`board_flash.kvs`), shared with nothing. With the device's
  settings and the two new ones saved a dozen times, 7,582 bytes of it were not
  blank. An ESP8266's 512 bytes shared with the Sonoff identity are no concern
  here, so **the packed store is not needed**.
- **It does what it does on an ESP32** (all tried):

| Set | Done | Seen |
|---|---|---|
| as it arrives | - | `Relay inching` 0, `Relay inching direction` `Turn off`, read by `inching.esphome_inching` as none |
| 0.3, 0.5, 11.5, 3,599.5, 86,399.5 | read back | each as given |
| 86,400, -1 | read back | refused: what was there before |
| 3 s, `Turn off` | switched on over the network | off 3.0 s later |
| the same | on, told to come on again | off 3.0 s after it first came on |
| the same | its button; and three presses 1.7 s apart | off 3.0 s after the press that brought it on |
| 11.5 s | switched on | off 11.5 s later |
| 0.5 s | switched on | off 0.5 s later |
| 20 s | on, the power cut 4 s later | on again as it started, off 20.0 s after that; the settings kept |
| 3 s, `Turn on` | given with the relay on, then switched off | on 3.0 s later |
| the same | switched on, then off by its button | stays on; on 3.0 s after the button |
| 10 s, `Turn on` | off, the power cut 1 s later | on 10.5 s after it started; the settings kept |
| 40.4 s | the power cut 0.4 s after it was given | kept |

- **The overload comes first** (tried): with `Overload threshold` at 100, the
  emulator's load, and 3 s to come on, the relay switched on went off 7.6 s later
  and stayed off for the 30 s it was watched. With the threshold back at 3,500 it
  came on 3.0 s after it was switched off.

Not tried on a Beken: an update sent while a time runs (the file's `ota:
on_begin`), which is the shared file's own and was tried on the ESP32 kinds.

### 1.8 The moves between OpenBeken and ESPHome

**Both exist and are one step each** (`routes/beken/onward.py`): OpenBeken
fetches ESPHome (O1), ESPHome takes OpenBeken as an update (E1). Each took about
a minute and a half in the emulator, and each was run twice for this plan.

- **Each firmware keeps its own settings while the device is on the other**
  (tried): ESPHome's are at `0x3ee000`, OpenBeken's at `0x3e1000`, and neither
  writes the other's. ESPHome given 4 s, the device moved to OpenBeken and back,
  still had 4 s. OpenBeken given a startup command for 3 s, the device moved to
  ESPHome and back, still had it, though ESPHome's had been turned off
  meanwhile. This is what was seen of Tasmota on the ESP32
  (`docs/espressif-research.md`, "Inching on ESPHome"), and has the same answer:
  a move gives each relay what it had on the firmware it leaves, **none where it
  had none**.
- **Back on Sonoff's firmware** (O2, tried) the device reported the inching it
  had before it was converted: no step of a conversion writes its store.
- **OpenBeken's settings last through Sonoff's firmware too** (tried, on the Orb
  Socket): given the text for 3 s, taken back to Sonoff's firmware by the tool
  and converted again, OpenBeken arrived with that text, though Sonoff's firmware
  had none set. So a device arriving from Sonoff's firmware is given none where
  its backup has none, as `set_up` does already for Tasmota.

### 1.9 Found on the way

- **The Basic Gen5's relay.** Its Sonoff firmware (1.0.4) does not hold P26 high
  while the relay is on. Switched on, it drove P26 high for about 60 ms, drove
  P24 high 30 ms into that, and left P24 high until it was switched off; switched
  off, only P24 fell (tried, the pins polled every 4 ms). The device's page and
  both open firmwares have the relay on P26 alone, from one published template.
  The emulator cannot say what P24 and P26 are wired to: a coil driven hard to
  pull in and then held by a second pin is one reading. This plan does not
  change the device's pins. Step 1 writes down what was seen, and question 7 asks
  what to do about it.
- **The Beken device's flash journal.** `fault_suite.py` keeps
  `flash.journal` beside a cut scenario's log, but `device_bekensim.py` never
  asks bekensim for one (`--flash-journal`), so there is no such file to keep.
  The trials here added the option in their own copy of the tree. Not this
  plan's to fix: a line for the orchestrator.
- **A second conversion reads the first backup.** A backup that exists is not
  taken again, on any chip (`arrived._back_up`, `installer.backup_not_needed`).
  So a device taken back to Sonoff's firmware, given other inching in the app
  and converted again is given what its first backup had. This is so today on
  the ESP32 and ESP8266 kinds. Question 4.

## 2. The design

### 2.1 Reading the backup: `tools/beken/outlet_settings.py`

A new module beside `ef40.py`, as `tools/espressif/ais_records.py` is beside the
NVS reader. One job: what a Beken backup's `outlet&conf` says of inching.

```python
KEY = b"outlet&conf"
LONGEST, STEP = 86_399_500, 500      # ms: what the firmware takes (docs/beken-research.md)

def kept(region: bytes) -> bytes | None:
    """The value EasyFlash would find in the app store of a backup's region;
    None where it has none."""
    return ef40.live(region[:STORE_ENDS]).get(KEY)

def pulse(value: bytes) -> tuple[Any, Any, Any] | None:
    """The first outlet's pulse, switch and width, as they are; None for a
    value that is not this JSON, or has no such outlet."""
```

- `kept` takes the backup's region (`records.BEKEN_REGION`,
  `config-0x3e0000.bin`), and looks only as far as the app store goes in it
  (`STORE_ENDS`, from `ef40.APP_STORE`): Matter's store is further on in the same
  region and is EasyFlash's too. `ef40.live` finds nodes by their mark and
  checksum, so a region that holds no store gives `{}`. In the trials the whole
  region was read, and gave the same.
- `pulse` parses the JSON up to its first NUL and returns the three fields of
  the entry whose `outlet` is 0, as they are. It judges nothing: what a value
  means is `inching.py`'s, where every form's is.
- Nothing else of the value is read. The power-on state beside it (`configure`)
  is not carried today and is not this plan's (question 6).

### 2.2 The tool: `tools/autoflash/inching.py`

It changes little, and everything of 2.3 to 2.6 is in it, laid out as Tasmota's
and ESPHome's are.

- **`FORMS`** gains `"beken"`: `Form(outlet_settings.LONGEST, key=outlet_settings.KEY)`,
  `key` a new field of `Form`, empty on the others, as `shape` is an ESP8266's.
- **`Kind.inching = "beken"`** on the S61, the Basic Gen5 and the Orb Socket. The
  Type E is made from the Type F (`replace`), so it has it too, and nothing uses
  it until that device is converted (question 5).
- **`in_backup`** gains the form's branch: `motor.read_backup(ctx,
  outlet_settings.kept)`, None being `NOT_READ`; then `outlet_settings.pulse`,
  None being `NOT_UNDERSTOOD`; then
  - `pulse` `"off"`: none set, `{}`;
  - `pulse` `"on"` and `switch` `"on"` or `"off"`: `{1: understood(form, width,
    switch == "on")}`, which is `Inching(None)` for a width the app cannot have
    set, said as "relay 1's setting is not understood", as on the ESP32. The
    firmware itself would act on such a width (1.5); the tool does not guess
    that it was meant;
  - anything else: `{1: Inching(None)}`.
  The value is logged as it is kept, as the other forms' are. It holds nothing of
  the owner's but the times.
- **`motor.read_backup`** reads a Beken backup too: `records.BEKEN_BACKUP_BIN`
  where the backup's family is `beken`, `flash.bin` otherwise. The test that says
  a Beken backup gives None (`test_the_backup_is_an_espressif_chips`) is turned
  round.
- **`Firmware`** gains `OPENBEKEN` (2.3), and one field the three firmwares now
  differ in: what is said where the firmware has no place for it (`NO_SETTING`
  today, which is ESPHome's).
- **`MOVES`** gains `"openbeken": "OpenBeken"`, and `run_record.MOVED_FROM`
  `"openbeken": "openbeken"`: without it a run begun from OpenBeken does not know
  what the device came from, and `set_up` would go to the Sonoff backup.
- **`note_running`** gains `"openbeken": openbeken_running`.
- **`set_up_openbeken`** beside `set_up_tasmota` and `set_up_esphome`.

Where it is called, in `routes/beken/arrived.py`, as F4 and I2 call it on the
Espressif routes:

- **K1** (`step_openbeken_check`): `result.update(inching.set_up_openbeken(ctx))`.
- **K2** (`step_esphome_check`): `result.update(inching.set_up_esphome(ctx))`,
  the function the ESP32's I2 calls.

Both steps are tried again by themselves (`RETRY_STEPS`). `set_up` is safe to do
again already: it reads before it gives. On a run from Sonoff's firmware the
backup (B4) is taken before either step. On an update (U1 to U4) neither step
runs, so nothing is given, as on the ESP32.

### 2.3 OpenBeken: its startup command

In `inching.py`, with the text named once:

```python
# OpenBeken has no inching of its own: its startup command has the relay's
# channel start a timer as it is switched, and at each start
# (docs/beken-research.md, "Inching").
OPENBEKEN_TEXT = ("backlog alias autoflash_inching addRepeatingEventUID {seconds:g} 1 {timer} setChannel {channel} {to}; "
                  "addChangeHandler Channel{channel} == {back} autoflash_inching; "
                  "addChangeHandler Channel{channel} == {to} cancelRepeatingEvent {timer}; "
                  "if $CH{channel}=={back} then autoflash_inching")
OPENBEKEN_CHANNEL, OPENBEKEN_TIMER = 1, 9461
```

- `openbeken_text(inching) -> str`: the text, `""` for none.
- `openbeken_inching(text) -> Inching | None`: the reverse, by one regular
  expression made from `OPENBEKEN_TEXT`: `Inching(0)` for an empty text (a blank
  one too), the time and way for the tool's own, None for any other text.
- `openbeken_running(ctx, relay)`: `openbeken.info(host)["startcmd"]` through
  that; None where it does not answer.
- `give_openbeken(ctx, given) -> set[int]`:
  1. read the startup command;
  2. **another text than the tool's: nothing is written**, and the relay is not
     in the set returned, so the end of the run says it was not carried and what
     to add (2.6);
  3. the text wanted there already: done;
  4. else `StartupCommand "TEXT"`, `restart.restart_openbeken`, and the startup
     command read again: `Abort("OpenBeken did not take the time after which a
     relay switches itself back (its startup command); it is safe to do this
     step again")` where it is not the text wanted.
- `OPENBEKEN = Firmware("openbeken", can=always, give=give_openbeken,
  given=lambda width: width, to_set=..., where="in OpenBeken's console, then
  restart it")`. It takes both ways and every time any form has, so `can` turns
  nothing down but a time of 0.

**Why always a restart, and never "run it now"**: a new device could be given the
text and have it run at once (`StartupCommand "TEXT" 1`), with no restart. But a
text that replaces another needs the restart (1.6), so that would be two paths.
The restart is 17 s, comes only to a device that has inching to change, and
reading the text back after it is the proof that it was saved.

**The channel** is 1 on every table. A test holds `OPENBEKEN_CHANNEL` to each
table's `relay_channel`, so a table with another fails it.

**What it leaves alone**: every other setting of OpenBeken's, and a startup
command the owner wrote. The tool never appends to one: joining two scripts
safely is more than this is worth, for an owner who by then knows the startup
command better than the tool does.

### 2.4 ESPHome: the ESP32's file

- `devices/sonoff-s61/esphome.yaml`, `devices/sonoff-ws01tpf-e/esphome.yaml`: the
  line of 1.7, `held: "id(overload_held).state"`.
- `devices/sonoff-basic-1gs/esphome.yaml`: the same with `held: "false"`, as it
  has no meter and no overload.
- `devices/shared-esphome/inching.yaml` is not touched: no ESP32 image changes.
- The three images are rebuilt by `update_firmware.py esphome 2026.10.0 --device
  KEY`, which sets each one's version.
- `give_esphome`, `esphome_running` and the settings' names are the ESP32's, with
  one change: a time from OpenBeken can be any number of milliseconds, and the
  setting's step is 0.1 s. `ESPHOME.given` becomes the longest whole tenth of a
  second not longer, as `TASMOTA.given` is its `PulseTime`, `give_esphome` gives
  that, and a time under a tenth of a second is not carried (`can`). The end of
  the run then says both times, by `said`, as it does for Tasmota.

### 2.5 Moves

As on the ESP32, with OpenBeken in Tasmota's place:

- As a run begins on OpenBeken or ESPHome, `note_running` keeps what the relay
  has there (`NOTED`).
- At K1 or K2, `set_up` gives the firmware arrived on that, **none where it had
  none**, whatever it kept from an earlier stay (1.8) and whatever the Sonoff
  backup says.
- From an OpenBeken whose startup command is the owner's own, the tool does not
  know what the relay does: `openbeken_running` gives None, nothing is given,
  and the end of the run says OpenBeken did not say (`NOT_SAID`).
- A run back to Sonoff's firmware gives nothing: the device has there what the
  app last gave it (1.8).

### 2.6 What the owner is told

The lines of the ESP32 kinds, by their names in `inching.py`, at the end of the
run:

- `Inching carried across: relay 1 goes off after 3 s.`
- `Inching carried across: relay 1 comes on 3 s after it goes off.`
- `Inching carried across: relay 1 goes off after 2.2 s (2.25 s on OpenBeken).`
- `Inching, if you had it set, not carried across: its Sonoff backup could not be read.`
- `Inching, if you had it set, not carried across: Sonoff's settings in its backup are not understood.`
- `Inching not carried across: relay 1's setting is not understood. Set Relay
  inching on the device's page.`
- `Inching, if you had it set, not carried across: OpenBeken did not say.`
- `Inching not carried across: relay 1's 3 s. The ESPHome on it gives no setting
  for it.` (an owner's own build, or one of an earlier release)

And two new ones, for OpenBeken:

- Where the setting is not understood, so that the tool has no time to give:
  `Inching not carried across: relay 1's setting is not understood. Set its
  startup command in OpenBeken's console, then restart it.` As ESPHome's line
  names the setting alone; `docs/what-happens.md` has the text to type.
- Where OpenBeken has a startup command of its owner's: `Inching not carried
  across: relay 1's 3 s. OpenBeken has a startup command of its own: add this to
  it, then restart it: alias autoflash_inching ...` (`OPENBEKEN_OWN`, the four
  commands without `backlog`).

Nothing is said on a run with none set, as today.

### 2.7 Monitoring

- K1's and K2's results gain `inching`: `carried`, `not all carried`, `not read`,
  `not understood`, as F4's and I2's have.
- The report's `inching` field, designed for every chip in fw-liberator-9v4 step
  5, needs of Beken: that it takes the word from K1 or K2 as from F4 or I2 (best
  from whichever step's result has it, so that a new chip needs no line), and
  that `not understood` is one of its words.
- 9v4's `sonoff_settings` says how an ESP8266's record was read. Beken's words
  for it: `read`, `not-kept` (the store has no `outlet&conf`), `not-understood`,
  `no-backup`. If that field is the ESP8266's alone by then, Beken's `inching`
  word says enough: `not read` and `not understood` are apart already.
- "OpenBeken has a startup command of its own" is `not all carried`. It is the
  owner's doing, not a fault, so it needs no alert.
- The nightly alert on `not read` and `not understood` (9v4 step 5) then covers
  Beken with no line of its own.

### 2.8 Alike across chips and firmwares

| | ESP32 | ESP8266 | Beken |
|---|---|---|---|
| Read from | the backup's NVS | the backup's record sectors | the backup's EasyFlash store |
| Reader | `inspect_stock_nvs`, `ais_records` | `esp8266_settings` | `ef40`, `outlet_settings` |
| Given at | F4, I2 | F4, I2 | K1, K2 |
| By | `inching.set_up` | the same | the same |
| First open firmware | Tasmota: `PulseTime`, `PowerOnState 5` | the same | OpenBeken: its startup command |
| ESPHome | `inching.yaml` | the packed store | `inching.yaml` |
| On a move | `note_running`, none where none | no move is built | `note_running`, none where none |
| Said | `CARRIED`, `NOT_CARRIED`, ... | the same | the same, and OpenBeken's two |

Where Beken differs, a comment beside it says why: OpenBeken is restarted (its
handlers cannot be changed while it runs); OpenBeken's text is one for the whole
device (it has one startup command); the reader needs no "which copy" of its own
(EasyFlash's rule is `ef40.live`'s already).

## 3. Steps

Each step is one commit that passes alone. Before each: `python3 tests/run.py`,
`tools/repo/lint.py` on what changed, and the ESPHome config check where a config
changed. Emulators run on a test machine, never more than one a core counting
other sessions'. A conversion from Sonoff's firmware took 3.5 minutes there, a
move 1.5, a start of Sonoff's firmware 50 s.

Steps 1 to 3 come after fw-liberator-9v4 step 4 has landed, as it changes
`inching.py` too; step 4 after its step 6 (question 8).

### Step 1. The reader, and what was found

- **Files**:
  - new `tools/beken/outlet_settings.py`;
  - new `tests/beken/test_outlet_settings.py`;
  - `docs/beken-research.md`: a part "Inching" with 1.1 to 1.5, each marked tried,
    read or inferred, and the method; the app store's table row for `outlet&conf`
    says what its fields are; "Questions still open" gains the versions not tried;
  - `devices/sonoff-basic-1gs/research.md`: a part "Its relay's pins on Sonoff's
    firmware" with 1.9's first point, and the README's table a pointer to it;
  - `tools/beken/emulator/README.md`: that the Basic Gen5's Sonoff firmware shows
    its relay on P24;
  - `tools/beken/README.md`: the module's line.
- **Unit tests**, each store made by the test with `ef40.build` and
  `ef40.encode_node`, the values from the module's own constants:
  - the value as the public dump has it: `("off", "off", 500)`;
  - on, each way, the shortest and the longest time;
  - the newest of two nodes; one being replaced with no next; one being replaced
    beside a next that is written; a next only begun; a next whose checksum is
    wrong: each of 1.5's cases;
  - no such key; an empty region; a region of `0xff`; a region cut short;
  - a value that is not JSON; JSON that is no object; no `pulses`; `pulses` no
    list; an empty list; outlet 1 alone; an entry that is no object; a field
    missing: each None from `pulse`;
  - a NUL and what follows it left out.
- **Mutation run** on the module, as `docs/testing.md` lays out.
- **Proof in the emulator**, by hand, recorded in the research: on the S61's
  1.0.2, the power cut at each write of one save (the method of 1.5), and
  `outlet_settings.kept` then `pulse` against what the firmware reports. 13 cuts
  of about 2 minutes: 26 minutes on one emulator. The four firmwares' were done
  for this plan with `ef40.live`; this run shows the new module says the same.
- **Shown to fail**: `kept` made to take the last node whatever its mark (the
  mutation the cut test exists for) fails the "only begun" and "checksum" tests,
  and the emulator proof at writes 2 to 11.
- **Nothing a person sees changes**: `Changelog: none`.

### Step 2. Inching carried to OpenBeken, and between the two

- **Files**:
  - `tools/autoflash/kinds.py`: `inching="beken"` on the three kinds;
  - `tools/autoflash/inching.py`: 2.2 and 2.3;
  - `tools/autoflash/motor.py`: `read_backup`;
  - `tools/autoflash/run_record.py`: `MOVED_FROM`;
  - `tools/autoflash/routes/beken/arrived.py`: K1 and K2;
  - no suite changes: the Beken fault suite's devices have none set, so K1 and
    K2 give nothing there, as the Espressif suite says of its own
    (`OFF_THE_PATH`, whose line for `inching` stays true);
  - `docs/what-happens.md` ("Inching": the Beken devices, OpenBeken's way, how to
    change it there, what a power cut does, the move), `docs/beken-research.md`
    ("Inching": 1.6 and 1.8), `tools/beken/openbeken/README.md` (the startup
    command is the tool's where it holds that text), each of the three devices'
    README (a part "Inching", as the S60's: carried to OpenBeken, and at this
    commit not to ESPHome, whose build has no setting yet), `CHANGELOG.md`.
- **Unit tests** (`tests/autoflash/test_inching.py`,
  `routes/beken/test_arrived.py`, `test_kinds.py`, `test_run_record.py`,
  `test_openbeken.py`):
  - the form read from a backup made by the test: none, each way, a width the
    firmware refuses, a word that is no way, no backup, no key, not JSON, each
    with its line and its outcome;
  - a Beken backup read by `read_backup`, an ESP32's still, a family not known
    still None;
  - `openbeken_text` and `openbeken_inching` there and back for each way and for
    0.5, 3, 12.3, 3,599.5 and 86,399.5 s; a blank text none; a text with one
    character changed, one with more after it, one of another channel: each None;
  - `give_openbeken`: nothing sent where the text is there already; set,
    restarted and read back; the read back wrong: abort, safe to do again; the
    restart not seen: abort; an owner's text: nothing sent, the relay left out,
    the new line said; a web password wanted: `NeedsPassword` let through;
  - none given to a device that had some from an earlier stay (the text
    emptied, restarted);
  - K1 done twice sends nothing the second time;
  - from ESPHome: what `note_running` kept is given, the backup never read;
  - from OpenBeken with an owner's text: `NOT_SAID`;
  - a run begun from OpenBeken knows what the device came from (`MOVED_FROM`);
  - K2 on this commit's ESPHome, which has no setting: said, no abort;
  - `OPENBEKEN_CHANNEL` held to every table's `relay_channel`, read from the
    `drv_autoflash_*.c` files;
  - the kinds' test: each Beken kind with a relay has the form.
- **Mutation run** on what changed of `inching.py`.
- **Proof on the pins**, set through the stub as the app sets it, then converted
  by the tool, the relay's pin polled:

  | Test copy | Set in Sonoff's firmware | Seen on OpenBeken |
  |---|---|---|
  | S61, the public dump (1.0.2) | 3 s to go off | `Inching carried across: relay 1 goes off after 3 s.`; off 3 s after on, by network and by button; after a power cut |
  | S61 on 1.1.0 | 3 s to come on | the line; on 3 s after off; after a power cut with the relay off |
  | Basic Gen5 | 3 s to go off | the same as the first, on P26 |
  | Orb Socket | 3 s to go off | the same as the first |
  | S61 | none | nothing said; the relay stays on; no restart of OpenBeken in the log |
  | S61 | 3 s, and K1 done again (`step K1`) | nothing sent the second time |
  | S61 converted, the text for 3 s typed into OpenBeken by hand, taken back to Sonoff's firmware and converted again | none | the text emptied, OpenBeken restarted, the relay stays on; nothing said |
  | S61 converted, OpenBeken's text replaced by hand with another, taken back and converted again | 3 s, before the first conversion | the other text as it was, and the line that says what to add |

  Eight runs of 2 to 5 minutes and what follows each: 60 minutes on one
  emulator, 20 on three.
- **`emulator_check.py`** on the three kinds, to show nothing else moved: about 20
  minutes each on two emulators.
- **Shown to fail**: with the `if` left out of the text, the power-cut row fails
  (the relay stays on); with the second handler left out, "on, off, on again"
  goes off early; with the restart left out, the row that replaces a text fails.

### Step 3. ESPHome: the settings, and inching carried to it

- **Files**:
  - the three configs (2.4);
  - the three images, `firmware.json`, `SHA256SUMS`, `artifacts/README.md`,
    `NOTICES.md`, through `update_firmware.py`;
  - `tools/autoflash/inching.py`: `ESPHOME.given` and `can` (2.4);
  - `tests/repo/test_esphome_shared.py`: `InchingTests.has_it` is every kind with
    `Kind.inching` on an ESP32 or a Beken, and the test's name says so;
  - `devices/shared-esphome/README.md` (the table's row, and the paragraph on
    `inching.yaml`), each device's `esphome.md` (the two settings), each README's
    "Inching" (now to ESPHome too), `docs/what-happens.md` ("Inching on ESPHome":
    the Beken devices), `docs/beken-research.md` (1.7), `CHANGELOG.md`.
- **Unit tests**:
  - `test_esphome_shared.py`: each of the three includes it once, `held` naming
    its overload or `"false"`; no ESP8266 config gains it;
  - a time of 2,250 ms from OpenBeken given as 2.2 s, both said; 50 ms not
    carried, and said;
  - an ESP32's times, all whole tenths, given as before.
- **Proof on the pins**: step 2's first five rows to ESPHome; the moves both ways
  on the S61 (4 s on ESPHome moved to OpenBeken, 3 s on OpenBeken moved to
  ESPHome, and none where the firmware left had none, the firmware arrived on
  still holding a time from an earlier stay); and 1.7's rows not tried on a
  Beken, an update sent while a time runs; and on the S61 the overload, its
  threshold at the emulator's 100 W load and the relay set to come on by itself.
  About 75 minutes on one emulator. A first build on a machine downloads
  LibreTiny and takes about 10 minutes, a later one 3.
- **`emulator_check.py`** on the three kinds: as step 2's.
- **Shown to fail**: the include taken out of one config fails
  `test_esphome_shared.py`; `held` given `"false"` on the S61 fails it.

### Step 4. The emulator check holds it

After fw-liberator-9v4 step 6, which gives the bekensim emulators' check
(`fault_suite.check_way`, which the ESP8266's runs through) its inching part.
Beken then needs only its own ends of it:

- **Files**: `tools/beken/emulator/fault_suite.py` (the hooks 9v4 step 6 adds to
  `check_way`, given Beken's: params sent through the stub's account as
  `emulator_check.SET_PARAMS` sends them, which is the same stub; the relay's pin
  from `board.WIRING`), `tools/repo/emulator_check.py` (`InchingDevice` reads and
  gives OpenBeken's: `inching.openbeken_running` and `give_openbeken`),
  `tests/repo/test_emulator_check.py`, `docs/emulator.md`, the emulator's README.
- **What it adds**, for a kind with `Kind.inching`, as the Espressif check has:
  3,599.5 s set in Sonoff's firmware before each conversion; on each firmware
  arrived on, that time read back, then 2 s given, the relay switched on and its
  pin seen to go off.
- **Cost**: about 2 minutes more on each of the three checks, and one restart of
  OpenBeken.
- **Shown to fail**: `set_up_openbeken` taken out of K1 fails the check at "its
  inching".

## 4. What the prototype showed

Everything in 1.6 to 1.8 was tried on one emulated S61, in this order: 7 s to go
off set in Sonoff's 1.1.0 through the stub; converted by the tool to OpenBeken
(the backup it took then read with `ef40.live`: `"pulse":"on","switch":"off",
"width":7000`); OpenBeken's trials; moved by the tool to the prototype ESPHome;
ESPHome's trials; the moves of 1.8; back to Sonoff's firmware. A Basic Gen5 with
4.5 s to come on and an Orb Socket were converted to OpenBeken beside it; the
Basic Gen5's backup held `"pulse":"on","switch":"on","width":4500`. Every run
ended `Converted`.

- **The backup the tool takes holds the setting**, and `ef40.live` reads it from
  the region as filed. Nothing new is needed of B4.
- **OpenBeken's text works as written in 1.6**, set by `StartupCommand` in
  quotes over `/api/cmnd`, with no file and no new image.
- **The ESP32's `inching.yaml` works on a Beken unchanged.**
- **Nothing was built of the tool's side.** The helper scripts are a sketch of
  the proofs, not code to land.

## 5. Risks

- **Versions not tried** (1.1). A value of another form is "not understood", and
  said; a store with no such key is "could not be read". Neither is guessed.
- **A second conversion reads the first backup** (1.9, question 4): it can give a
  time the owner has since taken off in the app.
- **OpenBeken is restarted** where its startup command changes. In the emulator
  that is 17 s and the relay comes back as it was. What a real relay does through
  a restart is not known (`devices/sonoff-ws01tpe-e/research.md` says the same of
  a readout).
- **OpenBeken's long times** may run a few percent long (1.6, inferred).
- **OpenBeken does not start its time again** when told to come on while on, and
  neither does ESPHome; Sonoff's Beken firmware does. The pages say so, as they
  do of the ESP32 kinds.
- **The power-on state is not carried** (question 6), so a relay set to come on
  by itself, which Sonoff's firmware brought on at once after a power cut where
  its power-on state was on, waits out its time on OpenBeken and ESPHome if it
  was off as the power went.
- **An owner who edits the startup command later** and leaves part of the tool's
  text: the tool then sees a text of the owner's, leaves it alone and says so.
- **The Basic Gen5's relay pins** (1.9). Inching there is no worse than the relay
  itself; but a proof "on the pins" of that device on OpenBeken or ESPHome shows
  P26, which may not be the whole of its relay.
- **Real boards**: the emulator has no relay. Nothing here says what a real one
  does.

## 6. Questions for the maintainer

1. **OpenBeken: its startup command, or a command of the tool's driver?**
   Recommend the startup command: no new image, it works on every OpenBeken the
   tool has installed, and it is OpenBeken's own, which an owner can read and
   change. A driver command would be about 80 lines of C, three images, and
   somewhere to keep the time.
2. **An OpenBeken whose owner has a startup command: leave it and say what to
   add, or add to it?** Recommend leaving it. It can only be met where OpenBeken
   was on the device before: its settings last through ESPHome and through
   Sonoff's firmware (1.8).
3. **Always restart OpenBeken when its text changes, or run a first text at
   once?** Recommend always: one path, 17 s, and only for a device with inching
   to change.
4. **The backup as the source, as on the ESP chips, though a second conversion
   then reads the first backup?** Recommend yes for now, alike on every chip, and
   one issue for all three chips: read the settings as the device has them at
   this conversion. On a Beken that would be the installer's read at B4, taken
   even where a backup exists.
5. **The Type E has the form by being made from the Type F.** Recommend leaving
   it so: nothing uses it until the device is converted, and it is then right if
   its firmware is the Type F's, which a conversion would have to show first.
6. **The power-on state set in the app is not carried on a Beken**: OpenBeken
   and ESPHome each start the relay as it was. Recommend the pages say what that
   means for a relay that comes on by itself (step 2), and no more in this work.
7. **The Basic Gen5's relay** (1.9). Recommend an issue of its own, and that its
   page says what was seen (step 1). Whether its status should change until a
   real one is looked at is yours to say.
8. **Order.** Recommend steps 1 to 3 after 9v4 step 4, and step 4 after 9v4 step
   6, so that `inching.py` and the check are each changed once.

## 7. Not known

- What the S61's 1.0.3 and 1.0.8, the Basic Gen5's 1.0.0 and 1.0.2, and any Type
  E's firmware keep and do.
- How exact OpenBeken's timer is over hours.
- What a real relay does as OpenBeken restarts.
- What P24 and P26 are on a real Basic Gen5.
- On a Beken's ESPHome: what an update does to a time that is running.
- What the `/zeroconf/pulses` in the Basic Gen5's firmware is for (a name in its
  strings; nothing was sent to it).
- How many owners use inching.
