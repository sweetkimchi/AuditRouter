from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .api import evidence, exports, ledger, matters, results, runs, viewer
from .db import init_db


def create_app() -> FastAPI:
    init_db()
    app = FastAPI(title="AuditRouter", version="0.1.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:3000"],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    for r in (matters.router, evidence.router, ledger.router, runs.router,
              results.router, viewer.router, exports.router):
        app.include_router(r, prefix="/api")

    @app.get("/api/health")
    def health():
        return {"ok": True}

    return app


app = create_app()
