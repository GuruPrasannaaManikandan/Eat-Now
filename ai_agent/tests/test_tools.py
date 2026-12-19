"""Unit tests for tool definitions and ToolExecutor dispatch."""

from unittest.mock import AsyncMock
import pytest

from ai_agent.confirmation import ConfirmationStore
from ai_agent.schemas import AuthContext, UserRole
from ai_agent.tools import TOOL_DEFINITIONS, ToolExecutor


def make_auth() -> AuthContext:
    return AuthContext(
        user_id="student-123",
        email="student@campus.edu",
        role=UserRole.STUDENT,
        campus_id="campus-1",
        access_token="fake-jwt-token",
    )


def test_all_required_tools_defined():
    names = {tool["name"] for tool in TOOL_DEFINITIONS}
    expected = {
        "search_food",
        "check_availability",
        "find_canteens",
        "get_menu",
        "add_to_cart",
        "get_order_status",
        "create_order",
    }
    assert expected == names


@pytest.mark.asyncio
async def test_search_food_dispatches_to_backend():
    backend = AsyncMock()
    backend.search_food.return_value = [{"id": "item-1", "name": "Paneer Wrap", "price": 90}]
    executor = ToolExecutor(backend, ConfirmationStore())

    result = await executor.execute(
        tool_name="search_food",
        tool_input={"query": "paneer", "vegetarian_only": True},
        auth=make_auth(),
        conversation_id="conv-1",
    )

    assert result.status == "ok"
    assert result.payload["results"][0]["name"] == "Paneer Wrap"
    backend.search_food.assert_awaited_once()


@pytest.mark.asyncio
async def test_check_availability_dispatches_to_backend():
    backend = AsyncMock()
    backend.check_availability.return_value = [{"item_id": "item-1", "available": True, "stock": 5}]
    executor = ToolExecutor(backend, ConfirmationStore())

    result = await executor.execute(
        tool_name="check_availability",
        tool_input={"item_ids": ["item-1"]},
        auth=make_auth(),
        conversation_id="conv-1",
    )

    assert result.status == "ok"
    assert result.payload["availability"][0]["available"] is True


@pytest.mark.asyncio
async def test_create_order_requires_confirmation_and_never_calls_backend_create_order():
    backend = AsyncMock()
    backend.get_cart.return_value = {"items": [{"item_id": "item-1", "qty": 2}], "total": 180}
    confirm_store = ConfirmationStore(ttl_seconds=300)
    executor = ToolExecutor(backend, confirm_store)

    result = await executor.execute(
        tool_name="create_order",
        tool_input={"canteen_id": "canteen-a", "payment_method": "upi"},
        auth=make_auth(),
        conversation_id="conv-1",
    )

    assert result.status == "confirmation_required"
    assert result.pending_confirmation is not None
    assert result.payload["confirmation_id"] == result.pending_confirmation.confirmation_id
    backend.create_order.assert_not_awaited()


@pytest.mark.asyncio
async def test_missing_required_arg_returns_structured_error():
    backend = AsyncMock()
    executor = ToolExecutor(backend, ConfirmationStore())

    result = await executor.execute(
        tool_name="get_order_status",
        tool_input={},
        auth=make_auth(),
        conversation_id="conv-1",
    )

    assert result.status == "error"
    assert "Missing required tool argument" in result.error
