# Plan for fw-liberator-bsb: an outage of 2 minutes or more with the installer on the device

## The cause

Three things together, one in the emulator, one in the installer, one in the tool.

1. **The stand-in computer cannot join the installer's network after an outage. This is an emulator
   fault, and it is the one that stops the run.**
   - The bekensim suites' outage takes the computer off the home network with `docker network
     disconnect` and puts it back with `docker network connect` (the `outage` fault and
     `computer_back` in `tools/beken/emulator/fault_suite.py`). Docker gives the link back under another name: `eth1`,
     not `eth0` (seen on Docker 26.1.5, 31 December 2026).
   - `tools/beken/emulator/computer/bin/wifi join` names `eth0`. It first writes the state's `joins`,
     so bekensim's station joins the installer's network, and then fails at `ip link add own0 ... dev
     eth0`: `Cannot find device "eth0"`, exit status 255, in under a second. Tried in a plain container
     of the emulator's image with the script as it is: before a disconnect and connect it makes `own0`
     and waits 17 s for an address; after them it fails so, `join` already written.
   - The person stand-in (`Person.look`) tries `wifi join` every `JOIN_AGAIN_EVERY` while the run
     asks, and drops what the command printed. So the station associates again and again, and this
     computer is never on the network.
   - A later run starts a new computer, whose link is `eth0` again. There the first join works.
   - The kept logs agree, in each ESP8266 scenario of this kind kept with its logs (11 December
     2026: `sonoff>tasmota:B4:outage-180`, `sonoff>esphome:L1:outage-120`,
     `unprobed>tasmota:L1:outage-120`, `unprobed>esphome:I1:outage-180`,
     `esphome>sonoff:R1:outage-180`): the installer's network raised once, 62 or 63 associations in
     the 15 minutes, one each 15 to 17 s, which is the stand-in's period for a join that fails at
     once, and no `joined` event; in the run after it, `joined` 2 s after `join`. The results'
     `joined_own_network` counts the joins that returned 0: 5 or 6 in each, as many as the later
     run's associations, so no join of the first run's computer ever did.
   - The Beken suite has the same computer and the same person, and the same failure
     (`installer>esphome:N2:outage-180`, 4 December 2026: "did not join ... within 15 minutes",
     then converted by the next run, six joins counted there). The ESP32 suite does not: its
     outage switches the router off inside the one container, no link is taken away, and its long
     outages at the installer's steps convert in their own run with the person on the installer's
     network (C3 and D5: 36 of 36 in the results kept from December 2026).

2. **The installer does not look for the home Wi-Fi while a station is on its own network. This is
   real, on every family, and it is why the run did not carry on by itself.** `station_watch` in
   `firmware/helper/core/helper_core.c` skips its try of the home network, every
   `HOME_RETRY_EVERY_MS`, while `plat_wifi_own_joined()`. In each failing log the installer made no
   try at all in 18 minutes with the home Wi-Fi back ("nobody on the bridge's own network" never
   logged). So the issue's guess is right: the stand-in's tries kept it there.

   And on the ESP8266 the installer goes on taking a station for joined after it has left, where
   it joined more than once without leaving between. Its layer counts who is joined from the SDK's
   events (`s_own_joined` in `platform_esp8266.c`). Tried on the installer `main` sends, in the
   emulator, where the SDK's own code runs (`helper_check.py --only retry`):
   - as the check is, the station joined once: after it left, the home network was tried at the
     next retry ("nobody on the bridge's own network", 540 s after its network was raised);
   - the station made to join afresh three more times before it left, nothing else changed: no try
     in three retry periods after it left ("the station gone, the home network tried": FAIL).

   That fits a station counted again at each fresh join and taken off once as it leaves; the count
   itself was not read. A laptop that sleeps, or goes out of range and comes back before the access
   point has dropped it as idle, joins afresh so. The Beken layer counts the same way (LibreTiny has
   no count of its own); whether its SDK's events do the same is not tried. The ESP32's layer asks
   the SDK's list, which cannot drift.

3. **The tool waits, and an unattended run gives up.** `wait_for_bridge` looks both for this
   computer on the installer's network and for the installer on the home network, so it already
   carries on by itself once the installer is back there. It waits `UNATTENDED_ACTION_LIMIT` when
   unattended, and with no limit when a person is there. Nothing in the tool is wrong here.

## Would a real computer meet it?

- **Not the emulator fault.** A person who joins the network when asked is on it within seconds;
  the tool sees the installer there, gives it the Wi-Fi, and the run goes on (what each scenario's
  second run did, in 2 s). A person who does nothing is not on it, the installer tries the home
  Wi-Fi a whole `HOME_RETRY_EVERY_MS` after raising its network, finds it back after an outage of
  120 s or of 180 s, and the run goes on by itself.
- **The installer's count, yes** (ESP8266, by the trial above): a computer that joined its network
  twice without leaving between, then left, leaves the installer on its own network until it is
  given the Wi-Fi there or switched off and on; it never looks for the home Wi-Fi again.
- **The installer's rule, yes, in narrower cases**: something associated with its open network
  that asks nothing of it. A phone or second computer that remembers `autoflash-recovery-XXXX`
  from an earlier run and joins it by itself while the computer running the tool is wired or
  cannot see it; a computer that joins but reaches `192.168.4.1` elsewhere (a home network or a
  VPN on that range). The installer then stays on its own network for as long as that station
  stays, the home Wi-Fi back or not. Not seen on a real device: inferred from the code and from
  the emulator, where the stand-in's fault made exactly this.

## The design

### A. The stand-in computer joins by the link it has (emulator; needed)

`tools/beken/emulator/computer/bin/wifi`, used by the Beken and the ESP8266 emulators alike:

- The link to the home network is found, not named: the computer's one veth
  (`ip -o link show type veth`). `join` makes the tunnel's end on it and puts its two iptables rules
  on it; it writes the link's name beside the saved route (`$RUN/link`), and `home` takes the rules
  off the link written there, and puts the saved default route back only where that link is still
  there (Docker gives a link it brings back a default route of its own).
- `join` writes `joins` only once the tunnel's end is made. With no link (the outage still on) it
  says so and exits 1, the station left off the network: a station on it that nothing of this
  computer's can use is the false picture this issue is about.
- A draft of this is proven below.

Not in any image's tag: the computer runs the script from its copy of the checkout (`/work`), and
`tools/beken/emulator/computer/` is not among the files `image.sh tag` hashes. No new image.

What stays an emulator limit, to say in the Beken emulator's README (the device's own network): the
tunnel that carries the device's own network runs over the home network's Docker link, so while an
outage has that link away the stand-in cannot join the device's network, as a real computer could.
The person stand-in's next try, `JOIN_AGAIN_EVERY` later, joins once the link is back. Carrying the
tunnel on a second Docker network would lift it; it is not needed for this issue.

### B. A failed join is said, and counted (fault suites' runner; needed)

`Person.wifi` in `tools/beken/emulator/fault_suite.py` keeps what `wifi` printed. `Person.look`
writes a failed join's last line to the scenario's log once for each different line (`PERSON: wifi
join failed: ...`), and counts them in `notes["join_failed"]`. With that line this fault would have
been read from the first kept log. The ESP32 suite's `attend` already says each join and its exit
status; nothing to change there.

### C. The suites hold "converted in the run it came in" (all three suites; needed)

Today each of these scenarios is PASS with `runs: 2` or `3`, which is how 25 of 26 went unnoticed
as failures. One rule, in `tools/repo/fault_verdicts.py`, used by both runners:

- an `outage` of any length at a step whose handler is in the family's `OWN_NETWORK_STEPS` (the
  steps whose transfers go through the installer, which `fault_verdicts.reached_installer` reads
  already) must be carried on by the run it came in: `carried_on_problem(done, runs)`,
  FAIL-SECOND-RUN, as the ESP32 suite judges `ONE_RUN_WRITES`.
- A scenario that takes a later run for a reason of its own is listed with that reason in one
  table per suite, beside `NOT_YET` (the ESP32's and the Beken's are measured in step 6 below; none
  is expected on the ESP8266). The unit tests hold that each entry names a scenario of the list.

The three families stay alike because the rule is one function and the steps are each family's
own `OWN_NETWORK_STEPS`; nothing names a step.

### D. The installer tries the home Wi-Fi again though a silent station is on its network (firmware; recommended, the maintainer's choice)

In `firmware/helper/core/helper_core.c` alone, so the three families' installers get it from the
one place and cannot differ:

- The core notes when a request was last taken, and whether one is being served: a stamp set as a
  request is taken and again as its handler returns (the one server,
  `helper_http_sockets.c`, calls the core beside `core_connection_opened`).
- `station_watch` skips its try of the home network only while someone is joined **and** a request
  was served in the last `OWN_SILENT_MS`, or one is being served now. `OWN_SILENT_MS` is two retry
  periods: long enough for a person who joined and is typing the Wi-Fi at the tool's prompt, and
  short enough that the installer is back on a home Wi-Fi that has returned within the tool's
  unattended wait (raise + 2 periods + the try, about 7 minutes, against 15).
- Nothing changes while the tool uses the installer on its network: it asks `/status` every few
  seconds, and a write or a read is a request being served.
- It also ends the harm of a count that drifted (the cause's second part), on every chip and
  whatever the SDK's events do: a station counted and gone asks nothing.
- Beside it, the ESP8266's layer asks the SDK who is joined (`esp_wifi_ap_get_sta_list`, as the
  ESP-IDF layer does) where the RTOS SDK's build has it at a size the links can take, and counts
  no events; the Beken layer keeps its count, as LibreTiny offers no other, a comment saying that
  the core's rule is what bounds it.

Cost: the four installers built again, as 5.0.0 (no release carries 5.0.0: 3.3.0's
`firmware.json` names 4.4.7): `update_firmware.py esp32c3 bridge`, `esp32 bridge`, `bk7238 bridge`,
`esp8266 bridge`, minutes each in Docker. Every saved start that holds the installer is then stale
on all three suites (`recipe_of` hashes its links) and is made again: the larger cost, hours of
emulator time over the test machines. Each family's `helper_check.py` retry group changes with it
(below). It can be proven in the emulators only.

Tool-only alternative: none reaches the fault. With a silent station on the installer's network the
tool cannot reach the installer, so it cannot tell it anything. The tool could only tell the
person, some minutes into the wait: "Joined, but nothing happens? Go back to your usual Wi-Fi, and
take any phone off this network: the installer then tries your Wi-Fi within three minutes." That
costs a few lines and no build, and leaves an unattended run stopping after 15 minutes.

A, B and C close the issue's done-when without D. D mends two faults of the installer found on
the way, one of them shown on the ESP8266; it can be this issue's last commits or an issue of its
own (recommendation below).

## Safety

- The installer's network is open, as before. D gives nobody more than they had: anyone in range
  can already ask the installer anything. It takes away one thing, holding the device off the home
  Wi-Fi by associating alone; a station that keeps asking still holds it, as the tool must be able
  to.
- D never drops the network under a transfer: a request being served counts as asked. The core
  test holds this with a write longer than `OWN_SILENT_MS`.
- A, B and C change nothing a device or a person's computer runs.

## Bounds on every wait

- The tool: unchanged. `UNATTENDED_ACTION_LIMIT` unattended; no limit with a person there, by
  design (`join.user_action_limit`).
- The person stand-in: unchanged, `JOIN_AGAIN_EVERY` between tries while the run asks; each `wifi
  join` at most udhcpc's 8 tries of 2 s, and now under a second where the link is away.
- The installer (D): the home Wi-Fi tried at most `OWN_SILENT_MS` + `HOME_RETRY_EVERY_MS` after
  the last request, for `HOME_RETRY_FOR_MS`, then its own network again; for ever, as now.

## What the person sees

Nothing new from A, B, C. With D, a person joined to the installer's network who asks nothing of it
for `OWN_SILENT_MS` sees it go for up to 20 s; the screen's line already says so ("Until joined,
the network goes for up to 20 seconds every three minutes"): reword it to cover a joined computer
the run is not yet using, in `ask_to_join_bridge`, the one place the three families' routes say it.
Any new stop text must not hold a network's name (the stop's words go into the report and decide
whether it is tried again); none is planned.

## Tests

Unit tests, each failing first on `main`:

- `tests/beken/emulator/computer/bin/test_wifi.py` (new, as `tests/espressif/emulator/container/bin/test_wifi_root.py`
  stubs its commands): with `ip -o link show type veth` answering `eth1`, `join` makes `own0` on
  `eth1` and its rules name `eth1` (fails on `main`: `dev eth0`); with no veth, exit 1, `joins` not
  written (fails: written); `home` after the link's name changed takes the rules off the link
  joined over and puts back no route through a link that is gone.
- `tests/beken/emulator/test_fault_suite.py`: a join that fails is said once in the log and
  counted; a join that fails the same way again is counted, not said again.
- `tests/repo/test_fault_verdicts.py` and each suite's test: an outage at an `OWN_NETWORK_STEPS`
  step converted by a later run is FAIL-SECOND-RUN, by the first run PASS, at another step
  unchanged; each exception names a listed scenario.
- D: `tests/repo/helper_core/core_tests.c`: someone joined and asking, no try in 10 minutes (the
  test there now, with a request each minute); someone joined and silent, a try after
  `OWN_SILENT_MS` (fails on today's core); a request being served past `OWN_SILENT_MS`, no try.
  `tools/repo/helper_checks.own_network_retry_checks`, which every family's `helper_check.py`
  runs: the station joined and silent, no try before `OWN_SILENT_MS`, one after, the station still
  joined (today's check, "no try while the station is joined", is the one that changes); and the
  station joined afresh several times, then gone, the home network tried at the next retry (fails
  first on today's ESP8266 installer, as tried).

Fault suites. Fails first: on `main` each id below is PASS with `runs: 2` or `3` (25 of 26, 29
and 30 December 2026); with C alone each is FAIL-SECOND-RUN; with A each must be PASS, `runs: 1`, and
`joined_own_network` at least 1 with no `join_failed`.

```sh
cat > bsb.txt <<'EOF'
sonoff>tasmota:B4:outage-120
sonoff>tasmota:B4:outage-180
sonoff>tasmota:L1:outage-120
sonoff>tasmota:L1:outage-180
sonoff>tasmota:W1:outage-120
sonoff>tasmota:W1:outage-180
sonoff>esphome:B4:outage-120
sonoff>esphome:B4:outage-180
sonoff>esphome:L1:outage-120
sonoff>esphome:L1:outage-180
sonoff>esphome:I1:outage-120
sonoff>esphome:I1:outage-180
unprobed>tasmota:L1:outage-120
unprobed>tasmota:L1:outage-180
unprobed>tasmota:W1:outage-120
unprobed>tasmota:W1:outage-180
unprobed>esphome:L1:outage-120
unprobed>esphome:L1:outage-180
unprobed>esphome:I1:outage-120
unprobed>esphome:I1:outage-180
tasmota>sonoff:R1:outage-120
tasmota>sonoff:R1:outage-180
esphome>sonoff:R1:outage-120
esphome>sonoff:R1:outage-180
EOF
AUTOFLASH_ESP8266_EMU_SUITE_DIR=captures/emulation/esp8266/suite-bsb \
    tools/espressif/emulator/esp8266/fault_suite.py batch bsb.txt --first-instance N
