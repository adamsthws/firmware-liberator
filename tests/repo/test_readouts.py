import hashlib
import io
import unittest
import urllib.parse
from contextlib import redirect_stdout
from unittest import mock

from tools.repo import cloudflare_settings as cs
from tools.repo import readouts

OBJECTS = f"/accounts/a1/r2/buckets/{cs.READOUTS_BUCKET}/objects"


class FakeBucket:
    """The R2 API's object listing, two to a page, as Cloudflare pages it with a cursor."""

    def __init__(self, keys, noted=None):
        self.keys = keys
        self.noted = noted or {}
        self.asked = []

    def __call__(self, path, method="GET", body=None, ok_missing=False, whole=False):
        if path == f"/zones?name={cs.ZONE}":
            return [{"id": "z1", "account": {"id": "a1"}}]
        where, _, query = path.partition("?")
        assert (where, method, whole) == (OBJECTS, "GET", True), path
        query = dict(urllib.parse.parse_qsl(query))
        self.asked.append(query)
        chosen = [key for key in self.keys if key.startswith(query["prefix"])]
        start = int(query.get("cursor", 0))
        page = chosen[start:start + 2]
        more = start + 2 < len(chosen)
        return {"result": [{"key": key, "size": 10, "last_modified": "2026-11-07T10:00:00Z",
                            "custom_metadata": self.noted.get(key, {"model": "S60TPF", "read": "true"})}
                           for key in page],
                "result_info": {"is_truncated": more, "cursor": str(start + 2) if more else ""}}


def run(fake, *args):
    out = io.StringIO()
    with mock.patch.object(cs, "api", fake), redirect_stdout(out):
        code = readouts.main(list(args))
    return code, out.getvalue()


def nothing_suppressed(case):
    patcher = mock.patch.object(readouts, "suppressed", return_value=set())
    patcher.start()
    case.addCleanup(patcher.stop)


