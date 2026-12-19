# API Reference — Authentication Module

Base URL (default): `http://localhost:8000`
API Prefix: `/api/v1`

All errors follow a consistent envelope:

```json
{
  "error": {
    "code": "invalid_email_domain",
    "message": "Registration is restricted to approved college email domains (university.edu, campus.edu, college.ac.in)."
  }
}
```

---

## Health

### `GET /health`
Check service health.

**Response (`200 OK`)**
```json
{ "status": "ok", "service": "authentication" }
```

---

## Authentication Endpoints (`/api/v1/auth`)

### `POST /api/v1/auth/register`
Register a new student account restricted to configured college email domains.

**Request Body**
```json
{
  "email": "alice@university.edu",
  "password": "StrongPassword123!",
  "full_name": "Alice Kumar",
  "student_id": "CS2026001",
  "phone": "+919876543210",
  "department": "Computer Science"
}
```

**Response (`201 Created`)**
```json
{
  "message": "Registration successful. Please verify your college email address before logging in.",
  "user_id": "uuid",
  "email": "alice@university.edu",
  "role": "student",
  "email_verification_required": true,
  "email_verified": false,
  "access_token": null,
  "refresh_token": null
}
```

**Common Errors:** `409 Conflict` (`email_already_registered`), `422 Unprocessable Entity` (`invalid_email_domain`).

---

### `POST /api/v1/auth/verify-email/resend`
Resend the college email verification link.

**Request Body**
```json
{ "email": "alice@university.edu" }
```

**Response (`200 OK`)**
```json
{ "message": "If an unverified account exists for this email, a verification link has been sent." }
```

---

### `POST /api/v1/auth/login`
Authenticate with email and password.

**Request Body**
```json
{
  "email": "alice@university.edu",
  "password": "StrongPassword123!"
}
```

**Response (`200 OK`)**
```json
{
  "access_token": "<jwt>",
  "refresh_token": "<refresh_token>",
  "token_type": "bearer",
  "expires_in": 3600,
  "user": {
    "id": "uuid",
    "email": "alice@university.edu",
    "role": "student",
    "full_name": "Alice Kumar",
    "email_verified": true,
    "is_active": true,
    "session_id": null
  }
}
```

**Common Errors:** `401 Unauthorized` (`invalid_credentials`), `403 Forbidden` (`email_not_verified`, `account_inactive`).

---

### `POST /api/v1/auth/refresh`
Exchange a refresh token for a new session bundle.

**Request Body**
```json
{ "refresh_token": "<refresh_token>" }
```

**Response (`200 OK`)**: Same shape as `/login`.

---

### `POST /api/v1/auth/logout`
Log out the current session. **Requires:** `Authorization: Bearer <access_token>`.

**Response (`200 OK`)**
```json
{ "message": "Successfully logged out." }
```

---

### `POST /api/v1/auth/forgot-password`
Send a password recovery email (non-enumerating).

**Request Body**
```json
{ "email": "alice@university.edu" }
```

**Response (`200 OK`)**
```json
{ "message": "If an account exists for this email, a password reset link has been sent." }
```

---

### `POST /api/v1/auth/reset-password`
Update password using a valid recovery/access Bearer token. **Requires:** `Authorization: Bearer <recovery_or_access_token>`.

**Request Body**
```json
{ "new_password": "NewStrongPassword456!" }
```

**Response (`200 OK`)**
```json
{ "message": "Password has been reset successfully." }
```

---

### `GET /api/v1/auth/session`
Cryptographically verify the Bearer JWT and return resolved session info. **Requires:** `Authorization: Bearer <access_token>`.

**Response (`200 OK`)**
```json
{
  "valid": true,
  "user": {
    "id": "uuid",
    "email": "alice@university.edu",
    "role": "student",
    "full_name": "Alice Kumar",
    "email_verified": true,
    "is_active": true,
    "session_id": "sess-123"
  },
  "expires_at": 1735689600,
  "issued_at": 1735686000,
  "session_id": "sess-123"
}
```

---

## Users & RBAC Endpoints (`/api/v1/users`)

All endpoints require `Authorization: Bearer <access_token>`.

| Method | Path | Allowed Roles | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/users/me` | Any active verified user | Retrieve own profile |
| `PATCH` | `/api/v1/users/me` | Any active verified user | Update `full_name`, `student_id`, `phone`, `department` |
| `GET` | `/api/v1/users` | `canteen_owner`, `super_admin` | List user profiles (`limit`, `offset`) |
| `GET` | `/api/v1/users/{user_id}` | `canteen_staff`, `canteen_owner`, `super_admin` | Retrieve user profile by ID |
| `PATCH` | `/api/v1/users/{user_id}/role` | `super_admin` | Update a user's RBAC role |
