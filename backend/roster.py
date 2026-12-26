"""Validated roster loader (C10; FR-ROS-01/02/03, FR-AUT-05, NFR-SEC-03/06).

The roster is loaded by script before the festival (FR-ROS-01, O12-4); there is
no roster API. A wrong role grants wrong authority, a wrong Discord id sends a
sign-in code to the wrong person, and a broken reporting line breaks hierarchy
visibility. This module therefore validates the whole file first, reports every
problem by CSV row number and issue code, and writes nothing unless every row
is valid.

Two boundaries are deliberate:

* Validation messages carry a row number and a code only. They never contain a
  roll number, name, phone, Discord id or any other roster value, so a failed
  load is safe to paste into an issue.
* The load runs in one transaction and refuses a non-empty ``person`` table.
  The MVP loads the roster once into a fresh database; a roster change before
  the festival means using the supported volunteer membership workflow;
  bulk leader imports initialize an edition (see ``docs/DATABASE.md``).

The fake-roster builder is here too so ``seed-fake`` uses the same parser,
validator and insert path as a real load. Fake Discord ids carry the
``fake-`` prefix; the console OTP sender refuses anything else.
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
import sqlite3
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from backend.db.connection import connect, transaction
from backend.db.migrations import apply_migrations

#: The exact header, in order. A missing or extra column is ``BAD_HEADER``.
ROSTER_COLUMNS = (
    "roll_number",
    "name",
    "discord_user_id",
    "phone",
    "role",
    "reports_to_roll_number",
    "verticals",
    "active",
)

#: Roster roles accepted by migration 0031's person CHECK.
VALID_ROLES = ("Admin", "Head", "AH", "Volunteer", "FC", "FCO")

#: The marker that makes a Discord id obviously fake (seed-fake only).
FAKE_DISCORD_PREFIX = "fake-"

#: The explicit per-row CLI override for an Excel-rounded Discord id.
ALLOW_ROUNDED_DISCORD_ID_FLAG = "--allow-rounded-discord-id"

#: Stable category and audit constants for ``roster-correct`` (migration 0037).
CORRECTION_CATEGORY = "UPDATE_DISCORD_USER_ID"
CORRECTION_ACTOR_CLI = "cli"
CORRECTION_DISCORD_ID_MASK = "[DISCORD_ID]"
CORRECTION_NO_DISCORD_ID_MASK = "[NO_DISCORD_ID]"

CORRECTION_UNKNOWN_ROLL = "UNKNOWN_ROLL_NUMBER"
CORRECTION_AMBIGUOUS_ROLL = "AMBIGUOUS_ROLL_NUMBER"
CORRECTION_INVALID_REASON = "INVALID_REASON"
CORRECTION_INVALID_ACTOR = "INVALID_ACTOR"
CORRECTION_INVALID_TIMESTAMP = "INVALID_TIMESTAMP"
CORRECTION_BAD_DISCORD_ID = "BAD_DISCORD_ID"
CORRECTION_ROUNDED_DISCORD_ID = "DISCORD_ID_ROUNDED"
CORRECTION_DUPLICATE_DISCORD_ID = "DUPLICATE_DISCORD"
CORRECTION_SAME_DISCORD_ID = "SAME_DISCORD_ID"

#: Roles that require at least one vertical, and roles that allow none.
VERTICAL_REQUIRED_ROLES = frozenset({"Head", "AH", "Volunteer"})
VERTICAL_FORBIDDEN_ROLES = frozenset({"FC", "FCO"})

#: Roles that cannot have a manager (also reported for any named manager).
NO_MANAGER_ROLES = frozenset({"Admin", "Head", "FC", "FCO"})

#: Roles allowed to belong to more than one vertical (OD-F-1, FR-ROS-06).
MULTI_VERTICAL_ROLES = frozenset({"AH", "Volunteer"})

#: Allowed manager role for the roles that have a role-chain rule (OD-F-1).
REQUIRED_MANAGER_ROLE = {
    "Volunteer": "AH",
    "AH": "Head",
}
MANDATORY_MANAGER_ROLES = frozenset({"Volunteer", "AH"})

_ROLE_BY_CASEFOLD = {role.casefold(): role for role in VALID_ROLES}

#: The repository root (``backend/roster.py`` -> ``backend`` -> repo root). A
#: real roster and the database that receives it never live in source control.
_REPOSITORY_ROOT = Path(__file__).resolve().parent.parent

#: A real Discord snowflake is 17-20 digits today; the seed's ``fake-`` ids are
#: the only exception and only when ``allow_fake_ids`` is set.
MIN_DISCORD_ID_LENGTH = 17
MAX_DISCORD_ID_LENGTH = 20

#: Phone numbers are not tied to one country by the SRS, so only a plausible
#: digit count and punctuation set are checked. E.164 caps a number at 15
#: digits; 7 is the shortest plausible national number.
MIN_PHONE_DIGITS = 7
MAX_PHONE_DIGITS = 15
_PHONE_PUNCTUATION = frozenset("+-() .")
#: Spreadsheet numeric forms Excel produces when a phone/ID cell was not text.
_SCIENTIFIC_NUMBER = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)[eE][+-]?\d+$")
_DECIMAL_NUMBER = re.compile(r"^[+-]?\d+\.\d+$")

#: The fake verticals ``seed-fake`` creates before loading its roster.
FAKE_VERTICALS: tuple[tuple[int, str], ...] = (
    (1, "PR"),
    (2, "ATS"),
    (3, "Security"),
)

DEFAULT_FAKE_PEOPLE = 24
MIN_FAKE_PEOPLE = 7

#: Verticals for the complete synthetic "full-fest" testing scenario. The first
#: three match the legacy fake roster; the fourth adds a second vertical for a
#: multi-vertical assignment.
FULL_FEST_VERTICALS: tuple[tuple[int, str], ...] = (
    (1, "PR"),
    (2, "ATS"),
    (3, "Security"),
    (4, "Logistics"),
)


class RosterError(Exception):
    """The roster cannot be read, validated or applied.

    Messages are safe to print: they name a file, a database or a rule, never a
    roster value.
    """


class PersonCorrectionError(Exception):
    """A Discord-id correction was refused.

    The string form is a stable code only: it never carries the roll number,
    old or new Discord id, reason or any database detail.
    """

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class PersonCorrectionResult:
    """Counts-only outcome of a dry-run or committed correction.

    For a dry run, ``updated`` is 0 and the revocation counts are the rows that
    would be affected. No roster value is part of this result.
    """

    committed: bool
    category: str
    updated: int
    sessions_revoked: int
    challenges_consumed: int
    override_used: bool


@dataclass(frozen=True)
class RosterIssue:
    """One validation problem: a CSV line number and a stable code."""

    row: int
    code: str


@dataclass(frozen=True)
class RosterRow:
    """One structurally parsed CSV row (may still carry validation issues)."""

    line: int
    roll_number: str
    name: str
    discord_user_id: str
    phone: str
    role: str
    reports_to_roll_number: str | None
    vertical_ids: tuple[int, ...]
    active: bool


@dataclass(frozen=True)
class RosterPreview:
    """Counts only: no roster value is part of a preview."""

    role_counts: tuple[tuple[str, int], ...]
    vertical_counts: tuple[tuple[int, int], ...]
    role_pairs: tuple[tuple[str, str, int], ...]
    without_manager: int
    max_depth: int
    issue_counts: tuple[tuple[str, int], ...]


@dataclass(frozen=True)
class RosterOverride:
    """One validated, audited per-row override: a CSV line and issue code only."""

    row: int
    code: str


@dataclass(frozen=True)
class RosterReport:
    """The parsed rows and every issue found in one pass."""

    rows: tuple[RosterRow, ...]
    issues: tuple[RosterIssue, ...]
    overrides: tuple[RosterOverride, ...] = ()

    @property
    def ok(self) -> bool:
        return not self.issues

    @property
    def preview(self) -> RosterPreview:
        role_counts = Counter(row.role for row in self.rows if row.role)
        vertical_counts = Counter(
            vertical_id
            for row in self.rows
            for vertical_id in row.vertical_ids
        )
        issue_counts = Counter(issue.code for issue in self.issues)
        by_roll: dict[str, RosterRow] = {}
        for row in self.rows:
            by_roll.setdefault(row.roll_number.casefold(), row)
        pair_counts = Counter(
            (
                by_roll[manager_key].role,
                row.role,
            )
            for row in self.rows
            for manager_key in _manager_keys(row.reports_to_roll_number)
            if manager_key in by_roll
        )
        return RosterPreview(
            role_counts=tuple(
                (role, role_counts[role])
                for role in VALID_ROLES
                if role_counts[role]
            ),
            vertical_counts=tuple(sorted(vertical_counts.items())),
            role_pairs=tuple(
                (manager_role, report_role, count)
                for (manager_role, report_role), count
                in sorted(pair_counts.items())
            ),
            without_manager=sum(
                1
                for row in self.rows
                if row.reports_to_roll_number is None
            ),
            max_depth=_max_depth(self.rows),
            issue_counts=tuple(sorted(issue_counts.items())),
        )


def validate_roster(
    path: str | Path,
    *,
    known_vertical_ids: frozenset[int] | None = None,
    allow_fake_ids: bool = False,
    allow_rounded_discord_id_rows: frozenset[int] = frozenset(),
    allow_missing_discord: bool = False,
    allow_missing_phone: bool = False,
) -> RosterReport:
    """Read and validate one CSV; never writes and never returns partial rows.

    ``known_vertical_ids`` is ``None`` when no database is available (the
    ``roster-check`` preview without ``--db``); the vertical id is then checked
    for form only. ``allow_fake_ids`` is set only by ``seed-fake``. The
    ``allow_missing_*`` options are used only by the synthetic full-fest
    testing scenario to represent unlinked Discord identities and a volunteer
    who still needs phone onboarding; normal roster validation keeps requiring
    both fields.
    """
    try:
        with Path(path).open("r", encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.reader(handle))
    except OSError as error:
        raise RosterError("the file could not be read") from error
    return _validate_rows(
        rows,
        known_vertical_ids=known_vertical_ids,
        allow_fake_ids=allow_fake_ids,
        allow_rounded_discord_id_rows=allow_rounded_discord_id_rows,
        allow_missing_discord=allow_missing_discord,
        allow_missing_phone=allow_missing_phone,
    )


def validate_roster_text(
    text: str,
    *,
    known_vertical_ids: frozenset[int] | None = None,
    allow_fake_ids: bool = False,
    allow_rounded_discord_id_rows: frozenset[int] = frozenset(),
    allow_missing_discord: bool = False,
    allow_missing_phone: bool = False,
) -> RosterReport:
    """Validate CSV text through the same path as :func:`validate_roster`."""
    return _validate_rows(
        list(csv.reader(io.StringIO(text))),
        known_vertical_ids=known_vertical_ids,
        allow_fake_ids=allow_fake_ids,
        allow_rounded_discord_id_rows=allow_rounded_discord_id_rows,
        allow_missing_discord=allow_missing_discord,
        allow_missing_phone=allow_missing_phone,
    )


def _validate_rows(
    rows: list[list[str]],
    *,
    known_vertical_ids: frozenset[int] | None,
    allow_fake_ids: bool,
    allow_rounded_discord_id_rows: frozenset[int],
    allow_missing_discord: bool = False,
    allow_missing_phone: bool = False,
) -> RosterReport:
    if not rows:
        return RosterReport(rows=(), issues=(RosterIssue(1, "BAD_HEADER"),))
    header = tuple(cell.strip() for cell in rows[0])
    if header != ROSTER_COLUMNS:
        return RosterReport(rows=(), issues=(RosterIssue(1, "BAD_HEADER"),))

    issues: list[RosterIssue] = []
    parsed: list[RosterRow] = []
    overrides: list[RosterOverride] = []
    seen_roll: set[str] = set()
    seen_phone: set[str] = set()
    seen_discord: set[str] = set()

    for offset, cells in enumerate(rows[1:], start=2):
        if len(cells) != len(ROSTER_COLUMNS):
            issues.append(RosterIssue(offset, "BAD_COLUMNS"))
            continue
        row = _parse_row(
            cells,
            offset,
            issues,
            overrides,
            known_vertical_ids=known_vertical_ids,
            allow_fake_ids=allow_fake_ids,
            allow_rounded_discord_id_rows=allow_rounded_discord_id_rows,
            seen_roll=seen_roll,
            seen_phone=seen_phone,
            seen_discord=seen_discord,
            allow_missing_discord=allow_missing_discord,
            allow_missing_phone=allow_missing_phone,
        )
        if row is not None:
            parsed.append(row)

    _check_managers(parsed, issues)
    return RosterReport(
        rows=tuple(parsed), issues=tuple(issues), overrides=tuple(overrides)
    )


def _parse_row(
    cells: list[str],
    line: int,
    issues: list[RosterIssue],
    overrides: list[RosterOverride],
    *,
    known_vertical_ids: frozenset[int] | None,
    allow_fake_ids: bool,
    allow_rounded_discord_id_rows: frozenset[int],
    seen_roll: set[str],
    seen_phone: set[str],
    seen_discord: set[str],
    allow_missing_discord: bool = False,
    allow_missing_phone: bool = False,
) -> RosterRow | None:
    roll_number = cells[0].strip()
    name = cells[1].strip()
    discord_user_id = cells[2].strip()
    phone = cells[3].strip()
    raw_role = cells[4].strip()
    manager = cells[5].strip()
    raw_verticals = cells[6].strip()
    raw_active = cells[7].strip()

    if (
        not roll_number
        or not name
        or not raw_role
        or (not phone and not allow_missing_phone)
    ):
        issues.append(RosterIssue(line, "EMPTY_FIELD"))
    elif not is_valid_roll_number(roll_number):
        issues.append(RosterIssue(line, "BAD_ROLL_NUMBER"))

    role = _ROLE_BY_CASEFOLD.get(raw_role.casefold())
    if raw_role and role is None:
        issues.append(RosterIssue(line, "BAD_ROLE"))
    if role in NO_MANAGER_ROLES and manager:
        issues.append(RosterIssue(line, "ROLE_CANNOT_HAVE_MANAGER"))

    if raw_active in ("0", "1"):
        active = raw_active == "1"
    else:
        active = False
        issues.append(RosterIssue(line, "BAD_ACTIVE"))

    if discord_user_id == "":
        if not allow_missing_discord:
            issues.append(RosterIssue(line, "MISSING_DISCORD"))
    elif not _valid_discord_id(discord_user_id, allow_fake_ids=allow_fake_ids):
        issues.append(RosterIssue(line, "BAD_DISCORD_ID"))
    elif _looks_excel_rounded_discord_id(discord_user_id):
        if line in allow_rounded_discord_id_rows:
            overrides.append(RosterOverride(line, "DISCORD_ID_ROUNDED"))
        else:
            issues.append(RosterIssue(line, "DISCORD_ID_ROUNDED"))

    normalized_phone = phone
    if phone:
        if _phone_not_text(phone):
            issues.append(RosterIssue(line, "PHONE_NOT_TEXT"))
        elif not _valid_phone(phone):
            issues.append(RosterIssue(line, "BAD_PHONE"))
        else:
            normalized_phone = normalize_phone_e164(phone)

    vertical_ids, vertical_bad = _parse_verticals(raw_verticals)
    if vertical_bad or (
        known_vertical_ids is not None
        and any(
            vertical_id not in known_vertical_ids
            for vertical_id in vertical_ids
        )
    ):
        issues.append(RosterIssue(line, "BAD_VERTICAL"))
    if (
        role in VERTICAL_REQUIRED_ROLES
        and not vertical_ids
        and not vertical_bad
    ):
        issues.append(RosterIssue(line, "VERTICAL_REQUIRED"))
    if role in VERTICAL_FORBIDDEN_ROLES and vertical_ids:
        issues.append(RosterIssue(line, "VERTICAL_NOT_ALLOWED"))
    if (
        role is not None
        and role not in MULTI_VERTICAL_ROLES
        and len(vertical_ids) > 1
    ):
        issues.append(RosterIssue(line, "MULTI_VERTICAL_NOT_ALLOWED"))

    if roll_number:
        roll_key = roll_number.casefold()
        if roll_key in seen_roll:
            issues.append(RosterIssue(line, "DUPLICATE_ROLL"))
        else:
            seen_roll.add(roll_key)
    if phone:
        if normalized_phone in seen_phone:
            issues.append(RosterIssue(line, "DUPLICATE_PHONE"))
        else:
            seen_phone.add(normalized_phone)
    if discord_user_id:
        if discord_user_id in seen_discord:
            issues.append(RosterIssue(line, "DUPLICATE_DISCORD"))
        else:
            seen_discord.add(discord_user_id)

    if not roll_number:
        return None
    return RosterRow(
        line=line,
        roll_number=roll_number,
        name=name,
        discord_user_id=discord_user_id,
        phone=normalized_phone,
        role=role or "",
        reports_to_roll_number=manager or None,
        vertical_ids=vertical_ids,
        active=active,
    )


def _valid_discord_id(value: str, *, allow_fake_ids: bool) -> bool:
    if (
        allow_fake_ids
        and value.startswith(FAKE_DISCORD_PREFIX)
        and len(value) > len(FAKE_DISCORD_PREFIX)
    ):
        return True
    return (
        value.isascii()
        and value.isdigit()
        and MIN_DISCORD_ID_LENGTH <= len(value) <= MAX_DISCORD_ID_LENGTH
    )


def _looks_excel_rounded_discord_id(value: str) -> bool:
    """17-20 digits whose digits after the first 15 are all zero.

    Spreadsheets keep about 15 significant digits, so a numeric Discord id is
    silently rounded. The override exists because a real id can also end in
    zeros; it never applies to any other invalid value.
    """
    return (
        value.isascii()
        and value.isdigit()
        and MIN_DISCORD_ID_LENGTH <= len(value) <= MAX_DISCORD_ID_LENGTH
        and set(value[15:]) == {"0"}
    )


def is_valid_roll_number(value: str) -> bool:
    """Return True iff the stripped roll number is non-empty with no spaces or '@'."""
    cleaned = value.strip()
    return (
        bool(cleaned)
        and not any(character.isspace() for character in cleaned)
        and "@" not in cleaned
    )


def normalize_phone_e164(value: str) -> str:
    """Normalise a phone string to canonical E.164 format (default +91)."""
    cleaned = (
        value.strip()
        .replace(" ", "")
        .replace("-", "")
        .replace("(", "")
        .replace(")", "")
        .replace(".", "")
    )
    if not cleaned.startswith("+"):
        if cleaned.startswith("0") and len(cleaned) == 11 and cleaned.isdigit():
            cleaned = "+91" + cleaned[1:]
        elif len(cleaned) == 10 and cleaned.isdigit():
            cleaned = "+91" + cleaned
        else:
            cleaned = "+" + cleaned
    return cleaned


def _valid_phone(value: str) -> bool:
    if any(
        character not in _PHONE_PUNCTUATION and not character.isdigit()
        for character in value
    ):
        return False
    digits = sum(1 for character in value if character.isdigit())
    return MIN_PHONE_DIGITS <= digits <= MAX_PHONE_DIGITS


def _phone_not_text(value: str) -> bool:
    """Reject spreadsheet numeric forms (scientific or decimal) as phone text."""
    return bool(
        _SCIENTIFIC_NUMBER.match(value) or _DECIMAL_NUMBER.match(value)
    )


def _parse_verticals(raw: str) -> tuple[tuple[int, ...], bool]:
    vertical_ids: list[int] = []
    bad = False
    for token in raw.split(";"):
        item = token.strip()
        if item == "":
            continue
        try:
            vertical_id = int(item)
        except ValueError:
            bad = True
            continue
        if vertical_id < 1:
            bad = True
            continue
        if vertical_id not in vertical_ids:
            vertical_ids.append(vertical_id)
    return tuple(vertical_ids), bad


def _manager_keys(raw: str | None) -> tuple[str, ...]:
    """Parse semicolon-separated manager roll numbers (casefolded, deduped)."""
    if raw is None:
        return ()
    keys: list[str] = []
    for token in raw.split(";"):
        item = token.strip()
        if item == "":
            continue
        key = item.casefold()
        if key not in keys:
            keys.append(key)
    return tuple(keys)


def _resolve_vertical_managers(
    row: RosterRow,
    by_roll: dict[str, RosterRow],
) -> tuple[dict[int, str], list[RosterIssue]]:
    """Resolve exactly one valid manager per vertical for Volunteer/AH rows."""
    issues: list[RosterIssue] = []
    resolved: dict[int, str] = {}
    row_key = row.roll_number.casefold()
    manager_keys = _manager_keys(row.reports_to_roll_number)

    if not manager_keys:
        if row.role in MANDATORY_MANAGER_ROLES:
            issues.append(RosterIssue(row.line, "MANAGER_REQUIRED"))
        return resolved, issues

    valid_managers: list[RosterRow] = []
    required_role = REQUIRED_MANAGER_ROLE.get(row.role)
    for manager_key in manager_keys:
        if manager_key == row_key:
            issues.append(RosterIssue(row.line, "SELF_MANAGER"))
            continue
        manager_row = by_roll.get(manager_key)
        if manager_row is None:
            issues.append(RosterIssue(row.line, "UNKNOWN_MANAGER"))
            continue
        if required_role is not None:
            if not manager_row.active:
                issues.append(RosterIssue(row.line, "INACTIVE_MANAGER"))
                continue
            if manager_row.role != required_role:
                issues.append(RosterIssue(row.line, "ROLE_CHAIN"))
                continue
        valid_managers.append(manager_row)

    for vertical_id in row.vertical_ids:
        matches = [
            m for m in valid_managers if vertical_id in m.vertical_ids
        ]
        if len(matches) == 1:
            resolved[vertical_id] = matches[0].roll_number.casefold()
        elif len(matches) > 1:
            issues.append(RosterIssue(row.line, "AMBIGUOUS_MANAGER"))
        elif row.role in MANDATORY_MANAGER_ROLES and valid_managers:
            issues.append(RosterIssue(row.line, "MANAGER_NOT_IN_VERTICAL"))
    return resolved, issues


def _check_managers(
    rows: list[RosterRow], issues: list[RosterIssue]
) -> None:
    by_roll: dict[str, RosterRow] = {}
    for row in rows:
        by_roll.setdefault(row.roll_number.casefold(), row)

    edges: dict[str, tuple[str, ...]] = {}
    for row in rows:
        row_key = row.roll_number.casefold()
        if row.role in NO_MANAGER_ROLES:
            continue
        resolved, row_issues = _resolve_vertical_managers(row, by_roll)
        issues.extend(row_issues)
        if resolved:
            edges[row_key] = tuple(dict.fromkeys(resolved.values()))

    # Every node on a cycle is reported once, on its own CSV line.
    state: dict[str, int] = {}  # 0/absent=unvisited, 1=visiting, 2=done
    reported: set[str] = set()

    def dfs(node: str, stack: list[str]) -> None:
        state[node] = 1
        stack.append(node)
        for nxt in edges.get(node, ()):
            nxt_state = state.get(nxt, 0)
            if nxt_state == 0:
                dfs(nxt, stack)
            elif nxt_state == 1:
                cycle_start = stack.index(nxt)
                for member in stack[cycle_start:]:
                    if member not in reported:
                        issues.append(
                            RosterIssue(by_roll[member].line, "REPORT_CYCLE")
                        )
                        reported.add(member)
        stack.pop()
        state[node] = 2

    for start in by_roll:
        if state.get(start, 0) == 0:
            dfs(start, [])


def _max_depth(rows: tuple[RosterRow, ...]) -> int:
    """Longest chain of manager edges above a root (root = 0)."""
    by_roll: dict[str, RosterRow] = {}
    for row in rows:
        by_roll.setdefault(row.roll_number.casefold(), row)
    memo: dict[str, int] = {}

    def depth(roll_number: str, seen: frozenset[str]) -> int:
        if roll_number in memo:
            return memo[roll_number]
        row = by_roll.get(roll_number)
        managers = (
            () if row is None else _manager_keys(row.reports_to_roll_number)
        )
        best = 0
        for manager in managers:
            if manager in by_roll and manager not in seen:
                best = max(best, 1 + depth(manager, seen | {roll_number}))
        memo[roll_number] = best
        return best

    return max(
        (depth(roll_number, frozenset()) for roll_number in by_roll),
        default=0,
    )


def format_preview(report: RosterReport) -> str:
    """Render the counts-only preview; never a roster value."""
    preview = report.preview
    roles = " ".join(
        f"{role}={count}" for role, count in preview.role_counts
    ) or "none"
    verticals = " ".join(
        f"{vertical_id}={count}"
        for vertical_id, count in preview.vertical_counts
    ) or "none"
    role_pairs = " ".join(
        f"{manager_role}->{report_role}={count}"
        for manager_role, report_role, count in preview.role_pairs
    ) or "none"
    issue_counts = " ".join(
        f"{code}={count}" for code, count in preview.issue_counts
    ) or "none"
    return "\n".join(
        (
            f"rows={len(report.rows)} issues={len(report.issues)}",
            f"role {roles}",
            f"vertical {verticals}",
            f"role_pairs {role_pairs}",
            f"without_manager={preview.without_manager}",
            f"max_depth={preview.max_depth}",
            f"issue {issue_counts}",
        )
    )


def read_vertical_ids(connection: sqlite3.Connection) -> frozenset[int]:
    """The valid vertical ids in this database (empty before they are seeded)."""
    try:
        rows = connection.execute("SELECT id FROM vertical").fetchall()
    except sqlite3.Error as error:
        raise RosterError("the database could not be read") from error
    return frozenset(int(row["id"]) for row in rows)


def open_read_only(path: str | Path) -> sqlite3.Connection:
    """Open an existing database read-only, so a preview writes nothing."""
    location = Path(path)
    if not location.is_file():
        raise RosterError("the database does not exist")
    uri = location.resolve().as_uri() + "?mode=ro"
    try:
        connection = sqlite3.connect(uri, uri=True)
    except sqlite3.Error as error:
        raise RosterError("the database could not be opened") from error
    connection.row_factory = sqlite3.Row
    return connection


def require_outside_repository(path: str | Path, *, what: str) -> Path:
    """Refuse a roster or database path inside the repository."""
    resolved = Path(path).resolve()
    if resolved == _REPOSITORY_ROOT or resolved.is_relative_to(
        _REPOSITORY_ROOT
    ):
        raise RosterError(f"the {what} must be outside the repository")
    return resolved


def apply_roster(
    connection: sqlite3.Connection,
    rows: tuple[RosterRow, ...],
    *,
    overrides: tuple[RosterOverride, ...] = (),
) -> int:
    """Insert every row and override audit in one transaction.

    Refuse a non-empty ``person`` table. People are inserted first, then
    ``reports_to`` is resolved to the new ids (case-insensitively), then
    memberships and override audit rows are added. Any failure rolls the whole
    load back, so a half-loaded roster is impossible.
    """
    if not rows:
        raise RosterError("the roster has no rows")
    with transaction(connection):
        count = connection.execute(
            "SELECT COUNT(*) AS n FROM person"
        ).fetchone()
        if count is None or int(count["n"]) != 0:
            raise RosterError(
                "the person table is not empty; the MVP loads the roster once"
                " into a fresh database"
            )
        ids: dict[str, int] = {}
        by_roll: dict[str, RosterRow] = {
            row.roll_number.casefold(): row for row in rows
        }
        for row in rows:
            cursor = connection.execute(
                "INSERT INTO person"
                " (name, discord_user_id, phone, role, active, roll_number)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (
                    row.name,
                    row.discord_user_id if row.discord_user_id.strip() else None,
                    row.phone if row.phone.strip() else None,
                    row.role,
                    1 if row.active else 0,
                    row.roll_number,
                ),
            )
            ids[row.roll_number.casefold()] = int(cursor.lastrowid or 0)
        # Insert managers (Head -> AH -> Volunteer) so person_vertical triggers
        # always see the manager's membership row first.
        role_order = {"Admin": 0, "FC": 0, "FCO": 0, "Head": 1, "AH": 2, "Volunteer": 3}
        for row in sorted(rows, key=lambda r: role_order.get(r.role, 9)):
            resolved, _ = (
                ({}, [])
                if row.role in NO_MANAGER_ROLES
                else _resolve_vertical_managers(row, by_roll)
            )
            for vertical_id in row.vertical_ids:
                manager_key = resolved.get(vertical_id)
                manager_id = None if manager_key is None else ids.get(manager_key)
                connection.execute(
                    "INSERT INTO person_vertical"
                    " (person_id, vertical_id, reports_to)"
                    " VALUES (?, ?, ?)",
                    (ids[row.roll_number.casefold()], vertical_id, manager_id),
                )
        for override in overrides:
            connection.execute(
                "INSERT INTO roster_override_audit"
                " (row_number, issue_code, override_flag, applied_at)"
                " VALUES (?, ?, ?,"
                " strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))",
                (
                    override.row,
                    override.code,
                    ALLOW_ROUNDED_DISCORD_ID_FLAG,
                ),
            )
    return len(rows)


def correct_person_discord_id(
    connection: sqlite3.Connection,
    *,
    roll_number: str,
    new_discord_user_id: str,
    reason: str,
    now: str,
    commit: bool,
    allow_rounded_discord_id: bool = False,
    actor: str = CORRECTION_ACTOR_CLI,
) -> PersonCorrectionResult:
    """Correct one person's Discord id with an append-only audit row.

    A dry run performs reads only and reports what would change. A commit does
    every write in one transaction: the exact person row's
    ``discord_user_id``, the masked+hashed ``person_correction`` row, active
    session revocation and pending OTP challenge consumption. Errors carry a
    stable code only, never a roll number or Discord id.
    """
    roll_text = roll_number.strip()
    new_text = new_discord_user_id.strip()
    reason_text = reason.strip()
    actor_text = actor.strip()
    corrected_at = _canonical_correction_time(now)
    if roll_text == "":
        raise PersonCorrectionError(CORRECTION_UNKNOWN_ROLL)
    if reason_text == "":
        raise PersonCorrectionError(CORRECTION_INVALID_REASON)
    if actor_text == "":
        raise PersonCorrectionError(CORRECTION_INVALID_ACTOR)
    override_used = _validated_correction_discord_id(
        new_text, allow_rounded_discord_id=allow_rounded_discord_id
    )

    if not commit:
        person_id, _ = _correction_target(
            connection, roll_text, new_text
        )
        return PersonCorrectionResult(
            committed=False,
            category=CORRECTION_CATEGORY,
            updated=0,
            sessions_revoked=_active_session_count(connection, person_id),
            challenges_consumed=_pending_challenge_count(connection, person_id),
            override_used=override_used,
        )

    with transaction(connection):
        person_id, old_discord_id = _correction_target(
            connection, roll_text, new_text
        )
        updated = connection.execute(
            "UPDATE person SET discord_user_id = ? WHERE id = ?",
            (new_text, person_id),
        )
        if updated.rowcount != 1:
            raise PersonCorrectionError(CORRECTION_UNKNOWN_ROLL)
        connection.execute(
            "INSERT INTO person_correction"
            " (person_id, old_discord_user_id_masked,"
            " old_discord_user_id_hash, new_discord_user_id_masked,"
            " new_discord_user_id_hash, reason, corrected_at, actor,"
            " override_flag)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                person_id,
                _mask_discord_id(old_discord_id),
                _hash_discord_id(old_discord_id),
                _mask_discord_id(new_text),
                _hash_discord_id(new_text),
                reason_text,
                corrected_at,
                actor_text,
                ALLOW_ROUNDED_DISCORD_ID_FLAG if override_used else None,
            ),
        )
        sessions = connection.execute(
            "UPDATE auth_session SET revoked_at = ?"
            " WHERE person_id = ? AND revoked_at IS NULL",
            (corrected_at, person_id),
        )
        challenges = connection.execute(
            "UPDATE otp_challenge SET consumed_at = ?"
            " WHERE person_id = ? AND consumed_at IS NULL",
            (corrected_at, person_id),
        )
        return PersonCorrectionResult(
            committed=True,
            category=CORRECTION_CATEGORY,
            updated=1,
            sessions_revoked=max(0, int(sessions.rowcount)),
            challenges_consumed=max(0, int(challenges.rowcount)),
            override_used=override_used,
        )


def clear_person_discord_id(
    connection: sqlite3.Connection,
    *,
    roll_number: str,
    reason: str,
    now: str,
    commit: bool,
    actor: str = CORRECTION_ACTOR_CLI,
) -> PersonCorrectionResult:
    """Clear one person's linked Discord id with an append-only audit row (OD-F-5)."""
    roll_text = roll_number.strip()
    reason_text = reason.strip()
    actor_text = actor.strip()
    corrected_at = _canonical_correction_time(now)
    if roll_text == "":
        raise PersonCorrectionError(CORRECTION_UNKNOWN_ROLL)
    if reason_text == "":
        raise PersonCorrectionError(CORRECTION_INVALID_REASON)
    if actor_text == "":
        raise PersonCorrectionError(CORRECTION_INVALID_ACTOR)

    row = connection.execute(
        "SELECT id, discord_user_id FROM person WHERE roll_number = ? COLLATE NOCASE",
        (roll_text,),
    ).fetchone()
    if row is None:
        raise PersonCorrectionError(CORRECTION_UNKNOWN_ROLL)
    person_id = int(row["id"])
    old_discord_id = (
        None if row["discord_user_id"] is None else str(row["discord_user_id"])
    )
    if not commit:
        return PersonCorrectionResult(
            committed=False,
            category=CORRECTION_CATEGORY,
            updated=0,
            sessions_revoked=_active_session_count(connection, person_id),
            challenges_consumed=_pending_challenge_count(connection, person_id),
            override_used=False,
        )

    with transaction(connection):
        connection.execute(
            "UPDATE person SET discord_user_id = NULL WHERE id = ?",
            (person_id,),
        )
        connection.execute(
            "INSERT INTO person_correction"
            " (person_id, old_discord_user_id_masked,"
            " old_discord_user_id_hash, new_discord_user_id_masked,"
            " new_discord_user_id_hash, reason, corrected_at, actor,"
            " override_flag)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL)",
            (
                person_id,
                _mask_discord_id(old_discord_id),
                _hash_discord_id(old_discord_id),
                _mask_discord_id(None),
                _hash_discord_id(None),
                reason_text,
                corrected_at,
                actor_text,
            ),
        )
        sessions = connection.execute(
            "UPDATE auth_session SET revoked_at = ?"
            " WHERE person_id = ? AND revoked_at IS NULL",
            (corrected_at, person_id),
        )
        challenges = connection.execute(
            "UPDATE otp_challenge SET consumed_at = ?"
            " WHERE person_id = ? AND consumed_at IS NULL",
            (corrected_at, person_id),
        )
        return PersonCorrectionResult(
            committed=True,
            category=CORRECTION_CATEGORY,
            updated=1,
            sessions_revoked=max(0, int(sessions.rowcount)),
            challenges_consumed=max(0, int(challenges.rowcount)),
            override_used=False,
        )


