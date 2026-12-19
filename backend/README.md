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
