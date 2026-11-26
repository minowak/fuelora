import math
import secrets
import time
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from urllib.parse import quote

from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.orm import Session

from .auth import (
    clear_session_cookie,
    ensure_initial_user,
    hash_password,
    set_session_cookie,
    user_from_request,
    verify_password,
)
from .config import APP_NAME, CURRENCY
from .database import SessionLocal, get_db, init_db
from .models import FuelEntry, User, Vehicle
from .services.importer import ImportPreview, import_entries, parse_fuelio_csv
from .services.stats import compute_stats, enrich_entries

BASE_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

NOTICES = {
    "entry_saved": "Fuel entry saved.",
    "entry_deleted": "Fuel entry deleted.",
    "vehicle_saved": "Vehicle saved.",
    "vehicle_deleted": "Vehicle and all of its fuel entries were deleted.",
    "password_saved": "Password updated.",
    "imported": "Import finished.",
    "import_expired": "Import session expired. Please upload the file again.",
    "add_vehicle_first": "Add a vehicle before logging fuel entries.",
}


def fmt(value: object, digits: int = 2) -> str:
    if value is None:
        return "—"
    try:
        return f"{float(value):,.{digits}f}".replace(",", "\u00a0")
    except (TypeError, ValueError):
        return "—"


def fmt_date(value: date | None) -> str:
    return value.strftime("%d %b %Y") if value else "—"


templates.env.filters["fmt"] = fmt
templates.env.filters["fmt_date"] = fmt_date
templates.env.globals.update(
    app_name=APP_NAME,
    currency=CURRENCY,
    notices=NOTICES,
    today=date.today(),
)

MANIFEST = {
    "name": APP_NAME,
    "short_name": APP_NAME,
    "description": "Vehicle fuel consumption journal",
    "start_url": "/",
    "scope": "/",
    "display": "standalone",
    "orientation": "any",
    "background_color": "#f3f6f3",
    "theme_color": "#15251d",
    "icons": [
        {
            "src": "/static/icons/icon-192.png",
            "sizes": "192x192",
            "type": "image/png",
            "purpose": "any",
        },
        {
            "src": "/static/icons/icon-512.png",
            "sizes": "512x512",
            "type": "image/png",
            "purpose": "any maskable",
        },
    ],
}

IMPORT_STORE: dict[str, tuple[float, ImportPreview]] = {}


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    with SessionLocal() as db:
        ensure_initial_user(db)
    yield


