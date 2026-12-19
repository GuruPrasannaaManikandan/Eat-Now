# CampusEats: Cart & Order Management module

Cart, checkout, orders, order lifecycle and stock reservation for CampusEats.
Python 3.12 · FastAPI · SQLAlchemy 2 · PostgreSQL · Alembic · Pytest.

> **Status:** built standalone, without access to the team repo. Everything that belongs to other
> modules (auth, menu, canteens, inventory) sits behind small interfaces and is **provisional**.
> See [Integration requirements](#integration-requirements-for-teammates).

## 1. What this module does / owns

| I own | I do NOT own (integrate via interfaces) |
|---|---|
| carts, cart items, cart totals | student auth / profiles |
| checkout, pickup canteen + time | menu & food items, prices |
| order creation / confirmation / cancellation | canteens and their opening hours |
| order history, tracking, status history | inventory stock accounting |
| order status lifecycle (state machine) | payment gateway, AI recommendations, frontend |
| asking Inventory to reserve / commit / release stock | |

**Tables owned (migrated by Alembic):** `carts`, `cart_items`, `orders`, `order_items`, `order_status_history`.
`student_id`, `food_item_id`, `canteen_id` are plain integers with **no foreign keys**, because those
tables belong to other modules. **Provisional tables** (`dev_*`) stand in for the other modules, are
**not** migrated, and exist only for local dev and tests (`app/provisional/`, delete when integrated).

## 2. Architecture and request flow

```
HTTP -> routes/ (thin: validate input, call service, shape output)
          -> services/ (business rules, ONE transaction per operation)
               -> models/ (SQLAlchemy tables)
               -> integrations/contracts.py  (Menu, Canteen, Inventory interfaces)
                    -> provisional/clients.py (today)  |  teammates' real modules (later)
```

```
app/
  main.py                      app + consistent error handlers
  core/  config, clock, errors, dependencies (auth seam)
  database/  base, connection (engine, get_db)
  models/    cart.py, order.py, enums.py
  schemas/   cart.py, order.py, common.py       (Pydantic request/response)
  routes/    cart.py, orders.py (checkout+orders), staff.py
  services/  cart_service, checkout_service, order_service,
             order_status_service (STATE MACHINE), reservation_service
  integrations/ contracts.py (interfaces), providers.py (swap point)
  provisional/  fake menu/canteen/inventory tables + clients  (DEV ONLY)
  jobs/expire_reservations.py  reservation expiry (run by cron)
alembic/  migrations      tests/  pytest suite      scripts/seed_dev_data.py
```

Money is **integer paise** (₹1 = 100 paise); never floats. All timestamps are UTC (timezone-aware).
Services never trust the client: prices, totals, stock and the student's identity all come from the backend.

## 3. API

Errors always look like `{"error": {"code": "...", "message": "...", "details": ...}}`.
Interactive docs: `http://localhost:8000/docs`.

| Method & path | What it does |
|---|---|
| `POST /api/cart` | create or fetch my active cart |
| `GET /api/cart` | view cart with **live** prices, availability flags, `is_checkout_ready` |
| `POST /api/cart/items` `{food_item_id, quantity}` | add (adds to existing quantity) → 201 |
| `PATCH /api/cart/items/{item_id}` `{quantity}` **or** `{delta}` | set / increase / decrease |
| `DELETE /api/cart/items/{item_id}` | remove one item (returns the updated cart) |
| `DELETE /api/cart/items` | clear cart |
| `POST /api/checkout` `{canteen_id, pickup_time}` + optional `Idempotency-Key` header | cart → PENDING order + stock reserved → 201 |
| `GET /api/orders?page&page_size&status&from_date&to_date` | my history, newest first |
| `GET /api/orders/{id}` | one order (items are price/name snapshots) |
| `POST /api/orders/{id}/confirm` | PENDING → CONFIRMED (fails if reservation expired) |
| `POST /api/orders/{id}/cancel` `{reason?}` | cancel + release stock |
| `GET /api/orders/{id}/tracking` | status, canteen, pickup, items, total, status history |
| `PATCH /api/staff/orders/{id}/status` `{status, reason?}` | staff moves the order along |

Error codes: `CART_ITEM_NOT_FOUND, EMPTY_CART, FOOD_ITEM_NOT_FOUND, FOOD_ITEM_UNAVAILABLE, CANTEEN_MISMATCH,
INVALID_QUANTITY, INVALID_CANTEEN, CANTEEN_UNAVAILABLE, INVALID_PICKUP_TIME, INSUFFICIENT_STOCK,
RESERVATION_EXPIRED, RESERVATION_FAILED, ORDER_NOT_FOUND, INVALID_STATUS_TRANSITION, IDEMPOTENCY_KEY_REUSED,
UNAUTHORIZED, FORBIDDEN, VALIDATION_ERROR, DATABASE_ERROR, INTERNAL_ERROR`.

Example: checkout
```http
POST /api/checkout
Idempotency-Key: 8f1c...
{"canteen_id": 1, "pickup_time": "2026-12-20T12:00:00+05:30"}

201 {"id": 1, "order_number": "CE-20261220-C87EF4B9", "status": "PENDING", "canteen_id": 1,
      "items": [{"food_item_id": 1, "item_name_snapshot": "Masala Dosa",
                 "unit_price_snapshot_paise": 6000, "quantity": 2, "line_total_paise": 12000}],
      "subtotal_paise": 12000, "total_paise": 12000, "currency": "INR",
      "reservation_expires_at": "...", ...}
```

## 4. Order status lifecycle

```
PENDING ──> CONFIRMED ──> PREPARING ──> READY ──> COMPLETED
   │            │
   │            └──> CANCELLED   (staff, or student if STUDENT_CAN_CANCEL_CONFIRMED=true)
   ├──> CANCELLED (student / staff)
   ├──> REJECTED  (staff)
   └──> EXPIRED   (system only: reservation timed out)
```
Rules live in one table, `TRANSITIONS` in `services/order_status_service.py`: edit it to change the rules.
Every change goes through `transition()`, which validates the move **and the actor's role**, performs the
stock side-effect, and writes an `order_status_history` row. Unknown move → `409 INVALID_STATUS_TRANSITION`;
right move, wrong role → `403`. Cancellation after PREPARING is impossible by design.

## 5. Inventory reservation, locking and expiry

Reservation lifecycle (Inventory side): `RESERVED → COMMITTED` (order confirmed), `RESERVED → RELEASED/EXPIRED`,
`COMMITTED → RELEASED` (confirmed order cancelled before preparation).

**Checkout is one database transaction:**
1. lock the student's cart row (`SELECT … FOR UPDATE`), so a second simultaneous checkout waits;
2. validate canteen, pickup time, every item; read current prices from the Menu;
3. insert the order + item snapshots;
4. `inventory.reserve(...)`: locks the stock rows **in ascending id order** (no deadlocks), checks quantity
   *while holding the lock*, decrements, records the reservation;
5. mark the cart `CHECKED_OUT`, commit. **Any exception → rollback → no order, no reservation, stock untouched.**

**No double release:** `release()` only returns stock if the reservation is still `RESERVED/COMMITTED` and
reports `False` otherwise. Cancel/confirm/expiry also lock the order row, so they run one at a time.
**Duplicate checkout:** send an `Idempotency-Key`; the same key returns the same order. A double-click
without a key gets `400 EMPTY_CART` (the cart was already consumed).

**Expiry:** orders hold stock for `RESERVATION_MINUTES` (default 10). The sweeper is a plain function,
`app/jobs/expire_reservations.py`, independent of the web server (a restart loses nothing). Schedule it:
```
* * * * *  cd /path/to/backend && python -m app.jobs.expire_reservations
```
(or Celery beat / APScheduler / a Kubernetes CronJob). Safe to run on several workers at once (`SKIP LOCKED`).
`confirm` also checks expiry itself, so an expired-but-not-yet-swept order can never be confirmed.

Concurrency assumptions: PostgreSQL `READ COMMITTED`; inventory and orders share one database **only in the
provisional setup**. A separate Inventory service can't join our transaction, so it must honour the
idempotency rules in `integrations/contracts.py`.

## 6. Authentication

`core/dependencies.py: get_current_user` is the single seam. Today it is a **dev-only mock** reading
`X-Dev-User-Id`, `X-Dev-Role` (`student`|`staff`), `X-Dev-Canteen-Id` (staff). The student id is *never*
taken from a request body. The app refuses to start with `AUTH_MODE=dev` when `ENVIRONMENT=production`,
and with `AUTH_MODE=external` it returns `501` until you plug in the team's real verification.
Ownership: students only ever see/modify their own cart and orders (other people's → `404`);
staff only touch orders of their own canteen (`403`).

## 7. Setup

Requirements: Python 3.12+, PostgreSQL 14+.
```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # then edit DATABASE_URL etc.  (never commit .env)

createdb campuseats && createdb campuseats_test     # or via psql
alembic upgrade head                                # create the tables
python -m scripts.seed_dev_data                     # DEV ONLY: fake menu/canteens/stock
uvicorn app.main:app --reload                       # http://localhost:8000/docs
```
Try it (dev auth):
```bash
curl -X POST localhost:8000/api/cart/items -H 'X-Dev-User-Id: 7' -H 'X-Dev-Role: student' \
     -H 'Content-Type: application/json' -d '{"food_item_id": 1, "quantity": 2}'
```

### Environment variables (see `.env.example`)
`DATABASE_URL`, `TEST_DATABASE_URL`, `ENVIRONMENT`, `AUTH_MODE`, `RESERVATION_MINUTES`,
`MIN_PICKUP_LEAD_MINUTES`, `MAX_PICKUP_ADVANCE_HOURS`, `CAMPUS_TIMEZONE`, `MAX_ITEM_QUANTITY`,
`STUDENT_CAN_CANCEL_CONFIRMED`.

## 8. Tests
```bash
export TEST_DATABASE_URL=postgresql+psycopg://USER:PASSWORD@localhost:5432/campuseats_test
pytest
```
⚠ The test database is **wiped** on every run, so never point it at real data. Tests need real PostgreSQL
(row-lock behaviour can't be checked on SQLite). They cover cart, checkout, orders, the state machine,
concurrency (two students / last unit, rollback, double release, cancel-vs-expiry race, double submit) and
that the Alembic migration builds a fresh database and matches the models.

## 9. Known limitations
- Provisional integrations (menu, canteen, inventory, auth) are **not** the team's real contracts.
- One canteen per cart: items from different canteens can't be mixed (assumes each menu item belongs to one canteen).
- No payment step: `confirm_order` marks where payment verification would be called.
- No service fee / tax / discount: `total = subtotal`.
- No notifications and no staff "list orders" endpoint yet.
- Per-request transaction only; no retry on serialization/deadlock errors (locks are ordered to avoid deadlocks).
- Sync SQLAlchemy (matches simplicity goal; switch only if the team standardises on async).

## Integration requirements for teammates
Implement these (details and docstrings in `app/integrations/contracts.py`), then change the matching line in
`app/integrations/providers.py`:
- **Auth:** return `CurrentUser(id, role, canteen_id)` from a verified token.
- **Menu:** `get_items(ids) -> {id: MenuItemInfo(id, canteen_id, name, price_paise, is_active, is_available)}`; prices in paise.
- **Canteens:** `get_canteen(id) -> CanteenInfo(id, name, is_open, opens_at, closes_at)` (campus-local times).
- **Inventory:** `reserve / commit / release`, **idempotent per `reservation_key`**, all-or-nothing reserve,
  `release` returns whether stock was returned *now*. If your inventory lives in the same Postgres DB, you can
  reuse our session so reservation + order commit atomically (see `provisional/clients.py`).
