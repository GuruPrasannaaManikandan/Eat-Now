"""The Alembic migration must build the schema on a FRESH database and match the models."""
import os
from pathlib import Path

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url

import app.models  # noqa: F401
from app.database.base import Base

ROOT = Path(__file__).resolve().parents[1]
FRESH_DB = "campuseats_migration_check"


def test_migrations_apply_to_fresh_database_and_match_models():
    base_url = make_url(os.environ["TEST_DATABASE_URL"])
    admin = create_engine(base_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f'DROP DATABASE IF EXISTS "{FRESH_DB}"'))
        c.execute(text(f'CREATE DATABASE "{FRESH_DB}"'))
    fresh_url = base_url.set(database=FRESH_DB).render_as_string(hide_password=False)
    try:
        cfg = Config(str(ROOT / "alembic.ini"))
        cfg.set_main_option("script_location", str(ROOT / "alembic"))
        cfg.set_main_option("sqlalchemy.url", fresh_url.replace("%", "%%"))
        command.upgrade(cfg, "head")

        eng = create_engine(fresh_url)
        tables = set(inspect(eng).get_table_names())
        assert {"carts", "cart_items", "orders", "order_items", "order_status_history"} <= tables
        with eng.connect() as conn:
            diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
        assert diff == [], f"models and migrations disagree: {diff}"
        eng.dispose()

        command.downgrade(cfg, "base")
        assert not (set(inspect(create_engine(fresh_url)).get_table_names()) - {"alembic_version"})
    finally:
        with admin.connect() as c:
            c.execute(text(f'DROP DATABASE IF EXISTS "{FRESH_DB}" WITH (FORCE)'))
