# Plan: inching and interlock on the ESP8266 devices (fw-liberator-9v4)

Planned against `main` at 771806d49, on 28 December 2026. Nothing was committed or
pushed. Paths are relative to the repository. What was tried was tried in the
ESP8266 emulator on a test machine, on test copies built from public files; no
real device and no received readout was looked at, and every identifier below is
made up.

How sure each finding is, is said by one of three words:

- **Tried**: done in the emulator for this plan, the result seen.
- **Read**: read from code or from a public flash dump (another person's device,
  published, which `flash.py` pins).
- **Inferred**: neither; the reason is given.

## Verdict

Both can be carried, and the design is small.

- **Sonoff's side is simpler than the issue expected.** Every ESP8266 build with a
  relay keeps inching in the two sectors at 0x7C000 and 0x7D000, at fixed places
  in a record, with 0x7E000 saying which is the newest. There are four shapes of
  record, and all go off only, 0.5 s to 3,600 s in steps of 0.5 s. Only the
  four-channel build (`PSF-B04-GL`) has interlock.
- **Interlock and inching are never both on in a Sonoff record.** Setting
  interlock clears every channel's inching, puts every width back to 1 s and
  every power-on state back to off, and switches every relay off. So there are
  no "stored times" to protect while interlock is on: Sonoff's firmware has
  already thrown them away.
- **On Tasmota and ESPHome the two can be independent**, as Tasmota has them.
  From a Sonoff backup the two never arrive together, so nothing has to be held
  back, and nothing is lost on a later move.
- **ESPHome needs one saved value for the whole device**, 8 bytes on a device
  with several relays and 4 bytes on one with one relay. It fits every kind,
  the POW R2 and the four-relay kinds with no byte to spare. A prototype of it
  was built with the pinned ESPHome and run in the emulator.

## 1. Findings

### 1.1 The kinds, by Sonoff firmware model

| Model | Kinds (`tools/autoflash/kinds.py`) | Relays | Versions | Inching | Interlock | Record |
|---|---|---|---|---|---|---|
| `PSA-B01-GL` | S20, S26, SV | 1 | 3.8.2 **tried** | off only | none | shape A |
| `ITA-GZ1-GL` | Basic, RF | 1 | 3.8.1 **tried** | off only | none | shape A |
| `PSF-B01-GL` | S26R2, BASICR2, TX1C, BASIC2, PS-16, S55R1 | 1 | 3.8.2 and 3.5.1 **tried**; 3.7.6 and 3.5.1 **read** on public flashes; 3.5.0 inferred | off only | none | shape A |
| `PSF-BD1-GL` | MINI | 1 | 3.8.1 **tried**; 3.6.0 **read** on a public flash | off only | none | shape A, longer |
| `PSA-BHA-GL` | TH16R2, TH10R2 | 1 | 3.6.3 **tried**; 3.5.0 **read** on a public flash | off only | none | shape B |
| `PSC-B67-GL` | POW R2 (branch `sonoff-powr2`) | 1 | 3.7.1 **tried**, on its 4 MB flash; 3.5.0 **read** on its public flash | off only | none | shape C |
| `PSF-B04-GL` | Dual R2, TX2C, TX3C, 4CH, 4CHR3, 4CHPROR2, 4CHPROR3 | 2 to 4 of 4 channels | 3.8.2 and 3.4.1 **tried**; 3.4.1 **read** on a real Dual R2's public flash; 3.5.1 and 3.8.0 inferred | off only, each channel | all four channels | shape D, a ring |
| `PSF-B04-GL` | iFan02 | fan | as above | not relevant | not relevant | - |
| `PSF-BFB-GL` | iFan04 | fan | 3.6.1 **tried** | none kept | none kept | another store |
| `PSF-BRA-GL`, `PSF-BTA-GL` | RF Bridge 433, L1 | none | not tried | not relevant | not relevant | - |

All of these kinds are `readout-wanted` today: the tool converts them only in the
emulator. "Will be converted" is every kind in the table with a relay.

**Limits, tried on each build marked tried:**

- A width of 500 to 3,600,000 ms that is a whole number of 500 ms is taken. 250,
  1234, 0, 3,600,500 and 86,399,500 are answered with error 400.
- Off only. No build has a direction. A relay with inching on went off about
  3 s (2.9 to 3.0) after it was switched on, with 3000 set, on shapes A, B, C and
  D alike.
- The app's names: one-relay builds take `pulse` (`on`, `off`) and `pulseWidth`;
  the four-channel build takes `pulses` (`outlet`, `pulse`, `width`) and `lock`.
- `lock` sent to a one-relay build is answered with error 0 and changes nothing
  in its record, on each tried. So was `pulses`, sent to the S20's.

**Fans, lights and motors:**

- **iFan02**: it runs the four-channel build, whose record has inching and
  interlock for channels that are its fan's relays. Not relevant: its eWeLink
  page is a fan's, and Tasmota's iFan module forces interlock off and no pulse
  time on the fan's relays at every power command (read:
  `ExecuteCommandPower`, `support_tasmota.ino`, 16.0.0). Left out, by
  `Kind.fan_speeds`.
