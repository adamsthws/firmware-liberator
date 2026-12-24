# Review 1 of `esp8266-checked-upload` (fw-liberator-0cj), tip b8519ef2c

Ten commits, read whole, against Tasmota 16.0.0's sources
(`support_tasmota.ino`, `support_command.ino`, `settings.ino`). Findings 1 to
5 were run against the tip on a test machine, with the branch's own stand-ins
of the device; no emulator run was made for this review.

**3 bugs, 3 should-fix, 6 nits.** None lets an unchecked image be installed.
Bugs 1 to 3 and should-fix 6 hold up the landing; each is small.

## Bugs

### 1. An empty `OtaUrl` is never put back, and nobody is told (holds the landing)

`tools/autoflash/routes/esp8266/own_update.py:263` (`keep_url`), `:286`
(`put_back`), `:306` (`blocked_for`), `:509` (`sent`).

The empty string is kept, and every reader tests it as "nothing kept", so
`put_back` returns True having done nothing.

This is not a rare setting: `my_user_config.h` in 16.0.0 has
`#define OTA_URL ""` where the build names none, so a Tasmota someone built
themselves has it by default. Only the official builds are given an address.

- Shown: a stand-in whose `OtaUrl` is `""`, the image spoilt three times. The
  run ends in `GaveUp`, the device keeps
  `http://.../autoflash/<token>/autoflash-installer.bin`, and nothing is said.
  The changelog says "its OTA URL put back".
- A killed run is also not known to have left the device blocked:
  `blocked_for` gives 0, and `sent` does not wait.
- Fix: keep `url or DEFAULT_URL` (`OtaUrl 1` gives such a build its empty
  address back). Test: an empty address, given up.

### 2. `--firmware sonoff` on a device just put back on Sonoff's firmware stops, saying nothing was found (holds the landing; every family)

`tools/autoflash/routes/source.py:436` (`check_on_sonoff`), reached from
`tools/autoflash/routes/__init__.py:407`; `installer_back` at `source.py:174-179`.

A readout stopped part way leaves the installer running. The search finds it,
and the run restarts it into Sonoff's firmware, seen to answer
(`restart_into_sonoff`). That path never adopts the device, so the run has
no address or MAC for it. `last_word` gives None after a readout. So
`check_on_sonoff` has nothing to ask, and aborts at once.

- Shown: "It is back on its Sonoff firmware", then an Abort, "nothing on your
  network answers as a device this tool converted ...". Before this branch the
  run ended "already runs Sonoff's own firmware", with success.
- Fix: have `installer_back` note that the run saw Sonoff's firmware there,
  and `check_on_sonoff` return on that note. Test through `settle_route`.

### 3. The installer taken at L2 but then not reached: the run waits, then gives advice about a Tasmota that is gone (holds the landing)

`own_update.py:517-521` (`sent`) and `:524-543` (`give_back`).

`sent` gives the address back on any exception, those after the image was
taken included: `started` raising `Unseen`, `reached` failing, or Ctrl-C at
the question to join the installer's own network. The device then runs the
installer.

- Shown: with the image installed and the look failing, `give_back` used up
  its whole limit (50 s in a real run, with Ctrl-C held off meanwhile), then
  said "Tasmota's update address could not be put back yet ... once Tasmota's
  page answers again, press Restart there". No such page will answer, and the
  installer is what the person should be looking for.
- The device is no worse off, and the next run drops the kept address.
- Fix: once `Update.send` has returned (all of it sent, not asked for again),
  look briefly for what answers. Where Tasmota does not, keep the address for
  the next run and say nothing of it. Test: taken, then `Unseen`, and
  Ctrl-C in `otherwise`.

## Should-fix

### 4. With another converted device on the network, the silent one is never mentioned (does not hold the landing: not new)

`source.py:118-134` and `:159-171`.

The wait for a blocked device, and the stop for a silent one, are reached only
where the search finds nothing. L2 stopped and begun anew at once, with a
second Tasmota on the network:

- unattended, naming no device: the run adopts the second Tasmota, and with
  `--firmware sonoff` would go on to convert it (shown up to the adoption);
