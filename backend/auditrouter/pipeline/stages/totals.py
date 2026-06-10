"""Stage 8 — Authoritative grand totals: open each invoice xlsx directly and sum
amount_due PLUS adjustments (net of the payer's line-item reductions) using the
preset's column names — never the LLM's eyeballed number.

Also extracts normalized line items for the de-dup comparison.
"""
from __future__ import annotations

import io

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

from ...ingest import sheets
from ...models import Assignment, Attachment, Invoice, LineItem
from ...money import fmt, parse_amount, signed_sum
from ...storage import storage
from ..orchestrator import StageContext

_CLASS_PRIORITY = {"approved_final": 0, "original_invoice": 1}

_LINE_FIELD_HINTS = {
    "person": ["nurse", "name", "person", "employee", "provider"],
    "units": ["units", "qty", "quantity", "hours"],
    "service_date": ["service_date", "date", "service date"],
    "line_type": ["line_type", "type", "line type", "category"],
}


def _candidate_attachments(ctx: StageContext, inv: Invoice) -> list[Attachment]:
    db = ctx.db
    doc_ids = [
        a.document_id for a in db.query(Assignment)
        .filter(Assignment.matter_id == ctx.matter.id, Assignment.invoice_id == inv.id)
    ]
    if not doc_ids:
        return []
    atts = (
        db.query(Attachment)
        .filter(
            Attachment.matter_id == ctx.matter.id,
            Attachment.document_id.in_(doc_ids),
            Attachment.sheets_meta.is_not(None),
            Attachment.skipped_reason.is_(None),
        )
        .all()
    )
    atts = [a for a in atts if inv.number.lower() in a.filename.lower()]
    atts.sort(key=lambda a: (_CLASS_PRIORITY.get(a.file_class or "", 9), a.filename))
    return atts


def _extract_line_items(ctx: StageContext, inv: Invoice, att: Attachment, data: bytes) -> None:
    db = ctx.db
    db.query(LineItem).filter(
        LineItem.matter_id == ctx.matter.id, LineItem.invoice_id == inv.id
    ).delete()
    wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    try:
        for sheet_name, meta in (att.sheets_meta or {}).items():
            headers: dict[str, str] = meta.get("headers", {})
            field_cols: dict[str, str] = {}
            for field, hints in _LINE_FIELD_HINTS.items():
                col = sheets.find_header_column(meta, hints + [ctx.preset.person_field_label])
                if col:
                    field_cols[field] = col
            amount_col = sheets.find_header_column(meta, ctx.preset.grand_total.amount_columns)
            if len(field_cols) < 3 or not amount_col:
                continue
            ws = wb[sheet_name]
            for r_idx, row in enumerate(
                ws.iter_rows(min_row=2, max_row=2000, max_col=sheets.MAX_GRID_COLS), start=2
            ):
                # read-only mode yields EmptyCell without .column — use position
                cells = {get_column_letter(c_idx): c.value for c_idx, c in enumerate(row, start=1)}
                amount = parse_amount(cells.get(amount_col))
                if amount is None:
                    continue
                db.add(LineItem(
                    matter_id=ctx.matter.id, invoice_id=inv.id, attachment_id=att.id,
                    person=str(cells.get(field_cols.get("person", ""), "") or "").strip().lower(),
                    units=str(cells.get(field_cols.get("units", ""), "") or "").strip(),
                    service_date=str(cells.get(field_cols.get("service_date", ""), "") or "").strip(),
                    line_type=str(cells.get(field_cols.get("line_type", ""), "") or "").strip().lower(),
                    amount=fmt(amount),
                    row_ref=f"{sheet_name}!{r_idx}",
                ))
            break  # first sheet with line-item shape wins
    finally:
        wb.close()


def run(ctx: StageContext) -> None:
    db = ctx.db
    invoices = db.query(Invoice).filter(Invoice.matter_id == ctx.matter.id).all()
    total = len(invoices) or 1
    parsed = 0
    for i, inv in enumerate(invoices, start=1):
        candidates = _candidate_attachments(ctx, inv)
        for att in candidates:
            data = storage.get(ctx.matter.id, att.raw_key)
            for sheet_name, meta in (att.sheets_meta or {}).items():
                amount_col = sheets.find_header_column(meta, ctx.preset.grand_total.amount_columns)
                if not amount_col:
                    continue
                adj_col = sheets.find_header_column(meta, ctx.preset.grand_total.adjustment_columns)
                refs = sheets.column_cells(data, sheet_name, amount_col)
                if adj_col:
                    refs += sheets.column_cells(data, sheet_name, adj_col)
                if not refs:
                    continue
                values = sheets.cell_values(data, sheet_name, refs)
                inv.approved_total = fmt(signed_sum(values))
                inv.approved_provenance = {
                    "attachment_id": att.id, "filename": att.filename,
                    "sheet": sheet_name, "cells": refs,
                }
                _extract_line_items(ctx, inv, att, data)
                parsed += 1
                break
            if inv.approved_total is not None:
                break
        if i % 5 == 0 or i == len(invoices):
            db.commit()
            ctx.progress(i / total, f"{i}/{len(invoices)}")
    db.commit()
    ctx.progress(1.0, f"{parsed}/{len(invoices)} grand totals parsed")
