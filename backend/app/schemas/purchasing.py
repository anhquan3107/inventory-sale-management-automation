from datetime import date
from pydantic import BaseModel, Field


class DraftRequest(BaseModel):
    recommendation_id: int = Field(gt=0)


class OrderRequest(BaseModel):
    supplier_name: str = Field(min_length=1, max_length=200)
    expected_on: date


class ReceiptRequest(BaseModel):
    request_key: str = Field(min_length=1, max_length=100)
    quantity: int = Field(gt=0, strict=True)
    received_on: date
    reference: str = Field(min_length=1, max_length=200)


class CancelRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=2000)
