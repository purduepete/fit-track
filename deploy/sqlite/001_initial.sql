-- Fit Track SQLite schema version 1 (headlonglabs-vps). Same tables as PostgreSQL schema 4, which it replaced.
-- Times are naive UTC text as SQLAlchemy writes them. payload_json is zlib-compressed and stays last in its table,
-- so queries on the other columns never read it. payload_ids lists the ids inside a payload, one per line.
BEGIN;
CREATE TABLE solutiondeploy_schema (
    app_id TEXT PRIMARY KEY,
    version INTEGER NOT NULL CHECK (version > 0)
) STRICT;
INSERT INTO solutiondeploy_schema (app_id, version) VALUES ('fit-track', 1);

CREATE TABLE api_tokens (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    token_hash TEXT NOT NULL UNIQUE,
    scope TEXT NOT NULL,
    disabled INTEGER NOT NULL CHECK (disabled IN (0, 1)),
    created_utc TEXT NOT NULL,
    last_used_utc TEXT
) STRICT;

CREATE TABLE raw_ingest_events (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL,
    received_utc TEXT NOT NULL,
    payload_hash TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL,
    error TEXT,
    processed_utc TEXT,
    payload_ids TEXT NOT NULL,
    payload_json BLOB NOT NULL
) STRICT;

CREATE TABLE workouts (
    uuid TEXT PRIMARY KEY NOT NULL,
    workout_type TEXT NOT NULL,
    source_name TEXT,
    device_name TEXT,
    start_utc TEXT NOT NULL,
    end_utc TEXT NOT NULL,
    tz_offset_minutes INTEGER,
    local_date TEXT NOT NULL,
    duration_sec REAL,
    distance_m REAL,
    active_energy_kcal REAL,
    avg_hr REAL,
    max_hr REAL,
    min_hr REAL,
    elevation_gain_m REAL,
    average_watts REAL,
    average_cadence REAL,
    watts_per_kg REAL,
    point_exclusions TEXT NOT NULL DEFAULT '[]'
        CHECK (json_valid(point_exclusions) AND json_type(point_exclusions) = 'array'),
    has_route INTEGER NOT NULL CHECK (has_route IN (0, 1)),
    created_utc TEXT NOT NULL,
    updated_utc TEXT NOT NULL
) STRICT;
CREATE INDEX ix_fit_workouts_start ON workouts (start_utc);
CREATE INDEX ix_fit_workouts_type_date ON workouts (workout_type, local_date);

CREATE TABLE workout_route_points (
    id INTEGER PRIMARY KEY,
    workout_uuid TEXT NOT NULL REFERENCES workouts (uuid) ON DELETE CASCADE,
    seq INTEGER NOT NULL,
    ts_utc TEXT NOT NULL,
    lat REAL NOT NULL,
    lon REAL NOT NULL,
    elevation_m REAL,
    speed_mps REAL
) STRICT;
CREATE INDEX ix_fit_route_workout_seq ON workout_route_points (workout_uuid, seq);

CREATE TABLE workout_samples (
    id INTEGER PRIMARY KEY,
    workout_uuid TEXT NOT NULL REFERENCES workouts (uuid) ON DELETE CASCADE,
    metric_type TEXT NOT NULL,
    start_utc TEXT NOT NULL,
    end_utc TEXT,
    value REAL NOT NULL,
    unit TEXT
) STRICT;
CREATE INDEX ix_fit_sample_workout_metric ON workout_samples (workout_uuid, metric_type, start_utc);

CREATE TABLE workout_splits (
    id INTEGER PRIMARY KEY,
    workout_uuid TEXT NOT NULL REFERENCES workouts (uuid) ON DELETE CASCADE,
    unit_system TEXT NOT NULL,
    split_index INTEGER NOT NULL,
    distance_m REAL NOT NULL,
    duration_sec REAL NOT NULL,
    pace_sec_per_unit REAL NOT NULL,
    avg_hr REAL,
    source TEXT NOT NULL,
    elevation_gain_m REAL,
    CONSTRAINT uq_fit_split UNIQUE (workout_uuid, unit_system, split_index)
) STRICT;

CREATE TABLE daily_metrics (
    id INTEGER PRIMARY KEY,
    local_date TEXT NOT NULL,
    metric_type TEXT NOT NULL,
    value REAL NOT NULL,
    unit TEXT,
    source_name TEXT,
    updated_utc TEXT NOT NULL,
    CONSTRAINT uq_fit_daily UNIQUE (local_date, metric_type, source_name)
) STRICT;
CREATE INDEX ix_fit_daily_type_date ON daily_metrics (metric_type, local_date);

CREATE TABLE athlete_profile (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    weight_kg REAL NOT NULL CHECK (weight_kg > 0 AND weight_kg < 400),
    updated_utc TEXT NOT NULL
) STRICT;
COMMIT;
