"""server.py - small HTTP server: routing, request parsing, security checks, static files.
Run:  python3 server/server.py [--host 127.0.0.1] [--port 8000] [--db data/travel.db]"""
import argparse, json, mimetypes, re, sqlite3, time, traceback
from collections import defaultdict, deque
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs

import logic
from logic import ApiError

ROOT = Path(__file__).resolve().parent.parent
PUBLIC = ROOT / "public"
MAX_BODY = 10_000                 # bytes; larger bodies are refused (413)
WRITE_LIMIT, WINDOW = 30, 60      # at most 30 write requests per minute per client (429)
recent_writes = defaultdict(deque)

# Route table: HTTP method + path pattern -> handler name (Lecture 6: a route is method + path)
ROUTES = [
    ("GET", r"/api/trips", "trips_list"),
    ("GET", r"/api/bookings", "bookings_list"),
    ("POST", r"/api/bookings", "bookings_create"),
    ("PATCH", r"/api/bookings/(\d+)", "bookings_update"),
    ("DELETE", r"/api/bookings/(\d+)", "bookings_delete"),
]


class Handler(BaseHTTPRequestHandler):
    db_path = None  # filled in by make_server()

    # --- entry points: every method goes through the same function ---
    def do_GET(self): self.handle_request("GET")
    def do_POST(self): self.handle_request("POST")
    def do_PATCH(self): self.handle_request("PATCH")
    def do_DELETE(self): self.handle_request("DELETE")
    def do_PUT(self): self.handle_request("PUT")

    def handle_request(self, method):
        try:
            url = urlparse(self.path)
            if url.path.startswith("/api/"):
                self.handle_api(method, url)
            elif method == "GET":
                self.serve_static(url.path)
            else:
                raise ApiError(405, "METHOD_NOT_ALLOWED", "Method not allowed.")
        except ApiError as e:   # expected problems -> controlled JSON error
            self.send_json(e.status, {"ok": False, "code": e.code, "message": e.message, "fields": e.fields})
        except sqlite3.OperationalError:   # e.g. database busy
            self.send_json(503, {"ok": False, "code": "BUSY", "message": "Server busy, try again."})
        except Exception:   # unexpected: log details, never leak them to the client
            traceback.print_exc()
            self.send_json(500, {"ok": False, "code": "SERVER_ERROR", "message": "Internal server error."})

    def handle_api(self, method, url):
        known_path = False
        for m, pattern, name in ROUTES:
            match = re.fullmatch(pattern, url.path)
            if match:
                known_path = True
                if m == method:
                    if method != "GET":
                        self.check_write_allowed()
                    return getattr(self, name)(url, *match.groups())
        if known_path:
            raise ApiError(405, "METHOD_NOT_ALLOWED", "Method not allowed for this route.")
        raise ApiError(404, "NOT_FOUND", "Unknown API route.")

    # --- security checks for every state-changing request ---
    def check_write_allowed(self):
        origin = self.headers.get("Origin")   # CSRF defence: browsers send Origin on cross-site writes
        if origin and urlparse(origin).netloc != self.headers.get("Host"):
            raise ApiError(403, "ORIGIN_DENIED", "Cross-site request refused.")
        now, hits = time.time(), recent_writes[self.client_address[0]]
        while hits and now - hits[0] > WINDOW:
            hits.popleft()
        if len(hits) >= WRITE_LIMIT:
            raise ApiError(429, "RATE_LIMITED", "Too many requests, slow down.")
        hits.append(now)

    def read_json(self):
        if self.headers.get("Content-Type", "").split(";")[0].strip().lower() != "application/json":
            raise ApiError(415, "UNSUPPORTED_MEDIA_TYPE", "Send Content-Type: application/json.")
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            raise ApiError(411, "LENGTH_REQUIRED", "Content-Length header is required.")
        if not 0 <= length <= MAX_BODY:
            raise ApiError(413, "PAYLOAD_TOO_LARGE", "Request body is too large.")
        try:
            return json.loads(self.rfile.read(length) or b"null")
        except ValueError:
            raise ApiError(400, "BAD_JSON", "Request body is not valid JSON.")

    @contextmanager
    def db(self):
        con = logic.connect(self.db_path)
        try:
            yield con
        finally:
            con.close()

    # --- route handlers: parse -> call logic -> choose status code ---
    def trips_list(self, url):
        with self.db() as con:
            self.send_json(200, {"ok": True, "trips": logic.list_trips(con)})

    def bookings_list(self, url):
        email = parse_qs(url.query).get("email", [""])[0]
        with self.db() as con:
            self.send_json(200, {"ok": True, "bookings": logic.list_bookings(con, email)})

    def bookings_create(self, url):
        data = self.read_json()
        with self.db() as con:
            booking = logic.create_booking(con, data)
        self.send_json(201, {"ok": True, "booking": booking}, {"Location": "/api/bookings/%d" % booking["id"]})

    def bookings_update(self, url, booking_id):
        data = self.read_json()
        with self.db() as con:
            booking = logic.cancel_booking(con, int(booking_id), data)
        self.send_json(200, {"ok": True, "booking": booking})

    def bookings_delete(self, url, booking_id):
        email = parse_qs(url.query).get("email", [""])[0]
        with self.db() as con:
            logic.delete_booking(con, int(booking_id), email)
        self.send_json(204, None)

    # --- responses ---
    def send_security_headers(self):
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")

    def send_json(self, status, payload, extra=None):
        body = b"" if payload is None else json.dumps(payload).encode()
        self.send_response(status)
        if payload is not None:
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.send_security_headers()
        self.end_headers()
        self.wfile.write(body)

    def serve_static(self, path):
        target = (PUBLIC / ("index.html" if path == "/" else path.lstrip("/"))).resolve()
        if PUBLIC not in target.parents or not target.is_file():   # blocks ../ path traversal
            raise ApiError(404, "NOT_FOUND", "Page not found.")
        body = target.read_bytes()
        ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", ctype + ("; charset=utf-8" if ctype.startswith("text/") else ""))
        self.send_header("Content-Length", str(len(body)))
        self.send_security_headers()
        self.end_headers()
        self.wfile.write(body)


def make_server(db_path, host="127.0.0.1", port=8000):
    logic.init_db(db_path)   # creates tables + seed data on first run only
    handler = type("BoundHandler", (Handler,), {"db_path": str(db_path)})
    return ThreadingHTTPServer((host, port), handler)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="Wanderly travel booking server")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--db", default=str(ROOT / "data" / "travel.db"))
    a = p.parse_args()
    httpd = make_server(a.db, a.host, a.port)
    print("Wanderly running at http://%s:%d  (Ctrl+C to stop)" % (a.host, a.port))
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
