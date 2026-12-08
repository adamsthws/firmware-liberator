# Plan: fw-liberator-xq7.26 - four unlisted products, and a check that names the next

Work in a worktree, two signed commits (A: the four listings; B: the check), landed with
`git merge --ff-only`. No emulator, no real device, no live database is needed to build either.

## What was checked first

- **4CHPROR2 really is unlisted.** `devices/listed.json` has only `sonoff-4chpror3` (product
  `4CHPROR3`); no kind's pattern matches `4CHPROR2`. It needs its own entry: the R2 and R3 are
  different boards (Tasmota's page treats them apart).
- **None of the four is mentioned anywhere in the repo** (grep for ws01, 1gsp, zb01p, snzb-01p,
  4chpror2). The WS01 research (xq7.24) is only in a bw comment, so commit A also records it
  (CONTRIBUTING "Recording what you find").
- **Every place a listed key appears** (grep `sonoff-snzb-02d`): `devices/listed.json`,
  `devices/status.json`, `devices/status/<key>.json` (made by `tools/repo/device_status.py`),
  `devices/<key>/README.md`, `devices/README.md` (table), `README.md` (table, held by
  `tests/repo/test_device_status.py`), `website/public/llms.txt` (held by `tests/repo/test_site.py`),
  and other pages' "Same firmware model as" lines. Nothing else; the website builds device pages
  from the folders.

## Commit A - the four listings

For each: entry in `devices/listed.json` (position = README order: alphabetical by key inside its
group), `"not-supported"` in `devices/status.json` at the same position, then
`python3 tools/repo/device_status.py` (writes the four badge files), page
`devices/<key>/README.md` in the fixed layout (`SECTIONS`, `LEAD`, table rows Chip / Stock model /
Product models, `Closest route`, `Same firmware model as`, `Not known`, `Sources`), a row in
`devices/README.md`, a row in `README.md`, a line in `website/public/llms.txt`.

| Key (position) | name | products | firmware_models | chip | family | what (one sentence, to confirm against the source) |
|---|---|---|---|---|---|---|
| `sonoff-4chpror2` (before 4chpror3) | Sonoff 4CH Pro R2 | `4CHPROR2` | `PSF-B04-GL` | ESP8285 | esp8266 | A 4-channel Wi-Fi switch (ESPHome's device page lists four relays). |
| `sonoff-mini-1gsp` (before mini-2gs) | Sonoff MINI ONE PM | `MINI-1GSP`, `MINI-1GSP-TEST` (see Q1) | `SN-ESP32C6-MINI1GSP-01` | ESP32-C6 (new in `CHIPS`) | none | A Wi-Fi switch with Matter and a power meter, sold as the MINI ONE PM. |
| `sonoff-snzb-01p` (before snzb-02d) | Sonoff SNZB-01P | `SNZB-01P` | `SN-MG22-ZB01P-01` | EFR32MG22 | none | A battery-powered Zigbee wireless button. |
| `sonoff-ws01tpf-e` (after trvzb) | Sonoff Orb Socket | `WS01TPF-E` | `SN-BK7238-WS01-01` | BK7238 | beken | A Wi-Fi wall socket with Matter, sold as the Orb Socket. |

Per product: sources found, and what the page says.

- **4CHPROR2.** Chip: ESP8285 by the README's stated rule for a PSF-B04 device (the same LCSC
  datasheet link and caveat as `sonoff-4chpror3`). Sources:
  [Tasmota's 4CH Pro page](https://tasmota.github.io/docs/devices/Sonoff-4CH-Pro) (names "an
  ESP8285 and an STM32" for the 4CH Pro; its R2 section names no chip - say so),
  [ESPHome's device page for the 4CH Pro R2](https://devices.esphome.io/devices/sonoff-4ch-pro-r2/)
  (four relays; it says board `esp8266`/`esp01_1m`, not ESP8285 - the page must not cite it for
  the chip), SonoffLAN's device list as the R3's page cites it. Seen on 3.4.1 (a readout).
  Closest route: "The ESP8266 route, as the [Sonoff S20] uses it." `Same firmware model as`:
  4CH Pro R3, Dual R2, iFan02, TX 2-gang - **and each of those four pages gains "Sonoff 4CH Pro
  R2" in its own line** (the test holds it both ways). Pins: leave out (pages give none; the test
  forbids the phrase).
- **MINI-1GSP.** Sonoff's product page
  (`https://sonoff.tech/products/sonoff-mini-one-pm-matter-over-wifi-smart-switch-mini-1gsp`)
  per search result: "MINI ONE PM", Matter over Wi-Fi, power meter, ESP32-C6, 16 A. The fetch got
  HTTP 429; the builder reads it again (browser user agent or headless browser, worded as the
  ZBBridge-P R2's page words it) before quoting it, else marks the claim as from the search
  listing or "not known". Chip also read from the firmware model. Page text: the readout showed
  the product model `MINI-1GSP-TEST`; its offered update file is a FOTA container whose payload is
  not a plain ESP image (encrypted or compressed, which is not known) - the orchestrator supplies
  the version and how it was seen. Closest route: "None yet: the Espressif route has no ESP32-C6
  support." (as the ZBBridge-P R2's). No "Same firmware model as" line.
- **SNZB-01P.** [Sonoff's help page](https://help.sonoff.tech/docs/snzb-01p) (fetched: MCU
  EFR32MG22, CR2477 battery, Zigbee 3.0, a wireless button with single, double and long press).
  Here the chip is a source's, not only the name's. Closest route: "None: a Zigbee device."
- **WS01TPF-E.** Sonoff's product page
  (`https://sonoff.tech/products/sonoff-orb-socket-matter-over-wifi-smart-eu-wall-socket-type-e-type-f`)
  per search result: the Orb Socket, an in-wall EU socket (Type E/F), 16 A, Matter over Wi-Fi;
  also 429, same handling. **Note: the issue calls it a plug; Sonoff sells it as a wall socket.**
  Chip BK7238: from the firmware model and the readout. Page text, as seen: its 1.0.4 update file
  boots and comes online in the Beken emulator on a flash rebuilt from the public S61 dump; its
  strings (`sonoffws01`, `outlet`, `relayLight`, `bl0937b`) show a socket with a BL0937 meter.
  Closest route: "The Beken route, as the [Sonoff S61] uses it." Not known: its firmware name,
  and whether Sonoff publishes the meter as a feature (check the product page). Also add the
  finding and its method (rbl unpack, `rebuild_dump.rebuild`, bekensim) to
  `docs/beken-research.md` beside the BASIC-1GSP / S41 / T6 notes. xq7.28 later gives it a kind
  and takes the entry out.

Code touched: `tools/repo/listed_devices.py` `CHIPS` gains `"ESP32-C6"` (family derives to
`none`, as no route's chip). `devices/README.md`: no rule text changes needed (ESP8266 module
rule and the Zigbee rule already cover two of them).

Existing tests that hold all of this (run `python3 tests/run.py tests/repo`, lint, `npm test` in
`website/`): `test_listed_devices.py` (layout, table, family, both-way "Same firmware model",
no sentence on more than two pages - word the two Matter pages apart from the MINI-2GS's),
`test_device_status.py` (status, badges, README rows), `test_site.py` (llms.txt),
`test_docs_voice.py`, `test_device_wording.py` ("plug" only as a product's own word),
`test_layout.py`. No new test is needed for A; commit message trailer as the 2026-12-03 listing
commit did it (CHANGELOG line or `Changelog: none`).

## Commit B - the check

**Where it belongs: two callers of one definition.** A repo test cannot do it (no live data in
CI). `api_health.py` runs in CI with a token that D1 refuses, and the public `stats.json` shows a
model only once vouched and on five devices, so one WS01TPF-E would never show: rejected.
`readouts.py review/changes` alone would rely on someone remembering to run it. So:

1. **The definition, once, in `tools/repo/listed_devices.py`:**
   - `NOT_PRODUCTS = ("SONOFF", "0185")` with the comment pointing at devices/README.md's "Not
     matched to a product"; `test_listed_devices.py` line 146 takes the names from it instead of
     writing them out.
   - `unlisted(products) -> list[str]`: each name, normalised as `kinds._normalised` does, that no
     kind's `product_of` matches (`kinds.EVERY`), no listed device's `products` holds, and is not
     in `NOT_PRODUCTS`; `"-"` and empty skipped. A kind's `not_products` (S60ZBTPF, BASIC-1GSP)
     are deliberately not exempt: a product seen gets a page.
2. **Automatic: a nightly alert line** in `website/api/alerts.js` (`unlistedProductLines`), as
   `refusedTableLines` is built (the "fallbacks are monitored" pattern). SQL: product models first
   seen yesterday across `readouts` (the part of `key` before the first `|`, `received`),
   `subscriber_devices` (`model`, `first_seen`) and `wanted_devices` (`model`, `first_day`), with
   the firmware model where the row has one; JS filters out the known. The line names at most
   `PRODUCTS_NAMED` (then "and more"), and says to run `python3 tools/repo/readouts.py unlisted`
   and list each (devices/README.md). Names are already held to `MODEL` (letters, digits, hyphen,
   24 long), so none can carry text into the email. Told once, the night after the first sighting.
   - The Worker learns the known names from `website/api/report-schema.json`, which
     `tools/repo/report_schema.py` already writes (`deviceNames`, `convertedKinds`): add
     `knownProducts: {patterns: [each kind's product pattern], names: [listed products +
     NOT_PRODUCTS]}`. No migration: no new column or table.
3. **On demand: `python3 tools/repo/readouts.py unlisted`** (maintainer's token, never CI): every
   product model in those three tables that `listed_devices.unlisted` returns, each with its
   firmware models, where seen and first day; exit 1 if any. This is the standing list (the alert
   tells only the first night) and how the backlog is shown empty after commit A lands.
4. **Docs:** the command in `readouts.py`'s docstring; the alert in `alerts.js`'s header comment;
   one paragraph in `.github/readouts.md` (maintainer's page); one clause in devices/README.md's
   "Not matched to a product" naming `NOT_PRODUCTS` as where such names are kept.

**Tests, and how each is shown to fail when broken**

| Test | Where | Fails when |
|---|---|---|
| `unlisted()` returns only the unknown name from a mix: a kind's (`S60TPF`, lower case too), each listed product, each `NOT_PRODUCTS`, `-`, and a made-up `XYZ-1` | `tests/repo/test_listed_devices.py` | Show: delete an entry from a copy of the listed set (or drop the `NOT_PRODUCTS` clause) and its product appears; return `[]` always and the made-up name is missed |
| Every product of `listed.json` and every kind's `only_product` is known to `unlisted` (so the four stay quiet) | same | Removing `sonoff-ws01tpf-e` from listed.json makes `unlisted(["WS01TPF-E"])` non-empty - the builder shows this once by hand |
| `report-schema.json` holds `knownProducts` made from kinds, listed.json and `NOT_PRODUCTS` | `tests/repo/test_report_schema.py` (the existing "written file is current" test) | A listing added without rerunning `report_schema.py` |
| Each kind's product pattern uses only syntax Python and JavaScript read alike (literals, `[A-Z]`, `( )`, `?`, `|`, `\d`, `+`) | same | A kind added with, say, `(?i)` or a named group |
| `readouts.py unlisted`: with `query` faked as the file's other tests fake it, prints the unknown model with its firmware model, exits 1; exits 0 with none; output goes through `shown()` | `tests/repo/test_readouts.py` | The command ignores one of the three tables (one fake row per table, each a different unknown name) |
| Alert: a database with a kind's product, a listed one, `SONOFF`, and `XYZ-1` first seen yesterday gives one line naming only `XYZ-1`; the same rows dated two days ago give none; more than `PRODUCTS_NAMED` gives "and more"; one row per table | `website/test/alerts.test.mjs` | Show: remove the known-names filter (four names appear), or change `min(day) = yesterday` (old rows appear) |
| JS and Python agree: for each name in `knownProducts.names` and a sample per pattern, the JS matcher says known | `website/test/alerts.test.mjs` | The JS anchors a pattern wrongly (`S60TPFX` taken as known) - include that negative case |

## Risks

- **Every listing change now changes `website/api/report-schema.json`**, so it redeploys the API
  Worker on push and is part of what `api_health.py deployed` waits for. Already true of any kind
  change; now true of listed.json too.
- **A made-up name costs one alert line**, once; proof of work and the daily limits bound it, and
  the cap bounds the email. Nothing made up reaches a public page.
- **sonoff.tech answered 429** to every fetch in planning: two products' "what" sentences rest on
  search listings until the builder reads the pages.
- **Sentence-duplication test**: four new pages in a family of near-identical pages; keep each
  page's own sentences specific.
- xq7.28 will soon move WS01TPF-E from listed.json to a kind; `unlisted` covers both, so nothing
  to undo.

## Questions for the user

1. **MINI-1GSP-TEST.** Recommended: it is a product's name with a suffix, not a non-product like
   `SONOFF`/`0185` (its firmware model and Sonoff's own page identify one product). List the
   device with both `MINI-1GSP` (Sonoff's model, what a retail unit is expected to show and what
   an owner searches for) and `MINI-1GSP-TEST` (what the readout showed), the page saying which
   was seen. Alternative: only `MINI-1GSP-TEST`, strictly what was seen; the alert then fires
   when a retail `MINI-1GSP` first appears.
2. **Names for two pages**: "Sonoff Orb Socket" and "Sonoff MINI ONE PM" (sold names, as "MINI
   Extreme Matter" is), or the model names ("Sonoff WS01TPF-E", "Sonoff MINI-1GSP") as most
   listed pages have?
3. **Alert once, or weekly while any remains?** Recommended once plus the `unlisted` command
   (simplest; a made-up name cannot nag). Weekly would need a way to dismiss junk names, which
   means committing them to `NOT_PRODUCTS`.
4. **Which sightings count**: readouts, sign-ups' devices and asked-about devices (planned), or
   also `reports` that stopped on an unsupported device?
5. The MINI-1GSP's update-file finding (version, and how its entropy was measured) is not in the
   repo or a bw comment I could read: the orchestrator passes it to the builder, or the page
   leaves it out.

## Decisions (orchestrator, 2026-12-08)

1. MINI-1GSP-TEST: list both `MINI-1GSP` and `MINI-1GSP-TEST`, the page saying only the latter was seen.
2. Page names: the sold name where Sonoff sells it under one (as POW Ring, Basic Gen5, MINI Extreme Matter are): "Sonoff Orb Socket" (WS01TPF-E), "Sonoff MINI ONE PM" (MINI-1GSP), each page giving the model too.
3. Alert once, plus `readouts.py unlisted` for the standing list.
4. Sightings: readouts, subscriber devices, wanted devices, and reports (their `model`), so a run stopped on an unsupported device counts too.
5. MINI-1GSP finding for its page: its offered update (1.0.7, a FOTA container named SN-ESP32C6-MINI1GSP-01) holds a payload that is not a plain ESP image: its first 64 KiB have a Shannon entropy of 8.00 bits per byte (encrypted or compressed), where a plain ESP32 app measures about 5.5. Whether it is locked is not known.