tools/espressif/emulator/esp8266/fault_suite.py report
```

(These are the 24 ids `fault_suite.py list` has at those steps today, where the issue counts 26:
take them from `list` again, as `grep -E ':(B4|L1|W1|I1|R1):outage-1[28]0$'`, when the work is done.)

The other two families, checked the same way, every long outage at an `OWN_NETWORK_STEPS` step:

```sh
tools/beken/emulator/fault_suite.py list | grep -E ':outage-1[28]0$' > beken-outages.txt
tools/beken/emulator/fault_suite.py batch beken-outages.txt --first-instance N
tools/espressif/emulator/fault_suite.py --device=MAC --stub-cloud list | grep -E ':outage-1[28]0$' > esp32-outages.txt
tools/espressif/emulator/fault_suite.py --device=MAC --stub-cloud --first-instance N batch esp32-outages.txt
```

Each FAIL-SECOND-RUN there is read: one caused by the stand-in is gone with A; one with a cause of
its own (kept results show Beken `K1:outage-180` stopping on "OpenBeken has not answered on your
Wi-Fi", the final firmware's own wait, not the installer's) goes into the suite's table of
exceptions with its reason and a bw issue.

With D: each family's `helper_check.py --only retry` (the ESP8266's about seventeen minutes), then
the three lists above again on the new installers, and one new scenario beside each suite's
`ownnet-given` (`<route>:N1:ownnet-silent` in the bekensim suites, the ESP32 suite's own-network
faults alike): the router off until the installer's network is up, a station put on it that asks
nothing (the bekensim station joined on the control port with no `wifi join`; the ESP32 emulator's
computer joined with the tool's traffic to the installer's address dropped), the router on again.
The run must carry on by itself. It fails first on today's installer: the run stops after 15
minutes.

## Order of work

1. A, with its unit test. Proof: three of the ids above on one emulator, then all of them.
2. B, with its unit test.
3. C, with its unit tests; the ESP8266 list above is then the gate: all PASS in one run.
4. Docs (below) in the same commits as what they describe.
5. D, if taken: core and its host tests; the four builds; `helper_check.py` on the three
   emulators; saved starts made again; the three lists again.
6. The Beken and ESP32 lists, each second run read and filed.

## Docs and changelog

- `docs/testing.md`: "Still open (ESP8266)" loses its first entry; "What runs have shown
  (ESP8266)" gains a section saying the cause as above, how it was read (the plain container, the
  kept logs' counts), and the proof runs; the verdict table gains nothing (FAIL-SECOND-RUN is
  there) but its line says the outages it now judges; the Beken suite's "What it has found" says
  the same fault was the Beken computer's.
- `tools/beken/emulator/README.md` (the device's own network): the link found by its kind, why,
  and the limit while an outage has it away. `tools/espressif/emulator/esp8266/README.md` points
  to it.
- With D: `firmware/helper/README.md` (5.0.0's paragraph on the retry: "while nobody is joined"
  becomes the rule as built), the comment at `HOME_RETRY_EVERY_MS`, `tools/repo/helper_checks.py`'s
  comments, and `docs/troubleshooting.md` where it speaks of the installer's network.
- `CHANGELOG.md`: A, B and C change nothing a person sees (`Changelog: none`). D gets one line in
  the 4.0.0 section: the installer goes back to your Wi-Fi by itself though a phone or computer
  sits on its network unused.

## Overlaps with fw-liberator-jve/esp8266-update

Read against its diff with `main` (31 December 2026):

- It changes neither `computer/bin/wifi`, `Person`, `wait_for_bridge`, `join_bridge`, nor
  `firmware/helper/`. No conflict with A, B or D.
- It changes `tools/beken/emulator/fault_suite.py` in `run_scenario` and `judged` (the stops looked
  at, `settings_lost`), `tools/espressif/emulator/esp8266/fault_suite.py` (new starts and
  `TIMED_NOT_AT`), `tools/repo/fault_coverage.py`, and `docs/testing.md` around the ESP8266 suite:
  C touches the same functions and pages. Land after it and rebase; C's judge goes beside its
  `settings_lost` call.
- Its stop in `set_up_through_own_network` no longer names the network: C and D add no stop text.
- `CHANGELOG.md`'s 4.0.0 section is changed by both: D's line is added after it lands.
- Its new `outdated>` routes have long outages too (U1 to U7), which pass in one run today; C's
  rule reaches them only where their step is in `OWN_NETWORK_STEPS`.

## Risks

- **Docker's naming differs between versions.** A does not depend on it: it takes whatever veth is
  there. A computer with two veths would be new; the script takes the first and the test says so.
- **C turns today's quiet second runs into failures on the other two families.** That is its
  purpose; step 6 reads each before C lands there, and the table of exceptions carries the rest.
- **D's silence period is a judgement.** Too short, and a person slow at the Wi-Fi prompt loses
  the installer's network for 20 s where the home Wi-Fi does not take the installer (a wrong
  saved password); too long, and an unattended run still stops. Two periods fits both.
- **D is proven in emulators only**, on three SDKs' access points.
- **The saved starts** are made again after D on every machine that holds them.

## Open questions for the maintainer

1. **Should the installer change (D), or only the emulator and the suites?** Recommended: yes, D,
   as this issue's last commits after A to C are proven, while 5.0.0 is still unreleased and its
   builds cost only time: the count's drift is a fault a person's computer can meet. Without it,
   record both in `docs/testing.md` and the installer's README as known, and add the tool's hint
   instead.
2. **`OWN_SILENT_MS`**: two retry periods (recommended), or one, which brings an unattended run
   back sooner and drops a slow typist's network.
3. **Should FAIL-SECOND-RUN for outages at the installer's steps apply to the Beken and ESP32
   suites at once** (recommended, with each exception listed), or to the ESP8266 first?
4. **Should a join the stand-in could not make be a verdict of its own** (a harness error, no
   judge of the device), not only a line and a note? Recommended: not now; C already fails the
   scenario, and B says why.

## Proven so far, and still unproven

Proven (31 December 2026, `main` at `f203cd946`, image `52308300beac4e0c`, one test machine):

- **The stand-in's fault**, in a plain container of the emulator's image on a network with a subnet
  of its own, the script as it is on `main`: `wifi join` before `docker network disconnect` and
  `connect` makes `own0` and waits 17 s for an address; after them, `Cannot find device "eth0"`,
  exit status 255 at once, `join` written to `joins`, the link there `eth1`. In a scenario's own
  computer the link after the outage was `eth1` too.
- **A converts in the run the outage came in**, with a draft of A alone (the script changed in a
  throwaway tree, nothing else), each in its first try:

  | Scenario | Verdict | Runs | Joins of the stand-in | Associations | Took | On `main`, 29 December |
  |---|---|---|---|---|---|---|
  | `sonoff>tasmota:B4:outage-180` | PASS | 1 | 1 | 1 | 681 s | 2 runs |
  | `sonoff>tasmota:L1:outage-120` | PASS | 1 | 1 | 1 | 620 s | 2 runs |
  | `sonoff>tasmota:W1:outage-120` | PASS | 1 | 1 | 1 | 623 s | 2 runs |
  | `unprobed>esphome:I1:outage-180` | PASS | 1 | 2 | 2 | 428 s | 2 runs |
  | `sonoff>esphome:I1:outage-180` | PASS | 1 | 2 | 2 | 563 s | 1 run (the one of 26) |

  At B4 the run asked for the network while the outage was still on, the stand-in was on it 59 s
  after being asked ("Connected to autoflash-recovery-XXXX"), the run gave the installer the
  Wi-Fi, found it on the home network 20 s later and went on.
- **The installer's rule** by the kept logs: no try of the home Wi-Fi in 18 minutes with a station
  associated, in each of the five failing ESP8266 scenarios read, and none in the Beken one.
- **The count's drift on the ESP8266**: the two runs of the retry check said under the cause, one
  emulator each. With the fresh joins the station associated four times, was dropped once by the
  access point as idle (reason 4) and joined again, then left, and no try followed in three retry
  periods. As the check is, it associated once, was dropped as idle and joined again the same way,
  left, and the try came at the next retry.

Still unproven:

- The other 19 ESP8266 ids, R1's among them, which begin from the saved starts on Tasmota and on
  ESPHome: step 1's and step 3's runs.
- The Beken suite with A: its failure is the same by its kept run (the same stop, the next run
  joined at once) and its shared computer and person, and no Beken scenario was run for this plan:
  its starts were not at hand, and the test machines were full. The ESP32 suite: read only; its
  kept results pass in one run.
- Anything on a real device or a real computer: the answers above for a person's computer are
  from the code, the kept logs and the emulator.
- D as a whole: not built. Whether the Beken SDK's events drift as the ESP8266's do, and whether a
  real ESP8266's do as the emulated one's (the SDK's code is the same; the radio is not).
- Whether a later run in the other two families' long outages has other causes than those read
  (step 6).
