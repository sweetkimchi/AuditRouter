from __future__ import annotations

import csv
import io
import re

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..db import get_session
from ..deps import get_matter
from ..ids import new_id
from ..models import Invoice, Ledger, LedgerEntry, Matter
from ..money import fmt, parse_amount
from ..presets import load_preset
from ..storage import storage

router = APIRouter()


def _read_table(filename: str, data: bytes) -> tuple[list[str], list[list[str]]]:
    """(columns, data_rows) from .csv or .xlsx."""
    if filename.lower().endswith(".csv"):
        text = data.decode("utf-8-sig", errors="replace")
        rows = list(csv.reader(io.StringIO(text)))
    elif filename.lower().endswith(".xlsx"):
        from openpyxl import load_workbook

        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        ws = wb.worksheets[0]
        rows = [["" if c.value is None else str(c.value) for c in row]
                for row in ws.iter_rows(max_row=50000)]
        wb.close()
    else:
        raise HTTPException(400, "ledger must be .csv or .xlsx")
    rows = [r for r in rows if any(cell.strip() for cell in r)]
    if not rows:
        raise HTTPException(400, "ledger file is empty")
    return rows[0], rows[1:]


@router.post("/matters/{matter_id}/ledger/upload")
async def upload_ledger(file: UploadFile, matter: Matter = Depends(get_matter),
                        db: Session = Depends(get_session)):
    data = await file.read()
    filename = file.filename or "ledger.csv"
    columns, rows = _read_table(filename, data)
    led = Ledger(matter_id=matter.id, filename=filename,
                 raw_key=f"ledger/{new_id('raw')}/{filename}", columns=columns)
    storage.put(matter.id, led.raw_key, data)
    db.add(led)
    db.commit()
    return {"ledger_id": led.id, "columns": columns, "preview": rows[:5]}


class LedgerMapping(BaseModel):
    invoice_id: str
    amount_paid: str
    paid_date: str | None = None
    third_party_amount: str | None = None


@router.post("/matters/{matter_id}/ledger/{ledger_id}/mapping")
def map_ledger(ledger_id: str, body: LedgerMapping, matter: Matter = Depends(get_matter),
               db: Session = Depends(get_session)):
    led = db.get(Ledger, ledger_id)
    if led is None or led.matter_id != matter.id:
        raise HTTPException(404, "ledger not found")
    columns, rows = _read_table(led.filename, storage.get(matter.id, led.raw_key))
    col_index = {c: i for i, c in enumerate(columns)}
    for field in (body.invoice_id, body.amount_paid):
        if field not in col_index:
            raise HTTPException(400, f"column not in ledger: {field}")

    led.mapping = body.model_dump()
    db.query(LedgerEntry).filter(LedgerEntry.ledger_id == led.id).delete()

    footer_re = re.compile(r"(?i)\b(total|subtotal|sum|grand)\b")
    warnings: list[str] = []
    imported = 0
    for i, row in enumerate(rows):
        def cell(col: str | None) -> str:
            if col is None or col not in col_index or col_index[col] >= len(row):
                return ""
            return row[col_index[col]].strip()

        number = cell(body.invoice_id)
        if not number:
            warnings.append(f"row {i + 1}: empty invoice id")
            continue
        if footer_re.search(number):
            warnings.append(f"row {i + 1}: footer/total row skipped ('{number}')")
            continue
        amount = parse_amount(cell(body.amount_paid))
        if amount is None:
            warnings.append(f"row {i + 1}: unparseable amount '{cell(body.amount_paid)}'")
            continue
        third = parse_amount(cell(body.third_party_amount))
        db.add(LedgerEntry(
            matter_id=matter.id, ledger_id=led.id, invoice_number=number,
            amount_paid=fmt(amount), paid_date=cell(body.paid_date) or None,
            third_party_amount=fmt(third) if third is not None else None,
            row_index=i, raw_row=dict(zip(columns, row)),
        ))
        imported += 1
    db.commit()
    return {"entries_imported": imported, "warnings": warnings[:50]}


@router.get("/matters/{matter_id}/ledger/grid")
def ledger_grid(matter: Matter = Depends(get_matter), db: Session = Depends(get_session)):
    led = (db.query(Ledger).filter(Ledger.matter_id == matter.id)
           .order_by(Ledger.created_at.desc()).first())
    if led is None:
        raise HTTPException(404, "no ledger uploaded")
    columns, rows = _read_table(led.filename, storage.get(matter.id, led.raw_key))
    return {"sheets": [led.filename], "sheet": led.filename,
            "grid": [columns] + rows[:1000], "merged": []}


class InvoiceCreate(BaseModel):
    invoice_numbers: list[str] | None = None
    discover: bool = False


@router.post("/matters/{matter_id}/invoices")
def set_invoices(body: InvoiceCreate, matter: Matter = Depends(get_matter),
                 db: Session = Depends(get_session)):
    numbers: set[str] = set()
    if body.invoice_numbers:
        numbers |= {n.strip() for n in body.invoice_numbers if n.strip()}
    if body.discover:
        for (n,) in db.query(LedgerEntry.invoice_number).filter(LedgerEntry.matter_id == matter.id):
            numbers.add(n)
        preset = load_preset(matter.preset)
        from ..models import Attachment, Document

        patterns = [re.compile(p) for p in preset.invoice_patterns]
        corpus: list[str] = []
        for doc in db.query(Document).filter(Document.matter_id == matter.id):
            corpus.append(doc.subject)
            corpus.append(doc.body_text[:5000])
        for (fn,) in db.query(Attachment.filename).filter(Attachment.matter_id == matter.id):
            corpus.append(fn)
        for text in corpus:
            for pattern in patterns:
                for m in pattern.finditer(text or ""):
                    numbers.add(m.group(0).strip().upper())
    if not numbers:
        raise HTTPException(400, "no invoice numbers provided or discovered")

    existing = {inv.number for inv in db.query(Invoice).filter(Invoice.matter_id == matter.id)}
    for n in sorted(numbers - existing):
        db.add(Invoice(matter_id=matter.id, number=n))
    db.commit()
    total = db.query(Invoice).filter(Invoice.matter_id == matter.id).count()
    return {"invoices": total}


@router.get("/matters/{matter_id}/invoices")
def list_invoices(matter: Matter = Depends(get_matter), db: Session = Depends(get_session)):
    return [
        {"id": inv.id, "number": inv.number, "status": inv.status}
        for inv in db.query(Invoice).filter(Invoice.matter_id == matter.id).order_by(Invoice.number)
    ]
