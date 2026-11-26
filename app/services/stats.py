from collections import defaultdict
from calendar import monthrange
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Iterable


@dataclass
class EntryView:
    id: int
    vehicle_id: int
    vehicle_name: str
    date: date
    odometer_km: float
    fuel_liters: float
    price_per_liter: float
    total_price: float
    station: str | None = None
    notes: str | None = None
    distance_km: float | None = None
    consumption: float | None = None
    cost_per_km: float | None = None


@dataclass
class Aggregated:
    count: int = 0
    liters: float = 0.0
    cost: float = 0.0
    distance_km: float = 0.0
    valid_liters: float = 0.0
    valid_cost: float = 0.0
    consumption: float | None = None
    cost_per_km: float | None = None
    avg_price_per_liter: float | None = None


@dataclass
class PeriodStats:
    label: str
    count: int = 0
    liters: float = 0.0
    distance_km: float = 0.0
    cost: float = 0.0
    consumption: float | None = None
    cost_per_km: float | None = None
    avg_price_per_liter: float | None = None


@dataclass
class Series:
    labels: list[str] = field(default_factory=list)
    liters: list[float] = field(default_factory=list)
    distance_km: list[float] = field(default_factory=list)
    cost: list[float] = field(default_factory=list)
    consumption: list[float | None] = field(default_factory=list)
    cost_per_km: list[float | None] = field(default_factory=list)
    price_per_liter: list[float | None] = field(default_factory=list)
    count: list[int] = field(default_factory=list)


def enrich_entries(
    entries: Iterable[object], vehicle_names: dict[int, str] | None = None
) -> list[EntryView]:
    names = vehicle_names or {}
    ordered = sorted(
        entries,
        key=lambda e: (e.date, e.odometer_km, e.id),
    )
    views: list[EntryView] = []
    last_odometer: dict[int, float] = {}
    for entry in ordered:
        vehicle_name = names.get(entry.vehicle_id, "")
        if not vehicle_name:
            vehicle_name = getattr(getattr(entry, "vehicle", None), "name", "") or ""
        previous = last_odometer.get(entry.vehicle_id)
        distance = entry.odometer_km - previous if previous is not None else None
        if distance is not None and distance <= 0:
            distance = None
        consumption = (
            entry.fuel_liters / distance * 100 if distance and distance > 0 else None
        )
        cost_per_km = entry.total_price / distance if distance and distance > 0 else None
        view = EntryView(
            id=entry.id,
            vehicle_id=entry.vehicle_id,
            vehicle_name=vehicle_name,
            date=entry.date,
            odometer_km=entry.odometer_km,
            fuel_liters=entry.fuel_liters,
            price_per_liter=entry.price_per_liter,
            total_price=entry.total_price,
            station=entry.station,
            notes=entry.notes,
            distance_km=distance,
            consumption=consumption,
            cost_per_km=cost_per_km,
        )
        views.append(view)
        last_odometer[entry.vehicle_id] = entry.odometer_km
    return views


def _aggregate(views: Iterable[EntryView]) -> Aggregated:
    result = Aggregated()
    weighted_price = 0.0
    for view in views:
        result.count += 1
        result.liters += view.fuel_liters
        result.cost += view.total_price
        weighted_price += view.fuel_liters * view.price_per_liter
        if view.distance_km and view.distance_km > 0:
            result.distance_km += view.distance_km
            result.valid_liters += view.fuel_liters
            result.valid_cost += view.total_price
    if result.distance_km > 0:
        result.consumption = result.valid_liters / result.distance_km * 100
        result.cost_per_km = result.valid_cost / result.distance_km
    if result.liters > 0:
        result.avg_price_per_liter = weighted_price / result.liters
    return result


def period_bounds(today: date) -> dict[str, tuple[date | None, date | None]]:
    year, month = today.year, today.month
    this_month_start = date(year, month, 1)
    last_month_end = this_month_start - timedelta(days=1)
    last_month_start = date(last_month_end.year, last_month_end.month, 1)
    return {
        "this_month": (this_month_start, date(year, month, monthrange(year, month)[1])),
        "last_month": (last_month_start, last_month_end),
        "this_year": (date(year, 1, 1), date(year, 12, 31)),
        "last_year": (date(year - 1, 1, 1), date(year - 1, 12, 31)),
        "all_time": (None, None),
    }


