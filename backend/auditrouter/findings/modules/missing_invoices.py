from __future__ import annotations

from decimal import Decimal

from ...evidence.figures import email_step
from ...models import Assignment, AuditSlot, Document, Invoice
from ...money import fmt, parse_amount
from ..base import FindingModule, FindingResult


class MissingInvoicesModule(FindingModule):
    """Invoices with corpus evidence (matched mail / an extracted chain) but no
    row in the payer's ledger — they billed it; the payer has no record of paying it."""
    key = "missing_invoices"

    def evaluate(self, ctx, ledger_by_invoice, duplicate_of) -> FindingResult:
        db = ctx.db
        total = Decimal("0")
        rows, chain = [], []
        invoices = db.query(Invoice).filter(Invoice.matter_id == ctx.matter.id).all()
        for inv in invoices:
            if inv.number in ledger_by_invoice or duplicate_of.get(inv.number):
                continue
            assignments = db.query(Assignment).filter(
                Assignment.matter_id == ctx.matter.id, Assignment.invoice_id == inv.id
            ).count()
            if assignments == 0:
                continue
            slots = (db.query(AuditSlot)
                     .filter(AuditSlot.matter_id == ctx.matter.id, AuditSlot.invoice_id == inv.id)
                     .order_by(AuditSlot.position).all())
            billed = parse_amount(slots[-1].amount) if slots else None
            if billed:
                total += billed
            rows.append({
                "invoice": inv.number, "corpus_documents": assignments,
                "billed": fmt(billed) if billed else "unknown",
                "figure": f"fig.recon.{inv.number}.billed",
            })
            doc = (db.query(Document).join(Assignment, Assignment.document_id == Document.id)
                   .filter(Assignment.invoice_id == inv.id).first())
            if doc:
                chain.append(email_step(doc))
        return FindingResult(value=fmt(total), rows=rows, chain=chain[:20])
