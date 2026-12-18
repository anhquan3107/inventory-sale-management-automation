from datetime import date

from sqlalchemy import String, cast, func, select
from sqlalchemy.orm import Session

from models.forecast_run import ForecastRun
from models.replenishment import InventoryRecommendation
from services.replenishment import recommendation_priority, recommendation_query, serialize_recommendation


def batch_catalog(run_id: str | None, from_date: date | None, to_date: date | None):
    row = InventoryRecommendation
    # Older runs can have a review date in their saved recommendations only.
    snapshot_date = func.max(func.nullif(row.snapshot["decision_date"].as_string(), ""))
    review_date = func.coalesce(cast(ForecastRun.as_of_date, String), snapshot_date).label("review_date")
    query = (
        select(ForecastRun.id, ForecastRun.run_id, review_date)
        .join(row, row.run_ref_id == ForecastRun.id)
        .where(ForecastRun.status == "completed", row.snapshot["archived"].as_boolean().is_not(True))
        .group_by(ForecastRun.id, ForecastRun.run_id, ForecastRun.as_of_date)
    )
    if run_id is not None:
        query = query.where(ForecastRun.run_id == run_id)
    if from_date is not None and to_date is not None:
        query = query.having(review_date.between(from_date.isoformat(), to_date.isoformat()))
    return query


def list_report_batches(db: Session, from_date: date | None, to_date: date | None):
    catalog = batch_catalog(None, from_date, to_date).subquery()
    query = select(catalog).order_by(catalog.c.review_date.desc().nulls_last(), catalog.c.id.desc())
    return db.execute(query).mappings().all()


def load_batch_report(db: Session, run_id: str | None, from_date: date | None, to_date: date | None):
    catalog = batch_catalog(run_id, from_date, to_date).subquery()
    row = InventoryRecommendation
    query = (
        recommendation_query()
        .join(catalog, catalog.c.id == row.run_ref_id)
        .add_columns(catalog.c.run_id, catalog.c.review_date)
        .order_by(catalog.c.review_date.desc().nulls_last(), catalog.c.id.desc(), row.id.desc())
    )
    batches = {}
    for recommendation, decision, product, policy, stock, public_run_id, review_date in db.execute(query):
        batch_id = recommendation.run_ref_id
        if batch_id not in batches:
            batches[batch_id] = {
                "id": batch_id, "run_id": public_run_id, "review_date": review_date,
                "items": [], "counts": {"pending": 0, "approved": 0, "modified": 0, "rejected": 0},
            }
        batch = batches[batch_id]
        item = serialize_recommendation(
            recommendation, decision, product, policy, stock,
            db=db if recommendation.status == "pending" else None,
        )
        snapshot = item["snapshot"]
        item["priority"] = recommendation_priority(item)
        item["snapshot"] = {field: snapshot[field] for field in ("forecast", "model", "result", "diagnostics")
                            if field in snapshot}
        item["product_name"] = product.name if product else "Unavailable product"
        item["product_sku"] = product.sku if product else ""
        batch["items"].append(item)
        batch["counts"][recommendation.status] += 1
    return list(batches.values())
