// The maintainer's email from the nightly job (nightly.js), when something
// needs looking at: yesterday's limit for everyone reached - of readouts, by
// count or by bytes, of reports, or of addresses given - or the store of
// readouts past STORE_WARN of its limit, the night it passes it. Counts only:
// never a report, a readout, an address or anything of a sender. Sent with the
// Worker's EMAIL binding (Cloudflare Email Service) to ALERTS_RECIPIENT_EMAIL, a secret set
// by tools/repo/cloudflare_settings.py apply from the maintainer's Email
// Routing destination; with either missing, nothing is sent. Yesterday's
// emails that failed to send are a line too (mail.js), but for those to an
// address on the suppression list, which are expected now and then. And a
// list of hosts' and VPNs' networks gone untaken a week, or taken far longer
// than the one kept (networks.js). And the tool's downloads gone unread from
// GitHub for DOWNLOADS_STALE_NIGHTS nights in a row, with why each night
// (downloads.js) - and the token recommended only where its rate limit was why.
// And offers taken as right whose files the cloud has not given
// OFFER_FETCH_ALERT_DAYS after, and each as many days after (offered.js).
// And each partition table the tool refused on a kind it converts
// (report-schema.json's convertedKinds), told the night after it is first
// refused there, with the models and how many reports: a model's published
// table may be wrong, or a new batch laid out otherwise, and its owners stop
// before anything is written. A table's hash is the same on every device of
// a model and firmware: nothing of a sender. And yesterday's runs refused
// for their home network's security (WPA3 alone, or protected management
// frames required), by chip, firmware and security: how many are held back by
// an entry of tools/autoflash/wifi_security.py JOINS that is not known, or
// no. And each ESP8266 boot.bin left on option A for a reason the probe gave
// no answer to (not run on it, a parameter or layout it was not run on, or a
// fall back to user1), first reported so yesterday: one to try in the
// emulator next. And each way ESP8266 runs took official Tasmota
// through lite, first reported yesterday: a full build outgrowing the
// installer's high link before every run goes that way. And yesterday's Beken
// devices found on a stopped readout's reader, by how they were put back on
// Sonoff's firmware. And each Sonoff version too old for the tool to read a
// device was turned down on, first reported yesterday. And each size map that
// an ESP8266's flash was turned down for, not being its kind's, first reported
// yesterday. And each form an ESP8266's Sonoff firmware was found to keep its
// settings in and turned down for, not being its kind's, first reported
// yesterday. And yesterday's runs that could not read, or did not understand,
// the inching and interlock to carry across, by device and Sonoff version. And
// yesterday's runs that had only older ones to carry, or none, by device and
// why. And each product
// model the project has no page for (report-schema.json's knownProducts),
// first counted as seen yesterday in readouts, reports, addresses' devices or
// devices asked of: it wants listing.
import { read } from "./counters.js";
import { DOWNLOADS_STALE_NIGHTS, TOKEN_FIX } from "./downloads.js";
import { SUPPRESSED, failedOn, sendMail } from "./mail.js";
import { LIST_JUMP, LIST_STALE_DAYS } from "./networks.js";
import { OFFER_FETCH_ALERT_DAYS, OFFER_FETCHES_DAILY, OFFER_RETRY_DAYS, unfetched } from "./offered.js";
import schema from "./report-schema.json" with { type: "json" };

export const STORE_WARN = 0.75;

const DAY = 86_400_000;
const dayBefore = (day) => new Date(Date.parse(`${day}T00:00:00Z`) - DAY).toISOString().slice(0, 10);
const megabytes = (bytes) => `${Math.round(bytes / 1024 / 1024)} MB`;
const daysBetween = (from, to) => Math.round((Date.parse(`${to}T00:00:00Z`) - Date.parse(`${from}T00:00:00Z`)) / DAY);
// Offers named in that line at most.
const OFFERS_NAMED = 5;
// Product models named in that line at most.
export const PRODUCTS_NAMED = 10;

