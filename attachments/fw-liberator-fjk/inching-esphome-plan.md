# Plan: inching on ESPHome (fw-liberator-fjk, the ESPHome part)

Read-only plan against `main` at 43a0e44e1. Nothing was written, built or run except `update_firmware.py inputs --warn`, which only reads. Paths are relative to the repository, because the plan goes on a public issue. ESPHome facts are from the source of 2026.10.0, the release every image is pinned to.

## Verdict

It is worth doing, and now is the cheapest time. A new shared file, included only by the kinds whose inching the tool reads, changes 11 images. Seven of them have never been released, three are already stale and due a rebuild for 4.0.0 (fw-liberator-nb8), and only the BASICR4's is a released, current image that gets a new build because of this. Changing `relay.yaml` instead would change 39 images across three chip families and does not fit the ESP8266 devices with three or four relays.

## 1. The shape of the setting

**Recommended: `devices/shared-esphome/inching.yaml`, included once for each relay, giving two entities.**

| Entity | Name | Details |
|---|---|---|
| number | `"${name} inching"` (`Relay inching`, `Relay 2 inching`) | seconds, 0 is off; 0 to 86399.5; step 0.1; `mode: box`; `entity_category: config`; `restore_value: true`; starts at 0 |
| select | `"${name} inching switches it"` | `Off` (goes off a time after it comes on) or `On`; `entity_category: config`; `restore_value: true`; starts at `Off` |

- **Why a number and a select, not two numbers**: Sonoff keeps a state, a time and an action, and this maps onto it one to one. Two numbers both set would make a relay that cycles for ever, which no Sonoff firmware has.
- **Range**: the longest of `inching.FORMS` (86,399.5 s, the ais SDK's). A test holds the file's `max_value` to that constant, so every Sonoff time is taken exactly.
- **Step 0.1, not 0.5**: Tasmota's `PulseTime` counts tenths up to 11.1 s, so a time an owner set there (0.3 s, say) goes across exactly. `NumberCall::perform` enforces only the minimum and maximum, not the step.
- **Mechanism**: one script for each relay, `mode: restart`, run from the relay's `on_state` and from each entity's `on_value`. If the time is over 0, the relay is not where it goes by itself, and the overload has not just tripped, it waits the time and switches. Every change of state restarts it, so a stale timer never fires.
- **Written to flash at once**: `TemplateNumber::control` saves after `on_value` has run, so the file does `delay: 0s` then `global_preferences->sync()`, as `relay.yaml` does for its select. Without it a power cut within `flash_write_interval` (60 s) of the tool's setting loses it.

**Beside what is already shared:**

- **`relay.yaml`'s power-on choice**: unchanged. The template number and select set up at `HARDWARE` priority (800), before `relay.yaml`'s `on_boot` at 700 puts the relay as the choice says. `Switch::publish_state` lets the first publish through, so that fires `on_state` and the time starts whole at each start. This matches Sonoff's firmware and Tasmota.
- **`relay.yaml`'s countdown**: independent. Its toggle is a change of state like any other.
- **`overload.yaml` wins, and is not changed.** The include takes a var `held`: `"false"`, or the overload's held sensor (`id(overload_held).state`, `overload_held_1`, `_2`). The overload's `on_press` switches the relay off while that sensor is true (`StatefulEntityBase::set_new_state` stores the state before the callbacks), so the script, run in the same call, sees it and starts no time. The relay stays off until someone switches it, as the S60's Sonoff firmware does. This needs proving on the pins.
- **`dry-contact.yaml`**: unchanged. The contact follows through the relay's `on_state`; separated, it has no inching, as on Tasmota.
- **`latching-relay.yaml`**: unchanged. Inching calls the template switch's `turn_on` and `turn_off`.
- **Three files extending one switch**: `merge_config` joins lists, and `dry-contact.yaml` already adds an `on_state` beside the device's own.
- **The TH's thermostat**: this project's TH configs have none; Sonoff's auto mode stops with Sonoff's firmware. So the tool does not give a relay that comes on by itself to a TH whose backup has `autoEnable` on, and says so, as on Tasmota.
- **The Dual R3's motor build**: not included, and `esphome-motor.yaml` is not touched; its comment already says neither output may be switched on its own. A test asserts the absence, and the tool gives nothing where `motor.drives(ctx)`.
- **Direction on kinds with two relays**: the select is there on every kind that includes the file. ESPHome has no setting shared between relays, so Tasmota's `comes_on` limit does not apply. From a Sonoff backup it can only arise on kinds with one relay.

## 2. Power cut, restart, update, lost connection

| Event | ESPHome with this design | Sonoff's firmware | Tasmota |
|---|---|---|---|
| Power cut | The running time is lost. It starts whole once the power-on choice has put the relay where inching acts. | The same (`docs/espressif-research.md`, "Inching"). | The same; `PowerOnState 5` for one that comes on. |
| Restart | As a power cut: the same start-up path runs. | Not looked into. | `SetOption0` puts the state back, and `PulseTime` starts. |
| Update | ESPHome receives the whole image inside one call of its loop (`ota_esphome.cpp`), so no timer fires until it restarts. A relay on by inching would stay on through the upload, then pulse again after the restart if its state was saved as on. The motor's build had the same fault (4.0.0's changelog). Recommended: an `ota: on_begin` in the file that puts a relay with a time running to where it would have gone, so the pulse ends early and is not repeated. | Not known. | Not looked into. |
| Lost Wi-Fi or Home Assistant | Nothing. The time runs on the device, and `base.yaml` sets both `reboot_timeout`s to 0 s. | Works over the button. | Runs on the device. |
| Told to come on while on | The time does not start again, because `publish_state` drops a state that has not changed. | S60, POW Elite, POWCT and TH Elite: the same. BASICR4, MINIR4, NSPanel and Dual R3 start it again. | Starts it again. |
| Set while the relay is the other way | Switches back that time after the change. | The S60 family: the same. NSPanel and Dual R3: at once. | Starts on the change. |

