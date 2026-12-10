# Plan: fw-liberator-xq7.13 - Sonoff iFan02 as a full kind (route A)

Base: main 4da7c5064. Goal: `SONOFF_IFAN02` at Readout wanted, its readout
shown in the ESP8266 emulator, its Tasmota on Tasmota's own iFan02 module and
its ESPHome a fan with three speeds and a light, both exercised by the
emulator check as its siblings' are.

## What was read, and what it settles

- Tasmota 16.0.0: `SetModuleType` takes `user_template_base` as the module
  type while a template is in use, so `Module 0` with `"BASE":44` runs
  `xdrv_22_sonoff_ifan.ino` (`IsModuleIfan`): `FanSpeed 0..3`, relays 2-4 by
  `kIFan02Speed {0,1,3,5}`, `Power0` leaving the fan relays alone, `Status 11`
  giving `POWER1` and `FanSpeed`, and at uptime 4 s a sync
  (`SetDevicePower(1)` then the wanted state). `USE_SONOFF_IFAN` is in the
  full build (`my_user_config.h`), not in lite, which the route only passes
  through. `USE_SONOFF_IFAN_CONFIG` is off, and only the iFan03 reads it, so
  Rule3 (the kept Sonoff identity) is not read as a fan table.
- TEMPLATES.md 16.0.0, line "Sonoff iFan02":
  `[32,1,0,1,226,225,33,34,224,320,35,227,0,0]`, `"BASE":44`. It is the 4CH
  Pro R3's but for GPIO2 (0, not 1).
- Nothing else in the tool assumes BASE 1: `template_in_place`,
  `names_its_tasmota`, `detect._template_name` and the Espressif fault suite's
  `template_ok` go by the template's NAME and `Module` answering `"0"`;
  `motor.tasmota_template` round-trips the JSON. The fault suite's `Generic`
  template (BASE 1) is its own, for the ESP32-C3.
- The run's own end-of-run check switches relay 1 only: Tasmota's `Power`
  (`POWER1` on BASE 44, the light), ESPHome's `/switch/Relay`
  (`esphome.relay`, which `detect._esphome` also finds this project's ESPHome
  by). So the light must stay a switch named `Relay`, or both change.
- `esp8266_identity.esphome_own` counts two words for each saved entity. An
  ESPHome fan or light restoring by itself saves a struct of several words, so
  the count would be wrong. The made-up record is 227 bytes;
  `esphome_room(4)` is 272.
- FlashDumps at the pinned commit has no iFan02 flash or app. Its PSF-B04-GL
  apps are 3.8.2 (`RELEASES`), 3.5.1 (a two-gang's user1) and 3.4.1 (the 4CH
  Pro's). The iFan03/04 file there (FWFAN-FB85) is another build.

## 1. Tasmota

### The module: `Kind.tasmota_base`

`tools/autoflash/kinds.py`:

```python
# Tasmota's module a template is on (its BASE), by Tasmota's own numbers:
# Sonoff Basic, which runs no driver of its own, and Sonoff iFan02, whose
# driver gives the fan its speeds (xdrv_22_sonoff_ifan.ino).
TASMOTA_BASIC, TASMOTA_IFAN02 = 1, 44

class Kind:
    tasmota_base: int = TASMOTA_BASIC
```

`tasmota_template()` writes `"BASE": self.tasmota_base`. No other code
changes for the module. `template_in_place` stays by NAME (a template of this
kind's name on another BASE can only be one a person edited, which the tool
leaves alone, as it does their other settings).

### Settings beyond SwitchMode: `Kind.tasmota_options`

```python
    # Tasmota options it is given after its template, each a command and its
    # value, with why beside the kind: tasmota_settings gives them.
    tasmota_options: tuple[str, ...] = ()
```

`tasmota_settings()` returns the SwitchModes then `tasmota_options`. The
iFan02's is `("SetOption1 1",)`, its comment citing Tasmota #8996 and
`support_button_v4.ino`.

`kind_settings_in_force` (`routes/espressif/tasmota.py`) compares
`str(answer[name])` with the value; `SetOption1` answers `"ON"`. Compare
through one small normaliser (`ON`/`OFF` as `1`/`0`), as
`esp8266/tasmota.step_configure` already takes `SetOption65`'s answer either
way. Check the real answer in the emulator.

**Scope: this kind only.** The evidence (#8996, Blakadder) is for the iFan02.
The 4CH Pro R3's open question (a second chip holding a button's line low
until Tasmota runs `Reset 1`) has no source either way, so it stays open on
its page; the field is there for it if a report answers it. Giving every kind
`SetOption1 1` would change what a held or six-times-pressed button does for
every owner: the maintainer's question (section 7).

### When

F4 only, through the existing `give_kind_settings` after
`configure_tasmota`, never on a run on a device kept on Tasmota. No new step.

### The end-of-run check

Unchanged: `report.check_hardware` sends `Power ON/OFF` and reads `POWER1`,
the light, switched for a few seconds and put back. The fan is not switched:
the check is the same for every kind, and a ceiling fan started for a few
seconds proves nothing more. Add a test in `tests/autoflash/test_report.py`
only if none already covers a `POWER1` answer.

### One finding to settle while building

Blakadder's template is named `Sonoff iFan02`, which is `Kind.name`, and
`names_its_tasmota` accepts the kind's name (for releases before 3.0.0). A
Tasmota someone installed by hand with that template would be taken for one
the tool converted. No ESP8266 kind existed in those releases: check what a
run then does (`runner`, `routes/esp8266/__init__.py`), and if it would write
anything, make the legacy names apply only to the kinds those releases had.
Its own commit if a change is needed.

## 2. ESPHome

### Shape

`devices/sonoff-ifan02/esphome.yaml`, from the 4CH Pro R3's (board
`esp01_1m`, `restore_from_flash: true`, `logger: baud_rate: 0`, status LED
GPIO13 inverted, `base.yaml`, `wifi-esp32.yaml`):

