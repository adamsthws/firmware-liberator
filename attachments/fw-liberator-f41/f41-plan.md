# Plan: fw-liberator-f41, a joined ESP8266 joins its Wi-Fi again after an outage in the emulator

Researched 29 December 2026 on one test machine, on the present image
(`e5304b396e2cfb97`, patches up to 0042). No code is landed: the fix below
was tried as a sketch in images built under names of their own.

## What was found

**The symptom is still there** on the present image: 0041 and 0042 did not
touch it. The five scenarios and `sonoff>tasmota:B2:outage-30`, `NOT_YET`
emptied in a tree of its own, one batch:

| Scenario | Verdict | Whether the device joined again by itself |
| --- | --- | --- |
| `sonoff>tasmota:end:outage-30` | FAIL-CHECKS, 1 run | no: two handshakes finished after the return, no address ("Connect failed with AP timeout", the router's last DHCP request from before the outage), then 86 "has not answered" lines |
| `sonoff>tasmota:end:outage-120` | FAIL-CHECKS, 1 run | no: the same, 57 lines |
| `sonoff>esphome:end:outage-30` | FAIL-CHECKS, 1 run | no: no handshake finished after the return, 30 lines |
| `sonoff>esphome:end:outage-120` | FAIL-CHECKS, 1 run | no: the same, 12 lines |
| `sonoff>tasmota:F4:outage-5` | FAIL, 5 runs | no: nothing from the device after the return, in any run |
| `sonoff>tasmota:B2:outage-30` | PASS, 3 runs | no: converted only after two switches off and on |

**The cause is one line of bekensim's ESP8266 MAC model, not the station's
keys or the access point.** `Esp8266WifiDma::capture`
(`src/esp8266/esp8266_wifi_dma.cpp`) refuses a send whose control word has
bit 27 or 28 set ("unsupported protected or block-ACK Wi-Fi TX exchange"),
and `esp8266_mmio_write` (`src/esp8266/esp8266_mmio.cpp`) takes a refused
send silently: it stores the word and returns, raising no interrupt and
logging nothing. The firmware waits for that send's completion for ever.

Bit 27 is "send this frame behind an RTS". Espressif's SDK sets it by
itself once a data frame has gone unacknowledged:

- Seen, with every send and reception logged (a trial patch): the access
  point goes off while the device has data to send; the frame is sent three
  times with no acknowledgement (status 5, as the model gives it), and the
  fourth write of the same queue has control `0xc9......` where the first
  three had `0xc1......`. That write is the one refused. From then on the
  device writes nothing more to that queue (queue 2, where its data goes):
  no DHCP request after "dhcp client start...", no TCP, no ARP. Queue 0
  (management, null frames, and the handshake's messages) carries on, which
  is why the device still authenticates, associates and, at first, finishes
  the four-way handshake.
- Read in the SDK (NONOS 2.2.x `libpp.a`, `lmac.o` and `wdev.o`,
  disassembled): `lmacSetTxFrame` ORs `0x08000000` into the control word
  from bit 14 of the frame's flags, and `lmacProcessAckTimeout` takes a
  frame with that flag as a long retry, a frame without as a short one: the
  flag is 802.11's RTS. `wDev_ProcessFiq` takes the completion's status
  (bits 31:28 of `0x3ff20c84`) as 0 sent, 1 `lmacProcessTxRtsError`,
  2 `lmacProcessCtsTimeout`, 4 `lmacProcessTxError`, 5
  `lmacProcessAckTimeout`. `lmacProcessCtsTimeout` acts only on a queue
  whose send has not started (its state 1; `lmacProcessTXStartData` makes
  it 2), so a missing CTS must come with no start-of-send event.
- An idle device does not meet it: Sonoff's firmware with nothing to send
  but its 28-byte null frames (queue 0, never behind an RTS, eleven tries
  each) joined again by itself after 30 s off, twice running, the second
  time while it answered pings (by its joining again, no reply was caught
  in flight as the access point went). It takes a data frame of the device's own in flight as the access
  point goes: a transfer (B2's upload, L2, W1, W2, R1, X3), or the tool's
  commands being answered (F4, the end-of-run check).

**Why each firmware fails**, all on the same lower MAC (Sonoff's 3.8.2 on
NONOS 2.2, Tasmota 16.0.0 and ESPHome on Arduino's core over NONOS 2.2.x):

| Firmware | Seen | What it shows |
| --- | --- | --- |
| Sonoff's 3.8.2 (`sonoff>tasmota:B2:outage-30`) | a 286-byte frame sent three times unacknowledged, the fourth write `0xc962....` refused; after the access point's return: handshake finished, "connected", "dhcp client start...", no send on queue 2 ever, no address; the firmware leaves 17 s later and tries again; from the third try the handshake's first message arrives (the MAC takes it) and no second message is sent | data queue stopped at the refused send |
| Tasmota 16.0.0 (`sonoff>tasmota:end:outage-30`) | on the sketch image: a 100-byte and a 314-byte frame each sent three times, then behind an RTS (`rts 1`), 66 such sends in the run, each ended as "no CTS"; unfixed: two handshakes finished, "Connect failed with AP timeout", no DHCP request at the router, then no handshake answered | the same request, refused on the present image |
| ESPHome (`sonoff>esphome:end:outage-30`) | a 76-byte frame sent three times unacknowledged, the fourth write `0xc962....` refused; no send on queue 2 after it; the handshake's first message taken by the MAC 40 times and never answered | the same, and nothing left for the handshake from the first try |
| Tasmota, 5 s off (`sonoff>tasmota:F4:outage-5`) | unfixed: nothing from the device after the return for 10 minutes: no "data from ..., not associated: deauthenticated (reason 7)" line, which the access point writes at the first data frame of a station it forgot | the device, its data queue stopped, sends nothing, so the access point, which forgot it, never tells it to join again; the SDK, by its log, never took the access point for lost (inferred: 5 s is inside its beacon limit) |

**Still only inferred:**

- Why, after two or three tries, the handshake's first message is no longer
  answered (ESPHome: from the first). The frames queued behind the stopped
  send are never freed, and the handshake's messages are allocated from the
  same pool, so it runs out (inferred from the order of events; the pool
  was not read). With the sketch the symptom is gone, so whatever the
  mechanism, it follows from the refused send.
- That the SDK asks for the RTS on the fourth try of any data frame: seen
  for frames of 76, 100, 286 and 314 bytes on the three firmwares; the rule that sets
  the flag (rate control's) was not read.
- That bit 28 is CTS-to-self (`lmacSetTxFrame` sets it from bit 15 of the
  flags beside bit 14's RTS). No firmware was seen to set it.
- The installer's SDK (ESP8266_RTOS_SDK v3.4) was not seen asking for an RTS:
  no scenario here cut its data off.

**With the sketch** (below) in an image of its own, the same six, one batch,
and the two ESPHome ones once more beside it:

| Scenario | Verdict | Whether the device joined again by itself |
| --- | --- | --- |
| `sonoff>tasmota:end:outage-30` | PASS, 1 run (and once more with logging) | yes: one handshake after the return, "Connected" 6 s later, no switch |
| `sonoff>tasmota:end:outage-120` | PASS, 1 run | yes, no switch |
| `sonoff>esphome:end:outage-30` | PASS, 1 run, twice | yes, no switch |
| `sonoff>esphome:end:outage-120` | PASS, 1 run, twice | yes, no switch |
| `sonoff>tasmota:F4:outage-5` | PASS, 1 run | yes: the device's next data frame is answered "not associated: deauthenticated (reason 7)", and it joins again at once; no switch |
| `sonoff>tasmota:B2:outage-30` | PASS, 1 run with logging; PASS, 3 runs without | yes, both times: address back within seconds of the return. In the first Sonoff's firmware carried its fetch on and restarted into the installer, no switch. In the second it had given the fetch up (151,552 of 298,484 bytes fetched; the tool's words, "Cloud rejected upgrade command: error 404"), the tool said to switch the device off and on, as it does for any delivery cut off, and two switches followed. So a switch at B2 is not this fault alone |

With logging, the sends behind an RTS were all in the outage: 33 and 66 of
them in the two runs, each ended "no CTS", none refused, and the queue
carried on. The branch where a CTS does come never ran in a scenario (an
access point on the air acknowledges, so the SDK does not get to its
fourth try): the patch's unit tests hold it.

## Upstream

`tools/bekensim/UPSTREAM` pins `3afc3a6`. Upstream's head is `8b46268`
(24 December 2026), four commits on, 222 files changed. Read, nothing
opened there:

- **It has the same fault.** `capture` still refuses `control&0x18000000`
  with the same words, `esp8266_mmio_write` still stores a refused write
  and returns, and the model has no RTS stage and no status but 0 and 5.
- What it did change around it: real CCMP and TKIP through the MAC's key
  table (`src/esp/esp_wifi_crypto.cpp`, `wpa2_ccmp.cpp`, `wpa2_tkip.cpp`,
  which replaces what patches 0004 and 0014 do another way), a supplicant,
  the group key's RSC in the handshake's third message, the reserved FCS
  bytes of a send, a broadcast BSSID filter, and the ESP32-S3.
- **A move to it is not the better route for this bug**: it does not fix
  it, and it is fw-liberator-jn7's work (the patches re-based, 0004 and 0014
  dropped or rewritten, the Beken suites proven again). The fix here is
  small and sits in code upstream left as it was, so it carries over to the
  new pin as it is. Do f41 first, on the present pin; jn7 takes the patch
  along.
- The fix is upstream's to have: prepare it as a pull request there, as
  others of these patches were (BekenEmulator #3 to #5), once the user
  agrees to open one, recorded in `docs/upstream-contributions.md` in the
  same change.

## The fix

One new patch, `tools/bekensim/patches/0043-esp8266-frame-behind-an-rts.patch`,
to `src/esp8266/esp8266_wifi_dma.{h,cpp}` only (about 50 lines), with its
tests in upstream's `tests/esp8266/test_esp8266_wifi_dma.cpp`:

1. `capture` takes bit 27: `Frame::rts`. Bit 28 stays refused, under words
   of its own. An RTS for a group address is refused (it has no receiver to
   answer).
2. Two stages before the frame goes on the air, `RTS_ON_AIR` and `WAIT_CTS`.
   After the backoff the RTS is on the air for its own time (16 bytes at the
   basic rate); then it is given to the air as a real control frame (`b4 00`,
   duration, the frame's receiver, its transmitter), through the same
   `Air::transmit` a data frame goes through. `WifiAir::on_device_tx`
   already answers that only for a receiver on the air, which is exactly
   when a CTS comes: no change to `wifipeer.cpp`, and the RTS is in the
   capture file with the rest.
3. A CTS: after SIFS, the CTS and SIFS the frame is sent as any other
   (start-of-send event, its airtime, its acknowledgement or status 5).
4. No CTS: after the CTS timeout the send completes with status 2 in bits
   31:28 and **no** start-of-send event (new outcome `CTS_TIMEOUT`), which
   the SDK's `lmacProcessCtsTimeout` takes; it tries again or gives the
   frame up, and the queue is free.

The sketch, as tried, is kept beside this plan
(`f41-sketch/0001-esp8266-a-frame-behind-an-RTS-is-sent-once-a-CTS-ans.patch`);
the builder writes the patch from it, with its header's reasoning and the
tests:

- bit 27 with a peer that answers: the RTS on the air first (its 16 bytes),
  no start event before the CTS, then the frame, status 0;
- bit 27 with no peer answering: the frame never on the air, no start
  event, completion with status 2, and the next write of that queue
  accepted once the event is acknowledged;
- the timing of both (`next_event_ticks`);
- bit 27 for a group address and bit 28 refused, nothing published.

**Recommended with it, in the same patch or one beside it** (one image
either way): a refused send is said, once for each reason, in the
emulator's own log (`[WIFI] the MAC refused a send: ...`). Today it leaves
no trace, which is why this took a debug build to find. Making it stop the
run instead would be the stricter choice and the riskier one: over these
runs the RTS was the only send refused, but that is six scenarios' worth of
evidence. The builder checks how `diagnostic_` is used before choosing how.

Not in the fix: the RTS's duration field, bit 28, statuses 1 and 4.

### What else shares that code

- `esp8266_wifi_dma.cpp` is the ESP8266's MAC alone. The Beken backend has
  its own MAC model (0028 gives it `RETRY_LIMIT_REACHED`), and the ESP32's
  path sends through `esp32_mmio.cpp`. `WifiAir` and `WifiPeer`, which all
  share, are not changed: they are only handed one more kind of frame, a
  16-byte control frame, which `WifiPeer::on_device_tx` already passes by
  (only a PS-Poll among control frames is acted on).
- **The image is shared**: any patch is a new tag for the Beken emulator
  too. Its behaviour should be byte for byte as before; it is proven, not
  assumed (below).
- The helper (`helper_check.py`), the attended suite and the emulator check
  run the same ESP8266 MAC, and gain the same fix.

## How it is proven

1. **bekensim's own tests** under the patch (`esp8266-emu.sh test`): all
   pass, the new ones among them. Baseline on the present image: 40,770
   checks in 62 suites, none failed; the same under the sketch.
2. **Each new test seen to fail** without its half of the fix.
3. **The five scenarios** pass on the built image, each in its first run
   with no switch off and on and no restart of the device (the result's
   `runs` and its notes' `power_cycles`, and the serial log: no "switched
   off", the device's own "Connected" or address after the return, no "has
   not answered" line after it).
4. **`sonoff>tasmota:B2:outage-30`**: Sonoff's firmware has its address
   again by itself after the return (its serial output: "connected with",
   then `ip:`), whether or not the run then asks for a switch (above).
5. **Break it to see it fail**: with the patch's status 2 made 5, or its
   stages taken out, the five fail again (one is enough: `sonoff>tasmota:end:outage-30`).
6. **The Beken side on the new image**: the Beken emulator check and the
   gate's small Beken list, as any image change is held to.
7. Unit suite, website tests and lint as for every landing.

### Scenarios to run again

On the new image, each judged by whether the device joined again by
itself, not only by its verdict:

- the five: `sonoff>tasmota:end:outage-30` and `-120`,
  `sonoff>esphome:end:outage-30` and `-120`, `sonoff>tasmota:F4:outage-5`;
- those that passed only by a switch off and on (docs/testing.md, "What
  runs have shown (ESP8266)", and the issue's comments), 31 in all:
  B2 on both routes, every length and `double-outage-30` (12);
  `tasmota>sonoff:L2` `outage-15`, `-30` and the double (3);
  `esphome>sonoff:X3` `outage-5`, `-180` and the double (3);
  `unprobed>tasmota:W2` `outage-5`, `-15`, `-120` and the double (4);
  `sonoff>tasmota:W1:outage-120`, `unprobed>tasmota:W1:outage-180` (2);
  `tasmota>sonoff:R1:outage-30` and `-180` (2);
  `sonoff>tasmota:F4` `outage-15` to `-180` and the double (5);
- B2's cancel, crash, hangup, power-cut and sleep, which also ended by a
  switch. At B2 a switch is the tool's own answer to a delivery cut off
  (seen above with the sketch), so these are judged by the device's
  joining again, where its network went at all, not by the switch.

Take the ids from `list`, not from here. All of it is inside the whole
ESP8266 list that fw-liberator-grh runs next on the same image, so run
these first as f41's proof (about 40 scenarios), then the whole list as
grh's.

### Taking the five out of `NOT_YET`

In the change that lands the patch, or the one after its proof:

- `tools/espressif/emulator/esp8266/fault_suite.py`: `NOT_YET` empty,
  `BEKENSIM_REJOIN` gone.
- `tools/repo/fault_coverage.py`: `end-check-outage` off `NOT_YET` for the
  ESP8266 (`tests/repo/test_suite_coverage.py` says so once it is tried).
- `tools/repo/fault_points.py`: the comment at `END_CHECK_FAMILY_FAULTS`
  ("until its outages can").
- Tests: `tests/espressif/emulator/esp8266/test_fault_suite.py`
  (`NotYetTests`, the end-of-run check's list), `tests/repo/test_fault_gate.py`
  (the S20's four, the "left out" line).
- `docs/testing.md`: the list's count, the paragraph on scenarios left out,
  "Still open (ESP8266)", and what the runs showed, with the cause;
  `tools/bekensim/README.md`: the patch, beside 0014;
  `CHANGELOG.md` as the emulator's other fixes are.

### What the image change costs

- A new tag: every computer and test machine builds it once (94 s on an
  8-core test machine, measured) or pulls it where it is published. The
  pin does not move, so its source archive is the one already cached.
- Saved starts name their firmware's builds, not the image: `starts
  --check` says whether any must be made again (none for this; those saved
  before the change that made them name their builds are made again once
  whatever happens here).
- Results so far carry the old tag in `image`. Nothing reads a pass across
  tags as a pass on the new one: the whole ESP8266 list on the new image is
  grh's next step anyway, and the Beken proof is step 6.
- Nothing else was found waiting for this image's next
  (`tests/repo/test_emulator_images.py` holds no form to the present tag);
  fw-liberator-jn7 is an image of its own, later.

## Open questions

1. **`end:deviceoff-30` on the ESP8266** was added to try the check's wait
   "until its outages can". Once they can, does it stay? It is a moment a
   person can meet, so the plan keeps it; taking it out is the user's to
   agree.
2. **A refused send: said in the log, or the run stopped?** The plan says
   the log.
3. **The pull request upstream**: prepared with the patch; opening it waits
   for the user's word.
4. **A switch at B2 stays possible** after the fix: Sonoff's firmware gives
   up a fetch cut off for long enough, and the tool then asks for the
   switch. Whether its 12 outages should be held to "no switch" (which they
   cannot all meet) or to "the device joined again" is the judging rule's
   to say; the plan says the second. Whether a real device's firmware gives
   the fetch up the same way was not looked at here.
5. The end-of-run check's outages were expected to come NOT-FIRED on an S20
   at times (its check is over in 0.2 s). Here all four fired. If the whole
   run shows one NOT-FIRED, it is cut from inside the emulator, as
   `end:deviceoff-30` is.

## Where the evidence is

The batches' results and logs, the runs with every send logged, the sketch
and the logging patch are kept with the private test results, in a folder
of 29 December 2026 named for this issue. The sketch is also beside this
plan, in `f41-sketch/`. The trial's results name the present image's tag
in `image`, though they ran on trial images: those were labelled with the
tree's tag so that the emulator's script took them as they were; each
folder's name says which it was (unfixed with logging, the sketch, the
sketch with logging). Nothing of the trial is on `main`, and the trial's
images, tree and branch are deleted.
