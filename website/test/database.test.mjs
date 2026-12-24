// api/database.js and api/migrations/: the newest migration is the one the
// code waits for, none changes once written, each can be run again, and the
// Worker knows a database not yet brought up to date.
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { test } from "node:test";
import { LATEST_MIGRATION, ready } from "../api/database.js";
import { d1, migrate, migration, migrations } from "../api/local-d1.mjs";

// Each migration's SHA-256 as it was written. One applied to the live
// database is never changed (api/database.js says why): a change is a new
// file, whose hash goes here once it is final.
const WRITTEN = {
  "0001_initial.sql": "8329e87c764023e407a84ff567cd19f7f502c879b68039637ec189566ef98862",
  "0002_offer_links.sql": "fd78305794b574ee6aba2a7144446c6d01d8839c6d0bce0b99b7e399077922ff",
  "0003_report_details.sql": "5f6751ceb29b13a5cb46b6217639422c05e45225fb441f3252e28553c71cbb00",
  "0004_report_details_as_columns.sql": "feb5a113fa27832bc8dcc06cf51688f568d92aec7a846a072a30e65df231f570",
  "0005_released_reports.sql": "c66629f23b60d8876128ac038d45262ac1fadf6ebd03fb5b3a8b68ba11b76b9a",
  "0006_identity_checks.sql": "b4bfd6076c75e32df4885abe56de10c7abeb3d5a922268b3fa70005f6ae26a89",
  "0007_home_wifi.sql": "db4cdeb156db28d9eae1eeafe1a2efb17b75b9af7d1065f5741897149c6da85d",
  "0008_esp8266_boot.sql": "0c833cafa08d8cd2f0330972b77a46709fccf816ed42cbd46de18539c1aae9ff",
  "0009_esp8266_tasmota.sql": "3ffe7c092683210aaf0a98047cad89bc3d02229688449dbe352533a2816b8671",
  "0010_esp8266_esphome.sql": "d06e7bd4b61dc3dd2ea2b487ae7b87589e53977a5bb5f2a85c3cca89be7420d8",
  "0011_reader_put_back.sql": "78394788a7e5d3ef69717f17764625ecb6f2668569fd39ee50fc13b3ab113a5c",
  "0012_too_old.sql": "93f4fdf2c9a29050413a7e6b6c5a7704c104fa8a7c25ff620bb7116eaec9b91c",
};

test("the migrations are numbered one after another, from 0001", () => {
  migrations().forEach((name, index) => {
    assert.match(name, /^\d{4}_[a-z0-9_]+\.sql$/, name);
    assert.equal(Number(name.slice(0, 4)), index + 1, name);
  });
});

test("the newest migration is the one the code waits for", () => {
  assert.equal(LATEST_MIGRATION, migrations().at(-1));
});

test("no migration changes once written", () => {
  for (const name of migrations()) {
    const hash = createHash("sha256").update(migration(name)).digest("hex");
    assert.equal(hash, WRITTEN[name], `${name}: changed, or new without its hash in WRITTEN`);
  }
  assert.deepEqual(Object.keys(WRITTEN), migrations(), "a migration in WRITTEN has no file");
});

// One that only makes tables and indexes; another changes what is there, and
// is finished by hand if cut off (api/database.js).
const onlyMakes = (name) => !/^\s*(ALTER|UPDATE|DROP|INSERT|DELETE)\b/im.test(migration(name));

test("a migration that only makes tables can be run again harmlessly", () => {
  const made = migrations().filter(onlyMakes);
  assert.ok(made.includes("0001_initial.sql"));
  const db = d1({ migrated: false });
  for (const name of [...made, ...made]) {
    db.db.exec(migration(name));
  }
});

test("a database migrated before takes only the migrations it has not had, as D1 does", () => {
  const db = d1({ migrated: false });
  migrate(db, migrations().slice(0, 4));
  // 0004 adds columns, which a second run of it refuses: the database kept in
  // a file (local.mjs's api.sqlite) is migrated again at each start.
  migrate(db);
  assert.deepEqual(db.db.prepare("SELECT name FROM d1_migrations ORDER BY id").all().map((row) => row.name),
    migrations());
});

test("a database whose migrations are not the first of the files is refused, as cloudflare_settings.py refuses it", () => {
  const db = d1({ migrated: false });
  migrate(db, migrations().slice(0, 2));
  db.db.prepare("UPDATE d1_migrations SET name = '0002_renamed.sql' WHERE name = ?").run(migrations()[1]);
  assert.throws(() => migrate(db), /not the first of/);
  assert.deepEqual(db.db.prepare("SELECT name FROM d1_migrations ORDER BY id").all().map((row) => row.name),
    [migrations()[0], "0002_renamed.sql"], "nothing more run");
});

