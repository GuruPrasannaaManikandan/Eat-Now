## Cart & Order Management module

### Overview
Adds the backend for carts, checkout, orders, order tracking/history, the order status state machine and
stock reservation (with expiry). Built standalone: menu, canteen, inventory and auth are behind interfaces
with **provisional** implementations (see "Needs from teammates").

### Implemented
- Cart: create/get, add, set/increase/decrease, remove, clear, live totals, readiness issues
- Checkout: backend pricing, canteen + pickup-time validation, idempotency key, atomic stock reservation
- Orders: confirm, cancel, history (pagination + status/date filters), tracking, staff status updates
- State machine (`order_status_service.TRANSITIONS`) with per-role permissions and full status history
- Reservation expiry job (`python -m app.jobs.expire_reservations`)

### Database
New tables: `carts`, `cart_items`, `orders`, `order_items`, `order_status_history` (migration `0001`).
Money = integer paise; partial unique index = one ACTIVE cart per student; check constraints on quantities/money.
No FKs to other modules' tables (student/food/canteen ids are plain ints).

### API
`/api/cart*`, `/api/checkout`, `/api/orders*`, `/api/staff/orders/{id}/status` (see README §3).

### Inventory integration
`InventoryClient` protocol (reserve/commit/release, idempotent). Provisional SQL implementation uses
`SELECT … FOR UPDATE` in the same transaction as order creation.

### Auth integration
`core/dependencies.get_current_user` = dev-only header mock; refused when `ENVIRONMENT=production`.

### Tests
Ran `pytest` against PostgreSQL 16 (Python 3.12): **135 passed**. Migration verified: upgrade, compare with models, downgrade on a fresh DB.

### Known limitations
See README §9.

### Needs from teammates
- Auth: replace `get_current_user` body.
- Menu / Canteen / Inventory owners: implement the protocols in `app/integrations/contracts.py`, then edit
  `app/integrations/providers.py`; delete `app/provisional/` and `scripts/seed_dev_data.py`.
- Confirm: one-canteen-per-cart, reservation duration (10 min), student cancellation of CONFIRMED orders.
- Decide how the expiry job is scheduled in your deployment.