// What to say, as lines: [] when all is well. `limits` as index.js gives
// them (its scheduled()): DAILY_COUNT, DAILY_BYTES, TOTAL_BYTES, NOTIFY_DAILY,
// and REPORTS_DAILY.
export async function alertLines(db, today, limits) {
  const yesterday = dayBefore(today);
  const lines = [];
  const readouts = await read(db, `readouts:${yesterday}`);
  if (readouts.count >= limits.DAILY_COUNT || readouts.bytes >= limits.DAILY_BYTES) {
    lines.push(`The day's limit of readouts was reached on ${yesterday}: ${readouts.count} of ${limits.DAILY_COUNT}, `
      + `${megabytes(readouts.bytes)} of ${megabytes(limits.DAILY_BYTES)}.`);
  }
  const reports = await read(db, `reports:${yesterday}`);
  if (reports.count >= limits.REPORTS_DAILY) {
    lines.push(`The day's limit of reports was reached on ${yesterday}: ${reports.count} of ${limits.REPORTS_DAILY}.`);
  }
  const notify = await read(db, `notify:${yesterday}`);
  if (notify.count >= limits.NOTIFY_DAILY) {
    lines.push(`The day's limit of addresses given was reached on ${yesterday}: `
      + `${notify.count} of ${limits.NOTIFY_DAILY}.`);
  }
  const failed = Object.entries(await failedOn(db, yesterday)).filter(([code]) => code !== SUPPRESSED);
  if (failed.length) {
    lines.push(`Emails that could not be sent on ${yesterday}: `
      + `${failed.map(([code, n]) => `${n} ${code}`).join(", ")} (Cloudflare's Email Sending activity log has each).`);
  }
  const { results } = await db.prepare("SELECT day, bytes FROM store_days WHERE day IN (?, ?)")
    .bind(today, yesterday).all();
  const held = Object.fromEntries(results.map((row) => [row.day, row.bytes]));
  const warn = STORE_WARN * limits.TOTAL_BYTES;
  if ((held[today] ?? 0) >= warn && !((held[yesterday] ?? 0) >= warn)) {
    lines.push(`The store of readouts holds ${megabytes(held[today])} of ${megabytes(limits.TOTAL_BYTES)}, `
      + `past ${Math.round(STORE_WARN * 100)}% (.github/readouts.md says how to make room).`);
  }
  // A list of hosts' and VPNs' networks (networks.js) not taken for
  // LIST_STALE_DAYS, and each LIST_STALE_DAYS after: told weekly, not nightly.
  const { results: lists } = await db.prepare("SELECT name, taken, problem FROM network_lists WHERE problem IS NOT NULL")
    .all();
  for (const list of lists) {
    const days = Math.round((Date.parse(`${today}T00:00:00Z`) - Date.parse(`${list.taken}T00:00:00Z`)) / DAY);
    if (days >= LIST_STALE_DAYS && days % LIST_STALE_DAYS === 0) {
      lines.push(`The ${list.name} list of networks that count toward no agreement (website/api/networks.js) has `
        + `not been taken since ${list.taken}: ${list.problem}.`);
    }
  }
  const { results: grown } = await db.prepare(`SELECT name, previous, json_array_length(asns) AS now, added
    FROM network_lists WHERE taken = ?1 AND problem IS NULL AND previous > 0
    AND json_array_length(asns) > ?2 * previous`).bind(today, 1 + LIST_JUMP).all();
  for (const list of grown) {
    lines.push(`The ${list.name} list of networks that count toward no agreement (website/api/networks.js) grew `
      + `from ${list.previous} to ${list.now} today. Among those added: ${JSON.parse(list.added).map((asn) => `AS${asn}`)
        .join(", ")}. A home internet provider among them would cost its customers their vote.`);
  }
  // The tool's downloads not read for DOWNLOADS_STALE_NIGHTS nights, and each
  // DOWNLOADS_STALE_NIGHTS after: a night read keeps yesterday (downloads.js),
  // so the nights missed are counted from the last day kept - or, never read,
  // as if read the night before the first the job ran (store_days, written
  // each night before this).
  const { results: [downloads] } = await db.prepare(`SELECT (SELECT max(day) FROM download_days) AS last,
    (SELECT min(day) FROM store_days) AS first`).all();
  const since = downloads.last ?? (downloads.first && dayBefore(dayBefore(downloads.first)));
  const missed = since ? Math.round((Date.parse(`${yesterday}T00:00:00Z`) - Date.parse(`${since}T00:00:00Z`)) / DAY) : 0;
  if (missed >= DOWNLOADS_STALE_NIGHTS && missed % DOWNLOADS_STALE_NIGHTS === 0) {
    const { results: reasons } = await db.prepare(`SELECT problem, max(rate_limited) AS limited, count(*) AS n
      FROM download_misses WHERE day > ? AND day <= ? GROUP BY problem ORDER BY n DESC, problem`).bind(since, yesterday).all();
    const nights = (n) => `${n} ${n === 1 ? "night" : "nights"}`;
    const told = reasons.reduce((sum, row) => sum + row.n, 0);
    const why = [...reasons.map((row) => `${row.problem} (${nights(row.n)})`),
      // A night the job stopped before keeping why: its log may say.
      ...(told < missed ? [`no reason kept (${nights(missed - told)}; the Worker's logs may say)`] : [])].join("; ");
    lines.push((`GitHub has not given the tool's downloads for ${missed} nights in a row`
      + `${downloads.last ? `, the last kept for ${downloads.last}` : ", none ever"} (website/api/downloads.js). Why: ${why}. `
      + (reasons.some((row) => row.limited)
        ? `GitHub's rate limit for a request with no token is shared by every Worker on the same addresses. ${TOKEN_FIX}`
        : reasons.length ? "None was GitHub's rate limit, so a token would not help: look at what it said." : "")).trim());
  }
  // Offers taken as right whose files were not given: told OFFER_FETCH_ALERT_DAYS
  // after, and each as many days after, while any is missing.
  const missing = (await unfetched(db)).map((row) => ({ ...row, days: daysBetween(row.day, today) }))
    .filter((row) => row.days >= OFFER_FETCH_ALERT_DAYS);
  if (missing.some((row) => row.days % OFFER_FETCH_ALERT_DAYS === 0)) {
    lines.push(`The files of ${missing.length} ${missing.length === 1 ? "offer" : "offers"} taken as right have not `
      + `been fetched from the cloud ${OFFER_FETCH_ALERT_DAYS} or more days after: `
      + `${missing.slice(0, OFFERS_NAMED).map((row) => `${row.key} (offered ${row.offered}, ${row.days} days)`).join(", ")}`
      + `${missing.length > OFFERS_NAMED ? ", and more" : ""}. Each night tries again, ${OFFER_FETCHES_DAILY} files a `
      + `day at most, each link until ${OFFER_RETRY_DAYS} days after it first gave nothing, never one that gave `
      + "another file (website/api/offered.js). If eWeLink no longer gives a file by its link, set OFFERED_SEND to "
      + "\"files\" in website/api/wrangler.jsonc, and tools send the files again (.github/readouts.md).");
  }
  lines.push(...await refusedTableLines(db, yesterday));
  lines.push(...await wifiSecurityRefusalLines(db, yesterday));
  lines.push(...await bootLeftLines(db, yesterday));
  lines.push(...await viaLiteLines(db, yesterday));
  lines.push(...await ownUpdateLines(db, yesterday));
  lines.push(...await putBackLines(db, yesterday));
  lines.push(...await tooOldLines(db, yesterday));
  lines.push(...await flashSizeMapLines(db, yesterday));
  lines.push(...await settingsKeptLines(db, yesterday));
  lines.push(...await inchingUnreadLines(db, yesterday));
  lines.push(...await olderSettingsLines(db, yesterday));
  lines.push(...await unlistedProductLines(db, yesterday));
  return lines;
}

