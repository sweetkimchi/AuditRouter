"""Module registry. Preset declares which modules run; enabled-but-unimplemented
modules are recorded in coverage as "not yet evaluated" — never silently dropped.
Returns each module's FindingResult so reconcile can roll headline adjustments
(floor / verification / set-aside buckets) into the dual headline.
"""
from __future__ import annotations

from ..evidence.figures import record_figure
from ..models import Finding
from .base import FindingModule, FindingResult
from .modules.dedup import DedupModule
from .modules.missing_invoices import MissingInvoicesModule
from .modules.removed_between_rebuilds import RemovedBetweenRebuildsModule
from .modules.struck_receipts import StruckReceiptsModule
from .modules.third_party_kept import ThirdPartyKeptModule
from .modules.total_deductions import TotalDeductionsModule

IMPLEMENTED: dict[str, type[FindingModule]] = {
    m.key: m for m in (
        DedupModule, MissingInvoicesModule, ThirdPartyKeptModule,
        TotalDeductionsModule, StruckReceiptsModule, RemovedBetweenRebuildsModule,
    )
}


def run_modules(ctx, ledger_by_invoice: dict, duplicate_of: dict) -> dict[str, FindingResult]:
    db = ctx.db
    db.query(Finding).filter(Finding.matter_id == ctx.matter.id).delete()

    results: dict[str, FindingResult] = {}
    not_evaluated: list[dict] = []
    for decl in ctx.preset.modules:
        if not decl.enabled:
            not_evaluated.append({"module": decl.key, "title": decl.title, "reason": "disabled in preset"})
            continue
        cls = IMPLEMENTED.get(decl.key)
        if cls is None:
            not_evaluated.append({"module": decl.key, "title": decl.title, "reason": "module not yet implemented"})
            continue
        result = cls().evaluate(ctx, ledger_by_invoice, duplicate_of)
        results[decl.key] = result
        figure_id = f"fig.module.{decl.key}.total"
        record_figure(db, ctx.matter.id, figure_id, decl.title, result.value, result.chain)
        db.add(Finding(
            matter_id=ctx.matter.id, module=decl.key, title=decl.title,
            description=result.description or decl.description,
            value=result.value, figure_id=figure_id, rows=result.rows,
        ))
    ctx.set_coverage("modules_not_evaluated", not_evaluated)
    return results
