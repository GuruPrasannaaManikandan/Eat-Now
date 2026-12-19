"""Explicit student confirmation workflow for order placement and payments.

Claude is strictly prevented from calling the backend create_order endpoint directly
without an approved confirmation token bound to the authenticated student.
"""

from datetime import datetime, timedelta, timezone
from typing import Any, Optional
import uuid

from .schemas import PendingConfirmation


class ConfirmationStore:
    """In-memory store for short-lived order confirmation tokens (Redis-ready)."""

    def __init__(self, ttl_seconds: int = 300):
        self.ttl_seconds = ttl_seconds
        self._pending: dict[str, PendingConfirmation] = {}

    def create_pending(
        self,
        user_id: str,
        conversation_id: str,
        canteen_id: str,
        pickup_time: Optional[str] = None,
        payment_method: str = "campus_wallet",
        summary: Optional[dict[str, Any]] = None,
    ) -> PendingConfirmation:
        now = datetime.now(timezone.utc)
        confirmation = PendingConfirmation(
            confirmation_id=str(uuid.uuid4()),
            user_id=user_id,
            conversation_id=conversation_id,
            action="create_order",
            canteen_id=canteen_id,
            pickup_time=pickup_time,
            payment_method=payment_method,
            summary=summary or {},
            created_at=now,
            expires_at=now + timedelta(seconds=self.ttl_seconds),
        )
        self._pending[confirmation.confirmation_id] = confirmation
        return confirmation

    def pop_valid(
        self,
        confirmation_id: str,
        user_id: str,
        conversation_id: str,
    ) -> tuple[Optional[PendingConfirmation], str]:
        """Pop and validate a pending confirmation.

        Returns (confirmation, status) where status is "ok", "not_found", or "expired".
        """
        confirmation = self._pending.get(confirmation_id)
        if confirmation is None:
            return None, "not_found"
        if confirmation.user_id != user_id or confirmation.conversation_id != conversation_id:
            return None, "not_found"
        if datetime.now(timezone.utc) >= confirmation.expires_at:
            self._pending.pop(confirmation_id, None)
            return None, "expired"
        self._pending.pop(confirmation_id, None)
        return confirmation, "ok"
