"""
THE ONE PLACE where integrations are chosen. When a teammate's real module is ready,
return their implementation here instead of the provisional SQL one.
"""
from fastapi import Depends
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.integrations.contracts import CanteenClient, InventoryClient, MenuClient
from app.provisional.clients import SqlCanteenClient, SqlInventoryClient, SqlMenuClient


def get_menu_client(db: Session = Depends(get_db)) -> MenuClient:
    return SqlMenuClient(db)  # TODO(integration): Menu module


def get_canteen_client(db: Session = Depends(get_db)) -> CanteenClient:
    return SqlCanteenClient(db)  # TODO(integration): Canteen module


def get_inventory_client(db: Session = Depends(get_db)) -> InventoryClient:
    return SqlInventoryClient(db)  # TODO(integration): Inventory module
