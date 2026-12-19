"""Resumable real-chat relevance-to-proposal evaluation for ``realcheck``."""

from __future__ import annotations

import hashlib
import json
import tempfile
import time
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, TypeGuard

from model_service.config import Settings, load_settings
from model_service.engine import Engine
from model_service.errors import (
    ConfigError,
    ModelServiceError,
    OutputError,
    UpstreamFailure,
    UpstreamTimeout,
)
from model_service.eval_dataset import (
    ContextMessage,
    EvalDataset,
    EvalRecord,
    load_canonical_dataset,
)
from model_service.golden_cases import DEFAULT_INSTRUCTIONS
from model_service.real_dataset import (
    ExportMessage,
    load_real_dataset,
    load_whatsapp_export,
    mask_pii,
    recover_context,
)
from model_service.tooling import (
    MAX_COMPARE_TIMEOUT_SECONDS,
    _inside_repo,
    _percentile,
    _prompt_digest,
    parse_model_labels,
)

REALCHECK_STATE_VERSION = 1
REALCHECK_STATE_KIND = "realcheck"
DEFAULT_REALCHECK_STATE_NAME = "asec-model-service-realcheck-state.json"
MAX_CONTEXT_WINDOW = 20
_JSON_OUTPUT_ERRORS = frozenset(
    {
        "model output is empty",
        "model output is not valid JSON",
        "model output must be a JSON object",
    }
)
_ERROR_KINDS = ("invalid_json", "schema", "timeout", "upstream", "contract")


@dataclass(frozen=True)
class RecordMeta:
    """Non-content metadata retained in memory for reports and state keys."""

    record_id: str
    source: str | None
    line: int | None
    ordinal: int
    label: str | None
    category: str | None
    sender_id: str
    sender_role: str | None
    expected_relevant: bool | None
    expected_mode: str | None


@dataclass(frozen=True)
class RealCase:
    scope: str
    meta: RecordMeta
    bucket_id: int
    messages: tuple[ContextMessage, ...]
    target_message_id: int


@dataclass(frozen=True)
class CaseResult:
    scope: str
    meta: RecordMeta
    relevance: Mapping[str, Any]
    proposal: Mapping[str, Any] | None
    proposal_skipped_reason: str | None
    target_decision: str | None
    target_message_id: int
    predicted_relevant_ids: frozenset[int]
    message_count: int


@dataclass
class RelevanceTotals:
    records: int = 0
    valid: int = 0
    invalid: int = 0
    errors: Counter[str] = field(default_factory=Counter)
    latencies: list[int] = field(default_factory=list)
    model_versions: set[str] = field(default_factory=set)
    tp: int = 0
    tn: int = 0
    fp: int = 0
    fn: int = 0


@dataclass
class GroupTotals:
    records: int = 0
    valid: int = 0
    invalid: int = 0
    tp: int = 0
    tn: int = 0
    fp: int = 0
    fn: int = 0


@dataclass
class ModelMetrics:
    relevance: RelevanceTotals = field(default_factory=RelevanceTotals)
    by_category: dict[tuple[str, str | None], GroupTotals] = field(default_factory=dict)
    by_role: dict[str, GroupTotals] = field(default_factory=dict)
    proposal_calls: int = 0
    proposal_valid: int = 0
    proposal_errors: Counter[str] = field(default_factory=Counter)
    proposal_latencies: list[int] = field(default_factory=list)
    proposal_versions: set[str] = field(default_factory=set)
    proposal_skipped_no_candidates: int = 0
    proposal_skipped_relevance_failure: int = 0
    proposals_total: int = 0
    proposal_count_hist: Counter[int] = field(default_factory=Counter)
    ptype_counts: Counter[str] = field(default_factory=Counter)
    mode_counts: Counter[str] = field(default_factory=Counter)
    task_type_counts: Counter[str] = field(default_factory=Counter)
    proposals_with_assignees: int = 0
    proposals_with_description: int = 0
    positive_records: int = 0
    records_with_target_proposal: int = 0
    positive_records_with_target_proposal: int = 0
    proposals_on_positive_records: int = 0
    proposals_on_negative_records: int = 0
    negative_records: int = 0
    unknown_relevance_records: int = 0
    mode_evaluable: int = 0
    mode_agree: int = 0
    context_messages: int = 0
    context_messages_predicted_relevant: int = 0

    def all_versions(self) -> set[str]:
        return set(self.relevance.model_versions) | set(self.proposal_versions)


@dataclass
class ModelReport:
    label: str
    mode: str
    prompt_version: str
    prompt_hash: str
    isolated: ModelMetrics
    contextual: ModelMetrics


@dataclass(frozen=True)
class RunContext:
    mode: str
    prompt_version: str
    dataset: EvalDataset
    isolated_count: int
    isolated_positive: int
    isolated_negative: int
    isolated_unknown: int
    context_total: int
    context_recovered: int
    context_inline: int
    context_unrecovered: tuple[RecordMeta, ...]
    export_supplied: bool
    export_digest: str | None
    context_window: int


def _is_plain_int(value: object) -> TypeGuard[int]:
    return isinstance(value, int) and not isinstance(value, bool)


def _record_meta(record: EvalRecord) -> RecordMeta:
    return RecordMeta(
        record_id=record.record_id,
        source=record.source,
        line=record.line,
        ordinal=record.ordinal,
        label=record.label,
        category=record.category,
        sender_id=record.sender_id,
        sender_role=record.sender_role,
        expected_relevant=record.expected_relevant,
        expected_mode=record.expected_mode,
    )


def _sender_name(record: EvalRecord) -> str:
    if record.sender_role:
        return f"{record.sender_id} ({record.sender_role})"
    return record.sender_id


def _isolated_case(record: EvalRecord) -> RealCase:
    message = ContextMessage(
        message_id=1,
        sender_name=_sender_name(record),
        event_timestamp=None,
        content=record.content,
        is_target=True,
    )
    return RealCase(
        scope="isolated",
        meta=_record_meta(record),
        bucket_id=record.ordinal + 1,
        messages=(message,),
        target_message_id=1,
    )


def _contextual_case(
    record: EvalRecord, messages: tuple[ContextMessage, ...], target_message_id: int
) -> RealCase:
    return RealCase(
        scope="contextual",
        meta=_record_meta(record),
        bucket_id=record.ordinal + 1,
        messages=messages,
        target_message_id=target_message_id,
    )


