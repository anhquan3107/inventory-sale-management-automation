from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, JSON, String, func
from sqlalchemy.orm import Mapped, mapped_column

from database.base import Base


class ImportBatch(Base):
    __tablename__ = "import_batches"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    source_system: Mapped[str] = mapped_column(String(64))
    file_name: Mapped[str | None] = mapped_column(String(160))
    file_sha256: Mapped[str] = mapped_column(String(64))
    parser_version: Mapped[int]
    mapping: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20))
    report: Mapped[dict] = mapped_column(JSON)
    uploaded_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    committed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    committed_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    commit_request_key: Mapped[str | None] = mapped_column(String(100))
    commit_summary: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))

    @property
    def coverage_changes(self) -> list[dict]:
        return (self.commit_summary or {}).get("coverage_changes", [])


class ImportRow(Base):
    __tablename__ = "import_rows"

    batch_id: Mapped[str] = mapped_column(ForeignKey("import_batches.id", ondelete="CASCADE"), primary_key=True)
    row_number: Mapped[int] = mapped_column(primary_key=True)
    normalized: Mapped[dict | None] = mapped_column(JSON)
    issues: Mapped[list] = mapped_column(JSON)


class ImportInvoice(Base):
    __tablename__ = "import_invoices"

    source_system: Mapped[str] = mapped_column(String(64), primary_key=True)
    invoice_no: Mapped[str] = mapped_column(String(160), primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(64))
    sales_order_id: Mapped[int] = mapped_column(ForeignKey("sales_orders.id"), unique=True)
    batch_id: Mapped[str] = mapped_column(ForeignKey("import_batches.id"), index=True)
