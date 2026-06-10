"""A finding module = a query over the reconciled data + a report template.

Modules are declared (and enabled) in the matter preset, not in core code.
Each returns: a headline number that feeds MASTER_SUMMARY, a per-row evidence
table, and a figure chain so the number is clickable like everything else.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass
class FindingResult:
    value: str                       # decimal string headline number
    rows: list[dict] = field(default_factory=list)
    chain: list[dict] = field(default_factory=list)
    description: str = ""
    # Headline adjustments — amounts NOT already captured by per-invoice
    # unpaid (billed − paid), rolled into the dual headline by bucket:
    #   floor_adj      → added to both the floor and with-verification balances
    #   verified_adj   → added to the with-verification balance only (disputed)
    #   set_aside_adj  → added to the duplicates-set-aside figure
    # A module whose dollars already show up as per-invoice unpaid (e.g. a
    # short-paid invoice) MUST leave these at zero — no double counting.
    floor_adj: str = "0.00"
    verified_adj: str = "0.00"
    set_aside_adj: str = "0.00"


class FindingModule(ABC):
    key: str

    @abstractmethod
    def evaluate(self, ctx, ledger_by_invoice: dict, duplicate_of: dict) -> FindingResult: ...
