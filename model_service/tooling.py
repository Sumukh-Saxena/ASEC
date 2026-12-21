"""Local-only ``try`` inspection and resumable synthetic ``compare`` harness."""

from __future__ import annotations

import hashlib
import json
import tempfile
import time
from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from model_service.config import Settings, load_settings
from model_service.engine import Engine
from model_service.errors import (
    ConfigError,
    ModelServiceError,
    OutputError,
    UpstreamFailure,
    UpstreamTimeout,
)
from model_service.eval_state import STATE_VERSION as STATE_VERSION
from model_service.eval_state import (
    load_entries,
    save_entries,
    validate_compare_cached_entry,
)
from model_service.golden_cases import (
    GoldenCase,
    golden_digest,
    load_case_file,
    load_golden_cases,
    proposal_input,
    relevance_input,
)
from model_service.identity import cache_key
from model_service.privacy import redact_text, sanitize_request

REPO_ROOT = Path(__file__).resolve().parents[1]
MAX_COMPARE_TIMEOUT_SECONDS = 300.0
DEFAULT_STATE_NAME = "asec-model-service-compare-state.json"


def _inside_repo(path: Path) -> bool:
    try:
        path.relative_to(REPO_ROOT)
    except ValueError:
        return False
    return True


def _validated_stage(stage: str) -> str:
    if stage not in {"relevance", "proposals"}:
        raise ConfigError("--stage must be relevance or proposals")
    return stage


def _validated_model_label(label: str) -> str:
    cleaned = label.strip()
    if cleaned == "" or len(cleaned) > 120 or any(ch in cleaned for ch in "\r\n|"):
        raise ConfigError("model label is invalid")
    return cleaned


def run_try(
    *,
    file: str,
    stage: str,
    model: str,
    timeout_seconds: float | None = None,
    env: Mapping[str, str] | None = None,
) -> int:
    """Call Ollama for one local synthetic bucket outside the repository."""
    stage = _validated_stage(stage)
    model_label = _validated_model_label(model)
    candidate = Path(file).expanduser()
    try:
        resolved = candidate.resolve(strict=False)
    except OSError as error:
        raise ConfigError("bucket file is unreadable") from error
    if _inside_repo(resolved):
        raise ConfigError("bucket file must be outside the repository")
    case = load_case_file(candidate)
    settings = load_settings(env)
    select_timeout = timeout_seconds
    if select_timeout is not None:
        if not (0 < select_timeout <= MAX_COMPARE_TIMEOUT_SECONDS):
            raise ConfigError("--timeout-seconds must be greater than 0 and at most 300")
    overrides: dict[str, Any] = {
        "mode": "ollama",
        "ollama_model": model_label,
    }
    if select_timeout is not None:
        overrides["upstream_timeout"] = select_timeout
    ollama_settings = replace(settings, **overrides)
    engine = Engine(ollama_settings)
    input_payload = sanitize_request(
        stage, relevance_input(case) if stage == "relevance" else proposal_input(case)
    )
    result = engine.process(stage, input_payload)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def _prompt_digest(prompts: Mapping[str, str]) -> str:
    hasher = hashlib.sha256()
    for stage in ("relevance", "proposals"):
        hasher.update(stage.encode("utf-8"))
        hasher.update(b"\0")
        hasher.update(prompts[stage].encode("utf-8"))
        hasher.update(b"\0")
    return hasher.hexdigest()[:16]


def _default_state_path() -> Path:
    return Path(tempfile.gettempdir()) / DEFAULT_STATE_NAME


def _load_state(path: Path) -> dict[str, Any]:
    return load_entries(path, kind="compare", label="compare")


def _save_state(path: Path, entries: Mapping[str, Any]) -> None:
    save_entries(path, entries, kind="compare", label="compare")


def _cached_entry(
    value: object, stage: str, expected_ids: set[int]
) -> dict[str, Any] | None:
    return validate_compare_cached_entry(value, stage, expected_ids)


def _proposal_summary(proposal: Mapping[str, Any]) -> dict[str, Any]:
    assignees = proposal["proposed_assignees"]
    return {
        "primary_message_id": proposal["primary_message_id"],
        "ptype": proposal["ptype"],
        "assignment_mode": proposal["assignment_mode"],
        "proposed_assignees": (
            None
            if assignees is None
            else [redact_text(token) if isinstance(token, str) else token for token in assignees]
        ),
    }


