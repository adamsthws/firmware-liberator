# Plan: Tasmota on an ESP8266 starts on its kind's template and options (fw-liberator-gw7, fw-liberator-6vk)

Planned against main 8fb03c4c7, Tasmota 16.0.0 (1c2173927cdf), settings template captured at 15.6.0
(db3ae7e0276f). Nothing was run: every fact is marked **[code]** (read in this repository or in
Tasmota's source at those commits), **[seen]** (in an emulator run the repository records), or
**[assumed]**.

## In short

W1 already writes Tasmota's whole settings record, raw, where Tasmota reads it before it touches a
pin. Today that record is Tasmota's defaults with the Wi-Fi, the interim name, SetOption127, Rule3
and, for lite, SetOption65. Its module is Tasmota's default, Sonoff Basic. Put the kind's template,
`Module 0`, `Module2 0` and the kind's own settings into the same record, and the pins are right
from Tasmota's first instruction that drives one: on lite, through its update, on the full build.
Then F4 must stop resetting the settings (`Reset 4`), which would start Tasmota on Sonoff Basic
again. One rule closes gw7 and 6vk: **on an ESP8266, a Tasmota this tool starts never runs on
settings other than its kind's; W1 writes them, W2 and F4 check them, and nothing resets them.**

The POW R3's GPIO12 is then never driven low on the way to Tasmota, which is better than the
issue's done-when asks.

## Facts

### What Tasmota reads as it starts, and in which order

1. `setup()` calls `SettingsLoad()`, `SettingsDelta()`, then `GpioInit()`, then `SetPowerOnState()`,
   then `WifiConnect()` (tasmota.ino 597 to 747). **[code]**
2. `SettingsLoad()` on an ESP8266 reads the sector at 0xFB000, then 0xFA000 down to 0xF4000, and
   takes the one with the highest `save_flag` whose checksum is right. No sector right, or a
   `cfg_holder` that is not 4617: `SettingsDefault()`, so Sonoff Basic and no Wi-Fi. **[code]**
   W1 writes its record at 0xFB000 and clears an earlier Tasmota's below it (`stale_settings`).
   **[code]**
3. A record of another version is loaded as it is; `SettingsDelta()` moves it on and saves it. From
   15.6.0 to 16.0.0 it changes one shutter flag and nothing of the module, the template or the
   options. **[code]** Official 16.0.0 took the Wi-Fi and SetOption127 from the 15.6.0 record on
   both ESP32 chips **[seen]**, and on the ESP8266 every conversion in the emulator joins the Wi-Fi
   with it **[seen]**.
4. `GpioInit()` takes the pins from `Settings->user_template` where `Settings->module` is 255
   (`USER_MODULE`), else from the module's own table; the driver is the one of
   `Settings->user_template_base` (`SetModuleType`). It drives no relay itself. **[code]**
5. `SetPowerOnState()` is the first that drives a relay's pin: `DigitalWrite` sets it to an output
   and writes `Settings->power` (0 in W1's record), turned round for `Relay_i`. **[code]**
6. Tasmota's own `resetPins()` sets the pins to inputs only after a power-on or an external reset.
   After a restart it leaves them, "to fix relay clicks on restart after OTA"
   (support_esp8266.ino 27 to 43). **[code]** So Tasmota's authors saw a real chip keep its pins
   through a restart; that it does on this board is **[assumed]**.
7. Lite, minimal and the full build share this code. Lite has rules and user templates, and leaves
   out the iFan, energy, RF bridge, L1 and MY92x1 drivers (tasmota_configurations.h). **[code]**
   Minimal cannot change a template and reads one as the others do. **[code]**
8. Lite's update to the full build and an update by way of minimal keep the settings sectors; the
   new build loads the same record. **[code]** **[seen]** (the Wi-Fi and Rule3 come through today).
9. `Reset 4` runs `SettingsDefault()` and keeps only the Wi-Fi's names and passwords: module,
   template, options, Rule3 and OtaUrl go back to defaults. **[code]** The ESP8266 has no Berry, so
   F4's save hook (`at_next_save`) is not taken there: F4 is `Reset 4`, a restart on Sonoff Basic,
   then `Template`, `Module 0`, a second restart. **[code]**
10. The ESP8266's settings template is the record official 15.6.0 saves at its first start with no
    settings: Tasmota's own defaults (update_firmware.py `esp8266_template`). **[code]** Its module
    is 0 (Sonoff Basic), its user template all `GPIO_USER`, base Generic. **[code]** (the file read)
11. `SettingsDefaultSet2()` for the ESP8266 is the same in 15.6.0 and 16.0.0, and no default in
    `my_user_config.h` that a setting takes changed. **[code]** (both diffed) So W1's record is
    already what `Reset 4` would make on 16.0.0, but for what W1 adds. F4's reset buys nothing on
    this route. It was added for the ESP32's safeboot, which saves a partial record
    (archive/docs/reference/automatic-wifi.md). **[code]**

### GPIO12 on a POW R3, relay off as the way begins

| Moment | Today | With this plan | Mark |
|---|---|---|---|
| Power-on: boot ROM, boot.bin or eboot | not driven; the relay's contact is closed with its coil off, so the load is on | the same | [seen] 0.1 to 0.6 s in the emulator; a real board [assumed] |
| Sonoff's firmware | high, off | the same | [seen] |
| Restart into the installer, the installer (B2 to W1, minutes) | as Sonoff's firmware left it: the installer works no pin | the same | [seen] in the emulator; a real chip not known |
| W1's restart, boot ROM, eboot, Tasmota up to `SetPowerOnState` | as left | the same | [code], point 6 |
| Tasmota's first `SetPowerOnState` (lite, or the full build written directly) | driven **low**: the load on | driven **high**: off | [code]; today's [seen] |
| Lite running, its update, eboot's copy, the full build's start | low | high | [code]; today's [seen] |
| F4 | `Reset 4`, a start on Sonoff Basic, low; high only after the template's restart | one restart for the name, high before and after | [code]; today's [seen] |
| Whole way | low for 2 min 18 s and 2 min 20 s | never driven low | today's [seen]; the plan's to be seen |
| End-of-run check | on for 12 s, on purpose | the same | [seen] |

To ESPHome, on a readout, and back to Sonoff's firmware from either: never low until the run's own
check. **[seen]** Nothing here changes them. On an update of Tasmota (U7, U5, U6) the settings are
the person's and hold the template since the conversion, so minimal and the new build drive the pin
as the old one did. **[code]**, not seen: no check watches the pin there.

### A record that is not taken

A wrong checksum, a `cfg_holder` of another release, or a record never written: Tasmota starts on
its defaults, Sonoff Basic, with no Wi-Fi, and raises its own network. **[code]** The tool refuses
a template with either fault before anything is written (`tasmota_settings.problems`, A5), and
`update_firmware.py` holds the pinned release's `cfg_holder` to the template's. **[code]** W1 reads
every block back. **[code]**

## Every ESP8266 kind, by its pins

Sonoff Basic, Tasmota's default module, has button GPIO0, relay 1 on GPIO12 (on while high), LED
GPIO13 (inverted), and sets every other pin but the serial line's and GPIO6 to 11 to an input.
**[code]** So until the template is in, GPIO12 is held low and GPIO0 is a button with Tasmota's
multipress and hold (`WifiConfig`, `Reset 1`).

| Kind | What Sonoff Basic does wrongly until the template | Gap |
|---|---|---|
| **POW R3** | GPIO12 is `Relay_i1`: held low, the load on | **yes, a safety matter** |
| **iFan02** | a second chip drives the key lines, GPIO0 among them; with SetOption1 off a held line runs `Reset 1`, which erases Rule3 (the kept Sonoff identity) and the Wi-Fi (6vk). GPIO12 is the light's line, held low, off | **yes**, 6vk |
| iFan04 | GPIO12 is fan relay 3, held low, off. The light (GPIO9, `Relay_i1`) and the buzzer (GPIO10, inverted) are not touched: Tasmota leaves GPIO6 to 11 alone on Sonoff Basic | none by reading [code]; the check below holds it |
| 4CH, 4CH R3, 4CH Pro R2 and R3, Dual R2, TX 2-gang and 3-gang | relay 1 on GPIO12 held off; relays 2 to 4 not driven, as while the chip starts | none; their switches and interlock are not in force until F4, as today |
| Dual R2 | its wall switches (GPIO0, GPIO9) are not switches yet; GPIO0 is Button1 | none to a load; SwitchMode comes with the template now |
| S20, S26, S26R2, SV, Basic, BASICR2, BASIC2, RF, PS-16, S55, Slampher R2, TX 1-gang, MINI, TH10 R2, TH16 R2, POW, POW R2 | GPIO12 is relay 1, on while high: held off, which is right | none |
| RF Bridge 433, L1 | no relay; GPIO12 is not used in their templates, and is held low | none known; what is on GPIO12 on those boards [assumed] nothing |

So one kind has a relay driven on (POW R3) and one has a second chip on lines Tasmota reads
wrongly (iFan02). The rule below serves all of them alike, and a kind added later with either.

**ESP32 and ESP32-C3 route**, by reading: Tasmota's default module there is Generic, every pin a
user's, so it drives no pin until F4; and F4 puts the template in with `Reset 4`'s own restart
(the Berry save hook). No ESP32 kind has a relay that is on while its pin is low or not driven
(no `Relay_i` in any template). **[code]** Not the same gap. **Beken route**: this project's
OpenBeken driver applies the device's wiring from its own table as it first starts; before that no
pin has a role. **[code]** Not the same gap. Neither is planned here.

## Design

### 1. W1's record holds the kind's settings (`tasmota_settings.py`, `routes/esp8266/tasmota.py`)

`tasmota_settings.for_kind(record, kind)`, on the ESP8266's layout (offsets from
tasmota_types.h, the same in 15.6.0 and 16.0.0 **[code]**), does what `Template {...}`,
`Module 0`, `Module2 0` and the kind's `tasmota_settings()` do:

- `user_template` (0x3FC): the 14 pins of `Kind.tasmota_gpio`, 1 written as `GPIO_USER` (0xFFE0),
  as `JsonTemplate` does, then the flag, 0;
- `user_template_base` (0x71F): `Kind.tasmota_base` less 1;
- the template's name, text 71 (`SET_TEMPLATE_NAME`): `Kind.display_name`;
- `module` (0x474) and `last_module` (0x399): 255; `fallback_module` (0xF42): 255, so a boot loop
  during the conversion cannot drop it to Sonoff Basic either;
- each of `Kind.tasmota_settings()`: `SetOptionN V` as its bit (0 to 31 at 0x010, 50 to 81 at
  0x3A0, 82 to 113 at 0xEF8, 114 to 145 at 0xFB4, 146 on at 0xF74) or its byte (32 to 49 at
  0x2FC); `SwitchModeN V` at 0x4A8 + N - 1. Any other command is a `SettingsError`: a kind cannot
  be given a setting the record cannot hold without a test failing.

`settings_record()` in `routes/esp8266/tasmota.py` applies it before Rule3 and the checksum.
Everything else in W1 stays: where it is written, what is cleared, the read-back. The record's
name stays the interim one, as lite is firmware part way.

### 2. One function says whether a Tasmota is on its kind's settings, and gives them where not

`kind_in_force(device, kind)`: `Template` answers the kind's name, pins, flag and base (all of
them, not the name alone as `template_in_place` compares today), `Module` and `Module2` answer 0,
and `kind_settings_in_force`. Where not: `Template`, then `Backlog Module2 0; Module 0` and the
kind's settings, and the restart waited out, as `give_template` does today. This is the fallback,
and it is said: a report field (`template_by`: `record` or `commands`), a column in the pending
migration, a nightly alert where it is `commands` on a run this release began, and a line in the
docs, as every fallback here is monitored.

