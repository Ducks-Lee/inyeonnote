"""회의 기록 주소: 저장, 목록(명함별 포함), 조회, 수정, 삭제."""

import re
from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, Header, Query, Request, Response, status
from fastapi.responses import JSONResponse
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from namecard_server.accounts import current_account_id
from namecard_server.meetings.application import MeetingService
from namecard_server.meetings.domain import (
    AttendeeNotFound,
    IdempotencyConflict,
    Meeting,
    MeetingChangedConcurrently,
    MeetingChanges,
    MeetingDraft,
    MeetingNotFound,
    MeetingValidationError,
    ResultGone,
)
from namecard_server.shared.errors import ERROR_RESPONSES, error_response

router = APIRouter(prefix="/meetings", tags=["meetings"], responses=ERROR_RESPONSES)

_STRICT = ConfigDict(extra="forbid")
# 명함 번호 모양. 서버가 만든 번호는 영문과 숫자다. 그 밖의 글자는 데이터베이스에 보내기 전에 거절한다
_CARD_ID = r"^[0-9A-Za-z_-]{1,64}$"


def meeting_service(request: Request) -> MeetingService:
    return request.app.state.meeting_service


def current_owner(account_id: UUID = Depends(current_account_id)) -> str:
    return str(account_id)


class MeetingIn(BaseModel):
    """회의 저장. 시각에는 시간대를 붙인다(예: 2026-12-01T14:00:00+09:00). attendee_ids는 내 명함 번호."""

    model_config = _STRICT

    title: str = Field(max_length=1000)
    starts_at: AwareDatetime
    ends_at: AwareDatetime
    time_zone: str = Field(max_length=64)
    body: str = Field(default="", max_length=40000)
    summary: str = Field(default="", max_length=10000)
    attendee_ids: list[str] = Field(default_factory=list, max_length=200)

    @model_validator(mode="after")
    def _ids(self) -> "MeetingIn":
        _check_card_ids(self.attendee_ids)
        return self

    def to_draft(self) -> MeetingDraft:
        return MeetingDraft(
            self.title,
            self.starts_at,
            self.ends_at,
            self.time_zone,
            self.body,
            self.summary,
            tuple(self.attendee_ids),
        )


class MeetingPatch(BaseModel):
    """보낸 칸만 바꾼다. attendee_ids를 보내면 참석자 전체를 그 목록으로 바꾼다. null은 거절한다.
    version은 마지막으로 받은 회의의 판 번호. 그사이 다른 곳에서 고쳤으면 409."""

    model_config = _STRICT

    version: int = Field(ge=1, strict=True)
    title: str | None = Field(default=None, max_length=1000)
    starts_at: AwareDatetime | None = None
    ends_at: AwareDatetime | None = None
    time_zone: str | None = Field(default=None, max_length=64)
    body: str | None = Field(default=None, max_length=40000)
    summary: str | None = Field(default=None, max_length=10000)
    attendee_ids: list[str] | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def _no_null(self) -> "MeetingPatch":
        nulls = [n for n in self.model_fields_set if getattr(self, n) is None]
        if nulls:
            raise ValueError(f"null은 보낼 수 없습니다: {', '.join(sorted(nulls))}")
        if self.attendee_ids is not None:
            _check_card_ids(self.attendee_ids)
        return self

    def to_changes(self) -> MeetingChanges:
        return MeetingChanges(
            title=self.title,
            starts_at=self.starts_at,
            ends_at=self.ends_at,
            time_zone=self.time_zone,
            body=self.body,
            summary=self.summary,
            attendee_ids=tuple(self.attendee_ids) if self.attendee_ids is not None else None,
        )


def _check_card_ids(ids: list[str]) -> None:
    bad = [i for i in ids if not re.fullmatch(_CARD_ID, i)]
    if bad:
        raise ValueError("명함 번호 모양이 올바르지 않습니다")