- attended: the choices are the other Tasmota, or "still on Sonoff's
  firmware". The second still ends in "already runs Sonoff's own firmware"
  (shown), the words this branch sets out to stop.

The choice of a lone device found is older than this branch, but the record
that would prevent it is now to hand. Fix: where this computer's last run left
a device part way or blocked, and it is not among those found, wait for it
first; then add it to the choices, and stop where nobody is there to choose.

### 5. A run may ask for the eWeLink password before it says the device is silent; unattended, that is all it says (does not hold the landing)

`source.py:412` (`refuse_silent`) and `:459` (`check_on_sonoff`), through
`arrival.sonoff_answers`, `account.device_id` and `ctx.account_devices`.

- "Asked last" is last of the tests in `refuse_silent`, but still before
  the question which device the run is for (`:415-424`).
- Shown: unattended with no password held, the stop is `NoOneToAnswer`, about
  the eWeLink password, in place of "does not answer, and this computer's last
  run of it left it ...". The true reason is lost.
- `check_on_sonoff`'s four minutes run by the plain clock, so time spent at
  that question is taken off them. The other waits here use `own_time`.
- Fix: attended, ask which device first. Unattended with no sign-in held or
  given, skip the eWeLink look and give `SILENT`. Pass `clock=own_time`.

### 6. Two commits mend others that were never pushed (holds the landing)

c68fea2a7 and 2eeb93e81 are fixes to 9155eb34e. The history rules ask for such
follow-ups to be squashed into the commit they belong to.

## Nits (none holds the landing)

- `own_update.py:457-460`: from its sixth try Tasmota asks for `<name>.gz`. If
  only those reach the computer, the stop says "another device, or asked for
  another file", and it is not counted as never fetched. Tell the device's own
  `.gz` apart.
- `own_update.py:480-482`: Tasmota also asks for `-minimal` after "wrong flash
  size" (`HTTP_UE_BIN_FOR_WRONG_FLASH`), which a packet changed in the image's
  first four bytes can cause. It is then told as no room, and not sent again.
  Safe. Where `room()` says there is enough, count it as refused.
