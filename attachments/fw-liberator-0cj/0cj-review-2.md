# Review 2 of `esp8266-checked-upload` (fw-liberator-0cj), tip 6b3e58f20

What the last round changed (range-diff against the tip review 1 read), the
last commit whole, and the rebase over main's ESP8266 commits. "Shown" means
run at this tip on a test machine, with the branch's own stand-ins of the
network and the device. No emulator run was made for this review.

**1 bug, 4 should-fix, 6 nits.** The bug and should-fix 2 hold up the proof:
both are in the last commit, both are small, and the proof would have to be
run again after them. Findings 1 to 6 of review 1 are fixed as they were
stated.

## Bug

### 1. A device put back by restarting it into ESPHome makes each later run that names no device crash (holds the proof; Espressif)

`tools/autoflash/routes/source.py:459` (`silent_part_way`).

`steps[-1]` is read with no check that there are any. `left_on`, `saw_sonoff`,
`refuse_silent`, `left_on_esphome` and `last_run` all make that check.

A real run leaves such a record: from ESPHome to Sonoff's firmware, where
Sonoff's cannot be put together, the device is restarted into ESPHome
(`routes/espressif/sonoff.py:222-230`). The record then has
`firmware = esphome`, `source = esphome` and `put_back.by = "restart"`. X3 is
done, so it did write. `routes.steps_of` gives `[]` for it.

- Shown, with that record: `IndexError: list index out of range`, attended and
  unattended, whether the device itself answers or another one does.
- It lasts until a later run of some device takes over as the last one.
  `--device-ip` and `--device-mac` avoid it, but nothing says so.
- Fix: `not steps or state.is_done(steps[-1][0])`, before the rest. Test: that
  record, with the device itself found, and with another found.

## Should-fix

### 2. Attended, choosing the silent device leads nowhere (holds the proof; every family)

`source.py:174-175`.

The new choice stops at once, with `SILENT` and nothing added. The device is
not looked for in any of the ways a run looks when nothing else answers. All
shown, with another converted device on the network:

- **It is on this tool's installer, up on its own network** (it could not join
  the Wi-Fi). The run says to leave it on, then to run again "once it is back
  on your Wi-Fi", which it never will be. Run again, it does the same. With
  the other device off, the same run finds the installer and carries on.
  `--device-mac`, the way out, is said only unattended.
- **It runs Sonoff's firmware with LAN Control off**: a first conversion that
  stopped at B2, or a way back whose last check did not pass. Someone who
  picks their device by its name and MAC is told that it does not answer.
  eWeLink is not asked. With the other device off, the first goes on and the
  second is "already runs Sonoff's own firmware". `refuse_silent`, given the
  same choice, does ask eWeLink.
- **It is restarting, or still blocked by a cut update.** The 45 s look and
  `wait_out_blocked` are both skipped where anything else answers.

Fix: take the choice as if `--device-mac` had been given, and look again for
that device alone. All the ways above then follow, and so does the right stop.
Test: each of the three, with another device found.

### 3. An unattended run can still convert a device not meant (does not hold the proof: not new)

`source.py:161-166`, `:448-466`, through `latest_run`. The commit's own claim
("this computer's last run") is true, but it is narrower than its title. An
unattended run with `--firmware sonoff` takes the other device where:

- the device was left part way, and then **any other device had a run**: a
  readout, or one found on Sonoff's firmware with nothing written (both
  shown). Only the last run of all is looked at, not the last run of each
  device;
- the device answers, but **wants a web password** the run was not given: it
  is "Left out", and the other is taken (shown);
- the device was converted, finished, and is off. `refuse_silent` stops for
  this one where nothing answers; with another there, that one is taken.

Fix for the first two: look at the last word on each known device, and stop
unattended for any left part way that is not among the open ones. That stops
more runs for a device given away, so offer a way to dismiss it (removing its
run), or limit it to `--firmware sonoff`. If it is left as it is, say so in
`docs/troubleshooting.md`.

### 4. Two devices taken back in turn: the second is said to run Sonoff's firmware already (does not hold the proof: words, nothing written)

`source.py:535-537` (`check_on_sonoff`), and `refuse_silent` through `last_word`.

With no device named and none answering, the last run of *any* device decides.
One device put back to its last step, then `--firmware sonoff` for another
that is silent: "The device already runs Sonoff's own firmware: there is
nothing to convert", as a success. Shown both where the other is on Tasmota,
finished, and where it was left part way. These are the words the branch sets
out to stop, and a script takes them for done.

Fix: with no device named, take `saw_sonoff` at its word only where no other
known device was last left on other firmware. Else stop, naming that one. At
the least, name the device the words are about.

### 5. Where one ask goes unanswered, the person's update address stays changed and they are not told (does not hold the proof)

`tools/autoflash/routes/esp8266/own_update.py` (`sent`, `still_there`).

The one look is right for a Tasmota that is gone. But a Tasmota that did not
take the image, and misses that one ask, is treated the same: only the log
says so.

