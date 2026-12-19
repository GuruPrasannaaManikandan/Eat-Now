# CampusEats AI — Master Architecture Document (v1.0)

> Single source of truth for all five developers and their Claude Code agents. Changes to this file go through the Project Lead (Member 1) via PR only.

---

## 1. Executive Project Overview

CampusEats AI is a multi-campus, multi-canteen food ordering platform with an agentic AI assistant (Claude). Students discover canteens, browse live menus, order for scheduled pickup, and track orders in real time. Canteen staff manage menus, inventory and orders. Platform admins manage campuses, canteens, users and roles.

**Architectural style:** modular monolith (one FastAPI app, one PostgreSQL schema), React SPA, Redis for cache/reservations/pub-sub, WebSockets for live updates, Claude via server-side tool calling only.

**Key assumptions (documented, not silent):**
| # | Assumption |
|---|---|
| A1 | A student belongs to exactly one campus; campus is derived from verified college email domain (`campuses.email_domain`). |
| A2 | Payment is "pay at pickup" for v1; `payments` table and provider abstraction exist for future online payment (Razorpay/Stripe). |
| A3 | One order = one canteen. Cart is per-canteen (switching canteen asks to clear cart). |
| A4 | Prices are in INR, stored as integer paise (`price_paise`). |
| A5 | Pickup slots are 15-minute windows within canteen opening hours, capacity-limited per slot. |
| A6 | Supabase is used for **Auth only**; the app's PostgreSQL is the authoritative DB (can be Supabase's Postgres or self-hosted — schema owned by Alembic, not Supabase dashboard). |
| A7 | Scale target: ~10k students, ~50 canteens, peak ~200 orders/min at lunch. Single backend replica scaled horizontally behind LB is sufficient. |

---

## 2. System Architecture Diagram

```mermaid
flowchart LR
  subgraph Client
    SPA[React + TS + Tailwind SPA]
  end
  subgraph Edge
    NGX[Nginx reverse proxy / TLS]
  end
  subgraph Backend[FastAPI Modular Monolith]
    API[REST /api/v1]
    WS[WebSocket /ws]
    AUTH[auth module]
    CAT[catalog module]
    ORD[ordering module]
    AI[ai_agent module]
    NOTIF[notifications module]
    CORE[core: db, security, events, errors]
  end
  SB[(Supabase Auth)]
  PG[(PostgreSQL)]
  RD[(Redis)]
  CL[Anthropic Claude API]
  ST[(Object storage: Supabase Storage / S3 - food images)]

  SPA -->|HTTPS JWT| NGX --> API
  SPA <-->|WSS| NGX <--> WS
  SPA -->|signup/login| SB
  AUTH -->|JWKS verify| SB
  API --> AUTH & CAT & ORD & AI & NOTIF
  CAT & ORD & AUTH & NOTIF --> CORE
  CORE --> PG
  CORE --> RD
  AI -->|tool calls -> internal service layer| CAT & ORD
  AI --> CL
  CAT --> ST
  RD -->|pub/sub| WS
```

**Layering rule (every module):** `router (HTTP) → service (business logic) → repository (SQLAlchemy) → DB`. Modules call each other **only through service interfaces** (`app/modules/<x>/service.py` public functions), never through another module's repository or tables.

---

## 3. Technology Stack & Justification

| Layer | Choice | Justification |
|---|---|---|
| Frontend | React 18, TypeScript, Vite, Tailwind, TanStack Query, React Router, Zustand (UI state only) | Type safety; Query handles server cache/invalidation; Vite fast builds. |
| API types | `openapi-typescript` generated from FastAPI OpenAPI | Frontend never hand-writes API types → no contract drift. |
| Backend | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2.0 (async, asyncpg) | Async I/O for WS + Claude calls; Pydantic validation. |
| Migrations | Alembic (single linear history) | One schema owner. |
| DB | PostgreSQL 16 | Row locks, CHECK constraints, partial indexes, transactions. |
| Auth | Supabase Auth (email+password, email verification, password reset) | Offloads credential storage, verification emails, reset flows. |
| Cache/locks | Redis 7 | Menu cache, rate limiting, pub/sub fan-out to WS, idempotency keys. Reservation **TTL tracking** only; **stock truth stays in Postgres**. |
| AI | Anthropic Claude (`claude-sonnet-5-5` default, configurable via env), Messages API tool use | Strong tool calling; model ID in config. |
| Realtime | FastAPI WebSockets + Redis pub/sub | Simple; no extra broker. |
| Background jobs | `arq` (Redis-backed) worker | Reservation expiry, notifications; avoids Celery weight. |
| Infra | Docker, Docker Compose, GitHub Actions | Required stack. |
| Observability | structlog JSON logs, Prometheus `/metrics`, Sentry (optional) | Low ops overhead. |

**Deviation note:** Redis is *not* used as the source of reserved quantity (risk of Redis/PG divergence). Reservations are rows in `inventory_reservations` inside the same PG transaction as the stock decrement; Redis/arq only schedules expiry.

---

## 4. Master Repository Structure

```
campuseats/
├── .github/
│   ├── workflows/ci.yml            # M1
│   ├── CODEOWNERS                  # M1
│   └── pull_request_template.md    # M1
├── docs/
│   ├── MASTER_ARCHITECTURE.md      # M1 (this file)
│   ├── api/openapi.yaml            # generated, committed by CI
│   └── adr/                        # architecture decision records
├── docker-compose.yml              # M1
├── docker-compose.prod.yml         # M1
├── .env.example                    # M1
├── backend/
│   ├── Dockerfile                  # M1
│   ├── pyproject.toml              # M1
│   ├── alembic.ini                 # M1
│   ├── alembic/versions/           # M1 merges; members author via PR
│   ├── app/
│   │   ├── main.py                 # M1 app factory, router registration
│   │   ├── core/                   # M1 (shared, protected)
│   │   │   ├── config.py           # pydantic-settings
│   │   │   ├── db.py               # async engine, session dependency, Base
│   │   │   ├── redis.py
│   │   │   ├── errors.py           # AppError hierarchy + handlers
│   │   │   ├── responses.py        # envelope, pagination
│   │   │   ├── events.py           # publish(event) -> Redis pub/sub
│   │   │   ├── logging.py
│   │   │   └── ratelimit.py
│   │   ├── models/                 # ALL SQLAlchemy models (one schema) — M1 owns, PRs from owners
│   │   │   ├── user.py campus.py catalog.py inventory.py order.py payment.py notification.py ai.py audit.py
│   │   ├── modules/
│   │   │   ├── auth/               # M2: router.py service.py schemas.py deps.py permissions.py repository.py
│   │   │   ├── catalog/            # M3: router.py service.py schemas.py repository.py images.py
│   │   │   ├── inventory/          # M3: service.py (reserve/release/commit API used by M4)
│   │   │   ├── ordering/           # M4: cart_*, order_*, slots.py, state_machine.py, payments/
│   │   │   ├── notifications/      # M4 (service) + M1 (WS gateway)
│   │   │   ├── realtime/           # M1: ws router, connection manager
│   │   │   ├── ai_agent/           # M5: router.py agent.py tools/ prompts/ conversation.py
│   │   │   └── admin/              # M2 (users/roles) + M3 (campus/canteen) + M1 (analytics aggregation)
│   │   └── workers/                # M1 arq settings; tasks contributed by M3/M4
│   └── tests/{unit,integration,e2e,concurrency,security}/
└── frontend/
    ├── Dockerfile
    ├── src/
    │   ├── api/                    # M1: generated types + fetch client (auth header, error mapping)
    │   ├── app/                    # M1: router, layout, providers
    │   ├── lib/ws.ts               # M1
    │   ├── components/ui/          # M1 shared design system
    │   ├── features/auth/          # M2
    │   ├── features/catalog/       # M3 (student browse + canteen admin menu/inventory)
    │   ├── features/ordering/      # M4 (cart, checkout, tracking, history, staff order board)
    │   ├── features/assistant/     # M5 (chat UI, confirmation cards)
    │   └── features/admin/         # M2 users/roles, M3 campus/canteen, M1 analytics
    └── tests/
```

---

## 5. Database Schema & ER Diagram

### 5.1 ER Diagram

