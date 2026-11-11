import pytest
from fastapi.testclient import TestClient

from ride_hailing.main import app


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
        "online": True, "vehicle": "Suzuki Alto", "plate": "ABC-123",
        "location": {"lat": 24.87, "lng": 67.04}
    })
    assert res.status_code == 200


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
    assert client.post(f"/rides/{ride_id}/accept", headers=off_driver).status_code == 409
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
    assert client.post(f"/rides/{first}/accept", headers=driver).status_code == 409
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
