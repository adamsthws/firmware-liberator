# fw-liberator-grh: review round 13

What was reviewed: `git log -p 44c4c0d0e..4835e4c15` (10 commits, the fixes
for round 12). By reading, by listing the suites' scenarios, by small
read-only Python snippets, and by reading the results and run logs kept from
the earlier proofs and from this branch's own emulator runs. No tests, lint or
emulators were run. Lines are those of 4835e4c15.

**1 bug, 6 should-fix, 4 nits.** Round 12's B1, S1, S2, S4 and N1 to N5 are
fixed. S3 is fixed in part (S1 below).

## Bug

### B1. A fault that missed the end-of-run check still passes if the device was slow to answer before the check

`tools/repo/fault_verdicts.py:1770` (`end_check_missed`);
`tools/autoflash/report.py:535` (`answer_wait`), called at `:565` and `:659`
before `end_check_begun()`

The claim: a check that passed though no run waited for the device is
NOT-FIRED. The test for it is whether any run's log has "The device answered
again after". The check also says that in its first wait, before its
`end-check` event, which is the moment the fault is timed by. So a device that
took a second to answer as the check began counts as one that waited the fault
out. A fault that then came too late is a PASS that tried nothing, which is
what this commit is meant to end.

It happens. Kept ESP8266 run logs, on the kind whose check is over in 0.2 s:

- 14:38:20 "The device answered again after 1s.", `end-check` event 14:38:21
- 01:27:11 the same line, `end-check` event 01:27:11

Runs on the other families have it before the check too, one of 156 s.

Shown, from the repository's root:

```python
from tools.repo import fault_verdicts as v
v.end_check_missed("end", ["    The device answered again after 1s.\n    Relay: Switches\n"])  # False
```

Fix: count only a wait after the `end-check` event. The simplest is for
`answer_wait` to write an event of its own (with its seconds), and for
`end_check_missed` to take the runs' events and look for one after the phase
in the same run. Add the case above to its test.

## Should-fix

### S1. The list of outages that passed only by a switch off and on leaves out all of B2's

`docs/testing.md:2922-2931` and `:2963-2968`; the same list in
fw-liberator-f41's comment

The list was made from the results' `switched`. The runner has a second note
for the same act: `power_cycles`, the switch between two runs because the last
one asked for it (`recover`). By it, in the results of the whole list of 11
December, every outage at B2 passed only so, on both routes from Sonoff's
firmware: `outage-5`, `-15`, `-30`, `-120`, `-180` and `double-outage-30`,
with 2 or 3 switches and 3 or 4 runs each. `tasmota>sonoff:R1:outage-30` had
one too, in one result.

The serial output of B2's `outage-5` and `-30` shows Sonoff's firmware
scanning on after the access point was back and never joining for good, until
it was switched off. So "a joined Tasmota or ESPHome" is too narrow as well
(`BEKENSIM_REJOIN`, `docs/testing.md:2705`, `:2963`). The Beken suite's B2
outages pass in one run.

Effect: 12 scenarios would not be run again with fw-liberator-f41's fix.

Shown: in the kept ESP8266 results, the rows with `outage-` in their id and
`notes.power_cycles`.

Fix: add B2 (and that R1) to the list and to the issue, and say "a joined
device".

### S2. NO-TRAFFIC is done for good at a step that does move data, where it now means the fault came too late

`tools/repo/fault_verdicts.py:1788` (`handling_problem`), `:897` (`DONE`);
`docs/testing.md:1931`

NO-TRAFFIC is in `DONE` because the step "never sent" a packet to change and a
run again would find the same. That holds at a step that moves nothing. At one
that moves data the fault now starts only once the first share is told, with
the filters put on from outside, and needs 20 packets of one length band after
that. Miss them and the step's data went by untouched, by timing alone. The
batch does not run it again.

The margin is small already. In this branch's own run of
`esphome>sonoff:X3:corrupt-once` the whole upload took 1.4 s, and its note
says the packet was changed with 85% told as moved. The send after it took
0.6 s.

Shown: `sed -n 1779,1789p tools/repo/fault_verdicts.py`, and that result's
`corrupted` note.

Fix: where the step had a transfer (`moved` was not None), a corrupt that
changed nothing is NOT-FIRED. Keep NO-TRAFFIC for a step that moves nothing.

### S3. The note says packets are "of" a transfer they were not chosen from

