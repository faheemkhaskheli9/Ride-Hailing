# RaaHi — Ride Hailing MVP

Android/iOS ride-hailing app for Pakistan, built with Expo SDK 58 + React Native and a FastAPI + SQLite backend. One app supports **rider** and **driver** accounts. This repository starts with a working end-to-end cash-ride prototype, not a production transportation service.

## What works

- Registration, sign-in and secure device session storage; server-side hashed passwords and revocable sessions.
- Select pickup and destination pins on a native map; request a server-calculated PKR fare estimate and book a ride.
- Driver profile with car and plate details, a review-required approval gate, online/offline mode, and redacted available requests.
- Atomic acceptance prevents two drivers taking the same ride; start, finish and cancel flows are enforced by the API.
- Foreground location updates from drivers, live ride status polling every 4 seconds, driver details and ride history.
- Role checks and authorization tests for booking, cancellation and transitions.

## Quick start

Requires **Python 3.11+**, **Node 22.13+**, npm, and Android/iOS device or emulator.

**Backend** (terminal 1). Alternatively, start the API using `docker compose up --build` from the repo root:

```bash
cd api
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
uvicorn ride_hailing.main:app --host 0.0.0.0 --port 8000 --reload
# API docs: http://localhost:8000/docs
```

**Mobile app** (terminal 2):

```bash
cd mobile
cp .env.example .env
# Edit EXPO_PUBLIC_API_URL to http://YOUR_COMPUTER_LAN_IP:8000
npm install
npx expo install --fix
npx expo start
```

On a real phone, **localhost points to the phone**, not the computer. Both devices must be on the same Wi-Fi for local development. For Android emulator, `http://10.0.2.2:8000` often works. Local plain HTTP is for development only; use HTTPS for real deployments. Android/iOS native map support is bundled in Expo Go for SDK 58, but store builds need a Google Maps API key on Android. Put `GOOGLE_MAPS_API_KEY=...` in the mobile `.env` before creating Android store builds (or set it as an EAS environment secret), and restrict it by package/SHA-1. `.env` is gitignored.

**Test a complete trip:** run the same backend, register a *rider* on one device/emulator, register a *driver* using a different email on another. Driver saves vehicle and plate in Account; a trusted backend operator must approve both before the driver can go online. Rider sets two map pins, requests a ride; driver accepts, starts and completes it. Both accounts see their history.

## Testing

```bash
cd api
PYTHONPATH=. pytest -q
# Optional: ruff check ride_hailing tests
cd ../mobile
npm run typecheck
```

## Boundaries before launch

This is **not deploy-ready for transporting real passengers**. Before any public launch: driver identity/license/vehicle verification and approvals; phone OTP; GPS privacy and consent; safe pickup/destination geocoding; real road routing and ETA (fare currently uses straight-line distance × 1.3); fraud controls, cancellation policies, payment reconciliation, emergency support and incident reporting; rate limiting, audit logs, HTTPS, scalable DB, background driver location with consent, push notifications and independent security review. No in-app payments or navigation are present. Driver requests are service-wide, not distance-matched. The map line is a straight line, not a driving route.

SQLite and foreground-only tracking are deliberately simple for a single-server development MVP. A production fleet needs managed PostgreSQL, geospatial matching, queueing, realtime communications, availability timeouts and operations tooling.

## API

- `POST /auth/register`, `/auth/login`, `/auth/logout`; `GET /me`
- `PATCH /drivers/me`
- `POST /rides/quote`, `POST /rides`; `GET /rides/active`, `/rides/available`, `/rides/history`, `/rides/{id}`
- `POST /rides/{id}/accept`, `/start`, `/complete`, `/cancel`

OpenAPI docs served at `/docs` when the server is running.

### Local driver approval (closed-development use only)

New and migrated driver accounts are **pending** and cannot go online, view offers or accept rides. Staff must independently inspect the identity, license and vehicle before approval. On the API machine with the correct `RIDE_DB_PATH`:

```bash
cd api
python -m ride_hailing.driver_review driver@example.com approve --operator staff-001 --reason VERIFIED-CASE-123
# To revoke: use 'suspend' instead of 'approve', with an incident/case reference.
```

This operator CLI requires trusted host and database access. `--operator` is an audit label, **not authentication**. Restrict shell/DB permissions; never expose the CLI via a web endpoint. Reviews are written to `driver_reviews`. Changing vehicle details invalidates approval. Accepted trips retain a vehicle/plate snapshot. These safeguards do not replace a documented verification program.

### Authentication abuse protection

Login and registration use SQLite-backed, transactionally updated rate limits rather than process-local dictionaries. A registration IP is limited to 8/hour; logins are limited to 120 per peer IP, 6 per peer-IP/email pair per 15 minutes, and 50 per account/hour. Limits return HTTP 429 and `Retry-After`. Logs record hashed subjects, never plaintext passwords or bearer tokens. The network peer address is used; only enable trusted proxy forwarding with an explicit proxy allowlist. For multi-instance production deployments move this limiter to a shared managed store and add CAPTCHA/abuse monitoring. A high-volume distributed account attack can still cause temporary account throttling; this is a pilot defense, not a complete fraud solution.

### Karachi service bounds and driver GPS presence

`RIDE_SERVICE_BOUNDS=min_lat,min_lng,max_lat,max_lng` (default `24.78,66.90,25.02,67.25`) restricts quote/bookings and driver GPS for the development pilot. This rectangular fence is a temporary approximation, **not** a legally or operationally validated service polygon. Only drivers with a verified account/vehicle, fresh location within 75 seconds and within 8 km of pickup can see/accept an offer. The foreground mobile app obtains a new GPS fix when going online and periodically while active; device/app sleep eventually expires eligibility. Implausible short-interval GPS jumps are rejected but cannot defeat sophisticated GPS spoofing. No background tracking or push recovery is claimed.

### Request expiry and retry safety

Unaccepted requests automatically transition to `cancelled` with `cancel_reason=request_expired` after 10 minutes when a relevant API request next reconciles them (lazy expiry, not a background scheduler). Rider booking sends a `request_key`, persisted per rider with a request fingerprint: retrying the same key and route returns the original ride, while reusing it for a different route returns 409. Client reuses its key across timeout/retry until route details change or a confirmed result arrives. Directed expiring **driver offers** and a production background expiry worker remain future work.
