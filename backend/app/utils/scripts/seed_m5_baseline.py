"""Recreate the CA_1 M5 baseline from the original CSV files on a local database."""
import argparse
from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
import json
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from models.forecast_run import ForecastRun
from models.inventory import Inventory
from models.inventory_log import InventoryLog
from models.purchasing import GoodsReceipt, PurchaseOrder
from models.replenishment import InventoryRecommendation, RecommendationDecision, ReplenishmentPolicy
from models.user import User
from schemas.replenishment import RecommendationRequest
from services.forecast_engine import generate_forecast_run
from services.m5_stock import M5_STOCK_DATE, saved_m5_stock
from services.replenishment import calculate_replenishment, generate_recommendation, policy_dict
from services.replenishment_forecast import load_weekly_evidence
from utils.scripts.import_m5 import load_m5
from utils.scripts.m5_sales import import_sales


START = date(2016, 5, 2)
STORE = "CA_1"
FIRST_ITEM = "FOODS_1_001"
SOURCE_CHECKSUM = "7e2067f6698c44897803e9cf833f497dbe4d9a4a546a6cd3cf277cf0db8c0261"
BASELINE_RUN_ID = str(uuid5(NAMESPACE_URL, "inventory-sale-management/m5-ca-1-baseline-v1/may-16"))
DELIVERIES = (("STORE-DELIVERY-1", 5), ("STORE-DELIVERY-2", 25))
EXPECTED_ORDERS = (10, 20, 20, 105, 65, 60, 10, 45, 0, 15, 75, 40, 35, 20, 10, 30, 170, 175, 55, 15)


def stamp(day):
    return datetime.combine(day, time(12), timezone.utc)


def replay_stock(items):
    """Apply recorded daily sales up to available stock, then receive the assumed deliveries."""
    movements = defaultdict(list)
    observed = supplied = 0
    for item in items:
        code = item["item_id"]
        balance = 10 if code == FIRST_ITEM else 30
        movements[code].append((START, "INIT", 0, balance))
        for offset in range((M5_STOCK_DATE - START).days):
            day = START + timedelta(days=offset)
            index = (day - item["observed_from"]).days
            units = item["quantities"][index] if index >= 0 else 0
            fulfilled = min(balance, units)
            observed += units
            supplied += fulfilled
            movements[code].append((day, "M5_REPLAY", balance, balance - fulfilled))
            balance -= fulfilled
        if code == FIRST_ITEM:
            for _, quantity in DELIVERIES:
                movements[code].append((M5_STOCK_DATE, "RESTOCK", balance, balance + quantity))
                balance += quantity
    if (observed, supplied, sum(rows[-1][3] for rows in movements.values())) != (516, 339, 271):
        raise ValueError("Source sales do not reproduce the expected M5 stock replay.")
    return movements


def seed_policies(db, product_ids):
    for item, pid in product_ids.items():
        values = dict(lead_time_weeks=3 if item == "FOODS_1_002" else 2, review_interval_weeks=1,
                      safety_stock=20, minimum_order_quantity=10, pack_size=5)
        existing = db.get(ReplenishmentPolicy, pid)
        if existing is None:
            db.add(ReplenishmentPolicy(product_id=pid, version=2 if item == "FOODS_1_002" else 1, **values))
        elif existing.service_level is not None or any(getattr(existing, field) != value for field, value in values.items()):
            raise ValueError(f"{item} has a different replenishment policy. Use a fresh local database.")
    db.flush()


def seed_received_order(db, product_id, admin_id):
    """Represent the assumed starting order as historical, already-received purchasing records."""
    result = generate_forecast_run(db, admin_id, 8, 6, [product_id], START)
    run = db.scalar(select(ForecastRun).where(ForecastRun.run_id == result["run_id"]))
    accuracy, predictions = load_weekly_evidence(db, run.id, product_id)
    policy = policy_dict(db.get(ReplenishmentPolicy, product_id))
    plan = calculate_replenishment([row.predicted_quantity for row in predictions], 10, [], policy)
    quantity = sum(amount for _, amount in DELIVERIES)
    approval = InventoryRecommendation(
        request_key="m5-baseline-v1-opening-order", run_ref_id=run.id, product_id=product_id,
        snapshot={"archived": True, "mode": "historical_sandbox", "decision_date": START.isoformat(),
                  "request": {"simulated_receipts": []}, "policy": policy, "on_hand": 10, "receipts": [],
                  "forecast": [{"period_start": row.period_start.isoformat(), "quantity": str(row.predicted_quantity)}
                               for row in predictions],
                  "model": accuracy.selected_model, "result": plan,
                  "stock_basis": "Assumed May 2 opening stock"},
        suggested_quantity=plan["suggested_quantity"], action=plan["action"], status="approved",
        created_by_user_id=admin_id, created_at=stamp(START),
    )
    db.add(approval)
    db.flush()
    db.add(RecommendationDecision(recommendation_id=approval.id, action="approved", quantity=quantity,
                                  reason="Assumed baseline order", user_id=admin_id, created_at=stamp(START)))
    order = PurchaseOrder(recommendation_id=approval.id, product_id=product_id,
                          quantity=quantity, received_quantity=quantity, status="received",
                          supplier_name="Assumed demo supplier", ordered_on=START, expected_on=M5_STOCK_DATE,
                          created_by_user_id=admin_id, ordered_by_user_id=admin_id, created_at=stamp(START))
    db.add(order)
    db.flush()
    receipts = [
        GoodsReceipt(purchase_order_id=order.id, request_key=f"m5-baseline-v1-{reference}",
                     quantity=amount, received_on=M5_STOCK_DATE, reference=reference,
                     received_by_user_id=admin_id, created_at=stamp(M5_STOCK_DATE))
        for reference, amount in DELIVERIES
    ]
    db.add_all(receipts)
    db.flush()
    return [row.id for row in receipts]


