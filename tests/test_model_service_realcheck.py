"""Tests for realcheck: parsing, context recovery, evaluation, state and CLI."""

from __future__ import annotations

import json
import zipfile
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from model_service.__main__ import main
from model_service.errors import ConfigError
from model_service.eval_dataset import (
    DATASET_FORMAT,
    DATASET_FORMAT_VERSION,
    DatasetError,
    load_canonical_dataset,
    write_canonical_dataset,
)
from model_service.real_dataset import (
    RealDataError,
    import_pr_markdown_dataset,
    load_real_dataset,
    load_whatsapp_export,
    mask_pii,
    recover_context,
)
from model_service.realcheck import (
    DEFAULT_REALCHECK_STATE_NAME,
    _default_state_path,
    run_realcheck,
)
from model_service.tooling import _default_state_path as _compare_default_state_path
from tests.model_service_helpers import FakeOllama, FakeOllamaResponse

SEP = "·"
MODEL = "synthetic-model:1b"
DIGEST = "sha256:" + "a" * 64


def _write_text(path: Path, text: str) -> Path:
    path.write_bytes(text.encode("utf-8"))
    return path


def _rec(date: str, sender: str, content: str) -> str:
    return f"- {date} {SEP} {sender} {SEP} {content}"


def _bare(date: str, sender: str, content: str) -> str:
    return f"{date} {SEP} {sender} {SEP} {content}"


def _synthetic_files(tmp_path: Path) -> tuple[Path, Path]:
    tasks = _write_text(
        tmp_path / "tasks_synthetic.md",
        "\n".join(
            [
                "# Synthetic real-style inputs",
                "",
                "## EXPLICIT",
                "",
                "### named-assignee",
                "",
                _rec("15/01", "S13 (AH)", "Mira please print the synthetic badges"),
                _rec("15/01", "S09 (AH)", "@Rahul please check the synthetic desk"),
                "",
                "### role-addressed",
                "",
                _rec("16/01", "S10 (HEAD)", "Team lead, please review the synthetic list"),
                "",
                "### context-dependent",
                "",
                _rec("16/01", "S08 (AH)", "Mira please bring the synthetic kits"),
                "",
                "## OPEN",
                "",
                "### staffing",
                "",
                _rec("16/01", "S11 (AH)", "Need 2 volunteers for the synthetic gate desk"),
                "",
                "### ceremony",
                "",
                _rec(
                    "17/01",
                    "S04 (HEAD)",
                    "Announcement: synthetic ceremony starts at main stage",
                ),
                "",
                "### other",
                "",
                _rec("18/01", "S12 (HEAD)", "Rahul?"),
            ]
        ),
    )
    negatives = _write_text(
        tmp_path / "negatives_synthetic.md",
        "\n".join(
            [
                "# Synthetic negative examples",
                "",
                _bare("09/01", "S02 (AH)", "ok"),
                _rec("10/01", "S01 (AH)", "Good morning everyone"),
                _rec("11/01", "S05 (AH)", "We need to discuss the synthetic budget?"),
            ]
        ),
    )
    return tasks, negatives


def _synthetic_export(tmp_path: Path) -> Path:
    return _write_text(
        tmp_path / "export_synthetic.txt",
        "\n".join(
            [
                "Synthetic encrypted chat preamble.",
                "16/01/2026, 09:59 - Alice: ok",
                "16/01/2026, 10:00 - S08: Mira please bring the synthetic kits",
                "16/01/2026, 10:01 - Bob: Need 1 volunteer for the synthetic help desk",
                "16/01/2026, 10:02 - Bob: Synthetic closing line",
            ]
        ),
    )


def _user_data(request: dict[str, Any]) -> dict[str, Any]:
    body = request["body"]
    assert isinstance(body, dict)
    content = body["messages"][1]["content"]
    start = content.index("DATA_JSON_BEGIN\n") + len("DATA_JSON_BEGIN\n")
    end = content.index("\nDATA_JSON_END", start)
    data = json.loads(content[start:end])
    assert isinstance(data, dict)
    return data


def _proposal_for(message_id: int, data: dict[str, Any]) -> dict[str, Any]:
    return {
        "primary_message_id": message_id,
        "ptype": "TASK",
        "description": "Synthetic description",
        "assignment_mode": "OPEN",
        "proposed_assignees": [],
        "people_needed": None,
        "people_needed_unlimited": 1,
        "task_type": "INTERNAL",
        "suggested_responsible_vertical": data["vertical_name"],
        "affected_verticals": [data["vertical_name"]],
        "attributes": [],
    }


def test_real_dataset_parser_preserves_all_fields_and_unicode(tmp_path: Path) -> None:
    tasks = _write_text(
        tmp_path / "tasks_synthetic.md",
        "\n".join(
            [
                "# Synthetic real-style inputs",
                "",
                "## EXPLICIT",
                "",
                "### named-assignee",
                "",
                _rec(
                    "15/01",
                    "S13 (AH)",
                    "@Rahul please print the badges! 🎉 "
                    "https://example.test/a?x=1 · extra separator · नमस्ते",
                ),
                _rec(
                    "16/01",
                    "S09",
                    'Hinglish: "kal subah 8 baje gate par milo" #tag',
                ),
                "",
                "## OPEN",
                "",
                "### ceremony",
                "",
                _rec(
                    "17/01",
                    "S04 (HEAD)",
                    "Announcement: opening ceremony starts soon",
                ),
            ]
        ),
    )
    negatives = _write_text(
        tmp_path / "negatives_synthetic.md",
        "\n".join(
            [
                "# Synthetic negative examples",
                "",
                _bare("09/01/2026", "S02 (HEAD)", '"ok 👍"'),
                _rec("10/01", "S01 (AH)", "Haan theek hai"),
            ]
        ),
    )
    dataset = load_real_dataset(tasks, negatives)
    assert len(dataset.records) == 5
    first, second, third, neg_first, neg_second = dataset.records
    assert first.label == "EXPLICIT"
    assert first.category == "named-assignee"
    assert first.date == "15/01"
    assert first.sender_id == "S13"
    assert first.sender_role == "AH"
    assert first.content == (
        "@Rahul please print the badges! 🎉 https://example.test/a?x=1 · extra separator · नमस्ते"
    )
    assert first.expected_relevant is True
    assert first.expected_mode == "EXPLICIT"
    assert first.source == "tasks_synthetic.md"
    assert first.line == 7
    assert second.sender_id == "S09" and second.sender_role is None
    assert second.category == "named-assignee"
    assert third.label == "OPEN" and third.category == "ceremony"
    assert third.sender_role == "HEAD"
    assert third.expected_mode == "OPEN"
    assert neg_first.label == "Synthetic negative examples"
    assert neg_first.category is None
    assert neg_first.expected_relevant is False
    assert neg_first.expected_mode is None
    assert neg_first.sender_role == "HEAD"
    assert neg_second.expected_relevant is False
    assert neg_second.sender_id == "S01" and neg_second.sender_role == "AH"
    assert [item.ordinal for item in dataset.records] == [0, 1, 2, 3, 4]
    assert len(dataset.digest) == 16


@pytest.mark.parametrize(
    ("which", "content", "line", "message_part"),
    [
        (
            "tasks",
            "# Title\n## LABEL\n### cat\n- 10/01 S01 (AH) no separator here\n",
            4,
            "expected DATE",
        ),
        (
            "tasks",
            f"# Title\n## LABEL\n### cat\n- 10/01 {SEP} S01 (AH) {SEP}   \n",
            4,
            "message content is empty",
        ),
        (
            "tasks",
            f"# Title\n## LABEL\n### cat\n- 2026-01-10 {SEP} S01 (AH) {SEP} hello\n",
            4,
            "invalid date",
        ),
        (
            "tasks",
            f"# Title\n## LABEL\n### cat\n- 10/01 {SEP} S01 AH {SEP} hello\n",
            4,
            "invalid sender field",
        ),
        (
            "tasks",
            f"# Title\n- 10/01 {SEP} S01 (AH) {SEP} hello\n",
            2,
            "missing its top-level label",
        ),
        (
            "tasks",
            f"# Title\n## \n### cat\n- 10/01 {SEP} S01 (AH) {SEP} hello\n",
            2,
            "empty heading",
        ),
        (
            "negatives",
            "# Negative examples\n## bad\n- 10/01 S01 (AH) bad separator\n",
            3,
            "expected DATE",
        ),
    ],
)
def test_real_dataset_parser_rejects_malformed_lines_with_file_and_line(
    tmp_path: Path,
    which: str,
    content: str,
    line: int,
    message_part: str,
) -> None:
    good = f"# Good\n## LABEL\n### cat\n- 10/01 {SEP} S01 (AH) {SEP} hello\n"
    tasks = tmp_path / "tasks_synthetic.md"
    negatives = tmp_path / "negatives_synthetic.md"
    if which == "tasks":
        tasks.write_bytes(content.encode("utf-8"))
        negatives.write_bytes(good.encode("utf-8"))
    else:
        tasks.write_bytes(good.encode("utf-8"))
        negatives.write_bytes(content.encode("utf-8"))
    bad_path = tasks if which == "tasks" else negatives
    with pytest.raises(RealDataError) as error:
        load_real_dataset(tasks, negatives)
    message = str(error.value)
    assert f"{bad_path}:{line}" in message
    assert message_part in message


