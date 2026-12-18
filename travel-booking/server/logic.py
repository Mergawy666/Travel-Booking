"""logic.py - validation, business rules and SQLite access.
No HTTP code lives here, so every rule can be tested on its own (Lecture 9 + 10)."""
import re, sqlite3, time
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path

APPROVAL_DELAY_SECONDS = 20   # simulated review time: pending -> approved
MAX_TRAVELERS = 6
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class ApiError(Exception):
    """An expected failure. Carries the HTTP status and a machine-readable code."""
    def __init__(self, status, code, message, fields=None):
        super().__init__(message)
        self.status, self.code, self.message, self.fields = status, code, message, fields or {}


# ---------- Database: schema + made-up seed data ----------
SCHEMA = """
CREATE TABLE IF NOT EXISTS trips (
  id INTEGER PRIMARY KEY,
  destination TEXT NOT NULL, country TEXT NOT NULL,
  category TEXT NOT NULL CHECK (category IN ('beach','city','adventure','culture')),
  price INTEGER NOT NULL CHECK (price > 0),            -- USD per traveler
  depart_date TEXT NOT NULL, nights INTEGER NOT NULL CHECK (nights > 0),
  capacity INTEGER NOT NULL CHECK (capacity > 0),      -- seats; availability is DERIVED
  description TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS bookings (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  trip_id INTEGER NOT NULL REFERENCES trips(id),
  name TEXT NOT NULL, email TEXT NOT NULL,
  travelers INTEGER NOT NULL CHECK (travelers BETWEEN 1 AND 6),
  status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','approved','cancelled')),
  created_at INTEGER NOT NULL);                        -- unix seconds
"""
# destination, country, category, price, days from today, nights, capacity, description
SEED = [
    ("Santorini", "Greece", "beach", 1450, 30, 6, 12, "Whitewashed villages, caldera sunsets and a sailing day."),
    ("Kyoto", "Japan", "culture", 1980, 45, 8, 10, "Temples, tea houses and a guided bamboo-forest walk."),
    ("Lisbon", "Portugal", "city", 890, 21, 4, 15, "Tram rides, tiled streets and a custard-tart tour."),
    ("Banff", "Canada", "adventure", 1620, 60, 7, 8, "Alpine lakes, glacier hikes and a mountain gondola."),
    ("Marrakech", "Morocco", "culture", 760, 25, 5, 14, "Souk tours, a desert night camp and a cooking class."),
    ("Bali", "Indonesia", "beach", 1180, 50, 7, 16, "Rice terraces, surf lessons and a sunrise volcano trek."),
    ("New York", "USA", "city", 1350, 35, 5, 20, "Skyline views, a Broadway night and a food crawl."),
    ("Patagonia", "Argentina", "adventure", 2250, 75, 9, 6, "Trekking among granite peaks and glaciers."),
]


