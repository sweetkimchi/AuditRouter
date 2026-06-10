from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_session
from ..deps import get_matter, get_org
from ..models import (
    Assignment, Attachment, AuditSlot, Document, Export, Figure, Finding,
    Invoice, Ledger, LedgerEntry, LineItem, Matter, Org, Reconciliation,
    RouteDecision, Run, Source, Upload,
)
from ..presets import load_preset
from ..storage import storage

router = APIRouter()


class MatterCreate(BaseModel):
    name: str
    preset: str = "blank"


def matter_json(db: Session, m: Matter) -> dict:
    def count(model):
        return db.query(model).filter(model.matter_id == m.id).count()

    docs = count(Document)
    ledger_entries = count(LedgerEntry)
    has_run = db.query(Run).filter(Run.matter_id == m.id).count() > 0
    return {
        "id": m.id, "name": m.name, "preset": m.preset,
        "created_at": m.created_at.isoformat() + "Z",
        "paid": m.paid or settings.dev_bypass_payment,
        "counts": {
            "documents": docs, "attachments": count(Attachment),
            "invoices": count(Invoice), "ledger_entries": ledger_entries,
        },
        "wizard": {
            "evidence_connected": docs > 0,
            "ledger_mapped": ledger_entries > 0,
            "has_run": has_run,
        },
    }


@router.post("/matters", status_code=201)
def create_matter(body: MatterCreate, db: Session = Depends(get_session), org: Org = Depends(get_org)):
    try:
        load_preset(body.preset)
    except KeyError:
        raise HTTPException(400, f"unknown preset: {body.preset}")
    m = Matter(org_id=org.id, name=body.name, preset=body.preset)
    db.add(m)
    db.commit()
    return matter_json(db, m)


@router.get("/matters")
def list_matters(db: Session = Depends(get_session), org: Org = Depends(get_org)):
    matters = db.query(Matter).filter(Matter.org_id == org.id).order_by(Matter.created_at.desc()).all()
    return [matter_json(db, m) for m in matters]


@router.get("/matters/{matter_id}")
def get_one(matter: Matter = Depends(get_matter), db: Session = Depends(get_session)):
    return matter_json(db, matter)


@router.delete("/matters/{matter_id}", status_code=204)
def purge(matter: Matter = Depends(get_matter), db: Session = Depends(get_session)):
    """One-click matter purge: rows + stored bytes (PRD §9)."""
    for model in (Figure, Finding, Reconciliation, LineItem, AuditSlot, Assignment,
                  Invoice, LedgerEntry, Ledger, Attachment, Document, Source, Upload,
                  RouteDecision, Run, Export):
        db.query(model).filter(model.matter_id == matter.id).delete()
    db.delete(matter)
    db.commit()
    storage.purge_matter(matter.id)
