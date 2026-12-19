import pytest

from app.database.connection import SessionLocal
from app.jobs.expire_reservations import expire_pending_orders
from app.provisional.clients import SqlInventoryClient
from app.provisional.models import DevCanteen, DevMenuItem
from tests.helpers import do_checkout, fill_cart, pickup, place_order, student


def test_successful_checkout(client, world):
    fill_cart(client, 1, {world.DOSA: 2, world.COFFEE: 1})
    r = do_checkout(client)
    assert r.status_code == 201, r.text
    o = r.json()
    assert o["status"] == "PENDING" and o["total_paise"] == 14000 and o["canteen_id"] == 1
    assert o["order_number"].startswith("CE-") and len(o["items"]) == 2
    assert world.stock(world.DOSA) == 8 and world.stock(world.COFFEE) == 9
    assert world.reservation_statuses() == ["RESERVED"]
    assert client.get("/api/cart", headers=student()).json()["items"] == []  # cart was consumed


def test_empty_cart_rejected(client, world):
    r = do_checkout(client)
    assert r.status_code == 400 and r.json()["error"]["code"] == "EMPTY_CART"


def test_invalid_canteen(client, world):
    fill_cart(client, 1, {world.DOSA: 1})
    assert do_checkout(client, canteen_id=999).json()["error"]["code"] == "INVALID_CANTEEN"


def test_cart_items_must_match_canteen(client, world):
    fill_cart(client, 1, {world.DOSA: 1})
    r = do_checkout(client, canteen_id=2)
    assert r.status_code == 422 and r.json()["error"]["code"] == "INVALID_CANTEEN"
    assert world.stock(world.DOSA) == 10


def test_closed_canteen(client, world):
    fill_cart(client, 1, {world.DOSA: 1})
    world.update(DevCanteen, 1, is_open=False)
    assert do_checkout(client).json()["error"]["code"] == "CANTEEN_UNAVAILABLE"


@pytest.mark.parametrize("when", [
    dict(days=0, hour=0),    # in the past / too soon (today, midnight)
    dict(days=5, hour=12),   # too far ahead
    dict(days=1, hour=22),   # after closing (20:00)
    dict(days=1, hour=6),    # before opening (08:00)
])
def test_invalid_pickup_time(client, world, when):
    fill_cart(client, 1, {world.DOSA: 1})
    r = do_checkout(client, pickup_time=pickup(**when))
    assert r.status_code == 422 and r.json()["error"]["code"] == "INVALID_PICKUP_TIME", r.text
    assert world.stock(world.DOSA) == 10


def test_pickup_time_needs_timezone(client, world):
    fill_cart(client, 1, {world.DOSA: 1})
    r = do_checkout(client, pickup_time="2030-01-01T12:00:00")
    assert r.status_code == 422 and r.json()["error"]["code"] == "VALIDATION_ERROR"


def test_unavailable_item_blocks_checkout(client, world):
    fill_cart(client, 1, {world.DOSA: 1, world.COFFEE: 1})
    world.update(DevMenuItem, world.COFFEE, is_available=False)
    r = do_checkout(client)
    assert r.status_code == 409 and r.json()["error"]["code"] == "FOOD_ITEM_UNAVAILABLE"
    assert world.stock(world.DOSA) == 10
    assert len(client.get("/api/cart", headers=student()).json()["items"]) == 2  # cart untouched


def test_insufficient_stock(client, world):
    fill_cart(client, 1, {world.DOSA: 3})
    world.set_stock(world.DOSA, 2)
    r = do_checkout(client)
    assert r.status_code == 409 and r.json()["error"]["code"] == "INSUFFICIENT_STOCK"
    assert r.json()["error"]["details"][0]["available"] == 2
    assert world.stock(world.DOSA) == 2 and world.reservation_statuses() == []
    assert client.get("/api/orders", headers=student()).json()["total"] == 0


def test_price_change_before_checkout_uses_new_price(client, world):
    fill_cart(client, 1, {world.DOSA: 2})
    world.set_price(world.DOSA, 7500)
    o = do_checkout(client).json()
    assert o["total_paise"] == 15000 and o["items"][0]["unit_price_snapshot_paise"] == 7500


def test_order_history_is_not_changed_by_later_menu_edits(client, world):
    o = place_order(client, 1, {world.DOSA: 1})
    world.set_price(world.DOSA, 9999)
    world.update(DevMenuItem, world.DOSA, name="Renamed")
    again = client.get(f"/api/orders/{o['id']}", headers=student()).json()
    assert again["items"][0]["unit_price_snapshot_paise"] == 6000
    assert again["items"][0]["item_name_snapshot"] == "Masala Dosa"


def test_duplicate_checkout_with_idempotency_key(client, world):
    fill_cart(client, 1, {world.DOSA: 2})
    p = pickup()
    a = do_checkout(client, pickup_time=p, key="abc-1")
    b = do_checkout(client, pickup_time=p, key="abc-1")
    assert a.status_code == b.status_code == 201 and a.json()["id"] == b.json()["id"]
    assert world.stock(world.DOSA) == 8 and world.reservation_statuses() == ["RESERVED"]
    assert client.get("/api/orders", headers=student()).json()["total"] == 1


def test_idempotency_key_reuse_with_different_request(client, world):
    fill_cart(client, 1, {world.DOSA: 1})
    do_checkout(client, pickup_time=pickup(12), key="k")
    r = do_checkout(client, pickup_time=pickup(13), key="k")
    assert r.status_code == 409 and r.json()["error"]["code"] == "IDEMPOTENCY_KEY_REUSED"


def test_double_submit_without_key_creates_one_order(client, world):
    fill_cart(client, 1, {world.DOSA: 1})
    assert do_checkout(client).status_code == 201
    assert do_checkout(client).status_code == 400
    assert world.stock(world.DOSA) == 9


def test_reservation_expiry_releases_stock(client, world, advance_clock):
    o = place_order(client, 1, {world.DOSA: 3})
    assert world.stock(world.DOSA) == 7
    with SessionLocal() as db:
        assert expire_pending_orders(db, SqlInventoryClient(db)) == 0  # not yet expired
    advance_clock(11)
    with SessionLocal() as db:
        assert expire_pending_orders(db, SqlInventoryClient(db)) == 1
        assert expire_pending_orders(db, SqlInventoryClient(db)) == 0  # running twice is harmless
    assert world.stock(world.DOSA) == 10 and world.reservation_statuses() == ["EXPIRED"]
    got = client.get(f"/api/orders/{o['id']}", headers=student()).json()
    assert got["status"] == "EXPIRED"


def test_expired_order_cannot_be_confirmed(client, world, advance_clock):
    o = place_order(client, 1, {world.DOSA: 2})
    advance_clock(11)
    r = client.post(f"/api/orders/{o['id']}/confirm", headers=student())
    assert r.status_code == 409 and r.json()["error"]["code"] == "RESERVATION_EXPIRED"
    assert world.stock(world.DOSA) == 10  # stock came back
    assert client.get(f"/api/orders/{o['id']}", headers=student()).json()["status"] == "EXPIRED"
