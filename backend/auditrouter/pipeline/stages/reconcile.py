"""Stage 9 — Reconcile billed (audit chain) vs paid (ledger) per invoice, build
the duplicates analysis, register every figure's provenance chain, and run the
preset's finding modules.

Chain fold: walking v1..vN, a non-credit slot REPLACES the running billed total
(it is a newer version of the invoice); a credit-memo slot ADDS (signed, so
credits are negative). Documented in the methodology page.

Dual headline:
  billed_floor    = min(chain billed, approved grand total)   [conservative]
  billed_verified = approved grand total when a file exists, else chain billed
  *_unpaid        = Σ max(0, billed_* − paid) over non-duplicate invoices
  ... plus finding-module adjustments (amounts NOT visible as per-invoice
  unpaid): floor_adj adds to both balances, verified_adj to the
  with-verification balance only, set_aside_adj to the duplicates figure.
"""
from __future__ import annotations

from decimal import Decimal

from ...evidence.figures import email_step, ledger_step, record_figure, slot_step
from ...findings.registry import run_modules
from ...models import Assignment, Attachment, AuditSlot, Invoice, LedgerEntry, LineItem, Reconciliation
from ...money import fmt, parse_amount
from ..orchestrator import StageContext

ZERO = Decimal("0.00")

_IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".gif")


def _exhibit_steps(db, matter_id: str, invoice_id: str, cap: int = 6) -> list[dict]:
    """Corroborating exhibits: scanned/photographed attachments (images, or
    PDFs with no text layer) on this invoice's matched mail — the approval
    screenshots, struck receipts, photographed invoices. They carry no cells
    to sum, but they are the artifacts a reviewer needs one click away."""
    doc_ids = [
        a.document_id for a in db.query(Assignment)
        .filter(Assignment.matter_id == matter_id, Assignment.invoice_id == invoice_id)
    ]
    if not doc_ids:
        return []
    steps = []
    atts = (
        db.query(Attachment)
        .filter(Attachment.document_id.in_(doc_ids), Attachment.skipped_reason.is_(None))
        .order_by(Attachment.filename)
        .all()
    )
    for att in atts:
        name = att.filename.lower()
        is_image = name.endswith(_IMAGE_SUFFIXES)
        is_scanned_pdf = name.endswith(".pdf") and not (att.text_excerpt or "").strip()
        if not (is_image or is_scanned_pdf):
            continue
        steps.append({
            "type": "pdf", "slot": "exhibit",
            "label": f"Exhibit{' (scanned, no text layer)' if is_scanned_pdf else ''}: {att.filename}",
            "attachment_id": att.id, "page": 1, "amount": "", "cells": [],
            "enhanced": bool(att.enhanced_key),  # fuzzy original + cleaned rendition side-by-side
        })
        if len(steps) >= cap:
            break
    return steps


def _fold_chain(slots: list[AuditSlot]) -> Decimal:
    billed = ZERO
    for slot in slots:
        amount = parse_amount(slot.amount) or ZERO
        if "credit" in slot.label.lower():
            billed += amount
        else:
            billed = amount
    return billed