- `docs/testing.md`: no blank line before "#### Still open (ESP8266)".
- `docs/testing.md`, "`list gate` 683 and `list gate small` 89": the tip lists
  684 and 90 (counted as before, main's 675 and 87 agree). No test holds them.
- `source.py:443` (`told_on_sonoff` in `check_on_sonoff`): no test fails with
  it taken out.
- The S20's page and `docs/what-happens.md` do not say that, on the way back
  from Tasmota, the device must reach the computer and a firewall rule may be
  asked for. The changelog and the research page say the first alone.

## The questions

**Is a device ever worse off than with today's upload?** Not found.

- Spoilt or cut: the MD5 fails before eboot's copy is set, and Tasmota runs on.
- Never fetched, or fetched by another device: nothing staged; the run stops.
- Asked for twice: the second request gets 404. The one serving is taken under a
  semaphore.
- Taken, the look failing: the device is on the good image; bug 3 is in words.
- Computer asleep or off, or the tool killed: the transfer is cut, nothing
  armed; `OtaUrl` holds this tool's address till the next run.
- Ctrl-C: the server cuts the transfer. In its last 16 to 32 KB the image may
  still go whole, and it is the checked one.
- A second run beside it: another port, another random path, and the device
  itself is held by the first run.
- What is given up is a conversion where the device cannot reach the computer.

**Can Tasmota install an image not meant, or not checked?** Not found, on any
path read. The person's address goes back only once the boot count is above
the one read before the last `Upgrade 1`; with no count, or no restart seen,
it is not put back. `Upgrade 1` waits for 30 s of uptime, so that count is
this boot's. A leftover of a killed run is met by a restart first, and an
earlier run's address is looked up by the device's MAC, newest first. An odd
address is read back raw (`CmndOtaUrl` does not expand `%d`), and one too long
is not taken, which stops the step before the update. The one hole is bug 1,
which leaves this tool's dead address, not another image.

**The judgement by the server's record.** "Taken" of one that was not can
happen, where Tasmota asks again after more than 10 s. It is harmless: Tasmota
is found still there a minute on and is sent it again. "Refused" of one that
was needs a second request from a device that is restarting: not found. The
10 s and 100 s fit the source (a retry 2 s after a failure). Neither they nor
the 50 s for putting the address back has been timed on a real chip.

**The server.** The file goes to the device's address alone, and to its MAC
where it says one, at a random path, once, and only during the send. A
stalled request ends in 30 s a piece. It is closed on every way out of the
`with`. The firewall code is B2's, unchanged; this step was not tried on
Windows or macOS.

**`source.py`, every family.** With no record, nothing changes on the way to
Tasmota or ESPHome. An old finished run, or one whose device is off the
network, does not stop a run for another device. A copied captures folder can
put the runs out of order, but a device with no address given is then still
let through. Now stopped or asked where yesterday it went on:

- an unattended run that names no device, where the last one is part way and
  still on the network: meant, and it says what to do;
- the same attended: one question more, maybe after a sign-in (5);
- `--firmware sonoff` with no record: a stop where it was a success. Fair,
  but for bug 2;
- up to 10 minutes' wait, only within 10 minutes of a run stopped at L2 or W2.

It can still act on a device not meant, as before this branch (4).

**What a person sees.** True but for 2, 3 and 5. "Switch it off and on" is
said only after the wait for a blocked Tasmota has run out.

**Shared code.** ESP32, Beken and B2 behave as before. `resend.py` gains one
outcome that only this step raises, and loses `last_refused`, which only the
ESP8266 used. The server's new options are all off by default, and B2 keeps
its 60 s.

**The report field.** In 0007 alone, unreleased, and its pinned hash matches.
Optional, so an older tool's report is taken. Counts and a step only.

**The suite.** `badimage-once` needs a refusal and a second serving in one
run, `corrupt-once` a refusal, `ownupdate` a counted refusal or no fetch (for
`stopped`, only that the update was offered). None can pass by the device
living. The stage spans agree with the source: down from 0xFB000. "Project
tasmota" replaces a pattern that never matched; a Tasmota that starts and then
dies would now read as FAIL, not BRICK, so it hides nothing.

**Tests.** The branch's own tests of these parts pass. Ten breaks were put
in, one at a time: no MD5 sent; the address put back with no restart; the kept
address not dropped at L2 (both places) or not put back at W2; a stopped server
sending on; a killed run's leftover not restarted; another address in the
answer to `Upgrade 1` accepted; Sonoff's firmware not asked after in
`refuse_silent`; the person's own word not taken in `check_on_sonoff`. All but
the last fail a test. The lists count 774, 621, 684 and 90; `docs/testing.md`
has the last two as 683 and 89.

**Private things.** No machine of ours is named, and `.env` is not read. The
person's address is kept in the run's own record and off the log.

## Would I let it near a real device?

Not at this tip. After bugs 1 to 3 are fixed, and with the maintainer's word:
yes, one with its backup kept and a serial cable to hand, as the times are the
emulator's alone.

## What the proof must run

1. `tasmota>sonoff:L2` and `unprobed>tasmota:W2`: fault-free, `corrupt-once`,
   `badimage-once`, every `ownupdate`, `crash-1`, `cancel-new`,
   `cancel-continue`, `deviceoff`, and the staged cuts and the revive.
2. L2 given up with an empty `OtaUrl`, which must be empty after (bug 1).
3. L2 taken, the installer kept off the Wi-Fi, and Ctrl-C at the question to
   join its network (bug 3).
4. On each family, a readout stopped part way, then `--firmware sonoff` (bug 2).
5. `source.py` as it now stands, which was not run in the emulator since the
   eWeLink question moved: on each family, back to Sonoff's firmware stopped
   and begun anew; Sonoff's firmware put back by other means with LAN control
   off; both with and without a sign-in held.
6. A fault-free F2 and L2 on an ESP32, and B2 on each family, for the shared code.
7. The firewall prompt at L2, on Linux and in the Windows emulator.
