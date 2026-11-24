import pytest
from fastapi.testclient import TestClient

from ride_hailing.main import app, database
from ride_hailing.driver_review import review_driver


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("RIDE_DB_PATH", str(tmp_path / "test.sqlite3"))
    with TestClient(app) as c:
        yield c


def user(client, role, email=None):
    email = email or f"{role}@example.com"
    res = client.post("/auth/register", json={
        "name": f"Test {role}", "email": email, "password": "securepassword123", "role": role
    })
    assert res.status_code == 201, res.text
    return {"Authorization": f"Bearer {res.json()['token']}"}


RIDE = {
    "pickup": {"lat": 24.8607, "lng": 67.0011},
    "dropoff": {"lat": 24.9061, "lng": 67.0802},
    "pickup_address": "Karachi Saddar",
    "drop_address": "Gulshan e Iqbal",
}


def vehicle(client, token):
    res = client.patch("/drivers/me", headers=token, json={
        "vehicle": "Suzuki Alto", "plate": "ABC-123"
    })
    assert res.status_code == 200, res.text
    email = client.get("/me", headers=token).json()["email"]
    review_driver(email, "approve", "test-reviewer", "test identity and plate")
    res = client.patch("/drivers/me", headers=token, json={
        "online": True, "location": {"lat": 24.87, "lng": 67.04}
    })
    assert res.status_code == 200, res.text


def test_full_ride_lifecycle_and_history(client):
    rider = user(client, "rider")
    driver = user(client, "driver")
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/rides/available", headers=rider).status_code == 403
    vehicle(client, driver)
    quote = client.post("/rides/quote", headers=rider, json=RIDE)
    assert quote.status_code == 200
    assert quote.json()["fare_pkr"] >= 250
    created = client.post("/rides", headers=rider, json=RIDE)
    assert created.status_code == 201
    ride_id = created.json()["id"]
    assert created.json()["fare_pkr"] == quote.json()["fare_pkr"]
    assert client.post("/rides", headers=rider, json=RIDE).status_code == 409
    assert any(r["id"] == ride_id for r in client.get("/rides/available", headers=driver).json())
    assert client.post(f"/rides/{ride_id}/start", headers=driver).status_code == 404
    assert client.post(f"/rides/{ride_id}/accept", headers=driver).json()["status"] == "accepted"
    assert client.post(f"/rides/{ride_id}/accept", headers=driver).status_code == 409
    assert client.patch("/drivers/me", headers=driver, json={"online": False}).status_code == 409
    assert client.get("/rides/active", headers=rider).json()["driver_name"] == "Test driver"
    assert client.post(f"/rides/{ride_id}/start", headers=driver).json()["status"] == "started"
    assert client.post(f"/rides/{ride_id}/cancel", headers=rider).status_code == 409
    assert client.post(f"/rides/{ride_id}/complete", headers=driver).json()["status"] == "completed"
    assert client.get("/rides/active", headers=rider).json() is None
    assert client.get("/rides/history", headers=rider).json()[0]["id"] == ride_id
    assert client.get("/rides/history", headers=driver).json()[0]["id"] == ride_id
    assert client.patch("/drivers/me", headers=driver, json={"online": False}).status_code == 200


def test_auth_role_access_and_logout(client):
    rider = user(client, "rider")
    assert client.get("/me").status_code == 401
    assert client.post("/auth/register", json={
        "name": "Other", "email": "rider@example.com", "password": "securepassword123", "role": "driver"
    }).status_code == 409
    assert client.post("/auth/login", json={"email": "rider@example.com", "password": "badpassword"}).status_code == 401
    assert client.patch("/drivers/me", headers=rider, json={"online": True}).status_code == 403
    assert client.post("/auth/logout", headers=rider).status_code == 200
    assert client.get("/me", headers=rider).status_code == 401
    login = client.post("/auth/login", json={"email": "RIDER@example.com", "password": "securepassword123"})
    assert login.status_code == 200


