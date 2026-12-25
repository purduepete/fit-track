"""Shared pytest fixtures: in-memory SQLite created from the real schema file."""
from pathlib import Path

import pytest
from app import auth
from app.db import get_db
from app.main import app
from app.models import ApiToken
from app.timeutil import utcnow
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

SCHEMA_SQL = (Path(__file__).resolve().parents[2] / "deploy" / "sqlite" / "001_initial.sql").read_text(encoding="utf-8")

TEST_TOKEN = "test-token-abc123"


@pytest.fixture
def db_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    engine.raw_connection().executescript(SCHEMA_SQL)
    TestingSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    session = TestingSession()
    session.add(
        ApiToken(
            name="test",
            token_hash=auth.hash_token(TEST_TOKEN),
            scope="all",
            disabled=False,
            created_utc=utcnow(),
        )
    )
    session.commit()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture
def client(db_session):
    def _override():
        yield db_session

    app.dependency_overrides[get_db] = _override
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
def auth_headers():
    return {"Authorization": f"Bearer {TEST_TOKEN}"}
