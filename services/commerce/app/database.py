"""Database configuration and lightweight SQLite schema migration helpers."""

from __future__ import annotations

import os
from pathlib import Path

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

ROOT_DIR = Path(__file__).resolve().parents[3]
DEFAULT_DB_PATH = ROOT_DIR / "twiggy.db"
DATABASE_URL = os.getenv("TWIGGY_DATABASE_URL", f"sqlite:///{DEFAULT_DB_PATH.as_posix()}")

connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}

engine = create_engine(
    DATABASE_URL,
    connect_args=connect_args,
    pool_pre_ping=True,
)

if DATABASE_URL.startswith("sqlite"):
    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA foreign_keys=ON;")
        cursor.close()


SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine,
)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def ensure_schema_migrations() -> None:
    """Create missing tables and safely add new columns to existing SQLite tables."""
    Base.metadata.create_all(bind=engine)
    if not DATABASE_URL.startswith("sqlite"):
        return

    inspector = inspect(engine)
    migrations: list[tuple[str, str, str]] = [
        ("users", "address", "VARCHAR(255) DEFAULT ''"),
        ("users", "lat", "FLOAT"),
        ("users", "lng", "FLOAT"),
        ("orders", "delivery_address", "VARCHAR(255) DEFAULT ''"),
        ("orders", "eta_minutes", "INTEGER DEFAULT 30"),
        ("orders", "distance_km", "FLOAT DEFAULT 2.5"),
        ("orders", "simulated_stage_override", "INTEGER"),
    ]
    with engine.begin() as conn:
        for table, column, col_def in migrations:
            if not inspector.has_table(table):
                continue
            existing_cols = {c["name"] for c in inspector.get_columns(table)}
            if column not in existing_cols:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {col_def}"))
