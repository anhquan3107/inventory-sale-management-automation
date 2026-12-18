import os
import sys
import unittest
from decimal import Decimal
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
os.environ.setdefault("SECRET_KEY", "import-preview-test-key")

import models
from database.base import Base
from database.dependencies import get_db
from models.sales_import import ImportBatch, ImportInvoice, ImportRow
from routers.sales_import import router
from routers.sales_read import router as sales_read_router
from utils.security.bearer import require_auth


CSV = (
    "invoice_no,sku,quantity,unit_price,order_date,sales_channel\n"
    "0001,COF,2,12.50,2020-11-16T10:00:00Z,ONLINE\n"
    "0001,TEA,1,8.40,2020-11-16T17:00:00+07:00,ONLINE\n"
).encode()


class ImportPreviewTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False},
        )
        self.addCleanup(self.engine.dispose)

        @event.listens_for(self.engine, "connect")
        def enable_foreign_keys(connection, _):
            connection.execute("PRAGMA foreign_keys=ON")

        Base.metadata.create_all(self.engine)
        with Session(self.engine) as db:
            db.add_all([
                models.User(id=1, username="admin", email="admin@test.invalid", password_hash="test", role="admin"),
                models.User(id=2, username="staff", email="staff@test.invalid", password_hash="test", role="staff"),
                models.User(id=3, username="inactive", email="inactive@test.invalid", password_hash="test",
                            role="admin", is_active=False),
                models.Product(sku="COF", name="Coffee", unit_price=90),
                models.Product(sku="TEA", name="Tea", unit_price=90),
            ])
            db.commit()

        def test_db():
            with Session(self.engine) as session:
                yield session

        self.actor = {"sub": "1", "role": "admin"}
        self.app = FastAPI()
        self.app.include_router(router)
        self.app.include_router(sales_read_router)
        self.app.dependency_overrides[get_db] = test_db
        self.app.dependency_overrides[require_auth] = lambda: self.actor
        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)

    def upload(self, data=CSV, **headers):
        return self.client.post("/imports/preview", content=data, headers={
            "Content-Type": "text/csv", "X-Import-Source": "business-sales", **headers,
        })

    def m5(self, item="A", sku="COF", quantities="2,0,3", price="2.50"):
        data = {"store": "CA_1", "items": {item: sku},
                "sales": f"item_id,store_id,cat_id,dept_id,state_id,d_1,d_2,d_3\n{item},CA_1,F,F1,CA,{quantities}",
                "calendar": "d,date,wm_yr_wk\nd_1,2020-11-16,1\nd_2,2020-11-17,1\nd_3,2020-11-18,1",
                "prices": f"item_id,store_id,wm_yr_wk,sell_price\n{item},CA_1,1,{price}"}
        return self.client.post("/imports/m5/preview", json=data)

    def test_m5_review_commit_and_replay(self):
        response = self.m5()
        self.assertEqual(response.status_code, 201, response.text)
        batch = response.json()
        self.assertEqual(batch["report"]["row_count"], 3)
        self.assertEqual(batch["report"]["invoice_breakdown"]["new"], 2)
        stale = self.m5().json()
        committed = self.commit_batch(batch["id"])
        self.assertEqual(committed.status_code, 200, committed.text)
        self.assertEqual(committed.json()["commit_summary"]["imported_total"], "12.50")
        self.assertEqual(self.commit_batch(batch["id"]).json(), committed.json())
        self.assertEqual(self.commit_batch(stale["id"]).status_code, 409)
        self.assertEqual(self.m5(sku="").json()["report"]["invoice_breakdown"]["duplicate"], 2)
        self.assertEqual(self.m5(sku="TEA").status_code, 422)
        self.assertEqual(self.m5(price="1.222").status_code, 422)
        for quantities in ["0,0,3", "2,1,3", "9,0,3"]:
            conflict = self.m5(quantities=quantities).json()
            self.assertEqual(conflict["status"], "blocked")
            self.assertEqual(self.commit_batch(conflict["id"]).status_code, 409)
        self.assertEqual(self.m5(price="3").json()["report"]["error_count"], 2)
        self.assertEqual(self.upload().json()["status"], "blocked")
        with Session(self.engine) as db:
            from services.historical_sales import historical_sales
            report = historical_sales(db, None, None, None, "daily", 10, 0)
            self.assertEqual(report["summary"]["total_units"], 5)
            self.assertEqual(report["summary"]["daily_records"], 3)
            self.assertEqual(db.scalar(select(func.count()).select_from(models.InventoryLog)), 0)
            self.assertEqual(db.scalar(select(func.count()).select_from(models.Inventory)), 0)

    def test_m5_extension_supplies_weekly_forecast(self):
        from services.forecast_data_prep import get_history
        self.commit_batch(self.m5().json()["id"])
        data = {"store": "CA_1", "items": {"A": ""},
                "sales": "item_id,store_id,cat_id,dept_id,state_id,d_1,d_2,d_3,d_4\nA,CA_1,F,F1,CA,2,0,0,4",
                "calendar": "d,date,wm_yr_wk\nd_1,2020-11-19,1\nd_2,2020-11-20,1\nd_3,2020-11-21,2\nd_4,2020-11-22,2",
                "prices": "item_id,store_id,wm_yr_wk,sell_price\nA,CA_1,1,2.50\nA,CA_1,2,3.00"}
        preview = self.client.post("/imports/m5/preview", json=data)
        self.assertEqual(preview.status_code, 201, preview.text)
        result = self.commit_batch(preview.json()["id"])
        self.assertEqual(result.status_code, 200, result.text)
        with Session(self.engine) as db:
            product_id = db.scalar(select(models.Product.id).where(models.Product.sku == "COF"))
            history = get_history(db, product_id, "weekly", datetime(2020, 11, 23).date())
            self.assertEqual(history["status"], "ready")
            self.assertEqual(history["rows"][0]["quantity"], 11)
            self.assertEqual(history["rows"][0]["unit_price"], 2.50)
            self.assertEqual(history["configuration"]["item_id"], "A")

    def test_m5_seed_identity_and_existing_store_day(self):
        batch = self.m5().json()
        self.commit_batch(batch["id"])
        with Session(self.engine) as db:
            coverage = db.scalar(select(models.ForecastCoverage))
            coverage.configuration = {k: v for k, v in coverage.configuration.items() if k != "upload_origin"}
            db.query(ImportInvoice).delete()
            db.commit()
        catalog = self.client.get("/imports/m5/catalog").json()[0]
        self.assertEqual((catalog["orders"], catalog["items"]), (2, ["A"]))
        duplicate = self.m5(sku="").json()
        self.assertEqual(duplicate["report"]["m5"]["new_days"], 0)
        other = self.m5(item="B", sku="TEA").json()
        result = self.commit_batch(other["id"]).json()
        self.assertEqual(result["commit_summary"]["imported_items"], 2)
        with Session(self.engine) as db:
            self.assertEqual(db.scalar(select(func.count()).select_from(models.SalesOrder)), 2)
            self.assertEqual(db.scalar(select(func.sum(models.SalesOrder.total_amount))), Decimal("25.00"))

    def test_ready_preview_history_and_paginated_rows(self):
        response = self.upload()
        self.assertEqual(response.status_code, 201, response.text)
        batch = response.json()
        self.assertEqual(batch["status"], "ready")
        self.assertEqual(batch["uploaded_by_user_id"], 1)
        self.assertEqual(batch["report"]["eligible_invoice_count"], 1)
        path = f"/imports/{batch['id']}"
        self.assertEqual(self.client.get(path).json(), batch)
        self.assertEqual(self.client.get("/imports").json()["items"], [batch])
        page = self.client.get(f"{path}/rows?limit=1").json()
        self.assertEqual(page["next_offset"], 1)
        self.assertEqual(page["items"][0]["normalized"]["unit_price"], "12.50")
        self.assertEqual(page["items"][0]["normalized"]["invoice_no"], "0001")
        second = self.client.get(f"{path}/rows?limit=1&offset=1").json()
        self.assertEqual(second["items"][0]["row_number"], 3)
        self.assertIsNone(second["next_offset"])
        for offset, price in enumerate(("8.40", "12.50")):
            response = self.client.get(f"{path}/rows", params={"sort_by": "price", "limit": 1, "offset": offset})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["items"][0]["normalized"]["unit_price"], price)
        with Session(self.engine) as db:
            for model in (models.SalesOrder, models.SalesItem, models.Inventory, models.InventoryLog,
                          models.ForecastCoverage):
                self.assertEqual(db.scalar(select(func.count()).select_from(model)), 0)

    def test_blocked_preview_keeps_row_diagnostics(self):
        response = self.upload(CSV.replace(b",TEA,", b",missing,"))
        self.assertEqual(response.status_code, 201, response.text)
        batch = response.json()
        self.assertEqual(batch["status"], "blocked")
        self.assertEqual(batch["report"]["error_count"], 1)
        self.assertEqual(batch["report"]["eligible_invoice_count"], 0)
        rows = self.client.get(f"/imports/{batch['id']}/rows").json()["items"]
        self.assertEqual(rows[1]["issues"][0]["code"], "unknown_sku")
        self.assertIsNone(rows[1]["normalized"])

    def test_sources_returns_the_configured_upload_allowlist(self):
        with patch("routers.sales_import.SOURCE_SYSTEMS", frozenset({"retail", "online"})):
            response = self.client.get("/imports/sources")
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json(), {"sources": ["online", "retail"]})
            self.assertEqual(self.upload(**{"X-Import-Source": "online"}).status_code, 201)
            self.assertEqual(self.upload().status_code, 422)
            for actor_id in ("2", "3"):
                self.actor = {"sub": actor_id, "role": "admin"}
                self.assertEqual(self.client.get("/imports/sources").status_code, 403)

    def test_authorization_and_upload_contract(self):
        batch_id = self.upload().json()["id"]
        for actor_id in ("2", "3"):
            self.actor = {"sub": actor_id, "role": "admin"}
            self.assertEqual(self.upload().status_code, 403)
            for path in ("/imports", f"/imports/{batch_id}", f"/imports/{batch_id}/rows"):
                self.assertEqual(self.client.get(path).status_code, 403)
        self.actor = {"sub": "1", "role": "admin"}
        self.app.dependency_overrides.pop(require_auth)
        self.assertEqual(self.upload().status_code, 401)
        self.app.dependency_overrides[require_auth] = lambda: self.actor
        self.assertEqual(self.upload(**{"X-Import-Source": "random"}).status_code, 422)
        self.assertEqual(self.upload(**{"Content-Type": "application/json"}).status_code, 415)
        self.assertEqual(self.upload(**{"X-Import-Mapping": '{"sku":"sku","sku":"other"}'}).status_code, 422)
        with patch("routers.sales_import.MAX_BYTES", 1):
            self.assertEqual(self.upload().status_code, 413)
        with Session(self.engine) as db:
            self.assertEqual(db.scalar(select(func.count()).select_from(ImportBatch)), 1)

    def test_expired_preview_is_hidden_and_removed_with_rows(self):
        batch_id = self.upload().json()["id"]
        with Session(self.engine) as db:
            db.get(ImportBatch, batch_id).expires_at = datetime.now(timezone.utc) - timedelta(days=1)
            db.commit()
        self.assertEqual(self.client.get(f"/imports/{batch_id}").status_code, 404)
        self.assertEqual(self.client.get("/imports").json()["items"], [])
        self.assertEqual(self.upload().status_code, 201)
        with Session(self.engine) as db:
            self.assertIsNone(db.get(ImportBatch, batch_id))
            self.assertIsNone(db.get(ImportRow, (batch_id, 2)))

    def commit_batch(self, batch_id, key="confirm-001", **options):
        return self.client.post(f"/imports/{batch_id}/commit", json={"request_key": key, **options})

    def coverage(self, first="2020-11-09", last="2020-11-15"):
        with Session(self.engine) as db:
            product_id = db.scalar(select(models.Product.id).where(models.Product.sku == "COF"))
        return {
            "product_id": product_id, "observed_from": first, "observed_through": last,
            "product_tracked_from": "2020-11-01", "confirms_complete_sales": True,
            "confirms_product_tracked": True, "assumptions": "Complete daily records, including zero-sales days.",
        }

    def test_coverage_create_extend_retry_and_provenance(self):
        original = self.upload(CSV.replace(b"0001,", b"0000,").replace(b"2020-11-16", b"2020-11-12")).json()["id"]
        response = self.commit_batch(original, coverage=[self.coverage()])
        self.assertEqual(response.status_code, 200, response.text)
        first = response.json()["coverage_changes"][0]
        self.assertIsNone(first["previous"])
        extension = self.upload().json()["id"]
        confirmation = self.coverage("2020-11-16", "2020-11-22")
        response = self.commit_batch(extension, coverage=[confirmation])
        self.assertEqual(response.status_code, 200, response.text)
        batch = response.json()
        change = batch["coverage_changes"][0]
        self.assertEqual(change["previous"], first["current"])
        self.assertEqual((change["current"]["observed_from"], change["current"]["observed_through"]),
                         ("2020-11-09", "2020-11-22"))
        self.assertEqual(change["current"]["configuration"]["sales_import_batch_ids"], sorted([original, extension]))
        self.assertEqual(change["current"]["configuration"]["confirmed_by_user_id"], 1)
        self.assertEqual(self.commit_batch(extension, coverage=[confirmation]).json(), batch)
        self.assertEqual(self.commit_batch(extension).json()["detail"]["code"], "commit_payload_changed")
        self.assertEqual(self.client.get(f"/imports/{extension}").json(), batch)

    def test_sales_backfill_revises_covered_data_without_reconfirming_dates(self):
        inside = CSV.replace(b"2020-11-16", b"2020-11-12")
        original = self.upload(inside).json()["id"]
        first = self.commit_batch(original, coverage=[self.coverage()]).json()["coverage_changes"][0]["current"]
        new_data = inside.replace(b"0001,", b"0002,")
        backfill = self.upload(new_data).json()["id"]
        response = self.commit_batch(backfill)
        self.assertEqual(response.status_code, 200, response.text)
        change, = response.json()["coverage_changes"]
        self.assertEqual(change["previous"], first)
        current = change["current"]
        for field in ("observed_from", "observed_through", "source"):
            self.assertEqual(current[field], first[field])
        self.assertEqual(current["dataset_version"], f"import:{backfill}")
        config = current["configuration"]
        self.assertEqual(config["confirmation_batch_id"], original)
        self.assertEqual(config["sales_import_batch_ids"], sorted([original, backfill]))
        self.assertEqual(config["last_data_revision"]["reason"], "historical_sales_backfill")
        self.assertEqual(self.commit_batch(backfill).json(), response.json())
        duplicate = self.upload(new_data).json()["id"]
        outside = self.upload(CSV.replace(b"0001,", b"0003,")).json()["id"]
        for batch_id in (duplicate, outside):
            result = self.commit_batch(batch_id)
            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual(result.json()["coverage_changes"], [])
        with Session(self.engine) as db:
            self.assertEqual(db.scalar(select(models.ForecastCoverage.dataset_version)), f"import:{backfill}")

    def test_coverage_failure_rolls_back_sales_and_allows_plain_commit(self):
        original = self.upload(CSV.replace(b"0001,", b"0000,").replace(b"2020-11-16", b"2020-11-12")).json()["id"]
        self.assertEqual(self.commit_batch(original, coverage=[self.coverage()]).status_code, 200)
        extension = self.upload().json()["id"]
        response = self.commit_batch(extension, coverage=[self.coverage("2020-11-17", "2020-11-22")])
        self.assertEqual(response.json()["detail"]["code"], "coverage_gap")
        with Session(self.engine) as db:
            self.assertEqual(db.get(ImportBatch, extension).status, "ready")
            self.assertEqual(db.scalar(select(func.count()).select_from(models.SalesOrder)), 1)
            self.assertEqual(db.scalar(select(models.ForecastCoverage.dataset_version)), f"import:{original}")
        response = self.commit_batch(extension)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["coverage_changes"], [])

    def test_duplicate_only_commit_can_declare_coverage_but_mixed_sales_cannot(self):
        self.assertEqual(self.commit_batch(self.upload().json()["id"]).status_code, 200)
        batch_id = self.upload().json()["id"]
        declaration = self.coverage("2020-11-16", "2020-11-22")
        today = datetime.now(timezone.utc).date().isoformat()
        self.assertEqual(
            self.commit_batch(batch_id, coverage=[{**declaration, "observed_through": today}]).status_code, 422,
        )
        self.assertEqual(
            self.commit_batch(batch_id, coverage=[{**declaration, "confirms_complete_sales": False}]).status_code, 422,
        )
        with Session(self.engine) as db:
            order = models.SalesOrder(order_date=datetime(2020, 11, 17, tzinfo=timezone.utc),
                                      sales_channel="OFFLINE", total_amount=10)
            db.add(order)
            db.flush()
            db.add(models.SalesItem(sales_order_id=order.id, product_id=declaration["product_id"],
                                    quantity=1, unit_price=10, line_total=10))
            order_id = order.id
            db.commit()
        response = self.commit_batch(batch_id, coverage=[declaration])
        self.assertEqual(response.json()["detail"]["code"], "coverage_mixed_sales")
        with Session(self.engine) as db:
            db.delete(db.scalar(select(models.SalesItem).where(models.SalesItem.sales_order_id == order_id)))
            db.flush()
            db.delete(db.get(models.SalesOrder, order_id))
            db.commit()
        response = self.commit_batch(batch_id, coverage=[declaration])
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["commit_summary"]["duplicate_invoices"], 1)
        self.assertEqual(response.json()["commit_summary"]["imported_invoices"], 0)
        self.assertEqual(len(response.json()["coverage_changes"]), 1)

    def test_commit_totals_retry_and_stock_preservation(self):
        data = CSV + b"0002,COF,3,12.50,2020-11-18T11:00:00Z,OFFLINE\n"
        batch_id = self.upload(data).json()["id"]
        with Session(self.engine) as db:
            product_id = db.scalar(select(models.Product.id).where(models.Product.sku == "COF"))
            db.add(models.Inventory(product_id=product_id, quantity_on_hand=10))
            db.add(models.InventoryLog(
                product_id=product_id, change_quantity=10, quantity_before=0,
                quantity_after=10, log_type="RESTOCK",
            ))
            db.commit()

        response = self.commit_batch(batch_id)
        self.assertEqual(response.status_code, 200, response.text)
        batch = response.json()
        self.assertEqual(batch["status"], "committed")
        self.assertEqual(batch["committed_by_user_id"], 1)
        self.assertEqual(batch["commit_summary"], {
            "imported_invoices": 2, "duplicate_invoices": 0, "imported_items": 3, "imported_total": "70.90",
        })
        self.assertEqual(self.commit_batch(batch_id).json(), batch)
        self.assertEqual(self.commit_batch(batch_id, "different").json()["detail"]["code"], "already_committed")
        self.assertEqual(self.client.get(f"/imports/{batch_id}").json(), batch)
        self.assertEqual(self.client.get("/imports").json()["items"], [batch])
        with Session(self.engine) as db:
            self.assertEqual(db.scalars(select(models.SalesOrder.total_amount).order_by(models.SalesOrder.id)).all(),
                             [Decimal("33.40"), Decimal("37.50")])
            self.assertEqual(db.scalar(select(func.count()).select_from(ImportInvoice)), 2)
            self.assertEqual(db.scalar(select(func.count()).select_from(models.SalesItem)), 3)
            self.assertEqual(db.scalar(select(models.Inventory.quantity_on_hand)), 10)
            self.assertEqual(db.scalars(select(models.InventoryLog.log_type)).all(), ["RESTOCK"])
            self.assertEqual(db.scalar(select(func.count()).select_from(models.ForecastCoverage)), 0)

    def test_sales_page_sorts_and_counts_filtered_orders_before_paging(self):
        with Session(self.engine) as db:
            product = db.scalar(select(models.Product).where(models.Product.sku == "COF"))

            def order(day, channel, price):
                return models.SalesOrder(
                    order_date=datetime(2020, 11, day, tzinfo=timezone.utc),
                    sales_channel=channel,
                    total_amount=price,
                    items=[models.SalesItem(product_id=product.id, quantity=1,
                                            unit_price=price, line_total=price)],
                )

            first = order(19, "OFFLINE", Decimal("2.00"))
            second = order(18, "OFFLINE", Decimal("10.00"))
            excluded = order(20, "ONLINE", Decimal("1.00"))
            db.add_all([first, second, excluded])
            db.commit()
            first_id, second_id, product_id = first.id, second.id, product.id

        filters = {"product_id": product_id, "sales_channel": "OFFLINE", "limit": 1}
        for sort, expected in (
            ({"sort": "added"}, [second_id, first_id]),
            ({"sort": "date"}, [first_id, second_id]),
            ({"sort_by": "amount", "sort_direction": "asc"}, [first_id, second_id]),
            ({"sort_by": "amount", "sort_direction": "desc"}, [second_id, first_id]),
        ):
            for offset, order_id in enumerate(expected):
                response = self.client.get("/sales/page", params={**filters, **sort, "offset": offset})
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()["total"], 2)
                self.assertEqual([item["id"] for item in response.json()["items"]], [order_id])

    def test_overlapping_exports_and_changed_invoice(self):
        original_id = self.upload().json()["id"]
        preview_rows = self.client.get(f"/imports/{original_id}/rows").json()["items"]
        self.assertEqual([row["sales_order_id"] for row in preview_rows], [None, None])
        self.assertEqual(self.commit_batch(original_id).status_code, 200)
        original_rows = self.client.get(f"/imports/{original_id}/rows").json()["items"]
        order_id = original_rows[0]["sales_order_id"]
        self.assertIsInstance(order_id, int)
        self.assertEqual(original_rows[1]["sales_order_id"], order_id)
        sales = self.client.get("/sales")
        self.assertEqual(sales.status_code, 200, sales.text)
        self.assertIn(order_id, [order["id"] for order in sales.json()])
        detail = self.client.get(f"/sales/{order_id}")
        self.assertEqual(detail.status_code, 200, detail.text)
        self.assertEqual(detail.json()["id"], order_id)
        self.assertEqual(len(detail.json()["items"]), 2)
        with Session(self.engine) as db:
            self.assertEqual(db.get(ImportInvoice, ("business-sales", "0001")).sales_order_id, order_id)
        header, coffee, tea = CSV.splitlines(keepends=True)
        second = b"0002,COF,1,1.00,2020-11-18T11:00:00Z,OFFLINE\n"
        preview = self.upload(header + tea + second + coffee).json()
        self.assertEqual(preview["report"]["invoice_breakdown"], {"new": 1, "duplicate": 1, "conflicting": 0})
        summary = self.commit_batch(preview["id"]).json()["commit_summary"]
        rows = self.client.get(f"/imports/{preview['id']}/rows?limit=2").json()["items"]
        self.assertEqual(rows[0]["sales_order_id"], order_id)
        self.assertIsInstance(rows[1]["sales_order_id"], int)
        self.assertNotEqual(rows[1]["sales_order_id"], order_id)
        self.assertEqual(summary, {
            "imported_invoices": 1, "duplicate_invoices": 1, "imported_items": 1, "imported_total": "1.00",
        })
        new_invoice = b"0000,COF,1,1.00,2020-11-18T11:00:00Z,OFFLINE\n"
        changed = header + new_invoice + coffee.replace(b"12.50", b"12.51") + tea
        preview = self.upload(changed).json()
        batch_id = preview["id"]
        self.assertEqual(preview["status"], "blocked")
        self.assertEqual(preview["report"]["invoice_breakdown"], {"new": 1, "duplicate": 0, "conflicting": 1})
        self.assertEqual(preview["report"]["error_count"], 1)
        rows = self.client.get(f"/imports/{batch_id}/rows").json()["items"]
        self.assertEqual(rows[1]["issues"][0]["code"], "invoice_conflict")
        self.assertEqual(self.commit_batch(batch_id).json()["detail"]["code"], "batch_not_ready")
        with Session(self.engine) as db:
            self.assertEqual(db.get(ImportBatch, batch_id).status, "blocked")
            self.assertIsNone(db.get(ImportInvoice, ("business-sales", "0000")))
            self.assertEqual(db.scalar(select(func.count()).select_from(models.SalesOrder)), 2)

    def test_commit_rechecks_invoices_after_preview(self):
        changed = self.upload(CSV.replace(b"12.50", b"12.51")).json()
        duplicate = self.upload().json()
        self.assertEqual(changed["report"]["invoice_breakdown"], {"new": 1, "duplicate": 0, "conflicting": 0})
        self.assertEqual(self.commit_batch(self.upload().json()["id"]).status_code, 200)
        response = self.commit_batch(changed["id"])
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"]["code"], "invoice_conflict")
        response = self.commit_batch(duplicate["id"])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["commit_summary"]["duplicate_invoices"], 1)

    def test_stale_preview_and_admin_permissions(self):
        blocked = self.upload(CSV.replace(b",TEA,", b",missing,")).json()["id"]
        self.assertEqual(self.commit_batch(blocked).json()["detail"]["code"], "batch_not_ready")
        batch_id = self.upload().json()["id"]
        self.actor = {"sub": "2", "role": "admin"}
        self.assertEqual(self.commit_batch(batch_id).status_code, 403)
        self.actor = {"sub": "1", "role": "admin"}
        with Session(self.engine) as db:
            db.scalar(select(models.Product).where(models.Product.sku == "TEA")).is_active = False
            db.commit()
        self.assertEqual(self.commit_batch(batch_id).json()["detail"]["code"], "stale_products")
        with Session(self.engine) as db:
            row = db.get(ImportRow, (batch_id, 2))
            row.normalized = {**row.normalized, "quantity": 9}
            db.commit()
        self.assertEqual(self.commit_batch(batch_id).json()["detail"]["code"], "stale_preview")
        with Session(self.engine) as db:
            self.assertEqual(db.scalar(select(func.count()).select_from(models.SalesOrder)), 0)

    def test_database_failure_rolls_back_inserted_order_and_audit(self):
        batch_id = self.upload().json()["id"]

        def fail_items(session, *_):
            if any(isinstance(row, models.SalesItem) for row in session.new):
                self.assertEqual(session.scalar(select(func.count()).select_from(models.SalesOrder)), 1)
                raise IntegrityError("test insert", None, RuntimeError("simulated failure"))

        event.listen(Session, "before_flush", fail_items)
        try:
            self.assertEqual(self.commit_batch(batch_id).json()["detail"]["code"], "commit_integrity_conflict")
        finally:
            event.remove(Session, "before_flush", fail_items)
        with Session(self.engine) as db:
            self.assertEqual(db.get(ImportBatch, batch_id).status, "ready")
            for model in (ImportInvoice, models.SalesOrder, models.SalesItem):
                self.assertEqual(db.scalar(select(func.count()).select_from(model)), 0)
        self.assertEqual(self.commit_batch(batch_id).status_code, 200)