def test_real_dataset_parser_file_errors_identify_source(tmp_path: Path) -> None:
    good = _write_text(
        tmp_path / "good.md", f"# Title\n## LABEL\n- 10/01 {SEP} S01 (AH) {SEP} hello\n"
    )
    missing = tmp_path / "missing_tasks.md"
    with pytest.raises(RealDataError) as missing_error:
        load_real_dataset(missing, good)
    assert f"{missing}:1" in str(missing_error.value)
    with pytest.raises(RealDataError) as missing_neg_error:
        load_real_dataset(good, tmp_path / "missing_neg.md")
    assert "missing_neg.md:1" in str(missing_neg_error.value)
    invalid_utf8 = tmp_path / "invalid_utf8.md"
    invalid_utf8.write_bytes(b"\xff\xfe\x00")
    with pytest.raises(RealDataError) as utf_error:
        load_real_dataset(invalid_utf8, good)
    assert f"{invalid_utf8}:1" in str(utf_error.value)
    empty = _write_text(tmp_path / "empty.md", "# Only heading\n")
    with pytest.raises(RealDataError) as empty_error:
        load_real_dataset(empty, good)
    assert f"{empty}:1" in str(empty_error.value)
    assert "no records" in str(empty_error.value)
    dataset_one = load_real_dataset(good, good)
    assert len(dataset_one.records) == 2


def test_whatsapp_export_parsing_context_recovery_and_zip(tmp_path: Path) -> None:
    tasks = _write_text(
        tmp_path / "tasks_synthetic.md",
        "\n".join(
            [
                "# Synthetic inputs",
                "",
                "## EXPLICIT",
                "",
                "### context-dependent",
                "",
                _rec(
                    "06/01",
                    "S09 (AH)",
                    "@Mira please bring the synthetic kits 🎉",
                ),
                "",
                "### named-assignee",
                "",
                _rec("07/01", "S03 (AH)", "Synthetic standalone task"),
            ]
        ),
    )
    negatives = _write_text(
        tmp_path / "negatives_synthetic.md",
        "# Synthetic negatives\n" + _rec("08/01", "S02 (AH)", "okay"),
    )
    dataset = load_real_dataset(tasks, negatives)
    context_record = dataset.records[0]
    export_text = "\n".join(
        [
            "Synthetic preamble line one",
            "Synthetic preamble line two",
            "05/01/2026, 11:02 - Alice: Synthetic greeting",
            "06/01/2026, 15:04 - Bob: Synthetic before message",
            "06/01/2026, 15:05 - S09: @Mira please bring the synthetic kits 🎉",
            "06/01/2026, 15:07 - Alice: Synthetic after message",
            "06/01/2026, 15:08 - Bob: Synthetic final",
            "06/01/2026, 15:09 - Bob: Synthetic multiline first",
            "Synthetic multiline second",
        ]
    )
    txt_path = _write_text(tmp_path / "export_synthetic.txt", export_text)
    zip_path = tmp_path / "export_synthetic.zip"
    with zipfile.ZipFile(zip_path, "w") as archive:
        archive.writestr("WhatsApp Chat with Synthetic.txt", export_text)
        archive.writestr("contact.vcf", "BEGIN:VCARD\nEND:VCARD\n")
    assert txt_path.read_bytes() == export_text.encode("utf-8")

    export_txt = load_whatsapp_export(txt_path)
    export_zip = load_whatsapp_export(zip_path)
    assert [message.text for message in export_txt.messages] == [
        message.text for message in export_zip.messages
    ]
    assert export_txt.digest == export_zip.digest
    assert export_txt.messages[0].timestamp == "05/01/2026, 11:02"
    assert export_txt.messages[-1].text == ("Synthetic multiline first\nSynthetic multiline second")
    assert len(export_txt.messages) == 6

    recovered = recover_context(context_record, export_txt.messages, window=1)
    assert recovered is not None
    assert recovered.export_match_index == 2
    assert recovered.target_message_id == 2
    assert [message.message_id for message in recovered.messages] == [1, 2, 3]
    before, target, after = recovered.messages
    assert before.sender_name == "Context Speaker 1"
    assert before.event_timestamp == "06/01/2026, 15:04"
    assert before.content == "Synthetic before message"
    assert before.is_target is False
    assert target.sender_name == "S09 (AH)"
    assert target.event_timestamp == "06/01/2026, 15:05"
    assert target.content == context_record.content
    assert target.is_target is True
    assert after.sender_name == "Context Speaker 2"
    assert after.event_timestamp == "06/01/2026, 15:07"
    assert after.is_target is False

    only_target = recover_context(context_record, export_txt.messages, window=0)
    assert only_target is not None
    assert len(only_target.messages) == 1
    assert only_target.target_message_id == 1
    assert only_target.messages[0].event_timestamp == "06/01/2026, 15:05"

    # Same date with different text must not be grouped as context.
    mismatched = replace(context_record, content="Synthetic different text")
    assert recover_context(mismatched, export_txt.messages, window=1) is None
    # Same text on a different date is not a match either.
    wrong_date = replace(context_record, date="07/01")
    assert recover_context(wrong_date, export_txt.messages, window=1) is None
    # Ambiguous duplicate date+text matches are refused rather than guessed.
    duplicated = tuple(export_txt.messages) + (export_txt.messages[2],)
    assert recover_context(context_record, duplicated, window=1) is None
    with pytest.raises(RealDataError):
        recover_context(context_record, export_txt.messages, window=-1)

    # NFKC/whitespace-normalized match is accepted.
    normalized_export = _write_text(
        tmp_path / "export_normalized.txt",
        "06/01/2026, 15:05 - S09: @Mira   please bring the synthetic kits 🎉\n",
    )
    normalized = load_whatsapp_export(normalized_export)
    assert recover_context(context_record, normalized.messages, window=1) is not None

    missing = tmp_path / "missing_export.txt"
    with pytest.raises(RealDataError) as missing_error:
        load_whatsapp_export(missing)
    assert f"{missing}:1" in str(missing_error.value)
    no_txt = tmp_path / "no_txt.zip"
    with zipfile.ZipFile(no_txt, "w") as archive:
        archive.writestr("contact.vcf", "x")
    with pytest.raises(RealDataError):
        load_whatsapp_export(no_txt)
    two_txt = tmp_path / "two_txt.zip"
    with zipfile.ZipFile(two_txt, "w") as archive:
        archive.writestr("a.txt", "x")
        archive.writestr("b.txt", "y")
    with pytest.raises(RealDataError):
        load_whatsapp_export(two_txt)


def test_mask_pii_masks_contact_and_government_shapes_only() -> None:
    original = (
        "Mail a.b+tag@example.test, call +91 98765 43210 or 98765-43210, "
        "Aadhaar 2345 6789 0123, PAN ABCDE1234F, roll B25CS1044; "
        "date 15/01/2026 and @Rahul ok"
    )
    masked = mask_pii(original)
    assert "[EMAIL]" in masked
    assert "[PHONE]" in masked
    assert "[GOV_ID]" in masked
    assert "[ROLL_NO]" in masked
    assert "a.b+tag@example.test" not in masked
    assert "98765" not in masked
    assert "2345 6789 0123" not in masked
    assert "ABCDE1234F" not in masked
    assert "B25CS1044" not in masked
    assert "15/01/2026" in masked
    assert "@Rahul ok" in masked
    assert mask_pii(masked) == masked
    assert original.startswith("Mail a.b+tag@example.test")


def test_model_service_masking_matches_backend_masking_rules() -> None:
    """real_dataset carries a copy of the backend masking rules; it must not drift.

    model_service stays standalone, so the patterns are duplicated from
    backend/masking.py. Both the pattern list and the behaviour on synthetic
    shapes must stay identical, or realcheck could send unmasked personal data
    to a model that the backend would have masked.
    """
    from backend.masking import _REPLACEMENTS
    from backend.masking import mask_pii as backend_mask_pii
    from model_service.real_dataset import _PII_RULES

    assert [pattern.pattern for pattern, _ in _PII_RULES] == [
        pattern.pattern for pattern, _ in _REPLACEMENTS
    ]
    samples = (
        "Mail a.b+tag@example.test for details",
        "Roll B25CS1044 and M24EC2001",
        "Call +91 98765 43210 or 98765-43210 or 9876543210",
        "Mobile 98765 43210, 98 76 54 32 10, 987 654 3210",
        "International +7 999 123 45 67",
        "Prefixed 91-98765-43210 and 0 98765 43210",
        "Aadhaar 2345 6789 0123 and 234567890123",
        "PAN ABCDE1234F",
        "Date 15/01/2026 at 10:00 and id 123456789012345678",
        "Adjacent 960961 9999 must not merge",
        "Plain chatter ok thanks",
    )
    for sample in samples:
        assert mask_pii(sample) == backend_mask_pii(sample), sample