- **W2** calls it as soon as Tasmota first answers, before lite is sent its update. On a record
  that was taken it only asks. On a run an earlier release carried to W1, or a Tasmota that lost
  its record, it closes the gap at the first answer, which is the issue's own done-when.
- **F4** calls it again.

### 3. F4 on an ESP8266 no longer resets the settings

`espressif_tasmota.configure_tasmota` takes `reset=False` from the ESP8266's `step_configure`; the
ESP32's is unchanged. F4 then:

1. finds the device on the Wi-Fi, or gives it the Wi-Fi through its own network, as today;
2. `kind_in_force`, as above;
3. gives what the record does not hold, in one `Backlog`: `SaveData 1`, `SetOption127 1`,
   `DeviceName`, `Hostname` (the final name), whose restart it waits out; done already, nothing;
4. checks `template_in_place`, as today, now with the pins;
5. `SetOption65 0`, read back, as today;
6. the update address: `own_update.restore_url`, which must succeed now that no reset puts the
   default back;
7. the identity: Rule3 read; its own, reported kept; missing, put from `kept_elsewhere` (a run an
   earlier release cut after its reset) and read back. The stop "before the reset would erase the
   only copy" goes, with the reset;
8. motor, dry contact, inching, interlock, the meter, the scan at start, as today.

