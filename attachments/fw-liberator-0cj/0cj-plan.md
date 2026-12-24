# Plan: an ESP8266 Tasmota takes L2's installer and W2's full build only whole (fw-liberator-0cj)

## 1. Recommendation

Send both images by **Tasmota's own update from a URL** (`OtaUrl`, then
`Upgrade 1`), served by the tool's own HTTP server with an `x-MD5` header.
The Arduino core checks that MD5 over every byte it took before it writes
eboot's copy command, so a spoilt image is refused with Tasmota still
running. It is the only way found that makes the device itself refuse the
image; nothing the upload page takes can be made to, in any released Tasmota.

There is **no fallback to the unchecked upload page**. Where the device
cannot fetch from the computer, the run stops with Tasmota running as before
and says why (question 1). Every ESP8266 conversion already needs the device
to reach the computer once, at B2.

The device's own check is the only thing safety rests on. Everything the tool
judges from its server (taken, refused, cut, never fetched) only chooses what
it says and how soon it sends again.

## 2. What the sources say

Read at the versions the route installs: Tasmota 16.0.0, its ESP8266 core
(`tasmota/Arduino` 2.7.8, which platform-espressif8266 2026.09.00 names), and
ESPHome 2026.10.0. Nothing below was run.

### The upload page (today's way)

- `HandleUploadLoop` (`xdrv_01_9_webserver.ino`, 16.0.0 lines 3545-3800)
  checks the first byte (0xE9 or 0x1F) and, for 0xE9, the flash size in the
  header (3661-3678). It calls `Update.begin(maxSketchSpace)` (3682),
  `Update.write` for each block (3714) and `Update.end(true)` (3785). It never
  calls `Update.setMD5`. `fsz` is only logged on an ESP8266 (3575-3576, 3588).
- `UpdaterClass::end` (core `Updater.cpp` 286-291) compares an MD5 only where
  an expected one was set. With none, it goes on to `eboot_command_write`
  (308).
- So nothing of the body is checked. This matches what the suite saw.

### eboot

- `copy_raw` (`eboot.c` 118-203) erases each destination sector (163) and
  writes it with no check of the source. The compare pass after it is
  commented out ("disabled in 2.7.3", 233-241).
- **Compressed images are not checked either.** For a gzip source it reads
  the uncompressed length from the last four bytes (140-143), parses the
  header, and inflates with `uzlib_uncompress` (176), which checks no CRC-32.
  The gzip trailer's CRC is never read. A stream that fails to decode returns
  6 (178) only after sector 0 and every sector before the fault are already
  erased and written. `main` then clears the command (251) and resets (262),
  and what is left starts nothing.
- So gzip adds no check, and a decode error bricks as surely as a wrong byte.

### The update from a URL

- `CmndUpgrade` (`support_command.ino` 1331-1345) sets `ota_state_flag = 3`
  and answers `{"Upgrade":"Version … from <url>"}`. `CmndOtaUrl` (1358-1364)
  stores the URL in the settings and answers with the stored value.
- The state machine (`support_tasmota.ino` 1391-1540) calls `SettingsSave(1)`
  once, then `ESPhttpUpdate.update(OTAclient, full_ota_url, version)` (1512)
  with `rebootOnUpdate(false)`. On success it sets `restart_flag = 5`. On
  failure it sets `ota_state_flag = 2` and tries again about 2 s later.
- **Attempts**: `OTA_ATTEMPTS` is 10 on an ESP8266 (`tasmota.h` 220), which
  gives 9 downloads. The first 5 ask for the URL. The last 4 ask for
  `<url>.gz` unless the URL already holds `.gz` anywhere, in which case one
  more is made and it stops (1455-1461). So L2's `.bin` gets up to 5 + 4
  requests and W2's `tasmota.bin.gz` up to 6.
- **Minimal fallback**: on "too less space" or "wrong flash" it next asks for
  `<name>-minimal<type>` at the same place (1422-1452, 1517-1521). The boot
  time follow-up to that is compiled only into the minimal build (1655-1668).
