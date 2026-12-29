// api/alerts.js: the maintainer's email when a limit was reached, counts only.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { alert, alertLines, BOOT_LEFT, INCHING_UNREAD, isKnownProduct, OLDER_SETTINGS, OWN_UPDATE, PRODUCTS_NAMED, PUT_BACK_ENDED,
  PUT_BACK_FROM, STORE_WARN, SETTINGS_KEPT, TOO_OLD, VIA_LITE } from "../api/alerts.js";
import { DOWNLOADS_STALE_NIGHTS, TOKEN_FIX } from "../api/downloads.js";
import { LIST_JUMP, LIST_STALE_DAYS } from "../api/networks.js";
import { OFFER_FETCH_ALERT_DAYS } from "../api/offered.js";
import schema from "../api/report-schema.json" with { type: "json" };
import { writes } from "../api/reports.js";
import worker from "../api/index.js";
import { d1 } from "../api/local-d1.mjs";

// Nothing here reaches the internet: the nightly cron's fetch of the lists of
// networks (networks.js) fails, as it may, and is told so.
globalThis.fetch = async () => {
  throw new Error("no network in the tests");
};

const TODAY = "2026-11-10";
const LIMITS = { DAILY_COUNT: 100, DAILY_BYTES: 1000, TOTAL_BYTES: 10_000, NOTIFY_DAILY: 50, REPORTS_DAILY: 1000,
  from: "updates@firmwareliberator.com" };

function env({ failing = false } = {}) {
  const sent = [];
  return { DB: d1(), ALERTS_RECIPIENT_EMAIL: "owner@example.com", sent, EMAIL: { send: async (message) => {
    if (failing) throw new Error("Email Service is down");
    sent.push(message);
  } } };
}

const count = (bindings, name, day, n, bytes = 0) => bindings.DB.db
  .prepare("INSERT INTO counters (name, day, count, bytes) VALUES (?, ?, ?, ?)").run(name, day, n, bytes);
const stored = (bindings, day, bytes) => bindings.DB.db
  .prepare("INSERT INTO store_days (day, readouts, bytes) VALUES (?, 1, ?)").run(day, bytes);

test("nothing reached, nothing sent", async () => {
  const bindings = env();
  count(bindings, "reports:2026-11-09", "2026-11-09", 999);
  assert.deepEqual(await alert(bindings, TODAY, LIMITS), { sent: false, lines: [] });
  assert.equal(bindings.sent.length, 0);
});

test("each of yesterday's limits for everyone, reached, is a line", async () => {
  const bindings = env();
  count(bindings, "readouts:2026-11-09", "2026-11-09", 3, 1000);
  count(bindings, "reports:2026-11-09", "2026-11-09", 1000);
  count(bindings, "notify:2026-11-09", "2026-11-09", 50);
  count(bindings, "reports:2026-11-08", "2026-11-08", 5000);   // the day before: told then
  const lines = await alertLines(bindings.DB, TODAY, LIMITS);
  assert.equal(lines.length, 3);
  assert.match(lines[0], /limit of readouts was reached on 2026-11-09: 3 of 100/);
  assert.match(lines[1], /limit of reports was reached on 2026-11-09: 1000 of 1000/);
  assert.match(lines[2], /addresses given was reached on 2026-11-09: 50 of 50/);
});

test("the store is told of the night it passes its mark, not each night after", async () => {
  const bindings = env();
  const mark = STORE_WARN * LIMITS.TOTAL_BYTES;
  stored(bindings, "2026-11-09", mark - 1);
  stored(bindings, TODAY, mark);
  assert.match((await alertLines(bindings.DB, TODAY, LIMITS))[0], /past 75%/);
  stored(bindings, "2026-11-11", mark + 10);
  bindings.DB.db.prepare("INSERT INTO download_days (day, downloads) VALUES ('2026-11-10', 5)").run();   // read too
  assert.deepEqual(await alertLines(bindings.DB, "2026-11-11", LIMITS), []);
});

test("it is sent to the maintainer, from the API's address, counts only", async () => {
  const bindings = env();
  count(bindings, "reports:2026-11-09", "2026-11-09", 1000);
  assert.equal((await alert(bindings, TODAY, LIMITS)).sent, true);
  const [message] = bindings.sent;
  assert.deepEqual([message.to, message.from], ["owner@example.com", LIMITS.from]);
  assert.match(message.subject, /one thing to look at/);
  assert.ok(!/@|\b\d{1,3}(\.\d{1,3}){3}\b/.test(message.text), "no address of anyone in it");
});

test("with no binding or no address, nothing is sent, and the job is told why", async () => {
  for (const bindings of [{ ...env(), ALERTS_RECIPIENT_EMAIL: undefined }, { ...env(), EMAIL: undefined }]) {
    count(bindings, "reports:2026-11-09", "2026-11-09", 1000);
    const done = await alert(bindings, TODAY, LIMITS);
    assert.deepEqual([done.sent, done.why], [false, "no EMAIL binding or ALERTS_RECIPIENT_EMAIL secret"]);
  }
});

test("an email that cannot be sent leaves the night's work done", async () => {
  const bindings = env({ failing: true });
  count(bindings, "reports:2026-11-09", "2026-11-09", 1000);
  const done = await alert(bindings, TODAY, LIMITS);
  assert.equal(done.sent, false);
  assert.match(done.why, /Email Service is down/);
});

test("yesterday's emails that failed are a line, but for those to a suppressed address", async () => {
  const bindings = env();
  count(bindings, "mail-failed:E_RECIPIENT_SUPPRESSED:2026-11-09", "2026-11-09", 4);
  assert.deepEqual(await alertLines(bindings.DB, TODAY, LIMITS), [], "expected now and then");
  count(bindings, "mail-failed:E_RATE_LIMIT_EXCEEDED:2026-11-09", "2026-11-09", 2);
  const lines = await alertLines(bindings.DB, TODAY, LIMITS);
  assert.deepEqual(lines, ["Emails that could not be sent on 2026-11-09: 2 E_RATE_LIMIT_EXCEEDED "
    + "(Cloudflare's Email Sending activity log has each)."]);
});