- **Light**: `switch` id `relay`, name `"Relay"`, on GPIO12, with
  `relay.yaml` as every relay has it: power-on state (`Off`, `On`,
  `Last state`), state written as it switches, `Countdown`. Nothing new, and
  the tool's detection and end-of-run check work unchanged.
- **Fan lines**: three `output: platform: gpio` (GPIO5, GPIO4, GPIO15), not
  switches, so nothing can switch one alone from Home Assistant.
- **Fan**: `fan: platform: speed`, id `fan`, name `"Fan"`, `speed_count: 3`,
  over an `output: platform: template` (`type: float`) whose `write_action`
  sets the three lines from the speed table, as ESPHome's device page does.
  The table is the device's own data, in its config.
- **Fan's settings**: a new shared package (below).

### Shared package: `devices/shared-esphome/fan.yaml`

One new file, the fan's counterpart of `relay.yaml`, with
`vars: {fan, name, countdown}`:

- `select` `${fan}_power_on`, `"${name} power-on state"`, the same three
  options, `restore_value: true`, default `Last state`, saved as `relay.yaml`
  saves it;
- `globals` `${fan}_saved` (`int`, `restore_value: true`): the speed, and a
  bit for on, written with `global_preferences->sync()` on the fan's
  `on_state`;
- `fan: - id: !extend ${fan}` with `restore_mode: NO_RESTORE`, so the fan
  saves nothing itself and each saved thing is one value word and one
  checksum word, as `esp8266_identity.esphome_own` counts;
- `on_boot` priority 700, as `relay.yaml`: `Off` leaves it off, `On` turns it
  on at the speed saved, `Last state` as saved; first start: off;
- `number` `"${countdown}"` and a script: after so many seconds
  `fan.toggle`, as a relay's countdown toggles it.

No `light.yaml`: the light is a relay. No shared speed table: the iFan03 and
iFan04 talk to their second chip over a serial line, so only the settings
above are what a later fan could share, and they include `fan.yaml`
unchanged.

To confirm in the build: ESPHome 2026.10.0's `fan.cpp` saves nothing under
`NO_RESTORE`, and the preferences sector read after a start holds
`esphome_own(4)` bytes of ESPHome's own (as the S20's two entities were seen).
If either fails, the alternative is the fan's own restore and
`esphome_own` counting words for each kind, a larger change.

### Power-on state and countdown ("devices behave alike")

Every other kind: each relay has a power-on select (default `Last state`), a
first-start default (`default:` in its include), and a countdown that toggles
it. Proposed here: the light exactly so; the fan the same three options and a
countdown through `fan.yaml`. The maintainer's choices are in section 7.

### Boot resync with the second chip

