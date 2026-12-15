"""Destructively replace business data with one validated M5 price-history cohort."""
import argparse
import json
from pathlib import Path
import sys

sys.path.append(str(Path(__file__).resolve().parents[2]))

from sqlalchemy import delete, select, text

import models
from database.base import Base
from database.session import SessionLocal, engine
from models.user import User
from utils.scripts.import_m5 import import_m5, load_m5


def reset_to_m5(db, dataset):
    if db.get_bind().dialect.name != "postgresql":
        raise ValueError("This reset command requires PostgreSQL")
    admin = db.scalar(select(User).where(User.role == "admin", User.is_active.is_(True))
                      .order_by((User.username == "admin").desc(), User.id).limit(1))
    if admin is None:
        raise ValueError("Seed an active admin before resetting; no data was deleted")
    admin_id, username = admin.id, admin.username
    quote = db.get_bind().dialect.identifier_preparer.quote
    tables = [quote(table.name) for table in Base.metadata.sorted_tables if table.name != "users"]
    try:
        # PostgreSQL TRUNCATE is transactional. Import failure restores existing data.
        # No CASCADE: an unexpected external foreign key must block the reset.
        db.execute(text("TRUNCATE TABLE " + ", ".join(tables) + " RESTART IDENTITY"))
        db.execute(delete(User).where(User.id != admin_id))
        result = import_m5(db, dataset)
        return {**result, "retained_admin": username, "business_data_reset": True}
    except Exception:
        db.rollback()
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data_dir", type=Path)
    parser.add_argument("--store", default="CA_1")
    parser.add_argument("--products", type=int, default=20)
    parser.add_argument("--confirm-reset", action="store_true",
                        help="Delete all business data and non-admin users without a backup")
    args = parser.parse_args()
    if not args.confirm_reset:
        parser.error("Destructive operation: pass --confirm-reset to keep one admin and replace all business data")
    # Validate all source files before connecting or deleting anything.
    dataset = load_m5(args.data_dir, store=args.store, products=args.products, with_prices=True)
    engine.echo = False
    with SessionLocal() as db:
        print(json.dumps(reset_to_m5(db, dataset), default=str, indent=2))


if __name__ == "__main__":
    main()