app = FastAPI(title=APP_NAME, lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")


@app.middleware("http")
async def auth_guard(request: Request, call_next):
    path = request.url.path
    if path.startswith("/static") or path in {
        "/login",
        "/logout",
        "/health",
        "/manifest.webmanifest",
        "/service-worker.js",
    }:
        request.state.user = user_from_request(request)
        return await call_next(request)
    username = user_from_request(request)
    if not username:
        target = path + (f"?{request.url.query}" if request.url.query else "")
        return RedirectResponse(f"/login?next={quote(target, safe='')}", status_code=303)
    request.state.user = username
    return await call_next(request)


def render(request: Request, name: str, context: dict | None = None, status: int = 200):
    return templates.TemplateResponse(
        request=request,
        name=name,
        context=context or {},
        status_code=status,
    )


def load_vehicles(db: Session) -> list[Vehicle]:
    return list(db.scalars(select(Vehicle).order_by(Vehicle.name)).all())


def load_views(db: Session, vehicle_id: int | None = None):
    query = select(FuelEntry)
    if vehicle_id:
        query = query.where(FuelEntry.vehicle_id == vehicle_id)
    entries = db.scalars(query).all()
    names = {vehicle.id: vehicle.name for vehicle in load_vehicles(db)}
    return enrich_entries(entries, names)


def parse_entry_form(form, db: Session) -> tuple[dict | None, list[str]]:
    errors: list[str] = []
    try:
        entry_date = date.fromisoformat(str(form.get("date", "")).strip())
    except ValueError:
        entry_date = None
        errors.append("Enter a valid date.")
    try:
        vehicle_id = int(form.get("vehicle_id", ""))
    except (TypeError, ValueError):
        vehicle_id = None
        errors.append("Select a vehicle.")
    if vehicle_id is not None and db.get(Vehicle, vehicle_id) is None:
        vehicle_id = None
        errors.append("Select a valid vehicle.")

    values = {}
    for field, label in (
        ("odometer_km", "Odometer"),
        ("fuel_liters", "Fuel amount"),
        ("price_per_liter", "Price per litre"),
    ):
        try:
            values[field] = float(str(form.get(field, "")).strip().replace(",", "."))
        except (TypeError, ValueError):
            values[field] = None
            errors.append(f"{label} must be a number.")
    if values["odometer_km"] is not None and values["odometer_km"] < 0:
        errors.append("Odometer cannot be negative.")
    if values["fuel_liters"] is not None and values["fuel_liters"] <= 0:
        errors.append("Fuel amount must be greater than zero.")
    if values["price_per_liter"] is not None and values["price_per_liter"] < 0:
        errors.append("Price per litre cannot be negative.")

    total_raw = str(form.get("total_price", "")).strip().replace(",", ".")
    if total_raw:
        try:
            total_price = float(total_raw)
        except ValueError:
            total_price = None
            errors.append("Total price must be a number.")
    elif values["fuel_liters"] is not None and values["price_per_liter"] is not None:
        total_price = round(values["fuel_liters"] * values["price_per_liter"], 2)
    else:
        total_price = None
    if total_price is not None and total_price < 0:
        errors.append("Total price cannot be negative.")

    if errors:
        return None, errors
    return {
        "vehicle_id": vehicle_id,
        "date": entry_date,
        "odometer_km": values["odometer_km"],
        "fuel_liters": values["fuel_liters"],
        "price_per_liter": values["price_per_liter"],
        "total_price": total_price,
        "station": str(form.get("station", "")).strip() or None,
        "notes": str(form.get("notes", "")).strip() or None,
    }, []


def stats_context(db: Session, vehicle_id: int | None) -> dict:
    vehicles = load_vehicles(db)
    if vehicle_id is not None and not any(v.id == vehicle_id for v in vehicles):
        vehicle_id = None
    views = load_views(db, vehicle_id)
    return {
        "vehicles": vehicles,
        "vehicle_id": vehicle_id,
        "stats": compute_stats(views),
        "selected_vehicle": next((v for v in vehicles if v.id == vehicle_id), None),
    }


@app.get("/health")
async def health():
    return JSONResponse({"status": "ok"})


@app.get("/manifest.webmanifest")
async def manifest():
    return JSONResponse(MANIFEST, media_type="application/manifest+json")


@app.get("/service-worker.js")
async def service_worker():
    return FileResponse(
        BASE_DIR / "static" / "service-worker.js",
        media_type="application/javascript",
        headers={"Service-Worker-Allowed": "/", "Cache-Control": "no-cache"},
    )


@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request, next: str = "/"):
    return render(request, "login.html", {"error": None, "next": next})


@app.post("/login")
async def login_submit(request: Request, db: Session = Depends(get_db)):
    form = await request.form()
    username = str(form.get("username", "")).strip()
    password = str(form.get("password", ""))
    user = db.scalar(select(User).where(User.username == username))
    if user is None or not verify_password(password, user.password_hash):
        return render(
            request,
            "login.html",
            {
                "error": "Invalid username or password.",
                "next": str(form.get("next") or "/"),
            },
            status=401,
        )
    target = str(form.get("next") or "/")
    if not target.startswith("/") or target.startswith("//"):
        target = "/"
    response = RedirectResponse(target, status_code=303)
    set_session_cookie(response, user.username)
    return response


@app.get("/logout")
async def logout():
    response = RedirectResponse("/login", status_code=303)
    clear_session_cookie(response)
    return response


@app.get("/", response_class=HTMLResponse)
async def dashboard(
    request: Request,
    db: Session = Depends(get_db),
    vehicle_id: int | None = None,
    page: int = 1,
):
    context = stats_context(db, vehicle_id)
    views = load_views(db, context["vehicle_id"])
    rows_all = list(reversed(views))
    per_page = 25
    pages = max(1, math.ceil(len(rows_all) / per_page))
    page = min(max(page, 1), pages)
    context.update(
        rows=rows_all[(page - 1) * per_page : page * per_page],
        page=page,
        pages=pages,
        total_entries=len(rows_all),
    )
    return render(request, "dashboard.html", context)


@app.get("/entries/new", response_class=HTMLResponse)
async def new_entry_page(
    request: Request,
    db: Session = Depends(get_db),
    vehicle_id: int | None = None,
):
    vehicles = load_vehicles(db)
    if not vehicles:
        return RedirectResponse("/vehicles?notice=add_vehicle_first", status_code=303)
    return render(
        request,
        "entry_form.html",
        {
            "vehicles": vehicles,
            "vehicle_id": vehicle_id or vehicles[0].id,
            "entry": None,
            "values": {"date": date.today().isoformat()},
            "errors": [],
            "action": "/entries",
        },
    )


