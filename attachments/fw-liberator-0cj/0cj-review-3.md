# Review 3 of `esp8266-checked-upload` (fw-liberator-0cj), tip 541ce47b9

What the last round changed (range-diff against the tip review 2 read): how a
run decides which device it is for, and what is said of the update address.
"Shown" means run at this tip on a test machine, with the branch's own
stand-ins of the network and the device. "Read" means from the code alone. No
emulator run was made, and of the unit tests only
`tests/autoflash/routes/test_source.py` was run (145 pass).

**1 bug, 4 should-fix, 5 nits.** The bug and should-fix 2 should go in before
the proof, together. No crash or endless loop was found in the new code.
Review 2's bug (the record with no steps) is fixed, and its should-fix 2 is
fixed but for what 1 and 2 below say.

## The people

"Named" is with `--device-mac`. With `--device-ip` the new code is never
reached: the device at that address is taken or refused, as before.
An unattended run gets to any of this only with `--new`, or where no run is
unfinished: otherwise it carries on the unfinished run, as on main.

| Person | Attended | Unattended | Named |
|---|---|---|---|
| 1. First time, no records | As main. `--firmware sonoff`: a true stop | The same | As main |
| 2. One other converted long ago, on | Asked, as main | That one taken, as main | Only the named one |
| 2. The same, off | As main. `--firmware sonoff`: a stop that names it, with `--device-mac` as the way out | The same | As main |
| 3. Several finished, some off | Asked of those that answer, as main | One answering: taken. Several: stops at the question, as main | Only the named one |
| 4. Part way, silent or blocked | Offered. Chosen, it is waited for (45 s, or until unblocked) | Stops, naming it, way out works | Waited for, then a true stop |
| 4. Restarting | Offered, waited for, then **asked again** (nit 1) | Searched for again if back by then, else stops | Waited for |
| 4. On its installer's own network | Offered. Chosen, its route is taken | Stops. `--device-mac` then works | Its route |
| 4. Wants a web password | Offered, password asked for | Stops, says which secret | The same stop |
| 4. Given away, or broken | Offered each time while its run is the last | Stops until another device has a run. `--device-ip` works | - |
| 4. Back on Sonoff's firmware, LAN Control on | Left out, rightly | Left out, rightly | Found through eWeLink |
| 4. The same, LAN Control off | Offered. Chosen, eWeLink is asked. **"Try again" then forgets it (1)** | Stops every time it is on the network (nit 3) | eWeLink asked |
| 5. Two part way, another device answers | Both offered | Stops, naming the last | Right one |
| 5. Two part way, nothing else answers | **Only the last run's is offered (4)** | Stops, naming the last | Right one |
| 6. No steps; a readout only | Passed over | Passed over | As main |
| 6. A route or firmware not known, no inputs | Fails as the tool starts, before this code (below) | The same; with `--new`, inside the run | The same |
| 6. A finished run of 3.x begun on a part-way device | **Said to be part way (5)** | **Stops (5)** | - |
| 6. A folder copied from another computer | At most one extra choice | May stop once, for a device not here. `--device-ip` works | - |

The chip families differ only in the steps and in the wait for a blocked
Tasmota (ESP8266). The outcomes are the same in each.

## Bug

### 1. "Try this device again" forgets the device chosen, and can take another (fix before the proof; every family, attended)

`tools/autoflash/routes/source.py:184`, `tools/autoflash/cli.py:790`
(`same_device`).

The silent device chosen is kept only in `ctx.device_mac_given`. "Try this
device again" makes a new `Context` from `args`, where `device_mac` is still
None. The run's record then holds `source: sonoff` and no MAC, so nothing is
searched for or asked again. A1 looks in the eWeLink account for *any* device.

Shown, end to end but for the network:

1. A device's first conversion stopped at C2 (S60), and it does not answer.
   Another converted device answers. The person starts a new run and chooses
   the silent one.
