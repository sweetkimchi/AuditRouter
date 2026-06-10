"""Stage 6 — Recover dropped attachments: files the junk filters skipped whose
names say final/approved/revised get re-indexed (logged to coverage), and their
parent documents matched to invoices by normalized filename.
"""
from __future__ import annotations

import re

from ...models import Assignment, Attachment, Invoice
from ..orchestrator import StageContext
from .index import index_attachment

_RESCUE_RE = re.compile(r"final|approved|revised", re.I)


def _normalize(name: str) -> str:
    n = name.lower()
    n = re.sub(r"^(fwd?|re)[_\- ]+", "", n)            # strip mail prefixes
    n = re.sub(r"[\s_\-]+", "", n)                       # collapse separators
    n = re.sub(r"(\d)0+(\d{3,})", r"\1\2", n)            # zero-pad variants
    return n


def run(ctx: StageContext) -> None:
    db = ctx.db
    skipped = (
        db.query(Attachment)
        .filter(Attachment.matter_id == ctx.matter.id, Attachment.skipped_reason.is_not(None))
        .all()
    )
    recovered = 0
    invoices = db.query(Invoice).filter(Invoice.matter_id == ctx.matter.id).all()
    for att in skipped:
        if not _RESCUE_RE.search(att.filename):
            continue
        att.skipped_reason = None
        att.indexed = False
        index_attachment(ctx, att, apply_filename_filters=False)
        if att.skipped_reason:  # still unreadable
            continue
        recovered += 1
        ctx.add_skip("recovered previously-skipped file", att.filename)
        norm = _normalize(att.filename)
        for inv in invoices:
            if _normalize(inv.number) in norm:
                exists = (
                    db.query(Assignment)
                    .filter(Assignment.matter_id == ctx.matter.id,
                            Assignment.document_id == att.document_id,
                            Assignment.invoice_id == inv.id)
                    .first()
                )
                if not exists:
                    db.add(Assignment(
                        matter_id=ctx.matter.id, document_id=att.document_id,
                        invoice_id=inv.id, confidence=0.6,
                        rationale="recovered by filename normalization",
                    ))
    db.commit()
    ctx.set_coverage("recovered_files", recovered)
    ctx.progress(1.0, f"{recovered} files recovered")
