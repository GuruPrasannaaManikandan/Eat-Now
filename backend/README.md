# CampusEats AI — Food Catalog & Inventory Module

Multi-campus food catalog, canteen opening hours, owner dashboard, and concurrency-safe inventory service built with **FastAPI**, **SQLAlchemy 2.0**, and **PostgreSQL**.

> Scope boundary: authentication and order-management logic are intentionally **not** duplicated here. This module plugs into the integration lead's central database (`Base`, `engine`, `SessionLocal`, `get_db`) and exposes atomic stock deduction/release contracts for the Order module.

## Folder Structure

```text
backend/
├── app/
│   ├── __init__.py
│   ├── main.py           # FastAPI app, CORS, health check, router registration
│   ├── database.py       # Central SQLAlchemy engine/session/Base contract
│   ├── models.py         # PostgreSQL ORM models, constraints & indexes
│   ├── schemas.py        # Pydantic v2 request/response schemas & validation
│   ├── services.py       # Availability, hours & concurrency-safe stock logic
│   ├── seed.py           # Idempotent database seeder
│   ├── seed_data.json    # Attached CampusEats reference dataset
│   └── routers/
│       ├── __init__.py
│       ├── canteen.py    # Campuses, canteens, opening hours, owner dashboard
│       ├── food.py       # Categories, food catalog, live DB availability
│       └── inventory.py  # Stock levels, alerts, atomic batch deduct/release
├── tests/
│   └── test_food.py      # Functional, validation, dashboard & concurrency tests
├── requirements.txt
├── .env
├── .env.example
└── README.md
```

## Quick Start

1. **Configure PostgreSQL** in `backend/.env`:
   ```env
   DATABASE_URL=postgresql+psycopg2://postgres:postgres@localhost:5432/campuseats_db
   CAMPUS_TIMEZONE=Asia/Kolkata
   AUTO_CREATE_TABLES=false
   ```
   (Set `AUTO_CREATE_TABLES=true` if you want tables auto-created on startup in dev.)

2. **Install dependencies**:
   ```bash
   cd backend
   pip install -r requirements.txt
   ```

3. **Create tables & seed dataset** (idempotent — safe to run repeatedly):
   ```bash
   python -m app.seed
   ```

4. **Run the API server**:
   ```bash
   uvicorn app.main:app --reload
   ```
   Open Swagger docs at `http://localhost:8000/docs`.

5. **Run tests**:
   ```bash
   python -m pytest -v
   ```
   To run the test suite against PostgreSQL directly:
   ```bash
   TEST_DATABASE_URL=postgresql+psycopg2://postgres:postgres@localhost:5432/campuseats_test python -m pytest -v
   ```

## Key API Endpoints (`/api/v1`)

### Campuses, Canteens, Hours & Owner Dashboard
| Method | Endpoint | Description |
|---|---|---|
| `GET` / `POST` | `/campuses` | List or create campuses |
| `GET` / `PATCH` | `/campuses/{campus_id}` | Get or update campus |
| `GET` / `POST` | `/canteens` | List (filter `campus_id`, `is_active`, `open_now`) or create canteens |
| `GET` / `PATCH` | `/canteens/{canteen_id}` | Canteen detail (with weekly hours) or update |
| `GET` | `/canteens/{canteen_id}/status` | Live open/closed evaluation from DB hours |
| `GET` / `PUT` | `/canteens/{canteen_id}/hours` | Read or bulk upsert weekly operating hours |
| `PUT` | `/canteens/{canteen_id}/hours/{day_of_week}` | Upsert hours for a single day |
| `GET` | `/canteens/{canteen_id}/dashboard` | Owner dashboard metrics, alerts & category breakdown |

### Food Catalog & Categories
| Method | Endpoint | Description |
|---|---|---|
| `GET` / `POST` | `/categories` | List or create categories |
| `GET` / `PATCH` / `DELETE` | `/categories/{category_id}` | Manage category (`409` if referenced by food items) |
| `GET` | `/foods` | Filter by `campus_id`, `canteen_id`, `category_id`, `is_vegetarian`, `stock_status`, `in_stock_only`, `orderable_only`, `search`, `min_price`, `max_price` |
| `POST` | `/foods` | Create food item + initial inventory row atomically |
| `GET` / `PATCH` / `DELETE` | `/foods/{food_id}` | Read, update, or delete food item (cascades inventory) |
| `GET` | `/foods/{food_id}/availability` | Real-time availability check computed strictly from PostgreSQL |
| `PATCH` | `/foods/{food_id}/availability` | Toggle owner `is_available` flag |

