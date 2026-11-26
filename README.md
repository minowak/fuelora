# Fuelora

A self-hosted journal for vehicles and fuel consumption. Everything is metric (km, L, l/100km) and all data stays in a local SQLite file.

## Features

- **Dashboard** — all refuels, newest first, with date, mileage, distance, fuel, price/L, total, l/100km, cost/km, vehicle filter and pagination.
- **Vehicles** — add, rename and delete vehicles with per-vehicle summaries.
- **Fuel log** — add, edit and delete entries; total price is auto-calculated from litres × price/L but can be overridden.
- **Statistics** — dedicated pages for [fuel](app/templates/stats_fuel.html), [costs](app/templates/stats_costs.html) and [distance](app/templates/stats_distance.html): this/last month, this/last year, all-time totals, lowest/highest values, averages and a yearly overview.
- **Charts** — monthly consumption, distance, cost/km, total spend, fuel volume and price/L in one place.
- **Import** — preview and import a Fuelio CSV export (`Fuelio_*.csv`); duplicates are skipped.
- **Auth** — single shared username/password with a signed, HTTP-only session cookie.
- **PWA** — installable on iPhone/iPad via Safari → Share → Add to Home Screen, with an offline fallback page.

## Quick start (Docker Compose on a NAS)

```bash
cp .env.example .env
# edit .env and set FUELORA_PASSWORD
docker compose up -d --build
```

Open `http://<nas-ip>:8000`. The SQLite database is stored in `./data/fuelora.db`.

If `FUELORA_PASSWORD` is left empty, a random password is generated on first start. It is printed in `docker logs fuelora` and written to `data/initial_credentials.txt`. Change it later under **Settings**.

To update after pulling code changes:

```bash
docker compose up -d --build
```

## Configuration

Set these in `.env` (or directly in [docker-compose.yml](docker-compose.yml)):

| Variable | Default | Purpose |
| --- | --- | --- |
| `FUELORA_USERNAME` | `admin` | Initial login name. |
| `FUELORA_PASSWORD` | empty | Initial password; empty means generated on first start. |
| `FUELORA_SECRET_KEY` | empty | Signs session cookies. A generated key is saved to `data/secret.key`; set a fixed value to keep sessions valid across container rebuilds. |
| `FUELORA_CURRENCY` | `PLN` | Label shown next to all money values. |
| `FUELORA_COOKIE_SECURE` | empty | Set to `1` when serving over HTTPS so cookies are marked `Secure`. |
| `TZ` | `Europe/Warsaw` | Container timezone. |
| `FUELORA_DATA_DIR` | `/app/data` in Docker | Directory for the database and generated credentials. |

The compose file maps port `8000:8000`; change the left side if that port is taken.

## Importing Fuelio data

1. Sign in and open **Import**.
2. Upload your `Fuelio_*.csv` export and review the preview.
3. Confirm to save the entries.

Only the `## Vehicle` section (vehicle name) and the `## Log` section (date, odometer in km, fuel in L, total price and price per litre) are read; all other columns and sections are ignored. A flat CSV with columns `Date`, `Odometer (km)`, `Fuel (L)`, `Price per litre`, `Total price` is also accepted. An entry is considered a duplicate when the vehicle, date, odometer and fuel amount match an existing entry, so importing the same file twice is safe.

## How the numbers are calculated

- Distance for an entry is the odometer difference from the previous entry of the **same vehicle**.
- Consumption is `fuel litres / distance × 100`. The first entry of a vehicle has no previous odometer, so consumption and cost/km are shown as `—`.
- Cost/km is `total price / distance`.
- Period statistics use calendar months/years; distance is attributed to the month of the later refuel.
- Average consumption on the dashboard and stats pages is distance-weighted across all eligible entries.

## PWA on iPhone

Service workers require a secure context, so serve Fuelora over HTTPS (for example through a reverse proxy) or from `localhost`. Then open the site in Safari, tap **Share** → **Add to Home Screen**. In standalone mode the layout switches to a bottom tab bar (Dashboard, Charts, Vehicles, Log fuel and **More** for stats/import/settings) with safe-area support, a solid status bar and no blurred top bar. Set `FUELORA_COOKIE_SECURE=1` when using HTTPS.

## Backups

Stop the container and copy the `data/` directory. It contains `fuelora.db`, `secret.key` (session signing key) and, if generated, `initial_credentials.txt`. Keep `secret.key` with the database so existing logins remain valid.

## Local development

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn app.main:app --reload --port 8000
```

Run the test suite with:

```bash
.venv/bin/python -m pytest -q
```

The app uses [FastAPI](https://fastapi.tiangolo.com/) with Jinja2 templates, SQLAlchemy/SQLite, [Chart.js](https://www.chartjs.org/) (MIT) and vendored [Bootstrap Icons](https://icons.getbootstrap.com/) (MIT). Tests use pytest with FastAPI's `TestClient` and a temporary database.