The differences go on the owner's page (`docs/what-happens.md`).

## 3. The cost

**Images that change with a new file** (the 11 pinned builds of kinds with `Kind.inching`; the NSPanel's config includes the file but has no pinned build):

| Kind | Pinned build | State today | After |
|---|---|---|---|
| S60, POW Elite, POWCT | -4, -4, -5 | released in 3.3.0; **stale already**, rebuilt for 4.0.0 in any case | next build number |
| TH Elite, Dual R3 (relays) | -5, -5 | -4 released; -5 unreleased | folded into -5 |
| POW Elite 20A, POWR316, TH Elite 16A, THR316, MINIR4 | -1 | never released | folded into -1 |
| BASICR4 | -1 | released in 3.3.0, not stale | **-2, the one new build this causes** |

- **Not changed**: the Dual R3's motor build, every ESP8266 image, every Beken image, and the M5s (`inching=""`; their firmware could not be tried).
- **Still stale for other reasons, not this plan's**: S20, iFan02, S61, Basic Gen5, and the ESP8266 and BK7238 bridges.
- **Proven again for each rebuilt image**: its own `emulator_check.py KEY`, about 12 minutes each (the figure recorded for the Dual R3's relay check, two emulators side by side). A build is "minutes, in Docker", with half an hour for a first one that fetches the toolchain. So 11 builds and 11 checks take about 2 h 15 min one at a time, less side by side within the cores.
- **CI**: `devices/shared-esphome/` and `tools/autoflash/` are in `emulator_check.SHARED`, so CI runs every device's check on the push regardless.

**A new file against a change to `relay.yaml`:**

| | New `inching.yaml` | In `relay.yaml` |
|---|---|---|
| Images changed | 11 | 39 (every pinned build but the L1's and the RF bridge's, and the motor's) |
| Families to prove again | Espressif ESP32 | also 22 ESP8266 kinds (a recorded check took 867 s) and 3 Beken |
| ESP8266 preferences | untouched | breaks the kinds with 3 or 4 relays (below) |
| Reaches kinds whose inching the tool cannot read | no | yes |

**ESP8266 words**: a restored number is 4 bytes and so is a select. Each takes 2 words (`preference_words`), so the setting is **4 words a relay**.

| Relays | `esphome_saved_words` | Room for the identity | Fits (the tests' factory record is 228 bytes) |
|---|---|---|---|
| 1 | 4 to 8 | 272 | yes |
| 2 | 8 to 16 | 240 | yes |
| 3 | 12 to 24 | 208 | **no** |
| 4 | 16 to 32 | 176 | **no** |

**The ESP8266 kinds are left out now.** Their inching is not read (`inching=""`), and fjk has them as a later stage with interlock. That stage needs a packed store, such as one restored global for all relays.

**The rule that devices behave alike**: no "why not" comment goes into the configs left out, since a comment changes an image's fingerprint. `Kind.inching` is the reason, a test keyed on it holds who includes the file (as `DryContactTests` does with `contact_follows`), and the shared README says so.

**The stale-inputs test**: `__version__` is 3.3.0, which is tagged, so it only warns today. Step 1 still lands the config and its images together, because the emulator installs what is in `artifacts/`.

## 4. How the tool sets and reads an ESPHome setting

- **Today**: through the device's web server (`tools/autoflash/esphome.py`). `set_number`, `set_switch` and `set_select` POST to `/number/<name>/set?value=` and the like; `entity()` GETs the value. `motor.set_up_esphome` sets, reads back, tries three times and aborts if not taken. Entities are found by name, so the names are an interface.
- **Given at I2 only** (`arrived.step_esphome_check`). An update never passes I2: its routes are U1 and U2, or X3, D5, I1 and U2. A run on a device already on this release's ESPHome has no steps. So an owner's later change is never overwritten.
- **Which source**, by `run_record.came_from_of`:
  - `sonoff`: the backup.
  - `tasmota`: what Tasmota said as the run began.
  - `esphome`: nothing.
  - not known: nothing given, and the run's end says what the backup has.
- **Order**: the select first for one that comes on, then the number; to clear, the number first. With the number first and 0.5 s, a relay that is on would be switched off before the select arrived.
- **An adopted device** (the owner's builder, from `package_import_url`): it has the setting once the owner builds from a release whose config has it. The web server needs no API key, and a web login is answered where the run was given one (`esphome.use_login`).
- **An earlier build, or `--esphome`, without the entity**: the read gives nothing. At I2 the tool says it was not carried and what to set, and never aborts. On a move away it was not in force, so nothing is carried and only the log says so. An entity that is there but does not take the value aborts, safe to do again, as on Tasmota.
- **A device updated from a build without it** starts at 0. The tool does not add it from the backup then, as with Tasmota ("Converted by 3.3.0 or earlier").

## 5. Beken

- **What the research says**: the S61's stock store has `outlet&conf`, "power-on state, pulse, offBrightness" (`docs/beken-research.md`, the app store table). It names the key and no more.
- **What is not known**: nothing in the repository has tried the Beken firmware's inching, and no Beken kind has an `inching` form.
- **What happens now**: neither this project's ESPHome nor OpenBeken is given it, so an owner who set it very probably loses it, unsaid.
- **Own issue, not this plan's.** Suggested title: "Beken devices: whether a conversion drops inching (`outlet&conf`'s pulse), and carrying it to OpenBeken and ESPHome". Done when its form is seen in the Beken emulator and it is carried or the pages say it is not.

## 6. Build order

Each step is one commit that passes alone. Before each: `python3 tests/run.py` (about 11 s), `tools/repo/lint.py` on what changed, and the ESPHome config check where Docker is there.

### Step 1. ESPHome: an inching setting for each relay on the kinds that keep inching

- **Files**:
  - new `devices/shared-esphome/inching.yaml`;
  - one include for each relay in the `esphome.yaml` of `sonoff-s60`, `-pow-elite`, `-pow-elite-20a`, `-powr316`, `-powct`, `-th-elite`, `-th-elite-16a`, `-thr316`, `-basicr4`, `-minir4`, `-dualr3` (two) and `-nspanel` (two);
  - the 11 images, `firmware.json`, `SHA256SUMS` and `artifacts/README.md`, through `update_firmware.py esphome 2026.10.0` and `--device KEY` only;
  - `devices/shared-esphome/README.md`, each kind's `esphome.md`, `CHANGELOG.md` (4.0.0), and `docs/espressif-research.md` ("Inching", a part on ESPHome with what was seen).
- **Unit tests** (`tests/repo/test_esphome_shared.py`, as `DryContactTests`):
  - each kind with `Kind.inching` includes the file once for each relay, and no other config does, the motor's named;
  - `held` is the overload's sensor exactly where `overload.yaml` is included for that relay, else `"false"`;
  - the file's maximum is the longest of `inching.FORMS`;
  - `SHARED_ONLY` gains the file's patterns;
  - the sync after each entity's `on_value`.
- **By hand on the pins**, set from the device's page. Kinds: Dual R3 (two relays, two overloads), S60 (ESP32-C3, overload), TH Elite (latching relay, dry contact), BASICR4 or MINIR4.
  - both ways, switched over the network, by the button and by a wall switch;
  - times of 0.5 s and 11.5 s; 3,599.5 and 86,399.5 taken and read back;
  - a power cut with each power-on choice, and a restart;
  - the overload tripping a relay set to come on (S60, with a load);
  - an update sent while a time runs;
  - Wi-Fi taken away while a time runs;
  - a countdown beside it;
  - the setting kept through a power cut straight after it is set.
- **`emulator_check.py`** on each of the 11 kinds: about 12 minutes each.

### Step 2. From Sonoff's firmware to ESPHome

- **Files**:
  - `tools/autoflash/inching.py`: `set_up_esphome`; what is said, with an ESPHome line in place of `SET_IT`; the TH auto rule shared with Tasmota's;
  - `tools/autoflash/esphome.py`: one reader of a number's value, which `motor.esphome_setup` then uses too;
  - `tools/autoflash/routes/espressif/arrived.py` (I2);
  - `tools/autoflash/runner.py`: `inching.left_to_say` for ESPHome too;
  - the I2 comment by `RETRY_STEPS`, and the `inching` line in `tools/espressif/emulator/fault_suite.py`;
  - `docs/what-happens.md` ("Inching"), each kind's README "Inching", `CHANGELOG.md`.
- **Unit tests** (`tests/autoflash/test_inching.py`, `test_runner.py`, `routes/espressif/test_arrived.py`):
  - given and read back for each relay, and for each form;
  - the select before the number for one that comes on;
  - a relay with none set left alone;
  - a setting not understood, or a backup not read, said and never guessed;
  - a TH with auto mode on left out and said;
  - a motor's device untouched;
  - a device come from ESPHome or by an update given nothing;
  - what the device ran not known: said, none given;
  - no entity: said, no abort;
  - an entity that does not take the value: abort, safe to do again;
  - the step done twice gives the same;
  - the tool's entity names held to the file's.
- **Mutation run** on `tools/autoflash/inching.py` against every test file that names it, as `docs/testing.md` lays out; changes that can never be caught are named in the commit.
- **By hand on the pins**: inching set through the cloud stub as the app sets it, then converted to ESPHome (about 5 minutes a conversion): Dual R3 both relays; S60 each way; TH Elite with auto on; BASICR4 (the ais record); POWCT (`channel_params`). The tool run again leaves the owner's changed value.
- **`emulator_check.py`**: Dual R3, S60, TH Elite, BASICR4, POWCT, and `sonoff-dualr3 --motor calibrated` (17 to 18 minutes).

### Step 3. Moves between ESPHome and Tasmota

- **Files**:
  - `tools/autoflash/inching.py`: `note_running`, reading Tasmota's `PulseTime<n>` and `PowerOnState`, or ESPHome's two entities; `set_up_tasmota` then gives a device come from ESPHome what was noted, and `set_up_esphome` one come from Tasmota;
  - `tools/autoflash/routes/__init__.py`, beside `motor.note_running`;
  - `tools/autoflash/run_record.py`: `OPTIONS` gains `"inching"`, so a run carried on from another computer keeps what was noted;
  - `docs/what-happens.md`, which drops "On ESPHome it is not carried across"; `CHANGELOG.md`.
- **Unit tests**:
  - each direction;
  - 0 on the firmware it leaves carried as none, never the backup's;
  - an ESPHome time Tasmota has no value for given as the longest not longer, both said;
  - one that comes on, to Tasmota, only where `comes_on(kind)`;
  - a firmware that does not answer: not known, said;
  - an earlier build without the entity: nothing, logged;
  - the record's option, there and back.
- **By hand on the pins**: Dual R3 and S60, both moves, the owner's value changed on the first firmware and found on the second.
- **`emulator_check.py`**: the same set as step 2. Its two ways are these two moves.

### Step 4. The emulator check holds it from then on

- **Files**: `tools/repo/emulator_check.py`, `tests/repo/test_emulator_check.py`, `docs/emulator.md`.
- **What it does**, for a kind with `Kind.inching`:
  - sets 3,599.5 s, goes off, through the stub before the conversion (`stub_server.set_params`);
  - reads it back on each final firmware and after each move: 3,599.5 on ESPHome, 3,599 on Tasmota;
  - sets 2 s there, switches the relay on and sees the pin go off;
  - clears it.
- **Why that time**: it is longer than the check itself, so no other look is disturbed. The comes-on way stays a hand proof, since `PowerOnState 5` would change the check's power-cut looks.
- **Runs**: every kind with inching, about 12 minutes each, and one Beken and one ESP8266 kind to show theirs unchanged.

Steps 2 to 4 change no image.

## Risks

- **A relay that comes on by itself beside the overload.** The `held` test rests on the order of two callbacks in one call. It must be seen on the S60's pins before anything else lands.
- **Start-up order.** The script first runs from the number's own publish, before the relay has a state. The restart on the relay's first publish corrects it, and the power-cut looks prove it for each power-on choice.
- **Names are fixed once published**: the tool finds entities by name and Home Assistant makes entity ids from them.
- **Two `ota: - platform: esphome` entries** (base's and the file's `on_begin`). The iFan04 and the motor's build already have this and build; the config check proves it here.
- **Short times and the end-of-run check**: with half a second the relay is back before the meter is read (`Switches (meter unchanged)`), as on Tasmota. The page says so.
- **Not verified in this plan**: that the web server takes a number named with spaces (the motor's `Open duration` goes that way today); and whether an ESPHome release move is due (`update_firmware.py due` asks the network and was not run).
- **The ESP8266 and Beken owners still lose inching.** The pages keep saying so for the ESP8266 kinds; nothing says so yet for Beken.

## Decisions for the maintainer

1. **A new shared file on the kinds that keep inching, or `relay.yaml` for every relay.** Recommend the new file: 11 images against 39, no ESP8266 or Beken proof, and the ESP8266 kinds with 3 or 4 relays cannot take 4 words a relay.
2. **A number and a direction select, two numbers, or the number alone.** Recommend number and select: it is Sonoff's own shape, and the number alone would drop "on after off", which Tasmota carries.
3. **The names**: `Relay inching` and `Relay inching switches it` (`Off`, `On`). Recommend deciding before step 1, because they cannot change later without a new entity in Home Assistant.
4. **Step 0.1 s and a maximum of 86,399.5 s.** Recommend both: every Sonoff and Tasmota time goes across exactly.
5. **End a running time as an update begins.** Recommend yes: otherwise a pulse is stretched by the upload and repeated after the restart.
6. **Told to come on while on, the time does not start again.** Recommend accepting and saying it: it is the S60 family's behaviour, and changing it means code in each device's switch.
7. **A TH with auto mode on gets no relay that comes on by itself on ESPHome.** Recommend the same rule as Tasmota, for the same reason: no thermostat is left to turn a heater off.
8. **A committed emulator check (step 4), or hand proof only.** Recommend step 4: no test copy has inching set, so nothing else would notice it break.
9. **The report field** (`inching`: carried, not all carried, not read, with the direction). Recommend a change of its own, since it goes into 4.0.0's one migration file.
10. **When to build.** Recommend step 1's builds together with the three stale Espressif ones nb8 needs, as they are the same builds. If an ESPHome release move lands first, step 1's config rides that rebuild, but the proof needs built images either way.
11. **Open the Beken issue** (section 5) and note on fjk that the ESP8266 stage needs a packed store.

### Critical Files for Implementation

- `devices/shared-esphome/inching.yaml` (new; `relay.yaml`, `overload.yaml` and `dry-contact.yaml` are its models)
- `tools/autoflash/inching.py`
- `tools/autoflash/routes/espressif/arrived.py`
- `tests/repo/test_esphome_shared.py`
- `tools/repo/emulator_check.py`
