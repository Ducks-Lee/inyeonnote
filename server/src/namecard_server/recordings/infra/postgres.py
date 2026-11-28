"""PostgreSQL 녹음 기록 저장소."""

from datetime import datetime
from typing import Any

from psycopg.errors import ForeignKeyViolation

from namecard_server.recordings.domain import Interrupted, Recording, RecordingMeetingNotFound, RecordingStatus
from namecard_server.shared.db import PostgresDatabase

_COLUMNS = (
    "id, owner_id, meeting_id, status, duration_seconds, transcript, summary, error, created_at, updated_at, "
    "upload_key, billed_minutes, billed_on"
)
_IN_PROGRESS = "('transcribing', 'summarizing')"


def _from_row(row: dict[str, Any]) -> Recording:
    return Recording(
        id=str(row["id"]),
        owner_id=str(row["owner_id"]),
        meeting_id=str(row["meeting_id"]),
        status=RecordingStatus(row["status"]),
        duration_seconds=row["duration_seconds"],
        transcript=row["transcript"],
        summary=row["summary"],
        error=row["error"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        upload_key=None if row["upload_key"] is None else str(row["upload_key"]),
        billed_minutes=row["billed_minutes"],
        billed_on=row["billed_on"],
    )


class PostgresRecordingRepository:
    def __init__(self, db: PostgresDatabase):
        self._db = db

    def try_start(self, recording: Recording) -> bool:
        # 이전 기록이 처리 중이 아닐 때만 새 녹음으로 바꾼다. 한 문장이라 동시에 두 번 올려도 하나만 들어간다
        params = {
            "id": recording.id,
            "owner_id": recording.owner_id,
            "meeting_id": recording.meeting_id,
            "status": recording.status.value,
            "duration": recording.duration_seconds,
            "now": recording.created_at,
            "upload_key": recording.upload_key,
            "billed_minutes": recording.billed_minutes,
            "billed_on": recording.billed_on,
        }
        try:
            with self._db.connection() as conn:
                row = conn.execute(
                    "INSERT INTO meeting_recordings AS r (id, owner_id, meeting_id, status, duration_seconds, "
                    "created_at, updated_at, upload_key, billed_minutes, billed_on) VALUES (%(id)s, %(owner_id)s, "
                    "%(meeting_id)s, %(status)s, %(duration)s, %(now)s, %(now)s, %(upload_key)s, %(billed_minutes)s, "
                    "%(billed_on)s) ON CONFLICT (owner_id, meeting_id) DO UPDATE SET id = EXCLUDED.id, "
                    "status = EXCLUDED.status, duration_seconds = EXCLUDED.duration_seconds, transcript = '', "
                    "summary = '', error = '', created_at = EXCLUDED.created_at, updated_at = EXCLUDED.updated_at, "
                    "upload_key = EXCLUDED.upload_key, billed_minutes = EXCLUDED.billed_minutes, "
                    "billed_on = EXCLUDED.billed_on "
                    f"WHERE r.status NOT IN {_IN_PROGRESS} RETURNING r.id",
                    params,
                ).fetchone()
        except ForeignKeyViolation as e:
            raise RecordingMeetingNotFound() from e
        return row is not None

    def get(self, recording_id: str) -> Recording | None:
        with self._db.connection() as conn:
            row = conn.execute(f"SELECT {_COLUMNS} FROM meeting_recordings WHERE id = %s", (recording_id,)).fetchone()
        return _from_row(row) if row else None

    def get_for_meeting(self, owner_id: str, meeting_id: str) -> Recording | None:
        with self._db.connection() as conn:
            row = conn.execute(
                f"SELECT {_COLUMNS} FROM meeting_recordings WHERE owner_id = %s AND meeting_id = %s",
                (owner_id, meeting_id),
            ).fetchone()
        return _from_row(row) if row else None

    def update(
        self,
        recording_id: str,
        status: RecordingStatus,
        now: datetime,
        *,
        transcript: str | None = None,
        summary: str | None = None,
        error: str = "",
        duration_seconds: int | None = None,
    ) -> bool:
        with self._db.connection() as conn:
            row = conn.execute(
                "UPDATE meeting_recordings SET status = %(status)s, updated_at = %(now)s, error = %(error)s, "
                "transcript = coalesce(%(transcript)s, transcript), summary = coalesce(%(summary)s, summary), "
                "duration_seconds = coalesce(%(duration)s, duration_seconds) WHERE id = %(id)s RETURNING id",
                {
                    "status": status.value,
                    "now": now,
                    "error": error,
                    "transcript": transcript,
                    "summary": summary,
                    "duration": duration_seconds,
                    "id": recording_id,
                },
            ).fetchone()
        return row is not None

    def restart_summary(self, owner_id: str, meeting_id: str, now: datetime) -> Recording | None:
        with self._db.connection() as conn:
            row = conn.execute(
                "UPDATE meeting_recordings SET status = 'summarizing', error = '', updated_at = %s "
                "WHERE owner_id = %s AND meeting_id = %s AND status = 'failed' AND transcript <> '' "
                f"RETURNING {_COLUMNS}",
                (now, owner_id, meeting_id),
            ).fetchone()
        return _from_row(row) if row else None

    def delete_for_meeting(self, owner_id: str, meeting_id: str) -> Recording | None:
        with self._db.connection() as conn:
            row = conn.execute(
                f"DELETE FROM meeting_recordings WHERE owner_id = %s AND meeting_id = %s RETURNING {_COLUMNS}",
                (owner_id, meeting_id),
            ).fetchone()
        return _from_row(row) if row else None

    def in_progress_ids(self) -> set[str]:
        with self._db.connection() as conn:
            rows = conn.execute(f"SELECT id FROM meeting_recordings WHERE status IN {_IN_PROGRESS}").fetchall()
        return {str(r["id"]) for r in rows}

    def mark_interrupted(self, now: datetime, error: str) -> list[Interrupted]:
        # 바꾸기 전 상태(글로 바꾸는 중이었는지)를 함께 돌려받으려고 잠근 줄과 이어서 바꾼다
        with self._db.connection() as conn:
            rows = conn.execute(
                "UPDATE meeting_recordings r SET status = 'failed', error = %s, updated_at = %s "
                f"FROM (SELECT id, status AS was FROM meeting_recordings WHERE status IN {_IN_PROGRESS} FOR UPDATE) o "
                "WHERE r.id = o.id RETURNING r.id, r.owner_id, o.was, r.billed_minutes, r.billed_on",
                (error, now),
            ).fetchall()
        return [
            Interrupted(str(r["id"]), str(r["owner_id"]), r["was"] == "transcribing", r["billed_minutes"], r["billed_on"])
            for r in rows
        ]

    def ids_for_owner(self, owner_id: str) -> list[str]:
        with self._db.connection() as conn:
            rows = conn.execute("SELECT id FROM meeting_recordings WHERE owner_id = %s", (owner_id,)).fetchall()
        return [str(r["id"]) for r in rows]

    def erase_owner(self, owner_id: str) -> None:
        with self._db.connection() as conn:
            conn.execute("DELETE FROM meeting_recordings WHERE owner_id = %s", (owner_id,))