// Whether a product model is one the project knows: a kind's pattern matches
// it whole, or it is a name listed (tools/repo/listed_devices.py unlisted,
// which this agrees with), taken as the kinds' patterns are written: trimmed,
// upper case.
const KNOWN_PATTERNS = schema.knownProducts.patterns.map((pattern) => new RegExp(`^(?:${pattern})$`));
const KNOWN_NAMES = new Set(schema.knownProducts.names);
export const isKnownProduct = (model) => {
  const product = model.trim().toUpperCase();
  return KNOWN_NAMES.has(product) || KNOWN_PATTERNS.some((pattern) => pattern.test(product));
};

// The product models that first counted as seen `yesterday` - two readouts'
// senders or two addresses showed it, or a readout of it passed review
// (tools/repo/listed_devices.py SIGHTINGS, which report-schema.json carries;
// reports and devices asked of are only places it was seen) - that the
// project has no page for. Both runs read the rows as they are tonight, so a
// change made after its day is dated to the row's day, and some models are
// never told: a lone readout approved after the day it came in counts from
// that day in both runs. A model that stops counting and counts again later
// is told again: its rows went (a readout pending review after PENDING_DAYS,
// an address's devices on /forget) or the readouts it counted by were
// rejected. readouts.py unlisted lists every one still without a page,
// whenever it counted. Each name is held to MODEL or STOCK_MODEL (index.js)
// where it comes in, so none carries other text into the email.
async function unlistedProductLines(db, yesterday) {
  const sightings = schema.knownProducts.sightings;
  const before = new Set((await db.prepare(sightings).bind(dayBefore(yesterday)).all()).results
    .map((row) => row.model));
  const { results } = await db.prepare(sightings).bind(yesterday).all();
  const unlisted = results.filter((row) => !before.has(row.model) && !isKnownProduct(row.model));
  if (!unlisted.length) {
    return [];
  }
  const named = unlisted.slice(0, PRODUCTS_NAMED).map((row) => {
    const stock = (row.stock_models ?? "").split(",").filter((model) => model && model !== "-").sort();
    return `${row.model}${stock.length ? ` (${stock.join(", ")})` : ""}`;
  });
  return [`${unlisted.length === 1 ? "A product model" : `${unlisted.length} product models`} the project has no `
    + `page for ${unlisted.length === 1 ? "was" : "were"} first counted as seen on ${yesterday}: ${named.join(", ")}`
    + `${unlisted.length > PRODUCTS_NAMED ? ", and more" : ""}. Run python3 tools/repo/readouts.py unlisted for `
    + "every one still without, and list each (devices/README.md, Devices listed without a kind)."];
}

