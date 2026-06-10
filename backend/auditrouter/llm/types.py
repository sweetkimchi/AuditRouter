"""Structured-output models. Every LLM response that drives a dollar figure is
a *plan* naming sources — never a number the pipeline trusts directly.
"""
from __future__ import annotations

from pydantic import BaseModel, Field


class MatchResult(BaseModel):
    """Which invoices an email concerns."""
    invoice_numbers: list[str] = Field(default_factory=list)
    confidence: float = 1.0
    rationale: str = ""


class PlanSlot(BaseModel):
    """One audit-chain slot. Names the exact source; code does the math."""
    label: str = Field(description="e.g. 'Original invoice', 'Rebuilt invoice v2'")
    document_id: str
    attachment_id: str | None = None
    sheet: str | None = None
    columns: list[str] = Field(default_factory=list, description="column letters to sum, e.g. ['F','G']")
    cells: list[str] = Field(default_factory=list, description="explicit cell refs, e.g. ['F2','F9']")
    quote: str | None = Field(default=None, description="verbatim quote when amount comes from email/pdf text")
    quoted_amount: str | None = Field(default=None, description="amount as it appears in the quote; verified by code")
    page: int | None = None


class ExtractionPlan(BaseModel):
    """The audit chain v1..vN for one invoice, in chronological order."""
    slots: list[PlanSlot] = Field(default_factory=list)
    notes: str = ""


class FileClassification(BaseModel):
    label: str = Field(
        description="one of: original_invoice|audit|approved_final|credit_memo|supplement|receipt|timecard|other"
    )
    confidence: float = 1.0


VALID_FILE_CLASSES = {
    "original_invoice", "audit", "approved_final", "credit_memo",
    "supplement", "receipt", "timecard", "other",
}
