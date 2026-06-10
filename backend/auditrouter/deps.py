from __future__ import annotations

from fastapi import Depends, Header, HTTPException, Query
from sqlalchemy.orm import Session

from .db import get_session
from .models import ApiKey, Matter, Org


def get_org(
    db: Session = Depends(get_session),
    x_api_key: str | None = Header(default=None),
    key: str | None = Query(default=None),
) -> Org:
    """Dev auth: API key -> org, via header or `?key=` query param (the latter
    for raw-byte links opened directly in a browser tab, which cannot carry
    headers). Production path: SSO sessions + signed expiring URLs for bytes;
    every query below stays org-scoped either way."""
    token = x_api_key or key
    if not token:
        raise HTTPException(401, "missing X-API-Key header")
    api_key = db.query(ApiKey).filter(ApiKey.token == token).first()
    if api_key is None:
        raise HTTPException(401, "invalid API key")
    return db.get(Org, api_key.org_id)


def get_matter(
    matter_id: str,
    db: Session = Depends(get_session),
    org: Org = Depends(get_org),
) -> Matter:
    matter = db.get(Matter, matter_id)
    if matter is None or matter.org_id != org.id:  # row-level isolation, no cross-tenant reads
        raise HTTPException(404, "matter not found")
    return matter
