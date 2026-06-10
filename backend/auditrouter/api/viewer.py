"""Evidence-viewer endpoints: figures (provenance chains), documents,
attachment bytes, spreadsheet grids. Every figure URL is stable + shareable.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from ..db import get_session
from ..deps import get_matter
from ..ingest import sheets
from ..models import Attachment, Document, Figure, Matter
from ..storage import storage

router = APIRouter()


@router.get("/matters/{matter_id}/attachments")
def list_attachments(matter: Matter = Depends(get_matter), db: Session = Depends(get_session)):
    """The evidence-file inventory: every corpus file, clickable. Skipped files
    are included with their reason — coverage is never hidden."""
    out = []
    atts = (
        db.query(Attachment, Document)
        .join(Document, Attachment.document_id == Document.id)
        .filter(Attachment.matter_id == matter.id)
        .order_by(Attachment.filename)
        .all()
    )
    for att, doc in atts:
        name = att.filename.lower()
        out.append({
            "id": att.id, "filename": att.filename, "content_type": att.content_type,
            "size": att.size, "file_class": att.file_class,
            "skipped_reason": att.skipped_reason,
            "scanned": (name.endswith((".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff"))
                        and not (att.text_excerpt or "").strip() and not att.sheets_meta),
            "enhanced": bool(att.enhanced_key),
            "has_grid": bool(att.sheets_meta),
            "document": {"id": doc.id, "subject": doc.subject,
                         "date": doc.date.isoformat() + "Z" if doc.date else None},
        })
    return out


@router.get("/matters/{matter_id}/attachments/{att_id}/scan")
def attachment_scan_original(att_id: str, matter: Matter = Depends(get_matter),
                             db: Session = Depends(get_session)):
    """The scanned original as a plain PNG (extracted from the PDF when
    needed) — renders reliably as an <img> where PDF iframes do not."""
    att = db.get(Attachment, att_id)
    if att is None or att.matter_id != matter.id:
        raise HTTPException(404, "attachment not found")
    key = f"enhanced/{att.id}.original.png"
    if not storage.exists(matter.id, key):
        raise HTTPException(404, "no extracted scan image for this file")
    return Response(
        storage.get(matter.id, key), media_type="image/png",
        headers={"Content-Disposition": f'inline; filename="{att.filename}.original.png"'},
    )


@router.get("/matters/{matter_id}/attachments/{att_id}/enhanced")
def attachment_enhanced(att_id: str, matter: Matter = Depends(get_matter),
                        db: Session = Depends(get_session)):
    """The scanned path's cleaned rendition (PNG) of a fuzzy source."""
    att = db.get(Attachment, att_id)
    if att is None or att.matter_id != matter.id:
        raise HTTPException(404, "attachment not found")
    if not att.enhanced_key:
        raise HTTPException(404, "no enhanced rendition for this file")
    return Response(
        storage.get(matter.id, att.enhanced_key), media_type="image/png",
        headers={"Content-Disposition": f'inline; filename="{att.filename}.enhanced.png"'},
    )


@router.get("/matters/{matter_id}/figures/{figure_id}")
def get_figure(figure_id: str, matter: Matter = Depends(get_matter),
               db: Session = Depends(get_session)):
    fig = (db.query(Figure)
           .filter(Figure.matter_id == matter.id, Figure.figure_id == figure_id)
           .first())
    if fig is None:
        raise HTTPException(404, "figure not found — run the pipeline first")
    return {"figure": fig.figure_id, "label": fig.label, "value": fig.value,
            "chain": fig.chain}


@router.get("/matters/{matter_id}/documents/{doc_id}")
def get_document(doc_id: str, matter: Matter = Depends(get_matter),
                 db: Session = Depends(get_session)):
    doc = db.get(Document, doc_id)
    if doc is None or doc.matter_id != matter.id:
        raise HTTPException(404, "document not found")
    return {
        "id": doc.id, "subject": doc.subject, "from": doc.sender, "to": doc.recipients,
        "date": doc.date.isoformat() + "Z" if doc.date else None,
        "body_text": doc.body_text, "body_html": None,
        "attachments": [
            {"id": a.id, "filename": a.filename, "content_type": a.content_type, "size": a.size}
            for a in doc.attachments
        ],
    }


@router.get("/matters/{matter_id}/documents/{doc_id}/raw")
def document_raw(doc_id: str, matter: Matter = Depends(get_matter),
                 db: Session = Depends(get_session)):
    doc = db.get(Document, doc_id)
    if doc is None or doc.matter_id != matter.id:
        raise HTTPException(404, "document not found")
    return Response(storage.get(matter.id, doc.raw_key), media_type="message/rfc822")


@router.get("/matters/{matter_id}/attachments/{att_id}/raw")
def attachment_raw(att_id: str, matter: Matter = Depends(get_matter),
                   db: Session = Depends(get_session)):
    att = db.get(Attachment, att_id)
    if att is None or att.matter_id != matter.id:
        raise HTTPException(404, "attachment not found")
    return Response(
        storage.get(matter.id, att.raw_key), media_type=att.content_type,
        headers={"Content-Disposition": f'inline; filename="{att.filename}"'},
    )


@router.get("/matters/{matter_id}/attachments/{att_id}/grid")
def attachment_grid(att_id: str, sheet: str | None = None,
                    matter: Matter = Depends(get_matter), db: Session = Depends(get_session)):
    att = db.get(Attachment, att_id)
    if att is None or att.matter_id != matter.id:
        raise HTTPException(404, "attachment not found")
    if not att.filename.lower().endswith(".xlsx"):
        raise HTTPException(400, "not a spreadsheet attachment")
    return sheets.grid(storage.get(matter.id, att.raw_key), sheet)
