# Plan: the Basic Gen5's relay, driven as its board needs (fw-liberator-rkk)

Planned against `main` at 2eb360554, on 29 December 2026. Nothing was committed or
pushed. Paths are relative to the repository. What was tried was tried in the Beken
emulator on a test computer, on a flash rebuilt from the public S61s dump and the
Basic Gen5's public update file (`rebuild_dump.py`). No real device and no received
readout was looked at, nothing was posted or asked of anyone, and every identifier
below is made up.
Files named `tools/...`, `evidence/...` and `prototype/...` "beside this plan" are
the plan's own helper scripts, the emulator's output and the prototype's changes,
kept with it and not in the repository.

How sure each finding is, is said by one of four words:

- **Photographed**: seen in a published photograph of a real board, which is linked.
- **Tried**: done in the emulator for this plan, the result seen on the chip's pins.
  The emulator has no relay: it shows what a firmware does to P24 and P26, never
  what the board does with them.
- **Read**: read from code, a datasheet or a published page.
- **Inferred**: none of those; the reason is given.

The device switches mains. Where something is not known, this plan says so by name
([10](#10-not-known)).

## Verdict

- **The board has one ordinary relay and two lines to drive it.** A Fanhar
  `W14-1AT DC5V`: one coil, 5 V, 69.4 ohms, 0.36 W, not latching. The Wi-Fi board
  hands the main board two relay lines (`CR1` and `CR2` on one, `RELAY1` and
  `RELAY2` on the other), and beside the coil's pins sit two small transistors, one
  larger resistor and a diode. That is what a circuit that pulls a relay in at full
  voltage and then holds it through a resistor is made of. Photographed, but no
  photograph shows the tracks: which line is which pin, and what the resistor is,
  were not read.
- **Sonoff's firmware drives it in three steps of 30 ms**, exact in its code: P26
  on; P24 on too; P26 off. P24 alone is on while the relay is on. It never drives
  P26 again to hold. The BASIC-1GSP's firmware, on the same driver, does the same
  with the two pins the other way round, so the pattern is Sonoff's design, not
  an accident of one build.
- **Nobody is known to have switched a real one's relay on open firmware.** The
  template's author posted a template and photographs and no word on testing; the
  photographs show the board on a bench, fed from a serial adapter at its `3V3`
  pad, where a 5 V relay cannot work. This project's two real ones never got as far as open
  firmware.
- **What P26 held on does to a real board is not known.** On the likeliest circuit
  it works, with the coil at its full rated power for as long as it is on: within
  the relay's rating, about 2.4 times the heat Sonoff's design leaves in the case
  if the resistor is 100 ohms, on a supply whose margin is not known. On other
  circuits that fit the photographs less well it could fail to hold, or overdrive
  the coil. Nothing found says it is dangerous; nothing found says it is right.
- **Sonoff's own steps are right whatever the circuit is**: the board was made for
  them. So the recommendation is that OpenBeken and ESPHome take those steps,
  exactly: P26 on, P24 on 30 ms later, P26 off 30 ms after that, both off at once.
- **Both were prototyped and seen on the pins** ([4](#4-what-the-prototypes-showed)).
  ESPHome: one new shared file of 50 lines, and the device's switch changed to
  run it. OpenBeken: about 60 lines in the tool's driver, which then drives both
  pins itself. All 32 of their trials show Sonoff's steps; today's images fail the
  same judge.
- **A warning belongs on the device's page now**, before any change
  ([6](#6-the-warning-for-the-devices-page-now)).
- **Found along the way**: `delay()` in a lambda does not compile in ESPHome
  2026.10.0 on a Beken chip ([3.1](#31-esphome)), which wants a pull request to
  ESPHome.

## 1. Findings

### 1.1 The board

| What | Seen | Where | How sure |
|---|---|---|---|
| The relay | `FANHAR W14-1AT DC5V`, `10A 250VAC`, `15A 125VAC`, TV-5 | [the template's thread](https://www.elektroda.com/rtvforum/topic4167932.html), [its photograph](https://obrazki.elektroda.pl/1872130800_1773319780_org.jpg); the same marking on another unit in [CNX Software's review](https://www.cnx-software.com/2025/11/06/review-sonoff-basic-gen5-matter-switch-and-tx-gen2-matter-smart-wall-switch) ([photograph](https://www.cnx-software.com/wp-content/uploads/2025/11/Sonoff_BasicR5_Internal.jpg)) | photographed, two units |
| The two boards | the main board, `BASIC-1GS-PWR V1.0 2025.05.06`; the Wi-Fi board standing in it, `BASIC-1GS-WIFI V1.2 2025.06.06` | the review's photograph; [the thread's](https://obrazki.elektroda.pl/1951815500_1773319780_org.jpg) | photographed |
| The Wi-Fi board's edge pads | printed `CR1`, `CR2`, `UVL`, `KEY`, `P0`, `3V3`, `GND`, with `TX1`, `RX1`, `CEN` and `RF-TEST` above | [the thread's photograph](https://obrazki.elektroda.pl/2992959400_1773319780_org.jpg), the review's | photographed, two units |
| The main board's test points | `RELAY1`, `RELAY2`, `UVL`, `TX`, `RX`, `P0`, `3V3`, `5V`, `GND1` | [the thread's close-up](https://obrazki.elektroda.pl/9472467600_1773319778_org.jpg) | photographed |
| Beside the relay's pins, on the solder side | two three-legged parts `Q1` and `Q2` side by side, small resistors by them (`R14`, `R21`, `R22`), a larger resistor `R20` against them, a diode `D5` | [the thread's photograph of the whole solder side](https://obrazki.elektroda.pl/3681377100_1773319778_org.jpg): small in the frame, the labels legible, no marking on a part legible | photographed, at the limit of the picture |
| No triac, no second relay | the top side holds the relay, three capacitors, a coil, a disc, the button and the terminals; the solder side nothing larger than a regulator | the review's photograph (top), the thread's (solder side) | photographed; what is under the relay is not seen |
| A 470 uF 10 V capacitor beside the relay, `CE3` | 10 V, so on a rail of 5 V or so | the thread's first photograph | photographed |
| The chip | BK7238 | the thread's, and `research.md` | photographed |

**Not seen**: the tracks. No photograph shows which of `CR1` and `CR2` reaches
P26 and which P24, nor what `Q1` and `Q2` each switch, nor `R20`'s value. The FCC
filing ([2APN5-BASIC1GS](https://fccid.io/2APN5-BASIC1GS)) has internal photographs
and no schematic or block diagram among its documents (its list was read; a
confidentiality letter is among them); the photographs themselves were not read
for this plan: fccid.io, fcc.report and the FCC's own site turned the requests
away (HTTP 403, a browser check), and the web archive holds no copy.
`research.md` cites them from an earlier read, for the chip's marking.

`UVL` is a third line between the boards, with `DZ1`, `Q3`, `R24`, `R25`, `R27`
and `C26` beside its test point: by its name and parts a watch on the supply
voltage (inferred). The firmware's use of it was not read.

### 1.2 The relay's datasheet, and the sums

Fanhar's W14 datasheet (2022), [one copy](https://static.chipdip.ru/lib/783/DOC039783985.pdf),
its coil table for the 5 V type (read):

| | |
|---|---|
| Coil resistance | 69.4 ohms, +-10% |
| Rated current, power | 72 mA, 360 mW |
| Operate (pull-in) voltage | 3.75 V or less |
| Release voltage | 0.25 V or more |
| Most it may be given | 6.5 V |
| Operate time, release time | 10 ms or less, 5 ms or less |

The marking reads by its ordering code as: one normally open contact (`1A`), flux
proofed, AgSnO2 contacts (`T`), the standard 360 mW coil. The series has no
latching type: one coil, one table.

So:

- **The coil may be on at 5 V for as long as you like**: that is its rating. 5 V
  for good is 0.36 W in the coil and 72 mA from the 5 V rail.
- **A hold through a resistor R** leaves the coil `5 x 69.4 / (69.4 + R)` volts.
  If `R20` is 100 ohms (not read: an example): 29.5 mA, 2.05 V on the coil, 60 mW
  in it and 87 mW in the resistor, 0.15 W in all, 41% of the 0.36 W. 2.05 V is
  between the 3.75 V by which it must have pulled in and the 0.25 V by which it
  must have let go, where the datasheet promises neither: such a voltage is not
  enough to pull a relay in, and is the usual sort to hold one that is in.
- **Holding at less is a known practice with known costs**
  ([TE's note on reducing coil power](https://www.te.com/en/products/relays-and-contactors/electromechanical-relays/intersection/dc-relay-coil-power-reduction-options.html),
  read): the voltage a relay holds at is "not normally controlled during
  manufacturing nor specified on the datasheet"; less coil power means less hold
  against shock and vibration; and a relay knocked out of a reduced hold "will
  release and fail to re-operate until driven by at least the minimum operate
  voltage again". TE asks for the full voltage for at least 100 ms first; Sonoff
  gives it 60.
- **Sonoff's 60 ms of full voltage** is six times the 10 ms the relay takes to
  operate.
- **So, if the circuit is that one, a hard knock could let the relay go while the
  firmware still says on**, on Sonoff's firmware as on any that takes its steps:
  nothing pulls it in again until it is switched off and on, and the board has
  nothing that reads its contacts (inferred; no report of it was found).

### 1.3 The template, and whether anyone has run one

- **The thread** (read, from the web archive's copy of 5 December 2026:
  elektroda.com itself did not answer) has two posts. The first, of 12 March
  2026, by an account with that one post, is the template and seven photographs,
  with no text of its own: `"26": "Rel;1"`, `"6": "Btn;1"`, `"1": "Btn_n;1"`,
  `"8": "WifiLED;2"`. The second, the next day, is a moderator's link to the pull
  request that put it in OpenBeken's list
  ([webapp #274](https://github.com/OpenBekenIOT/webapp/pull/274), merged 23 March
  2026, no comments).
- **Nothing in it says the relay was switched.** The photographs show the two
  boards out of the case, fine wires soldered to the pads where they join, and a
  USB serial adapter's red and black leads clipped to two of them, the red one's
  at the pad marked `3V3` (by the close-up). A 5 V relay does not work from
  3.3 V. The template's `Rel` on P26 may have come from the chip's pins being
  followed, from the firmware, or from a try on the mains afterwards: the thread
  does not say (not known).
- **No other report was found**: not in OpenBeken's list
  ([devices.json](https://github.com/OpenBekenIOT/webapp/blob/gh-pages/devices.json):
  one entry, the template's), its app's issues, ESPHome's device pages, GitHub's
  issue search, or two searches of the web. Two reviews opened one
  ([CNX Software](https://www.cnx-software.com/2025/11/06/review-sonoff-basic-gen5-matter-switch-and-tx-gen2-matter-smart-wall-switch),
  [Scargill's Tech Blog](https://tech.scargill.net/?p=38021)) and neither flashed
  it. Nothing was found of heat, noise or a relay that did not hold, either way.
- **This project's own**: two real ones reported, neither converted
  (`devices/sonoff-basic-1gs/README.md`).

### 1.4 Sonoff's firmware (1.0.4)

Read in the app taken out of the public update file and placed at `0x10000`, as
`research.md` says; tried on a flash rebuilt from it, every output pin read about
every 4 ms of the device's time (`tools/bgtry.py` beside this plan).

**The code** (read; addresses are 1.0.4's):

- **The config** is built on the stack at `0x2b058` and given to the outlet
  driver's init, `0x36160`: one relay, the two-pin flag set, first pin 26, second
  pin 24, neither inverted. A third pin the driver could switch with the relay is
  turned off in the config (what it is for was not looked into).
- **The steps run on a timer of 30 ms.** The driver's table of timed routines, at
  `0x12d108`, has three rows of (on, period in ms, routine): `(1, 100, 0x35fb1)`,
  `(1, 30, 0x35835)`, `(1, 100, 0x36ba9)`. The middle one is the step routine,
  `0x35834`. With a change waiting it does one thing a call: the first pin on
  (`0x358ce`); at the next call the second pin on (`0x3592c`); at the next the
  first pin off (`0x359a6`), and the change is done. For off it puts both pins off
  in one call (`0x358f0`).
- **Nothing else turns the first pin on.** The setter, `0x35c20`, with the two-pin
  flag set, only marks a change as waiting; with it clear it writes the one pin
  at once, which is the S61's way. So P26 is on for two periods as the relay
  comes on, 60 ms, and at no other time: there is no pulse again while it is on.
- **A step under way is finished first.** The step routine looks at what is
  wanted only between changes, so the three steps are never cut short.
- **The table's first routine, every 100 ms, counts inching down**, 100 ms a
  call. What takes two commands that come close together as one (tried, below)
  was not read.
- **At start-up** the init sets each pin up as an output; the relay is then put as
  its power-on state says by the same steps (tried, below).
- **The driver's two calls around each write** (`0x39a38`, with the pin and 0 or
  1) reach a routine that only returns -1 in this build: a hook for another chip,
  doing nothing here.

**Tried** (28 and 29 December 2026; the first rows are `research.md`'s, tried
again):

| Done | P26 | P24 |
|---|---|---|
| switched on, over the network or by its button, over 20 times | on for 56 to 62 ms | on 27 to 33 ms after P26, and stays |
| told on while on | stays off | stays on |
| switched off | off already | off |
| on, then off within 150 ms, down one connection (8 gaps from 0 to 150 ms) | nothing | nothing: the two are taken as one, and the relay never moves |
| on, then off 300 ms later | the whole 60 ms | on 30 ms after P26, off 250 ms later |
| on, off, on, each within 100 ms of the last | one whole pull-in | on, once |
| on, off, on, 200 ms apart | two whole pull-ins | on 180 ms, off 180 ms, on |
| while on: off, then on within 100 ms | nothing | stays on |
| inching, 0.5 s to go off | the whole 60 ms | off 0.5 s after P26 came on |
| inching, 0.5 s to come on, switched off | the whole 60 ms, 0.5 s later | off, then on again |
| the power back, the relay to come on | on 1.36 s after the chip starts, for about 70 ms | on 35 ms after P26, and stays, through the Wi-Fi joining |
| an update taken (the tool's installer, sent through eWeLink) | off | off from the restart on |

So on Sonoff's firmware a pull-in is never cut short and never repeated, and any
restart, an update's included, lets the relay go until the firmware has started
again.

### 1.5 Other devices on the same driver

Each public Beken update file's app was read the same way (`tools/apps.py`,
`tasks.py`, `outletconf.py`, `near.py` beside this plan). Every one has the same
table with the 30 ms step routine. What each config gives it:

| Device | Firmware | Relay pins | |
|---|---|---|---|
| Basic Gen5 | `FWSW-01-BASICR5-BK7238` 1.0.4 | two: P26 first, P24 held | read, tried |
| BASIC-1GSP | `FWSW-01-BASIC1GSP-BK7238` 1.0.5 | two: **P24 first, P26 held** (`0x2b340`: the flag, then pins 24 and 26; its step routine, `0x3bfe4`, is the same three steps) | read |
| S61 | `FWSW-01-S61-BK7238` 1.0.2 and 1.1.0 | one: P26, held | read; 1.0.2 tried |
| S41 | `FWSW-01-S41-BK7238` 1.0.6 | one: P26, held | read |
| T6-3C | `FWSW-06-SWITCHES-BK7238` 1.0.3 | not read: its config is made at run time, by how many gangs it has | - |

- **The BASIC-1GSP has the same pattern with the pins swapped.** So a map for it
  copied from the Basic Gen5, or the other way, would hold the pull-in pin on.
  Forum titles call its relay a pulse-driven latching one
  (`docs/beken-research.md`); its firmware holds its second pin on for as long as
  the relay is on, which a latching relay does not need. Its board was not looked
  at, and it stays out of this project until it has a map.
- **No open template for either has two pins.** OpenBeken's list has the Basic
  Gen5's alone, with P26; it has no BASIC-1GSP, MINI-1GS, MINI-2GS or S41
  (`tools/devs.py` on its `devices.json`). The MINI-1GSP and MINI-2GS are
  Espressif devices (an ESP32-C6 and an ESP32-C3, by this project's pages) on
  other firmware, not read here: whether theirs drives a relay this way is not
  known.
- **This project's other two-pin relays are another thing**: the TH Elite's and
  POW Elite 20A's latch, a pulse on one pin for on and on another for off
  (`devices/shared-esphome/latching-relay.yaml`), and the dry contact is a second
  output that follows the first. Neither holds a pin on at a lower power.

### 1.6 OpenBeken and ESPHome as they are now

Tried, on the images in `artifacts/` at this commit, each installed by the tool's
own run:

| Done | OpenBeken 1.18.320-2 | ESPHome 2026.10.0-4 |
|---|---|---|
| on | P26 on and held; P24 never driven | the same |
| off | P26 off | the same |
| told on while on | nothing | nothing |
| restarted, or the power back, the relay to come on | P26 on 0.54 s after the chip starts | P26 on 0.33 s after the chip starts |

### 1.7 Through a conversion

Tried, the relay on (P24 high on Sonoff's firmware) as each run began, every pin
but the LED's read throughout (`evidence/conv-pins-82.txt`, `-83.txt`):

- **The relay goes off as Sonoff's firmware restarts into the installer**, about
  a minute into the run, and stays off: for the minute the installer ran, no pin was
  driven. The installer sets no pin (`firmware/helper/README.md`), on any device.
- **Then the final firmware starts.** OpenBeken, on a first start, leaves the
  relay off (it restores the last state, and has none). ESPHome puts it on, 12 s
  after its first start, as its config's default says. The run's own check then
  switches it, and puts it back.

So a conversion switches whatever the device controls off for a minute or more,
and may leave it on or off. The design changes none of this.

## 2. The circuits that fit, and what each way of driving them does

What is known: one 5 V coil; two lines; two transistors, one larger resistor and
a diode by the coil; the firmware has P26 on alone for 30 ms, both for 30 ms, then
P24 alone for as long as the relay is on, and both off for off.

| | A: pull in direct, hold through the resistor | B: hold direct, pull in by something stronger | C: each pin a part of the current |
|---|---|---|---|
| What it is | P26's transistor puts the coil across 5 V; P24's puts it across 5 V through `R20` | P24's transistor puts the coil across 5 V; P26's gives it a kick: a charged capacitor, or a higher rail | each transistor has a resistor of its own; together they pull in, P24's alone holds |
| Fits the photographs | yes: two transistors and one larger resistor | less: nothing is seen to make or store a higher voltage, and the capacitor beside the relay is a 10 V one | less: one larger resistor is seen, not two |
| Fits the firmware | yes | yes | yes |
| **P26 alone, held** (the open firmwares now) | pulls in and holds, the coil at 5 V: 0.36 W, its rating, for as long as it is on; more heat in the case, and 72 mA from the supply where Sonoff's design takes less (about 30 if `R20` is 100 ohms) | a capacitor: pulls in, then lets go as it empties, and the relay drops out or chatters. A higher rail: the coil above its 6.5 V, which overheats it | may not pull in, or pulls in weakly: contacts that close with little force heat under load |
| **P24 alone, held** | about 2 V on the coil: does not pull in. The firmware says on, the load is off | works as any relay, at 0.36 W | holds one that is in; does not pull one in |
| **Both held** | as P26 alone: 0.36 W | as P26 alone, with the hold beside it | pulls in and holds at full current |
| **Sonoff's steps** | right | right | right |

- **Ruled out: a latching relay.** The relay is not one (1.2), and the firmware
  holds a pin on.
- **Ruled out, as far as the photographs go: a triac beside the relay**, switched
  first to spare the contacts. The timing would fit, but no such part is on
  either side, and the firmware switches off with no step at all.
- **A is the likeliest by far** (inferred): it is the textbook circuit, it is what
  the parts seen make, and it explains why Sonoff bothered: less heat in a small
  closed case rated to 40 C, and less from a small supply.

**What this says of each drive:**

- **P26 alone, held, is right on none of the three**, and on A, the likeliest, is
  no worse than running the relay at its own rating. Whether the supply and the
  case are content with that for hours is not known: it is what the board was
  built to avoid.
- **P24 alone is wrong on A and C**: the relay never comes on.
- **No one pin is right on all three. Sonoff's steps are**, and they are the only
  drive a real board is known to have had. That is the answer whatever the board
  turns out to be.

## 3. The design

**Both open firmwares take Sonoff's steps, with its times**: the pull-in pin (P26)
on; 30 ms later the hold pin (P24) on; 30 ms later the pull-in pin off. Off: both
off at once. Told on while on: nothing. A pull-in is always finished, never cut
short; the pull-in pin is on at no other time. As the device starts, both are low
until the firmware puts the relay as it should be, by the same steps.

Each firmware gets it from one shared place, with the device's two pins as its
only data, so a second such device (the BASIC-1GSP, one day) names its pins and
nothing more.

### 3.1 ESPHome

A new shared file, `devices/shared-esphome/pull-in-relay.yaml`, laid out as
`latching-relay.yaml` is, whose design it follows: two `gpio` outputs,
`${relay}_pull_in` and `${relay}_hold`, and a script, `${relay}_coil`, with one
parameter, `turn_on`, that takes the steps in one lambda, waiting 30 ms twice
inside it. The device's relay becomes a `template` switch that runs the script,
as the TH Elite's is:

```yaml
packages:
  pull_in_relay: !include {file: ../shared-esphome/pull-in-relay.yaml, vars: {relay: relay, pull_in_pin: P26, hold_pin: P24}}

switch:
  - id: relay
    platform: template
    name: "Relay"
    optimistic: true
    turn_on_action:
      - script.execute: {id: relay_coil, turn_on: true}
    turn_off_action:
      - script.execute: {id: relay_coil, turn_on: false}
```

- **Why in one call, waiting inside it**: so that nothing of ESPHome's runs
  between the steps. A script with `delay:` actions would let the loop run, and an
  update holds the loop until it is done: it could leave the pull-in pin on for a
  minute. `latching-relay.yaml` waits 75 ms the same way for the same reason.
  ESPHome's log may say the switch took long.
- **Why a template switch, not `platform: output`**: an output switch switches
  itself off as it is set up, even with `restore_mode: DISABLED`
  (`OutputSwitch::setup`, read in 2026.10.0), which publishes a state before
  `relay.yaml`'s start-up has chosen one; a template switch does nothing there, and
  is what `relay.yaml` and `inching.yaml` already work with on the TH Elite. The
  first prototype was an output switch and was changed for this.
- **Told on while on**: the script keeps what it last did and does nothing for the
  same again, as Sonoff's firmware does nothing.
- **Everything else is unchanged**: `relay.yaml` (power-on state, countdown, the
  state written as it switches) and `inching.yaml` extend the switch by its id,
  whatever its platform. The relay's name stays `Relay`, so its saved state, which
  ESPHome keeps under its name, is found by the new build
  (inferred from `docs/home-assistant-adoption.md`, which says the same of a
  rename; not tried: [5](#5-the-steps)'s check tries it).
- **`delay()` does not compile there.** In a lambda on a Beken chip, ESPHome
  2026.10.0 fails with `'delay' is not a member of 'esphome'` (tried). LibreTiny's
  build for Beken defines `delay(ms)` as `delayMilliseconds(ms)` on the compiler's
  command line (`builder/family/beken-72xx.py`), so ESPHome's own
  `inline void delay(uint32_t)` in `components/libretiny/hal.h` is compiled under
  the other name, while the lines ESPHome writes into every Arduino build's
  `main.cpp` turn a lambda's `delay(x)` into `esphome::delay(x)`, which is then not
  there. `latching-relay.yaml` uses `delay(75)`, on ESP32s, where it is fine. The
  prototype calls ESPHome's `delay_microseconds_safe(30000)` instead, which is in
  every platform's build and sleeps but for its last 5 ms. A pull request to
  ESPHome is owed ([9](#9-questions-for-the-maintainer)).

### 3.2 OpenBeken

OpenBeken has no pin role for this (read: `new_pins.h` at the pinned commit has a
relay held on one pin, and a pair pulsed for a latching relay through a bridge
driver, nothing between). Its scripts could pulse a second channel, but they run
on a 25 ms tick, would show a second relay on its page, and live in a startup
command its owner can clear, which already holds inching. So the
tool's own driver, `tools/beken/openbeken/drv_autoflash.c`, drives the two pins
itself, and neither has a role in OpenBeken's config:

- **The device's table names them**: a new field, `two_pin_relay`, pointing at
  `{.pull_in = 26, .hold = 24}`; NULL, as every other device leaves it, for a relay
  on one pin with the relay's role. The Basic Gen5's pin list loses
  `{26, IOR_Relay, 1}`.
- **A timer of the driver's own, every 30 ms, takes Sonoff's steps**, ported from
  its step routine (1.4): a step under way goes on to the next; otherwise, if
  channel 1 is not as the pins were last put, it starts the steps for on or puts
  both pins off. It reads the channel, so it follows every way OpenBeken switches
  one: its page, its button, MQTT, a startup command, the state restored as it
  starts.
- **It writes both pins at every call**, not only as a step changes. So whatever
  else is done to them, such as someone giving P26 the published template's role
  again, the pull-in pin is put right within 30 ms.
- **The channel is made a toggle** (`ChType_Toggle`), which is what OpenBeken's
  page, its `POWER` command and its Home Assistant discovery take for a relay where
  no pin has the role (read: each tests `h_isChannelRelay(i) || type == ChType_Toggle`).
- **An earlier build's config is put right at every start**: if either pin has a
  role (the published template's `Rel` on P26, which this project's builds to now
  set), it is taken off, the channel made a toggle, and the config saved. Nothing
  else of the owner's is touched.
- **In OpenBeken's safe mode nothing is driven**, as OpenBeken itself drives
  nothing there: the timer is not started.

Why not the relay's role on P24 with the driver pulsing P26 beside it: OpenBeken
would put P24 on first, and at a start before the driver knew. That is Sonoff's
steps in another order, which no board is known to have had. Why not leave the
role on P26 and have the driver correct it: it works (4), but the config would
then say something the pins do not do.

### 3.3 Alike, and where they differ

| | Sonoff 1.0.4 | ESPHome | OpenBeken |
|---|---|---|---|
| On | P26; P24 30 ms later; P26 off 30 ms after | the same | the same |
| From being told to P26 on | not measured; its steps come every 30 ms | at once | up to 30 ms |
| Off | both at once | the same | the same |
| Off told during a pull-in | not seen to happen: an off within 150 ms of the on is taken with it, and the relay never moves | waits for the pull-in to end: the loop is in it | waits for the pull-in to end: the timer is in it |
| Told on while on | nothing | nothing | nothing |
| What holds the times | its timer | one call the loop waits for | the driver's timer |

The one difference is how each waits, which is each firmware's own way; a comment
beside each says so.

### 3.4 A restart, a crash, a power cut

| | Sonoff 1.0.4 | ESPHome | OpenBeken |
|---|---|---|---|
| The chip resets (any cause) | both pins stop being driven; the relay lets go | the same | the same |
| From the chip starting to P26 on, the relay to come on | 1.36 s, held by P24 alone at 1.43 s | 0.34 s, held by P24 alone at 0.42 s (0.33 s now) | 0.57 s, held by P24 alone at 0.63 s (0.54 s now) |
| An update | off from the restart until it has started again | the same; `inching.yaml` already switches a relay with a time running before an update | the same |
| A crash in the 60 ms P26 is on | P26 stays on until the watchdog resets the chip | the same exposure | the same exposure |
| Safe mode after repeated failed starts | none | ESPHome's: the relay is not driven | OpenBeken's: the relay is not driven |

**What the pins do while the chip is in reset or its bootloader runs depends on
the board**: whether each transistor's input is pulled down there. Not seen. It
is the same for every firmware, Sonoff's included, so no design here changes it.

### 3.5 Someone who already has one converted

No real one is known to be converted. If one is:

- **OpenBeken from this project, an earlier build**: its config has `Rel` on P26,
  and P26 is held on. Installing the new build (the tool again, or the file from
  `artifacts/` through OpenBeken's own update page) puts it right at its first
  start: the roles are taken off, and the driver takes over (tried with the role
  put back by hand on the prototype: 4).
- **OpenBeken from upstream, with the published template**: P26 held on, and
  nothing of this project's in it to change that. Only a change to OpenBeken's
  list, or to OpenBeken, reaches these ([9](#9-questions-for-the-maintainer)).
- **This project's ESPHome, an earlier build, not adopted**: the tool installs the
  new build over it, as any update of this project's ESPHome.
- **This project's ESPHome, adopted into Home Assistant**: the builder keeps
  building the release the device came from (`@v4.0.0`), with P26 held, until its
  owner changes that line to the release with the fix
  (`docs/home-assistant-adoption.md`, "Taking a fix"). The changelog's line must
  tell them to.

## 4. What the prototypes showed

Both were built in a tree on a test computer by `tools/repo/update_firmware.py`
(ESPHome 2026.10.0 on LibreTiny 1.13.0; OpenBeken at the pinned commit), from the
changes in `prototype/prototype.diff` and the new `pull-in-relay.yaml` beside this
plan, and each was installed by the tool's own unattended run from Sonoff's 1.0.4
with the relay on. Both runs ended `Converted`, their end-of-run checks passing.
The ESPHome image grew by 1,024 bytes, the OpenBeken one by 256. All tried, every
output pin but the LED's read about every 4 ms of the device's time
(`evidence/proto-*.txt`).

| Done | ESPHome prototype | OpenBeken prototype |
|---|---|---|
| on, over the network (the tool's check too) and by its button | P26; P24 28 to 32 ms later; P26 off 28 to 32 ms after: P26 on 56 to 64 ms | the same: P26 on 56 to 64 ms |
| off | both at once | both at once |
| told on while on | nothing | nothing |
| on, off as soon as it answers, on | two whole pull-ins, the relay off 0.5 s between | two whole pull-ins, off 0.3 s between |
| on and off in one command (OpenBeken's `backlog`) | - | nothing: taken as one, as Sonoff's firmware takes them |
| on, off, on in one command | - | one whole pull-in |
| inching, 0.5 s to go off | a whole pull-in; both off 0.5 s after P24 alone | the same, by its startup command |
| inching, 0.5 s to come on, switched off | off; a whole pull-in 0.5 s later | not tried here; the inching work tried it on P26 |
| countdown, 3 s, the relay off | a whole pull-in as it ends | - |
| restarted with the relay on | - | P26 on 0.57 s after the chip starts, P24 28 ms later, P26 off 32 ms after |
| the power back, the relay to come on (as it was) | P26 on 0.34 s after the chip starts; P24 40 ms later; P26 off 40 ms after | as its restart: 0.57 s |
| the power back, power-on state `Off`, the relay on at the cut | no pin driven | - |
| the power back, power-on state `On`, the relay off at the cut | a whole pull-in, 0.34 s after the chip starts | - |
| through the conversion | off from Sonoff's restart; on by a whole pull-in 12 s after its first start (its default); then the check's switches, each a whole pull-in | off from Sonoff's restart, and left off; the check's on and off, close together, gave one whole pull-in, then both off 30 ms after it |

And of the OpenBeken prototype alone:

- **The published template's role put back on P26** (`setPinRole 26 Rel`,
  `setPinChannel 26 1`, as an owner might from OpenBeken's list): switched on,
  P26 came on, P24 40 ms later, and P26 went off 28 ms after that, held by nothing:
  the driver's next call put it right. Switched off: both off.
- **Restarted with that role and the relay on**: the driver's line in the log
  (`AutoflashRelay: P26 and P24 are the driver's, channel 1 a toggle`) a second
  time, and the same pull-in as any start. Switched after it: as before.
- **OpenBeken's own `POWER` and its page's state** worked on the toggle channel,
  which is how the tool's check and these trials switched and read it.

**Every pull-in of both, 32 trials, passes the judge** that fails every trial of
today's images in which the relay comes on (`tools/judge.py` beside this plan, a
first form of step 1's): for those it says the pull-in pin was left on, or that
the hold pin never came on.

What the prototypes did not try: an update from an earlier build with its saved
state (ESPHome), OpenBeken's safe mode, Home Assistant's discovery of the toggle
channel, MQTT, and a real chip.

## 5. The steps

Each is one commit that passes the unit tests and the lint alone. Docs go with the
step they come from. No emulator image changes: the pins are read by a script run
from the checkout in the container, as the board's model is, and nothing under
`tools/bekensim/` or the emulators' `container/` folders is touched.

### Step 0: the page says what is known (docs only; can land today)

- `devices/sonoff-basic-1gs/README.md`: the warning ([6](#6-the-warning-for-the-devices-page-now)),
  and the Relay row.
- `devices/sonoff-basic-1gs/research.md`, "Its relay's pins on Sonoff's
  firmware": the board (1.1), the relay and its datasheet (1.2), the template's
  thread (1.3), the timer's period and the setter (1.4), the BASIC-1GSP (1.5), the
  circuits that fit (2), and what would settle it (7). Its "What it may be" and
  "What would settle it" are replaced by these.
- `docs/beken-research.md`: "Adding a device from a pin map", the BASIC-1GSP's
  line (its firmware's two pins, swapped); "Questions still open", the line on P24
  and P26 (what is now known, what is not).
- Tests: `tests/repo/test_docs_voice.py`, `test_layout.py` and
  `test_device_pages.py` pass as they are; no new test.
- `CHANGELOG.md`: one line, as the page's warning is something people will notice.

### Step 1: the emulator reads a two-pin relay, and holds Sonoff's firmware to it

- `tools/beken/emulator/board.py`: `Wiring` gets `pull_in: int | None = None`.
  The Basic Gen5's becomes `Wiring(relay=24, pull_in=26, buttons=(6,), low=(1,))`:
  `relay` is the pin that is on while the relay is on, which on Sonoff's firmware
  is P24 already. `spec` still gives bekensim `relay` alone. Nothing was found
  that reads `relay` on a board with no meter (the Beken check reads no pin
  today), so the open firmwares, still on P26 until steps 2 and 3, lose nothing by
  it; whoever builds this step confirms that in bekensim's `meter.h` first.
- New `tools/beken/emulator/pin_trace.py`: run in the device's container on one
  connection to bekensim's control port, it writes each change of the output pins
  with the device's own time (`outputs` and `status`, as `tools/bgtry.py`'s reader
  beside this plan does: about 4 ms of the device's time between looks). The
  ESP8266 check's `PinLooks` looks every 0.15 s, too slow for 60 ms.
- New in `tools/repo/emulator_check.py`, beside `LatchingDevice`: `PullInDevice`,
  and `pull_in_problem(trace, on_times, off_times)`, the one judge of a trace:
  - each time the relay came on: the pull-in pin on, the hold pin on while it
    still is, the pull-in pin off again, in that order;
  - the pull-in pin on for no less than `PULL_IN_LEAST` and no more than
    `PULL_IN_MOST` (40 and 120 ms of the device's time: Sonoff's are 56 to 70, and
    a look can be 12 ms late), and the hold pin on within it;
  - the pull-in pin on at no other time: not while the relay stays on, not as it
    goes off, not when told on while on;
  - the hold pin on for as long as the relay is, and both off when it is off;
  - a trace with a gap longer than `LOOKS_APART` in a pull-in is "not seen", a
    failure of the check, never a pass.
  `PullInDevice.problem` switches it over the network and by its button, tells it
  on while on, switches it off and on again as fast as the firmware answers, and
  cuts the power with it on, judging each.
- `tools/beken/emulator/fault_suite.py`, `check_way`: for a kind whose wiring has a
  pull-in pin, on each firmware in a new `PULL_IN_FIRMWARES`, after "its button":
  `PASS  <route>, its relay's two pins: pulled in by P26 and held by P24, in
  Sonoff's steps, each time`. In this step `PULL_IN_FIRMWARES = ("sonoff",)`, and
  the look is also made once on Sonoff's firmware as each way begins, before the
  conversion: the firmware the steps come from is the first thing held to them.
- Unit tests, `tests/repo/test_emulator_check.py` and
  `tests/beken/emulator/test_board.py`, `test_fault_suite.py`:
  - the judge passes Sonoff's own trace (the numbers in 1.4, as a fixture);
  - it fails, each with its own words: the pull-in pin held and the hold pin never
    on (the open firmwares now); the hold pin on first; the hold pin never on; the
    pull-in pin left on after; on too short; on too long; a second pull-in when
    told on while on; the hold pin dropped while on; either pin on when off; a gap
    in the looks across a pull-in;
  - `board.spec` for the Basic Gen5 gives `relay` 24; a kind with no pull-in pin
    is given no such look; the check prints the line, and fails the way on a
    problem (`check_way` with a suite whose `pull_in_problem` returns one).
- **Shown to fail**: before this step's `PULL_IN_FIRMWARES` is widened, run the
  look by hand on today's OpenBeken and ESPHome (`evidence/obknow-82.txt` and
  `espnow-83.txt` are those traces): it must say the pull-in pin was left on.
- Docs: `docs/emulator.md` or `tools/beken/emulator/README.md`, what the check
  now sees; `docs/testing.md` if it lists the looks.

### Step 2: ESPHome drives it in Sonoff's steps

- New `devices/shared-esphome/pull-in-relay.yaml` (`prototype/` beside this plan
  has it); its row in `devices/shared-esphome/README.md`.
- `devices/sonoff-basic-1gs/esphome.yaml`: the include and the template switch
  (3.1); `esphome.md`: what the relay's two pins do.
- `tests/repo/test_esphome_shared.py`: `pull-in-relay.yaml` in `SHARED_ONLY`
  (a config holds no `_pull_in` output of its own); a `PullInRelayTests` as
  `LatchingRelayTests`: each kind whose Beken board has a pull-in pin includes it
  once, on the board's two pins, and no other does; its switch is a template
  switch that runs `${relay}_coil` each way and nothing else; the shared file
  turns the pull-in pin off after its second wait, turns both off for off, and has
  no `delay:` action.
- The image: `tools/repo/update_firmware.py esphome 2026.10.0 --device
  sonoff-basic-1gs`, which rebuilds `artifacts/esphome-sonoff-basic-1gs-*.rbl` and
  writes `firmware.json`, `SHA256SUMS`, `NOTICES.md`, `artifacts/README.md`,
  `esphome.md` and `CHANGELOG.md`. 2026.10.0-4 is unreleased if 4.0.0 is, and is
  then built again under its own version (the tool decides).
- `PULL_IN_FIRMWARES` gains `"esphome"`.
- **The proof**: `tools/repo/emulator_check.py sonoff-basic-1gs`: every way that
  ends on ESPHome prints the new line. One more look, by hand, for what the check
  does not do: an earlier build's device (2026.10.0-4 installed, the relay on,
  power-on state as it was), updated to the new image through ESPHome's own
  update: the relay comes back on by the steps.
- **Shown to fail**: three builds by hand, never committed, each run through the
  look: the shared file without its last `turn_off` ("the pull-in pin was left
  on"); with the two outputs' pins swapped ("the hold pin came on first"); the
  device's switch back on `platform: gpio`, `pin: P26` ("the hold pin never came
  on"). And the unit tests on the same three texts.

### Step 3: OpenBeken drives it in Sonoff's steps

- `tools/beken/openbeken/drv_autoflash.h` and `.c`: the field, the timer, the
  start (3.2; `prototype/prototype.diff`); `README.md` there: what the driver now
  does on a device with a two-pin relay.
- `devices/sonoff-basic-1gs/drv_autoflash_sonoff_basic_1gs.c`: the two pins; no
  relay role in its list; `pins_described`.
- **Every Beken device's OpenBeken is rebuilt**, not the Basic Gen5's alone: the
  driver is a source of each (`firmware.json`'s `sources`), and
  `update_firmware.py inputs` and `tests/repo/test_firmware_pins.py` hold each
  image to the sources it names. `tools/repo/update_firmware.py openbeken
  --every-device`: the S61's, the Orb Socket's, the readout build's and the Basic
  Gen5's. For the other three nothing changes but the hash: their tables leave the
  field NULL.
- Host test: none exists for `drv_autoflash.c` (it is built only into OpenBeken).
  The steps are small enough to lift into a function of their own with no
  OpenBeken in it, `autoflash_relay_step(state, wanted) -> pins`, in a header the
  driver includes, tested on the host as `ef40.h` is (`tests/repo/stock_store`):
  on, off, off asked during each step, on asked during an off, told on while on,
  and that the pull-in pin is on for exactly two calls. Recommended: it is the
  only test of the order that runs without an emulator.
- `PULL_IN_FIRMWARES` gains `"openbeken"`.
- **The proof**: the emulator check, every way that ends on OpenBeken; and each
  other Beken device's check, as every rebuilt image's. By hand: the published
  template's role given to P26 on the new build, and a restart with it (tried
  already: 4).
- **Shown to fail**: three builds by hand through the look: the step for the hold
  pin left out; the two pins swapped in the table; the table's field NULL with the
  role back on P26. And the host test on the step function with each of the first
  two.

### Step 4: the page says what is driven, and how sure it is

- `devices/sonoff-basic-1gs/README.md`: the warning goes; the Relay row and a
  short section say both firmwares take Sonoff's steps, seen in the emulator, and
  that the board's circuit is still not known; "Worth checking" asks a tester for
  what [7](#7-what-an-owner-can-look-at-off-the-mains) lists.
- `research.md`: what the open firmwares now do; `docs/beken-research.md`, line on
  the relay's pin in the inching trials ("the pin is P26, but on the Basic Gen5's
  own firmware P24" becomes: P24 on every firmware).
- `CHANGELOG.md`: one line for owners, with what an adopted ESPHome's owner does
  (3.5).
- `tools/autoflash/kinds.py`: nothing. The status stays testers-wanted, as
  decided.

Steps 2 and 3 are independent of each other; both need step 1.

## 6. The warning for the device's page, now

Yes: a page that says "Relay: P26 by the template" beside a firmware that holds
P26 on should say what that may mean. For `devices/sonoff-basic-1gs/README.md`,
under "Testing", before "Worth checking":

> **Its relay is driven another way than Sonoff's firmware drives it.** OpenBeken
> and ESPHome hold P26 on for as long as the relay is on, as the published
> template has it. Sonoff's firmware has P26 on for 60 ms as the relay comes on,
> and holds P24 on instead ([what was seen](research.md#its-relays-pins-on-sonoffs-firmware)).
> Photographs of the board show one 5 V relay with two transistors and a resistor
> beside it, which is how a relay is pulled in at full power and then held at
> less. If that is the circuit, held on P26 the relay works, with its coil at its
> full rated power, 0.36 W, all the time it is on: the relay is rated for that,
> but the board was built to avoid it, and what its supply and case make of it
> over hours is not known. If it is another circuit, the relay may not stay on.
> No report has reached this project of anyone running one on either firmware.
>
> **If you convert one before this changes**: switch a small load first, stay
> with it, and feel whether the case gets warmer than it did on Sonoff's
> firmware. Stop using it, and go back to Sonoff's firmware (the tool does that),
> if the relay clicks without being switched, lets go by itself, or the case gets
> hot. Whatever you see, [say so](../../CONTRIBUTING.md#reporting): it is what
> this page is waiting for.

and the table's row: `| Relay | P26 held on by OpenBeken and ESPHome, from the
template; Sonoff's own firmware pulls it in by P26 and holds it by P24
([what that may mean](#testing)) |`.

Whether the tool should say it too, before a conversion, is a question
([9](#9-questions-for-the-maintainer)).

## 7. What an owner can look at, off the mains

For `research.md`'s "What would settle it", and for anyone who offers. Written to
be done safely by someone with a multimeter and no more.

> **Before anything: the device is not connected to the mains, and stays that
> way for all of this.** Switch the circuit off, unscrew all four wires from its
> terminals, and take it away from them. Its low-voltage side is not isolated
> from the mains: with it connected, every pad named here can be at mains
> voltage. Wait a minute after disconnecting before you open it, and with the
> meter on DC volts check that the two tall capacitors read under a few volts
> across their legs before you touch the board. Nothing below needs it powered.
>
> 1. **Open it** with the metal piece from its box, and take the board out.
>    Photograph both sides of the main board, straight on and sharp enough to
>    read the small print, and the Wi-Fi board's side with the chip. The
>    photographs alone may settle it.
> 2. **Read three markings**: the relay's (expected `W14-1AT DC5V`); the larger
>    resistor beside `Q1` and `Q2` on the solder side, printed `R20` (three or
>    four digits); `Q1`'s and `Q2`'s own.
> 3. **With the meter on resistance**, one probe on each:
>    - the relay's two coil pins (the pair on fine tracks, not the two on the
>      wide copper that carry the load): about 70 ohms says the coil is the 5 V
>      one;
>    - each coil pin and the `5V` test point, then `GND1`: one coil pin is
>      expected to be joined straight to one of them (under an ohm). Call the
>      other coil pin "the switched end";
>    - the switched end and each leg of `Q1`, then of `Q2`: which transistor has a
>      leg at under an ohm, and which reaches it only through `R20` (the reading
>      is then `R20`'s value);
>    - `RELAY1`, then `RELAY2`, and each leg of `Q1` and `Q2`: each line reaches
>      one transistor through a small resistor (some thousands of ohms);
>    - `RELAY1`, then `RELAY2`, and the Wi-Fi board's pads `CR1` and `CR2`.
> 4. **Write down** which of `RELAY1` and `RELAY2` reaches the transistor joined
>    straight to the coil, and which the one behind `R20`. A reading taken
>    through anything but copper and a resistor can wander: if one makes no
>    sense, say so, and send the photographs.
>
> That says what each line does. Which line is P26 and which P24 is then read
> from the Wi-Fi board's photograph, or measured on Sonoff's firmware by step 5.
>
> 5. **Only if you are used to powering boards on a bench, and still off the
>    mains**: feed 5 V from a USB supply to the `5V` and `GND1` test points.
>    Sonoff's firmware starts; its button switches the relay. With the meter on
>    DC volts: the voltage across the coil's two pins a few seconds after it
>    comes on (about 5 V, or about 2 V), and `RELAY1` and `RELAY2` to `GND1`,
>    with the relay on and with it off. The line at 3.3 V while it is on is
>    P24's.

Step 5 feeds the board's own 5 V rail from outside, which its supply is not
known to mind and which the template's author did at 3.3 V; it is the one step
with any risk to the board, none to the person while the mains is away. Whether
the page offers it is a question.

**What each answer means**: a coil at about 2 V while on, and a transistor
behind `R20` on P24's line, is circuit A: both drives work, Sonoff's is the
cooler. A coil at 5 V while on is circuit B or something not thought of: P26
held on is then wrong, and the warning should say so more strongly.

## 8. Risks

- **The circuit is still inferred.** Everything here makes the open firmwares do
  what Sonoff's does; nothing here proves what the board does with it. Only a
  board looked at (7) does.
- **The emulator has no relay.** The check proves the order and the times on the
  pins, to about 4 ms, in the device's own time; on a busy computer a look comes
  late, which the judge counts as not seen, never as right.
- **Times on a real chip.** ESPHome's wait is, twice, a sleep of 25 ms and a busy
  5 ms; OpenBeken's is a timer of the chip's own system. A pull-in of 60 ms could
  be a few ms longer or shorter on either: it is six times the 10 ms the relay
  needs.
- **ESPHome blocks its loop for 60 ms** at each switch on. The TH Elite's does
  for 75 ms already. Its log warns; the API and the web page wait.
- **A knock could drop a relay held at less than its rating** (1.2), and the
  firmware would not know. That is Sonoff's design, kept; pulling in again now and
  then was thought of and left out, as no board is known to have had it.
- **A crash during the 60 ms** leaves P26 on until the watchdog. So does Sonoff's
  firmware. On circuit A that is seconds at the coil's own rating.
- **OpenBeken without the relay's role on a pin.** Its page, `POWER` and its Home
  Assistant discovery take a toggle channel for a relay (read, and the tool's own
  check passed on it: 4). One part does not: the page that writes a Home Assistant
  YAML to paste in by hand lists relays by role alone (`http_fn_ha_cfg`), and
  would leave it out; another part not looked at may do the same. An
  owner looking at its pin page sees no relay there: `pins_described` and the
  device's page must say why.
- **An owner who moves to upstream OpenBeken** loses the driver: the relay then
  does nothing until they give a pin a role, and the published template gives P26.
- **Every OpenBeken image is rebuilt** for a change that touches one device.
- **`delay_microseconds_safe`** is ESPHome's, in its helpers; if a release drops
  it the build fails, loudly, at the weekly update.
- **The BASIC-1GSP's swapped pins** are a trap for whoever adds it: the shared
  file and the table take the pins by name (`pull_in`, `hold`), not by order.

## 9. Questions for the maintainer

1. **Sonoff's steps exactly, on both?** Recommended: yes. It is the only drive a
   real board has had, it costs 50 lines of YAML and 60 of C, and it holds on
   every circuit in 2.
2. **OpenBeken: the driver owns both pins (3.2), or the published role stays on
   P26 and the driver corrects it?** Recommended: the driver owns them. The other
   is smaller (no change to the config, nothing to put right in an earlier one)
   and was seen to work, but leaves a config that says P26 is the relay while P26
   is low.
3. **The warning (6): on the page now?** Recommended: yes, today, as step 0.
4. **Should the tool say it too**, before it converts a Basic Gen5, until the fix
   is released? Its testers-wanted notice is the same words for every kind
   (`tools/autoflash/testers.py`). Recommended: no: the fix is the next thing
   worked on, and a notice for one kind is code to add and then take out. If a
   release is to go out before steps 2 and 3, then yes.
5. **Section 7's powered look (its step 5): offer it on the page?** Recommended:
   keep it in `research.md` only, and ask a tester for photographs and the
   resistance readings first.
6. **Ask for a tester?** Someone with one open on a bench settles this in ten
   minutes. Recommended: a line in the page's "Worth checking", and in the
   discussion the project already has for reports; no message to the template's
   author or anyone else was sent for this plan.
7. **OpenBeken's list has the template with P26 held.** Recommended: nothing
   until a board has been looked at; then, if P26 held is wrong or wasteful, a
   pull request to its list with what was found, and an entry in
   `docs/upstream-contributions.md`.
8. **ESPHome's `delay()` on Beken (3.1).** Recommended: a pull request to
   ESPHome with the fix and a build that fails without it, recorded in
   `docs/upstream-contributions.md`, and a check in
   `tools/repo/upstream_integration/` so that the shared file goes back to
   `delay()` once the pinned ESPHome has it. A separate issue from this one.
9. **A host test of OpenBeken's step function (step 3)?** Recommended: yes.
10. **The BASIC-1GSP**: its firmware's two pins are now known (1.5). Recommended:
    note it in `docs/beken-research.md` (step 0) and leave the device out, as now.

## 10. Not known

- **The tracks**: which of `CR1`/`RELAY1` and `CR2`/`RELAY2` is P26 and which
  P24; what `Q1` and `Q2` each switch; whether the coil's other end is on 5 V.
- **`R20`'s value**, and so the hold's voltage and power.
- **Whether the transistors' inputs are pulled down** while the chip is in reset.
- **The supply**: its controller, what it can give at 5 V, and how warm the case
  runs with the coil at 0.36 W and a 10 A load at 40 C.
- **Whether the template's author switched a real relay**, for how long, and what
  it did.
- **The FCC filing's internal photographs**: not read this time.
- **`UVL`**: what it is and what the firmware does with it.
- **Firmware 1.0.0 and 1.0.2**, which the two real ones reported: no file of
  either was found, so their relay code was not read.
- **The T6's** relay config.
- **A real BK7238's times** for either prototype.

## Sources

- The template's thread and its photographs:
  https://www.elektroda.com/rtvforum/topic4167932.html (read from
  https://web.archive.org/web/20261205093236/https://www.elektroda.com/rtvforum/topic4167932.html)
- OpenBeken's device list, https://github.com/OpenBekenIOT/webapp (`devices.json`
  on `gh-pages`), and https://github.com/OpenBekenIOT/webapp/pull/274
- CNX Software's review,
  https://www.cnx-software.com/2025/11/06/review-sonoff-basic-gen5-matter-switch-and-tx-gen2-matter-smart-wall-switch
- Scargill's Tech Blog, https://tech.scargill.net/?p=38021
- The FCC filing's list of documents, https://fccid.io/2APN5-BASIC1GS
- Fanhar's W14 datasheet, https://static.chipdip.ru/lib/783/DOC039783985.pdf (and
  the W14T's, https://static.chipdip.ru/lib/811/DOC035811566.pdf, the taller
  type, with the same coil table)
- TE Connectivity, "DC relay coil power reduction options",
  https://www.te.com/en/products/relays-and-contactors/electromechanical-relays/intersection/dc-relay-coil-power-reduction-options.html
- eWeLink's update files as FlashDumps publishes them,
  https://github.com/openshwprojects/FlashDumps (`IoT/zOTAz/eWeLink/`, at the
  commit `tools/autoflash/routes/public_copies.py` pins)
- OpenBeken at the commit `artifacts/firmware.json` pins (`app_commit`):
  `src/new_pins.c`, `new_pins.h`, `user_main.c`, `cmnds/cmd_tasmota.c`,
  `httpserver/http_fns.c`, `hal/bk7231/hal_pins_bk7231.c`
- ESPHome 2026.10.0, in its build image: `components/output/switch/output_switch.cpp`,
  `components/template/output/template_output.h`, `components/libretiny/hal.h`,
  `core/config.py` (`ARDUINO_GLUE_CODE`), `core/helpers.cpp`; LibreTiny 1.13.0,
  `builder/family/beken-72xx.py`
