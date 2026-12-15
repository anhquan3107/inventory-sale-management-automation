from datetime import date, datetime, time, timedelta, timezone
from io import StringIO
import importlib.util
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from alembic.migration import MigrationContext
from alembic.operations import Operations

from test_forecast_dss import DatabaseFixture
from test_inventory_dss import add_forecast, add_run, POLICY, REVIEW_DATE
from database.dependencies import get_db
from models.forecast_evidence import ForecastCoverage
from models.inventory import Inventory
from models.inventory_log import InventoryLog
from models.purchasing import GoodsReceipt, PurchaseOrder
from models.replenishment import InventoryRecommendation
from models.user import User
from routers.decisions import router as decisions_router
from routers.purchasing import router as purchasing_router
from services.incoming_supply import incoming_orders
from services.m5_stock import M5_STOCK_DATE, saved_m5_stock
from services.replenishment import put_policy
from utils.security.bearer import require_auth


class PurchasingTests(DatabaseFixture):
    def setUp(self):
        super().setUp()
        app = FastAPI()
        app.include_router(decisions_router)
        app.include_router(purchasing_router)
        self.claims = {"sub": "1", "role": "admin"}
        app.dependency_overrides[require_auth] = lambda: self.claims
        def session():
            try:
                yield self.db
            finally:
                self.db.rollback()
        app.dependency_overrides[get_db] = session
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        for module in ("services.replenishment", "services.purchasing"):
            clock = patch(f"{module}.date", wraps=date).start()
            clock.today.return_value = REVIEW_DATE
        self.addCleanup(patch.stopall)
        self.db.add(User(id=1, username="buyer", email="buyer@example.invalid", password_hash="unused", role="admin", is_active=True))
        product = self.product()
        self.pid = product.id
        self.db.add(Inventory(product_id=self.pid, quantity_on_hand=80))
        self.run = add_run(self.db, "purchase-run", [self.pid], version="forecast-v3")
        add_forecast(self.db, self.run, self.pid)
        self.db.commit()
        put_policy(self.db, self.pid, POLICY)
        self.counter = 0

    def post(self, path, payload, status=200):
        result = self.client.post(path, json=payload)
        self.assertEqual(result.status_code, status, result.text)
        return result.json()

    def source(self, action="approved", mode="live", quantity=168):
        self.counter += 1
        request = {"request_key": f"source-{self.counter}", "product_id": self.pid,
                   "run_id": self.run.run_id, "mode": mode}
        if mode == "simulation":
            request["simulated_on_hand"] = 80
        rec = self.post("/decisions/generate", request)
        if action:
            payload = {"action": action}
            if action == "modified":
                payload.update(quantity=quantity, reason="Supplier consolidation")
            result = self.client.patch(f"/decisions/recommendations/{rec['id']}", json=payload)
            self.assertEqual(result.status_code, 200, result.text)
            rec = result.json()
        return rec

    def draft(self, rec):
        return self.post("/purchasing/orders", {"recommendation_id": rec["id"]})

    def place(self, order):
        return self.post(f"/purchasing/orders/{order['id']}/place", {
            "supplier_name": "Coffee Supplier", "expected_on": (REVIEW_DATE + timedelta(weeks=2)).isoformat()})

    def receipt(self, order, quantity, key="receipt-1", reference="DN-001", status=200):
        return self.post(f"/purchasing/orders/{order['id']}/receipts", {
            "request_key": key, "quantity": quantity, "received_on": REVIEW_DATE.isoformat(), "reference": reference}, status)

    def stock(self):
        return self.db.scalar(select(Inventory.quantity_on_hand).where(Inventory.product_id == self.pid))

    def test_approved_to_partial_and_full_receiving_with_retry_safety(self):
        rec = self.source()
        draft = self.draft(rec)
        self.assertEqual(draft["quantity"], rec["decision"]["quantity"])
        self.assertEqual(self.draft(rec)["id"], draft["id"])
        self.assertEqual(incoming_orders(self.db, self.pid), [])
        self.assertEqual(self.stock(), 80)
        self.receipt(draft, 1, status=409)
        order = self.place(draft)
        self.assertEqual(self.stock(), 80)
        self.assertEqual(incoming_orders(self.db, self.pid)[0]["quantity"], order["quantity"])
        self.receipt(order, order["quantity"] + 1, status=409)
        partial = self.receipt(order, 60)
        self.assertEqual(partial["status"], "partially_received")
        self.assertEqual(self.stock(), 140)
        self.assertEqual(incoming_orders(self.db, self.pid)[0]["quantity"], order["quantity"] - 60)
        self.assertEqual(self.receipt(order, 60)["received_quantity"], 60)
        self.receipt(order, 61, status=409)
        self.receipt(order, 60, key="different-key", status=409)
        full = self.receipt(order, order["quantity"] - 60, "receipt-2", "DN-002")
        self.assertEqual((full["status"], full["outstanding_quantity"]), ("received", 0))
        self.assertEqual(self.stock(), 80 + order["quantity"])
        self.assertEqual(incoming_orders(self.db, self.pid), [])
        self.receipt(order, order["quantity"] - 60, "receipt-2", "DN-002")
        self.receipt(order, 1, "receipt-3", "DN-003", 409)
        logs = list(self.db.scalars(select(InventoryLog).where(InventoryLog.log_type == "RESTOCK").order_by(InventoryLog.id)))
        self.assertEqual(len(logs), 2)
        self.assertEqual([(log.quantity_before, log.quantity_after) for log in logs], [(80, 140), (140, 80 + order["quantity"])])
        self.assertEqual([log.reference_id for log in logs], [receipt["id"] for receipt in full["receipts"]])
        self.assertEqual(self.db.get(InventoryRecommendation, rec["id"]).status, "approved")

    def test_modified_quantity_and_cancel_remaining_supply(self):
        rec = self.source(action="modified", quantity=168)
        order = self.place(self.draft(rec))
        self.assertEqual(order["quantity"], 168)
        self.receipt(order, 60)
        cancelled = self.post(f"/purchasing/orders/{order['id']}/cancel", {"reason": "Supplier cannot fulfill balance"})
        self.assertEqual((cancelled["received_quantity"], cancelled["cancelled_quantity"], cancelled["outstanding_quantity"]), (60, 108, 0))
        self.assertEqual(self.stock(), 140)
        self.assertEqual(incoming_orders(self.db, self.pid), [])
        self.assertEqual(self.draft(rec)["status"], "cancelled")
        self.receipt(order, 1, "other", "DN-002", 409)

    def test_approved_m5_demo_purchase_changes_current_stock_only_when_received(self):
        self.db.add(ForecastCoverage(
            product_id=self.pid, observed_from=date(2011, 1, 29), observed_through=date(2016, 5, 22),
            source="m5", dataset_version="m5-test", configuration={"store_id": "CA_1"},
        ))
        self.db.add(InventoryLog(
            product_id=self.pid, log_type="M5_REPLAY", change_quantity=-4, quantity_before=34, quantity_after=30,
            log_date=datetime.combine(M5_STOCK_DATE - timedelta(days=1), time.min, timezone.utc),
        ))
        self.run = add_run(self.db, "m5-purchase-test", [self.pid], review_date=M5_STOCK_DATE)
        add_forecast(self.db, self.run, self.pid)
        self.db.commit()
        rec = self.post("/decisions/generate", {
            "request_key": "m5-purchase-test", "run_id": self.run.run_id, "product_id": self.pid,
        })
        self.assertEqual(rec["snapshot"]["on_hand"], 30)
        self.assertEqual(self.client.get("/purchasing/candidates").json()["items"], [])
        response = self.client.patch(f"/decisions/recommendations/{rec['id']}", json={"action": "approved"})
        self.assertEqual(response.status_code, 200, response.text)
        candidate, = self.client.get("/purchasing/candidates").json()["items"]
        self.assertTrue(candidate["is_m5_demo"])
        self.assertIsNone(candidate["block_reason"])
        draft = self.draft(rec)
        self.assertTrue(draft["is_m5_demo"])
        self.assertEqual(self.client.get("/purchasing/candidates").json()["items"], [])
        order = self.place(draft)
        self.assertEqual(self.stock(), 80)
        self.assertEqual(self.receipt(order, 5)["status"], "partially_received")
        full = self.receipt(order, order["quantity"] - 5, "receipt-2", "DN-002")
        self.assertEqual(full["status"], "received")
        self.assertEqual(self.stock(), 80 + order["quantity"])
        self.assertEqual(saved_m5_stock(self.db, self.pid), 30)

    def test_ineligible_sources_and_authorization(self):
        for action, mode, quantity in ((None, "live", 0), ("rejected", "live", 0),
                                       ("approved", "simulation", 0), ("modified", "live", 0)):
            rec = self.source(action, mode, quantity)
            self.post("/purchasing/orders", {"recommendation_id": rec["id"]}, 409)
        self.claims["role"] = "staff"
        for path in ("/purchasing/orders", "/purchasing/candidates"):
            self.assertEqual(self.client.get(path).status_code, 403)
        self.post("/purchasing/orders", {"recommendation_id": 1}, 403)

    def test_ordered_supply_affects_live_replenishment_and_blocks_stale_review(self):
        rec = self.source()
        draft = self.draft(rec)
        pending = self.source(action=None)
        self.place(draft)
        detail = self.client.get(f"/decisions/recommendations/{pending['id']}").json()
        self.assertEqual(detail["allowed_review_actions"], ["rejected"])
        self.assertEqual(self.client.patch(f"/decisions/recommendations/{pending['id']}", json={"action": "approved"}).status_code, 409)
        new = self.source(action=None)
        self.assertEqual(new["snapshot"]["result"]["inventory_position"], 80 + draft["quantity"])
        self.assertEqual(new["suggested_quantity"], 0)
        self.assertEqual(new["snapshot"]["receipts"][0]["arrival_week"], 3)
        self.assertEqual(new["snapshot"]["incoming_orders"][0]["purchase_order_id"], draft["id"])
        self.receipt(draft, 1)
        self.assertEqual(self.client.patch(f"/decisions/recommendations/{new['id']}", json={"action": "approved"}).status_code, 409)

    def test_invalid_order_dates_and_stale_drafts(self):
        draft = self.draft(self.source())
        self.post(f"/purchasing/orders/{draft['id']}/place", {"supplier_name": " ", "expected_on": REVIEW_DATE.isoformat()}, 409)
        self.post(f"/purchasing/orders/{draft['id']}/place", {"supplier_name": "Supplier", "expected_on": "2026-11-15"}, 409)
        stock = self.db.scalar(select(Inventory).where(Inventory.product_id == self.pid))
        stock.quantity_on_hand += 1
        self.db.commit()
        self.post(f"/purchasing/orders/{draft['id']}/place", {"supplier_name": "Supplier", "expected_on": REVIEW_DATE.isoformat()}, 409)
        self.assertEqual(self.db.get(PurchaseOrder, draft["id"]).status, "draft")

    def test_old_approval_cannot_create_a_new_order(self):
        rec = self.source()
        with patch("services.purchasing.date", wraps=date) as clock:
            clock.today.return_value = REVIEW_DATE + timedelta(weeks=1)
            self.post("/purchasing/orders", {"recommendation_id": rec["id"]}, 409)

    def test_receipt_validation_and_rollback(self):
        order = self.place(self.draft(self.source()))
        for quantity in (0, -1, 1.5, True):
            self.receipt(order, quantity, status=422)
        self.post(f"/purchasing/orders/{order['id']}/receipts", {"request_key": "future", "quantity": 1,
                  "received_on": "2026-11-17", "reference": "future"}, 409)
        self.assertEqual(self.stock(), 80)
        self.assertEqual(self.db.scalar(select(func.count(GoodsReceipt.id))), 0)
        with patch("services.purchasing.InventoryLog", side_effect=ValueError("Audit log failure")):
            self.receipt(order, 10, status=409)
        self.assertEqual(self.stock(), 80)
        self.assertEqual(self.db.scalar(select(func.count(GoodsReceipt.id))), 0)
        self.assertEqual(self.db.get(PurchaseOrder, order["id"]).received_quantity, 0)

    def test_candidates_pagination_order_listing_and_cancel_draft(self):
        rec = self.source(action="modified")
        response = self.client.get("/purchasing/candidates").json()
        self.assertEqual(response["total"], 1)
        self.assertIsNone(response["items"][0]["block_reason"])
        draft = self.draft(rec)
        self.assertEqual(self.client.get("/purchasing/candidates").json()["total"], 0)
        listing = self.client.get("/purchasing/orders", params={"status": "draft", "limit": 1}).json()
        self.assertEqual(listing["items"][0]["order_number"], draft["order_number"])
        self.assertEqual(self.client.get("/purchasing/orders", params={"offset": 1}).json()["items"], [])
        self.post(f"/purchasing/orders/{draft['id']}/cancel", {"reason": "Duplicate requirement"})
        self.assertEqual(self.stock(), 80)

    def test_migration_preserves_stock_and_can_downgrade(self):
        module_path = Path(__file__).resolve().parents[1] / "app/migrations/versions/b1d12eabc905_purchasing.py"
        spec = importlib.util.spec_from_file_location("purchasing_migration", module_path)
        migration = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(migration)
        self.db.close()
        with self.engine.begin() as connection:
            GoodsReceipt.__table__.drop(connection)
            PurchaseOrder.__table__.drop(connection)
            with Operations.context(MigrationContext.configure(connection)):
                migration.upgrade()
                self.assertEqual(connection.execute(select(Inventory.quantity_on_hand)).scalar(), 80)
                migration.downgrade()
                self.assertEqual(connection.execute(select(Inventory.quantity_on_hand)).scalar(), 80)

    def test_postgres_migration_sql_compiles(self):
        module_path = Path(__file__).resolve().parents[1] / "app/migrations/versions/b1d12eabc905_purchasing.py"
        spec = importlib.util.spec_from_file_location("purchasing_postgres_migration", module_path)
        migration = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(migration)
        output = StringIO()
        context = MigrationContext.configure(dialect_name="postgresql", opts={"as_sql": True, "output_buffer": output})
        with Operations.context(context):
            migration.upgrade()
            migration.downgrade()
        self.assertIn("CREATE TABLE purchase_orders", output.getvalue())
        self.assertIn("uq_receipt_delivery_reference", output.getvalue())
