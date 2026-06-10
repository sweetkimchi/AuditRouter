"""MASTER_SUMMARY.pdf — dual headline + section cards, hyperlinking to the
master spreadsheet, the per-module reports, and the live evidence viewer
(stable per-figure URLs, so counsel can cite "this number, here's the proof").
Pure reportlab; no LibreOffice anywhere.
"""
from __future__ import annotations

import io
from datetime import date

from reportlab.lib import colors
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

INK = colors.HexColor("#1C1917")
ACCENT = colors.HexColor("#0F766E")
MUTED = colors.HexColor("#78716C")


def _money(v: str) -> str:
    try:
        return f"${float(v):,.2f}"
    except (TypeError, ValueError):
        return v or "—"


def build_master_summary(matter_name: str, base_url: str, summary: dict,
                         findings: list[dict], file_links: dict[str, str]) -> bytes:
    styles = getSampleStyleSheet()
    h1 = ParagraphStyle("h1", parent=styles["Title"], textColor=INK, fontSize=20, spaceAfter=4)
    small = ParagraphStyle("small", parent=styles["Normal"], textColor=MUTED, fontSize=8)
    body = ParagraphStyle("body", parent=styles["Normal"], textColor=INK, fontSize=9, leading=13)
    link_style = ParagraphStyle("link", parent=body, textColor=ACCENT)

    def fig_link(figure_id: str, text: str) -> Paragraph:
        url = f"{base_url}/matters/{summary['matter_id']}/evidence/{figure_id}"
        return Paragraph(f'<link href="{url}" color="#0F766E"><u>{text}</u></link>', body)

    story = []
    story.append(Paragraph("MASTER SUMMARY", h1))
    story.append(Paragraph(f"{matter_name} — generated {date.today().isoformat()} by AuditRouter", small))
    story.append(Spacer(1, 14))

    headline = summary["headline"]
    ht = Table(
        [
            [Paragraph("UNPAID BALANCE — FLOOR", small), Paragraph("WITH VERIFICATION", small)],
            [fig_link(headline["floor_unpaid"]["figure"], _money(headline["floor_unpaid"]["value"])),
             fig_link(headline["with_verification_unpaid"]["figure"], _money(headline["with_verification_unpaid"]["value"]))],
        ],
        colWidths=[3.4 * inch, 3.4 * inch],
    )
    ht.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.75, MUTED),
        ("INNERGRID", (0, 0), (-1, -1), 0.5, MUTED),
        ("FONTSIZE", (0, 1), (-1, 1), 18),
        ("TOPPADDING", (0, 1), (-1, 1), 8),
        ("BOTTOMPADDING", (0, 1), (-1, 1), 12),
    ]))
    story.append(ht)
    story.append(Spacer(1, 10))

    totals = summary["totals"]
    story.append(Paragraph(
        f"Total billed (non-duplicate): <b>{_money(totals['billed']['value'])}</b> · "
        f"Total paid: <b>{_money(totals['paid']['value'])}</b> · "
        f"Duplicates set aside: <b>{_money(totals['duplicates_set_aside']['value'])}</b>", body))
    story.append(Spacer(1, 6))

    story.append(Paragraph(
        f'<link href="{file_links.get("master.xlsx", "")}" color="#0F766E"><u>Master spreadsheet (master.xlsx)</u></link>'
        " — canonical ledger, duplicates tab, verification columns; every row links to its evidence.",
        body))
    story.append(Spacer(1, 14))
    story.append(HRFlowable(width="100%", color=MUTED, thickness=0.5))
    story.append(Spacer(1, 10))

    story.append(Paragraph("FINDINGS", small))
    story.append(Spacer(1, 4))
    for f in findings:
        report = file_links.get(f"report_{f['module']}.pdf")
        link_bits = [f"<b>{_money(f['value'])}</b> — {f['title']} ({len(f['rows'])} rows)."]
        if report:
            link_bits.append(f'<link href="{report}" color="#0F766E"><u>Report</u></link>')
        url = f"{base_url}/matters/{summary['matter_id']}/evidence/{f['figure']}"
        link_bits.append(f'<link href="{url}" color="#0F766E"><u>Evidence</u></link>')
        story.append(Paragraph(" ".join(link_bits), body))
        if f.get("description"):
            story.append(Paragraph(f["description"], small))
        story.append(Spacer(1, 6))

    coverage = summary.get("coverage", {})
    skipped = coverage.get("skipped", [])
    nev = coverage.get("modules_not_evaluated", [])
    if skipped or nev or coverage.get("unmatched_documents"):
        story.append(Spacer(1, 8))
        story.append(HRFlowable(width="100%", color=MUTED, thickness=0.5))
        story.append(Spacer(1, 8))
        story.append(Paragraph("COVERAGE — NOTHING SILENTLY DROPPED", small))
        story.append(Spacer(1, 4))
        if coverage.get("unmatched_documents"):
            story.append(Paragraph(f"Unmatched documents in review queue: {coverage['unmatched_documents']}", body))
        for s in skipped[:25]:
            story.append(Paragraph(f"· {s['item']} — {s['reason']}", small))
        if len(skipped) > 25:
            story.append(Paragraph(f"· … and {len(skipped) - 25} more (see run log)", small))
        for m in nev:
            story.append(Paragraph(f"· module “{m['title']}” not evaluated ({m['reason']})", small))

    story.append(Spacer(1, 12))
    story.append(HRFlowable(width="100%", color=MUTED, thickness=0.5))
    story.append(Spacer(1, 8))
    story.append(Paragraph("METHODOLOGY", small))
    story.append(Spacer(1, 4))
    for para in summary.get("methodology", "").split("\n\n"):
        story.append(Paragraph(para.replace("**", ""), body))
        story.append(Spacer(1, 4))

    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=LETTER, title=f"MASTER SUMMARY — {matter_name}",
                      leftMargin=0.8 * inch, rightMargin=0.8 * inch).build(story)
    return buf.getvalue()