- `GetOtaUrl` (`support_tasmota.ino` 69-81) runs the URL through `snprintf`
  where it holds `%d` or `%04d`.
- `ESP8266HTTPUpdate::handleUpdate` (core, 252-433) uses HTTP/1.0 and needs a
  `Content-Length`. It sends `x-ESP8266-STA-MAC` (267) and collects `x-MD5`
  (285). It refuses a length over the free sketch space (332-339) and a first
  byte that is neither 0xE9 nor 0x1F (367-389).
- `runUpdate` (455-503) calls `Update.begin(size)`, `Update.setMD5` (476),
  `writeStream`, then `Update.end()`.
- `_md5.add` runs on each buffer as it is written (`Updater.cpp` 387), over
  the bytes as received. On a mismatch `end()` calls
  `_setError(UPDATE_ERROR_MD5)` and returns before `eboot_command_write`
  (286-308). Nothing is armed and Tasmota runs on.
- A short read fails `writeStream` (stream timeout 8 s, tried twice), so
  `end()` is never reached.
- **`_target_md5` is never cleared**: not in `begin`, `_reset` or `end`
  (`Updater.cpp` 62-75, 77-196). The expected MD5 stays until the next
  `setMD5` or a restart.
- **Older cores**: `x-MD5` and the check before `eboot_command_write` are in
  esp8266/Arduino 2.3.0, 2.4.2 and 2.7.4 (read at those tags). 2.3.0 and
  2.4.2 compare case-sensitively against a lower-case digest, so the header
  must be lower-case hex.
- **Staging**: `Update.begin(size)` stages top-down, ending at `_FS_start`
  (`Updater.cpp` 129-132). On the 1 MB link that is 0xFB000. The upload page
  stages bottom-up from a sector past the app. With the pinned files:

  | | upload page (today) | update from a URL |
  |---|---|---|
  | L2, installer 307,200 bytes | 0xA4000-0xEF000 | 0xB0000-0xFB000 |
  | W2, `tasmota.bin.gz` 469,152 bytes | 0x80000-0xF3000 | 0x88000-0xFB000 |

  Both fit: `begin` needs the start at or past the running app's end
  (0xA3000 for the full build, 0x7F000 for lite).
- The URL's staging always covers Tasmota's rotating settings slots
  (0xF4000-0xFA000) and its quick-power-cycle sector (0xF3000).
  `SettingsSave(1)` pins saves to 0xFB000 first (`settings.ino`, rotate 1).
  This is how every 1 MB Tasmota updates itself.
- eboot's inflate at W2 writes 0x0-0xA3000 while reading 0x88000-0xFB000. The
  write pointer stays behind the read pointer throughout (by 0x58000 at the
  end).

### ESPHome at X3

Confirmed, and it covers this. ESPHome's update protocol always sends the
image's MD5 (`ota_esphome.cpp`, `set_update_md5`), and the tool sends it
(`esphome_ota.upload`). The ESP8266 backend adds every buffer to the MD5 and
refuses a mismatch (`ota_backend_esp8266.cpp`, 2026.10.0 lines 273-280)
before `eboot_command_write` (298). A packet changed on its way is refused
with ESPHome running. What it does not check is an image wrong before it was
sent, which is `BAD_IMAGE_STEPS`' note on X3 and not this issue.

### The ESP32 and Beken

Neither has this gap, by what the repository's research pages and suites
record (not re-read in the sources for this plan):

- **ESP32**: Tasmota's safeboot and ESPHome end an update with
  `esp_ota_end`, which verifies the image's appended SHA-256. The safeboot
  refuses a spoilt image as "Upload failed" once it has it whole
  (docs/espressif-research.md). Sonoff's updater checks the SHA-256 the
  `upgrade` command names.
- **Beken**: the bootloader checks the RBL's CRC-32 and FNV-1a before it
  writes (docs/beken-research.md). Sonoff's updater checks its digest at B2.

