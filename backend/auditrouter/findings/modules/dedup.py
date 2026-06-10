from __future__ import annotations

import re
from decimal import Decimal

from ...evidence.figures import ledger_step
from ...models import Invoice, LineItem, Reconciliation
from ...money import fmt, parse_amount
from ..base import FindingModule, FindingResult

# Partial duplicates the payer's own ledger notes admit, e.g.
# "$3,200 duplicate line set aside in reconciliation".
_NOTE_DUP_RE = re.compile(r"\$([\d,]+(?:\.\d{2})?)[^.;]*duplicate", re.I)


class DedupModule(FindingModule):
    """Two detection paths:
    1. whole-invoice duplicates — every line item already appears on another
       invoice (line-by-line on the preset dedup key); mirrored + excluded
       from grand totals upstream in reconcile.
    2. partial-line duplicates admitted in the payer's ledger notes — the
       invoice itself stays in the totals; the noted amount is set aside
       (conservatively not claimed)."""
    key = "dedup"

    def evaluate(self, ctx, ledger_by_invoice, duplicate_of) -> FindingResult:
        db = ctx.db
        total = Decimal("0")
        note_set_aside = Decimal("0")
        rows, chain = [], []

        # path 1: whole-invoice duplicates (already excluded from totals)
        for number, owner in sorted(duplicate_of.items()):
            inv = db.query(Invoice).filter(
                Invoice.matter_id == ctx.matter.id, Invoice.number == number
            ).first()
            rec = db.query(Reconciliation).filter(
                Reconciliation.matter_id == ctx.matter.id, Reconciliation.invoice_id == inv.id
            ).first() if inv else None
            billed = parse_amount(rec.billed) if rec else None
            if billed:
                total += billed
            lines = db.query(LineItem).filter(
                LineItem.matter_id == ctx.matter.id, LineItem.invoice_id == inv.id
            ).all() if inv else []
            rows.append({
                "invoice": number, "duplicate_of": owner, "kind": "whole invoice",
                "amount": fmt(billed) if billed else "0.00",
                "matched_lines": len(lines),
                "figure": f"fig.recon.{number}.billed",
            })
            for li in lines[:2]:
                if li.attachment_id:
                    chain.append({
                        "type": "slot", "slot": "dup",
                        "label": f"{number} line duplicates {owner} ({li.person}, {li.service_date})",
                        "amount": li.amount, "attachment_id": li.attachment_id,
                        "sheet": li.row_ref.split("!")[0] if "!" in li.row_ref else None,
                        "cells": [], "sum_check": li.amount,
                    })

        # path 2: partial duplicates per the payer's own ledger notes
        for number, entries in sorted(ledger_by_invoice.items()):
            if number in duplicate_of:
                continue
            for e in entries:
                note = " ".join(str(v) for v in (e.raw_row or {}).values())
                m = _NOTE_DUP_RE.search(note)
                if not m:
                    continue
                amount = parse_amount(m.group(1))
                if amount is None or amount <= 0:
                    continue
                total += amount
                note_set_aside += amount
                rows.append({
                    "invoice": number, "duplicate_of": "(line-level)", "kind": "partial line",
                    "amount": fmt(amount), "matched_lines": 1,
                    "payer_note": note[:200].strip(),
                    "figure": f"fig.recon.{number}.paid",
                })
                chain.append(ledger_step(e))

        return FindingResult(
            value=fmt(total), rows=rows, chain=chain[:20],
            set_aside_adj=fmt(note_set_aside),  # whole-invoice dups already excluded upstream
        )
