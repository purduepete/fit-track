"""ORM models. The tables are created by ``deploy/sqlite``, not by the app."""
import re
import zlib
from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    SmallInteger,
    String,
    Unicode,
    UnicodeText,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, validates
from sqlalchemy.types import TypeDecorator


class Base(DeclarativeBase):
    pass


class CompressedText(TypeDecorator[str]):
    """Text stored as zlib bytes: a month of exports is about 300 MB of JSON. Not searchable in SQL."""

    impl = LargeBinary
    cache_ok = True

    def process_bind_param(self, value: str | None, dialect: object) -> bytes | None:
        return None if value is None else zlib.compress(value.encode("utf-8"))

    def process_result_value(self, value: bytes | None, dialect: object) -> str | None:
        return None if value is None else zlib.decompress(value).decode("utf-8")


# Matches the raw text, so an event with damaged JSON is still found for its workout.
_PAYLOAD_ID = re.compile(r'"(?:id|uuid)"\s*:\s*"?([^"\s,}\]]+)')


def payload_ids(payload_json: str) -> str:
    """Every id in a payload, one per line, so the payload for a workout can be looked up."""
    return "\n".join(sorted(set(_PAYLOAD_ID.findall(payload_json))))


class ApiToken(Base):
    """Bearer tokens for ingest + dashboard access. Only the hash is stored."""

    __tablename__ = "api_tokens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(Unicode(100), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    scope: Mapped[str] = mapped_column(String(20), nullable=False, default="all")  # all|ingest|read
    disabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_utc: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    last_used_utc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class RawIngestEvent(Base):
    """Raw payloads are stored before normalization so parsing can be re-run."""

    __tablename__ = "raw_ingest_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source: Mapped[str] = mapped_column(String(50), nullable=False)
    received_utc: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    payload_json: Mapped[str] = mapped_column(CompressedText, nullable=False)
    payload_ids: Mapped[str] = mapped_column(UnicodeText, nullable=False)  # set with payload_json
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="received")
    error: Mapped[str | None] = mapped_column(UnicodeText, nullable=True)
    processed_utc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    @validates("payload_json")
    def _index_payload(self, _key: str, value: str) -> str:
        self.payload_ids = payload_ids(value)
        return value


class Workout(Base):
    __tablename__ = "workouts"
    __table_args__ = (
        Index("ix_fit_workouts_start", "start_utc"),
        Index("ix_fit_workouts_type_date", "workout_type", "local_date"),
    )

    uuid: Mapped[str] = mapped_column(String(80), primary_key=True)
    workout_type: Mapped[str] = mapped_column(Unicode(60), nullable=False)
    source_name: Mapped[str | None] = mapped_column(Unicode(120), nullable=True)
    device_name: Mapped[str | None] = mapped_column(Unicode(120), nullable=True)

    start_utc: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    end_utc: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    tz_offset_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    local_date: Mapped[str] = mapped_column(String(10), nullable=False)  # YYYY-MM-DD (local)

    duration_sec: Mapped[float | None] = mapped_column(Float, nullable=True)
    distance_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    active_energy_kcal: Mapped[float | None] = mapped_column(Float, nullable=True)
    avg_hr: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_hr: Mapped[float | None] = mapped_column(Float, nullable=True)
    min_hr: Mapped[float | None] = mapped_column(Float, nullable=True)
    elevation_gain_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    average_watts: Mapped[float | None] = mapped_column(Float, nullable=True)
    average_cadence: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Fixed when first calculated so later weight changes leave history unchanged.
    watts_per_kg: Mapped[float | None] = mapped_column(Float, nullable=True)
    point_exclusions: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON,
        nullable=False,
        default=list,
        server_default=text("'[]'"),
    )

    has_route: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_utc: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    updated_utc: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    route_points: Mapped[list["WorkoutRoutePoint"]] = relationship(
        back_populates="workout", cascade="all, delete-orphan"
    )
    samples: Mapped[list["WorkoutSample"]] = relationship(
        back_populates="workout", cascade="all, delete-orphan"
    )
    splits: Mapped[list["WorkoutSplit"]] = relationship(
        back_populates="workout", cascade="all, delete-orphan"
    )


