# The website

[firmwareliberator.com](https://firmwareliberator.com) is the repository's
README and docs as web pages, built with [Astro](https://astro.build) and
served by a Cloudflare Worker that holds nothing but the built files. The
pages are written once, as the repository's Markdown; this folder only turns
them into a site.

This page says how the pieces fit and what a person does by hand. The
specifics - a limit, a rule, a permission, a schedule - are written once,
beside the code that sets them, with the reason for each.

## The pieces

| Piece | What it is | Where it is written down |
|---|---|---|
| The site | The Markdown pages, and `/stats`, built into files and served by the Worker `firmware-liberator` | `src/`, `astro.config.mjs`, `public/`, `wrangler.jsonc` |
| The API | `api.firmwareliberator.com`: a Worker of its own, which takes the reports and readouts the tool sends | `api/` ([api/openapi.json](api/openapi.json) describes each path; [api/index.js](api/index.js) says how each is guarded) |
| The admin view | `admin.firmwareliberator.com`: the maintainer's view of what the API holds, behind Cloudflare Access | `admin/` |
| The zone and the account | DNS, redirects, rate-limiting, firewall and cache rules, the two buckets, the database, email, Access, Web Analytics | [tools/repo/cloudflare_settings.py](../tools/repo/cloudflare_settings.py) |
| The repository's side | The `website` environment, its secrets and the branch it takes; the build, a check `main` requires | [tools/repo/github_settings.py](../tools/repo/github_settings.py) |
| Deploying and checking | The workflows that build, deploy and check all of the above | `.github/workflows/website.yml`, `cloudflare-settings.yml` |

The API is kept apart from the site so that nothing sent to it can affect
the site. How readouts are handled, and how to look after what the API holds,
is in [.github/readouts.md](../.github/readouts.md).

## Changing something

| To change | Edit | Then |
|---|---|---|
| A page | Its Markdown file | Push: the website workflow builds and deploys it |
| How pages are addressed, linked or described | `src/site.mjs` | `npm test`, push |
| How every page looks, the API's email-link pages and the admin view too | `src/shell.mjs`; a page made outside Astro uses its `page()` | `npm test`, push (those pages load the site's stylesheets) |
| A limit or a path of the API | `api/`, and `api/openapi.json` (below) | `npm test`, push; `apply` for the firewall rule, made from `openapi.json` |
| The API's database | A new file in `api/migrations/` (`api/database.js` says how one is written) | Run `apply`, then push |
| A DNS record, rule, bucket or other Cloudflare setting | `cloudflare_settings.py` | Run `apply` (below), then push |
| A secret or setting of the `website` environment | `github_settings.py` | `python3 tools/repo/github_settings.py apply`, or `... secret NAME` |
| A Cloudflare token's permissions | The dashboard, and the token's list in `cloudflare_settings.py` | Run the script's check |

### Changing the API

`api/openapi.json` describes the API (OpenAPI 3.1): each path, what it
takes, and every answer it gives. `test/openapi.test.mjs` holds the Worker to
it both ways - every answer it gives is described, every one described is
given - and the tool's own requests too; the firewall rule in front of the API
is made from its paths.

A path under `/v1/` keeps working for every version of the tool released
against it, so a change to one may only widen what it takes and narrow what
it answers (adding a field to an answer is fine: the tool ignores one it does
not know). A change that cannot goes under `/v2/`, beside `/v1/`, until no
tool still in use asks the old. `/confirm` and `/forget` are in no version:
they are links in emails, which must keep working.

Each description released is kept in `test/fixtures/openapi/`, named by its
`info.version` and never changed once out, and the test holds every later one
compatible with it. A release that changes the API raises `info.version`
and adds its description there, with its SHA-256 in the test's `WRITTEN`.

## Pages and addresses

Every Markdown file git tracks is a page, except those under `.github/`. A
page's address is its path without `.md`: `docs/emulator.md` is
`/docs/emulator`, a folder's `README.md` is the folder, and the README is
`/`. A link to another page goes to its address, and a link to anything else
in the repository goes to it on GitHub. `src/site.mjs` holds these rules, and
`test/` tests them.

Pages under `archive/` stay readable but are kept out of search results.
`public/llms.txt` is a short guide to the site for AI tools, written by hand:
add a page to it when the page matters to someone converting a device.
`tests/repo/test_site.py` holds its list of devices, and the wording that
names every maker and firmware, to what the tool has.

`/stats` is built from the public figures the API's nightly job writes
(`src/stats.mjs`), so the website workflow also builds daily, after them. To
build the page without the live figures, make some up:

    node scripts/sample-stats.mjs > /tmp/stats.json
    STATS_FILE=/tmp/stats.json npm run build

## Seeing it before a deploy

With Docker, and nothing else installed, from the checkout:

    website/scripts/preview.sh

It builds the site in a container from your checkout as it is now,
uncommitted changes included, with `/stats` from made-up figures, and
serves it beside the admin view, which shows a made-up database
(`scripts/admin-preview.mjs`: the page only, without Access or its
buttons). It prints both addresses, reachable from your computer alone;
Ctrl-C stops it.

## Building it

Node 22.13 or newer:

    cd website
    npm ci --ignore-scripts
    npm test
    npm run build          # into dist/
    npm run check          # what was built, as search engines read it
    npx astro preview      # dist/ at http://localhost:4321

`npm test` needs none of the packages, only Node: the pre-commit hook runs
it where the website, or what of the tool its tests run, is staged
([more](../docs/testing.md#the-websites-tests)).

Packages come only from `package-lock.json`, by hash, with no install
scripts run. Dependabot moves them (`.github/dependabot.yml`), and the
dependabot-merge workflow merges its pull requests.

## Deploying it

`.github/workflows/website.yml` tests and builds the site for each pull
request. On each push to `main` it deploys the Workers, each in a job
of its own so that no deploy holds up another, and then checks what it
deployed. It runs in the `website` environment, which only `main` can use.

Its `build` job, which runs the tests and the build, is a check `main`
requires (`REQUIRED_CHECKS` in `tools/repo/github_settings.py`): a pull
request merges only once it passes. So it runs on every pull request, never
filtered by path, and the workflows that open pull requests with their own
token start it on their branch. GitHub knows a check by its job's name: a
change to the list takes effect once pushed and `python3
tools/repo/github_settings.py apply` is run, and renaming the job is
`apply`, push, `apply`. `apply` requires a check only once it has run on
one of `main`'s last 30 commits, and says so of one that has not.

A pull request a workflow opened before `build` was required has no `build`
check, as its token started no website workflow on it, and would wait for one
for ever. Before `apply`, start it on each such branch (`gh workflow run
website.yml --ref BRANCH`), or merge or close them first.

### The Cloudflare tokens

Each token is allowed only what its job needs, and named for that job.
`TOKENS` in `tools/repo/cloudflare_settings.py` is the list: each token, what
it is for, where its value is kept, and what it is allowed, with why. `apply`
checks every token in the account against it.

`python3 tools/repo/cloudflare_tokens.py` makes the tokens, or remakes them
with what `TOKENS` says and new values, and puts each value where it is
kept, never on the screen. Run it after changing `TOKENS`, and to replace
every token should one have been seen. A token that can make tokens could
make itself any other, so the script runs only with one you make by hand,
short-lived and usable from your computer alone, which it deletes when it is
done - or, should a step fail, keeps, so you can run it again with the same
value until it expires. Where your address changes from one request to the
next, as on a mobile connection, give each such token the network it changes
within instead, no wider than `WIDEST_FILTER` in `cloudflare_settings.py`
allows.
Run it and it says how to make that token, then asks for it, so it is
never written down. One made otherwise it leaves untouched and says what to
change, so you can edit it in the dashboard and run it again.

The tokens you use now and then from your computer, kept in
`tools/repo/.env.infra`, last only as many days as `TOKENS` gives them
(`days`): run the script for one when you next need it, and it makes it
afresh. `apply` does not count one that has run out as missing, and the
tool using it says when Cloudflare refuses it.

CI never checks the tokens' permissions, as reading one token means reading
every token in the account. It checks instead, on each run, that its own
token is refused what it must never reach.

### Changing a Cloudflare setting

Settings are applied by hand, never by CI. They change rarely, and a CI token
that can only read cannot, if it leaks, change the DNS or a bucket.

1. Edit `cloudflare_settings.py`. A record or rule made in the dashboard is
   a difference that `apply` removes, so write it down there instead.
2. Run `python3 tools/repo/cloudflare_settings.py` to see what differs, and
   `... apply` to set it, in a terminal. Each asks for the settings-apply
   token and says how to ready it in the dashboard: Roll it, then give it a
   short TTL - in that order, as an expired token's TTL cannot be changed
   until it is rolled - so each value serves one run. `apply` says what is left to do by hand,
   and writes the values Cloudflare gives that the repository holds - the
   database's id, the Access applications' audience tags, the Web Analytics
   site token - into their files, the rest of each as it was, and commits
   them as it ends, so none is left uncommitted: only those files, and only
   one that had no changes before, as another session may be editing it - one
   that had is written and left for you to commit with its changes.
3. Push.

The cloudflare-settings workflow then checks the settings daily, and on each
push that changes the script. It fails on any difference, whether made in the
dashboard or written down and not applied. It cannot check the database, the
Workers' secrets, Access or Web Analytics, which its token is refused: the
script run by hand, with the apply token, checks those.

The domain's mail forwarding - to whom, and any addresses besides those the
site publishes - is private, so it is written nowhere in the repository:
Email Routing keeps it. The published ones are `FORWARDED` in
`tools/repo/cloudflare_settings.py`, and `apply` forwards each one missing
where the others go. `python3 tools/repo/cloudflare_settings.py email`, run
in a terminal, asks to whom and for any others, and sets them, and the API's
alerts address with them; every check holds the forwarding to its shape. Put the address in
`tools/repo/leak-scan.local`, so the leak scan stops a commit that holds it.

### The admin view

Cloudflare Access stands in front of the admin view, and the Worker checks
Access's signed token on every request itself, so a request that reached it
some other way is refused. `apply` makes Access's part and says each step
that is left to you. Two are always yours:

1. A Zero Trust organisation for the account (dashboard, Zero Trust, free
   plan).
2. A GitHub OAuth app for the sign-in, with the homepage and callback
   `apply` names. `apply`, run in a terminal, asks for its client ID and a
   new secret once, to make the sign-in, and keeps neither.

The one address let in is `ACCESS_ADMIN_EMAIL` in `tools/repo/.env.infra`, or else the
one the domain's mail is forwarded to. `apply` then writes the team, the
application's audience tag and the account into `admin/wrangler.jsonc`, and
commits them; until they are deployed the Worker lets no one in. CI
does not check Access, and each deploy checks only that the view turns away a
request that is not signed in.

The emulator suites send their runs under the view's `/v1/emulator`
(`admin/emulator.js`, `docs/testing.md` Emulator stats) with an Access service
token of their own, which can do nothing else. `apply` makes the token, never
to expire, and a second Access application over that path alone that lets in
the token and no one else. It writes the token's id and secret to
`~/.config/firmware-liberator/emulator.env`, as Access shows a secret only
once, sets it as the repository's secrets `EMULATOR_STATS_CLIENT_ID` and
`EMULATOR_STATS_CLIENT_SECRET` (gh, signed in) for the final-firmware check on
`main`, and copies that file over ssh to each machine named in
`tools/repo/.env.infra` as `EMULATOR_STATS_HOSTS`. It then writes the
application's audience tag into `admin/wrangler.jsonc` as `ACCESS_UPLOAD_AUD`. Should the secret be seen,
`python3 tools/repo/cloudflare_settings.py rotate emulator-stats` gives the
token a new one, which stops the old at once, and writes and copies it the
same way. A machine added later gets it with `python3
tools/repo/emulator_stats.py push HOST`. Each deploy of the view checks that the suites' path turns
away a request without the token.

### Asking the database a question

For anything the admin view does not show, `python3 tools/repo/database.py
"SELECT ..."` prints the rows a query gives, and `--tables` each table and
its columns (`api/migrations/` says what each holds). Its token can read the
database and nothing else, so no query can change it; `python3
tools/repo/cloudflare_tokens.py database-read-only` makes it, into
`tools/repo/.env.infra`. The rows are people's reports: run it on your own
computer, never from CI.

### Where runs and readouts stop

A run's report says the step it stopped at (`reports.step`); a readout's,
the stage it was in (`readout_reports.step`, from `readout.STAGES`), for one
cancelled, failed or crashed. Either stopped at a question by the person
says which, as a word (`report_data.QUESTION_WORDS`, in its `question`
column, one vocabulary for both): A1's questions each have their
own, as most runs stopped there. A report from 3.1.0 or before says no
question, nor a readout's stage. The admin view's latest reports and latest
readout reports show them; for the questions A1 stops at:

```sh
python3 tools/repo/database.py "SELECT question, count(*) AS runs FROM reports
  WHERE result = 'cancelled' AND step = 'A1'
  AND tag = 'user' GROUP BY question ORDER BY runs DESC"
```

### Whether the new firmware was installed

Where the firmware Sonoff's firmware sent a Beken device (OpenBeken, a
readout's reader) does not answer, the tool checks
whether Sonoff's firmware still does before it asks for the device to be
switched off and on (`arrival.still_on_sonoff`). A run's or readout's
report says what it found (its `stock_check` column):
`sonoff-answers` (not installed: sent again, or the readout stopped),
`neither-answers` (most likely installed, not joining the Wi-Fi), or
`cannot-tell`; nothing where no check ran, nor from 3.1.0 or before. The
admin view shows it beside where each report stopped; with the question
people quit at:

```sh
python3 tools/repo/database.py "SELECT stock_check, question, count(*) AS runs FROM reports
  WHERE stock_check IS NOT NULL AND tag = 'user' GROUP BY stock_check, question ORDER BY runs DESC"
```

### A partition table refused

Before writing anything, the tool checks the device's partition table is
the one pinned for its kind (`tools/espressif/layouts.py`), or on a Beken
kind that Sonoff's update file holds a table `tools/beken/layouts.py` knows,
and stops while the device can still go back if not. Its report then carries
the table's SHA-256 and where it was read (`table_refused`, in the
columns `table_refused_sha256` and `table_refused_at`). The nightly email names each table first refused the day
before on a kind the tool converts (`convertedKinds` in
`api/report-schema.json`, from `devices/status.json`), once, with its kind,
models and reports (`api/alerts.js`): the pinned table may be wrong, as the
BASICR4's once was by one flag, or a new batch laid out otherwise, and
every owner of one is stopped until it is fixed. An Espressif table's hash
is of its whole sector, as `layouts.py` pins it; a Beken one's is of its
entries as `python3 tools/beken/layouts.py FILE` prints them, with the hash.
The reports behind it, with their models and Sonoff firmware versions:

```sh
python3 tools/repo/database.py "SELECT day, model, stock_version, chip_flash_id, table_refused_at
  FROM reports WHERE table_refused_sha256 = '<the hash>'"
```

A readout of such a device shows its table.

### A Wi-Fi the firmware may not join

Before writing a firmware, the tool asks the installer what the device's
Wi-Fi asks to join, and stops where it offers WPA3 alone or requires protected
management frames and that firmware cannot join such a network, or,
unattended, is not known to (`JOINS` in `tools/autoflash/wifi_security.py`,
the evidence for each entry beside it);
attended, a firmware not known to join one is asked about. Such a stop is
classed `wifi-security`.
Its report carries what the installer said, the chip, and whether the run
stopped for it (`home_wifi`, in the columns `home_wifi_security`,
`home_wifi_chip` and `home_wifi_refused`); nothing from a run that ran no
installer, nor from 3.3.1 or before. The nightly email counts the day
before's refusals by chip, firmware and security (`api/alerts.js`), and the
admin view counts every run's by chip and security: many refusals on an
entry not known make a real device's test of it worth doing.

```sh
python3 tools/repo/database.py "SELECT home_wifi_chip, firmware, home_wifi_security, count(*) AS runs,
  sum(home_wifi_refused) AS refused FROM reports WHERE home_wifi_security IS NOT NULL AND tag = 'user'
  GROUP BY 1, 2, 3 ORDER BY runs DESC"
```

### An ESP8266 boot.bin left on option A

On an ESP8266 device the tool reads its boot.bin, which starts the firmware,
and moves its installer to the high link only on one the probe was run on
(`PROBE_TESTED` in `tools/espressif/esp8266_boot.py`); any other gets option
A. Its report carries what it found (`esp8266_boot`, in the columns
`esp8266_boot_version`, `esp8266_boot_sha256`, `esp8266_boot_plan` and
`esp8266_boot_reason`, `REASONS` in `tools/autoflash/routes/esp8266/helper.py`
saying each reason); nothing from a run on another chip, nor from 3.3.1 or
before. The nightly email tells of each boot.bin left on option A for a
reason the probe gave no answer to - not run on it, a boot parameter or a
layout it was not run on, or a fall back to user1 - the night after it is
first reported so (`api/alerts.js`): one to try in the emulator and list.

```sh
python3 tools/repo/database.py "SELECT esp8266_boot_version, esp8266_boot_sha256, esp8266_boot_plan,
  esp8266_boot_reason, count(*) AS runs FROM reports WHERE esp8266_boot_sha256 IS NOT NULL AND tag = 'user'
  GROUP BY 1, 2, 3, 4 ORDER BY runs DESC"
```

### An ESP8266's Tasmota through lite

On an ESP8266 device the installer writes the full official Tasmota from its
high link where it fits below it; otherwise, or where boot.bin left the
installer on option A, it writes Tasmota lite, which then takes the full
build as its own update (`tools/autoflash/routes/esp8266/tasmota.py`). Its
report says which way and why (`esp8266_tasmota`, in the columns
`esp8266_tasmota_route`, `esp8266_tasmota_reason` and
`esp8266_tasmota_room`, the bytes the full build leaves in front of the high
link, negative past it); nothing from a run on another chip, nor from 3.3.1
or before. The nightly email tells of each way through lite, by reason and
room, the night after it is first reported (`api/alerts.js`): a full build
outgrowing the high link first of all.

```sh
python3 tools/repo/database.py "SELECT esp8266_tasmota_route, esp8266_tasmota_reason, esp8266_tasmota_room,
  count(*) AS runs FROM reports WHERE esp8266_tasmota_route IS NOT NULL AND tag = 'user'
  GROUP BY 1, 2, 3 ORDER BY runs DESC"
```

### An update an ESP8266's Tasmota fetches from the computer

On an ESP8266 device Tasmota takes the installer, on the way back to
Sonoff's firmware (L2), and Tasmota lite the full build (W2), by fetching it
from the computer, which has Tasmota check it before it is installed; where
the device cannot reach the computer the run stops, as Tasmota's page for an
upload checks nothing on this chip
(`tools/autoflash/routes/esp8266/own_update.py`). A run's report says how that
went (`esp8266_update`, in the columns `esp8266_update_step`,
`esp8266_update_refused`, how many sends Tasmota refused, and
`esp8266_update_never_fetched`, how many it never came for); nothing from a
run on another chip, nor from 3.3.1 or before. The nightly email tells of
each of the two, by step and release of the tool, the night after it is first
reported (`api/alerts.js`).

```sh
python3 tools/repo/database.py "SELECT tool, esp8266_update_step, count(*) AS runs,
  sum(esp8266_update_refused > 0) AS refused, sum(esp8266_update_never_fetched > 0) AS never_fetched
  FROM reports WHERE esp8266_update_step IS NOT NULL AND tag = 'user' GROUP BY 1, 2 ORDER BY runs DESC"
```

### An ESP8266's ESPHome and the room it leaves

On an ESP8266 device the installer writes this project's ESPHome from its
high link, or, where L1 left it in a user slot (option A), from user2, below
which ESPHome ends; a run whose ESPHome would end past user2, or leave its
own update too little room, is refused before the installer is sent
(`tools/autoflash/routes/esp8266/esphome.py`). Its report says which link it
was written from (`esp8266_esphome`, in the column `esp8266_esphome_route`:
`high` or `user2`, NULL where it was refused first) and how many bytes
ESPHome leaves in front of it (`esp8266_esphome_room`, in front of user2 for
one refused first, negative past it); nothing from a run on another chip,
nor from 3.3.1 or before.

```sh
python3 tools/repo/database.py "SELECT esp8266_esphome_route, esp8266_esphome_room, count(*) AS runs FROM reports
  WHERE esp8266_esphome_room IS NOT NULL AND tag = 'user' GROUP BY 1, 2 ORDER BY runs DESC"
```

### A Beken device left on a readout's reader

A readout of a Beken device puts a reader in place of Sonoff's firmware; one
stopped part way leaves it there, and the next readout puts Sonoff's back
(`tools/autoflash/readout_beken.py`). That readout's report says from what,
and how it ended (`put_back`, in `readout_reports`' columns
`put_back_source` and `put_back_outcome`; `PUT_BACK_SOURCES` and
`PUT_BACK_OUTCOMES` there say each word); nothing for a device not found on
the reader, or left there as its owner stopped the readout, nor from 3.3.1
or before. A conversion that finds a device on the reader puts it back too,
but ends before its first stage, and so sends no report: those are not
counted. The nightly email counts the day before's (`api/alerts.js`).

```sh
python3 tools/repo/database.py "SELECT put_back_outcome, put_back_source, count(*) AS readouts FROM readout_reports
  WHERE put_back_outcome IS NOT NULL AND tag = 'user' GROUP BY 1, 2 ORDER BY readouts DESC"
```

### A Sonoff version too old to read

The tool sends nothing to an ESP8266 device on a Sonoff version before those
whose stores it reads (`sonoff_from` in `tools/autoflash/kinds.py`): its
readout ends after its first stage, and its conversion at B1. The report of
either says whether eWeLink offers it a version the tool reads (`too_old`,
the same column in `reports` and `readout_reports`: `offered`, `not-offered`
or `not-said`), its version being in `stock_version`; nothing for a device
not turned down for its version, nor from 3.3.1 or before. The nightly email
tells of each version, by kind and what eWeLink offers, the night after it is
first reported (`api/alerts.js`): one with nothing newer offered cannot be
helped by an update.

```sh
python3 tools/repo/database.py "SELECT device, stock_version, too_old, count(*) AS reports FROM (
  SELECT device, stock_version, too_old, tag FROM reports
  UNION ALL SELECT device, stock_version, too_old, tag FROM readout_reports)
  WHERE too_old IS NOT NULL AND tag = 'user' GROUP BY 1, 2, 3 ORDER BY reports DESC"
```

### A flash laid out another way than its kind's

This tool's ESP8266 installer says which size map a device's flash is laid
out by; where that is not its kind's, or is one the installer does not serve,
a run or a readout stops there, nothing written (`laid_out` in
`tools/autoflash/routes/esp8266/helper.py`). The report says the map it found
(`flash_size_map`, the same column in `reports` and `readout_reports`, a
number of `SIZE_MAPS` in `tools/espressif/esp8266_boot.py`); nothing for a
device not turned down for it, nor from 3.3.1 or before. The nightly email
tells of each map, by kind, the night after it is first reported
(`api/alerts.js`).

```sh
python3 tools/repo/database.py "SELECT device, flash_size_map, count(*) AS reports FROM (
  SELECT device, flash_size_map, tag FROM reports
  UNION ALL SELECT device, flash_size_map, tag FROM readout_reports)
  WHERE flash_size_map IS NOT NULL AND tag = 'user' GROUP BY 1, 2 ORDER BY reports DESC"
```

### Sonoff settings in another form than the kind's

Sonoff's firmware on an ESP8266 keeps the Wi-Fi and the device's identity in
encrypted stores, or up to 3.0.1 in a clear record
([why](../docs/espressif-research.md#sonoffs-earlier-record-esp8266)), and each
kind says which its own keeps (`sonoff_keeps` in `tools/autoflash/kinds.py`).
Where the device's flash holds the other, a conversion stops before anything
is written over Sonoff's firmware, and a readout is not sent (`other_form` in
`tools/autoflash/routes/esp8266/helper.py`). The report says which was found
(`settings_kept`, the same column in `reports` and `readout_reports`: `stores`
or `record`); nothing for a device not turned down for it, nor from 3.3.1 or
before. The nightly email tells of each, by kind and version, the night after
it is first reported (`api/alerts.js`).

```sh
python3 tools/repo/database.py "SELECT device, stock_version, settings_kept, count(*) AS reports FROM (
  SELECT device, stock_version, settings_kept, tag FROM reports
  UNION ALL SELECT device, stock_version, settings_kept, tag FROM readout_reports)
  WHERE settings_kept IS NOT NULL AND tag = 'user' GROUP BY 1, 2, 3 ORDER BY reports DESC"
```

### Inching and interlock left behind

What was set in the eWeLink app to have a relay switch itself back (inching),
or only one be on at a time (interlock), is given to the firmware a run goes
to, on every chip whose kinds have it (`tools/autoflash/inching.py`,
`interlock.py`). A run's report says how that went (`inching` and `interlock`,
in `reports`' columns of those names; `OUTCOMES` in each of the two files says
the words); nothing for a device with none to carry or a run that stopped
before, nor from 3.3.1 or before. Where Sonoff's settings could not be read, or were
not understood, `inching` speaks for both; one relay's own setting not understood,
as an ESP32's can be, counts as that too, though the others were carried. The
nightly email counts the day before's of those two, by device and Sonoff version
(`api/alerts.js`): a version may keep them another way than the tool reads. It
leaves out what was left behind knowingly (`not all carried`, and interlock's
`not carried`), as its causes are mostly ordinary - an owner's own ESPHome build
without the setting, a relay that comes on by itself - and its owner was told.
They are here, by the firmware the device went to:

```sh
python3 tools/repo/database.py "SELECT device, stock_version, source, firmware, inching, interlock, count(*) AS runs
  FROM reports WHERE (inching IS NOT NULL OR interlock IS NOT NULL) AND tag = 'user'
  GROUP BY 1, 2, 3, 4, 5, 6 ORDER BY runs DESC"
```

Both, and a Dual R3's motor setup, are read off the device at each conversion from
Sonoff's firmware (`tools/autoflash/sonoff_kept.py`), and the report says where a run
had them from (`settings_read`, in the column of that name; `REPORTED` there says the
words). Once a run has written over them, the device's own record of it still has them
(`record`). Where that is not there either, a run had only an earlier backup of them
(`earlier backup`) or nothing (`none`), and where a motor's were read and not understood
(`not understood`), either: what it carried may then not be what the owner had set. The
nightly email counts the day before's of those three, by device (`api/alerts.js`). A few
are to be expected; many may mean the tool takes settings still there for written over.
By source:

```sh
python3 tools/repo/database.py "SELECT device, source, settings_read, result, count(*) AS runs
  FROM reports WHERE settings_read IS NOT NULL AND tag = 'user' GROUP BY 1, 2, 3, 4 ORDER BY runs DESC"
```

### A product model with no page

Every product model seen should have a page: a kind's, or one listed in
`devices/listed.json`. Anyone can send any name, so a product model counts
as seen only once two readouts' senders or two addresses show it, or a
readout of it passed review (`SIGHTINGS` in `tools/repo/listed_devices.py`
says where it is looked for and how). Reports and devices asked of are
listed among the places it was seen, but never make it count: their device
is a hash the sender chooses. The nightly email names each product model
that first counted as seen the day before and that neither a kind nor a
listed device knows (`knownProducts` in `api/report-schema.json`, which
`tools/repo/report_schema.py` writes from `tools/repo/listed_devices.py`,
the query included), with its firmware models (`api/alerts.js`). It reads
the rows as they are that night, so a change made after a row's day counts
from that day: a lone readout approved after the day it came in is never
named. A model that stops counting and counts again later is named again:
its rows were deleted (a readout pending review, after `PENDING_DAYS`; an
address's devices, on `/forget`), or the readouts it counted by were
rejected. `python3 tools/repo/readouts.py unlisted` lists every one still
without a page, whenever it counted
([.github/readouts.md](../.github/readouts.md)). Each night the email runs the
query twice, as of yesterday and the day before, and each run reads every
row of the tables it looks in, as the email's other checks read theirs:
reports are kept for good, so its cost grows with them.
Listing a device changes what `report_schema.py` writes: run it again, or
its test fails.

### Adding a Worker

The deploy token can only be given a Worker that already exists, so a new
one is first uploaded from your computer:

1. Ready the settings-apply token, as above. wrangler reads its own name:
   set `CLOUDFLARE_API_TOKEN` to its value for the upload.
2. Check the name is free (dashboard, Workers & Pages): an upload under a
   taken name replaces that Worker.
3. Run `apply` to make what the Worker binds to, as the upload fails on a
   binding to something that is not there. For the database it writes the id
   into each Worker's `wrangler.jsonc` and `tools/repo/leak-scan-allow`, and
   commits them, before the upload.
4. Upload it from `website/`: `npx wrangler deploy --config <its
   wrangler.jsonc>`. Or, to give the deploy token the Worker before it is
   ready, upload a placeholder under its name with the Workers API: a script
   answering 404, with no route, custom domain, `workers.dev` address or
   previews. The workflow's first deploy then replaces it.
5. Run `apply` again. It sets the Worker's secrets, which its
   `wrangler.jsonc` describes, and says what is left.
6. Check it answers (below).
7. Add it to `DEPLOY_WORKERS`, remake the deploy token
   (`cloudflare_tokens.py workers-deploy`), and give the website workflow a
   job that deploys it.

### Stopping the API

Should something need looking at, the API can stop taking requests without a
change to the repository: Actions, Website, Run workflow, with **ingest**
off. Every path then answers 503, and the tool keeps what it would have sent
to send later. This lasts until the next deploy, which any push to `main`
makes. To keep it off longer, set `INGEST` to `"off"` in `api/wrangler.jsonc`
and push that.

### Checking a deploy

The API's deploy checks itself: its last step,
`python3 tools/repo/api_health.py live`, fails the job unless the new Worker
answers as one deployed with its database and newest migration does,
and says a first stage sends what `OFFERED_SEND` in `api/wrangler.jsonc` sets.
Every answer names, in its `API-Tree` header, the git tree of `api/` it was
deployed from, and the release workflow releases a tool only once the API
answering is its own commit's (`api_health.py deployed`): a tool never goes
out ahead of the API it needs. A release held up there means the deploy
failed, or the database needs `cloudflare_settings.py apply` first. By
hand:

```sh
curl -sI https://firmwareliberator.com/             # 200
curl -sI https://firmwareliberator.com/liberate.sh  # 302
curl -s -o /dev/null -w '%{http_code}\n' https://api.firmwareliberator.com/v1/readout  # 403: only a POST gets through
curl -s -o /dev/null -w '%{http_code}\n' -X POST https://api.firmwareliberator.com/v1/reports  # 415: the Worker answers
curl -s -o /dev/null -w '%{http_code}\n' https://api.firmwareliberator.com/         # 403
curl -s https://stats.firmwareliberator.com/v1/stats.json | head -c 120   # after the first night
```