### Inventory & Concurrency-Safe Stock Management
| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/inventory` | List stock (filter `campus_id`, `canteen_id`, `stock_status`, `low_stock_only`, `out_of_stock_only`) |
| `GET` | `/inventory/alerts` | List all `LOW_STOCK` and `OUT_OF_STOCK` items |
| `GET` | `/inventory/{food_id}` | Get stock snapshot for a food item |
| `PUT` | `/inventory/{food_id}` | Set exact quantity/threshold (optional `expected_version` optimistic locking) |
| `PATCH` | `/inventory/{food_id}/adjust` | Atomically add (`+`) or deduct (`-`) stock |
| `POST` | `/inventory/batch-deduct` | Order module contract: deadlock-safe atomic multi-item deduction |
| `POST` | `/inventory/batch-release` | Order module contract: atomic restock on order cancellation |

## Concurrency & Availability Guarantees

- **Server-derived availability**: `is_orderable` is computed strictly from PostgreSQL state (`campus.is_active AND canteen.is_active AND food_item.is_available AND inventory.quantity_available > 0` and, when enabled, live opening hours in `CAMPUS_TIMEZONE`). For example, `FOOD004` (Chicken Biryani) is seeded with `is_available: true` and `quantity_available: 0`, so the API returns `is_orderable: false` with `availability_reason: "OUT_OF_STOCK"`.
- **No overselling**: Inventory writes acquire row-level locks (`SELECT ... FOR UPDATE` on PostgreSQL) and execute conditional atomic SQL updates (`WHERE version = :v AND quantity_available >= :qty`) backed by database `CHECK (quantity_available >= 0)`.
- **Deadlock avoidance**: Multi-item batch operations lock rows in sorted `food_id` order and roll back the entire transaction if any item fails.

---

# CampusEats AI — Authentication Module

Modular authentication, session validation, user profile management, and role-based access control (RBAC) service built with **Python**, **FastAPI**, **Supabase Auth**, and **PostgreSQL**.

> **Collaboration Notice:** This module lives inside `backend/` on branch `feature/authentication`. Existing root repository files (`../README.md`, `../Member-2`–`../member-5`) are intentionally left untouched to avoid merge conflicts with other team members.

---

## Features

- **Student Registration** with configurable college email domain validation (`ALLOWED_EMAIL_DOMAINS`).
- **College Email Verification** (Supabase verification flow + resend endpoint).
- **Login, Logout & Token Refresh** via Supabase Auth.
- **Password Recovery & Reset** with anti-enumeration behavior on forgot-password.
- **Session Validation & Secure JWT Verification** supporting HS256 secret or asymmetric JWKS (`RS256` / `ES256`), checking signature, expiry, issuer, audience, and required claims.
- **User Profile Retrieval & Updates** (`GET /users/me`, `PATCH /users/me`) with privilege-escalation protection.
- **Role-Based Access Control (RBAC)** for:
  - `student`
  - `canteen_staff`
  - `canteen_owner`
  - `super_admin`
- **Provisional PostgreSQL Integration** with configurable schema/table/column mappings and **zero** destructive DDL/migrations against shared tables.
- **Comprehensive Unit Test Suite** with Pytest and mocked Supabase/PostgreSQL adapters.

---

## Project Structure

```text
backend/
├── .env.example
├── .gitignore
├── pyproject.toml
├── requirements.txt
├── README.md
├── app/
│   ├── __init__.py
│   ├── main.py
│   ├── auth/
│   │   ├── __init__.py
│   │   ├── router.py
│   │   ├── schemas.py
│   │   └── service.py
│   ├── users/
│   │   ├── __init__.py
│   │   ├── repository.py
│   │   ├── router.py
│   │   ├── schemas.py
│   │   └── service.py
│   ├── core/
│   │   ├── __init__.py
│   │   ├── config.py
│   │   ├── dependencies.py
│   │   ├── exceptions.py
│   │   ├── roles.py
│   │   └── security.py
│   └── database/
│       ├── __init__.py
│       ├── postgres.py
│       └── supabase.py
├── docs/
│   ├── authentication.md
│   ├── api_reference.md
│   └── integration_notes.md
└── tests/
    ├── __init__.py
    ├── conftest.py
    ├── test_jwt.py
    ├── test_login_logout.py
    ├── test_password.py
    ├── test_rbac_and_users.py
    └── test_registration.py
```

---

## Quick Start

### 1. Create a virtual environment and install dependencies

```powershell
cd Eat-Now/backend
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 2. Configure environment variables

```powershell
Copy-Item .env.example .env
# Edit .env with your Supabase project credentials and PostgreSQL DATABASE_URL
```

### 3. Run the development server

```powershell
uvicorn app.main:app --reload --port 8000
```

Interactive OpenAPI docs will be available at:
- Swagger UI: `http://localhost:8000/docs`
- ReDoc: `http://localhost:8000/redoc`

### 4. Run unit tests

```powershell
pytest -v
```

> Unit tests mock Supabase Auth and PostgreSQL completely and do **not** require live credentials.

---

## Documentation

- [Authentication Architecture](docs/authentication.md)
- [API Reference](docs/api_reference.md)
- [Integration Notes for Other Modules](docs/integration_notes.md)
