"""메모리 녹음 기록 저장소와 바로 도는 작업 실행기. 데이터베이스 없이 서버를 켤 때와 테스트에 쓴다."""

import threading
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime

from namecard_server.recordings.domain import Interrupted, Recording, RecordingStatus


class InMemoryRecordingRepository:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._by_meeting: dict[tuple[str, str], Recording] = {}

    def try_start(self, recording: Recording) -> bool:
        key = (recording.owner_id, recording.meeting_id)
        with self._lock:
            earlier = self._by_meeting.get(key)
            if earlier is not None and earlier.status.in_progress:
                return False
            self._by_meeting[key] = recording
            return True

    def get(self, recording_id: str) -> Recording | None:
        with self._lock:
            return self._find(recording_id)

    def get_for_meeting(self, owner_id: str, meeting_id: str) -> Recording | None:
        with self._lock:
            return self._by_meeting.get((owner_id, meeting_id))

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
        with self._lock:
            found = self._find(recording_id)
            if found is None:
                return False
            changed = replace(
                found,
                status=status,
                updated_at=now,
                error=error,
                transcript=found.transcript if transcript is None else transcript,
                summary=found.summary if summary is None else summary,
                duration_seconds=found.duration_seconds if duration_seconds is None else duration_seconds,
            )
            self._by_meeting[(found.owner_id, found.meeting_id)] = changed
            return True

    def restart_summary(self, owner_id: str, meeting_id: str, now: datetime) -> Recording | None:
        key = (owner_id, meeting_id)
        with self._lock:
            found = self._by_meeting.get(key)
            if found is None or found.status != RecordingStatus.FAILED or not found.transcript:
                return None
            changed = replace(found, status=RecordingStatus.SUMMARIZING, error="", updated_at=now)
            self._by_meeting[key] = changed
            return changed

    def delete_for_meeting(self, owner_id: str, meeting_id: str) -> Recording | None:
        with self._lock:
            return self._by_meeting.pop((owner_id, meeting_id), None)

    def in_progress_ids(self) -> set[str]:
        with self._lock:
            return {r.id for r in self._by_meeting.values() if r.status.in_progress}

    def mark_interrupted(self, now: datetime, error: str) -> list[Interrupted]:
        with self._lock:
            found = []
            for key, r in self._by_meeting.items():
                if r.status.in_progress:
                    self._by_meeting[key] = replace(r, status=RecordingStatus.FAILED, error=error, updated_at=now)
                    found.append(
                        Interrupted(
                            r.id, r.owner_id, r.status == RecordingStatus.TRANSCRIBING, r.billed_minutes, r.billed_on
                        )
                    )
            return found

    def ids_for_owner(self, owner_id: str) -> list[str]:
        with self._lock:
            return [r.id for (owner, _), r in self._by_meeting.items() if owner == owner_id]

    def erase_owner(self, owner_id: str) -> None:
        with self._lock:
            for key in [k for k in self._by_meeting if k[0] == owner_id]:
                del self._by_meeting[key]

    def _find(self, recording_id: str) -> Recording | None:
        return next((r for r in self._by_meeting.values() if r.id == recording_id), None)


class InlineJobRunner:
    """맡긴 작업을 그 자리에서 바로 돌린다(테스트용)."""

    def submit(self, job: Callable[[], None]) -> None:
        job()