// Where a device's Sonoff firmware was put back from, and how that ended, each
// (tools/autoflash/readout_beken.py PUT_BACK_SOURCES and PUT_BACK_OUTCOMES) as
// the nightly email words it; a test holds them to the report's schema.
export const PUT_BACK_FROM = {
  "backup": "from their computer's backup",
  "kept-file": "from the file kept before the reader went in",
  "offered": "from eWeLink's offer now",
  "public-copy": "from the public copy, the last resort",
};
export const PUT_BACK_ENDED = {
  "back": "back online",
  "not-online": "put back, not seen online yet",
  "still-on-reader": "still on the reader",
  "none-found": "still on the reader, none of its firmware found",
  "ewelink-not-answering": "still on the reader, none of its firmware on the computer and eWeLink not answering",
};

// Yesterday's Beken devices found on the reader a readout stopped part way had
// left in place of Sonoff's firmware (a readout's report's put_back,
// reports.js), by people's readouts alone, as one line counting them by how
// they were put back and from what: told each night there were any, as one
// still on the reader has no Sonoff firmware until it is.
async function putBackLines(db, yesterday) {
  const { results } = await db.prepare(`SELECT put_back_source AS source, put_back_outcome AS outcome, count(*) AS n
    FROM readout_reports
    WHERE day = ? AND put_back_outcome IS NOT NULL AND tag = 'user' AND quarantined = 0
    GROUP BY put_back_source, put_back_outcome ORDER BY n DESC, outcome, source`).bind(yesterday).all();
  if (!results.length) {
    return [];
  }
  const readouts = results.reduce((sum, row) => sum + row.n, 0);
  return [`${readouts} ${readouts === 1 ? "readout" : "readouts"} on ${yesterday} found a Beken device on the reader `
    + "that one stopped part way had left in place of Sonoff's firmware: "
    + `${results.map((row) => `${row.n} ${PUT_BACK_ENDED[row.outcome]}${row.source ? ` (${PUT_BACK_FROM[row.source]})` : ""}`)
      .join("; ")}. One still on the reader is put back by its next readout, where its firmware can be had `
    + "(tools/autoflash/readout_beken.py, put_back)."];
}

// What eWeLink offers a device turned down for its Sonoff version
// (tools/autoflash/kinds.py UPDATES_OFFERED), as the nightly email words it; a
// test holds it to the report's schema.
export const TOO_OLD = {
  "offered": "eWeLink offers one it reads, so owners are told to update first.",
  "not-offered": "eWeLink offers none it reads, so owners can go no further until the tool reads that version's own "
    + "record (docs/espressif-research.md, Sonoff's earlier record).",
  "not-said": "eWeLink did not say what it offers, so owners are told to update first.",
};

