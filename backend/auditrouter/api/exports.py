from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..billing.stripe_gate import checkout_url, handle_webhook, is_paid
from ..db import get_session
from ..deps import get_matter, get_org
from ..models import Export, Matter
from ..storage import storage

router = APIRouter()

DELIVERABLE_TYPES = {
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pdf": "application/pdf",
}


def _media_type(name: str) -> str:
    for ext, mt in DELIVERABLE_TYPES.items():
        if name.endswith(ext):
            return mt
    return "application/octet-stream"


def _deliverable_names(matter_id: str) -> list[str]:
    root = storage.open_path(matter_id, "deliverables")
    if not root.exists():
        return []
    return sorted(p.name for p in root.iterdir() if p.is_file())


@router.post("/matters/{matter_id}/exports")
def create_export(matter: Matter = Depends(get_matter), db: Session = Depends(get_session)):
    names = _deliverable_names(matter.id)
    if not names:
        raise HTTPException(409, "no deliverables yet — run the pipeline first")
    if not is_paid(matter):
        return JSONResponse(
            status_code=402,
            content={"detail": "payment required to export",
                     "checkout_url": checkout_url(matter)},
        )
    export = Export(matter_id=matter.id, files=names)
    db.add(export)
    db.commit()
    for name in names:
        storage.put(matter.id, f"exports/{export.id}/{name}",
                    storage.get(matter.id, f"deliverables/{name}"))
    return {
        "export_id": export.id,
        "files": [{"name": n, "url": f"/api/matters/{matter.id}/exports/{export.id}/{n}"}
                  for n in names],
    }


@router.get("/matters/{matter_id}/exports")
def list_exports(matter: Matter = Depends(get_matter), db: Session = Depends(get_session)):
    return [
        {"export_id": e.id, "created_at": e.created_at.isoformat() + "Z",
         "files": [{"name": n, "url": f"/api/matters/{matter.id}/exports/{e.id}/{n}"}
                   for n in e.files]}
        for e in db.query(Export).filter(Export.matter_id == matter.id).order_by(Export.created_at.desc())
    ]


@router.get("/matters/{matter_id}/exports/{export_id}/{filename}")
def download(export_id: str, filename: str, matter: Matter = Depends(get_matter),
             db: Session = Depends(get_session)):
    export = db.get(Export, export_id)
    if export is None or export.matter_id != matter.id or filename not in export.files:
        raise HTTPException(404, "export file not found")
    if not is_paid(matter):
        raise HTTPException(402, "payment required")
    data = storage.get(matter.id, f"exports/{export_id}/{filename}")
    return Response(data, media_type=_media_type(filename),
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.get("/matters/{matter_id}/deliverables/{filename}")
def deliverable(filename: str, matter: Matter = Depends(get_matter)):
    """In-app preview of rendered deliverables (paid: also linked from PDFs)."""
    if not is_paid(matter):
        raise HTTPException(402, "payment required")
    if filename not in _deliverable_names(matter.id):
        raise HTTPException(404, "deliverable not found")
    return Response(storage.get(matter.id, f"deliverables/{filename}"),
                    media_type=_media_type(filename))


class CheckoutBody(BaseModel):
    matter_id: str


@router.post("/billing/checkout")
def billing_checkout(body: CheckoutBody, db: Session = Depends(get_session),
                     org=Depends(get_org)):
    matter = db.get(Matter, body.matter_id)
    if matter is None or matter.org_id != org.id:
        raise HTTPException(404, "matter not found")
    return {"checkout_url": checkout_url(matter)}


@router.post("/billing/webhook")
async def billing_webhook(request: Request, db: Session = Depends(get_session)):
    payload = await request.body()
    return handle_webhook(payload, request.headers.get("stripe-signature"), db)
