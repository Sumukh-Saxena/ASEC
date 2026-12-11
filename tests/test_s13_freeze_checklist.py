"""Contract checks for the owner-run S13 release-freeze checklist."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKLIST = ROOT / "docs" / "FREEZE_CHECKLIST.md"


def _text() -> str:
    return CHECKLIST.read_text(encoding="utf-8")


def test_checklist_covers_final_owner_signed_apk_and_exact_second_phone_dry_run() -> None:
    checklist = _text().lower()
    for required in (
        "owner-signed",
        "apksigner verify --print-certs",
        "version code",
        "sha-256",
        "same apk",
        "second android phone",
        "dry run",
    ):
        assert required in checklist


def test_checklist_requires_disposable_backup_restore_and_protects_live_data() -> None:
    checklist = _text().lower()
    for required in (
        "backup",
        "restore",
        "disposable",
        "new path",
        "never restore over the live database",
        "all database-using processes stopped",
    ):
        assert required in checklist


def test_checklist_covers_production_endpoint_and_credential_integrity() -> None:
    checklist = _text().lower()
    for required in (
        "production hostname",
        "https certificate",
        "/readyz",
        "firebase",
        "discord",
        "remain untouched",
        "never read, print, or copy credential values",
    ):
        assert required in checklist


def test_checklist_states_the_api_backward_compatibility_rule() -> None:
    checklist = _text().lower()
    for required in (
        "backend changes are additive",
        "field names",
        "types",
        "meanings",
        "tolerates unknown additional fields",
    ):
        assert required in checklist


def test_checklist_has_real_contact_slots_evidence_and_pending_statuses() -> None:
    checklist = _text().lower()
    for required in (
        "primary contact name",
        "backup contact name",
        "who to call",
        "responsible person",
        "evidence",
        "date",
        "pass",
        "fail",
        "pending",
        "owner must fill",
    ):
        assert required in checklist


def test_checklist_does_not_claim_owner_or_unverified_s12_checks_passed() -> None:
    checklist = _text().lower()
    assert "owner-run checks are pending" in checklist
    assert "systemd validation: pending" in checklist
    assert "caddy validation: pending" in checklist
    assert "gitleaks historical scan: pending" in checklist
    assert "backend full-suite gate: pending" in checklist