2. A1 stops. In the test, the device was not in the account signed in to.
   eWeLink not being reached for a moment stops A1 too (read).
3. The person chooses "Try this device again". Nothing is asked. A1 takes a
   third device: the only one in the account that answers, on Sonoff's
   firmware.

Nothing on the screen says that it is another device: "Found ..." goes to the
log only. The box before the first write names no device either (read). So the
person types PROCEED for one they did not choose.

On main the silent device was not offered, so no choice of it could be lost.
With `--device-mac` on the command line, `args` keeps it, and this does not
happen.

- Fix, one line in `same_device`, after `ctx = Context(args)`:
  `ctx.device_mac_given = previous.device_mac_given`. Shown: the other device
  is then not taken. `next_device` makes its own `Context`, so needs nothing.
- Test: the silent one chosen, A1 stopped, `cli.same_device`, then A1 with
  another device answering.
- Not covered by that line: such a run, left there, is carried on by a later
  *unattended* run without `--new`, its record naming no device (shown as far
  as: the record has only `source`, and counts as unfinished). A run given
  `--device-mac` and carried on without it does the same on main.

## Should-fix

### 2. The name set inside the run is spoken of, and acted on, as if the person had typed it (fix with 1; every family, attended)

`tools/autoflash/account.py:241-250`, `source.py:184-188`.

- Where the chosen device is not in the account signed in to, A1 stops with
  "... has the MAC given with --device-mac, ... check the MAC" (shown). The
  person gave none. They also lose the menu that main shows there, with "Use
  a different eWeLink account", which is what they need. Once 1 is fixed, "Try
  this device again" keeps the same account, so gives the same stop until
  the tool is started afresh.
- Where the device comes back while waited for, the question is asked again.
  If the answer is now "A device still on Sonoff's firmware", the name stays
  (shown). A1 then refuses every device but the one just turned down.

Fix: in A1, with someone there, go to the "What now" menu in place of the stop,
and say "the device chosen" where the MAC was not given on the command line.
Clear `device_mac_given` where `on_sonoff_as_said` is set, or drop the second
question (nit 1).

### 3. A run that found the device part way and wrote nothing hides that it is part way (does not hold the proof; every family)

`source.py:462-471` (`left_unfinished`).

The device's last run decides. If that run began on a device already part way
(source `installer`, `committed`, `safeboot`, `untemplated`) and stopped before
it wrote, `wrote_nothing` is true, and the device counts as not part way.

- Shown on all three families: such a device silent but on the network,
  another answering, unattended with `--firmware sonoff`: the other is taken.
  That is what the commit says no longer happens.
- To get there: a conversion stops, a second run finds the device part way
  and is stopped at the firmware question, then a third run with `--new`.
- Not worse than main, which took the other always.
- Fix: count "wrote nothing" as not part way only where the run began on a
  whole firmware (`sonoff`, `tasmota`, `esphome`, `openbeken`, `outdated`).

### 4. Two part way and nothing else answering: only one is offered (does not hold the proof; every family, attended)

`source.py:161-167`, `:506-542` (`refuse_silent`).

`silent_part_way` is asked only where something was found. Where nothing was,
`refuse_silent` offers the device of the last run alone, or "A device still on
Sonoff's firmware" (shown). With a third device answering, both are offered
(shown). For the other one, neither answer is true, and `--device-mac`, the way
out, is not said. The second answer leads to eWeLink, and to whatever device is
there.

Fix: with someone there, offer every device of `silent_part_way(ctx, [])` in
that question too, and take the choice as the other question does. At the
least, add how to name another to the stop.

### 5. A device that 3.x finished converting is said to be part way (does not hold the proof; Espressif)

`source.py:462-471`, `:334-354` (`left_on`), `routes/espressif/__init__.py:200`.

A 3.x run begun on a device part way has the source `midway`. This release
reads its route as ending in A6, a step no 3.x run has, so a finished one never
counts as finished.