def _relevance_message(message: ContextMessage) -> dict[str, Any]:
    return {
        "message_id": message.message_id,
        "sender_person_id": None,
        "sender_name": message.sender_name,
        "event_timestamp": message.event_timestamp,
        "reply_to_message_id": None,
        "masked_content": mask_pii(message.content),
        "mention_handles": [],
    }


def _proposal_message(message: ContextMessage) -> dict[str, Any]:
    return {
        "message_id": message.message_id,
        "sender_name": message.sender_name,
        "event_timestamp": message.event_timestamp,
        "reply_reference": None,
        "content": mask_pii(message.content),
        "mention_handles": [],
    }


def _relevance_input(case: RealCase, vertical_name: str) -> dict[str, Any]:
    return {
        "bucket_id": case.bucket_id,
        "group_handle": "real-isolated" if case.scope == "isolated" else "real-context",
        "vertical_name": vertical_name,
        "instructions": DEFAULT_INSTRUCTIONS,
        "messages": [_relevance_message(message) for message in case.messages],
    }


def _proposal_input(
    case: RealCase, relevant_ids: Sequence[int], vertical_name: str
) -> dict[str, Any]:
    wanted = set(relevant_ids)
    candidates = [message for message in case.messages if message.message_id in wanted]
    return {
        "bucket_id": case.bucket_id,
        "vertical_name": vertical_name,
        "instructions": DEFAULT_INSTRUCTIONS,
        "candidate_messages": [_proposal_message(message) for message in candidates],
        "context_messages": [_proposal_message(message) for message in case.messages],
    }


def _classify_output_error(error: OutputError) -> str:
    return "invalid_json" if str(error) in _JSON_OUTPUT_ERRORS else "schema"


def _proposal_summary(proposal: Mapping[str, Any]) -> dict[str, Any]:
    """Keep only compact, non-text proposal facts for state and reporting."""
    return {
        "primary_message_id": int(proposal["primary_message_id"]),
        "ptype": str(proposal["ptype"]),
        "assignment_mode": str(proposal["assignment_mode"]),
        "assignee_count": len(proposal["proposed_assignees"] or []),
        "has_description": proposal["description"] is not None,
        "people_needed": proposal["people_needed"],
        "people_needed_unlimited": int(proposal["people_needed_unlimited"]),
        "task_type": str(proposal["task_type"]),
        "has_suggested_vertical": proposal["suggested_responsible_vertical"] is not None,
        "affected_vertical_count": len(proposal["affected_verticals"]),
        "attribute_count": len(proposal["attributes"]),
    }


def _state_key(
    *,
    mode: str,
    model_label: str,
    dataset_id: str,
    dataset_version: str,
    dataset_digest: str,
    prompt_hash: str,
    prompt_version: str,
    scope: str,
    export_digest: str,
    context_window: int,
    meta: RecordMeta,
    stage: str,
    candidate_ids: Sequence[int] | None = None,
) -> str:
    context_marker = f"{export_digest}:{context_window}" if scope == "contextual" else "isolated"
    parts = [
        mode,
        model_label,
        dataset_id,
        dataset_version,
        dataset_digest,
        prompt_hash,
        prompt_version,
        scope,
        context_marker,
        meta.record_id,
        meta.source or "",
        "" if meta.line is None else str(meta.line),
        str(meta.ordinal),
        stage,
    ]
    if stage == "proposals":
        parts.append(",".join(str(item) for item in sorted(candidate_ids or ())))
    return hashlib.sha256("\0".join(parts).encode("utf-8")).hexdigest()


def _default_state_path() -> Path:
    return Path(tempfile.gettempdir()) / DEFAULT_REALCHECK_STATE_NAME