class ReadoutsTests(unittest.TestCase):
    def setUp(self):
        nothing_suppressed(self)

    def test_every_page_is_listed(self):
        keys = [f"readouts/2026-11-07/{n:024x}.tar" for n in range(5)] + ["other/thing.json"]
        fake = FakeBucket(keys)
        code, out = run(fake)
        self.assertEqual(code, 0)
        self.assertEqual([line.split()[0] for line in out.splitlines()[:-1]], keys[:5])
        self.assertIn("model=S60TPF", out)
        self.assertEqual(out.splitlines()[-1], f"5 in {cs.READOUTS_BUCKET} (readout: 5)")
        self.assertEqual([query.get("cursor") for query in fake.asked], [None, "2", "4"])

    def test_the_marks_beside_the_readouts_are_left_out_unless_asked_for(self):
        keys = ["readouts/2026-11-07/aa.tar", "readouts/held/NSPANEL/E32-MSW-NX/1.5.0/first",
                "readouts/firmware/" + "a" * 64]
        self.assertEqual(run(FakeBucket(keys))[1].splitlines()[-1], f"1 in {cs.READOUTS_BUCKET} (readout: 1)")
        self.assertIn("2 in", run(FakeBucket(keys[1:]), "readouts/")[1])
        self.assertIn("1 in", run(FakeBucket(keys), "readouts/held/")[1])

    def test_readouts_and_offers_sent_as_links_are_listed_each_saying_which(self):
        keys = ["readouts/2026-11-07/aa.tar", "readouts/2026-11-07/" + "b" * 24 + ".json",
                "readouts/firmware/" + "a" * 64]
        code, out = run(FakeBucket(keys, {keys[1]: {"tool": "3.1.0", "model": "S60TPF", "read": "false"}}))
        self.assertEqual(code, 0)
        lines = out.splitlines()
        self.assertEqual([line.split()[:2] for line in lines[:-1]], [[keys[0], "readout"], [keys[1], "offer"]])
        self.assertIn("tool=3.1.0  model=S60TPF  read=false", lines[1])
        self.assertEqual(lines[-1], f"2 in {cs.READOUTS_BUCKET} (offer: 1, readout: 1)")

    def test_firmware_lists_the_files_fetched_apart_from_the_marks_of_those_in_readouts(self):
        fetched, marked = "readouts/firmware/" + "a" * 64, "readouts/firmware/" + "b" * 64
        fake = FakeBucket(["readouts/2026-11-07/aa.tar", fetched, marked], {
            fetched: {"readout": "readouts/2026-11-07/" + "c" * 24 + ".json", "fetched": "true"},
            marked: {"readout": "readouts/2026-11-07/aa.tar"}})
        code, out = run(fake, "firmware")
        self.assertEqual(code, 0)
        lines = out.splitlines()
        self.assertEqual([line.split()[:2] for line in lines[:-1]], [[fetched, "fetched"], [marked, "mark"]])
        self.assertIn(f"readout=readouts/2026-11-07/{'c' * 24}.json", lines[0])
        self.assertEqual(lines[-1], f"2 in {cs.READOUTS_BUCKET} (fetched: 1, mark: 1)")
        self.assertEqual(fake.asked[0]["prefix"], "readouts/firmware/")

    def test_who_asked_to_be_emailed_and_a_products_owners(self):
        asked = []

        def query(sql, params=None):
            asked.append((sql, params))
            return [{"who": "b" * 64, "email": "me@example.com", "token": "0" * 32, "since": "2026-11-07T10:00:00Z",
                     "devices": "NSPANEL:E32-MSW-NX BASICR4:-", "readouts": None}]
        out = io.StringIO()
        with mock.patch.object(readouts, "query", query), redirect_stdout(out):
            self.assertEqual(readouts.main(["notify", "nspanel"]), 0)
        self.assertEqual(out.getvalue().splitlines(), [
            "me@example.com  NSPANEL:E32-MSW-NX BASICR4:-  -  2026-11-07T10:00:00Z  "
            f"https://api.firmwareliberator.com/forget?a={'b' * 64}&t={'0' * 32}", "1 addresses"])
        self.assertIn("WHERE who IN (SELECT who FROM subscriber_devices WHERE model = ?1)", asked[0][0])
        self.assertEqual(asked[0][1], ["NSPANEL"])
        with mock.patch.object(readouts, "query", query), redirect_stdout(io.StringIO()):
            readouts.main(["notify"])
        self.assertNotIn("WHERE who IN", asked[1][0], "everyone, for news of any device")

    def test_the_removal_link_is_the_apis_own(self):
        from pathlib import Path
        worker = Path(readouts.__file__).resolve().parents[2] / "website/api/index.js"
        self.assertIn(f'export const FORGET_URL = "{readouts.FORGET_URL}";', worker.read_text(encoding="utf-8"))

    def test_a_prefix_narrows_it(self):
        self.assertIn("1 in", run(FakeBucket(["readouts/a.tar", "other/c.json"]), "other/")[1])

    def test_an_api_error_is_said_plainly(self):
        def refused(*args, **kwargs):
            raise cs.SettingsError("GET /zones: HTTP 403: Authentication error")
        with mock.patch.object(cs, "api", refused), redirect_stdout(io.StringIO()), \
                mock.patch("sys.stderr", io.StringIO()) as err:
            self.assertEqual(readouts.main([]), 1)
        self.assertIn("readouts: GET /zones: HTTP 403", err.getvalue())


