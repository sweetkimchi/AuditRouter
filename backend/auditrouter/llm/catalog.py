"""Model catalog: every model the router may choose, with vendor, list prices,
and per-task token estimates that drive the cost numbers in the routing plan
and decision log.

Prices are $ per 1M tokens. Anthropic prices are current list prices; the
OpenAI entries are CONFIGURABLE ESTIMATES (override via env or edit here) —
update them to your negotiated rates. Execution note: only Anthropic models
execute today (plus the offline mock); when a routed model's vendor has no
configured client, the call falls back to the Anthropic default for that task
while the routing log keeps the planned model + cost honest.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class ModelInfo:
    vendor: str            # anthropic | openai
    input_per_mtok: Decimal
    output_per_mtok: Decimal
    vision: bool = False


CATALOG: dict[str, ModelInfo] = {
    # Anthropic — list prices
    "claude-opus-4-8":   ModelInfo("anthropic", Decimal("5.00"), Decimal("25.00"), vision=True),
    "claude-sonnet-4-6": ModelInfo("anthropic", Decimal("3.00"), Decimal("15.00"), vision=True),
    "claude-haiku-4-5":  ModelInfo("anthropic", Decimal("1.00"), Decimal("5.00")),
    # OpenAI — configurable estimates, NOT list prices
    "gpt-5.5":           ModelInfo("openai", Decimal("3.00"), Decimal("12.00")),
    "gpt-5.4-mini":      ModelInfo("openai", Decimal("0.25"), Decimal("2.00")),
}

# Typical request shapes per routed task (input tokens, output tokens) —
# used only for the pre-run cost estimate and the per-decision cost column.
TASK_TOKENS: dict[str, tuple[int, int]] = {
    "match": (3_000, 200),
    "extract": (30_000, 2_000),
    "extract_scanned": (35_000, 2_500),
    "classify": (1_200, 100),
    "classify_scanned": (2_000, 150),
}


def est_cost_usd(task: str, model: str) -> Decimal:
    info = CATALOG.get(model)
    tokens = TASK_TOKENS.get(task)
    if info is None or tokens is None:
        return Decimal("0.00")
    in_tok, out_tok = tokens
    cost = (Decimal(in_tok) * info.input_per_mtok + Decimal(out_tok) * info.output_per_mtok) / Decimal(1_000_000)
    return cost.quantize(Decimal("0.0001"))


def vendor_of(model: str) -> str:
    info = CATALOG.get(model)
    return info.vendor if info else "anthropic"
