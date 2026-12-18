from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


DecisionAction = Literal["approved", "modified", "rejected"]
RecommendationPriority = Literal[
    "evidence_incomplete", "needs_new_assessment", "urgent_shortage", "shortage_projected",
    "excess_stock", "replenishment", "no_order_needed",
]


class ReplenishmentForecastAccuracy(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    selected_model: str
    mae: Decimal | None


class ReplenishmentForecastPrediction(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    horizon_step: int
    period_start: date
    predicted_quantity: Decimal


class ForecastEligibility(BaseModel):
    reason: str | None
    live_reason: str | None


class SafetyStockEstimate(BaseModel):
    mode: Literal["fixed", "service_level"]
    units: int
    service_level: Literal[90, 95, 99] | None = None
    weekly_rmse: str | None = None
    z_score: str | None = None
    error_source: Literal["held_out_weekly_test_rmse"] | None = None


class ReplenishmentForecastResponse(BaseModel):
    run_id: str
    product_ids: list[int] = Field(default_factory=list)
    generated_at: datetime
    as_of_date: date | None
    accuracy: ReplenishmentForecastAccuracy | None
    predictions: list[ReplenishmentForecastPrediction]
    safety_stock: SafetyStockEstimate | None = None
    eligibility: ForecastEligibility


class PolicyRequest(BaseModel):
    lead_time_weeks: int = Field(ge=1, le=25)
    review_interval_weeks: int = Field(default=1, ge=1, le=25)
    safety_stock: int = Field(default=0, ge=0)
    service_level: Literal[90, 95, 99] | None = None
    minimum_order_quantity: int = Field(default=0, ge=0)
    pack_size: int = Field(default=1, ge=1)

    @model_validator(mode="after")
    def check_horizon(self):
        if self.lead_time_weeks + self.review_interval_weeks > 26:
            raise ValueError("Protection period must fit the maximum 26-week forecast")
        return self


class SimulatedReceipt(BaseModel):
    arrival_week: int = Field(ge=1, le=26)
    quantity: int = Field(gt=0)


class RecommendationRequest(BaseModel):
    request_key: str = Field(min_length=1, max_length=100)
    run_id: str
    product_id: int = Field(gt=0)
    mode: Literal["simulation", "live"] = "simulation"
    simulated_on_hand: int | None = Field(default=None, ge=0)
    simulated_receipts: list[SimulatedReceipt] = Field(default_factory=list, max_length=100)
    confirms_no_incoming_orders: bool = False  # Accepted for older clients; incoming orders are now read from purchasing.

    @model_validator(mode="after")
    def check_mode(self):
        if self.mode == "live" and (self.simulated_on_hand is not None or self.simulated_receipts):
            raise ValueError("Live mode reads stock and incoming orders from the database; simulated inputs are not allowed")
        return self


class DecisionRequest(BaseModel):
    action: DecisionAction
    quantity: int | None = Field(default=None, ge=0)
    reason: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def check_action(self):
        if self.action == "modified" and (self.quantity is None or not (self.reason or "").strip()):
            raise ValueError("A modification requires quantity and reason")
        if self.action != "modified" and self.quantity is not None:
            raise ValueError("Only modifications accept a quantity override")
        return self