// Each Sonoff version, of each kind, that devices were turned down on as too
// old for the tool to read (a report's too_old, reports.js), first reported
// `yesterday` by people's runs and readouts alone: told once for each answer
// of eWeLink's.
async function tooOldLines(db, yesterday) {
  const { results } = await db.prepare(`SELECT device, stock_version AS version, too_old AS offered, count(*) AS n
    FROM (SELECT device, stock_version, too_old, day FROM reports
        WHERE too_old IS NOT NULL AND tag = 'user' AND quarantined = 0
      UNION ALL SELECT device, stock_version, too_old, day FROM readout_reports
        WHERE too_old IS NOT NULL AND tag = 'user' AND quarantined = 0)
    GROUP BY device, stock_version, too_old
    HAVING min(day) = ?
    ORDER BY device, stock_version, too_old`).bind(yesterday).all();
  return results.map((row) => `Sonoff's firmware ${row.version ?? "of a version not known"} on the `
    + `${schema.deviceNames[row.device] ?? "device of a kind not known"} was turned down as too old for the tool to `
    + `read, first reported on ${yesterday}: ${row.n} ${row.n === 1 ? "report" : "reports"}. ${TOO_OLD[row.offered]}`);
}

// Each size map (tools/espressif/esp8266_boot.py SIZE_MAPS), of each kind, that
// an ESP8266's flash was laid out by and turned down for, not being its kind's
// (a report's flash_size_map, reports.js), first reported `yesterday` by
// people's runs and readouts alone: told once.
async function flashSizeMapLines(db, yesterday) {
  const { results } = await db.prepare(`SELECT device, flash_size_map AS map, count(*) AS n
    FROM (SELECT device, flash_size_map, day FROM reports
        WHERE flash_size_map IS NOT NULL AND tag = 'user' AND quarantined = 0
      UNION ALL SELECT device, flash_size_map, day FROM readout_reports
        WHERE flash_size_map IS NOT NULL AND tag = 'user' AND quarantined = 0)
    GROUP BY device, flash_size_map
    HAVING min(day) = ?
    ORDER BY device, flash_size_map`).bind(yesterday).all();
  return results.map((row) => `A ${schema.deviceNames[row.device] ?? "device of a kind not known"} was turned down as its `
    + `flash is laid out by size map ${row.map}, not its kind's, first reported on ${yesterday}: ${row.n} `
    + `${row.n === 1 ? "report" : "reports"}. Its owners can go no further until the kind, or one beside it, is given `
    + "that layout (tools/autoflash/routes/esp8266/images.py, LAYOUTS).");
}

// What an ESP8266's Sonoff firmware can be found to keep its settings in
// (tools/autoflash/report_data.py SETTINGS_FORMS), as the nightly email words
// it; a test holds it to the report's schema.
export const SETTINGS_KEPT = {
  "stores": "the encrypted stores of 3.4.0 on, not the earlier record its kind's does. Its owners can go no further "
    + "until the kind takes both",
  "record": "the earlier clear record, not the stores its kind's does. Its owners are told to update it first",
};

// Each such form, of each kind and version, that devices were turned down for
// (a report's settings_kept, reports.js), first reported `yesterday` by
// people's runs and readouts alone: told once.
async function settingsKeptLines(db, yesterday) {
  const { results } = await db.prepare(`SELECT device, stock_version AS version, settings_kept AS kept, count(*) AS n
    FROM (SELECT device, stock_version, settings_kept, day FROM reports
        WHERE settings_kept IS NOT NULL AND tag = 'user' AND quarantined = 0
      UNION ALL SELECT device, stock_version, settings_kept, day FROM readout_reports
        WHERE settings_kept IS NOT NULL AND tag = 'user' AND quarantined = 0)
    GROUP BY device, stock_version, settings_kept
    HAVING min(day) = ?
    ORDER BY device, stock_version, settings_kept`).bind(yesterday).all();
  return results.map((row) => `A ${schema.deviceNames[row.device] ?? "device of a kind not known"} was turned down as `
    + `its Sonoff firmware, ${row.version ?? "of a version not known"}, keeps its settings in ${SETTINGS_KEPT[row.kept]} `
    + `(tools/autoflash/kinds.py, sonoff_keeps), first reported on ${yesterday}: ${row.n} `
    + `${row.n === 1 ? "report" : "reports"}.`);
}

