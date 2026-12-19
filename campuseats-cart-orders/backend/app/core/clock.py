"""Single source of 'now' (always UTC). Tests replace `utcnow` to simulate time passing."""
from datetime import datetime, timezone


def utcnow() -> datetime:
    return datetime.now(timezone.utc)
