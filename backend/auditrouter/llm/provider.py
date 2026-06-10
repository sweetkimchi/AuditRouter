"""Provider abstraction. AnthropicProvider when ANTHROPIC_API_KEY is set,
MockProvider otherwise (deterministic heuristics so the demo runs offline).
"""
from __future__ import annotations

from abc import ABC, abstractmethod

from ..config import settings
from ..presets import Preset
from .types import ExtractionPlan, FileClassification, MatchResult


class LLMProvider(ABC):
    """`model` is supplied per call by the router (llm/router.py) — providers
    never choose models themselves; they execute routed requests."""

    name: str

    @abstractmethod
    def match_document(
        self, preset: Preset, invoice_numbers: list[str], subject: str, body: str,
        attachment_names: list[str], model: str | None = None,
    ) -> MatchResult: ...

    @abstractmethod
    def plan_extraction(self, preset: Preset, invoice_number: str, thread_context: str,
                        model: str | None = None) -> ExtractionPlan: ...

    @abstractmethod
    def classify_file(self, preset: Preset, filename: str, excerpt: str,
                      model: str | None = None) -> FileClassification: ...


_provider: LLMProvider | None = None


def get_provider() -> LLMProvider:
    global _provider
    if _provider is None:
        if settings.anthropic_api_key:
            from .anthropic_provider import AnthropicProvider
            _provider = AnthropicProvider()
        else:
            from .mock_provider import MockProvider
            _provider = MockProvider()
    return _provider


def set_provider(p: LLMProvider | None) -> None:
    """Test hook."""
    global _provider
    _provider = p
