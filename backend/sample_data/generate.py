"""Generate the synthetic demo corpus (offline, deterministic).

Six invoices exercising every engine feature:
  INV-2021-1001  revision chain v1($10,000) -> v2($9,500 after -$500 adjustments);
            approved-final file arrives inside a junk-named TDR file (skipped at
            index, recovered at stage 6). Ledger pays $9,000 -> $500 unpaid. MATCH.
  INV-2021-1002  credit memo (accounting-parens "(250.00)"): chain $8,000 -$250 = $7,750;
            approved file says $8,000 -> DIFFER. Paid $7,750.
  INV-2021-1003  duplicate: line items identical to INV-2021-1001 -> set aside, no double count.
  INV-2021-1004  missing: corpus evidence ($5,500) but no ledger row.
  INV-2021-1005  prose-only: "Original Invoice Total: $3,200.00" quote, no file. Paid in full.
  INV-2021-1006  FEMA: payer collected $5,000 from FEMA, paid vendor $4,000 -> $1,000 kept.
Plus: a junk timecard attachment (skipped, surfaced in coverage) and one
unmatched email (review queue).
"""
from __future__ import annotations

import io
from email.message import EmailMessage
from email.utils import formatdate
from pathlib import Path

from openpyxl import Workbook

OUT = Path(__file__).parent / "corpus"

XLSX_MIME = ("application", "vnd.openxmlformats-officedocument.spreadsheetml.sheet")


def invoice_xlsx(lines: list[tuple], adjustments: list[float] | None = None) -> bytes:
    """lines: (nurse, units, service_date, line_type, amount_due)"""
    wb = Workbook()
    ws = wb.active
    ws.title = "Detail"
    ws.append(["nurse", "units", "service_date", "line_type", "amount_due", "adjustments"])
    for i, (nurse, units, date, ltype, amount) in enumerate(lines):
        adj = adjustments[i] if adjustments else None
        ws.append([nurse, units, date, ltype, amount, adj])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def credit_memo_xlsx(amount_parens: str) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Credit"
    ws.append(["description", "amount_due"])
    ws.append(["Credit for billing error", amount_parens])  # accounting-parens negative
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def timecard_xlsx() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Hours"
    ws.append(["employee", "week", "hours"])
    ws.append(["A. Adams", "2025-W09", 40])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def eml(subject: str, body: str, date: str, attachments: list[tuple[str, bytes]] = ()) -> bytes:
    msg = EmailMessage()
    msg["From"] = "billing@meridianstaffing.example"
    msg["To"] = "ap@dhs.westridge.gov.example"
    msg["Subject"] = subject
    msg["Date"] = date
    msg.set_content(body)
    for filename, data in attachments:
        msg.add_attachment(data, maintype=XLSX_MIME[0], subtype=XLSX_MIME[1], filename=filename)
    return msg.as_bytes()


