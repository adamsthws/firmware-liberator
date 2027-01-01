# Plan for fw-liberator-fm7: one emulated access point for both engines (open, WPA2, mixed, WPA3)

Read at main `12c4f14be`, with the pin move of fw-liberator-uzy as its branch has it (QEMU fork at `1d913c1`,
patches `0001` and `0002` left). Nothing here was run in an emulator or built.

Marks used: **read** = the source was read (file named); **inferred** = concluded from what was read, not seen
running; **to try** = only an emulator run settles it.

Public sources read, each fetched as a single file and only read:
- lcgamboa/qemu at `64aed50` (today's pin) and `1d913c1` (uzy's): `hw/misc/esp32_wifi.c`, `esp32c3_wifi.c`,
  `esp32_wifi_ap.c`, `esp32_wlan_packet.c`, `include/hw/misc/esp32_wifi.h`; the branch's commit list to 2026-12-10.
- espressif/esp-idf `release/v5.5`: `components/wpa_supplicant/esp_supplicant/src/esp_wpa_main.c`, `esp_wpa3.c`,
  `esp_wifi_driver.h`; `components/esp_wifi/include/esp_wifi_crypto_types.h`.
- esp32-open-mac/esp32-open-mac `main`: `main/hardware.c` (a third party's reading of the ESP32's MAC registers).

## 0. The recommendation, in short

1. **The issue is still open, and about a third of it is worth building now.** QEMU's access points are still
   open-only, upstream has added nothing (read: no Wi-Fi security commit in the fork to 2026-12-10), and
   `tools/repo/access_point.py` still has no QEMU side.
2. **Build: WPA2 with a password that can be changed while the device runs, on QEMU; WPA3 alone advertised there
   (seen, never joined), as bekensim's is; the station on the device's own network told to join or leave; and the
   one interface, one list of kind names and one shared check for both engines.** That gets nearly all the worth:
   every gap the tool's tests have on an ESP32 today (section 3) is a password or a refusal, none is SAE.
3. **Do not build a real SAE handshake now, on either engine, and do not offer `mixed` on QEMU without it.**
   An ESP-IDF station with SAE built in (the installer, ESPHome) picks SAE on a mixed network (inferred; E0 tries
   it), so a `mixed` network whose SAE is refused would be one that real transition networks are not: runs would
   fail for the emulator's reason. Real SAE is one to two weeks in each engine, changes no decision of the tool
   on an ESP32, and a real device against hostapd (as fw-liberator-sv4 plans for the S61) is stronger evidence
   for less. It goes to a new issue beside fw-liberator-krz (section 4.5).
4. **"One access point" is one interface and one behaviour, not one program.** Each engine keeps its access point
   inside itself (section 4.1 says why an access point outside both was rejected). Written twice: the frames and
   the WPA2 handshake (C++ in bekensim, as upstream has it; C in the QEMU fork). Written once: the kinds' names,
   the control words, `AccessPoint`, the shared checks and scenarios.
5. **First a cheap experiment (E0)**, because the largest unknown is not ours to read: what Espressif's closed
   Wi-Fi libraries ask of the MAC hardware once a key is installed. Half a day settles the advertised kinds; two to
   three days more settle whether a WPA2 link carries data in the fork's model. If it does not, the issue narrows
   to the advertised kinds and the interface.
6. **One new Espressif image, after uzy's is published; no bekensim image.** Every step that touches `patches/`
   or `container/` goes on one branch and is published once.

The maintainer's questions are in section 9.

## 1. What has changed since the issue was written (early December)