Each part is asked before it is given, so F4 done again gives only what is missing.

### 4. A Tasmota on its template that still goes by the interim name is part way (`detect.py`)

Today a Tasmota with a kind's template is a converted device, and one without is "untemplated".
With the template in from W1, a run begun anew on a device another run left at W2 or F4 would
take lite for a finished conversion. So `_tasmota` returns the part-way kind where the hostname is
the device's interim name (`names.interim_name(mac)`): both lite and the full build have it until
F4 names the device. Such a run goes W2, F4, as from "untemplated" today.

### Power cut at any moment

- **In W1, before sector 0**: the installer starts again; W1 writes what is not right yet. Unchanged.
- **After W1, on lite or the full build, before F4**: Tasmota starts on the record, so on the
  template: after the moment at power-on in which nothing drives the pin, it is driven off. Today
  it is driven on. The run carries on at W2.
- **Lite's update and eboot's copy**: the windows the power-cut table has today, unchanged.
- **In F4**: no reset, so no moment at which the settings are defaults without the Wi-Fi saved
  (`back_after_reset`'s case goes on this route). A cut around the naming restart leaves the
  template in force under either name; F4 done again finishes.
- **A record Tasmota's quick-power-cycle reset erased** (seven cuts in a row, where that reset is
  on: the full build written directly, before F4): the device is on defaults on its own network,
  as today; W2's or F4's `kind_in_force` gives the template by commands once it has the Wi-Fi.
  On lite's route the reset is off until F4.

