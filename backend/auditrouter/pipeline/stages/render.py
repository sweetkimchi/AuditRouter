"""Stage 10 — Render the portable face of the deliverable into the matter's
deliverables/ prefix. The export API ships these files once payment clears
(exports are gated; ingestion and the live viewer are not).
"""
from __future__ import annotations

from ...config import settings
from ...render.master_xlsx import build_master_xlsx
from ...render.module_pdf import build_module_pdf
from ...render.summary_pdf import build_master_summary
from ...storage import storage
from ...summary import build_findings, build_recon_rows, build_summary
from ..orchestrator import StageContext


def run(ctx: StageContext) -> None:
    db, matter = ctx.db, ctx.matter
    base_url = settings.public_base_url

    recon_rows = build_recon_rows(db, matter)
    xlsx_rows = [
        {
            "invoice": r["invoice"],
            "billed": r["billed"]["value"], "paid": r["paid"]["value"],
            "unpaid": r["unpaid"]["value"],
            "approved": r["approved"]["value"] if r["approved"] else None,
            "verification": r["verification"], "duplicate_of": r["duplicate_of"],
            "chain_len": len(r["chain"]),
            "figure_path": f"/matters/{matter.id}/evidence/{r['billed']['figure']}",
        }
        for r in recon_rows
    ]
    findings = build_findings(db, matter)
    dedup = next((f for f in findings if f["module"] == "dedup"), None)
    dup_rows = [
        {**row, "figure_path": f"/matters/{matter.id}/evidence/{row['figure']}"}
        for row in (dedup["rows"] if dedup else [])
    ]
    ctx.progress(0.2, "master.xlsx")
    xlsx = build_master_xlsx(matter.name, base_url, xlsx_rows, dup_rows)
    storage.put(matter.id, "deliverables/master.xlsx", xlsx)

    file_links = {"master.xlsx": f"{base_url}/api/matters/{matter.id}/deliverables/master.xlsx"}
    ctx.progress(0.4, "module reports")
    for f in findings:
        pdf = build_module_pdf(matter.name, matter.id, base_url, f)
        name = f"report_{f['module']}.pdf"
        storage.put(matter.id, f"deliverables/{name}", pdf)
        file_links[name] = f"{base_url}/api/matters/{matter.id}/deliverables/{name}"

    ctx.progress(0.8, "MASTER_SUMMARY.pdf")
    summary = build_summary(db, matter)
    summary["coverage"] = dict(ctx.coverage)  # current run's coverage, not a prior run's
    pdf = build_master_summary(matter.name, base_url, summary, findings, file_links)
    storage.put(matter.id, "deliverables/MASTER_SUMMARY.pdf", pdf)
    ctx.progress(1.0, f"{2 + len(findings)} deliverables rendered")
