"""Idempotent database seeder preserving exact dataset IDs (R001-R120, D0001-D3000)."""

from __future__ import annotations

import json
from pathlib import Path

from .database import SessionLocal, ensure_schema_migrations
from .models import Dish, Restaurant

DATA_DIR = Path(__file__).resolve().parents[3] / "data" / "seed"


def load_json(filename: str):
    with (DATA_DIR / filename).open(encoding="utf-8") as file:
        return json.load(file)


def seed_database() -> None:
    ensure_schema_migrations()

    restaurants = load_json("restaurants.json")
    dishes = load_json("dishes.json")

    with SessionLocal() as db:
        # Commit parent records before inserting dependent dishes.
        for item in restaurants:
            db.merge(Restaurant(**item))

        db.commit()

        print("Restaurants imported:", db.query(Restaurant).count())

        # All referenced restaurant IDs now exist.
        for item in dishes:
            db.merge(Dish(**item))

        db.commit()

        print("Dishes imported:", db.query(Dish).count())


if __name__ == "__main__":
    seed_database()
