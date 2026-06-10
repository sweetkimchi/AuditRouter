"""Per-module finding report: headline number + the per-row evidence table,
each row hyperlinking to its live evidence figure."""
from __future__ import annotations

import io

from reportlab.lib import colors
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

INK = colors.HexColor("#1C1917")
MUTED = colors.HexColor("#78716C")


def build_module_pdf(matter_name: str, matter_id: str, base_url: str, finding: dict) -> bytes:
    styles = getSampleStyleSheet()
    body = ParagraphStyle("body", parent=styles["Normal"], textColor=INK, fontSize=8, leading=11)
    small = ParagraphStyle("small", parent=styles["Normal"], textColor=MUTED, fontSize=8)

    story = [
        Paragraph(finding["title"], styles["Title"]),
        Paragraph(f"{matter_name} — module “{finding['module']}”", small),
        Spacer(1, 8),
        Paragraph(f"Headline: <b>${float(finding['value']):,.2f}</b>", styles["Heading2"]),
    ]
    if finding.get("description"):
        story.append(Paragraph(finding["description"], body))
    story.append(Spacer(1, 10))

    rows = finding.get("rows", [])
    if rows:
        cols = list(rows[0].keys())
        display_cols = [c for c in cols if c != "figure"]
        table_data = [[Paragraph(f"<b>{c}</b>", body) for c in display_cols]]
        for r in rows:
            cells = []
            for c in display_cols:
                text = str(r.get(c, ""))
                if c == display_cols[0] and r.get("figure"):
                    url = f"{base_url}/matters/{matter_id}/evidence/{r['figure']}"
                    text = f'<link href="{url}" color="#0F766E"><u>{text}</u></link>'
                cells.append(Paragraph(text, body))
            table_data.append(cells)
        t = Table(table_data, repeatRows=1)
        t.setStyle(TableStyle([
            ("GRID", (0, 0), (-1, -1), 0.4, MUTED),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F5F5F4")),
        ]))
        story.append(t)
    else:
        story.append(Paragraph("No rows — nothing found for this question.", body))

    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=LETTER, title=finding["title"],
                      leftMargin=0.7 * inch, rightMargin=0.7 * inch).build(story)
    return buf.getvalue()
