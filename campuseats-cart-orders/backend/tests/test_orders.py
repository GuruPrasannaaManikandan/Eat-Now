from datetime import date, timedelta

from app.models import OrderStatus
from tests.helpers import place_order, staff, student


def post(client, path, user=1, **kw):
    return client.post(path, headers=student(user), **kw)


def set_status(client, order_id, status, canteen=1):
    return client.patch(f"/api/staff/orders/{order_id}/status", json={"status": status}, headers=staff(canteen))


def test_confirm_order(client, world):
    o = place_order(client)
    r = post(client, f"/api/orders/{o['id']}/confirm")
    assert r.status_code == 200 and r.json()["status"] == "CONFIRMED" and r.json()["confirmed_at"]
    assert world.reservation_statuses() == ["COMMITTED"]


def test_duplicate_confirmation_rejected(client, world):
    o = place_order(client)
    post(client, f"/api/orders/{o['id']}/confirm")
    r = post(client, f"/api/orders/{o['id']}/confirm")
    assert r.status_code == 409 and r.json()["error"]["code"] == "INVALID_STATUS_TRANSITION"


def test_cannot_confirm_cancelled_order(client, world):
    o = place_order(client)
    post(client, f"/api/orders/{o['id']}/cancel")
    assert post(client, f"/api/orders/{o['id']}/confirm").status_code == 409


def test_cancel_pending_order_releases_stock_once(client, world):
    o = place_order(client, items={world.DOSA: 4})
    assert world.stock(world.DOSA) == 6
    r = post(client, f"/api/orders/{o['id']}/cancel", json={"reason": "changed my mind"})
    assert r.status_code == 200 and r.json()["status"] == "CANCELLED" and r.json()["cancelled_at"]
    assert world.stock(world.DOSA) == 10 and world.reservation_statuses() == ["RELEASED"]
    again = post(client, f"/api/orders/{o['id']}/cancel")  # duplicate cancel
    assert again.status_code == 409
    assert world.stock(world.DOSA) == 10  # NOT 14


def test_student_can_cancel_confirmed_before_preparation(client, world):
    o = place_order(client, items={world.DOSA: 2})
    post(client, f"/api/orders/{o['id']}/confirm")
    assert post(client, f"/api/orders/{o['id']}/cancel").json()["status"] == "CANCELLED"
    assert world.stock(world.DOSA) == 10


def test_student_cannot_cancel_confirmed_when_disabled(client, world, monkeypatch):
    from app.core.config import get_settings
    monkeypatch.setattr(get_settings(), "student_can_cancel_confirmed", False)
    o = place_order(client)
    post(client, f"/api/orders/{o['id']}/confirm")
    assert post(client, f"/api/orders/{o['id']}/cancel").status_code == 403


def test_cannot_cancel_after_preparation_begins(client, world):
    o = place_order(client, items={world.DOSA: 2})
    post(client, f"/api/orders/{o['id']}/confirm")
    assert set_status(client, o["id"], "PREPARING").status_code == 200
    r = post(client, f"/api/orders/{o['id']}/cancel")
    assert r.status_code == 409 and r.json()["error"]["code"] == "INVALID_STATUS_TRANSITION"
    assert world.stock(world.DOSA) == 8  # stock stays used


def test_cross_user_access_blocked(client, world):
    o = place_order(client, user_id=1)
    for path in (f"/api/orders/{o['id']}", f"/api/orders/{o['id']}/tracking"):
        assert client.get(path, headers=student(2)).status_code == 404
    assert post(client, f"/api/orders/{o['id']}/confirm", user=2).status_code == 404
    assert post(client, f"/api/orders/{o['id']}/cancel", user=2).status_code == 404
    assert client.get("/api/orders", headers=student(2)).json()["total"] == 0
    assert client.get(f"/api/orders/{o['id']}", headers=student(1)).json()["status"] == "PENDING"  # untouched


def test_order_history_pagination_and_filters(client, world):
    ids = [place_order(client)["id"] for _ in range(5)]
    post(client, f"/api/orders/{ids[0]}/cancel")
    page1 = client.get("/api/orders?page_size=2", headers=student()).json()
    assert page1["total"] == 5 and len(page1["items"]) == 2
    assert [i["id"] for i in page1["items"]] == [ids[4], ids[3]]  # newest first
    page3 = client.get("/api/orders?page_size=2&page=3", headers=student()).json()
    assert [i["id"] for i in page3["items"]] == [ids[0]]
    cancelled = client.get("/api/orders?status=CANCELLED", headers=student()).json()
    assert cancelled["total"] == 1 and cancelled["items"][0]["id"] == ids[0]
    today = date.today()
    assert client.get(f"/api/orders?from_date={today + timedelta(days=2)}", headers=student()).json()["total"] == 0
    assert client.get(f"/api/orders?to_date={today + timedelta(days=2)}", headers=student()).json()["total"] == 5
    assert client.get("/api/orders?page_size=500", headers=student()).status_code == 422


def test_order_tracking(client, world):
    o = place_order(client, items={world.DOSA: 1, world.COFFEE: 2})
    post(client, f"/api/orders/{o['id']}/confirm")
    set_status(client, o["id"], "PREPARING")
    t = client.get(f"/api/orders/{o['id']}/tracking", headers=student()).json()
    assert t["status"] == "PREPARING" and t["canteen_name"] == "Main Canteen"
    assert t["total_paise"] == 10000 and len(t["items"]) == 2 and t["pickup_time"]
    assert [(h["previous_status"], h["new_status"]) for h in t["status_history"]] == [
        (None, "PENDING"), ("PENDING", "CONFIRMED"), ("CONFIRMED", "PREPARING"),
    ]
    assert t["status_history"][2]["changed_by"] == "staff:500"


def test_full_staff_lifecycle(client, world):
    o = place_order(client)
    post(client, f"/api/orders/{o['id']}/confirm")
    for status in ("PREPARING", "READY", "COMPLETED"):
        assert set_status(client, o["id"], status).json()["status"] == status
    assert set_status(client, o["id"], "PREPARING").status_code == 409  # can't go backwards


def test_invalid_transitions_rejected(client, world):
    o = place_order(client)
    r = set_status(client, o["id"], "READY")  # skipping steps
    assert r.status_code == 409 and r.json()["error"]["code"] == "INVALID_STATUS_TRANSITION"
    assert set_status(client, o["id"], "EXPIRED").status_code == 403  # system-only


def test_staff_can_reject_pending_and_stock_is_released(client, world):
    o = place_order(client, items={world.DOSA: 3})
    assert set_status(client, o["id"], "REJECTED").json()["status"] == "REJECTED"
    assert world.stock(world.DOSA) == 10 and world.reservation_statuses() == ["RELEASED"]


def test_staff_permissions(client, world):
    o = place_order(client)
    assert set_status(client, o["id"], "REJECTED", canteen=2).status_code == 403  # wrong canteen
    r = client.patch(f"/api/staff/orders/{o['id']}/status", json={"status": "REJECTED"}, headers=student())
    assert r.status_code == 403  # students can't use staff endpoint
    assert client.patch(f"/api/staff/orders/{o['id']}/status", json={"status": "REJECTED"}).status_code == 401
    assert set_status(client, 9999, "REJECTED").status_code == 404


def test_unknown_order(client, world):
    assert client.get("/api/orders/12345", headers=student()).json()["error"]["code"] == "ORDER_NOT_FOUND"
