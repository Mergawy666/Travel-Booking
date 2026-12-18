# Wanderly – Travel Booking (CSE362c / CSE5531 Final Project)

A one-page travel booking web application with a **vanilla JavaScript** frontend and a **Python + SQLite**
backend. Users browse trips, request a booking, and watch it move from **Pending approval** to **Approved**
(a review simulated after 20 seconds), then cancel and delete it.
All trips and prices are made up. There are no logins and no real payments.

**Requirements:** Python 3.8 or newer. No `pip install` is needed: `http.server`, `sqlite3`, `json` and
`unittest` are all part of the Python standard library.

---

## 1. The web application

### Features (three user journeys)
| | Journey | What the user does | What happens end to end |
|---|---|---|---|
| **J1** | Browse | Types in the search box, picks a category, sets a max price | `GET /api/trips` loads trips once; JS filters the list held in `state` and re-renders it instantly |
| **J2** | Create | Fills in "Book a trip" and presses *Request booking* | `POST /api/bookings` → server validates → rules checked in one transaction → row saved in SQLite → `201 Created` → trip list and seats refresh |
| **J3** | Review / update | Enters their email under "My bookings" | `GET /api/bookings?email=` auto-approves pending bookings older than 20 s; user can **Cancel** (`PATCH`) and then **Delete** (`DELETE`) |

Other features: live price preview, seats-left counter (with "Sold out" state), field-level error
messages from the server, status polling every 5 s, keyboard-accessible and responsive layout.

### Architecture
```
Browser (public/)                          Python server (server/)                    Database (data/)
index.html + css                           server.py                                  travel.db (SQLite)
js/main.js   events → state → render  ──►  routing, JSON parsing, security checks ─►  trips, bookings
js/state.js  single source of truth  fetch  status codes, static files           │
js/render.js state → DOM (textContent)     logic.py                              │
js/api.js    the only file using fetch ◄── validation, business rules, SQL  ◄────┘
                                     JSON
```
- **Frontend** – plain HTML/CSS and ES modules, no framework. Flow: *event → update `state` → derive data →
  render*. All text is inserted with `textContent` (never `innerHTML`) to prevent XSS.
- **Backend** – `ThreadingHTTPServer` from the standard library. `server.py` deals only with HTTP;
  `logic.py` holds every rule and all SQL, with no HTTP code, so each rule can be tested on its own.
- **Database** – SQLite with two tables. `seats_left` is **never stored**; it is calculated as
  `capacity − SUM(travelers of non-cancelled bookings)`. `BEGIN IMMEDIATE` transactions stop two users
  taking the last seat at the same time.

### API endpoints
| Method + path | Body / query | Success | Possible errors |
|---|---|---|---|
| `GET /api/trips` | – | `200` list of trips with derived `seats_left` | – |
| `GET /api/bookings?email=` | email in query | `200` list (also runs the simulated approval) | 422 |
| `POST /api/bookings` | `{trip_id, name, email, travelers}` | `201` + `Location: /api/bookings/<id>` | 400, 403, 404, 409, 411, 413, 415, 422, 429 |
| `PATCH /api/bookings/<id>` | `{"status":"cancelled", email}` | `200` updated booking | 403, 404, 409, 422 |
| `DELETE /api/bookings/<id>?email=` | email in query (cancelled bookings only) | `204` no body | 403, 404, 409 |

Every error has the same shape: `{"ok": false, "code": "SOLD_OUT", "message": "...", "fields": {}}`.

### Validation and business rules (always enforced on the server)
1. **Input shape (400/422):** body is a JSON object; `trip_id` integer; name 2–60 chars; valid email
   (≤120 chars); `travelers` integer 1–6.
2. **Business rules, in this order, inside one transaction (404/409):** trip exists → has not departed →
   no active duplicate for the same email + trip → enough seats left. The first failure wins and
   **nothing is saved**.
3. **State rules:** the only allowed update is `status = "cancelled"`; a booking can be deleted only after
   it is cancelled.

### Security controls
| Threat | Control | Proven by test |
|---|---|---|
| SQL injection | parameterised SQL (`?` placeholders) | `test_sql_injection_text_is_stored_as_plain_data` |
| XSS | `textContent` rendering + `Content-Security-Policy` header | `test_path_traversal_blocked_and_headers_present` |
| Changing someone else's booking | email ownership check → 403 | `test_other_users_cannot_change_a_booking` |
| Cross-site writes (CSRF) | foreign `Origin` header refused → 403 | `test_cross_site_write_is_refused` |
| Path traversal | resolved file must stay inside `public/` → 404 | `test_path_traversal_blocked_and_headers_present` |
| Flooding / huge bodies | 30 writes/min per client → 429; 10 KB body limit → 413 | `test_rate_limit`, `test_malformed_requests` |
| Information leaks | generic 500 message; details only in the server log | manual |

---

