"""The pipeline DAG: a linear chain of idempotent, individually-resumable stages.

Durability model (MVP): every stage's work is recorded in the DB and each stage
skips work that is already done (assignments exist, attachment classified, ...),
so re-running a failed run resumes where it left off. Production path: lift the
same stage functions onto Temporal/Celery without changing them.
"""
from __future__ import annotations

import traceback
from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from ..llm.provider import LLMProvider, get_provider
from ..models import Matter, Run
from ..presets import Preset, load_preset

STAGE_DEFS = [
    ("index", "Index corpus"),
    ("match", "Match emails to invoices"),
    ("extract", "Extract audit chains"),
    ("sibling_rescue", "Sibling rescue"),
    ("folders", "Build evidence folders"),
    ("recover", "Recover dropped files"),
    ("classify", "Classify files"),
    ("totals", "Parse grand totals"),
    ("reconcile", "Reconcile billed vs paid"),
    ("render", "Render deliverables"),
]


def initial_stages() -> list[dict]:
    return [
        {"key": k, "label": label, "status": "pending", "progress": 0.0, "detail": ""}
        for k, label in STAGE_DEFS
    ]


@dataclass
class StageContext:
    db: Session
    matter: Matter
    preset: Preset
    run: Run
    provider: LLMProvider
    _stage_index: int = 0
    coverage: dict = field(default_factory=dict)

    def progress(self, frac: float, detail: str = "") -> None:
        stage = self.run.stages[self._stage_index]
        stage["progress"] = round(min(1.0, max(0.0, frac)), 3)
        if detail:
            stage["detail"] = detail
        flag_modified(self.run, "stages")
        self.db.commit()

    def add_skip(self, reason: str, item: str) -> None:
        self.coverage.setdefault("skipped", []).append({"reason": reason, "item": item})
        self._save_coverage()

    def set_coverage(self, key: str, value) -> None:
        self.coverage[key] = value
        self._save_coverage()

    def _save_coverage(self) -> None:
        self.run.coverage = dict(self.coverage)
        flag_modified(self.run, "coverage")
        self.db.commit()


def _stage_fn(key: str):
    from .stages import classify, extract, folders, index, match, recover, reconcile, render, sibling_rescue, totals

    return {
        "index": index.run,
        "match": match.run,
        "extract": extract.run,
        "sibling_rescue": sibling_rescue.run,
        "folders": folders.run,
        "recover": recover.run,
        "classify": classify.run,
        "totals": totals.run,
        "reconcile": reconcile.run,
        "render": render.run,
    }[key]


def execute_run(db: Session, run_id: str) -> None:
    run = db.get(Run, run_id)
    matter = db.get(Matter, run.matter_id)
    preset = load_preset(matter.preset)

    run.status = "running"
    run.started_at = datetime.now(timezone.utc).replace(tzinfo=None)
    if not run.stages:
        run.stages = initial_stages()
    db.commit()

    ctx = StageContext(
        db=db, matter=matter, preset=preset, run=run,
        provider=get_provider(), coverage=dict(run.coverage or {}),
    )

    for i, (key, _label) in enumerate(STAGE_DEFS):
        stage = run.stages[i]
        if stage["status"] == "succeeded":
            continue
        ctx._stage_index = i
        stage["status"] = "running"
        flag_modified(run, "stages")
        db.commit()
        try:
            _stage_fn(key)(ctx)
            stage["status"] = "succeeded"
            stage["progress"] = 1.0
            flag_modified(run, "stages")
            db.commit()
        except Exception as e:  # noqa: BLE001 — a stage failure must mark the run, not crash the worker
            db.rollback()
            stage["status"] = "failed"
            stage["detail"] = str(e)[:500]
            flag_modified(run, "stages")
            run.status = "failed"
            run.error = f"{e}\n{traceback.format_exc()[-3000:]}"
            run.finished_at = datetime.now(timezone.utc).replace(tzinfo=None)
            db.commit()
            return

    run.status = "succeeded"
    run.finished_at = datetime.now(timezone.utc).replace(tzinfo=None)
    db.commit()


def estimate_run(db: Session, matter_id: str) -> dict:
    """Cost estimate + model-routing plan shown before every run (PRD §6c)."""
    from ..llm.router import routing_plan
    from ..models import Attachment, Document, Invoice

    docs = db.query(Document).filter(Document.matter_id == matter_id).count()
    atts = db.query(Attachment).filter(Attachment.matter_id == matter_id).count()
    invoices = db.query(Invoice).filter(Invoice.matter_id == matter_id).count()
    # one match call per doc + one extraction per invoice + one classify per attachment
    llm_calls = docs + invoices + atts
    # rough blended rate; refined by real token metering later
    est = round(docs * 0.005 + invoices * 0.08 + atts * 0.004, 2)
    return {"documents": docs, "llm_calls": llm_calls, "est_cost_usd": f"{est:.2f}",
            "routing_plan": routing_plan()}