// Why a run could not tell what inching, and interlock, there was to carry
// (tools/autoflash/inching.py UNREAD), as the nightly email words it; a test
// holds it to the report's schema. Not the outcomes that leave some of it
// behind ("not all carried", interlock's "not carried"): most have ordinary
// causes the tool means and tells the owner of - an ESPHome build of their own
// without the setting, a relay that comes on by itself (website/README.md has
// the query that counts them).
export const INCHING_UNREAD = {
  "not read": "not read",
  "not understood": "read and not understood",
};

// Yesterday's runs that could not tell what there was to carry (a report's
// inching, reports.js), by people's runs alone, as one line counting them by
// device, Sonoff version and why: told each night there were any, as each
// device lost a setting its owner may have had.
async function inchingUnreadLines(db, yesterday) {
  const reasons = Object.keys(INCHING_UNREAD);
  const { results } = await db.prepare(`SELECT device, stock_version AS version, inching, count(*) AS n
    FROM reports
    WHERE day = ? AND inching IN (${reasons.map(() => "?").join(", ")}) AND tag = 'user' AND quarantined = 0
    GROUP BY device, stock_version, inching ORDER BY n DESC, device, stock_version, inching`)
    .bind(yesterday, ...reasons).all();
  if (!results.length) {
    return [];
  }
  const runs = results.reduce((sum, row) => sum + row.n, 0);
  return [`${runs} ${runs === 1 ? "run" : "runs"} on ${yesterday} could not tell what inching, or interlock, there was `
    + `to carry across: ${results.map((row) => `${row.n} on the ${schema.deviceNames[row.device] ?? "device of a kind not known"}, `
      + `Sonoff's firmware ${row.version ?? "of a version not known"} (${INCHING_UNREAD[row.inching]})`).join("; ")}. `
    + "A version that keeps coming up may keep them another way than the tool reads (tools/autoflash/inching.py, FORMS); "
    + "one not read may also be a move between Tasmota and ESPHome, where the one it left did not say."];
}

// Each word of a report's settings_read that says a run did not have a device's
// settings as they were when it was converted (tools/autoflash/sonoff_kept.py
// REPORTED), as the nightly email words it; a test holds it to the report's schema.
export const OLDER_SETTINGS = {
  "earlier backup": "an earlier backup's",
  "none": "none",
  "not understood": "a motor's read and not understood",
};

// Yesterday's runs of those words (a report's settings_read, reports.js), by
// people's runs alone, as one line counting them by device and word: what they
// carried may not be what the owner had set, who was told so.
async function olderSettingsLines(db, yesterday) {
  const words = Object.keys(OLDER_SETTINGS);
  const { results } = await db.prepare(`SELECT device, settings_read AS had, count(*) AS n FROM reports
    WHERE day = ? AND settings_read IN (${words.map(() => "?").join(", ")}) AND tag = 'user' AND quarantined = 0
    GROUP BY device, settings_read ORDER BY n DESC, device, settings_read`).bind(yesterday, ...words).all();
  if (!results.length) {
    return [];
  }
  const runs = results.reduce((sum, row) => sum + row.n, 0);
  return [`${runs} ${runs === 1 ? "run" : "runs"} on ${yesterday} did not have Sonoff's settings as they were, to carry `
    + "inching, interlock or a motor's setup across: "
    + `${results.map((row) => `${row.n} on the ${schema.deviceNames[row.device] ?? "device of a kind not known"} `
      + `(${OLDER_SETTINGS[row.had]})`).join("; ")}. `
    + "Expected now and then, of a device an earlier release left part way, or one found on Tasmota's safeboot; many may "
    + "mean that the tool takes settings still there for written over (tools/autoflash/sonoff_kept.py, hold), and one not "
    + "understood that a version keeps a motor's another way (tools/autoflash/motor.py, sonoff_settings)."];
}

// Each reason an ESP8266 run took official Tasmota through lite
// (tools/autoflash/routes/esp8266/tasmota.py REASONS, all but "fits"), as the
// nightly email words it, and what to do; a test holds it to the report's schema.
export const VIA_LITE = {
  "outgrown": "the full build ending past the installer's high link. Every run from the high link goes so until "
    + "the link is placed lower (firmware/helper/esp8266/build.sh places it) or the installer is made smaller.",
  "option-a": "their installer left on option A by their boot.bin, which is named in a line of its own only the "
    + "night after it is first reported.",
};

