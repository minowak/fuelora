from pathlib import Path

from app.models import FuelEntry, Vehicle
from app.services.importer import import_entries, parse_fuelio_csv

EXPORT = Path(__file__).resolve().parents[1] / "export_data" / "Fuelio_2026-11-26.csv"


def test_parse_real_fuelio_export():
    preview = parse_fuelio_csv(EXPORT.read_text(encoding="utf-8"))
    assert preview.source_format == "Fuelio"
    assert preview.vehicle_name == "i20"
    assert len(preview.entries) == 77
    assert preview.skipped == 0
    first = preview.entries[0]
    assert first.date.isoformat() == "2022-09-04"
    assert first.odometer_km == 135207.0
    assert first.fuel_liters == 28.6
    assert first.total_price == 189.33
    assert first.station == "Orlen - Kraków"
    assert preview.entries[-1].date.isoformat() == "2026-11-17"


def test_parse_flat_csv():
    content = (
        "Date,Odometer (km),Fuel (L),Price per litre,Total price\n"
        "2026-01-02,1000,30,6.00,180\n"
        "2026-02-03,1500,35,6.50,227.5\n"
    )
    preview = parse_fuelio_csv(content)
    assert preview.source_format == "CSV"
    assert preview.vehicle_name == "Imported vehicle"
    assert len(preview.entries) == 2
    assert preview.entries[1].price_per_liter == 6.5


def test_import_is_idempotent(db):
    preview = parse_fuelio_csv(EXPORT.read_text(encoding="utf-8"))
    created, skipped = import_entries(db, preview.vehicle_name, preview.entries)
    assert (created, skipped) == (77, 0)
    assert db.query(Vehicle).count() == 1
    assert db.query(FuelEntry).count() == 77

    created, skipped = import_entries(db, preview.vehicle_name, preview.entries)
    assert (created, skipped) == (0, 77)
    assert db.query(FuelEntry).count() == 77


def test_import_page_and_confirm_flow(client):
    from conftest import login

    login(client)
    page = client.get("/import")
    assert page.status_code == 200
    assert "Fuelio export" in page.text
    assert page.text.index("Upload CSV") < page.text.index("Nothing to preview yet")

    response = client.post(
        "/import/preview",
        files={"file": ("fuelio.csv", EXPORT.read_bytes(), "text/csv")},
    )
    assert response.status_code == 200
    assert "Entries found" in response.text
    assert "77</b>" in response.text

    token = response.text.split('name="token" value="')[1].split('"')[0]
    confirmed = client.post("/import/confirm", data={"token": token}, follow_redirects=False)
    assert confirmed.status_code == 303
    assert "created=77" in confirmed.headers["location"]
    dashboard = client.get("/")
    assert "i20" in dashboard.text