```mermaid
erDiagram
  campuses ||--o{ canteens : has
  campuses ||--o{ users : "home campus"
  users ||--o{ user_canteen_roles : has
  canteens ||--o{ user_canteen_roles : grants
  canteens ||--o{ canteen_opening_hours : has
  canteens ||--o{ food_categories : has
  food_categories ||--o{ food_items : groups
  canteens ||--o{ food_items : sells
  food_items ||--|| inventory : stock
  food_items ||--o{ inventory_reservations : reserved
  orders ||--o{ inventory_reservations : holds
  users ||--o| carts : owns
  carts ||--o{ cart_items : contains
  food_items ||--o{ cart_items : ref
  users ||--o{ orders : places
  canteens ||--o{ orders : fulfills
  pickup_slots ||--o{ orders : scheduled
  canteens ||--o{ pickup_slots : offers
  orders ||--o{ order_items : contains
  orders ||--o{ order_status_history : logs
  orders ||--o{ payments : paid_by
  users ||--o{ notifications : receives
  users ||--o{ ai_conversations : has
  ai_conversations ||--o{ ai_messages : contains
  ai_conversations ||--o{ ai_pending_actions : proposes
  users ||--o{ audit_logs : actor
```

### 5.2 Table-by-Table Schema (DDL reference)

All tables: `id UUID PK DEFAULT gen_random_uuid()`, `created_at timestamptz NOT NULL DEFAULT now()`, `updated_at timestamptz NOT NULL DEFAULT now()` (trigger) unless noted.

```sql
-- ENUMS
CREATE TYPE platform_role AS ENUM ('student','super_admin');
CREATE TYPE canteen_role  AS ENUM ('canteen_owner','canteen_staff');
CREATE TYPE order_status  AS ENUM ('pending','confirmed','preparing','ready','picked_up','cancelled','expired','rejected');
CREATE TYPE payment_status AS ENUM ('pending','authorized','captured','failed','refunded');
CREATE TYPE payment_method AS ENUM ('pay_at_pickup','online');
CREATE TYPE reservation_status AS ENUM ('active','committed','released','expired');
CREATE TYPE ai_role AS ENUM ('user','assistant','tool');

CREATE TABLE campuses (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name text NOT NULL UNIQUE,
  code text NOT NULL UNIQUE,                    -- e.g. 'MAIN'
  email_domain citext NOT NULL UNIQUE,          -- 'college.edu'
  timezone text NOT NULL DEFAULT 'Asia/Kolkata',
  is_active boolean NOT NULL DEFAULT true,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE users (
  id uuid PRIMARY KEY,                          -- = Supabase auth.users.id (sub claim)
  email citext NOT NULL UNIQUE,
  full_name text NOT NULL CHECK (length(full_name) BETWEEN 1 AND 120),
  phone text,
  campus_id uuid NOT NULL REFERENCES campuses(id),
  platform_role platform_role NOT NULL DEFAULT 'student',
  student_id_number text,
  email_verified boolean NOT NULL DEFAULT false,
  is_active boolean NOT NULL DEFAULT true,
  last_login_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE canteens (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  campus_id uuid NOT NULL REFERENCES campuses(id),
  name text NOT NULL,
  location_description text,
  image_url text,
  is_active boolean NOT NULL DEFAULT true,
  is_accepting_orders boolean NOT NULL DEFAULT true,   -- manual pause
  slot_capacity int NOT NULL DEFAULT 30 CHECK (slot_capacity > 0),
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (campus_id, name)
);

CREATE TABLE canteen_opening_hours (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  canteen_id uuid NOT NULL REFERENCES canteens(id) ON DELETE CASCADE,
  day_of_week smallint NOT NULL CHECK (day_of_week BETWEEN 0 AND 6),
  opens_at time NOT NULL, closes_at time NOT NULL,
  CHECK (closes_at > opens_at),
  UNIQUE (canteen_id, day_of_week, opens_at)
);

CREATE TABLE user_canteen_roles (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  canteen_id uuid NOT NULL REFERENCES canteens(id) ON DELETE CASCADE,
  role canteen_role NOT NULL,
  granted_by uuid REFERENCES users(id),
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (user_id, canteen_id)
);

CREATE TABLE food_categories (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  canteen_id uuid NOT NULL REFERENCES canteens(id) ON DELETE CASCADE,
  name text NOT NULL, sort_order int NOT NULL DEFAULT 0,
  UNIQUE (canteen_id, name)
);

CREATE TABLE food_items (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  canteen_id uuid NOT NULL REFERENCES canteens(id),
  category_id uuid REFERENCES food_categories(id) ON DELETE SET NULL,
  name text NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
  description text,
  price_paise int NOT NULL CHECK (price_paise > 0),
  image_url text,
  is_veg boolean NOT NULL DEFAULT true,
  tags text[] NOT NULL DEFAULT '{}',            -- 'spicy','jain','high-protein'
  prep_time_minutes int NOT NULL DEFAULT 10 CHECK (prep_time_minutes BETWEEN 1 AND 180),
  is_available boolean NOT NULL DEFAULT true,   -- manual toggle
  deleted_at timestamptz,                       -- soft delete (orders reference items)
  search_vector tsvector GENERATED ALWAYS AS (to_tsvector('simple', name || ' ' || coalesce(description,''))) STORED,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX uq_food_items_name ON food_items(canteen_id, lower(name)) WHERE deleted_at IS NULL;

CREATE TABLE inventory (
  food_item_id uuid PRIMARY KEY REFERENCES food_items(id) ON DELETE CASCADE,
  quantity_available int NOT NULL CHECK (quantity_available >= 0),  -- sellable now (already net of active reservations)
  quantity_reserved  int NOT NULL DEFAULT 0 CHECK (quantity_reserved >= 0),
  low_stock_threshold int NOT NULL DEFAULT 5,
  version int NOT NULL DEFAULT 0,
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE inventory_adjustments (            -- audit of manual stock changes
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  food_item_id uuid NOT NULL REFERENCES food_items(id),
  delta int NOT NULL, reason text NOT NULL,     -- 'restock','wastage','correction'
  actor_id uuid NOT NULL REFERENCES users(id),
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE pickup_slots (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  canteen_id uuid NOT NULL REFERENCES canteens(id),
  starts_at timestamptz NOT NULL, ends_at timestamptz NOT NULL,
  capacity int NOT NULL CHECK (capacity >= 0),
  booked int NOT NULL DEFAULT 0 CHECK (booked >= 0),
  CHECK (booked <= capacity), CHECK (ends_at > starts_at),
  UNIQUE (canteen_id, starts_at)
);

CREATE TABLE carts (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
  canteen_id uuid REFERENCES canteens(id),
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE cart_items (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  cart_id uuid NOT NULL REFERENCES carts(id) ON DELETE CASCADE,
  food_item_id uuid NOT NULL REFERENCES food_items(id),
  quantity int NOT NULL CHECK (quantity BETWEEN 1 AND 20),
  notes text CHECK (length(notes) <= 200),
  UNIQUE (cart_id, food_item_id)
);

CREATE TABLE orders (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  order_number text NOT NULL UNIQUE,            -- human code 'CE-24A7F'
  user_id uuid NOT NULL REFERENCES users(id),
  canteen_id uuid NOT NULL REFERENCES canteens(id),
  pickup_slot_id uuid NOT NULL REFERENCES pickup_slots(id),
  status order_status NOT NULL DEFAULT 'pending',
  subtotal_paise int NOT NULL CHECK (subtotal_paise >= 0),
  total_paise int NOT NULL CHECK (total_paise >= 0),
  payment_method payment_method NOT NULL DEFAULT 'pay_at_pickup',
  pickup_code char(4) NOT NULL,                 -- shown to staff at pickup
  idempotency_key text NOT NULL,
  source text NOT NULL DEFAULT 'web' CHECK (source IN ('web','ai_agent')),
  cancel_reason text,
  reservation_expires_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (user_id, idempotency_key)
);

CREATE TABLE order_items (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  order_id uuid NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
  food_item_id uuid NOT NULL REFERENCES food_items(id),
  item_name_snapshot text NOT NULL,
  unit_price_paise int NOT NULL CHECK (unit_price_paise > 0),   -- snapshot from DB, never from client
  quantity int NOT NULL CHECK (quantity BETWEEN 1 AND 20),
  line_total_paise int NOT NULL,
  notes text,
  CHECK (line_total_paise = unit_price_paise * quantity)
);

CREATE TABLE inventory_reservations (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  order_id uuid NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
  food_item_id uuid NOT NULL REFERENCES food_items(id),
  quantity int NOT NULL CHECK (quantity > 0),
  status reservation_status NOT NULL DEFAULT 'active',
  expires_at timestamptz NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (order_id, food_item_id)
);

CREATE TABLE order_status_history (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  order_id uuid NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
  from_status order_status, to_status order_status NOT NULL,
  changed_by uuid REFERENCES users(id),         -- NULL = system
  note text,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE payments (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  order_id uuid NOT NULL REFERENCES orders(id),
  provider text NOT NULL,                       -- 'cash','razorpay'
  provider_payment_id text,
  amount_paise int NOT NULL CHECK (amount_paise >= 0),
  status payment_status NOT NULL DEFAULT 'pending',
  raw_webhook jsonb,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (provider, provider_payment_id)
);

CREATE TABLE notifications (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  type text NOT NULL,                           -- 'order_status','low_stock','system'
  title text NOT NULL, body text NOT NULL,
  data jsonb NOT NULL DEFAULT '{}',
  read_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE ai_conversations (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  title text, summary text,                     -- rolling summary for long chats
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE ai_messages (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  conversation_id uuid NOT NULL REFERENCES ai_conversations(id) ON DELETE CASCADE,
  role ai_role NOT NULL,
  content jsonb NOT NULL,                       -- Anthropic content blocks
  tool_name text,
  input_tokens int, output_tokens int,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE ai_pending_actions (               -- confirmation gate
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  conversation_id uuid NOT NULL REFERENCES ai_conversations(id) ON DELETE CASCADE,
  user_id uuid NOT NULL REFERENCES users(id),
  action_type text NOT NULL CHECK (action_type IN ('create_order','cancel_order','clear_cart')),
  payload jsonb NOT NULL,
  payload_hash text NOT NULL,
  status text NOT NULL DEFAULT 'awaiting' CHECK (status IN ('awaiting','confirmed','rejected','expired','executed')),
  expires_at timestamptz NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE audit_logs (
  id bigserial PRIMARY KEY,
  actor_id uuid REFERENCES users(id),
  action text NOT NULL,                         -- 'role.grant','price.update','order.status'
  entity_type text NOT NULL, entity_id text NOT NULL,
  before jsonb, after jsonb,
  ip inet, request_id text,
  created_at timestamptz NOT NULL DEFAULT now()
);
```

