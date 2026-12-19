"""Unit tests for the explicit student confirmation workflow."""

from datetime import datetime, timedelta, timezone
from ai_agent.confirmation import ConfirmationStore


def test_confirmation_approve_once():
    store = ConfirmationStore(ttl_seconds=300)
    pending = store.create_pending(
        user_id="u1",
        conversation_id="c1",
        canteen_id="canteen-1",
        payment_method="campus_wallet",
    )

    popped, status = store.pop_valid(pending.confirmation_id, user_id="u1", conversation_id="c1")
    assert status == "ok"
    assert popped is not None
    assert popped.canteen_id == "canteen-1"

    # Second use must fail (replay protection)
    popped_again, status_again = store.pop_valid(
        pending.confirmation_id, user_id="u1", conversation_id="c1"
    )
    assert status_again == "not_found"
    assert popped_again is None


def test_confirmation_wrong_user_rejected():
    store = ConfirmationStore(ttl_seconds=300)
    pending = store.create_pending(
        user_id="u1",
        conversation_id="c1",
        canteen_id="canteen-1",
    )

    popped, status = store.pop_valid(pending.confirmation_id, user_id="u2", conversation_id="c1")
    assert status == "not_found"
    assert popped is None


def test_confirmation_expired():
    store = ConfirmationStore(ttl_seconds=300)
    pending = store.create_pending(
        user_id="u1",
        conversation_id="c1",
        canteen_id="canteen-1",
    )
    pending.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)

    popped, status = store.pop_valid(pending.confirmation_id, user_id="u1", conversation_id="c1")
    assert status == "expired"
    assert popped is None
