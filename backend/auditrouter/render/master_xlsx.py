"""Master spreadsheet renderer.

Tab 1 "Reconciliation": canonical billed-vs-paid ledger with verification
columns (approved amount, source file, MATCH/DIFFER/NO_FILE) — duplicate
invoices stay in the tab (mirrored) but carry Duplicate-of and are excluded
from the grand total, so it never double-counts.
Tab 2 "Duplicates": the line-by-line duplicate analysis.
Every invoice row hyperlinks to its live evidence figure.

Hyperlink-preservation guard: the original Excel re-save silently dropped
3,554 links; verify_hyperlinks() re-opens the written file and asserts the
count, so any future re-save path that strips links fails loudly.
"""
from __future__ import annotations

import io

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

HEADER_FONT = Font(bold=True)
LINK_FONT = Font(color="0563C1", underline="single")
DUP_FILL = PatternFill("solid", fgColor="FFF3CD")
DIFFER_FILL = PatternFill("solid", fgColor="FDE2E2")


def build_master_xlsx(matter_name: str, base_url: str, recon_rows: list[dict],
                      dup_rows: list[dict]) -> bytes:
    """recon_rows: invoice, billed, paid, unpaid, approved, verification,
    duplicate_of, chain_len, figure_url. dup_rows: invoice, duplicate_of,
    amount, matched_lines."""
    wb = Workbook()

    ws = wb.active
    ws.title = "Reconciliation"
    headers = ["Invoice", "Billed", "Paid", "Unpaid", "Approved Amount",
               "Verification", "Duplicate Of", "Audit Chain", "Evidence"]
    ws.append(headers)
    for c in ws[1]:
        c.font = HEADER_FONT

    expected_links = 0
    grand_billed = grand_paid = grand_unpaid = 0.0
    for row in recon_rows:
        ws.append([
            row["invoice"], float(row["billed"]), float(row["paid"]), float(row["unpaid"]),
            float(row["approved"]) if row.get("approved") else None,
            row["verification"], row.get("duplicate_of") or "",
            " → ".join(f"v{i+1}" for i in range(row.get("chain_len", 0))) or "—",
            "open",
        ])
        r = ws.max_row
        link_cell = ws.cell(row=r, column=len(headers))
        link_cell.hyperlink = f"{base_url}{row['figure_path']}"
        link_cell.font = LINK_FONT
        expected_links += 1
        for col in (2, 3, 4, 5):
            ws.cell(row=r, column=col).number_format = "#,##0.00"
        if row.get("duplicate_of"):
            for col in range(1, len(headers) + 1):
                ws.cell(row=r, column=col).fill = DUP_FILL
        else:
            grand_billed += float(row["billed"])
            grand_paid += float(row["paid"])
            grand_unpaid += max(0.0, float(row["unpaid"]))
        if row["verification"] == "DIFFER":
            ws.cell(row=r, column=6).fill = DIFFER_FILL

    ws.append([])
    total_row = ["GRAND TOTAL (duplicates set aside)", grand_billed, grand_paid, grand_unpaid]
    ws.append(total_row)
    for c in ws[ws.max_row]:
        c.font = HEADER_FONT
    for col in (2, 3, 4):
        ws.cell(row=ws.max_row, column=col).number_format = "#,##0.00"
    for i, width in enumerate([22, 14, 14, 14, 16, 13, 13, 16, 10], start=1):
        ws.column_dimensions[get_column_letter(i)].width = width

    ws2 = wb.create_sheet("Duplicates")
    ws2.append(["Invoice", "Duplicate Of", "Amount Set Aside", "Matched Lines", "Evidence"])
    for c in ws2[1]:
        c.font = HEADER_FONT
    for row in dup_rows:
        ws2.append([row["invoice"], row["duplicate_of"], float(row["amount"]),
                    row["matched_lines"], "open"])
        link_cell = ws2.cell(row=ws2.max_row, column=5)
        link_cell.hyperlink = f"{base_url}{row['figure_path']}"
        link_cell.font = LINK_FONT
        expected_links += 1
        ws2.cell(row=ws2.max_row, column=3).number_format = "#,##0.00"
    for i, width in enumerate([22, 22, 18, 14, 10], start=1):
        ws2.column_dimensions[get_column_letter(i)].width = width

    buf = io.BytesIO()
    wb.save(buf)
    data = buf.getvalue()
    verify_hyperlinks(data, expected_links)
    return data


def verify_hyperlinks(data: bytes, expected: int) -> None:
    wb = load_workbook(io.BytesIO(data))
    found = sum(
        1 for ws in wb.worksheets for row in ws.iter_rows() for cell in row if cell.hyperlink
    )
    wb.close()
    if found != expected:
        raise RuntimeError(
            f"hyperlink-preservation guard: expected {expected} links, found {found} after save"
        )