### A run carried on by an earlier release, or from one

- Carried on by this release from an earlier one's W1: the record has no template. W2 gives it at
  the first answer (part 2). F4 finds it. No reset: that record was defaults too.
- An earlier release's F4 cut after its reset: Rule3 is empty; part 7 puts it back from the run's
  state or the backup, as today.
- A run of this release carried on by an earlier one: its F4 resets and gives the template again.
  It works, with today's gap. Nothing to do.

### A person's own settings

W1 writes only on a conversion from Sonoff's firmware or the installer. An update (U7, U5, U6),
a run on a converted device, and the way back read or keep the settings and are not changed. F4
now resets nothing, so a Tasmota in use that lost its template ("untemplated") keeps its MQTT and
the rest, as it already does.

## Risks

- **A template wrong from the first start.** Today a wrong template does harm only from F4 on, and
  F4 compares its name alone. Now it is in force two minutes sooner, on lite. The harm is the same
  harm, sooner; and a relay's sense wrong in the template and the ESPHome alike is caught by no
  check today (the POW R3's research says so). Countered by part 2 comparing the pins, by the unit
  test that reads the record back into the kind's template, and by the emulator check below. No
  new recovery is needed: the device is on the Wi-Fi with Tasmota's own page.
- **Lite on a module whose driver it lacks** (iFan02, iFan04, RF Bridge, L1, 4CH Pro's buttons are
  in). Lite then treats the iFan02's four relay lines and four key lines as plain relays and
  buttons: all off at its start, and a key line that goes low while lite runs would switch one
  relay alone, not a speed from the fan's table. Today GPIO0 does the same to GPIO12. With
  SetOption1 on, no hold or multipress does more. For the two minutes lite runs; see the open
  questions.
- **The record and the Wi-Fi are one sector.** The template adds about 30 bytes of pins and a name
  of up to 19 to the text pool, which has some 350 bytes free in the template before the Wi-Fi goes in **[code]** (the file read); a name
  that does not fit is a `SettingsError`, turned into W1's stop with nothing written, as the
  identity's is. A mistake in an offset would give a record Tasmota takes, with a wrong setting:
  the unit test below holds each offset against a record a real Tasmota saved.
- **The kept Sonoff identity** is safer: nothing resets Rule3 any more, and SetOption1 is on the
  iFan02 before its second chip can run `Reset 1`.
- **The settings are no longer Tasmota 16.0.0's own defaults by construction**, only by point 11.
  At each Tasmota pin update: diff `SettingsDefaultSet2` and the defaults, or capture the template
  again at that release (`update_firmware.py` says which; its text gains the step).
- **F4's events change** (`settings-reset` and `template by=commands` are no longer sent on this
  route): the ESP8266 fault suite's marks at F4 (`AGAIN_AT`) move to the naming restart, and a new
  phase name goes into `output.PHASES`.