The device's own, in its config, not shared. As Tasmota's driver does (the
second chip "needs 3 seconds before accepting commands"): once `millis()`
passes 4 s, a script writes the four lines as the second chip's own start has
them (light line high, fan lines low), then at once as the light and fan now
are. It writes the pins through the outputs, not the entities, so nothing is
saved or reported. For that the light's switch is `platform: output` over an
`output: gpio` on GPIO12 (still id `relay`, name `Relay`, `relay.yaml`
applying). ESPHome's page toggles the entities twice instead, which would
write flash twice each start here. Neither was seen on a device; the page
says so.

### Saved entities and the identity room

Relay state, relay power-on, fan saved, fan power-on: four.
`esphome_saved_entities=4`, room 272 bytes, as the Dual R2's.
`tests/repo/test_esp8266_identity_room.py`'s `SAVES` already counts them
(`set_restore_mode(...RESTORE_`, three `restore_value: true`; `NO_RESTORE`
does not match).

### The key lines (GPIO0, 9, 10, 14)

Proposed: four internal `binary_sensor`s, as the 4CH Pro R3's, mirroring
Sonoff's four-channel build and Tasmota's module, where each key toggles its
own line: key 1 toggles the light; keys 2-4 toggle their fan line, and the
fan then takes the speed that combination means (Tasmota's `GetFanspeed`
mapping), so the entity never disagrees with the lines. Presses are ignored
until the resync has run, as #8996 shows the lines moving at power-up. That
the second chip reports its button and radio remote this way is inferred
from the stock build and Tasmota's module, not seen. The smaller alternative
is the maintainer's (section 7).

### Build and pin

`update_firmware.py` builds each kind's `esphome.yaml` (`Kind.esphome_configs`)
with no wiring in: run it for the new kind at ESPHome 2026.10.0, as the 4CH
Pro R3's commit did (`artifacts/`, `firmware.json`, `SHA256SUMS`,
`.gitignore`'s exception, `artifacts/README.md`, `NOTICES.md`).

## 3. The emulator check

The emulator wires GPIO0 as a button and reads the output pins; it has no
second chip. So the check shows each firmware follows and drives those lines
as the sources say, not that a real board's relays follow. The device's page
and research say so.

| Firmware | Pressed and read | Code |
|---|---|---|
| Sonoff's | GPIO0 twice, GPIO12 changes each time | existing `check.relay_problem` (`SONOFF_BUTTON["PSF-B04-GL"]`), unchanged |
| Tasmota | GPIO0 twice, `Power1` changes; then the fan | existing `inputs_problem`; new fan check |
| ESPHome | GPIO0 twice, `/switch/Relay` changes; then the fan | the same |

Sonoff's build has no speeds (it is the four-channel build), so it gets no
fan check; a comment says why.

### The fan check

Data, in `kinds.py`:

```python
    # For a fan: the relays (2 on, by number) on at each speed, off first.
    # Only the emulator's check and the tests ask: Tasmota's module and the
    # kind's ESPHome each hold the table themselves, and tests hold both to this.
    fan_speeds: tuple[tuple[int, ...], ...] = ()
# iFan02: ((), (2,), (2, 3), (2, 4))
```

`tools/repo/emulator_check.py`, on `Device` (the firmware's side, the same
whatever the engine):

- `set_fan(speed)`: Tasmota `FanSpeed n`; ESPHome
  `POST /fan/Fan/turn_on?speed_level=n`, `/fan/Fan/turn_off` for 0.
- `fan()`: Tasmota `FanSpeed` (`{"FanSpeed": n}`); ESPHome `/fan/Fan`
  (`state`, `speed_level`).
