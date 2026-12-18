from datetime import datetime

from pydantic import BaseModel

from schemas.inventory_exceptions import ReviewStatus
from schemas.replenishment import DecisionAction, RecommendationPriority


class BatchReportOption(BaseModel):
    id: int
    run_id: str
    review_date: str | None


class BatchReportDecision(BaseModel):
    action: DecisionAction
    quantity: int
    reason: str | None
    user_id: int
    created_at: datetime


class BatchReportRecommendation(BaseModel):
    id: int
    product_name: str
    product_sku: str
    suggested_quantity: int
    status: ReviewStatus
    decision: BatchReportDecision | None
    priority: RecommendationPriority
    review_block_reason: str | None
    snapshot: dict


class BatchReportBatch(BatchReportOption):
    items: list[BatchReportRecommendation]
    counts: dict[ReviewStatus, int]
