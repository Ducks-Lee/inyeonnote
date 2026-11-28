"""도메인 계층: 인맥 관리의 기록과 규칙(관계 분류, 연락 기록, 알림 설정, 명함별 연락 숫자), 저장소 약속.

알림 대상 계산은 폰이 한다(인맥 관리 설계안 결정 7). 서버는 계산에 쓸 자료(마지막 연락일, 설정)를 만든다.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from enum import StrEnum
from typing import Any, Protocol

DEFAULT_INTERVAL_DAYS = 90
MIN_INTERVAL_DAYS = 1
MAX_INTERVAL_DAYS = 3650
MAX_GROUP_NAME = 40
MAX_GROUPS = 200
MAX_GROUPS_PER_CARD = 30
MAX_LOGS_PER_REQUEST = 500
RECENT_LOGS = 20  # 명함 화면에 보여 줄 최근 연락 기록 수

# 처음 인맥 관리 화면을 열 때 만드는 기본 분류(기획안 파워포인트의 예시)
DEFAULT_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("동창", ("초등", "중등", "고등", "대학", "대학원")),
    ("거래처", ("구매", "판매", "협의")),
    ("친인척", ("친가", "외가", "처가", "시가")),
    ("파트너", ("회사", "모임")),
)


class Channel(StrEnum):
    CALL = "call"
    SMS = "sms"
    EMAIL = "email"
    KAKAO = "kakao"
    MEET = "meet"  # 직접 만남(회의 기록 없이)
    OTHER = "other"
    NOTICE = "notice"  # 공지. 기록은 남기되 마지막 연락일 계산에서 뺀다
    EXCHANGE = "exchange"  # 명함 교환을 마침(교환 모듈이 남긴다)


class Source(StrEnum):
    BUTTON = "button"  # 명함 화면의 전화·문자·이메일 버튼
    MANUAL = "manual"  # 사용자가 [연락함]으로 직접 남김
    NOTICE = "notice"  # 공지를 보내고 체크함
    EXCHANGE = "exchange"  # 명함 교환이 끝남


class Notify(StrEnum):
    FOLLOW = "follow"  # 위 단계(분류, 기본값)를 따름
    ON = "on"
    OFF = "off"


@dataclass(frozen=True)
class Group:
    id: str
    owner_id: str
    parent_id: str | None
    name: str
    sort_order: int
    interval_days: int | None
    notify: Notify
    created_at: datetime


@dataclass(frozen=True)
class ContactLog:
    id: str
    owner_id: str
    card_id: str
    contacted_on: date
    channel: Channel
    source: Source
    created_at: datetime


@dataclass(frozen=True)
class PersonSetting:
    card_id: str
    interval_days: int | None = None
    notify: Notify = Notify.FOLLOW
    snooze_until: date | None = None

    @property
    def is_default(self) -> bool:
        return self.interval_days is None and self.notify == Notify.FOLLOW and self.snooze_until is None


@dataclass(frozen=True)
class Preferences:
    enabled: bool = False
    default_interval_days: int = DEFAULT_INTERVAL_DAYS
    enabled_on: date | None = None
    defaults_created: bool = False


@dataclass(frozen=True)
class FieldError:
    field: str
    message: str


class RelationValidationError(Exception):
    def __init__(self, errors: list[FieldError]):
        super().__init__("; ".join(f"{e.field}: {e.message}" for e in errors))
        self.errors = errors


class GroupNotFound(Exception):
    pass


class RelationCardNotFound(Exception):
    """대상 명함이 없거나 남의 명함이다."""


class ContactLogNotFound(Exception):
    pass


# --- 입력 확인 ---


def check_interval(value: int | None, field_name: str = "interval_days") -> list[FieldError]:
    if value is None:
        return []
    if not MIN_INTERVAL_DAYS <= value <= MAX_INTERVAL_DAYS:
        return [FieldError(field_name, f"기간은 {MIN_INTERVAL_DAYS}일부터 {MAX_INTERVAL_DAYS}일까지 정할 수 있습니다")]
    return []


def clean_group_name(name: str) -> str:
    cleaned = " ".join(name.split())
    if not cleaned:
        raise RelationValidationError([FieldError("name", "분류 이름을 입력해 주세요")])
    if len(cleaned) > MAX_GROUP_NAME:
        raise RelationValidationError([FieldError("name", f"분류 이름은 {MAX_GROUP_NAME}자까지 쓸 수 있습니다")])
    return cleaned


def name_taken(groups: list[Group], name: str, parent_id: str | None, except_id: str | None = None) -> bool:
    """같은 단계(큰 분류끼리, 같은 큰 분류 안의 세부 분류끼리)에 같은 이름이 있는지."""
    return any(g.name == name and g.parent_id == parent_id and g.id != except_id for g in groups)


def check_contact_date(contacted_on: date, today: date) -> list[FieldError]:
    """미래 날짜는 받지 않는다(폰과 서버의 날짜가 하루 어긋날 수 있어 하루는 봐준다)."""
    if contacted_on > today + timedelta(days=1):
        return [FieldError("contacted_on", "앞으로의 날짜에는 연락을 기록할 수 없습니다")]
    return []


def check_channel_source(channel: Channel, source: Source) -> list[FieldError]:
    if (channel == Channel.NOTICE) != (source == Source.NOTICE):
        return [FieldError("channel", "공지는 공지 기록으로만 남길 수 있습니다")]
    if (channel == Channel.EXCHANGE) != (source == Source.EXCHANGE):
        return [FieldError("channel", "교환 기록은 명함 교환으로만 남습니다")]
    return []


# --- 명함별 연락 숫자 ---


@dataclass(frozen=True)
class CardStats:
    """명함 화면에 보일 숫자. 공지는 연락 횟수와 마지막 연락일에서 뺀다. 회의는 날짜가 지난 것만 센다."""

    last_contact_on: date | None
    meeting_count: int
    contacts_3m: dict[str, int] = field(default_factory=dict)  # 수단별(회의는 "meeting")
    contacts_12m: dict[str, int] = field(default_factory=dict)
    notice_count: int = 0


def meeting_dates_by_card(meetings: list[tuple[date, tuple[str, ...]]], today: date) -> dict[str, list[date]]:
    """(회의 날짜, 참석자 명함 번호들) 목록 → 명함별 회의 날짜. 오늘 뒤의 회의는 빼고 센다(날짜가 지나야 셈)."""
    out: dict[str, list[date]] = {}
    for on, attendees in meetings:
        if on > today:
            continue
        for card_id in attendees:
            out.setdefault(card_id, []).append(on)
    return out


def last_contact(logs: list[ContactLog], meeting_dates: list[date]) -> date | None:
    days = [log.contacted_on for log in logs if log.channel != Channel.NOTICE] + list(meeting_dates)
    return max(days) if days else None


def card_stats(logs: list[ContactLog], meeting_dates: list[date], today: date) -> CardStats:
    since_3m = today - timedelta(days=91)
    since_12m = today - timedelta(days=365)
    c3: dict[str, int] = {}
    c12: dict[str, int] = {}
    notices = 0
    for log in logs:
        if log.channel == Channel.NOTICE:
            notices += 1
            continue
        if log.contacted_on >= since_12m:
            c12[log.channel.value] = c12.get(log.channel.value, 0) + 1
        if log.contacted_on >= since_3m:
            c3[log.channel.value] = c3.get(log.channel.value, 0) + 1
    for on in meeting_dates:
        if on >= since_12m:
            c12["meeting"] = c12.get("meeting", 0) + 1
        if on >= since_3m:
            c3["meeting"] = c3.get("meeting", 0) + 1
    return CardStats(last_contact(logs, meeting_dates), len(meeting_dates), c3, c12, notices)


# --- 명함 합치기와 되돌리기 ---


@dataclass(frozen=True)
class MovedRelations:
    """합칠 때 옮긴 것. 되돌릴 때 원래대로 돌리는 데 쓴다(명함 모듈이 JSON으로 합친 기록에 남긴다)."""

    log_ids: tuple[str, ...] = ()
    source_groups: tuple[str, ...] = ()  # 지울 명함에 붙어 있던 분류(명함이 지워지면 연결도 사라지므로 남겨 둔다)
    added_groups: tuple[str, ...] = ()  # 남길 명함에 새로 붙인 분류(원래 있던 것은 빼고)
    source_setting: PersonSetting | None = None  # 지울 명함의 사람별 설정
    setting_moved: bool = False  # 남길 명함에 설정이 없어 지울 명함의 설정을 옮겼는지

    def to_json(self) -> dict[str, Any]:
        s = self.source_setting
        return {
            "module": "relations",
            "log_ids": list(self.log_ids),
            "source_groups": list(self.source_groups),
            "added_groups": list(self.added_groups),
            "source_setting": None
            if s is None
            else {
                "interval_days": s.interval_days,
                "notify": s.notify.value,
                "snooze_until": s.snooze_until.isoformat() if s.snooze_until else None,
            },
            "setting_moved": self.setting_moved,
        }

    @classmethod
    def from_json(cls, data: dict[str, Any], source_card_id: str) -> MovedRelations:
        raw = data.get("source_setting")
        setting = None
        if raw is not None:
            setting = PersonSetting(
                source_card_id,
                raw.get("interval_days"),
                Notify(raw.get("notify", "follow")),
                date.fromisoformat(raw["snooze_until"]) if raw.get("snooze_until") else None,
            )
        return cls(
            tuple(data.get("log_ids", ())),
            tuple(data.get("source_groups", ())),
            tuple(data.get("added_groups", ())),
            setting,
            bool(data.get("setting_moved", False)),
        )


def with_card(setting: PersonSetting, card_id: str) -> PersonSetting:
    return replace(setting, card_id=card_id)


# --- 다른 모듈에 바라는 것(조립에서 명함·회의 서비스를 넘긴다) ---


class CardDirectory(Protocol):
    def hold_cards(self, owner_id: str, card_ids: tuple[str, ...]) -> set[str]:
        """명함들을 번호 순서로 가볍게 잠그고(지우기·합치기만 막음) 실제로 있는 번호를 돌려준다."""
        ...

    def list_mine(self, owner_id: str) -> list[Any]:
        """내 명함. 각 명함은 id, fields.name, fields.company, created_at을 가진다."""
        ...

    def get(self, owner_id: str, card_id: str) -> Any:
        """없으면 명함 모듈의 '명함 없음' 오류를 낸다."""
        ...


class MeetingDirectory(Protocol):
    def list_mine(self, owner_id: str, card_id: str | None = None) -> list[Any]:
        """내 회의. 각 회의는 starts_at, time_zone, attendee_ids를 가진다."""
        ...


# --- 저장소 약속 ---


class RelationRepository(Protocol):
    """모두 바깥 트랜잭션 안에서 불릴 수 있다. owner_id로 사용자를 나눈다."""

    def get_preferences(self, owner_id: str) -> Preferences | None: ...

    def put_preferences(self, owner_id: str, prefs: Preferences) -> None: ...

    def lock_preferences(self, owner_id: str) -> Preferences:
        """사용자 설정 줄이 없으면 기본값으로 만든 뒤 잠그고 읽는다. 기본 분류를 한 번만 만들기 위해 쓴다."""
        ...

    def list_groups(self, owner_id: str) -> list[Group]: ...

    def add_group(self, group: Group) -> None: ...

    def update_group(self, group: Group) -> bool: ...

    def delete_group(self, owner_id: str, group_id: str) -> bool:
        """분류를 지운다(세부 분류와 명함 연결도 함께)."""
        ...

    def group_card_counts(self, owner_id: str) -> dict[str, int]:
        """분류별로 붙은 명함 수(세부 분류는 자기 수만)."""
        ...

    def card_groups(self, owner_id: str, card_id: str | None = None) -> dict[str, list[str]]:
        """명함별 분류 번호. card_id를 주면 그 명함만."""
        ...

    def set_card_groups(self, owner_id: str, card_id: str, group_ids: list[str]) -> None: ...

    def add_logs(self, logs: list[ContactLog]) -> list[ContactLog]:
        """같은 번호가 이미 있으면 건너뛴다. 새로 넣은 것과 이미 있던 것을 모두 돌려준다(이미 있던 것은 저장된 값)."""
        ...

    def delete_log(self, owner_id: str, log_id: str) -> bool: ...

    def logs_for_card(self, owner_id: str, card_id: str) -> list[ContactLog]:
        """최근 기록부터."""
        ...

    def last_contacts(self, owner_id: str) -> dict[str, date]:
        """명함별 마지막 연락일(공지 제외, 연락 기록만)."""
        ...

    def get_setting(self, owner_id: str, card_id: str) -> PersonSetting | None: ...

    def put_setting(self, owner_id: str, setting: PersonSetting) -> None:
        """기본값과 같으면 줄을 지운다."""
        ...

    def settings(self, owner_id: str) -> dict[str, PersonSetting]: ...

    def move_card(self, owner_id: str, source_card_id: str, target_card_id: str) -> MovedRelations: ...

    def move_card_back(self, owner_id: str, source_card_id: str, target_card_id: str, moved: MovedRelations) -> None: ...

    def forget_card(self, owner_id: str, card_id: str) -> None: ...

    def erase_owner(self, owner_id: str) -> None: ...
