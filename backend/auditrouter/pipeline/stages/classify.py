"""Stage 7 — Classify every indexed file. Resumable by construction: only
attachments with file_class IS NULL are sent to the provider.
"""
from __future__ import annotations

from ...llm.router import log_decision, route
from ...models import Attachment
from ..orchestrator import StageContext
from .extract import _SCANNED_SUFFIXES


def run(ctx: StageContext) -> None:
    db = ctx.db
    pending = (
        db.query(Attachment)
        .filter(
            Attachment.matter_id == ctx.matter.id,
            Attachment.file_class.is_(None),
            Attachment.skipped_reason.is_(None),
        )
        .all()
    )
    total = len(pending) or 1
    for i, att in enumerate(pending, start=1):
        excerpt = att.text_excerpt or ""
        if att.sheets_meta:
            excerpt = "; ".join(
                f"sheet {name}: {', '.join(meta.get('headers', {}).values())}"
                for name, meta in att.sheets_meta.items()
            )
        scanned = (
            att.filename.lower().endswith(_SCANNED_SUFFIXES)
            and not excerpt.strip() and not att.sheets_meta
        )
        decision = log_decision(
            db, matter_id=ctx.matter.id, run_id=ctx.run.id, provider=ctx.provider.name,
            decision=route("classify", scanned=scanned), item=att.filename,
        )
        result = ctx.provider.classify_file(ctx.preset, att.filename, excerpt,
                                            model=decision.execution_model())
        att.file_class = result.label
        att.class_confidence = result.confidence
        if i % 10 == 0 or i == len(pending):
            db.commit()
            ctx.progress(i / total, f"{i}/{len(pending)}")
    db.commit()
    ctx.progress(1.0, f"{len(pending)} files classified")