def _run_stage(
    *,
    engine: Engine,
    stage: str,
    input_payload: dict[str, Any],
    model_label: str,
    model_version: str,
    golden_hash: str,
    prompt_hash: str,
    case_id: str,
    entries: dict[str, Any],
    state_path: Path,
) -> dict[str, Any]:
    sanitized_payload = sanitize_request(stage, input_payload)
    key = cache_key(
        kind="compare",
        settings=engine.settings,
        model_label=model_label,
        model_version=model_version,
        prompt_hash=prompt_hash,
        input_payload=sanitized_payload,
        evaluation={
            "golden_hash": golden_hash,
            "case_id": case_id,
            "stage": stage,
        },
    )
    message_items = (
        sanitized_payload["messages"]
        if stage == "relevance"
        else sanitized_payload["candidate_messages"]
    )
    expected_ids = {int(item["message_id"]) for item in message_items}
    cached = _cached_entry(entries.get(key), stage, expected_ids)
    if cached is not None:
        return cached
    started = time.perf_counter()
    try:
        response = engine.process(stage, sanitized_payload)
    except UpstreamTimeout:
        entry: dict[str, Any] = {
            "valid": False,
            "error": "timeout",
            "latency_ms": int(round((time.perf_counter() - started) * 1000)),
        }
    except OutputError:
        entry = {
            "valid": False,
            "error": "invalid_output",
            "latency_ms": int(round((time.perf_counter() - started) * 1000)),
        }
    except UpstreamFailure:
        entry = {
            "valid": False,
            "error": "upstream",
            "latency_ms": int(round((time.perf_counter() - started) * 1000)),
        }
    except ModelServiceError:
        entry = {
            "valid": False,
            "error": "contract",
            "latency_ms": int(round((time.perf_counter() - started) * 1000)),
        }
    else:
        latency_ms = int(round((time.perf_counter() - started) * 1000))
        if stage == "relevance":
            entry = {
                "valid": True,
                "latency_ms": latency_ms,
                "decisions": response["decisions"],
            }
        else:
            entry = {
                "valid": True,
                "latency_ms": latency_ms,
                "proposals": [_proposal_summary(item) for item in response["proposals"]],
            }
        entries[key] = entry
        _save_state(state_path, entries)
        return entry
    # Failures are reported for this run but never cached; remove any stale
    # failure entry so resume retries the call instead of reusing it.
    if entries.pop(key, None) is not None:
        _save_state(state_path, entries)
    return entry


def _percentile(sorted_values: Sequence[float], fraction: float) -> float:
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return float(sorted_values[0])
    position = (len(sorted_values) - 1) * fraction
    lower = int(position)
    upper = min(lower + 1, len(sorted_values) - 1)
    weight = position - lower
    return float(sorted_values[lower] * (1 - weight) + sorted_values[upper] * weight)


def _metrics_for_model(
    *,
    engine: Engine,
    model_label: str,
    model_version: str,
    cases: Sequence[GoldenCase],
    golden_hash: str,
    prompt_hash: str,
    entries: dict[str, Any],
    state_path: Path,
) -> dict[str, float]:
    total_calls = 0
    valid_calls = 0
    latencies: list[float] = []
    true_positive = 0
    false_positive = 0
    false_negative = 0
    count_matches = 0
    expected_proposals_total = 0
    mode_matches = 0
    assignee_matches = 0

    for case in cases:
        relevance = _run_stage(
            engine=engine,
            stage="relevance",
            input_payload=relevance_input(case),
            model_label=model_label,
            model_version=model_version,
            golden_hash=golden_hash,
            prompt_hash=prompt_hash,
            case_id=case.case_id,
            entries=entries,
            state_path=state_path,
        )
        total_calls += 1
        latencies.append(float(relevance["latency_ms"]))
        predicted_relevant: set[int] = set()
        if relevance["valid"]:
            valid_calls += 1
            predicted_relevant = {
                item["message_id"]
                for item in relevance["decisions"]
                if item["decision"] == "RELEVANT"
            }
        expected_relevant = set(case.relevant_ids)
        for message in case.messages:
            expected_positive = message.message_id in expected_relevant
            predicted_positive = message.message_id in predicted_relevant
            if expected_positive and predicted_positive:
                true_positive += 1
            elif predicted_positive and not expected_positive:
                false_positive += 1
            elif expected_positive and not predicted_positive:
                false_negative += 1

        proposals = _run_stage(
            engine=engine,
            stage="proposals",
            input_payload=proposal_input(case, relevant_ids=predicted_relevant),
            model_label=model_label,
            model_version=model_version,
            golden_hash=golden_hash,
            prompt_hash=prompt_hash,
            case_id=case.case_id,
            entries=entries,
            state_path=state_path,
        )
        total_calls += 1
        latencies.append(float(proposals["latency_ms"]))
        predicted_proposals: list[dict[str, Any]] = []
        if proposals["valid"]:
            valid_calls += 1
            predicted_proposals = proposals["proposals"]
        if proposals["valid"] and len(predicted_proposals) == case.proposal_count:
            count_matches += 1
        for expected in case.expected_proposals:
            expected_proposals_total += 1
            same_primary = [
                item
                for item in predicted_proposals
                if item["primary_message_id"] == expected.primary_message_id
            ]
            if any(item["assignment_mode"] == expected.assignment_mode for item in same_primary):
                mode_matches += 1
            if expected.assignee_contains is None:
                if any(not item["proposed_assignees"] for item in same_primary):
                    assignee_matches += 1
            else:
                needle = expected.assignee_contains.casefold()
                if any(
                    isinstance(token, str) and needle in token.casefold()
                    for item in same_primary
                    for token in (item["proposed_assignees"] or [])
                ):
                    assignee_matches += 1

    latencies.sort()
    recall_denominator = true_positive + false_negative
    precision_denominator = true_positive + false_positive
    return {
        "json_validity": valid_calls / total_calls if total_calls else 0.0,
        "relevance_recall": (true_positive / recall_denominator if recall_denominator else 1.0),
        "relevance_precision": (
            true_positive / precision_denominator if precision_denominator else 0.0
        ),
        "mode_accuracy": (
            mode_matches / expected_proposals_total if expected_proposals_total else 1.0
        ),
        "proposal_count_match": count_matches / len(cases) if cases else 0.0,
        "assignee_match": (
            assignee_matches / expected_proposals_total if expected_proposals_total else 1.0
        ),
        "latency_p50_ms": _percentile(latencies, 0.50),
        "latency_p95_ms": _percentile(latencies, 0.95),
    }