class BouncedTests(unittest.TestCase):
    """Addresses gone for good are taken off the list."""

    ROWS = [{"who": "a" * 64, "email": "Gone@Example.com", "token": "0" * 32, "since": "2026-11-07T10:00:00Z",
             "devices": "S60TPF:-", "readouts": None},
            {"who": "b" * 64, "email": "me@example.com", "token": "1" * 32, "since": "2026-11-08T10:00:00Z",
             "devices": "S60TPF:-", "readouts": None}]

    def test_the_suppression_list_gives_the_addresses_gone_for_good_from_every_page(self):
        def entry(email, reason):
            return {"id": "x", "email": email, "reason": reason, "created_at": "2026-11-01T00:00:00Z"}
        pages = iter([[entry("Gone@Example.com", "hard_bounce")] * readouts.SUPPRESSIONS_PAGE,
                      [entry("spam@example.com", "complaint"), entry("full@example.com", "soft_bounce"),
                       entry("hand@example.com", "manual")]])
        asked = []

        def fake(path, method="GET", body=None, **kwargs):
            asked.append(path)
            return [{"account": {"id": "a1"}}] if path.startswith("/zones") else next(pages)
        with mock.patch.object(cs, "api", fake):
            self.assertEqual(readouts.suppressed(), {"gone@example.com", "spam@example.com"})
        self.assertEqual(asked[1:], [f"/accounts/a1/email/sending/suppressions?per_page={readouts.SUPPRESSIONS_PAGE}"
                                     f"&page={n}" for n in (1, 2)])

    def test_notify_takes_them_off_and_lists_the_rest(self):
        asked = []

        def query(sql, params=None):
            asked.append((sql, params))
            return self.ROWS if sql.startswith("SELECT") else []
        out = io.StringIO()
        with mock.patch.object(readouts, "suppressed", return_value={"gone@example.com"}), \
                mock.patch.object(readouts, "query", query), redirect_stdout(out):
            self.assertEqual(readouts.main(["notify"]), 0)
        lines = out.getvalue().splitlines()
        self.assertEqual(lines[0], "Removed 1 that bounced for good or marked an email as spam.")
        self.assertTrue(lines[1].startswith("me@example.com  "))
        self.assertEqual(lines[-1], "1 addresses")
        self.assertEqual([(sql, params) for sql, params in asked if sql.startswith("DELETE")],
                         [(f"DELETE FROM {table} WHERE who = ?1", ["a" * 64])
                          for table in ("subscriber_devices", "subscriber_readouts", "subscribers")])

    def test_forget_takes_one_address_off_by_its_key(self):
        who = hashlib.sha256(b"me@example.com").hexdigest()
        self.assertEqual(readouts.who_of(" Me@Example.com "), who)
        for kept, said in (([{"who": who}], "Removed."), ([], "Not on the list.")):
            asked = []

            def query(sql, params=None, kept=kept):
                asked.append((sql, params))
                return kept if sql.startswith("SELECT") else []
            out = io.StringIO()
            with mock.patch.object(readouts, "query", query), redirect_stdout(out):
                self.assertEqual(readouts.main(["forget", "Me@Example.com"]), 0)
            self.assertEqual(out.getvalue().strip(), said)
            self.assertEqual(asked[0], ("SELECT who FROM subscribers WHERE who = ?1", [who]))
            self.assertEqual(len(asked), 4 if kept else 1)

    def test_its_key_is_the_workers(self):
        from pathlib import Path
        worker = (Path(readouts.__file__).resolve().parents[2] / "website/api/index.js").read_text(encoding="utf-8")
        self.assertIn("hex(await sha256(new TextEncoder().encode(email.toLowerCase())))", worker)
        self.assertIn("const email = typeof asked.email === \"string\" ? asked.email.trim() : \"\";", worker)