One caution applies to all three suites. `corrupt-once` today changes one
packet in 20 of 128 bytes or more, either way. A PASS does not show the image
was the packet changed (review round 12's finding on W2). Section 8 says what
this plan needs from the change being made on `grh-review12`.

## 3. The ways compared

| Way | Catches | Does not catch | New ways to fail | An older Tasmota |
|---|---|---|---|---|
| **A. Update from a URL with `x-MD5`** (recommended) | Any change to the body on its way. A short body. A changed `x-MD5` value or `Content-Length` (fails safe). | A flash write that reads back wrong (no way checks this). A changed header *name* turns the check off for that one transfer; the server sends the headers in their own segment, so this needs two spoilt packets in one transfer. | The device must reach the computer: a firewall rule (a password or elevation prompt, new on the way back from Tasmota), guest networks, client isolation, a wrong listen address. `OtaUrl` is changed and must be put back. Tasmota's own retries and `.gz` and `-minimal` requests must be answered 404. | Works back to core 2.3.0 (2016). Attempt counts differ; the tool does not depend on them. |
| **B. Something the upload page checks** | Nothing. | Everything in the body. | None. | No released Tasmota has a digest argument or header. |
| **B2. Prime the expected MD5, then upload** (`_target_md5` is never cleared) | The body, by accident of an upstream bug. | Stops working the day the core clears it. | Needs one fetch from the computer anyway, so it saves no reach. | Version-dependent. Rejected. |
| **C. Read the staged image back before the restart** | Nothing. | n/a | n/a | A release ESP8266 build has no command that reads or hashes flash (no Berry; the flash dump is a debug-only driver). The copy is armed in `Update.end`, before any read could happen. |
| **D. Send it compressed** | Nothing. | Everything; a decode error bricks too. | n/a | Same eboot. Rejected. |
| **E. A fix in Tasmota** (section 9) | The body, on the upload page, in a Tasmota that has it. | Every Tasmota already installed. | None. | Does not help L2, which meets whatever Tasmota the person runs. |

Per failure mode, way A:

- **The computer's firewall, or no reach**: Tasmota's connects fail, the
  server sees no request, and the run stops with Tasmota as it was.
- **A password on Tasmota**: unchanged. The two commands go through
  `Device.command`, which asks for it as today. The fetch needs none.
- **Low memory**: the same Updater as an upload, plus an HTTP client. A
  failed attempt leaves Tasmota running. Not measured.
- **The `.gz` retry**: answered 404. The raw installer is never served under
  another name.
- **`OtaUrl` left changed**: section 5.
- **Not enough room**: checked before anything is sent (section 4).

## 4. What changes, and where

### 4.1 The server: `tools/ewelink/ota_push.py`

Reuse `FirmwareServer` and `FirmwareHandler`, which already serve named files
to the device's address alone and count what was sent. Add:

- `headers`: extra response headers for a name (`x-MD5`, lower-case hex).
- A record of each request: when, the path, the status, how many body bytes
  went out, and whether the send ended in an error.
- A 403 where the request carries `x-ESP8266-STA-MAC` and it is not the
  device's MAC. The image holds the Wi-Fi password, as today's upload does.
- A send stall short enough for this caller (Tasmota gives up after 8 s
  twice), as a parameter. B2 keeps its own.

Names may hold a path. The file is served at `autoflash/<token>/<name>`,
with a fresh `secrets.token_urlsafe` token for each step.

### 4.2 The staging span: `tools/espressif/esp8266_tasmota.py`

Add `upgrade_span(size)` and `upgrade_room(app_size)` beside `upload_span`
and `upload_room`: top-down, ending at `UPLOAD_END`. The module's docstring
already says `Upgrade` stages this way. `upload_span` stays only if something
still uses it.

### 4.3 Sending: `tools/autoflash/routes/esp8266/tasmota.py`

One function both steps use, shaped as a `send` for `resend.until_taken`,
inside a context that owns the server for the whole step. L2
(`sonoff.step_helper_from_tasmota`) and W2 (`update_to_full`) swap their
`ctx.device.upload_image` call for it. `resend.until_taken`, `tasmota.taker`,
`until_update_safe`, `answering` and `sonoff.answered` stay as they are.

Before the first send:

1. **Room**: `tasmota_upload_room` (Status 4), asked before sending instead
   of after a refusal. Too little stops the step with today's advice
   (`no_room`), nothing sent. The stricter upload-page figure is kept.
2. **Port and firewall**: `firewall.choose_port`, `firewall.ensure_firewall`
   and `ctx.listen_ip()`, exactly as B2 (`helper_steps.send_installer`).
3. **The old `OtaUrl`**: read and kept in the run's state before it is
   changed (section 5).

Each send:

1. `until_update_safe`, as today. It matters more now: the URL's staging
   always covers the quick-power-cycle sector.
2. `OtaUrl http://<listen-ip>:<port>/autoflash/<token>/<name>`. The answer
   must be that URL exactly, or the step stops with nothing started. The URL
   holds no `%` and is far under Tasmota's 150 characters.
3. `Upgrade 1`. The answer must name the same URL. If it does not, Tasmota is
   restarted at once and the step stops.
4. Wait for the request, and serve the image **once**. Every other request in
   this send gets 404: Tasmota's own retries, `.gz`, `-minimal`.
5. Judge it, by the server's record:

   | What the server saw | Taken as | What follows (existing loop) |
   |---|---|---|
   | The whole body sent, no request after it within a short watch | may be taken | the look for the installer, or the full build, as today |
   | The whole body sent, then asked for again | refused (`handover.UpdateRefused`: "it did not arrive as sent") | Tasmota restarted, sent again, 3 sends at most |
   | The body cut part way | not taken, for certain: `Update.end` is never reached | restarted and sent again, without the minute's look |
   | `<name>-minimal…` asked for | no room | stop with `no_room`'s advice |
   | No request at all | never fetched | stop, with `firewall.firewall_hint` (4.4) |

   A re-request later than the watch is caught by the look as "still on
   Tasmota" and sent again. Slower, and as safe.

`name` is `autoflash-installer.bin` at L2 and `tasmota.bin.gz` at W2.

Why one transfer a send, and not Tasmota's own retries: it maps one to one
onto the loop every other step uses, so sends, restarts and the stop are said
alike, and the tool always knows which transfer a restart followed.

`Device` gains nothing but, at most, two thin helpers (`ota_url`,
`upgrade_from`). The upload page stays for the ESP32's F2 and L2.

### 4.4 Never fetched

`firewall.never_fetched` takes B2's delivery today. Give it what it needs
from either caller (whole, bytes served, error), so the same section and
hints are shown. One wait, long enough for Tasmota's own tries (about a
minute), then the stop. Not three sends.

