"""Integration tests for FastAPI AI Agent endpoints."""

from types import SimpleNamespace
from unittest.mock import AsyncMock
from fastapi.testclient import TestClient

from ai_agent.agent import CampusEatsAgent
from ai_agent.auth import get_auth_context
from ai_agent.config import Settings
from ai_agent.confirmation import ConfirmationStore
from ai_agent.conversation import ConversationStore
from ai_agent.main import app
from ai_agent.router import get_agent, get_conversation_store
from ai_agent.schemas import AuthContext, UserRole


def _fake_auth() -> AuthContext:
    return AuthContext(
        user_id="student-1",
        email="s1@campus.edu",
        role=UserRole.STUDENT,
        campus_id="campus-1",
        access_token="token-abc",
    )


def _make_fake_anthropic_text_reply(text: str):
    mock_client = AsyncMock()
    mock_client.messages.create.return_value = SimpleNamespace(
        stop_reason="end_turn",
        content=[SimpleNamespace(type="text", text=text, model_dump=lambda: {"type": "text", "text": text})],
    )
    return mock_client


def test_health_and_tools_endpoints():
    client = TestClient(app)
    r_health = client.get("/api/v1/agent/health")
    assert r_health.status_code == 200
    assert r_health.json()["status"] == "ok"

    r_tools = client.get("/api/v1/agent/tools")
    assert r_tools.status_code == 200
    assert len(r_tools.json()["tools"]) == 7


def test_chat_requires_auth_when_not_overridden():
    app.dependency_overrides.clear()
    client = TestClient(app)
    resp = client.post("/api/v1/agent/chat", json={"message": "Find dosa"})
    assert resp.status_code == 401


def test_chat_and_confirmation_flow():
    conv_store = ConversationStore()
    confirm_store = ConfirmationStore()
    backend = AsyncMock()
    backend.get_cart.return_value = {"items": [{"name": "Masala Dosa", "qty": 1}], "total": 60}
    backend.create_order.return_value = {"order_id": "ord-99", "status": "confirmed"}

    fake_anthropic = AsyncMock()
    fake_anthropic.messages.create.side_effect = [
        SimpleNamespace(
            stop_reason="tool_use",
            content=[
                SimpleNamespace(
                    type="tool_use",
                    id="toolu_1",
                    name="create_order",
                    input={"canteen_id": "canteen-1", "payment_method": "upi"},
                    model_dump=lambda: {
                        "type": "tool_use",
                        "id": "toolu_1",
                        "name": "create_order",
                        "input": {"canteen_id": "canteen-1", "payment_method": "upi"},
                    },
                )
            ],
        ),
        SimpleNamespace(
            stop_reason="end_turn",
            content=[
                SimpleNamespace(
                    type="text",
                    text="Please confirm your order of 1 Masala Dosa (Rs. 60) via UPI.",
                    model_dump=lambda: {
                        "type": "text",
                        "text": "Please confirm your order of 1 Masala Dosa (Rs. 60) via UPI.",
                    },
                )
            ],
        ),
    ]

    agent = CampusEatsAgent(
        settings=Settings(),
        backend_client=backend,
        conversation_store=conv_store,
        confirmation_store=confirm_store,
        anthropic_client=fake_anthropic,
    )

    app.dependency_overrides[get_auth_context] = _fake_auth
    app.dependency_overrides[get_agent] = lambda: agent
    app.dependency_overrides[get_conversation_store] = lambda: conv_store

    try:
        client = TestClient(app)
        chat_resp = client.post("/api/v1/agent/chat", json={"message": "Place my order"})
        assert chat_resp.status_code == 200
        body = chat_resp.json()
        assert body["pending_confirmation"] is not None
        assert body["tool_calls"][0]["status"] == "confirmation_required"
        backend.create_order.assert_not_awaited()

        conf_id = body["pending_confirmation"]["confirmation_id"]
        conv_id = body["conversation_id"]

        confirm_resp = client.post(
            "/api/v1/agent/confirm",
            json={"confirmation_id": conf_id, "conversation_id": conv_id, "approved": True},
        )
        assert confirm_resp.status_code == 200
        assert confirm_resp.json()["status"] == "confirmed"
        assert confirm_resp.json()["order"]["order_id"] == "ord-99"
        backend.create_order.assert_awaited_once()

        hist_resp = client.get(f"/api/v1/agent/conversations/{conv_id}")
        assert hist_resp.status_code == 200
        assert hist_resp.json()["message_count"] >= 2
    finally:
        app.dependency_overrides.clear()
