"""회의 기록 규칙: 입력 검사, 회의와 참석자, 저장소 약속. 다른 계층과 다른 모듈을 모른다."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

MAX_TITLE = 200
MAX_BODY = 20000
MAX_SUMMARY = 5000
MAX_ATTENDEES = 50
MAX_TIME_ZONE = 64
MAX_DURATION = timedelta(days=7)  # 한 회의가 이보다 길면 시각을 잘못 넣은 것으로 본다


@dataclass(frozen=True)
class FieldError:
    field: str
    message: str


class MeetingValidationError(Exception):
    """입력이 규칙에 맞지 않음. 422."""

    def __init__(self, errors: list[FieldError]):
        super().__init__("회의 기록 입력이 올바르지 않습니다")
        self.errors = errors


class MeetingNotFound(Exception):
    """회의가 없거나 남의 회의. 404."""


class MeetingChangedConcurrently(Exception):
    """판 번호가 다름(그사이 다른 곳에서 고침). 409."""


class AttendeeNotFound(Exception):
    """참석자로 보낸 명함 중 내 명함이 아닌 것(없거나 남의 명함)이 있음. 422."""

    def __init__(self, card_ids: set[str]):
        super().__init__("참석자 명함을 찾을 수 없습니다")
        self.card_ids = card_ids


class IdempotencyConflict(Exception):
    """같은 요청 고유 번호로 다른 내용(다른 종류 포함)이 옴. 409."""


class ResultGone(Exception):
    """같은 요청 번호로 만든 회의가 그 뒤 지워져 처음 결과를 돌려줄 수 없음. 410."""


@dataclass(frozen=True)
class MeetingDraft:
    """사용자가 보낸 회의 내용. checked()를 거치면 시각은 UTC, 참석자는 중복을 뺀 정렬 순서가 된다."""

    title: str
    starts_at: datetime
    ends_at: datetime
    time_zone: str
    body: str = ""
    summary: str = ""
    attendee_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class Meeting:
    id: str
    owner_id: str
    title: str
    starts_at: datetime
    ends_at: datetime
    time_zone: str
    body: str
    summary: str
    attendee_ids: tuple[str, ...]
    created_at: datetime
    updated_at: datetime
    version: int = 1

    @property
    def draft(self) -> MeetingDraft:
        return MeetingDraft(
            self.title, self.starts_at, self.ends_at, self.time_zone, self.body, self.summary, self.attendee_ids
        )


def checked(draft: MeetingDraft) -> MeetingDraft:
    """입력을 검사하고 정리한 값을 돌려준다. 틀린 칸이 있으면 모두 모아 MeetingValidationError."""
    errors: list[FieldError] = []
    title = draft.title.strip()
    if not title:
        errors.append(FieldError("title", "제목을 입력해 주세요"))
    elif len(title) > MAX_TITLE:
        errors.append(FieldError("title", f"제목은 {MAX_TITLE}자까지 쓸 수 있습니다"))
    if len(draft.body) > MAX_BODY:
        errors.append(FieldError("body", f"내용은 {MAX_BODY}자까지 쓸 수 있습니다"))
    if len(draft.summary) > MAX_SUMMARY:
        errors.append(FieldError("summary", f"요약은 {MAX_SUMMARY}자까지 쓸 수 있습니다"))

    starts, ends = draft.starts_at, draft.ends_at
    if starts.tzinfo is None or ends.tzinfo is None:
        errors.append(FieldError("starts_at", "시각에 시간대(예: +09:00)를 붙여 주세요"))
    else:
        starts, ends = starts.astimezone(UTC), ends.astimezone(UTC)
        if ends < starts:
            errors.append(FieldError("ends_at", "끝나는 시각이 시작 시각보다 앞입니다"))
        elif ends - starts > MAX_DURATION:
            errors.append(FieldError("ends_at", "회의 시간은 7일을 넘을 수 없습니다"))

    time_zone = draft.time_zone.strip()
    if not is_time_zone(time_zone):
        errors.append(FieldError("time_zone", "알 수 없는 시간대입니다(예: Asia/Seoul)"))

    attendees = tuple(sorted(set(draft.attendee_ids)))
    if len(attendees) > MAX_ATTENDEES:
        errors.append(FieldError("attendee_ids", f"참석자는 {MAX_ATTENDEES}명까지 넣을 수 있습니다"))
    if any(not a for a in attendees):
        errors.append(FieldError("attendee_ids", "빈 명함 번호가 있습니다"))

    if errors:
        raise MeetingValidationError(errors)
    return MeetingDraft(title, starts, ends, time_zone, draft.body, draft.summary, attendees)


def is_time_zone(name: str) -> bool:
    """IANA 시간대 이름인지(예: Asia/Seoul). 파일 경로처럼 보이는 값은 받지 않는다."""
    if not name or len(name) > MAX_TIME_ZONE or name.startswith("/") or ".." in name or "\\" in name:
        return False
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return False
    return True


# --- 명함을 합칠 때 참석자 줄 옮기기 (회의 기록 쪽 규칙) ---


@dataclass(frozen=True)
class MovedAttendance:
    """합칠 때 옮긴 참석자 줄 하나. already_attended: 남긴 명함이 원래부터 그 회의의 참석자였는지.
    - False면 지운 명함의 줄을 남긴 명함으로 바꿨다. 되돌릴 때 다시 지운(되살린) 명함으로 바꾼다.
    - True면 줄이 겹쳐 지운 명함의 줄만 없앴다. 되돌릴 때 되살린 명함의 줄을 하나 더한다."""

    meeting_id: str
    already_attended: bool

    def to_json(self) -> dict[str, Any]:
        return {"meeting_id": self.meeting_id, "already_attended": self.already_attended}

    @staticmethod
    def from_json(data: dict[str, Any]) -> "MovedAttendance":
        return MovedAttendance(str(data["meeting_id"]), bool(data["already_attended"]))


# --- 처리한 요청 기록 ---


@dataclass(frozen=True)
class ProcessedMeeting:
    """같은 요청 고유 번호로 다시 온 회의 저장 요청에 처음 결과를 돌려주기 위한 기록."""

    request: MeetingDraft | None  # None이면 다른 모듈(명함 등)이 같은 번호로 남긴 기록
    response: Meeting | None


@dataclass(frozen=True)
class ForgottenMeeting:
    """회의를 그 뒤 지워 사본을 비운 기록. 같은 번호로 다시 오면 ResultGone."""


# --- 저장소 약속 ---


class MeetingRepository(Protocol):
    def add(self, meeting: Meeting) -> None:
        """회의와 참석자 줄을 함께 저장한다."""
        ...

    def get(self, meeting_id: str, *, owner_id: str) -> Meeting | None: ...

    def list_by_owner(self, owner_id: str, card_id: str | None = None) -> list[Meeting]:
        """내 회의(시작 시각이 늦은 것부터). card_id가 있으면 그 명함이 참석한 회의만."""
        ...

    def update_if_version(self, meeting: Meeting, expected_version: int) -> bool:
        """판 번호가 expected_version일 때만 회의 칸과 참석자 줄을 바꾼다. 바꿨으면 True."""
        ...

    def delete(self, meeting_id: str, *, owner_id: str) -> bool:
        """회의와 참석자 줄을 지운다. 지웠으면 True."""
        ...

    def move_attendance(
        self, owner_id: str, source_card_id: str, target_card_id: str, at: datetime
    ) -> list[MovedAttendance]:
        """참석자 줄이 바뀐 회의는 판 번호(version)를 올리고 고친 시각을 at으로 한다(아래 둘도 같다).
        source 명함의 참석자 줄을 target 명함으로 옮긴다. 이미 target이 참석한 회의는 source 줄만 지운다."""
        ...

    def move_attendance_back(
        self, owner_id: str, source_card_id: str, target_card_id: str, moved: list[MovedAttendance], at: datetime
    ) -> None:
        """move_attendance를 되돌린다. 그사이 회의를 지웠거나 참석자에서 뺐으면 건너뛴다."""
        ...

    def remove_card(self, owner_id: str, card_id: str, at: datetime) -> None:
        """명함을 지울 때 그 명함의 참석자 줄을 지운다(회의는 남는다)."""
        ...

    def erase_owner(self, owner_id: str) -> None:
        """계정 삭제용. 그 사용자의 회의와 참석자 줄을 모두 지운다."""
        ...


class MeetingRequests(Protocol):
    """처리한 요청 기록(여러 모듈이 같이 쓰는 표) 중 회의 저장 기록."""

    def find(self, owner_id: str, key: str) -> ProcessedMeeting | ForgottenMeeting | None: ...

    def save_if_absent(
        self, owner_id: str, key: str, record: ProcessedMeeting
    ) -> ProcessedMeeting | ForgottenMeeting | None:
        """처음 보는 번호면 저장하고 None. 이미 있으면 기존 기록."""
        ...

    def forget_meeting(self, owner_id: str, meeting_id: str) -> None:
        """그 회의 내용이 담긴 기록의 사본을 비운다. 회의를 지우는 트랜잭션 안에서 부른다."""
        ...

    def erase_owner(self, owner_id: str) -> None:
        """계정 삭제용. 그 사용자의 처리한 요청 기록을 모두 지운다."""
        ...


class CardDirectory(Protocol):
    """참석자로 받은 명함 번호가 내 명함인지 확인하는 창구. 조립에서 명함 모듈 창구로 만든다."""

    def hold_cards(self, owner_id: str, card_ids: tuple[str, ...]) -> set[str]:
        """트랜잭션 안에서 명함들을 가볍게 잠그고 실제로 있는 내 명함 번호를 돌려준다(합치기와 같은 잠금 순서)."""
        ...


@dataclass(frozen=True)
class MeetingChanges:
    """회의 고치기. None인 칸은 그대로 둔다."""

    title: str | None = None
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    time_zone: str | None = None
    body: str | None = None
    summary: str | None = None
    attendee_ids: tuple[str, ...] | None = None

    def applied_to(self, draft: MeetingDraft) -> MeetingDraft:
        return MeetingDraft(
            title=draft.title if self.title is None else self.title,
            starts_at=draft.starts_at if self.starts_at is None else self.starts_at,
            ends_at=draft.ends_at if self.ends_at is None else self.ends_at,
            time_zone=draft.time_zone if self.time_zone is None else self.time_zone,
            body=draft.body if self.body is None else self.body,
            summary=draft.summary if self.summary is None else self.summary,
            attendee_ids=draft.attendee_ids if self.attendee_ids is None else self.attendee_ids,
        )