| The issue or its comment says | Now |
| --- | --- |
| "to test plat_wifi_security" | There is no such call. The platform's is `plat_wifi_scan` (`firmware/helper/core/helper_platform.h`), read by the core's `network_security`; `core_rsn_security` reads an RSN element only where a platform passes one (the ESP8266's). ESP-IDF's helper takes the scan record's `authmode` (`security_of`, `platform_espidf.c`): on an ESP32 the advertised kinds test that mapping and the tool's judgement, not the element's reader |
| "ESP32 finals join WPA3, so ESP32 runs are never refused" | Not so since `b8be37eef`: `wifi_security.JOINS` has Tasmota on the ESP32 and ESP32-C3 as not joining WPA3 alone (SAE compiled out of its prebuilt libraries). So an ESP32 run to Tasmota on a WPA3-only network is refused, and no emulator has ever shown it |
| "bekensim's access point already advertises open, wpa2, mixed and wpa3" | True, and nothing automated uses it: no suite, check or attended scenario names a kind (read: no `security` in any `fault_suite.py`, `helper_check.py`, `check.py` or attended JSON). `--wifi-security` and `control router security KIND` have been run by hand only |
| "QEMU offers none yet" (the interface) | Still so. It has router off and on (patch 0002, now upstream), no password, no kinds, and its station on the device's own network cannot be told to leave |
| "New fork patches take the next free number (0040 is now taken)" | bekensim's patches run to 0044 |
| The QEMU side is "a WPA3-capable access point" | WPA2 first: it is what the tests lack (section 3) |
| Patch numbers on the QEMU side | uzy's branch moves the pin to `1d913c1` and leaves `0001` (cache window) and `0002` (LED fade). This issue's patches are `0003` on, written against `1d913c1`, and wait for uzy to land |
| Phase B "a new router password on QEMU: a small patch, or not on this engine" | The plan attached to fw-liberator-n4q.2 chose "not on this engine", naming this issue. Step 4 here takes that exception away |

## 2. What there is today

### 2.1 bekensim (Beken, ESP8266)

- **The access point** is upstream's `src/wifipeer.cpp` and `src/wpa2.cpp` (C++), with this project's patches
  (read: their headers): 0013 (the four-way handshake as an access point runs it: message 1 four times, a key
  message at its own length), 0014 (ESP8266 CCMP frames through the MAC model), 0015/0028 (several peers),
  0016/0029 (the radio bridged to tap devices), 0017/0030 (router off, on, on with a new password; the clock),
  0018 (frames held for a dozing station), 0022 (the four kinds; message 3 carries the advertised RSN element;
  beacons as long as a router's), 0031 (the station on the device's own network: heard, join, leave).
- **No real encryption on the air.** 0014's own words: a protected frame goes "on the air as what it carries", the
  CCMP header and the MIC's room dropped; towards the device the MAC model puts a CCMP header with a rising packet
  number and room for the MIC back, which the SDK checks and strips. The handshake is real (keys derived, MICs
  checked); the data frames' cipher is the emulator's own business. The same trick is what QEMU needs.
- **Kinds**: open, wpa2 (PSK), mixed (PSK and SAE, management frame protection capable), wpa3 (SAE alone,
  protection required). Only PSK is joined; SAE authentication is refused (status 13), a PSK association to wpa3
  too (43). PMF-required and SAE are fw-liberator-krz, behind fw-liberator-gzf.
- **Driven by** the control port (`router off|on [PASSWORD]`, `router security KIND`, `station`, `station
  join|leave`), reached through `tools/repo/access_point.py`'s `BekensimAccessPoint`, the supervisor
  (`tools/beken/emulator/device_bekensim.py`, `device_state.py`, `tools/espressif/emulator/esp8266/device.py`) and
  the `router` file of the state folder.
- **Used by**: `helper_checks.own_network_retry_checks` (the Beken and ESP8266 `helper_check.py`'s `retry`),
  the Beken `helper_check.py`'s `wifi` group ("the password refused"), the Beken and ESP8266 fault suites'
  router faults, `esp8266/update_check.py` (`router on PASSWORD`), five attended scenarios (`"router": "on
  changed-wifi-pass"`), `NetworksPutOut`.

### 2.2 QEMU (ESP32, ESP32-C3)

- **The model** (read at both pins): `esp32_wifi.c` and `esp32c3_wifi.c` are two thin fronts (registers kept in one
  array, a write to the TX descriptor register handing a whole 802.11 frame to `Esp32_WLAN_handle_frame`, a frame
  for the guest copied into its next RX descriptor behind a `wifi_pkt_rx_ctrl` header); `esp32_wifi_ap.c` is one
  access point for both chips, and `esp32_wlan_packet.c` builds its frames.
- **The access point**: three fixed networks (`access_points[]`, the first `PICSimLabWifi`), beacons with
  capability `1` and no RSN element, open-system authentication answered with success, association answered, data
  frames bridged to the QEMU network device as Ethernet. No cipher, no handshake, no key anywhere (read: no
  `RSN`, `WPA`, `CCMP` or `EAPOL` in the files). `esp32_wifi.h` notes "0x800 - 0x814 are cryptography registers,
  likely for WPA and WEP"; nothing reads them.
- **Router off and on**: the `access-points-off` property (this project's patch, upstream since #19): no beacons,
  nothing answered, a joined station deauthenticated.
- **The station side**: the host as a station of the guest's own network (#15, in the pin): it joins any network
  the guest puts out as soon as it beacons, with open-system authentication, and says `guest SoftAP NAME up` /
  `gone`. It cannot be told to leave. Every own network this project's firmware raises is open
  (`platform_espidf.c`: `WIFI_AUTH_OPEN`; `devices/shared-esphome/base.yaml`: `ap: {}`; Tasmota's), so the station
  needs no WPA2 of its own. Not planned.
- **Driven by** `container/bin/device router off|on` (a `qom-set` on the monitor socket, read back) and
  `device-supervisor` (`-global driver=esp32_wifi,property=access-points-off,value=on` when a new QEMU starts
  during an outage); `bin/softap-status` keeps the network the guest puts out; `bin/wifi-root` moves the
  computer. All five are in the image.
- **The home network** is written into the device's flash with no password (`rewrite_nvs.py`, `sanitise_device.py`,
  from the checkout), and named in about twenty places (`PICSimLabWifi`).

### 2.3 What an ESP32's firmware asks of the hardware and of an access point

| | WPA2-PSK | WPA3 (SAE) |
| --- | --- | --- |
| Scan | `authmode` from the beacon's or probe response's RSN element, inside the closed library (inferred: the public scan record has no element) | the same; `WIFI_AUTH_WPA2_WPA3_PSK` and `WIFI_AUTH_WPA3_PSK` only where SAE is built in (seen on the ESP8266's SDK, docs/espressif-research.md; to try on ESP-IDF) |
| Authentication | open system | algorithm 3; commit and confirm built and parsed in the open supplicant (`esp_wpa3.c`: `wpa3_build_sae_msg`, `wpa3_parse_sae_msg`), group 19 alone (`g_allowed_groups`), hash-to-element only where the access point's RSNXE offers it, else hunting and pecking (read) |
| Four-way handshake | in the open supplicant; EAPOL-Key frames are data frames. Key descriptor 2: HMAC-SHA1 MIC, AES key wrap of the GTK (the standard's; not read in ESP-IDF) | key descriptor 0: AES-CMAC MIC, SHA-256 key derivation; message 3 carries the IGTK too |
| Key install | `wpa_install_key` calls `esp_wifi_set_sta_key_internal` (read), which is in the closed library. What it writes to the MAC is not public | the same, and `esp_wifi_set_igtk_internal` |
| Data frames | encrypted by the MAC hardware (inferred: esp32-open-mac's `hardware.c` puts a "crypto key slot" in the TX register `MAC_TX_PLCP1`, at `0x3ff74258`, outside the fork's 4 KiB register window; the fork names crypto registers at `0x800`). Whether the driver leaves the CCMP header and the MIC's room in the buffer, and what it expects of a received frame, is **to try** (on the ESP8266 it does both, patch 0014) | the same |
| Management frames | none protected unless the access point offers protection; ESP-IDF's station then always takes it (`wifi_pmf_config_t`, quoted in `wifi_security.py`) | protection required: unicast deauthentication and SA Query under CCMP, broadcast under BIP. The supplicant hands the closed library software `ccmp_encrypt`, `ccmp_decrypt`, `omac1_aes_128` and `aes_gmac` (`wpa_crypto_funcs_t`, read); that these are for management frames is inferred |

What an access point in the model must do, then:

- **WPA2**: the RSN element in beacons and probe responses (and the privacy bit); message 1 sent again as 0013
  found; message 2's MIC checked against the passphrase; message 3 with the same RSN element and the wrapped GTK;
  message 4; then the data frames' shim (section 4.2). No real cipher.
- **WPA3 joined**: all of that with the other key descriptor, plus SAE (elliptic-curve arithmetic on P-256, the
  anti-clogging token optional), the IGTK, BIP on a broadcast deauthentication and real AES-CCM on a unicast one
  (or the router going off is only noticed by missing beacons). That is the cost section 0.3 declines.

## 3. What the tool gains

Each row is something this project's code does that no emulator run on an ESP32 or ESP32-C3 reaches today.

| Behaviour | Why not today | Needs | A real-device bug it would have caught |
| --- | --- | --- | --- |
| A Wi-Fi password through the whole ESP32 route: read off the device's flash (`context.py`: only an ESP32's is), given to the installer, to Tasmota, to ESPHome; kept out of the log and the report | the emulated home network has none, so every run carries an empty one | WPA2 | none recorded. The nearest: 4.0.0's "a readout of an ESP32 device takes your Wi-Fi password out of its settings however short it is" (CHANGELOG), whose emulator runs have no password to take out |
| The installer saying "a password refused" (`plat_wifi_failure`'s `JOIN_REFUSED`, from ESP-IDF's reasons) | against an open access point a password given ends as "no network of that name" (the authmode threshold), so the Espressif `helper_check.py` `wifi` group tries "not found" and "joined" only; the Beken one tries "the password refused" too | WPA2 | none recorded; the mapping of five ESP-IDF reasons is untried anywhere |
| The attended situations `home-wifi-changed`, `own-network`, `own-network-joined-early` in the cell (conversion, espressif) | `attended_suite.NOT_IN`: "only a bekensim emulator's router changes the home Wi-Fi's password" | WPA2 with the password changed while running | the 4.0.0 fixes "ESPHome stays on the Wi-Fi you last gave the device" were seen in the emulator; on an ESP32 only through `update_check.py`'s stand-in below |
| `update_check.py` on an ESP32 with a right password that is one | "The emulated home network is an open one, so its right password is none" (docs/testing.md) | WPA2 | as above |
| `Engine.router(on, password)` on QEMU (phase B) | raises `NotOnThisEngine` naming this issue | WPA2 with the password changed | - |
| The `retry` group of the Espressif `helper_check.py` with a station that joins afresh and leaves | "QEMU's offers none yet, so its retry tries the silent station alone" (docs/testing.md) | the station told to join or leave | none recorded; the ESP8266's three-minute retry was found this way |
| Tasmota on an ESP32 refused on a WPA3-only network, end to end: the installer's `/status` word, `wifi_security.refusal`, the choice forgotten, the report's `home_wifi` field | no kind but open | wpa3 advertised | none recorded; covered by unit tests only, on every chip |
| The helper's `security_of` (ESP-IDF's auth modes to the core's) | no kind but open | wpa2 and wpa3 advertised | - |
| The installer and ESPHome joining WPA3 alone or a mixed network by SAE on an ESP32 | no SAE | a real SAE handshake | none recorded. `JOINS` says yes from ESP-IDF's and ESPHome's source; nobody has reported otherwise |

**Is a real SAE handshake worth its cost?** No, not now. It would turn one table entry (ESPHome on an ESP32 joins
WPA3 alone) from "read" to "seen in an emulator whose MAC is a model": weaker than one evening with a real ESP32
and hostapd, and it changes no refusal, since that entry is already yes. Its cost is one to two weeks in QEMU
(section 2.3) and about the same in bekensim (fw-liberator-krz's estimate), plus real CCMP and BIP for protected
management frames. Where SAE has an open question is the BK7238 (`JOINS` says not known), and there
fw-liberator-sv4's real device answers it first.

**Does the smaller goal get most of the worth?** Yes: every row but the last needs WPA2, the kinds advertised or
the station's control. "The kinds advertised only", without a WPA2 join, would get two rows of nine.

## 4. The design

### 4.1 One interface over two access points, and why not one access point

Three ways to have "one access point" were weighed.

| | What it is | Verdict |
| --- | --- | --- |
| A. One access point outside both engines (a program of this project's, or hostapd), each engine handing raw 802.11 frames over a socket | one implementation, and hostapd would bring SAE and PMF with it | **Rejected.** hostapd needs a kernel radio (mac80211), which a container on a shared test machine or a CI runner does not give. Either way the access point would run on the computer's clock while bekensim's device time is its instruction count, held to the wall's only when asked (0017): handshake and beacon timing would fail for the emulator's reason. Both engines' proven Wi-Fi patches (0013-0031; the fork's model) would be rewritten, and every verdict of every suite put at risk at once, against the epic's rule of one engine change at a time |
| B. One C source for the access point's core (RSN element, four-way handshake), built into both engines | the handshake written once | **Not now.** bekensim already has upstream's `wpa2.cpp`, proven by a month of suites; replacing it means a new bekensim image and all its verdicts for no new behaviour. Worth doing for SAE, if SAE is ever built: section 4.5 |
| C. Each engine's own access point, behind one interface, one vocabulary and shared checks | the frames and the handshake twice; everything a suite or a person touches once | **Recommended** |

What is once, and where:

- `tools/repo/access_point.py`: the `AccessPoint` protocol gains the router's password and its kind;
  `KINDS = ("open", "wpa2", "mixed", "wpa3")`, the one list of names (today only in bekensim's patch and in
  `emulator-room.sh`'s `wifi_security_kind`, which a test then holds to it); `QemuAccessPoint` beside
  `BekensimAccessPoint`. Each adapter says which kinds its engine offers; `mixed` on QEMU raises with its reason
  and the follow-up issue's id.
- `tools/repo/helper_checks.py`: a shared group that tries each kind an engine offers and a wrong password, run
  by all three `helper_check.py`. It is the first automated user of the kinds on either engine.
- The control words: `router off`, `router on [PASSWORD]`, `router security KIND`, `station join|leave`, the same
  on `container/bin/device` as on bekensim's control port; `--wifi-security KIND` on `emu.sh` as on
  `beken-emu.sh` and `esp8266-emu.sh`, through the same `wifi_security_kind`.
- The attended scenarios and their situations; `unattended_run.switch_router` taking `on PASSWORD` on both.

What is twice, each with its reason beside it: the access point's frames and handshake (each engine's own model
of its radio); how the control reaches the engine (QMP properties against the control port), one adapter each.

### 4.2 The QEMU patches (against `1d913c1`)

**0003, WPA2-PSK** (about 700-900 lines with its test; for scale, bekensim's 0022 is 791 and the old 0002 185):

- `hw/misc/esp32_wifi_wpa.c`, new, with its header: the passphrase to the PMK (QEMU's `qcrypto_pbkdf2`), the
  PTK (PRF-384 over HMAC-SHA1), the EAPOL-Key MIC, the AES key wrap of the GTK (over `qcrypto_cipher`), the RSN
  element for a kind, the key messages built and checked. No QEMU device state in it, so it can be tested alone.
  The nonce from `qemu_guest_getrandom`, which the fork's Wi-Fi already uses, so a seeded run stays the same.
- `hw/misc/esp32_wlan_packet.c`: the RSN element and the privacy bit in beacons and probe responses.
- `hw/misc/esp32_wifi_ap.c`: after association to a network with a password, message 1 (again each second, four
  times, as 0013), message 2 checked, message 3 with the advertised element, message 4; no data bridged until
  then; a station that never gets there deauthenticated. Two class properties beside `access-points-off`:
  `ap-security` (`open`, the default, so nothing changes unless set; `wpa2`) and `ap-passphrase`, both settable
  while running; a change deauthenticates the joined station, as a router's does.
- `esp32_wifi.c`, `esp32c3_wifi.c`: the data frames' shim on a keyed link, as E0 finds it to be. Expected
  (inferred from 0014): on the way out the CCMP header and the MIC's room dropped and Protected cleared; on the
  way in Protected set, a header with a rising packet number and the group key's id on group frames, room for
  the MIC.
- `tests/unit/test-esp32-wifi-wpa.c`: the standard's vectors (802.11 Annex J's passphrase-to-PSK and PRF
  vectors, RFC 3394's key wrap) and one whole exchange against a station written in the test. `emu.Dockerfile`
  builds and runs it before the emulators are copied out, so no image is made of a core that fails it.

**0004, WPA3 alone, advertised** (about 100 lines): `ap-security=wpa3`: the element with SAE alone and
protection required; SAE authentication answered with status 13, a PSK association with 43: bekensim's 0022
behaviour, word for word. Built only if E0a shows ESP-IDF's scan then says WPA3.

**0005, the station on the guest's network told to leave** (about 50 lines): a property `softap-station-off`;
while set, the host's station leaves (a deauthentication) and does not join, and still says which network it hears.

### 4.3 The container (in the image) and the checkout (not)

In the image: `bin/device` gains `router on [PASSWORD]`, `router security KIND`, `station join|leave` (each a
`qom-set` read back, as `access_points` is); `bin/device-supervisor` passes the kind and password of the run
folder to a QEMU it starts, as it does `router-off`. About 40 lines of shell. If phase B's container step (B4 of
the plan attached to fw-liberator-n4q.2: the supervisor run from the checkout, following the state folder's
files) is ready for the same image, these go into that supervisor instead and need no image again.

From the checkout, no image: `rewrite_nvs.py --password`; `emu.sh --wifi-security`; `access_point.py`;
`unattended_run.switch_router`; the checks and scenarios.

**The default stays open.** The home network of an Espressif emulator stays `PICSimLabWifi` with no password
unless a run asks for WPA2 (question Q3). The scenarios that need a password start from today's saved starts and
give the router one as it comes back (`router on PASSWORD`, which makes the network WPA2 as on bekensim).

### 4.4 Upstream, and the pin

- lcgamboa has merged every pull request of this project's so far, so the odds are good, and a WPA2
  access point is useful to the fork's own users. Offered, **only with the maintainer's approval**, as three pull
  requests in the patches' order, each with its row in `docs/upstream-contributions.md` and its check in
  `tools/repo/upstream_integration/` in the same change. Defaults unchanged, so nothing of theirs moves.
- espressif/qemu: believed to have no Wi-Fi model to take it (not checked for this plan; check before any
  page says so).
- For fw-liberator-uzy: this issue starts after uzy lands and its image is published, and adds three patches to
  the two uzy leaves. They drop at a later pin move once merged, as the eight just did.

### 4.5 What is deferred, as one new issue beside fw-liberator-krz

"A real SAE handshake in both engines' access points, and `mixed` on QEMU": SAE on P-256 with hunting and
pecking, the SAE key descriptor, the IGTK, BIP and CCMP on protected management frames. If built, write its core
once in plain C with the few primitives it needs passed in (as `firmware/helper/core/` is one core with host
tests), and build it into both engines: option B of 4.1, where it pays. It waits for fw-liberator-sv4's result
and fw-liberator-gzf.

## 5. The image

- **What is hashed** (`image.sh tag`): `tools/espressif/emulator/emu.Dockerfile`, `patches/`, `container/`,
  `UPSTREAM`. This plan changes the first three. Nothing of bekensim's image changes.
- **What a new image costs** (docs/emulator.md; the plan attached to fw-liberator-n4q.2, section 3): every
  computer gets it the next time an emulator starts from a checkout with the change, pulled in under a minute
  once published, else built (QEMU from source, a few minutes, one at a time under the image's lock). It is
  published by the image workflow at the maintainer's next push. Until then each test machine and each other
  session's worktree builds its own after rebasing. A gate's two sides then name two images, so the image must
  be the only change between them.
- **What rides the same rebuild**: steps 1 to 3 here, always. Phase B's B4 and phase D's shared router and
  stand-ins (fw-liberator-n4q.4) if ready; they are blocked behind fw-liberator-34s, -n4q.1 and -n4q.3, so most
  likely they are not, and this issue should not wait for them (Q6).
- **`tests/repo/test_emulator_images.py`**: its docstring's rule applies to anything that would only make the
  two emulators alike in a hashed file. Here: the `device` command's new words are tested in
  `tests/espressif/emulator/container/bin/test_device.py`; `test_each_patch_is_named_alike` holds the new
  patches' names.

## 6. The steps

Each lands alone with `git merge --ff-only`, behind `tests/run.py`, `tools/repo/lint.py` on what changed, its
docs in the same commit, and its proof. Sizes: S under 150 changed lines, M to 400, L to 900, tests not counted.
Steps 1 to 3 are commits on one image branch, proved on local builds of that branch and landed together.

### E0. The experiment (nothing lands but findings)

A scratch worktree on uzy's branch with one throwaway patch under `patches/`; `image.sh build` gives a local
image nobody else has; removed by its exact tag when done. One emulator at a time.

- **E0a, half a day.** The patch: an RSN element by a `-global` property (PSK; PSK and SAE; SAE alone), and a
  line printed for each write at register offsets `0x800` to `0xbff` and for each frame the guest sends (type,
  subtype, flags, length, an authentication's algorithm). Run each chip's published helper alone, as
  `helper_check.py` starts it, its flash naming the network with a password. Read off, on the ESP32-C3 and the
  classic ESP32:
  1. what `/status` and the log say the network asks, for each element (settles the advertised kinds);
  2. on the mixed element, the algorithm the helper (SAE built in) sends, and Tasmota's (SAE left out): 0 or 3
     (settles whether `mixed` without SAE is honest);
  3. that the association request carries an RSN element and no data frame follows (the supplicant waits for
     message 1).
- **E0b, two to three days.** The throwaway grows an unpolished handshake, enough to reach the key's install.
  Read off: the register writes around it; whether a read-back value is waited for (the model answers every
  register with what was last written, so a "busy" bit would never clear); what the first data frames look like
  out of the guest; and, by trial, what a frame into the guest must look like to be taken. Passed when a DHCP
  lease and an answer to `GET /status` cross the keyed link on both chips, for the helper, then Sonoff's own
  firmware (a public S60 and a public classic ESP32 device), Tasmota and ESPHome.
- **The stop rule**: three days of E0b with no lease on either chip ends it. The issue then narrows to steps 2,
  3 and 5 with WPA2 advertised and never joined, and says so.
- **Recorded** in docs/espressif-research.md (a section on what the Wi-Fi libraries ask of the MAC for a keyed
  link, marked seen in the emulator), with how it was watched.

### 1. QEMU: a WPA2-PSK access point (L; image)

Patch 0003 of 4.2; `emu.Dockerfile` runs its unit test; `bin/device router on [PASSWORD]` and `router security
KIND`, `device-supervisor`'s two arguments; `rewrite_nvs.py --password`.

- Unit tests: the patch's own (vectors; a whole exchange; a wrong passphrase gets no message 3; message 3's
  element equals the beacon's). Shown to fail: one byte of the PRF's label changed; the element in message 3
  left out. `test_device.py`: the new words give these `qom-set` lines and refuse another kind. Shown to fail:
  the password dropped from the line. `tests/espressif/emulator/test_rewrite_nvs.py`: the password written and
  read back. Shown to fail: the empty one written regardless.
- Shortest proof: each chip's helper alone on `ap-security=wpa2`: joined with the right password, a lease,
  `/status` says `wpa2`; with a wrong one, not joined and "refused". Then, default open, nothing moved:
  `emulator_check.py` on one ESP32-C3 and one classic ESP32 device, and the cover
  `tasmota>esphome:L2:outage-5`, `tasmota>esphome:L2:fallback-150`, `sonoff>tasmota:C3:ownnet-cut`.

### 2. QEMU: WPA3 alone, advertised (S; image; only if E0a says the scan reads it)

Patch 0004; `device router security wpa3`.

- Unit tests: the element's bytes for `wpa3` read by the helper core's own reader (`core_rsn_security`, through
  the host tests' build) as `SECURITY_WPA3`, and `wpa2`'s as `SECURITY_WPA2`: one vector file both use. Shown to
  fail: the PSK suite left in the wpa3 element.
- Shortest proof: the helper alone, the router changed to `wpa3` while it is joined: it loses the network,
  raises its own, and `/status` says `wpa3-only` of the details given.

### 3. QEMU: the station on the device's network joins and leaves (S; image)

Patch 0005; `device station join|leave`.

- Unit tests: `test_device.py` for the words. Shown to fail: `leave` sending `join`'s value.
- Shortest proof: the helper alone on its own network: `leave`, and `plat_wifi_own_joined` goes false (the log's
  "nobody on the bridge's own network"); `join`, and it is back.

**The image's gate, once, for steps 1 to 3 together**: `emulator_check.py` on every Espressif device; the
Espressif small lists (`fault_gate.py lists DIR --small`, the S60's and the POW Elite's) before, on uzy's
published image, and after, compared with `fault_compare.py`, each difference run twice more. Nothing should
move: every new thing is off by default.

### 4. One interface: `QemuAccessPoint`, the kinds' names, the router's password (M; no image)

`access_point.py`: `KINDS`, `AccessPoint.router(on, password)` and `.security(kind)` in the protocol,
`QemuAccessPoint` (its `ask` a command in the device's container); `unattended_run.switch_router` takes
`on PASSWORD` on both; the engine adapter of phase B, if landed, loses its `NotOnThisEngine` for the password;
`emu.sh --wifi-security KIND` through `wifi_security_kind`.

- Unit tests (`tests/repo/test_access_point.py`): both adapters have every member of the protocol with its
  signature; each gives exactly its engine's words for off, on, on with a password, each kind, join, leave; a
  kind an engine lacks raises naming the issue; `KINDS` equals what `wifi_security_kind` accepts plus `open`.
  Shown to fail: a kind added on one side only; the password dropped; `mixed` let through on QEMU.
- Shortest proof: the next step's.

### 5. The shared checks: every kind, a wrong password, the station (M; no image)

`helper_checks.py`: a group `security` (for each kind the engine offers: what `/status` says; details given with
a wrong password are "refused", with the right one "joined"; on a kind the helper cannot join, its own word for
it), used by the Espressif, ESP8266 and Beken `helper_check.py`; the Espressif `retry` group on
`own_network_retry_checks` whole, as the other two.

- Unit tests (`tests/repo/test_helper_checks.py`): the group against a fake device and a fake `AccessPoint`: a
  helper that says `wpa2` of a `wpa3` network fails it; one that says "not found" for a wrong password fails it.
  Shown to fail: the comparison with the kind's word taken out.
- Emulator proof: `helper_check.py --only security retry` on each chip of the three families. This is the proof
  of the issue's reworded done-when.

### 6. The three attended situations on an ESP32, and the update check's real password (M; no image)

`attended_suite.NOT_IN`'s three entries for (conversion, espressif) go; scenarios
`stock-to-esphome-own-network`, `-own-network-retyped` and `-joined-early` beside the S20's and the S61's, from
the same shared answers; `tools/espressif/emulator/update_check.py` gives the router a password and uses it.

- Unit tests: `tests/repo/test_suite_coverage.py` fails on the cells as soon as `NOT_IN` loses them, until the
  scenarios are there: that is the failing test. `tests/repo/test_unattended_run.py`: `on PASSWORD` runs
  `device router on PASSWORD`. Shown to fail: the `ValueError` put back.
- Emulator proof: the three scenarios by name; `emulator_check.py sonoff-s60 --update`.

### 7. A WPA3-only network refused, end to end, in every family (M; no image)

One attended situation, `wifi-security-refused`, in each family's conversion cell: the installer on its own
network, given a network whose router is `wpa3`; the run to Tasmota (ESP32, ESP8266) stops with
`wifi_security.ASKS`' words before anything is written, its firmware choice forgotten, the report's `home_wifi`
saying `wpa3-only` and refused; on an ESP8266 the installer itself says it cannot join; on the BK7238, where it
is not known, the question `NOT_KNOWN` is asked and answered no. A readout is `NOT_EVERYWHERE` (it installs
nothing).

- Unit tests: the coverage test, as in step 6; the scenarios' words taken from `wifi_security` and `failures`
  by name.
- Emulator proof: the three scenarios. On bekensim this is the first run to use 0022's kinds: a finding there is
  this step's to fix or to file.

### 8. Upstream, docs, and closing (S)

With approval: the pull requests of 4.4. Docs: docs/emulator.md's "Open networks only" becomes what is offered
and what is not (SAE), the Espressif README's picture and Wi-Fi paragraph, docs/testing.md's paragraphs on the
helper checks and the update check, `access_point.py`'s docstring. The issue's done-when reworded (Q1) and the
follow-up of 4.5 filed by the session that owns the tracker.

### Order, and what can run side by side

E0 first, alone. Steps 1 to 3 in order on the image branch (one builder each; 2 and 3 are independent of each
other). Step 4 can be built beside step 1 once E0 has fixed the control words. Steps 5, 6 and 7 after the image
and step 4, side by side: they share no file but the attended tables (6 and 7: one after the other).

## 7. Risks

1. **The closed libraries want more of the MAC than the shim gives** (a status bit on a received frame, a key
   register read back). E0b exists for this, with its stop rule. The ESP32 and the ESP32-C3 may differ, and
   Sonoff's older ESP-IDF from the finals'.
2. **A default that moves.** Every property is off by default and the gate checks nothing moved. The danger is a
   well-meant flip of the default to WPA2 inside this issue: it would need every saved start and the published
   test devices made again (Q3).
3. **An emulated join taken for evidence.** A join in the model says the supplicant and the tool agree, not that
   a radio would. No `JOINS` entry is to rest on it; docs say "seen in the emulator".
4. **Two images in a week** (uzy's, then this one) on shared test machines: gates in flight name two images.
   Start after uzy's is published and nothing else has a gate running on the old one.
5. **The patch grows towards SAE in review.** The rule: nothing in it the checks of steps 5 to 7 do not use.
6. **Upstream declines, or asks for changes.** The patches are carried as they are, as 0001 is.
7. **bekensim's kinds, first used by step 7, turn out wrong in some detail** (they were only run by hand). A fix
   there is a bekensim patch and a bekensim image: decide then whether it is worth one.
8. **The station's leave changes own-network timing** for scenarios that never ask for it. It is off unless
   asked; the gate's `ownnet` and `fallback` scenarios show it.

## 8. What this plan does not do

No PMF-required kind on QEMU (ESP-IDF's scan cannot read it and every ESP32 final joins one: already decided);
no WPA2 for the station on the device's own network (every own network is open); no renaming of
`PICSimLabWifi`; no change to bekensim or its image; no SAE.

## 9. The maintainer's questions, each with a recommendation

- **Q1. Narrow the issue?** Recommended: yes. Done-when becomes: "both engines offer an open and a WPA2 home
  network whose password can be changed while the device runs, advertise WPA3 alone, and let the station on the
  device's own network join and leave, all through `access_point.AccessPoint`; a shared check tries every kind
  on every chip; each kind an engine lacks is said beside its adapter with its reason". `mixed` on QEMU and any
  SAE join go to the new issue of 4.5.
- **Q2. A real SAE handshake?** Recommended: not now; fw-liberator-sv4's real device first, and for the ESP32 a
  real one against hostapd if the table's "yes" is ever doubted. If built later, one C core for both engines.
- **Q3. Does the Espressif emulator's home network become WPA2 by default?** Recommended: not in this issue.
  It is the truer default (no home network is open), but it needs every saved start, the published test devices
  and some twenty places that name an empty password made again, and moves every Espressif scenario onto the new
  path at once. File it as its own issue once steps 5 to 7 have run for a while.
- **Q4. One shared C access point for both engines?** Recommended: no for WPA2 (bekensim's works and is proven);
  yes for SAE if it is ever built.
- **Q5. Offer the patches to lcgamboa?** Recommended: yes, after step 5's proof, as three pull requests. Needs
  your approval each time.
- **Q6. Wait for phase B's container step and phase D to share the image?** Recommended: no. They are three
  issues away; this image is one gate on the small lists. If either is ready when step 3 is, stack them.
- **Q7. E0's stop rule** (three days without a lease ends the WPA2 join): recommended as written.
- **Q8. Step 7 on all three families, or the ESP32 alone?** Recommended: all three; the refusal is one rule and
  has never been run end to end anywhere.
- **Q9. Priority.** The issue is P3 and last in the epic's order. Recommended: keep it there; E0 alone is cheap
  enough to run whenever a test machine is idle, and tells whether the rest is three weeks or one.

## 10. Size of the whole

E0: up to 3.5 days. Steps 1 to 3 with their image and gate: about 1.5 weeks. Steps 4 to 8: about 1.5 weeks,
much of it emulator time. Three weeks and a half if E0 passes; about one week if it stops the WPA2 join.
