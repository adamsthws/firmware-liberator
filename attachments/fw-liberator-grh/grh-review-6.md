# fw-liberator-grh: review 6 (branch esp8266-fault-suite, tip 2b46a5763)

Scope: `git log main..esp8266-fault-suite` (23 commits), weighted to
`git diff backup/esp8266-fault-suite-before-review5-2026-12-10 esp8266-fault-suite`.
Commands run from the branch's worktree. Read-only. No unit suite, emulator or test machine was run; the only Python run was `scenarios()` and `failures.classify`.

Counts: 1 bug, 4 should-fix, 5 nits.

---

## Bug

### B1. Joining the installer's network during source detection skips giving the installer the Wi-Fi, for every family

- **Where:**
  - `tools/autoflash/routes/source.py:432` and `:462-479` (`installer_answers`);
  - `tools/autoflash/routes/espressif/installer.py:384-385` (`reach_bridge`'s early return) and `:415-429` (`join_bridge`, where `give_installer_wifi` runs);
  - `tools/autoflash/routes/esp8266/helper.py:557-575` (`joined_wifi`).
- **Claim:** `installer_answers` now joins the installer's own network before the run has a route. When the route then reaches the installer (`helper_steps.reach` -> `installer.reach_bridge`), `bridge_answers(SETUP_HOST)` is already true, so `reach_bridge` returns at once. `join_bridge` never runs, so neither does `give_installer_wifi`. On this path the installer is never given the home Wi-Fi, which round 4 did through `join_bridge`. The effects:
  - The person is never asked for their Wi-Fi. `--wifi` and `AUTOFLASH_WIFI_SSID`/`AUTOFLASH_WIFI_PASSWORD` are ignored here. `docs/unattended.md:20` promises them "for an installer that could not join your Wi-Fi, given them on its own network".
  - The whole conversion runs through the installer's own network.
  - On the ESP8266, W1 gives Tasmota whatever `joined_wifi` finds (`held_wifi()` is None, so it uses the Wi-Fi sector, then Sonoff's settings from the backup). If the installer raised its own network because those details no longer work, Tasmota gets the same failing details, and W2/F4 wait for it on the home network.

  The commit message of 00843ceb9 says "The installer's route then finds it there (installer.reach_bridge)". It does find it, but without the Wi-Fi step. The suite does not catch this: its only own-network route is `stopped-user2>sonoff`, which needs no Wi-Fi.
- **Shows it:** `sed -n 462,479p tools/autoflash/routes/source.py; sed -n 375,397p tools/autoflash/routes/espressif/installer.py; sed -n 415,430p tools/autoflash/routes/espressif/installer.py; sed -n 557,575p tools/autoflash/routes/esp8266/helper.py; sed -n 20p docs/unattended.md`
- **Fix:** Once `helper_answers()` is true, go on as `join_bridge` does:
  - `join.note_own_network(ctx, join.NOT_JOINED)`;
  - then `give_installer_wifi(ctx, network, stops=...)`, which returns the installer's home address, or None to carry on through its own network.

  Or leave the join to the route, as before, and run the "is it the installer" check inside `join_bridge` for a run whose source is "installer". Add a unit test: a run begun on the installer up on its own network gives it the Wi-Fi details (`give_installer_wifi` called, or `Helper.give_wifi` posted).

---

## Should-fix

### S1. After the early join, steps that need the internet run while this computer is on the installer's network

- **Where:**
  - `tools/autoflash/routes/source.py:432-434`;
  - `tools/autoflash/routes/esp8266/__init__.py:156-161` (A5 runs before N1 on the installer route);
  - `tools/autoflash/routes/esp8266/tasmota.py:109-124`;
  - `tools/espressif/tasmota_release.py:562-570`;
  - the `"Your internet drops while joined"` line at `tools/autoflash/routes/espressif/installer.py:545`.
- **Claim:** The ESP8266 installer route to Tasmota begins with A5 (`TASMOTA_FILES_STEP`). A5 downloads official Tasmota's files where `captures/` holds no copy as pinned (`obtain`). Before this round, A5 ran on the home network and N1 joined later. Now the join happens in source detection, so A5's download fails ("official Tasmota's files could not be fetched"). That happens wherever the files are not kept yet, for example:
  - the stopped run was going to ESPHome or Sonoff;
  - a newer tool pins another Tasmota release.

  Every run begun anew joins first again, so it fails the same way each time. The same order problem affects two other paths:
  - `kind_from_account`, the fallback at `source.py:434`, now asks eWeLink after the join. Its NothingWritten leaves the person on the installer's network without "Back to your usual Wi-Fi".
  - On the way back to Sonoff with no backup, A5's `firmware_to_hand` fetches from eWeLink and `public_copies` (`esp8266/sonoff.py:516-531`). That runs after B4 has joined the installer's network. This part was already on the branch before this round.
- **Shows it:** `sed -n 156,161p tools/autoflash/routes/esp8266/__init__.py; sed -n 109,124p tools/autoflash/routes/esp8266/tasmota.py; sed -n 335,352p tools/espressif/tasmota_release.py; sed -n 428,436p tools/autoflash/routes/source.py`
- **Fix:**
  - Find the kind before `installer_answers`.
  - Then either do B1's fix (the installer joins home and the person goes back to their Wi-Fi), or send the person back to their Wi-Fi after the probe and let the route join again at N1/B4.
  - Fetch whatever A5 needs from the internet before any step that joins.
  - Test: an installer-source run, ESP8266 to Tasmota, with the Tasmota files not kept, never fetches while joined.

### S2. The `said_cut_off` wording change moves these failures from report class `not-taken` to `other`, on every family

- **Where:** `tools/autoflash/routes/helper_steps.py:220`, `tools/autoflash/failures.py:111`, `website/api/report-schema.json:99`.
- **Claim:** The old text "the installer did not take the write: ..." matched not-taken's `did not take`. The new text "the installer failed at what it was asked: ..." matches no class. Once a helper step's Transient uses up its tries, its report (`report_data.py:328-332`) is now classed `other`. That covers Espressif, Beken and ESP8266 helper writes alike. Nothing says so: neither the commit message of f1b149c11 nor the CHANGELOG mentions it, and `tests/autoflash/test_failures.py` has no example of either wording.
- **Shows it:** `/home/adam/Git/SonoffS60OTA/.venv/bin/python -c "import sys; sys.path.insert(0,'.'); from tools.autoflash import failures; print(failures.classify('the installer did not take the write: x reads back as 00'), failures.classify('the installer failed at what it was asked: x reads back as 00'))"`. This prints `not-taken other`.
- **Fix:** Add the new wording to a class in `failures.py` and in `report-schema.json`. Use `not-taken` for a write, or give A5's read its own wording or class. Add both texts to `test_failures.py`.

### S3. The installer joined is never checked to be the device chosen, so `--device-mac` "and no other" can still convert a twin

- **Where:**
  - `tools/autoflash/routes/source.py:419-432`;
  - `installer.py:384` (`bridge_answers` on any installer at 192.168.4.1);
  - `tools/autoflash/routes/esp8266/helper.py:440-448`, and the same at `espressif/installer.py:1089-1093`.
- **Claim:** Attended and named, with a twin (MAC suffixes alike, so the same network name), the person is offered only the named device. Both installers raise the same name, though, so the network joined may be the twin's. `installer_answers` checks only that some installer answers. It returns at once if this computer is already on any installer's network. Nothing compares the MAC of the installer reached with the run's `device_mac` or `device_mac_given`. B4/C3 later read the chip's MAC. Where it differs they say "its chip says X, which is used", file the run under X and go on. So a run given `--device-mac A` can convert B. Unnamed and attended, a person who picks A on B's network gets the same. This is rare (1 in 65536 per pair), but it breaks the first safety rule.
- **Shows it:** `sed -n 419,432p tools/autoflash/routes/source.py; sed -n 440,448p tools/autoflash/routes/esp8266/helper.py; grep -rn "named_mac\|device_mac_given" tools/autoflash`. The grep shows no use after source detection and A1.
- **Fix:** After `helper_answers()`, read the installer's MAC (`chip_mac`/`mac_said` on the ESP8266, the run record or `/efuse` elsewhere) and stop, nothing done, where it is not the chosen device's. Also, in B4/C3, refuse rather than refile where `device_mac_given` names another MAC.

### S4. The own-network join is not recorded for the report

- **Where:** `tools/autoflash/routes/source.py:462-479` and `tools/autoflash/routes/espressif/installer.py:421`. Used by `tools/autoflash/report.py:165-178` and `report_data.py:238,395`.
- **Claim:** `join_bridge` records `join.note_own_network(ctx, join.NOT_JOINED)`, which feeds the report's `setup_network`. `installer_answers` joins without it, and the route's later `reach_bridge` returns early, so it never records it either. Such a run's report says it never used a device's own network, though its whole route ran there.
- **Shows it:** `grep -n "note_own_network" -r tools/autoflash; sed -n 165,178p tools/autoflash/report.py`
- **Fix:** Call `join.note_own_network(ctx, join.NOT_JOINED)` where `installer_answers` joins. B1's fix covers this if it goes through `join_bridge`. Add a unit test on `own_networks`.

---

## Nits

### N1. `NAMED_STARTS` names no scenario, and the docs say each of stopped-user2's scenarios is named

- **Where:** `tools/espressif/emulator/esp8266/fault_suite.py:698-700` and `:1052-1059`; `docs/testing.md:2492-2500`.
- **Claim:** `scenarios()` holds exactly one stopped-user2 scenario, the unnamed one; its write cuts are taken on another route. So the `sc["named"] = True` loop marks nothing, and `run_scenario` never sets `instance.named` True. Only prep's run and the unnamed scenario's second run name the device. Yet testing.md says "each run of its scenarios is given `--device-mac` ... (`NAMED_STARTS`, the runner's `named`)", and the comment at 1052 says the same. The test admits it ("stopped-user2 has none but its own").
- **Shows it:** `/home/adam/Git/SonoffS60OTA/.venv/bin/python -c "import sys; sys.path.insert(0,'.'); from tools.espressif.emulator.esp8266 import fault_suite as f; s=f.scenarios(); print(len(s), sum(1 for x in s if f.start_of(x['route'])=='stopped-user2'), sum(1 for x in s if x.get('named')))"`. This prints `773 1 0`.
- **Fix:** Say what is true: one scenario there, unnamed, then named; prep's run named. Either drop the loop or keep it with a comment that it marks none today.

### N2. NOT_THE_INSTALLER's words do not fit every case it is raised in

- **Where:** `tools/autoflash/routes/source.py:456-460` and `:474-479`.
- **Claim:**
  - It is raised on attended runs too (the test's `{"answer": 0}` subtest), yet it says "run this again with someone at the computer".
  - Where nothing answers in one 3-s `helper_answers` try (the installer's network drops for up to 20 s every three minutes), it states as fact that "what raised it is another firmware (the mover, say)".
  - `wait_until_joined` without a marker returns as soon as anything answers on 192.168.4.1. A home network that uses that address would get this stop without a join.
- **Shows it:** `sed -n 456,479p tools/autoflash/routes/source.py; sed -n 1003,1018p tests/autoflash/routes/test_source.py`
- **Fix:** Word it for both modes. Try `helper_answers` a few times within a deadline. Say "nothing answered as this tool's installer" where neither answers.

### N3. The "Join the installer's Wi-Fi network" section stays on screen for the rest of the run

- **Where:** `tools/autoflash/routes/source.py:473`, compared with `installer.py:394-397`.
- **Claim:** `reach_bridge` wraps its ask-to-join in `output.until_done()`, so the instructions go once the installer is reached. `installer_answers` does not, so they stay above every later stage.
- **Shows it:** `sed -n 394,397p tools/autoflash/routes/espressif/installer.py; sed -n 470,476p tools/autoflash/routes/source.py`
- **Fix:** `with output.until_done():` around the ask and the wait.

### N4. A `--run NAME` refused for another device has already moved the current-run pointer

- **Where:** `tools/autoflash/cli.py:222-224` (`runs.remember_current(requested)`) and `:667`.
- **Claim:** `resolve_run_name` remembers the requested run as current before `refused_for_another_device` refuses it with "Nothing was done". The pointer then names the other device's run, so the next unattended run without `--run` carries that one on first (`unfinished.sort` puts the pointer first).
- **Shows it:** `sed -n 222,224p tools/autoflash/cli.py; sed -n 245,248p tools/autoflash/cli.py; sed -n 664,668p tools/autoflash/cli.py`
- **Fix:** Refuse before `remember_current`, inside `resolve_run_name` for `requested`, or restore the old pointer on refusal.

### N5. The `own_network` name waiver depends on the start, not on whether the installer ever joined the home network

- **Where:** `tools/repo/fault_verdicts.py:1425`, `tools/beken/emulator/fault_suite.py:1781`.
- **Claim:** `own_network_start` is set from `NAMED_STARTS`, a list of which runs are named, and it waives "never asked DHCP as the interim name" for the whole scenario. On a stopped-user2 route where the installer is given the Wi-Fi (once B1 is fixed, or any target but Sonoff), an installer that joins the home network asking DHCP for no name would pass. It lets no wrong name pass, since the "a name it should never have" check stays, but it does let a missing one pass.
- **Shows it:** `sed -n 1420,1427p tools/repo/fault_verdicts.py; sed -n 1780,1782p tools/beken/emulator/fault_suite.py`
- **Fix:** Waive only where no run of the scenario reached the installer on the home network: no `device_ip` recorded for it, or no installer lease in `dhcp_log`. Or keep a separate `OWN_NETWORK_STARTS`.

---

## Checked and found sound

- **`--device-mac` is held on every path:**
  - the menu offers only the device's runs;
  - `--run` of another device is refused;
  - unattended carry-on filters by MAC;
  - `next_device` clears it, and `same_device` keeps it, which is right;
  - the twin offer shows only the named device;
  - A1 uses `source.named_mac`.
- **Plain runs:** with no options and no device left part way, nothing changes (`device_mac` None skips every new filter; `device_of_run` reads the same values).
- **The stray record filed before the join:**
  - `last_run` passes over it (no source or firmware), so `left_part_way` still sees the earlier conversion;
  - `superseded` ignores it (it wrote nothing);
  - the attended menu leaves it out (`wrote_to_device`);
  - an unattended run with `--device-mac` would carry it on first (the pointer), which only begins the run anew.
- **`described()`:** registers the eWeLink name before any use. The Abort text scrubs to `<device-name>`, and short names are covered by the quote rule.
- **NOT_THE_INSTALLER:** classed `unsafe-state` in both `failures.py` and `report-schema.json`. The `--device-mac` refusal is classed `bad-option` in both.
- **`unnamed_scenario`:** bounded by `finish` (RUN_LIMIT per run). It compares the folder in lower case, as `records.folder_name` writes it. A run that goes on, or files under the device, is FAIL-NOT-STOPPED, never done. Its coverage cells are NOT_EVERYWHERE for readouts and NOT_YET for Espressif and Beken, each with a reason.
- **Beken engine:** passes `named=False` by default, the same runner `tool` as the ESP8266's (no override left: `vars(suite.Instance)` has no `tool`).