## Tests

### Unit

- `tests/autoflash/test_tasmota_settings.py`: for every ESP8266 kind, `for_kind` on the published
  template gives a record Tasmota takes (`problems` empty), whose fields read back as the kind's
  `tasmota_template()` and `tasmota_settings()`; every other byte but the text pool, the fields
  named above and the checksum is the template's. One record saved by a real Tasmota 16.0.0 after
  `Template`, `Module 0`, `Module2 0`, `SetOption1 1`, `SwitchMode1 3` (captured in the emulator
  once, Wi-Fi blanked, kept under `tests/`) holds the offsets: `for_kind` with those settings must
  equal it in those fields. A setting the record cannot hold raises.
- `tests/autoflash/test_kinds.py`: every ESP8266 kind's `tasmota_settings()` is one `for_kind` takes.
- `tests/autoflash/routes/esp8266/test_tasmota.py`: W1's `settings_record` holds the kind's
  template, module 255 and options, with Rule3 and, for lite, SetOption65 (6vk's done-when); F4
  sends no `Reset`; F4 with all in force sends only the name; F4 and W2 with the template missing
  give it by commands and record `template_by: commands`; F4 done again after each part sends only
  what is missing; the identity put back where Rule3 is empty.
- `tests/autoflash/test_detect.py`: a Tasmota on its kind's template under the interim name is
  part way; under any other name, converted.
- Report, migration and nightly alert tests for `template_by`.

### Emulator (`tools/espressif/emulator/esp8266/check.py`, run by `emulator_check.py <kind>`)

1. **The relays' pins on the way to Tasmota.** On `sonoff>tasmota`, every relay off as it begins,
   the pins are looked at from before the tool starts until its record has F4 done
   (`fault_suite.PinLooks`, with `enabled=` kept beside `high=`). For each of the kind's relays
   (`relay_pins`, `low_while_on`): no look may show its pin driven to where the relay is on.
   It fails if fewer looks were made than one each 0.5 s. The message says for how long:
   "relay 1 (GPIO12) was driven on for 138 s on the way to Tasmota". **On today's code it fails on
   sonoff-powr3** and passes on every other kind, which it then holds.
2. **The kind's settings before F4.** From W1's end the check asks the device `Template`, `Module`
   and each of the kind's settings, over and over; the first whole answer, and every one until the
   run's record has F4 begun, must be the kind's. No answer before F4 began is a failure, never a
   pass. **On today's code it fails on every ESP8266 kind** (Module is Sonoff Basic), and on
   sonoff-ifan02 names SetOption1 (6vk's done-when).
3. **After F4**: `Reset` was never sent (the run's log), the name is the final one, SetOption65 is
   off, Rule3 holds the identity: the checks there are today, unchanged.
4. **Power cuts** (`fault_suite.py`, ESP8266): the cuts it has at W2 and F4, run on sonoff-powr3
   with rule 1 changed to: the pin may be not driven for at most 2 s after a cut, and is never
   driven on. On today's code each fails.
5. **An update** (`update_check.py`) on sonoff-powr3: the relay's pin does not move from U7 to U6.
   It passes today; it holds what is only read.

Kinds to run for the proof: sonoff-powr3 and sonoff-ifan02 (the two with a gap), sonoff-ifan04
(inverted pins on GPIO9 and GPIO10), sonoff-dualr2 (SwitchMode), sonoff-4chpror3 (a driver module),
sonoff-s20 directly and by way of lite, sonoff-rfbridge433 and sonoff-l1 (modules lite has no
driver for). Then the ESP8266 fault suite whole, as F4 changed for every kind.

Once, by hand, in the proof: a converted S20's settings read with Tasmota's own backup, against
one converted by today's code: the two must differ only in what is named here.

### What only a real device can show

- Whether the chip holds GPIO12 through a restart, the boot ROM, eboot's copy and the installer.
- For how long nothing drives the pin after a power-on, and whether the relay's contact closes in it.
- How long Tasmota takes from its start to `SetPowerOnState`.
- That the board's relay is as the sources say.

## Docs

- `devices/sonoff-powr3/README.md` and `research.md`: the paragraph on the way to Tasmota and the
  table's row, with the time the new check measures; the open question on the chip's pins stays.
  Its status stays Readout wanted.
- `devices/sonoff-ifan02/README.md` and `research.md`: SetOption1 from Tasmota's first start.
- `devices/sonoff-s20/README.md`, `docs/espressif-research.md` (W1's record, F4 on the ESP8266,
  the power-cut table, point 11 with its diff), `docs/what-happens.md`, `docs/device-names.md`
  (no reset on this route), `docs/testing.md` and `docs/emulator.md` and the ESP8266 emulator's
  README (the two checks), `tools/repo/update_firmware.py`'s text on a Tasmota pin update.
- The module docstrings of `routes/esp8266/__init__.py` and `tasmota.py`, `PLAIN_DESCRIPTION["F4"]`.
- `CHANGELOG.md`, unreleased: one line, that Tasmota on an ESP8266 device starts with the device's
  template and settings and is restarted once less.
- The report field's page and the pending migration.

## One change or two

One. 6vk alone would still lose SetOption1 at F4's reset, and gw7 alone needs the same record,
the same F4 and the same detection. One branch, three commits, each passing by itself: the
detection of a part-way Tasmota by its interim name; F4 on an ESP8266 without the reset, with
`kind_in_force` in W2 and F4 and the report field; the record holding the kind's settings, with
the emulator checks and the docs. Both issues close with the third. No emulator image changes.

## Open questions

1. **Drop `Reset 4` from F4 for every ESP8266 kind?** Recommended: yes. It is the only way the pin
   is never wrong, the record is Tasmota's own defaults already (points 10 and 11), and one rule
   for every kind is less code than a reset for some. Cost: the check at each Tasmota pin update.
2. **W2 gives the template at the first answer where the record did not?** Recommended: yes. It is
   one call of a function F4 needs anyway, and without it a run carried on from an earlier release
   has today's two minutes.
3. **The iFan02 on lite**, its key lines plain buttons for about two minutes. Recommended: accept
   it, say it on its page, and let the emulator check hold that nothing switches with no key
   pressed. The other way, lite kept on Sonoff Basic with SetOption1 alone for a kind whose driver
   lite lacks, is a second rule.
4. **The POW R3's "connect nothing that must not come on" warning**. Recommended: it stays until a
   real device shows what its pin does through a restart; this change removes only the two minutes.
5. **The same record on the ESP32 route**, which would let its Berry save hook go. Recommended: not
   now; it has no gap. A follow-up issue only if wanted.
