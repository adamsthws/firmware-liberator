# Sonoff Dual R3

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-dualr3.json)](README.md)

## Testing

**For real:** two Dual R3s, PCB v1.x with the CSE7761 meter, went from
Sonoff's firmware to ESPHome over the air with release 3.3.0, as their owner
reported, each passing the tool's end-of-run checks. Both then took an ESPHome
build of the owner's own, which switched both relays and read the meter on
both channels, about 239 V. Sonoff's settings had one in motor mode: the tool
read that from its backup and installed the motor build, a cover with its two
outputs interlocked ([a motor](#a-motor)). Another went from Sonoff's
firmware to Tasmota with release 3.3.0, as its run's report showed.

**In the emulator:** it converts from eWeLink's public firmware for it, put on
the TH Elite's flash, as no dump of a real one is published, with its own
settings in relay mode
([its work mode](../../docs/espressif-research.md#the-dual-r3s-work-mode)). The
emulator has none of its hardware but its CSE7761 meter, which ESPHome reads,
and its button and wall switches, which it presses: on Tasmota and on ESPHome
the button toggled relay 1, and S1 and S2 each toggled their own relay as
they closed and as they opened. The rest of its wiring below is what its
sources say, not what was seen.
Its firmware (1.6.1) reports its Wi-Fi MAC to the cloud (`staMac`) as 12 hex
digits with no separators, as the emulator's stand-in for eWeLink saw: the
tool finds the device on your network by that MAC, written either way.

**Worth checking:** a unit with the BL0930 meter, made since September 2021,
and whether the wall switches, the button and the LED work. On a motor,
[these checks](#checking-it-on-your-motor) cover what the conversion carries
across.

## The device

Sonoff's two-channel inline switch with a power meter.

| | |
|---|---|
| Chip | ESP32 |
| Firmware name | `FWSWES-E32DR3-DUALR3-ESP32D0WDV3` |
| Flash | not known |
| Stock model | not known as its own: its firmware (1.6.1) calls itself `E32-2SW-P0`, as a real one showed, a name other devices' firmware shares, so eWeLink's product model alone says which device it is |
| Relays | GPIO27, GPIO14 |
| LED | GPIO13, inverted |
| Power meter | CSE7761: TX GPIO25, RX GPIO26, 38400 baud, even parity; a BL0930 on units since September 2021 |
| Button | GPIO0, active low |
| Wall switches | GPIO32, GPIO33 |

Pins from [Blakadder's template](https://templates.blakadder.com/sonoff_DUALR3.html),
whose warning stands: **its GPIOs are connected to AC power. Never connect
anything to its pins with it on the mains.**

## Inching

As two relays, inching set in the eWeLink app - a relay that switches itself off
a set time after it comes on - is carried across **from Sonoff's firmware to
Tasmota or ESPHome**, each relay's own time, as your device has it when you
convert it. The end of the run says so: `Inching carried across: relay 1 goes off after 3 s.` It works as it
did, however the relay is switched on, and after a power cut too.

- **On a move between ESPHome and Tasmota** what you last had on the one it leaves
  is carried across. ESPHome can have a relay come on by itself instead; Tasmota
  cannot beside a second relay, so that one is left out, and the run says so.
- **To change it** on ESPHome, set `Relay inching` and `Relay 2 inching`, in Home
  Assistant or on the device's own page
  ([more](../../docs/what-happens.md#inching-on-esphome)). On Tasmota, type `PulseTime1` for relay 1 or `PulseTime2` for
  relay 2 in its console, with tenths of a second up to `111` (`PulseTime1 30` is
  3 seconds), or 100 more than the seconds from `112` (`PulseTime1 130` is 30
  seconds); `0` turns it off. The tool does not change it again if you run it once
  more on the device.
- **A time Tasmota has no value for becomes the one just below it**, never a
  longer one: 11.5 seconds becomes 11.1, and a half second after 12 is dropped, so
  30.5 becomes 30. The end of the run gives both.
- **If the end of the run says it was not carried across**, the relay stays on
  until it is switched off. Set it as it tells you: it names each relay and what to
  type. It says so of a time it does not understand, and where it finds inching in
  your device's Sonoff backup but cannot tell that the device came straight from Sonoff's firmware,
  as when it carries on an unfinished run it has no record of.
- **Converted by 3.3.0 or earlier**, it was not carried across, and the
  tool does not add it now: set it as above.
- **With a very short time on relay 1**, such as half a second, it is off again
  before the end-of-run check reads the meter, so the check says `Switches (meter
  unchanged)`.

Sonoff's firmware for it (1.6.1) has no interlock
([what was seen](../../docs/espressif-research.md#the-dual-r3s-inching)).
In the emulator, on 24 December 2026, set in Sonoff's firmware as the app sets it
and watched on the relays' pins once on Tasmota: relay 1 at 15 seconds and relay
2 at 3 went off by themselves after that time, each switched on over the network,
relay 1 by the button, relay 2 by S2, and both on again after a power cut. With
relay 1 alone at 3 seconds, relay 2 stayed on; at 0.5 and 12 seconds both kept
their time; at 30.5 and 11.5, relay 1 went off after 30 seconds and relay 2 after
11.1, and the end of the run said so. Run again on the device, the tool left the
times changed in Tasmota since as they were.

## A motor

Sonoff's firmware runs a Dual R3 either as two relays or as a motor - Sonoff's
curtain motor mode, which drives a blind, an awning or a gate as well - as you
set it in the eWeLink app. In motor mode its two outputs drive the motor's two
windings, one to open and one to close, and both on at once can burn the motor
out. So the tool carries the mode across: a Dual R3 it finds in motor mode
comes out of the conversion as a cover, whichever firmware you choose, and its
two outputs are never on together - not from Home Assistant, the button, the
wall switches, nor at a start.

- **Where the mode comes from**: your device itself, whose Sonoff settings
  (`deviceMode`) the tool reads before it writes anything over them. So if you
  changed the mode in the app after a readout or an earlier conversion, the mode
  you have now is the one that counts, not the one in the device's Sonoff backup.
  The tool writes what it read into its installer's memory on the device before it
  writes over those settings, so a device left part way still tells a new run, on another
  computer too.
- **If the mode cannot be read** there, or is not understood, the tool goes by what it
  knows from before: what your computer last read of it, or the backup. Either one
  saying motor makes it a motor's, and the end of the run says what it went by: check
  it. If neither does, your Dual R3 is set up as two relays, and the end of the run says
  that its [motor mode could not be read](#if-its-motor-mode-could-not-be-read).
- **For a device already on Tasmota or ESPHome**, it is how that firmware is set up
  as the run begins, or what your computer last read of Sonoff's settings: either
  one saying motor is enough. A Dual R3 an earlier release converted to two relays,
  though its backup says motor, is set up for its motor the next time you run
  the tool on it.
- **Tasmota**: its shutter, on both relays (`SetOption80 1`, `ShutterRelay1 1`),
  one to open and one to close (`ShutterMode 1`), the two relays interlocked
  (`Interlock 1,2`, `Interlock 1`), so that one switched on turns the other off
  first, both off at power-on (`PowerOnState 0`), and the motor stopped before
  Tasmota restarts ([more](#tasmota-restarted-while-it-moves)).
  `TASMOTA_COMMANDS` in
  [`tools/autoflash/motor.py`](../../tools/autoflash/motor.py) is the list, and
  says why its order matters. If you are choosing between the two: told by Home
  Assistant to turn round, then within half a second to stop or turn back,
  Tasmota misses the second and runs on until its travel time ends; ESPHome
  always does what it was told last
  ([more](#turned-round-twice-in-half-a-second)).
- **ESPHome**: its own build for a motor, [`esphome-motor.yaml`](esphome-motor.yaml),
  with a `Motor` cover in place of the two relays
  ([what it reports](esphome.md#a-motor)).
- **If you converted yours before 4.0.0**, on either firmware, it could run the
  motor the wrong way: [put yours right](#a-motor-on-releases-310-to-330).
- **The travel times**: Sonoff's firmware times the motor's travel itself, by
  the motor's current, when you calibrate it in the app. A device calibrated
  there has its time carried across, the same each way, as Sonoff's firmware
  uses it. Otherwise both firmware start at `DEFAULT_TRAVEL` in `motor.py`, a
  few seconds each way, and the tool tells you to time your motor and set
  Tasmota's `ShutterOpenDuration1` and `ShutterCloseDuration1`, or ESPHome's
  `Open duration` and `Close duration` in Home Assistant. The default is short
  on purpose: too short only stops the motor early, where too long could drive
  a motor with no limit switches past its end. Until the times are right the
  cover's position is only a guess.
- **Direction**: output 1 (L1) opens and output 2 (L2) closes, unless you set
  the outputs to reverse in the app; then output 2 opens, and that is carried
  across too: on Tasmota as its template's two relays swapped (relay 1, which
  its shutter opens with, on output 2), on ESPHome as its `Reverse direction`
  setting, on. The interlock and both off at power-on hold either way.
- **The wall switches**: they work as you set them in the app
  (`motorSwMode`, [as seen in the emulator](../../docs/espressif-research.md#the-dual-r3s-work-mode)),
  and that is carried across: push-buttons, the default, acting as one is
  let go - S1 opens, S2 closes, either stops the motor while it runs; hold
  to run, the motor moving while S1 or S2 alone is held; or one push-button
  on either input, opening, stopping, closing and stopping in turn. S1 and
  S2 swapped in the app (`motorKeyReverse`) stay swapped. On Tasmota the
  mode is its two switches' `SwitchMode` and a rule that has them give its
  shutter's own commands, and swapped switches are its template's two
  switches swapped; `TASMOTA_SWITCHES` in `motor.py` says which and why.
  The rule goes in the first of `Rule1` to `Rule3` that is free, or where the
  tool put it before; a rule of your own in any of them is never changed.
  The tool knows its rule by its text, any release's
  (`RULE_TEXTS` in `tasmota_rules.py`), so a rule an earlier release wrote is replaced
  where it is, never left running beside a new one.
  With all three holding rules of yours, the tool sets up the rest and leaves
  the switches as hold to run, without the rule, and says so at the end of the
  run. Empty one of them and run the tool again: it sets them as they were in
  Sonoff's app. Until then, let the motor stop before you press the other
  switch, or restart or update Tasmota: nothing stops it as Tasmota restarts,
  and once it has, `Stop` does nothing. `Backlog Power1 0; Power2 0` in
  Tasmota's console then stops it.
  Held together under hold to run, Tasmota runs the motor the way of the
  switch closed last, and stops it as either is let go, where Sonoff's
  firmware stops it while both are held. The rule has the button on the
  device start and stop the motor too, each time the other way. Two quick
  presses of it are Tasmota's own, which no rule replaces: they close the
  motor, or stop it if it is closing. On ESPHome they are
  its `Wall switches` and `Swap wall switches` settings
  ([ESPHome's build](esphome.md#a-motor)).
- **From one of these firmware to the other**, the travel times, direction
  and wall switches it is set to go with the device, as its mode does.
- **The end-of-run check** does not switch the outputs, which would run the
  motor both ways; it checks the firmware is set up for the motor
  ([At the end](../../docs/what-happens.md#at-the-end)).
- **Back to Sonoff's firmware**: your backup puts the motor mode back with the
  rest of Sonoff's settings.

In the emulator a test copy set up in motor mode (`deviceMode` 2) went from
Sonoff's firmware to Tasmota and to ESPHome, and from each to the other
(`emulator_check.py sonoff-dualr3 --motor`), and so did one calibrated at 8
seconds with its outputs reversed (`--motor calibrated`). On each firmware the
travel times, direction and wall switches were what was carried across: from
Sonoff's backup, and on the move from Tasmota to ESPHome and from ESPHome to
Tasmota, the travel time, direction and wall switches the first firmware had
been set to, unlike the backup's (the check's `MOVED_TRAVEL`, the other way
round, the next mode). The outputs came
on one at a time, each way - asked to close while opening, the first went off
before the second came on - never both, even asked for both at once on
Tasmota, and both were off after a power cut: on ESPHome as the emulated meter
read each channel, on Tasmota as it said it drove its relays, each read while
the firmware said the motor was moving
([the check](../../docs/emulator.md#a-motor)). The wall switches worked as
Sonoff's firmware had them, on both firmware, in each mode, carried from the
backup and from the other firmware alike, swapped too: the calibrated copy
has them hold to run and swapped, a third copy one push-button
(`--motor one-button`). As push-buttons, each moved the motor only once let
go, S1 opening, S2 closing and either stopping it; held to run, each moved it
while held; as one push-button, each press went on from the last. The button
started the motor one way and stopped it. What the calibration, the
reversal and the wall-switch modes mean was seen in the emulator's Sonoff firmware
([research](../../docs/espressif-research.md#the-dual-r3s-work-mode)); how the
times suit a real motor, with its own limit switches, is for its owner to
check.

### If its motor mode could not be read

The end of the run then says `Motor mode could not be read`, and your Dual R3 has two
relays, which can both be on. If no motor is wired to it, there is nothing to do. If one
is, take the motor off first, and do one of these:

- **On Tasmota**, type `Backlog Interlock 1,2; Interlock 1` in its console, then run the
  tool on it again and choose Tasmota: it takes a Dual R3 interlocked so for a motor's,
  and sets it up as one. Then set its travel times.
- **On either**, go back to Sonoff's firmware (`--new --firmware sonoff`), set motor mode
  in the eWeLink app, and convert it again.

Then [check it on your motor](#checking-it-on-your-motor).

With an ESPHome build of your own (`--esphome`), the tool does not know how it drives the
outputs. The end of the run then says only that the mode could not be read: if your Dual R3
drives a motor, make sure your build never has both outputs on together.

### Turned round twice in half a second

A motor is given half a second with both outputs off to stop before it turns
round, on either firmware. What a second command within that half second does,
seen in the emulator on the output pins:

- **ESPHome** always goes the way of the last: opening, asked to close and
  0.2 s later to open, output 1 went off and came on again half a second
  later, and output 2 never came on. Stopped and asked to turn round 0.1 s
  later, it waited out the same half second.
- **Tasmota's wall switches and button** wait their turn, in the rule the tool
  gives it. Its shutter runs the rest of Tasmota from inside the command that
  waits (`ShutterWaitForMotorStart` in Tasmota 16.0.0's
  `xdrv_27_esp32_shutter.ino`), so a second press used to be done first, and
  undone as the first went on; the rule now puts each through Tasmota's
  `Backlog`, one after another. The output of the press before the last comes
  on for a moment, 10 to 60 ms in the emulator, before the last press is done.
  A press also ends at once a `Delay` in a `Backlog` of your own, as any new
  `Backlog` does, by Tasmota's source.
- **Tasmota over its web page** goes the way of the last command, as one
  request waits for another; the output before came on for 40 to 80 ms.
- **Tasmota over MQTT, as Home Assistant talks to it**, did what it was told
  last in none of eight tries: opening, told to close and 0.2 s later to open
  again, it closed until its travel time ended; closing, told to open and to
  close again, it stood still; and told to stop 0.2 s after it was told to turn
  round, it turned round all the same. Give the motor time to turn round before
  you tell it anything else, and `Stop` then stops it; or have Home Assistant
  [send every command through `Backlog`](#home-assistant-through-tasmotas-backlog).
- **Two ways at once on Tasmota** - its web page, say, and a wall switch - can
  still end the way it was told before the last, in most tries, one output on
  within 0.03 s of the other going off, as over MQTT. No rule can put such a
  command in the queue. It says which way it runs, `Stop` stops it, and it ends
  at its travel time.

Fixes for Tasmota's part of this, and for its restart while the motor moves,
are [sent to Tasmota](../../docs/upstream-contributions.md#motors-and-fans-on-relays).

#### Home Assistant through Tasmota's Backlog

A command sent over MQTT to `cmnd/<topic>/Backlog` waits its turn, but only if
the one before it was sent so too: `Stop` sent so after a plain close still
misses. So give Home Assistant a cover of your own that sends every command
there, in its `configuration.yaml`, with your device's topic (`Topic` in
Tasmota's console) for `tasmota_ABCDEF`, and use it in place of the cover Home
Assistant found by itself, which you can disable:

```yaml
mqtt:
  - cover:
      name: Blind
      command_topic: cmnd/tasmota_ABCDEF/Backlog
      payload_open: ShutterOpen1
      payload_close: ShutterClose1
      payload_stop: ShutterStop1
      set_position_topic: cmnd/tasmota_ABCDEF/Backlog
      set_position_template: "ShutterPosition1 {{ position }}"
      position_topic: stat/tasmota_ABCDEF/SHUTTER1
      availability_topic: tele/tasmota_ABCDEF/LWT
      payload_available: Online
      payload_not_available: Offline
```

Tasmota sends that position only as a move ends (its source): while the motor
moves the cover shows where it was before, and once Home Assistant has
restarted it may show none until the next move ends.

Seen in the emulator on the output pins, those three commands sent to that
topic by a stand-in for the MQTT broker: turned round, then stopped 0.05, 0.2
or 0.4 s later, it stood still each time (12 of 12), and told to turn back
0.2 s later, it did (2 of 2), the output between on for 10 to 30 ms. Sent
without `Backlog`, the same ended wrong 6 times of 6. The cover itself, its
position and availability among it, has not been tried in Home Assistant: check
that it shows as available, and opens, stops and closes your motor, before you
rely on it.

### Tasmota restarted while it moves

A restart by software is no power cut: the ESP32 keeps its pins as they were
driven through it, and `PowerOnState` is for power-on alone. Releases 3.1.0 to
3.3.0 left the motor running through one with nothing to end it: Tasmota put
the output on again as it started, its shutter taking itself for still, so
`ShutterStop1` did nothing. An update kept it on throughout: the small firmware
that takes it, Tasmota's safeboot, has no command to switch an output off, so
only cutting the power does. Now:

- **A restart Tasmota makes itself** - `Restart 1`, a setting that restarts it,
  an update from its own page - stops the motor first, by a line in the tool's
  rule (`ON System#Save`), and its position is kept. Seen for `Restart 1` and
  for `Restart 3`, to the safeboot; its page's update saves its settings the
  same way first, by its source. Tasmota restarts a second after that, and
  still does as it is told meanwhile: a switch pressed in that second starts
  the motor again. After `Restart 1` it ran 4 s in the emulator, until Tasmota
  had started; through an update nothing would stop it. So touch no
  switch, and send the motor nothing, from when you start an update until it
  is done.
- **A crash** gives it no time to: the output stays on until Tasmota starts
  again, when another line (`ON System#Init`) switches both pins off, half a
  second into its start. Its position is then where its last move ended, as
  after a power cut while it moves: stop a motor with no limit switches
  yourself the first time you run it to an end. A Tasmota that hangs ends no
  travel until its watchdog restarts it, which its source has it do; one made
  to hang in the emulator (`Restart -2`) was not restarted in four minutes.
- **The tool** stops the motor, and sees it still, before it restarts Tasmota
  to update it, to move the device on or for any other reason, whichever
  release set it up. One it cannot stop is in the run's log.
- **`SetOption0 0`**, which the tool sets with its rule, has Tasmota put no
  output back on after a restart. Without the rule it is worse than nothing:
  Tasmota says the output is off while it is on, and `Power1 0` does not switch
  it off. So if you clear the tool's rule, or write over it, set `SetOption0 1`
  with it, as you should if you make the device two relays again yourself.
- **With a rule of your own in all three sets** there is no room for the
  tool's, and it sets `SetOption0 1`, Tasmota's default: a restart as the motor
  moves leaves it running, and `Stop` does nothing, but
  `Backlog Power1 0; Power2 0` in Tasmota's console stops it. Stop the motor
  before you restart or update Tasmota: during an update only cutting the power
  does.

Seen in the emulator on the output pins, its chip then restarted as a real one
is, its pins kept ([how](../../docs/emulator.md#a-motor)); that a real ESP32
keeps them is from ESP-IDF's source (`esp_restart_noos`), which resets the
processors and not the pins.

### A motor on releases 3.1.0 to 3.3.0

Both firmwares had faults in those releases, seen in the emulator by the
device's output pins. A motor with no limit switches of its own could be driven
past its end by any of them.

**On ESPHome:**

- Asked to close and, within half a second, to open again while it opened (or
  the other way round), it opened for a moment, then closed, while Home
  Assistant showed it opening, until its travel time ended. The wait left over
  from the command before came last. `Stop` stopped it.
- Sent an update while it moved, it ran on until the update was over: ESPHome
  does nothing else meanwhile, so its travel time did not stop it. An update
  sent to the device's own web page does not hold it up so.
- After a power cut its position could be a minute old: an open motor, asked to
  open, ran on for as long as it had last taken.

To put it right, with the motor standing still, and left so until the update is
done: run the tool on the device again and choose ESPHome, which offers the
update and keeps your travel times, direction and wall-switch settings; or, for
a device you adopted into Home Assistant's ESPHome builder, change the release
after the `@v` in its config to 4.0.0 or later and install
([taking a fix](../../docs/home-assistant-adoption.md#taking-a-fix)). Taking it
to Tasmota or back to Sonoff's firmware instead begins with an update of its
ESPHome too: keep the motor still then as well. The tool stops its own build's
motor first, whichever you choose, but not one an ESPHome of your own drives;
Home Assistant stops neither.

**On Tasmota:** a wall switch pressed within half a second of the press that
turned the motor round was lost, in most tries, and the motor ran the way of
the press before until its travel time ended. Restarted or updated while it
moved, it ran on with nothing to end it
([more](#tasmota-restarted-while-it-moves)). As hold to run, a short press of
one switch just after the other was let go left the motor running with neither
held. The button on the device turned a closing motor round instead of stopping
it. To put it right, run the tool on the device again and keep Tasmota: it
gives it the rule above in place of its earlier one and sets `SetOption0 0`,
and changes nothing else.
Moved to ESPHome instead, it needs nothing more.

## Checking it on your motor

Once the tool has converted a Dual R3 that drives a motor, these checks show
whether everything carried across. Each says what you should see.

1. **Be ready to stop it.** Every check below moves the motor. Keep people,
   pets and anything in the way clear of the curtain, blind, awning or gate,
   stay where you can see it, and know where to cut the device's power. A
   wrong direction or travel time can run the motor to its end: if it has no
   limit switches, stop it yourself before it gets there.
2. **Read what the tool said** at the end of its run. `Motor
   mode carried across: Switches are ...` names the wall-switch mode it set,
   which should be the one you had in Sonoff's app. The line after it gives your travel
   times, carried from Sonoff's calibration, or, for a motor never
   calibrated, tells you to time it: both ways then start at the short
   `DEFAULT_TRAVEL` in [`motor.py`](../../tools/autoflash/motor.py), so the
   motor stops early. Neither line means a device already set up for its motor,
   and left as it was.
3. **Open, stop, close**, from Home Assistant's cover (`Motor` on ESPHome) or
   the device's own web page, at its address such as `http://192.168.99.50`
   (on Tasmota, its console's `ShutterOpen1`, `ShutterStop1` and
   `ShutterClose1` too). Open should open, close should close, and stop
   should stop it at once.
   If open closes it, the direction did not carry across: report it, and on
   ESPHome turn `Reverse direction` over meanwhile.
4. **The travel time.** Run it from one end to the other: it should stop
   about at the end. If it stops short or runs on, time a full run and set
   `ShutterOpenDuration1` and `ShutterCloseDuration1` in Tasmota's console,
   or `Open duration` and `Close duration` in Home Assistant on ESPHome.
5. **Never both outputs on.** Ask it to close while it opens: it should stop
   before it turns round, and each channel's power, in Home Assistant or on
   the web page, should never show both drawing at once.
6. **A power cut while it moves.** Start it moving, cut the device's power,
   and switch it back on: the motor should stay still. On Tasmota, start it
   moving again and type `Restart 1` in its console: it should stop at once,
   and stay still (not with a rule of your own in all three sets:
   [why](#tasmota-restarted-while-it-moves)).
7. **The wall switches**, as you had them in Sonoff's app. As push-buttons:
   S1 opens and S2 closes as you let go, and either stops it while it runs.
   As hold to run: it moves while you hold S1 or S2 and stops as you let go.
   As one push-button: each press opens, stops, closes and stops in turn.
   With them swapped in the app, S2 opens and S1 closes here too. On ESPHome
   `Wall switches` and `Swap wall switches` show what was set.
8. **The button** on the device: each press starts the motor or stops it, each
   time the other way. On Tasmota two quick presses are another thing: they
   close it, or stop it if it is closing.
9. **Your own Tasmota rules.** Type `Rule1`, `Rule2` and `Rule3` in Tasmota's
   console: a rule of yours should be there as you wrote it, and the tool's
   in a set that was empty. If the tool
   said the switches are hold to run, not the mode you had, all three held
   rules of yours: empty one and run the tool again.

**If something is wrong**, cut the power if the motor is moving, then open
an issue at [firmwareliberator.com/issues](https://firmwareliberator.com/issues):
which check, which firmware, what you saw, and the run's log
([where it is](../../docs/troubleshooting.md), safe to share). If every
check passes, nothing more is needed: the run's report has told the project
how the conversion went.

## Files

- **Tasmota**: the official release, unchanged, given the template in
  [`tools/autoflash/kinds.py`](../../tools/autoflash/kinds.py).
- **ESPHome**: [`esphome.yaml`](esphome.yaml), and
  [`esphome-motor.yaml`](esphome-motor.yaml) for a device that drives a motor;
  [`esphome.md`](esphome.md) says what each reports.
- **Flash layout**: expected to be the TH Elite's, the layout a
  [real one's boot log](https://community.home-assistant.io/t/help-with-flashing-sonoff-dual-r3-please/297547?page=2)
  shows. If yours is laid out differently, the run stops once the installer has
  read its partition table, before anything is written over Sonoff's firmware,
  and switching it off and on takes it back to Sonoff's. Please report that,
  with its model. Leaving Tasmota, for ESPHome or for Sonoff's firmware, it
  spends a short time on a temporary layout table, as the TH Elite does: its
  first app slot leaves no room in front of Tasmota for the firmware that moves
  it on.
- **Calibration**: not carried over.
- **Back to Sonoff**: the tool writes back the device's own backup, taken before
  anything of Sonoff's is written over; without it, Sonoff's official firmware for
  it, with the identity the device keeps or your eWeLink account holds
  ([how](../../docs/what-happens.md#changing-firmware-later)).
- **How it is converted**: as the S60 is ([`docs/what-happens.md`](../../docs/what-happens.md)),
  with the firmware for its chip. [`docs/adding-a-device.md`](../../docs/adding-a-device.md)
  says how a device is added.
