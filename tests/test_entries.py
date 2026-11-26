from conftest import login
from app.models import FuelEntry


def add_vehicle(client, name="i20"):
    return client.post("/vehicles", data={"name": name}, follow_redirects=False)


def test_add_vehicle_and_show_it(client):
    login(client)
    response = add_vehicle(client, "Civic")
    assert response.status_code == 303
    assert "Civic" in client.get("/vehicles").text


def test_create_edit_and_delete_fuel_entry(client, db):
    login(client)
    add_vehicle(client)
    assert db.query(FuelEntry).count() == 0

    created = client.post(
        "/entries",
        data={
            "vehicle_id": "1",
            "date": "2026-11-01",
            "odometer_km": "1000",
            "fuel_liters": "30",
            "price_per_liter": "6.00",
            "total_price": "180.00",
        },
        follow_redirects=False,
    )
    assert created.status_code == 303
    assert db.query(FuelEntry).count() == 1

    response = client.get("/")
    assert "01 Nov 2026" in response.text
    assert "30.00" in response.text
    assert "180.00" in response.text

    entry = db.query(FuelEntry).first()
    edited = client.post(
        f"/entries/{entry.id}",
        data={
            "vehicle_id": "1",
            "date": "2026-11-02",
            "odometer_km": "1500",
            "fuel_liters": "36",
            "price_per_liter": "6.50",
            "total_price": "234.00",
        },
        follow_redirects=False,
    )
    assert edited.status_code == 303
    db.refresh(entry)
    assert entry.odometer_km == 1500
    assert entry.total_price == 234

    deleted = client.post(f"/entries/{entry.id}/delete", follow_redirects=False)
    assert deleted.status_code == 303
    assert db.query(FuelEntry).count() == 0


def test_consumption_is_calculated_between_entries(client, db):
    login(client)
    add_vehicle(client)
    for payload in (
        {
            "vehicle_id": "1",
            "date": "2026-10-01",
            "odometer_km": "1000",
            "fuel_liters": "30",
            "price_per_liter": "6.00",
            "total_price": "180.00",
        },
        {
            "vehicle_id": "1",
            "date": "2026-11-01",
            "odometer_km": "1500",
            "fuel_liters": "36",
            "price_per_liter": "6.50",
            "total_price": "234.00",
        },
    ):
        assert client.post("/entries", data=payload, follow_redirects=False).status_code == 303

    html = client.get("/").text
    assert "7.20" in html
    assert "0.468" in html
    assert "500" in html


def test_validation_errors_are_shown(client):
    login(client)
    add_vehicle(client)
    response = client.post(
        "/entries",
        data={
            "vehicle_id": "1",
            "date": "not-a-date",
            "odometer_km": "-5",
            "fuel_liters": "0",
            "price_per_liter": "abc",
            "total_price": "",
        },
    )
    assert response.status_code == 400
    assert "Enter a valid date" in response.text
    assert "Fuel amount must be greater than zero" in response.text
