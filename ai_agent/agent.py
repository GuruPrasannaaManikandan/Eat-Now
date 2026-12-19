"""Claude-powered orchestration loop for CampusEats AI Agent."""

import json
from typing import Any, Optional
import anthropic

from .backend_client import BackendAPIError, BackendClient
from .config import Settings
from .confirmation import ConfirmationStore
from .conversation import ConversationStore
from .schemas import (
    AgentChatResponse,
    AuthContext,
    ConfirmationDecisionResponse,
    PendingConfirmation,
    ToolCallTrace,
)
from .tools import TOOL_DEFINITIONS, ToolExecutor

SYSTEM_PROMPT = """You are CampusEats AI, the friendly campus food assistant for Eat-Now.

Responsibilities:
- Help students search for food, discover open canteens, browse menus, and get personalized recommendations.
- Always check live availability via `check_availability` before promising scarce items or adding them to cart.
- Help students add items to their cart via `add_to_cart` and check live order progress via `get_order_status`.
- Initiate order placement via `create_order` only when the student asks to place an order.

Strict Security & Policy Rules:
1. You have NO direct access to PostgreSQL or any database. Use only the provided tools.
2. All tool calls run under the authenticated student's token. Never try to access another student's data or bypass authorization.
3. NEVER claim an order has been placed or paid for when `create_order` returns `confirmation_required`. Instead, clearly summarize the canteen, items/cart, pickup time, payment method, and ask the student to explicitly confirm using the confirmation button/endpoint.
4. Keep responses concise, helpful, and grounded strictly in tool outputs. If a tool returns an error, explain it clearly and suggest a safe next step.
"""


class CampusEatsAgent:
    """High-level agent service wrapping Anthropic Messages API + tool loop."""

    def __init__(
        self,
        settings: Settings,
        backend_client: BackendClient,
        conversation_store: ConversationStore,
        confirmation_store: ConfirmationStore,
        anthropic_client: Optional[Any] = None,
    ):
        self.settings = settings
        self.backend_client = backend_client
        self.conversation_store = conversation_store
        self.confirmation_store = confirmation_store
        self.tool_executor = ToolExecutor(backend_client, confirmation_store)
        self._anthropic = anthropic_client or anthropic.AsyncAnthropic(
            api_key=settings.anthropic_api_key or "missing-key"
        )

    async def chat(
        self,
        auth: AuthContext,
        message: str,
        conversation_id: Optional[str] = None,
        campus_id: Optional[str] = None,
    ) -> AgentChatResponse:
        conv_id = self.conversation_store.get_or_create(auth.user_id, conversation_id)
        self.conversation_store.append(auth.user_id, conv_id, "user", message)

        history = self.conversation_store.get_messages(auth.user_id, conv_id)
        anthropic_messages: list[dict[str, Any]] = [
            {"role": m.role, "content": m.content} for m in history
        ]

        traces: list[ToolCallTrace] = []
        pending_confirmation: Optional[PendingConfirmation] = None
        final_reply = "I could not complete your request right now. Please try again."

        for _ in range(self.settings.max_tool_iterations):
            response = await self._anthropic.messages.create(
                model=self.settings.anthropic_model,
                max_tokens=self.settings.max_tokens,
                system=SYSTEM_PROMPT,
                tools=TOOL_DEFINITIONS,
                messages=anthropic_messages,
            )

            content_blocks = response.content
            serialized_assistant_blocks = [
                block.model_dump() if hasattr(block, "model_dump") else dict(block)
                for block in content_blocks
            ]
            anthropic_messages.append(
                {"role": "assistant", "content": serialized_assistant_blocks}
            )

            if response.stop_reason != "tool_use":
                text_parts = [
                    getattr(block, "text", block.get("text", "") if isinstance(block, dict) else "")
                    for block in content_blocks
                    if (getattr(block, "type", None) or (block.get("type") if isinstance(block, dict) else None)) == "text"
                ]
                final_reply = "\n".join(part for part in text_parts if part).strip() or final_reply
                self.conversation_store.append(auth.user_id, conv_id, "assistant", final_reply)
                return AgentChatResponse(
                    conversation_id=conv_id,
                    reply=final_reply,
                    tool_calls=traces,
                    pending_confirmation=pending_confirmation,
                )

            tool_results_content: list[dict[str, Any]] = []
            for block in content_blocks:
                block_type = getattr(block, "type", None) or (block.get("type") if isinstance(block, dict) else None)
                if block_type != "tool_use":
                    continue
                tool_id = getattr(block, "id", None) or block["id"]
                tool_name = getattr(block, "name", None) or block["name"]
                tool_input = getattr(block, "input", None)
                if tool_input is None:
                    tool_input = block.get("input", {})

                result = await self.tool_executor.execute(
                    tool_name=tool_name,
                    tool_input=tool_input,
                    auth=auth,
                    conversation_id=conv_id,
                    campus_id_override=campus_id,
                )
                traces.append(
                    ToolCallTrace(
                        tool_name=tool_name,
                        tool_input=tool_input,
                        status=result.status,
                        error=result.error,
                    )
                )
                if result.pending_confirmation is not None:
                    pending_confirmation = result.pending_confirmation

                tool_results_content.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": tool_id,
                        "content": json.dumps(result.payload, default=str),
                        "is_error": result.status == "error",
                    }
                )

            anthropic_messages.append({"role": "user", "content": tool_results_content})

        self.conversation_store.append(auth.user_id, conv_id, "assistant", final_reply)
        return AgentChatResponse(
            conversation_id=conv_id,
            reply=(
                "I reached the maximum number of steps for this request. "
                "Please rephrase or break your request into smaller steps."
            ),
            tool_calls=traces,
            pending_confirmation=pending_confirmation,
        )

    async def resolve_confirmation(
        self,
        auth: AuthContext,
        confirmation_id: str,
        conversation_id: str,
        approved: bool,
    ) -> ConfirmationDecisionResponse:
        pending, status = self.confirmation_store.pop_valid(
            confirmation_id=confirmation_id,
            user_id=auth.user_id,
            conversation_id=conversation_id,
        )
        if status == "expired":
            return ConfirmationDecisionResponse(
                confirmation_id=confirmation_id,
                status="expired",
                message="Confirmation expired. Please ask to place the order again.",
            )
        if status != "ok" or pending is None:
            return ConfirmationDecisionResponse(
                confirmation_id=confirmation_id,
                status="not_found",
                message="Pending confirmation not found for this user and conversation.",
            )

        if not approved:
            msg = "Order cancelled as requested. Your cart was not charged."
            self.conversation_store.append(auth.user_id, conversation_id, "assistant", msg)
            return ConfirmationDecisionResponse(
                confirmation_id=confirmation_id,
                status="cancelled",
                message=msg,
            )

        try:
            order = await self.backend_client.create_order(
                auth=auth,
                canteen_id=pending.canteen_id,
                pickup_time=pending.pickup_time,
                payment_method=pending.payment_method,
                confirmation_id=confirmation_id,
            )
        except BackendAPIError as exc:
            return ConfirmationDecisionResponse(
                confirmation_id=confirmation_id,
                status="error",
                message=f"Could not place order: {exc.message}",
            )

        msg = f"Order confirmed and placed at canteen {pending.canteen_id}."
        self.conversation_store.append(auth.user_id, conversation_id, "assistant", msg)
        return ConfirmationDecisionResponse(
            confirmation_id=confirmation_id,
            status="confirmed",
            order=order if isinstance(order, dict) else {"result": order},
            message=msg,
        )