def _canonical_correction_time(value: str) -> str:
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        instant = datetime.fromisoformat(text)
    except ValueError as error:
        raise PersonCorrectionError(CORRECTION_INVALID_TIMESTAMP) from error
    if instant.tzinfo is None:
        raise PersonCorrectionError(CORRECTION_INVALID_TIMESTAMP)
    return instant.astimezone(UTC).isoformat()


def _validated_correction_discord_id(
    value: str, *, allow_rounded_discord_id: bool
) -> bool:
    if (
        value == ""
        or value.startswith("0")
        or not _valid_discord_id(value, allow_fake_ids=False)
    ):
        raise PersonCorrectionError(CORRECTION_BAD_DISCORD_ID)
    if _looks_excel_rounded_discord_id(value):
        if not allow_rounded_discord_id:
            raise PersonCorrectionError(CORRECTION_ROUNDED_DISCORD_ID)
        return True
    return False


def _correction_target(
    connection: sqlite3.Connection, roll_number: str, new_discord_id: str
) -> tuple[int, str | None]:
    rows = connection.execute(
        "SELECT id, discord_user_id FROM person"
        " WHERE roll_number = ? COLLATE NOCASE",
        (roll_number,),
    ).fetchall()
    if not rows:
        raise PersonCorrectionError(CORRECTION_UNKNOWN_ROLL)
    if len(rows) > 1:
        raise PersonCorrectionError(CORRECTION_AMBIGUOUS_ROLL)
    row = rows[0]
    person_id = int(row["id"])
    old_value = row["discord_user_id"]
    old_discord_id = None if old_value is None else str(old_value)
    owner = connection.execute(
        "SELECT id FROM person WHERE discord_user_id = ?",
        (new_discord_id,),
    ).fetchone()
    if owner is not None and int(owner["id"]) != person_id:
        raise PersonCorrectionError(CORRECTION_DUPLICATE_DISCORD_ID)
    if old_discord_id == new_discord_id:
        raise PersonCorrectionError(CORRECTION_SAME_DISCORD_ID)
    return person_id, old_discord_id


