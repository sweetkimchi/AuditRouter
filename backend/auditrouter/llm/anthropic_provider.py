"""Anthropic-backed provider.

- Bulk matching: claude-sonnet-4-6, invoice universe in a prompt-cached system
  block (the universe is identical across the whole stage, so every call after
  the first reads it at ~0.1x cost).
- Agentic extraction + classification: claude-opus-4-8, adaptive thinking,
  structured outputs via client.messages.parse() (Pydantic-validated).
"""
from __future__ import annotations

import anthropic

from ..config import settings
from ..presets import Preset
from . import prompts
from .types import ExtractionPlan, FileClassification, MatchResult, VALID_FILE_CLASSES
from .provider import LLMProvider


class AnthropicProvider(LLMProvider):
    name = "anthropic"

    def __init__(self) -> None:
        self.client = anthropic.Anthropic(api_key=settings.anthropic_api_key)

    def match_document(
        self, preset: Preset, invoice_numbers: list[str], subject: str, body: str,
        attachment_names: list[str], model: str | None = None,
    ) -> MatchResult:
        system = [
            {
                "type": "text",
                "text": prompts.match_system(preset, invoice_numbers),
                "cache_control": {"type": "ephemeral"},
            }
        ]
        user = (
            f"SUBJECT: {subject}\n"
            f"ATTACHMENTS: {', '.join(attachment_names) or '(none)'}\n"
            f"BODY:\n{body[:6000]}"
        )
        response = self.client.messages.parse(
            model=model or settings.model_match,
            max_tokens=1024,
            system=system,
            messages=[{"role": "user", "content": user}],
            output_format=MatchResult,
        )
        result = response.parsed_output or MatchResult()
        universe = set(invoice_numbers)
        result.invoice_numbers = [n for n in result.invoice_numbers if n in universe]
        return result

    def plan_extraction(self, preset: Preset, invoice_number: str, thread_context: str,
                        model: str | None = None) -> ExtractionPlan:
        response = self.client.messages.parse(
            model=model or settings.model_extract,
            max_tokens=16000,
            thinking={"type": "adaptive"},
            system=prompts.extraction_system(preset),
            messages=[
                {
                    "role": "user",
                    "content": f"INVOICE: {invoice_number}\n\nTHREAD:\n{thread_context[:100_000]}",
                }
            ],
            output_format=ExtractionPlan,
        )
        return response.parsed_output or ExtractionPlan()

    def classify_file(self, preset: Preset, filename: str, excerpt: str,
                      model: str | None = None) -> FileClassification:
        response = self.client.messages.parse(
            model=model or settings.model_classify,
            max_tokens=512,
            system=prompts.classify_system(preset),
            messages=[
                {"role": "user", "content": f"FILENAME: {filename}\nEXCERPT:\n{excerpt[:4000]}"}
            ],
            output_format=FileClassification,
        )
        result = response.parsed_output or FileClassification(label="other", confidence=0.0)
        if result.label not in VALID_FILE_CLASSES:
            result = FileClassification(label="other", confidence=result.confidence)
        return result