- **iFan04**: its 3.6.1's store is JSON in 0x7D000 and 0x7E000 holding the
  power-on states and last states alone, and it reports no `pulse`, `pulses`
  or `lock` (tried). Each of those sent to it was answered with error 0, as the
  Dual R3 answers any name it does not know; its store was not read again
  after. Inferred from those: it keeps neither. Left out.
- **L1** and **RF Bridge 433**: no relay. Not tried. Left out, by
  `Kind.has_relay`.
- **Motors**: no ESP8266 kind has a motor mode. Sonoff's guide has the 4CH Pro R3
  set to interlock for a motor (`devices/sonoff-4chpror3/README.md`), which is
  why interlock matters here.
- **The 4CH Pro R2's board switches** (S6, K5, K6) set interlock and inching in
  its second chip. No firmware reads or changes them, so a conversion leaves
  them as they are. Read, from that device's page.

**Unknown:**

- Versions between 3.4.0 (`sonoff_from`) and the lowest in the table, for each
  model. The reader below refuses a record whose fields are not ones the
  firmware writes, so a record of another layout is said, not carried. A layout
  that happens to pass every check is possible and unlikely: see question 6.
- Whether a TH16 R2 or TH10 R2 does inching while its auto mode (its
  thermostat) is on, and where it keeps that mode. Step 2 tries it before the
  TH kinds are given a form.
- What byte 8 of shape D and bytes 12 to 15 are. Byte 8 of shape A counts
  starts: it went up by one as the device started and back to 0 a few seconds
  later (tried). Neither is needed.

### 1.2 Where the record is, and its four shapes

**Read and tried on every model in the table but the fans':** the record is in
the sectors at 0x7C000 and 0x7D000, and 0x7E000 says which holds the newest.

**It does not move on a flash laid out for more than 1 MB.** The POW R2's public
flash is laid out for 4 MB (size map 4, user2 at 0x81000). Its 3.5.0 left its
record at 0x7C000 and 0x7D000 (read), and its 3.7.1, run on the whole 4 MB test
copy, wrote it there (tried). Size maps 5 and above, whose user2 is at 0x101000,
were not seen on any device and are not known.

| Shape | Models | Length written | Power-on state | Relay state | Inching on | Width (ms) | Interlock |
|---|---|---|---|---|---|---|---|
| A | `PSA-B01-GL`, `ITA-GZ1-GL`, `PSF-B01-GL`, `PSF-BD1-GL` | 24 (3.5.1), 28 (3.8.x), 136 (MINI) | 0 to 3 | 4 to 7 | 12 to 15 | 16 to 19 | - |
| B | `PSA-BHA-GL` | 216 | 0 to 3 | 4 to 7 | 8 to 11 | 12 to 15 | - |
| C | `PSC-B67-GL` | 92 | 0x28 | 0x2C | 0x50 | 0x54 | - |
| D | `PSF-B04-GL` | 44 | bytes 0 to 3, one a channel | bytes 4 to 7 | bytes 16 to 19 | 20 to 35, four bytes a channel | byte 36 |

- Every number is little-endian. A power-on state is 0 off, 1 on, 2 as it was.
  Inching on is 1, off is 0.
- **A field never set is `FF FF FF FF`** in shapes A and B. The S26R2's and the
  TH's public flashes have their power-on state and inching so, and their
  firmware reports `startup` off and `pulse` off (tried). So all-ones reads as
  off, and any other value but 0 and 1 is not understood.
- **The record's length differs by version; the places do not.** Shape A was 24
  bytes from 3.5.1 and 28 from 3.8.2, byte 20 being the network light on the
  3.7.6 flash. The reader goes by the places, never the length.
- Shape D on 3.4.1 has byte 8 followed by three bytes of `FF` where 3.8.2 has
  zeros. Nothing else differs.

**How the newest is found, shapes A, B and C** (tried on shape A, 3.5.1; read
from 3.7.1's code for shape C, in the POW R2's research on its branch):

- Each save erases the sector that is not the newest, writes the record at its
  start, erases 0x7E000 and writes its first byte: 0 for 0x7C000, 1 for 0x7D000.
- With that byte blank (`FF`) or 2, the firmware read 0x7D000: 0 is the first
  sector and anything else the second.
- With the sector it names erased, the firmware started with nothing set and
  wrote that. It does not fall back to the other sector.

**How the newest is found, shape D** (tried, 3.8.2 and 3.4.1). The description in
`devices/sonoff-4chr3/research.md` ("400 bytes past the one before it") is half
of it, and step 1 corrects it:

- It is a ring of 20 saves. Save `j` writes four things, in this order, with no
  erase: the 44-byte record at 400 x (((j + 1) / 2) mod 10) in one of the two
  sectors, the other one from the save before; a marker of four zero bytes in
  that sector's tail, at 0xFD7 + 4 x that slot; a byte at 200 x j in 0x7E000
  saying which sector (0 or 1); and a marker of four zero bytes in 0x7E000's
  tail, at 0xFAF + 4 x j.
- Slot 0 comes round with an erase of that sector, and `j` 0 with an erase of
  0x7E000.
- **The firmware goes by the markers, not the bytes.** With the index's last
  three markers blanked and its bytes left, it reported the record that the
  last marked byte's sector holds in its own last marked slot. With the bytes
  blanked and the markers left, it took the blank byte for the second sector.