`tools/repo/fault_verdicts.py:1739` (`corrupted_note`);
`tools/beken/emulator/fault_suite.py` (`corrupt`) and
`tools/espressif/emulator/fault_suite.py` (`fault`, corrupt), both passing
`moved_in_step(...) or moved` as read after the fault

The filters are chosen by what moved as the fault began. The note names what
had moved by its end. At a step begun with nothing moved (`FEW_PACKETS`, a
still step) the filters take any packet, both ways, yet a transfer told
meanwhile gets the credit. This branch's own run of
`esphome>tasmota:D5:corrupt-once` says: "3 packet(s), 527 bytes, to the
device; 3 packet(s), 515 bytes, from the device; ... 1 packet(s), 1502 bytes,
from the device, of bootloader, 100% of it told as moved". The bootloader goes
to the device, so those from it were not of it.

This is the note a reader, and fw-liberator-0cj's verdict, is to rely on.

Shown:

```python
v.corrupted_note("filter protocol ip pref 21 u32\n pedit\n Sent 634 bytes 1 pkt", {"what": "bootloader", "percent": 100})
# '1 packet(s), 634 bytes, from the device, of bootloader, 100% of it told as moved'
```

Fix: say "of" only where the filters were chosen for a transfer, and take the
later share only if its `what` is the same. Otherwise: "of any the step sent".

### S4. On the Beken runner a packet changed after the step ended counts as changed in it

`tools/beken/emulator/fault_suite.py`, `corrupt`'s loop

The loop looks whether the step has ended, sleeps 0.2 s, then counts. A step
that ends in that sleep leaves the filters on the next one, and a packet
changed there is counted. The Espressif suite notes this (`mistimed`,
MISTIMED); this runner, which the ESP8266 suite uses too, does not. It was so
before, but this branch claims the fault never lands elsewhere, and the still
steps now change one packet in two, so the first of the next step is a likely
hit.

Fix: once the filters are off, look for the step's "done" event. If it was
told before the look that found the packet, note `mistimed` and end MISTIMED.

### S5. On the Beken runner NOT-FIRED hides a screen or handshake failure

`tools/beken/emulator/fault_suite.py:1961`, before the FAIL-SCREEN and
FAIL-HANDSHAKE-SLOW checks

`end_check_missed`'s docstring says it is asked only of a scenario nothing
else failed, and the Espressif suite asks it last. Here it is asked before the
screen and the handshakes, and both of those look only at a PASS (the
handshakes at a FAIL too). A run with a stage's output left behind whose fault
also missed is NOT-FIRED, with no note of the screen.

Fix: ask it last in `judged`.

### S6. End-check scenarios are listed for kinds they cannot land on: no relay, and likely no meter

`tools/beken/emulator/fault_suite.py:2413`;
`tools/espressif/emulator/fault_suite.py`, `inject` and `fault` (outage)

The commit found that a check of a device with no meter is over in 0.2 s, too
soon for a switch from outside, and cuts `deviceoff` from inside the emulator.
`outage` is still brought from outside, in both runners. The kinds with no
meter include one Beken and several Espressif ones
(`git grep -n has_meter=False tools/autoflash/kinds.py`), whose lists have
`end:outage-30` and `-120`. If their checks are as quick, each is NOT-FIRED
every time, and a batch runs NOT-FIRED again. That is more honest than the old
PASS, but nobody is told those lists cannot finish. fw-liberator-f41's comment
says so for the S20 alone.

And one case that is certain: an ESP8266 kind with no relay (`has_relay=False`:
the RF Bridge 433 and the L1) makes no end-of-run check (`report.py:823`), so
its `end-check` event never comes. The new `end:deviceoff-30` is in its list
all the same, on both routes, and can only be NOT-REACHED. Until this branch
its end-check scenarios were all in `NOT_YET`. Shown:
`AUTOFLASH_ESP8266_EMU_FLASH_DEVICE=sonoff-rfbridge433
tools/espressif/emulator/esp8266/fault_suite.py list | grep :end:`.

By reading, for the outages: no result of these two on a device with no meter was found. The
gate's lists are not touched on the other two families, whose gate devices all
have a meter.

Fix: no end-check scenarios for a kind with no relay. For no meter, take the
router off from inside too, as the point comes, or leave these out of such a
kind's list with an issue.

## Nits

