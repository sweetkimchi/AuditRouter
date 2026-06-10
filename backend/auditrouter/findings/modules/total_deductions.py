from __future__ import annotations

from decimal import Decimal

from ...ingest import sheets
from ...models import Attachment, Invoice
from ...money import fmt, parse_amount, signed_sum
from ...storage import storage
from ..base import FindingModule, FindingResult


class TotalDeductionsModule(FindingModule):
    """Sum of the payer's line-item reductions (the adjustments columns) across
    every invoice file we parsed — the total amount cut from billed work."""
    key = "total_deductions"

    def evaluate(self, ctx, ledger_by_invoice, duplicate_of) -> FindingResult:
        db = ctx.db
        total = Decimal("0")
        rows, chain = [], []
        invoices = db.query(Invoice).filter(Invoice.matter_id == ctx.matter.id).all()
        for inv in invoices:
            prov = inv.approved_provenance or {}
            att_id = prov.get("attachment_id")
            if not att_id:
                continue
            att = db.get(Attachment, att_id)
            if att is None or not att.sheets_meta:
                continue
            data = storage.get(ctx.matter.id, att.raw_key)
            sheet = prov.get("sheet")
            meta = att.sheets_meta.get(sheet, {})
            adj_col = sheets.find_header_column(meta, ctx.preset.grand_total.adjustment_columns)
            if not adj_col:
                continue
            refs = sheets.column_cells(data, sheet, adj_col)
            if not refs:
                continue
            adj = signed_sum(sheets.cell_values(data, sheet, refs))
            if adj == 0:
                continue
            total += -adj if adj < 0 else Decimal("0")  # deductions are negative adjustments
            rows.append({
                "invoice": inv.number, "adjustments": fmt(adj), "file": prov.get("filename"),
                "figure": f"fig.recon.{inv.number}.approved",
            })
            chain.append({
                "type": "slot", "slot": "adj", "label": f"{inv.number} adjustments column",
                "amount": fmt(adj), "attachment_id": att_id, "sheet": sheet,
                "cells": refs, "sum_check": fmt(adj),
            })
        return FindingResult(value=fmt(total), rows=rows, chain=chain[:20])
