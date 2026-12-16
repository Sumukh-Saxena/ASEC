"""One-command synthetic demo of the complete pipeline (project demo slice).

``python -m backend demo-pipeline --db <new path>`` creates one fresh fake
database and drives the real services end to end:

    ingest -> per-group clock -> bucket formation -> relevance -> proposals
    -> human review -> tasks -> volunteer work -> cross-vertical approval
    -> notification delivery

Only the two AI boundaries and the push provider are scripted fakes; every
state change goes through the same public service the application uses.
Models are labelled ``demo-scripted`` and their output passes the normal
contract validation.  Nothing here reads a real clock for pipeline timing:
each call receives a fixed instant, so two runs have the same structure and
the same printed counts.  The services that record human-action timestamps
keep using their own implementation clock, so row timestamps are not compared
byte-for-byte; the demo asserts on structure and counts.

Safety gates: the database must be a new path outside the repository, and the
command refuses to run when ``ASEC_PRODUCTION`` is set.  No real Discord or
AI endpoint is contacted.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import TextIO

from backend import approvals, review
from backend import tasks as task_service
from backend.config import (
    PRODUCTION_FLAG_KEY,
    Config,
    load_sqlite_settings,
)
from backend.db.connection import connect
from backend.ingest import MentionEvent, MessageEvent, ingest_message
from backend.notification_delivery import (
    NotificationSettings,
    PushDeliveryError,
    register_endpoint,
    run_delivery_tick,
)
from backend.proposals import (
    ProposalDraft,
    ProposalGenerationRequest,
    ProposalResponse,
)
from backend.relevance import (
    MessageDecision,
    RelevanceRequest,
    RelevanceResponse,
)
from backend.roster import RosterError, require_outside_repository, seed_fake
from backend.worker import run_pipeline_tick

MODEL_ID = "demo-scripted"
MODEL_VERSION = "1.0.0"
PROMPT_VERSION = "demo-prompt"

GROUP_ONE_BASE = "2026-12-01T09:00:00+00:00"
GROUP_TWO_BASE = "2026-12-01T09:10:00+00:00"
GROUP_THREE_BASE = "2026-12-01T09:20:00+00:00"
DELIVERY_AT = "2026-12-01T11:00:00+00:00"


class DemoError(Exception):
    """The demo refused to run, or one of its internal checks failed."""


@dataclass(frozen=True)
class StageCounts:
    """The exact state counts printed after one demo step."""

    name: str
    messages: int
    groups: int
    buckets_open: int
    buckets_processed: int
    buckets_awaiting_recovery: int
    buckets_failed: int
    relevance_relevant: int
    relevance_irrelevant: int
    relevance_failed: int
    proposals_pending: int
    proposals_accepted: int
    proposals_rejected: int
    tasks: int
    assignments_awaiting: int
    assignments_accepted: int
    notifications_pending: int
    notifications_sent: int
    notifications_failed: int
    denials: int


@dataclass(frozen=True)
class DemoResult:
    """What one demo run produced, in the order it happened."""

    database: str
    stages: tuple[StageCounts, ...]
    evidence: tuple[tuple[str, int], ...]
    trace: str

    def stage(self, name: str) -> StageCounts:
        for stage in self.stages:
            if stage.name == name:
                return stage
        raise KeyError(name)

    def evidence_value(self, name: str) -> int:
        for key, value in self.evidence:
            if key == name:
                return value
        raise KeyError(name)


@dataclass(frozen=True)
class _Message:
    tag: str
    sender: str
    offset_seconds: int
    content: str
    decision: str
    mention_rolls: tuple[str, ...] = ()


@dataclass(frozen=True)
class _Group:
    channel: str
    vertical_id: int
    base: str
    messages: tuple[_Message, ...]


_GROUPS: tuple[_Group, ...] = (
    _Group(
        channel="fake-channel-logistics",
        vertical_id=1,
        base=GROUP_ONE_BASE,
        messages=(
            _Message(
                "demo-g1-01",
                "fake-AH-PR-01",
                0,
                "Logistics team, kal subah 8 baje gate 2 par water bottles"
                " stack karne hain. Fake PR Volunteer 01-01 aur"
                " Fake PR Volunteer 01-02, aap dono ye kaam lena.",
                "RELEVANT",
            ),
            _Message(
                "demo-g1-02",
                "fake-VOL-PR-01-01",
                1,
                "Haan sir, main kar lunga.",
                "RELEVANT",
            ),
            _Message(
                "demo-g1-03",
                "fake-VOL-ATS-01-01",
                2,
                "Bhai kal canteen mein biryani thi ya paneer?",
                "IRRELEVANT",
            ),
            _Message(
                "demo-g1-04",
                "fake-VOL-PR-01-01",
                3,
                "Rahul?",
                "RELEVANT",
            ),
            _Message(
                "demo-g1-05",
                "fake-AH-PR-01",
                4,
                "Open call: stage decoration ke liye 2 volunteers chahiye."
                " Interested log niche naam likhe. Number chahiye toh"
                " +1 555 010 0002 par call karo.",
                "RELEVANT",
            ),
            _Message(
                "demo-g1-06",
                "fake-VOL-PR-01-02",
                5,
                "Main interested hoon, mera naam add kar do.",
                "RELEVANT",
            ),
            _Message(
                "demo-g1-07",
                "fake-VOL-ATS-01-01",
                6,
                "Task ko task bol rahe ho, ye toh mazak hai.",
                "IRRELEVANT",
            ),
            _Message(
                "demo-g1-08",
                "fake-AH-PR-01",
                7,
                "Status report: 20 chairs mil gayi, 5 abhi baaki hain.",
                "IRRELEVANT",
            ),
            _Message(
                "demo-g1-09",
                "fake-AH-PR-01",
                8,
                "Fake PR Volunteer 01-01 aur Fake PR Volunteer 02-01, kal 10 baje"
                " tent labels chipkane ka kaam sambhalo.",
                "RELEVANT",
            ),
            _Message(
                "demo-g1-10",
                "fake-AH-PR-01",
                9,
                "Fake PR Volunteer 01-02, cable box ki counting kal shaam karna.",
                "RELEVANT",
            ),
        ),
    ),
    _Group(
        channel="fake-channel-decor",
        vertical_id=2,
        base=GROUP_TWO_BASE,
        messages=(
            _Message(
                "demo-g2-01",
                "fake-AH-ATS-01",
                0,
                "Decor team, Fake ATS Volunteer 01-01 aur Fake ATS Volunteer 01-02,"
                " kal subah drapes lagane ka kaam tum dono karo.",
                "RELEVANT",
            ),
            _Message(
                "demo-g2-02",
                "fake-AH-ATS-01",
                1,
                "Announcement: kal 7 baje sab log main gate par milna, ID"
                " card zaroor laana.",
                "RELEVANT",
            ),
            _Message(
                "demo-g2-03",
                "fake-VOL-ATS-01-01",
                2,
                "Aaj traffic bahut tha, main office pahunchte pahunchte thak"
                " gaya, phir chai peene gaya, phir doston se mila, aur phir"
                " ghar aake so gaya. Kal ka plan kya hai?",
                "IRRELEVANT",
            ),
            _Message(
                "demo-g2-04",
                "fake-AH-ATS-01",
                3,
                "Decoration material shift karne ke liye 2 log chahiye."
                " Interested ho toh naam likho.",
                "RELEVANT",
            ),
            _Message(
                "demo-g2-05",
                "fake-VOL-ATS-01-01",
                4,
                "Main available hoon, mera naam likh lo.",
                "RELEVANT",
            ),
            _Message(
                "demo-g2-06",
                "fake-AH-ATS-01",
                5,
                "PR team se kal ke liye 3 extension boards chahiye."
                " Fake PR AH 01 please confirm.",
                "RELEVANT",
                ("fake-AH-PR-01",),
            ),
            _Message(
                "demo-g2-07",
                "fake-VOL-ATS-01-02",
                6,
                "Aaj lunch mein sabne milke biryani khayi, mast tha.",
                "IRRELEVANT",
            ),
            _Message(
                "demo-g2-08",
                "fake-VOL-ATS-01-02",
                7,
                "Maine apne aap stage saaf kar diya, kisi ne bola nahi tha.",
                "IRRELEVANT",
            ),
            _Message(
                "demo-g2-09",
                "fake-AH-ATS-01",
                8,
                "Decoration material 50 percent load ho gaya hai.",
                "IRRELEVANT",
            ),
            _Message(
                "demo-g2-10",
                "fake-VOL-ATS-01-02",
                9,
                "Main kal free hoon, kuch kaam ho toh bata dena.",
                "RELEVANT",
            ),
        ),
    ),
    _Group(
        channel="fake-channel-food",
        vertical_id=1,
        base=GROUP_THREE_BASE,
        messages=(
            _Message(
                "demo-g3-01",
                "fake-AH-PR-01",
                0,
                "Do kaam: (1) registration desk par 2 log chahiye 9 baje,"
                " (2) parking sign boards lagane ke liye Fake PR Volunteer 02-01"
                " ko 11 baje bhej do.",
                "RELEVANT",
            ),
            _Message(
                "demo-g3-02",
                "fake-VOL-PR-02-01",
                1,
                "Main registration desk par aa jaunga.",
                "RELEVANT",
            ),
            _Message(
                "demo-g3-03",
                "fake-VOL-PR-01-01",
                2,
                "Kal ka weather kaisa rahega, barish hogi kya?",
                "IRRELEVANT",
            ),
            _Message(
                "demo-g3-04",
                "fake-VOL-PR-01-02",
                3,
                "Maine kal ek bahut lambi list banayi thi, usmein sab kuch tha:"
                " snacks, plates, glasses, tissues, naam, numbers, aur bahut"
                " kuch. Phir main use ghar bhool aaya.",
                "IRRELEVANT",
            ),
            _Message(
                "demo-g3-05",
                "fake-VOL-PR-01-01",
                4,
                "Main sham ko free hoon, koi kaam ho toh bata dena.",
                "RELEVANT",
            ),
            _Message(
                "demo-g3-06",
                "fake-VOL-PR-02-01",
                5,
                "Task ka naam sunke hi hasi aa gayi, ye toh mazak hai.",
                "IRRELEVANT",
            ),
            _Message(
                "demo-g3-07",
                "fake-AH-PR-01",
                6,
                "Status report: 12 tables ready hain, 3 ka kaam chal raha hai.",
                "IRRELEVANT",
            ),
            _Message(
                "demo-g3-08",
                "fake-AH-PR-01",
                7,
                "Fake PR Volunteer 01-02, kal subah trash bags check karna.",
                "RELEVANT",
            ),
            _Message(
                "demo-g3-09",
                "fake-AH-PR-01",
                8,
                "Kal ka plan: subah setup, dopahar event, shaam cleanup.",
                "RELEVANT",
            ),
            _Message(
                "demo-g3-10",
                "fake-AH-PR-01",
                9,
                "Fake PR Volunteer 02-01, signage table ki final checking karna.",
                "RELEVANT",
            ),
        ),
    ),
)

def _build_drafts(ids: dict[str, int]) -> dict[str, tuple[ProposalDraft, ...]]:
    def draft(
        tag: str,
        description: str,
        *,
        ptype: str = "TASK",
        mode: str = "EXPLICIT",
        assignees: tuple[str, ...] = (),
        people_needed: int | None = None,
        task_type: str = "INTERNAL",
        responsible: str | None = None,
    ) -> ProposalDraft:
        return ProposalDraft(
            # ``add`` below drops a tag whose message has not been ingested
            # yet; the placeholder id never reaches a request.
            primary_message_id=ids.get(tag, -1),
            ptype=ptype,
            description=description,
            assignment_mode=mode,
            proposed_assignees=assignees,
            people_needed=people_needed,
            task_type=task_type,
            suggested_responsible_vertical=responsible,
        )

    drafts: dict[str, tuple[ProposalDraft, ...]] = {}

    def add(tag: str, *items: ProposalDraft) -> None:
        if tag in ids:
            drafts[tag] = items

    add(
        "demo-g1-01",
        draft(
            "demo-g1-01",
            "Kal subah gate 2 par water bottles stack karna",
            assignees=("Fake PR Volunteer 01-01", "Fake PR Volunteer 01-02"),
        ),
    )
    add(
        "demo-g1-05",
        draft(
            "demo-g1-05",
            "Stage decoration ke liye 2 volunteers",
            mode="OPEN",
            people_needed=2,
        ),
    )
    add(
        "demo-g1-09",
        draft(
            "demo-g1-09",
            "Tent labels chipkane ka kaam",
            assignees=("Fake PR Volunteer 01-01", "Fake PR Volunteer 02-01"),
        ),
    )
    add(
        "demo-g1-10",
        draft(
            "demo-g1-10",
            "Cable box counting",
            assignees=("Fake PR Volunteer 01-02",),
        ),
    )
    add(
        "demo-g2-01",
        draft(
            "demo-g2-01",
            "Kal subah drapes lagana",
            assignees=("Fake ATS Volunteer 01-01", "Fake ATS Volunteer 01-02"),
        ),
    )
    add(
        "demo-g2-02",
        draft(
            "demo-g2-02",
            "Kal 7 baje main gate par sab log milna, ID card laana",
            ptype="ANNOUNCEMENT",
            mode="NONE",
        ),
    )
    add(
        "demo-g2-04",
        draft(
            "demo-g2-04",
            "Decoration material shift karne ke liye 2 log",
            mode="OPEN",
            people_needed=2,
        ),
    )
    add(
        "demo-g2-06",
        draft(
            "demo-g2-06",
            "PR se 3 extension boards",
            assignees=("@m1",),
            task_type="CROSS_VERTICAL",
            responsible="PR",
        ),
    )
    add(
        "demo-g3-01",
        draft(
            "demo-g3-01",
            "Registration desk par 2 log 9 baje",
            mode="OPEN",
            people_needed=2,
        ),
        draft(
            "demo-g3-01",
            "Parking sign boards lagana 11 baje",
            assignees=("Fake PR Volunteer 02-01",),
        ),
    )
    add(
        "demo-g3-08",
        draft(
            "demo-g3-08",
            "Trash bags check karna",
            assignees=("Fake PR Volunteer 01-02",),
        ),
    )
    add(
        "demo-g3-10",
        draft(
            "demo-g3-10",
            "Signage table ki final checking",
            assignees=("Fake PR Volunteer 02-01",),
        ),
    )
    return drafts


class _ScriptedClassifier:
    """A deterministic fake classifier; the first call fails on purpose."""

    def __init__(self, decisions: dict[int, str]) -> None:
        self._decisions = decisions
        self._failures_left = 1

    def update_decisions(self, decisions: dict[int, str]) -> None:
        self._decisions = decisions

    def classify(self, request: RelevanceRequest) -> RelevanceResponse:
        if self._failures_left:
            self._failures_left -= 1
            raise RuntimeError("scripted classifier transport failure")
        decisions = tuple(
            MessageDecision(
                message_id=message.message_id,
                decision=self._decisions[message.message_id],
            )
            for message in request.messages
        )
        return RelevanceResponse(
            model_id=MODEL_ID,
            model_version=MODEL_VERSION,
            prompt_version=PROMPT_VERSION,
            decisions=decisions,
        )


class _ScriptedGenerator:
    """A deterministic fake generator keyed by the candidate message ids."""

    def __init__(
        self,
        tags_by_id: dict[int, str],
        drafts: dict[str, tuple[ProposalDraft, ...]],
    ) -> None:
        self._tags_by_id = tags_by_id
        self._drafts = drafts

    def update(
        self,
        tags_by_id: dict[int, str],
        drafts: dict[str, tuple[ProposalDraft, ...]],
    ) -> None:
        self._tags_by_id = tags_by_id
        self._drafts = drafts

    def generate(self, request: ProposalGenerationRequest) -> ProposalResponse:
        proposals: list[ProposalDraft] = []
        for candidate in request.candidate_messages:
            tag = self._tags_by_id.get(candidate.message_id)
            if tag is None:
                continue
            proposals.extend(self._drafts.get(tag, ()))
        return ProposalResponse(
            model_id=MODEL_ID,
            model_version=MODEL_VERSION,
            prompt_version=PROMPT_VERSION,
            proposals=tuple(proposals),
        )


class _RecordingPushSender:
    """A fake provider that records sends and fails exactly once."""

    def __init__(self) -> None:
        self.failures_left = 1
        self.sent: list[str] = []

    def send(
        self,
        *,
        token: str,
        title: str,
        body: str,
        deep_link: str | None,
        collapse_key: str,
    ) -> str | None:
        if self.failures_left:
            self.failures_left -= 1
            raise PushDeliveryError(permanent=False, provider_code="DEMO")
        self.sent.append(collapse_key)
        return None


def _parse_instant(value: str) -> datetime:
    return datetime.fromisoformat(value)


def _instant(base: str, seconds: int) -> str:
    return (_parse_instant(base) + timedelta(seconds=seconds)).isoformat()


def _scalar(
    connection: sqlite3.Connection,
    sql: str,
    parameters: tuple[object, ...] = (),
) -> int:
    row = connection.execute(sql, parameters).fetchone()
    return 0 if row is None else int(row[0])


def _snapshot(connection: sqlite3.Connection, name: str) -> StageCounts:
    buckets = {
        str(row["processing_state"]): int(row["n"])
        for row in connection.execute(
            "SELECT processing_state, COUNT(*) AS n FROM bucket"
            " GROUP BY processing_state"
        ).fetchall()
    }
    return StageCounts(
        name=name,
        messages=_scalar(connection, "SELECT COUNT(*) FROM source_message"),
        groups=_scalar(connection, "SELECT COUNT(*) FROM source_group"),
        buckets_open=buckets.get("OPEN", 0),
        buckets_processed=buckets.get("PROCESSED", 0),
        buckets_awaiting_recovery=buckets.get("AWAITING_RECOVERY", 0),
        buckets_failed=buckets.get("FAILED", 0),
        relevance_relevant=_scalar(
            connection,
            "SELECT COUNT(DISTINCT message_id) FROM relevance_decision"
            " WHERE decision = 'RELEVANT'",
        ),
        relevance_irrelevant=_scalar(
            connection,
            "SELECT COUNT(DISTINCT message_id) FROM relevance_decision"
            " WHERE decision = 'IRRELEVANT'",
        ),
        relevance_failed=_scalar(
            connection,
            "SELECT COUNT(*) FROM processing_attempt"
            " WHERE stage IN ('RELEVANCE_CLASSIFICATION',"
            " 'RELEVANCE_FALLBACK_CLASSIFICATION')"
            " AND outcome != 'SUCCEEDED'",
        ),
        proposals_pending=_scalar(
            connection,
            "SELECT COUNT(*) FROM proposal"
            " WHERE review_state IN ('PENDING', 'EDITED')",
        ),
        proposals_accepted=_scalar(
            connection,
            "SELECT COUNT(*) FROM proposal WHERE review_state = 'ACCEPTED'",
        ),
        proposals_rejected=_scalar(
            connection,
            "SELECT COUNT(*) FROM proposal WHERE review_state = 'REJECTED'",
        ),
        tasks=_scalar(connection, "SELECT COUNT(*) FROM task"),
        assignments_awaiting=_scalar(
            connection,
            "SELECT COUNT(*) FROM task_assignee"
            " WHERE agreement = 'AWAITING' AND cancelled = 0",
        ),
        assignments_accepted=_scalar(
            connection,
            "SELECT COUNT(*) FROM task_assignee"
            " WHERE agreement = 'ACCEPTED' AND cancelled = 0",
        ),
        notifications_pending=_scalar(
            connection,
            "SELECT COUNT(*) FROM notification"
            " WHERE delivery_state IN ('PENDING', 'SENDING')",
        ),
        notifications_sent=_scalar(
            connection,
            "SELECT COUNT(*) FROM notification WHERE delivery_state = 'SENT'",
        ),
        notifications_failed=_scalar(
            connection,
            "SELECT COUNT(*) FROM notification WHERE delivery_state = 'FAILED'",
        ),
        denials=_scalar(
            connection, "SELECT COUNT(*) FROM authorization_denial"
        ),
    )


def _stage_line(stage: StageCounts) -> str:
    return (
        f"[{stage.name}] messages={stage.messages} groups={stage.groups}"
        f" buckets=OPEN:{stage.buckets_open}"
        f"/PROCESSED:{stage.buckets_processed}"
        f"/AWAITING_RECOVERY:{stage.buckets_awaiting_recovery}"
        f"/FAILED:{stage.buckets_failed}"
        f" relevance=rel:{stage.relevance_relevant}"
        f"/irr:{stage.relevance_irrelevant}/fail:{stage.relevance_failed}"
        f" proposals=pending:{stage.proposals_pending}"
        f"/accepted:{stage.proposals_accepted}"
        f"/rejected:{stage.proposals_rejected}"
        f" tasks={stage.tasks}"
        f" assignments=awaiting:{stage.assignments_awaiting}"
        f"/accepted:{stage.assignments_accepted}"
        f" notifications=pending:{stage.notifications_pending}"
        f"/sent:{stage.notifications_sent}/failed:{stage.notifications_failed}"
        f" denials={stage.denials}"
    )


def _roll_ids(connection: sqlite3.Connection) -> dict[str, int]:
    rows = connection.execute(
        "SELECT roll_number, id, discord_user_id FROM person ORDER BY id"
    ).fetchall()
    return {str(row["roll_number"]): int(row["id"]) for row in rows}


def _discord_ids(connection: sqlite3.Connection) -> dict[str, str]:
    rows = connection.execute(
        "SELECT roll_number, discord_user_id FROM person"
        " WHERE discord_user_id IS NOT NULL"
    ).fetchall()
    return {str(row["roll_number"]): str(row["discord_user_id"]) for row in rows}


def _proposal_ids(
    connection: sqlite3.Connection, tag: str
) -> tuple[int, ...]:
    rows = connection.execute(
        "SELECT p.id FROM proposal AS p"
        " JOIN source_message AS m ON m.id = p.primary_message_id"
        " WHERE m.source_message_id = ? ORDER BY p.id",
        (tag,),
    ).fetchall()
    return tuple(int(row["id"]) for row in rows)


def _proposal_for(
    connection: sqlite3.Connection, tag: str, index: int = 0
) -> int:
    ids = _proposal_ids(connection, tag)
    if len(ids) <= index:
        raise DemoError(f"expected a proposal for {tag!r}")
    return ids[index]


def _task_for(connection: sqlite3.Connection, proposal_id: int) -> int:
    row = connection.execute(
        "SELECT id FROM task WHERE proposal_id = ?", (proposal_id,)
    ).fetchone()
    if row is None:
        raise DemoError(f"proposal {proposal_id} has no task")
    return int(row["id"])


def _ingest_group(
    connection: sqlite3.Connection,
    group: _Group,
    discord: dict[str, str],
    ids: dict[str, int],
) -> None:
    for message in group.messages:
        sender = discord[message.sender]
        timestamp = _instant(group.base, message.offset_seconds)
        outcome = ingest_message(
            connection,
            MessageEvent(
                source="demo",
                source_message_id=message.tag,
                discord_channel_id=group.channel,
                sender_discord_user_id=sender,
                event_timestamp=timestamp,
                received_at=timestamp,
                content=message.content,
                mentions=tuple(
                    MentionEvent(
                        mentioned_discord_user_id=discord[roll],
                        position=index,
                    )
                    for index, roll in enumerate(message.mention_rolls)
                ),
            ),
        )
        ids[message.tag] = outcome.message_id
    with connection:
        connection.execute(
            "UPDATE source_group SET vertical_id = ?"
            " WHERE discord_channel_id = ?",
            (group.vertical_id, group.channel),
        )


def _decisions(
    ids: dict[str, int], groups: tuple[_Group, ...]
) -> dict[int, str]:
    decisions: dict[int, str] = {}
    for group in groups:
        for message in group.messages:
            message_id = ids.get(message.tag)
            if message_id is not None:
                decisions[message_id] = message.decision
    return decisions


def _require_production_off(config: Config) -> None:
    value = config.get(PRODUCTION_FLAG_KEY)
    if value is not None and value.strip() != "":
        raise DemoError(
            "demo-pipeline refused: ASEC_PRODUCTION is set; this command is"
            " development-only"
        )


def _prepare_database(database: str | Path) -> Path:
    try:
        location = require_outside_repository(database, what="database")
    except RosterError as error:
        raise DemoError(f"demo-pipeline refused: {error}") from error
    if location.exists():
        raise DemoError(
            "demo-pipeline refused: the database already exists;"
            " pass a new path"
        )
    return location


def run_demo(
    database: str | Path,
    *,
    config: Config | None = None,
    out: TextIO | None = None,
) -> DemoResult:
    """Create ``database`` and run the whole demo; return counts and the trace.

    Raises :class:`DemoError` for one of the three refusal gates or when an
    internal consistency check fails.  Every write targets ``database`` only.
    """
    settings = Config({}) if config is None else config
    _require_production_off(settings)
    location = _prepare_database(database)
    sqlite_settings = load_sqlite_settings(settings)
    report = seed_fake(location)
    if len(report.rows) != 24 or any(
        row.role == "Admin" for row in report.rows
    ):  # pragma: no cover - seed_fake pins this
        raise DemoError("demo-pipeline expected the 24-person ASEC fake roster")

    lines: list[str] = [
        "ASEC demo pipeline: scripted fake models, real services.",
        "No real Discord or AI endpoint is contacted.",
    ]
    stages: list[StageCounts] = []
    connection = connect(
        location, busy_timeout_ms=sqlite_settings.busy_timeout_ms
    )
    try:
        rolls = _roll_ids(connection)
        discord = _discord_ids(connection)
        ids: dict[str, int] = {}
        drafts = _build_drafts(ids)

        classifier = _ScriptedClassifier({})
        generator = _ScriptedGenerator({}, drafts)

        def refresh_script() -> None:
            nonlocal drafts
            drafts = _build_drafts(ids)
            classifier.update_decisions(_decisions(ids, _GROUPS))
            generator.update(
                {message_id: tag for tag, message_id in ids.items()}, drafts
            )

        def record(name: str) -> None:
            stage = _snapshot(connection, name)
            stages.append(stage)
            lines.append(_stage_line(stage))

        def tick(now: str) -> None:
            run_pipeline_tick(
                connection,
                now=now,
                clock_mode="REPLAY",
                classifier=classifier,
                generator=generator,
            )

        assign_ticks = ("tick-1", "tick-3", "tick-4")
        for index, group in enumerate(_GROUPS, start=1):
            _ingest_group(connection, group, discord, ids)
            refresh_script()
            record(f"ingest-group-{index}")

            # A bucket is born OPEN on the tick that assigns it and only
            # closes on the next tick.  The first bucket therefore needs a
            # settle tick (which also carries the deliberate classifier
            # failure); later buckets are closed by the next group's tick.
            tick(_instant(group.base, 300))
            record(assign_ticks[index - 1])
            if index == 1:
                tick(_instant(group.base, 360))
                record("tick-2")

        # The third bucket was born OPEN on tick-4; this final settle tick
        # closes and processes it so every group reaches PROCESSED.
        tick(_instant(GROUP_THREE_BASE, 360))
        record("tick-5")

        human_actions = _run_human_actions(connection, rolls)
        record("human-actions")
        evidence = list(human_actions)

        delivery_evidence = _run_delivery(connection, record)
        evidence.extend(delivery_evidence)

        lines.extend(_roll_lines(connection))
        lines.append(_serve_command(location))
    finally:
        connection.close()

    trace = "\n".join(lines) + "\n"
    if out is not None:
        out.write(trace)
    return DemoResult(
        database=str(location),
        stages=tuple(stages),
        evidence=tuple(evidence),
        trace=trace,
    )


def _run_human_actions(
    connection: sqlite3.Connection, rolls: dict[str, int]
) -> tuple[tuple[str, int], ...]:
    ah1 = rolls["fake-AH-PR-01"]
    ah2 = rolls["fake-AH-ATS-01"]
    head1 = rolls["fake-HEAD-PR"]
    vol1 = rolls["fake-VOL-PR-01-01"]
    vol2 = rolls["fake-VOL-ATS-01-01"]
    vol3 = rolls["fake-VOL-PR-01-02"]
    vol4 = rolls["fake-VOL-ATS-01-02"]
    vol5 = rolls["fake-VOL-PR-02-01"]

    p1 = _proposal_for(connection, "demo-g1-01")
    p2 = _proposal_for(connection, "demo-g1-05")
    p3 = _proposal_for(connection, "demo-g1-09")
    p4 = _proposal_for(connection, "demo-g2-01")
    p5 = _proposal_for(connection, "demo-g2-02")
    p6 = _proposal_for(connection, "demo-g2-04")
    p7 = _proposal_for(connection, "demo-g2-06")
    p8 = _proposal_for(connection, "demo-g3-01", 0)
    p9 = _proposal_for(connection, "demo-g3-01", 1)
    p11 = _proposal_for(connection, "demo-g1-10")

    # One volunteer tries to review; the refusal must be recorded.
    try:
        review.accept_proposal(
            connection, p2, actor_person_id=vol1, expected_revision_number=0
        )
    except review.ReviewAuthorizationError:
        pass
    else:  # pragma: no cover - the authorization matrix forbids this
        raise DemoError("a volunteer was allowed to accept a proposal")

    review.accept_proposal(
        connection, p1, actor_person_id=ah1, expected_revision_number=0
    )
    task1 = _task_for(connection, p1)
    awaiting = _scalar(
        connection,
        "SELECT COUNT(*) FROM task_assignee"
        " WHERE task_id = ? AND agreement = 'AWAITING' AND cancelled = 0",
        (task1,),
    )
    rahul_proposals = len(_proposal_ids(connection, "demo-g1-04"))
    rahul_tasks = _scalar(
        connection,
        "SELECT COUNT(*) FROM task AS t"
        " LEFT JOIN proposal AS p ON p.id = t.proposal_id"
        " JOIN source_message AS m ON m.id = p.primary_message_id"
        " WHERE m.source_message_id = 'demo-g1-04'",
    )
    if awaiting != 2 or rahul_proposals != 0 or rahul_tasks != 0:
        raise DemoError(
            "the ambiguous follow-up changed assignment state; refusing"
        )

    review.save_proposal_edit(
        connection,
        p3,
        actor_person_id=ah1,
        expected_revision_number=0,
        changes=review.ProposalEdit(
            description="Tent labels chipkane ka kaam, subah 10 baje"
        ),
    )
    review.accept_proposal(
        connection, p3, actor_person_id=ah1, expected_revision_number=1
    )
    for proposal_id, actor in (
        (p2, ah1),
        (p4, ah2),
        (p5, ah2),
        (p6, ah2),
        (p7, ah2),
        (p8, ah1),
        (p9, ah1),
    ):
        review.accept_proposal(
            connection,
            proposal_id,
            actor_person_id=actor,
            expected_revision_number=0,
        )
    review.reject_proposal(
        connection, p11, actor_person_id=ah1, note="Demo rejection"
    )

    approval = connection.execute(
        "SELECT id FROM approval_request WHERE task_id = ?",
        (_task_for(connection, p7),),
    ).fetchone()
    if approval is None:
        raise DemoError("the cross-vertical task has no approval request")
    approvals.decide_request(
        connection,
        int(approval["id"]),
        actor_person_id=head1,
        decision="APPROVED",
        message="Other vertical's approver approved",
    )

    task2 = _task_for(connection, p2)
    task3 = _task_for(connection, p3)
    task4 = _task_for(connection, p4)
    task6 = _task_for(connection, p6)
    task7 = _task_for(connection, p7)
    task8 = _task_for(connection, p8)
    task9 = _task_for(connection, p9)

    for task_id, person_id in (
        (task1, vol1),
        (task1, vol3),
        (task3, vol1),
        (task3, vol5),
        (task4, vol2),
        (task4, vol4),
        (task7, ah1),
        (task9, vol5),
    ):
        task_service.set_agreement(
            connection, task_id, person_id, person_id, "ACCEPTED"
        )
    for task_id, person_id in (
        (task2, vol3),
        (task2, vol5),
        (task6, vol4),
        (task8, vol5),
    ):
        task_service.claim_open_task(connection, task_id, person_id)

    for task_id, person_id in (
        (task1, vol1),
        (task2, vol3),
        (task4, vol2),
        (task6, vol4),
    ):
        task_service.update_work_status(
            connection, task_id, person_id, "IN_PROGRESS"
        )
    for task_id, person_id in (
        (task1, vol1),
        (task2, vol3),
        (task6, vol4),
    ):
        task_service.update_work_status(
            connection, task_id, person_id, "COMPLETED"
        )

    denials = _scalar(connection, "SELECT COUNT(*) FROM authorization_denial")
    return (
        ("rahul_proposals", rahul_proposals),
        ("rahul_tasks", rahul_tasks),
        ("rahul_awaiting_assignments", awaiting),
        ("denial_count", denials),
    )


def _run_delivery(
    connection: sqlite3.Connection,
    record: Callable[[str], None],
) -> tuple[tuple[str, int], ...]:
    rows = connection.execute(
        "SELECT id FROM person WHERE active = 1 ORDER BY id"
    ).fetchall()
    for row in rows:
        person_id = int(row["id"])
        register_endpoint(
            connection,
            person_id=person_id,
            token=f"fake-push-{person_id:04d}",
            now=DELIVERY_AT,
        )
    push = _RecordingPushSender()
    settings = NotificationSettings(
        max_attempts=5,
        backoff_base_seconds=5.0,
        backoff_max_seconds=300.0,
        batch_limit=500,
    )
    first = run_delivery_tick(
        connection, push=push, now=DELIVERY_AT, settings=settings
    )
    record("delivery-1")
    second = run_delivery_tick(
        connection,
        push=push,
        now=_instant(DELIVERY_AT, 10),
        settings=settings,
    )
    record("delivery-2")
    proposal_ready = _scalar(
        connection,
        "SELECT COUNT(*) FROM notification WHERE event_type = 'PROPOSAL_READY'",
    )
    return (
        ("delivery_first_attempt_failures", first.retrying),
        ("delivery_retry_sent", second.sent),
        ("delivery_sent_total", first.sent + second.sent),
        ("proposal_ready_notifications", proposal_ready),
    )


def _roll_lines(connection: sqlite3.Connection) -> list[str]:
    ah1_queue = _scalar(
        connection,
        "SELECT COUNT(*) FROM proposal AS p"
        " JOIN source_message AS m ON m.id = p.primary_message_id"
        " WHERE p.review_state IN ('PENDING', 'EDITED')"
        " AND m.sender_person_id = ("
        "   SELECT id FROM person WHERE roll_number = 'fake-AH-PR-01')",
    )
    ah1_created = _scalar(
        connection,
        "SELECT COUNT(*) FROM task WHERE creator_id = ("
        "   SELECT id FROM person WHERE roll_number = 'fake-AH-PR-01')",
    )
    vol1_tasks = _scalar(
        connection,
        "SELECT COUNT(*) FROM task_assignee WHERE person_id = ("
        "   SELECT id FROM person WHERE roll_number = 'fake-VOL-PR-01-01')"
        " AND agreement != 'DENIED' AND cancelled = 0",
    )
    vol1_open = _scalar(
        connection,
        "SELECT COUNT(*) FROM task WHERE assignment_mode = 'OPEN'"
        " AND responsible_vertical_id = 1 AND cancellation = 'ACTIVE'"
        " AND approval_state IN ('NOT_REQUIRED', 'APPROVED')",
    )
    head1_people = _scalar(
        connection,
        "SELECT COUNT(DISTINCT p.id) FROM person AS p"
        " JOIN person_vertical AS pv ON pv.person_id = p.id"
        " WHERE p.active = 1 AND p.id != ("
        "   SELECT id FROM person WHERE roll_number = 'fake-HEAD-PR')"
        " AND pv.vertical_id = 1",
    )
    head1_tasks = _scalar(
        connection,
        "SELECT COUNT(*) FROM task WHERE cancellation = 'ACTIVE'"
        " AND approval_state IN ('NOT_REQUIRED', 'APPROVED')"
        " AND (responsible_vertical_id = 1 OR source_vertical_id = 1)",
    )
    festival_verticals = _scalar(connection, "SELECT COUNT(*) FROM vertical")
    festival_heads = _scalar(
        connection,
        "SELECT COUNT(*) FROM person WHERE active = 1"
        " AND lower(trim(role)) = 'head'",
    )
    festival_tasks = _scalar(
        connection,
        "SELECT COUNT(*) FROM task WHERE cancellation = 'ACTIVE'"
        " AND approval_state IN ('NOT_REQUIRED', 'APPROVED')",
    )
    return [
        "What to look at after `serve-api --dev-otp`:",
        f"  fake-AH-PR-01: review_queue={ah1_queue} created_tasks={ah1_created}",
        f"  fake-VOL-PR-01-01: own_tasks={vol1_tasks} open_tasks={vol1_open}",
        f"  fake-HEAD-PR: people={head1_people} tasks={head1_tasks}",
        f"  fake-FC-01 / fake-FCO-01: festival overview"
        f" verticals={festival_verticals} heads={festival_heads}"
        f" tasks={festival_tasks}",
        "  fake-AH-ATS-01: cross-vertical request was decided by fake-HEAD-PR",
        "  fake-VOL-ATS-01-01 / fake-VOL-PR-01-02 / fake-VOL-ATS-01-02"
        " / fake-VOL-PR-02-01: agreed, claimed and moved work to completion",
        "Models are scripted fakes (model_id=demo-scripted), not AI.",
    ]


def _serve_command(location: Path) -> str:
    return (
        "Run: $env:ASEC_DB_PATH='"
        + str(location)
        + "'; python -m backend serve-api --dev-otp --port 8765"
    )