def _mask_discord_id(value: str | None) -> str:
    """Fixed placeholder only; a raw Discord id is never stored in audit."""
    return (
        CORRECTION_NO_DISCORD_ID_MASK
        if value is None or value.strip() == ""
        else CORRECTION_DISCORD_ID_MASK
    )


def _hash_discord_id(value: str | None) -> str:
    return hashlib.sha256((value or "").encode("utf-8")).hexdigest()


def _active_session_count(
    connection: sqlite3.Connection, person_id: int
) -> int:
    row = connection.execute(
        "SELECT COUNT(*) AS n FROM auth_session"
        " WHERE person_id = ? AND revoked_at IS NULL",
        (person_id,),
    ).fetchone()
    return 0 if row is None else int(row["n"])


def _pending_challenge_count(
    connection: sqlite3.Connection, person_id: int
) -> int:
    row = connection.execute(
        "SELECT COUNT(*) AS n FROM otp_challenge"
        " WHERE person_id = ? AND consumed_at IS NULL",
        (person_id,),
    ).fetchone()
    return 0 if row is None else int(row["n"])


def build_fake_roster_csv(people: int = DEFAULT_FAKE_PEOPLE) -> str:
    """Build the standard synthetic 24-person ASEC organisational roster."""
    if people != 24:
        raise RosterError("--people must be exactly 24 for the ASEC test roster")

    rows: list[list[str]] = []
    index = 0

    def add(
        roll_number: str,
        name: str,
        role: str,
        manager: str,
        verticals: str,
    ) -> None:
        nonlocal index
        index += 1
        rows.append([
            roll_number,
            name,
            f"{FAKE_DISCORD_PREFIX}{index:04d}",
            f"+1555010{index:04d}",
            role,
            manager,
            verticals,
            "1",
        ])

    # Festival leadership: no manager and no vertical assignment.
    add("fake-FC-01", "Fake Festival Chief", "FC", "", "")

    add("fake-FCO-01", "Fake Festival Coordinator 01", "FCO", "", "")
    add("fake-FCO-02", "Fake Festival Coordinator 02", "FCO", "", "")

    # Three vertical heads.
    verticals = (
        ("PR", 1),
        ("ATS", 2),
        ("Security", 3),
    )

    for vertical_name, vertical_id in verticals:
        add(
            f"fake-HEAD-{vertical_name}",
            f"Fake {vertical_name} Head",
            "Head",
            "",
            str(vertical_id),
        )

    # Two AHs per vertical, each reporting to its Head.
    for vertical_name, vertical_id in verticals:
        for number in (1, 2):
            add(
                f"fake-AH-{vertical_name}-{number:02d}",
                f"Fake {vertical_name} AH {number:02d}",
                "AH",
                f"fake-HEAD-{vertical_name}",
                str(vertical_id),
            )

    # Two Volunteers per AH.
    for vertical_name, vertical_id in verticals:
        for ah_number in (1, 2):
            ah_roll = f"fake-AH-{vertical_name}-{ah_number:02d}"

            for volunteer_number in (1, 2):
                add(
                    f"fake-VOL-{vertical_name}-{ah_number:02d}-{volunteer_number:02d}",
                    f"Fake {vertical_name} Volunteer {ah_number:02d}-{volunteer_number:02d}",
                    "Volunteer",
                    ah_roll,
                    str(vertical_id),
                )

    lines = [",".join(ROSTER_COLUMNS)]
    lines.extend(",".join(row) for row in rows)
    return "\n".join(lines) + "\n"