- `fan_problem(speeds, lines)`: for each speed 1, 2, 3 then 0: set it, wait
  (`relay_becomes`'s `SHOWS_WITHIN`/`LOOK_EVERY`) until the firmware says
  that speed and `lines()` gives exactly that speed's relays on; relay 1
  must read as before. Returns what is wrong, naming the speed, what the
  firmware said and the lines found.

`tools/espressif/emulator/esp8266/check.py` (the engine's side):

- `output_levels(instance)`: the `control outputs` read that `relay_problem`
  does inline, moved out and used by both.
- `fan_lines(kind)`: each fan relay's GPIO from the template (`board.RELAY1`,
  `board.TEMPLATE_GPIOS`), as `relay_pin` finds relay 1's.
- `fan_problem(instance, firmware)`: None on Sonoff's firmware; else
  `Device.fan_problem` with those lines, after `tasmota_settled`.

`tools/beken/emulator/fault_suite.check_way`: after the button's result,
where `suite.STATS_DEVICE.fan_speeds`, `suite.fan_problem(instance, ends_on)`,
printed as `PASS/FAIL  <route>, its fan: ...`. The Beken suite's own
`fan_problem` says no Beken kind has one, as its `identity_problem` does.

### Shown to fail when broken

- Unit tests with a fake device and fake lines
  (`tests/repo/test_emulator_check.py`,
  `tests/espressif/emulator/esp8266/test_check.py`): a line wrong at one
  speed, the firmware saying another speed, the light changing, no answer,
  each give their own problem; `check_way` fails the way on it.
- In the emulator, once each, recorded in the device's `research.md`:
  the kind with `tasmota_base` 1 (Tasmota has no `FanSpeed`: the Tasmota way
  must FAIL at its fan), and an ESPHome built from the config with speeds 2
  and 3 swapped (the ESPHome way must FAIL at speed 2). Neither is committed.

### With fw-liberator-bip

bip presses each later button for its own relay. For a kind with
`fan_speeds`, relays in that table are not each switched alone on Tasmota or
ESPHome, so bip leaves those buttons to a fan kind's own check (one line in
its step builder, reading `fan_speeds`) and keeps all four pairs on Sonoff's
firmware, read at the pins. This plan presses only button 1, so whichever
lands first, the other needs no rework; `output_levels` is the pin read bip
needs too.

## 4. Test copy and app

- The default: the S26R2's public flash (`flash.DONOR`) with the PSF-B04-GL
  3.8.2 (`RELEASES`), its factory record naming the model, the stub's account
  naming product `IFAN02`. No change to `flash.py`; a line in
  `test_flash.py` beside the TX2C's and 4CH Pro R3's.
- Its uiid there is the donor's, -1; a real one's is 34 by SonoffLAN, not
  exercised.
- A second check on 3.4.1 (`AUTOFLASH_ESP8266_EMU_STOCK_APP`, the 4CH Pro's
  file): worth one run. The iFan02 is the oldest design on this model (its
  schematic is from 2017), so the earliest public app is the nearest stand-in
  for one never updated, and no readout gives its version. 3.5.1 adds
  nothing: the TX 2-gang's run covers it on the same code.
- What no run shows: that a real iFan02 runs this four-channel build at all.
  SonoffLAN driving it as four switches fits; nothing confirms it. Say so on
  its page.

## 5. Tests

`tests/autoflash/test_kinds.py`:
- `tasmota_base` defaults to `TASMOTA_BASIC` for every other kind; the
  iFan02's template is TEMPLATES.md 16.0.0's line whole, GPIO and BASE.
- `tasmota_settings()`: `("SetOption1 1",)` for the iFan02, unchanged for the
  Dual R2, empty elsewhere.
- Matching: `IFAN02`/`ifan02` with PSF-B04-GL found among `EVERY`, not among
  `ALL`; `IFAN03`, `IFAN04`, `IFAN04-H`, `IFAN04-L`, `IFAN`, `IFAN02X`,
  `IFAN2` not taken for it; the Dual R2's "other" list loses `IFAN02`.
- The sibling-difference table: the iFan02 differs from the S20 in
  `tasmota_gpio`, `stock_model`, `tasmota_base`, `tasmota_options`,
  `fan_speeds`, `esphome_saved_entities`.
- `fan_speeds` against Tasmota's `kIFan02Speed` bits, and each relay it names
  is in the template.

`tests/autoflash/routes/espressif/test_tasmota.py`: `give_kind_settings` gives
`SetOption1 1` once and sees it taken from an `"ON"` answer; in place already,
nothing sent; never taken, Abort; `kind_settings_in_force` with `ON`/`OFF`.

`tests/autoflash/routes/esp8266/test_stock.py`: `SONOFF_IFAN02` in the loop
that refuses a device on another firmware model, with the TX2C and 4CH Pro R3.

`tests/repo/test_esphome_shared.py`: a `FAN` include pattern; every `fan:` in
a device's config includes `fan.yaml` and sets no `restore_mode`;
`SHARED_ONLY["fan.yaml"]`; the config's speed table equals `Kind.fan_speeds`;
the first-start set unchanged unless the light's default is chosen `true`.

`tests/repo/test_esp8266_identity_room.py`: no change expected; it must pass
with 4.

The rows the siblings' commits touched: `test_readout.py`,
`test_readout_esp8266.py`, `test_flash_readout.py`,
`tests/ewelink/stub_cloud/test_firmware.py`, `test_check.py`
(`board_inputs`, `relay_pin`, `sonoff_button`, `fan_lines`),
`test_listed_devices.py`, `test_report_schema.py`, `test_site.py`,
`test_device_status.py`. `fault_suite.OFF_THE_PATH` gets a line for each new
Kind field.

