# Fit Track

First entry keeps the mounted shell hidden until the active route and its initial data-backed sections are ready. Shell and content enter together over 600ms; reduced motion skips the fade. Initial content stays visible after the entrance; newly mounted route content retains its own entrance. Refreshes and later navigation retain the shell.

Track your Apple Watch / iPhone **workouts** on Windows — export daily from
Health, store it in SQLite, and browse a web dashboard with **mileage splits**,
a **route map**, and **heart-rate** charts.

No Mac required. Route, HR and distance data all come from the JSON that
[Health Auto Export](https://apps.apple.com/app/health-auto-export/id1115567069)
produces, so a single daily export drives everything.

```
Apple Watch ─▶ Apple Health ─▶ Health Auto Export (iOS)
     ──POST(token) over Tailscale──▶  FastAPI /api/ingest
     ─▶ SQLite on headlonglabs-vps
     ─▶ React + Recharts + Leaflet dashboard
```

## Features

- **Direct upload**: Health Auto Export posts its JSON from the phone to the API.
- **Mileage splits** — per-mile / per-km pace + avg HR, computed from the GPS
  route (with a distance-sample fallback for indoor workouts). The mi/km selector
  stays in the Workouts and workout detail headers on phone, tablet and desktop,
  converting distance, pace and elevation, including the Workouts totals. On
  phones, the Workouts selector sits to the right of the column views and the
  weight field is hidden.
  The shared unit choice survives browser sessions on the same site, with a
  server-set cookie fallback when Safari clears local storage.
- **Route map** — the GPS track drawn on OpenStreetMap (no API key).
- **Heart-rate chart** — HR over the course of the workout.
- **Workout date filter**: defaults to Current week, Monday through Sunday in
  Pacific time (including daylight saving). It is the first range option;
  dashboard day links still show that exact day. Dashboard and Workouts share
  a square segmented navigation control with a sliding selected state.
- **Workout totals**: the bottom row totals the loaded workouts in the selected
  type and date range: count, duration, distance and active calories. Overall pace uses
  workouts with both distance and duration; average HR is duration-weighted
  across workouts with HR and positive duration. Max HR is the highest available
  value. Missing measurements stay empty; loading more updates the totals.
  Distances and calories use comma thousands separators; distances retain 2 decimal places.
- **Daily subtotals**: on a day with 2 or more workouts of one type, a subtotal row
  follows that day's workouts, using the same rules as the bottom row. The oldest
  loaded day gets none while more rows remain to load.
- **Power, W/kg and cadence**: Strava rides show average power, W/kg and cadence
  (rpm). Enter your weight in kg on the Workouts page; W/kg is fixed when a ride
  is imported, so a later weight change affects only new rides. Totals average
  these by duration. On phones, empty power cells are hidden.
- **Sorting**: click any column header except Type to sort by it; click again to
  reverse. Pace starts fastest first, the rest highest first. Loaded rows reorder at once.
  When more rows remain, the server sorts the whole range while the table stays on
  screen, so Load more continues in order. Workouts missing the value come last. Sorting by anything except date lists workouts flat with their
  dates, without day groups or daily subtotals. Phones hide the table header, so they
  use the order last chosen on a wider screen. The choice is remembered on the device
  and in a server-set cookie.
- **Column views**: Ride (distance, pace, active kcal, avg HR), Power (avg power,
  W/kg, cadence, elevation) or All. Time, type and duration always show; Ride is the
  default and the choice is remembered like the sort. Distance, avg power and W/kg
  carry a bar sized against the best visible workout of the same type. Sorting by a
  column the view hides shows a "Sorted by" label with a way back to date order. On
  phones each workout is a compact card: time, type and duration, then the metrics.
- **Dashboard**: this week's (Monday to Sunday, Pacific) active days, workout
  time and active energy, matching the Workouts page's default range; resting-HR,
  VO₂ max and sleep trends, plus a 30-day daily-steps chart with a 10k goal line,
  a stepped 7-day block-average line, and green bars on days with a logged
  workout (tap one to open that day on the Workouts page). Weekly totals appear
  above the chart, dated through each week's last recorded day in the chart window.
  Narrow screens show fewer of the oldest weekly totals to keep them on one line.
- **Idempotent ingest** — keyed on the Apple workout UUID; re-ingesting the same
  export never duplicates. Raw payloads are stored for safe re-processing.
- **Simple token auth** — bearer tokens you generate locally; only the hash is
  stored.
- **SiteDock sign-in handoff**: when FitTrack is embedded in SiteDock, it saves
  its token with SiteDock and restores it on load, because Safari on iPad erases
  embedded-frame storage when the app closes. It only talks to a direct parent
  whose origin is in `VITE_SITEDOCK_ORIGINS` (comma-separated, set at build
  time; defaults to `https://jimbrownhome1.tail8ad282.ts.net:8790` and
  `https://site-dock.headlonglabs.com`). Set `VITE_SITEDOCK_ORIGINS` before the
  frontend build to override them. Firefox
  doesn't expose `location.ancestorOrigins`, so the handoff is off there.

## Repository layout

| Path               | Purpose                                                                                                |
| ------------------ | ------------------------------------------------------------------------------------------------------ |
| `backend/app/`     | FastAPI app: config, db, models, auth, normalizer, geo/splits, Strava sync, routers                    |
| `backend/scripts/` | `token_admin` / `New-IngestToken.ps1`, replay and backfill tools |
| `backend/tests/`   | pytest suite (geo, normalizer, persistence, Strava, API)                                               |
| `frontend/`        | React + Vite + TS dashboard (Recharts, react-leaflet)                                                  |
| `deploy/`          | Launcher, SQLite schema (`deploy/sqlite`) and the previous PostgreSQL files            |
| `docs/`            | Architecture, data pipeline, splits algorithm, API, schema, testing, deployment                        |

## Hosting

Since 12/25/2026 Fit Track runs on the OVHcloud VPS `headlonglabs-vps` with a SQLite database. See
[docs/deployment.md](docs/deployment.md).

- Public dashboard: `https://fit-track.headlonglabs.com`, protected by Cloudflare Access.
- Private dashboard: `https://headlonglabs-vps.tail8ad282.ts.net:8791` (Tailscale).
- Upload endpoint: append `/api/ingest/health-auto-export` to the private URL. Uploads require an ingest-scoped
  bearer token.
- `DATABASE_PATH` names the SQLite file. The app never creates it, and without it readiness fails.
- `GATEWAY_READ_AUTH=true` removes the dashboard's second token prompt. Enable it only with a loopback listener and
  protected Cloudflare Access / private Tailscale routes. Its default is false; ingest authentication stays enabled.
## Local development

Prerequisites: Python 3.12+ and Node 20+.

```powershell
# 1. Backend
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-dev.txt
Copy-Item .env.example .env   # then set DATABASE_PATH

# 2. Create the database at the DATABASE_PATH you set
.\.venv\Scripts\python.exe -c "import sqlite3,sys; d=sqlite3.connect(sys.argv[1]); d.execute('PRAGMA journal_mode=WAL'); d.executescript(open(r'..\deploy\sqlite\001_initial.sql').read())" C:\path\to\fit-track.db

# 3. Create tokens (shown once)
.\scripts\New-IngestToken.ps1 -Name iphone-hae  -Scope ingest
.\scripts\New-IngestToken.ps1 -Name dashboard   -Scope read

# 4. Run the API
.\.venv\Scripts\uvicorn.exe app.main:app --reload
```

```powershell
# 5. Frontend (separate terminal), proxies /api to :8000
cd frontend
npm install
npm run dev        # http://localhost:5173  (paste the read token)
```

Only the SHA-256 hash of a token is stored, so mint a new one on another machine.

**`403` from a dashboard endpoint** is a scope mismatch; an invalid token
returns `401`. The dashboard needs a `read`-scoped token, so a `403` normally
means the `ingest` token was pasted instead. Check with
`python -m scripts.token_admin list`.

## Daily workflow

Health Auto Export on the phone posts to the upload endpoint a few times a day; Zwift rides come from Strava every
15 minutes. Nothing runs on a PC. See [`docs/data-pipeline.md`](docs/data-pipeline.md) for the phone setup and the
one-time historical backfill (`backfill_export_xml.py`).
## Testing

```powershell
cd backend;  .\.venv\Scripts\python.exe -m pytest -q     # backend
cd frontend; npm run test                                # frontend
```

See [`docs/testing.md`](docs/testing.md) for the local checks.

## Release

Follow solution-deploy `vps/README.md`: build the frontend, package `backend/app`, `backend/scripts`,
`backend/requirements.txt`, `deploy`, `frontend/dist` and `README.md`, then run `bootstrap.sh release fit-track`. It
installs the Python packages into the new release before switching to it. `Deploy.ps1` and `Ship.ps1` refuse this app.
## Uptime monitoring

`.github/workflows/uptime.yml` runs three times a day. It requests `/api/health`
on the public hostname and passes only when Cloudflare Access answers with its
sign-in redirect, so it catches a broken Access application, DNS record or
tunnel route. jimbrownhome checks `/api/ready`, including the database, every 5 minutes.

```powershell
gh workflow run uptime.yml                          # probe production
gh workflow run uptime.yml -f base_url=https://...  # probe something else
```

Runs started with `base_url` log `manual override` as their target, so a
deliberate test of the check is never mistaken for a real outage.

## Database-change policy

Schema changes are numbered files in `deploy/sqlite`, rehearsed on a copy of the latest backup and applied with the app
stopped. `reprocess_events.py`, `backfill_export_xml.py`, `enrich_from_strava.py` and `remove_excluded_workouts.py`
write to the live database. Get an independent model review before running any of them, or any other change, against
it. The test suite uses temporary SQLite databases and touches nothing real.
## Documentation

- [Architecture](docs/architecture.md)
- [Data pipeline & Health Auto Export setup](docs/data-pipeline.md)
- [Splits algorithm](docs/splits-algorithm.md)
- [GPS outlier filter](docs/gps-filter.md)
- [API reference](docs/api.md)
- [Database schema](docs/schema.md)
- [Testing](docs/testing.md)

## Tooltips

`frontend/src/siteSettings.ts` sets `SHOW_TOOLTIPS` to `false` by default.
Chart tooltips remain enabled. Set it to `true` and redeploy to show control
hints. Control descriptions remain available to screen readers when hints are off.

## Workout data points

Full workout points load in the background when a workout opens or refreshes.
The point editor reuses those points without a second request when opened.
After a save, points refresh in the background before the editor shows them again.
Page navigation and Save share the bottom row, with Save at the right. The
top-right X closes the editor and discards unsaved changes; Escape and outside
clicks preserve unsaved edits.

## Theme preferences

The route icon and browser favicon follow the selected light or Midnight theme.
The installed app and Apple touch icon use the Midnight version.
Midnight uses dark blue page and dialog backgrounds with blue highlights. Section
labels and the selected theme control retain their lighter blue color.

Dashboard and Workouts keep their views mounted when switching tabs. Workouts retains filters
and loaded rows while checking for fresh data on return. Content enters over 160ms, separately
from the navigation selection slide; reduced-motion disables both animations. Scrollbar space
is reserved so switching between short and long pages doesn't move the header.

The header uses compact icon buttons for Refresh, Pull Strava data and Appearance.
Its clock shows the latest underlying data import time, not the page refresh time.
Header controls have accessible labels without hover tooltips. The timestamp's accessible
label includes its full local date and relative age.
Successful Strava pull messages disappear after 5 seconds. Running status and errors remain
visible until the pull finishes or another attempt replaces the error.
Appearance opens a themed Light / Midnight / System segmented control, with Midnight as the default.
System follows OS changes live. Arrow keys, Home and End select a theme; Escape closes the popover.
Pressing Appearance again also closes the popover, including on touch devices.
The `fittrack_theme` storage key accepts `system`, `light` and `midnight`; legacy `dark` values migrate to Midnight.
