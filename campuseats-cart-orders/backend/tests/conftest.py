"""
Tests run against a REAL PostgreSQL database (SQLite can't test SELECT ... FOR UPDATE).
Set TEST_DATABASE_URL to a throw-away database: its tables are dropped and recreated!
"""
import os

import pytest

TEST_URL = os.environ.get("TEST_DATABASE_URL")
if not TEST_URL:
    pytest.exit("Set TEST_DATABASE_URL to a throw-away PostgreSQL database (see README).", returncode=2)
os.environ["DATABASE_URL"] = TEST_URL  # must happen BEFORE importing app code
os.environ["AUTH_MODE"] = "dev"
os.environ["ENVIRONMENT"] = "development"

from sqlalchemy import select, text  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import app.models  # noqa: E402,F401
from app.database.base import Base  # noqa: E402
from app.database.connection import SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.provisional.models import (  # noqa: E402
    DevCanteen, DevMenuItem, DevReservation, DevStock, ProvisionalBase,
)

ALL_TABLES = [t.name for t in (*Base.metadata.sorted_tables, *ProvisionalBase.metadata.sorted_tables)]


@pytest.fixture(scope="session", autouse=True)
def _schema():
    for meta in (Base.metadata, ProvisionalBase.metadata):
        meta.drop_all(engine)
    for meta in (Base.metadata, ProvisionalBase.metadata):
        meta.create_all(engine)
    yield


@pytest.fixture(autouse=True)
def _clean_tables():
    with engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {', '.join(ALL_TABLES)} RESTART IDENTITY CASCADE"))
    yield


class World:
    """Seed data + tiny helpers that talk to the DB directly (not via the API)."""

    DOSA, COFFEE, WRAP = 1, 2, 3  # DOSA & COFFEE: canteen 1.  WRAP: canteen 2.

    def __init__(self) -> None:
        with SessionLocal() as db:
            db.add_all([
                DevCanteen(id=1, name="Main Canteen"), DevCanteen(id=2, name="Block Canteen"),
                DevMenuItem(id=1, canteen_id=1, name="Masala Dosa", price_paise=6000),
                DevMenuItem(id=2, canteen_id=1, name="Filter Coffee", price_paise=2000),
                DevMenuItem(id=3, canteen_id=2, name="Paneer Wrap", price_paise=8000),
                DevStock(food_item_id=1, quantity_available=10),
                DevStock(food_item_id=2, quantity_available=10),
                DevStock(food_item_id=3, quantity_available=10),
            ])
            db.commit()

    @staticmethod
    def update(model, pk, **values) -> None:
        with SessionLocal() as db:
            row = db.get(model, pk)
            for k, v in values.items():
                setattr(row, k, v)
            db.commit()

    def set_price(self, item_id, paise): self.update(DevMenuItem, item_id, price_paise=paise)
    def set_stock(self, item_id, qty): self.update(DevStock, item_id, quantity_available=qty)

    @staticmethod
    def stock(item_id) -> int:
        with SessionLocal() as db:
            return db.get(DevStock, item_id).quantity_available

    @staticmethod
    def reservation_statuses() -> list[str]:
        with SessionLocal() as db:
            return list(db.scalars(select(DevReservation.status).order_by(DevReservation.id)))


@pytest.fixture
def world() -> World:
    return World()


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


@pytest.fixture
def advance_clock(monkeypatch):
    """advance_clock(minutes) makes the app think that much time has passed."""
    from datetime import timedelta

    from app.core import clock

    real = clock.utcnow
    monkeypatch.setattr(clock, "utcnow", lambda: real() + timedelta(minutes=0))

    def _advance(minutes: int) -> None:
        monkeypatch.setattr(clock, "utcnow", lambda: real() + timedelta(minutes=minutes))

    return _advance
