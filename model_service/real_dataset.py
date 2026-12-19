"""Source-format importers and context recovery for real evaluation datasets.

The canonical dataset format lives in ``model_service.eval_dataset``. This module
handles the legacy PR Markdown source format, WhatsApp export context recovery,
and PII masking used before AI calls.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from model_service.errors import ConfigError
from model_service.eval_dataset import (
    DATASET_FORMAT,
    DATASET_FORMAT_VERSION,
    ContextMessage,
    EvalDataset,
    EvalRecord,
    parse_canonical_dataset,
    write_canonical_dataset,
)

SEPARATOR = "\u00b7"
_DATE_RE = re.compile(r"^\d{2}/\d{2}(?:/\d{4})?$")
_SENDER_RE = re.compile(r"^(\S+)(?:\s+\(([^()]*)\))?$")
_EXPORT_LINE_RE = re.compile(
    r"^(\d{2}/\d{2}/\d{2,4}),\s+(\d{1,2}:\d{2}(?::\d{2})?)\s*(?:([ap]\.?m\.?))?"
    r"\s+-\s+([^:]+?):\s?(.*)$",
    re.IGNORECASE,
)

# Same masking shapes as backend/masking.py (self-contained here because
# model_service is a standalone stdlib service).
_EMAIL_PATTERN = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_ROLL_NO_PATTERN = re.compile(r"(?<![A-Za-z0-9])[BMPbmp][0-9]{2}[A-Za-z]+[0-9]+(?![A-Za-z0-9])")
_PHONE_PATTERN = re.compile(
    r"(?<![0-9])(?:\+?91[ \t\u00a0-]*|0[ \t\u00a0.\-]?)?"
    r"\(?[6-9][0-9]{4}\)?[ \t\u00a0]*(?:-[ \t\u00a0]*)?[0-9]{5}(?![0-9])"
)
_SEP = r"[ \t\u00a0.\-]"
_INTERNATIONAL_PHONE = re.compile(r"(?<![0-9])\+(?:" + _SEP + r"?[0-9]){8,14}(?![0-9])")
_INDIAN_PHONE_PREFIXED = re.compile(
    r"(?<![0-9])(?:\+91|91|0)" + _SEP + r"?[6-9](?:" + _SEP + r"?[0-9]){9}(?![0-9])"
)
_INDIAN_PHONE_BARE = re.compile(r"(?<![0-9])[6-9](?:" + _SEP + r"?[0-9]){9}(?![0-9])")
_AADHAAR_PATTERN = re.compile(
    r"(?<![0-9])(?:[2-9][0-9]{11}|[2-9][0-9]{3}[ \-][0-9]{4}[ \-][0-9]{4})(?![0-9])"
)
_PAN_PATTERN = re.compile(r"(?<![A-Za-z0-9])[A-Z]{5}[0-9]{4}[A-Z](?![A-Za-z0-9])")


def _indian_flexible(match: re.Match[str]) -> str:
    runs = re.findall(r"[0-9]+", match.group(0))
    if runs and max(len(run) for run in runs) <= 5:
        return "[PHONE]"
    return match.group(0)


_PII_RULES: tuple[tuple[re.Pattern[str], str | Callable[[re.Match[str]], str]], ...] = (
    (_EMAIL_PATTERN, "[EMAIL]"),
    (_ROLL_NO_PATTERN, "[ROLL_NO]"),
    (_PHONE_PATTERN, "[PHONE]"),
    (_INTERNATIONAL_PHONE, "[PHONE]"),
    (_INDIAN_PHONE_PREFIXED, _indian_flexible),
    (_INDIAN_PHONE_BARE, _indian_flexible),
    (_AADHAAR_PATTERN, "[GOV_ID]"),
    (_PAN_PATTERN, "[GOV_ID]"),
)


class RealDataError(ConfigError):
    """A realcheck source file is malformed or unreadable."""


# Backwards-compatible names for callers of the original Markdown-only module.
RealRecord = EvalRecord
RealDataset = EvalDataset


@dataclass(frozen=True)
class ExportMessage:
    date: str
    time: str
    timestamp: str
    sender: str
    text: str


@dataclass(frozen=True)
class WhatsAppExport:
    messages: tuple[ExportMessage, ...]
    digest: str


@dataclass(frozen=True)
class RecoveredContext:
    record: EvalRecord
    messages: tuple[ContextMessage, ...]
    target_message_id: int
    export_match_index: int


def mask_pii(text: str) -> str:
    """Mask PII shapes before any AI call; the input string is not modified."""
    masked = text
    for pattern, replacement in _PII_RULES:
        masked = pattern.sub(replacement, masked)
    return masked


def _normalized_text(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text)
    normalized = "".join(
        ch for ch in normalized if ch in "\n\t" or unicodedata.category(ch) not in {"Cf", "Cc"}
    )
    return re.sub(r"\s+", " ", normalized).strip()


def _date_matches(export_date: str, record_date: str) -> bool:
    if len(record_date) == 5:
        return export_date.startswith(record_date + "/")
    return export_date == record_date


def _read_markdown(path: Path) -> str:
    try:
        raw = path.read_bytes()
    except OSError as error:
        raise RealDataError(f"{path}:1: file is missing or unreadable") from error
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise RealDataError(f"{path}:1: file is not valid UTF-8") from error


def _parse_markdown_source(
    path: Path, *, positive: bool, start_ordinal: int
) -> tuple[list[dict[str, Any]], set[str], set[str]]:
    text = _read_markdown(path)
    records: list[dict[str, Any]] = []
    categories: set[str] = set()
    roles: set[str] = set()
    headings: list[str] = []
    for line_number, raw_line in enumerate(text.splitlines(), 1):
        stripped = raw_line.strip()
        if not stripped:
            continue
        if stripped.startswith("#"):
            level = len(stripped) - len(stripped.lstrip("#"))
            title = stripped[level:].strip()
            if not title:
                raise RealDataError(f"{path}:{line_number}: empty heading")
            headings = headings[: max(level - 1, 0)] + [title]
            continue
        body = stripped[2:].lstrip() if stripped.startswith("- ") else stripped
        parts = body.split(SEPARATOR, 2)
        if len(parts) != 3:
            raise RealDataError(
                f"{path}:{line_number}: expected DATE {SEPARATOR} SENDER (ROLE) {SEPARATOR} MESSAGE"
            )
        date, sender, content = (part.strip() for part in parts)
        if not _DATE_RE.fullmatch(date):
            raise RealDataError(f"{path}:{line_number}: invalid date")
        sender_match = _SENDER_RE.fullmatch(sender)
        if sender_match is None:
            raise RealDataError(f"{path}:{line_number}: invalid sender field")
        if not content:
            raise RealDataError(f"{path}:{line_number}: message content is empty")
        if positive:
            if len(headings) < 2:
                raise RealDataError(f"{path}:{line_number}: record is missing its top-level label")
            label = headings[1]
            category = headings[2] if len(headings) >= 3 else None
        else:
            label = (
                headings[1] if len(headings) >= 2 else (headings[0] if headings else "UNLABELED")
            )
            category = headings[2] if len(headings) >= 3 else None
        sender_role = (
            sender_match.group(2).strip()
            if sender_match.group(2) is not None and sender_match.group(2).strip()
            else None
        )
        if category is not None:
            categories.add(category)
        if sender_role is not None:
            roles.add(sender_role)
        ordinal = start_ordinal + len(records)
        assignment_mode = label if positive and label in {"EXPLICIT", "OPEN"} else None
        annotations: dict[str, Any] = {
            "relevance": "RELEVANT" if positive else "IRRELEVANT",
            "assignment_mode": assignment_mode,
            "category": category,
            "label": label,
        }
        records.append(
            {
                "id": f"{'task' if positive else 'negative'}-{ordinal + 1:04d}",
                "date": date,
                "sender": {"id": sender_match.group(1), "role": sender_role},
                "content": content,
                "annotations": annotations,
                "source": {"file": path.name, "line": line_number},
            }
        )
    if not records:
        raise RealDataError(f"{path}:1: file contains no records")
    return records, categories, roles


def import_pr_markdown_dataset(
    tasks_path: Path,
    negatives_path: Path,
    *,
    dataset_id: str = "pr-markdown-realchat",
    dataset_version: str = "1",
    description: str | None = None,
) -> dict[str, Any]:
    """Import the PR Markdown tasks/negatives files into canonical dataset form.

    The source format's semantics are encoded explicitly in the returned
    metadata and per-record annotations; the evaluator does not infer them from
    file membership or heading text.
    """
    tasks_path = Path(tasks_path).expanduser()
    negatives_path = Path(negatives_path).expanduser()
    positives, positive_categories, positive_roles = _parse_markdown_source(
        tasks_path, positive=True, start_ordinal=0
    )
    negatives, negative_categories, negative_roles = _parse_markdown_source(
        negatives_path, positive=False, start_ordinal=len(positives)
    )
    categories = positive_categories | negative_categories
    roles = positive_roles | negative_roles
    dataset: dict[str, Any] = {"id": dataset_id, "version": dataset_version}
    if description is not None:
        dataset["description"] = description
    return {
        "format": DATASET_FORMAT,
        "version": DATASET_FORMAT_VERSION,
        "dataset": dataset,
        "metadata": {
            "vertical_name": "PR",
            "categories": {
                name: {
                    "description": None,
                    "requires_context": name == "context-dependent",
                }
                for name in sorted(categories)
            },
            "roles": {name: {"description": None} for name in sorted(roles)},
            "relevance_labels": {"RELEVANT": True, "IRRELEVANT": False},
            "assignment_modes": {
                "EXPLICIT": "EXPLICIT",
                "OPEN": "OPEN",
            },
        },
        "records": positives + negatives,
    }


def load_real_dataset(tasks_path: Path, negatives_path: Path) -> EvalDataset:
    """Compatibility loader: import the PR Markdown files as canonical data."""
    document = import_pr_markdown_dataset(tasks_path, negatives_path)
    canonical = json.dumps(document, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return parse_canonical_dataset(
        canonical.encode("utf-8"), source_name=str(Path(tasks_path).expanduser())
    )


def _read_export_text(path: Path) -> str:
    try:
        if path.suffix.lower() == ".zip":
            with zipfile.ZipFile(path) as archive:
                names = [
                    name
                    for name in archive.namelist()
                    if name.lower().endswith(".txt") and not name.startswith("__MACOSX/")
                ]
                if len(names) != 1:
                    raise RealDataError(f"{path}:1: archive must contain exactly one .txt export")
                raw = archive.read(names[0])
        else:
            raw = path.read_bytes()
        return raw.decode("utf-8-sig")
    except FileNotFoundError as error:
        raise RealDataError(f"{path}:1: export file is missing") from error
    except (OSError, zipfile.BadZipFile, UnicodeDecodeError) as error:
        raise RealDataError(f"{path}:1: export file is unreadable") from error


def load_whatsapp_export(path: Path) -> WhatsAppExport:
    """Parse a WhatsApp .txt export directly or from a .zip archive."""
    path = Path(path).expanduser()
    text = _read_export_text(path)
    messages: list[dict[str, object]] = []
    started = False
    for line_number, raw_line in enumerate(text.splitlines(), 1):
        match = _EXPORT_LINE_RE.match(raw_line)
        if match:
            started = True
            date, time_text, ampm, sender, body = match.groups()
            timestamp = f"{date}, {time_text}" + (f" {ampm}" if ampm else "")
            messages.append(
                {
                    "date": date,
                    "time": time_text,
                    "timestamp": timestamp,
                    "sender": sender.strip(),
                    "text": body,
                }
            )
            continue
        if not raw_line.strip():
            continue
        if not started:
            # WhatsApp exports begin with a short un-timestamped preamble.
            continue
        if not messages:
            raise RealDataError(f"{path}:{line_number}: unexpected export line")
        messages[-1]["text"] = f"{messages[-1]['text']}\n{raw_line}"
    if not messages:
        raise RealDataError(f"{path}:1: export contains no timestamped messages")
    parsed = tuple(
        ExportMessage(
            date=str(item["date"]),
            time=str(item["time"]),
            timestamp=str(item["timestamp"]),
            sender=str(item["sender"]),
            text=str(item["text"]),
        )
        for item in messages
    )
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
    return WhatsAppExport(messages=parsed, digest=digest)


def recover_context(
    record: EvalRecord,
    export_messages: tuple[ExportMessage, ...],
    *,
    window: int = 3,
) -> RecoveredContext | None:
    """Recover adjacent export messages only for one unique date+text match."""
    if window < 0:
        raise RealDataError("context window must be non-negative")
    normalized = _normalized_text(record.content)
    matches = [
        index
        for index, message in enumerate(export_messages)
        if _date_matches(message.date, record.date) and _normalized_text(message.text) == normalized
    ]
    if len(matches) != 1:
        return None
    match_index = matches[0]
    low = max(0, match_index - window)
    high = min(len(export_messages), match_index + window + 1)
    aliases: dict[str, str] = {}
    context_messages: list[ContextMessage] = []
    target_id = 0
    for local_id, export_index in enumerate(range(low, high), 1):
        message = export_messages[export_index]
        is_target = export_index == match_index
        if is_target:
            sender_name = record.sender_id
            if record.sender_role:
                sender_name = f"{sender_name} ({record.sender_role})"
            content = record.content
            target_id = local_id
        else:
            alias = aliases.get(message.sender)
            if alias is None:
                alias = f"Context Speaker {len(aliases) + 1}"
                aliases[message.sender] = alias
            sender_name = alias
            content = message.text
        context_messages.append(
            ContextMessage(
                message_id=local_id,
                sender_name=sender_name,
                event_timestamp=message.timestamp,
                content=content,
                is_target=is_target,
            )
        )
    return RecoveredContext(
        record=record,
        messages=tuple(context_messages),
        target_message_id=target_id,
        export_match_index=match_index,
    )


__all__ = [
    "RealDataError",
    "RealDataset",
    "RealRecord",
    "RecoveredContext",
    "ContextMessage",
    "ExportMessage",
    "WhatsAppExport",
    "import_pr_markdown_dataset",
    "load_real_dataset",
    "load_whatsapp_export",
    "mask_pii",
    "recover_context",
    "write_canonical_dataset",
]