### 5.3 Migration Strategy
- Alembic, **single linear history**, `alembic/versions/NNNN_<owner>_<desc>.py`.
- Migration 0001 (M1): extensions (`pgcrypto`, `citext`), enums, all core tables above. Done in Week 1 **before** module work.
- Later migrations: authored by the table's owner, reviewed + merged by M1 only. CI fails on multiple Alembic heads.
- Migrations must be reversible (`downgrade()` implemented) and backward compatible (expand → migrate → contract).
- Seed data: `backend/scripts/seed.py` (M1) — 1 campus, 3 canteens, 30 items, test users per role.

### 5.4 Indexing Strategy
```sql
CREATE INDEX ix_canteens_campus ON canteens(campus_id) WHERE is_active;
CREATE INDEX ix_food_items_canteen ON food_items(canteen_id) WHERE deleted_at IS NULL;
CREATE INDEX ix_food_items_search ON food_items USING gin(search_vector);
CREATE INDEX ix_food_items_tags ON food_items USING gin(tags);
CREATE INDEX ix_orders_user_created ON orders(user_id, created_at DESC);
CREATE INDEX ix_orders_canteen_status ON orders(canteen_id, status, created_at) WHERE status IN ('pending','confirmed','preparing','ready');
CREATE INDEX ix_reservations_expiry ON inventory_reservations(expires_at) WHERE status = 'active';
CREATE INDEX ix_status_history_order ON order_status_history(order_id, created_at);
CREATE INDEX ix_notifications_user_unread ON notifications(user_id, created_at DESC) WHERE read_at IS NULL;
CREATE INDEX ix_ai_messages_conv ON ai_messages(conversation_id, created_at);
CREATE INDEX ix_ucr_user ON user_canteen_roles(user_id);
CREATE INDEX ix_pickup_slots_canteen_time ON pickup_slots(canteen_id, starts_at);
CREATE INDEX ix_audit_entity ON audit_logs(entity_type, entity_id, created_at DESC);
```

### 5.5 Data Integrity
- CHECK constraints on quantities, prices, totals (see DDL). `order_items.line_total` checked; `orders.total` computed server-side in same transaction.
- Food items are soft-deleted; never hard-delete anything referenced by orders.
- Prices in orders are **snapshots** — later price changes never alter past orders.
- Order status transitions enforced in `ordering/state_machine.py` (single place) and recorded in `order_status_history`.

### 5.6 Transaction Management
- One `AsyncSession` per request (dependency in `core/db.py`); services use `async with session.begin():` for unit-of-work.
- Cross-module calls inside a transaction pass the **same session** (e.g., `ordering.service.place_order` calls `inventory.service.reserve(session, ...)`).
- Isolation: `READ COMMITTED` + explicit row locks (`SELECT ... FOR UPDATE`) for stock/slot. No SERIALIZABLE needed.
- Side effects (WS publish, notifications) emitted **after commit** via `session.info["after_commit"]` hook → `core/events.publish`.

### 5.7 Inventory Concurrency (last-item race)
Place order (single transaction):
```sql
-- 1. lock rows in deterministic order (sorted by food_item_id) to avoid deadlocks
SELECT food_item_id, quantity_available FROM inventory
 WHERE food_item_id = ANY(:ids) ORDER BY food_item_id FOR UPDATE;
-- 2. conditional decrement per item (guard repeated in SQL)
UPDATE inventory SET quantity_available = quantity_available - :q,
                     quantity_reserved  = quantity_reserved + :q, version = version + 1
 WHERE food_item_id = :id AND quantity_available >= :q;   -- rowcount 0 => OUT_OF_STOCK, rollback
-- 3. lock slot
UPDATE pickup_slots SET booked = booked + 1 WHERE id = :slot AND booked < capacity; -- rowcount 0 => SLOT_FULL
-- 4. insert order, order_items (prices from food_items), inventory_reservations(expires_at = now()+10min)
```
- Student A commits first → quantity 0. Student B's `UPDATE ... WHERE quantity_available >= 1` affects 0 rows → `409 OUT_OF_STOCK`, full rollback.
- Lifecycle: `pending` (reserved) → staff `confirmed` (reservation `committed`, `quantity_reserved -= q`) ; `cancelled/rejected/expired` → reservation `released`, `quantity_available += q`, slot `booked -= 1`.
- Expiry: arq job every 60s `release_expired_reservations()` with `FOR UPDATE SKIP LOCKED`. (Pay-at-pickup: auto-confirm may be enabled per canteen; then reservation commits immediately.)
- Idempotency: `Idempotency-Key` header required on `POST /orders`; unique `(user_id, idempotency_key)` returns the existing order on retry.

### 5.8 Database Access Rules
| Rule | |
|---|---|
| R1 | Only the backend connects to Postgres. Frontend and Claude never do. |
| R2 | A module only writes tables it owns (see §10). Reads of other domains go through that domain's service. |
| R3 | No raw SQL string building; SQLAlchemy Core/ORM with bound params. Raw `text()` only with bound params and M1 review. |
| R4 | App DB user has DML only; migrations run with a separate migrator role. |
| R5 | Every query on canteen data is scoped by `canteen_id` checked against the caller's permission. |

