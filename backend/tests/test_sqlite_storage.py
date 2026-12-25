"""Storage behavior that depends on SQLite itself, on a real file."""
import json
import sqlite3
import threading

import pytest
from app.db import begin_write, open_engine
from app.models import Base, RawIngestEvent, Workout
from app.routers.ingest import _persist_event
from sqlalchemy import func, inspect, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker

from .conftest import SCHEMA_SQL


@pytest.fixture
def sessions(tmp_path):
    path = tmp_path / "fit-track.db"
    db = sqlite3.connect(path)
    db.execute("PRAGMA journal_mode = WAL")
    db.executescript(SCHEMA_SQL)
    db.close()
    engine = open_engine(path)
    yield sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    engine.dispose()


def _payload(workout_id: str) -> str:
    return json.dumps({"data": {"workouts": [{
        "id": workout_id, "name": "Walking", "start": "2026-12-01 08:00:00 -0800", "end": "2026-12-01 08:30:00 -0800",
        "source": "Caf\u00e9 Watch",
    }]}}, ensure_ascii=False)


def test_schema_file_matches_the_models(sessions):
    inspector = inspect(sessions.kw["bind"])
    for table in Base.metadata.sorted_tables:
        actual = {c["name"]: c["nullable"] and not c["primary_key"] for c in inspector.get_columns(table.name)}
        assert actual == {c.name: c.nullable for c in table.columns}, table.name
        assert {i["name"] for i in inspector.get_indexes(table.name)} == {i.name for i in table.indexes}


def test_missing_database_is_refused_and_not_created(tmp_path):
    path = tmp_path / "missing.db"
    with pytest.raises(OperationalError):
        open_engine(path).connect()
    assert not path.exists()


def test_payload_is_compressed_and_found_by_workout_id(sessions):
    raw = _payload("ABC-123")
    with sessions() as db:
        _persist_event(db, "h1", raw)
    with sessions() as db:
        assert db.scalars(select(RawIngestEvent.payload_json).where(
            RawIngestEvent.payload_ids.contains("ABC-123"))).all() == [raw]
        assert db.connection().exec_driver_sql("SELECT typeof(payload_json) FROM raw_ingest_events").scalar() == "blob"


def test_concurrent_retries_of_one_upload_store_it_once(sessions):
    raw, results, start = _payload("ABC-123"), [], threading.Barrier(6)

    def send():
        with sessions() as db:
            start.wait()
            results.append(_persist_event(db, "h1", raw))
    threads = [threading.Thread(target=send) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(results) == 6 and sum(not r.duplicate for r in results) == 1
    with sessions() as db:
        assert db.scalar(select(func.count()).select_from(Workout)) == 1


def test_reads_continue_while_a_write_is_open(sessions):
    with sessions() as writer, sessions() as reader:
        begin_write(writer)
        writer.add(Workout(uuid="w"))
        assert reader.scalar(select(func.count()).select_from(Workout)) == 0


def test_deleting_a_workout_removes_its_children(sessions):
    with sessions() as db:
        _persist_event(db, "h1", _payload("ABC-123"))
        db.connection().exec_driver_sql(
            "INSERT INTO workout_route_points (workout_uuid, seq, ts_utc, lat, lon)"
            " VALUES ('ABC-123', 0, '2026-12-01 16:00:00.000000', 1.0, 2.0)")
        db.connection().exec_driver_sql("DELETE FROM workouts")
        assert db.connection().exec_driver_sql("SELECT count(*) FROM workout_route_points").scalar() == 0