def connect(path):
    """One connection per request. isolation_level=None = we control transactions."""
    con = sqlite3.connect(path, timeout=5, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")   # SQLite ignores foreign keys unless enabled
    return con


def init_db(path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    con = connect(path)
    con.executescript(SCHEMA)
    if con.execute("SELECT COUNT(*) FROM trips").fetchone()[0] == 0:
        for d, c, cat, price, days, nights, cap, desc in SEED:
            when = (date.today() + timedelta(days=days)).isoformat()
            con.execute("INSERT INTO trips (destination,country,category,price,depart_date,nights,capacity,description)"
                        " VALUES (?,?,?,?,?,?,?,?)", (d, c, cat, price, when, nights, cap, desc))
    con.close()


@contextmanager
def transaction(con):
    """Take the write lock BEFORE reading, so two people cannot grab the last seat (Lecture 10)."""
    con.execute("BEGIN IMMEDIATE")
    try:
        yield
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")   # any failure = nothing is saved
        raise


# ---------- Level 1: input validation (shape of the data) ----------
def clean_email(value):
    value = value.strip().lower() if isinstance(value, str) else ""
    return value if len(value) <= 120 and EMAIL_RE.match(value) else None


def validate_booking(data):
    if not isinstance(data, dict):
        raise ApiError(400, "BAD_JSON", "Request body must be a JSON object.")
    errors = {}
    trip_id, travelers = data.get("trip_id"), data.get("travelers")
    name = data.get("name").strip() if isinstance(data.get("name"), str) else ""
    email = clean_email(data.get("email"))
    if not isinstance(trip_id, int) or isinstance(trip_id, bool):
        errors["trip_id"] = "Choose a trip."
    if not 2 <= len(name) <= 60:
        errors["name"] = "Name must be 2-60 characters."
    if email is None:
        errors["email"] = "Enter a valid email address."
    if not isinstance(travelers, int) or isinstance(travelers, bool) or not 1 <= travelers <= MAX_TRAVELERS:
        errors["travelers"] = "Travelers must be a whole number from 1 to %d." % MAX_TRAVELERS
    if errors:
        raise ApiError(422, "VALIDATION_FAILED", "Please fix the highlighted fields.", errors)
    return {"trip_id": trip_id, "name": name, "email": email, "travelers": travelers}


# ---------- Reading data ----------
SEATS_SQL = ("t.capacity - COALESCE((SELECT SUM(b.travelers) FROM bookings b "
             "WHERE b.trip_id = t.id AND b.status != 'cancelled'), 0)")  # seats are calculated, never stored


def list_trips(con):
    return [dict(r) for r in con.execute(
        "SELECT t.*, %s AS seats_left FROM trips t ORDER BY t.depart_date" % SEATS_SQL)]


BOOKING_SQL = ("SELECT b.id, b.trip_id, t.destination, t.depart_date, b.name, b.email, b.travelers, "
               "t.price * b.travelers AS total, b.status, b.created_at "
               "FROM bookings b JOIN trips t ON t.id = b.trip_id ")


def approve_due(con):
    """SIMULATION: pending bookings older than the delay become approved (and stay stored that way)."""
    con.execute("UPDATE bookings SET status='approved' WHERE status='pending' AND created_at <= ?",
                (int(time.time()) - APPROVAL_DELAY_SECONDS,))


def list_bookings(con, email):
    email = clean_email(email)
    if email is None:
        raise ApiError(422, "VALIDATION_FAILED", "Enter a valid email address.", {"email": "Enter a valid email address."})
    approve_due(con)
    return [dict(r) for r in con.execute(BOOKING_SQL + "WHERE b.email = ? ORDER BY b.id DESC", (email,))]


def get_booking(con, booking_id):
    row = con.execute(BOOKING_SQL + "WHERE b.id = ?", (booking_id,)).fetchone()
    return dict(row) if row else None


# ---------- Level 2: business rules + writes (all inside one transaction) ----------
def create_booking(con, data):
    b = validate_booking(data)
    with transaction(con):
        trip = con.execute("SELECT t.*, %s AS seats_left FROM trips t WHERE t.id = ?" % SEATS_SQL,
                           (b["trip_id"],)).fetchone()
        # Rules are checked in a fixed order; the first failure wins and NOTHING is saved.
        if trip is None:
            raise ApiError(404, "TRIP_NOT_FOUND", "That trip does not exist.")
        if trip["depart_date"] <= date.today().isoformat():
            raise ApiError(409, "TRIP_DEPARTED", "This trip has already departed.")
        if con.execute("SELECT 1 FROM bookings WHERE trip_id=? AND email=? AND status!='cancelled'",
                       (b["trip_id"], b["email"])).fetchone():
            raise ApiError(409, "DUPLICATE", "You already have an active booking for this trip.")
        if b["travelers"] > trip["seats_left"]:
            raise ApiError(409, "SOLD_OUT", "Only %d seat(s) left on this trip." % trip["seats_left"])
        cur = con.execute("INSERT INTO bookings (trip_id,name,email,travelers,created_at) VALUES (?,?,?,?,?)",
                          (b["trip_id"], b["name"], b["email"], b["travelers"], int(time.time())))
        new_id = cur.lastrowid
    return get_booking(con, new_id)


def _owned_booking(con, booking_id, email):
    """Shared by update + delete: the booking must exist and belong to this email."""
    approve_due(con)
    row = con.execute("SELECT * FROM bookings WHERE id = ?", (booking_id,)).fetchone()
    if row is None:
        raise ApiError(404, "BOOKING_NOT_FOUND", "Booking not found.")
    if clean_email(email) != row["email"]:
        raise ApiError(403, "FORBIDDEN", "This booking belongs to another email address.")
    return row


def cancel_booking(con, booking_id, data):
    if not isinstance(data, dict) or data.get("status") != "cancelled":
        raise ApiError(422, "VALIDATION_FAILED", "The only allowed change is status = 'cancelled'.")
    with transaction(con):
        row = _owned_booking(con, booking_id, data.get("email"))
        if row["status"] == "cancelled":
            raise ApiError(409, "ALREADY_CANCELLED", "This booking is already cancelled.")
        con.execute("UPDATE bookings SET status='cancelled' WHERE id = ?", (booking_id,))
    return get_booking(con, booking_id)


def delete_booking(con, booking_id, email):
    with transaction(con):
        row = _owned_booking(con, booking_id, email)
        if row["status"] != "cancelled":
            raise ApiError(409, "NOT_CANCELLED", "Cancel the booking before deleting it.")
        con.execute("DELETE FROM bookings WHERE id = ?", (booking_id,))