def _load_state(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ConfigError("realcheck state file is unreadable") from error
    if (
        not isinstance(raw, dict)
        or raw.get("version") != REALCHECK_STATE_VERSION
        or raw.get("kind") != REALCHECK_STATE_KIND
        or not isinstance(raw.get("entries"), dict)
    ):
        raise ConfigError("realcheck state file has an invalid shape")
    entries: dict[str, Any] = {}
    for key, value in raw["entries"].items():
        if isinstance(key, str) and isinstance(value, dict):
            entries[key] = value
    return entries


def _save_state(path: Path, entries: Mapping[str, Any]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + ".tmp")
        temporary.write_text(
            json.dumps(
                {
                    "version": REALCHECK_STATE_VERSION,
                    "kind": REALCHECK_STATE_KIND,
                    "entries": entries,
                },
                ensure_ascii=False,
                separators=(",", ":"),
                sort_keys=True,
            ),
            encoding="utf-8",
        )
        temporary.replace(path)
    except OSError as error:
        raise ConfigError("realcheck state file is not writable") from error


def _cached_entry(value: object, stage: str, expected_ids: set[int]) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    valid = value.get("valid")
    latency = value.get("latency_ms")
    if (
        not isinstance(valid, bool)
        or not isinstance(latency, (int, float))
        or isinstance(latency, bool)
        or latency < 0
    ):
        return None
    if not valid:
        error = value.get("error")
        return value if isinstance(error, str) and error in _ERROR_KINDS else None
    model_version = value.get("model_version")
    if not isinstance(model_version, str) or model_version.strip() == "":
        return None
    if stage == "relevance":
        decisions = value.get("decisions")
        if not isinstance(decisions, list):
            return None
        seen: set[int] = set()
        for item in decisions:
            if not isinstance(item, dict):
                return None
            message_id = item.get("message_id")
            decision = item.get("decision")
            if not _is_plain_int(message_id) or message_id in seen:
                return None
            seen.add(message_id)
            if decision not in {"RELEVANT", "IRRELEVANT"}:
                return None
        return value if seen == expected_ids else None
    proposals = value.get("proposals")
    if not isinstance(proposals, list):
        return None
    for item in proposals:
        if not isinstance(item, dict):
            return None
        primary = item.get("primary_message_id")
        if not _is_plain_int(primary) or primary not in expected_ids:
            return None
        if item.get("ptype") not in {"TASK", "ANNOUNCEMENT"}:
            return None
        if item.get("assignment_mode") not in {"EXPLICIT", "OPEN", "NONE"}:
            return None
        assignee_count = item.get("assignee_count")
        if not _is_plain_int(assignee_count) or assignee_count < 0:
            return None
        if not isinstance(item.get("has_description"), bool):
            return None
        people_needed = item.get("people_needed")
        if people_needed is not None and (not _is_plain_int(people_needed) or people_needed <= 0):
            return None
        unlimited = item.get("people_needed_unlimited")
        if not _is_plain_int(unlimited) or unlimited not in (0, 1):
            return None
        if item.get("task_type") not in {"INTERNAL", "CROSS_VERTICAL"}:
            return None
        if not isinstance(item.get("has_suggested_vertical"), bool):
            return None
        for count_key in ("affected_vertical_count", "attribute_count"):
            count = item.get(count_key)
            if not _is_plain_int(count) or count < 0:
                return None
    return value


def _run_stage(
    *,
    engine: Engine,
    stage: str,
    input_payload: dict[str, Any],
    mode: str,
    model_label: str,
    dataset_id: str,
    dataset_version: str,
    dataset_digest: str,
    prompt_hash: str,
    prompt_version: str,
    scope: str,
    export_digest: str,
    context_window: int,
    meta: RecordMeta,
    candidate_ids: Sequence[int] | None,
    entries: dict[str, Any],
    state_path: Path,
) -> dict[str, Any]:
    key = _state_key(
        mode=mode,
        model_label=model_label,
        dataset_id=dataset_id,
        dataset_version=dataset_version,
        dataset_digest=dataset_digest,
        prompt_hash=prompt_hash,
        prompt_version=prompt_version,
        scope=scope,
        export_digest=export_digest,
        context_window=context_window,
        meta=meta,
        stage=stage,
        candidate_ids=candidate_ids,
    )
    if stage == "relevance":
        expected_ids = {int(item["message_id"]) for item in input_payload["messages"]}
    else:
        expected_ids = {int(item["message_id"]) for item in input_payload["candidate_messages"]}
    cached = _cached_entry(entries.get(key), stage, expected_ids)
    if cached is not None:
        return cached
    started = time.perf_counter()
    try:
        response = engine.process(stage, input_payload)
    except UpstreamTimeout:
        entry: dict[str, Any] = {
            "valid": False,
            "error": "timeout",
            "latency_ms": int(round((time.perf_counter() - started) * 1000)),
            "model_version": None,
        }
    except OutputError as error:
        entry = {
            "valid": False,
            "error": _classify_output_error(error),
            "latency_ms": int(round((time.perf_counter() - started) * 1000)),
            "model_version": None,
        }
    except UpstreamFailure:
        entry = {
            "valid": False,
            "error": "upstream",
            "latency_ms": int(round((time.perf_counter() - started) * 1000)),
            "model_version": None,
        }
    except ModelServiceError:
        entry = {
            "valid": False,
            "error": "contract",
            "latency_ms": int(round((time.perf_counter() - started) * 1000)),
            "model_version": None,
        }
    else:
        latency_ms = int(round((time.perf_counter() - started) * 1000))
        if stage == "relevance":
            entry = {
                "valid": True,
                "latency_ms": latency_ms,
                "model_version": str(response["model_version"]),
                "decisions": [
                    {
                        "message_id": int(item["message_id"]),
                        "decision": str(item["decision"]),
                    }
                    for item in response["decisions"]
                ],
            }
        else:
            entry = {
                "valid": True,
                "latency_ms": latency_ms,
                "model_version": str(response["model_version"]),
                "proposals": [_proposal_summary(item) for item in response["proposals"]],
            }
    entries[key] = entry
    _save_state(state_path, entries)
    return entry


def _evaluate_case(
    case: RealCase,
    *,
    engine: Engine,
    mode: str,
    model_label: str,
    vertical_name: str,
    dataset_id: str,
    dataset_version: str,
    dataset_digest: str,
    prompt_hash: str,
    prompt_version: str,
    export_digest: str,
    context_window: int,
    entries: dict[str, Any],
    state_path: Path,
) -> CaseResult:
    relevance = _run_stage(
        engine=engine,
        stage="relevance",
        input_payload=_relevance_input(case, vertical_name),
        mode=mode,
        model_label=model_label,
        dataset_id=dataset_id,
        dataset_version=dataset_version,
        dataset_digest=dataset_digest,
        prompt_hash=prompt_hash,
        prompt_version=prompt_version,
        scope=case.scope,
        export_digest=export_digest,
        context_window=context_window,
        meta=case.meta,
        candidate_ids=None,
        entries=entries,
        state_path=state_path,
    )
    target_decision: str | None = None
    predicted_relevant_ids: frozenset[int] = frozenset()
    if relevance.get("valid") is True:
        decisions = relevance["decisions"]
        target_decision = next(
            item["decision"] for item in decisions if item["message_id"] == case.target_message_id
        )
        predicted_relevant_ids = frozenset(
            int(item["message_id"]) for item in decisions if item["decision"] == "RELEVANT"
        )
    proposal: dict[str, Any] | None = None
    skipped_reason: str | None = None
    if relevance.get("valid") is not True:
        skipped_reason = "relevance_failure"
    elif not predicted_relevant_ids:
        skipped_reason = "no_candidates"
    else:
        candidates = sorted(predicted_relevant_ids)
        proposal = _run_stage(
            engine=engine,
            stage="proposals",
            input_payload=_proposal_input(case, candidates, vertical_name),
            mode=mode,
            model_label=model_label,
            dataset_id=dataset_id,
            dataset_version=dataset_version,
            dataset_digest=dataset_digest,
            prompt_hash=prompt_hash,
            prompt_version=prompt_version,
            scope=case.scope,
            export_digest=export_digest,
            context_window=context_window,
            meta=case.meta,
            candidate_ids=candidates,
            entries=entries,
            state_path=state_path,
        )
    return CaseResult(
        scope=case.scope,
        meta=case.meta,
        relevance=relevance,
        proposal=proposal,
        proposal_skipped_reason=skipped_reason,
        target_decision=target_decision,
        target_message_id=case.target_message_id,
        predicted_relevant_ids=predicted_relevant_ids,
        message_count=len(case.messages),
    )


def _aggregate_results(results: Sequence[CaseResult]) -> ModelMetrics:
    metrics = ModelMetrics()
    for result in results:
        meta = result.meta
        relevance = result.relevance
        category_group = metrics.by_category.setdefault((meta.label, meta.category), GroupTotals())
        role_key = meta.sender_role if meta.sender_role else "unknown"
        role_group = metrics.by_role.setdefault(role_key, GroupTotals())
        metrics.relevance.records += 1
        if meta.expected_relevant is True:
            metrics.positive_records += 1
        elif meta.expected_relevant is False:
            metrics.negative_records += 1
        else:
            metrics.unknown_relevance_records += 1
        if result.scope == "contextual":
            metrics.context_messages += result.message_count
            metrics.context_messages_predicted_relevant += len(result.predicted_relevant_ids)
        for group in (category_group, role_group):
            group.records += 1
        if relevance.get("valid") is True:
            metrics.relevance.valid += 1
            for group in (category_group, role_group):
                group.valid += 1
            metrics.relevance.latencies.append(int(relevance["latency_ms"]))
            metrics.relevance.model_versions.add(str(relevance["model_version"]))
            if result.target_decision == "RELEVANT":
                if meta.expected_relevant is True:
                    metrics.relevance.tp += 1
                    category_group.tp += 1
                    role_group.tp += 1
                elif meta.expected_relevant is False:
                    metrics.relevance.fp += 1
                    category_group.fp += 1
                    role_group.fp += 1
            else:
                if meta.expected_relevant is True:
                    metrics.relevance.fn += 1
                    category_group.fn += 1
                    role_group.fn += 1
                elif meta.expected_relevant is False:
                    metrics.relevance.tn += 1
                    category_group.tn += 1
                    role_group.tn += 1
        else:
            metrics.relevance.invalid += 1
            metrics.relevance.errors[str(relevance.get("error", "contract"))] += 1
            metrics.relevance.latencies.append(int(relevance["latency_ms"]))
            for group in (category_group, role_group):
                group.invalid += 1
        if result.proposal is None:
            if result.proposal_skipped_reason == "relevance_failure":
                metrics.proposal_skipped_relevance_failure += 1
            else:
                metrics.proposal_skipped_no_candidates += 1
            continue
        proposal = result.proposal
        metrics.proposal_calls += 1
        metrics.proposal_latencies.append(int(proposal["latency_ms"]))
        if proposal.get("valid") is not True:
            metrics.proposal_errors[str(proposal.get("error", "contract"))] += 1
            continue
        metrics.proposal_valid += 1
        metrics.proposal_versions.add(str(proposal["model_version"]))
        proposals = list(proposal["proposals"])
        metrics.proposal_count_hist[len(proposals)] += 1
        target_proposals = [
            item for item in proposals if item["primary_message_id"] == result.target_message_id
        ]
        if target_proposals:
            metrics.records_with_target_proposal += 1
        if proposals:
            metrics.proposals_total += len(proposals)
            for item in proposals:
                metrics.ptype_counts[str(item["ptype"])] += 1
                metrics.mode_counts[str(item["assignment_mode"])] += 1
                metrics.task_type_counts[str(item["task_type"])] += 1
                if int(item["assignee_count"]) > 0:
                    metrics.proposals_with_assignees += 1
                if item["has_description"] is True:
                    metrics.proposals_with_description += 1
        if target_proposals:
            if meta.expected_relevant is True:
                metrics.positive_records_with_target_proposal += 1
                metrics.proposals_on_positive_records += len(target_proposals)
            elif meta.expected_relevant is False:
                metrics.proposals_on_negative_records += len(target_proposals)
            if meta.expected_relevant is True and meta.expected_mode is not None:
                task_modes = [
                    str(item["assignment_mode"])
                    for item in target_proposals
                    if item["ptype"] == "TASK"
                ]
                if task_modes:
                    metrics.mode_evaluable += 1
                    if meta.expected_mode in task_modes:
                        metrics.mode_agree += 1
    return metrics


def _ratio(numerator: int, denominator: int) -> float | None:
    return None if denominator <= 0 else numerator / denominator


def _precision(tp: int, fp: int) -> float | None:
    return _ratio(tp, tp + fp)


def _recall(tp: int, fn: int) -> float | None:
    return _ratio(tp, tp + fn)


def _accuracy(tp: int, tn: int, fp: int, fn: int) -> float | None:
    return _ratio(tp + tn, tp + tn + fp + fn)


def _f1(precision: float | None, recall: float | None) -> float | None:
    if precision is None or recall is None:
        return None
    if precision + recall == 0:
        return 0.0
    return 2 * precision * recall / (precision + recall)


def _fmt_pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value * 100:.1f}%"


