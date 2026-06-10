"""Matter presets: the entire domain configuration surface.

A preset is data, not code. The engine reads it; finding modules receive it;
prompts interpolate it. See presets/nurse-staffing.yaml for the reference case.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field

from .config import settings


class LineType(BaseModel):
    key: str
    label: str
    synonyms: list[str] = []


class ModuleDecl(BaseModel):
    key: str
    enabled: bool = True
    title: str
    description: str = ""


class IndexFilters(BaseModel):
    skip_attachment_over_mb: int = 50
    max_pdf_pages: int = 60
    skip_filename_patterns: list[str] = []


class GrandTotal(BaseModel):
    amount_columns: list[str] = ["amount_due"]
    adjustment_columns: list[str] = ["adjustments"]


class Entities(BaseModel):
    vendor: str = "Vendor"
    payer: str = "Payer"
    third_party_payer: str | None = None


class Preset(BaseModel):
    key: str
    name: str
    description: str = ""
    entities: Entities = Entities()
    line_types: list[LineType] = []
    dedup_key: list[str] = ["person", "units", "service_date", "line_type"]
    person_field_label: str = "person"
    invoice_patterns: list[str] = []
    ledger_hints: dict[str, list[str]] = {}
    index_filters: IndexFilters = IndexFilters()
    grand_total: GrandTotal = GrandTotal()
    modules: list[ModuleDecl] = Field(default_factory=list)

    def enabled_modules(self) -> list[ModuleDecl]:
        return [m for m in self.modules if m.enabled]

    def planned_modules(self) -> list[ModuleDecl]:
        return [m for m in self.modules if not m.enabled]


def _load_file(path: Path) -> Preset:
    raw: dict[str, Any] = yaml.safe_load(path.read_text())
    return Preset.model_validate(raw)


def list_presets() -> list[Preset]:
    return [_load_file(p) for p in sorted(settings.presets_dir.glob("*.yaml"))]


def load_preset(key: str) -> Preset:
    for p in settings.presets_dir.glob("*.yaml"):
        preset = _load_file(p)
        if preset.key == key:
            return preset
    raise KeyError(f"unknown preset: {key}")
