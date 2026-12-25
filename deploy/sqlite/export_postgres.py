"""Copy the former PostgreSQL fit_track database into a new SQLite file (used once, for the 12/25/2026 move).

Reads one REPEATABLE READ, READ ONLY snapshot and never writes to PostgreSQL. Every table is compared by row count and
an ordered digest of all values read back from SQLite. Needs psycopg, which the app no longer installs.

    SOURCE_DATABASE_URL=postgresql+psycopg://... python deploy/sqlite/export_postgres.py <new.db>
"""
import hashlib
import json
import os
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.db import open_engine  # noqa: E402
from app.models import Base, payload_ids  # noqa: E402
from sqlalchemy import insert, select  # noqa: E402

BATCH = 5000


def digest_line(row: tuple) -> bytes:
    return json.dumps(row, default=datetime.isoformat, separators=(",", ":")).encode() + b"\n"


def main() -> int:
    output = Path(sys.argv[1])
    if output.exists():
        raise SystemExit(f"{output} already exists")
    db = sqlite3.connect(output)
    db.executescript((ROOT / "deploy" / "sqlite" / "001_initial.sql").read_text(encoding="utf-8"))
    db.close()
    engine = open_engine(output)
    url = os.environ["SOURCE_DATABASE_URL"].replace("postgresql+psycopg://", "postgresql://", 1)
    results = []
    with psycopg.connect(url) as source, engine.begin() as target:
        source.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        version = source.execute(
            "SELECT version FROM public.solutiondeploy_schema WHERE app_id = 'fit-track'"
        ).fetchone()
        if version != (4,):
            raise SystemExit(f"Expected PostgreSQL schema 4, found {version}")
        for table in Base.metadata.sorted_tables:
            columns = [c.name for c in table.columns if c.name != "payload_ids"]
            found = {r[0] for r in source.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' AND table_name = %s",
                (table.name,),
            )}
            if found != set(columns):
                raise SystemExit(f"{table.name}: columns differ: {sorted(found ^ set(columns))}")
            key = next(iter(table.primary_key.columns)).name
            order = f'"{key}" COLLATE "C"' if key == "uuid" else f'"{key}"'
            names = ", ".join(f'"{c}"' for c in columns)
            size = 10 if table.name == "raw_ingest_events" else BATCH
            read, count = hashlib.sha256(), 0
            with source.cursor(name="export") as cursor:
                cursor.itersize = size
                cursor.execute(f"SELECT {names} FROM public.{table.name} ORDER BY {order}")
                while rows := cursor.fetchmany(size):
                    records = []
                    for row in rows:
                        read.update(digest_line(row))
                        record = dict(zip(columns, row, strict=True))
                        if "payload_json" in record:
                            record["payload_ids"] = payload_ids(record["payload_json"])
                        records.append(record)
                    target.execute(insert(table), records)
                    count += len(rows)
            written, back = hashlib.sha256(), 0
            query = select(*(table.c[c] for c in columns)).order_by(table.c[key]).execution_options(yield_per=size)
            for row in target.execute(query):
                written.update(digest_line(tuple(row)))
                back += 1
            if (back, written.digest()) != (count, read.digest()):
                raise SystemExit(f"{table.name}: SQLite does not match PostgreSQL ({count} rows read, {back} stored)")
            results.append({"table": table.name, "rows": count, "sha256": read.hexdigest()})
            print(f"{table.name}: {count} rows match", flush=True)
        source.rollback()
    engine.dispose()
    db = sqlite3.connect(output)
    if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or db.execute("PRAGMA foreign_key_check").fetchall():
        raise SystemExit("integrity or foreign key check failed")
    db.close()
    print(json.dumps({
        "ok": True, "bytes": output.stat().st_size,
        "sha256": hashlib.sha256(output.read_bytes()).hexdigest(), "tables": results,
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