class ChangesTests(unittest.TestCase):
    """The devices whose status changed since a release, and whom to tell."""

    def setUp(self):
        nothing_suppressed(self)

    def changes(self, before, now, given):
        rows = [{"who": f"{n:064x}", "email": email, "token": "0" * 32, "since": "2026-11-09T10:00:00Z",
                 "devices": f"{product}:-", "readouts": None} for n, (product, email) in enumerate(given)]
        out = io.StringIO()
        with mock.patch.object(readouts, "statuses", side_effect=lambda ref=None: now if ref is None else before), \
                mock.patch.object(readouts, "query", return_value=rows), redirect_stdout(out):
            code = readouts.main(["changes", "v2.3.0"])
        return code, out.getvalue().splitlines()

    def test_each_device_changed_is_named_with_whom_to_tell_and_their_link(self):
        code, lines = self.changes({"sonoff-basicr4": "not-supported", "sonoff-s60": "supported"},
                                   {"sonoff-basicr4": "readout-wanted", "sonoff-s60": "supported"},
                                   [("BASICR4", "me@example.com"), ("S60TPG", "you@example.com")])
        self.assertEqual(code, 0)
        self.assertEqual(lines[0], "Sonoff BASICR4: not-supported -> readout-wanted")
        self.assertIn("me@example.com  BASICR4:-", lines[1])
        self.assertIn("https://api.firmwareliberator.com/forget?a=", lines[1])
        self.assertNotIn("you@example.com", "\n".join(lines), "the S60's did not change")
        self.assertEqual(lines[-1], "1 changed since v2.3.0, 1 owners to tell; 2 on the list for news of any device")

    def test_nothing_changed_says_so(self):
        code, lines = self.changes({"sonoff-s60": "supported"}, {"sonoff-s60": "supported"}, [])
        self.assertEqual((code, lines), (0, ["No device's status changed since v2.3.0."]))

    def test_never_run_by_ci_whose_logs_are_public(self):
        from pathlib import Path
        workflows = Path(readouts.__file__).resolve().parents[2] / ".github/workflows"
        self.assertEqual([path.name for path in workflows.glob("*.yml")
                          if "readouts.py" in path.read_text(encoding="utf-8")], [])