def seed_stock(db, product_ids, movements, admin_id):
    existing = defaultdict(list)
    cutoff = stamp(M5_STOCK_DATE + timedelta(days=1)).replace(hour=0)
    logs = db.scalars(select(InventoryLog).where(InventoryLog.product_id.in_(product_ids.values()),
                                               InventoryLog.log_date < cutoff)
                     .order_by(InventoryLog.log_date, InventoryLog.id))
    for row in logs:
        day = row.log_date.astimezone(timezone.utc).date()
        existing[row.product_id].append((day, row.log_type, row.quantity_before, row.quantity_after))
    if existing or db.scalar(select(Inventory.id).where(Inventory.product_id.in_(product_ids.values())).limit(1)):
        if any(existing[pid] != movements[item] for item, pid in product_ids.items()):
            raise ValueError("Existing M5 stock history differs from the baseline. Use a fresh local database.")
        return
    receipt_ids = iter(seed_received_order(db, product_ids[FIRST_ITEM], admin_id))
    for item, pid in product_ids.items():
        rows = movements[item]
        db.add(Inventory(product_id=pid, quantity_on_hand=rows[-1][3], last_updated=stamp(M5_STOCK_DATE)))
        for day, kind, before, after in rows:
            db.add(InventoryLog(product_id=pid, change_quantity=after - before,
                                quantity_before=before, quantity_after=after, log_type=kind, log_date=stamp(day),
                                reference_id=next(receipt_ids) if kind == "RESTOCK" else None))
    db.flush()


def seed_batch(db, product_ids, admin_id):
    ids = list(product_ids.values())
    # Reuse the batch on the original installation or one previously created by the seed.
    runs = db.scalars(select(ForecastRun).where(ForecastRun.as_of_date == M5_STOCK_DATE,
                                               ForecastRun.weekly_horizon == 4, ForecastRun.monthly_horizon == 6)
                      .order_by(ForecastRun.id.desc())).all()
    for run in runs:
        if set((run.settings or {}).get("product_ids", [])) != set(ids):
            continue
        keys = tuple(f"m5-batch:{run.run_id}:{pid}" for pid in ids)
        if run.run_id == BASELINE_RUN_ID or len(db.scalars(select(InventoryRecommendation.id).where(
                InventoryRecommendation.request_key.in_(keys))).all()) == len(ids):
            break
    else:
        created = generate_forecast_run(db, admin_id, 4, 6, ids, M5_STOCK_DATE)
        run = db.scalar(select(ForecastRun).where(ForecastRun.run_id == created["run_id"]))
        run.run_id = BASELINE_RUN_ID
        db.flush()

    quantities = {}
    for item, pid in product_ids.items():
        request = RecommendationRequest(request_key=f"m5-batch:{run.run_id}:{pid}",
                                        product_id=pid, run_id=run.run_id)
        row = generate_recommendation(db, request.model_dump(), admin_id)
        if row["snapshot"]["on_hand"] != saved_m5_stock(db, pid) or row["snapshot"].get("receipts"):
            raise ValueError(f"{item} has different saved recommendation inputs.")
        quantities[item] = row["suggested_quantity"]
    if tuple(quantities.values()) != EXPECTED_ORDERS:
        raise ValueError("Recommended quantities differ from the May 16 baseline.")
    return run.run_id, quantities


def seed_baseline(db, dataset, admin_id):
    if dataset["checksum"] != SOURCE_CHECKSUM:
        raise ValueError("Use the original calendar.csv, sales_train_evaluation.csv and sell_prices.csv for this baseline.")
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(116051620)"))
    movements = replay_stock(dataset["items"])
    imported = import_sales(db, dataset)
    product_ids = dict(zip(dataset["configuration"]["item_ids"], imported["product_ids"], strict=True))
    seed_policies(db, product_ids)
    seed_stock(db, product_ids, movements, admin_id)
    run_id, quantities = seed_batch(db, product_ids, admin_id)
    return {"dataset_version": imported["dataset_version"], "store": STORE, "products": len(product_ids),
            "sales_days": imported["sales_days"], "sales_units": imported["units"], "opening_units": 580,
            "fulfilled_units": 339, "unfulfilled_units": 177, "received_units": 30, "saved_stock_units": 271,
            "review_date": M5_STOCK_DATE.isoformat(), "forecast_run_id": run_id, "recommended_units": quantities}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data_dir", type=Path, help="Directory containing the three original M5 CSV files")
    args = parser.parse_args()
    try:
        dataset = load_m5(args.data_dir, store=STORE, products=20)
        from database.session import engine
        engine.echo = False
        # The sales import, forecast and recommendation services commit independently.
        # Savepoints keep those commits inside one atomic seed transaction.
        with engine.begin() as connection, Session(bind=connection, join_transaction_mode="create_savepoint") as db:
            admin_id = db.scalar(select(User.id).where(User.role == "admin", User.is_active.is_(True))
                                 .order_by(User.id).limit(1))
            if admin_id is None:
                raise ValueError("Create a local admin with utils/scripts/seed_admin.py first.")
            result = seed_baseline(db, dataset, admin_id)
            db.commit()
        print(json.dumps(result, indent=2))
    except (OSError, ValueError) as error:
        parser.exit(1, f"M5 baseline seed failed: {error}\n")


if __name__ == "__main__":
    main()