// Each way ESP8266 runs took official Tasmota through lite (a report's
// esp8266_tasmota, reports.js), first reported so `yesterday` by people's runs
// alone: told once for each reason and room, so a new release of Tasmota or
// of the installer outgrowing the high link is told the night after its first
// run, with how far past it the full build ends.
async function viaLiteLines(db, yesterday) {
  const reasons = Object.keys(VIA_LITE);
  const { results } = await db.prepare(`SELECT esp8266_tasmota_reason AS reason, esp8266_tasmota_room AS room,
      count(*) AS n
    FROM reports
    WHERE esp8266_tasmota_route = 'via-lite' AND esp8266_tasmota_reason IN (${reasons.map(() => "?").join(", ")})
      AND tag = 'user' AND quarantined = 0
    GROUP BY esp8266_tasmota_reason, esp8266_tasmota_room
    HAVING min(day) = ?
    ORDER BY esp8266_tasmota_reason DESC, esp8266_tasmota_room`).bind(...reasons, yesterday).all();
  return results.map((row) => `${row.n} ESP8266 ${row.n === 1 ? "run" : "runs"} took official Tasmota through lite, `
    + `first reported on ${yesterday}, the full build ending ${Math.abs(row.room).toLocaleString("en")} bytes `
    + `${row.room < 0 ? "past" : "in front of"} the installer's high link: ${VIA_LITE[row.reason]}`);
}

// What an ESP8266's Tasmota was given at each step as its own update
// (tools/autoflash/routes/esp8266/own_update.py STEPS), as the nightly email
// words it; a test holds it to the report's schema.
export const OWN_UPDATE = {
  "L2": "the installer, on the way back to Sonoff's firmware",
  "W2": "the full build for Tasmota lite",
};

// Each way an update an ESP8266's Tasmota was to fetch from the computer went
// wrong (a report's esp8266_update, reports.js) - refused, or never fetched -
// first reported so `yesterday` by people's runs alone: told once for each
// step and release of the tool, so one a release makes common is told again.
async function ownUpdateLines(db, yesterday) {
  const lines = [];
  for (const [column, went, means] of [
    ["esp8266_update_refused", "refused", "What came was not what was sent, by its MD5: spoilt on its way, most "
      + "likely, or the computer's server is at fault. Tasmota keeps running and is sent it again."],
    ["esp8266_update_never_fetched", "never fetched", "The device did not reach the computer: a firewall, a guest "
      + "network or client isolation. The run stops, as nothing unchecked is sent instead "
      + "(tools/autoflash/routes/esp8266/own_update.py)."]]) {
    const { results } = await db.prepare(`SELECT esp8266_update_step AS step, tool, count(*) AS n
      FROM reports
      WHERE ${column} > 0 AND tag = 'user' AND quarantined = 0
      GROUP BY esp8266_update_step, tool
      HAVING min(day) = ?
      ORDER BY esp8266_update_step, tool`).bind(yesterday).all();
    lines.push(...results.map((row) => `An update an ESP8266's Tasmota was to fetch from the computer `
      + `(${OWN_UPDATE[row.step]}) was ${went}, first reported with ${row.tool} on ${yesterday}: ${row.n} `
      + `${row.n === 1 ? "run" : "runs"}. ${means}`));
  }
  return lines;
}

// Each reason an ESP8266 run's boot.bin was left on option A
// (tools/autoflash/routes/esp8266/helper.py REASONS, all but "probed"), as the
// nightly email words it; a test holds it to the report's schema.
export const BOOT_LEFT = {
  "unlisted": "the probe was not run on",
  "parameter": "with a boot parameter not of its own version",
  "layout": "on a flash not laid out as the probe was run on",
  "fell-back": "that fell back to user1, its high link not loaded,",
};

// Each ESP8266 boot.bin left on option A (a report's esp8266_boot,
// reports.js), first reported so `yesterday` by people's runs alone: told once
// for each reason, with its version and hash, so it can be tried in the
// emulator and listed. A new layout or parameter form is worth knowing of
// too, and a fall back on one listed most of all.
async function bootLeftLines(db, yesterday) {
  const reasons = Object.keys(BOOT_LEFT);
  const { results } = await db.prepare(`SELECT esp8266_boot_sha256 AS sha256, esp8266_boot_reason AS reason,
      group_concat(DISTINCT esp8266_boot_version) AS versions, count(*) AS n
    FROM reports
    WHERE esp8266_boot_reason IN (${reasons.map(() => "?").join(", ")}) AND tag = 'user' AND quarantined = 0
    GROUP BY esp8266_boot_sha256, esp8266_boot_reason
    HAVING min(day) = ?
    ORDER BY esp8266_boot_sha256, esp8266_boot_reason`).bind(...reasons, yesterday).all();
  return results.map((row) => `An ESP8266 boot.bin ${BOOT_LEFT[row.reason]} was first reported on ${yesterday}: `
    + `${row.versions ? `version ${row.versions.split(",").sort().join(", ")}` : "no version"}, its SHA-256 `
    + `${row.sha256}, ${row.n} ${row.n === 1 ? "report" : "reports"}. Its devices stay on option A until it is tried `
    + "in the emulator and listed in PROBE_TESTED (tools/espressif/esp8266_boot.py).");
}