def test_driver_access_and_cancel_permissions(client):
    rider = user(client, "rider")
    outsider = user(client, "rider", "other@example.com")
    off_driver = user(client, "driver")
    created = client.post("/rides", headers=rider, json=RIDE)
    ride_id = created.json()["id"]
    assert client.get(f"/rides/{ride_id}", headers=outsider).status_code == 404
    assert client.post(f"/rides/{ride_id}/cancel", headers=outsider).status_code == 404
    assert client.post(f"/rides/{ride_id}/accept", headers=off_driver).status_code == 403
    vehicle(client, off_driver)
    assert client.post(f"/rides/{ride_id}/accept", headers=off_driver).status_code == 200
    assert client.post(f"/rides/{ride_id}/cancel", headers=rider).json()["status"] == "cancelled"
    assert client.get("/rides/active", headers=off_driver).json() is None


@pytest.mark.parametrize("pickup,dropoff", [
    ({"lat": 24.86, "lng": 67}, {"lat": 24.86, "lng": 67}),
    ({"lat": 100, "lng": 67}, {"lat": 24.9061, "lng": 67.08}),
])
def test_bad_coordinates_rejected(client, pickup, dropoff):
    rider = user(client, "rider")
    assert client.post("/rides", headers=rider, json={**RIDE, "pickup": pickup, "dropoff": dropoff}).status_code == 422


def test_driver_must_have_vehicle_and_one_active_ride(client):
    rider1 = user(client, "rider", "r1@example.com")
    rider2 = user(client, "rider", "r2@example.com")
    driver = user(client, "driver")
    assert client.patch("/drivers/me", headers=driver, json={"online": True}).status_code == 422
    first = client.post("/rides", headers=rider1, json=RIDE).json()["id"]
    second = client.post("/rides", headers=rider2, json=RIDE).json()["id"]
    assert client.post(f"/rides/{first}/accept", headers=driver).status_code == 403
    vehicle(client, driver)
    assert client.post(f"/rides/{first}/accept", headers=driver).status_code == 200
    assert client.post(f"/rides/{second}/accept", headers=driver).status_code == 409


def test_invalid_display_name(client):
    result = client.post("/auth/register", json={
        "name": "   ", "email": "name@example.com", "password": "securepassword123", "role": "rider"
    })
    assert result.status_code == 422


def test_only_one_driver_wins_accept_race(client):
    from concurrent.futures import ThreadPoolExecutor

    rider = user(client, "rider")
    d1 = user(client, "driver", "d1@example.com")
    d2 = user(client, "driver", "d2@example.com")
    vehicle(client, d1)
    vehicle(client, d2)
    ride_id = client.post("/rides", headers=rider, json=RIDE).json()["id"]

    def accept(headers):
        return client.post(f"/rides/{ride_id}/accept", headers=headers).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(accept, [d1, d2]))
    assert sorted(results) == [200, 409]
    assert client.get(f"/rides/{ride_id}", headers=rider).json()["status"] == "accepted"


def test_completed_and_cancelled_rides_never_expose_live_driver_location(client):
    rider = user(client, "rider")
    driver = user(client, "driver")
    outsider = user(client, "rider", "outsider@example.com")
    vehicle(client, driver)
    rid = client.post("/rides", headers=rider, json=RIDE).json()["id"]
    assert client.post(f"/rides/{rid}/accept", headers=driver).status_code == 200
    active = client.get(f"/rides/{rid}", headers=rider).json()
    assert active["driver_lat"] == 24.87 and active["driver_lng"] == 67.04
    assert client.get(f"/rides/{rid}", headers=driver).json()["driver_lat"] is None

    assert client.post(f"/rides/{rid}/start", headers=driver).status_code == 200
    assert client.post(f"/rides/{rid}/complete", headers=driver).status_code == 200
    client.patch("/drivers/me", headers=driver, json={
        "location": {"lat": 24.871, "lng": 67.041}
    }).raise_for_status()

    for url in [f"/rides/{rid}", "/rides/history"]:
        for actor in [rider, driver]:
            response = client.get(url, headers=actor)
            obj = response.json()[0] if url == "/rides/history" else response.json()
            assert obj["driver_lat"] is None and obj["driver_lng"] is None
    assert client.get(f"/rides/{rid}", headers=outsider).status_code == 404
    cancelled_id = client.post("/rides", headers=rider, json=RIDE).json()["id"]
    assert client.post(f"/rides/{cancelled_id}/cancel", headers=rider).status_code == 200
    assert client.get(f"/rides/{cancelled_id}", headers=rider).json()["driver_lat"] is None


