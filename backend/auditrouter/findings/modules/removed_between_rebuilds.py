from __future__ import annotations

from decimal import Decimal

from ...evidence.figures import slot_step
from ...models import AuditSlot, Invoice
from ...money import fmt, parse_amount
from ..base import FindingModule, FindingResult


class RemovedBetweenRebuildsModule(FindingModule):
    """Work billed on the original invoice version that disappeared in a
    payer-forced rebuild: first non-credit chain slot minus the last one.
    The vendor accepted payment on the rebuilt total, so this never shows up
    as per-invoice unpaid — it is a disputed claim, rolled into the
    with-verification balance only."""
    key = "removed_between_rebuilds"

    def evaluate(self, ctx, ledger_by_invoice, duplicate_of) -> FindingResult:
        db = ctx.db
        total = Decimal("0")
        rows, chain = [], []
        invoices = db.query(Invoice).filter(Invoice.matter_id == ctx.matter.id).all()
        for inv in sorted(invoices, key=lambda x: x.number):
            if duplicate_of.get(inv.number):
                continue
            slots = (
                db.query(AuditSlot)
                .filter(AuditSlot.matter_id == ctx.matter.id, AuditSlot.invoice_id == inv.id)
                .order_by(AuditSlot.position)
                .all()
            )
            versions = [s for s in slots if "credit" not in s.label.lower()]
            if len(versions) < 2:
                continue
            first = parse_amount(versions[0].amount) or Decimal("0")
            last = parse_amount(versions[-1].amount) or Decimal("0")
            removed = first - last
            if removed <= 0:
                continue
            total += removed
            rows.append({
                "invoice": inv.number,
                "original": fmt(first), "rebuilt": fmt(last), "removed": fmt(removed),
                "versions": len(versions),
                "figure": f"fig.recon.{inv.number}.billed",
            })
            chain.append(slot_step(db, versions[0]))
            chain.append(slot_step(db, versions[-1]))
        return FindingResult(
            value=fmt(total), rows=rows, chain=chain[:20],
            verified_adj=fmt(total),  # disputed: claimed in the with-verification balance only
        )
