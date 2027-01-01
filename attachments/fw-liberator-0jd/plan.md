# Plan: fw-liberator-0jd, a Dual R3 with a BL0939 meter

Each fact is marked **[code]** (read in source or in a disassembly), **[seen]**
(in a dump, or by #38's reporter), or **[assumed]**.

## 1. Facts

### The two meters

| | CSE7761 (v1.x) | BL0939 (some v2) |
|---|---|---|
| Pins | ESP TX GPIO25, RX GPIO26 **[code]** Tasmota template, **[seen]** #26 | the same two pins **[seen]** #38, **[code]** Tasmota's v2 template |
| Serial | 38400 8E1 **[code]** | 4800, no parity; ESPHome used with 2 stop bits **[seen]** #38; Tasmota opens it 8N1 **[code]** |
| Protocol | the SoC asks: `A5 reg`, answer and checksum; chip ID `0x776110` at `0x7F` **[code]** | the SoC asks `55 AA`; one 35-byte packet: `55`, IA fast, IA, IB, V, IB fast, P A, P B, CF A, CF B, TPS1, 0, TPS2, 0, checksum = `~(0x55 + the 34 bytes before it)`; writes are `A5 reg 3 bytes checksum` **[code]** ESPHome `bl0939`, Tasmota `xnrg_14`, Sonoff 1.6.1 |
| ESPHome 2026.10.0 | `cse7761`: probes in `setup()`, `mark_failed()` with none; validates the bus as 38400 EVEN 1 **[code]** | `bl0939`: no probe, no bus validation, no scaling option; `setup()` sends six writes **[code]** |
| Tasmota 16.0.0 | `xnrg_19`, GPIO25 `7296`, GPIO26 `7328` **[code]** | `xnrg_14`, `USE_BL09XX` is in the default build (`my_user_config.h`, not undefined for `tasmota32`); template GPIO25 `3200` (Tx), GPIO26 `8128` (BL0939 Rx), checked against the enum **[code]** |

### How Sonoff's firmware tells them apart **[code]**

Read in the public 1.6.1 update file (`public_copies.py`'s pin, SHA-256
`4f14b129...`), disassembled:

- `measureInitialize` holds the meter's type: 0 CSE7761, 1 BL0939, else
  "UNKOWN" (the strings its `AT+CALIB_INFO` answer picks from).
- It first asks its store for a key named `eemctype`. With 0 or 1 there, it
  takes that.
- Otherwise it asks on the wire: the CSE7761's chip ID (`A5 7F`, at the
  CSE7761's settings) and compares the answer with `77 61 10`. On a match,
  type 0. If not, it sets the UART up again, sends `55 AA`, and a packet with
  a good checksum makes it type 1. It stores what it found and tries again
  until one answers.
- So the same firmware version serves both, and neither the version nor
  eWeLink's product model says which meter a unit has. **[code]**
- Where `eemctype` is kept was **not seen**: an emulated Dual R3's
  `user_unusual` after many runs holds only `flashCipher` and
  `finalUserApikey` (**[seen]**, emulator), though the S60's holds `eemcType`
  and `calib_coefficient0` there. No real Dual R3's store has been read here.

### Where the 1.2525 comes from

- Sonoff's 1.6.1 scales a BL0939 by the datasheet's reference circuit, the
  same numbers as ESPHome and Tasmota: Vref 1.218, divider 5 x 390 k + 0.51 k
  (`1950.51`), shunt 1 mOhm; doubles `1.218`, `1950.51`, `40764.81`
  (= 79931 x 0.51), `324004`, `2063.46` (= 4046 x 0.51) sit in its packet
  reader. **[code]** So the factor is **not** a board constant Sonoff knows
  and the others lack: at these constants Sonoff's own raw reading of #38's
  units is also 0.8 of the mains.
- Sonoff's firmware then applies a per-device factory calibration: it reads
  `calib_coefficient0` and `calib_coefficient1` (one per channel; 18 numbers
  each, default `[0,1000000,0, ...]`, the S60's form), hands them to the
  meter's driver (both drivers have the hook), and `bl0939Process` uses that
  table. **[code]** What the 18 numbers are on a real Dual R3, and that their
  order is the S60's (current, voltage, power), is **[assumed]**.
- The reporter scaled voltage, power and energy, not current, and V x I came
  out near W. **[seen]** That is the signature of the voltage path alone. A
  divider of 4 x 390 k gives 1950.51 / 1560.51 = 1.2499, 0.2% from 1.2525.
  **[assumed]**: no public schematic of such a board was found; Tasmota's own
  v2 sample frame reads 238.7 V at the reference constants, so other v2 units
  need no factor.
- So one factor is right for voltage, power and energy, and wrong for
  current; and it is these units' (their board's, or their calibration's),
  not every BL0939 unit's. **Hard-coding 1.2525 would make the v2 units that
  read right today read 25% high.**
- Whether their stores hold a calibration of about 1.25 for voltage and
  power is the one fact that decides the scaling (section 9).

## 2. Design

### ESPHome: one image for both meters

Both configs keep one `uart` (38400 EVEN 1, which `cse7761` validates) and
gain a second sensor platform, `bl0939`, on it, with a little glue. Nothing
of this project's is compiled in beyond YAML lambdas; every call below is
public at 2026.10.0 **[code]**.

1. `on_boot` at priority 700 (before the sensors' 600): the `bl0939` is
   marked failed and its error status cleared, so its `setup()` never runs
   and it sends nothing. A CSE7761 unit sees exactly the bytes it sees today.
2. `cse7761` sets up as now and probes.
3. `on_boot` at priority 500: if `cse7761` did not fail, done: `Meter` says
   `CSE7761`. If it failed: the UART is set to 4800, no parity, 2 stop bits
   (`set_baud_rate`, `set_parity`, `set_stop_bits`, `load_settings`), the
   `bl0939` is reset to construction and set up (its six writes go out now),
   its poll started at 2 s, and `cse7761`'s error status cleared, so the
   status LED stops blinking as for a fault.
4. The `bl0939`'s five sensors are internal. When its last (power 2) comes,
   one lambda publishes voltage, power 1, power 2, current 1, current 2 into
   the existing sensors, in the order the CSE7761 gives them, which
   `derived-power.yaml` relies on. Entity names, filters, energy totals,
   overload limits and the motor build's use of them stay as they are.
5. A diagnostic text sensor `Meter`: `CSE7761`, `BL0939`, or `not found`
   after 10 s with no good packet (error status set again).

This is what Sonoff's firmware does (probe the CSE7761 first, then the
BL0939), and #38's units have already had `cse7761`'s probe sent at them by
3.3.0's image and read fine afterwards **[seen]**.

Where it lives: a new `devices/sonoff-dualr3/meter.yaml`, included by
`esphome.yaml` and `esphome-motor.yaml`, holding the two platforms and the
glue; the 100 lines both configs repeat today go. The tests that look for
`platform: cse7761` in a config follow the include.

Rejected: a build per meter chosen by the tool (four images, a second
adoption config, a choice to get wrong, and a unit adopted in Home Assistant
would still need its owner to pick); two UARTs on the same pins; a component
of this project's (it would repeat 400 lines of upstream's two).
If the glue cannot be made to hold at the pinned version, fall back to the
build per meter, chosen as Tasmota's template is below.

### Tasmota: the tool chooses the template, by trying

Tasmota does not probe: its template names the driver. The Dual R3's kind
gains the BL0939's template as a variant (`7296 -> 3200`, `7328 -> 8128`),
applied as the motor's swaps are (`motor.tasmota_gpio`), and
`motor.tasmota_wiring` and the template's check accept either.

At the step that gives the template (F4):

1. If the run knows the meter (ESPHome's `Meter` as the device leaves
   ESPHome, or this device's record of an earlier run), that template.
2. Otherwise the CSE7761's, as now; after the restart, `Status 10`'s voltage
   above `DEAD_VOLTS` means a CSE7761. (The mains is there whatever the
   relays do, so no output is switched; a motor is safe.)
3. Otherwise the BL0939's; a voltage then means a BL0939.
4. Otherwise the CSE7761's again, and the end of the run and the page say
   the meter was not found and give both templates to try by hand.

Tasmota's defaults for the BL0939 are the reference constants **[code]**, so
a unit like #38's reads 0.8 low on Tasmota too until it is calibrated
(section 2, scaling).

### Scaling

- Default: the reference constants, as Sonoff's, ESPHome's and Tasmota's
  code have them. Right for v2 units on the reference circuit.
- Units like #38's, decided by the reporter's answer:
  - **Their store holds the calibration** (voltage and power near 1.25e6):
    carry it as the S60's is carried. ESPHome: the forwarding lambda
    multiplies each quantity by its `b / 1e6`, per channel, taken from
    Sonoff's NVS while it is there, else given by the tool from the backup
    (`autoflash_calibration`, which the S60's config already has). Tasmota:
    `VoltageCal`, `CurrentCal`, `PowerCal` = default / (b / 1e6), per
    channel, never a default value. `Kind.calibrated_as_s60` becomes a
    calibration kind, the S60's board factor staying the S60's. The same
    then serves CSE7761 units, whose calibration is not carried today.
  - **It does not** (all 1000000, or no such key): the factor is the
    board's and nothing on the device records it. Then the page says how to
    set it: Tasmota's `VoltageSet`/`PowerSet` against a known reading; on
    ESPHome two substitutions in an adopted config (`meter_voltage_scale`,
    `meter_power_scale`, default `1.0`). The end-of-run check cannot tell
    175 V from a true one, so the tool says nothing.

### Owners already converted

- ESPHome, tool's image: run the tool on it again (it installs the new
  build), nothing to choose. Adopted in Home Assistant: change `@v` to the
  release and install; drop any `uart`/`bl0939` overrides of their own.
- Tasmota: run the tool again; it tries the templates.
- #38's two: also take 4.0.0's motor fixes (already said there).

## 3. The meter check, the report

- The check itself does not change: the same `Voltage` and `Power 1` on
  ESPHome, lists on Tasmota. A BL0939 unit that read "no readings" now
  reads.
- `MAINS_VOLTS` is 90: an uncalibrated unit like #38's on 110 to 127 V mains
  reads 88 to 101 V. The relay line then rests on the power. Noted, not
  changed.
- Report: a new field `meter_chip` (`cse7761`, `bl0939`, `not-found`, null
  for other kinds), from ESPHome's `Meter` or the template Tasmota ended on;
  a column in the pending migration (`0007_reports_of_4_0_0.sql`), the
  nightly alert on `not-found`, and a line in the report's docs, as every
  fallback has.
- With the calibration carried, `meter` gains the existing words
  (`stock-nvs`, `from-backup`, `carried-factory`).

## 4. The emulator

A BL0939 stand-in is small and lives **outside the image's hashed files**:
`board.py` runs from the checkout (its own header says so), and the choice
reaches it through a file in the run folder, as the buttons do. Nothing in
`container/`, `patches/`, `emu.Dockerfile`, `UPSTREAM` or
`test_emulator_images.py` changes, so this does not wait for
fw-liberator-uzy and makes no new image.

- `board.Bl0939` (about 60 lines): answers `55 AA` with the packet above at
  the reference constants (230 V, each channel's load while its relay is
  on); ignores everything else, so a CSE7761 probe gets no answer, as on a
  real one. `Wiring.of(kind, meter)` gives it the same pins.
- Run folder file `meter` (`bl0939`, optionally a divider factor such as
  `0.8` for #38's board); `emulator_check.py sonoff-dualr3 --meter bl0939`
  writes it, with `--motor` too.
- The board does not check a UART's speed today. Without that, the emulator
  cannot show that ESPHome changed the UART's settings. A further small
  step, still in `board.py`: the stand-ins answer only while the UART routed
  to them is at their speed, read from the UART's divider through the
  monitor as the GPIO registers are. If that turns out not to be small, it
  is left, and the settings are held by a unit test of the config alone.
- Sonoff's own firmware against the stand-in also shows, for nothing,
  whether and where it stores `eemctype`, and what a stored
  `calib_coefficient` does to its readings.

## 5. Pages and configs

- `BL0930` becomes `BL0939` in `devices/sonoff-dualr3/README.md` (Testing,
  Worth checking, the table), `esphome.md`, both configs' comments and
  `fault_verdicts.py`'s note; "since September 2021" stays only if a source
  for it is found, else "some v2 units".
- README, Testing: #38's real results: two v2 units with a BL0939, in motor
  mode, converted with 3.3.0 to the ESPHome motor build; direction,
  interlock, push-button wall switches and the carried travel times (35 s
  and 34 s against a real 34 to 36 s) right on real shutters; the LED and
  the on-board button not checked; the meter read by the owner's own
  `bl0939` config, voltage and power 0.8 of the mains at the defaults.
- `docs/espressif-research.md`: a section "The Dual R3's meters" with
  section 1's findings and how they were read.
- `esphome.md`, `docs/what-happens.md`, `tools/espressif/emulator/README.md`,
  `docs/emulator.md`, `docs/testing.md`, `CHANGELOG.md` (4.0.0's section).

## 6. What is built again

- `esphome-sonoff-dualr3-imprintable` and `-motor-imprintable`, both, with
  `firmware.json`. Their project version stays `2026.10.0-5` if that build
  has not been released (it has not at 3.3.0), else the next.
- No Tasmota, bridge or installer build; no emulator image.

## 7. Tests, each seen to fail first

Unit:
- `test_board.py`: the BL0939's packet, checksum and scaling as Tasmota's
  and ESPHome's decoders read it; no answer to `A5 7F`; `Wiring.of` with the
  variant.
- `test_kinds.py`: the BL0939 template's two codes against Tasmota 16.0.0's
  enum; `tasmota_wiring` knows all eight templates.
- `test_esphome_shared.py` and the config tests: both configs include
  `meter.yaml`; it names 4800, no parity, 2 stop bits; the `bl0939` is
  silenced before the sensors set up; the forwarding order is voltage,
  powers, currents; no `BL0930` anywhere in tracked files.
- The Tasmota step: a stand-in device that reads 0 V on the first template
  and 230 V on the second ends on the BL0939's; 0 V on both ends on the
  CSE7761's and reports `not-found`; a known meter skips the trial.
- `report_data`: `meter_chip`, and its migration test.
- With calibration: `calibration` for two channels and division for
  Tasmota's BL0939 settings; the ESPHome action's two channels.

Emulator (on the test machines, one per core, stopped after):
- Dual R3 with the BL0939 stand-in: Sonoff to ESPHome, to Tasmota, each to
  the other, back to Sonoff; relay and `--motor`: the end-of-run check
  confirms the switch by the meter and the report says `bl0939`. Fails
  first on today's main ("no readings").
- The same with the CSE7761, unchanged: the serial log shows no BL0939 byte
  sent.
- The usual Dual R3 suite, both builds.

## 8. Order of work

1. `board.py`'s BL0939 and `--meter`, with tests (nothing else needs it to
   land, but every later proof does).
2. `meter.yaml`, both configs, both images; emulator runs both meters.
3. Tasmota's template variant and trial; `meter_chip` in the report.
4. Pages, research, changelog; #38's motor results.
5. After the reporter's answer: the scaling, one way or the other.
6. Reply on #38 once released (draft for the maintainer).

**A smaller change that serves most people:** steps 1 to 4 alone. Every
BL0939 unit then reads on both firmware with nothing asked; only units like
#38's are 20% low in voltage and power until step 5.

## 9. What only a real unit can show, and the question for #38

- That the 4800 baud switch works from this image on a real BL0939 (the
  reporter's own config shows the component and settings do).
- That a real CSE7761 unit is untouched (byte for byte the same on the
  wire, by design; the emulator shows it).
- Tasmota reading a BL0939 on this board at 16.0.0.
- The calibration: what the store holds, and whether carrying it lands
  within 1%.
- The LED and on-board button in motor mode (still unchecked).

Draft, for the maintainer to approve:

> Thanks again. Your report led to the answer on detection, and one thing
> only your units can tell us.
>
> Sonoff's own firmware (1.6.1) scales the BL0939 with the same numbers as
> ESPHome's component, so before its factory calibration it would read your
> mains as about 175 V too. We think your boards' voltage divider differs
> from the reference one (four 390 k resistors in place of five gives
> 1.2499), and that Sonoff corrects it with a calibration stored on each
> unit. If so, the tool can carry it across and no factor is needed.
>
> Could you run this on each unit's Sonoff backup (`flash.bin`) and paste
> the output? It prints calibration numbers only, nothing that identifies
> you or the device:
>
> ```
> grep -a -o '"calib_coefficient[01]":"[^"]*"\|"eemc[tT]ype":[0-9]*' flash.bin | sort -u
> ```
>
> Two more, if you know them:
> - Did the eWeLink app show the right voltage before you converted?
> - Did you leave the current unscaled, and does it agree with a clamp or
>   the Shelly EM?
>
> The next release reads either meter from one build, with nothing to set.
> If you can try it on one unit when it is out, that would confirm it on a
> real BL0939.

## 10. Risks

- The glue leans on ESPHome's component state calls. They are public at the
  pinned version, and a config test pins them; an ESPHome update could move
  them (the update checklist gains a line).
- A `cse7761` that fails its probe on a real CSE7761 unit (none reported)
  would now be followed by the BL0939's six writes at 4800 baud, which a
  CSE7761 at 38400 cannot read as a command, then `Meter: not found`.
- Tasmota's trial costs a BL0939 unit one more restart. In the emulator
  under load Tasmota sometimes misses the CSE7761: the trial then ends
  `not-found` on the CSE7761's template, as today's known miss does.
- Calibration order assumed the S60's: settled by the reporter's numbers
  before any of it is written.
- A unit whose store lost its calibration (converted through Tasmota, no
  backup) stays at the reference scaling; the page says how to set it.

## 11. Open questions for the maintainer

1. **Land steps 1 to 4 before the reporter answers?** Recommended: yes on
   main; release when step 5 is settled, or at once if 4.0.0 should not
   wait.
2. **One image with YAML glue, or a build per meter?** Recommended: one
   image; the build per meter only if the glue does not hold.
3. **Carry the factory calibration for CSE7761 units too** once it is
   carried for the BL0939? Recommended: yes, same code, if a real CSE7761
   store shows numbers other than the defaults; otherwise leave them.
4. **If the store holds no calibration:** substitutions for an adopted
   config, or number entities on the device? Recommended: substitutions
   and Tasmota's `VoltageSet`; no new entities for two known units.
5. **Post the question on #38 now?** Recommended: yes; the answer is the
   only thing step 5 waits for.