def build_full_fest_roster_csv() -> str:
    """Build the complete synthetic "full-fest" testing roster.

    Includes Admin, FC, two FCOs, four vertical Heads, two AHs per vertical
    plus one shared multi-vertical AH, volunteers under every AH plus one
    shared multi-vertical volunteer, an unlinked Discord identity, and one
    volunteer with no phone yet (needs phone onboarding). Every value is
    synthetic; Discord ids use the ``fake-`` prefix accepted only by synthetic
    seeding.
    """
    rows: list[list[str]] = []
    counter = 0

    def add(
        roll_prefix: str,
        name: str,
        role: str,
        manager: str,
        verticals: str,
        *,
        discord: bool = True,
        phone: bool = True,
    ) -> None:
        nonlocal counter
        counter += 1
        rows.append(
            [
                roll_prefix,
                name,
                f"{FAKE_DISCORD_PREFIX}WF{counter:04d}" if discord else "",
                f"+1555{counter:07d}" if phone else "",
                role,
                manager,
                verticals,
                "1",
            ]
        )

    add("fake-FULL-ADMIN", "Synthetic Festival Admin", "Admin", "", "")
    add("fake-FULL-FC", "Synthetic Festival Chief", "FC", "", "")
    add(
        "fake-FULL-FCO-01",
        "Synthetic Festival Coordinator 01",
        "FCO",
        "",
        "",
    )
    add(
        "fake-FULL-FCO-02",
        "Synthetic Festival Coordinator 02",
        "FCO",
        "",
        "",
    )

    verticals = (
        (1, "PR"),
        (2, "ATS"),
        (3, "SEC"),
        (4, "LOG"),
    )
    for vertical_id, code in verticals:
        add(
            f"fake-FULL-HEAD-{code}",
            f"Synthetic {code} Head",
            "Head",
            "",
            str(vertical_id),
        )
    for vertical_id, code in verticals:
        for ah_number in (1, 2):
            add(
                f"fake-FULL-AH-{code}-{ah_number:02d}",
                f"Synthetic {code} AH {ah_number:02d}",
                "AH",
                f"fake-FULL-HEAD-{code}",
                str(vertical_id),
            )
    add(
        "fake-FULL-AH-SHARED",
        "Synthetic Shared AH",
        "AH",
        "fake-FULL-HEAD-PR;fake-FULL-HEAD-LOG",
        "1;4",
    )
    for vertical_id, code in verticals:
        for ah_number in (1, 2):
            ah_roll = f"fake-FULL-AH-{code}-{ah_number:02d}"
            for volunteer_number in (1, 2):
                roll = f"fake-FULL-VOL-{code}-{ah_number:02d}-{volunteer_number:02d}"
                add(
                    roll,
                    f"Synthetic {code} Volunteer {ah_number:02d}-{volunteer_number:02d}",
                    "Volunteer",
                    ah_roll,
                    str(vertical_id),
                    # PR volunteer 02-02 has no Discord link (unlinked identity).
                    discord=not (
                        vertical_id == 1
                        and ah_number == 2
                        and volunteer_number == 2
                    ),
                    # ATS volunteer 01-02 has no phone yet (phone onboarding).
                    phone=not (
                        vertical_id == 2
                        and ah_number == 1
                        and volunteer_number == 2
                    ),
                )
    add(
        "fake-FULL-VOL-SHARED",
        "Synthetic Shared Volunteer",
        "Volunteer",
        "fake-FULL-AH-SHARED",
        "1;4",
    )
    lines = [",".join(ROSTER_COLUMNS)]
    lines.extend(",".join(row) for row in rows)
    return "\n".join(lines) + "\n"


