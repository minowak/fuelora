from datetime import date
from types import SimpleNamespace

from app.services.stats import compute_stats, enrich_entries

TODAY = date(2026, 11, 26)


def entry(index, when, odo, liters, total, unit=6.0):
    return SimpleNamespace(
        id=index,
        vehicle_id=1,
        date=when,
        odometer_km=odo,
        fuel_liters=liters,
        price_per_liter=unit,
        total_price=total,
        station=None,
        notes=None,
    )


def make_stats():
    entries = [
        entry(1, date(2025, 6, 1), 1000, 30, 180),
        entry(2, date(2025, 11, 10), 1500, 35, 210),
        entry(3, date(2026, 1, 15), 2000, 40, 240),
        entry(4, date(2026, 11, 2), 2400, 36, 216),
        entry(5, date(2026, 11, 20), 2800, 40, 260, 6.5),
    ]
    return compute_stats(enrich_entries(entries), today=TODAY)


def test_period_counts_and_totals():
    stats = make_stats()
    assert stats["periods"]["this_month"].count == 2
    assert stats["periods"]["this_month"].liters == 76
    assert stats["periods"]["this_month"].cost == 476
    assert stats["periods"]["last_month"].count == 0
    assert stats["periods"]["this_year"].count == 3
    assert stats["periods"]["this_year"].liters == 116
    assert stats["periods"]["this_year"].distance_km == 1300
    assert stats["periods"]["last_year"].count == 2
    assert stats["periods"]["last_year"].liters == 65
    assert stats["periods"]["all_time"].distance_km == 1800


def test_extremes_and_consumption():
    summary = make_stats()["summary"]
    assert summary["min_fuel"] == 30
    assert summary["max_fuel"] == 40
    assert summary["min_consumption"] == 7.0
    assert summary["max_consumption"] == 10.0
    assert summary["avg_consumption"] == 8.39
    assert summary["consumption_samples"] == 4
    assert summary["min_cost_per_km"] == 0.42
    assert summary["max_cost_per_km"] == 0.65
    assert summary["first_odometer"] == 1000
    assert summary["last_odometer"] == 2800


def test_monthly_and_yearly_series():
    stats = make_stats()
    assert stats["series"].labels == ["2025-06", "2025-11", "2026-01", "2026-11"]
    assert stats["series"].consumption == [None, 7.0, 8.0, 9.5]
    assert [row["year"] for row in stats["yearly"]] == [2025, 2026]
    assert stats["yearly"][1]["liters"] == 116


def test_stats_pages_render(client):
    from conftest import login

    login(client)
    for path in ("/stats/fuel", "/stats/costs", "/stats/distance", "/charts"):
        response = client.get(path)
        assert response.status_code == 200
        assert "Yearly overview" in response.text
