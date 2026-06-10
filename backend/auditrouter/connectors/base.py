"""EvidenceConnector: the one interface every evidence source implements.

The pipeline is source-agnostic — it only ever sees Document/Attachment rows.
Implemented: UploadConnector (EML/MBOX/ZIP/PST).
Planned (same interface): Microsoft Graph (OAuth), Gmail (OAuth),
Relativity (OAuth2 client-credentials) — see PRD §4/§6b.
"""
from __future__ import annotations

from abc import ABC, abstractmethod

from sqlalchemy.orm import Session

from ..models import Source


class EvidenceConnector(ABC):
    kind: str

    @abstractmethod
    def ingest(self, db: Session, matter_id: str, **kwargs) -> Source:
        """Normalize source material into Document/Attachment rows + stored bytes."""