def apply_full_fest_roster(connection: sqlite3.Connection) -> RosterReport:
    """Seed the full-fest verticals and synthetic roster into a fresh database."""
    text = build_full_fest_roster_csv()
    known = frozenset(vertical_id for vertical_id, _ in FULL_FEST_VERTICALS)
    report = validate_roster_text(
        text,
        known_vertical_ids=known,
        allow_fake_ids=True,
        allow_missing_discord=True,
        allow_missing_phone=True,
    )
    if not report.ok:
        raise RosterError("the generated full-fest roster did not validate")
    existing = connection.execute("SELECT COUNT(*) AS n FROM vertical").fetchone()
    if existing is None or int(existing["n"]) != 0:
        raise RosterError("the vertical table is not empty")
    with transaction(connection):
        for vertical_id, name in FULL_FEST_VERTICALS:
            connection.execute(
                "INSERT INTO vertical (id, name) VALUES (?, ?)",
                (vertical_id, name),
            )
        apply_roster(connection, report.rows)
    return report


def seed_fake(
    database: str | Path, *, people: int = DEFAULT_FAKE_PEOPLE
) -> RosterReport:
    """Create a new database outside the repository and load a fake roster.

    Refuses an existing path, an in-repository path and an impossible people
    count before it creates anything. The CSV text goes through the same
    validator and insert path as a real load.
    """
    location = require_outside_repository(database, what="database")
    if location.exists():
        raise RosterError(
            "the database already exists; refusing to overwrite it"
        )
    text = build_fake_roster_csv(people)
    known = frozenset(vertical_id for vertical_id, _ in FAKE_VERTICALS)
    report = validate_roster_text(
        text, known_vertical_ids=known, allow_fake_ids=True
    )
    if not report.ok:
        raise RosterError("the generated fake roster did not validate")

    connection: sqlite3.Connection | None = None
    created = False
    try:
        connection = connect(location)
        created = True
        apply_migrations(connection)
        for vertical_id, name in FAKE_VERTICALS:
            connection.execute(
                "INSERT INTO vertical (id, name) VALUES (?, ?)",
                (vertical_id, name),
            )
        apply_roster(connection, report.rows)
        return report
    except BaseException:
        if connection is not None:
            connection.close()
            connection = None
        if created:
            location.unlink(missing_ok=True)
        raise
    finally:
        if connection is not None:
            connection.close()


