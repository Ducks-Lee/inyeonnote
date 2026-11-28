"""메모리 저장소. 개발과 테스트용이며 서버를 끄면 내용이 사라진다."""

import threading
from dataclasses import replace
from datetime import datetime

from namecard_server.meetings.domain import (
    MAX_ATTENDEES,
    ForgottenMeeting,
    Meeting,
    MovedAttendance,
    ProcessedMeeting,
)


class InMemoryMeetingRepository:
    def __init__(self) -> None:
        self._meetings: dict[str, Meeting] = {}
        self._lock = threading.Lock()

    def add(self, meeting: Meeting) -> None:
        with self._lock:
            self._meetings[meeting.id] = meeting

    def get(self, meeting_id: str, *, owner_id: str) -> Meeting | None:
        with self._lock:
            m = self._meetings.get(meeting_id)
        return m if m is not None and m.owner_id == owner_id else None

    def list_by_owner(self, owner_id: str, card_id: str | None = None) -> list[Meeting]:
        with self._lock:
            found = [
                m
                for m in self._meetings.values()
                if m.owner_id == owner_id and (card_id is None or card_id in m.attendee_ids)
            ]
        return sorted(sorted(found, key=lambda m: m.id), key=lambda m: m.starts_at, reverse=True)

    def update_if_version(self, meeting: Meeting, expected_version: int) -> bool:
        with self._lock:
            current = self._meetings.get(meeting.id)
            if current is None or current.owner_id != meeting.owner_id or current.version != expected_version:
                return False
            self._meetings[meeting.id] = meeting
            return True

    def delete(self, meeting_id: str, *, owner_id: str) -> bool:
        with self._lock:
            m = self._meetings.get(meeting_id)
            if m is None or m.owner_id != owner_id:
                return False
            del self._meetings[meeting_id]
            return True

    def move_attendance(
        self, owner_id: str, source_card_id: str, target_card_id: str, at: datetime
    ) -> list[MovedAttendance]:
        moved: list[MovedAttendance] = []
        with self._lock:
            for m in sorted(self._meetings.values(), key=lambda m: m.id):
                if m.owner_id != owner_id or source_card_id not in m.attendee_ids:
                    continue
                already = target_card_id in m.attendee_ids
                ids = set(m.attendee_ids) - {source_card_id} | {target_card_id}
                self._meetings[m.id] = _bumped(m, ids, at)
                moved.append(MovedAttendance(m.id, already))
        return moved

    def move_attendance_back(
        self, owner_id: str, source_card_id: str, target_card_id: str, moved: list[MovedAttendance], at: datetime
    ) -> None:
        with self._lock:
            for record in moved:
                m = self._meetings.get(record.meeting_id)
                if m is None or m.owner_id != owner_id:
                    continue  # 그사이 회의를 지웠다
                ids = set(m.attendee_ids)
                if record.already_attended:
                    # 사용자가 남긴 명함을 참석자에서 뺐거나, 빈자리를 채워 참석자가 상한이면 건너뛴다
                    if target_card_id in ids and len(ids) < MAX_ATTENDEES:
                        ids.add(source_card_id)
                elif target_card_id in ids and source_card_id not in ids:
                    ids = ids - {target_card_id} | {source_card_id}
                if ids != set(m.attendee_ids):
                    self._meetings[m.id] = _bumped(m, ids, at)

    def remove_card(self, owner_id: str, card_id: str, at: datetime) -> None:
        with self._lock:
            for m in list(self._meetings.values()):
                if m.owner_id == owner_id and card_id in m.attendee_ids:
                    self._meetings[m.id] = _bumped(m, set(m.attendee_ids) - {card_id}, at)


    def erase_owner(self, owner_id: str) -> None:
        with self._lock:
            for meeting_id in [m.id for m in self._meetings.values() if m.owner_id == owner_id]:
                del self._meetings[meeting_id]


def _bumped(m: Meeting, attendee_ids: set[str], at: datetime) -> Meeting:
    """참석자가 바뀐 회의: 판 번호를 올려, 옛 판으로 고치려는 요청이 바뀐 참석자를 덮어쓰지 않게 한다."""
    return replace(m, attendee_ids=tuple(sorted(attendee_ids)), version=m.version + 1, updated_at=at)


class InMemoryMeetingRequests:
    """회의 저장 요청 기록. 명함 모듈의 메모리 기록과는 따로 둔다(PostgreSQL에서는 한 표를 같이 쓴다)."""

    def __init__(self) -> None:
        self._records: dict[tuple[str, str], ProcessedMeeting | ForgottenMeeting] = {}
        self._lock = threading.Lock()

    def find(self, owner_id: str, key: str) -> ProcessedMeeting | ForgottenMeeting | None:
        with self._lock:
            return self._records.get((owner_id, key))

    def save_if_absent(
        self, owner_id: str, key: str, record: ProcessedMeeting
    ) -> ProcessedMeeting | ForgottenMeeting | None:
        with self._lock:
            existing = self._records.get((owner_id, key))
            if existing is not None:
                return existing
            self._records[(owner_id, key)] = record
            return None

    def forget_meeting(self, owner_id: str, meeting_id: str) -> None:
        with self._lock:
            for k, r in list(self._records.items()):
                if k[0] == owner_id and isinstance(r, ProcessedMeeting) and r.response and r.response.id == meeting_id:
                    self._records[k] = ForgottenMeeting()

    def erase_owner(self, owner_id: str) -> None:
        with self._lock:
            for k in [k for k in self._records if k[0] == owner_id]:
                del self._records[k]
