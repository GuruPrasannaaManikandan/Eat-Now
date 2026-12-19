"""Creates the provisional dev_* tables and demo rows. LOCAL DEVELOPMENT ONLY."""
from app.database.connection import SessionLocal, engine
from app.provisional.models import ProvisionalBase
from app.provisional.seed import seed_demo_data

if __name__ == "__main__":
    ProvisionalBase.metadata.create_all(engine)
    with SessionLocal() as db:
        seed_demo_data(db)
    print("Dev tables created and demo data seeded.")