- **N1.** `tools/repo/fault_gate.py:236`: every line a suite writes to stderr
  while listing is shown as what it leaves out. A migration notice or a
  Python warning would be too. Pick out `left_out`'s line, or change the
  comment.
- **N2.** `tools/beken/emulator/fault_suite.py`'s module docstring lists what
  each scenario is judged by, but not FAIL-SPOILT-FIRMWARE, nor the NOT-FIRED
  of a check nobody waited in.
- **N3.** `tools/espressif/emulator/esp8266/fault_suite.py:1668`: a flash file
  that cannot be read (`flash_now` gives `b""`) is said as "not the pinned"
  Tasmota. Say it could not be read.
- **N4.** Where a step moves more than one thing, only the first is ever
  spoilt. At `esphome>tasmota:S1` that is the installer's copy of itself, not
  Tasmota's safeboot. The note says so; docs/testing.md could.

## The questions

- **Can a scenario still pass without its fault landing where it says?** Yes:
  B1 for the end check, and S4's 0.2 s for the corrupt fault. Otherwise the
  corrupt fault holds:
  - *When*: the step's first "moved" event, then the last one told, whose name
    chooses the filters. *Direction*: `backup` and `read` are the only
    transfers from the device in the tool, and the filters have it right for
    data the device fetches as well, since the computer is the sender either
    way.
  - *512 bytes*: no transfer was found that sends only less. Seen at B2, L1,
    W1, W2, I1, X3, R1, N2, N3, E1, E2, O1, F2 and the ESP32's L2. The backup
    and readout reads were not run since the change.
  - *Compressed*: the bytes on the wire are what is changed, so it lands. No
    route's image goes over TLS.
  - *Sent again good*: the changed packet has a good checksum, so the receiver
    takes it and does not ask again. Only a copy of one already taken would be
    dropped; that is rare, and not told apart.
  - *Still steps, one packet in 2*: these do test what they claim, a spoilt
    request or answer. The packets seen were 150 to 458 bytes, at L1, W2 and
    F4.
- **Does a changed verdict turn a failure into something milder, or a good run
  into a failure?** S5 is the one way a failure is hidden. A check that gave
  up stays FAIL-CHECKS on all three suites. In the kept results every good
  pass of an end-check outage whose log was kept has its wait, so the metered
  devices are safe. S2 is a miss taken as done; S6 is a scenario that cannot
  finish.
- **FAIL-SPOILT-FIRMWARE** compares the first bytes of the device's flash, as
  long as the pinned `tasmota.bin`, with its SHA-256. Settings are past that
  length, and names, the template and the identity are in the settings. W1
  writes the same file as it is, its header not changed. Nothing legitimate
  was found that trips it. The ESP8266 alone is right: elsewhere the receiver
  checks the whole image first.
- **The lock.** Whole or nothing at each kill point: before the group's
  rename the start is removed, after it `recover` finishes it, and after the
  swap only a stale group file is left. No deadlock: nothing inside takes the
  lock again, and it is not the prep's own. Two processes are kept apart by
  the prep's exclusive file lock, held over all its chains; the thread lock
  need not do it. An unpack takes no thread lock, and runs no chains.
- **The coverage table** is now right for the end check, each family's tried
  cells and those still to come. It does not tell steps apart for any other
  fault, so the ESP8266's `corrupt-once` shows as tried though both uploads to
  Tasmota are left out. Only the suite's own line says that.
- **Bounds.** The new waits are all limited. The CA's lock wait is shorter
  than its step's.
- **Rules.** All ten commits are signed, with no attribution. No machine of
  ours is named.

## For `esp8266-checked-upload`

- The direction still holds when the device fetches: the computer sends.
  Name the transfer anything but `backup` or `read`.
- **S2 gets worse.** If that branch counts what was served by looking every
  `MOVED_POLL` (2 s), as `serve_to_device` does, a short download may be over
  before the first share is told. Tell each piece as it is sent.
- `spoilt_firmware` cannot judge L2, where the device ends on Sonoff's
  firmware. A spoilt installer has been seen to start there. So L2's
  `corrupt-once` must be judged by the refusal and the second send, as that
  plan says, before it goes back on the list.
- Its plan asks for the delivery port and the count in the note. The note has
  the count, bytes and way, not the port, and S3 must be fixed first.

## Landing

Not yet. B1 leaves open the false PASS that commit set out to close. Fix it,
with S1 to S5, which are each a few lines; S6's relay half is one line; its meter half may be
an issue. The rest holds.