## 2. Repository structure
```
travel-booking/
├── README.md                 This file
├── .gitignore                Ignores data/*.db, __pycache__/ and *.pyc
├── public/                   Everything the browser downloads (served by server.py)
│   ├── index.html            The single page: filter form, trip list, booking form, "My bookings"
│   ├── css/styles.css        Layout (1 column on phones, 2 on wide screens), focus rings, badges
│   └── js/
│       ├── main.js           Entry point: wires events → state → render; submit, cancel, delete, 5 s polling
│       ├── state.js          Single source of truth (trips, bookings, filters, errors) + derived data
│       │                     (visibleTrips, previewTotal)
│       ├── render.js         Builds DOM from state using textContent only (XSS-safe)
│       └── api.js            The only file that calls fetch(); turns 4xx/5xx into JS errors
├── server/
│   ├── server.py             HTTP server: route table, JSON parsing, Origin + rate-limit checks,
│   │                         security headers, static files, maps ApiError → HTTP status
│   ├── logic.py              Schema + seed data, validation, business rules, transactions, all SQL
│   └── __pycache__/          Python bytecode cache (generated automatically)
├── data/
│   ├── .gitkeep              Keeps the folder in git
│   └── travel.db             SQLite database (8 seeded trips). Created automatically on first run
│                             if missing; ignored by git
├── tests/
│   └── test_api.py           17 automated tests; each starts a real server with a temporary database
└── evidence/
    ├── test-results.txt      Saved output of the 17 tests (all OK)
    └── curl-smoke.txt        Saved manual smoke test: page + JS served, valid 201, invalid 422,
                              data still there after a server restart
```

---

## 3. Setup and running

Open a terminal **inside the `travel-booking` folder** (the one containing `server/` and `public/`).

**Windows (Command Prompt or PowerShell)**
```bat
cd path\to\travel-booking
python --version
python server\server.py
```
(If `python` is not found, use `py` instead: `py server\server.py`.)

**macOS / Linux**
```bash
cd path/to/travel-booking
python3 --version
python3 server/server.py
```

Then open **http://127.0.0.1:8000** in a browser. Stop the server with `Ctrl+C`.

Options: `--host 0.0.0.0` (reach it from another device on the network), `--port 8080` (if 8000 is busy),
`--db path/to/other.db` (use a different database file).

**Reset the data:** stop the server, delete `data/travel.db`, start again – the tables and 8 trips are
re-created automatically.

**Troubleshooting (Windows):** if the page loads but shows no trips and the browser console reports a
module with MIME type `text/plain`, the Windows registry maps `.js` to `text/plain`. Set
`HKEY_CLASSES_ROOT\.js` → `Content Type` to `text/javascript` and restart the server.

---

## 4. Testing evidence

### Run the automated tests
The tests start their **own** server on a free port with a **temporary** database, so they never touch
`data/travel.db` and do not need the main server to be running.

```bat
:: Windows
python -m unittest -v tests.test_api
```
```bash
# macOS / Linux
python3 -m unittest -v tests.test_api
```
Expected ending: `Ran 17 tests in ~9s` and `OK`.

### What the 17 tests cover
Each test checks the HTTP response **and** the data actually stored in SQLite.

| Area | Tests |
|---|---|
| J1 Browse | `test_list_trips` |
| J2 Create (valid + invalid) | `test_create_valid_booking_is_stored`, `test_invalid_input_is_rejected_and_nothing_saved`, `test_malformed_requests`, `test_unknown_trip_is_404` |
| Business rules | `test_duplicate_active_booking_is_409`, `test_business_rule_capacity_and_cancel_frees_seats`, `test_departed_trip_is_rejected`, `test_last_seat_race_only_one_wins` (6 threads, 1 winner) |
| J3 Review / update | `test_pending_becomes_approved_after_delay`, `test_cancel_then_delete` |
| Persistence | `test_data_survives_restart` |
| Security | `test_other_users_cannot_change_a_booking`, `test_sql_injection_text_is_stored_as_plain_data`, `test_cross_site_write_is_refused`, `test_path_traversal_blocked_and_headers_present`, `test_rate_limit` |

### Saved evidence
- **`evidence/test-results.txt`** – full verbose output of the suite: all **17 tests `ok`**, `Ran 17 tests in 9.202s`, `OK`.
- **`evidence/curl-smoke.txt`** – manual smoke test against a running server:
  - `GET /` → `200 text/html`; `GET /js/main.js` → `200 text/javascript` (frontend is served correctly)
  - valid booking → `201 Created` with `Location: /api/bookings/1` and a `pending` booking (total $2,900)
  - invalid booking → `422 Unprocessable Entity` with per-field messages for name, email and travelers
  - server restarted → the same booking is still returned (data persists in SQLite)

### Manual check with curl (optional, server running in another terminal)
```bash
curl -i http://127.0.0.1:8000/api/trips
curl -i -X POST http://127.0.0.1:8000/api/bookings -H "Content-Type: application/json" -d "{\"trip_id\":1,\"name\":\"Amira Hassan\",\"email\":\"amira@example.com\",\"travelers\":2}"
curl -i "http://127.0.0.1:8000/api/bookings?email=amira@example.com"
```
(On Windows run these in **Command Prompt** and type `curl.exe`; macOS/Linux use `curl`.)

---

## Limitations
- The email is **not real authentication**: anyone who knows an email can act on its bookings. A real site
  needs logins, sessions and CSRF tokens. The 20-second auto-approval stands in for a human reviewer.
- Local demo only: plain HTTP, no production hosting, no load testing. The email appears in the URL query.
- The rate limiter is kept in memory and resets when the server restarts.
