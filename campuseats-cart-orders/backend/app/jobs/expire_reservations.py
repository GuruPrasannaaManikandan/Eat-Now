"""
Reservation expiry job. Independent of the web server, so a restart never loses it.

Run it on a schedule, e.g. every minute with cron:
    * * * * *  cd /path/to/backend && python -m app.jobs.expire_reservations

Safe to run from several workers at once: rows are claimed with SKIP LOCKED and stock
release is idempotent, so nothing is expired or released twice.
"""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import clock
from app.database.connection import SessionLocal
from app.integrations.contracts import InventoryClient
from app.models import Order, OrderStatus
from app.services import order_status_service as status_service


def expire_pending_orders(db: Session, inventory: InventoryClient, batch_size: int = 100) -> int:
    """Expire PENDING orders whose reservation time ran out. Returns how many were expired."""
    orders = db.scalars(
        select(Order)
        .where(Order.status == OrderStatus.PENDING, Order.reservation_expires_at <= clock.utcnow())
        .order_by(Order.id)
        .limit(batch_size)
        .with_for_update(skip_locked=True)  # skip orders someone else is handling right now
    ).all()
    for order in orders:
        status_service.transition(
            db, order, OrderStatus.EXPIRED, status_service.SYSTEM_ACTOR,
            "Reservation expired", inventory,
        )
    db.commit()
    return len(orders)


def main() -> None:
    from app.integrations.providers import SqlInventoryClient  # TODO(integration): real Inventory client

    with SessionLocal() as db:
        count = expire_pending_orders(db, SqlInventoryClient(db))
    print(f"Expired {count} order(s).")


if __name__ == "__main__":
    main()
