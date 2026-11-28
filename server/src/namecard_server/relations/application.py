"""인맥 관리 흐름: 관계 분류 편집, 명함에 분류 붙이기, 연락 기록, 사람별·기본 알림 설정, 명함 화면의 숫자,
폰이 알림을 계산할 자료. 명함 합치기·삭제·계정 삭제 때 이 모듈의 기록 처리(명함 모듈의 연결 약속 구현)."""

import uuid
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from namecard_server.relations.domain import (
    DEFAULT_GROUPS,
    MAX_GROUPS,
    MAX_GROUPS_PER_CARD,
    MAX_LOGS_PER_REQUEST,
    RECENT_LOGS,
    CardDirectory,
    CardStats,
    Channel,
    ContactLog,
    ContactLogNotFound,
    FieldError,
    Group,
    GroupNotFound,
    MeetingDirectory,
    MovedRelations,
    Notify,
    PersonSetting,
    Preferences,
    RelationCardNotFound,
    RelationRepository,
    RelationValidationError,
    Source,
    card_stats,
    check_channel_source,
    check_contact_date,
    check_interval,
    clean_group_name,
    last_contact,
    meeting_dates_by_card,
    name_taken,
)

# 사용자는 한국에 있다. "오늘"과 회의 날짜는 한국 날짜로 센다
LOCAL_ZONE = ZoneInfo("Asia/Seoul")


def _now() -> datetime:
    return datetime.now(UTC)


def _new_id() -> str:
    return str(uuid.uuid4())


def _is_uuid(value: str) -> bool:
    try:
        return str(uuid.UUID(value)) == value
    except ValueError:
        return False


_UNSET: Any = object()


@dataclass(frozen=True)
class LogEntry:
    """연락 기록 요청 한 줄. id는 폰이 만든 번호(다시 보내도 한 번만 남는다)."""

    id: str
    card_id: str
    contacted_on: date
    channel: Channel
    source: Source


@dataclass(frozen=True)
class GroupsView:
    preferences: Preferences
    groups: list[Group]
    card_counts: dict[str, int]


@dataclass(frozen=True)
class CardRelationView:
    card_id: str
    group_ids: list[str]
    stats: CardStats
    setting: PersonSetting
    recent_logs: list[ContactLog]


@dataclass(frozen=True)
class DigestCard:
    card_id: str
    name: str
    company: str
    created_on: date
    group_ids: list[str]
    last_contact_on: date | None
    setting: PersonSetting


@dataclass(frozen=True)
class Digest:
    """폰이 알림 대상과 "오래 연락 안 한 사람" 목록을 계산할 자료."""

    today: date
    preferences: Preferences
    groups: list[Group]
    cards: list[DigestCard]