def _fmt_ms(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.0f}"


def _latency_percentiles(latencies: Sequence[int]) -> tuple[float | None, float | None]:
    if not latencies:
        return None, None
    ordered = sorted(float(item) for item in latencies)
    return _percentile(ordered, 0.50), _percentile(ordered, 0.95)


def _versions_display(versions: set[str]) -> str:
    return ", ".join(sorted(versions)) if versions else "unavailable"


def _md(value: object) -> str:
    return (
        str(value).replace("\\", "\\\\").replace("|", "\\|").replace("\r", " ").replace("\n", " ")
    )


def _table(headers: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines)


def _category_label(category: str | None) -> str:
    return "n/a" if category is None else _md(category)


def _confusion_cells(tp: int, tn: int, fp: int, fn: int) -> tuple[float | None, ...]:
    precision = _precision(tp, fp)
    recall = _recall(tp, fn)
    return (
        _accuracy(tp, tn, fp, fn),
        precision,
        recall,
        _f1(precision, recall),
    )


def _failure_rows(
    reports: Sequence[ModelReport],
    *,
    include_contextual: bool,
) -> list[list[str]]:
    rows: list[list[str]] = []
    for report in reports:
        scopes: list[tuple[str, ModelMetrics]] = [("isolated", report.isolated)]
        if include_contextual:
            scopes.append(("contextual", report.contextual))
        for scope, metrics in scopes:
            relevance = metrics.relevance
            rows.append(
                [
                    _md(report.label),
                    scope,
                    "relevance",
                    str(relevance.records),
                    str(relevance.valid),
                    str(relevance.errors.get("invalid_json", 0)),
                    str(relevance.errors.get("schema", 0)),
                    str(relevance.errors.get("timeout", 0)),
                    str(relevance.errors.get("upstream", 0)),
                    str(relevance.errors.get("contract", 0)),
                ]
            )
            rows.append(
                [
                    _md(report.label),
                    scope,
                    "proposals",
                    str(metrics.proposal_calls),
                    str(metrics.proposal_valid),
                    str(metrics.proposal_errors.get("invalid_json", 0)),
                    str(metrics.proposal_errors.get("schema", 0)),
                    str(metrics.proposal_errors.get("timeout", 0)),
                    str(metrics.proposal_errors.get("upstream", 0)),
                    str(metrics.proposal_errors.get("contract", 0)),
                ]
            )
    return rows


