import csv
import io
from dataclasses import dataclass
from datetime import date, datetime
from typing import Iterable

from sqlalchemy.orm import Session

from ..models import FuelEntry, Vehicle

DATE_FORMATS = (
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%d.%m.%Y",
    "%d-%m-%Y",
    "%d/%m/%Y",
    "%m/%d/%Y",
)

DATE_KEYS = ("date", "data")
ODO_KEYS = ("odo (km)", "odo", "odometer", "odometer (km)", "odometer_km", "km", "mileage")
FUEL_KEYS = ("fuel (l)", "fuel", "liters", "litres", "l", "volume")
TOTAL_KEYS = ("price", "total price", "total", "cost", "amount")
UNIT_KEYS = ("price per litre", "price per liter", "volume price", "price/l", "unit price")
STATION_KEYS = ("city", "station", "station name")
NOTES_KEYS = ("notes", "note", "description")


@dataclass
class ParsedEntry:
    date: date
    odometer_km: float
    fuel_liters: float
    price_per_liter: float
    total_price: float
    station: str | None = None
    notes: str | None = None

    @property
    def dedupe_key(self) -> tuple[date, float, float]:
        return (self.date, round(self.odometer_km, 3), round(self.fuel_liters, 3))


@dataclass
class ImportPreview:
    vehicle_name: str
    entries: list[ParsedEntry]
    skipped: int
    source_format: str


def parse_date(value: str) -> date | None:
    value = value.strip()
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    return None


def parse_number(value: str) -> float | None:
    value = value.strip().replace(",", ".")
    if not value:
        return None
    try:
        return float(value)
    except ValueError:
        return None


def _index(header: list[str], keys: Iterable[str]) -> int | None:
    lookup = {column.strip().lower(): i for i, column in enumerate(header)}
    for key in keys:
        if key in lookup:
            return lookup[key]
    return None


def _cell(row: list[str], index: int | None) -> str:
    if index is None or index >= len(row):
        return ""
    return row[index].strip()


def _build_entry(
    header: list[str], row: list[str], *, fuelio: bool = False
) -> tuple[ParsedEntry | None, str | None]:
    if fuelio:
        if _cell(row, _index(header, ("missed",))) in {"1", "true", "True"}:
            return None, "missed"
        if _cell(row, _index(header, ("exclude distance",))) in {"1", "true", "True"}:
            return None, "excluded"

    parsed_date = parse_date(_cell(row, _index(header, DATE_KEYS)))
    odo = parse_number(_cell(row, _index(header, ODO_KEYS)))
    liters = parse_number(_cell(row, _index(header, FUEL_KEYS)))
    total = parse_number(_cell(row, _index(header, TOTAL_KEYS)))
    unit = parse_number(_cell(row, _index(header, UNIT_KEYS)))
    if parsed_date is None or odo is None or liters is None or liters <= 0:
        return None, "invalid"
    if total is None:
        total = round(unit * liters, 2) if unit is not None else 0.0
    if unit is None:
        unit = total / liters
    station = _cell(row, _index(header, STATION_KEYS)) or None
    notes = _cell(row, _index(header, NOTES_KEYS)) or None
    return (
        ParsedEntry(
            date=parsed_date,
            odometer_km=odo,
            fuel_liters=liters,
            price_per_liter=unit,
            total_price=total,
            station=station,
            notes=notes,
        ),
        None,
    )


def parse_fuelio_csv(content: str) -> ImportPreview:
    rows = list(csv.reader(io.StringIO(content.lstrip("\ufeff"))))
    sections = {
        row[0].strip().lower(): i
        for i, row in enumerate(rows)
        if row and row[0].strip().lower().startswith("## ")
    }

    vehicle_name = "Imported vehicle"
    if "## vehicle" in sections:
        index = sections["## vehicle"]
        if index + 2 < len(rows):
            vehicle_header = rows[index + 1]
            vehicle_row = rows[index + 2]
            name_col = _index(vehicle_header, ("name",))
            candidate = _cell(vehicle_row, name_col)
            if candidate:
                vehicle_name = candidate

    if "## log" in sections:
        index = sections["## log"]
        header = rows[index + 1] if index + 1 < len(rows) else []
        data_rows = []
        for row in rows[index + 2 :]:
            if row and row[0].strip().lower().startswith("## "):
                break
            if any(cell.strip() for cell in row):
                data_rows.append(row)
        source_format = "Fuelio"
        fuelio = True
    else:
        header = rows[0] if rows else []
        data_rows = [row for row in rows[1:] if any(cell.strip() for cell in row)]
        source_format = "CSV"
        fuelio = False

    entries: list[ParsedEntry] = []
    skipped = 0
    seen: set[tuple[date, float, float]] = set()
    for row in data_rows:
        entry, _ = _build_entry(header, row, fuelio=fuelio)
        if entry is None or entry.dedupe_key in seen:
            skipped += 1
            continue
        seen.add(entry.dedupe_key)
        entries.append(entry)

    return ImportPreview(
        vehicle_name=vehicle_name,
        entries=entries,
        skipped=skipped,
        source_format=source_format,
    )


def import_entries(
    db: Session, vehicle_name: str, entries: Iterable[ParsedEntry]
) -> tuple[int, int]:
    vehicle = (
        db.query(Vehicle).filter(Vehicle.name.ilike(vehicle_name)).first()
    )
    if vehicle is None:
        vehicle = Vehicle(name=vehicle_name)
        db.add(vehicle)
        db.flush()

    existing = {
        (entry.date, round(entry.odometer_km, 3), round(entry.fuel_liters, 3))
        for entry in db.query(FuelEntry).filter(FuelEntry.vehicle_id == vehicle.id).all()
    }

    created = 0
    skipped = 0
    for entry in entries:
        if entry.dedupe_key in existing:
            skipped += 1
            continue
        existing.add(entry.dedupe_key)
        db.add(
            FuelEntry(
                vehicle_id=vehicle.id,
                date=entry.date,
                odometer_km=entry.odometer_km,
                fuel_liters=entry.fuel_liters,
                price_per_liter=entry.price_per_liter,
                total_price=entry.total_price,
                station=entry.station,
                notes=entry.notes,
            )
        )
        created += 1
    db.commit()
    return created, skipped
