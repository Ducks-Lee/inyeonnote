"""회의 기록 저장·목록·조회·수정·삭제 흐름과, 명함 합치기·삭제 때 참석자 줄 처리."""

import uuid
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from namecard_server.meetings.domain import (
    AttendeeNotFound,
    CardDirectory,
    ForgottenMeeting,
    IdempotencyConflict,
    Meeting,
    MeetingChangedConcurrently,
    MeetingChanges,
    MeetingDraft,
    MeetingNotFound,
    MeetingRepository,
    MeetingRequests,
    MovedAttendance,
    ProcessedMeeting,
    ResultGone,
    checked,
)


def _now() -> datetime:
    return datetime.now(UTC)


def _new_id() -> str:
    return str(uuid.uuid4())


def _is_canonical_uuid(value: str) -> bool:
    """회의 번호는 서버가 표준 uuid 모양으로만 내준다. 다른 모양은 데이터베이스에 보내기 전에 404로 거절한다."""
    try:
        return str(uuid.UUID(value)) == value
    except ValueError:
        return False


class _ReplayInstead(Exception):
    def __init__(self, earlier: ProcessedMeeting | ForgottenMeeting):
        super().__init__()
        self.earlier = earlier


class MeetingService:
    def __init__(
        self,
        meetings: MeetingRepository,
        requests: MeetingRequests,
        cards: CardDirectory,
        clock: Callable[[], datetime] = _now,
        new_id: Callable[[], str] = _new_id,
        transaction: Callable[[], AbstractContextManager[object]] = nullcontext,
    ):
        self._meetings = meetings
        self._requests = requests
        self._cards = cards
        self._clock = clock
        self._new_id = new_id
        self._transaction = transaction
        # 회의를 지운 뒤 함께 지울 다른 모듈의 기록(예: 회의 녹음). (주인, 회의 번호)를 받는다
        self._delete_listeners: list[Callable[[str, str], None]] = []

    def add_delete_listener(self, listener: Callable[[str, str], None]) -> None:
        """회의를 지울 때 같은 트랜잭션 안에서 부를 함수를 붙인다. 서버 조립(main.py)이 부른다."""
        self._delete_listeners.append(listener)

    def create(self, owner_id: str, draft: MeetingDraft, idempotency_key: str | None = None) -> Meeting:
        cleaned = checked(draft)
        if idempotency_key:
            # 다시 보낸 요청이면 명함 상태와 상관없이 처음 결과를 돌려준다
            earlier = self._requests.find(owner_id, idempotency_key)
            if earlier is not None:
                return self._replayed(earlier, cleaned)
        now = self._clock()
        meeting = Meeting(
            id=self._new_id(),
            owner_id=owner_id,
            title=cleaned.title,
            starts_at=cleaned.starts_at,
            ends_at=cleaned.ends_at,
            time_zone=cleaned.time_zone,
            body=cleaned.body,
            summary=cleaned.summary,
            attendee_ids=cleaned.attendee_ids,
            created_at=now,
            updated_at=now,
        )
        try:
            with self._transaction():
                # 참석자 명함을 잠근 채 확인하고 저장한다. 확인과 저장 사이에 명함이 지워질 틈이 없다
                self._hold_attendees(owner_id, set(cleaned.attendee_ids), cleaned.attendee_ids)
                self._meetings.add(meeting)
                if idempotency_key:
                    earlier = self._requests.save_if_absent(
                        owner_id, idempotency_key, ProcessedMeeting(cleaned, meeting)
                    )
                    if earlier is not None:
                        # 같은 번호의 요청이 먼저 저장했다. 트랜잭션을 되돌리고(메모리는 직접 지우고) 처음 결과를 돌려준다
                        self._meetings.delete(meeting.id, owner_id=owner_id)
                        raise _ReplayInstead(earlier)
        except _ReplayInstead as replay:
            return self._replayed(replay.earlier, cleaned)
        return meeting

    def list_mine(self, owner_id: str, card_id: str | None = None) -> list[Meeting]:
        return self._meetings.list_by_owner(owner_id, card_id)

    def latest_with_card(self, owner_id: str, card_id: str) -> Meeting | None:
        """그 명함과 한 가장 최근 회의(시작 시각 기준). 인맥 관리의 "마지막 연락"에 쓸 창구."""
        found = self._meetings.list_by_owner(owner_id, card_id)
        return found[0] if found else None

    def get(self, owner_id: str, meeting_id: str) -> Meeting:
        if not _is_canonical_uuid(meeting_id):
            raise MeetingNotFound()
        meeting = self._meetings.get(meeting_id, owner_id=owner_id)
        if meeting is None or meeting.owner_id != owner_id:
            raise MeetingNotFound()
        return meeting

    def title_of(self, owner_id: str, meeting_id: str) -> str | None:
        """내 회의면 제목, 없거나 남의 회의면 None. 회의 녹음 모듈이 회의 확인에 쓴다."""
        try:
            return self.get(owner_id, meeting_id).title
        except MeetingNotFound:
            return None

    def update(self, owner_id: str, meeting_id: str, changes: MeetingChanges, expected_version: int) -> Meeting:
        meeting = self.get(owner_id, meeting_id)
        if meeting.version != expected_version:
            raise MeetingChangedConcurrently()
        cleaned = checked(changes.applied_to(meeting.draft))
        added = set(cleaned.attendee_ids) - set(meeting.attendee_ids)
        updated = replace(
            meeting,
            title=cleaned.title,
            starts_at=cleaned.starts_at,
            ends_at=cleaned.ends_at,
            time_zone=cleaned.time_zone,
            body=cleaned.body,
            summary=cleaned.summary,
            attendee_ids=cleaned.attendee_ids,
            updated_at=self._clock(),
            version=meeting.version + 1,
        )
        with self._transaction():
            # 회의 줄을 건드리기 전에 옛·새 참석자 명함을 먼저 잠근다. 합치기도 "명함 먼저"라 서로 기다리다 멈추지 않는다.
            # 잠근 채로 새로 넣은 참석자가 있는지 확인하니, 확인과 저장 사이에 명함이 지워질 틈도 없다
            self._hold_attendees(owner_id, added, tuple(set(meeting.attendee_ids) | added))
            if not self._meetings.update_if_version(updated, expected_version=meeting.version):
                self.get(owner_id, meeting_id)  # 지워졌으면 MeetingNotFound
                raise MeetingChangedConcurrently()
        return updated

    def delete(self, owner_id: str, meeting_id: str) -> None:
        with self._transaction():
            meeting = self.get(owner_id, meeting_id)
            # 잠금 순서를 "명함 → 회의 → 참석자"로 맞춘다(합치기·명함 삭제와 같은 순서)
            self._cards.hold_cards(owner_id, tuple(sorted(meeting.attendee_ids)))
            # 회의에 붙은 기록(회의 녹음 등)을 먼저 지우게 한다. 회의를 먼저 지우면 데이터베이스의 연쇄 삭제로
            # 그 기록이 사라져, 녹음 모듈이 지울 녹음 파일 번호를 알 수 없다. 트랜잭션 안이라 실패하면 함께 되돌아간다
            for listener in self._delete_listeners:
                listener(owner_id, meeting_id)
            if not self._meetings.delete(meeting_id, owner_id=owner_id):
                raise MeetingNotFound()
            self._requests.forget_meeting(owner_id, meeting_id)

    # --- 명함 모듈이 부르는 창구(CardLinks 약속). 명함 모듈의 트랜잭션 안에서 불린다 ---

    def move_card_links(self, owner_id: str, source_card_id: str, target_card_id: str) -> list[dict[str, Any]]:
        moved = self._meetings.move_attendance(owner_id, source_card_id, target_card_id, self._clock())
        return [m.to_json() for m in moved]

    def move_card_links_back(
        self, owner_id: str, source_card_id: str, target_card_id: str, moved: list[dict[str, Any]]
    ) -> None:
        records = [MovedAttendance.from_json(m) for m in moved]
        self._meetings.move_attendance_back(owner_id, source_card_id, target_card_id, records, self._clock())

    def forget_card_links(self, owner_id: str, card_id: str) -> None:
        self._meetings.remove_card(owner_id, card_id, self._clock())

    def forget_owner_links(self, owner_id: str) -> None:
        """계정 삭제: 그 사용자의 회의, 참석자 줄, 회의 저장 기록을 지운다. 명함 모듈이 명함을 잠근 뒤 부른다."""
        self._meetings.erase_owner(owner_id)
        self._requests.erase_owner(owner_id)

    # ---

    def _hold_attendees(self, owner_id: str, must_exist: set[str], card_ids: tuple[str, ...]) -> None:
        """card_ids 명함들을 번호 순서로 가볍게 잠그고, must_exist 중 없는(또는 남의) 명함이 있으면 거절한다."""
        if not card_ids:
            return
        held = self._cards.hold_cards(owner_id, tuple(sorted(set(card_ids))))
        missing = must_exist - held
        if missing:
            raise AttendeeNotFound(missing)

    @staticmethod
    def _replayed(earlier: ProcessedMeeting | ForgottenMeeting, request: MeetingDraft) -> Meeting:
        if isinstance(earlier, ForgottenMeeting):
            raise ResultGone()
        if earlier.request != request or earlier.response is None:
            raise IdempotencyConflict()
        return earlier.response
