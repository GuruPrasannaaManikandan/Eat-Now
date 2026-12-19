"""Anthropic tool definitions and safe executor for CampusEats AI Agent.

Required tools:
- search_food
- check_availability
- find_canteens
- get_menu
- add_to_cart
- get_order_status
- create_order (ALWAYS requires explicit student confirmation before execution)
"""

from typing import Any, Optional

from .backend_client import BackendAPIError, BackendClient
from .confirmation import ConfirmationStore
from .schemas import AuthContext, PendingConfirmation

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "search_food",
        "description": (
            "Search for food items across campus canteens using natural language keywords, "
            "optional category, dietary preference, price ceiling, or canteen filter."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Food keyword or phrase, e.g. 'spicy paneer wrap' or 'cold coffee'.",
                },
                "campus_id": {
                    "type": "string",
                    "description": "Optional campus ID filter. Defaults to the student's campus.",
                },
                "canteen_id": {
                    "type": "string",
                    "description": "Optional canteen ID to restrict search results.",
                },
                "category": {
                    "type": "string",
                    "description": "Optional food category, e.g. 'breakfast', 'snacks', 'beverages', 'meals'.",
                },
                "max_price": {
                    "type": "number",
                    "description": "Maximum price in INR.",
                    "minimum": 0,
                },
                "vegetarian_only": {
                    "type": "boolean",
                    "description": "If true, return only vegetarian items.",
                },
                "limit": {
                    "type": "integer",
                    "description": "Maximum number of results to return (1-25).",
                    "minimum": 1,
                    "maximum": 25,
                    "default": 10,
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "check_availability",
        "description": (
            "Check live PostgreSQL-backed stock and availability for one or more food item IDs "
            "via the catalog & inventory service. Always call before recommending scarce items or ordering."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "item_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                    "description": "List of food item IDs to verify live availability for.",
                },
                "canteen_id": {
                    "type": "string",
                    "description": "Optional canteen ID to scope availability check.",
                },
            },
            "required": ["item_ids"],
        },
    },
    {
        "name": "find_canteens",
        "description": (
            "Discover canteens on campus, optionally filtering by open status or keyword."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "campus_id": {
                    "type": "string",
                    "description": "Optional campus ID filter. Defaults to the student's campus.",
                },
                "open_now": {
                    "type": "boolean",
                    "description": "If true, return only canteens that are currently open.",
                },
                "query": {
                    "type": "string",
                    "description": "Optional name or building keyword, e.g. 'North Block'.",
                },
            },
            "required": [],
        },
    },
    {
        "name": "get_menu",
        "description": "Retrieve the menu for a specific canteen, optionally filtered by category.",
        "input_schema": {
            "type": "object",
            "properties": {
                "canteen_id": {
                    "type": "string",
                    "description": "Unique identifier of the canteen.",
                },
                "category": {
                    "type": "string",
                    "description": "Optional category filter.",
                },
                "available_only": {
                    "type": "boolean",
                    "description": "If true, return only currently available items.",
                    "default": True,
                },
            },
            "required": ["canteen_id"],
        },
    },
    {
        "name": "add_to_cart",
        "description": "Add a food item to the authenticated student's shopping cart.",
        "input_schema": {
            "type": "object",
            "properties": {
                "item_id": {
                    "type": "string",
                    "description": "Food item ID to add.",
                },
                "canteen_id": {
                    "type": "string",
                    "description": "Canteen ID serving this item.",
                },
                "quantity": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 20,
                    "default": 1,
                    "description": "Quantity to add to cart.",
                },
                "notes": {
                    "type": "string",
                    "maxLength": 200,
                    "description": "Optional preparation note, e.g. 'less spicy'.",
                },
            },
            "required": ["item_id", "canteen_id"],
        },
    },
    {
        "name": "get_order_status",
        "description": (
            "Query the live status and tracking details of a student's order by order ID. "
            "Backend enforces that the student owns the order."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "order_id": {
                    "type": "string",
                    "description": "Unique identifier of the order.",
                },
            },
            "required": ["order_id"],
        },
    },
    {
        "name": "create_order",
        "description": (
            "Request placement of an order from the student's current cart. "
            "SECURITY RULE: This tool NEVER immediately places or charges an order. "
            "It creates a short-lived pending confirmation that the student must explicitly approve "
            "via the /api/v1/agent/confirm endpoint."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "canteen_id": {
                    "type": "string",
                    "description": "Pickup canteen ID for the order.",
                },
                "pickup_time": {
                    "type": "string",
                    "description": "Optional ISO-8601 pickup time requested by the student.",
                },
                "payment_method": {
                    "type": "string",
                    "enum": ["campus_wallet", "upi", "card", "cash_on_pickup"],
                    "default": "campus_wallet",
                    "description": "Payment method to use after confirmation.",
                },
            },
            "required": ["canteen_id"],
        },
    },
]