LEADER_ROLES = ("Admin", "FC", "FCO", "Head", "AH")
_LEADER_ROLE_BY_CASEFOLD = {r.casefold(): r for r in LEADER_ROLES}

IDENTITY_FIELD_ACTIONS = {
    "name": "CORRECT_NAME",
    "roll_number": "CORRECT_ROLL_NUMBER",
    "phone": "CORRECT_PHONE",
}


@dataclass(frozen=True)
class RosterAdminResult:
    """Counts-only outcome for audited leader/identity CLI operations."""

    committed: bool
    action: str
    person_id: int | None
    updated: int
    sessions_revoked: int
    challenges_consumed: int
    reports_repointed: int = 0


def _mask_value(field_name: str, value: str | None) -> str:
    if value is None or value == "":
        return "[NONE]"
    return f"[{field_name.upper()}]"


def _hash_optional(value: str | None) -> str | None:
    if value is None or value == "":
        return None
    return _hash_discord_id(value)


def _record_admin_audit(
    connection: sqlite3.Connection,
    *,
    person_id: int,
    action: str,
    field_name: str | None,
    old_value: str | None,
    new_value: str | None,
    vertical_id: int | None,
    reason: str,
    acted_at: str,
    actor: str,
) -> None:
    connection.execute(
        "INSERT INTO roster_admin_audit"
        " (person_id, action, field_name, old_value_masked, old_value_hash,"
        "  new_value_masked, new_value_hash, vertical_id, reason, acted_at, actor)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            person_id,
            action,
            field_name,
            _mask_value(field_name or action, old_value),
            _hash_optional(old_value),
            _mask_value(field_name or action, new_value),
            _hash_optional(new_value),
            vertical_id,
            reason,
            acted_at,
            actor,
        ),
    )


