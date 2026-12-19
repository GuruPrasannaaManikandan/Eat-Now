"""Async HTTP client communicating with CampusEats backend services.

Shared integration contracts:
- Member 3 (Catalog & Inventory Service): canteens, menus, food search, live availability
- Member 4 (Cart & Order Service): carts, cart items, order status, order creation

This module NEVER connects to PostgreSQL directly. Every request forwards the
student's JWT Bearer token so backend authorization (RBAC + ownership) is enforced.
"""

from typing import Any, Optional
import httpx

from .config import Settings
from .schemas import AuthContext


class BackendAPIError(Exception):
    """Raised when a backend service returns an error or is unreachable."""

    def __init__(self, message: str, status_code: Optional[int] = None, detail: Any = None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.detail = detail


class BackendClient:
    """Thin async REST client for Member 3 and Member 4 services."""

    def __init__(self, settings: Settings, http_client: Optional[httpx.AsyncClient] = None):
        self.settings = settings
        self._client = http_client

    def _headers(self, auth: AuthContext) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {auth.access_token}",
            "Accept": "application/json",
            "Content-Type": "application/json",
            "X-User-Id": auth.user_id,
        }

    async def _request(
        self,
        method: str,
        url: str,
        auth: AuthContext,
        params: Optional[dict[str, Any]] = None,
        json: Optional[dict[str, Any]] = None,
    ) -> Any:
        timeout = httpx.Timeout(self.settings.backend_timeout_seconds)
        headers = self._headers(auth)

        async def _send(client: httpx.AsyncClient) -> Any:
            try:
                response = await client.request(
                    method=method,
                    url=url,
                    headers=headers,
                    params={k: v for k, v in (params or {}).items() if v is not None},
                    json=json,
                    timeout=timeout,
                )
            except httpx.TimeoutException as exc:
                raise BackendAPIError("Backend service timed out.", status_code=504) from exc
            except httpx.RequestError as exc:
                raise BackendAPIError(
                    f"Backend service unreachable: {exc}", status_code=502
                ) from exc

            if response.status_code >= 400:
                detail: Any = None
                try:
                    detail = response.json()
                except ValueError:
                    detail = response.text
                raise BackendAPIError(
                    message=f"Backend returned HTTP {response.status_code}",
                    status_code=response.status_code,
                    detail=detail,
                )
            if response.status_code == 204 or not response.content:
                return {}
            return response.json()

        if self._client is not None:
            return await _send(self._client)
        async with httpx.AsyncClient() as client:
            return await _send(client)

    # ---- Member 3: Food Catalog & Inventory ----

    async def search_food(
        self,
        auth: AuthContext,
        query: str,
        campus_id: Optional[str] = None,
        canteen_id: Optional[str] = None,
        category: Optional[str] = None,
        max_price: Optional[float] = None,
        vegetarian_only: Optional[bool] = None,
        limit: int = 10,
    ) -> Any:
        url = f"{self.settings.catalog_service_url.rstrip('/')}/api/v1/items/search"
        return await self._request(
            "GET",
            url,
            auth,
            params={
                "q": query,
                "campus_id": campus_id or auth.campus_id,
                "canteen_id": canteen_id,
                "category": category,
                "max_price": max_price,
                "vegetarian_only": vegetarian_only,
                "limit": limit,
            },
        )

    async def check_availability(
        self,
        auth: AuthContext,
        item_ids: list[str],
        canteen_id: Optional[str] = None,
    ) -> Any:
        url = f"{self.settings.catalog_service_url.rstrip('/')}/api/v1/inventory/availability"
        return await self._request(
            "POST",
            url,
            auth,
            json={"item_ids": item_ids, "canteen_id": canteen_id},
        )

    async def find_canteens(
        self,
        auth: AuthContext,
        campus_id: Optional[str] = None,
        open_now: Optional[bool] = None,
        query: Optional[str] = None,
    ) -> Any:
        url = f"{self.settings.catalog_service_url.rstrip('/')}/api/v1/canteens"
        return await self._request(
            "GET",
            url,
            auth,
            params={
                "campus_id": campus_id or auth.campus_id,
                "open_now": open_now,
                "q": query,
            },
        )

    async def get_menu(
        self,
        auth: AuthContext,
        canteen_id: str,
        category: Optional[str] = None,
        available_only: bool = True,
    ) -> Any:
        url = f"{self.settings.catalog_service_url.rstrip('/')}/api/v1/canteens/{canteen_id}/menu"
        return await self._request(
            "GET",
            url,
            auth,
            params={"category": category, "available_only": available_only},
        )

    # ---- Member 4: Cart & Order Management ----

    async def add_to_cart(
        self,
        auth: AuthContext,
        item_id: str,
        canteen_id: str,
        quantity: int = 1,
        notes: Optional[str] = None,
    ) -> Any:
        url = f"{self.settings.order_service_url.rstrip('/')}/api/v1/cart/items"
        return await self._request(
            "POST",
            url,
            auth,
            json={
                "item_id": item_id,
                "canteen_id": canteen_id,
                "quantity": quantity,
                "notes": notes,
            },
        )

    async def get_cart(self, auth: AuthContext) -> Any:
        url = f"{self.settings.order_service_url.rstrip('/')}/api/v1/cart"
        return await self._request("GET", url, auth)

    async def get_order_status(self, auth: AuthContext, order_id: str) -> Any:
        url = f"{self.settings.order_service_url.rstrip('/')}/api/v1/orders/{order_id}"
        return await self._request("GET", url, auth)

    async def create_order(
        self,
        auth: AuthContext,
        canteen_id: str,
        pickup_time: Optional[str] = None,
        payment_method: str = "campus_wallet",
        confirmation_id: Optional[str] = None,
    ) -> Any:
        url = f"{self.settings.order_service_url.rstrip('/')}/api/v1/orders"
        payload: dict[str, Any] = {
            "canteen_id": canteen_id,
            "pickup_time": pickup_time,
            "payment_method": payment_method,
        }
        if confirmation_id:
            payload["confirmation_id"] = confirmation_id
        return await self._request("POST", url, auth, json=payload)
