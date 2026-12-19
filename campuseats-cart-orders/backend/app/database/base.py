from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """All tables OWNED by the Cart & Order module inherit from this (and are migrated by Alembic)."""
