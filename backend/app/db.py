"""
db.py - database engine and session factory.

All tables live in MySQL (the system of record, Week 4). The same code runs on
SQLite for quick tests because SQLAlchemy hides the dialect.
"""
from contextlib import contextmanager
from datetime import datetime, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import get_settings


class Base(DeclarativeBase):
    pass


def _make_engine(url: str):
    kwargs = {"pool_pre_ping": True, "future": True}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
    return create_engine(url, **kwargs)


engine = _make_engine(get_settings().database_url)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def configure(url: str) -> None:
    """Point the app at a different database (used by tests)."""
    global engine
    engine = _make_engine(url)
    SessionLocal.configure(bind=engine)


def create_all() -> None:
    from . import models  # noqa: F401  (registers the tables)
    Base.metadata.create_all(engine)


@contextmanager
def session_scope():
    """Open a session, commit on success, roll back on error."""
    s = SessionLocal()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


def get_db():
    """FastAPI dependency: one session per request."""
    s = SessionLocal()
    try:
        yield s
    finally:
        s.close()


# --- time helpers: the DB stores naive UTC; the API speaks ISO-8601 with offset
def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def to_db(dt: datetime) -> datetime:
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def from_db(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


def iso(dt: datetime | None) -> str | None:
    dt = from_db(dt)
    return dt.isoformat(timespec="milliseconds") if dt else None