def _proposal_observation_rows(reports: Sequence[ModelReport]) -> list[list[str]]:
    rows: list[list[str]] = []
    for report in reports:
        metrics = report.isolated
        hist = metrics.proposal_count_hist
        rows.append(
            [
                _md(report.label),
                str(metrics.proposal_calls),
                str(metrics.proposal_valid),
                str(sum(metrics.proposal_errors.values())),
                str(metrics.proposal_skipped_no_candidates),
                str(metrics.proposal_skipped_relevance_failure),
                str(metrics.proposals_total),
                str(hist.get(0, 0)),
                str(hist.get(1, 0)),
                str(sum(value for key, value in hist.items() if key >= 2)),
                str(metrics.ptype_counts.get("TASK", 0)),
                str(metrics.ptype_counts.get("ANNOUNCEMENT", 0)),
                str(metrics.mode_counts.get("EXPLICIT", 0)),
                str(metrics.mode_counts.get("OPEN", 0)),
                str(metrics.mode_counts.get("NONE", 0)),
                str(metrics.proposals_with_assignees),
            ]
        )
    return rows


def _target_proposal_rows(reports: Sequence[ModelReport]) -> list[list[str]]:
    rows: list[list[str]] = []
    for report in reports:
        metrics = report.isolated
        label_precision = _ratio(
            metrics.proposals_on_positive_records,
            metrics.proposals_on_positive_records + metrics.proposals_on_negative_records,
        )
        rows.append(
            [
                _md(report.label),
                str(metrics.positive_records),
                str(metrics.positive_records_with_target_proposal),
                str(metrics.proposals_on_positive_records),
                str(metrics.proposals_on_negative_records),
                _fmt_pct(label_precision),
                str(metrics.mode_evaluable),
                _fmt_pct(_ratio(metrics.mode_evaluable, metrics.positive_records)),
                _fmt_pct(_ratio(metrics.mode_agree, metrics.mode_evaluable)),
            ]
        )
    return rows


def _category_rows(metrics: ModelMetrics) -> list[list[str]]:
    rows: list[list[str]] = []
    for key in sorted(
        metrics.by_category,
        key=lambda item: (item[0] or "", item[1] is not None, item[1] or ""),
    ):
        label, category = key
        group = metrics.by_category[key]
        accuracy, precision, recall, f1 = _confusion_cells(group.tp, group.tn, group.fp, group.fn)
        rows.append(
            [
                "n/a" if label is None else _md(label),
                _category_label(category),
                str(group.records),
                str(group.valid),
                str(group.invalid),
                str(group.tp),
                str(group.tn),
                str(group.fp),
                str(group.fn),
                _fmt_pct(accuracy),
                _fmt_pct(precision),
                _fmt_pct(recall),
                _fmt_pct(f1),
            ]
        )
    return rows


def _role_rows(metrics: ModelMetrics) -> list[list[str]]:
    rows: list[list[str]] = []
    for role in sorted(metrics.by_role):
        group = metrics.by_role[role]
        accuracy, precision, recall, f1 = _confusion_cells(group.tp, group.tn, group.fp, group.fn)
        rows.append(
            [
                _md(role),
                str(group.records),
                str(group.valid),
                str(group.invalid),
                str(group.tp),
                str(group.tn),
                str(group.fp),
                str(group.fn),
                _fmt_pct(accuracy),
                _fmt_pct(precision),
                _fmt_pct(recall),
                _fmt_pct(f1),
            ]
        )
    return rows


def _record_reference(meta: RecordMeta) -> str:
    if meta.source is not None and meta.line is not None:
        return f"{_md(meta.source)}:{meta.line}"
    return _md(meta.record_id)