class RelationService:
    def __init__(
        self,
        relations: RelationRepository,
        cards: CardDirectory,
        meetings: MeetingDirectory,
        clock: Callable[[], datetime] = _now,
        new_id: Callable[[], str] = _new_id,
        transaction: Callable[[], AbstractContextManager[object]] = nullcontext,
    ):
        self._relations = relations
        self._cards = cards
        self._meetings = meetings
        self._clock = clock
        self._new_id = new_id
        self._transaction = transaction

    def today(self) -> date:
        return self._clock().astimezone(LOCAL_ZONE).date()

    # --- 기본 설정과 분류 ---

    def groups(self, owner_id: str) -> GroupsView:
        """분류 목록. 처음 부르면 사용자 설정과 기본 분류 목록을 만든다."""
        prefs = self._ensure_started(owner_id)
        return GroupsView(prefs, self._sorted_groups(owner_id), self._relations.group_card_counts(owner_id))

    def preferences(self, owner_id: str) -> Preferences:
        return self._ensure_started(owner_id)

    def update_preferences(
        self, owner_id: str, *, enabled: bool | None = None, default_interval_days: int | None = None
    ) -> Preferences:
        errors = check_interval(default_interval_days, "default_interval_days")
        if errors:
            raise RelationValidationError(errors)
        with self._transaction():
            prefs = self._started_locked(owner_id)
            if default_interval_days is not None:
                prefs = replace(prefs, default_interval_days=default_interval_days)
            if enabled is not None and enabled != prefs.enabled:
                # 켤 때마다 켠 날을 새로 적는다. 켜자마자 오래된 사람이 한꺼번에 알림으로 오지 않게 한다
                prefs = replace(prefs, enabled=enabled, enabled_on=self.today() if enabled else prefs.enabled_on)
            self._relations.put_preferences(owner_id, prefs)
            return prefs

    def add_group(self, owner_id: str, name: str, parent_id: str | None = None) -> Group:
        name = clean_group_name(name)
        with self._transaction():
            self._started_locked(owner_id)  # 같은 사용자의 분류 편집을 한 줄로 세운다(이름 중복·개수 확인)
            groups = self._relations.list_groups(owner_id)
            if parent_id is not None:
                parent = self._find(groups, parent_id)
                if parent.parent_id is not None:
                    raise RelationValidationError([FieldError("parent_id", "세부 분류 아래에는 분류를 만들 수 없습니다")])
            if len(groups) >= MAX_GROUPS:
                raise RelationValidationError([FieldError("name", f"분류는 {MAX_GROUPS}개까지 만들 수 있습니다")])
            if name_taken(groups, name, parent_id):
                raise RelationValidationError([FieldError("name", "같은 이름의 분류가 이미 있습니다")])
            siblings = [g.sort_order for g in groups if g.parent_id == parent_id]
            group = Group(
                id=self._new_id(),
                owner_id=owner_id,
                parent_id=parent_id,
                name=name,
                sort_order=(max(siblings) + 1) if siblings else 0,
                interval_days=None,
                notify=Notify.FOLLOW,
                created_at=self._clock(),
            )
            self._relations.add_group(group)
            return group

    def update_group(
        self,
        owner_id: str,
        group_id: str,
        *,
        name: str | None = None,
        interval_days: int | None = _UNSET,
        notify: Notify | None = None,
    ) -> Group:
        """보낸 것만 바꾼다. interval_days에 None을 주면 기간 설정을 지운다(위 단계를 따름)."""
        if interval_days is not _UNSET:
            errors = check_interval(interval_days)
            if errors:
                raise RelationValidationError(errors)
        with self._transaction():
            self._started_locked(owner_id)
            groups = self._relations.list_groups(owner_id)
            group = self._find(groups, group_id)
            if name is not None:
                cleaned = clean_group_name(name)
                if name_taken(groups, cleaned, group.parent_id, except_id=group.id):
                    raise RelationValidationError([FieldError("name", "같은 이름의 분류가 이미 있습니다")])
                group = replace(group, name=cleaned)
            if interval_days is not _UNSET:
                group = replace(group, interval_days=interval_days)
            if notify is not None:
                group = replace(group, notify=notify)
            if not self._relations.update_group(group):
                raise GroupNotFound(group_id)
            return group

    def delete_group(self, owner_id: str, group_id: str) -> None:
        """분류를 지운다. 큰 분류면 세부 분류도 함께. 명함은 지우지 않고 분류만 빠진다."""
        if not _is_uuid(group_id):
            raise GroupNotFound(group_id)
        with self._transaction():
            self._started_locked(owner_id)
            if not self._relations.delete_group(owner_id, group_id):
                raise GroupNotFound(group_id)

    def set_card_groups(self, owner_id: str, card_id: str, group_ids: list[str]) -> list[str]:
        """명함에 붙은 분류를 이 목록으로 바꾼다."""
        wanted = list(dict.fromkeys(group_ids))
        with self._transaction():
            self._hold(owner_id, {card_id})
            # 분류 추가·삭제와 순서를 맞춘다(지우는 중인 분류를 붙이지 않게)
            self._started_locked(owner_id)
            current = self._relations.card_groups(owner_id, card_id).get(card_id, [])
            # 합치기로 한도를 넘은 명함도 줄이는 수정은 받는다
            if len(wanted) > MAX_GROUPS_PER_CARD and len(wanted) > len(current):
                raise RelationValidationError(
                    [FieldError("group_ids", f"한 명함에 분류는 {MAX_GROUPS_PER_CARD}개까지 붙일 수 있습니다")]
                )
            known = {g.id for g in self._relations.list_groups(owner_id)}
            if any(g not in known for g in wanted):
                raise GroupNotFound(",".join(g for g in wanted if g not in known))
            self._relations.set_card_groups(owner_id, card_id, wanted)
        return wanted

    # --- 연락 기록 ---

    def add_logs(self, owner_id: str, entries: list[LogEntry]) -> list[ContactLog]:
        if not entries:
            return []
        if len(entries) > MAX_LOGS_PER_REQUEST:
            raise RelationValidationError(
                [FieldError("entries", f"한 번에 {MAX_LOGS_PER_REQUEST}건까지 기록할 수 있습니다")]
            )
        today = self.today()
        errors: list[FieldError] = []
        for e in entries:
            if not _is_uuid(e.id):
                errors.append(FieldError("id", "기록 번호 모양이 올바르지 않습니다"))
            errors += check_contact_date(e.contacted_on, today)
            errors += check_channel_source(e.channel, e.source)
        if errors:
            raise RelationValidationError(errors)
        now = self._clock()
        logs = [ContactLog(e.id, owner_id, e.card_id, e.contacted_on, e.channel, e.source, now) for e in entries]
        with self._transaction():
            self._hold(owner_id, {e.card_id for e in entries})
            return self._relations.add_logs(logs)

    def record_exchange(self, owner_id: str, card_id: str) -> ContactLog:
        """명함 교환이 끝났을 때 교환 모듈이 부른다. 오늘 날짜, 수단 "교환"으로 남긴다."""
        entry = LogEntry(self._new_id(), card_id, self.today(), Channel.EXCHANGE, Source.EXCHANGE)
        return self.add_logs(owner_id, [entry])[0]

    def delete_log(self, owner_id: str, log_id: str) -> None:
        """[취소]: 방금 남긴 연락 기록을 지운다."""
        if not _is_uuid(log_id) or not self._relations.delete_log(owner_id, log_id):
            raise ContactLogNotFound(log_id)

    # --- 명함 화면 ---

    def card_view(self, owner_id: str, card_id: str) -> CardRelationView:
        self._cards.get(owner_id, card_id)  # 없으면 명함 모듈의 404
        today = self.today()
        logs = self._relations.logs_for_card(owner_id, card_id)
        meeting_dates = self._meeting_dates(owner_id, today, card_id).get(card_id, [])
        groups = self._relations.card_groups(owner_id, card_id).get(card_id, [])
        setting = self._relations.get_setting(owner_id, card_id) or PersonSetting(card_id)
        return CardRelationView(card_id, groups, card_stats(logs, meeting_dates, today), setting, logs[:RECENT_LOGS])

    def update_setting(
        self,
        owner_id: str,
        card_id: str,
        *,
        interval_days: int | None = _UNSET,
        notify: Notify | None = None,
        snooze_until: date | None = _UNSET,
    ) -> PersonSetting:
        """사람별 알림 설정. 보낸 것만 바꾼다. None은 그 설정을 지운다(따름으로)."""
        if interval_days is not _UNSET:
            errors = check_interval(interval_days)
            if errors:
                raise RelationValidationError(errors)
        with self._transaction():
            self._hold(owner_id, {card_id})
            self._started_locked(owner_id)
            setting = self._relations.get_setting(owner_id, card_id) or PersonSetting(card_id)
            if interval_days is not _UNSET:
                setting = replace(setting, interval_days=interval_days)
            if notify is not None:
                setting = replace(setting, notify=notify)
            if snooze_until is not _UNSET:
                setting = replace(setting, snooze_until=snooze_until)
            self._relations.put_setting(owner_id, setting)
            return setting

    # --- 폰이 알림을 계산할 자료 ---

    def digest(self, owner_id: str) -> Digest:
        prefs = self._ensure_started(owner_id)
        today = self.today()
        groups = self._sorted_groups(owner_id)
        card_groups = self._relations.card_groups(owner_id)
        logged = self._relations.last_contacts(owner_id)
        met = self._meeting_dates(owner_id, today)
        settings = self._relations.settings(owner_id)
        cards = []
        for c in self._cards.list_mine(owner_id):
            meeting_last = max(met[c.id]) if met.get(c.id) else None
            candidates = [d for d in (logged.get(c.id), meeting_last) if d is not None]
            cards.append(
                DigestCard(
                    card_id=c.id,
                    name=c.fields.name,
                    company=c.fields.company,
                    created_on=c.created_at.astimezone(LOCAL_ZONE).date(),
                    group_ids=card_groups.get(c.id, []),
                    last_contact_on=max(candidates) if candidates else None,
                    setting=settings.get(c.id) or PersonSetting(c.id),
                )
            )
        return Digest(today, prefs, groups, cards)

    # --- 명함 모듈의 연결 약속(합치기, 되돌리기, 명함 삭제, 계정 삭제). 명함 모듈의 트랜잭션 안에서 불린다 ---

    def move_card_links(self, owner_id: str, source_card_id: str, target_card_id: str) -> list[dict[str, Any]]:
        moved = self._relations.move_card(owner_id, source_card_id, target_card_id)
        return [moved.to_json()]

    def move_card_links_back(
        self, owner_id: str, source_card_id: str, target_card_id: str, moved: list[dict[str, Any]]
    ) -> None:
        for item in moved:
            record = MovedRelations.from_json(item, source_card_id)
            self._relations.move_card_back(owner_id, source_card_id, target_card_id, record)

    def forget_card_links(self, owner_id: str, card_id: str) -> None:
        self._relations.forget_card(owner_id, card_id)

    def forget_owner_links(self, owner_id: str) -> None:
        """계정 삭제: 분류, 연결, 연락 기록, 사람별·기본 설정을 모두 지운다."""
        self._relations.erase_owner(owner_id)

    # ---

    def _ensure_started(self, owner_id: str) -> Preferences:
        prefs = self._relations.get_preferences(owner_id)
        if prefs is not None and prefs.defaults_created:
            return prefs
        with self._transaction():
            return self._started_locked(owner_id)

    def _started_locked(self, owner_id: str) -> Preferences:
        """사용자 설정 줄을 잠그고, 기본 분류를 아직 만들지 않았으면 만든다(지운 기본 분류는 되살리지 않는다)."""
        prefs = self._relations.lock_preferences(owner_id)
        if prefs.defaults_created:
            return prefs
        now = self._clock()
        existing = self._relations.list_groups(owner_id)
        for top_order, (top_name, subs) in enumerate(DEFAULT_GROUPS):
            if name_taken(existing, top_name, None):
                continue
            top = Group(self._new_id(), owner_id, None, top_name, top_order, None, Notify.FOLLOW, now)
            self._relations.add_group(top)
            for sub_order, sub_name in enumerate(subs):
                self._relations.add_group(Group(self._new_id(), owner_id, top.id, sub_name, sub_order, None, Notify.FOLLOW, now))
        prefs = replace(prefs, defaults_created=True)
        self._relations.put_preferences(owner_id, prefs)
        return prefs

    def _sorted_groups(self, owner_id: str) -> list[Group]:
        return sorted(self._relations.list_groups(owner_id), key=lambda g: (g.sort_order, g.created_at, g.name))

    @staticmethod
    def _find(groups: list[Group], group_id: str) -> Group:
        for g in groups:
            if g.id == group_id:
                return g
        raise GroupNotFound(group_id)

    def _hold(self, owner_id: str, card_ids: set[str]) -> None:
        held = self._cards.hold_cards(owner_id, tuple(sorted(card_ids)))
        if card_ids - held:
            raise RelationCardNotFound(",".join(sorted(card_ids - held)))

    def _meeting_dates(self, owner_id: str, today: date, card_id: str | None = None) -> dict[str, list[date]]:
        meetings = self._meetings.list_mine(owner_id, card_id)
        pairs = []
        for m in meetings:
            try:
                zone = ZoneInfo(m.time_zone)
            except (ZoneInfoNotFoundError, ValueError):  # 서버가 저장 때 확인하지만, 읽을 수 없는 이름이면 한국 시간으로 센다
                zone = LOCAL_ZONE
            pairs.append((m.starts_at.astimezone(zone).date(), tuple(m.attendee_ids)))
        return meeting_dates_by_card(pairs, today)


__all__ = ["CardRelationView", "Digest", "DigestCard", "GroupsView", "LogEntry", "RelationService", "last_contact"]