def test_driver_offers_do_not_disclose_rider_identity_or_exact_route(client):
    rider = user(client, "rider")
    driver = user(client, "driver")
    vehicle(client, driver)
    rid = client.post("/rides", headers=rider, json=RIDE).json()["id"]
    offer = next(x for x in client.get("/rides/available", headers=driver).json() if x["id"] == rid)
    assert "rider_id" not in offer
    assert offer["rider_name"] is None
    assert offer["pickup_address"] == "Pickup vicinity"
    assert offer["drop_address"] == "Destination vicinity"
    assert offer["pickup_lat"] == round(RIDE["pickup"]["lat"], 2)
    assert offer["drop_lng"] == round(RIDE["dropoff"]["lng"], 2)
    assert offer["driver_lat"] is None
    accepted = client.post(f"/rides/{rid}/accept", headers=driver).json()
    assert accepted["rider_name"] == "Test rider"


def test_pending_driver_cannot_go_online_or_claim_passenger(client):
    rider = user(client, "rider")
    driver = user(client, "driver")
    rid = client.post("/rides", headers=rider, json=RIDE).json()["id"]
    saved = client.patch("/drivers/me", headers=driver, json={
        "vehicle": "Toyota Vitz", "plate": "XYZ-019",
    })
    assert saved.status_code == 200
    assert saved.json()["verification_status"] == "pending"
    assert client.patch("/drivers/me", headers=driver, json={"online": True}).status_code == 403
    assert client.get("/rides/available", headers=driver).json() == []
    assert client.post(f"/rides/{rid}/accept", headers=driver).status_code == 403
    review_driver("driver@example.com", "approve", "staff-123", "manual document check")
    assert client.patch("/drivers/me", headers=driver, json={
        "online": True, "location": {"lat": 24.87, "lng": 67.04}
    }).status_code == 200
    assert client.post(f"/rides/{rid}/accept", headers=driver).status_code == 200
    review_driver("driver@example.com", "suspend", "staff-123", "failed inspection")
    assert client.get("/rides/available", headers=driver).json() == []
    assert client.patch("/drivers/me", headers=driver, json={"online": True}).status_code == 403
    with database() as conn:
        assert conn.execute("SELECT count(*) FROM driver_reviews").fetchone()[0] == 2


def test_vehicle_approval_revoked_on_change_and_trip_vehicle_immutable(client):
    rider = user(client, "rider")
    driver = user(client, "driver")
    vehicle(client, driver)
    rid = client.post("/rides", headers=rider, json=RIDE).json()["id"]
    assert client.post(f"/rides/{rid}/accept", headers=driver).status_code == 200
    assert client.patch("/drivers/me", headers=driver, json={"plate": "NEW-444"}).status_code == 409
    client.post(f"/rides/{rid}/start", headers=driver).raise_for_status()
    client.post(f"/rides/{rid}/complete", headers=driver).raise_for_status()
    changed = client.patch("/drivers/me", headers=driver, json={"plate": "NEW-444"})
    assert changed.status_code == 200
    assert changed.json()["online"] == 0
    assert changed.json()["vehicle_verification_status"] == "pending"
    assert client.get(f"/rides/{rid}", headers=rider).json()["plate"] == "ABC-123"
    assert client.patch("/drivers/me", headers=driver, json={"online": True}).status_code == 403


def test_login_throttle_persists_across_requests_and_recovers(client, monkeypatch):
    from ride_hailing import main as app_module

    user(client, "rider")
    time_at = [app_module.auth_now()]
    monkeypatch.setattr(app_module, "auth_now", lambda: time_at[0])
    for _ in range(6):
        res = client.post("/auth/login", json={
            "email": "rider@example.com", "password": "badpassword"
        })
        assert res.status_code == 401, res.text
    limited = client.post("/auth/login", json={
        "email": "rider@example.com", "password": "securepassword123"
    })
    assert limited.status_code == 429
    assert int(limited.headers["Retry-After"]) > 0
    time_at[0] += 901
    assert client.post("/auth/login", json={
        "email": "rider@example.com", "password": "securepassword123"
    }).status_code == 200
    with database() as conn:
        event = conn.execute("SELECT * FROM auth_events WHERE event='login-rate-limit'").fetchone()
        assert event and "rider@example.com" not in str(dict(event))
        assert "securepassword123" not in str(dict(event))


