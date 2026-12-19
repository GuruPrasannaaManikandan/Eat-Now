"""Pydantic schemas and shared integration contracts for CampusEats AI Agent."""

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional
from pydantic import BaseModel, Field


class UserRole(str, Enum):
    STUDENT = "student"
    CANTEEN_STAFF = "canteen_staff"
    CANTEEN_OWNER = "canteen_owner"
    SUPER_ADMIN = "super_admin"


class AuthContext(BaseModel):
    """Authenticated user context extracted from Member 2 JWT.

    Forwarded to backend services via Bearer token. Never bypassed by Claude.
    """

    user_id: str
    email: str
    role: UserRole = UserRole.STUDENT
    campus_id: Optional[str] = None
    access_token: str = Field(..., repr=False)


class ChatMessage(BaseModel):
    role: str = Field(..., pattern="^(user|assistant)$")
    content: Any
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class AgentChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    conversation_id: Optional[str] = Field(
        default=None,
        description="Existing conversation ID to continue multi-turn context",
    )
    campus_id: Optional[str] = Field(
        default=None,
        description="Optional campus filter overriding user's default campus",
    )


class ToolCallTrace(BaseModel):
    tool_name: str
    tool_input: dict[str, Any]
    status: str  # "ok" | "error" | "confirmation_required"
    error: Optional[str] = None


class PendingConfirmation(BaseModel):
    """Represents an order or payment action awaiting explicit student approval."""

    confirmation_id: str
    user_id: str
    conversation_id: str
    action: str = "create_order"
    canteen_id: str
    pickup_time: Optional[str] = None
    payment_method: str = "campus_wallet"
    summary: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    expires_at: datetime


class AgentChatResponse(BaseModel):
    conversation_id: str
    reply: str
    tool_calls: list[ToolCallTrace] = Field(default_factory=list)
    pending_confirmation: Optional[PendingConfirmation] = None


class ConfirmationDecisionRequest(BaseModel):
    confirmation_id: str
    conversation_id: str
    approved: bool = Field(
        ...,
        description="Must be true to explicitly authorize order creation / payment",
    )


class ConfirmationDecisionResponse(BaseModel):
    confirmation_id: str
    status: str  # "confirmed" | "cancelled" | "expired"
    order: Optional[dict[str, Any]] = None
    message: str


class ConversationHistoryResponse(BaseModel):
    conversation_id: str
    messages: list[ChatMessage]
    message_count: int


class ErrorResponse(BaseModel):
    error: str
    detail: Optional[str] = None
    request_id: Optional[str] = None
