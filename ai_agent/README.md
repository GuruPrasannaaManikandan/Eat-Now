# CampusEats AI — Claude-Powered Agent Module

Conversational agent module for **Eat-Now (CampusEats AI)** built with **FastAPI** and the **Anthropic Messages API**.

> **Security invariant:** Claude never connects to PostgreSQL directly and never bypasses backend authorization. Every tool call executes through `BackendClient` with the student's forwarded JWT Bearer token. Order creation and payments **always** require explicit student confirmation.

## Module File Tree

```text
ai_agent/
├── __init__.py            # Exports CampusEatsAgent and FastAPI router
├── config.py              # Pydantic settings (CAMPUS_AGENT_* env vars)
├── schemas.py             # Request/response models, AuthContext, PendingConfirmation
├── auth.py                # JWT Bearer verification & AuthContext dependency
├── backend_client.py      # Async REST client for Member 3 (Catalog) & Member 4 (Orders)
├── tools.py               # 7 Anthropic tool definitions + ToolExecutor
├── conversation.py        # Per-user TTL conversation history store (Redis-ready)
├── confirmation.py        # Short-lived explicit order confirmation store
├── agent.py               # Claude tool-use orchestration loop & confirmation resolver
├── router.py              # FastAPI APIRouter (/api/v1/agent/*)
├── main.py                # Standalone FastAPI entrypoint
├── requirements.txt       # Module dependencies
├── .env.example           # Example environment variables
├── README.md              # Documentation
└── tests/
    ├── test_tools.py
    ├── test_confirmation.py
    └── test_api.py
```

## Shared Integration Contracts

| Service | Default Env URL | Used For |
| --- | --- | --- |
| **Member 2 (Auth)** | `CAMPUS_AGENT_AUTH_SERVICE_URL` (`http://localhost:8001`) | JWT issuing/verification (`sub`, `email`, `role`, `campus_id`) |
| **Member 3 (Catalog & Inventory)** | `CAMPUS_AGENT_CATALOG_SERVICE_URL` (`http://localhost:8002`) | `search_food`, `check_availability`, `find_canteens`, `get_menu` |
| **Member 4 (Cart & Orders)** | `CAMPUS_AGENT_ORDER_SERVICE_URL` (`http://localhost:8003`) | `add_to_cart`, `get_cart`, `get_order_status`, `create_order` |

## API Endpoints

| Method | Path | Auth | Description |
| --- | --- | --- | --- |
| `GET` | `/api/v1/agent/health` | Public | Liveness check |
| `GET` | `/api/v1/agent/tools` | Public | Lists the 7 Anthropic tool JSON schemas |
| `POST` | `/api/v1/agent/chat` | Bearer JWT | Send a natural-language message to Claude |
| `POST` | `/api/v1/agent/confirm` | Bearer JWT | Explicitly approve (`approved: true`) or cancel a pending order |
| `GET` | `/api/v1/agent/conversations/{conversation_id}` | Bearer JWT | Fetch conversation history (scoped to owning user) |
| `DELETE` | `/api/v1/agent/conversations/{conversation_id}` | Bearer JWT | Delete conversation history (scoped to owning user) |

## Tool Schemas (7 Required Tools)

1. **`search_food`** — `query` (required), `campus_id`, `canteen_id`, `category`, `max_price`, `vegetarian_only`, `limit`
2. **`check_availability`** — `item_ids` (required `string[]`), `canteen_id`
3. **`find_canteens`** — `campus_id`, `open_now`, `query`
4. **`get_menu`** — `canteen_id` (required), `category`, `available_only`
5. **`add_to_cart`** — `item_id` (required), `canteen_id` (required), `quantity`, `notes`
6. **`get_order_status`** — `order_id` (required)
7. **`create_order`** — `canteen_id` (required), `pickup_time`, `payment_method` (`campus_wallet` | `upi` | `card` | `cash_on_pickup`). **Always returns `confirmation_required`.**

## Key Architectural Details

- **Authentication Context (`auth.py`)**: Extracts `AuthContext` from the `Authorization: Bearer <jwt>` header and forwards the raw token to downstream services. Claude never sees JWT secrets or DB credentials.
- **Conversation History (`conversation.py`)**: Scoped by `(user_id, conversation_id)` with configurable TTL and sliding message cap. Cross-user access raises `PermissionError` → HTTP `403`.
- **Confirmation Workflow (`confirmation.py`)**: Calling `create_order` from Claude never hits `POST /api/v1/orders`. It stores a single-use, expiring `PendingConfirmation` bound to `(user_id, conversation_id)`. Only `POST /api/v1/agent/confirm` with `approved: true` executes the backend order call.
- **Error Handling**: Missing tool arguments, unknown tools, HTTP 4xx/5xx from backend services, timeouts (`504`), and unreachable services (`502`) are returned to Claude as structured `tool_result` objects with `is_error: true` so the agent can respond gracefully.

## Running Locally & Tests

```bash
cd ai_agent
pip install -r requirements.txt
cp .env.example .env  # set CAMPUS_AGENT_ANTHROPIC_API_KEY
uvicorn ai_agent.main:app --reload --port 8004
```

Run tests from the repository root:

```bash
pytest ai_agent/tests -v
```