class ToolExecutionResult:
    def __init__(
        self,
        payload: dict[str, Any],
        status: str = "ok",
        error: Optional[str] = None,
        pending_confirmation: Optional[PendingConfirmation] = None,
    ):
        self.payload = payload
        self.status = status
        self.error = error
        self.pending_confirmation = pending_confirmation


class ToolExecutor:
    """Dispatches Claude tool_use blocks to backend services with strict auth & confirmation."""

    def __init__(
        self,
        backend_client: BackendClient,
        confirmation_store: ConfirmationStore,
    ):
        self.backend_client = backend_client
        self.confirmation_store = confirmation_store

    async def execute(
        self,
        tool_name: str,
        tool_input: dict[str, Any],
        auth: AuthContext,
        conversation_id: str,
        campus_id_override: Optional[str] = None,
    ) -> ToolExecutionResult:
        try:
            if tool_name == "search_food":
                data = await self.backend_client.search_food(
                    auth=auth,
                    query=tool_input["query"],
                    campus_id=tool_input.get("campus_id") or campus_id_override,
                    canteen_id=tool_input.get("canteen_id"),
                    category=tool_input.get("category"),
                    max_price=tool_input.get("max_price"),
                    vegetarian_only=tool_input.get("vegetarian_only"),
                    limit=int(tool_input.get("limit", 10)),
                )
                return ToolExecutionResult(payload={"results": data})

            if tool_name == "check_availability":
                data = await self.backend_client.check_availability(
                    auth=auth,
                    item_ids=list(tool_input["item_ids"]),
                    canteen_id=tool_input.get("canteen_id"),
                )
                return ToolExecutionResult(payload={"availability": data})

            if tool_name == "find_canteens":
                data = await self.backend_client.find_canteens(
                    auth=auth,
                    campus_id=tool_input.get("campus_id") or campus_id_override,
                    open_now=tool_input.get("open_now"),
                    query=tool_input.get("query"),
                )
                return ToolExecutionResult(payload={"canteens": data})

            if tool_name == "get_menu":
                data = await self.backend_client.get_menu(
                    auth=auth,
                    canteen_id=tool_input["canteen_id"],
                    category=tool_input.get("category"),
                    available_only=bool(tool_input.get("available_only", True)),
                )
                return ToolExecutionResult(payload={"menu": data})

            if tool_name == "add_to_cart":
                data = await self.backend_client.add_to_cart(
                    auth=auth,
                    item_id=tool_input["item_id"],
                    canteen_id=tool_input["canteen_id"],
                    quantity=int(tool_input.get("quantity", 1)),
                    notes=tool_input.get("notes"),
                )
                return ToolExecutionResult(payload={"cart": data})

            if tool_name == "get_order_status":
                data = await self.backend_client.get_order_status(
                    auth=auth,
                    order_id=tool_input["order_id"],
                )
                return ToolExecutionResult(payload={"order": data})

            if tool_name == "create_order":
                # Never execute order placement directly from the LLM loop.
                cart_summary: dict[str, Any] = {}
                try:
                    cart_summary = await self.backend_client.get_cart(auth)
                except BackendAPIError:
                    cart_summary = {"note": "Cart preview unavailable; verify before confirming."}

                pending = self.confirmation_store.create_pending(
                    user_id=auth.user_id,
                    conversation_id=conversation_id,
                    canteen_id=tool_input["canteen_id"],
                    pickup_time=tool_input.get("pickup_time"),
                    payment_method=tool_input.get("payment_method", "campus_wallet"),
                    summary=cart_summary if isinstance(cart_summary, dict) else {"cart": cart_summary},
                )
                return ToolExecutionResult(
                    payload={
                        "status": "confirmation_required",
                        "confirmation_id": pending.confirmation_id,
                        "canteen_id": pending.canteen_id,
                        "pickup_time": pending.pickup_time,
                        "payment_method": pending.payment_method,
                        "expires_at": pending.expires_at.isoformat(),
                        "cart_summary": pending.summary,
                        "message": (
                            "Order NOT placed yet. Ask the student to explicitly confirm "
                            "the canteen, pickup time, items, total, and payment method."
                        ),
                    },
                    status="confirmation_required",
                    pending_confirmation=pending,
                )

            return ToolExecutionResult(
                payload={"error": f"Unknown tool: {tool_name}"},
                status="error",
                error=f"Unknown tool: {tool_name}",
            )

        except KeyError as exc:
            msg = f"Missing required tool argument: {exc}"
            return ToolExecutionResult(payload={"error": msg}, status="error", error=msg)
        except BackendAPIError as exc:
            msg = f"{exc.message}"
            return ToolExecutionResult(
                payload={"error": msg, "status_code": exc.status_code, "detail": exc.detail},
                status="error",
                error=msg,
            )
