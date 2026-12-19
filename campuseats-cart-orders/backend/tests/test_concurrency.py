"""Real concurrency against real PostgreSQL row locks. Each thread uses its OWN session/connection."""
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select, update

from app.core import clock
from app.core.errors import AppError, InsufficientStockError, InvalidStatusTransitionError
from app.database.connection import SessionLocal
from app.jobs.expire_reservations import expire_pending_orders
from app.models import Cart, Order, OrderStatus
from app.provisional.clients import SqlCanteenClient, SqlInventoryClient, SqlMenuClient
from app.services import cart_service, checkout_service, order_service
from app.services.order_status_service import Actor
from app.models import Role
from tests.helpers import fill_cart, place_order, pickup
from datetime import datetime as _dt


def put_in_cart(student_id: int, items: dict[int, int]) -> None:
    with SessionLocal() as db:
        for item_id, qty in items.items():
            cart_service.add_item(db, student_id, item_id, qty, SqlMenuClient(db))


def run_checkout(student_id: int, barrier: threading.Barrier, key: str | None = None):
    """Returns the Order id, or the AppError that was raised."""
    pickup_time = _dt.fromisoformat(pickup())
    with SessionLocal() as db:
        barrier.wait(timeout=10)  # both threads start together
        try:
            order = checkout_service.checkout(
                db, student_id=student_id, canteen_id=1, pickup_time=pickup_time, idempotency_key=key,
                menu=SqlMenuClient(db), canteens=SqlCanteenClient(db), inventory=SqlInventoryClient(db),
            )
            return order.id
        except AppError as e:
            db.rollback()
            return e


def count(model) -> int:
    with SessionLocal() as db:
        return db.scalar(select(func.count()).select_from(model))


@pytest.mark.parametrize("round_", range(5))  # repeat: races are probabilistic, so try several times
def test_two_students_cannot_both_reserve_the_last_unit(world, round_):
    world.set_stock(world.DOSA, 1)
    put_in_cart(1, {world.DOSA: 1})
    put_in_cart(2, {world.DOSA: 1})
    barrier = threading.Barrier(2)
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda s: run_checkout(s, barrier), (1, 2)))

    winners = [r for r in results if isinstance(r, int)]
    losers = [r for r in results if isinstance(r, InsufficientStockError)]
    assert len(winners) == 1 and len(losers) == 1, results
    assert world.stock(world.DOSA) == 0  # never negative
    assert count(Order) == 1 and world.reservation_statuses() == ["RESERVED"]


def test_failed_checkout_leaves_no_partial_data(world):
    # Item A has plenty of stock, item B only 1: the whole checkout must fail and undo A too.
    world.set_stock(world.COFFEE, 1)
    put_in_cart(1, {world.DOSA: 2, world.COFFEE: 3})
    result = run_checkout(1, threading.Barrier(1))
    assert isinstance(result, InsufficientStockError)
    assert world.stock(world.DOSA) == 10 and world.stock(world.COFFEE) == 1
    assert count(Order) == 0 and world.reservation_statuses() == []
    with SessionLocal() as db:
        cart = db.scalar(select(Cart))
        assert cart.status.value == "ACTIVE" and len(cart.items) == 2


def test_simultaneous_double_submit_with_same_key_makes_one_order(world):
    put_in_cart(1, {world.DOSA: 2})
    barrier = threading.Barrier(2)
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: run_checkout(1, barrier, key="same-key"), range(2)))
    assert all(isinstance(r, int) for r in results), results
    assert results[0] == results[1]
    assert count(Order) == 1 and world.stock(world.DOSA) == 8


def test_release_is_idempotent(client, world):
    o = place_order(client, items={world.DOSA: 3})
    key = f"order-{o['order_number']}"
    with SessionLocal() as db:
        inv = SqlInventoryClient(db)
        assert inv.release(key, "cancelled") is True
        assert inv.release(key, "cancelled") is False
        assert inv.release(key, "expired") is False
        db.commit()
    assert world.stock(world.DOSA) == 10


def test_reserve_is_idempotent(world):
    from app.integrations.contracts import StockLine
    with SessionLocal() as db:
        inv = SqlInventoryClient(db)
        exp = clock.utcnow() + timedelta(minutes=10)
        for _ in range(3):
            inv.reserve(reservation_key="k1", lines=[StockLine(world.DOSA, 4)], expires_at=exp)
        db.commit()
    assert world.stock(world.DOSA) == 6


@pytest.mark.parametrize("round_", range(5))
def test_cancel_and_expiry_racing_release_stock_exactly_once(client, world, round_):
    o = place_order(client, items={world.DOSA: 4})
    assert world.stock(world.DOSA) == 6
    with SessionLocal() as db:  # make the reservation already-expired so BOTH paths apply
        db.execute(update(Order).where(Order.id == o["id"]).values(
            reservation_expires_at=clock.utcnow() - timedelta(minutes=1)))
        db.commit()
    barrier = threading.Barrier(2)

    def cancel():
        with SessionLocal() as db:
            barrier.wait(timeout=10)
            try:
                order_service.cancel_order(db, o["id"], Actor(Role.STUDENT, user_id=1), "race", SqlInventoryClient(db))
                return "cancelled"
            except InvalidStatusTransitionError:
                db.rollback()
                return "too-late"

    def expire():
        with SessionLocal() as db:
            barrier.wait(timeout=10)
            return expire_pending_orders(db, SqlInventoryClient(db))

    with ThreadPoolExecutor(2) as pool:
        f1, f2 = pool.submit(cancel), pool.submit(expire)
        cancel_result, expired_count = f1.result(), f2.result()

    assert world.stock(world.DOSA) == 10, (cancel_result, expired_count)  # back exactly once (not 14)
    with SessionLocal() as db:
        assert db.scalar(select(Order.status)) in (OrderStatus.CANCELLED, OrderStatus.EXPIRED)
    assert len(world.reservation_statuses()) == 1 and world.reservation_statuses()[0] in ("RELEASED", "EXPIRED")
