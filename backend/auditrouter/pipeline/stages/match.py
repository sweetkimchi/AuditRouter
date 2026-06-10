"""Stage 2 — Match each email to invoice(s). I/O-bound: bounded thread pool
over provider calls (the Anthropic provider prompt-caches the invoice universe,
so call 2..N read the cached prefix). Idempotent: documents that already have
assignments are skipped, so a resumed run continues where it stopped.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from ...config import settings
from ...llm.router import log_decision, route
from ...models import Assignment, Attachment, Document, Invoice
from ..orchestrator import StageContext


def run(ctx: StageContext) -> None:
    db = ctx.db
    invoices = db.query(Invoice).filter(Invoice.matter_id == ctx.matter.id).all()
    by_number = {inv.number: inv for inv in invoices}
    universe = sorted(by_number.keys())
    if not universe:
        raise RuntimeError("invoice universe is empty — add invoices before running")

    assigned_doc_ids = {
        d for (d,) in db.query(Assignment.document_id).filter(Assignment.matter_id == ctx.matter.id)
    }
    docs = [
        d for d in db.query(Document).filter(Document.matter_id == ctx.matter.id)
        if d.id not in assigned_doc_ids
    ]
    att_names: dict[str, list[str]] = {}
    for att in db.query(Attachment).filter(Attachment.matter_id == ctx.matter.id):
        att_names.setdefault(att.document_id, []).append(att.filename)

    # route once (all match calls share a tier), log one decision per request
    decision = route("match")
    for doc in docs:
        log_decision(db, matter_id=ctx.matter.id, run_id=ctx.run.id,
                     provider=ctx.provider.name, decision=decision,
                     item=doc.subject or "(no subject)")
    db.commit()

    def call(doc: Document):
        return doc, ctx.provider.match_document(
            ctx.preset, universe, doc.subject, doc.body_text, att_names.get(doc.id, []),
            model=decision.execution_model(),
        )

    total = len(docs) or 1
    done = 0
    unmatched = 0
    with ThreadPoolExecutor(max_workers=settings.match_concurrency) as pool:
        for doc, result in pool.map(call, docs):
            if not result.invoice_numbers:
                unmatched += 1
            for number in result.invoice_numbers:
                inv = by_number.get(number)
                if inv is None:
                    continue
                db.add(Assignment(
                    matter_id=ctx.matter.id, document_id=doc.id, invoice_id=inv.id,
                    confidence=result.confidence, rationale=result.rationale[:500],
                ))
            done += 1
            if done % 5 == 0 or done == len(docs):
                db.commit()
                ctx.progress(done / total, f"{done}/{len(docs)}")
    db.commit()

    # unmatched-review queue size, surfaced in coverage (never hidden)
    all_assigned = {
        d for (d,) in db.query(Assignment.document_id).filter(Assignment.matter_id == ctx.matter.id)
    }
    total_docs = db.query(Document).filter(Document.matter_id == ctx.matter.id).count()
    ctx.set_coverage("unmatched_documents", total_docs - len(all_assigned))
    ctx.progress(1.0, f"{len(docs)} matched, {unmatched} unmatched this pass")