def correct_person_identity(
    connection: sqlite3.Connection,
    *,
    roll_number: str,
    field: str,
    new_value: str,
    reason: str,
    now: str,
    commit: bool,
    actor: str = CORRECTION_ACTOR_CLI,
) -> RosterAdminResult:
    """Correct a person's name, roll_number, or phone with append-only audit.

    Revokes active auth sessions and consumes pending OTP challenges whenever
    identity changes (roll_number or phone, and optionally name — we revoke
    for roll_number and phone unconditionally to prevent stale sessions).
    """
    action = IDENTITY_FIELD_ACTIONS.get(field)
    if action is None:
        raise PersonCorrectionError("INVALID_FIELD")
    roll_text = roll_number.strip()
    reason_text = reason.strip()
    actor_text = actor.strip()
    acted_at = _canonical_correction_time(now)
    if roll_text == "":
        raise PersonCorrectionError(CORRECTION_UNKNOWN_ROLL)
    if reason_text == "":
        raise PersonCorrectionError(CORRECTION_INVALID_REASON)
    if actor_text == "":
        raise PersonCorrectionError(CORRECTION_INVALID_ACTOR)

    cleaned_value = new_value.strip()
    if field == "name":
        if cleaned_value == "":
            raise PersonCorrectionError("EMPTY_NAME")
    elif field == "roll_number":
        if not is_valid_roll_number(cleaned_value):
            raise PersonCorrectionError("BAD_ROLL_NUMBER")
    elif field == "phone":
        if _phone_not_text(cleaned_value) or not _valid_phone(cleaned_value):
            raise PersonCorrectionError("BAD_PHONE")
        cleaned_value = normalize_phone_e164(cleaned_value)

    matches = connection.execute(
        "SELECT id, name, roll_number, phone, active"
        " FROM person WHERE roll_number = ? COLLATE NOCASE",
        (roll_text,),
    ).fetchall()
    if len(matches) == 0:
        raise PersonCorrectionError(CORRECTION_UNKNOWN_ROLL)
    if len(matches) > 1:
        raise PersonCorrectionError(CORRECTION_AMBIGUOUS_ROLL)
    row = matches[0]
    person_id = int(row["id"])
    old_value = None if row[field] is None else str(row[field])

    if field == "roll_number":
        if old_value is not None and old_value.casefold() == cleaned_value.casefold():
            raise PersonCorrectionError("NO_CHANGE")
        dup = connection.execute(
            "SELECT id FROM person WHERE roll_number = ? COLLATE NOCASE AND id != ?",
            (cleaned_value, person_id),
        ).fetchone()
        if dup is not None:
            raise PersonCorrectionError("DUPLICATE_ROLL")
    elif field == "phone":
        if old_value == cleaned_value:
            raise PersonCorrectionError("NO_CHANGE")
        dup = connection.execute(
            "SELECT id FROM person WHERE active = 1 AND phone = ? AND id != ?",
            (cleaned_value, person_id),
        ).fetchone()
        if dup is not None:
            raise PersonCorrectionError("DUPLICATE_PHONE")
    elif old_value == cleaned_value:
        raise PersonCorrectionError("NO_CHANGE")

    should_revoke = field in ("roll_number", "phone")
    if not commit:
        return RosterAdminResult(
            committed=False,
            action=action,
            person_id=person_id,
            updated=0,
            sessions_revoked=(
                _active_session_count(connection, person_id) if should_revoke else 0
            ),
            challenges_consumed=(
                _pending_challenge_count(connection, person_id) if should_revoke else 0
            ),
        )

    with transaction(connection):
        connection.execute(
            f"UPDATE person SET {field} = ? WHERE id = ?",
            (cleaned_value, person_id),
        )
        _record_admin_audit(
            connection,
            person_id=person_id,
            action=action,
            field_name=field,
            old_value=old_value,
            new_value=cleaned_value,
            vertical_id=None,
            reason=reason_text,
            acted_at=acted_at,
            actor=actor_text,
        )
        revoked = 0
        consumed = 0
        if should_revoke:
            sessions = connection.execute(
                "UPDATE auth_session SET revoked_at = ?"
                " WHERE person_id = ? AND revoked_at IS NULL",
                (acted_at, person_id),
            )
            challenges = connection.execute(
                "UPDATE otp_challenge SET consumed_at = ?"
                " WHERE person_id = ? AND consumed_at IS NULL",
                (acted_at, person_id),
            )
            revoked = max(0, int(sessions.rowcount))
            consumed = max(0, int(challenges.rowcount))
    return RosterAdminResult(
        committed=True,
        action=action,
        person_id=person_id,
        updated=1,
        sessions_revoked=revoked,
        challenges_consumed=consumed,
    )