- A flash that a one-relay build wrote before has that build's record at the
  start of each sector and its byte at the start of 0x7E000. The four-channel
  build leaves them and starts at `j` 1, in the sector the byte does not name.

### 1.3 What Sonoff's firmware does

**Interlock and inching, four-channel build, tried on 3.8.2 and 3.4.1:**

- `lock` 1 clears every channel's inching, sets every width to 1000, sets every
  power-on state to off, and switches every relay off.
- With `lock` 1, `pulses` is answered with error 400, and so is `configure` (the
  power-on states). `lock` 2 is answered with error 400.
- `lock` 0 brings nothing back.

**As the power returns, tried:**

| Build | Set | On at the cut | After |
|---|---|---|---|
| `PSA-B01-GL` 3.8.2 | power-on state on, no inching | - | relay on |
| `PSA-B01-GL` 3.8.2 | power-on state on, inching 4 s | - | relay off, and stayed off |
| `PSA-B01-GL` 3.8.2 | as it was, inching 60 s | relay on | relay off, and stayed off |
| `PSF-B04-GL` 3.8.2 | channel 1 on with inching 5 s, channel 2 on, channel 3 as it was with inching 60 s | channel 3 | channel 2 on alone |
| `PSF-B04-GL` 3.8.2 | interlock | channel 3 | every relay off |

So a relay with inching on is off as the power returns, whatever its power-on
state, and with interlock on every relay is. This differs from the ESP32 kinds,
where the time starts whole (`docs/espressif-research.md`, "Inching").

### 1.4 Tasmota 16.0.0

Tried on the 4CH R3's test copy as the tool converted it, and read from
`support_tasmota.ino` and `support_command.ino`:

- **As converted**: `Interlock` answers `{"Interlock":"OFF","Groups":"1,2,3,4"}`,
  every `PulseTime` 0, `PowerOnState` 3, `SetOption0` on. The group of all four
  is there already (tried).
- **Both act together** (tried): with `Interlock 1` and `PulseTime2 30`, relay 2
  switched on took relay 1 off 50 ms before it came on, and went off by itself
  3.0 s later.
- **As the power returns** (tried): with `PowerOnState 3`, the relay that was on
  came back on, and one with a `PulseTime` of 10 s went off 10.4 s after that.
  With `PowerOnState 0` every relay was off. Interlock and `PulseTime` were
  kept through each cut.
- **Read**: at a start Tasmota puts back the saved state, and where that has
  more than one relay of a group on, it switches the whole group off
  (`SetDevicePower`). A relay that is on then has its `PulseTime` started
  (`SetPowerOnState`). `Interlock` is taken only with more than one relay
  (`CmndInterlock`).
- **Tasmota cannot hold a time back.** A `PulseTime` set acts. To have inching
  not act while interlock is on, the time has to be 0, and then it is lost.
  This is why the design does not try to (section 2.1).

### 1.5 ESPHome 2026.10.0

- **The room** (read, and measured): an ESPHome on an ESP8266 keeps 512 bytes,
  Wi-Fi's 52 words first, then what the config saves, and the tool puts the
  Sonoff identity at the end. The identity's record is 228 bytes on the
  S26R2's, the BASICR2's, the TH's and the POW R2's public flashes and 216 on
  the Dual R2's and the Mini R2's, which have no `uiid` (measured with
  `sonoff_identity.to_record`). A record that does not fit stops a conversion
  to ESPHome before anything is written (`esp8266_identity.esphome_settings`).
  So a kind may save at most 19 words.
- **What is left**: the four-relay kinds save 16 words, so 3 are free. The POW
  R2 saves 17 (its branch), so 2 are free. Every other kind has 5 or more.
- **A value of 8 bytes takes 3 words and one of 4 bytes takes 2**
  (`preference_words`).
- **A restored global is saved once a second** when it has changed, and written
  to flash at the next `flash_write_interval` or `sync()` (read:
  `RestoringGlobalsComponent`, a polling component of 1000 ms).
- **A GPIO switch's interlock can be changed while it runs** (read and tried):
  `GPIOSwitch::set_interlock` takes a list at any time, and is compiled in when
  the config gives any switch an `interlock:`. Turning a relay on switches the
  others of its list off first, and waits `interlock_wait_time` before it
  comes on.
- **A template switch restores itself off at each start** unless its
  `restore_mode` is `DISABLED` (tried, section 4).
- **A list cannot come from a package's variable**: `interlock: [${members}]`
  fails to parse (tried). The list goes in the device's own config.

## 2. The design

### 2.1 Interlock and inching are independent

On Tasmota and on ESPHome a relay's inching acts whether interlock is on or not.

- From a Sonoff backup, a record with interlock on has no inching on (1.3), so
  the device gets interlock and no times. A record with inching on has
  interlock off. Either way the device does what it did.
- Sonoff's widths left in a record whose inching is off are not carried, as on
  the ESP32 kinds. With interlock on they are all 1000 in any case.
- On a later move between Tasmota and ESPHome both go across as they are, with
  nothing held back and nothing to say.