Emulator runs that prove it (each exit status read on its own, emulators
stopped after): `emulator_check.py sonoff-ifan02` whole on 3.8.2; again on
3.4.1; the two mutation runs; `emulator_check.py sonoff-dualr2` and
`sonoff-4chpror3` once after the shared commits, to show them unchanged.

## 6. Commits, in order

1. **Kind.tasmota_base** - the field, the constants, `tasmota_template`,
   tests, `OFF_THE_PATH`, a line in `docs/adding-a-device.md`.
   `Changelog: none`.
2. **Kind.tasmota_options** - the field, `tasmota_settings`,
   `kind_settings_in_force`'s answer, tests, `docs/technical-details.md`
   where it describes F4's kind settings. `Changelog: none`.
3. **ESPHome fan.yaml** - the shared file, its README row,
   `test_esphome_shared.py`'s rules (vacuous until a device has a fan, so the
   file's own text is tested as `relay.yaml`'s is). `Changelog: none`.
4. **Emulator check: a fan's speeds** - `Kind.fan_speeds`, `Device.set_fan`,
   `fan`, `fan_problem`, `check.output_levels`, `fan_lines`, `fan_problem`,
   `check_way`, the Beken suite's `fan_problem`, tests, `docs/emulator.md`,
   the ESP8266 emulator's README. `Changelog: none`.
5. *(only if needed)* the legacy template-name finding of section 1.
6. **Sonoff iFan02: Readout wanted** - the kind, `EVERY`, `esphome.yaml`,
   `esphome.md`, `research.md`, its README rewritten ("Where it stops", the
   emulator's limits, what is inferred), `devices/status.json` and
   `device_status.py`'s badge, `devices/listed.json` entry removed,
   `report_schema.py` run, README and `devices/README.md` rows,
   `website/public/llms.txt`, the built ESPHome and its pins, `NOTICES.md`,
   `CHANGELOG.md`, `docs/device-research.md`, `docs/espressif-research.md`
   (the PSF-B04-GL section), the emulator README's rows for both runs, the
   sibling tests, kind comments that list this model's devices.

Each commit tested alone in a detached worktree; landed with
`git merge --ff-only`. No emulator image changes: nothing under the image
hash's folders is touched.

## 7. Risks, and the maintainer's questions

Risks:
- No iFan02 was read or run: the second chip's behaviour (resync, key lines,
  whether lines are levels or edges) is from Tasmota's driver and ESPHome's
  page. The emulator cannot show any of it.
- Between W2 and F4 Tasmota runs on its Sonoff Basic default with
  `SetOption1` off, GPIO0 its button: on a real iFan02 the second chip's key
  line could trigger `WifiConfig 2` or `Reset 1` in that window, losing the
  Wi-Fi and the Rule3 identity (the backup still holds it). Readout wanted
  means no real one is converted yet; before Testers wanted, W1's settings
  record should carry the kind's options too.
- `NO_RESTORE` and one-word saves are assumptions about ESPHome 2026.10.0
  until read and seen (section 2).
- `SetOption1`'s answer format (section 1).

Questions:
1. **SetOption1 1**: this kind only (proposed), or every kind? Everywhere it
   would stop a held button running `Reset 1`, which on an ESP8266 erases the
   kept Sonoff identity, but also removes Tasmota's six-press Wi-Fi recovery.
2. **The light in ESPHome**: a switch named `Relay` with `relay.yaml`
   (proposed: no new machinery, alike on every firmware), or a `light`
   entity, which needs the tool's ESPHome detection and end-of-run check
   taught another name and a `light.yaml`?
3. **First start**: light on, as the second chip's own start has it and as a
   wall switch cutting the power expects (proposed), or off as the other
   ESP8266 kinds? Fan off.
4. **The fan's power-on options**: the relay's three, `On` meaning its last
   speed (proposed), or only `Off` and `Last state`?
5. **A countdown for the fan**: yes, toggling it (proposed), or none?
6. **Key lines in ESPHome**: mirror Tasmota (proposed; the remote and case
   button plausibly keep working), or key 1 only, or none as ESPHome's page
   (least code, nothing inferred, remote and button dead)?
7. **Second run on 3.4.1**: do it (proposed), or 3.8.2 alone?
8. **The end-of-run check**: leave the fan unswitched (proposed)?