class WorkoutRoutePoint(Base):
    __tablename__ = "workout_route_points"
    __table_args__ = (
        Index("ix_fit_route_workout_seq", "workout_uuid", "seq"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    workout_uuid: Mapped[str] = mapped_column(
        String(80), ForeignKey("workouts.uuid", ondelete="CASCADE"), nullable=False
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    ts_utc: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    lat: Mapped[float] = mapped_column(Float, nullable=False)
    lon: Mapped[float] = mapped_column(Float, nullable=False)
    elevation_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    speed_mps: Mapped[float | None] = mapped_column(Float, nullable=True)

    workout: Mapped[Workout] = relationship(back_populates="route_points")


class WorkoutSample(Base):
    """Interval samples (heart_rate, distance, ...) tied to a workout."""

    __tablename__ = "workout_samples"
    __table_args__ = (
        Index("ix_fit_sample_workout_metric", "workout_uuid", "metric_type", "start_utc"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    workout_uuid: Mapped[str] = mapped_column(
        String(80), ForeignKey("workouts.uuid", ondelete="CASCADE"), nullable=False
    )
    metric_type: Mapped[str] = mapped_column(String(40), nullable=False)
    start_utc: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    end_utc: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    value: Mapped[float] = mapped_column(Float, nullable=False)
    unit: Mapped[str | None] = mapped_column(String(20), nullable=True)

    workout: Mapped[Workout] = relationship(back_populates="samples")


class WorkoutSplit(Base):
    """Computed per-unit (mile/km) splits."""

    __tablename__ = "workout_splits"
    __table_args__ = (
        UniqueConstraint("workout_uuid", "unit_system", "split_index", name="uq_fit_split"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    workout_uuid: Mapped[str] = mapped_column(
        String(80), ForeignKey("workouts.uuid", ondelete="CASCADE"), nullable=False
    )
    unit_system: Mapped[str] = mapped_column(String(4), nullable=False)  # mi|km
    split_index: Mapped[int] = mapped_column(Integer, nullable=False)  # 1-based
    distance_m: Mapped[float] = mapped_column(Float, nullable=False)
    duration_sec: Mapped[float] = mapped_column(Float, nullable=False)
    pace_sec_per_unit: Mapped[float] = mapped_column(Float, nullable=False)
    avg_hr: Mapped[float | None] = mapped_column(Float, nullable=True)
    source: Mapped[str] = mapped_column(String(10), nullable=False)  # gps|sample
    elevation_gain_m: Mapped[float | None] = mapped_column(Float, nullable=True)

    workout: Mapped[Workout] = relationship(back_populates="splits")


class DailyMetric(Base):
    __tablename__ = "daily_metrics"
    __table_args__ = (
        UniqueConstraint("local_date", "metric_type", "source_name", name="uq_fit_daily"),
        Index("ix_fit_daily_type_date", "metric_type", "local_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    local_date: Mapped[str] = mapped_column(String(10), nullable=False)
    metric_type: Mapped[str] = mapped_column(String(40), nullable=False)
    value: Mapped[float] = mapped_column(Float, nullable=False)
    unit: Mapped[str | None] = mapped_column(String(20), nullable=True)
    source_name: Mapped[str | None] = mapped_column(Unicode(120), nullable=True)
    updated_utc: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class AthleteProfile(Base):
    """Single row (id 1) holding the weight used for new W/kg calculations."""

    __tablename__ = "athlete_profile"

    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=False)
    weight_kg: Mapped[float] = mapped_column(Float, nullable=False)
    updated_utc: Mapped[datetime] = mapped_column(DateTime, nullable=False)