def _period_from_aggregate(label: str, agg: Aggregated) -> PeriodStats:
    return PeriodStats(
        label=label,
        count=agg.count,
        liters=round(agg.liters, 2),
        distance_km=round(agg.distance_km, 1),
        cost=round(agg.cost, 2),
        consumption=round(agg.consumption, 2) if agg.consumption is not None else None,
        cost_per_km=round(agg.cost_per_km, 3) if agg.cost_per_km is not None else None,
        avg_price_per_liter=(
            round(agg.avg_price_per_liter, 3)
            if agg.avg_price_per_liter is not None
            else None
        ),
    )


def _safe_min(values: list[float], digits: int = 2) -> float | None:
    return round(min(values), digits) if values else None


def _safe_max(values: list[float], digits: int = 2) -> float | None:
    return round(max(values), digits) if values else None


def _safe_mean(values: list[float], digits: int = 2) -> float | None:
    return round(sum(values) / len(values), digits) if values else None


def compute_stats(views: list[EntryView], today: date | None = None) -> dict:
    today = today or date.today()
    bounds = period_bounds(today)
    ascending = sorted(views, key=lambda v: (v.date, v.id))
    periods = {}
    for key, (start, end) in bounds.items():
        subset = [
            v
            for v in ascending
            if (start is None or v.date >= start) and (end is None or v.date <= end)
        ]
        periods[key] = _period_from_aggregate(key, _aggregate(subset))

    consumptions = [v.consumption for v in ascending if v.consumption is not None]
    liters = [v.fuel_liters for v in ascending]
    costs = [v.total_price for v in ascending]
    prices = [v.price_per_liter for v in ascending]
    costs_per_km = [v.cost_per_km for v in ascending if v.cost_per_km is not None]
    distances = [v.distance_km for v in ascending if v.distance_km is not None]
    overall = _aggregate(ascending)

    summary = {
        "count": overall.count,
        "liters": round(overall.liters, 2),
        "cost": round(overall.cost, 2),
        "distance_km": round(overall.distance_km, 1),
        "avg_consumption": (
            round(overall.consumption, 2) if overall.consumption is not None else None
        ),
        "avg_consumption_per_entry": _safe_mean(consumptions),
        "min_consumption": _safe_min(consumptions),
        "max_consumption": _safe_max(consumptions),
        "avg_fuel": _safe_mean(liters),
        "min_fuel": _safe_min(liters),
        "max_fuel": _safe_max(liters),
        "avg_cost": _safe_mean(costs),
        "min_cost": _safe_min(costs),
        "max_cost": _safe_max(costs),
        "avg_price_per_liter": (
            round(overall.avg_price_per_liter, 3)
            if overall.avg_price_per_liter is not None
            else None
        ),
        "min_price_per_liter": _safe_min(prices, 3),
        "max_price_per_liter": _safe_max(prices, 3),
        "avg_cost_per_km": (
            round(overall.cost_per_km, 3) if overall.cost_per_km is not None else None
        ),
        "min_cost_per_km": _safe_min(costs_per_km, 3),
        "max_cost_per_km": _safe_max(costs_per_km, 3),
        "avg_distance": _safe_mean(distances, 1),
        "min_distance": _safe_min(distances, 1),
        "max_distance": _safe_max(distances, 1),
        "first_date": ascending[0].date if ascending else None,
        "last_date": ascending[-1].date if ascending else None,
        "first_odometer": ascending[0].odometer_km if ascending else None,
        "last_odometer": ascending[-1].odometer_km if ascending else None,
        "consumption_samples": len(consumptions),
    }

    monthly: dict[tuple[int, int], list[EntryView]] = defaultdict(list)
    for view in ascending:
        monthly[(view.date.year, view.date.month)].append(view)
    series = Series()
    years: dict[int, list[EntryView]] = defaultdict(list)
    for (year, month), group in sorted(monthly.items()):
        agg = _aggregate(group)
        series.labels.append(f"{year}-{month:02d}")
        series.liters.append(round(agg.liters, 2))
        series.distance_km.append(round(agg.distance_km, 1))
        series.cost.append(round(agg.cost, 2))
        series.consumption.append(round(agg.consumption, 2) if agg.consumption is not None else None)
        series.cost_per_km.append(round(agg.cost_per_km, 3) if agg.cost_per_km is not None else None)
        series.price_per_liter.append(
            round(agg.avg_price_per_liter, 3) if agg.avg_price_per_liter is not None else None
        )
        series.count.append(agg.count)
        years[year].extend(group)

    yearly = []
    for year in sorted(years):
        agg = _aggregate(years[year])
        yearly.append(
            {
                "year": year,
                **_period_from_aggregate(str(year), agg).__dict__,
            }
        )

    return {
        "periods": periods,
        "summary": summary,
        "series": series,
        "yearly": yearly,
        "latest": ascending[-1] if ascending else None,
    }