test("the nightly job is given the API's own limits", async () => {
  const bindings = { ...env(), STATS: { head: async () => null, put: async () => {} } };
  count(bindings, "reports:2026-11-09", "2026-11-09", 1000);
  const waited = [];
  await worker.scheduled({ cron: "17 3 * * *", scheduledTime: Date.parse("2026-11-10T03:17:00Z") }, bindings,
    { waitUntil: (promise) => waited.push(promise) });
  const done = await waited[0];
  assert.equal(done.alerted.sent, true, "1000 is the real limit of reports a day");
  assert.equal(bindings.sent[0].from, "updates@firmwareliberator.com");
  assert.equal(done.reminded, 0, "and sends the reminders after it");
});

test("a list of networks not taken is told once a week, never nightly", async () => {
  const bindings = env();
  const list = bindings.DB.db.prepare("INSERT INTO network_lists (name, asns, taken, problem) VALUES (?, '[]', ?, ?)");
  list.run("vpn", "2026-11-03", "HTTP 404");
  list.run("datacenter", "2026-11-09", "HTTP 404");
  assert.equal(LIST_STALE_DAYS, 7);
  assert.deepEqual(await alertLines(bindings.DB, TODAY, LIMITS), ["The vpn list of networks that count toward no "
    + "agreement (website/api/networks.js) has not been taken since 2026-11-03: HTTP 404."]);
  assert.deepEqual(await alertLines(bindings.DB, "2026-11-11", LIMITS), [], "not the next night");
  assert.equal((await alertLines(bindings.DB, "2026-11-17", LIMITS)).length, 1, "but a week on");
});

test("a list of networks taken far longer than the one kept is told that night, with some it added", async () => {
  const bindings = env();
  const list = bindings.DB.db.prepare(`INSERT INTO network_lists (name, asns, taken, problem, previous, added)
    VALUES (?, ?, ?, NULL, ?, ?)`);
  assert.equal(LIST_JUMP, 0.5);
  list.run("datacenter", JSON.stringify([1, 2, 3, 4, 5, 6, 7]), TODAY, 4, "[5,6,7]");
  list.run("vpn", JSON.stringify([1, 2, 3, 4, 5, 6]), TODAY, 4, "[5,6]");   // half as many again: not past it
  assert.deepEqual(await alertLines(bindings.DB, TODAY, LIMITS), ["The datacenter list of networks that count toward "
    + "no agreement (website/api/networks.js) grew from 4 to 7 today. Among those added: AS5, AS6, AS7. A home "
    + "internet provider among them would cost its customers their vote."]);
  assert.deepEqual(await alertLines(bindings.DB, "2026-11-11", LIMITS), [], "that night only");
});

test("the downloads gone unread from GitHub are told after three nights, then each three, never the night after", async () => {
  const bindings = env();
  assert.equal(DOWNLOADS_STALE_NIGHTS, 3);
  const read = (day) => bindings.DB.db.prepare("INSERT INTO download_days (day, downloads) VALUES (?, 5)").run(day);
  const lines = async (today) => (await alertLines(bindings.DB, today, LIMITS)).filter((line) => line.includes("downloads"));
  read("2026-11-09");   // read last night
  assert.deepEqual(await lines(TODAY), []);
  assert.deepEqual(await lines("2026-11-11"), [], "one night missed");
  assert.deepEqual(await lines("2026-11-13"), ["GitHub has not given the tool's downloads for 3 nights in a row, the last "
    + "kept for 2026-11-09 (website/api/downloads.js). Why: no reason kept (3 nights; the Worker's logs may say)."],
  "no reason kept: no fix guessed");
  assert.deepEqual(await lines("2026-11-14"), [], "not the next night");
  assert.equal((await lines("2026-11-16")).length, 1, "but three on");
});

const miss = (bindings, day, problem, limited) => bindings.DB.db
  .prepare("INSERT INTO download_misses (day, problem, rate_limited) VALUES (?, ?, ?)").run(day, problem, limited ? 1 : 0);

test("each night's why is told, and the token recommended where GitHub's rate limit was one", async () => {
  const bindings = env();
  bindings.DB.db.prepare("INSERT INTO download_days (day, downloads) VALUES ('2026-11-09', 5)").run();
  const limit = "GitHub's rate limit reached (HTTP 403, 60 requests an hour)";
  miss(bindings, "2026-11-08", "HTTP 500", false);   // before the last read: no part of it
  miss(bindings, "2026-11-10", limit, true);
  miss(bindings, "2026-11-11", "timed out", false);
  miss(bindings, "2026-11-12", limit, true);
  assert.deepEqual(await alertLines(bindings.DB, "2026-11-13", LIMITS), ["GitHub has not given the tool's downloads for "
    + "3 nights in a row, the last kept for 2026-11-09 (website/api/downloads.js). Why: GitHub's rate limit reached "
    + "(HTTP 403, 60 requests an hour) (2 nights); timed out (1 night). GitHub's rate limit for a request with no "
    + `token is shared by every Worker on the same addresses. ${TOKEN_FIX}`]);
  assert.match(TOKEN_FIX, /never expires.*read-only access to public repositories.*cloudflare_settings\.py apply/);
});

