# Plan: a device behind a Wi-Fi repeater is known as itself (fw-liberator-26x)

Identifiers here are made up: device A `12:34:56:ab:cd:ef`, device B `12:34:56:ab:cd:01`, the repeater R
`12:34:56:00:00:01`. "Read" means read in the code on main and not seen run; nothing in this plan was run.

## The root

A run keeps one input, `device_mac`, and uses it for two things that are the same only where no repeater is:

- **which device it is** (its own MAC, the chip's): what its runs, backup, record, lock, eWeLink record, names
  (`tasmota-abcdef`, `autoflash-recovery-CDEF`), run record hash and report hash go by;
- **what this computer's neighbour table shows at its address**: what the finder, the waits and the search go by.

Today the second is written into the first wherever a run adopts a device (`source.adopt_device`,
`account.step_pair`: `hostsys.mac_of(ip) or account.mac`), and a backup step later corrects only where the run is
filed (`Context.file_under_device`), not `device_mac`. Everything since (`runs.macs_of`, `own_mac`, `device_backup`'s
loop, `helper.file_under_chip`, `join.this_devices_net`'s tail and name rules, `without_backup.LOOKED_IN`, the fix
taken out of fw-liberator-kam) mends one reader at a time.

Two kinds of repeater are met (both are in the tests on main): one that shows **its own MAC** for every device
behind it, and one that shows each device by **a MAC of its own making**, the last three bytes kept. A device
reached through a router or a VPN, where no MAC is seen, is the same root: the network's word is absent, not wrong.

**The one thing:** `device_mac` is the device's own MAC from the moment a run adopts the device, taken from the
device or its account, never from the network where either says. What the network shows is kept beside it
(`shown_mac`) and read by one module only. Nothing else knows of repeaters.

## 1. Where a device's own MAC can be had

"In hand" = in an answer the run gets today and drops. "Asks" = one read-only request more.

| Family | Begins on | Own MAC from | Cost, when | Goes by today |
|---|---|---|---|---|
| all | Sonoff's firmware | eWeLink's record (`params.staMac`) | in hand at A1 | the neighbour table first, the record only where none is seen (`account.step_pair`) |
| all | Sonoff's firmware, which address | eWeLink's LAN discovery names the device id at an address (LAN Control on); else the neighbour table | discovery: `readout_device.device_at` does it for readouts; conversions never | the record's MAC seen in the neighbour table, else the run stops or asks |
| Espressif, ESP8266 | Tasmota, whole or without its template, or the routes' own | `Status 0`'s `StatusNET.Mac` | in hand (`detect._tasmota` reads it for the name test) | neighbour table |
| Espressif | Tasmota safeboot / startup firmware | none by command; its Information page may say (not checked) | asks, if it says | neighbour table, and only a MAC this computer knows |
| ESP8266 | Tasmota minimal | as safeboot (not checked) | asks, if it says | as safeboot |
| all | ESPHome, the project's | its API's device info, field 3 (`esphome.api_device_info` reads fields 2, 4, 5, 8, 9 and not 3) | in hand where the run asks its release or whether it is an own build (`update.RELEASE`, `is_own_build`); else asks once | neighbour table |
| all | ESPHome with an API key not given | nothing (whether the API's first answer names it: not checked) | - | neighbour table |
| all | ESPHome's update service alone (safe mode; a mover before 1.2.0) | nothing | - | neighbour table, and only a MAC this computer knows |
| Espressif | the mover from 1.2.0 | `/mover` (whether it says: not checked) | asks, if it says | neighbour table |
| Espressif | the installer | `/efuse` | asks once; `record_on` and `check_installer_reached` ask it already | neighbour table until C3, then the run is filed under the eFuses' but `device_mac` stays |
| ESP8266 | the installer | `/info`'s chip id (last three bytes) with the station MAC in the SDK parameters, or a MAC known | chip id in hand; parameters 3 sectors per layout | `installer_mac`: the neighbour table's **first** if its last three bytes agree, so a repeater of the second kind is taken for the chip |
| Beken | the installer | its factory record, read through the helper (`backup.mac_from`) | asks once; `record_of` does already | neighbour table; B4 keeps a region only where that record names the run's MAC |
| Beken | OpenBeken, the interim firmware, a readout's reader | `/api/info` (`openbeken.info`), or the factory record (`readout_device.own_mac`) | in hand (`detect.openbeken_device`) | neighbour table; readouts already prefer the device's own |
| all | a run's record on the device | the hash of the MAC the run had | in hand | held to `runs.own_mac` |

## 2. The design

### One module: `tools/autoflash/whose.py` (new, about 150 lines)

- `said(ctx, host, running, in_hand=None) -> str | None`: the own MAC the device at `host` says, by what it runs:
  the table above as one dict of askers. None where it cannot say. Never the neighbour table.
- `resolve(ctx, found: detect.Found) -> Found`: `found.mac` becomes the own MAC and `found.shown` what the
  neighbour table gave: `in_hand`, else `said`, else **the one device on record shown by that MAC**
  (`records` below), else the network's, as today. Called at the edge, so nothing after it sees a shown MAC:
  in `source.find_current_firmware` on the device at `--device-ip`, on each device `search()` returns (only those
  that answered as this tool's firmware, a handful), and in `unlock.unlocked` once a password is given.
- `learned(ctx, mac, by)`: **the only place `device_mac` is set**. `by` is "device", "account", "records" or
  "network", kept as the input `mac_from`. A better source replaces a "network" one silently and an "account" one
  with today's line ("... its chip says ..., which is used"); a device that says another MAC than one it said
  before, or than the one named (`source.refuse_another_than_named`), stops the run, nothing written. It moves
  the run's folder (`Context.file_under_device`, unchanged), moves the lock (`records.hold`), and notes what the
  network shows in the run (`shown_mac`) and in the device's own record.
- `shown(ctx_or_mac) -> list[str]`: the MACs the neighbour table may give for a device: its own, then those on record.
- `is_at(ctx, host) -> bool | None`: whether the run's device is the one at `host`. The neighbour table shows its own
  MAC: yes, no request, as today. It shows another, or none: the device is asked (`said`), answer kept for
  `DeviceFinder.SWEEP_EVERY`; where it cannot say, today's rule (a MAC in `shown`; none seen says nothing).
- `find(ctx, near) -> str | None`: the first address whose neighbour MAC is in `shown` and that `is_at`. Needs
  `hostsys.addresses_of(macs, near)`, every address and not the first (`find_by_mac` stays for its other callers).
- `looked_for() -> set[str]`: own and shown MACs of every device on record: what `detect.converted_devices` takes
  as `known_macs`, so a safeboot behind R still counts as a device this computer knows. `detect` itself is unchanged
  but for keeping `StatusNET.Mac` and OpenBeken's MAC on `Found`.

### `records.py`

- `device.json` gains `shown_mac`: a short list, latest first. `known_by(shown) -> list[str]`: the devices on record
  shown by that MAC.
- `Backup.is_of(mac) -> bool`: whether a backup is that chip's by what is in it (ESP32: `efuse.bin`'s MAC; ESP8266:
  the manifest's chip id and MAC; Beken: the factory record in the region). The three families' `kept_backup` use it.

### What each file loses or changes

| File | Change |
|---|---|
| `runs.py` | `macs_of`, `own_mac` go (callers read `device_mac`). `device_backup`, `part_of_backup`, `backup_folder`: the device's own folder; then, read in place, a backup under a MAC it is shown by that `is_of` it. `file_device` sets nothing itself: `whose.learned`. |
| `routes/source.py` | `adopt_device` takes `found.mac` as resolved; `known_macs()` callers that test a neighbour's MAC use `whose.looked_for`/`resolve`; `on_the_network`, `refuse_gone`, `check_on_sonoff`, `identify_once_restarted` look by `whose.shown`; `silent_part_way` counts a folder under a MAC some found device is shown by as that device answering; `--device-mac` naming a shown MAC stops and names the own one. `device_runs`, `last_run`, `stopped_at_arrival`, `kind_from_account` are unchanged: they are right once `device_mac` is. |
| `account.py` | `step_pair`: `account.mac` first, the neighbour's as `shown`. `sight_devices`/`match_devices`/`device_at`/`by_mac(mac_of(ip))`: one `at_address` shared with `readout_device.device_at`: the record's MAC seen; else the device id eWeLink's discovery names there; else exactly one record whose last three bytes are the neighbour MAC's. |
| `join.py` | `DeviceFinder.poll`/`another_there` are `whose.find`/`is_at`. `this_devices_net`: the MAC Tasmota says is the run's, or stop; its last-three-bytes and name rules go. |
| `routes/arrival.py`, `routes/__init__.py` (`hold_to_its_device`), `readout.py` (`found_by_mac`, the check at its line 537), `routes/esp8266/own_update.py`, `tools/espressif/flash_readout.py` | `mac_of(host) == device_mac` and `find_by_mac(device_mac)` become `whose.is_at` and `whose.find`. |
| `routes/esp8266/helper.py` | `installer_mac`: the SDK parameters' first, then the run's, the neighbour's last. `file_under_chip` is three lines: `whose.learned(ctx, installer_mac(...), "device")`. |
| `routes/espressif/installer.py` (C3), `routes/esp8266/sonoff.py` (`reached`, `step_files`), `routes/beken/*` | their "network reported ..." lines and `file_under_device` calls become `whose.learned`. Beken's B4 and `images.own_backup` read `device_mac`. |
| `routes/esp8266/identity.py` (`chips`), `helper_steps.this_record`, `run_record.of_run` | one MAC. |
| `routes/without_backup.py` | `LOOKED_IN`'s repeater advice and `NoWayBack.folder`'s hunt go; the folder named is the device's own. |
| `names.py` | names given come from `device_mac`, now the chip's, as the installer's own do (`BRIDGE_NAME_FORMAT`). Names looked for or recognised (`setup_networks`, `esphome_networks`, `runner`'s `template_in_place`) also take those an earlier run made from a shown MAC. |
| `esphome.py` | `api_device_info` returns `mac`; one answer per run kept for `update.RELEASE`, `is_own_build` and `whose.said`. |
| `report_data.py` | below. |

The fix taken out of fw-liberator-kam is not brought back: its `mac_said` becomes `whose.said`, its `macs_of` loops
and `hand_over`'s patch are not needed, and its tests' cases move to the tests below.

### An ordinary run

No new question. The MAC comes from answers in hand on Sonoff's firmware, Tasmota and OpenBeken; `is_at` and `find`
ask nothing where the neighbour table shows the device's own MAC. One request more is made, once at adoption, on:
ESPHome in a run that does not ask its release or build (device info, one API exchange, the same the update path
makes); an ESP32 or Beken installer found on the home network (`/efuse` or the factory record, which `record_on`
reads there already: the answer is kept, so none more); a mover that says. See open question 1.

### Runs and backups filed before under the other MAC

Nothing is moved, and nothing is written into a backup's folder.

- **Backups**: found where they lie, under a MAC the device is shown by, only where `is_of` says it is this chip's.
  Another device's there is passed over: no stop, no advice to move it (issue 3). A new backup goes under the own MAC.
- **Runs** under a MAC that is not the device's own are not read as its runs. 3.3.0 filed a run under the eFuses'
  MAC at C3, so these are runs that never reached a backup step: Beken runs, moves between firmwares, `--no-backup`.
  The device's kind then comes from what it runs or the account (now asked by the right MAC).
- **A run carried on** that an earlier release began (`mac_from` absent) asks the device once at
  `hold_to_its_device`; its folder is moved under the own MAC (a run's folder, not a backup) and it goes on.
  Where this computer knows two devices shown by that MAC, see open question 3.
- `device.json` under such a MAC (eWeLink name and id) is not read; A1 or the account writes the own one.

## 3. The cases

Every case is the same attended and unattended unless said: the design adds stops, not questions.

| # | Case | Families | Today (on main) | Then |
|---|---|---|---|---|
| 1 | A run stopped as its firmware was set up; the next run, behind R | all | filed under A by the backup step, looked for under R: "nothing to convert" | adopted as A: found, carried on |
| 2 | Way back begun on Tasmota or ESPHome behind R, backup under A | Espressif, ESP8266 | stops, "no backup", names R's folder | found under A |
| 3 | A's backup lies under R; B behind R | ESP8266 (builds of main), Beken | B stops and is told to move A's away; then A finds none | B's saved under B; A's read in place by A only |
| 4 | Runs filed under R taken for another device's | Beken, ESP32 `--no-backup` | B gets A's kind, part-way state, arrival | B reads only B's |
| 5 | From Sonoff's firmware behind R (found, read) | all | never sighted ("online in eWeLink but not seen here"); a typed address refused as another device; `--device-ip` "could not tell which device" | found by discovery or, second kind, by its last three bytes. First kind with LAN Control off: open question 2 |
| 6 | Names made from R (found, read) | all | A and B both named `tasmota-000001`/`esphome-000001`; the installer's own network looked for as `autoflash-recovery-0001` and never seen | each by its own MAC |
| 7 | The device restarts onto another address; R also shows at the repeater's own address or B's (the changelog says so) | all | `find_by_mac(R)` takes the first that answers a ping | `find` takes the one that says it is A |
| 8 | eWeLink asked by R (found, read) | all | `kind_from_account` fails; `account.device_id` is empty, so `arrival.sonoff_answers` says it is not back | asked by A |
| 9 | Repeater of the second kind, ESP8266 installer (found, read) | ESP8266 | neighbour's MAC taken as the chip's, wrong first three bytes | the SDK parameters' |
| 10 | The device moves behind a repeater, or from it to the router, mid-run or between runs | all | "another device has ... now", stop; docs say join directly or `--new --device-ip` | asked, known as itself, goes on |
| 11 | Run record on the device written under R (review 5, S1) | ESP8266 | refused on another computer | always A's |
| 12 | Report's device hash is R's (found, read) | all | A and B one device, A two | A's |
| 13 | Lock by R (found, read) | all | A and B cannot be converted at once; A under two MACs can be twice | by own MAC |
| 14 | No MAC seen (VPN, other subnet) | all | run has no MAC; steps end in errors (review 4) | the device's own |
| 15 | Mute device (ESPHome's update service alone, safeboot) behind R, A and B both left part way | Espressif, ESP8266 | taken as R's | one candidate left part way: it. Two: stop, naming both, `--device-mac` decides (open question 4); held to it at the first answer that says |

Two devices, every order, each of cases 1 to 4: A then B, B then A, A's way back after B's conversion and the
reverse, with A's earlier records under A, under R (earlier release), and split (runs under R, backup under A).

## 4. The emulator

A hop on the device's own tap, set from outside the images: `tools/repo/repeater_hop.py` builds the commands and
the suites run them as root in the running container (`docker exec`). No file under either image's inputs changes.

- **How**: `tc` on `tap0`, which every emulator's device sits on and whose `clsact` the Espressif entrypoint already
  adds: on ingress the Ethernet source and ARP sender address become R (`flower` + `pedit`); on egress frames for R
  to the device's address get the device's MAC. DHCP is untouched (the router answers the client address in the
  request), broadcast and mDNS pass, as through a repeater of this kind. The second kind is the same with R made
  from the device's MAC. `off` deletes the filters. In the Espressif emulator the computer is the container's own
  stack on `tap0`; in the Beken and ESP8266 ones `tap0` is a port of `br0` and the computers are other containers;
  with `--windows`, Windows is behind `br0` too. One mechanism for all.
- **The repeater's own address** (case 7): Beken and ESP8266 only, where `tools/repo/device-net.sh` is not an image
  input: a second host on an inner bridge with `tap0`, the hop on the link between the bridges, matching by
  address. Espressif: unit tests only (one QEMU per container).
- **A second device** (cases 3, 4, 15): the harness plants another public device's records and backup in the
  computer's `captures/`, made by an earlier scenario of the batch, under its own MAC or under R. Two live
  devices behind one hop are not emulated.
- **Not seen run, probe first**: `act_pedit` on each test machine's kernel and in Docker on Windows; the order
  against the Espressif filters at pref 1 and 2; whether the emulated Sonoff firmware's discovery answers through it.

Scenarios, a fault kind `repeater` (`own`, `made`; from the start or after a step) beside `readdress`. Each is run on
main first and its failure recorded in `docs/testing.md` before the fix commits:

| Scenario | Case | Suites | Fails today as |
|---|---|---|---|
| arrival stopped, begun anew, hop on since A1 | 1 | Espressif, Beken, ESP8266 fault suites | "nothing to convert" |
| converted, hop on, `--firmware sonoff` from Tasmota and from ESPHome | 2 | Espressif, ESP8266 | "no backup" |
| another's backup planted under R, run through the backup step; then each way back | 3 | ESP8266, Beken | stop, advice to move |
| another's runs planted under R; run begun on converted firmware, and on the installer | 4, 15 | Beken, Espressif (`--no-backup`) | other's kind or arrival taken |
| hop from the start, from Sonoff's firmware; with and without LAN Control; `made` | 5 | Espressif (`--no-lan-control` exists), Beken, ESP8266 | not seen |
| hop on, `readdress`, repeater's own address lower | 7 | Beken, ESP8266 | wrong address taken |
| hop on or off between two steps | 10 | all three | "another device has" |
| attended: address typed behind the hop | 5 | each family's attended suite (`*-address-typed` exists) | refused |
| one unattended conversion behind the hop on Windows | parity | Windows emulator | - |

Then each family's whole fault suite once, hop off: the finder and adoption are on every path.

## 5. Tests, docs, order, risks, size

**Unit tests** (each fails without its fix): `tests/autoflash/test_whose.py` (every asker; `resolve` with none, one,
two candidates; `learned`'s every pair of sources; `is_at` and `find` with two addresses showing R; no request where
the neighbour's MAC is the own). `test_source`: adoption on each firmware behind R; `--device-mac` own and shown;
legacy folder under R. `test_account`: the three ways to an address. `test_join`: the two repeater tests there become
one rule. `test_records`: `shown_mac`, `is_of` per family, a backup under R read and not written (hash before and
after). Each family's `test_helper`: the existing two-device tests rewritten over `device_mac` alone, every order.
`test_stopped_run_finished`, `test_since_stopped`: kam's case. **A count of requests** per firmware at adoption and
per finder poll, pinned, so an ordinary run is seen to ask what it does today.

**Docs**: `troubleshooting.md` (the "cannot tell apart" paragraph and the repeater advice go; what is left is open
question 2's stop), `technical-details.md` (the "Not covered" line goes; a section on which device a run is for),
`what-happens.md`, `espressif-research.md`, `device-names.md`, `emulator.md` and `testing.md` (the hop, the
scenarios, what runs showed), `what-the-tool-sends.md`. **Changelog**: 4.0.0 is not released, so its three
repeater lines are rewritten as one, not added to.

**Report**: `mac_known_by` (the word in `mac_from`) and `shown_another` (true or false): nothing of the owner's.
Column in the release's pending migration, the website's test, the nightly alert on "network" with a step that
wrote, a line in `what-the-tool-sends.md`. `device_hash` becomes the own MAC's: say so in the changelog.

**Commits**, each tested alone in a throwaway worktree:
1. Emulators: the hop, its fault kind and scenarios, docs. (Run on main: failures recorded.)
2. `whose.py`, `records` (`shown_mac`, `is_of`), `learned` as the only setter; `macs_of`/`own_mac` gone. Cases 2, 3, 11, 13.
3. Adoption resolved at the edge; `detect` and `esphome` keep the MAC they read. Cases 1, 4, 6, 8, 12, 14, 15.
4. From Sonoff's firmware: `account.at_address`, shared with readouts. Case 5.
5. Finder and waits: `is_at`, `find`; `this_devices_net` simplified. Cases 7, 10.
6. ESP8266 `installer_mac`'s order. Case 9.
7. Report words, migration.
8. The "not covered" lines and the changelog, once the emulator runs are in.

**Risks**: (a) commit 3 is on every run's first minute: a wrong `resolve` misfiles ordinary runs; held by the
request count, the whole suites, and `learned` refusing a second MAC from the device. (b) The hop rests on
`act_pedit`; if a kernel lacks it the Espressif emulator has no other way outside its image. (c) Four facts are
not checked: the Information page of safeboot and minimal, `/mover`, ESPHome's device info field on LibreTiny,
the emulated firmware's discovery. Each only widens what can say; none is needed for cases 1 to 4. (d) Names
recognised from a shown MAC touch `names.py`, which many steps read.

**Size**: tool about +350/-220 lines over 20 files; unit tests about +650/-250; harness about +300; docs about 150.
Eight commits. Proof: about 20 new scenarios and one whole pass of three fault suites.

## 6. Open questions for the maintainer

1. **"Sends what it does today."** The design adds one read-only request at adoption on ESPHome in runs that do not
   already ask its device info, and on a mover that says. Recommended: accept, as it is what makes the MAC the
   device's own from the first moment. Otherwise: mark a device's folder once its MAC came from the device and ask
   only where the neighbour's MAC has no such folder (one request per device per computer, ever); or ask only where
   a lookup comes up empty, as the issue says, which leaves cases 6, 7, 8 and 12 as they are.
2. **Sonoff's firmware, a repeater showing its own MAC, LAN Control off.** Nothing on the network says which
   address is the device. Recommended: stop as today, nothing done, the words saying to turn LAN Control on in the
   eWeLink app or join the router directly. Otherwise take a typed address unchecked and hold the installer to the
   account's MAC when it answers; the steps between would act on an address nothing vouches for.
3. **A run an earlier release began, carried on, where two devices on record are shown by its MAC.** What it
   recorded cannot say which it was for. Recommended: stop, nothing written, and say to begin anew with `--new`;
   with one device, carry on.
4. **A mute device with two candidates** (case 15). Recommended: stop in both modes and take `--device-mac`; the
   precedent for two installers of one network name asks when attended.
5. **The ESP8266 installer's `/info` leaves out the whole MAC on purpose.** Recommended: leave it; the SDK
   parameters say. Adding the first three bytes would settle case 9 where those are unreadable, at a firmware rebuild.
6. **Two live devices behind one hop** are proven by unit tests and planted records only. Recommended: accept for
   this issue, and file the emulator work on its own if wanted.