class MeetingOut(BaseModel):
    id: str
    title: str
    starts_at: datetime
    ends_at: datetime
    time_zone: str
    body: str
    summary: str
    attendee_ids: list[str]
    created_at: datetime
    updated_at: datetime
    version: int

    @classmethod
    def of(cls, m: Meeting) -> "MeetingOut":
        return cls(
            id=m.id,
            title=m.title,
            starts_at=m.starts_at,
            ends_at=m.ends_at,
            time_zone=m.time_zone,
            body=m.body,
            summary=m.summary,
            attendee_ids=list(m.attendee_ids),
            created_at=m.created_at,
            updated_at=m.updated_at,
            version=m.version,
        )


@router.post("", status_code=status.HTTP_201_CREATED)
def create_meeting(
    body: MeetingIn,
    user: str = Depends(current_owner),
    service: MeetingService = Depends(meeting_service),
    idempotency_key: str | None = Header(default=None, max_length=200),
) -> MeetingOut:
    return MeetingOut.of(service.create(user, body.to_draft(), idempotency_key))


@router.get("")
def list_meetings(
    card_id: str | None = Query(default=None, pattern=_CARD_ID),
    user: str = Depends(current_owner),
    service: MeetingService = Depends(meeting_service),
) -> list[MeetingOut]:
    """내 회의(최근 회의부터). card_id를 주면 그 명함이 참석한 회의만."""
    return [MeetingOut.of(m) for m in service.list_mine(user, card_id)]


@router.get("/{meeting_id}")
def get_meeting(
    meeting_id: str, user: str = Depends(current_owner), service: MeetingService = Depends(meeting_service)
) -> MeetingOut:
    return MeetingOut.of(service.get(user, meeting_id))


@router.patch("/{meeting_id}")
def update_meeting(
    meeting_id: str,
    body: MeetingPatch,
    user: str = Depends(current_owner),
    service: MeetingService = Depends(meeting_service),
) -> MeetingOut:
    return MeetingOut.of(service.update(user, meeting_id, body.to_changes(), expected_version=body.version))


@router.delete("/{meeting_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_meeting(
    meeting_id: str, user: str = Depends(current_owner), service: MeetingService = Depends(meeting_service)
) -> Response:
    service.delete(user, meeting_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def install_error_handlers(app: FastAPI) -> None:
    """회의 기록 규칙 오류를 공통 오류 형식으로 바꾸는 처리기를 등록한다."""

    @app.exception_handler(MeetingValidationError)
    def _invalid(_: Request, exc: MeetingValidationError) -> JSONResponse:
        fields = [{"field": e.field, "message": e.message} for e in exc.errors]
        return error_response(422, "invalid_meeting", str(exc), fields)

    @app.exception_handler(AttendeeNotFound)
    def _attendee(_: Request, __: AttendeeNotFound) -> JSONResponse:
        message = "참석자 명함을 찾을 수 없습니다. 지워진 명함이 있으면 빼고 다시 저장해 주세요"
        return error_response(422, "attendee_not_found", message, [{"field": "attendee_ids", "message": message}])

    @app.exception_handler(MeetingNotFound)
    def _not_found(_: Request, __: MeetingNotFound) -> JSONResponse:
        return error_response(404, "meeting_not_found", "회의 기록을 찾을 수 없습니다")

    @app.exception_handler(MeetingChangedConcurrently)
    def _changed(_: Request, __: MeetingChangedConcurrently) -> JSONResponse:
        return error_response(409, "meeting_changed", "다른 곳에서 먼저 고쳤습니다. 다시 불러온 뒤 고쳐 주세요")

    @app.exception_handler(IdempotencyConflict)
    def _conflict(_: Request, __: IdempotencyConflict) -> JSONResponse:
        return error_response(409, "idempotency_conflict", "같은 요청 번호로 다른 내용이 왔습니다")

    @app.exception_handler(ResultGone)
    def _gone(_: Request, __: ResultGone) -> JSONResponse:
        return error_response(410, "request_result_gone", "이 요청으로 만든 결과는 이미 지워졌습니다")