**Table ownership:** M2: users, user_canteen_roles, audit_logs (writer API: `core/audit.py` used by all). M3: campuses, canteens, canteen_opening_hours, food_categories, food_items, inventory, inventory_adjustments. M4: carts, cart_items, orders, order_items, order_status_history, inventory_reservations (via M3's inventory service functions), pickup_slots, payments, notifications. M5: ai_conversations, ai_messages, ai_pending_actions. M1: schema as a whole, migrations merge.

---

## 6. API Contract (`/api/v1`)

### 6.1 Conventions
- JSON, `snake_case` fields, plural nouns, UUID ids, timestamps ISO-8601 UTC, money as integer `*_paise`.
- Auth: `Authorization: Bearer <supabase_access_token>`.
- Success envelope:
```json
{ "data": { ... }, "meta": { "request_id": "..." } }
```
- List envelope (cursor pagination, `?limit=20&cursor=...`, max 100):
```json
{ "data": [ ... ], "meta": { "next_cursor": "opaque", "limit": 20, "request_id": "..." } }
```
- Error envelope:
```json
{ "error": { "code": "OUT_OF_STOCK", "message": "Masala Dosa has only 0 left", "details": {"food_item_id": "..."}, "request_id": "..." } }
```
- Standard codes: `400 VALIDATION_ERROR`, `401 UNAUTHENTICATED`, `403 FORBIDDEN`, `404 NOT_FOUND`, `409 CONFLICT | OUT_OF_STOCK | SLOT_FULL | CART_CANTEEN_MISMATCH | INVALID_TRANSITION`, `422 BUSINESS_RULE_VIOLATION`, `429 RATE_LIMITED`, `503 UPSTREAM_UNAVAILABLE`.
- Write endpoints accept `Idempotency-Key` (mandatory for order creation).
- Permission names used below: `PUBLIC`, `AUTH` (any verified active user), `STUDENT`, `CANTEEN_STAFF(c)`, `CANTEEN_OWNER(c)` (owner ⊇ staff for canteen c), `SUPER_ADMIN` (⊇ everything).

### 6.2 Endpoint Table

**Auth & Users — M2**
| Method | Path | Perm | Request | Response |
|---|---|---|---|---|
| POST | /auth/register-profile | Supabase JWT (verified email) | `{full_name, phone?, student_id_number?}` | `UserOut` (campus derived from email domain; 422 `DOMAIN_NOT_ALLOWED`) |
| GET | /auth/me | AUTH | – | `MeOut {user, platform_role, canteen_roles:[{canteen_id, role}]}` |
| PATCH | /users/me | AUTH | `{full_name?, phone?}` | `UserOut` |
| POST | /auth/logout | AUTH | – | 204 (revokes refresh via Supabase admin; client clears) |
| GET | /admin/users | SUPER_ADMIN | `?q&role&campus_id&cursor` | list `UserOut` |
| PATCH | /admin/users/{id} | SUPER_ADMIN | `{is_active?, platform_role?}` | `UserOut` |
| POST | /canteens/{cid}/roles | CANTEEN_OWNER(cid) or SUPER_ADMIN | `{user_email, role}` (owner may grant staff only) | `CanteenRoleOut` |
| DELETE | /canteens/{cid}/roles/{user_id} | CANTEEN_OWNER(cid) or SUPER_ADMIN | – | 204 |
| GET | /canteens/{cid}/roles | CANTEEN_OWNER(cid) | – | list |
| GET | /admin/audit-logs | SUPER_ADMIN | `?entity_type&actor_id&cursor` | list |

Registration, login, email verification, password reset and token refresh happen **client ↔ Supabase** directly (supabase-js). Backend allow-lists domains via `POST /auth/register-profile` and a Supabase "before user created" hook calling `GET /auth/domain-check?email=` (PUBLIC, rate-limited, returns `{allowed:bool}`).

**Catalog & Inventory — M3**
| Method | Path | Perm | Request | Response |
|---|---|---|---|---|
| GET | /campuses | PUBLIC | – | list `CampusOut` |
| POST/PATCH | /admin/campuses[/{id}] | SUPER_ADMIN | `CampusIn` | `CampusOut` |
| GET | /campuses/{id}/canteens | AUTH | `?open_now` | list `CanteenOut {id,name,location,is_open_now,is_accepting_orders,next_open_at}` |
| POST | /admin/canteens | SUPER_ADMIN | `CanteenIn` | `CanteenOut` |
| GET/PATCH | /canteens/{cid} | AUTH / CANTEEN_OWNER(cid) | `CanteenUpdate` | `CanteenOut` |
| PUT | /canteens/{cid}/opening-hours | CANTEEN_OWNER(cid) | `[{day_of_week,opens_at,closes_at}]` | list |
| GET | /canteens/{cid}/menu | AUTH | `?category_id&veg&available_only` | `MenuOut {categories:[{id,name,items:[FoodItemOut]}]}` |
| GET | /food-items/search | AUTH | `?q&campus_id&canteen_id&veg&max_price_paise&tags&available_only&cursor` | list `FoodItemOut` |
| GET | /food-items/{id} | AUTH | – | `FoodItemOut {id,canteen_id,name,description,price_paise,is_veg,tags,image_url,is_available,quantity_available,prep_time_minutes}` |
| POST | /canteens/{cid}/categories | CANTEEN_OWNER(cid) | `{name,sort_order}` | `CategoryOut` |
| PATCH/DELETE | /categories/{id} | CANTEEN_OWNER | … | … |
| POST | /canteens/{cid}/food-items | CANTEEN_OWNER(cid) | `FoodItemIn {name,description,price_paise,category_id,is_veg,tags,prep_time_minutes,initial_quantity}` | `FoodItemOut` |
| PATCH | /food-items/{id} | CANTEEN_OWNER(c) (price) / CANTEEN_STAFF(c) (is_available only) | `FoodItemUpdate` | `FoodItemOut` |
| DELETE | /food-items/{id} | CANTEEN_OWNER(c) | – | 204 (soft) |
| POST | /food-items/{id}/image | CANTEEN_OWNER(c) | multipart (jpeg/png/webp ≤2MB) | `{image_url}` |
| GET | /canteens/{cid}/inventory | CANTEEN_STAFF(cid) | – | list `{food_item_id,name,quantity_available,quantity_reserved,low_stock}` |
| POST | /food-items/{id}/inventory/adjust | CANTEEN_STAFF(c) | `{delta, reason}` | `InventoryOut` |
| PUT | /food-items/{id}/inventory | CANTEEN_STAFF(c) | `{quantity_available, reason}` | `InventoryOut` |

**Cart & Orders — M4**
| Method | Path | Perm | Request | Response |
|---|---|---|---|---|
| GET | /cart | STUDENT | – | `CartOut {canteen_id, items:[{id,food_item, quantity, notes, unit_price_paise, line_total_paise, is_available}], subtotal_paise, warnings[]}` (prices always re-read from DB) |
| POST | /cart/items | STUDENT | `{food_item_id, quantity, notes?, replace_cart?:bool}` | `CartOut` (409 `CART_CANTEEN_MISMATCH` unless replace_cart) |
| PATCH | /cart/items/{id} | STUDENT | `{quantity, notes?}` | `CartOut` |
| DELETE | /cart/items/{id} · /cart | STUDENT | – | `CartOut` |
| GET | /canteens/{cid}/pickup-slots | AUTH | `?date` | list `{id, starts_at, ends_at, remaining}` |
| POST | /orders/preview | STUDENT | `{pickup_slot_id}` | `OrderPreview {items,total_paise,pickup_slot,warnings}` — no side effects |
| POST | /orders | STUDENT + `Idempotency-Key` | `{pickup_slot_id, payment_method:'pay_at_pickup', notes?}` (items taken from server cart; **no prices accepted**) | 201 `OrderOut`; 409 OUT_OF_STOCK/SLOT_FULL; 422 CANTEEN_CLOSED |
| GET | /orders | STUDENT | `?status&cursor` | list `OrderSummary` |
| GET | /orders/{id} | owner STUDENT or CANTEEN_STAFF(c) | – | `OrderOut {id, order_number, status, items, total_paise, pickup_slot, pickup_code (owner only), status_history[]}` |
| POST | /orders/{id}/cancel | owner STUDENT (only `pending`/`confirmed`) | `{reason?}` | `OrderOut` |
| GET | /canteens/{cid}/orders | CANTEEN_STAFF(cid) | `?status&date&cursor` | list |
| POST | /orders/{id}/status | CANTEEN_STAFF(c) | `{to_status, note?}` | `OrderOut`; 409 INVALID_TRANSITION |
| POST | /orders/{id}/pickup | CANTEEN_STAFF(c) | `{pickup_code}` | `OrderOut` (→ picked_up) |
| POST | /payments/webhook/{provider} | signature-verified | provider payload | 200 (future) |
| GET | /notifications | AUTH | `?unread&cursor` | list |
| POST | /notifications/{id}/read · /notifications/read-all | AUTH | – | 204 |

State machine: `pending→confirmed|rejected|cancelled|expired`, `confirmed→preparing|cancelled`, `preparing→ready`, `ready→picked_up|expired(no-show)`.

**AI Assistant — M5**
| Method | Path | Perm | Request | Response |
|---|---|---|---|---|
| POST | /ai/conversations | STUDENT | – | `{id}` |
| GET | /ai/conversations · /ai/conversations/{id}/messages | owner | cursor | list |
| POST | /ai/conversations/{id}/messages | owner, rate limit 20/min | `{content: string ≤2000}` | `AssistantTurn {messages:[...], suggested_items:[FoodItemOut], pending_action?: {id, action_type, summary, total_paise, expires_at}}` (SSE stream variant: `Accept: text/event-stream`) |
| POST | /ai/pending-actions/{id}/confirm | owner | `{}` | `{result: OrderOut}` |
| POST | /ai/pending-actions/{id}/reject | owner | – | 204 |
| DELETE | /ai/conversations/{id} | owner | – | 204 |

**Analytics — M1 aggregates (queries delegated to M3/M4 services)**
| GET | /canteens/{cid}/analytics/sales?from&to | CANTEEN_OWNER(cid) | `{revenue_paise, orders, top_items[], by_hour[]}` |
| GET | /canteens/{cid}/analytics/inventory | CANTEEN_STAFF(cid) | `{low_stock[], sold_out[], wastage}` |
| GET | /admin/analytics/platform | SUPER_ADMIN | `{users, orders_by_campus, revenue, active_canteens}` |

**System — M1:** `GET /health` (liveness), `GET /ready` (DB+Redis), `GET /metrics`.

**WebSocket — M1 gateway:** `GET /ws?token=<jwt>` (see §9).

### 6.3 Validation Requirements
Pydantic models with `extra="forbid"`; string length limits; quantities 1–20; max 30 cart lines; UUID path params; enums validated; `pickup_slot_id` must belong to cart's canteen and be in future ≥ max(prep_time) minutes.

---

## 7. Authentication & Security Architecture

```mermaid
sequenceDiagram
  participant U as Student SPA
  participant S as Supabase Auth
  participant B as FastAPI
  U->>S: signUp(email,pwd)
  S->>B: before-user-created hook /auth/domain-check
  B-->>S: allowed (domain in campuses)
  S-->>U: verification email
  U->>S: click link → verified; signIn → access JWT (1h) + refresh
  U->>B: POST /auth/register-profile (Bearer JWT)
  B->>B: verify JWT (JWKS, aud, exp, email_verified) → create users row
  U->>B: API calls with Bearer JWT
  B->>B: load user + roles from DB (cached 60s in Redis)
```

- **JWT validation** (`modules/auth/deps.py`, M2): verify signature via Supabase JWKS (cached), `iss`, `aud=authenticated`, `exp`, `email_confirmed_at`. Map `sub → users.id`. Reject inactive users.
- **Roles from DB only.** JWT claims and request bodies never grant roles. Dependencies: `current_user`, `require_platform_role("super_admin")`, `require_canteen_role(canteen_id, min="canteen_staff")`.
- **Canteen scope:** resource-level checks resolve the canteen of the target (food item → canteen) inside the service, never trusting a client-sent canteen_id.
- **Sessions:** Supabase access token 1h, refresh rotation; frontend stores via supabase-js (localStorage acceptable for SPA + strict CSP; no tokens in URLs except WS handshake which is short-lived).
- **Password recovery:** Supabase reset email; redirect URL allow-listed.
- **Rate limiting** (Redis sliding window, `core/ratelimit.py`): domain-check 10/min/IP, AI 20/min/user, order create 10/min/user, global 300/min/user.
- **Input/SQLi:** Pydantic + ORM bound params; no dynamic `ORDER BY` without allow-list.
- **CORS:** explicit origins from `CORS_ORIGINS` env; credentials off (bearer tokens).
- **Headers:** HSTS, CSP, X-Content-Type-Options at Nginx.
- **Secrets:** env vars only; `.env` git-ignored; `.env.example` with placeholders; production via platform secret store; gitleaks in CI.
- **Payments:** no card data touches the backend; provider-hosted checkout; webhooks verified by HMAC signature; amount always from `orders.total_paise`.
- **Prices:** always computed server-side from `food_items.price_paise` at order time.
- **Audit logs:** role grants, user status changes, price changes, stock adjustments, order status transitions by staff, AI-executed actions.
- **Uploads:** MIME sniffing, size limit, re-encode images, random object keys.

---

## 8. Agentic AI Architecture

```mermaid
sequenceDiagram
  participant U as Student
  participant R as /ai router
  participant A as Agent loop
  participant C as Claude API
  participant T as Tool executor
  participant S as Domain services (M3/M4)
  U->>R: message
  R->>A: run(user_ctx, conversation)
  A->>C: system + history + tools
  C-->>A: tool_use search_food{...}
  A->>T: execute(tool, args, user_ctx)
  T->>S: catalog.service.search(session, user_ctx, ...)
  S-->>T: live results (DB)
  T-->>A: tool_result JSON
  A->>C: continue
  C-->>A: tool_use create_order{...}
  A->>T: create_order → creates ai_pending_action (NO order)
  T-->>A: {status:"awaiting_user_confirmation", pending_action_id}
  C-->>A: "Confirm 2× Dosa, ₹120, pickup 12:30?"
  A-->>U: text + confirmation card
  U->>R: POST /ai/pending-actions/{id}/confirm (button click, not chat text)
  R->>S: ordering.service.place_order(user_ctx, payload, idempotency=pending_id)
```

### 8.1 Tools
| Tool | Input schema | Backend call | Side effect |
|---|---|---|---|
| `find_canteens` | `{open_now?:bool}` | catalog.list_canteens(user.campus_id) | none |
| `get_menu` | `{canteen_id}` | catalog.get_menu | none |
| `search_food` | `{query, veg?, max_price_paise?, tags?, canteen_id?, available_only=true}` | catalog.search | none |
| `check_availability` | `{food_item_ids:[...]}` | inventory.get_availability | none |
| `get_recommendations` | `{preference?, budget_paise?}` | M5 ranking over catalog.search + user order history | none |
| `view_cart` | `{}` | ordering.get_cart | none |
| `add_to_cart` | `{food_item_id, quantity}` | ordering.add_to_cart | low-risk write (reversible) |
| `remove_from_cart` | `{cart_item_id}` | ordering.remove_cart_item | low-risk write |
| `get_pickup_slots` | `{canteen_id, date?}` | ordering.list_slots | none |
| `get_order_status` | `{order_id? , latest?:bool}` | ordering.get_order (owner-checked) | none |
| `create_order` | `{pickup_slot_id}` | **creates ai_pending_action only** | requires confirmation |
| `cancel_order` | `{order_id}` | **pending action only** | requires confirmation |

### 8.2 Rules
- **Tool selection:** Claude picks tools from JSON schemas + system prompt (campus context, today's time, rules: "never claim availability without check_availability/search results", "always use create_order to propose; the user confirms via UI").
- **Tools → FastAPI:** in-process calls to the **same service layer** used by REST routers, with the same `UserContext` and permission checks. No HTTP loopback, no DB access from M5 code except its own ai_* tables.
- **Auth context:** `UserContext` is built from the verified JWT by the router and bound to the tool executor; it is **never** a tool argument. Claude cannot pass `user_id`, prices, or roles; tool schemas don't contain them. Unknown args rejected.
- **History:** stored in `ai_messages` (full content blocks). Each turn sends last N=20 messages + rolling `summary`; tool results truncated to essential fields (≤ 4KB). Prompt caching on system prompt + tool definitions.
- **Live inventory:** every availability statement comes from a tool call at that turn (no caching beyond Redis 10s menu cache; `check_availability` bypasses cache).
- **Unavailable items:** tool returns `{available:false, quantity:0}` → prompt instructs suggesting alternatives via `search_food` in the same canteen/category/price band.
- **Confirmation:** `create_order` returns a pending action (expires 5 min, payload hash of cart snapshot+slot). Execution only via `POST /ai/pending-actions/{id}/confirm` from an explicit UI button. At confirm time, cart is re-validated; if cart changed (hash mismatch) → reject and re-propose. Text like "yes" in chat does **not** execute.
- **Unauthorized prevention:** STUDENT role only; owner check on pending action; pending action id used as idempotency key; agent loop max 8 tool iterations; per-user rate limits; staff/admin tools not exposed to Claude at all.
- **Failures:** tool errors return structured `{error:{code,message}}` to Claude (no stack traces); Claude API errors → retry with backoff (2x) then `503 UPSTREAM_UNAVAILABLE` with friendly message; timeouts 30s; the rest of the app works without AI.
- **Prompt injection:** food descriptions/user text are data; tool outputs wrapped; no tool can escalate privileges because all checks are server-side.

---

## 9. Real-Time Communication Architecture

- **Single WS endpoint** `/ws?token=` (M1). On connect: verify JWT, subscribe connection to channels the user may see: `user:{id}`, and for staff `canteen:{cid}:orders`, all clients for viewed canteen `canteen:{cid}:menu` (client sends `{"action":"subscribe","channel":"canteen:<cid>:menu"}`; server authorizes).
- **Flow:** service commits DB → after-commit hook `events.publish(channel, event)` → Redis pub/sub → every backend replica's WS manager forwards to local sockets. Postgres is truth; WS events are hints → clients re-fetch or patch TanStack Query cache.
- **Events:**
| Event | Channel | Producer |
|---|---|---|
| `inventory.updated {food_item_id, quantity_available, is_available}` | canteen:{cid}:menu | M3 |
| `order.created {order summary}` | canteen:{cid}:orders | M4 |
| `order.status_changed {order_id, status}` | user:{id}, canteen:{cid}:orders | M4 |
| `notification.created` | user:{id} | M4 |
| `inventory.low_stock` | canteen:{cid}:orders | M3 |
- Event envelope: `{"type":"order.status_changed","id":"evt-uuid","ts":"...","data":{...}}`.
- **Fallback:** if WS disconnected, client polls `GET /orders/{id}` every 15s; reconnect with exponential backoff; on reconnect refetch.
- No Supabase Realtime, Kafka, or separate socket service — unnecessary at this scale.

---

## 10. Individual Member Architecture Documents

### Member 1 — Project Lead & Integration
1. **Responsibilities:** architecture, repo skeleton, `core/`, `models/` stewardship, migration merges, `main.py`, realtime gateway, workers config, analytics aggregation, Docker, CI/CD, frontend shell (`api/`, `app/`, `components/ui`, `lib/ws.ts`), E2E tests, docs.
2. **Functional:** health/ready/metrics; WS gateway; error/response envelope; seed data; analytics endpoints.
3. **Non-functional:** CI < 10 min; p95 API < 300ms (non-AI); zero-downtime migrations.
4. **Module architecture:** `core/*`, `modules/realtime`, `modules/admin/analytics.py`, `workers/`.
5. **Files:** see §4 entries marked M1.
6. **Tables:** all (schema owner); writes none directly except via others' services.
7. **Endpoints owned:** /health, /ready, /metrics, /ws, analytics endpoints.
8. **Consumes:** auth deps (M2), catalog/ordering services for analytics (M3/M4).
9. **Dependencies:** none to start — M1 unblocks others.
10. **Sequence:** D1–3 repo + compose + core + migration 0001 + OpenAPI stub routers returning 501 → D4 CI → week 2 WS gateway + events → week 3–4 integration → E2E.
11. **Tests:** E2E (Playwright) for main journeys; contract test that OpenAPI matches §6; migration up/down test.
12. **Deliverables:** running `docker compose up`, CI, docs, seed, release.
13. **Integration:** merges in order M2 → M3 → M4 → M5 per sprint.
14. **Acceptance:** fresh clone → `docker compose up` → seeded app usable; CI green; all checklist items in §16.

### Member 2 — Authentication & User Management
1. **Responsibilities:** Supabase integration, domain allow-list, JWT verification, `UserContext`, permission dependencies, profiles, role management, audit writer, rate-limit policies for auth, auth frontend.
2. **Functional:** register (domain check), verify email, login/logout, forgot/reset password, profile, admin user mgmt, canteen role grants.
3. **Non-functional:** JWT verify < 5ms (cached JWKS); no PII in logs.
4. **Module:** `modules/auth/{router,service,schemas,deps,permissions,repository,supabase_client}.py`, `core/audit.py` (written by M2, protected path).
5. **Frontend:** `features/auth/` (Login, Register, VerifyEmail, ForgotPassword, ResetPassword, Profile, `AuthProvider`, `RequireRole`), `features/admin/users`.
6. **Tables:** owns users, user_canteen_roles, audit_logs; reads campuses (via M3 `catalog.service.get_campus_by_domain`).
7. **Endpoints:** Auth & Users table §6.2.
8. **Consumes:** M3 campus lookup.
9. **Dependencies:** M1 core; Supabase project.
10. **Sequence:** deps.py + `UserContext` + permission deps (**publish interface by Day 3 with a test-mode JWT signer so others can test**) → register-profile/me → roles → admin → frontend.
11. **Tests:** expired/forged/wrong-aud tokens; unverified email; inactive user; domain rejection; role escalation attempts (owner granting owner, staff of canteen A acting on B).
12. **Deliverables:** `get_current_user`, `require_platform_role`, `require_canteen_role`, `tests/factories/auth.py` (token factory).
13. **Integration:** other modules import only `app.modules.auth.deps` and `app.modules.auth.permissions`.
14. **Acceptance:** all auth flows E2E; 100% of protected endpoints covered by authz tests.

```python
# Published interface (frozen Day 3)
class UserContext(BaseModel):
    user_id: UUID; email: str; campus_id: UUID
    platform_role: Literal["student","super_admin"]
    canteen_roles: dict[UUID, Literal["canteen_owner","canteen_staff"]]
async def get_current_user(...) -> UserContext
def require_platform_role(role) -> Depends
def require_canteen_role(min_role) -> Callable[[UserContext, UUID], None]  # used inside services
```

### Member 3 — Food Catalog & Inventory
1. **Responsibilities:** campuses, canteens, hours, categories, items, images, prices, inventory, availability, low-stock, inventory service used by ordering, menu caching, catalog frontend (student + canteen admin), `inventory.updated` events.
2. **Functional:** CRUD per §6.2; open-now computation in campus timezone; search (full-text + filters).
3. **Non-functional:** menu GET p95 < 100ms (Redis cache 10s, invalidated on writes).
4. **Module:** `modules/catalog/*`, `modules/inventory/service.py`.
5. **Frontend:** `features/catalog/` (CampusPicker, CanteenList, MenuPage, FoodCard, SearchPage; admin: MenuManager, ItemForm, InventoryBoard, HoursEditor), `features/admin/campuses`.
6. **Tables:** owns campuses, canteens, canteen_opening_hours, food_categories, food_items, inventory, inventory_adjustments.
7. **Endpoints:** Catalog table §6.2.
8. **Consumes:** M2 deps/permissions; M1 events, storage config.
9. **Dependencies:** M1 core, M2 interface (stub OK).
10. **Sequence:** read APIs (menu/search) first (unblocks M4/M5) → inventory service interface → admin writes → images → realtime events → frontend.
11. **Tests:** hours edge cases (midnight, timezone); price validation; soft delete hides item; staff cannot change price; inventory adjust audit; cache invalidation.
12. **Deliverables:** catalog APIs + **inventory service interface**:
```python
async def get_availability(session, item_ids) -> dict[UUID, Availability]
async def reserve(session, order_id, lines:[(item_id, qty)], expires_at) -> None  # raises OutOfStock; FOR UPDATE logic §5.7
async def commit_reservation(session, order_id) -> None
async def release_reservation(session, order_id, reason) -> None
async def get_items_for_order(session, item_ids) -> list[ItemSnapshot]  # price, name, canteen, is_available
def is_canteen_open(canteen, at: datetime) -> bool
```
13. **Integration:** M4 calls only these functions; M5 calls read functions.
14. **Acceptance:** concurrency test §13 passes against `reserve`; menu reflects stock changes in < 2s via WS.

### Member 4 — Cart, Ordering & Booking
1. **Responsibilities:** cart, pickup slots, preview, order placement (transactional), state machine, cancellation, staff order board, history, tracking, notifications service, payment abstraction, reservation-expiry worker task.
2. **Functional:** §6.2 Cart & Orders.
3. **Non-functional:** order placement p95 < 500ms; idempotent; no overselling under load.
4. **Module:** `modules/ordering/{cart_service,order_service,state_machine,slots,router,schemas,repository}.py`, `ordering/payments/{base.py,cash.py}`, `modules/notifications/service.py`, `workers/tasks/orders.py`.
5. **Frontend:** `features/ordering/` (CartDrawer, Checkout, SlotPicker, OrderTracking, OrderHistory, StaffOrderBoard (kanban), PickupVerify), notifications bell.
6. **Tables:** owns carts, cart_items, orders, order_items, order_status_history, pickup_slots, payments, notifications; inventory_reservations written only through M3 inventory service.
7. **Endpoints:** Cart & Orders table §6.2.
8. **Consumes:** M2 deps; M3 inventory/catalog service; M1 events.
9. **Dependencies:** M3 inventory interface (stubs from Day 3).
10. **Sequence:** cart → slots generator (daily job from opening hours) → preview → place_order transaction → state machine + staff endpoints → cancel/expire → notifications → frontend.
11. **Tests:** last-item race; slot full race; idempotent retry; invalid transitions; cancel releases stock; expired reservation releases; client-sent price ignored; cross-canteen cart.
12. **Deliverables:** public service for M5:
```python
async def get_cart(session, user) -> CartOut
async def add_to_cart(session, user, food_item_id, qty, replace_cart=False) -> CartOut
async def remove_cart_item(session, user, cart_item_id) -> CartOut
async def list_slots(session, canteen_id, date) -> list[SlotOut]
async def preview_order(session, user, slot_id) -> OrderPreview
async def place_order(session, user, slot_id, idempotency_key, source) -> OrderOut
async def get_order(session, user, order_id | None, latest=False) -> OrderOut
async def cancel_order(session, user, order_id, reason) -> OrderOut
```
13. **Integration:** M5 must call these, never re-implement.
14. **Acceptance:** 0 oversells in 100-concurrent load test; full lifecycle E2E; notifications delivered via WS.

### Member 5 — Agentic AI
1. **Responsibilities:** Claude client, agent loop, tool registry/executor, prompts, conversation persistence & summarization, pending-action confirmation flow, recommendations, safety, chat UI.
2. **Functional:** §6.2 AI table, §8 tools.
3. **Non-functional:** first token < 3s (streaming); token budget per turn ≤ 8k input; cost logging per message.
4. **Module:** `modules/ai_agent/{router,agent,claude_client,conversation,pending_actions,recommender,schemas}.py`, `tools/{registry.py,catalog_tools.py,cart_tools.py,order_tools.py}`, `prompts/system.md`.
5. **Frontend:** `features/assistant/` (ChatPanel, MessageList, FoodSuggestionCard, ConfirmOrderCard, streaming hook).
6. **Tables:** owns ai_conversations, ai_messages, ai_pending_actions.
7. **Endpoints:** AI table §6.2.
8. **Consumes:** M3 catalog/inventory read service; M4 ordering service; M2 deps.
9. **Dependencies:** can start Day 1 with mocked services (Protocol interfaces) and recorded Claude fixtures.
10. **Sequence:** Claude client + loop with fake tools → read tools → cart tools → pending action + confirm → persistence/summary → streaming → UI.
11. **Tests:** tool schema validation; mocked-Claude scripted tool sequences; create_order never creates order without confirm; confirm by other user → 403; expired action; cart changed after proposal; Claude 529/timeout handling; prompt-injection in food description doesn't trigger writes; live eval set (20 prompts) run manually/nightly.
12. **Deliverables:** working assistant; tool docs; eval set.
13. **Integration:** tools import `app.modules.catalog.service`, `app.modules.inventory.service`, `app.modules.ordering.service` only.
14. **Acceptance:** assistant can find, recommend, add to cart and (after button confirm) place an order; zero DB access outside ai_* tables (lint rule).

---

## 11. Cross-Member Dependency Matrix

| Provider ↓ / Consumer → | M1 | M2 | M3 | M4 | M5 |
|---|---|---|---|---|---|
| **M1** core/db/errors/events/WS | – | ✔ D1 | ✔ D1 | ✔ D1 | ✔ D1 |
| **M2** UserContext, permission deps | ✔ | – | ✔ D3 | ✔ D3 | ✔ D3 |
| **M3** campus lookup | | ✔ W1 | – | | |
| **M3** catalog read + inventory service | ✔ analytics | | – | ✔ W1-end | ✔ W2 |
| **M4** ordering service | ✔ analytics | | | – | ✔ W2-end |
| **M5** – | | | | | – |

Critical path: M1 core → M2 deps → M3 inventory interface → M4 place_order → M5 create_order confirm. Stubs/Protocols for each interface are committed on Day 3 so all work in parallel.

---

## 12. GitHub Collaboration Strategy

- **Branches:** `main` (protected, deployable), `develop` (integration, protected), feature: `feat/m<N>-<scope>-<desc>` (e.g. `feat/m4-ordering-place-order`), `fix/…`, `chore/…`, `docs/…`.
- **PRs:** into `develop`; small (< 400 lines); template: what/why, endpoints touched, migration?, tests, screenshots. CI must pass (lint ruff+mypy, eslint+tsc, tests, alembic single head, OpenAPI diff, gitleaks).
- **Reviews:** 1 approval from M1 + module owner for cross-module files. CODEOWNERS:
```
/backend/app/core/        @m1
/backend/app/models/      @m1
/backend/alembic/         @m1
/backend/app/main.py      @m1
/docker-compose*.yml      @m1
/docs/MASTER_ARCHITECTURE.md @m1
/backend/app/modules/auth/ @m2
/backend/app/modules/catalog/ /backend/app/modules/inventory/ @m3
/backend/app/modules/ordering/ /backend/app/modules/notifications/ @m4
/backend/app/modules/ai_agent/ @m5
/frontend/src/features/<x>/ owner per §4
```
- **Merge:** squash-merge to `develop`; `develop → main` via release PR (merge commit) by M1, tagged `vX.Y.Z`.
- **Commits:** Conventional Commits `feat(ordering): add idempotent order placement`.
- **Env config:** `.env.example` is the contract; new vars added there in same PR + `config.py`.
- **Migrations:** owner writes, rebases onto latest head before merge; M1 resolves head conflicts.
- **Contract changes:** proposed via PR editing §6 of this doc first (label `contract-change`), approved by M1 + affected consumers, then implemented.
- **Conflicts:** rebase on develop daily; shared-file conflicts resolved by M1; design disputes → ADR in `docs/adr/` decided by M1.

---

## 13. Testing Strategy

| Type | Tooling | Owner | Scope |
|---|---|---|---|
| Unit | pytest, pytest-asyncio | each | services, state machine, permissions, hours logic |
| API integration | httpx AsyncClient + test Postgres/Redis (testcontainers) | each | every endpoint: happy, validation, authz |
| DB | pytest + Alembic | M1 | migrations up/down, constraints reject bad data |
| Auth | token factory signing with test JWKS | M2 | forged/expired/role escalation |
| AI tools | mocked Anthropic client with scripted tool_use sequences | M5 | tool routing, confirmation gate, failures |
| Frontend | Vitest + React Testing Library, MSW | each | components/hooks |
| E2E | Playwright against compose stack | M1 | register→order→staff ready→pickup; AI order with confirm |
| Concurrency | pytest + asyncio.gather, Locust | M4 (+M3) | races |
| Security | bandit, pip-audit, npm audit, gitleaks, OWASP ZAP baseline | M1/M2 | |

**Last-item race test (mandatory):**
```python
async def test_two_students_last_item(client_factory, seed_item_qty_1, slot):
    a, b = client_factory("student_a"), client_factory("student_b")
    await a.post("/api/v1/cart/items", json={"food_item_id": item, "quantity": 1})
    await b.post("/api/v1/cart/items", json={"food_item_id": item, "quantity": 1})
    ra, rb = await asyncio.gather(
        a.post("/api/v1/orders", json={"pickup_slot_id": slot}, headers={"Idempotency-Key": "k1"}),
        b.post("/api/v1/orders", json={"pickup_slot_id": slot}, headers={"Idempotency-Key": "k2"}))
    assert sorted([ra.status_code, rb.status_code]) == [201, 409]
    loser = ra if ra.status_code == 409 else rb
    assert loser.json()["error"]["code"] == "OUT_OF_STOCK"
    inv = await get_inventory(item)
    assert inv.quantity_available == 0 and inv.quantity_reserved == 1
```
Additional: 100 concurrent orders on qty 10 → exactly 10 succeed; same idempotency key twice → one order; cancel concurrent with staff confirm → consistent; reservation expiry restores stock; slot capacity race.

Coverage gate: ≥ 80% backend lines per module.

---

## 14. Deployment Architecture

```mermaid
flowchart TB
  user((Students/Staff)) --> CDN[CDN / static hosting: React build]
  user --> LB[Nginx / Load balancer TLS]
  LB --> API1[backend replica 1 uvicorn]
  LB --> API2[backend replica N]
  API1 & API2 --> PG[(Managed PostgreSQL)]
  API1 & API2 --> RD[(Managed Redis)]
  W[arq worker] --> PG & RD
  API1 & API2 --> SB[Supabase Auth]
  API1 & API2 --> CL[Claude API]
  API1 & API2 --> OBJ[(Object storage)]
  API1 & API2 --> MON[Logs + Prometheus/Grafana + Sentry]
  MIG[migrate job: alembic upgrade head] --> PG
```

**docker-compose.yml (local):**
```yaml
services:
  postgres: { image: postgres:16, env_file: .env, ports: ["5432:5432"], volumes: [pgdata:/var/lib/postgresql/data],
              healthcheck: { test: ["CMD","pg_isready"], interval: 5s } }
  redis:    { image: redis:7-alpine, ports: ["6379:6379"] }
  migrate:  { build: ./backend, command: alembic upgrade head, env_file: .env, depends_on: { postgres: { condition: service_healthy } } }
  backend:  { build: ./backend, command: uvicorn app.main:app --host 0.0.0.0 --reload, env_file: .env, ports: ["8000:8000"],
              depends_on: { migrate: { condition: service_completed_successfully }, redis: { condition: service_started } } }
  worker:   { build: ./backend, command: arq app.workers.settings.WorkerSettings, env_file: .env, depends_on: [backend] }
  frontend: { build: ./frontend, command: npm run dev -- --host, ports: ["5173:5173"], env_file: .env }
volumes: { pgdata: {} }
```

**.env.example:**
```
APP_ENV=local
DATABASE_URL=postgresql+asyncpg://campuseats:changeme@postgres:5432/campuseats
REDIS_URL=redis://redis:6379/0
SUPABASE_URL=https://<project>.supabase.co
SUPABASE_JWKS_URL=https://<project>.supabase.co/auth/v1/.well-known/jwks.json
SUPABASE_JWT_AUDIENCE=authenticated
SUPABASE_SERVICE_ROLE_KEY=<secret>
ANTHROPIC_API_KEY=<secret>
ANTHROPIC_MODEL=claude-sonnet-5-5
AI_MAX_TOOL_ITERATIONS=8
CORS_ORIGINS=http://localhost:5173
RESERVATION_TTL_SECONDS=600
STORAGE_BUCKET=food-images
LOG_LEVEL=INFO
VITE_API_BASE_URL=http://localhost:8000/api/v1
VITE_WS_URL=ws://localhost:8000/ws
VITE_SUPABASE_URL=https://<project>.supabase.co
VITE_SUPABASE_ANON_KEY=<public anon key>
```

- **DB init:** `migrate` service runs Alembic; `make seed` runs seed script (local/staging only).
- **Production:** `docker-compose.prod.yml` (gunicorn+uvicorn workers, no reload, no exposed DB ports) or container platform; migrations as a pre-deploy job; frontend static build behind CDN.
- **CI/CD:** PR → tests; merge to `develop` → deploy staging; tag on `main` → deploy prod (manual approval).
- **Logging/monitoring:** structlog JSON with `request_id`, `user_id`; Prometheus metrics (request latency, orders/min, oversell_prevented_total, ai_tokens_total, ws_connections); alerts on 5xx rate, DB pool saturation, Claude error rate.

---

## 15. Development Roadmap (8 weeks)

```mermaid
gantt
  dateFormat  YYYY-MM-DD
  title CampusEats AI
  section Foundation
  Repo, core, compose, migration 0001 (M1)   :a1, 2027-01-04, 4d
  Interfaces/stubs frozen (all)              :a2, after a1, 1d
  section Modules (parallel)
  M2 auth deps, profile, roles               :b1, 2027-01-07, 12d
  M3 catalog read, inventory service, admin  :b2, 2027-01-07, 14d
  M4 cart, slots, place_order, lifecycle     :b3, 2027-01-11, 14d
  M5 agent loop + read tools (mocks)         :b4, 2027-01-07, 14d
  M1 WS gateway, events, CI                  :b5, 2027-01-08, 10d
  section Integration
  Backend integration (real services)        :c1, 2027-01-25, 7d
  Frontend integration                       :c2, 2027-01-28, 10d
  AI integration + confirm flow              :c3, 2027-02-01, 7d
  section Hardening
  Testing, concurrency, security             :d1, 2027-02-08, 7d
  Deployment, staging, UAT                   :d2, 2027-02-15, 7d
```

| Phase | Weeks | Exit criteria |
|---|---|---|
| Architecture & foundation | 1 | compose up, migration 0001, stub routers per §6, interfaces frozen |
| Independent modules | 2–3 | each module passes its own integration tests with stubs |
| Backend integration | 4 | stubs replaced; race test green |
| Frontend integration | 4–5 | all screens on generated API client |
| Agentic AI integration | 5 | AI E2E with confirmation |
| Testing & security | 6 | coverage, ZAP, load test |
| Deployment | 7–8 | staging live, prod release v1.0 |

---

## 16. Final Integration Checklist

- [ ] One Alembic head; `alembic upgrade head` on empty DB succeeds; downgrade tested.
- [ ] OpenAPI generated matches §6; frontend types regenerated, `tsc` clean.
- [ ] Every protected endpoint has authz tests (wrong role, wrong canteen, unauthenticated).
- [ ] No module imports another module's `repository` or writes its tables (import-linter rule in CI).
- [ ] `ai_agent` has no imports of SQLAlchemy models outside `models/ai.py`.
- [ ] Prices/roles never read from request bodies (code review + tests).
- [ ] Last-item and 100-concurrent tests green; reservation expiry verified.
- [ ] Idempotent order creation verified.
- [ ] AI cannot create orders without `/confirm`; confirmation by another user returns 403.
- [ ] WS events delivered for inventory, new orders, status changes; polling fallback works.
- [ ] No secrets in repo (gitleaks); `.env.example` complete.
- [ ] CORS restricted; rate limits active; security headers set.
- [ ] Audit logs for role, price, stock, staff status changes, AI actions.
- [ ] Health/ready/metrics; JSON logs with request_id.
- [ ] Seed + E2E suite green on compose stack and staging.
- [ ] Each module has README (purpose, interfaces, env, tests) and passes coverage gate.

### Architectural Risks & Resolutions
| Risk | Resolution |
|---|---|
| Overselling | PG row lock + conditional UPDATE, reservations in same transaction |
| Redis/PG drift | Redis never holds stock truth |
| Duplicate business logic (AI vs REST) | AI tools call same services |
| Contract drift | OpenAPI generation + contract-change PR process |
| Migration conflicts | single owner merges, CI head check |
| Role trust | roles only from DB |
| Claude outage | AI isolated; core ordering unaffected |
| Ghost reservations | TTL + worker expiry with SKIP LOCKED |
