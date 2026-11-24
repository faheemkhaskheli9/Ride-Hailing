"""Minimal ride dispatch API. SQLite is suitable for a single-process MVP, not fleet scale."""
from __future__ import annotations

import hashlib
import hmac
import json
import math
import os
import secrets
import sqlite3
import time
import uuid
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, field_validator

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
 id TEXT PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE,
 salt TEXT NOT NULL, password_hash TEXT NOT NULL, role TEXT NOT NULL
 CHECK(role IN ('rider','driver')), created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
 token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id),
 expires_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS drivers (
 user_id TEXT PRIMARY KEY REFERENCES users(id), online INTEGER NOT NULL DEFAULT 0,
 vehicle TEXT NOT NULL DEFAULT '', plate TEXT NOT NULL DEFAULT '',
 lat REAL, lng REAL
);
CREATE TABLE IF NOT EXISTS rides (
 id TEXT PRIMARY KEY, rider_id TEXT NOT NULL REFERENCES users(id),
 driver_id TEXT REFERENCES users(id), status TEXT NOT NULL
 CHECK(status IN ('requested','accepted','started','completed','cancelled')),
 pickup_lat REAL NOT NULL, pickup_lng REAL NOT NULL, drop_lat REAL NOT NULL,
 drop_lng REAL NOT NULL, pickup_address TEXT NOT NULL, drop_address TEXT NOT NULL,
 distance_km REAL NOT NULL, fare_pkr INTEGER NOT NULL,
 created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS auth_limits (
 scope TEXT NOT NULL, key_hash TEXT NOT NULL,
 expires_at INTEGER NOT NULL, attempts INTEGER NOT NULL,
 PRIMARY KEY(scope, key_hash)
);
CREATE TABLE IF NOT EXISTS auth_events (
 id INTEGER PRIMARY KEY AUTOINCREMENT, event TEXT NOT NULL,
 subject_hash TEXT NOT NULL, created_at INTEGER NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_auth_events_dedupe
 ON auth_events(event, subject_hash, created_at);
CREATE TABLE IF NOT EXISTS driver_reviews (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 driver_id TEXT NOT NULL REFERENCES users(id),
 reviewer TEXT NOT NULL, action TEXT NOT NULL, reason TEXT NOT NULL,
 created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_rides_rider ON rides(rider_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_rides_driver ON rides(driver_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_rides_status ON rides(status, created_at DESC);
"""


def db_path() -> Path:
    return Path(os.environ.get("RIDE_DB_PATH", str(ROOT / ".data" / "rides.db")))


@contextmanager
def database():
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=10, isolation_level=None)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys=ON")
    connection.execute("PRAGMA busy_timeout=10000")
    try:
        yield connection
    finally:
        connection.close()


def init_db():
    with database() as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(SCHEMA)
        # Additive migration preserves existing user accounts and ride history.
        migrations = {
            "drivers": {
                "verification_status": "TEXT NOT NULL DEFAULT 'pending'",
                "vehicle_verification_status": "TEXT NOT NULL DEFAULT 'pending'",
                "last_seen": "INTEGER",
            },
            "rides": {
                "accepted_vehicle": "TEXT", "accepted_plate": "TEXT",
                "request_key": "TEXT", "request_fingerprint": "TEXT",
                "cancel_reason": "TEXT",
            },
        }
        for table, columns in migrations.items():
            present = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
            for column, sql_type in columns.items():
                if column not in present:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {sql_type}")
        conn.execute("""CREATE UNIQUE INDEX IF NOT EXISTS idx_rider_request_key
            ON rides(rider_id,request_key) WHERE request_key IS NOT NULL""")
        conn.execute("""UPDATE drivers SET online=0
            WHERE verification_status!='verified' OR vehicle_verification_status!='verified'""")
        # Legacy trips cannot recover original verified details; freeze current values now.
        conn.execute("""UPDATE rides SET
            accepted_vehicle=(SELECT vehicle FROM drivers WHERE user_id=rides.driver_id),
            accepted_plate=(SELECT plate FROM drivers WHERE user_id=rides.driver_id)
            WHERE driver_id IS NOT NULL AND accepted_vehicle IS NULL""")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(title="Ride Hailing API", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.environ.get("CORS_ORIGINS", "http://localhost:8081,http://localhost:19006").split(","),
    allow_methods=["GET", "POST", "PATCH"],
    allow_headers=["Authorization", "Content-Type"],
)
auth_scheme = HTTPBearer(auto_error=False)


class Credentials(BaseModel):
    email: str = Field(min_length=5, max_length=254)
    password: str = Field(min_length=8, max_length=128)

    @field_validator("email")
    @classmethod
    def valid_email(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized.count("@") != 1 or "." not in normalized.split("@", 1)[1] or " " in normalized:
            raise ValueError("Invalid email address")
        return normalized


class Register(Credentials):
    name: str = Field(min_length=2, max_length=80)
    role: Literal["rider", "driver"]

    @field_validator("name")
    @classmethod
    def valid_name(cls, value: str) -> str:
        name = value.strip()
        if len(name) < 2:
            raise ValueError("Name must contain at least two characters")
        return name


class Point(BaseModel):
    lat: float = Field(ge=-90, le=90, allow_inf_nan=False)
    lng: float = Field(ge=-180, le=180, allow_inf_nan=False)


class RideCreate(BaseModel):
    request_key: str | None = Field(default=None, min_length=10, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    pickup: Point
    dropoff: Point
    pickup_address: str = Field(min_length=3, max_length=160)
    drop_address: str = Field(min_length=3, max_length=160)


class DriverUpdate(BaseModel):
    online: bool | None = None
    vehicle: str | None = Field(default=None, min_length=2, max_length=80)
    plate: str | None = Field(default=None, min_length=3, max_length=30)
    location: Point | None = None


def password_digest(password: str, salt: str) -> str:
    return hashlib.scrypt(password.encode("utf-8"), salt=bytes.fromhex(salt), n=2**14, r=8, p=1).hex()


def issue_session(conn: sqlite3.Connection, user_id: str) -> str:
    # Cap long-lived revocable sessions and prune expired tokens.
    conn.execute("DELETE FROM sessions WHERE expires_at<=?", (int(time.time()),))
    conn.execute("""DELETE FROM sessions WHERE user_id=? AND token_hash NOT IN
        (SELECT token_hash FROM sessions WHERE user_id=? ORDER BY rowid DESC LIMIT 4)""",
        (user_id, user_id))
    token = secrets.token_urlsafe(32)
    conn.execute("INSERT INTO sessions VALUES (?,?,?)", (
        hashlib.sha256(token.encode()).hexdigest(), user_id, int(time.time()) + 30 * 86400
    ))
    return token


def auth_now() -> int:
    return int(time.time())


def auth_throttle(request: Request, operation: str, email: str | None = None) -> None:
    """Persistent fixed-duration limits across workers using the shared SQLite DB.

    Trust only the socket peer; X-Forwarded-For must be handled by an explicitly
    configured trusted reverse proxy, never parsed from arbitrary client headers.
    """
    peer = request.client.host if request.client else "unknown"
    if operation == "register":
        checks = [("registration-ip", peer, 8, 3600)]
    else:
        checks = [
            ("login-ip", peer, 120, 900),
            ("login-ip-account", peer + ":" + (email or ""), 6, 900),
            ("login-account", email or "", 50, 3600),
        ]
    now = auth_now()
    with database() as conn:
        conn.execute("BEGIN IMMEDIATE")
        prepared = []
        for scope, identifier, max_attempts, seconds in checks:
            digest = hashlib.sha256((scope + "\\0" + identifier).encode("utf-8")).hexdigest()
            row = conn.execute("""SELECT expires_at, attempts FROM auth_limits
                WHERE scope=? AND key_hash=?""", (scope, digest)).fetchone()
            if row is not None and row["expires_at"] > now and row["attempts"] >= max_attempts:
                conn.execute("""INSERT OR IGNORE INTO auth_events (event, subject_hash, created_at)
                    VALUES (?,?,?)""", (operation + "-rate-limit", digest, (now // 60) * 60))
                conn.commit()
                raise HTTPException(429, "Too many attempts. Try again later.", headers={
                    "Retry-After": str(max(1, row["expires_at"] - now))
                })
            expires = row["expires_at"] if row is not None and row["expires_at"] > now else now + seconds
            attempts = row["attempts"] + 1 if row is not None and row["expires_at"] > now else 1
            prepared.append((scope, digest, expires, attempts))
        for item in prepared:
            conn.execute("""INSERT INTO auth_limits (scope,key_hash,expires_at,attempts)
                VALUES (?,?,?,?) ON CONFLICT(scope,key_hash) DO UPDATE SET
                expires_at=excluded.expires_at, attempts=excluded.attempts""", item)
        # Bounded store; entries expire and can be discarded safely.
        conn.execute("DELETE FROM auth_limits WHERE expires_at<?", (now,))
        conn.execute("DELETE FROM auth_events WHERE created_at<?", (now - 30 * 86400,))
        conn.commit()


def public_user(row: sqlite3.Row) -> dict:
    return {"id": row["id"], "name": row["name"], "email": row["email"], "role": row["role"]}


def current_user(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(auth_scheme)]):
    if not credentials or credentials.scheme.lower() != "bearer":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Authentication required")
    token_hash = hashlib.sha256(credentials.credentials.encode()).hexdigest()
    with database() as conn:
        row = conn.execute("""SELECT u.* FROM users u JOIN sessions s ON u.id=s.user_id
                WHERE s.token_hash=? AND s.expires_at>?""", (token_hash, int(time.time()))).fetchone()
    if row is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session expired or invalid")
    return public_user(row)


User = Annotated[dict, Depends(current_user)]


def require_role(user: dict, role: str):
    if user["role"] != role:
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"{role.capitalize()} account required")


def km_between(a: Point, b: Point) -> float:
    rlat1, rlat2 = math.radians(a.lat), math.radians(b.lat)
    dlat, dlng = rlat2 - rlat1, math.radians(b.lng - a.lng)
    h = math.sin(dlat / 2)**2 + math.cos(rlat1) * math.cos(rlat2) * math.sin(dlng / 2)**2
    return 6371.0 * 2 * math.asin(math.sqrt(min(1.0, h)))


def service_zone_contains(location: Point) -> bool:
    """Temporary configurable rectangular Karachi pilot fence, not a road polygon."""
    bounds = [float(n) for n in os.environ.get(
        "RIDE_SERVICE_BOUNDS", "24.78,66.90,25.02,67.25").split(",")]
    if len(bounds) != 4 or bounds[0] >= bounds[2] or bounds[1] >= bounds[3]:
        raise RuntimeError("RIDE_SERVICE_BOUNDS must be min_lat,min_lng,max_lat,max_lng")
    return bounds[0] <= location.lat <= bounds[2] and bounds[1] <= location.lng <= bounds[3]


def fare(pickup: Point, dropoff: Point) -> dict:
    if not service_zone_contains(pickup) or not service_zone_contains(dropoff):
        raise HTTPException(422, "Ride is outside the supported pilot service area")
    # Road distance factor is a placeholder; do not treat as road-routing accuracy.
    km = round(km_between(pickup, dropoff) * 1.3, 2)
    if km < 0.3:
        raise HTTPException(422, "Pickup and destination are too close")
    return {"distance_km": km, "fare_pkr": max(250, round((180 + km * 65) / 10) * 10)}


RIDE_SELECT = """SELECT r.*, u.name AS rider_name, d.name AS driver_name,
 COALESCE(r.accepted_vehicle, dr.vehicle) AS vehicle,
 COALESCE(r.accepted_plate, dr.plate) AS plate,
 CASE WHEN r.status IN ('accepted','started') THEN dr.lat END AS driver_lat,
 CASE WHEN r.status IN ('accepted','started') THEN dr.lng END AS driver_lng,
 dr.last_seen AS driver_last_seen
 FROM rides r JOIN users u ON u.id=r.rider_id
 LEFT JOIN users d ON d.id=r.driver_id
 LEFT JOIN drivers dr ON dr.user_id=r.driver_id"""


def ride_dict(row: sqlite3.Row, user: dict | None = None, *, offer: bool = False) -> dict:
    """Never expose mutable driver GPS without an explicitly authorized active rider view."""
    result = dict(row)
    last_seen = result.pop("driver_last_seen", None)
    result.pop("request_key", None)
    result.pop("request_fingerprint", None)
    if offer:
        # Unassigned drivers need only approximate route and fare to decide on an offer.
        return {
            "id": result["id"], "status": result["status"], "driver_id": None,
            "rider_name": None, "driver_name": None, "vehicle": None, "plate": None,
            "pickup_lat": round(result["pickup_lat"], 2),
            "pickup_lng": round(result["pickup_lng"], 2),
            "drop_lat": round(result["drop_lat"], 2),
            "drop_lng": round(result["drop_lng"], 2),
            "pickup_address": "Pickup vicinity", "drop_address": "Destination vicinity",
            "distance_km": result["distance_km"], "fare_pkr": result["fare_pkr"],
            "created_at": result["created_at"],
            "driver_lat": None, "driver_lng": None,
        }
    if not (
        user is not None and user["role"] == "rider"
        and user["id"] == result["rider_id"]
        and result["status"] in ("accepted", "started")
        and last_seen is not None and last_seen > auth_now() - 75
    ):
        result["driver_lat"] = None
        result["driver_lng"] = None
    return result


def expire_requested(conn: sqlite3.Connection) -> None:
    """Lazily expire orphaned requests; all readers/dispatchers reconcile this state."""
    now = auth_now()
    conn.execute("""UPDATE rides SET status='cancelled',cancel_reason='request_expired',
        updated_at=? WHERE status='requested' AND created_at<=?""", (now, now - 600))


def get_ride(conn: sqlite3.Connection, ride_id: str) -> sqlite3.Row:
    row = conn.execute(RIDE_SELECT + " WHERE r.id=?", (ride_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Ride not found")
    return row


def own_ride(conn: sqlite3.Connection, ride_id: str, user: dict) -> sqlite3.Row:
    row = get_ride(conn, ride_id)
    if user["id"] not in (row["rider_id"], row["driver_id"]):
        raise HTTPException(404, "Ride not found")
    return row


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/auth/register", status_code=201)
def register(payload: Register, request: Request):
    auth_throttle(request, "register")
    user_id, salt = uuid.uuid4().hex, secrets.token_hex(16)
    with database() as conn:
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("INSERT INTO users VALUES (?,?,?,?,?,?,?)", (
                user_id, payload.name.strip(), payload.email, salt,
                password_digest(payload.password, salt), payload.role, int(time.time())
            ))
            if payload.role == "driver":
                conn.execute("INSERT INTO drivers(user_id) VALUES (?)", (user_id,))
            token = issue_session(conn, user_id)
            conn.commit()
        except sqlite3.IntegrityError:
            conn.rollback()
            raise HTTPException(409, "Email already registered") from None
    return {"token": token, "user": {"id": user_id, "name": payload.name.strip(), "email": payload.email, "role": payload.role}}


@app.post("/auth/login")
def login(payload: Credentials, request: Request):
    auth_throttle(request, "login", payload.email)
    with database() as conn:
        row = conn.execute("SELECT * FROM users WHERE email=?", (payload.email,)).fetchone()
        # Same expensive hash for unknown and known emails to reduce enumeration.
        attempted = password_digest(payload.password, row["salt"] if row else "00" * 16)
        expected = row["password_hash"] if row else "0" * len(attempted)
        if not hmac.compare_digest(attempted, expected):
            conn.execute("""INSERT OR IGNORE INTO auth_events (event,subject_hash,created_at)
                VALUES (?,?,?)""", ("login-failed",
                hashlib.sha256(payload.email.encode("utf-8")).hexdigest(), (auth_now() // 60) * 60))
            raise HTTPException(401, "Invalid email or password")
        token = issue_session(conn, row["id"])
        return {"token": token, "user": public_user(row)}


@app.post("/auth/logout")
def logout(user: User, credentials: Annotated[HTTPAuthorizationCredentials, Depends(auth_scheme)]):
    with database() as conn:
        conn.execute("DELETE FROM sessions WHERE token_hash=? AND user_id=?", (
            hashlib.sha256(credentials.credentials.encode()).hexdigest(), user["id"]
        ))
    return {"ok": True}


@app.get("/me")
def me(user: User):
    with database() as conn:
        driver = conn.execute("""SELECT online, vehicle, plate, lat, lng,
            verification_status, vehicle_verification_status, last_seen FROM drivers WHERE user_id=?""",
            (user["id"],)).fetchone()
    return {**user, "driver": dict(driver) if driver else None}


@app.patch("/drivers/me")
def update_driver(payload: DriverUpdate, user: User):
    require_role(user, "driver")
    with database() as conn:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute("""SELECT vehicle, plate, verification_status,
            vehicle_verification_status, lat, lng, last_seen
            FROM drivers WHERE user_id=?""", (user["id"],)).fetchone()
        changing_vehicle = (
            (payload.vehicle is not None and payload.vehicle.strip() != existing["vehicle"])
            or (payload.plate is not None and payload.plate.strip() != existing["plate"])
        )
        active = conn.execute("""SELECT 1 FROM rides WHERE driver_id=?
            AND status IN ('accepted','started')""", (user["id"],)).fetchone()
        if changing_vehicle and active:
            conn.rollback()
            raise HTTPException(409, "Cannot change vehicle during an active trip")
        if changing_vehicle and payload.online is True:
            conn.rollback()
            raise HTTPException(409, "Save and verify changed vehicle details before going online")
        now = auth_now()
        if payload.location:
            if not service_zone_contains(payload.location):
                conn.rollback()
                raise HTTPException(422, "Driver location outside supported service area")
            if existing["last_seen"] and existing["lat"] is not None and existing["lng"] is not None:
                elapsed = max(0, now - existing["last_seen"])
                prev = Point(lat=existing["lat"], lng=existing["lng"])
                if elapsed < 300 and km_between(prev, payload.location) > (0.5 + elapsed * 0.05):
                    conn.rollback()
                    raise HTTPException(422, "Implausible driver location jump")
        if payload.online is True:
            recent_location = bool(
                payload.location or (existing["last_seen"] is not None
                and existing["last_seen"] > now - 75
                and existing["lat"] is not None and existing["lng"] is not None)
            )
            if not recent_location:
                conn.rollback()
                raise HTTPException(409, "Current GPS is required before going online")
            new_vehicle = payload.vehicle if payload.vehicle is not None else existing["vehicle"]
            new_plate = payload.plate if payload.plate is not None else existing["plate"]
            if not new_vehicle or not new_vehicle.strip() or not new_plate or not new_plate.strip():
                conn.rollback()
                raise HTTPException(422, "Save your vehicle and plate before going online")
            if (existing["verification_status"] != "verified"
                    or existing["vehicle_verification_status"] != "verified"):
                conn.rollback()
                raise HTTPException(403, "Driver and vehicle approval required before going online")
        if payload.online is False:
            if active:
                conn.rollback()
                raise HTTPException(409, "Finish or cancel your active ride before going offline")
        changes = []
        args = []
        for field in ("online", "vehicle", "plate"):
            value = getattr(payload, field)
            if value is not None:
                changes.append(f"{field}=?")
                args.append(int(value) if field == "online" else value.strip())
        if changing_vehicle:
            # Changing a reviewed plate/vehicle revokes both approvals and presence.
            changes.extend(("verification_status='pending'", "vehicle_verification_status='pending'", "online=0"))
        if payload.location:
            changes.extend(("lat=?", "lng=?", "last_seen=?"))
            args.extend((payload.location.lat, payload.location.lng, now))
        if changes:
            conn.execute(f"UPDATE drivers SET {', '.join(changes)} WHERE user_id=?", (*args, user["id"]))
        result = dict(conn.execute("""SELECT online, vehicle, plate, lat, lng,
            verification_status, vehicle_verification_status, last_seen FROM drivers WHERE user_id=?""",
            (user["id"],)).fetchone())
        conn.commit()
    return result


@app.post("/rides/quote")
def quote(payload: RideCreate, user: User):
    require_role(user, "rider")
    return fare(payload.pickup, payload.dropoff)


@app.post("/rides", status_code=201)
def request_ride(payload: RideCreate, user: User):
    require_role(user, "rider")
    price = fare(payload.pickup, payload.dropoff)
    fingerprint = hashlib.sha256(json.dumps(
        payload.model_dump(exclude={"request_key"}), sort_keys=True,
        separators=(",", ":")).encode("utf-8")).hexdigest()
    ride_id, now = uuid.uuid4().hex, auth_now()
    with database() as conn:
        conn.execute("BEGIN IMMEDIATE")
        expire_requested(conn)
        if payload.request_key:
            previous = conn.execute("""SELECT id, request_fingerprint FROM rides
                WHERE rider_id=? AND request_key=?""",
                (user["id"], payload.request_key)).fetchone()
            if previous:
                if previous["request_fingerprint"] != fingerprint:
                    conn.rollback()
                    raise HTTPException(409, "Idempotency key already used for a different route")
                result = ride_dict(get_ride(conn, previous["id"]), user)
                conn.commit()
                return result
        active = conn.execute("SELECT 1 FROM rides WHERE rider_id=? AND status IN ('requested','accepted','started')", (user["id"],)).fetchone()
        if active:
            conn.rollback()
            raise HTTPException(409, "You already have an active ride")
        conn.execute("""INSERT INTO rides (id,rider_id,status,pickup_lat,pickup_lng,drop_lat,drop_lng,
            pickup_address,drop_address,distance_km,fare_pkr,created_at,updated_at,
            request_key,request_fingerprint)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (
            ride_id, user["id"], "requested", payload.pickup.lat, payload.pickup.lng,
            payload.dropoff.lat, payload.dropoff.lng, payload.pickup_address,
            payload.drop_address, price["distance_km"], price["fare_pkr"], now, now,
            payload.request_key, fingerprint
        ))
        result = ride_dict(get_ride(conn, ride_id), user)
        conn.commit()
    return result


@app.get("/rides/active")
def active_ride(user: User):
    column = "r.rider_id" if user["role"] == "rider" else "r.driver_id"
    with database() as conn:
        expire_requested(conn)
        row = conn.execute(RIDE_SELECT + f" WHERE {column}=? AND r.status IN ('requested','accepted','started') ORDER BY r.created_at DESC LIMIT 1", (user["id"],)).fetchone()
    return ride_dict(row, user) if row else None


@app.get("/rides/history")
def ride_history(user: User):
    column = "r.rider_id" if user["role"] == "rider" else "r.driver_id"
    with database() as conn:
        expire_requested(conn)
        rows = conn.execute(RIDE_SELECT + f" WHERE {column}=? AND r.status IN ('completed','cancelled') ORDER BY r.created_at DESC LIMIT 50", (user["id"],)).fetchall()
    return [ride_dict(row, user) for row in rows]


@app.get("/rides/available")
def available_rides(user: User):
    require_role(user, "driver")
    with database() as conn:
        expire_requested(conn)
        driver = conn.execute("""SELECT online, verification_status, vehicle_verification_status,
            lat, lng, last_seen FROM drivers WHERE user_id=?""", (user["id"],)).fetchone()
        if (not driver["online"] or driver["verification_status"] != "verified"
                or driver["vehicle_verification_status"] != "verified"
                or driver["last_seen"] is None or driver["last_seen"] <= auth_now() - 75
                or driver["lat"] is None or driver["lng"] is None):
            return []
        where = Point(lat=driver["lat"], lng=driver["lng"])
        if not service_zone_contains(where):
            return []
        rows = conn.execute(RIDE_SELECT + """ WHERE r.status='requested'
            ORDER BY r.created_at ASC LIMIT 300""").fetchall()
    nearby = [row for row in rows if km_between(
        where, Point(lat=row["pickup_lat"], lng=row["pickup_lng"])) <= 8.0]
    return [ride_dict(row, offer=True) for row in nearby[:30]]


@app.get("/rides/{ride_id}")
def ride_by_id(ride_id: str, user: User):
    with database() as conn:
        expire_requested(conn)
        return ride_dict(own_ride(conn, ride_id, user), user)


@app.post("/rides/{ride_id}/accept")
def accept(ride_id: str, user: User):
    require_role(user, "driver")
    with database() as conn:
        conn.execute("BEGIN IMMEDIATE")
        expire_requested(conn)
        driver = conn.execute("""SELECT online,vehicle,plate,verification_status,
            vehicle_verification_status,lat,lng,last_seen
            FROM drivers WHERE user_id=?""", (user["id"],)).fetchone()
        if (driver["verification_status"] != "verified"
                or driver["vehicle_verification_status"] != "verified"):
            conn.rollback()
            raise HTTPException(403, "Driver and vehicle approval required")
        if not driver["online"]:
            conn.rollback()
            raise HTTPException(409, "Go online before accepting rides")
        if not driver["vehicle"] or not driver["plate"]:
            conn.rollback()
            raise HTTPException(422, "Add vehicle and plate details first")
        if driver["last_seen"] is None or driver["last_seen"] <= auth_now() - 75:
            conn.rollback()
            raise HTTPException(409, "Driver GPS is stale; reconnect before accepting")
        location = Point(lat=driver["lat"], lng=driver["lng"])
        if not service_zone_contains(location):
            conn.rollback()
            raise HTTPException(409, "Driver is outside supported service area")
        requested = conn.execute("""SELECT pickup_lat,pickup_lng FROM rides
            WHERE id=? AND status='requested'""", (ride_id,)).fetchone()
        if (requested is None or km_between(location, Point(
                lat=requested["pickup_lat"], lng=requested["pickup_lng"])) > 8.0):
            conn.rollback()
            raise HTTPException(409, "Request is unavailable or outside dispatch radius")
        active = conn.execute("SELECT 1 FROM rides WHERE driver_id=? AND status IN ('accepted','started')", (user["id"],)).fetchone()
        if active:
            conn.rollback()
            raise HTTPException(409, "Complete your current ride first")
        changed = conn.execute("""UPDATE rides SET driver_id=?, status='accepted',
            accepted_vehicle=?, accepted_plate=?, updated_at=?
            WHERE id=? AND status='requested'""",
            (user["id"], driver["vehicle"], driver["plate"], int(time.time()), ride_id))
        if changed.rowcount != 1:
            conn.rollback()
            raise HTTPException(409, "Ride is no longer available")
        result = ride_dict(get_ride(conn, ride_id), user)
        conn.commit()
    return result


def transition(ride_id: str, user: dict, expected: str, target: str) -> dict:
    require_role(user, "driver")
    with database() as conn:
        conn.execute("BEGIN IMMEDIATE")
        old = own_ride(conn, ride_id, user)
        if old["driver_id"] != user["id"] or old["status"] != expected:
            conn.rollback()
            raise HTTPException(409, f"Only the assigned driver can change an {expected} ride")
        conn.execute("UPDATE rides SET status=?,updated_at=? WHERE id=?", (target, int(time.time()), ride_id))
        result = ride_dict(get_ride(conn, ride_id), user)
        conn.commit()
    return result


@app.post("/rides/{ride_id}/start")
def start(ride_id: str, user: User):
    return transition(ride_id, user, "accepted", "started")


@app.post("/rides/{ride_id}/complete")
def complete(ride_id: str, user: User):
    return transition(ride_id, user, "started", "completed")


@app.post("/rides/{ride_id}/cancel")
def cancel(ride_id: str, user: User):
    with database() as conn:
        conn.execute("BEGIN IMMEDIATE")
        ride = own_ride(conn, ride_id, user)
        if ride["status"] not in ("requested", "accepted"):
            conn.rollback()
            raise HTTPException(409, "Ride can no longer be cancelled in the app")
        conn.execute("""UPDATE rides SET status='cancelled', cancel_reason=?, updated_at=?
            WHERE id=?""", (user["role"] + "_cancelled", auth_now(), ride_id))
        result = ride_dict(get_ride(conn, ride_id), user)
        conn.commit()
    return result
