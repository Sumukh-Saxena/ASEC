"""Canonical evaluation dataset format, validation and loading for ``realcheck``."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from model_service.errors import ConfigError

DATASET_FORMAT = "asec-realcheck-dataset"
DATASET_FORMAT_VERSION = 1
MODEL_ASSIGNMENT_MODES = frozenset({"EXPLICIT", "OPEN", "NONE"})


class DatasetError(ConfigError):
    """A canonical evaluation dataset is unreadable or violates the schema."""


@dataclass(frozen=True)
class CategorySpec:
    name: str
    description: str | None
    requires_context: bool


@dataclass(frozen=True)
class RoleSpec:
    name: str
    description: str | None


@dataclass(frozen=True)
class DatasetMetadata:
    vertical_name: str
    categories: Mapping[str, CategorySpec]
    roles: Mapping[str, RoleSpec]
    relevance_labels: Mapping[str, bool]
    assignment_modes: Mapping[str, str | None]


@dataclass(frozen=True)
class ContextMessage:
    message_id: int
    sender_name: str
    event_timestamp: str | None
    content: str
    is_target: bool


@dataclass(frozen=True)
class EvalRecord:
    record_id: str
    source: str | None
    line: int | None
    ordinal: int
    date: str
    sender_id: str
    sender_role: str | None
    content: str
    label: str | None
    category: str | None
    expected_relevant: bool | None
    expected_mode: str | None
    context_required: bool
    context: tuple[ContextMessage, ...] | None


@dataclass(frozen=True)
class EvalDataset:
    dataset_id: str
    dataset_version: str
    vertical_name: str
    metadata: DatasetMetadata
    records: tuple[EvalRecord, ...]
    digest: str

    @property
    def identity(self) -> str:
        return f"{self.dataset_id}@{self.dataset_version}"


def _plain_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _text(value: object, label: str, *, allow_none: bool = False) -> str | None:
    if value is None and allow_none:
        return None
    if not isinstance(value, str) or value.strip() == "":
        raise DatasetError(f"{label} must be a non-empty string")
    return value


def _object(value: object, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise DatasetError(f"{label} must be an object")
    return value


def _exact_keys(value: Mapping[str, Any], allowed: set[str], label: str) -> None:
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise DatasetError(f"{label} has unknown key(s): {', '.join(unknown)}")


def _required_keys(value: Mapping[str, Any], required: set[str], label: str) -> None:
    missing = sorted(required - set(value))
    if missing:
        raise DatasetError(f"{label} is missing key(s): {', '.join(missing)}")


def _parse_metadata(raw: object) -> DatasetMetadata:
    data = _object(raw, "metadata")
    _exact_keys(
        data,
        {"vertical_name", "categories", "roles", "relevance_labels", "assignment_modes"},
        "metadata",
    )
    vertical_name = _text(data.get("vertical_name"), "metadata.vertical_name")
    assert vertical_name is not None

    categories_raw = _object(data.get("categories", {}), "metadata.categories")
    categories: dict[str, CategorySpec] = {}
    for name, spec_raw in categories_raw.items():
        _text(name, "metadata.categories key")
        spec = _object(spec_raw, f"metadata.categories.{name}")
        _exact_keys(spec, {"description", "requires_context"}, f"metadata.categories.{name}")
        description = spec.get("description")
        if description is not None and not isinstance(description, str):
            raise DatasetError(f"metadata.categories.{name}.description must be a string or null")
        requires_context = spec.get("requires_context", False)
        if not isinstance(requires_context, bool):
            raise DatasetError(f"metadata.categories.{name}.requires_context must be a boolean")
        categories[name] = CategorySpec(name, description, requires_context)

    roles_raw = _object(data.get("roles", {}), "metadata.roles")
    roles: dict[str, RoleSpec] = {}
    for name, spec_raw in roles_raw.items():
        _text(name, "metadata.roles key")
        spec = _object(spec_raw, f"metadata.roles.{name}")
        _exact_keys(spec, {"description"}, f"metadata.roles.{name}")
        description = spec.get("description")
        if description is not None and not isinstance(description, str):
            raise DatasetError(f"metadata.roles.{name}.description must be a string or null")
        roles[name] = RoleSpec(name, description)

    labels_raw = _object(data.get("relevance_labels", {}), "metadata.relevance_labels")
    relevance_labels: dict[str, bool] = {}
    for token, semantic in labels_raw.items():
        _text(token, "metadata.relevance_labels key")
        if not isinstance(semantic, bool):
            raise DatasetError(
                f"metadata.relevance_labels.{token} must be true or false (use null annotations "
                "for unknown ground truth)"
            )
        relevance_labels[token] = semantic

    modes_raw = _object(data.get("assignment_modes", {}), "metadata.assignment_modes")
    assignment_modes: dict[str, str | None] = {}
    for token, model_mode in modes_raw.items():
        _text(token, "metadata.assignment_modes key")
        if model_mode is not None and (
            not isinstance(model_mode, str) or model_mode not in MODEL_ASSIGNMENT_MODES
        ):
            raise DatasetError(
                f"metadata.assignment_modes.{token} must be null, "
                f"{' / '.join(sorted(MODEL_ASSIGNMENT_MODES))}"
            )
        assignment_modes[token] = model_mode

    return DatasetMetadata(
        vertical_name=vertical_name,
        categories=categories,
        roles=roles,
        relevance_labels=relevance_labels,
        assignment_modes=assignment_modes,
    )


def _sender_name(sender_id: str, sender_role: str | None) -> str:
    return f"{sender_id} ({sender_role})" if sender_role else sender_id


def _parse_sender(raw: object, label: str, metadata: DatasetMetadata) -> tuple[str, str | None]:
    data = _object(raw, label)
    _exact_keys(data, {"id", "role"}, label)
    _required_keys(data, {"id"}, label)
    sender_id = _text(data["id"], f"{label}.id")
    assert sender_id is not None
    role = data.get("role")
    if role is not None:
        role = _text(role, f"{label}.role")
        assert role is not None
        if role not in metadata.roles:
            raise DatasetError(f"{label}.role {role!r} is not defined in metadata.roles")
    return sender_id, role


def _parse_context(
    raw: object,
    *,
    label: str,
    record_sender_id: str,
    record_sender_role: str | None,
    record_content: str,
    metadata: DatasetMetadata,
) -> tuple[ContextMessage, ...] | None:
    if raw is None:
        return None
    data = _object(raw, label)
    _exact_keys(data, {"messages"}, label)
    _required_keys(data, {"messages"}, label)
    messages_raw = data["messages"]
    if not isinstance(messages_raw, list) or not messages_raw:
        raise DatasetError(f"{label}.messages must be a non-empty array")
    parsed: list[ContextMessage] = []
    aliases: dict[tuple[str, str | None], str] = {}
    targets = 0
    for index, item_raw in enumerate(messages_raw, 1):
        item_label = f"{label}.messages[{index - 1}]"
        item = _object(item_raw, item_label)
        _exact_keys(item, {"sender", "timestamp", "content", "target"}, item_label)
        _required_keys(item, {"sender", "content", "target"}, item_label)
        sender_id, sender_role = _parse_sender(item["sender"], f"{item_label}.sender", metadata)
        content = _text(item["content"], f"{item_label}.content")
        assert content is not None
        timestamp = item.get("timestamp")
        if timestamp is not None:
            timestamp = _text(timestamp, f"{item_label}.timestamp")
        target = item["target"]
        if not isinstance(target, bool):
            raise DatasetError(f"{item_label}.target must be a boolean")
        if target:
            targets += 1
            if sender_id != record_sender_id or sender_role != record_sender_role:
                raise DatasetError(f"{item_label} target sender must match the record sender")
            if content != record_content:
                raise DatasetError(f"{item_label} target content must match the record content")
            sender_name = _sender_name(sender_id, sender_role)
        else:
            key = (sender_id, sender_role)
            alias = aliases.get(key)
            if alias is None:
                alias = f"Context Speaker {len(aliases) + 1}"
                aliases[key] = alias
            sender_name = alias
        parsed.append(
            ContextMessage(
                message_id=index,
                sender_name=sender_name,
                event_timestamp=timestamp,
                content=content,
                is_target=target,
            )
        )
    if targets != 1:
        raise DatasetError(f"{label}.messages must contain exactly one target message")
    return tuple(parsed)


def _parse_records(raw: object, metadata: DatasetMetadata) -> tuple[EvalRecord, ...]:
    if not isinstance(raw, list) or not raw:
        raise DatasetError("records must be a non-empty array")
    records: list[EvalRecord] = []
    seen_ids: set[str] = set()
    for ordinal, item_raw in enumerate(raw):
        label = f"records[{ordinal}]"
        item = _object(item_raw, label)
        _exact_keys(
            item,
            {"id", "date", "sender", "content", "annotations", "source", "context"},
            label,
        )
        _required_keys(item, {"date", "sender", "content"}, label)
        record_id = item.get("id")
        if record_id is None:
            record_id = f"record-{ordinal + 1}"
        else:
            record_id = _text(record_id, f"{label}.id")
            assert record_id is not None
        if record_id in seen_ids:
            raise DatasetError(f"{label}.id {record_id!r} is duplicated")
        seen_ids.add(record_id)

        date = _text(item["date"], f"{label}.date")
        assert date is not None
        sender_id, sender_role = _parse_sender(item["sender"], f"{label}.sender", metadata)
        content = _text(item["content"], f"{label}.content")
        assert content is not None

        annotations_raw = item.get("annotations", {})
        annotations = _object(annotations_raw, f"{label}.annotations")
        _exact_keys(
            annotations,
            {"relevance", "assignment_mode", "category", "label"},
            f"{label}.annotations",
        )

        relevance_token = annotations.get("relevance")
        expected_relevant: bool | None = None
        if relevance_token is not None:
            relevance_token = _text(relevance_token, f"{label}.annotations.relevance")
            assert relevance_token is not None
            if relevance_token not in metadata.relevance_labels:
                raise DatasetError(
                    f"{label}.annotations.relevance {relevance_token!r} is not defined in "
                    "metadata.relevance_labels"
                )
            expected_relevant = metadata.relevance_labels[relevance_token]

        mode_token = annotations.get("assignment_mode")
        expected_mode: str | None = None
        if mode_token is not None:
            mode_token = _text(mode_token, f"{label}.annotations.assignment_mode")
            assert mode_token is not None
            if mode_token not in metadata.assignment_modes:
                raise DatasetError(
                    f"{label}.annotations.assignment_mode {mode_token!r} is not defined in "
                    "metadata.assignment_modes"
                )
            expected_mode = metadata.assignment_modes[mode_token]

        category = annotations.get("category")
        context_required = False
        if category is not None:
            category = _text(category, f"{label}.annotations.category")
            assert category is not None
            if category not in metadata.categories:
                raise DatasetError(
                    f"{label}.annotations.category {category!r} is not defined in "
                    "metadata.categories"
                )
            context_required = metadata.categories[category].requires_context

        report_label = annotations.get("label")
        if report_label is not None:
            report_label = _text(report_label, f"{label}.annotations.label")

        source_name: str | None = None
        source_line: int | None = None
        source_raw = item.get("source")
        if source_raw is not None:
            source = _object(source_raw, f"{label}.source")
            _exact_keys(source, {"file", "line"}, f"{label}.source")
            _required_keys(source, {"file", "line"}, f"{label}.source")
            source_name = _text(source["file"], f"{label}.source.file")
            assert source_name is not None
            if not _plain_int(source["line"]) or source["line"] < 1:
                raise DatasetError(f"{label}.source.line must be a positive integer")
            source_line = source["line"]

        context = _parse_context(
            item.get("context"),
            label=f"{label}.context",
            record_sender_id=sender_id,
            record_sender_role=sender_role,
            record_content=content,
            metadata=metadata,
        )
        records.append(
            EvalRecord(
                record_id=record_id,
                source=source_name,
                line=source_line,
                ordinal=ordinal,
                date=date,
                sender_id=sender_id,
                sender_role=sender_role,
                content=content,
                label=report_label,
                category=category,
                expected_relevant=expected_relevant,
                expected_mode=expected_mode,
                context_required=context_required,
                context=context,
            )
        )
    return tuple(records)


def parse_canonical_dataset(raw: bytes | str, *, source_name: str) -> EvalDataset:
    if isinstance(raw, bytes):
        data_bytes = raw
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError as error:
            raise DatasetError(f"{source_name}:1: dataset file is not valid UTF-8") from error
    else:
        text = raw
        data_bytes = raw.encode("utf-8")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as error:
        raise DatasetError(f"{source_name}:1: dataset file is not valid JSON") from error
    document = _object(data, f"{source_name}: dataset")
    _exact_keys(document, {"format", "version", "dataset", "metadata", "records"}, source_name)
    _required_keys(document, {"format", "version", "dataset", "metadata", "records"}, source_name)
    if document["format"] != DATASET_FORMAT:
        raise DatasetError(f"{source_name}: dataset format must be {DATASET_FORMAT!r}")
    if document["version"] != DATASET_FORMAT_VERSION:
        raise DatasetError(
            f"{source_name}: unsupported dataset format version {document['version']!r}; "
            f"expected {DATASET_FORMAT_VERSION}"
        )

    dataset_raw = _object(document["dataset"], f"{source_name}: dataset")
    _exact_keys(dataset_raw, {"id", "version", "description"}, f"{source_name}: dataset")
    _required_keys(dataset_raw, {"id", "version"}, f"{source_name}: dataset")
    dataset_id = _text(dataset_raw["id"], f"{source_name}: dataset.id")
    dataset_version = _text(dataset_raw["version"], f"{source_name}: dataset.version")
    assert dataset_id is not None and dataset_version is not None
    if dataset_raw.get("description") is not None and not isinstance(
        dataset_raw.get("description"), str
    ):
        raise DatasetError(f"{source_name}: dataset.description must be a string or null")

    metadata = _parse_metadata(document["metadata"])
    records = _parse_records(document["records"], metadata)
    digest = hashlib.sha256(data_bytes).hexdigest()[:16]
    return EvalDataset(
        dataset_id=dataset_id,
        dataset_version=dataset_version,
        vertical_name=metadata.vertical_name,
        metadata=metadata,
        records=records,
        digest=digest,
    )


def load_canonical_dataset(path: Path) -> EvalDataset:
    path = Path(path).expanduser()
    try:
        raw = path.read_bytes()
    except OSError as error:
        raise DatasetError(f"{path}:1: dataset file is missing or unreadable") from error
    return parse_canonical_dataset(raw, source_name=str(path))


def dumps_canonical_dataset(document: Mapping[str, Any]) -> str:
    return json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def write_canonical_dataset(document: Mapping[str, Any], path: Path) -> Path:
    path = Path(path).expanduser()
    text = dumps_canonical_dataset(document)
    parse_canonical_dataset(text, source_name=str(path))
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    except OSError as error:
        raise DatasetError(f"{path}:1: dataset file is not writable") from error
    return path
