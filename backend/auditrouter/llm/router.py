"""The model router — the "Router" in AuditRouter.

Every LLM request is routed across vendors and tiers by task importance, with
a per-call cost estimate, and every decision is persisted (RouteDecision): the
routing plan before the run, the live aggregate during it, the per-request
decision log after.

Importance tiers and default models (env-overridable):
  bulk     → gpt-5.4-mini      high volume, low per-call stakes, cheapest tier
  standard → gpt-5.5           file classification; picks the totals file
  high     → claude-opus-4-8   names the exact cells behind dollar figures
  critical → claude-opus-4-8   scanned/photographed sources; vision-grade

Execution note: routed models from vendors without a configured client fall
back to the Anthropic default for that task at execution time; the log keeps
the routed model + cost so the plan stays inspectable.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy.orm import Session

from ..config import settings
from ..models import RouteDecision
from .catalog import est_cost_usd, vendor_of

TIER_MODELS = {
    "bulk": os.environ.get("AUDITROUTER_MODEL_BULK", "gpt-5.4-mini"),
    "standard": os.environ.get("AUDITROUTER_MODEL_STANDARD", "gpt-5.5"),
    "high": os.environ.get("AUDITROUTER_MODEL_HIGH", "claude-opus-4-8"),
    "critical": os.environ.get("AUDITROUTER_MODEL_CRITICAL", "claude-opus-4-8"),
}


@dataclass(frozen=True)
class Route:
    task: str
    model: str
    importance: str  # critical | high | standard | bulk
    reason: str

    @property
    def est_cost(self) -> Decimal:
        return est_cost_usd(self.task, self.model)

    @property
    def vendor(self) -> str:
        return vendor_of(self.model)

    def execution_model(self) -> str | None:
        """Model to pass to the executing provider; None = provider default.
        Non-Anthropic vendors have no configured client yet, so execution
        falls back while the log keeps the routed model honest."""
        return self.model if self.vendor == "anthropic" else None


def route(task: str, *, scanned: bool = False) -> Route:
    if task == "match":
        return Route(
            task="match", model=TIER_MODELS["bulk"], importance="bulk",
            reason="high-volume email→invoice matching; per-call stakes low; "
                   "cheapest tier wins, invoice universe prompt-cached",
        )
    if task == "extract":
        if scanned:
            return Route(
                task="extract_scanned", model=TIER_MODELS["critical"], importance="critical",
                reason="source has no text layer (scanned/photographed) — "
                       "vision-grade model required",
            )
        return Route(
            task="extract", model=TIER_MODELS["high"], importance="high",
            reason="names the exact cells behind dollar figures; agentic reasoning",
        )
    if task == "classify":
        if scanned:
            return Route(
                task="classify_scanned", model=TIER_MODELS["critical"], importance="critical",
                reason="image/scan without text layer — classification needs vision",
            )
        return Route(
            task="classify", model=TIER_MODELS["standard"], importance="standard",
            reason="file labels select which file feeds the authoritative grand total",
        )
    raise ValueError(f"unknown routing task: {task}")


def routing_plan() -> list[dict]:
    """The pre-run plan shown in the cost estimate (Review & Run step)."""
    plan = [route("match"), route("classify"), route("extract"), route("extract", scanned=True)]
    return [
        {"task": r.task, "model": r.model, "vendor": r.vendor, "importance": r.importance,
         "reason": r.reason, "est_cost_per_call_usd": str(r.est_cost)}
        for r in plan
    ]


def log_decision(db: Session, *, matter_id: str, run_id: str, provider: str,
                 decision: Route, item: str) -> Route:
    db.add(RouteDecision(
        matter_id=matter_id, run_id=run_id, task=decision.task, item=item[:300],
        model=decision.model, provider=provider, importance=decision.importance,
        reason=decision.reason, est_cost_usd=str(decision.est_cost),
    ))
    return decision


def routing_summary(db: Session, run_id: str) -> dict:
    rows = db.query(
        RouteDecision.model, RouteDecision.importance, RouteDecision.est_cost_usd
    ).filter(RouteDecision.run_id == run_id).all()
    by_model: dict[str, int] = {}
    by_importance: dict[str, int] = {}
    total = Decimal("0")
    for model, importance, cost in rows:
        by_model[model] = by_model.get(model, 0) + 1
        by_importance[importance] = by_importance.get(importance, 0) + 1
        try:
            total += Decimal(cost or "0")
        except Exception:
            pass
    return {"decisions": len(rows), "by_model": by_model, "by_importance": by_importance,
            "est_cost_usd": str(total.quantize(Decimal("0.01")))}