def _render_report(context: RunContext, reports: Sequence[ModelReport]) -> str:
    lines: list[str] = ["# ASEC real-chat evaluation", ""]
    mode_text = "dry-run (fake backend)" if context.mode == "fake" else "ollama"
    dataset = context.dataset
    total_records = len(dataset.records)
    positive_total = sum(1 for item in dataset.records if item.expected_relevant is True)
    negative_total = sum(1 for item in dataset.records if item.expected_relevant is False)
    unknown_total = total_records - positive_total - negative_total
    unrecovered_count = len(context.context_unrecovered)
    lines.extend(
        [
            f"- Mode: {mode_text}",
            f"- Dataset ID: {_md(dataset.dataset_id)}",
            f"- Dataset version: {_md(dataset.dataset_version)}",
            f"- Vertical: {_md(dataset.vertical_name)}",
            f"- Prompt version: {_md(context.prompt_version)}",
            f"- Dataset digest: `{dataset.digest}`",
            f"- Dataset identity: `{_md(dataset.identity)}`",
            (
                f"- Records: {total_records} total "
                f"({positive_total} positive, {negative_total} negative, "
                f"{unknown_total} unknown relevance)"
            ),
            (
                f"- Isolated scope: {context.isolated_count} records "
                f"({context.isolated_positive} positive, "
                f"{context.isolated_negative} negative, "
                f"{context.isolated_unknown} unknown relevance)"
            ),
            (
                f"- Contextual scope: {context.context_total} records; "
                f"recovered: {context.context_recovered}; "
                f"inline: {context.context_inline}; "
                f"context-required (unrecovered): {unrecovered_count}"
            ),
        ]
    )
    if context.export_supplied:
        lines.append(
            f"- WhatsApp export: supplied (digest `{context.export_digest}`, "
            f"context window +/-{context.context_window})"
        )
    elif context.context_inline > 0:
        lines.append(
            "- WhatsApp export: not supplied; context recovered from canonical inline context"
        )
    else:
        lines.append(
            "- WhatsApp export: not supplied; context-required records are "
            "excluded from isolated metrics"
        )
    lines.extend(
        [
            "",
            f"- Model input vertical_name: {_md(dataset.vertical_name)} (from dataset metadata)",
            "",
            "Ground truth comes from explicit per-record annotations mapped by dataset "
            "metadata. Unknown relevance annotations are excluded from confusion metrics; "
            "assignment mode is scored only when metadata maps an expected mode and a "
            "generated target TASK proposal exists. Proposal count, ptype, assignee text, "
            "description, people_needed, task_type and attributes have no ground truth "
            "and are not scored. `n/a` means unavailable or undefined because there is "
            "no valid denominator.",
            "",
            "## Overall summary",
            "",
            "### Relevance - isolated scope",
            "",
        ]
    )
    relevance_rows: list[list[str]] = []
    proposal_rows: list[list[str]] = []
    for report in reports:
        metrics = report.isolated
        rel = metrics.relevance
        accuracy, precision, recall, f1 = _confusion_cells(rel.tp, rel.tn, rel.fp, rel.fn)
        relevance_rows.append(
            [
                _md(report.label),
                _md(_versions_display(metrics.all_versions())),
                _md(report.prompt_version),
                str(rel.records),
                str(rel.valid),
                str(rel.invalid),
                str(rel.tp),
                str(rel.tn),
                str(rel.fp),
                str(rel.fn),
                _fmt_pct(accuracy),
                _fmt_pct(precision),
                _fmt_pct(recall),
                _fmt_pct(f1),
            ]
        )
        rel_p50, rel_p95 = _latency_percentiles(rel.latencies)
        prop_p50, prop_p95 = _latency_percentiles(metrics.proposal_latencies)
        proposal_rows.append(
            [
                _md(report.label),
                str(metrics.proposal_calls),
                str(metrics.proposal_valid),
                str(sum(metrics.proposal_errors.values())),
                str(metrics.proposals_total),
                str(metrics.positive_records),
                str(metrics.positive_records_with_target_proposal),
                str(metrics.mode_evaluable),
                _fmt_pct(_ratio(metrics.mode_evaluable, metrics.positive_records)),
                _fmt_pct(_ratio(metrics.mode_agree, metrics.mode_evaluable)),
                _fmt_ms(rel_p50),
                _fmt_ms(rel_p95),
                _fmt_ms(prop_p50),
                _fmt_ms(prop_p95),
            ]
        )
    lines.append(
        _table(
            [
                "model",
                "model_version",
                "prompt_version",
                "records",
                "valid",
                "invalid",
                "tp",
                "tn",
                "fp",
                "fn",
                "accuracy",
                "precision",
                "recall",
                "f1",
            ],
            relevance_rows,
        )
    )
    lines.extend(
        [
            "",
            "### Proposals and latency - isolated scope",
            "",
            _table(
                [
                    "model",
                    "proposal_calls",
                    "proposal_valid",
                    "proposal_invalid",
                    "proposals_generated",
                    "target_positive_records",
                    "records_with_target_proposal",
                    "mode_evaluable",
                    "mode_coverage",
                    "mode_agreement",
                    "rel_p50_ms",
                    "rel_p95_ms",
                    "prop_p50_ms",
                    "prop_p95_ms",
                ],
                proposal_rows,
            ),
            "",
            "### Contextual scope",
            "",
        ]
    )
    if context.context_total == 0:
        lines.append("No context-required records were present in the dataset.")
    elif context.context_recovered == 0:
        lines.append(
            "No context-required records could be recovered reliably; all "
            f"{context.context_total} remain context-required and excluded from "
            "isolated metrics. Contextual metrics are unavailable."
        )
    else:
        contextual_rows: list[list[str]] = []
        for report in reports:
            metrics = report.contextual
            rel = metrics.relevance
            accuracy = _accuracy(rel.tp, rel.tn, rel.fp, rel.fn)
            contextual_rows.append(
                [
                    _md(report.label),
                    _md(_versions_display(metrics.all_versions())),
                    str(rel.records),
                    str(rel.valid),
                    str(rel.invalid),
                    str(rel.tp),
                    str(rel.tn),
                    str(rel.fp),
                    str(rel.fn),
                    _fmt_pct(accuracy),
                    str(metrics.records_with_target_proposal),
                    str(metrics.mode_evaluable),
                    _fmt_pct(_ratio(metrics.mode_evaluable, metrics.positive_records)),
                    _fmt_pct(_ratio(metrics.mode_agree, metrics.mode_evaluable)),
                ]
            )
        lines.append(
            _table(
                [
                    "model",
                    "model_version",
                    "evaluated",
                    "valid",
                    "invalid",
                    "target_tp",
                    "target_tn",
                    "target_fp",
                    "target_fn",
                    "target_accuracy",
                    "target_proposal_records",
                    "mode_evaluable",
                    "mode_coverage",
                    "mode_agreement",
                ],
                contextual_rows,
            )
        )
    lines.extend(
        [
            "",
            "## Failures and schema validation",
            "",
            (
                "Invalid relevance responses are failures, not IRRELEVANT predictions, "
                "and are excluded from confusion counts. `schema_failure` counts valid "
                "JSON that violates the exact stage contract."
            ),
            "",
            _table(
                [
                    "model",
                    "scope",
                    "stage",
                    "calls",
                    "valid",
                    "invalid_json",
                    "schema_failure",
                    "timeout",
                    "upstream",
                    "contract",
                ],
                _failure_rows(reports, include_contextual=context.context_recovered > 0),
            ),
            "",
            "## Isolated evaluation",
            "",
            (
                "Each record not marked context-required by dataset metadata is evaluated "
                "as its own one-message bucket (message_id 1); proposal candidates are "
                "that message only if the model's relevance stage marked it RELEVANT."
            ),
            "",
            "### Proposal stage observations",
            "",
            _table(
                [
                    "model",
                    "calls",
                    "valid",
                    "invalid",
                    "skipped_no_candidates",
                    "skipped_relevance_failure",
                    "proposals_generated",
                    "valid_calls_0_props",
                    "valid_calls_1_prop",
                    "valid_calls_2plus",
                    "ptype_TASK",
                    "ptype_ANNOUNCEMENT",
                    "mode_EXPLICIT",
                    "mode_OPEN",
                    "mode_NONE",
                    "proposals_with_assignees",
                ],
                _proposal_observation_rows(reports),
            ),
            "",
            "### Target proposals and conditional mode agreement",
            "",
            _table(
                [
                    "model",
                    "positive_records",
                    "positive_with_target_proposal",
                    "proposals_on_positive",
                    "proposals_on_negative",
                    "proposal_label_precision",
                    "mode_evaluable",
                    "mode_coverage",
                    "mode_agreement",
                ],
                _target_proposal_rows(reports),
            ),
            "",
            (
                "Unavailable as ground truth (reported only as observed counts, never "
                "scored): proposal count per positive message, ptype, assignee identity, "
                "description, people_needed, task_type, attributes, deadlines and reply "
                "links. `proposal_label_precision` uses relevance labels only and is "
                "available only when at least one target proposal was generated. "
                "`mode_agreement` is conditional on a generated target TASK proposal; "
                "`mode_coverage` divides by all positive records in scope, so a missing "
                "proposal or ANNOUNCEMENT reduces coverage rather than failing mode. "
                "`proposal_label_precision` for isolated records is computed over "
                "generated target proposals only."
            ),
        ]
    )
    for report in reports:
        lines.extend(
            [
                "",
                f"### Model: {_md(report.label)} - isolated breakdown",
                "",
                "#### By label and category",
                "",
                _table(
                    [
                        "label",
                        "category",
                        "records",
                        "valid",
                        "invalid",
                        "tp",
                        "tn",
                        "fp",
                        "fn",
                        "accuracy",
                        "precision",
                        "recall",
                        "f1",
                    ],
                    _category_rows(report.isolated),
                ),
                "",
                "#### By sender role",
                "",
                _table(
                    [
                        "role",
                        "records",
                        "valid",
                        "invalid",
                        "tp",
                        "tn",
                        "fp",
                        "fn",
                        "accuracy",
                        "precision",
                        "recall",
                        "f1",
                    ],
                    _role_rows(report.isolated),
                ),
            ]
        )
    lines.extend(["", "## Contextual evaluation", ""])
    if context.context_total == 0:
        lines.append("No context-required records were present in the dataset.")
    else:
        if context.export_supplied:
            lines.append(
                f"Recovered surrounding messages from the original WhatsApp export "
                f"(digest `{context.export_digest}`) with window +/-"
                f"{context.context_window} only on a unique normalized date+text match; "
                "actual export timestamps are used and no reply references are "
                "fabricated. Context speakers use opaque aliases."
            )
        if context.context_inline > 0:
            lines.append(
                f"Used canonical inline context from the dataset for "
                f"{context.context_inline} record(s); context speakers use opaque aliases."
            )
        if not context.export_supplied and context.context_inline == 0:
            lines.append(
                "No context supplied (`--whatsapp-export` or canonical inline context); "
                "context-required records are marked context-required."
            )
        lines.append(
            f"Context-required records: {context.context_total}; recovered: "
            f"{context.context_recovered} (inline: {context.context_inline}); "
            f"context-required/unrecovered: {unrecovered_count}."
        )
        if context.context_unrecovered:
            refs = ", ".join(_record_reference(meta) for meta in context.context_unrecovered)
            lines.append(f"Context-required record references (no message text): {refs}.")
        lines.extend(
            [
                "",
                (
                    "Only the target message has a ground-truth relevance label in a "
                    "recovered window or inline context. Surrounding messages are "
                    "unlabeled context: their predictions are passed to the proposals "
                    "stage as candidates when RELEVANT, but are not scored in target "
                    "accuracy or mode agreement."
                ),
                "",
            ]
        )
        if context.context_recovered > 0:
            contextual_rows = []
            for report in reports:
                metrics = report.contextual
                rel = metrics.relevance
                accuracy = _accuracy(rel.tp, rel.tn, rel.fp, rel.fn)
                contextual_rows.append(
                    [
                        _md(report.label),
                        _md(_versions_display(metrics.all_versions())),
                        str(rel.records),
                        str(rel.valid),
                        str(rel.invalid),
                        str(rel.tp),
                        str(rel.tn),
                        str(rel.fp),
                        str(rel.fn),
                        _fmt_pct(accuracy),
                    ]
                )
            lines.append(
                _table(
                    [
                        "model",
                        "model_version",
                        "evaluated",
                        "valid",
                        "invalid",
                        "target_tp",
                        "target_tn",
                        "target_fp",
                        "target_fn",
                        "target_accuracy",
                    ],
                    contextual_rows,
                )
            )
            lines.extend(["", "### Contextual proposal and latency observations", ""])
            contextual_proposal_rows = []
            for report in reports:
                metrics = report.contextual
                rel_p50, rel_p95 = _latency_percentiles(metrics.relevance.latencies)
                prop_p50, prop_p95 = _latency_percentiles(metrics.proposal_latencies)
                contextual_proposal_rows.append(
                    [
                        _md(report.label),
                        str(metrics.proposal_calls),
                        str(metrics.proposal_valid),
                        str(sum(metrics.proposal_errors.values())),
                        str(metrics.proposals_total),
                        str(metrics.records_with_target_proposal),
                        str(metrics.mode_evaluable),
                        _fmt_pct(_ratio(metrics.mode_evaluable, metrics.positive_records)),
                        _fmt_pct(_ratio(metrics.mode_agree, metrics.mode_evaluable)),
                        _fmt_ms(rel_p50),
                        _fmt_ms(rel_p95),
                        _fmt_ms(prop_p50),
                        _fmt_ms(prop_p95),
                    ]
                )
            lines.append(
                _table(
                    [
                        "model",
                        "proposal_calls",
                        "proposal_valid",
                        "proposal_invalid",
                        "proposals_generated",
                        "target_proposal_records",
                        "mode_evaluable",
                        "mode_coverage",
                        "mode_agreement",
                        "rel_p50_ms",
                        "rel_p95_ms",
                        "prop_p50_ms",
                        "prop_p95_ms",
                    ],
                    contextual_proposal_rows,
                )
            )
            for report in reports:
                lines.extend(
                    [
                        "",
                        f"### Model: {_md(report.label)} - contextual breakdown",
                        "",
                        "#### By label and category",
                        "",
                        _table(
                            [
                                "label",
                                "category",
                                "records",
                                "valid",
                                "invalid",
                                "target_tp",
                                "target_tn",
                                "target_fp",
                                "target_fn",
                                "target_accuracy",
                            ],
                            [
                                [
                                    row[0],
                                    row[1],
                                    row[2],
                                    row[3],
                                    row[4],
                                    row[5],
                                    row[6],
                                    row[7],
                                    row[8],
                                    row[9],
                                ]
                                for row in _category_rows(report.contextual)
                            ],
                        ),
                        "",
                        "#### By sender role",
                        "",
                        _table(
                            [
                                "role",
                                "records",
                                "valid",
                                "invalid",
                                "target_tp",
                                "target_tn",
                                "target_fp",
                                "target_fn",
                                "target_accuracy",
                            ],
                            [
                                [
                                    row[0],
                                    row[1],
                                    row[2],
                                    row[3],
                                    row[4],
                                    row[5],
                                    row[6],
                                    row[7],
                                    row[8],
                                ]
                                for row in _role_rows(report.contextual)
                            ],
                        ),
                    ]
                )
    return "\n".join(lines)