// Yesterday's runs refused for their Wi-Fi's security (a report's home_wifi,
// reports.js), by people's runs alone, as one line counting them by chip,
// firmware and security: told each night there were any.
async function wifiSecurityRefusalLines(db, yesterday) {
  const { results } = await db.prepare(`SELECT home_wifi_chip AS chip, firmware, home_wifi_security AS security,
      count(*) AS n
    FROM reports
    WHERE day = ? AND home_wifi_refused = 1 AND tag = 'user' AND quarantined = 0
    GROUP BY home_wifi_chip, firmware, home_wifi_security ORDER BY n DESC, chip, firmware, security`)
    .bind(yesterday).all();
  if (!results.length) {
    return [];
  }
  const runs = results.reduce((sum, row) => sum + row.n, 0);
  return [`${runs} ${runs === 1 ? "run was" : "runs were"} refused on ${yesterday} for their Wi-Fi's security: `
    + `${results.map((row) => `${row.n} on the ${row.chip} to ${row.firmware} (${row.security})`).join(", ")}. `
    + "Each firmware that cannot join a network asking it, or is not known to, is in "
    + "tools/autoflash/wifi_security.py (JOINS); a test on a real device can settle one not known."];
}

// Each table first refused `yesterday` on a kind the tool converts, by
// people's runs alone (not the maintainer's, nor a report held for review):
// told once, as the night after is the only one its first day is yesterday.
async function refusedTableLines(db, yesterday) {
  const converted = schema.convertedKinds;
  const { results } = await db.prepare(`SELECT device, table_refused_sha256 AS sha256, table_refused_at AS at,
      group_concat(DISTINCT model) AS models, count(*) AS n
    FROM reports
    WHERE table_refused_sha256 IS NOT NULL AND tag = 'user' AND quarantined = 0
      AND device IN (${converted.map(() => "?").join(", ")})
    GROUP BY device, table_refused_sha256, table_refused_at
    HAVING min(day) = ?
    ORDER BY device, table_refused_sha256`).bind(...converted, yesterday).all();
  return results.map((row) => `A partition table was refused on the ${schema.deviceNames[row.device]} `
    + `(${row.models ? `model ${row.models.split(",").sort().join(", ")}` : "model not known"}), a kind the tool `
    + `converts, first on ${yesterday}: ${row.n} ${row.n === 1 ? "report" : "reports"}, its SHA-256 ${row.sha256}, `
    + `read ${row.at === "update-file" ? "from Sonoff's update file" : `at ${row.at}`}. Its published table may be `
    + "wrong, or a new batch laid out otherwise (tools/espressif/layouts.py, tools/beken/layouts.py).");
}

// Sends the lines, if any: what was done, for the nightly job's answer.
export async function alert(env, today, limits) {
  const lines = await alertLines(env.DB, today, limits);
  if (!lines.length) {
    return { sent: false, lines };
  }
  if (!env.EMAIL || !env.ALERTS_RECIPIENT_EMAIL) {
    return { sent: false, lines, why: "no EMAIL binding or ALERTS_RECIPIENT_EMAIL secret" };
  }
  const mailed = await sendMail(env, {
    to: env.ALERTS_RECIPIENT_EMAIL,
    from: limits.from,
    subject: `Firmware Liberator's API: ${lines.length === 1 ? "one thing" : `${lines.length} things`} to look at`,
    text: [...lines, "", "The admin view has the detail. This was sent by the API's nightly job."].join("\n"),
  }, today);
  if (!mailed.sent) {
    return { sent: false, lines, why: `the email could not be sent: ${mailed.error}` };
  }
  return { sent: true, lines };
}
