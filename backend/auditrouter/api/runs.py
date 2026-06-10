from __future__ import annotations

import threading

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from sqlalchemy.orm import Session

from ..db import get_session, session_scope
from ..deps import get_matter
from ..llm.router import routing_summary
from ..models import Matter, RouteDecision, Run
from ..pipeline.orchestrator import estimate_run, execute_run, initial_stages

router = APIRouter()


def run_json(run: Run, db: Session | None = None) -> dict:
    return {
        "id": run.id, "status": run.status,
        "started_at": run.started_at.isoformat() + "Z" if run.started_at else None,
        "finished_at": run.finished_at.isoformat() + "Z" if run.finished_at else None,
        "estimate": run.estimate,
        "stages": run.stages or initial_stages(),
        "coverage": run.coverage or {},
        "routing": routing_summary(db, run.id) if db is not None else {},
        "error": run.error,
    }


class RunCreate(BaseModel):
    estimate_only: bool = False


def _execute_in_thread(run_id: str) -> None:
    def target():
        with session_scope() as db:
            execute_run(db, run_id)

    threading.Thread(target=target, daemon=True, name=f"pipeline-{run_id}").start()


@router.post("/matters/{matter_id}/runs")
def create_run(body: RunCreate, matter: Matter = Depends(get_matter),
               db: Session = Depends(get_session)):
    estimate = estimate_run(db, matter.id)
    if body.estimate_only:
        return {"id": None, "status": "estimate", "estimate": estimate,
                "stages": initial_stages(), "coverage": {}, "error": None,
                "started_at": None, "finished_at": None}

    active = (db.query(Run)
              .filter(Run.matter_id == matter.id, Run.status.in_(["queued", "running"]))
              .first())
    if active:
        return run_json(active, db)

    # resume semantics: a failed run is continued (succeeded stages keep their
    # status); otherwise start fresh — stages are individually idempotent anyway.
    failed = (db.query(Run).filter(Run.matter_id == matter.id, Run.status == "failed")
              .order_by(Run.created_at.desc()).first())
    if failed:
        failed.status = "queued"
        failed.error = None
        # copy: reassigning the same list object would not mark the JSON column dirty
        stages = [dict(s) for s in (failed.stages or initial_stages())]
        for s in stages:
            if s["status"] == "failed":
                s["status"] = "pending"
        failed.stages = stages
        run = failed
    else:
        run = Run(matter_id=matter.id, stages=initial_stages(), estimate=estimate)
        db.add(run)
    run.estimate = estimate
    db.commit()
    _execute_in_thread(run.id)
    return run_json(run, db)


@router.get("/matters/{matter_id}/runs/latest")
def latest_run(matter: Matter = Depends(get_matter), db: Session = Depends(get_session)):
    run = (db.query(Run).filter(Run.matter_id == matter.id)
           .order_by(Run.created_at.desc()).first())
    if run is None:
        raise HTTPException(404, "no runs yet")
    return run_json(run, db)


@router.get("/matters/{matter_id}/runs/{run_id}")
def get_run(run_id: str, matter: Matter = Depends(get_matter), db: Session = Depends(get_session)):
    run = db.get(Run, run_id)
    if run is None or run.matter_id != matter.id:
        raise HTTPException(404, "run not found")
    return run_json(run, db)


@router.get("/matters/{matter_id}/runs/{run_id}/routing")
def routing_log(run_id: str, matter: Matter = Depends(get_matter),
                db: Session = Depends(get_session)):
    run = db.get(Run, run_id)
    if run is None or run.matter_id != matter.id:
        raise HTTPException(404, "run not found")
    decisions = (
        db.query(RouteDecision)
        .filter(RouteDecision.run_id == run_id)
        .order_by(RouteDecision.created_at, RouteDecision.id)
        .limit(1000)
        .all()
    )
    summary = routing_summary(db, run_id)
    return {
        "decisions": [
            {"id": d.id, "task": d.task, "item": d.item, "model": d.model,
             "provider": d.provider, "importance": d.importance, "reason": d.reason,
             "est_cost_usd": d.est_cost_usd,
             "created_at": d.created_at.isoformat() + "Z"}
            for d in decisions
        ],
        "by_model": summary["by_model"],
        "by_importance": summary["by_importance"],
        "est_cost_usd": summary["est_cost_usd"],
    }