test("a migration that fails says its own error, though SQLite has rolled it back already", () => {
  const db = d1({ migrated: false });
  migrate(db, migrations().slice(0, 1));
  // RAISE(ROLLBACK) ends the transaction itself, so migrate's own ROLLBACK
  // finds none: "cannot rollback - no transaction is active".
  db.db.exec(`CREATE TRIGGER refused BEFORE INSERT ON d1_migrations
    BEGIN SELECT RAISE(ROLLBACK, 'the migration failed here'); END`);
  assert.throws(() => migrate(db), /the migration failed here/);
});

test("what migration 0003 kept in tables of their own is in its report's columns, and the tables gone", () => {
  const db = d1({ migrated: false });
  migrate(db, migrations().slice(0, 3));
  // A row of `table` with only its id: every column that must have a value given one.
  const row = (table, id) => {
    const needed = db.db.prepare(`SELECT name, type FROM pragma_table_info('${table}')
      WHERE "notnull" AND dflt_value IS NULL AND name != 'id'`).all();
    db.db.prepare(`INSERT INTO ${table} (id, ${needed.map((column) => column.name).join(", ")})
      VALUES (?, ${needed.map((column) => (column.type === "INTEGER" ? "0" : "'x'")).join(", ")})`).run(id);
  };
  row("reports", "run");
  row("reports", "plain");
  row("readout_reports", "readout");
  db.db.exec(`INSERT INTO stop_questions VALUES ('run', 'go-ahead'), ('readout', 'which-device');
    INSERT INTO stock_checks VALUES ('run', 'cannot-tell'), ('readout', 'sonoff-answers');
    INSERT INTO refused_tables VALUES ('run', 'abcd', '0x8000');
    INSERT INTO readout_steps VALUES ('readout', 'probe');`);
  migrate(db, ["0004_report_details_as_columns.sql"]);
  const all = (sql) => db.db.prepare(sql).all().map((found) => ({ ...found }));
  assert.deepEqual(all("SELECT id, question, stock_check, table_refused_sha256, table_refused_at FROM reports ORDER BY id"), [
    { id: "plain", question: null, stock_check: null, table_refused_sha256: null, table_refused_at: null },
    { id: "run", question: "go-ahead", stock_check: "cannot-tell", table_refused_sha256: "abcd", table_refused_at: "0x8000" }]);
  assert.deepEqual(all("SELECT id, step, question, stock_check FROM readout_reports"),
    [{ id: "readout", step: "probe", question: "which-device", stock_check: "sonoff-answers" }]);
  assert.deepEqual(all(`SELECT name FROM sqlite_master WHERE name IN ('stop_questions', 'stock_checks',
    'refused_tables', 'readout_steps')`), []);
});

test("migration 0006 keeps every report, with no identity check, and takes checks after", () => {
  const db = d1({ migrated: false });
  migrate(db, migrations().slice(0, 5));
  const row = (table, id) => {
    const needed = db.db.prepare(`SELECT name, type FROM pragma_table_info('${table}')
      WHERE "notnull" AND dflt_value IS NULL AND name != 'id'`).all();
    db.db.prepare(`INSERT INTO ${table} (id, ${needed.map((column) => column.name).join(", ")})
      VALUES (?, ${needed.map((column) => (column.type === "INTEGER" ? "0" : "'x'")).join(", ")})`).run(id);
  };
  row("reports", "run");
  row("readout_reports", "readout");
  migrate(db, ["0006_identity_checks.sql"]);
  const all = (sql) => db.db.prepare(sql).all().map((found) => ({ ...found }));
  assert.deepEqual(all(`SELECT id, identity_check_platform FROM reports
    UNION ALL SELECT id, identity_check_platform FROM readout_reports`),
  [{ id: "run", identity_check_platform: null }, { id: "readout", identity_check_platform: null }]);
  db.db.exec("INSERT INTO identity_checks VALUES ('run', 'frame_params.deviceid', 'yes')");
  assert.deepEqual(all("SELECT * FROM identity_checks"), [{ id: "run", field: "frame_params.deviceid", outcome: "yes" }]);
});

test("migration 0007 keeps every report, with no home network said", () => {
  const db = d1({ migrated: false });
  migrate(db, migrations().slice(0, 6));
  const needed = db.db.prepare(`SELECT name, type FROM pragma_table_info('reports')
    WHERE "notnull" AND dflt_value IS NULL AND name != 'id'`).all();
  db.db.prepare(`INSERT INTO reports (id, ${needed.map((column) => column.name).join(", ")})
    VALUES ('run', ${needed.map((column) => (column.type === "INTEGER" ? "0" : "'x'")).join(", ")})`).run();
  migrate(db, ["0007_home_wifi.sql"]);
  assert.deepEqual({ ...db.db.prepare("SELECT id, home_wifi_security, home_wifi_chip, home_wifi_refused FROM reports")
    .get() }, { id: "run", home_wifi_security: null, home_wifi_chip: null, home_wifi_refused: null });
});

