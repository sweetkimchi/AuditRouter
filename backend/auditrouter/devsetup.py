"""python -m auditrouter.devsetup — init db + dev org/API key."""
from __future__ import annotations

from .db import init_db, session_scope
from .models import ApiKey, Org

DEV_TOKEN = "dev"


def main() -> None:
    init_db()
    with session_scope() as db:
        key = db.query(ApiKey).filter(ApiKey.token == DEV_TOKEN).first()
        if key:
            print("dev API key already exists (X-API-Key: dev)")
            return
        org = Org(name="Dev Org")
        db.add(org)
        db.flush()
        db.add(ApiKey(org_id=org.id, token=DEV_TOKEN, label="dev"))
        print("created Dev Org with API key 'dev' (send header X-API-Key: dev)")


if __name__ == "__main__":
    main()
