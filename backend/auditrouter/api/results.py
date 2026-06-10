from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..db import get_session
from ..deps import get_matter
from ..models import Matter
from ..summary import build_findings, build_recon_rows, build_summary

router = APIRouter()


@router.get("/matters/{matter_id}/summary")
def summary(matter: Matter = Depends(get_matter), db: Session = Depends(get_session)):
    return build_summary(db, matter)


@router.get("/matters/{matter_id}/reconciliation")
def reconciliation(matter: Matter = Depends(get_matter), db: Session = Depends(get_session)):
    return {"rows": build_recon_rows(db, matter)}


@router.get("/matters/{matter_id}/findings")
def findings(matter: Matter = Depends(get_matter), db: Session = Depends(get_session)):
    return build_findings(db, matter)