- The other design, inching held back on ESPHome while its interlock is on,
  cannot be had on Tasmota without losing the times (1.4), so the two firmwares
  would differ and a move would have to say so.

### 2.2 Reading the backup: `tools/espressif/esp8266_settings.py`

A new module, beside `ais_records.py`, which reads the ais SDK's record. One job:
the newest settings record in an ESP8266 flash, and what it says.

- `newest(flash, shape) -> bytes | None`: the record the firmware itself would
  read (1.2), or None.
- `read(flash, shape) -> Settings | None`: for each channel its inching (on, and
  its width), and interlock (None for a shape with none).
- Each shape is data: its places, and whether it is the ring.

**It reads what the firmware would read, and refuses the rest:**

| Case | Shapes A, B, C | Shape D |
|---|---|---|
| A save cut before the index changed | The index still names the record before, which is whole. Read. | The index's markers still name the record before. Read. |
| A save cut between the index's erase and its write | The firmware reads 0x7D000 (tried). Read that, if it is understood. | Slot 0 only. As the next row. |
| The index and the sectors disagree | - | The record by the markers and the record by the bytes are both read. Carried where they say the same of inching and interlock, else not read. |
| A half-written marker or index byte (neither blank nor written) | A byte other than 0 names 0x7D000, as the firmware has it. | Not read. |
| The named sector blank | Nothing set, as the firmware starts then (tried). | Not read: not seen. |
| A field that is no value the firmware writes | Not understood, said. | Not understood, said. |
| The flash is smaller than 0x7F000, or the kind has no shape | Not read. | Not read. |

A field is understood where its power-on state is 0, 1, 2 or unset, its relay
state 0 or 1, its inching 0, 1 or unset, its width a whole number of 500 from
500 to 3,600,000, and its interlock 0 or 1. Every field of the record is
checked, those not carried too: a record of another layout then fails on
several.

"Not read" and "not understood" are said to the owner (2.6) and reported (2.7).
Neither is ever guessed.

### 2.3 The tool: `inching.py`, and a new `interlock.py`

**`tools/autoflash/inching.py`** changes little:

- `FORMS` gains one form for each shape, each with the longest time and its
  shape in `esp8266_settings`. `in_backup` reads a form with a shape through
  that module.
- `Kind.inching` names the form on each kind in 1.1's table with a relay, the
  fans left out.
- `relays(kind)` gives every relay of the kind's own, from its template. Today
  it knows one or two.
- `motor.read_backup` takes a backup of the `esp8266` family too. It moves to
  where both modules reach it, as it is no longer a motor's alone.
- `ESPHOME` knows a kind's ESPHome by its family: an ESP8266's has the time and
  no direction (2.5), and keeps the longest time not longer than the one given
  (`given`), as `TASMOTA` does already.

**`tools/autoflash/interlock.py`** is new, laid out as `inching.py` is and using
its `came_from`:

- `Kind.interlock`: whether the kind's Sonoff firmware has interlock. True on
  the seven `PSF-B04-GL` kinds with relays.
- `in_backup`: the record's byte, through `esp8266_settings`.
- `give_tasmota`: `Interlock` with every relay of the kind's own in one group,
  then `Interlock 1` or `0`, read back from `Interlock`'s answer
  (`motor.interlocked` already reads one).
- `give_esphome`: the `Interlock` switch, read back; a build without it is said
  and never stops a run, as with inching.
- `note_running`, `set_up`, `left_to_say`: as inching's. `run_record.OPTIONS`
  gains `"interlock"`.
- Given at F4 and I2, beside inching, and by no later run nor an update.

Both steps are shared by the ESP8266 route already: F4 is the Espressif route's
(`routes/esp8266/tasmota.step_configure`), and I2 is
`arrived.step_esphome_check`.

### 2.4 Tasmota

| Sonoff | Tasmota |
|---|---|
| Inching on, channel n, width w | `PulseTime<n>` (`inching.pulse_time`); a half second past 11.1 s is given as the second before, and both are said, as today |
| Inching off | `PulseTime<n> 0` |
| Interlock on | `Interlock 1,..,N` for the kind's relays, `Interlock 1`, and `PowerOnState 0` (question 2) |
| Interlock off | `Interlock 0` |

`PowerOnState 0` with interlock: Sonoff's firmware has every relay off as the
power returns then, and refuses any other power-on state (1.3). Tasmota's
default would bring the last relay back on, which for a motor is a motor that
starts by itself. The run's end says it was set.

### 2.5 ESPHome: one saved value

Three new files in `devices/shared-esphome/`. A prototype of the first two parts
was built with ESPHome 2026.10.0 (461,765 bytes of 1,023,984) and run on the
4CH R3's test copy (section 4).

**`inching-store.yaml`**, included once:

- A restored global, `inching_store`: `uint64_t` on a device with several
  relays, `uint32_t` on one with one (a variable). 15 bits a relay, the first
  relay's lowest; the top bit is interlock.
- A script that writes it to flash 1.5 s after a change, once the global has
  saved it. Nothing else saves it, so it is written only when the owner or the
  tool changes a setting.

**`inching-packed.yaml`**, included once for each relay, with `relay`, `name` and
`slot`:

