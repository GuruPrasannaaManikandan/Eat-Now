# Authentication Architecture

## Overview

The CampusEats AI Authentication Module separates identity concerns cleanly across four packages:

- **`app/core/`**: Configuration (`Settings`), role hierarchy (`UserRole`), JWT verification (`JWTVerifier`), college email domain validation, typed exceptions, and reusable FastAPI dependencies.
- **`app/database/`**: Lazy, mockable adapters for **Supabase Auth** (`SupabaseClientAdapter`) and **PostgreSQL** (`PostgresDatabase`). Neither adapter performs DDL or creates tables.
- **`app/auth/`**: REST endpoints and orchestration logic for registration, verification email resend, login, token refresh, logout, password recovery, password reset, and session validation.
- **`app/users/`**: User profile repository (configurable provisional table/column mappings), profile service, and RBAC-protected user endpoints.

---

## Authentication Flows

### 1. Student Registration & College Email Verification

1. Client calls `POST /api/v1/auth/register` with college email, password, full name, and optional `student_id`, `phone`, `department`.
2. `validate_college_email_or_raise()` checks the email domain against `ALLOWED_EMAIL_DOMAINS` (exact match or subdomain match) when `ENFORCE_ALLOWED_EMAIL_DOMAINS=true`.
3. `SupabaseClientAdapter.sign_up()` creates the auth user in Supabase and triggers email verification using `EMAIL_REDIRECT_URL`.
4. If PostgreSQL is configured (`DB_USE_POSTGRES=true` and `DATABASE_URL` set), `AuthService._safe_sync_profile()` upserts the provisional profile row with default role `student`.
5. If email confirmation is pending and `REQUIRE_EMAIL_VERIFICATION=true`, the response marks `email_verification_required: true`.

### 2. Login, Refresh & Logout

- **Login** (`POST /api/v1/auth/login`): Authenticates with Supabase Auth, blocks inactive or unverified users (when enforced), and returns `access_token`, `refresh_token`, `expires_in`, and the resolved `AuthenticatedUser`.
- **Refresh** (`POST /api/v1/auth/refresh`): Exchanges a valid `refresh_token` for a fresh session bundle.
- **Logout** (`POST /api/v1/auth/logout`): Cryptographically verifies the Bearer token and invokes Supabase `sign_out()` on an isolated client.

### 3. Secure JWT Verification

`JWTVerifier` validates incoming Bearer tokens using `PyJWT`:
- Supports symmetric **HS256** (`SUPABASE_JWT_SECRET`) or asymmetric **JWKS** (`RS256` / `ES256` via `SUPABASE_JWKS_URL` or derived from `SUPABASE_URL`).
- Requires `sub` and `exp` claims.
- Validates `aud` (`SUPABASE_JWT_AUDIENCE`) and `iss` (`SUPABASE_JWT_ISSUER` or `{SUPABASE_URL}/auth/v1`).
- Applies configurable clock-skew leeway (`JWT_LEEWAY_SECONDS`).
- Resolves role from server-controlled `app_metadata.role` (or `user_role`), **never** from user-editable `user_metadata`.

### 4. Password Recovery & Reset

- **Forgot password** (`POST /api/v1/auth/forgot-password`): Triggers Supabase recovery email with `PASSWORD_RESET_REDIRECT_URL`. Always returns a generic `200 OK` message to prevent account enumeration.
- **Reset password** (`POST /api/v1/auth/reset-password`): Requires a valid Bearer recovery/access JWT and calls `update_user({"password": new_password})` on an isolated client.

### 5. Role-Based Access Control (RBAC)

| Role | Hierarchy Rank | Typical Access |
| :--- | :---: | :--- |
| `student` | 10 | Register, manage own profile, browse catalog, place orders |
| `canteen_staff` | 20 | Student access + view user profiles by ID, fulfill orders |
| `canteen_owner` | 30 | Staff access + list users, manage canteen menu/operations |
| `super_admin` | 100 | Full platform access + assign/modify user roles |

---

## Security Practices

- No secrets or `.env` files are committed to Git (`.env.example` documents placeholders only).
- Self-service profile updates (`PATCH /users/me`) explicitly exclude `role`, `is_active`, and `email_verified` to prevent privilege escalation.
- Only `super_admin` can modify user roles via `PATCH /users/{user_id}/role`.
- PostgreSQL queries use `psycopg.sql.Identifier` for configurable table/column names and parameterized `%s` placeholders for all values.