class ReviewTests(unittest.TestCase):
    """The readouts waiting for review, and settling one."""

    ROWS = [
        {"id": "2026-11-09-aaaaaaaaaaaa", "key": "BASICR4|SN-ESP32C3-BASICR4-01|1.1.0", "stage": "whole",
         "fingerprint": "1" * 64, "object": "readouts/2026-11-09/a.tar", "received": "2026-11-09T10:00:00Z", "checked": 0,
         "offer": "", "offered": "-"},
        {"id": "2026-11-09-bbbbbbbbbbbb", "key": "BASICR4|SN-ESP32C3-BASICR4-01|1.1.0", "stage": "whole",
         "fingerprint": "2" * 64, "object": "readouts/2026-11-09/b.tar", "received": "2026-11-09T11:00:00Z", "checked": 0,
         "offer": "", "offered": "-"},
        {"id": "2026-11-09-cccccccccccc", "key": "BASICR4|SN-ESP32C3-BASICR4-01|1.1.0", "stage": "whole",
         "fingerprint": "1" * 64, "object": "readouts/2026-11-09/c.tar", "received": "2026-11-09T12:00:00Z", "checked": 0,
         "offer": "", "offered": "-"},
    ]

    def run_with(self, args, rows):
        asked = []

        def fake(path, method="GET", body=None, **kwargs):
            if path == f"/zones?name={cs.ZONE}":
                return [{"id": "z1", "account": {"id": "a1"}}]
            asked.append((path, method, body))
            return [{"results": rows(body), "success": True}]
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(cs, "api", fake), mock.patch.object(cs, "bound_database_id", return_value="u1"), \
                redirect_stdout(out), mock.patch("sys.stderr", err):
            code = readouts.main(args)
        return code, out.getvalue().splitlines(), err.getvalue(), asked

    def test_each_waiting_readout_is_listed_by_key_the_odd_one_marked(self):
        code, lines, _, asked = self.run_with(["review"], lambda body: self.ROWS)
        self.assertEqual(code, 0)
        self.assertEqual(lines[0], "BASICR4|SN-ESP32C3-BASICR4-01|1.1.0 (whole): 3 waiting")
        self.assertEqual([line.endswith("ODD") for line in lines[1:4]], [False, True, False])
        self.assertEqual(lines[-1], "3 waiting for review")
        self.assertEqual(asked[0][0], "/accounts/a1/d1/database/u1/query")
        self.assertIn("review = 'pending'", asked[0][2]["sql"])

    def test_first_stages_are_listed_each_offer_apart_none_odd(self):
        rows = [{**self.ROWS[0], "stage": "first", "fingerprint": "1" * 64, "offer": "1" * 64, "offered": "1.2.0"},
                {**self.ROWS[1], "stage": "first", "fingerprint": "2" * 64, "offer": "2" * 64, "offered": "1.3.0"}]
        _, lines, _, _ = self.run_with(["review"], lambda body: rows)
        self.assertEqual(lines[0], "BASICR4|SN-ESP32C3-BASICR4-01|1.1.0 (first, offered 1.2.0): 1 waiting")
        self.assertEqual(lines[2], "BASICR4|SN-ESP32C3-BASICR4-01|1.1.0 (first, offered 1.3.0): 1 waiting")
        self.assertFalse(any(line.endswith("ODD") for line in lines))

    def test_one_checking_those_taken_as_right_and_not_alike_them_is_marked(self):
        rows = [{**self.ROWS[0], "checked": 1}]
        _, lines, _, asked = self.run_with(["review"], lambda body: rows)
        self.assertTrue(lines[1].endswith("  DISAGREES"), lines[1])
        self.assertIn("checked", asked[0][2]["sql"])

    def test_offers_agreed_are_listed_by_key(self):
        rows = [{"key": "BASICR4|SN-ESP32C3-BASICR4-01|1.1.0", "offered": "1.2.0", "day": "2026-11-09"}]
        code, lines, _, asked = self.run_with(["offers", "basicr4"], lambda body: rows)
        self.assertEqual(code, 0)
        self.assertEqual(lines, ["BASICR4|SN-ESP32C3-BASICR4-01|1.1.0  offered 1.2.0  since 2026-11-09",
                                 "1 offers agreed"])
        self.assertIn("FROM agreed_offers WHERE key LIKE ?1", asked[0][2]["sql"])
        self.assertEqual(asked[0][2]["params"], ["BASICR4|%"])

    def test_one_product_alone(self):
        _, _, _, asked = self.run_with(["review", "basicr4"], lambda body: [])
        self.assertEqual(asked[0][2]["params"], ["BASICR4|%"])

    def test_rotated_lists_the_keys_taken_as_right_from_both_sides_of_the_time(self):
        kept = [dict(row) for row in self.ROWS] + [
            {"id": "2026-11-09-dddddddddddd", "key": "S60TPF|SN-ESP32C3-S60-01|1.0.0", "stage": "whole",
             "fingerprint": "3" * 64, "object": "readouts/2026-11-09/d.tar", "received": "2026-11-09T09:00:00Z"}]
        code, lines, _, asked = self.run_with(["rotated", "2026-11-09T10:30:00Z"], lambda body: kept)
        self.assertEqual(code, 0)
        self.assertEqual(lines[0], "BASICR4|SN-ESP32C3-BASICR4-01|1.1.0 (whole): 3 taken as right, "
                                   "sent both sides of 2026-11-09T10:30:00Z")
        self.assertEqual([line.split()[-1] for line in lines[1:4]], ["before", "after", "after"])
        self.assertEqual(lines[-1], "1 to look at again", "one key all on one side is left out")
        self.assertIn("review IN ('quorum', 'approved')", asked[0][2]["sql"])

    def test_rotated_takes_a_time_as_rotate_prints_it(self):
        code, _, err, asked = self.run_with(["rotated", "yesterday"], lambda body: [])
        self.assertEqual((code, asked), (2, []))
        self.assertIn("not a time as rotate prints it", err)

    @staticmethod
    def database(review="pending", bytes_=1234):
        """The API's database as settle() asks it: the readout, then the change."""
        def rows(body):
            if body["sql"].startswith("SELECT review"):
                return [{"review": review, "bytes": bytes_}]
            if body["sql"].startswith("UPDATE readouts"):
                return [{"id": body["params"][1], "key": "BASICR4|x|1", "review": body["params"][0]}]
            return []
        return rows

    def test_approve_and_reject_settle_one_by_its_reference(self):
        for action, state in (("approve", "approved"), ("reject", "rejected")):
            code, lines, _, asked = self.run_with([action, "2026-11-09-bbbbbbbbbbbb"], self.database())
            self.assertEqual(code, 0)
            self.assertEqual(asked[1][2]["params"], [state, "2026-11-09-bbbbbbbbbbbb"])
            self.assertEqual(lines, [f"2026-11-09-bbbbbbbbbbbb (BASICR4|x|1): {state}"])

    def test_one_settled_from_waiting_gives_back_its_room(self):
        _, _, _, asked = self.run_with(["approve", "2026-11-09-bbbbbbbbbbbb"], self.database("pending", 1234))
        self.assertEqual(asked[2][2]["params"], [1234, "readouts:pending"])
        _, _, _, asked = self.run_with(["reject", "2026-11-09-bbbbbbbbbbbb"], self.database("quorum"))
        self.assertEqual(len(asked), 2, "one agreed already gave its room back")

    def test_what_a_sender_wrote_is_printed_escaped(self):
        code, lines, _, _ = self.run_with(["review"], lambda body: [{**self.ROWS[0], "key": "BAD\x1b[2J|x|1"}])
        self.assertEqual(lines[0], "BAD\\x1b[2J|x|1 (whole): 1 waiting")

    def test_a_reference_not_one_or_not_there_is_said_so(self):
        code, _, err, asked = self.run_with(["reject", "bobby-tables"], lambda body: [])
        self.assertEqual((code, asked), (2, []))
        code, _, err, _ = self.run_with(["reject", "2026-11-09-000000000000"], lambda body: [])
        self.assertEqual(code, 1)
        self.assertIn("no readout 2026-11-09-000000000000", err)


