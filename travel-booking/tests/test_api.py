"""test_api.py - automated checks. Run from the project folder:  python3 -m unittest -v tests.test_api
Each test starts a real server on a free port with a throw-away database, then checks BOTH the
HTTP response AND the data actually stored (a 201 alone does not prove the result is correct)."""
import http.client, json, sqlite3, sys, tempfile, threading, unittest
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "server"))
import logic, server

server.Handler.log_message = lambda *args: None   # keep test output quiet


class ApiTests(unittest.TestCase):
    # ---------- helpers ----------
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = str(Path(self.tmp.name) / "test.db")
        self.start()
        server.recent_writes.clear()
        logic.APPROVAL_DELAY_SECONDS = 3600   # nothing auto-approves unless a test asks for it

    def tearDown(self):
        self.stop()
        self.tmp.cleanup()

    def start(self):
        self.httpd = server.make_server(self.db, port=0)   # port 0 = pick a free port
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def call(self, method, path, body=None, headers=None, raw=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        headers = dict(headers or {})
        if body is not None:
            raw = json.dumps(body)
            headers.setdefault("Content-Type", "application/json")
        conn.request(method, path, raw, headers)
        resp = conn.getresponse()
        data = resp.read()
        conn.close()
        is_json = resp.getheader("Content-Type", "").startswith("application/json")
        return resp.status, (json.loads(data) if data and is_json else None), resp

    def sql(self, query, *args):   # look at the REAL stored data
        con = sqlite3.connect(self.db)
        try:
            return con.execute(query, args).fetchall()
        finally:
            con.close()

    def book(self, **changes):
        payload = {"trip_id": 1, "name": "Amira Hassan", "email": "amira@example.com", "travelers": 2}
        payload.update(changes)
        return self.call("POST", "/api/bookings", payload)

    def make_trip(self, capacity, days=10):   # a custom trip for business-rule tests
        con = sqlite3.connect(self.db)
        cur = con.execute("INSERT INTO trips (destination,country,category,price,depart_date,nights,capacity,description)"
                          " VALUES ('Test','Land','city',100,?,3,?,'x')",
                          ((date.today() + timedelta(days=days)).isoformat(), capacity))
        con.commit()
        con.close()
        return cur.lastrowid

    # ---------- J1: browse ----------
    def test_list_trips(self):
        status, body, resp = self.call("GET", "/api/trips")
        self.assertEqual(status, 200)
        self.assertEqual(len(body["trips"]), 8)
        self.assertIn("seats_left", body["trips"][0])
        self.assertTrue(resp.getheader("Content-Type").startswith("application/json"))

    # ---------- J2: create (positive + negative) ----------
    def test_create_valid_booking_is_stored(self):
        status, body, resp = self.book()
        self.assertEqual(status, 201)
        self.assertEqual(resp.getheader("Location"), "/api/bookings/%d" % body["booking"]["id"])
        self.assertEqual(self.sql("SELECT name,email,travelers,status FROM bookings"),
                         [("Amira Hassan", "amira@example.com", 2, "pending")])   # real stored data

    def test_invalid_input_is_rejected_and_nothing_saved(self):
        for bad in ({"email": "nope"}, {"name": "A"}, {"travelers": 0}, {"travelers": 7},
                    {"travelers": "2"}, {"trip_id": "1"}, {"name": 123}):
            status, body, _ = self.book(**bad)
            self.assertEqual(status, 422, bad)
            self.assertEqual(body["code"], "VALIDATION_FAILED")
            self.assertTrue(body["fields"])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM bookings"), [(0,)])

    def test_malformed_requests(self):
        json_h = {"Content-Type": "application/json"}
        self.assertEqual(self.call("POST", "/api/bookings", raw="{oops", headers=json_h)[0], 400)
        self.assertEqual(self.call("POST", "/api/bookings", raw="[1,2]", headers=json_h)[0], 400)
        self.assertEqual(self.call("POST", "/api/bookings", raw="x=1", headers={"Content-Type": "text/plain"})[0], 415)
        self.assertEqual(self.call("POST", "/api/bookings", raw="x" * 20000, headers=json_h)[0], 413)
        self.assertEqual(self.call("GET", "/api/nothing")[0], 404)
        self.assertEqual(self.call("PUT", "/api/bookings")[0], 405)

    def test_unknown_trip_is_404(self):
        self.assertEqual(self.book(trip_id=9999)[0], 404)

    # ---------- business rules ----------
    def test_duplicate_active_booking_is_409(self):
        self.assertEqual(self.book()[0], 201)
        status, body, _ = self.book()
        self.assertEqual((status, body["code"]), (409, "DUPLICATE"))
        self.assertEqual(self.sql("SELECT COUNT(*) FROM bookings"), [(1,)])

    def test_business_rule_capacity_and_cancel_frees_seats(self):
        trip = self.make_trip(capacity=3)
        self.assertEqual(self.book(trip_id=trip, travelers=2)[0], 201)
        status, body, _ = self.book(trip_id=trip, email="b@example.com", travelers=2)   # only 1 left
        self.assertEqual((status, body["code"]), (409, "SOLD_OUT"))
        self.assertEqual(self.sql("SELECT SUM(travelers) FROM bookings"), [(2,)])       # rejected = unchanged
        booking_id = self.sql("SELECT id FROM bookings")[0][0]
        self.call("PATCH", "/api/bookings/%d" % booking_id, {"status": "cancelled", "email": "amira@example.com"})
        seats = {t["id"]: t["seats_left"] for t in self.call("GET", "/api/trips")[1]["trips"]}
        self.assertEqual(seats[trip], 3)                                                  # seats came back

    def test_departed_trip_is_rejected(self):
        trip = self.make_trip(capacity=5, days=-1)
        self.assertEqual(self.book(trip_id=trip)[1]["code"], "TRIP_DEPARTED")

    def test_last_seat_race_only_one_wins(self):
        trip = self.make_trip(capacity=1)
        results = []
        def attempt(i):
            results.append(self.book(trip_id=trip, email="user%d@example.com" % i, travelers=1)[0])
        threads = [threading.Thread(target=attempt, args=(i,)) for i in range(6)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(sorted(results), [201] + [409] * 5)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM bookings WHERE trip_id=?", trip), [(1,)])

    # ---------- J3: review / update (simulated approval, cancel, delete) ----------
    def test_pending_becomes_approved_after_delay(self):
        self.book()
        get = lambda: self.call("GET", "/api/bookings?email=amira@example.com")[1]["bookings"][0]["status"]
        self.assertEqual(get(), "pending")
        logic.APPROVAL_DELAY_SECONDS = 0           # pretend the delay has passed
        self.assertEqual(get(), "approved")
        self.assertEqual(self.sql("SELECT status FROM bookings"), [("approved",)])   # stored, not just displayed

    def test_cancel_then_delete(self):
        self.book()
        path = "/api/bookings/1"
        self.assertEqual(self.call("DELETE", path + "?email=amira@example.com")[0], 409)   # must cancel first
        self.assertEqual(self.call("PATCH", path, {"status": "cancelled", "email": "amira@example.com"})[0], 200)
        self.assertEqual(self.call("PATCH", path, {"status": "cancelled", "email": "amira@example.com"})[0], 409)
        self.assertEqual(self.call("PATCH", path, {"status": "approved", "email": "amira@example.com"})[0], 422)
        self.assertEqual(self.call("DELETE", path + "?email=amira@example.com")[0], 204)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM bookings"), [(0,)])

    # ---------- persistence ----------
    def test_data_survives_restart(self):
        self.book()
        self.stop()
        self.start()                               # a brand-new server on the same database file
        bookings = self.call("GET", "/api/bookings?email=amira@example.com")[1]["bookings"]
        self.assertEqual(len(bookings), 1)

    # ---------- security controls ----------
    def test_other_users_cannot_change_a_booking(self):
        self.book()
        status, body, _ = self.call("PATCH", "/api/bookings/1", {"status": "cancelled", "email": "evil@example.com"})
        self.assertEqual((status, body["code"]), (403, "FORBIDDEN"))
        self.assertEqual(self.call("DELETE", "/api/bookings/1?email=evil@example.com")[0], 403)
        self.assertEqual(self.sql("SELECT status FROM bookings"), [("pending",)])   # unchanged

    def test_sql_injection_text_is_stored_as_plain_data(self):
        attack = "x'); DROP TABLE bookings;--"
        self.assertEqual(self.book(name=attack)[0], 201)
        self.assertEqual(self.sql("SELECT name FROM bookings"), [(attack,)])        # table still exists
        self.assertEqual(self.call("GET", "/api/bookings?email=%27%20OR%20%271%27%3D%271")[0], 422)

    def test_cross_site_write_is_refused(self):
        status, body, _ = self.call("POST", "/api/bookings", {"trip_id": 1, "name": "Eve Evans",
            "email": "eve@example.com", "travelers": 1}, headers={"Origin": "http://evil.example"})
        self.assertEqual((status, body["code"]), (403, "ORIGIN_DENIED"))
        self.assertEqual(self.sql("SELECT COUNT(*) FROM bookings"), [(0,)])

    def test_path_traversal_blocked_and_headers_present(self):
        self.assertEqual(self.call("GET", "/../server/logic.py")[0], 404)
        self.assertEqual(self.call("GET", "/%2e%2e/server/logic.py")[0], 404)
        status, _, resp = self.call("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("default-src 'self'", resp.getheader("Content-Security-Policy"))
        self.assertEqual(resp.getheader("X-Content-Type-Options"), "nosniff")

    def test_rate_limit(self):
        old, server.WRITE_LIMIT = server.WRITE_LIMIT, 3
        try:
            codes = [self.book(name="A")[0] for _ in range(4)]
        finally:
            server.WRITE_LIMIT = old
        self.assertEqual(codes, [422, 422, 422, 429])


if __name__ == "__main__":
    unittest.main(verbosity=2)
