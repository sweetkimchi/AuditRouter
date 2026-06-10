"""Figure registry: every number the product asserts gets a stable figure_id and
a provenance chain renderable by the evidence viewer.

Chain step shapes (the frontend contract — see docs/API.md):
  {"type": "slot",       "slot": "v2", "label", "amount", "document_id",
   "attachment_id", "sheet", "cells": [...], "sum_check"}
  {"type": "email",      "document_id", "subject", "from", "date", "quote"}
  {"type": "ledger_row", "row_index", "column", "value"}
  {"type": "pdf",        "attachment_id", "page"}
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from ..models import AuditSlot, Document, Figure, LedgerEntry


def record_figure(db: Session, matter_id: str, figure_id: str, label: str,
                  value: str, chain: list[dict]) -> None:
    existing = (
        db.query(Figure)
        .filter(Figure.matter_id == matter_id, Figure.figure_id == figure_id)
        .first()
    )
    if existing:
        existing.label, existing.value, existing.chain = label, value, chain
    else:
        db.add(Figure(matter_id=matter_id, figure_id=figure_id, label=label,
                      value=value, chain=chain))


def slot_step(db: Session, slot: AuditSlot) -> dict:
    step = {
        "type": "slot", "slot": f"v{slot.position}", "label": slot.label,
        "amount": slot.amount, "document_id": slot.document_id,
        "attachment_id": slot.attachment_id, "sheet": slot.sheet,
        "cells": slot.cells or [], "sum_check": slot.amount,
    }
    if slot.kind == "quote" and slot.attachment_id:
        # quote came from an attachment's text layer — render the PDF itself
        step["type"] = "pdf"
        step["quote"] = slot.quote
        step["page"] = slot.page or 1
    elif slot.kind == "quote":
        step["type"] = "email"
        step["quote"] = slot.quote
        doc = db.get(Document, slot.document_id) if slot.document_id else None
        if doc:
            step.update(subject=doc.subject, **{"from": doc.sender},
                        date=doc.date.isoformat() if doc.date else None)
    elif slot.kind == "pdf":
        step["type"] = "pdf"
        step["page"] = slot.page or 1
    return step


def email_step(doc: Document, quote: str | None = None) -> dict:
    return {
        "type": "email", "document_id": doc.id, "subject": doc.subject,
        "from": doc.sender, "date": doc.date.isoformat() if doc.date else None,
        "quote": quote,
    }


def ledger_step(entry: LedgerEntry, column: str = "amount_paid") -> dict:
    return {
        "type": "ledger_row", "row_index": entry.row_index, "column": column,
        "value": entry.amount_paid if column == "amount_paid" else (entry.third_party_amount or ""),
        "invoice": entry.invoice_number,
    }