class UnlistedTests(unittest.TestCase):
    """The product models seen that have no page, read from a database made
    from the API's own migrations."""

    def setUp(self):
        import sqlite3
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.rows = 0
        self.addCleanup(self.db.close)
        for name in cs.migration_files():
            self.db.executescript((cs.MIGRATIONS / name).read_text(encoding="utf-8"))

    def seen(self, place, model, day="2026-11-09", by=None, tag="user", quarantined=0, review="pending"):
        """A row of `model` in one place the API keeps a product model, from
        the sender `by` (a new one unless given)."""
        self.rows += 1
        n = self.rows
        by = by or f"by{n}"
        if place == "readouts":
            self.db.execute("INSERT INTO readouts (id, key, stage, sender, fingerprint, bytes, object, received, review) "
                            "VALUES (?, ?, 'first', ?, 'f', 1, 'x', ?, ?)",
                            (f"r{n}", f"{model}|SN-{model}-01|1.0.0", by, f"{day}T10:00:00Z", review))
        elif place in ("reports", "readout_reports"):
            columns = [row[1] for row in self.db.execute(f"PRAGMA table_info({place})") if row[3] and row[4] is None]
            values = {column: "x" for column in columns} | {"id": f"p{n}", "day": day, "tag": tag}
            self.db.execute(f"INSERT INTO {place} ({', '.join([*values, 'model', 'quarantined', 'device_hash'])}) "
                            f"VALUES ({', '.join('?' * (len(values) + 3))})", [*values.values(), model, quarantined, by])
            if place == "readout_reports":
                self.db.execute("UPDATE readout_reports SET stock_model = ? WHERE id = ?", (f"SN-{model}-02", f"p{n}"))
        elif place == "subscriber_devices":
            self.db.execute("INSERT INTO subscriber_devices (who, model, stock_model, first_seen, last_seen) "
                            "VALUES (?, ?, ?, ?, ?)", (by, model, f"SN-{model}-03", f"{day}T08:00:00Z", day))
        else:
            self.db.execute("INSERT INTO wanted_devices (device_hash, model, first_day, last_day, asks) "
                            "VALUES (?, ?, ?, ?, 1)", (by, model, day, day))

    def seen_by_two(self, place, model, **more):
        self.seen(place, model, **more)
        self.seen(place, model, **more)

    def run_it(self):
        def query(sql, params=None):
            return [dict(row) for row in self.db.execute(sql, params or [])]
        out = io.StringIO()
        with mock.patch.object(readouts, "query", query), redirect_stdout(out):
            code = readouts.main(["unlisted"])
        return code, out.getvalue().splitlines()

    PLACES = ("readouts", "reports", "readout_reports", "subscriber_devices", "wanted_devices")
    # Where a sender names its own device by a hash it chooses: never enough.
    CHOSEN = ("reports", "readout_reports", "wanted_devices")
    NONE = "0 product models with no page (devices/README.md, Devices listed without a kind)"

    def test_each_place_a_product_model_is_kept_is_read_and_only_the_unknown_named(self):
        from tools.repo import listed_devices
        for n, place in enumerate(("readouts", "subscriber_devices")):
            self.seen_by_two(place, f"XYZ-{n}", day=f"2026-11-0{n + 1}")
            # A kind's (in lower case), a listed device's and one that is no product's name: all known.
            for known in ("s60tpf", next(iter(listed_devices.load().values())).products[0],
                          listed_devices.NOT_PRODUCTS[0], "-"):
                self.seen_by_two(place, known)
        for place in self.CHOSEN:
            self.seen(place, "XYZ-0", day="2026-11-08")
        self.seen("readouts", "XYZ-1", day="2026-11-08")
        code, lines = self.run_it()
        self.assertEqual(code, readouts.UNLISTED_FOUND)
        rows = [(model, stock, set(places.split(",")), first)
                for model, stock, places, first in (line.split("  ") for line in lines[:-1])]
        self.assertEqual(rows, [("XYZ-0", "SN-XYZ-0-01, SN-XYZ-0-02", {"readouts", *self.CHOSEN}, "2026-11-01"),
                                ("XYZ-1", "SN-XYZ-1-01, SN-XYZ-1-03", {"readouts", "subscriber_devices"}, "2026-11-02")])
        self.assertEqual(lines[-1], "2 product models with no page (devices/README.md, Devices listed without a kind)")

    def test_one_sender_of_each_kind_is_not_enough_and_a_device_never_counts(self):
        # One readout's sender and one address, with any number of devices
        # reporting and asked of: a device is a hash its sender chooses.
        for place in self.PLACES:
            self.seen(place, "XYZ-1", by="one")
        for place in self.CHOSEN:
            for _ in range(5):
                self.seen(place, "XYZ-1")
        self.assertEqual(self.run_it(), (0, [self.NONE]))
        self.seen("subscriber_devices", "XYZ-1", by="two")
        self.assertEqual(self.run_it()[0], readouts.UNLISTED_FOUND)

    def test_a_readout_that_passed_review_is_enough_alone_and_a_rejected_one_counts_for_nothing(self):
        self.seen_by_two("readouts", "XYZ-1", review="rejected")
        self.seen("readouts", "XYZ-1")
        self.seen("readouts", "XYZ-2", review="approved")
        self.assertEqual(self.run_it(), (readouts.UNLISTED_FOUND, ["XYZ-2  SN-XYZ-2-01  readouts  2026-11-09", "1 "
                                                                   + self.NONE[2:]]))

    def test_what_is_seen_after_today_is_not_counted(self):
        self.seen_by_two("readouts", "XYZ-1", day="2999-01-01")
        self.assertEqual(self.run_it(), (0, [self.NONE]))

    def test_the_maintainers_reports_and_those_held_for_review_are_left_out(self):
        self.seen_by_two("readouts", "XYZ-1")
        self.seen("reports", "XYZ-1", day="2026-11-01", tag="dev")
        self.seen("readout_reports", "XYZ-1", day="2026-11-01", quarantined=1)
        self.assertEqual(self.run_it()[1][0], "XYZ-1  SN-XYZ-1-01  readouts  2026-11-09")

    def test_a_settings_error_exits_apart_from_unlisted_models(self):
        self.assertNotIn(readouts.UNLISTED_FOUND, (0, 1, 2))
        err = io.StringIO()
        with mock.patch.object(readouts, "query", side_effect=cs.SettingsError("no token")), \
                mock.patch("sys.stderr", err):
            self.assertEqual(readouts.main(["unlisted"]), 1)
        self.assertIn("no token", err.getvalue())

    def test_what_a_sender_wrote_reaches_the_terminal_escaped(self):
        self.seen_by_two("subscriber_devices", "XYZ\x1b[2J")
        _, lines = self.run_it()
        self.assertTrue(lines[0].startswith("XYZ\\x1b[2J  "), lines[0])