- Shown, with a run of that shape done to its last step (H1, or I2): "does not
  answer, and this computer's last run of it left it part way through a
  conversion to Tasmota", and an unattended run with `--new` stops where main
  took the other device. It stops whether or not the device is on the network
  while that run is the last, and only while it is on it after that.
- The cause is on main: `cli.run_is_complete` says "not complete" of the same
  records (shown), so main offers a finished conversion back as unfinished.
- The routes of 3.3.0 and of this tip were compared, for every source and
  firmware: only `midway` on Espressif and `interim` on Beken have it. No
  record of a 3.3.0 route fails to be read.
- Fix: one "finished" test used by both, true for an `EARLIER_SOURCES` run whose
  firmware's own last step (H1, I2, R2, K1, K2, K3) is done.

## Nits (none holds the proof)

1. **The question asked twice** (`source.py:171-181`): below.
2. **The update address** (`own_update.py`, `say_url_left`): true when said,
   both ways, below. But it gives running again as the only way to put it
   back, and that goes on with the conversion. Someone who pressed Ctrl-C to
   stay on Tasmota is not told how to do it by hand, as `give_back` tells them.
3. **A device on Sonoff's firmware with LAN Control off, or on firmware put on
   by other means**, stops every unattended `--new` run that names no device,
   for as long as it is on the network, whatever ran since (shown). "Does not
   answer" is then not quite true. `--device-ip` works each time. What ends it
   is "Remove an unfinished run", in the menu an attended run starts with:
   `docs/troubleshooting.md` should say so.
4. `docs/troubleshooting.md`: "the tool looks for that one alone, as with
   `--device-mac`" is not true after "Try this device again" until 1 is fixed.
5. No test fails for 1 to 4: the tests stop at the route being settled, and
   none goes on to A1 or to `same_device` with a device chosen.

## The questions

**`--device-mac` set inside a run.**

- The next device of the same sitting: no leak. `next_device` makes a new
  `Context`, and `args.device_mac` was never set (read).
- The same device tried again: lost, which is 1.
- The record: not in it (shown).
- The log: the MAC is written as `<mac>` (shown).
- The report: nothing there reads it (read). It takes the device's MAC from the
  record, once the device is adopted, as for any run.

**The update address.** "If the device still runs Tasmota, its update address,
which was X, is yet to be put back" holds whether the image was taken or not.
At W2 the full build keeps Tasmota's settings, so the address too: the
message speaks only of Tasmota lite, but the run carried on puts it back at
F4. The address is shown on the screen and kept out of the log. No way was
found to say it with no address kept.

**The three things left.**

| | Can a person meet it? | Smallest fix |
|---|---|---|
| `source.last_run` on a route or firmware not known | Yes, rarely: records of a newer release, after going back to this one or copied from another computer. None of 3.3.0's. `cli.run_is_complete` fails first, as the tool starts, with a traceback (`KeyError`, shown). With `--new`, `last_run` fails inside the run (shown). Main has both | Put `routes.steps_of` inside the `try` in both, and catch `KeyError` too: `last_run` passes the run over, `run_is_complete` calls it complete, so it is not offered |
| `RunState.load` on a record without `inputs` | No: every record is made with them and saved whole. Only a file changed by hand | In `load`, raise `ValueError` where `inputs` is missing. Every reader then treats it as a file it cannot read |
| The question asked twice | **Yes**: whoever chooses the silent device and it comes back while waited for, the very case the choice is for (shown). It is also how the second part of 2 is reached | Where the run names its device and one is found, unlocked, take it with no question. That spares a run given `--device-mac` the question too |

## Would I send it to its proof as it is?

No, but it is close. Put in 1 (one line) and 2 first, with nit 1's fix, which
does half of 2. They are small and need only unit tests. 3 to 5 can follow
without a new proof if they are kept to these functions and their tests.
