from datetime import date, timedelta
from decimal import Decimal

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from test_forecast_dss import DatabaseFixture
from database.dependencies import get_db
from models.forecast_evidence import ForecastCoverage
from models.inventory import Inventory
from models.inventory_log import InventoryLog
from models.product import Product
from models.sales_order import SalesOrder
from routers.historical_sales import router
from utils.security.bearer import require_auth


class HistoricalSalesTests(DatabaseFixture):
    def setUp(self):
        super().setUp()
        self.first = self.product()
        self.second = Product(sku="M5-OTHER", name="Other M5", unit_price=Decimal(1), is_active=True)
        self.non_m5 = Product(sku="NOT-M5", name="Other source", unit_price=Decimal(1), is_active=True)
        self.db.add_all([self.second, self.non_m5])
        self.db.flush()
        start = date(2024, 12, 29)
        for product in (self.first, self.second, self.non_m5):
            self.db.add(ForecastCoverage(product_id=product.id, observed_from=start,
                observed_through=start + timedelta(days=0 if product == self.second else 8), source="m5" if product != self.non_m5 else "synthetic",
                dataset_version="test-v1", configuration={"store_id": "CA_1", "item_id": product.sku, "history_store": "sales_items"}))
        for offset in range(1, 9):
            self.sale(self.first.id, start + timedelta(days=offset), offset)
        self.sale(self.second.id, start, 50)
        self.sale(self.non_m5.id, start, 1000)
        for order in self.db.scalars(select(SalesOrder)):
            order.sales_channel = "OFFLINE"
            order.external_reference = f"M5/CA_1/test-{order.id}"
        self.db.add(Inventory(product_id=self.first.id, quantity_on_hand=77))
        self.sale(self.first.id, start, 999)
        self.db.scalar(select(SalesOrder).order_by(SalesOrder.id.desc())).sales_channel = "OFFLINE"
        self.db.commit()
        app = FastAPI()
        app.include_router(router)
        app.dependency_overrides[get_db] = lambda: self.db
        self.app = app
        app.dependency_overrides[require_auth] = lambda: {"sub": "1", "role": "admin"}
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def get(self, **params):
        response = self.client.get("/historical-sales", params=params)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_product_catalog_is_m5_only_and_has_real_bounds(self):
        rows = self.client.get("/historical-sales/products").json()
        self.assertEqual(len(rows), 2)
        row = next(row for row in rows if row["product_id"] == self.first.id)
        self.assertEqual(row["daily_records"], 9)
        self.assertEqual(row["observed_through"], "2025-01-06")
        self.assertEqual(row["store_id"], "CA_1")

    def test_daily_pagination_summary_and_zero_observations(self):
        page = self.get(limit=2)
        self.assertEqual(page["total"], 10)
        self.assertEqual(page["summary"]["total_units"], 86)
        self.assertEqual(page["summary"]["daily_records"], 10)
        self.assertEqual(page["summary"]["products"], 2)
        self.assertEqual(page["summary"]["calendar_days"], 9)
        self.assertEqual(len(page["items"]), 2)
        all_rows = self.get(limit=200)["items"]
        self.assertTrue(any(row["quantity"] == 0 for row in all_rows))
        self.assertEqual(len(self.get(offset=999)["items"]), 0)
        self.assertEqual(self.get(offset=999)["summary"], page["summary"])

    def test_filters_are_inclusive_and_precede_aggregation(self):
        page = self.get(product_id=self.first.id, date_from="2024-12-30", date_to="2024-12-31", granularity="weekly")
        self.assertEqual(page["summary"]["total_units"], 3)
        row = page["items"][0]
        self.assertEqual(row["period_start"], "2024-12-30")
        self.assertEqual(row["period_end"], "2025-01-05")
        self.assertEqual(row["observed_days"], 2)
        self.assertTrue(row["is_partial"])

    def test_sort_applies_to_all_aggregated_periods_before_paging(self):
        params = {"product_id": self.first.id, "granularity": "weekly", "limit": 1}
        top = self.get(**params, sort_by="quantity", sort_direction="desc")
        self.assertEqual(top["items"][0]["quantity"], 28)
        self.assertEqual(top["summary"]["total_units"], 36)
        self.assertEqual(self.get(**params, sort_by="quantity", sort_direction="desc", offset=1)["items"][0]["quantity"], 8)
        self.assertTrue(self.get(**params, sort_by="coverage", sort_direction="desc")["items"][0]["is_partial"])
        self.assertFalse(self.get(**params, sort_by="coverage", sort_direction="asc")["items"][0]["is_partial"])

    def test_weekly_boundaries_and_complete_period(self):
        page = self.get(product_id=self.first.id, granularity="weekly")
        self.assertEqual(page["total"], 3)
        rows = {row["period_start"]: row for row in page["items"]}
        self.assertEqual(rows["2024-12-30"]["quantity"], 28)
        self.assertFalse(rows["2024-12-30"]["is_partial"])
        self.assertTrue(rows["2024-12-23"]["is_partial"])
        self.assertEqual(sum(row["quantity"] for row in rows.values()), 36)

    def test_monthly_totals_match_daily_and_weekly(self):
        page = self.get(product_id=self.first.id, granularity="monthly")
        self.assertEqual(page["total"], 2)
        rows = {row["period_start"]: row for row in page["items"]}
        self.assertEqual(rows["2024-12-01"]["quantity"], 3)
        self.assertEqual(rows["2025-01-01"]["quantity"], 33)
        self.assertEqual(rows["2025-01-01"]["period_end"], "2025-01-31")
        for granularity in ("daily", "weekly", "monthly"):
            result = self.get(granularity=granularity, limit=200)
            self.assertEqual(sum(row["quantity"] for row in result["items"]), 86)

    def test_invalid_filters_and_missing_products(self):
        for params in ({"date_from": "2025-01-02", "date_to": "2025-01-01"},
                       {"granularity": "yearly"}, {"limit": 0}, {"offset": -1},
                       {"date_from": "not-a-date"}, {"product_id": 0}):
            self.assertEqual(self.client.get("/historical-sales", params=params).status_code, 422)
        for pid in (999, self.non_m5.id):
            self.assertEqual(self.client.get("/historical-sales", params={"product_id": pid}).status_code, 404)

    def test_empty_range_does_not_invent_zeros(self):
        page = self.get(date_from="2030-01-01")
        self.assertEqual(page["items"], [])
        self.assertEqual(page["summary"]["total_units"], 0)
        self.assertIsNone(page["summary"]["observed_from"])

    def test_reads_do_not_change_inventory_orders_or_logs(self):
        for granularity in ("daily", "weekly", "monthly"):
            self.get(granularity=granularity)
        self.assertEqual(self.db.scalar(select(Inventory.quantity_on_hand)), 77)
        self.assertEqual(self.db.scalar(select(func.count()).select_from(SalesOrder)), 11)
        self.assertEqual(self.db.scalar(select(func.count()).select_from(InventoryLog)), 0)
        self.assertEqual(self.client.post("/historical-sales", json={}).status_code, 405)

    def test_authentication_is_required(self):
        del self.app.dependency_overrides[require_auth]
        self.assertIn(self.client.get("/historical-sales").status_code, (401, 403))
        self.assertIn(self.client.get("/historical-sales/products").status_code, (401, 403))
