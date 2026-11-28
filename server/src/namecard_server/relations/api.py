"""인맥 관리 주소: 관계 분류, 명함에 분류 붙이기, 연락 기록, 알림 설정, 명함 화면 숫자, 폰 알림 계산 자료."""

from datetime import date
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, Path, Request, Response, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator

from namecard_server.accounts import current_account_id
from namecard_server.relations.application import (
    CardRelationView,
    Digest,
    GroupsView,
    LogEntry,
    RelationService,
)
from namecard_server.relations.domain import (
    MAX_GROUP_NAME,
    MAX_GROUPS_PER_CARD,
    MAX_INTERVAL_DAYS,
    MAX_LOGS_PER_REQUEST,
    MIN_INTERVAL_DAYS,
    Channel,
    ContactLog,
    ContactLogNotFound,
    Group,
    GroupNotFound,
    Notify,
    PersonSetting,
    Preferences,
    RelationCardNotFound,
    RelationValidationError,
    Source,
)
from namecard_server.shared.errors import ERROR_RESPONSES, error_response

router = APIRouter(prefix="/relations", tags=["relations"], responses=ERROR_RESPONSES)

_STRICT = ConfigDict(extra="forbid")
_CARD_ID = r"^[0-9A-Za-z_-]{1,64}$"
NotifyValue = Literal["follow", "on", "off"]


def relation_service(request: Request) -> RelationService:
    return request.app.state.relation_service


def current_owner(account_id: UUID = Depends(current_account_id)) -> str:
    return str(account_id)


def _no_null(model: BaseModel, allowed: set[str]) -> None:
    nulls = [n for n in model.model_fields_set if getattr(model, n) is None and n not in allowed]
    if nulls:
        raise ValueError(f"null은 보낼 수 없습니다: {', '.join(sorted(nulls))}")


# --- 들어오는 값 ---


class PreferencesPatch(BaseModel):
    model_config = _STRICT

    enabled: bool | None = None
    default_interval_days: int | None = Field(default=None, ge=MIN_INTERVAL_DAYS, le=MAX_INTERVAL_DAYS)

    @model_validator(mode="after")
    def _check(self) -> "PreferencesPatch":
        _no_null(self, set())
        return self


class GroupIn(BaseModel):
    model_config = _STRICT

    name: str = Field(max_length=MAX_GROUP_NAME * 2)
    parent_id: UUID | None = None


class GroupPatch(BaseModel):
    """보낸 칸만 바꾼다. interval_days에 null을 보내면 기간 설정을 지운다(위 단계를 따름)."""

    model_config = _STRICT

    name: str | None = Field(default=None, max_length=MAX_GROUP_NAME * 2)
    interval_days: int | None = Field(default=None, ge=MIN_INTERVAL_DAYS, le=MAX_INTERVAL_DAYS)
    notify: NotifyValue | None = None

    @model_validator(mode="after")
    def _check(self) -> "GroupPatch":
        _no_null(self, {"interval_days"})
        return self


class CardGroupsIn(BaseModel):
    model_config = _STRICT

    group_ids: list[UUID] = Field(max_length=MAX_GROUPS_PER_CARD)


class SettingPatch(BaseModel):
    """사람별 알림 설정. 보낸 칸만 바꾼다. interval_days, snooze_until에 null을 보내면 그 설정을 지운다."""

    model_config = _STRICT

    interval_days: int | None = Field(default=None, ge=MIN_INTERVAL_DAYS, le=MAX_INTERVAL_DAYS)
    notify: NotifyValue | None = None
    snooze_until: date | None = None

    @model_validator(mode="after")
    def _check(self) -> "SettingPatch":
        _no_null(self, {"interval_days", "snooze_until"})
        return self


class LogIn(BaseModel):
    model_config = _STRICT

    id: UUID
    card_id: str = Field(pattern=_CARD_ID)
    contacted_on: date
    channel: Literal["call", "sms", "email", "kakao", "meet", "other", "notice"]
    source: Literal["button", "manual", "notice"]


class LogsIn(BaseModel):
    """연락 기록 여러 건. 번호(id)는 폰이 만든다. 같은 번호를 다시 보내도 한 번만 남는다."""

    model_config = _STRICT

    entries: list[LogIn] = Field(min_length=1, max_length=MAX_LOGS_PER_REQUEST)


# --- 나가는 값 ---


class PreferencesOut(BaseModel):
    enabled: bool
    default_interval_days: int
    enabled_on: date | None

    @classmethod
    def of(cls, p: Preferences) -> "PreferencesOut":
        return cls(enabled=p.enabled, default_interval_days=p.default_interval_days, enabled_on=p.enabled_on)


