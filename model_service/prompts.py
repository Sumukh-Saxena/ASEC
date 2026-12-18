"""Load versioned prompt text files at service startup."""

from __future__ import annotations

from pathlib import Path

from model_service.errors import ConfigError

STAGES = ("relevance", "proposals")


def prompt_file(prompt_dir: Path, stage: str, prompt_version: str) -> Path:
    return prompt_dir / f"{stage}_{prompt_version}.txt"


def load_prompts(prompt_dir: Path, prompt_version: str) -> dict[str, str]:
    """Read both prompt files; refuse missing, empty or unreadable files."""
    prompts: dict[str, str] = {}
    for stage in STAGES:
        path = prompt_file(prompt_dir, stage, prompt_version)
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as error:
            raise ConfigError(
                f"prompt file for {stage} ({prompt_version}) is missing or unreadable"
            ) from error
        if not text.strip():
            raise ConfigError(f"prompt file for {stage} ({prompt_version}) is empty")
        prompts[stage] = text.strip()
    return prompts
