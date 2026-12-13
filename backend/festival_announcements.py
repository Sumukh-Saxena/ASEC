"""Direct FC/FCO announcements and their audience-scoped read models (S3)."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from backend.db.connection import transaction
from backend.notification_delivery import fan_out_announcement


class FestivalAnnouncementError(Exception):
    """Base class for festival-announcement failures."""


class FestivalAnnouncementAuthorizationError(FestivalAnnouncementError):
    """The actor is not an active FC/FCO."""


class InvalidFestivalAnnouncementError(FestivalAnnouncementError):
    """The text or selected audience is invalid."""


class FestivalAnnouncementNotFoundError(FestivalAnnouncementError):
    """An audience vertical does not exist."""


@dataclass(frozen=True)
class FestivalAnnouncementView:
    id: int
    sender_person_id: int
    sender_name: str
    content: str
    published_at: str
    vertical_ids: tuple[int, ...]


def _view(connection: sqlite3.Connection, announcement_id: int) -> FestivalAnnouncementView:
    row = connection.execute(
        "SELECT a.id, a.accepted_by, p.name, a.content, a.accepted_at"
        " FROM announcement AS a JOIN person AS p ON p.id = a.accepted_by"
        " WHERE a.id = ? AND a.audience_type = 'FCFCO'",
        (announcement_id,),
    ).fetchone()
    if row is None or row["content"] is None:
        raise FestivalAnnouncementNotFoundError
    verticals = connection.execute(
        "SELECT vertical_id FROM announcement_audience_vertical"
        " WHERE announcement_id = ? ORDER BY vertical_id",
        (announcement_id,),
    ).fetchall()
    return FestivalAnnouncementView(
        id=int(row["id"]),
        sender_person_id=int(row["accepted_by"]),
        sender_name=str(row["name"]),
        content=str(row["content"]),
        published_at=str(row["accepted_at"]),
        vertical_ids=tuple(int(item["vertical_id"]) for item in verticals),
    )


def _actor(connection: sqlite3.Connection, actor_person_id: int) -> None:
    row = connection.execute(
        "SELECT role, active FROM person WHERE id = ?", (actor_person_id,)
    ).fetchone()
    if row is None or not bool(row["active"]) or str(row["role"]).casefold() not in {"fc", "fco"}:
        raise FestivalAnnouncementAuthorizationError


def publish(
    connection: sqlite3.Connection,
    *,
    actor_person_id: int,
    content: str,
    vertical_ids: tuple[int, ...] | None,
    all_verticals: bool,
    now: str,
) -> tuple[FestivalAnnouncementView, int]:
    """Persist one direct announcement, snapshot its audience, and stage fan-out."""
    _actor(connection, actor_person_id)
    if not content.strip() or len(content) > 4000:
        raise InvalidFestivalAnnouncementError
    if all_verticals == (vertical_ids is not None):
        raise InvalidFestivalAnnouncementError
    with transaction(connection):
        if all_verticals:
            selected = tuple(
                int(row["id"])
                for row in connection.execute("SELECT id FROM vertical ORDER BY id")
            )
        else:
            if vertical_ids is None:
                raise InvalidFestivalAnnouncementError
            if not vertical_ids or len(set(vertical_ids)) != len(vertical_ids):
                raise InvalidFestivalAnnouncementError
            selected = tuple(sorted(vertical_ids))
        if not selected:
            raise InvalidFestivalAnnouncementError
        placeholders = ",".join("?" for _ in selected)
        found = connection.execute(
            f"SELECT id FROM vertical WHERE id IN ({placeholders})", selected
        ).fetchall()
        if len(found) != len(selected):
            raise InvalidFestivalAnnouncementError
        cursor = connection.execute(
            "INSERT INTO announcement (proposal_id, accepted_by, accepted_at,"
            " audience_type, audience_vertical_id, audience_ah_person_id, content)"
            " VALUES (NULL, ?, ?, 'FCFCO', NULL, NULL, ?)",
            (actor_person_id, now, content.strip()),
        )
        if cursor.lastrowid is None:
            raise FestivalAnnouncementError("announcement insert returned no id")
        announcement_id = int(cursor.lastrowid)
        connection.executemany(
            "INSERT INTO announcement_audience_vertical (announcement_id, vertical_id)"
            " VALUES (?, ?)",
            [(announcement_id, vertical_id) for vertical_id in selected],
        )
        notified = fan_out_announcement(connection, announcement_id, now=now)
        return _view(connection, announcement_id), notified


def audience_feed(
    connection: sqlite3.Connection, *, actor_person_id: int
) -> tuple[FestivalAnnouncementView, ...]:
    """Return only festival announcements addressed to a current membership."""
    rows = connection.execute(
        "SELECT DISTINCT a.id FROM announcement AS a"
        " JOIN announcement_audience_vertical AS av ON av.announcement_id = a.id"
        " JOIN person_vertical AS pv ON pv.vertical_id = av.vertical_id"
        " JOIN person AS p ON p.id = pv.person_id"
        " WHERE a.audience_type = 'FCFCO' AND p.id = ? AND p.active = 1"
        " ORDER BY a.accepted_at DESC, a.id ASC",
        (actor_person_id,),
    ).fetchall()
    return tuple(_view(connection, int(row["id"])) for row in rows)


def sent_by(
    connection: sqlite3.Connection, *, actor_person_id: int
) -> tuple[FestivalAnnouncementView, ...]:
    """Return direct announcements sent by the active FC/FCO actor."""
    _actor(connection, actor_person_id)
    rows = connection.execute(
        "SELECT id FROM announcement WHERE audience_type = 'FCFCO'"
        " AND accepted_by = ? ORDER BY accepted_at DESC, id DESC",
        (actor_person_id,),
    ).fetchall()
    return tuple(_view(connection, int(row["id"])) for row in rows)
