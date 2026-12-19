"""Conversation history storage with TTL and per-user isolation."""

from datetime import datetime, timedelta, timezone
from typing import Any, Optional
import uuid

from .schemas import ChatMessage


class ConversationStore:
    """In-memory conversation store scoped by (user_id, conversation_id).

    Swap this class with a Redis-backed implementation for multi-instance production.
    """

    def __init__(self, max_messages: int = 30, ttl_seconds: int = 3600):
        self.max_messages = max_messages
        self.ttl_seconds = ttl_seconds
        self._store: dict[str, dict[str, Any]] = {}

    def _is_expired(self, entry: dict[str, Any]) -> bool:
        return datetime.now(timezone.utc) >= entry["expires_at"]

    def _touch(self, conversation_id: str) -> None:
        if conversation_id in self._store:
            self._store[conversation_id]["expires_at"] = datetime.now(
                timezone.utc
            ) + timedelta(seconds=self.ttl_seconds)

    def get_or_create(self, user_id: str, conversation_id: Optional[str] = None) -> str:
        if conversation_id:
            entry = self._store.get(conversation_id)
            if entry and not self._is_expired(entry):
                if entry["user_id"] != user_id:
                    raise PermissionError("Conversation belongs to another user.")
                self._touch(conversation_id)
                return conversation_id

        new_id = conversation_id or str(uuid.uuid4())
        self._store[new_id] = {
            "user_id": user_id,
            "messages": [],
            "expires_at": datetime.now(timezone.utc) + timedelta(seconds=self.ttl_seconds),
        }
        return new_id

    def get_messages(self, user_id: str, conversation_id: str) -> list[ChatMessage]:
        entry = self._store.get(conversation_id)
        if not entry or self._is_expired(entry):
            return []
        if entry["user_id"] != user_id:
            raise PermissionError("Conversation belongs to another user.")
        return list(entry["messages"])

    def append(self, user_id: str, conversation_id: str, role: str, content: Any) -> None:
        conv_id = self.get_or_create(user_id, conversation_id)
        entry = self._store[conv_id]
        entry["messages"].append(ChatMessage(role=role, content=content))
        if len(entry["messages"]) > self.max_messages:
            entry["messages"] = entry["messages"][-self.max_messages :]
        self._touch(conv_id)

    def clear(self, user_id: str, conversation_id: str) -> bool:
        entry = self._store.get(conversation_id)
        if not entry:
            return False
        if entry["user_id"] != user_id:
            raise PermissionError("Conversation belongs to another user.")
        del self._store[conversation_id]
        return True