def _markdown_table(rows: Sequence[tuple[str, Mapping[str, float]]]) -> str:
    lines = [
        "| model | json_validity | relevance_recall | relevance_precision | "
        "mode_accuracy | proposal_count_match | assignee_match | "
        "latency_p50_ms | latency_p95_ms |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for label, metrics in rows:
        escaped = redact_text(label).replace("\\", "\\\\").replace("|", "\\|")
        lines.append(
            "| "
            + " | ".join(
                (
                    escaped,
                    f"{metrics['json_validity'] * 100:.1f}%",
                    f"{metrics['relevance_recall'] * 100:.1f}%",
                    f"{metrics['relevance_precision'] * 100:.1f}%",
                    f"{metrics['mode_accuracy'] * 100:.1f}%",
                    f"{metrics['proposal_count_match'] * 100:.1f}%",
                    f"{metrics['assignee_match'] * 100:.1f}%",
                    f"{metrics['latency_p50_ms']:.0f}",
                    f"{metrics['latency_p95_ms']:.0f}",
                )
            )
            + " |"
        )
    return "\n".join(lines)


def parse_model_labels(raw: str) -> list[str]:
    labels: list[str] = []
    seen: set[str] = set()
    for piece in raw.split(","):
        label = _validated_model_label(piece)
        if label not in seen:
            seen.add(label)
            labels.append(label)
    if not labels:
        raise ConfigError("--models must name at least one model")
    return labels


def run_compare(
    *,
    models: str | None = None,
    dry_run: bool = False,
    state: str | None = None,
    timeout_seconds: float | None = None,
    env: Mapping[str, str] | None = None,
) -> int:
    """Run synthetic golden cases and print one markdown metrics table."""
    base = load_settings(env)
    if timeout_seconds is not None:
        if not (0 < timeout_seconds <= MAX_COMPARE_TIMEOUT_SECONDS):
            raise ConfigError("--timeout-seconds must be greater than 0 and at most 300")
    if models is None:
        if not dry_run:
            raise ConfigError("--models is required unless --dry-run is used")
        labels = ["fake"]
    else:
        labels = parse_model_labels(models)
    state_path = (
        Path(state).expanduser().resolve(strict=False)
        if state is not None
        else _default_state_path()
    )
    entries = _load_state(state_path)
    cases = load_golden_cases()
    golden_hash = golden_digest()
    effective_timeout = timeout_seconds if timeout_seconds is not None else base.upstream_timeout
    prepared: list[tuple[str, Engine, str, str]] = []
    for label in labels:
        if dry_run:
            model_settings: Settings = replace(
                base,
                mode="fake",
                ollama_model=label,
                upstream_timeout=effective_timeout,
            )
        else:
            model_settings = replace(
                base,
                mode="ollama",
                ollama_model=label,
                upstream_timeout=effective_timeout,
            )
        engine = Engine(model_settings)
        prompt_hash = _prompt_digest(engine.prompts)
        model_version = engine.model_version()
        prepared.append((label, engine, prompt_hash, model_version))
    rows: list[tuple[str, Mapping[str, float]]] = []
    for label, engine, prompt_hash, model_version in prepared:
        metrics = _metrics_for_model(
            engine=engine,
            model_label=label,
            model_version=model_version,
            cases=cases,
            golden_hash=golden_hash,
            prompt_hash=prompt_hash,
            entries=entries,
            state_path=state_path,
        )
        rows.append((label, metrics))
    print(_markdown_table(rows))
    return 0
