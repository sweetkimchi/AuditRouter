from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..config import settings
from ..connectors.upload import upload_connector
from ..db import get_session
from ..deps import get_matter
from ..models import Attachment, Document, Matter, Source, Upload
from ..storage import storage

router = APIRouter()


def _ingest(db: Session, matter: Matter, filename: str, data: bytes) -> dict:
    try:
        source, stats = upload_connector.ingest(db, matter.id, filename=filename, data=data)
    except (ValueError, RuntimeError) as e:
        raise HTTPException(400, str(e))
    return {"source_id": source.id, "status": "ingested", **stats}


@router.post("/matters/{matter_id}/evidence/upload")
async def simple_upload(file: UploadFile, matter: Matter = Depends(get_matter),
                        db: Session = Depends(get_session)):
    data = await file.read()
    return _ingest(db, matter, file.filename or "upload.bin", data)


class UploadInit(BaseModel):
    filename: str
    size: int


@router.post("/matters/{matter_id}/evidence/uploads/init")
def chunked_init(body: UploadInit, matter: Matter = Depends(get_matter),
                 db: Session = Depends(get_session)):
    existing = (
        db.query(Upload)
        .filter(Upload.matter_id == matter.id, Upload.filename == body.filename,
                Upload.size == body.size, Upload.completed.is_(False))
        .first()
    )
    if existing:
        return {"upload_id": existing.id, "chunk_size": existing.chunk_size,
                "received": existing.received}
    up = Upload(matter_id=matter.id, filename=body.filename, size=body.size,
                chunk_size=settings.upload_chunk_size, received=[])
    db.add(up)
    db.commit()
    return {"upload_id": up.id, "chunk_size": up.chunk_size, "received": []}


@router.put("/matters/{matter_id}/evidence/uploads/{upload_id}/chunks/{index}")
async def chunked_put(upload_id: str, index: int, request: Request,
                      matter: Matter = Depends(get_matter), db: Session = Depends(get_session)):
    up = db.get(Upload, upload_id)
    if up is None or up.matter_id != matter.id:
        raise HTTPException(404, "upload not found")
    data = await request.body()
    storage.put(matter.id, f"uploads/{up.id}/chunk_{index:06d}", data)
    received = sorted(set(up.received) | {index})
    up.received = received
    db.commit()
    return {"received": received}


@router.post("/matters/{matter_id}/evidence/uploads/{upload_id}/complete")
def chunked_complete(upload_id: str, matter: Matter = Depends(get_matter),
                     db: Session = Depends(get_session)):
    up = db.get(Upload, upload_id)
    if up is None or up.matter_id != matter.id:
        raise HTTPException(404, "upload not found")
    expected = (up.size + up.chunk_size - 1) // up.chunk_size
    missing = [i for i in range(expected) if i not in set(up.received)]
    if missing:
        raise HTTPException(409, f"missing chunks: {missing[:10]}")
    data = b"".join(
        storage.get(matter.id, f"uploads/{up.id}/chunk_{i:06d}") for i in range(expected)
    )
    if len(data) != up.size:
        raise HTTPException(409, f"assembled size {len(data)} != declared {up.size}")
    up.completed = True
    db.commit()
    return _ingest(db, matter, up.filename, data)


@router.get("/matters/{matter_id}/evidence/sources")
def list_sources(matter: Matter = Depends(get_matter), db: Session = Depends(get_session)):
    out = []
    for src in db.query(Source).filter(Source.matter_id == matter.id).order_by(Source.created_at):
        docs = db.query(Document).filter(Document.source_id == src.id).count()
        atts = (
            db.query(Attachment).join(Document, Attachment.document_id == Document.id)
            .filter(Document.source_id == src.id).count()
        )
        out.append({"id": src.id, "kind": src.kind, "filename": src.filename,
                    "documents": docs, "attachments": atts,
                    "created_at": src.created_at.isoformat() + "Z"})
    return out