@app.post("/entries")
async def create_entry(request: Request, db: Session = Depends(get_db)):
    form = await request.form()
    data, errors = parse_entry_form(form, db)
    if errors:
        return render(
            request,
            "entry_form.html",
            {
                "vehicles": load_vehicles(db),
                "vehicle_id": form.get("vehicle_id"),
                "entry": None,
                "values": dict(form),
                "errors": errors,
                "action": "/entries",
            },
            status=400,
        )
    db.add(FuelEntry(**data))
    db.commit()
    return RedirectResponse("/?notice=entry_saved", status_code=303)


@app.get("/entries/{entry_id}/edit", response_class=HTMLResponse)
async def edit_entry_page(
    request: Request, entry_id: int, db: Session = Depends(get_db)
):
    entry = db.get(FuelEntry, entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="Fuel entry not found")
    return render(
        request,
        "entry_form.html",
        {
            "vehicles": load_vehicles(db),
            "vehicle_id": entry.vehicle_id,
            "entry": entry,
            "values": {
                "date": entry.date.isoformat(),
                "odometer_km": entry.odometer_km,
                "fuel_liters": entry.fuel_liters,
                "price_per_liter": entry.price_per_liter,
                "total_price": entry.total_price,
                "station": entry.station or "",
                "notes": entry.notes or "",
            },
            "errors": [],
            "action": f"/entries/{entry_id}",
        },
    )


@app.post("/entries/{entry_id}")
async def update_entry(
    request: Request, entry_id: int, db: Session = Depends(get_db)
):
    entry = db.get(FuelEntry, entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="Fuel entry not found")
    form = await request.form()
    data, errors = parse_entry_form(form, db)
    if errors:
        return render(
            request,
            "entry_form.html",
            {
                "vehicles": load_vehicles(db),
                "vehicle_id": form.get("vehicle_id"),
                "entry": entry,
                "values": dict(form),
                "errors": errors,
                "action": f"/entries/{entry_id}",
            },
            status=400,
        )
    for field, value in data.items():
        setattr(entry, field, value)
    db.commit()
    return RedirectResponse("/?notice=entry_saved", status_code=303)


@app.post("/entries/{entry_id}/delete")
async def delete_entry(entry_id: int, db: Session = Depends(get_db)):
    entry = db.get(FuelEntry, entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="Fuel entry not found")
    db.delete(entry)
    db.commit()
    return RedirectResponse("/?notice=entry_deleted", status_code=303)


@app.get("/vehicles", response_class=HTMLResponse)
async def vehicles_page(request: Request, db: Session = Depends(get_db)):
    vehicles = load_vehicles(db)
    views = load_views(db)
    per_vehicle = []
    for vehicle in vehicles:
        vehicle_views = [v for v in views if v.vehicle_id == vehicle.id]
        stats = compute_stats(vehicle_views)["summary"]
        per_vehicle.append({"vehicle": vehicle, "stats": stats})
    return render(
        request,
        "vehicles.html",
        {"vehicles": vehicles, "per_vehicle": per_vehicle, "errors": []},
    )


@app.post("/vehicles")
async def create_vehicle(request: Request, db: Session = Depends(get_db)):
    form = await request.form()
    name = str(form.get("name", "")).strip()
    errors = [] if name else ["Vehicle name is required."]
    if errors:
        return render(
            request,
            "vehicles.html",
            {
                "vehicles": load_vehicles(db),
                "per_vehicle": [],
                "errors": errors,
                "values": dict(form),
            },
            status=400,
        )
    db.add(
        Vehicle(
            name=name,
            make=str(form.get("make", "")).strip() or None,
            model=str(form.get("model", "")).strip() or None,
            notes=str(form.get("notes", "")).strip() or None,
        )
    )
    db.commit()
    return RedirectResponse("/vehicles?notice=vehicle_saved", status_code=303)


@app.post("/vehicles/{vehicle_id}")
async def update_vehicle(
    request: Request, vehicle_id: int, db: Session = Depends(get_db)
):
    vehicle = db.get(Vehicle, vehicle_id)
    if vehicle is None:
        raise HTTPException(status_code=404, detail="Vehicle not found")
    form = await request.form()
    name = str(form.get("name", "")).strip()
    if not name:
        raise HTTPException(status_code=400, detail="Vehicle name is required")
    vehicle.name = name
    vehicle.make = str(form.get("make", "")).strip() or None
    vehicle.model = str(form.get("model", "")).strip() or None
    vehicle.notes = str(form.get("notes", "")).strip() or None
    db.commit()
    return RedirectResponse("/vehicles?notice=vehicle_saved", status_code=303)