class GroupOut(BaseModel):
    id: str
    parent_id: str | None
    name: str
    sort_order: int
    interval_days: int | None
    notify: str
    card_count: int = 0

    @classmethod
    def of(cls, g: Group, count: int = 0) -> "GroupOut":
        return cls(
            id=g.id,
            parent_id=g.parent_id,
            name=g.name,
            sort_order=g.sort_order,
            interval_days=g.interval_days,
            notify=g.notify.value,
            card_count=count,
        )


class GroupsOut(BaseModel):
    preferences: PreferencesOut
    groups: list[GroupOut]

    @classmethod
    def of(cls, v: GroupsView) -> "GroupsOut":
        return cls(
            preferences=PreferencesOut.of(v.preferences),
            groups=[GroupOut.of(g, v.card_counts.get(g.id, 0)) for g in v.groups],
        )


class SettingOut(BaseModel):
    interval_days: int | None
    notify: str
    snooze_until: date | None

    @classmethod
    def of(cls, s: PersonSetting) -> "SettingOut":
        return cls(interval_days=s.interval_days, notify=s.notify.value, snooze_until=s.snooze_until)


class LogOut(BaseModel):
    id: str
    card_id: str
    contacted_on: date
    channel: str
    source: str

    @classmethod
    def of(cls, x: ContactLog) -> "LogOut":
        return cls(id=x.id, card_id=x.card_id, contacted_on=x.contacted_on, channel=x.channel.value, source=x.source.value)


class StatsOut(BaseModel):
    last_contact_on: date | None
    meeting_count: int
    contacts_3m: dict[str, int]
    contacts_12m: dict[str, int]
    notice_count: int


class CardRelationOut(BaseModel):
    card_id: str
    group_ids: list[str]
    stats: StatsOut
    setting: SettingOut
    recent_logs: list[LogOut]

    @classmethod
    def of(cls, v: CardRelationView) -> "CardRelationOut":
        s = v.stats
        return cls(
            card_id=v.card_id,
            group_ids=v.group_ids,
            stats=StatsOut(
                last_contact_on=s.last_contact_on,
                meeting_count=s.meeting_count,
                contacts_3m=s.contacts_3m,
                contacts_12m=s.contacts_12m,
                notice_count=s.notice_count,
            ),
            setting=SettingOut.of(v.setting),
            recent_logs=[LogOut.of(x) for x in v.recent_logs],
        )


class DigestCardOut(BaseModel):
    card_id: str
    name: str
    company: str
    created_on: date
    group_ids: list[str]
    last_contact_on: date | None
    setting: SettingOut


class DigestOut(BaseModel):
    today: date
    preferences: PreferencesOut
    groups: list[GroupOut]
    cards: list[DigestCardOut]

    @classmethod
    def of(cls, d: Digest) -> "DigestOut":
        return cls(
            today=d.today,
            preferences=PreferencesOut.of(d.preferences),
            groups=[GroupOut.of(g) for g in d.groups],
            cards=[
                DigestCardOut(
                    card_id=c.card_id,
                    name=c.name,
                    company=c.company,
                    created_on=c.created_on,
                    group_ids=c.group_ids,
                    last_contact_on=c.last_contact_on,
                    setting=SettingOut.of(c.setting),
                )
                for c in d.cards
            ],
        )


# --- 주소 ---


@router.get("/groups")
def list_groups(user: str = Depends(current_owner), service: RelationService = Depends(relation_service)) -> GroupsOut:
    """관계 분류와 기본 설정. 처음 부르면 기본 분류 목록을 만든다."""
    return GroupsOut.of(service.groups(user))


@router.post("/groups", status_code=status.HTTP_201_CREATED)
def add_group(
    body: GroupIn, user: str = Depends(current_owner), service: RelationService = Depends(relation_service)
) -> GroupOut:
    return GroupOut.of(service.add_group(user, body.name, str(body.parent_id) if body.parent_id else None))


@router.patch("/groups/{group_id}")
def update_group(
    body: GroupPatch,
    group_id: UUID,
    user: str = Depends(current_owner),
    service: RelationService = Depends(relation_service),
) -> GroupOut:
    kwargs: dict[str, object] = {}
    if "name" in body.model_fields_set:
        kwargs["name"] = body.name
    if "interval_days" in body.model_fields_set:
        kwargs["interval_days"] = body.interval_days
    if "notify" in body.model_fields_set:
        kwargs["notify"] = Notify(body.notify)
    return GroupOut.of(service.update_group(user, str(group_id), **kwargs))  # type: ignore[arg-type]


