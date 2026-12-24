"""Stateless pipeline engine: prompt + backend call + strict validation."""

from __future__ import annotations

from typing import Any

from model_service.backends import FakeBackend
from model_service.config import Settings
from model_service.prompts import load_prompts
from model_service.schemas import (
    build_response,
    validate_model_proposals,
    validate_model_relevance,
)


class Engine:
    """One validated stage call; prompts are loaded once at startup."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.prompts = load_prompts(settings.prompt_dir, settings.prompt_version)
        if settings.mode == "fake":
            self.backend: Any = FakeBackend(settings)
        else:
            from model_service.ollama_backend import OllamaBackend

            self.backend = OllamaBackend(settings)

    def model_version(self) -> str:
        """Resolve the backend's model version once before cache lookups."""
        return self.backend.model_version()

    def process(self, stage: str, validated_input: dict[str, Any]) -> dict[str, Any]:
        raw_output, model_version = self.backend.generate(
            stage, validated_input, self.prompts[stage]
        )
        if stage == "relevance":
            validated = validate_model_relevance(raw_output, validated_input)
        else:
            validated = validate_model_proposals(raw_output, validated_input)
        return build_response(
            stage=stage,
            validated_output=validated,
            model_id=self.settings.model_id,
            model_version=model_version,
            prompt_version=self.settings.prompt_version,
        )
