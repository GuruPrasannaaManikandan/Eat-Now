"""
INTEGRATION CONTRACTS (provisional, NOT yet agreed with the team).

These are the only things the Cart & Order module needs from other modules.
Each teammate can implement one of these Protocols; then you swap it in
app/integrations/providers.py. Nothing else in this module has to change.
"""
from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime, time
from typing import Literal, Protocol


@dataclass(frozen=True)
class MenuItemInfo:
    id: int
    canteen_id: int
    name: str
    price_paise: int  # authoritative current price
    is_active: bool  # item still exists on the menu
    is_available: bool  # item can be ordered right now


@dataclass(frozen=True)
class CanteenInfo:
    id: int
    name: str
    is_open: bool  # accepting orders at all
    opens_at: time  # daily opening time (campus-local)
    closes_at: time  # daily closing time (campus-local)


@dataclass(frozen=True)
class StockLine:
    food_item_id: int
    quantity: int


class MenuClient(Protocol):
    def get_items(self, food_item_ids: Collection[int]) -> dict[int, MenuItemInfo]:
        """Return info for every id that exists. Missing ids are simply absent from the dict."""


class CanteenClient(Protocol):
    def get_canteen(self, canteen_id: int) -> CanteenInfo | None:
        """Return the canteen, or None if it doesn't exist."""


class InventoryClient(Protocol):
    """
    Reservation lifecycle owned by the Inventory module:
        RESERVED -> COMMITTED            (order confirmed)
        RESERVED -> RELEASED / EXPIRED   (order cancelled / expired)
        COMMITTED -> RELEASED            (confirmed order cancelled before preparation)

    Every method MUST be idempotent per `reservation_key`.
    """

    def reserve(self, *, reservation_key: str, lines: list[StockLine], expires_at: datetime) -> None:
        """Atomically hold stock for ALL lines or none.
        Raise app.core.errors.InsufficientStockError if any line can't be satisfied.
        Calling again with the same key must NOT reserve twice."""

    def commit(self, reservation_key: str) -> None:
        """Make the reservation permanent. Raise ReservationExpiredError if it is
        expired/released. Calling again on a committed reservation is a no-op."""

    def release(self, reservation_key: str, reason: Literal["cancelled", "expired"]) -> bool:
        """Give the stock back. Returns True if stock was returned NOW, False if the
        reservation was already released/expired/unknown (so stock is never returned twice)."""
