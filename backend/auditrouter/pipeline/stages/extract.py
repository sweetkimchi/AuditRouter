"""Stage 3 — Agentic extraction. Per invoice, the LLM reads the whole thread
(message bodies + attachment sheet/column metadata) and emits a structured PLAN
naming the exact source for each audit-chain slot. Python then re-derives every
amount deterministically (signed arithmetic) from the named cells/columns.

The thread-context format below is a contract shared with MockProvider.
"""
from __future__ import annotations

from ...ingest import sheets
from ...llm.router import log_decision, route
from ...llm.types import PlanSlot
from ...models import Assignment, Attachment, AuditSlot, Document, Invoice
from ...money import fmt, parse_amount, signed_sum
from ...storage import storage
from ..orchestrator import StageContext

_SCANNED_SUFFIXES = (".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff")


def _has_scanned_source(docs: list[Document]) -> bool:
    """A PDF/image attachment with no extractable text layer = scanned path."""
    for doc in docs:
        for att in doc.attachments:
            if att.skipped_reason or not att.indexed:
                continue
            if att.filename.lower().endswith(_SCANNED_SUFFIXES) and not (att.text_excerpt or "").strip():
                return True
    return False


def build_thread_context(db, matter_id: str, docs: list[Document]) -> str:
    parts: list[str] = []
    for doc in docs:
        parts.append(f"=== MESSAGE {doc.id} ===")
        parts.append(f"DATE: {doc.date.isoformat() if doc.date else 'unknown'}")
        parts.append(f"FROM: {doc.sender}")
        parts.append(f"SUBJECT: {doc.subject}")
        parts.append("BODY:")
        parts.append(doc.body_text[:4000])
        for att in doc.attachments:
            if att.skipped_reason:
                continue
            parts.append(f"--- ATTACHMENT {att.id}: {att.filename} ---")
            if att.sheets_meta:
                for sheet_name, meta in att.sheets_meta.items():
                    headers = ", ".join(f"{k}: {v}" for k, v in meta.get("headers", {}).items())
                    sums = ", ".join(f"{k}: {v}" for k, v in meta.get("col_sums", {}).items())
                    parts.append(
                        f"SHEET {sheet_name}: headers={{{headers}}}; col_sums={{{sums}}}; rows={meta.get('rows', 0)}"
                    )
            elif att.text_excerpt:
                parts.append(f"EXCERPT: {att.text_excerpt[:1500]}")
        parts.append("")
    return "\n".join(parts)


def resolve_slot_amount(ctx: StageContext, slot: PlanSlot, docs_by_id: dict[str, Document]):
    """Deterministic re-derivation. Returns (amount_str, kind, resolved_cells) or None
    if the named source doesn't check out (logged to coverage)."""
    if slot.attachment_id and slot.sheet:
        att = ctx.db.get(Attachment, slot.attachment_id)
        if att is None or att.matter_id != ctx.matter.id:
            return None
        data = storage.get(ctx.matter.id, att.raw_key)
        refs = list(slot.cells)
        for col in slot.columns:
            refs.extend(sheets.column_cells(data, slot.sheet, col))
        refs = list(dict.fromkeys(refs))
        if not refs:
            return None
        values = sheets.cell_values(data, slot.sheet, refs)
        return fmt(signed_sum(values)), "sheet", refs

    if slot.quote and slot.quoted_amount and slot.document_id in docs_by_id:
        # verify the quote actually appears in the named source — code checks the LLM
        doc = docs_by_id[slot.document_id]
        haystacks = [doc.body_text] + [a.text_excerpt or "" for a in doc.attachments]
        anchor = slot.quote.strip()[:60]
        if anchor and any(anchor in h for h in haystacks):
            amount = parse_amount(slot.quoted_amount)
            if amount is not None:
                return fmt(amount), "quote", []
    return None


def run(ctx: StageContext) -> None:
    db = ctx.db
    invoices = db.query(Invoice).filter(Invoice.matter_id == ctx.matter.id).all()
    have_slots = {
        inv_id for (inv_id,) in db.query(AuditSlot.invoice_id).filter(AuditSlot.matter_id == ctx.matter.id)
    }
    todo = [inv for inv in invoices if inv.id not in have_slots]
    total = len(todo) or 1

    for i, inv in enumerate(todo, start=1):
        doc_ids = [
            a.document_id for a in db.query(Assignment)
            .filter(Assignment.matter_id == ctx.matter.id, Assignment.invoice_id == inv.id)
        ]
        docs = (
            db.query(Document).filter(Document.id.in_(doc_ids)).all() if doc_ids else []
        )
        docs.sort(key=lambda d: (d.date is None, d.date))
        if not docs:
            ctx.progress(i / total, f"{inv.number}: no matched mail")
            continue

        context = build_thread_context(db, ctx.matter.id, docs)
        decision = log_decision(
            db, matter_id=ctx.matter.id, run_id=ctx.run.id, provider=ctx.provider.name,
            decision=route("extract", scanned=_has_scanned_source(docs)),
            item=f"{inv.number} ({len(docs)} messages)",
        )
        plan = ctx.provider.plan_extraction(ctx.preset, inv.number, context,
                                            model=decision.execution_model())
        docs_by_id = {d.id: d for d in docs}

        position = 0
        for slot in plan.slots:
            resolved = resolve_slot_amount(ctx, slot, docs_by_id)
            if resolved is None:
                ctx.add_skip("extraction slot did not verify against source", f"{inv.number}: {slot.label}")
                continue
            amount, kind, refs = resolved
            position += 1
            db.add(AuditSlot(
                matter_id=ctx.matter.id, invoice_id=inv.id, position=position,
                label=slot.label, kind=kind,
                document_id=slot.document_id, attachment_id=slot.attachment_id,
                sheet=slot.sheet, cells=refs, quote=slot.quote, page=slot.page,
                amount=amount,
            ))
        db.commit()
        ctx.progress(i / total, f"{i}/{len(todo)} invoices planned")
    ctx.progress(1.0, f"{len(todo)} invoices extracted")