def add_or_replace_leader(
    connection: sqlite3.Connection,
    *,
    role: str,
    name: str,
    roll_number: str,
    phone: str | None,
    vertical_ids: tuple[int, ...],
    reports_to_roll_number: str | None,
    replace_roll_number: str | None,
    reason: str,
    now: str,
    commit: bool,
    actor: str = CORRECTION_ACTOR_CLI,
) -> RosterAdminResult:
    """Add a new leader or replace an existing leader atomically with audit."""
    canonical_role = _LEADER_ROLE_BY_CASEFOLD.get(role.strip().casefold())
    if canonical_role is None:
        raise PersonCorrectionError("BAD_ROLE")
    clean_name = name.strip()
    clean_roll = roll_number.strip()
    reason_text = reason.strip()
    actor_text = actor.strip()
    acted_at = _canonical_correction_time(now)
    if clean_name == "":
        raise PersonCorrectionError("EMPTY_NAME")
    if not is_valid_roll_number(clean_roll):
        raise PersonCorrectionError("BAD_ROLL_NUMBER")
    if reason_text == "":
        raise PersonCorrectionError(CORRECTION_INVALID_REASON)
    if actor_text == "":
        raise PersonCorrectionError(CORRECTION_INVALID_ACTOR)

    normalized_phone: str | None = None
    if phone is not None and phone.strip() != "":
        raw_phone = phone.strip()
        if _phone_not_text(raw_phone) or not _valid_phone(raw_phone):
            raise PersonCorrectionError("BAD_PHONE")
        normalized_phone = normalize_phone_e164(raw_phone)

    if canonical_role in VERTICAL_FORBIDDEN_ROLES and vertical_ids:
        raise PersonCorrectionError("VERTICAL_NOT_ALLOWED")
    if canonical_role in VERTICAL_REQUIRED_ROLES and not vertical_ids:
        raise PersonCorrectionError("VERTICAL_REQUIRED")
    if canonical_role not in MULTI_VERTICAL_ROLES and len(vertical_ids) > 1:
        raise PersonCorrectionError("MULTI_VERTICAL_NOT_ALLOWED")
    if canonical_role in NO_MANAGER_ROLES and reports_to_roll_number:
        raise PersonCorrectionError("ROLE_CANNOT_HAVE_MANAGER")

    for vid in vertical_ids:
        exists = connection.execute(
            "SELECT 1 FROM vertical WHERE id = ?", (vid,)
        ).fetchone()
        if exists is None:
            raise PersonCorrectionError("BAD_VERTICAL")

    manager_id: int | None = None
    if reports_to_roll_number and reports_to_roll_number.strip() != "":
        mgr_row = connection.execute(
            "SELECT id, role, active FROM person"
            " WHERE roll_number = ? COLLATE NOCASE",
            (reports_to_roll_number.strip(),),
        ).fetchone()
        if mgr_row is None or int(mgr_row["active"]) != 1:
            raise PersonCorrectionError("UNKNOWN_MANAGER")
        required_mgr_role = REQUIRED_MANAGER_ROLE.get(canonical_role)
        if required_mgr_role is not None and str(mgr_row["role"]) != required_mgr_role:
            raise PersonCorrectionError("ROLE_CHAIN")
        manager_id = int(mgr_row["id"])

    dup_roll = connection.execute(
        "SELECT id FROM person WHERE roll_number = ? COLLATE NOCASE",
        (clean_roll,),
    ).fetchone()
    if dup_roll is not None:
        raise PersonCorrectionError("DUPLICATE_ROLL")

    old_person_id: int | None = None
    old_roll: str | None = None
    if replace_roll_number is not None:
        old_roll = replace_roll_number.strip()
        old_rows = connection.execute(
            "SELECT id, role, active FROM person"
            " WHERE roll_number = ? COLLATE NOCASE",
            (old_roll,),
        ).fetchall()
        if len(old_rows) == 0:
            raise PersonCorrectionError(CORRECTION_UNKNOWN_ROLL)
        if len(old_rows) > 1:
            raise PersonCorrectionError(CORRECTION_AMBIGUOUS_ROLL)
        old_person_id = int(old_rows[0]["id"])

    if normalized_phone is not None:
        dup_phone = connection.execute(
            "SELECT id FROM person WHERE active = 1 AND phone = ? AND id != ?",
            (normalized_phone, old_person_id if old_person_id is not None else -1),
        ).fetchone()
        if dup_phone is not None:
            raise PersonCorrectionError("DUPLICATE_PHONE")

    action = "REPLACE_LEADER" if old_person_id is not None else "ADD_LEADER"
    sessions_to_revoke = (
        _active_session_count(connection, old_person_id)
        if old_person_id is not None
        else 0
    )
    challenges_to_consume = (
        _pending_challenge_count(connection, old_person_id)
        if old_person_id is not None
        else 0
    )
    reports_count = 0
    if old_person_id is not None:
        rep_row = connection.execute(
            "SELECT COUNT(*) AS n FROM person_vertical WHERE reports_to = ?",
            (old_person_id,),
        ).fetchone()
        reports_count = int(rep_row["n"]) if rep_row is not None else 0

    if not commit:
        return RosterAdminResult(
            committed=False,
            action=action,
            person_id=old_person_id,
            updated=0,
            sessions_revoked=sessions_to_revoke,
            challenges_consumed=challenges_to_consume,
            reports_repointed=reports_count,
        )

    with transaction(connection):
        revoked = 0
        consumed = 0
        repointed = 0
        cursor = connection.execute(
            "INSERT INTO person (name, phone, role, active, roll_number)"
            " VALUES (?, ?, ?, 1, ?)",
            (clean_name, normalized_phone, canonical_role, clean_roll),
        )
        new_person_id = int(cursor.lastrowid or 0)
        for vid in vertical_ids:
            connection.execute(
                "INSERT INTO person_vertical (person_id, vertical_id, reports_to)"
                " VALUES (?, ?, ?)",
                (new_person_id, vid, manager_id),
            )
        if old_person_id is not None:
            repointed_cur = connection.execute(
                "UPDATE person_vertical SET reports_to = ? WHERE reports_to = ?",
                (new_person_id, old_person_id),
            )
            repointed = max(0, int(repointed_cur.rowcount))
            connection.execute(
                "UPDATE person SET active = 0 WHERE id = ?",
                (old_person_id,),
            )
            sessions = connection.execute(
                "UPDATE auth_session SET revoked_at = ?"
                " WHERE person_id = ? AND revoked_at IS NULL",
                (acted_at, old_person_id),
            )
            challenges = connection.execute(
                "UPDATE otp_challenge SET consumed_at = ?"
                " WHERE person_id = ? AND consumed_at IS NULL",
                (acted_at, old_person_id),
            )
            revoked = max(0, int(sessions.rowcount))
            consumed = max(0, int(challenges.rowcount))
        _record_admin_audit(
            connection,
            person_id=new_person_id,
            action=action,
            field_name="role",
            old_value=old_roll,
            new_value=clean_roll,
            vertical_id=vertical_ids[0] if vertical_ids else None,
            reason=reason_text,
            acted_at=acted_at,
            actor=actor_text,
        )
    return RosterAdminResult(
        committed=True,
        action=action,
        person_id=new_person_id,
        updated=1,
        sessions_revoked=revoked,
        challenges_consumed=consumed,
        reports_repointed=repointed,
    )
