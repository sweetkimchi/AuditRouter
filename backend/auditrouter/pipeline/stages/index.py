"""Stage 1 — Index: derive text/sheet metadata for every attachment, applying
preset junk filters. Every skip is logged to coverage — never silent.
"""
from __future__ import annotations

import re

from ...ingest import pdfs, sheets
from ...ingest.enhance import enhance_scan
from ...models import Attachment
from ...storage import storage
from ..orchestrator import StageContext

_SCAN_NAME_RE = re.compile(r"scan|receipt", re.I)


def _maybe_enhance(att: Attachment, data: bytes) -> None:
    """Scanned path: produce a cleaned PNG for photographed/scanned sources —
    PDFs with no text layer, and raster images named like scans/receipts.
    (Clean screenshots are left alone; grayscaling them would destroy meaning.)"""
    name = att.filename.lower()
    is_textless_pdf = name.endswith(".pdf") and not (att.text_excerpt or "").strip()
    is_scan_image = name.endswith((".png", ".jpg", ".jpeg", ".tif", ".tiff")) and _SCAN_NAME_RE.search(name)
    if not (is_textless_pdf or is_scan_image):
        return
    result = enhance_scan(data, att.filename)
    if result:
        original_png, enhanced_png = result
        storage.put(att.matter_id, f"enhanced/{att.id}.original.png", original_png)
        key = f"enhanced/{att.id}.png"
        storage.put(att.matter_id, key, enhanced_png)
        att.enhanced_key = key


def index_attachment(ctx: StageContext, att: Attachment, *, apply_filename_filters: bool = True) -> None:
    filters = ctx.preset.index_filters
    name = att.filename.lower()

    if att.size > filters.skip_attachment_over_mb * 1024 * 1024:
        att.skipped_reason = f"attachment > {filters.skip_attachment_over_mb}MB"
        ctx.add_skip(att.skipped_reason, att.filename)
        att.indexed = True
        return
    if apply_filename_filters:  # the recover stage re-indexes past these on purpose
        for pattern in filters.skip_filename_patterns:
            if re.search(pattern, att.filename):
                att.skipped_reason = f"junk filename ({pattern})"
                ctx.add_skip(att.skipped_reason, att.filename)
                att.indexed = True
                return

    data = storage.get(att.matter_id, att.raw_key)
    try:
        if name.endswith(".xlsx"):
            att.sheets_meta = sheets.sheets_meta(data)
            att.text_excerpt = ""
        elif name.endswith(".pdf"):
            text, pages, truncated = pdfs.pdf_text(data, filters.max_pdf_pages)
            att.text_excerpt = text[:20000]
            if truncated:
                ctx.add_skip(f"pdf pages capped at {filters.max_pdf_pages} (has {pages})", att.filename)
        elif name.endswith((".txt", ".csv", ".md")):
            att.text_excerpt = data.decode(errors="replace")[:20000]
        _maybe_enhance(att, data)
    except Exception as e:  # unreadable file is a coverage event, not a crash
        att.skipped_reason = f"unreadable: {e}"
        ctx.add_skip(att.skipped_reason, att.filename)
    att.indexed = True


def run(ctx: StageContext) -> None:
    pending = (
        ctx.db.query(Attachment)
        .filter(Attachment.matter_id == ctx.matter.id, Attachment.indexed.is_(False))
        .all()
    )
    total = len(pending) or 1
    for i, att in enumerate(pending, start=1):
        index_attachment(ctx, att)
        if i % 10 == 0 or i == len(pending):
            ctx.progress(i / total, f"{i}/{len(pending)} attachments")
    ctx.db.commit()
    ctx.progress(1.0, f"{len(pending)} attachments indexed")