@app.post("/vehicles/{vehicle_id}/delete")
async def delete_vehicle(vehicle_id: int, db: Session = Depends(get_db)):
    vehicle = db.get(Vehicle, vehicle_id)
    if vehicle is None:
        raise HTTPException(status_code=404, detail="Vehicle not found")
    db.delete(vehicle)
    db.commit()
    return RedirectResponse("/vehicles?notice=vehicle_deleted", status_code=303)


@app.get("/stats/fuel", response_class=HTMLResponse)
async def stats_fuel(
    request: Request,
    db: Session = Depends(get_db),
    vehicle_id: int | None = None,
):
    return render(request, "stats_fuel.html", stats_context(db, vehicle_id))


@app.get("/stats/costs", response_class=HTMLResponse)
async def stats_costs(
    request: Request,
    db: Session = Depends(get_db),
    vehicle_id: int | None = None,
):
    return render(request, "stats_costs.html", stats_context(db, vehicle_id))


@app.get("/stats/distance", response_class=HTMLResponse)
async def stats_distance(
    request: Request,
    db: Session = Depends(get_db),
    vehicle_id: int | None = None,
):
    return render(
        request, "stats_distance.html", stats_context(db, vehicle_id)
    )


@app.get("/charts", response_class=HTMLResponse)
async def charts_page(
    request: Request,
    db: Session = Depends(get_db),
    vehicle_id: int | None = None,
):
    context = stats_context(db, vehicle_id)
    series = context["stats"]["series"]
    context["chart_data"] = {
        "labels": series.labels,
        "consumption": series.consumption,
        "distance": series.distance_km,
        "costPerKm": series.cost_per_km,
        "cost": series.cost,
        "liters": series.liters,
        "pricePerLiter": series.price_per_liter,
        "count": series.count,
        "currency": CURRENCY,
    }
    return render(request, "charts.html", context)


def _store_preview(preview: ImportPreview) -> str:
    now = time.time()
    for token, (stored_at, _) in list(IMPORT_STORE.items()):
        if now - stored_at > 3600:
            IMPORT_STORE.pop(token, None)
    token = secrets.token_urlsafe(16)
    IMPORT_STORE[token] = (now, preview)
    return token


@app.get("/import", response_class=HTMLResponse)
async def import_page(request: Request):
    return render(request, "import.html", {"preview": None, "token": None, "error": None})


@app.post("/import/preview", response_class=HTMLResponse)
async def import_preview(request: Request, file: UploadFile = File(...)):
    try:
        content = (await file.read()).decode("utf-8-sig", errors="replace")
        preview = parse_fuelio_csv(content)
    except Exception:
        return render(
            request,
            "import.html",
            {"preview": None, "token": None, "error": "Could not read that CSV file."},
            status=400,
        )
    return render(
        request,
        "import.html",
        {"preview": preview, "token": _store_preview(preview), "error": None},
    )


@app.post("/import/confirm")
async def import_confirm(request: Request, db: Session = Depends(get_db)):
    form = await request.form()
    token = str(form.get("token", ""))
    stored = IMPORT_STORE.pop(token, None)
    if stored is None:
        return RedirectResponse("/import?notice=import_expired", status_code=303)
    preview = stored[1]
    created, skipped = import_entries(db, preview.vehicle_name, preview.entries)
    return RedirectResponse(
        f"/?notice=imported&created={created}&skipped={skipped}", status_code=303
    )


@app.get("/settings", response_class=HTMLResponse)
async def settings_page(request: Request):
    return render(request, "settings.html", {"errors": [], "username": request.state.user})


@app.post("/settings/password", response_class=HTMLResponse)
async def change_password(request: Request, db: Session = Depends(get_db)):
    form = await request.form()
    current = str(form.get("current_password", ""))
    new = str(form.get("new_password", ""))
    confirm = str(form.get("confirm_password", ""))
    errors = []
    user = db.scalar(select(User).where(User.username == request.state.user))
    if user is None or not verify_password(current, user.password_hash):
        errors.append("Current password is incorrect.")
    if len(new) < 8:
        errors.append("New password must be at least 8 characters long.")
    if new != confirm:
        errors.append("New passwords do not match.")
    if errors:
        return render(
            request,
            "settings.html",
            {"errors": errors, "username": request.state.user},
            status=400,
        )
    user.password_hash = hash_password(new)
    db.commit()
    return RedirectResponse("/settings?notice=password_saved", status_code=303)
