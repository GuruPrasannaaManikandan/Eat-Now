"""Demo data for local development: `python -m scripts.seed_dev_data`."""
from sqlalchemy.orm import Session

from app.provisional.models import DevCanteen, DevMenuItem, DevStock


def seed_demo_data(db: Session) -> None:
    if db.get(DevCanteen, 1):
        return
    db.add_all([
        DevCanteen(id=1, name="Main Canteen"),
        DevCanteen(id=2, name="Engineering Block Canteen"),
        DevMenuItem(id=1, canteen_id=1, name="Masala Dosa", price_paise=6000),
        DevMenuItem(id=2, canteen_id=1, name="Filter Coffee", price_paise=2000),
        DevMenuItem(id=3, canteen_id=1, name="Veg Biryani", price_paise=9000),
        DevMenuItem(id=4, canteen_id=2, name="Paneer Wrap", price_paise=8000),
        DevStock(food_item_id=1, quantity_available=20),
        DevStock(food_item_id=2, quantity_available=50),
        DevStock(food_item_id=3, quantity_available=10),
        DevStock(food_item_id=4, quantity_available=10),
    ])
    db.commit()
