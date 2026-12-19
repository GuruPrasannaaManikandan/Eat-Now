# Integration Notes for CampusEats AI Modules

This document explains how other team members' modules (Food Catalog, Cart & Orders, AI Agent, Analytics, Admin) can integrate with the Authentication Module **without tight coupling**.

---

## 1. Reusable FastAPI Dependencies

Import dependencies directly from `app.core.dependencies` and roles from `app.core.roles`:

```python
from typing import Annotated
from fastapi import APIRouter, Depends

from app.core.dependencies import (
    get_current_active_user,
    require_min_role,
    require_roles,
)
from app.core.roles import UserRole
from app.users.schemas import AuthenticatedUser

router = APIRouter(prefix="/orders", tags=["Orders"])


@router.post("")
def create_order(
    current_user: Annotated[AuthenticatedUser, Depends(get_current_active_user)],
):
    # Accessible to any active, email-verified user
    return {"ordered_by": current_user.id, "role": current_user.role.value}


@router.patch("/{order_id}/status")
def update_order_status(
    order_id: str,
    staff: Annotated[
        AuthenticatedUser,
        Depends(require_roles(UserRole.CANTEEN_STAFF, UserRole.CANTEEN_OWNER, UserRole.SUPER_ADMIN)),
    ],
):
    # Restricted to canteen staff, owners, and super admins
    return {"order_id": order_id, "updated_by": staff.id}


@router.get("/admin/summary")
def admin_summary(
    owner: Annotated[AuthenticatedUser, Depends(require_min_role(UserRole.CANTEEN_OWNER))],
):
    # Accessible to canteen_owner and super_admin (hierarchy rank >= 30)
    return {"viewer": owner.id}
```

### Canonical Identity Interface: `AuthenticatedUser`

| Field | Type | Description |
| :--- | :--- | :--- |
| `id` | `str` | Supabase Auth user UUID (`sub` claim) |
| `email` | `EmailStr \| None` | User email address |
| `role` | `UserRole` | `student`, `canteen_staff`, `canteen_owner`, or `super_admin` |
| `full_name` | `str \| None` | Display name |
| `email_verified` | `bool` | Whether the college email has been verified |
| `is_active` | `bool` | Account activation status |
| `session_id` | `str \| None` | Session identifier from JWT (if present) |

---

## 2. Provisional Database Contract & Assumptions

Because the integration lead has not yet finalized the shared PostgreSQL schema, **no migrations or DDL statements are included** in this module. All table and column names are configurable via environment variables.

Default provisional assumptions:

| Setting | Provisional Default | Purpose |
| :--- | :--- | :--- |
| `DB_SCHEMA` | `public` | PostgreSQL schema |
| `DB_PROFILES_TABLE` | `user_profiles` | User profile table |
| `DB_USER_ID_COLUMN` | `id` | Primary key matching Supabase `auth.users.id` |
| `DB_EMAIL_COLUMN` | `email` | User email |
| `DB_FULL_NAME_COLUMN` | `full_name` | Full display name |
| `DB_ROLE_COLUMN` | `role` | Role string column (`student`, `canteen_staff`, `canteen_owner`, `super_admin`) |
| `DB_STUDENT_ID_COLUMN` | `student_id` | Optional college roll/student ID |
| `DB_PHONE_COLUMN` | `phone` | Optional phone number |
| `DB_DEPARTMENT_COLUMN` | `department` | Optional academic department |
| `DB_IS_ACTIVE_COLUMN` | `is_active` | Account status boolean |
| `DB_EMAIL_VERIFIED_COLUMN` | `email_verified` | Verification status boolean |
| `DB_CREATED_AT_COLUMN` | `created_at` | Creation timestamp |
| `DB_UPDATED_AT_COLUMN` | `updated_at` | Last update timestamp |
| `DB_ROLES_TABLE` | *(empty)* | Optional separate `(user_id, role_name)` mapping table |

### When the Shared Schema Is Finalized

1. Update the `DB_*` values in `.env` (no code changes needed if column semantics match).
2. If the final schema uses a separate user-roles table, set `DB_ROLES_TABLE`, `DB_ROLES_USER_ID_COLUMN`, and `DB_ROLES_NAME_COLUMN`.
3. If your team manages roles via Supabase Custom Claims / Edge Functions, `JWTVerifier` already reads `app_metadata.role` (and `user_role`) automatically.

---

## 3. Standalone vs. Mounted Deployment

- **Standalone service**: Run `uvicorn app.main:app` and validate tokens via `GET /api/v1/auth/session`.
- **Mounted into a unified FastAPI app**: Include `app.auth.router.router` and `app.users.router.router` under your shared `/api/v1` prefix, and call `register_exception_handlers(app)` from `app.core.exceptions`.

---

## 4. Assumptions & Open Questions for Integration Lead

1. **Primary key type**: `user_id` is handled as `str` (compatible with Supabase UUIDs).
2. **Email verification enforcement**: Controlled via `REQUIRE_EMAIL_VERIFICATION` (default `true`).
3. **Allowed college email domains**: Controlled via `ALLOWED_EMAIL_DOMAINS` (placeholder defaults: `university.edu,campus.edu,college.ac.in`). Replace with the actual institution domain(s).
4. **JWT signing algorithm**: Defaults to `HS256` with `SUPABASE_JWT_SECRET`. Set `SUPABASE_JWT_ALGORITHMS=RS256` (or `ES256`) and `SUPABASE_JWKS_URL` if your Supabase project uses asymmetric signing keys.
5. **Graceful DB fallback**: When PostgreSQL is unreachable or `DATABASE_URL` is unset, JWT verification and `AuthenticatedUser` resolution still work from verified JWT claims.
