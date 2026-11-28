import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
os.environ.setdefault("SECRET_KEY", "import-preview-test-key")

import models
from database.base import Base
from database.dependencies import get_db
from models.sales_import import ImportBatch, ImportRow
from routers.sales_import import router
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
        self.app.dependency_overrides[get_db] = test_db
        self.app.dependency_overrides[require_auth] = lambda: self.actor
        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)

    def upload(self, data=CSV, **headers):
        return self.client.post("/imports/preview", content=data, headers={
            "Content-Type": "text/csv", "X-Import-Source": "business-sales", **headers,
        })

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