test("migration 0008 keeps every report, with no boot.bin said", () => {
  const db = d1({ migrated: false });
  migrate(db, migrations().slice(0, 7));
  const needed = db.db.prepare(`SELECT name, type FROM pragma_table_info('reports')
    WHERE "notnull" AND dflt_value IS NULL AND name != 'id'`).all();
  db.db.prepare(`INSERT INTO reports (id, ${needed.map((column) => column.name).join(", ")})
    VALUES ('run', ${needed.map((column) => (column.type === "INTEGER" ? "0" : "'x'")).join(", ")})`).run();
  migrate(db, ["0008_esp8266_boot.sql"]);
  assert.deepEqual({ ...db.db.prepare(`SELECT id, esp8266_boot_version, esp8266_boot_sha256, esp8266_boot_plan,
    esp8266_boot_reason FROM reports`).get() }, { id: "run", esp8266_boot_version: null, esp8266_boot_sha256: null,
    esp8266_boot_plan: null, esp8266_boot_reason: null });
});

test("migration 0009 keeps every report, with no way to Tasmota said", () => {
  const db = d1({ migrated: false });
  migrate(db, migrations().slice(0, 8));
  const needed = db.db.prepare(`SELECT name, type FROM pragma_table_info('reports')
    WHERE "notnull" AND dflt_value IS NULL AND name != 'id'`).all();
  db.db.prepare(`INSERT INTO reports (id, ${needed.map((column) => column.name).join(", ")})
    VALUES ('run', ${needed.map((column) => (column.type === "INTEGER" ? "0" : "'x'")).join(", ")})`).run();
  migrate(db, ["0009_esp8266_tasmota.sql"]);
  assert.deepEqual({ ...db.db.prepare(`SELECT id, esp8266_tasmota_route, esp8266_tasmota_reason, esp8266_tasmota_room
    FROM reports`).get() }, { id: "run", esp8266_tasmota_route: null, esp8266_tasmota_reason: null,
    esp8266_tasmota_room: null });
});

test("migration 0010 keeps every report, with no ESPHome route or room said", () => {
  const db = d1({ migrated: false });
  migrate(db, migrations().slice(0, 9));
  const needed = db.db.prepare(`SELECT name, type FROM pragma_table_info('reports')
    WHERE "notnull" AND dflt_value IS NULL AND name != 'id'`).all();
  db.db.prepare(`INSERT INTO reports (id, ${needed.map((column) => column.name).join(", ")})
    VALUES ('run', ${needed.map((column) => (column.type === "INTEGER" ? "0" : "'x'")).join(", ")})`).run();
  migrate(db, ["0010_esp8266_esphome.sql"]);
  assert.deepEqual({ ...db.db.prepare("SELECT id, esp8266_esphome_route, esp8266_esphome_room FROM reports").get() },
    { id: "run", esp8266_esphome_route: null, esp8266_esphome_room: null });
});

test("migration 0011 keeps every readout's report, with no putting back said", () => {
  const db = d1({ migrated: false });
  migrate(db, migrations().slice(0, 10));
  const needed = db.db.prepare(`SELECT name, type FROM pragma_table_info('readout_reports')
    WHERE "notnull" AND dflt_value IS NULL AND name != 'id'`).all();
  db.db.prepare(`INSERT INTO readout_reports (id, ${needed.map((column) => column.name).join(", ")})
    VALUES ('readout', ${needed.map((column) => (column.type === "INTEGER" ? "0" : "'x'")).join(", ")})`).run();
  migrate(db, ["0011_reader_put_back.sql"]);
  assert.deepEqual({ ...db.db.prepare("SELECT id, put_back_source, put_back_outcome FROM readout_reports").get() },
    { id: "readout", put_back_source: null, put_back_outcome: null });
});

test("migration 0012 keeps every report, a run's and a readout's, with none turned down as too old", () => {
  const db = d1({ migrated: false });
  migrate(db, migrations().slice(0, 11));
  for (const table of ["reports", "readout_reports"]) {
    const needed = db.db.prepare(`SELECT name, type FROM pragma_table_info('${table}')
      WHERE "notnull" AND dflt_value IS NULL AND name != 'id'`).all();
    db.db.prepare(`INSERT INTO ${table} (id, ${needed.map((column) => column.name).join(", ")})
      VALUES ('${table}', ${needed.map((column) => (column.type === "INTEGER" ? "0" : "'x'")).join(", ")})`).run();
  }
  migrate(db, ["0012_too_old.sql"]);
  assert.deepEqual(db.db.prepare("SELECT id, too_old FROM reports UNION ALL SELECT id, too_old FROM readout_reports").all()
    .map((row) => ({ ...row })), [{ id: "reports", too_old: null }, { id: "readout_reports", too_old: null }]);
});

test("a database is ready only once it has the newest migration", async () => {
  assert.equal(await ready(d1({ migrated: false })), false, "never migrated");
  const partly = d1({ migrated: false });
  migrate(partly, migrations().slice(0, -1));
  assert.equal(await ready(partly), false, "one migration short");
  const db = d1({ migrated: false });
  assert.equal(await ready(db, 0), false);
  migrate(db);
  assert.equal(await ready(db, 1), true, "not ready is never kept: asked again at once");
});
