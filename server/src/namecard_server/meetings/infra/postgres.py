"""PostgreSQL 회의 기록 저장소와 처리한 요청 기록(회의 저장 요청)."""

from datetime import datetime
from typing import Any

from psycopg import Connection
from psycopg.errors import ForeignKeyViolation
from psycopg.types.json import Jsonb

from namecard_server.meetings.domain import (
    AttendeeNotFound,
    ForgottenMeeting,
    Meeting,
    MeetingDraft,
    MovedAttendance,
    ProcessedMeeting,
    MAX_ATTENDEES,
)
from namecard_server.shared import processed_requests as processed_window
from namecard_server.shared.db import PostgresDatabase

_KIND_CREATE_MEETING = "create_meeting"
_COLUMNS = "id, owner_id, title, starts_at, ends_at, time_zone, body, summary, version, created_at, updated_at"
# 회의마다 참석자 번호를 정렬된 배열로 함께 읽는다(한 문장이라 회의와 참석자가 같은 시점의 값이다)
_SELECT = (
    f"SELECT {', '.join('m.' + c for c in _COLUMNS.split(', '))}, "
    "coalesce(array_agg(a.card_id ORDER BY a.card_id) FILTER (WHERE a.card_id IS NOT NULL), '{}') AS attendee_ids "
    "FROM meetings m LEFT JOIN meeting_attendees a ON a.meeting_id = m.id "
)


