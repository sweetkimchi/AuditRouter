from __future__ import annotations

from decimal import Decimal

from ...evidence.figures import ledger_step
from ...ingest import sheets
from ...models import Attachment
from ...money import fmt, parse_amount
from ...storage import storage
from ..base import FindingModule, FindingResult


class ThirdPartyKeptModule(FindingModule):
    """Money the payer collected from the third-party payer (e.g. FEMA) but did
    not pass through to the vendor. Two evidence paths:
    1. a mapped third-party column on the payer ledger (collected > paid);
    2. a reimbursement register found in the corpus — a sheet tying invoices
       to reimbursed/passed-through/retained amounts.
    The shortfall usually also shows up as per-invoice unpaid, so this module
    contributes NO headline adjustment — it attributes the gap, with proof."""
    key = "third_party_kept"

    def evaluate(self, ctx, ledger_by_invoice, duplicate_of) -> FindingResult:
        third = ctx.preset.entities.third_party_payer or "third party"
        total = Decimal("0")
        rows, chain = [], []
        seen_invoices: set[str] = set()

        # path 1: mapped ledger column
        for number, entries in sorted(ledger_by_invoice.items()):
            for e in entries:
                tp = parse_amount(e.third_party_amount)
                paid = parse_amount(e.amount_paid) or Decimal("0")
                if tp is None or tp <= paid:
                    continue
                kept = tp - paid
                total += kept
                seen_invoices.add(number)
                rows.append({
                    "invoice": number,
                    f"{third.lower()}_collected": fmt(tp),
                    "paid_to_vendor": fmt(paid),
                    "kept_by_payer": fmt(kept),
                    "evidence": "ledger third-party column",
                    "figure": f"fig.recon.{number}.paid",
                })
                chain.append(ledger_step(e, column="third_party_amount"))

        # path 2: reimbursement register sheet in the corpus
        atts = (
            ctx.db.query(Attachment)
            .filter(Attachment.matter_id == ctx.matter.id,
                    Attachment.sheets_meta.is_not(None),
                    Attachment.skipped_reason.is_(None))
            .all()
        )
        for att in atts:
            for sheet_name, meta in (att.sheets_meta or {}).items():
                headers = meta.get("headers", {})
                inv_col = next((c for c, h in headers.items() if "invoice" in h.lower()), None)
                kept_col = next((c for c, h in headers.items()
                                 if "retained" in h.lower() or "kept" in h.lower()), None)
                if not inv_col or not kept_col:
                    continue
                data = storage.get(ctx.matter.id, att.raw_key)
                kept_refs = sheets.column_cells(data, sheet_name, kept_col)
                for ref in kept_refs:
                    row_idx = ref[len(kept_col):]
                    inv_ref, kept_val = sheets.cell_values(
                        data, sheet_name, [f"{inv_col}{row_idx}", ref]
                    )
                    number = str(inv_ref or "").strip()
                    kept = parse_amount(kept_val)
                    if not number or kept is None or kept <= 0 or number in seen_invoices:
                        continue
                    total += kept
                    seen_invoices.add(number)
                    rows.append({
                        "invoice": number,
                        "kept_by_payer": fmt(kept),
                        "evidence": f"reimbursement register: {att.filename}",
                        "figure": f"fig.recon.{number}.paid",
                    })
                    chain.append({
                        "type": "slot", "slot": "3p",
                        "label": f"{number}: retained by payer per {att.filename}",
                        "amount": fmt(kept), "attachment_id": att.id,
                        "sheet": sheet_name, "cells": [ref, f"{inv_col}{row_idx}"],
                        "sum_check": fmt(kept),
                    })

        return FindingResult(
            value=fmt(total), rows=rows, chain=chain[:20],
            description=f"Payer collected from {third} more than it passed through to the vendor.",
        )
