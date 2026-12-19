"""All business errors. Each carries an HTTP status and a stable machine-readable code."""
from typing import Any


class AppError(Exception):
    status_code: int = 400
    code: str = "BAD_REQUEST"
    default_message: str = "The request could not be processed."

    def __init__(self, message: str | None = None, details: Any = None) -> None:
        self.message = message or self.default_message
        self.details = details
        super().__init__(self.message)


class UnauthorizedError(AppError):
    status_code, code, default_message = 401, "UNAUTHORIZED", "Authentication required."


class AuthNotIntegratedError(AppError):
    status_code, code = 501, "AUTH_NOT_INTEGRATED"
    default_message = "Real authentication has not been wired into app/core/dependencies.py yet."


class ForbiddenError(AppError):
    status_code, code, default_message = 403, "FORBIDDEN", "You are not allowed to do that."


class CartNotFoundError(AppError):
    status_code, code, default_message = 404, "CART_NOT_FOUND", "Cart not found."


class CartItemNotFoundError(AppError):
    status_code, code, default_message = 404, "CART_ITEM_NOT_FOUND", "Cart item not found."


class EmptyCartError(AppError):
    status_code, code, default_message = 400, "EMPTY_CART", "Your cart is empty."


class FoodItemNotFoundError(AppError):
    status_code, code, default_message = 404, "FOOD_ITEM_NOT_FOUND", "Food item not found."


class InvalidQuantityError(AppError):
    status_code, code, default_message = 422, "INVALID_QUANTITY", "Invalid quantity."


class FoodItemUnavailableError(AppError):
    status_code, code, default_message = 409, "FOOD_ITEM_UNAVAILABLE", "A food item is unavailable."


class CanteenMismatchError(AppError):
    status_code, code = 409, "CANTEEN_MISMATCH"
    default_message = "A cart can only contain items from one canteen."


class InvalidCanteenError(AppError):
    status_code, code, default_message = 422, "INVALID_CANTEEN", "Invalid canteen."


class CanteenUnavailableError(AppError):
    status_code, code, default_message = 409, "CANTEEN_UNAVAILABLE", "This canteen is not accepting orders."


class InvalidPickupTimeError(AppError):
    status_code, code, default_message = 422, "INVALID_PICKUP_TIME", "Invalid pickup time."


class InsufficientStockError(AppError):
    status_code, code, default_message = 409, "INSUFFICIENT_STOCK", "Not enough stock."


class ReservationExpiredError(AppError):
    status_code, code = 409, "RESERVATION_EXPIRED"
    default_message = "The stock reservation for this order has expired."


class ReservationFailedError(AppError):
    status_code, code = 502, "RESERVATION_FAILED"
    default_message = "Stock could not be reserved. Please try again."


class OrderNotFoundError(AppError):
    status_code, code, default_message = 404, "ORDER_NOT_FOUND", "Order not found."


class InvalidStatusTransitionError(AppError):
    status_code, code, default_message = 409, "INVALID_STATUS_TRANSITION", "Invalid status change."


class IdempotencyConflictError(AppError):
    status_code, code = 409, "IDEMPOTENCY_KEY_REUSED"
    default_message = "This Idempotency-Key was already used with a different request."