@router.delete("/groups/{group_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_group(
    group_id: UUID, user: str = Depends(current_owner), service: RelationService = Depends(relation_service)
) -> Response:
    """분류를 지운다. 큰 분류면 세부 분류도 함께. 명함은 그대로 두고 분류만 빠진다."""
    service.delete_group(user, str(group_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.patch("/preferences")
def update_preferences(
    body: PreferencesPatch, user: str = Depends(current_owner), service: RelationService = Depends(relation_service)
) -> PreferencesOut:
    return PreferencesOut.of(
        service.update_preferences(user, enabled=body.enabled, default_interval_days=body.default_interval_days)
    )


@router.get("/cards/{card_id}")
def card_relation(
    card_id: str = Path(pattern=_CARD_ID),
    user: str = Depends(current_owner),
    service: RelationService = Depends(relation_service),
) -> CardRelationOut:
    """명함 화면에 보일 분류, 연락 숫자, 사람별 알림 설정, 최근 연락 기록."""
    return CardRelationOut.of(service.card_view(user, card_id))


@router.put("/cards/{card_id}/groups")
def set_card_groups(
    body: CardGroupsIn,
    card_id: str = Path(pattern=_CARD_ID),
    user: str = Depends(current_owner),
    service: RelationService = Depends(relation_service),
) -> list[str]:
    """명함에 붙은 분류를 이 목록으로 바꾼다."""
    return service.set_card_groups(user, card_id, [str(g) for g in body.group_ids])


@router.patch("/cards/{card_id}/setting")
def update_setting(
    body: SettingPatch,
    card_id: str = Path(pattern=_CARD_ID),
    user: str = Depends(current_owner),
    service: RelationService = Depends(relation_service),
) -> SettingOut:
    kwargs: dict[str, object] = {}
    if "interval_days" in body.model_fields_set:
        kwargs["interval_days"] = body.interval_days
    if "notify" in body.model_fields_set:
        kwargs["notify"] = Notify(body.notify)
    if "snooze_until" in body.model_fields_set:
        kwargs["snooze_until"] = body.snooze_until
    return SettingOut.of(service.update_setting(user, card_id, **kwargs))  # type: ignore[arg-type]


@router.post("/contacts", status_code=status.HTTP_201_CREATED)
def add_contacts(
    body: LogsIn, user: str = Depends(current_owner), service: RelationService = Depends(relation_service)
) -> list[LogOut]:
    entries = [
        LogEntry(str(e.id), e.card_id, e.contacted_on, Channel(e.channel), Source(e.source)) for e in body.entries
    ]
    return [LogOut.of(x) for x in service.add_logs(user, entries)]


@router.delete("/contacts/{log_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_contact(
    log_id: UUID, user: str = Depends(current_owner), service: RelationService = Depends(relation_service)
) -> Response:
    """[취소]: 방금 남긴 연락 기록을 지운다."""
    service.delete_log(user, str(log_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/digest")
def digest(user: str = Depends(current_owner), service: RelationService = Depends(relation_service)) -> DigestOut:
    """폰이 하루 한 번 알림 대상과 "오래 연락 안 한 사람" 목록을 계산할 자료. 명함별 분류도 담는다."""
    return DigestOut.of(service.digest(user))


def install_error_handlers(app: FastAPI) -> None:
    """인맥 관리 규칙 오류를 공통 오류 형식으로 바꾸는 처리기를 등록한다."""

    @app.exception_handler(RelationValidationError)
    def _invalid(_: Request, exc: RelationValidationError) -> JSONResponse:
        fields = [{"field": e.field, "message": e.message} for e in exc.errors]
        return error_response(422, "invalid_relation", str(exc), fields)

    @app.exception_handler(GroupNotFound)
    def _group(_: Request, __: GroupNotFound) -> JSONResponse:
        return error_response(404, "group_not_found", "관계 분류를 찾을 수 없습니다. 목록을 다시 불러와 주세요")

    @app.exception_handler(RelationCardNotFound)
    def _card(_: Request, __: RelationCardNotFound) -> JSONResponse:
        return error_response(404, "card_not_found", "명함을 찾을 수 없습니다")

    @app.exception_handler(ContactLogNotFound)
    def _log(_: Request, __: ContactLogNotFound) -> JSONResponse:
        return error_response(404, "contact_not_found", "연락 기록을 찾을 수 없습니다")