- A template number, `"${name} inching"`: the same name as on the ESP32 kinds
  (`Relay inching`, `Relay 2 inching`). Seconds, 0 is off, `mode: box`,
  `entity_category: config`. It reads its 15 bits and writes them.
- **The 15 bits**: tenths of a second up to 12 s, then half seconds, to
  16,335.5 s. Every time Sonoff's firmware takes fits exactly, and so does every
  `PulseTime` in tenths. A longer one from Tasmota is kept as 16,335.5 s and
  said. A time between steps is kept as the one before (12.3 s was kept as
  12 s, tried).
- The script that waits and switches the relay off, run from the relay's
  `on_state` and the number's change, as `inching.yaml`'s. No direction.
- The number published once at each start, and the `ota: on_begin` that ends a
  running time, as `inching.yaml`'s.

**`interlock.yaml`**, included once by a kind with several relays, with `group`
(its relays, in C++):

- A template switch, `Interlock`, `entity_category: config`,
  `restore_mode: DISABLED`, its state the store's top bit.
- Turned on, it switches every relay off where more than one is on, as Tasmota
  does, and gives each relay the others as its interlock. Turned off, it gives
  each an empty one.
- The same at each start, after the store is read and before `relay.yaml` puts
  the relays as their power-on states say.

**Wear**: every save on an ESP8266 erases the one sector that also holds the
identity (the POW R2's branch, "wear", in `docs/espressif-research.md`). The
store is saved only when a setting is changed, by the owner or the tool. A
time running or ending saves nothing of its own; the relay it switches is
saved as any switch of it is, by `relay.yaml`, as today.

**In each multi-relay kind's own config**: `interlock: [relay, relay_2, ...]`
and `interlock_wait_time: 50ms` on each GPIO switch, which compiles the
interlock in. 50 ms is Tasmota's.

**No direction on an ESP8266** (question 3): its Sonoff firmware has none, and a
select for each relay does not fit beside the times in 8 bytes with whole
half-hour times. A comment beside the include says why, as CONTRIBUTING.md asks
where a family cannot do the same.

**The words:**

| Kind | Saved today | With the store | Room for the identity | Record seen |
|---|---|---|---|---|
| One relay | 4 | 6 | 280 | 228 |
| POW R2 | 17 | 19 | 228 | 228 |
| Dual R2, TX2C | 8 | 11 | 260 | 216, 228 |
| TX3C | 12 | 15 | 244 | 228 |
| 4CH, 4CHR3, 4CHPROR2, 4CHPROR3 | 16 | 19 | 228 | 228 |

Nothing gives way, and nothing is to spare on the last two rows. See the risks.

**Which images are rebuilt**: every ESP8266 kind's with a relay of its own, 21 on
`main` (14 with one relay, 7 with several), and the POW R2's when its branch has
landed. Not the iFan02's, the iFan04's, the RF Bridge's or the L1's. Not one
ESP32 or Beken image: `inching.yaml` and `relay.yaml` are not touched. All 21
are at build 1, in no release yet, so the rebuild is folded into build 1.

**Why not the ESP32's `inching.yaml`**: two settings a relay take 4 words, so 16
on a four-relay kind, where 3 are free. Why not that file on the kinds it does
fit: two ways of doing one thing on one chip, for no gain.

### 2.6 What the owner is told

The same lines as on the ESP32 kinds (`CARRIED`, `NOT_CARRIED`, `SET_IT`,
`NOT_READ`, `NOT_SAID` in `inching.py`), and interlock's own in `interlock.py`,
each named once and used through that name:

- `Interlock carried across: only one of relays 1 to 4 is on at a time, and each
  is off after a power cut.`
- `Interlock not carried across. Set Backlog Interlock 1,2,3,4; Interlock 1 in
  Tasmota's console.` On ESPHome: `Set Interlock on the device's page.` Or
  `The ESPHome on it gives no setting for it.`
- `Interlock and inching, if you had them set, not carried across: its Sonoff
  backup could not be read.` One line for both, as one record holds both.
- `... not carried across: Sonoff's settings in its backup are not understood.`

Each is kept for the end of the run, as inching's are, because a stage's own
lines go from the screen.

### 2.7 Monitoring

The step results have `inching` today (`carried`, `not all carried`, `not read`)
and no report carries it. Three fields go into a run's report and into the
pending migration `website/api/migrations/0007_reports_of_4_0_0.sql`, each NULL
where there was nothing to carry or the tool sends no such field:

- `inching`: the three words above. For every chip, the ESP32 kinds too.
- `interlock`: `carried`, `not carried`, `not read`.
- `sonoff_settings`: how the ESP8266 record was read: `read`, `disagrees` (the
  index and the sectors), `not-understood`, `no-shape`, `no-backup`. This is the
  fallback.

The nightly job (`alerts.js`) emails yesterday's `not read` and any
`sonoff_settings` but `read`, by device and Sonoff version. `docs/readouts.md`'s
maintainer page and `docs/what-the-tool-sends.md` gain a line each.

### 2.8 Moves between Tasmota and ESPHome

**None is built on an ESP8266**: a run asked for one stops at M0 before anything
is written (`routes/esp8266/__init__.py`). So:

- `note_running` and `noted` are made to work for any number of relays and for
  interlock, and unit-tested, so that the move carries both the day it is
  built. It cannot be proven on the pins until then.
- The way round is back to Sonoff's firmware and on again. Going back writes
  the backup back, so Sonoff's firmware has what was set in the eWeLink app
  before, and the next conversion carries that. What the owner set on Tasmota
  or ESPHome since stays behind. `docs/what-happens.md` says so (question 5).

## 3. Steps

Each step is one commit that passes alone. Before each: `python3 tests/run.py`,
`tools/repo/lint.py` on what changed, and the ESPHome config check where a
config changed. Emulators run on a test machine, never more than one a core
counting other sessions'.

### Step 1. The reader, and what was found

- **Files**:
  - new `tools/espressif/esp8266_settings.py`;
  - new `tests/espressif/test_esp8266_settings.py`;
  - `docs/espressif-research.md`: a part "Inching and interlock on the ESP8266
    builds" with 1.1 to 1.3, each marked tried, read or inferred, and the
    method; "Its interlock and inching" (the Dual R2's build) gains what `lock`
    resets;
  - `devices/sonoff-4chr3/research.md`: the ring in place of "400 bytes past the
    one before it", and the power-cut table;
  - `devices/sonoff-ifan04/research.md`: its store, and that it keeps neither.
- **Unit tests**, each record made by the test from the module's own places:
  - each shape, with inching on, off and unset;
  - the index 0, 1, blank and 2, for shapes A to C;
  - the ring at `j` 1, in the middle, at 19, at 0 after the wrap, and on a flash
    a one-relay build wrote first;
  - each row of 2.2's table, the refusals included;
  - one field at a time made a value the firmware does not write;
  - a flash too short.
- **Mutation run** on the module, as `docs/testing.md` lays out.
- **Proof in the emulator**, by hand, recorded in the research: on a shape A kind
  and on the 4CH R3, the power cut at each write of one save (`cut-at
  program:ADDRESS` and `erase:ADDRESS`), then what the firmware reports as it
  starts held against what `read` gives from the same flash. Shape A has 4
  writes and shape D has 4, and 6 at the wrap. About 2 minutes each: 30 minutes
  on one emulator.
- **Nothing a person sees changes**: `Changelog: none`.

### Step 2. Inching and interlock carried to Tasmota

- **Files**:
  - `tools/autoflash/kinds.py`: `Kind.inching` on each kind, `Kind.interlock`;
  - `tools/autoflash/inching.py`: the forms, `relays`, the backup of either
    family;
  - new `tools/autoflash/interlock.py`;
  - `tools/autoflash/motor.py`: `read_backup` moved out;
  - `tools/autoflash/routes/espressif/tasmota.py` (F4): `interlock.set_up_tasmota`;
  - `tools/autoflash/runner.py`: `interlock.left_to_say`;
  - `tools/autoflash/routes/__init__.py`: `interlock.note_running`;
  - `tools/autoflash/run_record.py`: `OPTIONS`;
  - `tools/espressif/emulator/esp8266/fault_suite.py`: F4 done twice gives the
    same, as the Espressif suite's `inching` line says of its own;
  - `docs/what-happens.md` ("Inching", and a part "Interlock"), each kind's
    README, where "stops once it is converted" becomes what is carried to
    Tasmota and still not to ESPHome, `CHANGELOG.md`.
- **First, by hand**: a TH16 R2 with its auto mode on and inching set, to see
  whether it switches off by itself. If it does not, the TH form carries no
  inching from a backup with auto mode on, and says so.
- **Unit tests** (`tests/autoflash/test_inching.py`, new `test_interlock.py`,
  `test_kinds.py`, `routes/espressif/test_tasmota.py`):
  - each form, each number of relays, given and read back;
  - a Dual R2: channels 3 and 4 of its record not given, and logged;
  - interlock on, off, not read, not understood;
  - `PowerOnState 0` with interlock, and left alone without;
  - a fan's kind and one with no relay given nothing;
  - a device come from ESPHome or by an update given nothing from the backup;
  - the step done twice;
  - Tasmota not taking a setting: abort, safe to do again;
  - the record's option, there and back;
  - the kinds' test: every ESP8266 kind with a relay of its own has a form, and
    each `PSF-B04-GL` kind with relays has interlock.
- **Mutation run** on `interlock.py` and what changed of `inching.py`.
- **Proof on the pins**, set through the stub as the app sets it, then converted
  by the tool:

  | Kind | Set | Seen on Tasmota |
  |---|---|---|
  | S20 (shape A) | 3 s | off about 3 s after on; after a power cut |
  | TH16R2 (shape B) | 3 s | the same |
  | MINI (shape A, longer) | 3 s, by its wall switch too | the same |
  | 4CHR3 | 2 s, 3 s, 4 s and 3,600 s on relays 1 to 4 | each on its own pin |
  | 4CHR3 | interlock | one at a time by network and by button; all off after a power cut |
  | Dual R2, its own flash | inching on relay 2 | relay 2 alone |
  | TX3C | interlock | relays 1 to 3 in one group |
  | 4CHR3 on 3.4.1 | interlock | as on 3.8.2 |
  | 4CHR3 | interlock carried, then `PulseTime2 30` typed | both act |

  Nine conversions of about 8 minutes: 75 minutes on one emulator, 25 on three.
- **`emulator_check.py`** on each of the 21 kinds, to show nothing else moved:
  about 15 minutes each on two emulators, 5 hours 15 minutes of machine time,
  under 90 minutes with four checks side by side on eight cores.

### Step 3. ESPHome: the settings

- **Files**:
  - new `devices/shared-esphome/inching-store.yaml`, `inching-packed.yaml`,
    `interlock.yaml`;
  - each of the 21 kinds' `esphome.yaml`: the includes, and on the seven with
    several relays `interlock:` on each GPIO switch;
  - `tools/autoflash/kinds.py`: each kind's `esphome_saved_words`;
  - the 21 images, `firmware.json`, `SHA256SUMS`, `artifacts/README.md`, through
    `update_firmware.py esphome 2026.10.0 --device KEY`;
  - `tests/repo/test_esp8266_identity_room.py`: `uint64_t` in `TYPE_BYTES`, and a
    record with a `uiid` of two characters held to every kind's room, not the
    POW R2's alone;
  - `tests/repo/test_esphome_shared.py`;
  - `devices/shared-esphome/README.md`, each kind's `esphome.md`, `CHANGELOG.md`,
    `docs/espressif-research.md` ("Inching on ESPHome").
- **Unit tests** (`test_esphome_shared.py`, as `DryContactTests`):
  - each ESP8266 kind with `Kind.inching` includes the store once and the
    per-relay file once for each relay, with slots 0 on, and no other config
    does;
  - `interlock.yaml` exactly where `Kind.interlock`, its group every relay;
  - each GPIO switch of those kinds names every relay in its `interlock:`;
  - the store is `uint32_t` exactly on a kind with one relay;
  - the number's longest time and its steps held to `inching.py`'s;
  - `SHARED_ONLY` gains the files' patterns.
- **Proof on the pins**, set from the device's page, on the 4CH R3, the S20 and
  the TX3C:
  - each relay's time, alone and all four together;
  - 0.3 s, 12 s, 3,599.5 s and 16,335.5 s taken and read back;
  - interlock on and off while it runs; relays by network and by button;
  - break before make: the pins read every 5 ms as one relay takes over from
    another, by network and by button;
  - a power cut 3 s after a setting is changed, and one within the 1.5 s;
  - a power cut with interlock on and each power-on state;
  - an update sent while a time runs;
  - the identity still found after each (`identity_problem`).
- **`emulator_check.py`** on each of the 21 kinds: as step 2's, 5 hours 15
  minutes of machine time. A build is minutes in Docker, the first one on a
  machine about 5.

### Step 4. Inching and interlock carried to ESPHome

- **Files**:
  - `tools/autoflash/inching.py`: an ESP8266's ESPHome (no direction, what it
    keeps of a time);
  - `tools/autoflash/interlock.py`: `give_esphome`;
  - `tools/autoflash/routes/espressif/arrived.py` (I2): `interlock.set_up_esphome`;
  - `tools/espressif/emulator/esp8266/fault_suite.py`: I2 done twice;
  - `docs/what-happens.md`, each kind's README and `esphome.md` (the warnings
    that both stop go, but for what 2.8 says), `CHANGELOG.md`.
