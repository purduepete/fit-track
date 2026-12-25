"""SQLAlchemy sessions for the app's SQLite database.

Without DATABASE_PATH the sessions are unbound, and a missing file is never created, so
readiness and any query fail instead of starting on an empty database.
"""
import sqlite3
from collections.abc import Iterator
from pathlib import Path

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool

from .config import get_settings

BUSY_SECONDS = 30


def open_engine(path: str | Path) -> Engine:
    uri = Path(path).resolve().as_uri() + "?mode=rw"

    def connect() -> sqlite3.Connection:
        # Sessions move between threadpool threads, but only one thread uses a session at a time.
        return sqlite3.connect(uri, uri=True, timeout=BUSY_SECONDS, check_same_thread=False)

    engine = create_engine("sqlite://", creator=connect, poolclass=QueuePool, hide_parameters=True)

    @event.listens_for(engine, "connect")
    def _configure(connection: sqlite3.Connection, _record: object) -> None:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA synchronous = FULL")

    return engine


def begin_read(db: Session) -> None:
    """Make every later read in this session see one moment, even if an importer commits meanwhile.

    Without it each SELECT stands alone, so a reader could pick row ids and then load other rows
    that reused them. Closing the session ends it.
    """
    connection = db.connection()
    if not connection.connection.dbapi_connection.in_transaction:  # type: ignore[union-attr]
        connection.exec_driver_sql("BEGIN")


def begin_write(db: Session) -> None:
    """Take SQLite's single write lock before reading.

    Call it first in any unit that reads and then writes based on what it read, so the Health
    and Strava importers and point edits can't interleave. Readers are never blocked (WAL).
    """
    connection = db.connection()
    if not connection.connection.dbapi_connection.in_transaction:  # type: ignore[union-attr]
        connection.exec_driver_sql("BEGIN IMMEDIATE")


_path = get_settings().database_path
engine = open_engine(_path) if _path else None

SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
