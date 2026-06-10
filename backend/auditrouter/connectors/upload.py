from __future__ import annotations

import mimetypes

from sqlalchemy.orm import Session

from ..ids import new_id
from ..ingest.mail import CanonicalMessage, parse_any
from ..models import Attachment, Document, Source
from ..storage import storage
from .base import EvidenceConnector


class UploadConnector(EvidenceConnector):
    kind = "upload"

    def ingest(self, db: Session, matter_id: str, *, filename: str, data: bytes) -> tuple[Source, dict]:
        messages = parse_any(filename, data)
        source = Source(matter_id=matter_id, kind=self.kind, filename=filename)
        db.add(source)
        db.flush()

        stats = {"documents": 0, "attachments": 0, "skipped": []}
        seen_hashes = {
            sha for (sha,) in db.query(Document.sha256).filter(Document.matter_id == matter_id)
        }
        for msg in messages:
            if msg.sha256 in seen_hashes:
                stats["skipped"].append({"reason": "duplicate message", "item": msg.subject})
                continue
            seen_hashes.add(msg.sha256)
            doc = self._store_message(db, matter_id, source.id, msg)
            stats["documents"] += 1
            stats["attachments"] += len(doc.attachments)
        db.commit()
        return source, stats

    def _store_message(
        self, db: Session, matter_id: str, source_id: str, msg: CanonicalMessage
    ) -> Document:
        doc_id = new_id("doc")
        raw_key = f"raw/{doc_id}.eml"
        storage.put(matter_id, raw_key, msg.raw)
        # SQLite's DATETIME column rejects tz-aware values; normalize to naive UTC.
        date = msg.date
        if date is not None and date.tzinfo is not None:
            date = date.astimezone(tz=None).replace(tzinfo=None)
        doc = Document(
            id=doc_id,
            matter_id=matter_id,
            source_id=source_id,
            subject=msg.subject,
            sender=msg.sender,
            recipients=msg.recipients,
            date=date,
            body_text=msg.body_text,
            raw_key=raw_key,
            sha256=msg.sha256,
        )
        db.add(doc)
        for att in msg.attachments:
            att_id = new_id("att")
            att_key = f"attachments/{att_id}/{att.filename}"
            storage.put(matter_id, att_key, att.data)
            content_type = att.content_type
            if content_type == "application/octet-stream":
                guessed, _ = mimetypes.guess_type(att.filename)
                content_type = guessed or content_type
            db.add(
                Attachment(
                    id=att_id,
                    matter_id=matter_id,
                    document_id=doc_id,
                    filename=att.filename,
                    content_type=content_type,
                    size=len(att.data),
                    raw_key=att_key,
                )
            )
        db.flush()
        return doc


upload_connector = UploadConnector()
