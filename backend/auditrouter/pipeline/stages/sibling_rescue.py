"""Stage 4 — Sibling rescue: invoices that ended stage 3 with zero slots get a
last chance from prose evidence in their thread ("Original Invoice Total: $X"
labels on supplements/children).
"""
from __future__ import annotations

import re

from ...models import Assignment, AuditSlot, Document, Invoice
from ...money import fmt, parse_amount
from ..orchestrator import StageContext

_TOTAL_RE = re.compile(r"Original Invoice Total:\s*\$?([\d,]+(?:\.\d{2})?)", re.I)


def run(ctx: StageContext) -> None:
    db = ctx.db
    have_slots = {
        inv_id for (inv_id,) in db.query(AuditSlot.invoice_id).filter(AuditSlot.matter_id == ctx.matter.id)
    }
    rescued = 0
    invoices = db.query(Invoice).filter(Invoice.matter_id == ctx.matter.id).all()
    for inv in invoices:
        if inv.id in have_slots:
            continue
        doc_ids = [
            a.document_id for a in db.query(Assignment)
            .filter(Assignment.matter_id == ctx.matter.id, Assignment.invoice_id == inv.id)
        ]
        for doc in db.query(Document).filter(Document.id.in_(doc_ids)) if doc_ids else []:
            haystacks = [doc.body_text] + [a.text_excerpt or "" for a in doc.attachments]
            for text in haystacks:
                m = _TOTAL_RE.search(text or "")
                if m:
                    amount = parse_amount(m.group(1))
                    if amount is None:
                        continue
                    db.add(AuditSlot(
                        matter_id=ctx.matter.id, invoice_id=inv.id, position=1,
                        label="Original total quoted on sibling document", kind="quote",
                        document_id=doc.id, quote=m.group(0), amount=fmt(amount),
                    ))
                    rescued += 1
                    break
            else:
                continue
            break
    db.commit()
    ctx.set_coverage("sibling_rescued", rescued)
    ctx.progress(1.0, f"{rescued} invoices rescued")