def run(ctx: StageContext) -> None:
    db = ctx.db
    matter_id = ctx.matter.id
    invoices = db.query(Invoice).filter(Invoice.matter_id == matter_id).order_by(Invoice.number).all()

    db.query(Reconciliation).filter(Reconciliation.matter_id == matter_id).delete()

    ledger_by_invoice: dict[str, list[LedgerEntry]] = {}
    for entry in db.query(LedgerEntry).filter(LedgerEntry.matter_id == matter_id):
        ledger_by_invoice.setdefault(entry.invoice_number, []).append(entry)

    # ── duplicates: line-by-line comparison on the preset dedup key ──────────
    key_fields = ctx.preset.dedup_key
    seen_lines: dict[tuple, str] = {}  # dedup tuple -> invoice number that owns it
    duplicate_of: dict[str, str] = {}
    for inv in invoices:
        lines = db.query(LineItem).filter(
            LineItem.matter_id == matter_id, LineItem.invoice_id == inv.id
        ).all()
        if not lines:
            continue
        owners = [seen_lines.get(li.dedup_tuple(key_fields)) for li in lines]
        if all(o is not None for o in owners):
            duplicate_of[inv.number] = max(set(owners), key=owners.count)
        else:
            for li in lines:
                seen_lines.setdefault(li.dedup_tuple(key_fields), inv.number)

    # ── per-invoice join + figures ────────────────────────────────────────────
    floor_unpaid = verified_unpaid = total_billed = total_paid = dups_set_aside = ZERO
    total = len(invoices) or 1
    for i, inv in enumerate(invoices, start=1):
        slots = (
            db.query(AuditSlot)
            .filter(AuditSlot.matter_id == matter_id, AuditSlot.invoice_id == inv.id)
            .order_by(AuditSlot.position)
            .all()
        )
        billed = _fold_chain(slots)
        entries = ledger_by_invoice.get(inv.number, [])
        paid = sum((parse_amount(e.amount_paid) or ZERO for e in entries), ZERO)
        approved = parse_amount(inv.approved_total) if inv.approved_total else None

        if approved is None:
            verification = "NO_FILE"
        elif abs(approved - billed) < Decimal("0.01"):
            verification = "MATCH"
        else:
            verification = "DIFFER"

        unpaid = billed - paid
        dup_of = duplicate_of.get(inv.number)
        db.add(Reconciliation(
            matter_id=matter_id, invoice_id=inv.id,
            billed=fmt(billed), paid=fmt(paid), unpaid=fmt(unpaid),
            verification=verification, duplicate_of=dup_of,
        ))

        # provenance chains (+ corroborating exhibits: scans, screenshots, receipts)
        slot_steps = [slot_step(db, s) for s in slots] + _exhibit_steps(db, matter_id, inv.id)
        ledger_steps = [ledger_step(e) for e in entries]
        n = inv.number
        record_figure(db, matter_id, f"fig.recon.{n}.billed",
                      f"{n} billed (audit chain v{len(slots)})" if slots else f"{n} billed (no chain)",
                      fmt(billed), slot_steps)
        record_figure(db, matter_id, f"fig.recon.{n}.paid",
                      f"{n} paid ({len(entries)} ledger row{'s' if len(entries) != 1 else ''})",
                      fmt(paid), ledger_steps)
        record_figure(db, matter_id, f"fig.recon.{n}.unpaid",
                      f"{n} unpaid = billed − paid", fmt(unpaid), slot_steps + ledger_steps)
        # the verification verdict itself is verifiable: what was compared, and
        # the artifacts behind it (approved-file cells, chain, scans/screenshots)
        if verification == "MATCH":
            v_label = f"{n} verification MATCH: approved file total equals the audit chain ({fmt(billed)})"
            v_value = "0.00"
        elif verification == "DIFFER":
            v_label = (f"{n} verification DIFFER: approved file {fmt(approved)} vs "
                       f"audit chain {fmt(billed)} (delta {fmt(approved - billed)})")
            v_value = fmt(approved - billed)
        else:
            v_label = (f"{n} verification NO_FILE: no parseable approved invoice file — "
                       f"chain {fmt(billed)} stands on the sources below")
            v_value = fmt(billed)
        v_chain = []
        if inv.approved_provenance:
            v_chain.append({"type": "slot", "slot": "approved", "label": "Approved grand total",
                            "amount": fmt(approved) if approved is not None else "",
                            "attachment_id": inv.approved_provenance.get("attachment_id"),
                            "sheet": inv.approved_provenance.get("sheet"),
                            "cells": inv.approved_provenance.get("cells", []),
                            "sum_check": fmt(approved) if approved is not None else ""})
        record_figure(db, matter_id, f"fig.recon.{n}.verification", v_label, v_value,
                      v_chain + slot_steps)

        if approved is not None and inv.approved_provenance:
            record_figure(db, matter_id, f"fig.recon.{n}.approved",
                          f"{n} approved grand total (amount_due + adjustments, {inv.approved_provenance.get('filename')})",
                          fmt(approved),
                          [{"type": "slot", "slot": "approved", "label": "Approved grand total",
                            "amount": fmt(approved),
                            "attachment_id": inv.approved_provenance.get("attachment_id"),
                            "sheet": inv.approved_provenance.get("sheet"),
                            "cells": inv.approved_provenance.get("cells", []),
                            "sum_check": fmt(approved)}])

        # aggregates (duplicates set aside — never double-counted)
        if dup_of:
            dups_set_aside += max(ZERO, billed)
        else:
            total_billed += billed
            total_paid += paid
            billed_floor = min(billed, approved) if approved is not None else billed
            billed_verified = approved if approved is not None else billed
            floor_unpaid += max(ZERO, billed_floor - paid)
            verified_unpaid += max(ZERO, billed_verified - paid)

        if i % 10 == 0 or i == len(invoices):
            ctx.progress(i / total * 0.8, f"{i}/{len(invoices)} reconciled")
    db.commit()

    # ── finding modules, then roll their headline adjustments into the duals ──
    ctx.progress(0.85, "running finding modules")
    module_results = run_modules(ctx, ledger_by_invoice, duplicate_of)
    module_steps: list[dict] = []
    for key, result in module_results.items():
        floor_adj = parse_amount(result.floor_adj) or ZERO
        verified_adj = parse_amount(result.verified_adj) or ZERO
        set_aside_adj = parse_amount(result.set_aside_adj) or ZERO
        floor_unpaid += floor_adj
        verified_unpaid += floor_adj + verified_adj
        dups_set_aside += set_aside_adj
        if floor_adj or verified_adj:
            module_steps.extend(result.chain[:4])
    db.commit()

    # ── summary figures (chains capped to the top contributors, each renderable) ──
    def top_chain(kind: str, cap: int = 20) -> list[dict]:
        steps: list[dict] = []
        for inv in invoices:
            if duplicate_of.get(inv.number):
                continue
            if kind == "billed":
                slots = (db.query(AuditSlot)
                         .filter(AuditSlot.matter_id == matter_id, AuditSlot.invoice_id == inv.id)
                         .order_by(AuditSlot.position).all())
                steps.extend(slot_step(db, s) for s in slots[-1:])
            else:
                steps.extend(ledger_step(e) for e in ledger_by_invoice.get(inv.number, []))
            if len(steps) >= cap:
                break
        return steps[:cap]

    nd = sum(1 for inv in invoices if not duplicate_of.get(inv.number))
    record_figure(db, matter_id, "fig.summary.floor_unpaid",
                  f"Unpaid balance, floor (conservative; {nd} invoices, duplicates set aside)",
                  fmt(floor_unpaid), (module_steps + top_chain("billed"))[:20])
    record_figure(db, matter_id, "fig.summary.verified_unpaid",
                  f"Unpaid balance, with verification ({nd} invoices)",
                  fmt(verified_unpaid), (module_steps + top_chain("billed"))[:20])
    record_figure(db, matter_id, "fig.summary.billed", "Total billed (non-duplicate invoices)",
                  fmt(total_billed), top_chain("billed"))
    record_figure(db, matter_id, "fig.summary.paid", "Total paid per payer ledger",
                  fmt(total_paid), top_chain("paid"))
    dup_steps = []
    for number, owner in duplicate_of.items():
        inv = next((x for x in invoices if x.number == number), None)
        if inv:
            lines = db.query(LineItem).filter(LineItem.matter_id == matter_id,
                                              LineItem.invoice_id == inv.id).limit(3).all()
            for li in lines:
                if li.attachment_id:
                    dup_steps.append({"type": "slot", "slot": "dup", "label": f"{number} line duplicates {owner}",
                                      "amount": li.amount, "attachment_id": li.attachment_id,
                                      "sheet": (li.row_ref.split("!")[0] if "!" in li.row_ref else None),
                                      "cells": [], "sum_check": li.amount})
    dedup_result = module_results.get("dedup")
    if dedup_result:
        dup_steps.extend(dedup_result.chain)
    record_figure(db, matter_id, "fig.summary.dups",
                  f"Duplicates set aside ({len(duplicate_of)} whole invoices + noted lines)",
                  fmt(dups_set_aside), dup_steps[:20])
    db.commit()
    ctx.progress(1.0, f"{len(invoices)} invoices, {len(duplicate_of)} duplicates set aside")