LINES_1001 = [
    ("alice ngo", "36", "2025-01-03", "reim", 4800.0),
    ("ben ortiz", "24", "2025-01-04", "lodging", 3200.0),
    ("carla diaz", "20", "2025-01-05", "per_diem", 2000.0),
]


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)

    files: dict[str, bytes] = {}

    # INV-2021-1001 — original, then rebuilt (with -500 adjustments) + junk-named approved copy
    v1 = invoice_xlsx(LINES_1001)
    v2 = invoice_xlsx(LINES_1001, adjustments=[-500.0, None, None])
    files["01_inv1001_original.eml"] = eml(
        "Meridian invoice INV-2021-1001 (January staffing)",
        "Hi AP team,\n\nAttached is invoice INV-2021-1001 for January nurse staffing.\n\n— Meridian Billing",
        "Mon, 05 Jan 2025 09:00:00 -0700",
        [("INV-2021-1001_original.xlsx", v1)],
    )
    files["02_inv1001_rebuilt.eml"] = eml(
        "RE: INV-2021-1001 rebuild per your audit",
        "Per the agency audit notes we rebuilt INV-2021-1001 with your line-item reductions applied.\n"
        "The approved final copy is attached for the warrant run.\n",
        "Sat, 01 Feb 2025 14:30:00 -0700",
        [("INV-2021-1001_rebuilt_v2.xlsx", v2), ("TDR INV-2021-1001 final.xlsx", v2)],
    )

    # INV-2021-1002 — original + credit memo with accounting parens
    lines_1002 = [
        ("dan emery", "30", "2025-01-10", "reim", 5000.0),
        ("eve frost", "18", "2025-01-11", "lodging", 3000.0),
    ]
    files["03_inv1002_original.eml"] = eml(
        "Meridian invoice INV-2021-1002",
        "Invoice INV-2021-1002 attached for week 2 staffing.",
        "Sun, 12 Jan 2025 10:00:00 -0700",
        [("INV-2021-1002_original.xlsx", invoice_xlsx(lines_1002))],
    )
    files["04_inv1002_credit.eml"] = eml(
        "INV-2021-1002 credit memo",
        "We are issuing a credit against INV-2021-1002 for the duplicate lodging night.",
        "Wed, 05 Feb 2025 16:00:00 -0700",
        [("INV-2021-1002_credit_memo.xlsx", credit_memo_xlsx("(250.00)"))],
    )

    # INV-2021-1003 — duplicate of INV-2021-1001's lines
    files["05_inv1003_duplicate.eml"] = eml(
        "Meridian invoice INV-2021-1003 (resubmission)",
        "Resubmitting January staffing as INV-2021-1003 per the new PO format.",
        "Mon, 10 Feb 2025 11:00:00 -0700",
        [("INV-2021-1003_original.xlsx", invoice_xlsx(LINES_1001))],
    )

    # INV-2021-1004 — billed, never paid (missing from ledger)
    lines_1004 = [
        ("frank gao", "22", "2025-02-12", "reim", 3500.0),
        ("gina hale", "12", "2025-02-13", "per_diem", 2000.0),
    ]
    files["06_inv1004_missing.eml"] = eml(
        "Meridian invoice INV-2021-1004 (February surge)",
        "Invoice INV-2021-1004 attached for the February surge deployment.",
        "Fri, 14 Feb 2025 09:30:00 -0700",
        [("INV-2021-1004_original.xlsx", invoice_xlsx(lines_1004))],
    )

    # INV-2021-1005 — prose-only evidence (no spreadsheet survives)
    files["07_inv1005_supplement.eml"] = eml(
        "INV-2021-1005 supplement and original total",
        "Attaching the supplement for INV-2021-1005.\n"
        "For reference: Original Invoice Total: $3,200.00 as submitted on 2/20.\n",
        "Tue, 25 Feb 2025 13:00:00 -0700",
        [],
    )

    # INV-2021-1006 — FEMA third-party line
    lines_1006 = [
        ("hana itō", "28", "2025-03-02", "reim", 4000.0),
        ("ian jett", "14", "2025-03-03", "lodging", 2000.0),
    ]
    files["08_inv1006_fema.eml"] = eml(
        "Meridian invoice INV-2021-1006 (FEMA mission)",
        "Invoice INV-2021-1006 for the FEMA-assigned mission attached.",
        "Tue, 04 Mar 2025 08:00:00 -0700",
        [("INV-2021-1006_original.xlsx", invoice_xlsx(lines_1006))],
    )

    # junk + unmatched
    files["09_timecards.eml"] = eml(
        "March timecards INV-2021-1006 backup",
        "Backup timecards for the March mission (INV-2021-1006).",
        "Fri, 07 Mar 2025 17:00:00 -0700",
        [("Timecard_March.xlsx", timecard_xlsx())],
    )
    files["10_lunch.eml"] = eml(
        "Team lunch Friday?",
        "Thinking tacos. You in?",
        "Thu, 06 Mar 2025 12:00:00 -0700",
        [],
    )

    for name, data in files.items():
        (OUT / name).write_bytes(data)

    ledger_csv = (
        "Invoice No,Warrant Amt,Paid Date,FEMA Amt\n"
        "INV-2021-1001,9000.00,2025-03-01,\n"
        "INV-2021-1002,7750.00,2025-03-15,\n"
        "INV-2021-1005,3200.00,2025-04-01,\n"
        "INV-2021-1006,4000.00,2025-04-20,5000.00\n"
    )
    (OUT / "warrant_register.csv").write_text(ledger_csv)
    print(f"wrote {len(files)} .eml files + warrant_register.csv to {OUT}")


if __name__ == "__main__":
    main()
