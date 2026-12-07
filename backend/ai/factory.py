"""Build the optional AI adapters from settings (owner decision 5 Dec 2026).

The factory is the only place that turns :class:`backend.config.AiSettings`
into objects. It builds one adapter per configured stage so the relevance and
proposal stages can use different models or endpoints, and it builds nothing
when the mode is ``OFF``. The status object is safe to log and to return from
the admin system route: it carries the mode and model ids only, never a URL or
an API key.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from backend.ai.http_client import (
    DEFAULT_PROPOSAL_PATH,
    DEFAULT_RELEVANCE_PATH,
    HttpModelAdapter,
)
from backend.config import AiSettings, ConfigError
from backend.proposals import ProposalGenerator
from backend.relevance import RelevanceClassifier

logger = logging.getLogger("asec.ai")


@dataclass(frozen=True)
class AiStatus:
    """Which AI stages are configured, without an endpoint or a credential."""

    mode: str
    relevance_configured: bool
    relevance_model_id: str | None
    proposal_configured: bool
    proposal_model_id: str | None

    def as_payload(self) -> dict[str, object]:
        """The additive ``ai`` block for ``GET /admin/system``."""
        return {
            "mode": self.mode,
            "relevance": {
                "configured": self.relevance_configured,
                "model_id": self.relevance_model_id,
            },
            "proposal": {
                "configured": self.proposal_configured,
                "model_id": self.proposal_model_id,
            },
        }


@dataclass(frozen=True)
class AiAdapters:
    """The two optional stage objects plus the settings and visible status."""

    classifier: RelevanceClassifier | None
    generator: ProposalGenerator | None
    status: AiStatus
    settings: AiSettings


def describe_ai_status(settings: AiSettings) -> AiStatus:
    """Derive the visible mode and model ids from validated settings."""
    relevance = settings.resolved_relevance()
    proposal = settings.resolved_proposal()
    return AiStatus(
        mode=settings.mode,
        relevance_configured=relevance.configured,
        relevance_model_id=relevance.model_id if relevance.configured else None,
        proposal_configured=proposal.configured,
        proposal_model_id=proposal.model_id if proposal.configured else None,
    )


def _required_stage_value(value: str | None) -> str:
    """Return a validated stage value; refuse a missing one without an assert."""
    if value is None:
        raise ConfigError(
            "a configured AI stage needs a base URL, model id and prompt version"
        )
    return value


def _relevance_adapter(settings: AiSettings) -> HttpModelAdapter:
    stage = settings.resolved_relevance()
    base_url = _required_stage_value(stage.base_url)
    model_id = _required_stage_value(stage.model_id)
    prompt_version = _required_stage_value(stage.prompt_version)
    path = DEFAULT_RELEVANCE_PATH if stage.path is None else stage.path
    return HttpModelAdapter(
        base_url=base_url,
        api_key=stage.api_key,
        model_id=model_id,
        prompt_version=prompt_version,
        timeout_seconds=settings.timeout_seconds,
        max_attempts=settings.max_attempts,
        relevance_path=path,
    )


def _proposal_adapter(settings: AiSettings) -> HttpModelAdapter:
    stage = settings.resolved_proposal()
    base_url = _required_stage_value(stage.base_url)
    model_id = _required_stage_value(stage.model_id)
    prompt_version = _required_stage_value(stage.prompt_version)
    path = DEFAULT_PROPOSAL_PATH if stage.path is None else stage.path
    return HttpModelAdapter(
        base_url=base_url,
        api_key=stage.api_key,
        model_id=model_id,
        prompt_version=prompt_version,
        timeout_seconds=settings.timeout_seconds,
        max_attempts=settings.max_attempts,
        proposal_path=path,
    )


def build_ai_adapters(settings: AiSettings) -> AiAdapters:
    """Build the configured stage objects; ``OFF`` builds no adapter at all."""
    status = describe_ai_status(settings)
    return AiAdapters(
        classifier=(
            _relevance_adapter(settings)
            if settings.relevance_configured
            else None
        ),
        generator=(
            _proposal_adapter(settings) if settings.proposal_configured else None
        ),
        status=status,
        settings=settings,
    )


def log_ai_status(adapters: AiAdapters) -> None:
    """One startup line: mode and model ids only, never a URL or an API key.

    The API process and the worker process each read their own environment, so
    each logs its own mode. This line is the worker-side source of truth.
    """
    logger.info(
        "AI mode=%s relevance_model_id=%s proposal_model_id=%s",
        adapters.status.mode,
        adapters.status.relevance_model_id,
        adapters.status.proposal_model_id,
    )
