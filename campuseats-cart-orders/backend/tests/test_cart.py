import pytest
from sqlalchemy.exc import IntegrityError

from app.database.connection import SessionLocal
from app.models import Cart, CartStatus
from tests.helpers import fill_cart, staff, student


def add(client, item, qty=1, user=1):
    return client.post("/api/cart/items", json={"food_item_id": item, "quantity": qty}, headers=student(user))


def test_create_and_retrieve_cart(client, world):
    first = client.post("/api/cart", headers=student(1)).json()
    again = client.get("/api/cart", headers=student(1)).json()
    assert first["id"] == again["id"] and first["items"] == []
    assert first["is_checkout_ready"] is False and first["total_paise"] == 0


def test_add_items_and_totals(client, world):
    add(client, world.DOSA, 2)
    cart = add(client, world.COFFEE, 1).json()
    assert cart["subtotal_paise"] == 2 * 6000 + 2000 == cart["total_paise"]
    assert cart["canteen_id"] == 1 and cart["is_checkout_ready"] is True


def test_duplicate_add_accumulates(client, world):
    add(client, world.DOSA, 2)
    cart = add(client, world.DOSA, 3).json()
    assert len(cart["items"]) == 1 and cart["items"][0]["quantity"] == 5


def test_set_increase_decrease_quantity(client, world):
    item_id = add(client, world.DOSA, 2).json()["items"][0]["id"]
    url = f"/api/cart/items/{item_id}"
    assert client.patch(url, json={"quantity": 5}, headers=student()).json()["items"][0]["quantity"] == 5
    assert client.patch(url, json={"delta": 1}, headers=student()).json()["items"][0]["quantity"] == 6
    assert client.patch(url, json={"delta": -2}, headers=student()).json()["items"][0]["quantity"] == 4


@pytest.mark.parametrize("body", [{"quantity": 0}, {"quantity": -3}, {}, {"quantity": 2, "delta": 1}, {"delta": 0}])
def test_patch_rejects_bad_bodies(client, world, body):
    item_id = add(client, world.DOSA, 2).json()["items"][0]["id"]
    r = client.patch(f"/api/cart/items/{item_id}", json=body, headers=student())
    assert r.status_code == 422 and r.json()["error"]["code"] == "VALIDATION_ERROR"


def test_decrease_below_one_rejected(client, world):
    item_id = add(client, world.DOSA, 1).json()["items"][0]["id"]
    r = client.patch(f"/api/cart/items/{item_id}", json={"delta": -1}, headers=student())
    assert r.status_code == 422 and r.json()["error"]["code"] == "INVALID_QUANTITY"


@pytest.mark.parametrize("qty", [0, -1])
def test_add_rejects_non_positive_quantity(client, world, qty):
    assert add(client, world.DOSA, qty).status_code == 422


def test_add_rejects_over_max_quantity(client, world):
    r = add(client, world.DOSA, 21)
    assert r.status_code == 422 and r.json()["error"]["code"] == "INVALID_QUANTITY"
    add(client, world.DOSA, 20)
    assert add(client, world.DOSA, 1).status_code == 422  # accumulated total is also checked


def test_remove_item_and_clear(client, world):
    fill_cart(client, 1, {world.DOSA: 1, world.COFFEE: 2})
    items = client.get("/api/cart", headers=student()).json()["items"]
    after_remove = client.delete(f"/api/cart/items/{items[0]['id']}", headers=student()).json()
    assert len(after_remove["items"]) == 1
    cleared = client.delete("/api/cart/items", headers=student()).json()
    assert cleared["items"] == [] and cleared["total_paise"] == 0


def test_unknown_food_item(client, world):
    r = add(client, 999)
    assert r.status_code == 404 and r.json()["error"]["code"] == "FOOD_ITEM_NOT_FOUND"


def test_unavailable_or_inactive_food_item(client, world):
    from app.provisional.models import DevMenuItem
    world.update(DevMenuItem, world.DOSA, is_available=False)
    world.update(DevMenuItem, world.COFFEE, is_active=False)
    for item in (world.DOSA, world.COFFEE):
        r = add(client, item)
        assert r.status_code == 409 and r.json()["error"]["code"] == "FOOD_ITEM_UNAVAILABLE"


def test_cannot_mix_canteens(client, world):
    add(client, world.DOSA)
    r = add(client, world.WRAP)
    assert r.status_code == 409 and r.json()["error"]["code"] == "CANTEEN_MISMATCH"


def test_cart_shows_live_prices_and_flags_unavailable(client, world):
    from app.provisional.models import DevMenuItem
    add(client, world.DOSA, 2)
    world.set_price(world.DOSA, 7000)
    assert client.get("/api/cart", headers=student()).json()["subtotal_paise"] == 14000
    world.update(DevMenuItem, world.DOSA, is_available=False)
    cart = client.get("/api/cart", headers=student()).json()
    assert cart["is_checkout_ready"] is False and cart["subtotal_paise"] == 0 and cart["issues"]


def test_cross_user_access_is_blocked(client, world):
    item_id = add(client, world.DOSA, 2, user=1).json()["items"][0]["id"]
    url = f"/api/cart/items/{item_id}"
    assert client.patch(url, json={"quantity": 9}, headers=student(2)).status_code == 404
    assert client.delete(url, headers=student(2)).status_code == 404
    assert client.get("/api/cart", headers=student(2)).json()["items"] == []
    assert client.get("/api/cart", headers=student(1)).json()["items"][0]["quantity"] == 2


def test_auth_required_and_students_only(client, world):
    assert client.get("/api/cart").status_code == 401
    assert client.get("/api/cart", headers=staff()).status_code == 403


def test_database_allows_only_one_active_cart_per_student(client, world):
    client.post("/api/cart", headers=student(1))
    with SessionLocal() as db:
        db.add(Cart(student_id=1, status=CartStatus.ACTIVE))
        with pytest.raises(IntegrityError):
            db.commit()