- Shown: the image had but not taken, a Ctrl-C, one ask lost. `OtaUrl` is left
  at this tool's dead address, and nothing is on the screen. A Ctrl-C within
  the 10 s after the transfer comes just as Tasmota checks the image and may
  be slow to answer.
- Nothing is lost for good: the address stays in the run's record, and the
  next run at that step puts it back. Someone who does not run it again never
  learns of it.
- Fix: one line on the screen that holds either way, such as "If the device
  still runs Tasmota, run this again: its update address is put back then".

## Nits (none holds the proof)

- `source.py:462-464`: where the device answers this look as Tasmota, its
  restart over since the search, it is still said that it "does not answer"
  (shown). Anything but None and "sonoff" should mean a new search.
- Unattended with another device there, a run begun again at once stops with no
  45 s look (shown: the device back at the next look). Safe, but alone on the
  network the same device is waited for.
- `source.py:404`: "the Sonoff S20, MAC 12:34:56:ab:cd:ef does not answer"
  wants a comma after the MAC.
- `NOT_ANOTHER` says "another device answers ... that one" where several do.
- A copied captures folder whose files' times were not kept can make an old
  run the last one (`runs.run_directories` sorts by time). An unattended run
  may then stop for a device converted long since. `--device-ip` gets past it.
- Tests: none fails where `silent_part_way` is given `found` for `answering`,
  where its `hostsys.mac_of` fallback is taken out, where `refuse_silent`
  no longer sets `seen_on_sonoff`, or where `own_update.py`'s
  `self.runs_on = bool(again)` is taken out (a refusal, then no answer after
  the restart, would leave the address changed and unsaid).

## The questions

**Findings 1 to 5 of review 1.**

1. The empty `OtaUrl`: fixed. Kept as `""`, told from "none kept" everywhere,
   given back with `OtaUrl 1`, and said where the build names another address.
2. What the run saw of Sonoff's firmware: fixed on every family, whether found
   by the search or at the address given; taking the note out fails tests.
3. The image taken, then not seen: fixed. Nothing is restarted, no page is
   named, and Ctrl-C is not held off. The look only asks the uptime, so it is
   harmless to a Tasmota about to be replaced. If that Tasmota still answers
   in its last seconds, it is asked to restart, which it was about to do; by
   reading only, the old advice could still be said there. Should-fix 5 is
   the cost of the one ask.
4. Fixed for the case it named, by the last commit; 1, 2 and 3 above are what
   that commit left or brought.
5. The order: fixed, below.

Finding 6 is done: both follow-ups are in the commit they mend.

**The last commit: who is wrongly stopped, and the way out.** Unattended the
way out is said, and `--device-mac` works, for the installer's own network
and for LAN Control off too. Attended it is not said (2).

- A device given away or broken: each unattended run that names no device
  stops, until one run names another with `--device-ip`. That one then counts
  as the last run. Reasonable, and said.
- Two in turn: the second is not stopped once its own run is the last. That
  is also how the first is forgotten (3, 4).
- A script run daily: without `--new` it carries on the unfinished run and
  never comes here. With `--new` it stops until it names its device.
- A copied captures folder: see the nits.

**The order.** What is known, then the question, then the sign-in, holds in
`refuse_silent` and `check_on_sonoff`.

- Attended: the question first, then what is known, then the sign-in, once.
  The time it takes is not taken from the wait.
- Unattended with a password held: what is known is said, then eWeLink asked.
  A password eWeLink refuses does not hide the reason.
- Unattended with none: eWeLink is not asked, and the stop gives the reason.
- The new choice in `find_current_firmware` never gets to the sign-in (2).

**First-time users on Sonoff's firmware.** Nothing new: with no run recorded,
each new check returns at once. The one difference is `--firmware sonoff` with
no record, a stop where it was a success, as review 1 said.

**The merge.** Nothing of main's is lost or doubled.

- Of the lines main's commits added to files both sides changed, six are not
  at the tip. Each is one the branch itself reworded or added to.
- The report's schema differs from main's by the optional `esp8266_update` and
  the failure patterns alone, so an older tool's report still passes.
- 0007 has each column once, and its SHA-256 is the one pinned.
- The website's tests: 441 of 452 pass. The 8 that fail also fail on main in
  the same container; none is of the migration, the alerts or the schema.

**Tests.** The unit suite ran 9,017 tests. Nine failed, all for want of the
`cryptography` package, and pass with it. The suite's lists count 774, 621,
684 and 90, as `docs/testing.md` now says. Breaks put in the changed code were
caught but for the four in the nits.

**Dead code:** none found. **Docs:** they claim no more than the code does, but
for "the one that does not answer is among the devices it asks you to choose
from" (`docs/troubleshooting.md`), true but no help until 2 is fixed.

## Would I send it to its proof as it is?

No. Fix 1 and 2 first. Then yes. Fix 3 to 5 in the same round if it is cheap,
as each changes code the proof goes through.

Added to review 1's list for the proof: on one family at least, with a second
converted device on the network, a run stopped part way and begun anew,
attended (the silent one chosen) and unattended; and once with the installer
up on its own network.
