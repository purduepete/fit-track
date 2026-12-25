# Architecture

Fit Track is a small three-tier app: Apple Health exports and Zwift rides from
Strava feed a Python API that persists to SQLite, and a React SPA reads it back.

```
┌─────────────┐   embedded route + HR + distance samples
│ Apple Watch │──────────────────────────┐
└─────────────┘                           ▼
      │ syncs                    ┌───────────────────┐
      ▼                          │ Health Auto Export │  (iOS app)
┌─────────────┐                  └───────────────────┘
│ Apple Health│                           │ JSON POST + Bearer token
└─────────────┘                           │ (Tailscale)
                                          ▼
      ┌─────────────────────────────────────────────────────┐
      │ FastAPI on headlonglabs-vps (127.0.0.1:8791)        │
      │  /api/ingest  → raw store → normalize → upsert      │
      │  /api/workouts, /api/dashboard  (read)              │
      │  Strava sync thread (Zwift virtual rides)           │
      │  /            → static React SPA                    │
      └─────────────────────────────────────────────────────┘
                                          │ SQLAlchemy
                                          ▼
                       SQLite /var/lib/fit-track/fit-track.db
```

Public access goes through Cloudflare Access at `fit-track.headlonglabs.com`; the
private path is Tailscale on port 8791. See [deployment](deployment.md).

## Backend modules (`backend/app`)

| Module         | Responsibility                                                                                                                                                                                                    |
| -------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `config.py`    | Env-driven settings, including `DATABASE_PATH`.                                                                                                                                                                   |
| `db.py`        | Engine + session factory + `get_db` dependency. `begin_write` takes the write lock. Without `DATABASE_PATH` readiness fails.                                                                                                 |
| `models.py`    | ORM tables; raw payloads are stored compressed.                                                                                                                                                                   |
| `auth.py`      | Bearer-token validation against SHA-256 hashes; `require_ingest` / `require_read` / `require_control`, with gateway read access behind Cloudflare Access and Tailscale. Refreshes `last_used_utc` at most hourly. |
| `normalize.py` | Pure parsing of Health Auto Export JSON → dataclasses; idempotent persistence + split computation. Exposes `synth_workout_uuid`, shared with the XML backfill so both import paths mint identical ids.            |
| `strava.py`    | Strava OAuth token handling and the Zwift ride importer.                                                                                                                                                          |
| `geo.py`       | Haversine + split computation from GPS route or distance samples (pure, heavily tested).                                                                                                                          |
| `routers/`     | `ingest`, `workouts`, `dashboard`, `strava`, `profile` endpoints.                                                                                                                                                 |
| `main.py`      | App wiring; serves the built SPA in production.                                                                                                                                                                   |

## Database access

SQLite allows one writer at a time and never blocks readers (WAL). Any unit that reads and then writes based on what
it read calls `begin_write` first, which waits up to 30 seconds for the lock. That keeps Health imports, Strava imports
and point edits from interleaving. See [schema](schema.md).
VO₂ max interpretation needs the athlete's age + sex, from `ATHLETE_BIRTH_DATE`
and `ATHLETE_SEX` in `app.env`. A blank birth date disables the interpretation
instead of failing startup.

## Design decisions

- **Parsing is pure and DB-free** so it can be unit-tested in isolation; only
  `persist_payload` touches the database.
- **Raw payloads are stored first** (`raw_ingest_events`, deduped by hash)
  so a parser fix can be re-applied without re-exporting from the phone.
- **Idempotency** is keyed on the Apple workout UUID or `strava:<id>`; child rows
  (route, samples, splits) are deleted and rebuilt on re-ingest.
- **Timezone**: workout timestamps carry an offset; we store canonical UTC plus
  `tz_offset_minutes`, and derive `local_date` from the local calendar day so
  day-grouping matches what you saw on the watch.