def test_realcheck_dry_run_metrics_ground_truth_and_state_resume(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tasks, negatives = _synthetic_files(tmp_path)
    export = _synthetic_export(tmp_path)
    state = tmp_path / "realcheck-state.json"
    code = main(
        [
            "realcheck",
            "--tasks",
            str(tasks),
            "--negatives",
            str(negatives),
            "--dry-run",
            "--state",
            str(state),
            "--whatsapp-export",
            str(export),
            "--context-window",
            "1",
        ]
    )
    assert code == 0
    output = capsys.readouterr().out
    assert "Mode: dry-run (fake backend)" in output
    assert "Prompt version: prompt-v2" in output
    assert "Records: 10 total" in output
    assert "Dataset ID: pr-markdown-realchat" in output
    assert "Dataset version: 1" in output
    assert "Vertical: PR" in output
    assert "Isolated scope: 9 records" in output
    assert "Contextual scope: 1 records; recovered: 1; inline: 0; context-required" in output
    assert (
        "| fake | fake-1 | prompt-v2 | 9 | 9 | 0 | 5 | 2 | 1 | 1 | 77.8% | 83.3% | 83.3% | 83.3% |"
    ) in output
    assert "## Isolated evaluation" in output
    assert "## Contextual evaluation" in output
    assert "| EXPLICIT | named-assignee |" in output
    assert "| OPEN | staffing |" in output
    assert "| OPEN | ceremony |" in output
    assert "| OPEN | other |" in output
    assert "| AH |" in output and "| HEAD |" in output
    assert "| Synthetic negative examples | n/a | 3 |" in output
    assert "Unavailable as ground truth" in output
    assert "mode_agreement" in output
    assert "context-dependent" in output
    assert ("| fake | fake-1 | 1 | 1 | 0 | 1 | 0 | 0 | 0 | 100.0% |") in output
    assert "context-required/unrecovered: 0" in output
    assert "context-required record references" not in output

    # No raw message text, sender names, or assignee text leaks into output.
    for forbidden in (
        "Mira please print the synthetic badges",
        "Mira please bring the synthetic kits",
        "Rahul?",
        "Need 2 volunteers",
        "Synthetic description",
        "Mira",
        "Good morning everyone",
        "We need to discuss the synthetic budget?",
    ):
        assert forbidden not in output

    saved = json.loads(state.read_text(encoding="utf-8"))
    assert saved["version"] == 2
    assert saved["kind"] == "realcheck"
    entries = saved["entries"]
    assert len(entries) == 17
    state_text = state.read_text(encoding="utf-8")
    for forbidden in (
        "Mira please print the synthetic badges",
        "Mira please bring the synthetic kits",
        "Mira",
        "Rahul",
        "Synthetic description",
        "Good morning everyone",
        "🎉",
    ):
        assert forbidden not in state_text

    # Resume: cached results (including a modified latency) are preserved;
    # only a missing entry is rerun and all other entries stay untouched.
    kept_key, removed_key = list(entries)[:2]
    entries[kept_key]["latency_ms"] = 123456
    del entries[removed_key]
    state.write_text(json.dumps(saved), encoding="utf-8")
    code = run_realcheck(
        tasks=str(tasks),
        negatives=str(negatives),
        dry_run=True,
        state=str(state),
        whatsapp_export=str(export),
        context_window=1,
        env={},
    )
    assert code == 0
    capsys.readouterr()
    resumed = json.loads(state.read_text(encoding="utf-8"))["entries"]
    assert len(resumed) == 17
    assert resumed[kept_key]["latency_ms"] == 123456
    assert removed_key in resumed
    assert _default_state_path().name == DEFAULT_REALCHECK_STATE_NAME
    assert _default_state_path().name != _compare_default_state_path().name


def test_realcheck_target_proposal_and_contextual_metrics(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tasks, negatives = _synthetic_files(tmp_path)
    export = _synthetic_export(tmp_path)
    state = tmp_path / "metrics-state.json"
    assert (
        run_realcheck(
            tasks=str(tasks),
            negatives=str(negatives),
            dry_run=True,
            state=str(state),
            whatsapp_export=str(export),
            context_window=1,
            env={},
        )
        == 0
    )
    output = capsys.readouterr().out
    # Isolated: 5 TP, 2 TN, 1 FP, 1 FN; proposals only from predicted relevant.
    assert "| fake | 6 | 6 | 0 | 3 | 0 | 6 | 0 | 6 | 0 | 5 | 1 | 3 | 2 | 1 | 3 |" in output
    assert "| fake | 6 | 5 | 5 | 1 | 83.3% | 4 | 66.7% | 100.0% |" in output
    # Ceremony is OPEN but generated ANNOUNCEMENT: not mode-evaluable, not failed.
    assert (
        "| EXPLICIT | named-assignee | 2 | 2 | 0 | 2 | 0 | 0 | 0 | "
        "100.0% | 100.0% | 100.0% | 100.0% |"
    ) in output
    assert (
        "| OPEN | ceremony | 1 | 1 | 0 | 1 | 0 | 0 | 0 | 100.0% | 100.0% | 100.0% | 100.0% |"
    ) in output
    # Contextual window: ok is context, target and Bob's task are candidates.
    assert "| fake | fake-1 | 1 | 1 | 0 | 1 | 0 | 0 | 0 | 100.0% |" in output
    assert "| fake | 1 | 1 | 0 | 2 | 1 | 1 | 100.0% | 100.0% |" in output
    assert "mode_coverage" in output


def test_realcheck_without_export_marks_context_records_context_required(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tasks, negatives = _synthetic_files(tmp_path)
    dataset = load_real_dataset(tasks, negatives)
    context_record = next(item for item in dataset.records if item.context_required)
    state = tmp_path / "no-export-state.json"
    code = main(
        [
            "realcheck",
            "--tasks",
            str(tasks),
            "--negatives",
            str(negatives),
            "--dry-run",
            "--state",
            str(state),
        ]
    )
    assert code == 0
    output = capsys.readouterr().out
    assert "WhatsApp export: not supplied" in output
    assert "Contextual scope: 1 records; recovered: 0; inline: 0; context-required" in output
    assert "No context-required records could be recovered reliably" in output
    assert "Contextual metrics are unavailable" in output
    assert f"{context_record.source}:{context_record.line}" in output
    # Context-dependent record is not evaluated in isolation either.
    assert (
        "| fake | fake-1 | prompt-v2 | 9 | 9 | 0 | 5 | 2 | 1 | 1 | 77.8% | 83.3% | 83.3% | 83.3% |"
    ) in output
    saved = json.loads(state.read_text(encoding="utf-8"))
    # 9 isolated relevance + 6 isolated proposals; no contextual calls.
    assert len(saved["entries"]) == 15


def test_realcheck_ollama_mode_masks_inputs_uses_export_timestamps_and_versions(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tasks = _write_text(
        tmp_path / "tasks_synthetic.md",
        "\n".join(
            [
                "# Synthetic",
                "## EXPLICIT",
                "### named-assignee",
                _rec("15/01", "S13 (AH)", "Mira please call 98765 43210"),
                "### context-dependent",
                _rec("16/01", "S09 (AH)", "Mira please call 2345 6789 0123"),
            ]
        ),
    )
    negatives = _write_text(
        tmp_path / "negatives_synthetic.md",
        "# Synthetic negatives\n" + _rec("09/01", "S02 (HEAD)", "ok"),
    )
    export = _write_text(
        tmp_path / "export_synthetic.txt",
        "\n".join(
            [
                "Synthetic preamble",
                "16/01/2026, 09:59 - Alice: Before context mail context@example.test",
                "16/01/2026, 10:00 - S09: Mira please call 2345 6789 0123",
                "16/01/2026, 10:01 - Bob: After context",
            ]
        ),
    )

    def responder(method: str, path: str, payload: dict[str, Any] | None) -> FakeOllamaResponse:
        if method == "GET" and path == "/api/tags":
            return FakeOllamaResponse(
                body={"models": [{"name": MODEL, "model": MODEL, "digest": DIGEST}]}
            )
        if method == "POST" and path == "/api/chat":
            assert payload is not None
            request = {"body": payload}
            data = _user_data(request)
            if "candidate_messages" in data:
                preview = {
                    "proposals": [
                        _proposal_for(item["message_id"], data)
                        for item in data["candidate_messages"]
                    ]
                }
            else:
                preview = {
                    "decisions": [
                        {
                            "message_id": item["message_id"],
                            "decision": (
                                "IRRELEVANT" if item["masked_content"] == "ok" else "RELEVANT"
                            ),
                        }
                        for item in data["messages"]
                    ]
                }
            return FakeOllamaResponse(
                body={
                    "model": MODEL,
                    "message": {
                        "role": "assistant",
                        "content": json.dumps(preview),
                    },
                    "done": True,
                }
            )
        return FakeOllamaResponse(status=404, body={"error": "not found"})

    state = tmp_path / "ollama-state.json"
    with FakeOllama(responder=responder) as upstream:
        code = run_realcheck(
            tasks=str(tasks),
            negatives=str(negatives),
            models=MODEL,
            dry_run=False,
            state=str(state),
            whatsapp_export=str(export),
            context_window=1,
            timeout_seconds=5.0,
            env={"MODEL_SERVICE_OLLAMA_URL": upstream.url},
        )
        requests = list(upstream.requests)
    assert code == 0
    output = capsys.readouterr().out
    assert "Mode: ollama" in output
    assert f"| {MODEL} | {DIGEST} | prompt-v2 |" in output
    assert "0.0%" in output
    tags = [item for item in requests if item["path"] == "/api/tags"]
    chats = [item for item in requests if item["path"] == "/api/chat"]
    assert len(tags) == 1
    assert len(chats) == 5
    for request in chats:
        serialized = json.dumps(request["body"])
        for raw in ("98765", "2345", "context@example.test"):
            assert raw not in serialized
    relevance_payloads = [_user_data(item) for item in chats if "messages" in _user_data(item)]
    isolated_payload = next(
        data for data in relevance_payloads if data["group_handle"] == "real-isolated"
    )
    assert isolated_payload["vertical_name"] == "PR"
    assert isolated_payload["messages"] == [
        {
            "message_id": 1,
            "sender_person_id": None,
            "sender_name": "S13 (AH)",
            "event_timestamp": None,
            "reply_to_message_id": None,
            "masked_content": "Mira please call [PHONE]",
            "mention_handles": [],
        }
    ]
    contextual_payload = next(
        data for data in relevance_payloads if data["group_handle"] == "real-context"
    )
    context_messages = contextual_payload["messages"]
    assert [item["message_id"] for item in context_messages] == [1, 2, 3]
    assert [item["sender_name"] for item in context_messages] == [
        "Context Speaker 1",
        "S09 (AH)",
        "Context Speaker 2",
    ]
    assert [item["event_timestamp"] for item in context_messages] == [
        "16/01/2026, 09:59",
        "16/01/2026, 10:00",
        "16/01/2026, 10:01",
    ]
    assert [item["masked_content"] for item in context_messages] == [
        "Before context mail [EMAIL]",
        "Mira please call [GOV_ID]",
        "After context",
    ]
    assert all(item["reply_to_message_id"] is None for item in context_messages)
    proposal_payloads = [
        _user_data(item) for item in chats if "candidate_messages" in _user_data(item)
    ]
    contextual_proposal = max(proposal_payloads, key=lambda data: len(data["candidate_messages"]))
    assert [item["message_id"] for item in contextual_proposal["candidate_messages"]] == [
        1,
        2,
        3,
    ]
    assert contextual_proposal["candidate_messages"][1]["event_timestamp"] == ("16/01/2026, 10:00")
    assert all(item["reply_reference"] is None for item in contextual_proposal["context_messages"])
    saved = json.loads(state.read_text(encoding="utf-8"))
    assert len(saved["entries"]) == 5
    state_text = state.read_text(encoding="utf-8")
    for forbidden in (
        "Mira please call",
        "Mira",
        "context@example.test",
        "98765",
        "2345",
        "Context Speaker",
        "Synthetic description",
    ):
        assert forbidden not in state_text
    assert all(
        entry.get("model_version") == DIGEST
        for entry in saved["entries"].values()
        if entry["valid"]
    )


def test_realcheck_resume_skips_completed_model_calls(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tasks, negatives = _synthetic_files(tmp_path)
    state = tmp_path / "resume-state.json"

    def responder(method: str, path: str, payload: dict[str, Any] | None) -> FakeOllamaResponse:
        if method == "GET" and path == "/api/tags":
            return FakeOllamaResponse(
                body={"models": [{"name": MODEL, "model": MODEL, "digest": DIGEST}]}
            )
        if method == "POST" and path == "/api/chat":
            assert payload is not None
            data = _user_data({"body": payload})
            if "candidate_messages" in data:
                preview: dict[str, Any] = {
                    "proposals": [
                        _proposal_for(item["message_id"], data)
                        for item in data["candidate_messages"]
                    ]
                }
            else:
                preview = {
                    "decisions": [
                        {"message_id": item["message_id"], "decision": "IRRELEVANT"}
                        for item in data["messages"]
                    ]
                }
            return FakeOllamaResponse(
                body={
                    "model": MODEL,
                    "message": {"role": "assistant", "content": json.dumps(preview)},
                    "done": True,
                }
            )
        return FakeOllamaResponse(status=404, body={"error": "not found"})

    with FakeOllama(responder=responder) as upstream:
        assert (
            run_realcheck(
                tasks=str(tasks),
                negatives=str(negatives),
                models=MODEL,
                state=str(state),
                env={"MODEL_SERVICE_OLLAMA_URL": upstream.url},
            )
            == 0
        )
        first_requests = list(upstream.requests)
    assert first_requests
    capsys.readouterr()

    def resume_responder(
        method: str, path: str, payload: dict[str, Any] | None
    ) -> FakeOllamaResponse:
        if method == "GET" and path == "/api/tags":
            return FakeOllamaResponse(
                body={"models": [{"name": MODEL, "model": MODEL, "digest": DIGEST}]}
            )
        raise AssertionError(f"unexpected model request: {method} {path}")

    with FakeOllama(responder=resume_responder) as upstream:
        assert (
            run_realcheck(
                tasks=str(tasks),
                negatives=str(negatives),
                models=MODEL,
                state=str(state),
                env={"MODEL_SERVICE_OLLAMA_URL": upstream.url},
            )
            == 0
        )
        second_paths = [item["path"] for item in upstream.requests]
    capsys.readouterr()
    assert second_paths == ["/api/tags"]


def test_realcheck_records_failures_without_marking_invalid_as_irrelevant(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tasks = _write_text(
        tmp_path / "tasks_synthetic.md",
        "\n".join(
            [
                "# Synthetic tasks",
                "## EXPLICIT",
                "### named-assignee",
                _rec("15/01", "S13 (AH)", "Mira please print the synthetic badges"),
                _rec("16/01", "S13 (AH)", "Mira please bring the synthetic kits"),
                _rec("17/01", "S13 (AH)", "Mira please call the synthetic desk"),
                _rec("18/01", "S13 (AH)", "Mira please wait at the synthetic gate"),
                "## OPEN",
                "### staffing",
                _rec(
                    "19/01",
                    "S10 (AH)",
                    "Need 2 volunteers for the synthetic gate desk",
                ),
            ]
        ),
    )
    negatives = _write_text(
        tmp_path / "negatives_synthetic.md",
        "# Synthetic negatives\n" + _rec("09/01", "S02 (HEAD)", "ok"),
    )

    def responder(method: str, path: str, payload: dict[str, Any] | None) -> FakeOllamaResponse:
        if method == "GET" and path == "/api/tags":
            return FakeOllamaResponse(
                body={"models": [{"name": MODEL, "model": MODEL, "digest": DIGEST}]}
            )
        if method == "POST" and path == "/api/chat":
            assert payload is not None
            data = _user_data({"body": payload})
            if "candidate_messages" in data:
                content = json.dumps({"proposals": [{"primary_message_id": 1}]})
                return FakeOllamaResponse(
                    body={
                        "model": MODEL,
                        "message": {"role": "assistant", "content": content},
                        "done": True,
                    }
                )
            message = data["messages"][0]
            masked = message["masked_content"]
            if "print the synthetic badges" in masked:
                return FakeOllamaResponse(
                    body={
                        "model": MODEL,
                        "message": {
                            "role": "assistant",
                            "content": "not json at all",
                        },
                        "done": True,
                    }
                )
            if "bring the synthetic kits" in masked:
                content = json.dumps({"decisions": []})
                return FakeOllamaResponse(
                    body={
                        "model": MODEL,
                        "message": {"role": "assistant", "content": content},
                        "done": True,
                    }
                )
            if "call the synthetic desk" in masked:
                return FakeOllamaResponse(status=503, body={"error": "upstream"})
            if "wait at the synthetic gate" in masked:
                return FakeOllamaResponse(
                    body={
                        "model": MODEL,
                        "message": {
                            "role": "assistant",
                            "content": json.dumps(
                                {"decisions": [{"message_id": 1, "decision": "RELEVANT"}]}
                            ),
                        },
                        "done": True,
                    },
                    delay=0.8,
                )
            if masked == "ok":
                decision = "IRRELEVANT"
            else:
                decision = "RELEVANT"
            content = json.dumps(
                {
                    "decisions": [
                        {
                            "message_id": item["message_id"],
                            "decision": decision,
                        }
                        for item in data["messages"]
                    ]
                }
            )
            return FakeOllamaResponse(
                body={
                    "model": MODEL,
                    "message": {"role": "assistant", "content": content},
                    "done": True,
                }
            )
        return FakeOllamaResponse(status=404, body={"error": "not found"})

    state = tmp_path / "failure-state.json"
    with FakeOllama(responder=responder) as upstream:
        code = run_realcheck(
            tasks=str(tasks),
            negatives=str(negatives),
            models=MODEL,
            dry_run=False,
            state=str(state),
            timeout_seconds=0.3,
            env={"MODEL_SERVICE_OLLAMA_URL": upstream.url},
        )
    assert code == 0
    output = capsys.readouterr().out
    saved = json.loads(state.read_text(encoding="utf-8"))
    entries = list(saved["entries"].values())
    # Only successful calls are cached; the five failures are reported for
    # this run but never persisted and will be retried on resume.
    assert len(entries) == 2
    assert all(entry["valid"] is True for entry in entries)
    assert all("decisions" in entry for entry in entries)
    # Failure table distinguishes stage and failure kind.
    assert "| synthetic-model:1b | isolated | relevance | 6 | 2 | 1 | 1 | 1 | 1 | 0 |" in output
    assert "| synthetic-model:1b | isolated | proposals | 1 | 0 | 0 | 1 | 0 | 0 | 0 |" in output
    assert (
        f"| synthetic-model:1b | {DIGEST} | prompt-v2 | 6 | 2 | 4 | 1 | 1 | 0 | 0 | "
        "100.0% | 100.0% | 100.0% | 100.0% |"
    ) in output
    assert "not json at all" not in output
    assert "Synthetic description" not in output


def _all_irrelevant_responder(
    method: str, path: str, payload: dict[str, Any] | None
) -> FakeOllamaResponse:
    if method == "GET" and path == "/api/tags":
        return FakeOllamaResponse(
            body={"models": [{"name": MODEL, "model": MODEL, "digest": DIGEST}]}
        )
    if method == "POST" and path == "/api/chat":
        assert payload is not None
        data = _user_data({"body": payload})
        output = {
            "decisions": [
                {"message_id": item["message_id"], "decision": "IRRELEVANT"}
                for item in data["messages"]
            ]
        }
        return FakeOllamaResponse(
            body={
                "model": MODEL,
                "message": {"role": "assistant", "content": json.dumps(output)},
                "done": True,
            }
        )
    return FakeOllamaResponse(status=404, body={"error": "not found"})


def _invalid_json_responder(
    method: str, path: str, payload: dict[str, Any] | None
) -> FakeOllamaResponse:
    del payload
    if method == "GET" and path == "/api/tags":
        return FakeOllamaResponse(
            body={"models": [{"name": MODEL, "model": MODEL, "digest": DIGEST}]}
        )
    if method == "POST" and path == "/api/chat":
        return FakeOllamaResponse(
            body={
                "model": MODEL,
                "message": {"role": "assistant", "content": "not json at all"},
                "done": True,
            }
        )
    return FakeOllamaResponse(status=404, body={"error": "not found"})


def _chats(upstream: FakeOllama) -> int:
    return sum(1 for item in upstream.requests if item["path"] == "/api/chat")


def test_realcheck_failed_calls_are_not_persisted_and_retry_on_resume(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tasks, negatives = _synthetic_files(tmp_path)
    state = tmp_path / "realcheck-retry-state.json"
    with FakeOllama(responder=_invalid_json_responder) as upstream:
        assert (
            run_realcheck(
                tasks=str(tasks),
                negatives=str(negatives),
                models=MODEL,
                state=str(state),
                env={"MODEL_SERVICE_OLLAMA_URL": upstream.url},
            )
            == 0
        )
        assert _chats(upstream) == 9
    capsys.readouterr()
    assert not state.exists()

    with FakeOllama(responder=_all_irrelevant_responder) as upstream:
        assert (
            run_realcheck(
                tasks=str(tasks),
                negatives=str(negatives),
                models=MODEL,
                state=str(state),
                env={"MODEL_SERVICE_OLLAMA_URL": upstream.url},
            )
            == 0
        )
        assert _chats(upstream) == 9
    capsys.readouterr()
    entries = json.loads(state.read_text(encoding="utf-8"))["entries"]
    assert len(entries) == 9
    assert all(entry["valid"] is True for entry in entries.values())


def test_realcheck_stale_failed_entries_are_recomputed_and_removed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tasks, negatives = _synthetic_files(tmp_path)
    state = tmp_path / "realcheck-stale-state.json"
    with FakeOllama(responder=_all_irrelevant_responder) as upstream:
        assert (
            run_realcheck(
                tasks=str(tasks),
                negatives=str(negatives),
                models=MODEL,
                state=str(state),
                env={"MODEL_SERVICE_OLLAMA_URL": upstream.url},
            )
            == 0
        )
    capsys.readouterr()

    def poison_failures() -> dict[str, Any]:
        saved = json.loads(state.read_text(encoding="utf-8"))
        for entry in saved["entries"].values():
            entry.clear()
            entry.update(
                {
                    "valid": False,
                    "latency_ms": 7,
                    "error": "schema",
                    "model_version": None,
                }
            )
        state.write_text(json.dumps(saved), encoding="utf-8")
        return saved

    poison_failures()
    with FakeOllama(responder=_all_irrelevant_responder) as upstream:
        assert (
            run_realcheck(
                tasks=str(tasks),
                negatives=str(negatives),
                models=MODEL,
                state=str(state),
                env={"MODEL_SERVICE_OLLAMA_URL": upstream.url},
            )
            == 0
        )
        assert _chats(upstream) == 9
    capsys.readouterr()
    repaired = json.loads(state.read_text(encoding="utf-8"))["entries"]
    assert len(repaired) == 9
    assert all(entry["valid"] is True for entry in repaired.values())

    poison_failures()
    with FakeOllama(responder=_invalid_json_responder) as upstream:
        assert (
            run_realcheck(
                tasks=str(tasks),
                negatives=str(negatives),
                models=MODEL,
                state=str(state),
                env={"MODEL_SERVICE_OLLAMA_URL": upstream.url},
            )
            == 0
        )
        assert _chats(upstream) == 9
    capsys.readouterr()
    # Dirty tracking must persist the removal of stale failure entries even
    # though every retried call failed again.
    assert json.loads(state.read_text(encoding="utf-8"))["entries"] == {}


def test_realcheck_proposal_failure_is_not_persisted_and_retries_on_resume(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    document = _canonical_document(
        dataset_id="proposal-retry",
        dataset_version="1",
        metadata={
            "vertical_name": "Operations",
            "categories": {"supply": {"description": None, "requires_context": False}},
            "roles": {"LEAD": {"description": None}},
            "relevance_labels": {"ACCEPT": True},
            "assignment_modes": {"DIRECT": "EXPLICIT"},
        },
        records=[
            {
                "id": "r1",
                "date": "2026-01-20",
                "sender": {"id": "P1", "role": "LEAD"},
                "content": "Please set up the synthetic stall",
                "annotations": {
                    "relevance": "ACCEPT",
                    "assignment_mode": "DIRECT",
                    "category": "supply",
                },
            }
        ],
    )
    dataset = write_canonical_dataset(document, tmp_path / "proposal-retry.json")
    state = tmp_path / "proposal-retry-state.json"

    def make_responder(*, fail_proposals: bool) -> Any:
        def responder(
            method: str, path: str, payload: dict[str, Any] | None
        ) -> FakeOllamaResponse:
            if method == "GET" and path == "/api/tags":
                return FakeOllamaResponse(
                    body={"models": [{"name": MODEL, "model": MODEL, "digest": DIGEST}]}
                )
            if method == "POST" and path == "/api/chat":
                assert payload is not None
                data = _user_data({"body": payload})
                if "candidate_messages" in data:
                    if fail_proposals:
                        return FakeOllamaResponse(status=503, body={"error": "upstream"})
                    primary = data["candidate_messages"][0]["message_id"]
                    output: dict[str, Any] = {"proposals": [_proposal_for(primary, data)]}
                else:
                    output = {
                        "decisions": [
                            {"message_id": item["message_id"], "decision": "RELEVANT"}
                            for item in data["messages"]
                        ]
                    }
                return FakeOllamaResponse(
                    body={
                        "model": MODEL,
                        "message": {"role": "assistant", "content": json.dumps(output)},
                        "done": True,
                    }
                )
            return FakeOllamaResponse(status=404, body={"error": "not found"})

        return responder

    with FakeOllama(responder=make_responder(fail_proposals=True)) as upstream:
        assert (
            run_realcheck(
                dataset=str(dataset),
                models=MODEL,
                state=str(state),
                env={"MODEL_SERVICE_OLLAMA_URL": upstream.url},
            )
            == 0
        )
        assert _chats(upstream) == 2
    capsys.readouterr()
    first = json.loads(state.read_text(encoding="utf-8"))["entries"]
    assert len(first) == 1
    assert all(entry["valid"] is True for entry in first.values())

    with FakeOllama(responder=make_responder(fail_proposals=False)) as upstream:
        assert (
            run_realcheck(
                dataset=str(dataset),
                models=MODEL,
                state=str(state),
                env={"MODEL_SERVICE_OLLAMA_URL": upstream.url},
            )
            == 0
        )
        assert [item["path"] for item in upstream.requests] == ["/api/tags", "/api/chat"]
    capsys.readouterr()
    second = json.loads(state.read_text(encoding="utf-8"))["entries"]
    assert len(second) == 2
    assert all(entry["valid"] is True for entry in second.values())
    assert any("proposals" in entry for entry in second.values())


def test_realcheck_cli_malformed_input_reports_file_and_line_and_exits_two(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    good = _write_text(
        tmp_path / "negatives_synthetic.md",
        "# Negatives\n" + _rec("09/01", "S02 (AH)", "ok"),
    )
    bad = _write_text(
        tmp_path / "tasks_synthetic.md",
        "# Tasks\n## EXPLICIT\n### cat\n"
        + _rec("10/01", "S01 (AH)", "okay")
        + "\n- broken line without separator\n",
    )
    state = tmp_path / "unused-state.json"
    code = main(
        [
            "realcheck",
            "--tasks",
            str(bad),
            "--negatives",
            str(good),
            "--dry-run",
            "--state",
            str(state),
        ]
    )
    assert code == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert f"{bad}:5" in captured.err
    assert "expected DATE" in captured.err
    assert "broken line" not in captured.err
    assert not state.exists()


def test_realcheck_validation_and_state_errors(tmp_path: Path) -> None:
    tasks, negatives = _synthetic_files(tmp_path)
    state = tmp_path / "state.json"
    with pytest.raises(ConfigError, match="models is required"):
        run_realcheck(tasks=str(tasks), negatives=str(negatives), env={})
    with pytest.raises(ConfigError, match="timeout-seconds"):
        run_realcheck(
            tasks=str(tasks),
            negatives=str(negatives),
            dry_run=True,
            timeout_seconds=0.0,
            env={},
        )
    with pytest.raises(ConfigError, match="timeout-seconds"):
        run_realcheck(
            tasks=str(tasks),
            negatives=str(negatives),
            dry_run=True,
            timeout_seconds=301.0,
            env={},
        )
    for window in (-1, 21):
        with pytest.raises(ConfigError, match="context-window"):
            run_realcheck(
                tasks=str(tasks),
                negatives=str(negatives),
                dry_run=True,
                context_window=window,
                env={},
            )
    repo_file = Path(__file__).resolve().parents[1] / "model_service" / "golden"
    with pytest.raises(ConfigError, match="outside the repository"):
        run_realcheck(
            tasks=str(repo_file / "01-english-explicit.json"),
            negatives=str(negatives),
            dry_run=True,
            env={},
        )
    state.write_text("{not valid json", encoding="utf-8")
    with pytest.raises(ConfigError, match="state file is unreadable"):
        run_realcheck(
            tasks=str(tasks),
            negatives=str(negatives),
            dry_run=True,
            state=str(state),
            env={},
        )
    state.write_text(json.dumps({"version": 1, "entries": {}}), encoding="utf-8")
    with pytest.raises(ConfigError, match="state file has an invalid shape"):
        run_realcheck(
            tasks=str(tasks),
            negatives=str(negatives),
            dry_run=True,
            state=str(state),
            env={},
        )
    for payload in (
        {"version": 1, "kind": "realcheck", "entries": {}},
        {"version": 2, "kind": "compare", "entries": {}},
        {"version": 2, "entries": {}},
    ):
        state.write_text(json.dumps(payload), encoding="utf-8")
        with pytest.raises(ConfigError, match="state file has an invalid shape"):
            run_realcheck(
                tasks=str(tasks),
                negatives=str(negatives),
                dry_run=True,
                state=str(state),
                env={},
            )


def test_realcheck_cli_accepts_models_list_in_dry_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tasks, negatives = _synthetic_files(tmp_path)
    state = tmp_path / "multi-model-state.json"
    code = main(
        [
            "realcheck",
            "--tasks",
            str(tasks),
            "--negatives",
            str(negatives),
            "--models",
            "gemma3:4b,qwen2.5:7b",
            "--dry-run",
            "--state",
            str(state),
        ]
    )
    assert code == 0
    output = capsys.readouterr().out
    assert "| gemma3:4b |" in output
    assert "| qwen2.5:7b |" in output
    saved = json.loads(state.read_text(encoding="utf-8"))
    assert len(saved["entries"]) >= 2


def _canonical_document(
    *,
    dataset_id: str,
    dataset_version: str,
    metadata: dict[str, Any],
    records: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "format": DATASET_FORMAT,
        "version": DATASET_FORMAT_VERSION,
        "dataset": {"id": dataset_id, "version": dataset_version},
        "metadata": metadata,
        "records": records,
    }


def test_pr_markdown_import_round_trip_to_canonical_dataset(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tasks, negatives = _synthetic_files(tmp_path)
    document = import_pr_markdown_dataset(
        tasks,
        negatives,
        dataset_id="pr-fixture",
        dataset_version="2026.12",
    )
    assert document["format"] == DATASET_FORMAT
    assert document["version"] == DATASET_FORMAT_VERSION
    assert document["dataset"] == {"id": "pr-fixture", "version": "2026.12"}
    metadata = document["metadata"]
    assert metadata["vertical_name"] == "PR"
    assert metadata["categories"]["context-dependent"]["requires_context"] is True
    assert metadata["categories"]["named-assignee"]["requires_context"] is False
    assert set(metadata["roles"]) == {"AH", "HEAD"}
    assert metadata["relevance_labels"] == {"RELEVANT": True, "IRRELEVANT": False}
    assert metadata["assignment_modes"] == {"EXPLICIT": "EXPLICIT", "OPEN": "OPEN"}

    canonical_path = write_canonical_dataset(document, tmp_path / "pr.canonical.json")
    canonical = load_canonical_dataset(canonical_path)
    legacy = load_real_dataset(tasks, negatives)
    assert canonical.dataset_id == "pr-fixture"
    assert canonical.dataset_version == "2026.12"
    assert canonical.identity == "pr-fixture@2026.12"
    assert canonical.vertical_name == "PR"
    assert len(canonical.digest) == 16
    canonical_fields = [
        (
            item.date,
            item.sender_id,
            item.sender_role,
            item.content,
            item.label,
            item.category,
            item.expected_relevant,
            item.expected_mode,
            item.context_required,
            item.source,
            item.line,
        )
        for item in canonical.records
    ]
    legacy_fields = [
        (
            item.date,
            item.sender_id,
            item.sender_role,
            item.content,
            item.label,
            item.category,
            item.expected_relevant,
            item.expected_mode,
            item.context_required,
            item.source,
            item.line,
        )
        for item in legacy.records
    ]
    assert canonical_fields == legacy_fields
    assert sum(1 for item in canonical.records if item.expected_relevant is True) == 7
    assert sum(1 for item in canonical.records if item.expected_relevant is False) == 3
    context_records = [item for item in canonical.records if item.context_required]
    assert [(item.category, item.label) for item in context_records] == [
        ("context-dependent", "EXPLICIT")
    ]

    state = tmp_path / "pr-canonical-state.json"
    code = main(
        [
            "realcheck",
            "--dataset",
            str(canonical_path),
            "--dry-run",
            "--state",
            str(state),
        ]
    )
    assert code == 0
    output = capsys.readouterr().out
    assert "Dataset ID: pr-fixture" in output
    assert "Dataset version: 2026.12" in output
    assert "Vertical: PR" in output
    assert "Dataset identity: `pr-fixture@2026.12`" in output
    assert "Isolated scope: 9 records (6 positive, 3 negative, 0 unknown relevance)" in output
    assert "Contextual scope: 1 records; recovered: 0; inline: 0; context-required" in output
    assert (
        "| fake | fake-1 | prompt-v2 | 9 | 9 | 0 | 5 | 2 | 1 | 1 | 77.8% | 83.3% | 83.3% | 83.3% |"
    ) in output
    assert '"version":"2026.12"' not in state.read_text(encoding="utf-8")


def test_canonical_non_pr_dataset_metadata_drives_metrics_and_unknown_is_excluded(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    document = _canonical_document(
        dataset_id="campus-ops-eval",
        dataset_version="7",
        metadata={
            "vertical_name": "Operations",
            "categories": {
                "setup-crew": {
                    "description": "Stage setup",
                    "requires_context": False,
                },
                "help-desk": {"description": "Help desk staffing"},
                "social": {"description": "Social chatter"},
            },
            "roles": {
                "LEAD": {"description": "Team lead"},
                "VOLUNTEER": {"description": "Volunteer"},
            },
            "relevance_labels": {"ACCEPT": True, "REJECT": False},
            "assignment_modes": {
                "DIRECT": "EXPLICIT",
                "ANYONE": "OPEN",
                "NONE_MAPPED": None,
            },
        },
        records=[
            {
                "id": "ops-1",
                "date": "2026-01-20",
                "sender": {"id": "P1", "role": "LEAD"},
                "content": "Mira please set up the synthetic stage",
                "annotations": {
                    "relevance": "ACCEPT",
                    "assignment_mode": "DIRECT",
                    "category": "setup-crew",
                    "label": "ops",
                },
                "source": {"file": "ops.json", "line": 1},
            },
            {
                "id": "ops-2",
                "date": "2026-01-20",
                "sender": {"id": "P2", "role": "VOLUNTEER"},
                "content": "Need 2 volunteers for the synthetic help desk",
                "annotations": {
                    "relevance": "ACCEPT",
                    "assignment_mode": "ANYONE",
                    "category": "help-desk",
                    "label": "ops",
                },
                "source": {"file": "ops.json", "line": 2},
            },
            {
                "id": "ops-3",
                "date": "2026-01-20",
                "sender": {"id": "P3", "role": "LEAD"},
                "content": "Good morning team",
                "annotations": {
                    "relevance": "REJECT",
                    "assignment_mode": None,
                    "category": "social",
                    "label": "ops",
                },
                "source": {"file": "ops.json", "line": 3},
            },
            {
                "id": "ops-4",
                "date": "2026-01-20",
                "sender": {"id": "P1", "role": "LEAD"},
                "content": "Mira please check the synthetic gate",
                "annotations": {
                    "relevance": None,
                    "assignment_mode": "DIRECT",
                    "category": "setup-crew",
                    "label": "ops",
                },
                "source": {"file": "ops.json", "line": 4},
            },
            {
                "id": "ops-5",
                "date": "2026-01-20",
                "sender": {"id": "P2", "role": "VOLUNTEER"},
                "content": "ok",
                "annotations": {
                    "relevance": "REJECT",
                    "assignment_mode": "NONE_MAPPED",
                    "category": "social",
                    "label": "ops",
                },
                "source": {"file": "ops.json", "line": 5},
            },
        ],
    )
    path = write_canonical_dataset(document, tmp_path / "ops.canonical.json")
    loaded = load_canonical_dataset(path)
    assert loaded.dataset_id == "campus-ops-eval"
    assert loaded.dataset_version == "7"
    assert loaded.vertical_name == "Operations"
    assert loaded.records[0].expected_relevant is True
    assert loaded.records[0].expected_mode == "EXPLICIT"
    assert loaded.records[1].expected_mode == "OPEN"
    assert loaded.records[2].expected_relevant is False
    assert loaded.records[3].expected_relevant is None
    assert loaded.records[3].expected_mode == "EXPLICIT"
    assert loaded.records[4].expected_mode is None
    assert all(item.context_required is False for item in loaded.records)

    state = tmp_path / "ops-state.json"
    code = main(
        [
            "realcheck",
            "--dataset",
            str(path),
            "--dry-run",
            "--state",
            str(state),
        ]
    )
    assert code == 0
    output = capsys.readouterr().out
    assert "Dataset ID: campus-ops-eval" in output
    assert "Dataset version: 7" in output
    assert "Vertical: Operations" in output
    assert "Records: 5 total (2 positive, 2 negative, 1 unknown relevance)" in output
    assert "Isolated scope: 5 records (2 positive, 2 negative, 1 unknown relevance)" in output
    # Unknown relevance is excluded: ops-4 was predicted RELEVANT but would add no FP.
    assert (
        "| fake | fake-1 | prompt-v2 | 5 | 5 | 0 | 2 | 2 | 0 | 0 | "
        "100.0% | 100.0% | 100.0% | 100.0% |"
    ) in output
    assert "| ops | setup-crew |" in output
    assert "| ops | help-desk |" in output
    assert "| LEAD |" in output and "| VOLUNTEER |" in output
    # Metadata maps DIRECT/ANYONE to the model's EXPLICIT/OPEN modes.
    assert "| fake | 2 | 2 | 2 | 0 | 100.0% | 2 | 100.0% | 100.0% |" in output


def test_canonical_context_requirement_is_metadata_driven_and_inline_context_is_used(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    document = _canonical_document(
        dataset_id="ops-context-eval",
        dataset_version="3",
        metadata={
            "vertical_name": "Operations",
            "categories": {
                "field-briefing": {
                    "description": "Needs surrounding field context",
                    "requires_context": True,
                },
                # The category name from the PR dataset is not special unless metadata
                # explicitly marks it as requiring context.
                "context-dependent": {
                    "description": "PR-style name deliberately marked non-contextual",
                    "requires_context": False,
                },
                "supply": {"description": "Supply notes"},
            },
            "roles": {
                "LEAD": {"description": "Team lead"},
                "VOLUNTEER": {"description": "Volunteer"},
            },
            "relevance_labels": {"ACCEPT": True, "REJECT": False},
            "assignment_modes": {"DIRECT": "EXPLICIT", "ANYONE": "OPEN"},
        },
        records=[
            {
                "id": "ctx-inline",
                "date": "2026-01-20",
                "sender": {"id": "P1", "role": "LEAD"},
                "content": "Mira please bring the synthetic cones",
                "annotations": {
                    "relevance": "ACCEPT",
                    "assignment_mode": "DIRECT",
                    "category": "field-briefing",
                    "label": "operations",
                },
                "source": {"file": "ops-canonical.json", "line": 1},
                "context": {
                    "messages": [
                        {
                            "sender": {"id": "P2", "role": "VOLUNTEER"},
                            "timestamp": "2026-01-20, 09:00",
                            "content": "Synthetic field setup",
                            "target": False,
                        },
                        {
                            "sender": {"id": "P1", "role": "LEAD"},
                            "timestamp": "2026-01-20, 09:01",
                            "content": "Mira please bring the synthetic cones",
                            "target": True,
                        },
                        {
                            "sender": {"id": "P3", "role": "LEAD"},
                            "timestamp": "2026-01-20, 09:02",
                            "content": "Synthetic acknowledgement",
                            "target": False,
                        },
                    ]
                },
            },
            {
                "id": "ctx-unrecovered",
                "date": "2026-01-20",
                "sender": {"id": "P2", "role": "VOLUNTEER"},
                "content": "Need 1 volunteer for the synthetic gate",
                "annotations": {
                    "relevance": "ACCEPT",
                    "assignment_mode": "ANYONE",
                    "category": "field-briefing",
                    "label": "operations",
                },
                "source": {"file": "ops-canonical.json", "line": 2},
            },
            {
                "id": "named-context-dependent",
                "date": "2026-01-20",
                "sender": {"id": "P1", "role": "LEAD"},
                "content": "Mira please check the synthetic desk",
                "annotations": {
                    "relevance": "ACCEPT",
                    "assignment_mode": "DIRECT",
                    "category": "context-dependent",
                    "label": "operations",
                },
                "source": {"file": "ops-canonical.json", "line": 3},
            },
            {
                "id": "unknown-rec",
                "date": "2026-01-20",
                "sender": {"id": "P2", "role": "VOLUNTEER"},
                "content": "ok",
                "annotations": {
                    "relevance": None,
                    "assignment_mode": None,
                    "category": "supply",
                    "label": "operations",
                },
                "source": {"file": "ops-canonical.json", "line": 4},
            },
        ],
    )
    path = write_canonical_dataset(document, tmp_path / "ops-canonical.json")
    loaded = load_canonical_dataset(path)
    assert [item.context_required for item in loaded.records] == [True, True, False, False]
    assert loaded.records[0].context is not None
    assert [item.is_target for item in loaded.records[0].context] == [False, True, False]

    state = tmp_path / "ops-context-state.json"
    code = main(
        [
            "realcheck",
            "--dataset",
            str(path),
            "--dry-run",
            "--state",
            str(state),
        ]
    )
    assert code == 0
    output = capsys.readouterr().out
    assert "Vertical: Operations" in output
    assert "Isolated scope: 2 records (1 positive, 0 negative, 1 unknown relevance)" in output
    assert (
        "Contextual scope: 2 records; recovered: 1; inline: 1; context-required (unrecovered): 1"
    ) in output
    assert "Used canonical inline context from the dataset for 1 record(s)" in output
    assert "ops-canonical.json:2" in output
    assert "| operations | context-dependent |" in output
    assert "| fake | fake-1 | 1 | 1 | 0 | 1 | 0 | 0 | 0 | 100.0% |" in output

    def responder(method: str, path_: str, payload: dict[str, Any] | None) -> FakeOllamaResponse:
        if method == "GET" and path_ == "/api/tags":
            return FakeOllamaResponse(
                body={"models": [{"name": MODEL, "model": MODEL, "digest": DIGEST}]}
            )
        if method == "POST" and path_ == "/api/chat":
            assert payload is not None
            data = _user_data({"body": payload})
            assert "candidate_messages" not in data
            decisions = [
                {"message_id": item["message_id"], "decision": "IRRELEVANT"}
                for item in data["messages"]
            ]
            return FakeOllamaResponse(
                body={
                    "model": MODEL,
                    "message": {
                        "role": "assistant",
                        "content": json.dumps({"decisions": decisions}),
                    },
                    "done": True,
                }
            )
        return FakeOllamaResponse(status=404, body={"error": "not found"})

    model_state = tmp_path / "ops-context-model-state.json"
    with FakeOllama(responder=responder) as upstream:
        assert (
            run_realcheck(
                dataset=str(path),
                models=MODEL,
                state=str(model_state),
                env={"MODEL_SERVICE_OLLAMA_URL": upstream.url},
            )
            == 0
        )
        requests = list(upstream.requests)
    capsys.readouterr()
    chats = [item for item in requests if item["path"] == "/api/chat"]
    assert len(chats) == 3
    payloads = [_user_data(item) for item in chats]
    assert all(data["vertical_name"] == "Operations" for data in payloads)
    contextual_payload = next(data for data in payloads if data["group_handle"] == "real-context")
    assert [item["message_id"] for item in contextual_payload["messages"]] == [1, 2, 3]
    assert [item["sender_name"] for item in contextual_payload["messages"]] == [
        "Context Speaker 1",
        "P1 (LEAD)",
        "Context Speaker 2",
    ]
    assert [item["event_timestamp"] for item in contextual_payload["messages"]] == [
        "2026-01-20, 09:00",
        "2026-01-20, 09:01",
        "2026-01-20, 09:02",
    ]


def test_canonical_dataset_versions_have_distinct_identity_and_cached_state(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def document(version: str) -> dict[str, Any]:
        return _canonical_document(
            dataset_id="versioned-eval",
            dataset_version=version,
            metadata={
                "vertical_name": "Operations",
                "categories": {},
                "roles": {},
                "relevance_labels": {"REJECT": False},
                "assignment_modes": {},
            },
            records=[
                {
                    "id": "r1",
                    "date": "2026-01-20",
                    "sender": {"id": "P1"},
                    "content": "ok",
                    "annotations": {"relevance": "REJECT"},
                }
            ],
        )

    path = write_canonical_dataset(document("1"), tmp_path / "versioned.json")
    state = tmp_path / "versioned-state.json"

    def responder(method: str, path_: str, payload: dict[str, Any] | None) -> FakeOllamaResponse:
        if method == "GET" and path_ == "/api/tags":
            return FakeOllamaResponse(
                body={"models": [{"name": MODEL, "model": MODEL, "digest": DIGEST}]}
            )
        if method == "POST" and path_ == "/api/chat":
            assert payload is not None
            data = _user_data({"body": payload})
            decisions = [
                {"message_id": item["message_id"], "decision": "IRRELEVANT"}
                for item in data["messages"]
            ]
            return FakeOllamaResponse(
                body={
                    "model": MODEL,
                    "message": {
                        "role": "assistant",
                        "content": json.dumps({"decisions": decisions}),
                    },
                    "done": True,
                }
            )
        return FakeOllamaResponse(status=404, body={"error": "not found"})

    with FakeOllama(responder=responder) as upstream:
        assert (
            run_realcheck(
                dataset=str(path),
                models=MODEL,
                state=str(state),
                env={"MODEL_SERVICE_OLLAMA_URL": upstream.url},
            )
            == 0
        )
        first_chats = [item for item in upstream.requests if item["path"] == "/api/chat"]
    assert len(first_chats) == 1
    output_v1 = capsys.readouterr().out
    assert "Dataset identity: `versioned-eval@1`" in output_v1
    assert len(json.loads(state.read_text(encoding="utf-8"))["entries"]) == 1

    write_canonical_dataset(document("2"), path)
    with FakeOllama(responder=responder) as upstream:
        assert (
            run_realcheck(
                dataset=str(path),
                models=MODEL,
                state=str(state),
                env={"MODEL_SERVICE_OLLAMA_URL": upstream.url},
            )
            == 0
        )
        second_chats = [item for item in upstream.requests if item["path"] == "/api/chat"]
    assert len(second_chats) == 1
    output_v2 = capsys.readouterr().out
    assert "Dataset version: 2" in output_v2
    assert "Dataset identity: `versioned-eval@2`" in output_v2
    assert len(json.loads(state.read_text(encoding="utf-8"))["entries"]) == 2

    def tags_only(
        method: str, path_: str, payload: dict[str, Any] | None
    ) -> FakeOllamaResponse:
        if method == "GET" and path_ == "/api/tags":
            return FakeOllamaResponse(
                body={"models": [{"name": MODEL, "model": MODEL, "digest": DIGEST}]}
            )
        raise AssertionError(f"unexpected model request: {method} {path_}")

    with FakeOllama(responder=tags_only) as upstream:
        assert (
            run_realcheck(
                dataset=str(path),
                models=MODEL,
                state=str(state),
                env={"MODEL_SERVICE_OLLAMA_URL": upstream.url},
            )
            == 0
        )
        assert [item["path"] for item in upstream.requests] == ["/api/tags"]
    capsys.readouterr()
    assert len(json.loads(state.read_text(encoding="utf-8"))["entries"]) == 2


def test_canonical_dataset_loader_rejects_unsupported_schema_and_unknown_annotations(
    tmp_path: Path,
) -> None:
    base = _canonical_document(
        dataset_id="validation-eval",
        dataset_version="1",
        metadata={
            "vertical_name": "Operations",
            "categories": {"supply": {"requires_context": False}},
            "roles": {"LEAD": {"description": "Lead"}},
            "relevance_labels": {"ACCEPT": True},
            "assignment_modes": {"DIRECT": "EXPLICIT"},
        },
        records=[
            {
                "id": "r1",
                "date": "2026-01-20",
                "sender": {"id": "P1", "role": "LEAD"},
                "content": "Synthetic message",
                "annotations": {
                    "relevance": "ACCEPT",
                    "assignment_mode": "DIRECT",
                    "category": "supply",
                },
            }
        ],
    )
    path = write_canonical_dataset(base, tmp_path / "valid.json")
    assert load_canonical_dataset(path).records[0].expected_relevant is True

    for mutate, message in (
        (lambda doc: doc.update(version=2), "unsupported dataset format version"),
        (lambda doc: doc.update(format="other"), "dataset format must be"),
        (
            lambda doc: doc["records"][0]["annotations"].update(relevance="MAYBE"),
            "metadata.relevance_labels",
        ),
        (
            lambda doc: doc["records"][0]["annotations"].update(assignment_mode="MAYBE"),
            "metadata.assignment_modes",
        ),
        (
            lambda doc: doc["records"][0]["annotations"].update(category="missing"),
            "metadata.categories",
        ),
        (
            lambda doc: doc["records"][0]["sender"].update(role="MISSING"),
            "metadata.roles",
        ),
    ):
        bad = json.loads(json.dumps(base))
        mutate(bad)
        bad_path = tmp_path / "bad.json"
        bad_path.write_text(json.dumps(bad), encoding="utf-8")
        with pytest.raises(DatasetError, match=message):
            load_canonical_dataset(bad_path)


def test_realcheck_checkpoints_once_per_completed_case(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import model_service.realcheck as realcheck_module

    tasks, negatives = _synthetic_files(tmp_path)
    export = _synthetic_export(tmp_path)
    state = tmp_path / "batched-state.json"
    real_save = realcheck_module._save_state
    sizes: list[int] = []

    def counted_save(path: Path, entries: Any) -> None:
        sizes.append(len(entries))
        real_save(path, entries)

    monkeypatch.setattr(realcheck_module, "_save_state", counted_save)
    assert (
        run_realcheck(
            tasks=str(tasks),
            negatives=str(negatives),
            dry_run=True,
            state=str(state),
            whatsapp_export=str(export),
            context_window=1,
            env={},
        )
        == 0
    )
    capsys.readouterr()
    # 10 records = 10 cases; 17 stage entries. One atomic write per completed
    # case, not one per stage call (which would rewrite the file 17 times).
    assert sizes[-1] == 17
    assert len(sizes) == 10
    assert sizes == sorted(set(sizes))

    sizes.clear()
    assert (
        run_realcheck(
            tasks=str(tasks),
            negatives=str(negatives),
            dry_run=True,
            state=str(state),
            whatsapp_export=str(export),
            context_window=1,
            env={},
        )
        == 0
    )
    capsys.readouterr()
    # A fully cached resume changes nothing and writes nothing.
    assert sizes == []
