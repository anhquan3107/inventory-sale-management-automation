from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ImportIssue(BaseModel):
    code: str
    message: str
    row: int | None
    field: str | None
    warning: bool


class InvoiceBreakdown(BaseModel):
    new: int
    duplicate: int
    conflicting: int


class PreviewReport(BaseModel):
    m5: dict | None = None
    headers: list[str]
    row_count: int
    valid_row_count: int
    eligible_invoice_count: int
    invoice_breakdown: InvoiceBreakdown | None = None
    error_count: int
    warning_count: int
    issues: list[ImportIssue]


class CoverageConfirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: int = Field(gt=0, le=2_147_483_647)
    observed_from: date
    observed_through: date
    product_tracked_from: date
    confirms_complete_sales: Literal[True]
    confirms_product_tracked: Literal[True]
    assumptions: str = Field(min_length=1, max_length=500, pattern=r"\S")

    @model_validator(mode="after")
    def validate_window(self):
        if not self.product_tracked_from <= self.observed_from <= self.observed_through:
            raise ValueError("Use an ordered observation window on or after the confirmed tracking start.")
        if "\x00" in self.assumptions or any(0xD800 <= ord(char) <= 0xDFFF for char in self.assumptions):
            raise ValueError("Use valid text for assumptions.")
        return self


class ImportCommitRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_key: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9._:-]+$")
    coverage: list[CoverageConfirmation] = Field(default_factory=list, max_length=200)

    @model_validator(mode="after")
    def unique_products(self):
        if len({entry.product_id for entry in self.coverage}) != len(self.coverage):
            raise ValueError("Confirm coverage at most once per product.")
        return self


class CoverageSnapshot(BaseModel):
    observed_from: date
    observed_through: date
    source: str
    dataset_version: str
    configuration: dict


class CoverageChange(BaseModel):
    product_id: int
    previous: CoverageSnapshot | None
    current: CoverageSnapshot


class ImportCommitSummary(BaseModel):
    imported_invoices: int
    duplicate_invoices: int
    imported_items: int
    imported_total: str


class ImportPreview(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    source_system: str
    file_name: str | None
    file_sha256: str
    parser_version: int
    mapping: dict[str, str]
    status: Literal["ready", "blocked", "committed"]
    report: PreviewReport
    uploaded_by_user_id: int
    created_at: datetime
    expires_at: datetime
    committed_at: datetime | None
    committed_by_user_id: int | None
    commit_summary: ImportCommitSummary | None
    coverage_changes: list[CoverageChange]


class ImportPreviewRow(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    row_number: int
    normalized: dict | None
    issues: list[ImportIssue]
    sales_order_id: int | None = None


class ImportSources(BaseModel):
    sources: list[str]


class ImportPreviewPage(BaseModel):
    items: list[ImportPreview]
    next_offset: int | None


class ImportRowPage(BaseModel):
    items: list[ImportPreviewRow]
    next_offset: int | None