test("no token is recommended where none of the nights was GitHub's rate limit", async () => {
  const bindings = env();
  bindings.DB.db.prepare("INSERT INTO download_days (day, downloads) VALUES ('2026-11-09', 5)").run();
  miss(bindings, "2026-11-10", "HTTP 404", false);
  miss(bindings, "2026-11-12", "HTTP 404", false);   // the night between kept no reason
  const [line] = await alertLines(bindings.DB, "2026-11-13", LIMITS);
  assert.match(line, /Why: HTTP 404 \(2 nights\); no reason kept \(1 night; the Worker's logs may say\)\. None was GitHub's rate limit, so a token would not help: look at what it said\.$/);
  assert.ok(!line.includes(TOKEN_FIX));
});

test("downloads never read are counted from the first night the job ran", async () => {
  const bindings = env();
  const lines = async (today) => (await alertLines(bindings.DB, today, LIMITS)).filter((line) => line.includes("downloads"));
  assert.deepEqual(await lines(TODAY), [], "the job never ran: nothing to count from");
  stored(bindings, "2026-11-07", 0);   // the first night, unread
  assert.deepEqual(await lines("2026-11-08"), [], "two nights");
  assert.match((await lines("2026-11-09"))[0], /for 3 nights in a row, none ever/);
});

// An offer of KEY taken as right on `day`, a link given for its file, and
// whether that file is held.
function agreedOffer(bindings, day, held = false, key = "NEWTHING|SN-NEW-01|1.0.0") {
  const db = bindings.DB.db;
  db.prepare(`INSERT INTO readouts (id, key, stage, sender, fingerprint, bytes, object, received, review, offer, offered)
    VALUES (?1, ?2, 'first', ?1, 'o', 1, 'x', ?3, 'quorum', 'o', '1.2.0')`).run(`r-${key}`, key, `${day}T12:00:00Z`);
  db.prepare("INSERT INTO agreed_offers (key, offer, offered, day) VALUES (?, 'o', '1.2.0', ?)").run(key, day);
  db.prepare("INSERT INTO offer_links (readout, sha, path, cloud) VALUES (?, ?, '/ota/rom/x/y', 'ewelink')")
    .run(`r-${key}`, "a".repeat(64));
  if (held) {
    db.prepare("INSERT INTO readout_firmware (readout, sha) VALUES (?, ?)").run(`r-${key}`, "a".repeat(64));
  }
}
const daysBefore = (days) => new Date(Date.parse(`${TODAY}T00:00:00Z`) - days * 86_400_000).toISOString().slice(0, 10);

test("an offer's files the cloud has not given are told OFFER_FETCH_ALERT_DAYS after it agreed, and as often after",
  async () => {
    assert.equal(OFFER_FETCH_ALERT_DAYS, 3);
    for (const [days, told] of [[2, false], [3, true], [4, false], [5, false], [6, true]]) {
      const bindings = env();
      agreedOffer(bindings, daysBefore(days));
      const lines = await alertLines(bindings.DB, TODAY, LIMITS);
      assert.equal(lines.length, Number(told), `${days} days`);
      if (told) {
        assert.match(lines[0], new RegExp(`^The files of 1 offer taken as right have not been fetched .*`
          + `NEWTHING\\|SN-NEW-01\\|1\\.0\\.0 \\(offered 1\\.2\\.0, ${days} days\\)`));
        assert.match(lines[0], /set OFFERED_SEND to "files" in website\/api\/wrangler\.jsonc/);
      }
    }
  });

test("an offer whose files are held is not told", async () => {
  const bindings = env();
  agreedOffer(bindings, daysBefore(OFFER_FETCH_ALERT_DAYS), true);
  assert.deepEqual(await alertLines(bindings.DB, TODAY, LIMITS), []);
});

test("several offers missing files are one line, counting them all", async () => {
  const bindings = env();
  agreedOffer(bindings, daysBefore(3), false, "ONE|-|1.0.0");
  agreedOffer(bindings, daysBefore(4), false, "TWO|-|1.0.0");
  const lines = await alertLines(bindings.DB, TODAY, LIMITS);
  assert.equal(lines.length, 1);
  assert.match(lines[0], /^The files of 2 offers taken as right/);
});

// A run's report that refused a table (test/fixtures/reports.json's), kept
// as the API keeps one (reports.js writes), on `day`.
const REFUSED = JSON.parse(readFileSync(new URL("./fixtures/reports.json", import.meta.url), "utf8")).valid
  .find((sample) => sample.table_refused);
let refusals = 0;
async function refused(bindings, day, { sha256 = REFUSED.table_refused.sha256, at = REFUSED.table_refused.at,
  held = null, ...changes } = {}) {
  refusals += 1;
  const made = { ...REFUSED, ...changes, id: refusals.toString(16).padStart(16, "0"), table_refused: { sha256, at } };
  await bindings.DB.batch(writes(bindings.DB, made, null, day, held));
}

test("a table refused on a kind the tool converts is told the night after it is first refused, never again",
  async () => {
    const bindings = env();
    await refused(bindings, "2026-11-09");
    await refused(bindings, "2026-11-09", { model: "BASICR4-B" });
    await refused(bindings, TODAY);
    const lines = await alertLines(bindings.DB, TODAY, LIMITS);
    assert.deepEqual(lines, ["A partition table was refused on the Sonoff BASICR4 (model BASICR4, BASICR4-B), a "
      + `kind the tool converts, first on 2026-11-09: 3 reports, its SHA-256 ${REFUSED.table_refused.sha256}, read `
      + "at 0xc000. Its published table may be wrong, or a new batch laid out otherwise (tools/espressif/layouts.py, "
      + "tools/beken/layouts.py)."]);
    assert.deepEqual(await alertLines(bindings.DB, "2026-11-11", LIMITS), [], "told once");
    // Another table on a kind is new, and told.
    await refused(bindings, "2026-11-10", { sha256: "ab".repeat(32), at: "update-file", family: "beken",
      device: "sonoff-s61", model: "S61" });
    assert.match((await alertLines(bindings.DB, "2026-11-11", LIMITS)).join("\n"),
      /^A partition table was refused on the Sonoff S61 \(model S61\).*: 1 report, .* read from Sonoff's update file\./);
  });

// A kind no status will ever make converted: a real one not converted yet
// would be told once it is, and fail this test for a change it never made.
const UNCONVERTED = "sonoff-never-converted";

test("a table refused on a kind the tool does not convert, by the maintainer, or held for review is not told",
  async () => {
    assert.ok(!schema.convertedKinds.includes(UNCONVERTED));
    const bindings = env();
    await refused(bindings, "2026-11-09", { device: UNCONVERTED, model: "NEVER" });
    await refused(bindings, "2026-11-09", { tag: "dev" });
    await refused(bindings, "2026-11-09", { held: "words no run of the tool's would write" });
    assert.deepEqual(await alertLines(bindings.DB, TODAY, LIMITS), []);
  });

// A run's report refused for its network's security, kept as the API keeps
// one, on `day`.
let wifiRuns = 0;
async function wifiRefused(bindings, day, { chip = "esp32c3", firmware = "tasmota", security = "wpa3-only",
  refused = true, held = null, ...changes } = {}) {
  wifiRuns += 1;
  const made = { ...REFUSED, table_refused: null, ...changes, firmware, id: `f${wifiRuns.toString(16).padStart(15, "0")}`,
    home_wifi: { security, chip, refused } };
  await bindings.DB.batch(writes(bindings.DB, made, null, day, held));
}

test("runs refused for their Wi-Fi's security are told the night after, counted by chip, firmware and security",
  async () => {
    const bindings = env();
    await wifiRefused(bindings, "2026-11-09");
    await wifiRefused(bindings, "2026-11-09");
    await wifiRefused(bindings, "2026-11-09", { chip: "bk7238", firmware: "openbeken", family: "beken",
      device: "sonoff-s61", model: "S61" });
    await wifiRefused(bindings, "2026-11-09", { chip: "esp8266", firmware: "tasmota", security: "wpa2-pmf",
      family: "esp8266", device: "sonoff-s20", model: "S20" });
    await wifiRefused(bindings, "2026-11-09", { refused: false, firmware: "esphome" });   // joined, not refused
    await wifiRefused(bindings, "2026-11-09", { tag: "dev" });
    await wifiRefused(bindings, "2026-11-09", { held: "words no run of the tool's would write" });
    await wifiRefused(bindings, "2026-11-08");
    assert.deepEqual(await alertLines(bindings.DB, TODAY, LIMITS), ["4 runs were refused on 2026-11-09 for their "
      + "Wi-Fi's security: 2 on the esp32c3 to tasmota (wpa3-only), 1 on the bk7238 to openbeken (wpa3-only), 1 on "
      + "the esp8266 to tasmota (wpa2-pmf). Each firmware that cannot join a network asking it, or is not known to, "
      + "is in tools/autoflash/wifi_security.py (JOINS); a test on a real device can settle one not known."]);
    assert.deepEqual(await alertLines(bindings.DB, "2026-11-11", LIMITS), [], "none yesterday");
  });

// A run's report of an ESP8266 boot.bin, kept as the API keeps one, on `day`.
let bootRuns = 0;
async function bootReported(bindings, day, { sha256 = "cd".repeat(32), version = "1.6", reason = "unlisted",
  held = null, ...changes } = {}) {
  bootRuns += 1;
  const made = { ...REFUSED, table_refused: null, family: "esp8266", device: "sonoff-s20", model: "S20", ...changes,
    id: `b${bootRuns.toString(16).padStart(15, "0")}`,
    esp8266_boot: { version, sha256, plan: "option-a", reason } };
  await bindings.DB.batch(writes(bindings.DB, made, null, day, held));
}

test("an ESP8266 boot.bin the probe was not run on is told the night after it is first reported", async () => {
  const bindings = env();
  await bootReported(bindings, "2026-11-09");
  await bootReported(bindings, "2026-11-09");
  await bootReported(bindings, "2026-11-09", { sha256: "ef".repeat(32), reason: "probed" });   // a listed one
  await bootReported(bindings, "2026-11-09", { sha256: "12".repeat(32), tag: "dev" });
  await bootReported(bindings, "2026-11-09", { sha256: "34".repeat(32), held: "words no run of the tool's would write" });
  assert.deepEqual(await alertLines(bindings.DB, TODAY, LIMITS), ["An ESP8266 boot.bin the probe was not run on was "
    + `first reported on 2026-11-09: version 1.6, its SHA-256 ${"cd".repeat(32)}, 2 reports. Its devices stay on `
    + "option A until it is tried in the emulator and listed in PROBE_TESTED (tools/espressif/esp8266_boot.py)."]);
  await bootReported(bindings, "2026-11-10");
  assert.deepEqual(await alertLines(bindings.DB, "2026-11-11", LIMITS), [], "told once");
});

test("an ESP8266 boot.bin left on option A for any reason the probe gave no answer is told", async () => {
  // A listed boot.bin is told again where it fell back, or met a parameter
  // or layout the probe was not run on: each worth trying in the emulator.
  const bindings = env();
  await bootReported(bindings, "2026-11-09", { sha256: "ab".repeat(32), version: "1.7(5d6f877)", reason: "fell-back" });
  await bootReported(bindings, "2026-11-09", { sha256: "ab".repeat(32), version: "1.7(5d6f877)", reason: "probed" });
  await bootReported(bindings, "2026-11-09", { sha256: "ab".repeat(32), version: "1.7(5d6f877)",
    reason: "parameter" });
  await bootReported(bindings, "2026-11-09", { sha256: "ef".repeat(32), version: "1.5", reason: "layout" });
  assert.deepEqual(await alertLines(bindings.DB, TODAY, LIMITS), [
    `An ESP8266 boot.bin that fell back to user1, its high link not loaded, was first reported on 2026-11-09: `
      + `version 1.7(5d6f877), its SHA-256 ${"ab".repeat(32)}, 1 report. Its devices stay on option A until it is `
      + "tried in the emulator and listed in PROBE_TESTED (tools/espressif/esp8266_boot.py).",
    `An ESP8266 boot.bin with a boot parameter not of its own version was first reported on 2026-11-09: version `
      + `1.7(5d6f877), its SHA-256 ${"ab".repeat(32)}, 1 report. Its devices stay on option A until it is tried in `
      + "the emulator and listed in PROBE_TESTED (tools/espressif/esp8266_boot.py).",
    `An ESP8266 boot.bin on a flash not laid out as the probe was run on was first reported on 2026-11-09: version `
      + `1.5, its SHA-256 ${"ef".repeat(32)}, 1 report. Its devices stay on option A until it is tried in the `
      + "emulator and listed in PROBE_TESTED (tools/espressif/esp8266_boot.py).",
  ]);
  // Every reason the report may give but the probe's own, worded.
  const reasons = schema.properties.esp8266_boot.properties.reason.enum;
  assert.deepEqual(Object.keys(BOOT_LEFT).sort(), reasons.filter((reason) => reason && reason !== "probed").sort());
});

// A run's report of how an ESP8266 took Tasmota on, kept as the API keeps one, on `day`.
let liteRuns = 0;
async function tasmotaReported(bindings, day, { route = "via-lite", reason = "outgrown", room = -4096, held = null,
  ...changes } = {}) {
  liteRuns += 1;
  const made = { ...REFUSED, table_refused: null, family: "esp8266", device: "sonoff-s20", model: "S20", ...changes,
    id: `t${liteRuns.toString(16).padStart(15, "0")}`, esp8266_tasmota: { route, reason, room } };
  await bindings.DB.batch(writes(bindings.DB, made, null, day, held));
}

test("ESP8266 runs taking Tasmota through lite are told the night after each way is first reported", async () => {
  const bindings = env();
  await tasmotaReported(bindings, "2026-11-09");
  await tasmotaReported(bindings, "2026-11-09");
  await tasmotaReported(bindings, "2026-11-09", { reason: "option-a", room: 40960 });
  await tasmotaReported(bindings, "2026-11-09", { route: "direct", reason: "fits", room: 40960 });   // not told
  await tasmotaReported(bindings, "2026-11-09", { room: -8192, tag: "dev" });
  await tasmotaReported(bindings, "2026-11-09", { room: -12288, held: "words no run of the tool's would write" });
  assert.deepEqual(await alertLines(bindings.DB, TODAY, LIMITS), [
    "2 ESP8266 runs took official Tasmota through lite, first reported on 2026-11-09, the full build ending 4,096 "
      + "bytes past the installer's high link: the full build ending past the installer's high link. Every run from "
      + "the high link goes so until the link is placed lower (firmware/helper/esp8266/build.sh places it) or the "
      + "installer is made smaller.",
    "1 ESP8266 run took official Tasmota through lite, first reported on 2026-11-09, the full build ending 40,960 "
      + "bytes in front of the installer's high link: their installer left on option A by their boot.bin, which is "
      + "named in a line of its own only the night after it is first reported.",
  ]);
  await tasmotaReported(bindings, "2026-11-10");
  assert.deepEqual(await alertLines(bindings.DB, "2026-11-11", LIMITS), [], "told once");
  // Every reason the report may give for going through lite, worded.
  const reasons = schema.properties.esp8266_tasmota.properties.reason.enum;
  assert.deepEqual(Object.keys(VIA_LITE).sort(), reasons.filter((reason) => reason !== "fits").sort());
});

// A run's report of the update an ESP8266's Tasmota was to fetch, kept as the API keeps one, on `day`.
let ownUpdates = 0;
async function ownUpdateReported(bindings, day, { step = "L2", refused = 0, never_fetched = 0, held = null,
  ...changes } = {}) {
  ownUpdates += 1;
  const made = { ...REFUSED, table_refused: null, family: "esp8266", device: "sonoff-s20", model: "S20", ...changes,
    id: `u${ownUpdates.toString(16).padStart(15, "0")}`, esp8266_update: { step, refused, never_fetched } };
  await bindings.DB.batch(writes(bindings.DB, made, null, day, held));
}

test("an ESP8266's update refused or never fetched is told the night after it is first reported", async () => {
  const bindings = env();
  const day = "2026-11-09";
  await ownUpdateReported(bindings, day);   // taken: not told
  await ownUpdateReported(bindings, day, { refused: 2 });
  await ownUpdateReported(bindings, day, { refused: 1 });
  await ownUpdateReported(bindings, day, { step: "W2", never_fetched: 1 });
  await ownUpdateReported(bindings, day, { step: "W2", refused: 1, tag: "dev" });
  await ownUpdateReported(bindings, day, { step: "W2", refused: 1, held: "words no run of the tool's would write" });
  const tool = REFUSED.tool;
  assert.deepEqual(await alertLines(bindings.DB, TODAY, LIMITS), [
    `An update an ESP8266's Tasmota was to fetch from the computer (the installer, on the way back to Sonoff's `
      + `firmware) was refused, first reported with ${tool} on ${day}: 2 runs. What came was not what was sent, by `
      + "its MD5: spoilt on its way, most likely, or the computer's server is at fault. Tasmota keeps running and is "
      + "sent it again.",
    `An update an ESP8266's Tasmota was to fetch from the computer (the full build for Tasmota lite) was never `
      + `fetched, first reported with ${tool} on ${day}: 1 run. The device did not reach the computer: a firewall, a `
      + "guest network or client isolation. The run stops, as nothing unchecked is sent instead "
      + "(tools/autoflash/routes/esp8266/own_update.py).",
  ]);
  await ownUpdateReported(bindings, "2026-11-10", { refused: 1 });
  assert.deepEqual(await alertLines(bindings.DB, "2026-11-11", LIMITS), [], "told once a release");
  await ownUpdateReported(bindings, "2026-11-10", { refused: 1, tool: "99.0.0" });
  assert.equal((await alertLines(bindings.DB, "2026-11-11", LIMITS)).length, 1, "another release's is told");
  // Every step the report may name, worded.
  assert.deepEqual(Object.keys(OWN_UPDATE), schema.properties.esp8266_update.properties.step.enum);
});

// A product model seen on `day` in each place the API keeps one: a readout's
// key, a run's report, a readout's report, an address's devices, a device
// asked of; from the sender `by` (a readout's, a device's or an address's).
const READOUT_SAMPLE = JSON.parse(readFileSync(new URL("./fixtures/reports.json", import.meta.url), "utf8"))
  .readoutValid[0];

// A readout's report of a device found on the reader, kept as the API keeps one, on `day`.
let putBacks = 0;
async function putBackReported(bindings, day, put_back, { held = null, ...changes } = {}) {
  putBacks += 1;
  const made = { ...READOUT_SAMPLE, ...changes, id: `b${putBacks.toString(16).padStart(15, "0")}`, put_back };
  await bindings.DB.batch(writes(bindings.DB, made, null, day, held));
}

test("devices found on a readout's reader are told the night after, counted by how they were put back", async () => {
  const bindings = env();
  const day = "2026-11-09";
  await putBackReported(bindings, day, { source: "backup", outcome: "back" });
  assert.deepEqual(await alertLines(bindings.DB, TODAY, LIMITS), [
    "1 readout on 2026-11-09 found a Beken device on the reader that one stopped part way had left in place of "
      + "Sonoff's firmware: 1 back online (from their computer's backup). One still on the reader is put back by its "
      + "next readout, where its firmware can be had (tools/autoflash/readout_beken.py, put_back)."]);
  await putBackReported(bindings, day, { source: "backup", outcome: "back" });
  await putBackReported(bindings, day, { source: "public-copy", outcome: "still-on-reader" });
  await putBackReported(bindings, day, { source: null, outcome: "none-found" });
  await putBackReported(bindings, day, null);   // not found on it: not told
  await putBackReported(bindings, "2026-11-08", { source: "offered", outcome: "back" });   // told the night before
  await putBackReported(bindings, day, { source: "offered", outcome: "back" }, { tag: "dev" });
  await putBackReported(bindings, day, { source: "offered", outcome: "back" }, { held: "words no report would hold" });
  const [line, ...more] = await alertLines(bindings.DB, TODAY, LIMITS);
  assert.match(line, /^4 readouts on 2026-11-09 found /);
  assert.ok(line.includes(": 2 back online (from their computer's backup); 1 still on the reader, none of its firmware "
    + "found; 1 still on the reader (from the public copy, the last resort). "), line);
  assert.deepEqual(more, []);
  assert.deepEqual(await alertLines(bindings.DB, "2026-11-11", LIMITS), []);
  // Every word the report may give, worded.
  const { source, outcome } = schema.readout.properties.put_back.properties;
  assert.deepEqual(Object.keys(PUT_BACK_FROM), source.enum.filter((word) => word !== null));
  assert.deepEqual(Object.keys(PUT_BACK_ENDED), outcome.enum);
});

// A report of an S20 turned down for its Sonoff version, a readout's or a
// run's, kept as the API keeps one, on `day`.
let turnedDown = 0;
async function tooOldReported(bindings, day, too_old, { sample = READOUT_SAMPLE, held = null, ...changes } = {}) {
  turnedDown += 1;
  const made = { ...sample, table_refused: null, family: "esp8266", device: "sonoff-s20", model: "S20", stock_version: "2.6.0",
    ...changes, id: `d${turnedDown.toString(16).padStart(15, "0")}`, too_old };
  await bindings.DB.batch(writes(bindings.DB, made, null, day, held));
}

test("a Sonoff version turned down as too old is told the night after it is first reported, by what eWeLink offers",
  async () => {
    const bindings = env();
    const day = "2026-11-09";
    await tooOldReported(bindings, day, "offered");
    await tooOldReported(bindings, day, "offered", { sample: REFUSED });   // a run's, counted with it
    await tooOldReported(bindings, day, "not-offered", { stock_version: "1.6.0" });
    await tooOldReported(bindings, day, "not-said", { sample: REFUSED, stock_version: "3.3.0" });
    await tooOldReported(bindings, day, null);   // not turned down: not told
    await tooOldReported(bindings, day, "offered", { stock_version: "2.9.0", tag: "dev" });
    await tooOldReported(bindings, day, "offered", { stock_version: "2.9.0", held: "words no report would hold" });
    const says = (version, n) => `Sonoff's firmware ${version} on the Sonoff S20 was turned down as too old for the `
      + `tool to read, first reported on 2026-11-09: ${n}. `;
    assert.deepEqual(await alertLines(bindings.DB, TODAY, LIMITS), [
      `${says("1.6.0", "1 report")}eWeLink offers none it reads, so owners can go no further until the tool reads that `
        + "version's own record (docs/espressif-research.md, Sonoff's earlier record).",
      `${says("2.6.0", "2 reports")}eWeLink offers one it reads, so owners are told to update first.`,
      `${says("3.3.0", "1 report")}eWeLink did not say what it offers, so owners are told to update first.`,
    ]);
    await tooOldReported(bindings, "2026-11-10", "offered", { sample: REFUSED });
    assert.deepEqual(await alertLines(bindings.DB, "2026-11-11", LIMITS), [], "told once, a run's after a readout's too");
    // Every word the report may give, worded.
    for (const { too_old: { enum: words } } of [schema.properties, schema.readout.properties]) {
      assert.deepEqual(Object.keys(TOO_OLD), words.filter((word) => word !== null));
    }
  });

test("a flash turned down for its size map is told the night after it is first reported, by kind", async () => {
  const bindings = env();
  const day = "2026-11-09";
  const reported = (on, flash_size_map, changes = {}) => tooOldReported(bindings, on, null, { flash_size_map, ...changes });
  await reported(day, 4);
  await reported(day, 4, { sample: REFUSED });   // a run's, counted with it
  await reported(day, 0, { device: "sonoff-dualr2" });
  await reported(day, null);   // not turned down: not told
  await reported(day, 6, { tag: "dev" });
  await reported(day, 6, { held: "words no report would hold" });
  const says = (device, map, n) => `A ${device} was turned down as its flash is laid out by size map ${map}, not its `
    + `kind's, first reported on 2026-11-09: ${n}. Its owners can go no further until the kind, or one beside it, is `
    + "given that layout (tools/autoflash/routes/esp8266/images.py, LAYOUTS).";
  assert.deepEqual(await alertLines(bindings.DB, TODAY, LIMITS),
    [says("Sonoff Dual R2", 0, "1 report"), says("Sonoff S20", 4, "2 reports")]);
  await reported("2026-11-10", 4);
  assert.deepEqual(await alertLines(bindings.DB, "2026-11-11", LIMITS), [], "told once");
});

test("settings kept in another form than the kind's are told the night after it is first reported", async () => {
  const bindings = env();
  const day = "2026-11-09";
  const reported = (on, settings_kept, changes = {}) => tooOldReported(bindings, on, null, { settings_kept, ...changes });
  await reported(day, "record");
  await reported(day, "record", { sample: REFUSED });   // a run's, counted with it
  await reported(day, "stores", { device: "sonoff-dualr2", stock_version: "3.5.0" });
  await reported(day, null);   // not turned down: not told
  await reported(day, "stores", { tag: "dev" });
  await reported(day, "stores", { held: "words no report would hold" });
  const says = (device, version, kept, n) => `A ${device} was turned down as its Sonoff firmware, ${version}, keeps its `
    + `settings in ${SETTINGS_KEPT[kept]} (tools/autoflash/kinds.py, sonoff_keeps), first reported on 2026-11-09: ${n}.`;
  assert.deepEqual(await alertLines(bindings.DB, TODAY, LIMITS),
    [says("Sonoff Dual R2", "3.5.0", "stores", "1 report"), says("Sonoff S20", "2.6.0", "record", "2 reports")]);
  await reported("2026-11-10", "record");
  assert.deepEqual(await alertLines(bindings.DB, "2026-11-11", LIMITS), [], "told once");
  // Every word the report may give, worded.
  for (const { settings_kept: { enum: words } } of [schema.properties, schema.readout.properties]) {
    assert.deepEqual(Object.keys(SETTINGS_KEPT), words.filter((word) => word !== null));
  }
});

test("inching and interlock that could not be told are told the night after, by device and Sonoff version", async () => {
  const bindings = env();
  const day = "2026-11-09";
  const reported = (on, inching, changes = {}) => tooOldReported(bindings, on, null, { sample: REFUSED,
    device: "sonoff-4chr3", stock_version: "3.7.6", inching, ...changes });
  const ends = " A version that keeps coming up may keep them another way than the tool reads "
    + "(tools/autoflash/inching.py, FORMS); one not read may also be a move between Tasmota and ESPHome, where the one "
    + "it left did not say.";
  await reported(day, "not read");
  assert.deepEqual(await alertLines(bindings.DB, TODAY, LIMITS), [
    "1 run on 2026-11-09 could not tell what inching, or interlock, there was to carry across: 1 on the "
      + `${schema.deviceNames["sonoff-4chr3"]}, Sonoff's firmware 3.7.6 (not read).${ends}`]);
  await reported(day, "not understood");
  await reported(day, "not understood");
  await reported(day, "not understood", { stock_version: "3.8.2" });
  await reported(day, "not read", { family: "espressif", device: "sonoff-s60", stock_version: "1.2.0" });   // an ESP32's too
  await reported(day, "not read", { device: null, stock_version: null });
  // What was carried, or knowingly not, had none, or came from an earlier tool: not told.
  await reported(day, "carried", { interlock: "carried" });
  await reported(day, "not all carried", { interlock: "not carried" });
  await reported(day, null, { interlock: "not carried" });
  await reported(day, undefined);
  await reported("2026-11-08", "not read");   // told the night before
  await reported(TODAY, "not read");   // to be told the night after
  await reported(day, "not read", { tag: "dev" });
  await reported(day, "not read", { held: "words no report would hold" });
  assert.deepEqual(await alertLines(bindings.DB, TODAY, LIMITS), [
    "6 runs on 2026-11-09 could not tell what inching, or interlock, there was to carry across: "
      + `2 on the ${schema.deviceNames["sonoff-4chr3"]}, Sonoff's firmware 3.7.6 (read and not understood); `
      + "1 on the device of a kind not known, Sonoff's firmware of a version not known (not read); "
      + `1 on the ${schema.deviceNames["sonoff-4chr3"]}, Sonoff's firmware 3.7.6 (not read); `
      + `1 on the ${schema.deviceNames["sonoff-4chr3"]}, Sonoff's firmware 3.8.2 (read and not understood); `
      + `1 on the ${schema.deviceNames["sonoff-s60"]}, Sonoff's firmware 1.2.0 (not read).${ends}`]);
  // Told each night there is one, though the same was told before.
  assert.deepEqual(await alertLines(bindings.DB, "2026-11-11", LIMITS), [
    "1 run on 2026-11-10 could not tell what inching, or interlock, there was to carry across: 1 on the "
      + `${schema.deviceNames["sonoff-4chr3"]}, Sonoff's firmware 3.7.6 (not read).${ends}`]);
  assert.deepEqual(await alertLines(bindings.DB, "2026-11-12", LIMITS), []);
  // Each a word the report may give; the rest of them carried some, or knowingly none.
  const words = schema.properties.inching.enum.filter((word) => word !== null);
  assert.deepEqual(words.filter((word) => !(word in INCHING_UNREAD)), ["carried", "not all carried"]);
  assert.ok(Object.keys(INCHING_UNREAD).every((word) => words.includes(word)));
});

test("runs that had not a device's settings as they were are told the night after, by device and why", async () => {
  const bindings = env();
  const day = "2026-11-09";
  const reported = (on, settings, changes = {}) => tooOldReported(bindings, on, null, { sample: REFUSED,
    device: "sonoff-4chr3", inching: "carried", settings_read: settings, ...changes });
  const said = (runs, from) => `${runs} on 2026-11-09 did not have Sonoff's settings as they were, to carry inching, `
    + `interlock or a motor's setup across: ${from}. Expected now and then, of a device an earlier release left part way, `
    + "or one found on Tasmota's safeboot; many may mean that the tool takes settings still there for written over "
    + "(tools/autoflash/sonoff_kept.py, hold), and one not understood that a version keeps a motor's another way "
    + "(tools/autoflash/motor.py, sonoff_settings).";
  await reported(day, "earlier backup");
  assert.deepEqual(await alertLines(bindings.DB, TODAY, LIMITS), [
    said("1 run", `1 on the ${schema.deviceNames["sonoff-4chr3"]} (an earlier backup's)`)]);
  await reported(day, "earlier backup");
  await reported(day, "none", { family: "espressif", device: "sonoff-dualr3" });
  await reported(day, "not understood", { family: "espressif", device: "sonoff-dualr3" });
  await reported(day, "earlier backup", { device: null });
  // As the device had them: read off it, in the backup just taken, or in its record; none to carry; or an earlier tool's.
  const others = schema.properties.settings_read.enum.filter((word) => !(word in OLDER_SETTINGS));
  assert.deepEqual(others, ["device", "backup", "record", null]);
  for (const other of [...others, undefined]) {
    await reported(day, other);
  }
  await reported("2026-11-08", "none");   // told the night before
  await reported(TODAY, "none");   // to be told the night after
  await reported(day, "none", { tag: "dev" });
  await reported(day, "none", { held: "words no report would hold" });
  assert.deepEqual(await alertLines(bindings.DB, TODAY, LIMITS), [
    said("5 runs", `2 on the ${schema.deviceNames["sonoff-4chr3"]} (an earlier backup's); 1 on the device of a kind not `
      + `known (an earlier backup's); 1 on the ${schema.deviceNames["sonoff-dualr3"]} (none); `
      + `1 on the ${schema.deviceNames["sonoff-dualr3"]} (a motor's read and not understood)`)]);
  assert.ok(Object.keys(OLDER_SETTINGS).every((word) => schema.properties.settings_read.enum.includes(word)));
});

let sightings = 0;
const SEEN_IN = {
  readout: (bindings, day, model, by, { review = "pending" }) => bindings.DB.db.prepare(`INSERT INTO readouts (id,
    key, stage, sender, fingerprint, bytes, object, received, review) VALUES (?1, ?2, 'first', ?3, 'f', 1, 'x', ?4,
    ?5)`).run(`s-${sightings}`, `${model}|SN-${model}-01|1.0.0`, by, `${day}T12:00:00Z`, review),
  report: (bindings, day, model, by) => bindings.DB.batch(writes(bindings.DB,
    { ...REFUSED, table_refused: null, model, tag: "user", id: `e${sightings.toString(16).padStart(15, "0")}` }, by,
    day)),
  readoutReport: (bindings, day, model, by) => bindings.DB.batch(writes(bindings.DB, { ...READOUT_SAMPLE, model,
    stock_model: `SN-${model}-02`, id: `d${sightings.toString(16).padStart(15, "0")}` }, by, day)),
  subscriber: (bindings, day, model, by) => bindings.DB.db.prepare(`INSERT INTO subscriber_devices (who, model,
    stock_model, first_seen, last_seen) VALUES (?1, ?2, ?3, ?4, ?4)`)
    .run(by, model, `SN-${model}-03`, `${day}T08:00:00.000Z`),
  wanted: (bindings, day, model, by) => bindings.DB.db.prepare(`INSERT INTO wanted_devices (device_hash, model,
    first_day, last_day, asks) VALUES (?1, ?2, ?3, ?3, 1)`).run(by, model, day),
};
async function seen(bindings, where, day, model, { by = null, ...more } = {}) {
  sightings += 1;
  await SEEN_IN[where](bindings, day, model, by ?? `by-${sightings}`, more);
}
const seenByTwo = async (...args) => {
  await seen(...args);
  await seen(...args);
};

// Where a sender names its own device by a hash it chooses: these never make a model count.
const CHOSEN = ["report", "readoutReport", "wanted"];

test("a product model no page names is told the night after a second readout's sender or address shows it, never "
  + "again", async () => {
    for (const where of ["readout", "subscriber"]) {
      const bindings = env();
      // A kind's (in lower case too), a listed device's, and one that is no product's name are known.
      for (const model of ["S60TPF", "s61stpf", schema.knownProducts.names[0], "SONOFF"]) {
        await seenByTwo(bindings, where, "2026-11-09", model);
      }
      await seen(bindings, where, "2026-11-08", "XYZ-1");
      assert.deepEqual(await alertLines(bindings.DB, "2026-11-09", LIMITS), [], `${where}: one sender`);
      await seen(bindings, where, "2026-11-09", "XYZ-1");
      const lines = await alertLines(bindings.DB, TODAY, LIMITS);
      assert.equal(lines.length, 1, where);
      assert.match(lines[0], new RegExp("^A product model the project has no page for was first counted as seen on "
        + "2026-11-09: XYZ-1( \\(SN-XYZ-1-0\\d\\))?\\. Run python3 tools/repo/readouts\\.py unlisted for every one "
        + "still without"), where);
      await seen(bindings, where, TODAY, "XYZ-1");
      assert.deepEqual(await alertLines(bindings.DB, "2026-11-11", LIMITS), [], `${where}: told once`);
    }
  });

test("one sender of each kind is not enough, and devices reporting or asked of never count, however many",
  async () => {
    const bindings = env();
    // One readout's sender and one address; a device is a hash its sender chooses.
    for (const where of Object.keys(SEEN_IN)) {
      await seen(bindings, where, "2026-11-09", "XYZ-1", { by: "one" });
    }
    for (const where of CHOSEN) {
      await seenByTwo(bindings, where, "2026-11-09", "XYZ-1");
    }
    assert.deepEqual(await alertLines(bindings.DB, TODAY, LIMITS), []);
    await seen(bindings, "readout", "2026-11-09", "XYZ-1", { by: "two" });
    assert.equal((await alertLines(bindings.DB, TODAY, LIMITS)).length, 1);
  });

test("a readout that passed review is enough alone, and a rejected one counts for nothing", async () => {
  const bindings = env();
  await seenByTwo(bindings, "readout", "2026-11-09", "XYZ-1", { review: "rejected" });
  await seen(bindings, "readout", "2026-11-09", "XYZ-1");
  await seen(bindings, "readout", "2026-11-09", "XYZ-2", { review: "approved" });
  const [line, ...more] = await alertLines(bindings.DB, TODAY, LIMITS);
  assert.match(line, /^A product model .* on 2026-11-09: XYZ-2 \(SN-XYZ-2-01\)\. /);
  assert.deepEqual(more, []);
});

test("a product model counted as seen before yesterday is not told, wherever it was seen", async () => {
  const bindings = env();
  await seenByTwo(bindings, "subscriber", "2026-11-08", "XYZ-1");
  await seenByTwo(bindings, "readout", "2026-11-09", "XYZ-1");
  await seenByTwo(bindings, "subscriber", "2026-11-09", "xyz-1");
  assert.deepEqual(await alertLines(bindings.DB, TODAY, LIMITS), []);
});

test("product models first counted the same day are one line, with their firmware models, named up to "
  + "PRODUCTS_NAMED", async () => {
  const bindings = env();
  await seenByTwo(bindings, "readout", "2026-11-09", "ABC-1");
  await seen(bindings, "subscriber", "2026-11-09", "ABC-1");
  await seenByTwo(bindings, "subscriber", "2026-11-09", "ABC-2");
  const [line] = await alertLines(bindings.DB, TODAY, LIMITS);
  assert.match(line, /^2 product models the project has no page for were first counted as seen on 2026-11-09: ABC-1 \(SN-ABC-1-01, SN-ABC-1-03\), ABC-2 \(SN-ABC-2-03\)\. /);
  for (let n = 0; n < PRODUCTS_NAMED; n += 1) {
    await seenByTwo(bindings, "readout", "2026-11-09", `MANY-${n}`);
  }
  const [many] = await alertLines(bindings.DB, TODAY, LIMITS);
  assert.match(many, new RegExp(`^${PRODUCTS_NAMED + 2} product models .*, and more\\. `));
  assert.equal(many.match(/(?<=: |, )(ABC|MANY)-\d+/g).length, PRODUCTS_NAMED);
});

test("the Worker knows a product model as tools/repo/listed_devices.py does, each pattern matched whole", () => {
  for (const name of schema.knownProducts.names) {
    assert.ok(isKnownProduct(name), name);
    assert.ok(isKnownProduct(` ${name.toLowerCase()} `), name);
  }
  for (const known of ["S60TPG", "S61STPB", "DUALR3LITE", "NSPANEL-EU", "M5-2C-86", "BASIC-1GS", "S20"]) {
    assert.ok(isKnownProduct(known), known);
  }
  for (const unknown of ["S60TPFX", "XS20", "S60TP", "DUALR3LITEX", "M5-2C-", "BASIC-1GSP", "XYZ-1"]) {
    assert.ok(!isKnownProduct(unknown), unknown);
  }
});