- **Unit tests**:
  - given and read back, each number of relays;
  - a relay's time given as the device keeps it, both said where they differ;
  - a relay set to come on by itself (from a Tasmota's `PowerOnState 5`) not
    carried, and said;
  - an ESPHome without the settings: said, no abort;
  - one that does not take a value: abort, safe to do again;
  - interlock's power-on states (question 2);
  - the names the tool uses held to the files'.
- **Proof on the pins**: step 2's table again, to ESPHome. 75 minutes on one
  emulator.

### Step 5. The report says how it went

- **Files**: `tools/autoflash/report_data.py`, `tools/repo/report_schema.py`,
  `website/api/migrations/0007_reports_of_4_0_0.sql`, the API's code and tests
  under `website/api/`, `alerts.js`, `docs/what-the-tool-sends.md`,
  `.github/readouts.md`.
- **Tests**: each word of each field from a run; NULL from a run with nothing to
  carry and from an earlier tool; the alert's query; `npm test` in `website/`.

### Step 6. The emulator check holds it

- **Files**: `tools/espressif/emulator/esp8266/check.py`, a new
  `tools/espressif/emulator/esp8266/params.py` (any params sent as the app sends
  them; `switch.py` then calls it) and its `esp8266-emu.sh params`,
  `tools/repo/emulator_check.py` (`InchingDevice` reads an ESP8266's pins from
  `outputs`; `--interlock`), `tests/repo/test_emulator_check.py`,
  `docs/emulator.md`, the emulator's README.
- **What it adds, for a kind with `Kind.inching`**:
  - before each conversion, 3,599.5 s set on every relay of its own through the
    stub (`GOES_OFF`, the ESP32 check's);
  - on each firmware it arrives on: that time read back for each relay, then 2 s
    given to each, the relay switched on and its pin seen to go off;
  - back on Sonoff's firmware: the device reports the inching it had.
- **`emulator_check.py KEY --interlock`**, for a kind with `Kind.interlock`, as
  `--motor` is for a motor: the same two ways with interlock set in place of
  inching. On each firmware: interlock read back; relay 1 then relay 2 switched
  on, and never two pins high; 2 s given to relay 2, which then goes off by
  itself with interlock on; every pin low after a power cut.
- `list` gives each interlock kind a second job, as it gives a motor's copies.
- **Cost**: about 2 minutes more on each of 21 checks, and 7 more checks of about
  15 minutes: 2 hours 30 minutes more machine time for a run of every ESP8266
  kind, and 7 more jobs in CI when a shared file changes.

## 4. What the prototype showed

The 4CH R3's `esphome.yaml` with the store, four `inching-packed.yaml` and the
interlock switch, built with ESPHome 2026.10.0 and installed by the tool
(`--esphome`) on the test copy, twice. All of it tried:

- **Built**: 462,069 bytes of 1,023,984, RAM 44.8 %. Each conversion ended
  `Converted`, the identity's record in its place at the end of the
  preferences, straight after ESPHome's own 71 words.
- **The times**: `Relay 4 inching` given 3, 0.3, 12.3, 3599.5, 16335.5 and 20000
  read back 3, 0.3, 12, 3599.5, 16335.5 and 16335.5.
- **Both together**: with `Interlock` on and `Relay 2 inching` 3, relay 2
  switched on took relay 1 off, and went off 3.0 s later by itself.
- **Break before make**, the pins read about every 5 ms: relay 4 off, relay 1
  on 48 ms later; relay 1 off, relay 2 on 44 ms later. Never two high.
- **Turned off while it ran**, relays 1 and 2 were on together.
- **A power cut 4 s after the settings were changed** kept them: `Interlock` on,
  3 s and 7.5 s, and the relay that was on came back on, its power-on state
  being as it was.
- **A power cut 0.3 s after a change lost that change** and kept what was there
  before. The store is written 1.5 s after a change, because the global saves
  itself once a second. Step 3 either has the global save at once (its
  `update()`), or the pages say a setting takes two seconds to be kept.
- **The first build lost `Interlock` at every power cut**: a template switch
  restores itself off at each start, and that switched it off. With
  `restore_mode: DISABLED` it was kept. The first build also showed each time
  as 0 after a start until it was set again: the number is now published once
  at each start.

The prototype's two files are a sketch, not the files to land: the three in 2.5
are written from this description, with `interlock.yaml` split out of the store's.

## 5. Risks

- **No byte to spare** on the four-relay kinds and the POW R2. A factory record
  longer than 228 bytes would stop a conversion to ESPHome, safely, before
  anything is written. None longer was seen on six public flashes. The room
  test holds every kind to a record of 228.
- **A setting changed less than two seconds before a power cut is lost** on
  ESPHome (section 4). The tool gives its settings at I2, long before the run
  ends, so a run's are kept.
- **Versions not tried** (1.1). The checks on every field stand between an
  unknown layout and a wrong setting.
- **The TH's auto mode** (step 2 tries it first).
- **Size maps 5 and above** are not known. No kind has one.
- **A Tasmota conversion in the ESP8266 emulator can stop** as eboot copies the
  full build over lite ("unsupported ESP8266 ROM service at 0x40000020"), a
  fault of the emulator's being fixed elsewhere. The one conversion to Tasmota
  made for this plan passed. A proof that meets it is run again after a power
  cut, not taken for the tool's.
- **Real boards**: the emulator keeps its pins through a restart, and has no
  second chip. Nothing here says what a real relay does during a conversion,
  nor how a 4CH Pro's second chip gets on with interlock. The READMEs' warning
  not to convert with a motor connected stays.

## 6. Questions for the maintainer

1. **Independent, or inching held back while interlock is on?** Recommend
   independent (2.1): Sonoff's record never has both, Tasmota cannot hold a
   time back, and it is the least code.
2. **`PowerOnState 0`, and each relay's power-on state `Off` on ESPHome, given
   with interlock from a Sonoff backup?** Recommend yes: it is what Sonoff's
   firmware had (it refuses any other with interlock on), and without it a
   motor's relay comes back on after a power cut. The run's end says it.
3. **No direction on an ESP8266's ESPHome?** Recommend none: its Sonoff firmware
   has none and the bits are needed for the times. The cost is that the ESP32
   and ESP8266 pages differ by one setting.
4. **The 15 bits: tenths to 12 s then half seconds, or half seconds
   throughout?** Recommend the first: one line more in the file and in
   `inching.py`, and every Tasmota time under 12 s goes across exactly.
5. **A run back to Sonoff's firmware: say what is left behind?** Recommend a
   line in `docs/what-happens.md` only. The run could say it from
   `note_running`, for about 20 lines more.
6. **Versions not tried: carry where the record passes every check, or only
   from the lowest version seen for the model?** Recommend carrying, with
   `sonoff_settings` reported by version so a surprise shows the next morning.
7. **A second check for each interlock kind (7 more jobs), or for one of them?**
   Recommend each, as the check is the same for every device.
8. **Order with the POW R2's branch.** Recommend that branch first: this work
   then adds its form (shape C), its `uint32_t` store and its image in steps 2
   and 3, and nothing is done twice.