def test_registration_throttle_is_not_memory_only(client):
    for idx in range(8):
        created = client.post("/auth/register", json={
            "name": "Test user", "email": f"new{idx}@example.com",
            "password": "securepassword123", "role": "rider",
        })
        assert created.status_code == 201
    res = client.post("/auth/register", json={
        "name": "Test user", "email": "new9@example.com",
        "password": "securepassword123", "role": "rider",
    })
    assert res.status_code == 429
    assert res.headers.get("Retry-After")


def test_missing_email_login_has_uniform_error(client):
    res = client.post("/auth/login", json={
        "email": "missing@example.com", "password": "securepassword123"
    })
    assert res.status_code == 401
    assert res.json()["detail"] == "Invalid email or password"


def test_driver_presence_expiry_distance_and_location_spoofing(client, monkeypatch):
    from ride_hailing import main as app_module

    rider = user(client, "rider")
    driver = user(client, "driver")
    vehicle(client, driver)
    requested = client.post("/rides", headers=rider, json=RIDE).json()["id"]
    assert any(x["id"] == requested for x in client.get("/rides/available", headers=driver).json())
    res = client.patch("/drivers/me", headers=driver, json={
        "location": {"lat": 33.68, "lng": 73.04}
    })
    assert res.status_code == 422
    res = client.patch("/drivers/me", headers=driver, json={
        "location": {"lat": 24.99, "lng": 67.19}
    })
    assert res.status_code == 422
    current = app_module.auth_now()
    monkeypatch.setattr(app_module, "auth_now", lambda: current + 76)
    assert client.get("/rides/available", headers=driver).json() == []
    assert client.post(f"/rides/{requested}/accept", headers=driver).status_code == 409


def test_service_bounds_reject_outside_pickup_and_dropoff(client):
    rider = user(client, "rider")
    outside = {**RIDE, "dropoff": {"lat": 24.40, "lng": 67.60}}
    assert client.post("/rides/quote", headers=rider, json=outside).status_code == 422
    assert client.post("/rides", headers=rider, json=outside).status_code == 422


def test_booking_idempotency_and_request_expiry(client, monkeypatch):
    from ride_hailing import main as app_module

    rider = user(client, "rider")
    keyed = {**RIDE, "request_key": "user-action-00001"}
    first = client.post("/rides", headers=rider, json=keyed)
    assert first.status_code == 201
    repeat = client.post("/rides", headers=rider, json=keyed)
    assert repeat.status_code == 201
    assert first.json()["id"] == repeat.json()["id"]
    assert "request_fingerprint" not in repeat.json()
    assert "request_key" not in repeat.json()
    changed = {**keyed, "pickup_address": "Different pickup"}
    assert client.post("/rides", headers=rider, json=changed).status_code == 409

    now = app_module.auth_now()
    monkeypatch.setattr(app_module, "auth_now", lambda: now + 601)
    assert client.get("/rides/active", headers=rider).json() is None
    history = client.get("/rides/history", headers=rider).json()
    assert history[0]["id"] == first.json()["id"]
    assert history[0]["cancel_reason"] == "request_expired"
    next_ride = client.post("/rides", headers=rider, json={
        **RIDE, "request_key": "user-action-00002"
    })
    assert next_ride.status_code == 201
    assert next_ride.json()["id"] != first.json()["id"]


def test_stale_gps_not_published_as_live_driver_location(client, monkeypatch):
    from ride_hailing import main as app_module

    rider = user(client, "rider")
    driver = user(client, "driver")
    vehicle(client, driver)
    rid = client.post("/rides", headers=rider, json=RIDE).json()["id"]
    client.post(f"/rides/{rid}/accept", headers=driver).raise_for_status()
    assert client.get(f"/rides/{rid}", headers=rider).json()["driver_lat"] is not None
    now = app_module.auth_now()
    monkeypatch.setattr(app_module, "auth_now", lambda: now + 76)
    detail = client.get(f"/rides/{rid}", headers=rider).json()
    assert detail["status"] == "accepted"
    assert detail["driver_lat"] is None and detail["driver_lng"] is None