### 4.5 Test hook

`--simulate-bad-image L2` and `W2` (`espressif_images.spoil_now`, `spoilt`),
as B2: the bytes served are spoilt while `x-MD5` names the good image. `L2:N`
spoils the first N sends.

### 4.6 Shared with the other families

The server (B2 of every family), the firewall and port handling, the resend
loop and the taker are shared and unchanged in behaviour. The ESP32 and Beken
routes are not changed.

## 5. The device's settings left as they were

Only `OtaUrl` is changed.

- **Kept first**: the value Tasmota says, stored in the run's state before
  the first `OtaUrl` is sent. A value that is this tool's own shape
  (`/autoflash/<token>/`, a killed run's leftover) is never kept as "old":
  the firmware's default is put back instead (`OtaUrl 1`).
- **Put back only on a Tasmota restarted since its last `Upgrade 1`.**
  Tasmota reads `OtaUrl` afresh for each of its retries. Putting back, say,
  the official URL while retries are pending would have Tasmota fetch and
  install that build unasked and unchecked. So: restart, wait for it back
  (`device.boot_changed`), then `OtaUrl <old>`, and read it back. The taker
  already restarts Tasmota after a refusal or a cut. This order is the one
  thing here that would be dangerous to get wrong; it gets its own unit test.
- **L2 taken**: nothing to put back. Tasmota is gone, and the way back writes
  the whole flash. The state's copy is dropped.
- **L2 given up or stopped, Tasmota running**: put back as above, in the
  step's exit path, Ctrl-C included, with a bound of well under a minute.
- **W2 taken**: the full build starts on lite's settings, so it holds the
  tool's URL. It has just started, so `OtaUrl <old>` is safe. W2 does it once
  the full build answers, and when done again while the state still holds a
  value. F4's `Reset 4` then rebuilds the defaults anyway.
- **The tool killed, or the computer off**: the state still holds the old
  value. The next run puts it back or goes on from it. The leftover URL
  points at a closed port with a one-time path.
- **Could not be put back**: the stop says the value and where to set it.

Other residue, each gone at the next restart, each as after any failed update
of Tasmota's own: saves pinned to the fixed slot; and the expected MD5, which
makes an upload of *another* image by hand fail until then. The tool restarts
Tasmota on every path where it gave the header and Tasmota is still running.

## 6. What the person sees, and each failure

Normal run: one line changes ("Sending the installer to Tasmota, from this
computer, as its own update..."). On the way back from Tasmota, where a
firewall is on, the firewall section and its prompt appear before the send.
That is new on that route. On the way to Tasmota, B2's rule is already there.

| Failure | The device | The run |
|---|---|---|
| Image changed on its way | Tasmota, running; nothing armed | "Tasmota refused …: restarting it and sending again (2 of 3)", then converts |
| Changed on all three sends | Tasmota, as before, `OtaUrl` put back | stops (`GaveUp`), "It runs as it did before" |
| Device cannot reach the computer | Tasmota, as before | stops, firewall hints shown |
| No port free | untouched | stops before anything is sent (as B2) |
| Not enough room | untouched | stops before anything is sent, with the advice |
| Tasmota wants its password | untouched | asked, as today |
| Transfer cut (network) | Tasmota, nothing armed | restarted and sent again |
| `OtaUrl` not taken as sent | Tasmota; nothing started | stops, safe to do again |

Never worse than today: every row ends on a running Tasmota or a converted
device. The one thing given up is a conversion that today succeeds, unchecked,
from a device that cannot reach the computer.

## 7. Power cuts and outages

| When | What is left | The run |
|---|---|---|
| Device off while staging | No command; Tasmota starts as it was | the transfer is cut; Tasmota is asked to restart, or the person to switch it off and on (the revive), then sent again |
| Device off after the MD5 passed, before the restart (about 6 s) | The command is in RTC memory and goes with the power; Tasmota starts | found still on Tasmota, sent again |
| Device off during eboot's copy | The existing brick window, the same size | EXPECTED-BRICK, as today |
| Wi-Fi off while staging | Tasmota's read times out; its retries fail fast; nothing armed | cut; restarted once it answers; sent again |
| Computer off, asleep, or the tool killed | Tasmota's retries find no server and end; `OtaUrl` and the expected MD5 left until the next run or restart | the next run carries on (section 5) |
| Ctrl-C twice | as the row above, but `OtaUrl` is put back on the way out | the next run sends again |

**The write table** (`sequences()` in the ESP8266 suite): `tasmota-stage`
and `lite-stage` take `upgrade_span` in place of `upload_span`. eboot's copy
parts do not change. The cut addresses and the revive scenarios follow from
the table. The fault-free journals are made again and `walk` checks the table
against them. Two things for the builder to confirm in the journal:

- Tasmota's own rotating settings save can now fall inside the stage's span.
  `walk` would count it as the stage begun. Harmless, and the cut is at the
  span's middle sector, which no save touches.
- The staged copy now lies over 0xF4000-0xFAFFF. The installer's record
  (0xF5000) is written there afterwards as before. The device's identity in
  Tasmota's settings survives in 0xFB000, where `SettingsSave(1)` just wrote
  it. `identity.in_settings` must still find it there (the way back with no
  backup, fw-liberator-5aj's ground).

## 8. Tests

### Tried first, before anything is built

By hand in the ESP8266 emulator, on Tasmota 16.0.0 full and lite, with a
throwaway server. If any of these does not behave as read, stop and report:

1. A good image with `x-MD5`: fetched, armed, the installer (or the full
   build) starts.
2. Spoilt bytes with the good `x-MD5`: refused, asked for again within a few
   seconds, Tasmota answering.
3. Spoilt bytes with no `x-MD5`: taken. This is what shows the scenarios can
   fail.
4. How long after a whole transfer the re-request comes, and how long the
   restart takes: these set the watch.
5. After L2 this way, the installer reads the identity from 0xFB000.

### Unit tests

- `tests/ewelink/test_ota_push.py`: headers served; the request record; the
  MAC refusal; a path with folders; B2's behaviour unchanged.
- `tests/espressif/test_esp8266_tasmota.py`: `upgrade_span`, `upgrade_room`
  with the pinned sizes.
- `tests/autoflash/routes/esp8266/test_tasmota.py` and `test_sonoff.py`,
  against a fake Tasmota that fetches from the real server:
  - taken; refused then taken; cut then taken; three refusals give up;
  - never fetched stops with the hint; the room refusal sends nothing;
  - 404 for a second request, `.gz` and `-minimal`;
  - `x-MD5` is lower-case and is the MD5 of the good image even when the
    bytes are spoilt by the hook;
  - `OtaUrl` answered wrongly stops before `Upgrade 1`;
  - `OtaUrl` kept before it is changed, never kept when it is the tool's
    own shape, put back on each exit;
  - **never put back before the boot has changed** (the commands recorded in
    order).
- `tests/autoflash/test_firewall.py`: `never_fetched` from both callers.
- `tests/repo/test_firmware_pins.py`: the room guard still holds.
- `tests/espressif/emulator/esp8266/test_fault_suite.py`: the lists, the
  table's spans, `NOT_YET` without this issue's entry.

### Scenarios (ESP8266 suite)

- `tasmota>sonoff:L2:corrupt-once` back on the list (its `NOT_YET` entry
  removed), and `unprobed>tasmota:W2:corrupt-once`, both with the change
  **landing in the image**. Judged PASS only where the suite's notes show a
  changed packet in the image's flow and the run shows a refused send sent
  again. Otherwise NOT-FIRED.
- `badimage-once` at L2 and W2 (`BAD_IMAGE_STEPS` gains both): the
  deterministic twin, by the hook in 4.5. This answers fw-liberator-tem for
  these two steps (question 3).
- New, shaped as `unnamed-stop` (a first run must stop with the device
  untouched, a second converts):
  - **spoilt every time** (`--simulate-bad-image L2:99`, and W2): the run
    stops; Tasmota answers; its `OtaUrl` is what it was at the start.
  - **the computer not reachable** (the device's way to the delivery port
    blocked in the emulated computer): the run stops with the hint; Tasmota
    as before; the second run, unblocked, converts.
- The end-of-run check on Tasmota also reads `OtaUrl` and fails where it is
  this computer's.
- The attended S20 scenarios that go back from Tasmota are run again; any
  whose emulated computer has a firewall gains the prompt's answer.
- `tools/repo/fault_coverage.py` cells for the new situations.

### What this needs from `grh-review12`

That branch changes how the corrupt fault picks its packet. This plan does
not touch that. It needs:

1. A scenario able to aim the change at one flow: here, packets the computer
   **sends from the run's delivery port**, of a full segment's length (so the
   response's header packet is not the one picked).
2. A note of what was changed (direction, port, length, count), so the
   verdict can require it.
3. The port known to the fault: any of `firewall.DELIVERY_PORTS`, or a
   "serving" phase event from the step, as B2's delivery emits.
4. This issue's `NOT_YET` entry left for this change to remove.

Order: this plan's suite commit goes after that branch lands.

### Each new check shown to fail when broken

| Break | Must fail |
|---|---|
| The server sends no `x-MD5` | L2 and W2 `badimage-once` and `corrupt-once`: a brick, as the issue saw |
| The hook spoils the MD5 with the bytes | `badimage-once` NOT-FIRED (nothing refused) |
| `OtaUrl` not put back | spoilt-every-time and not-reachable: `OtaUrl` changed; the end check |
| Put back before the restart | the unit test of the order |
| The second request served instead of 404 | unit test |
| The table keeps `upload_span` | `walk` names the stale stage |
| The corrupt fault aimed at the wrong flow | `corrupt-once` NOT-FIRED, not PASS |

## 9. A fix in Tasmota

Worth a pull request, small, and separate from this change (question 2).
Nothing is opened or drafted here.

- **What**: `HandleUploadLoop` takes an optional digest with the upload,
  beside `fsz` (for example `u2?fsz=…&md5=…`), and calls `Update.setMD5`
  after `Update.begin`, on the ESP8266 and the ESP32. `Update.end` then
  refuses a mismatch as upload error 6, before anything is armed.
- **Where**: `tasmota/tasmota_xdrv_driver/xdrv_01_9_webserver.ino`, about ten
  lines.
- **With it**: the expected MD5 that is never cleared. Tasmota cannot clear
  it through the core's API (`setMD5` refuses any string not 32 long), so
  after an update from a URL that sent `x-MD5`, an upload by hand of another
  image fails until a restart. That is a bug today. Its fix belongs in
  `begin()` of Tasmota's core fork (`tasmota/Arduino`, `Updater.cpp`): a
  second, one-line pull request.
- **What it would not do**: help any Tasmota already installed. L2 meets
  whatever the person runs, so the tool keeps the URL way regardless.

## 10. Docs, report and changelog

- `devices/sonoff-s20/research.md`: "What Tasmota checks of the installer"
  rewritten from read-not-tried to what was seen; the staging spans; the
  never-cleared MD5; eboot's gzip path.
- `docs/espressif-research.md`: "Room for an upload to Tasmota (ESP8266)"
  and the passage on the shared resend loop (ESP8266 L2 and W2 no longer use
  the upload page); the power-cut table's staging addresses.
- `docs/testing.md`: the six-scenarios paragraph, "Still open (ESP8266)",
  the `badimage-once` and `corrupt` rows, the new scenarios, the write table.
- `docs/what-happens.md`, `docs/troubleshooting.md`, the S20's page: the
  device fetches from the computer at this step too; the firewall rule on
  the way back from Tasmota.
- `docs/what-the-tool-sends.md`: the new report field.
- **Report** (the standing rule for refusals): how many sends of this step
  Tasmota refused and how many were never fetched, as a field beside
  `esp8266_tasmota`. A new migration (0011), a nightly alert for the first
  seen the day before, a docs line.
- `tools/repo/upstream_integration/`: the two Tasmota notes' `WHERE` and
  `THEN`, as the ESP8266 steps no longer upload. #25369's wait stays.
- `CHANGELOG.md`: one line under the unreleased version, beside the S20's
  other "in the emulator" lines.
- `tools/espressif/emulator/esp8266/README.md` where it lists scenarios.

## 11. Commits

Each whole and tested on its own:

1. The server: response headers, the request record, the MAC refusal.
2. `firewall.never_fetched` for either caller.
3. L2 and W2 by Tasmota's update from the computer, with `upgrade_span`, the
   write table, the hook, `OtaUrl` kept and put back, and their docs. The
   table moves with the route, or `walk` fails between commits.
4. The report field, its migration and alert.
5. The suite: `NOT_YET` entry out, `badimage-once` at L2 and W2, the two new
   stop scenarios, the end check's `OtaUrl`, coverage cells, docs/testing.md.
   After `grh-review12`.
6. Changelog.

## 12. Risks

- **Unproven in the emulator**: everything in section 2 was read. The
  emulated Tasmota has not yet fetched anything from the computer (Sonoff's
  firmware has, at B2). The first step in section 8 settles this before any
  code.
- **The watch for a re-request** is a guess until timed. Too short costs a
  minute on a refusal, never safety.
- **A real router's client isolation** stops the step where the upload page
  worked. Deliberate (question 1).
- **Older Tasmota at L2**: the check is in the core back to 2.3.0. Tasmota's
  own retry code before 16.0.0 was not read; the tool does not depend on its
  counts.
- **A flash write that goes wrong** is checked by neither way.
- **The quick-power-cycle erase** now always lies in the staged image.
  `until_update_safe` and lite's `SetOption65` already cover it; a regression
  there would now bite L2 too.
- **Windows and macOS**: the same firewall code as B2, not tried at this step.

## 13. Questions for the maintainer

1. **No unchecked fallback?** Where the device cannot fetch from the
   computer, stop with Tasmota running, rather than fall back to the upload
   page that checks nothing. *Recommended: yes, no fallback.* Every ESP8266
   conversion already needs that reach at B2, no ESP8266 kind is released, and
   a fallback would keep the cable-only failure for exactly the runs with the
   worst networks. The cost is a firewall prompt on the way back from Tasmota.
2. **Pull requests to Tasmota?** The optional digest on the upload page, and
   the never-cleared expected MD5 in the core fork (section 9). *Recommended:
   yes to both, prepared after this lands*, as they do not change what the
   tool does.
3. **fw-liberator-tem folded in?** `badimage-once` at L2 and W2 is the
   deterministic proof this change needs anyway. *Recommended: build it here
   and close tem with it.*

## 14. After the trials (2026-12-24): what changes, and wins over the sections above

Tried by hand in the ESP8266 emulator on Tasmota 16.0.0, full (L2) and lite
(W2). The design holds: a good image with `x-MD5` is taken and starts, L2's
installer still reads the device's identity, and an image with one byte
changed, or a wrong digest, is refused with Tasmota running and nothing at
0x0. A send takes about 2 s longer than today's upload.

1. **After a cut, no restart at once** (4.3, 7). Tasmota is blocked for about
   24 s (three 8 s timeouts, not two), so a restart sent at once goes
   unanswered and the run tells the person, wrongly, to switch the device off
   and on. Wait for its next request at the server, or for it to answer, then
   restart it. The emulated chip takes 6 to 8 minutes over those 24 s: the
   suite's limits allow for it. Poll little while waiting: an emulated device
   asked for its status several times a second then crashed once.
2. **Spoilt with no digest is not always a brick** (8). W2 bricked; L2's
   installer started with the wrong byte in it. Judge `badimage-once` and
   `corrupt-once` by the refusal and the second send, never by whether the
   device lives.
3. **The `-minimal` name** (4.3). Tasmota replaces from the last dash, so
   `autoflash-installer.bin` is asked for as `autoflash-minimal.bin`. Use a
   name with no dash, or match any `-minimal`. That refusal also looks like a
   cut at first (part of the body sent, then dropped): look at the next
   request before calling it one.
4. **Never fetched: wait about 100 s** (4.4), not a minute: 94 s with nobody
   at the address, 22 s with nothing on the port.
5. **The watch for a second request: 10 s.** It came within 5 s, even loaded.
6. **The `OtaUrl` pitfall is real** (5). Put back while Tasmota was retrying
   after 404s, the next retry fetched that other image, with no digest, and
   installed it. The restart before putting it back is a safety rule, most of
   all on the never-fetched path, where no digest was ever read.
7. Tasmota reports only its last failure (a 404 after a refusal), so the tool
   judges by its server's record, never by what Tasmota says.

Not shown: real chips' times, an older Tasmota, one with a web password, and
the tool putting `OtaUrl` back itself.