def _meeting_from_row(row: dict[str, Any]) -> Meeting:
    return Meeting(
        id=str(row["id"]),
        owner_id=str(row["owner_id"]),
        title=row["title"],
        starts_at=row["starts_at"],
        ends_at=row["ends_at"],
        time_zone=row["time_zone"],
        body=row["body"],
        summary=row["summary"],
        attendee_ids=tuple(row["attendee_ids"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        version=row["version"],
    )


def _insert_attendees(conn: Connection, meeting: Meeting) -> None:
    for card_id in meeting.attendee_ids:
        conn.execute(
            "INSERT INTO meeting_attendees (meeting_id, card_id, owner_id) VALUES (%s, %s, %s)",
            (meeting.id, card_id, meeting.owner_id),
        )


class PostgresMeetingRepository:
    def __init__(self, db: PostgresDatabase):
        self._db = db

    def add(self, meeting: Meeting) -> None:
        with self._db.connection() as conn:
            try:
                with conn.transaction():  # 참석자 줄이 실패하면 회의도 남기지 않는다(바깥 트랜잭션 안에서는 저장점)
                    conn.execute(
                        f"INSERT INTO meetings ({_COLUMNS}) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                        (
                            meeting.id,
                            meeting.owner_id,
                            meeting.title,
                            meeting.starts_at,
                            meeting.ends_at,
                            meeting.time_zone,
                            meeting.body,
                            meeting.summary,
                            meeting.version,
                            meeting.created_at,
                            meeting.updated_at,
                        ),
                    )
                    _insert_attendees(conn, meeting)
            except ForeignKeyViolation as e:
                # 확인한 뒤 그사이 참석자 명함이 지워졌다
                raise AttendeeNotFound(set()) from e

    def get(self, meeting_id: str, *, owner_id: str) -> Meeting | None:
        with self._db.connection() as conn:
            row = conn.execute(
                _SELECT + "WHERE m.id = %s AND m.owner_id = %s GROUP BY m.id", (meeting_id, owner_id)
            ).fetchone()
        return _meeting_from_row(row) if row else None

    def list_by_owner(self, owner_id: str, card_id: str | None = None) -> list[Meeting]:
        with self._db.connection() as conn:
            if card_id is None:
                rows = conn.execute(
                    _SELECT + "WHERE m.owner_id = %s GROUP BY m.id ORDER BY m.starts_at DESC, m.id", (owner_id,)
                ).fetchall()
            else:
                rows = conn.execute(
                    _SELECT + "WHERE m.owner_id = %s AND EXISTS (SELECT 1 FROM meeting_attendees x "
                    "WHERE x.meeting_id = m.id AND x.owner_id = %s AND x.card_id = %s) "
                    "GROUP BY m.id ORDER BY m.starts_at DESC, m.id",
                    (owner_id, owner_id, card_id),
                ).fetchall()
        return [_meeting_from_row(r) for r in rows]

    def update_if_version(self, meeting: Meeting, expected_version: int) -> bool:
        with self._db.connection() as conn:
            try:
                with conn.transaction():
                    changed = conn.execute(
                        "UPDATE meetings SET title = %s, starts_at = %s, ends_at = %s, time_zone = %s, body = %s, "
                        "summary = %s, version = %s, updated_at = %s "
                        "WHERE id = %s AND owner_id = %s AND version = %s RETURNING 1",
                        (
                            meeting.title,
                            meeting.starts_at,
                            meeting.ends_at,
                            meeting.time_zone,
                            meeting.body,
                            meeting.summary,
                            meeting.version,
                            meeting.updated_at,
                            meeting.id,
                            meeting.owner_id,
                            expected_version,
                        ),
                    ).fetchone()
                    if changed is None:
                        return False
                    conn.execute(
                        "DELETE FROM meeting_attendees WHERE meeting_id = %s AND owner_id = %s AND NOT (card_id = ANY(%s))",
                        (meeting.id, meeting.owner_id, list(meeting.attendee_ids)),
                    )
                    for card_id in meeting.attendee_ids:
                        conn.execute(
                            "INSERT INTO meeting_attendees (meeting_id, card_id, owner_id) VALUES (%s, %s, %s) "
                            "ON CONFLICT DO NOTHING",
                            (meeting.id, card_id, meeting.owner_id),
                        )
            except ForeignKeyViolation as e:
                raise AttendeeNotFound(set()) from e
        return True

    def delete(self, meeting_id: str, *, owner_id: str) -> bool:
        with self._db.connection() as conn:
            return (
                conn.execute(
                    "DELETE FROM meetings WHERE id = %s AND owner_id = %s RETURNING 1", (meeting_id, owner_id)
                ).fetchone()
                is not None
            )

    def erase_owner(self, owner_id: str) -> None:
        with self._db.connection() as conn:
            # 잠금 순서: 명함(부른 쪽이 이미 잠금) → 회의 줄(번호 순) → 참석자 줄(회의를 지우면 연쇄로 지워진다)
            conn.execute("SELECT 1 FROM meetings WHERE owner_id = %s ORDER BY id FOR UPDATE", (owner_id,))
            conn.execute("DELETE FROM meetings WHERE owner_id = %s", (owner_id,))

    def move_attendance(
        self, owner_id: str, source_card_id: str, target_card_id: str, at: datetime
    ) -> list[MovedAttendance]:
        with self._db.connection() as conn:
            # 잠금 순서: 명함(부른 쪽이 이미 잠금) → 회의 줄 → 참석자 줄. 회의 삭제(회의 줄 → 연쇄로 참석자 줄)와 같은 순서다
            _lock_meetings_of_card(conn, owner_id, source_card_id)
            rows = conn.execute(
                "SELECT s.meeting_id, (t.meeting_id IS NOT NULL) AS already "
                "FROM meeting_attendees s LEFT JOIN meeting_attendees t "
                "ON t.meeting_id = s.meeting_id AND t.card_id = %s "
                "WHERE s.owner_id = %s AND s.card_id = %s ORDER BY s.meeting_id FOR UPDATE OF s",
                (target_card_id, owner_id, source_card_id),
            ).fetchall()
            moved = [MovedAttendance(str(r["meeting_id"]), r["already"]) for r in rows]
            for m in moved:
                if m.already_attended:
                    conn.execute(
                        "DELETE FROM meeting_attendees WHERE meeting_id = %s AND card_id = %s AND owner_id = %s",
                        (m.meeting_id, source_card_id, owner_id),
                    )
                else:
                    conn.execute(
                        "UPDATE meeting_attendees SET card_id = %s WHERE meeting_id = %s AND card_id = %s AND owner_id = %s",
                        (target_card_id, m.meeting_id, source_card_id, owner_id),
                    )
            _bump(conn, owner_id, {m.meeting_id for m in moved}, at)
        return moved

    def move_attendance_back(
        self, owner_id: str, source_card_id: str, target_card_id: str, moved: list[MovedAttendance], at: datetime
    ) -> None:
        with self._db.connection() as conn:
            _lock_meetings(conn, owner_id, {m.meeting_id for m in moved})
            changed: set[str] = set()
            for m in moved:
                if m.already_attended:
                    # 회의가 있고 남긴 명함이 아직 참석자일 때만 줄을 더한다(사용자가 참석자에서 뺐으면 건너뛴다).
                    # 그사이 빈자리를 채워 참석자가 상한이면 더하지 않는다(더하면 그 회의를 고칠 수 없게 된다)
                    row = conn.execute(
                        "INSERT INTO meeting_attendees (meeting_id, card_id, owner_id) "
                        "SELECT meeting_id, %s, owner_id FROM meeting_attendees "
                        "WHERE meeting_id = %s AND owner_id = %s AND card_id = %s "
                        "AND (SELECT count(*) FROM meeting_attendees c WHERE c.meeting_id = %s) < %s "
                        "ON CONFLICT DO NOTHING RETURNING meeting_id",
                        (source_card_id, m.meeting_id, owner_id, target_card_id, m.meeting_id, MAX_ATTENDEES),
                    ).fetchone()
                else:
                    # 그사이 남긴 명함을 참석자에서 뺐으면 줄이 없어 건너뛴다
                    row = conn.execute(
                        "UPDATE meeting_attendees SET card_id = %s "
                        "WHERE meeting_id = %s AND card_id = %s AND owner_id = %s "
                        "AND NOT EXISTS (SELECT 1 FROM meeting_attendees x WHERE x.meeting_id = %s AND x.card_id = %s) "
                        "RETURNING meeting_id",
                        (source_card_id, m.meeting_id, target_card_id, owner_id, m.meeting_id, source_card_id),
                    ).fetchone()
                if row is not None:
                    changed.add(m.meeting_id)
            _bump(conn, owner_id, changed, at)

    def remove_card(self, owner_id: str, card_id: str, at: datetime) -> None:
        with self._db.connection() as conn:
            _lock_meetings_of_card(conn, owner_id, card_id)
            rows = conn.execute(
                "DELETE FROM meeting_attendees WHERE owner_id = %s AND card_id = %s RETURNING meeting_id",
                (owner_id, card_id),
            ).fetchall()
            _bump(conn, owner_id, {str(r["meeting_id"]) for r in rows}, at)


def _lock_meetings(conn: Connection, owner_id: str, meeting_ids: set[str]) -> None:
    """회의 줄을 번호 순서로 잠근다. 참석자 줄을 바꾸기 전에 불러 회의 삭제·수정과 잠금 순서를 맞춘다."""
    if meeting_ids:
        conn.execute(
            "SELECT 1 FROM meetings WHERE owner_id = %s AND id = ANY(%s::uuid[]) ORDER BY id FOR UPDATE",
            (owner_id, sorted(meeting_ids)),
        )


def _lock_meetings_of_card(conn: Connection, owner_id: str, card_id: str) -> None:
    """그 명함이 참석한 회의 줄을 잠근다. 부른 쪽이 명함을 이미 잠가서, 그사이 이 명함의 참석자 줄이 새로 생기지 않는다."""
    rows = conn.execute(
        "SELECT meeting_id FROM meeting_attendees WHERE owner_id = %s AND card_id = %s", (owner_id, card_id)
    ).fetchall()
    _lock_meetings(conn, owner_id, {str(r["meeting_id"]) for r in rows})


def _bump(conn: Connection, owner_id: str, meeting_ids: set[str], at: datetime) -> None:
    """참석자가 바뀐 회의의 판 번호를 올린다. 옛 판으로 고치려는 요청이 바뀐 참석자를 덮어쓰지 않게 한다."""
    if meeting_ids:
        conn.execute(
            "UPDATE meetings SET version = version + 1, updated_at = %s WHERE owner_id = %s AND id = ANY(%s::uuid[])",
            (at, owner_id, sorted(meeting_ids)),
        )


def _draft_to_json(d: MeetingDraft) -> dict[str, Any]:
    return {
        "title": d.title,
        "starts_at": d.starts_at.isoformat(),
        "ends_at": d.ends_at.isoformat(),
        "time_zone": d.time_zone,
        "body": d.body,
        "summary": d.summary,
        "attendee_ids": list(d.attendee_ids),
    }


def _draft_from_json(data: dict[str, Any]) -> MeetingDraft:
    return MeetingDraft(
        title=data["title"],
        starts_at=datetime.fromisoformat(data["starts_at"]),
        ends_at=datetime.fromisoformat(data["ends_at"]),
        time_zone=data["time_zone"],
        body=data["body"],
        summary=data["summary"],
        attendee_ids=tuple(data["attendee_ids"]),
    )


def _meeting_to_json(m: Meeting) -> dict[str, Any]:
    return {
        "id": m.id,
        "owner_id": m.owner_id,
        **_draft_to_json(m.draft),
        "created_at": m.created_at.isoformat(),
        "updated_at": m.updated_at.isoformat(),
        "version": m.version,
    }


def _meeting_from_json(data: dict[str, Any]) -> Meeting:
    d = _draft_from_json(data)
    return Meeting(
        id=data["id"],
        owner_id=data["owner_id"],
        title=d.title,
        starts_at=d.starts_at,
        ends_at=d.ends_at,
        time_zone=d.time_zone,
        body=d.body,
        summary=d.summary,
        attendee_ids=d.attendee_ids,
        created_at=datetime.fromisoformat(data["created_at"]),
        updated_at=datetime.fromisoformat(data["updated_at"]),
        version=data["version"],
    )


def _record_from_row(row: dict[str, Any]) -> ProcessedMeeting | ForgottenMeeting:
    if row["request"] is None or row["response"] is None:
        return ForgottenMeeting()
    if row["kind"] != _KIND_CREATE_MEETING:
        return ProcessedMeeting(None, None)  # 다른 모듈의 기록: 같은 요청일 수 없어 409가 된다
    return ProcessedMeeting(_draft_from_json(row["request"]), _meeting_from_json(row["response"]))


class PostgresMeetingRequests:
    def __init__(self, db: PostgresDatabase):
        self._db = db

    def find(self, owner_id: str, key: str) -> ProcessedMeeting | ForgottenMeeting | None:
        with self._db.connection() as conn:
            row = conn.execute(
                "SELECT kind, request, response FROM processed_requests WHERE owner_id = %s AND idempotency_key = %s",
                (owner_id, key),
            ).fetchone()
        return _record_from_row(row) if row else None

    def save_if_absent(
        self, owner_id: str, key: str, record: ProcessedMeeting
    ) -> ProcessedMeeting | ForgottenMeeting | None:
        if record.request is None or record.response is None:
            raise TypeError("저장할 회의 기록이 비어 있습니다")
        # 넣으려다 "이미 있음"이 됐는데 다시 읽기 전에 정리 작업이 그 기록을 지웠으면 비어 있다. 그때는 다시 넣는다
        for _ in range(3):
            with self._db.connection() as conn:
                inserted = conn.execute(
                    "INSERT INTO processed_requests (owner_id, idempotency_key, kind, request, response, meeting_ids) "
                    "VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING RETURNING 1",
                    (
                        owner_id,
                        key,
                        _KIND_CREATE_MEETING,
                        Jsonb(_draft_to_json(record.request)),
                        Jsonb(_meeting_to_json(record.response)),
                        [record.response.id],
                    ),
                ).fetchone()
                if inserted:
                    return None
                row = conn.execute(
                    "SELECT kind, request, response FROM processed_requests WHERE owner_id = %s AND idempotency_key = %s",
                    (owner_id, key),
                ).fetchone()
            if row is not None:
                return _record_from_row(row)
        raise RuntimeError("처리한 요청 기록을 넣지도 읽지도 못했습니다")

    def forget_meeting(self, owner_id: str, meeting_id: str) -> None:
        with self._db.connection() as conn:
            processed_window.forget_by_meeting(conn, owner_id, meeting_id)

    def erase_owner(self, owner_id: str) -> None:
        with self._db.connection() as conn:
            processed_window.delete_by_owner(conn, owner_id)
