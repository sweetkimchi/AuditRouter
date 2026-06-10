"""SQLAlchemy models. Every domain table is matter-scoped (tenant isolation)."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base
from .ids import new_id


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Org(Base):
    __tablename__ = "orgs"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: new_id("org"))
    name: Mapped[str] = mapped_column(String)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ApiKey(Base):
    __tablename__ = "api_keys"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: new_id("key"))
    org_id: Mapped[str] = mapped_column(ForeignKey("orgs.id"))
    token: Mapped[str] = mapped_column(String, unique=True, index=True)
    label: Mapped[str] = mapped_column(String, default="default")


class Matter(Base):
    __tablename__ = "matters"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: new_id("mat"))
    org_id: Mapped[str] = mapped_column(ForeignKey("orgs.id"), index=True)
    name: Mapped[str] = mapped_column(String)
    preset: Mapped[str] = mapped_column(String, default="blank")
    paid: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Source(Base):
    """A connected evidence source (upload batch; later: m365/gmail/relativity)."""
    __tablename__ = "sources"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: new_id("src"))
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id"), index=True)
    kind: Mapped[str] = mapped_column(String, default="upload")
    filename: Mapped[str] = mapped_column(String, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Upload(Base):
    """Chunked-upload bookkeeping (resumable)."""
    __tablename__ = "uploads"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: new_id("up"))
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id"), index=True)
    filename: Mapped[str] = mapped_column(String)
    size: Mapped[int] = mapped_column(Integer)
    chunk_size: Mapped[int] = mapped_column(Integer)
    received: Mapped[list] = mapped_column(JSON, default=list)
    completed: Mapped[bool] = mapped_column(Boolean, default=False)


class Document(Base):
    """A canonical message/document, source-agnostic (the connector contract)."""
    __tablename__ = "documents"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: new_id("doc"))
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id"), index=True)
    source_id: Mapped[str] = mapped_column(ForeignKey("sources.id"))
    subject: Mapped[str] = mapped_column(String, default="")
    sender: Mapped[str] = mapped_column(String, default="")
    recipients: Mapped[str] = mapped_column(String, default="")
    date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    body_text: Mapped[str] = mapped_column(Text, default="")
    raw_key: Mapped[str] = mapped_column(String)  # storage key of RFC-822 bytes
    sha256: Mapped[str] = mapped_column(String, index=True)
    attachments: Mapped[list["Attachment"]] = relationship(back_populates="document")


class Attachment(Base):
    __tablename__ = "attachments"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: new_id("att"))
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id"), index=True)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id"), index=True)
    filename: Mapped[str] = mapped_column(String)
    content_type: Mapped[str] = mapped_column(String, default="application/octet-stream")
    size: Mapped[int] = mapped_column(Integer, default=0)
    raw_key: Mapped[str] = mapped_column(String)
    # index-stage derived data
    indexed: Mapped[bool] = mapped_column(Boolean, default=False)
    skipped_reason: Mapped[str | None] = mapped_column(String, nullable=True)
    text_excerpt: Mapped[str] = mapped_column(Text, default="")
    sheets_meta: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # {sheet: {headers, col_sums, rows}}
    # scanned-path cleanup (ingest/enhance.py): storage key of the enhanced PNG
    enhanced_key: Mapped[str | None] = mapped_column(String, nullable=True)
    # classify stage
    file_class: Mapped[str | None] = mapped_column(String, nullable=True)
    class_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    document: Mapped[Document] = relationship(back_populates="attachments")


class Ledger(Base):
    __tablename__ = "ledgers"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: new_id("led"))
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id"), index=True)
    filename: Mapped[str] = mapped_column(String)
    raw_key: Mapped[str] = mapped_column(String)
    columns: Mapped[list] = mapped_column(JSON, default=list)
    mapping: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class LedgerEntry(Base):
    __tablename__ = "ledger_entries"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: new_id("lent"))
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id"), index=True)
    ledger_id: Mapped[str] = mapped_column(ForeignKey("ledgers.id"))
    invoice_number: Mapped[str] = mapped_column(String, index=True)
    amount_paid: Mapped[str] = mapped_column(String)  # Decimal string
    paid_date: Mapped[str | None] = mapped_column(String, nullable=True)
    third_party_amount: Mapped[str | None] = mapped_column(String, nullable=True)
    row_index: Mapped[int] = mapped_column(Integer)  # 0-based data-row index in source file
    raw_row: Mapped[dict] = mapped_column(JSON, default=dict)


class Invoice(Base):
    __tablename__ = "invoices"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: new_id("inv"))
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id"), index=True)
    number: Mapped[str] = mapped_column(String, index=True)
    status: Mapped[str] = mapped_column(String, default="pending")
    approved_total: Mapped[str | None] = mapped_column(String, nullable=True)
    approved_provenance: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class Assignment(Base):
    """email -> invoice match (stage 2)."""
    __tablename__ = "assignments"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: new_id("asg"))
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id"), index=True)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id"), index=True)
    invoice_id: Mapped[str] = mapped_column(ForeignKey("invoices.id"), index=True)
    confidence: Mapped[float] = mapped_column(Float, default=1.0)
    rationale: Mapped[str] = mapped_column(String, default="")


class AuditSlot(Base):
    """One slot (v1..vN) in an invoice's audit chain.

    The LLM names the source (document/attachment/sheet/cells or column);
    `amount` is ALWAYS re-derived deterministically by money.signed_sum.
    """
    __tablename__ = "audit_slots"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: new_id("slot"))
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id"), index=True)
    invoice_id: Mapped[str] = mapped_column(ForeignKey("invoices.id"), index=True)
    position: Mapped[int] = mapped_column(Integer)  # 1 => v1
    label: Mapped[str] = mapped_column(String, default="")
    kind: Mapped[str] = mapped_column(String, default="sheet")  # sheet | quote | pdf
    document_id: Mapped[str | None] = mapped_column(String, nullable=True)
    attachment_id: Mapped[str | None] = mapped_column(String, nullable=True)
    sheet: Mapped[str | None] = mapped_column(String, nullable=True)
    cells: Mapped[list | None] = mapped_column(JSON, nullable=True)   # ["F2","F3"]
    quote: Mapped[str | None] = mapped_column(String, nullable=True)  # for kind=quote
    page: Mapped[int | None] = mapped_column(Integer, nullable=True)  # for kind=pdf
    amount: Mapped[str] = mapped_column(String, default="0.00")


class LineItem(Base):
    """Normalized invoice line for the de-dup comparison (preset.dedup_key)."""
    __tablename__ = "line_items"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: new_id("line"))
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id"), index=True)
    invoice_id: Mapped[str] = mapped_column(ForeignKey("invoices.id"), index=True)
    attachment_id: Mapped[str | None] = mapped_column(String, nullable=True)
    person: Mapped[str] = mapped_column(String, default="")
    units: Mapped[str] = mapped_column(String, default="")
    service_date: Mapped[str] = mapped_column(String, default="")
    line_type: Mapped[str] = mapped_column(String, default="")
    amount: Mapped[str] = mapped_column(String, default="0.00")
    row_ref: Mapped[str] = mapped_column(String, default="")  # e.g. "Detail!A5:F5"

    def dedup_tuple(self, key_fields: list[str]) -> tuple:
        return tuple(getattr(self, f, "") for f in key_fields)


class Reconciliation(Base):
    __tablename__ = "reconciliations"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: new_id("rec"))
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id"), index=True)
    invoice_id: Mapped[str] = mapped_column(ForeignKey("invoices.id"), unique=True)
    billed: Mapped[str] = mapped_column(String, default="0.00")
    paid: Mapped[str] = mapped_column(String, default="0.00")
    unpaid: Mapped[str] = mapped_column(String, default="0.00")
    verification: Mapped[str] = mapped_column(String, default="NO_FILE")  # MATCH|DIFFER|NO_FILE
    duplicate_of: Mapped[str | None] = mapped_column(String, nullable=True)  # invoice number


class Finding(Base):
    __tablename__ = "findings"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: new_id("fnd"))
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id"), index=True)
    module: Mapped[str] = mapped_column(String)
    title: Mapped[str] = mapped_column(String)
    description: Mapped[str] = mapped_column(Text, default="")
    value: Mapped[str] = mapped_column(String, default="0.00")
    figure_id: Mapped[str] = mapped_column(String)
    rows: Mapped[list] = mapped_column(JSON, default=list)


class Figure(Base):
    """The provenance registry: every number anywhere resolves here.

    chain is a list of steps; each step is renderable by the evidence viewer:
    {"type": "slot"|"email"|"ledger_row"|"pdf", ...}
    """
    __tablename__ = "figures"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: new_id("fig"))
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id"), index=True)
    figure_id: Mapped[str] = mapped_column(String, index=True)  # stable e.g. fig.recon.INV-1001.billed
    label: Mapped[str] = mapped_column(String, default="")
    value: Mapped[str] = mapped_column(String, default="0.00")
    chain: Mapped[list] = mapped_column(JSON, default=list)


class RouteDecision(Base):
    """One routed LLM request: which model, what importance tier, and why.
    The product's auditability applies to itself — the routing log is the
    proof that requests are routed by importance."""
    __tablename__ = "route_decisions"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: new_id("rte"))
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id"), index=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), index=True)
    task: Mapped[str] = mapped_column(String)        # match | extract | extract_scanned | classify | classify_scanned
    item: Mapped[str] = mapped_column(String)        # what was routed (subject / invoice / filename)
    model: Mapped[str] = mapped_column(String)
    provider: Mapped[str] = mapped_column(String)    # anthropic | mock
    importance: Mapped[str] = mapped_column(String)  # critical | high | standard | bulk
    reason: Mapped[str] = mapped_column(String)
    est_cost_usd: Mapped[str] = mapped_column(String, default="0.00")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Run(Base):
    __tablename__ = "runs"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: new_id("run"))
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id"), index=True)
    status: Mapped[str] = mapped_column(String, default="queued")  # queued|running|succeeded|failed
    stages: Mapped[list] = mapped_column(JSON, default=list)
    estimate: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    coverage: Mapped[dict] = mapped_column(JSON, default=dict)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Export(Base):
    __tablename__ = "exports"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: new_id("exp"))
    matter_id: Mapped[str] = mapped_column(ForeignKey("matters.id"), index=True)
    files: Mapped[list] = mapped_column(JSON, default=list)  # ["master.xlsx", ...] under exports/<id>/
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