def _checked_input_path(raw: str | Path, label: str) -> Path:
    path = Path(raw).expanduser()
    try:
        resolved = path.resolve(strict=False)
    except OSError as error:
        raise ConfigError(f"{label} path is unreadable") from error
    if _inside_repo(resolved):
        raise ConfigError(f"{label} must be outside the repository")
    return path


def run_realcheck(
    *,
    dataset: str | None = None,
    tasks: str | None = None,
    negatives: str | None = None,
    models: str | None = None,
    dry_run: bool = False,
    state: str | None = None,
    timeout_seconds: float | None = None,
    whatsapp_export: str | None = None,
    context_window: int = 3,
    env: Mapping[str, str] | None = None,
) -> int:
    """Evaluate the full relevance-to-proposal pipeline on a canonical dataset."""
    base = load_settings(env)
    if timeout_seconds is not None and not (0 < timeout_seconds <= MAX_COMPARE_TIMEOUT_SECONDS):
        raise ConfigError("--timeout-seconds must be greater than 0 and at most 300")
    if not _is_plain_int(context_window) or not (0 <= context_window <= MAX_CONTEXT_WINDOW):
        raise ConfigError(f"--context-window must be an integer between 0 and {MAX_CONTEXT_WINDOW}")
    if models is None:
        if not dry_run:
            raise ConfigError("--models is required unless --dry-run is used")
        labels = ["fake"]
    else:
        labels = parse_model_labels(models)
    if dataset is not None:
        if tasks is not None or negatives is not None:
            raise ConfigError("use either --dataset or both --tasks and --negatives, not both")
        dataset_path = _checked_input_path(dataset, "dataset file")
        loaded_dataset = load_canonical_dataset(dataset_path)
    else:
        if tasks is None or negatives is None:
            raise ConfigError("provide --dataset or both --tasks and --negatives")
        tasks_path = _checked_input_path(tasks, "tasks file")
        negatives_path = _checked_input_path(negatives, "negatives file")
        loaded_dataset = load_real_dataset(tasks_path, negatives_path)
    export_path: Path | None = None
    if whatsapp_export is not None:
        export_path = _checked_input_path(whatsapp_export, "WhatsApp export")
    export_messages: tuple[ExportMessage, ...] = ()
    export_digest = "none"
    if export_path is not None:
        export = load_whatsapp_export(export_path)
        export_messages = export.messages
        export_digest = export.digest
    isolated_records = [item for item in loaded_dataset.records if not item.context_required]
    context_records = [item for item in loaded_dataset.records if item.context_required]
    isolated_cases = [_isolated_case(record) for record in isolated_records]
    context_unrecovered: list[RecordMeta] = []
    contextual_cases: list[RealCase] = []
    context_inline = 0
    for record in context_records:
        if record.context is not None:
            target_id = next(message.message_id for message in record.context if message.is_target)
            contextual_cases.append(_contextual_case(record, record.context, target_id))
            context_inline += 1
            continue
        recovered = (
            recover_context(record, export_messages, window=context_window)
            if export_path is not None
            else None
        )
        if recovered is None:
            context_unrecovered.append(_record_meta(record))
        else:
            contextual_cases.append(
                _contextual_case(recovered.record, recovered.messages, recovered.target_message_id)
            )
    context = RunContext(
        mode="fake" if dry_run else "ollama",
        prompt_version=base.prompt_version,
        dataset=loaded_dataset,
        isolated_count=len(isolated_records),
        isolated_positive=sum(1 for item in isolated_records if item.expected_relevant is True),
        isolated_negative=sum(1 for item in isolated_records if item.expected_relevant is False),
        isolated_unknown=sum(1 for item in isolated_records if item.expected_relevant is None),
        context_total=len(context_records),
        context_recovered=len(contextual_cases),
        context_inline=context_inline,
        context_unrecovered=tuple(context_unrecovered),
        export_supplied=export_path is not None,
        export_digest=export_digest if export_path is not None else None,
        context_window=context_window,
    )
    state_path = (
        Path(state).expanduser().resolve(strict=False)
        if state is not None
        else _default_state_path()
    )
    entries = _load_state(state_path)
    effective_timeout = timeout_seconds if timeout_seconds is not None else base.upstream_timeout
    reports: list[ModelReport] = []
    for label in labels:
        mode = "fake" if dry_run else "ollama"
        model_settings: Settings = replace(
            base,
            mode=mode,
            ollama_model=label,
            upstream_timeout=effective_timeout,
        )
        engine = Engine(model_settings)
        prompt_hash = _prompt_digest(engine.prompts)
        isolated_results: list[CaseResult] = []
        for case in isolated_cases:
            isolated_results.append(
                _evaluate_case(
                    case,
                    engine=engine,
                    mode=mode,
                    model_label=label,
                    vertical_name=loaded_dataset.vertical_name,
                    dataset_id=loaded_dataset.dataset_id,
                    dataset_version=loaded_dataset.dataset_version,
                    dataset_digest=loaded_dataset.digest,
                    prompt_hash=prompt_hash,
                    prompt_version=model_settings.prompt_version,
                    export_digest=export_digest,
                    context_window=context_window,
                    entries=entries,
                    state_path=state_path,
                )
            )
        contextual_results: list[CaseResult] = []
        for case in contextual_cases:
            contextual_results.append(
                _evaluate_case(
                    case,
                    engine=engine,
                    mode=mode,
                    model_label=label,
                    vertical_name=loaded_dataset.vertical_name,
                    dataset_id=loaded_dataset.dataset_id,
                    dataset_version=loaded_dataset.dataset_version,
                    dataset_digest=loaded_dataset.digest,
                    prompt_hash=prompt_hash,
                    prompt_version=model_settings.prompt_version,
                    export_digest=export_digest,
                    context_window=context_window,
                    entries=entries,
                    state_path=state_path,
                )
            )
        reports.append(
            ModelReport(
                label=label,
                mode=mode,
                prompt_version=model_settings.prompt_version,
                prompt_hash=prompt_hash,
                isolated=_aggregate_results(isolated_results),
                contextual=_aggregate_results(contextual_results),
            )
        )
    print(_render_report(context, reports))
    return 0
