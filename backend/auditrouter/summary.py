"""Shared builders for the live MASTER_SUMMARY / reconciliation / findings —
used by both the results API (the live web deliverable) and the render stage
(the portable PDF/xlsx bundle). One artifact, two faces.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from .models import AuditSlot, Figure, Finding, Invoice, Matter, Reconciliation, Run
from .presets import Preset, load_preset

METHODOLOGY = """**Billed** comes from each invoice's audit chain (v1…vN): the LLM names the \
exact email/attachment/sheet/column for each chain slot; the engine re-derives every amount \
deterministically with signed arithmetic (accounting-parens negatives, credit memos as negative \
slots). Walking the chain, a newer invoice version replaces the running total; credit memos add \
to it (signed).

**Paid** is a deterministic identity off the payer's own ledger, summed per invoice number.

**Approved amount** is parsed directly from the invoice file (amount-due plus adjustments, net \
of the payer's line-item reductions) — never an LLM-eyeballed number. Verification marks each \
invoice MATCH / DIFFER / NO_FILE against the chain.

**Duplicates** are detected line-by-line on the configured key; duplicate invoices are set \
aside (mirrored in Tab 1, excluded from every grand total) so no line is counted twice.

**Dual headline.** The floor uses, per invoice, the smaller of the chain total and the approved \
file total — a conservative lower bound. The with-verification balance uses the approved file \
total wherever a file exists. Both exclude duplicates and sum only positive per-invoice balances. \
Finding modules add amounts that are invisible at the invoice level and never double-counted: \
high-confidence amounts the payer's own records admit (e.g. struck-receipt reductions) join both \
balances; disputed amounts (e.g. work removed in a payer-forced rebuild) join the \
with-verification balance only; payer-noted duplicate lines join the set-aside figure.

**Model routing.** Every LLM request is routed by importance (bulk matching → fast tier; \
dollar-figure extraction → top tier; scanned sources → vision-grade) and every routing decision \
is logged per request — see the run's routing log. No model output is ever trusted with \
arithmetic regardless of tier.

This output is evidence plus arithmetic, with every figure clickable to its source. It is not \
legal or accounting advice."""


def figure_value(db: Session, matter_id: str, figure_id: str) -> str:
    fig = db.query(Figure).filter(Figure.matter_id == matter_id,
                                  Figure.figure_id == figure_id).first()
    return fig.value if fig else "0.00"


def build_recon_rows(db: Session, matter: Matter) -> list[dict]:
    rows = []
    recons = (
        db.query(Reconciliation, Invoice)
        .join(Invoice, Reconciliation.invoice_id == Invoice.id)
        .filter(Reconciliation.matter_id == matter.id)
        .order_by(Invoice.number)
        .all()
    )
    slot_counts: dict[str, int] = {}
    for (inv_id, n) in (
        db.query(AuditSlot.invoice_id, AuditSlot.position)
        .filter(AuditSlot.matter_id == matter.id)
    ):
        slot_counts[inv_id] = max(slot_counts.get(inv_id, 0), n)
    for rec, inv in recons:
        n = inv.number
        rows.append({
            "invoice": n,
            "billed": {"figure": f"fig.recon.{n}.billed", "value": rec.billed},
            "paid": {"figure": f"fig.recon.{n}.paid", "value": rec.paid},
            "unpaid": {"figure": f"fig.recon.{n}.unpaid", "value": rec.unpaid},
            "approved": (
                {"figure": f"fig.recon.{n}.approved", "value": inv.approved_total}
                if inv.approved_total is not None else None
            ),
            "verification": rec.verification,
            "verification_figure": f"fig.recon.{n}.verification",
            "duplicate_of": rec.duplicate_of,
            "chain": [f"v{i+1}" for i in range(slot_counts.get(inv.id, 0))],
        })
    return rows


def build_findings(db: Session, matter: Matter) -> list[dict]:
    return [
        {
            "module": f.module, "title": f.title, "description": f.description,
            "value": f.value, "figure": f.figure_id, "rows": f.rows,
            "report_available": True,
        }
        for f in db.query(Finding).filter(Finding.matter_id == matter.id).order_by(Finding.module)
    ]


def build_summary(db: Session, matter: Matter) -> dict:
    run = (
        db.query(Run).filter(Run.matter_id == matter.id, Run.status == "succeeded")
        .order_by(Run.created_at.desc()).first()
    )
    coverage = dict(run.coverage or {}) if run else {}
    findings = build_findings(db, matter)

    def fig(figure_id: str) -> dict:
        return {"figure": figure_id, "value": figure_value(db, matter.id, figure_id)}

    return {
        "matter_id": matter.id,
        "headline": {
            "floor_unpaid": fig("fig.summary.floor_unpaid"),
            "with_verification_unpaid": fig("fig.summary.verified_unpaid"),
        },
        "totals": {
            "billed": fig("fig.summary.billed"),
            "paid": fig("fig.summary.paid"),
            "duplicates_set_aside": fig("fig.summary.dups"),
        },
        "sections": [
            {"key": f["module"], "title": f["title"], "value": f["value"],
             "figure": f["figure"], "rows": len(f["rows"]), "description": f["description"]}
            for f in findings
        ],
        "coverage": coverage,
        "methodology": METHODOLOGY,
    }
