"""FastAPI router for the CampusEats AI Agent module."""

from functools import lru_cache
from fastapi import APIRouter, Depends, HTTPException, status

from .agent import CampusEatsAgent
from .auth import get_auth_context
from .backend_client import BackendClient
from .config import get_settings
from .confirmation import ConfirmationStore
from .conversation import ConversationStore
from .schemas import (
    AgentChatRequest,
    AgentChatResponse,
    AuthContext,
    ConfirmationDecisionRequest,
    ConfirmationDecisionResponse,
    ConversationHistoryResponse,
)
from .tools import TOOL_DEFINITIONS

router = APIRouter(prefix="/api/v1/agent", tags=["AI Agent"])


@lru_cache
def get_conversation_store() -> ConversationStore:
    settings = get_settings()
    return ConversationStore(
        max_messages=settings.conversation_max_messages,
        ttl_seconds=settings.conversation_ttl_seconds,
    )


@lru_cache
def get_confirmation_store() -> ConfirmationStore:
    settings = get_settings()
    return ConfirmationStore(ttl_seconds=settings.confirmation_ttl_seconds)


def get_agent(
    conversation_store: ConversationStore = Depends(get_conversation_store),
    confirmation_store: ConfirmationStore = Depends(get_confirmation_store),
) -> CampusEatsAgent:
    settings = get_settings()
    backend_client = BackendClient(settings)
    return CampusEatsAgent(
        settings=settings,
        backend_client=backend_client,
        conversation_store=conversation_store,
        confirmation_store=confirmation_store,
    )


@router.get("/health")
async def health_check() -> dict[str, str]:
    return {"status": "ok", "module": "ai_agent"}


@router.get("/tools")
async def list_tools() -> dict[str, object]:
    """Expose the exact Anthropic tool schemas registered with the agent."""
    return {"tools": TOOL_DEFINITIONS}


@router.post("/chat", response_model=AgentChatResponse)
async def chat_with_agent(
    request: AgentChatRequest,
    auth: AuthContext = Depends(get_auth_context),
    agent: CampusEatsAgent = Depends(get_agent),
) -> AgentChatResponse:
    try:
        return await agent.chat(
            auth=auth,
            message=request.message,
            conversation_id=request.conversation_id,
            campus_id=request.campus_id,
        )
    except PermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        ) from exc


@router.post("/confirm", response_model=ConfirmationDecisionResponse)
async def confirm_order_action(
    request: ConfirmationDecisionRequest,
    auth: AuthContext = Depends(get_auth_context),
    agent: CampusEatsAgent = Depends(get_agent),
) -> ConfirmationDecisionResponse:
    """Explicit student approval or cancellation endpoint for order placement."""
    return await agent.resolve_confirmation(
        auth=auth,
        confirmation_id=request.confirmation_id,
        conversation_id=request.conversation_id,
        approved=request.approved,
    )


@router.get("/conversations/{conversation_id}", response_model=ConversationHistoryResponse)
async def get_conversation(
    conversation_id: str,
    auth: AuthContext = Depends(get_auth_context),
    store: ConversationStore = Depends(get_conversation_store),
) -> ConversationHistoryResponse:
    try:
        messages = store.get_messages(auth.user_id, conversation_id)
    except PermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        ) from exc
    return ConversationHistoryResponse(
        conversation_id=conversation_id,
        messages=messages,
        message_count=len(messages),
    )


@router.delete("/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_conversation(
    conversation_id: str,
    auth: AuthContext = Depends(get_auth_context),
    store: ConversationStore = Depends(get_conversation_store),
) -> None:
    try:
        store.clear(auth.user_id, conversation_id)
    except PermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        ) from exc
