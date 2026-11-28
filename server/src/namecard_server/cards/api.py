"""명함 주소: 등록, 목록, 조회, 수정, 삭제. 명함에 딸린 메모 주소: 추가, 수정, 삭제.
같은 사람 명함 합치기 주소: 후보 찾기, 합치기, 되돌리기, 되돌릴 수 있는 기록. 촬영 인식 주소."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, Header, Request, Response, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator

from starlette.concurrency import run_in_threadpool

from namecard_server.accounts import current_account_id
from namecard_server.cards.application import CardService, ScanService
from namecard_server.cards.domain import (
    CARD_PHOTO_TYPES,
    MAX_CARD_PHOTO_UPLOAD_BYTES,
    CardPhotoNotFound,
    CardPhotoRejected,
    MAX_SCAN_IMAGE_BYTES,
    SCAN_MEDIA_TYPES,
    ScanFailed,
    ScanImageInvalid,
    ScanInProgress,
    ScanStatus,
    ScanUnavailable,
    Card,
    CardChangedConcurrently,
    CardFields,
    CardNotFound,
    CardValidationError,
    IdempotencyConflict,
    MergeNotAllowed,
    MergeNotFound,
    MergeNotUndoable,
    MergeRequest,
    MergeSide,
    Note,
    NoteChangedConcurrently,
    NoteDraft,
    NoteNotFound,
    NoteSource,
    ResultGone,
)
from namecard_server.shared.errors import ERROR_RESPONSES, error_response

router = APIRouter(prefix="/cards", tags=["cards"], responses=ERROR_RESPONSES)


def card_service(request: Request) -> CardService:
    # main.py가 조립해 둔 것을 쓴다
    return request.app.state.card_service


def current_owner(account_id: UUID = Depends(current_account_id)) -> str:
    """명함 주인 = 요청한 사용자 번호. 로그인 확인은 계정 모듈이 한다. 명함 모듈은 번호를 글자로 다룬다."""
    return str(account_id)


# 모르는 칸은 422로 거절한다. 예전 앱이 보낸 memo 칸처럼 조용히 버려져 저장된 줄 알게 되는 일을 막는다.
_STRICT = ConfigDict(extra="forbid")


class NoteIn(BaseModel):
    """새 메모. source: handwriting(명함의 펜 글씨) 또는 typed(직접 입력, 기본값)."""

    model_config = _STRICT

    text: str
    source: Literal["handwriting", "typed"] = "typed"

    def to_draft(self) -> NoteDraft:
        return NoteDraft(self.text, NoteSource(self.source))


class NotePatch(BaseModel):
    """메모 내용 고치기. version은 마지막으로 받은 메모의 판 번호. 그사이 다른 곳에서 고쳤으면 409로 거절한다."""

    model_config = _STRICT

    version: int = Field(ge=1, strict=True)
    text: str


class NoteOut(BaseModel):
    id: str
    text: str
    source: str
    created_at: datetime
    updated_at: datetime
    version: int

    @classmethod
    def of(cls, note: Note) -> "NoteOut":
        return cls(
            id=note.id,
            text=note.text,
            source=note.source.value,
            created_at=note.created_at,
            updated_at=note.updated_at,
            version=note.version,
        )


class CardIn(BaseModel):
    """명함 등록. notes는 처음부터 붙일 메모들(없어도 된다)."""

    model_config = _STRICT

    name: str = ""
    company: str = ""
    department: str = ""
    title: str = ""
    phones: list[str] = Field(default_factory=list)
    email: str = ""
    address: str = ""
    website: str = ""
    notes: list[NoteIn] = Field(default_factory=list)

    def to_fields(self) -> CardFields:
        return CardFields(**{**self.model_dump(exclude={"notes"}), "phones": tuple(self.phones)})

    def to_drafts(self) -> tuple[NoteDraft, ...]:
        return tuple(n.to_draft() for n in self.notes)


class CardPatch(BaseModel):
    """보낸 항목만 바꾼다. 값을 지우려면 빈 문자열(전화번호는 빈 목록)을 보낸다. null은 거절한다.
    메모는 여기서 고치지 않고 메모 주소(/cards/{id}/notes)로 다룬다.

    version은 필수다. 마지막으로 받은 명함의 판 번호를 그대로 보낸다. 그사이 다른 곳에서 고쳤으면 409로 거절한다.
    """

    model_config = _STRICT

    version: int = Field(ge=1, strict=True)
    name: str | None = None
    company: str | None = None
    department: str | None = None
    title: str | None = None
    phones: list[str] | None = None
    email: str | None = None
    address: str | None = None
    website: str | None = None

    @model_validator(mode="after")
    def _no_null(self) -> "CardPatch":
        nulls = [name for name in self.model_fields_set if getattr(self, name) is None]
        if nulls:
            raise ValueError(f"null은 보낼 수 없습니다. 지우려면 빈 값을 보내세요: {', '.join(sorted(nulls))}")
        return self


class CardOut(BaseModel):
    id: str
    name: str
    company: str
    department: str
    title: str
    phones: list[str]
    email: str
    address: str
    website: str
    notes: list[NoteOut]
    created_at: datetime
    updated_at: datetime
    version: int  # 명함 항목의 판 번호. 메모를 추가하거나 고쳐도 오르지 않는다
    # 명함 사진 번호. 사진이 없으면 null. 사진을 바꿀 때마다 바뀌어 앱이 캐시 열쇠로 쓴다. 그림은 GET /cards/{id}/photo
    photo_id: str | None = None

    @classmethod
    def of(cls, card: Card, photo_id: str | None = None) -> "CardOut":
        f = card.fields
        return cls(
            id=card.id,
            name=f.name,
            company=f.company,
            department=f.department,
            title=f.title,
            phones=list(f.phones),
            email=f.email,
            address=f.address,
            website=f.website,
            notes=[NoteOut.of(n) for n in card.notes],
            created_at=card.created_at,
            updated_at=card.updated_at,
            version=card.version,
            photo_id=photo_id,
        )


@router.post("", status_code=status.HTTP_201_CREATED)
def register_card(
    body: CardIn,
    user: str = Depends(current_owner),
    service: CardService = Depends(card_service),
    idempotency_key: str | None = Header(default=None, max_length=200),
) -> CardOut:
    return CardOut.of(service.register(user, body.to_fields(), idempotency_key, notes=body.to_drafts()))


@router.get("")
def list_cards(user: str = Depends(current_owner), service: CardService = Depends(card_service)) -> list[CardOut]:
    photos = service.photo_ids(user)
    return [CardOut.of(c, photos.get(c.id)) for c in service.list_mine(user)]


@router.get("/{card_id}")
def get_card(card_id: str, user: str = Depends(current_owner), service: CardService = Depends(card_service)) -> CardOut:
    return CardOut.of(service.get(user, card_id), service.photo_id(user, card_id))


@router.patch("/{card_id}")
def update_card(
    card_id: str,
    body: CardPatch,
    user: str = Depends(current_owner),
    service: CardService = Depends(card_service),
) -> CardOut:
    changes = body.model_dump(exclude_unset=True, exclude={"version"})
    return CardOut.of(service.update(user, card_id, changes, expected_version=body.version), service.photo_id(user, card_id))


@router.delete("/{card_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_card(card_id: str, user: str = Depends(current_owner), service: CardService = Depends(card_service)) -> Response:
    service.delete(user, card_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- 명함 사진 ---

_PRIVATE_IMAGE_HEADERS = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}
_PHOTO_BODY = {"requestBody": {"content": {t: {"schema": {"type": "string", "format": "binary"}} for t in CARD_PHOTO_TYPES}}}


class CardPhotoOut(BaseModel):
    photo_id: str | None  # 사진을 지웠으면 null


async def _read_photo(request: Request) -> bytes:
    """본문을 MAX_CARD_PHOTO_UPLOAD_BYTES까지만 읽는다. 넘으면 다 읽기 전에 거절한다."""
    limit = MAX_CARD_PHOTO_UPLOAD_BYTES
    too_large = CardPhotoRejected("photo_too_large", f"사진이 너무 큽니다({limit // 1024}KB까지)")
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > limit:
        raise too_large
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            raise too_large
        chunks.append(chunk)
    return b"".join(chunks)


@router.get("/{card_id}/photo", response_class=Response, responses={200: {"content": {"image/jpeg": {}}}})
def get_card_photo(card_id: str, user: str = Depends(current_owner), service: CardService = Depends(card_service)) -> Response:
    """내 명함의 사진(JPEG). 사진이 없으면 404 photo_not_found."""
    photo = service.photo(user, card_id)
    # 실제로 보낸 사진의 번호. 앱은 명함 응답의 번호가 아니라 이 번호로 캐시에 넣는다(그사이 바뀌었을 수 있다)
    headers = {**_PRIVATE_IMAGE_HEADERS, "X-Photo-Id": photo.photo_id, "ETag": f'"{photo.photo_id}"'}
    return Response(photo.jpeg, media_type="image/jpeg", headers=headers)


@router.put("/{card_id}/photo", openapi_extra=_PHOTO_BODY)
async def put_card_photo(
    card_id: str, request: Request, user: str = Depends(current_owner), service: CardService = Depends(card_service)
) -> CardPhotoOut:
    """사진(본문에 JPEG·PNG·WebP 바이트 그대로)을 명함에 붙이거나 바꾼다. 종류는 실제 내용으로 확인한다.
    서버가 정사각형 512px JPEG로 다시 만들어 위치 같은 메타데이터를 지운 뒤 저장한다."""
    data = await _read_photo(request)
    return CardPhotoOut(photo_id=await run_in_threadpool(service.set_photo, user, card_id, data))


@router.delete("/{card_id}/photo")
def delete_card_photo(card_id: str, user: str = Depends(current_owner), service: CardService = Depends(card_service)) -> CardPhotoOut:
    service.remove_photo(user, card_id)
    return CardPhotoOut(photo_id=None)


@router.post("/{card_id}/notes", status_code=status.HTTP_201_CREATED)
def add_note(
    card_id: str,
    body: NoteIn,
    user: str = Depends(current_owner),
    service: CardService = Depends(card_service),
    idempotency_key: str | None = Header(default=None, max_length=200),
) -> NoteOut:
    return NoteOut.of(service.add_note(user, card_id, body.to_draft(), idempotency_key))


@router.patch("/{card_id}/notes/{note_id}")
def update_note(
    card_id: str,
    note_id: str,
    body: NotePatch,
    user: str = Depends(current_owner),
    service: CardService = Depends(card_service),
) -> NoteOut:
    return NoteOut.of(service.update_note(user, card_id, note_id, body.text, expected_version=body.version))


@router.delete("/{card_id}/notes/{note_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_note(
    card_id: str, note_id: str, user: str = Depends(current_owner), service: CardService = Depends(card_service)
) -> Response:
    service.delete_note(user, card_id, note_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- 같은 사람 명함 합치기 ---

# 명함 번호 모양. 서버가 만든 번호는 영문 소문자와 숫자다. 그 밖의 글자(예: NUL)는 데이터베이스에 보내기 전에 거절한다
_CARD_ID = r"^[0-9A-Za-z_-]+$"

MergeFieldName = Literal["name", "company", "department", "title", "email", "address", "website"]


class CandidateOut(BaseModel):
    card: CardOut
    strength: str  # strong(휴대폰 번호나 개인 이메일이 같음) 또는 medium(이름과 회사가 같음)
    reasons: list[str]


class MergeIn(BaseModel):
    """두 명함 합치기. 먼저 저장한 명함을 남기고, 다른 명함의 메모를 옮긴 뒤 지운다.

    first_version, second_version: 마지막으로 받은 두 명함의 판 번호. 그사이 고쳤으면 409.
    choices: 칸마다 어느 명함의 값을 쓸지(first 또는 second). 적지 않은 칸은 나중에 저장한 명함의 값을 쓰고,
    그 값이 비어 있으면 먼저 저장한 명함의 값을 쓴다. 고르지 않은 값은 "예전 정보" 메모로 남긴다.
    phones: 남길 전화번호(두 명함에 있는 번호 중에서). 보내지 않으면 두 명함의 번호를 합치고 같은 번호를 뺀다.
    합친 번호가 10개를 넘으면 반드시 보내야 한다.
    """

    model_config = _STRICT

    first_id: str = Field(min_length=1, max_length=64, pattern=_CARD_ID)
    first_version: int = Field(ge=1, strict=True)
    second_id: str = Field(min_length=1, max_length=64, pattern=_CARD_ID)
    second_version: int = Field(ge=1, strict=True)
    choices: dict[MergeFieldName, Literal["first", "second"]] = Field(default_factory=dict)
    phones: list[str] | None = None

    def to_request(self) -> MergeRequest:
        return MergeRequest(
            first_id=self.first_id,
            first_version=self.first_version,
            second_id=self.second_id,
            second_version=self.second_version,
            choices=tuple(sorted((name, MergeSide(side)) for name, side in self.choices.items())),
            phones=tuple(self.phones) if self.phones is not None else None,
        )


class MergeOut(BaseModel):
    card: CardOut  # 합친 명함
    merge_id: str  # 되돌릴 때 쓰는 번호
    undo_until: datetime  # 이때까지 되돌릴 수 있다


class UndoOut(BaseModel):
    target: CardOut  # 남겼던 명함
    restored: CardOut  # 되살린 명함
    target_fields_restored: bool  # false면 합친 뒤 남긴 명함을 고친 적이 있어 칸 값은 그대로 두었다


class MergeRecordOut(BaseModel):
    merge_id: str
    source_name: str  # 지운 명함의 이름(되돌리기 버튼에 보일 것)
    created_at: datetime
    undo_until: datetime


_REQUIRED_KEY = Header(min_length=1, max_length=200)


@router.get("/{card_id}/merge-candidates")
def merge_candidates(
    card_id: str, user: str = Depends(current_owner), service: CardService = Depends(card_service)
) -> list[CandidateOut]:
    """card_id 명함과 같은 사람으로 보이는 내 명함(최대 5장). 자동으로 합치지 않는다."""
    photos = service.photo_ids(user)
    return [
        CandidateOut(card=CardOut.of(c.card, photos.get(c.card.id)), strength=c.strength.value, reasons=list(c.reasons))
        for c in service.merge_candidates(user, card_id)
    ]


@router.post("/merges")
def merge_cards(
    body: MergeIn,
    user: str = Depends(current_owner),
    service: CardService = Depends(card_service),
    idempotency_key: str = _REQUIRED_KEY,
) -> MergeOut:
    result = service.merge(user, body.to_request(), idempotency_key)
    card = CardOut.of(result.card, service.photo_id(user, result.card.id))
    return MergeOut(card=card, merge_id=result.merge_id, undo_until=result.undo_until)


@router.post("/merges/{merge_id}/undo")
def undo_merge(
    merge_id: str,
    user: str = Depends(current_owner),
    service: CardService = Depends(card_service),
    idempotency_key: str = _REQUIRED_KEY,
) -> UndoOut:
    result = service.undo_merge(user, merge_id, idempotency_key)
    return UndoOut(
        target=CardOut.of(result.target, service.photo_id(user, result.target.id)),
        restored=CardOut.of(result.restored, service.photo_id(user, result.restored.id)),
        target_fields_restored=result.target_fields_restored,
    )


@router.get("/{card_id}/merges")
def undoable_merges(
    card_id: str, user: str = Depends(current_owner), service: CardService = Depends(card_service)
) -> list[MergeRecordOut]:
    """card_id 명함으로 합친 기록 중 아직 되돌릴 수 있는 것. 최근 것부터."""
    return [
        MergeRecordOut(
            merge_id=m.id,
            source_name=m.source_snapshot.fields.name if m.source_snapshot else "",
            created_at=m.created_at,
            undo_until=m.undo_until,
        )
        for m in service.undoable_merges(user, card_id)
    ]


# --- 명함 촬영 인식 ---


def scan_service(request: Request) -> ScanService:
    return request.app.state.scan_service


class ScanFieldsOut(BaseModel):
    name: str
    company: str
    department: str
    title: str
    phones: list[str]
    email: str
    address: str
    website: str


class ScanOut(BaseModel):
    """인식 결과. 명함으로 저장하지 않았다. 사용자가 확인·수정한 뒤 POST /cards로 저장한다
    (펜 글씨는 source: handwriting 메모로)."""

    scan_id: str
    card: ScanFieldsOut
    handwriting: str  # 펜으로 적은 글씨(메모·날짜·장소 등)
    other: str  # 칸에 넣지 못한 인쇄 글자(팩스, 다른 언어 이름 등). 줄마다 하나
    reused: bool  # true면 같은 사진의 이전 결과(이번에는 요금과 한도를 쓰지 않음)


async def _read_limited(request: Request, limit: int) -> bytes:
    """본문을 limit 바이트까지만 읽는다. 넘으면 다 읽기 전에 거절한다(큰 파일로 메모리를 채우지 못하게)."""
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > limit:
        raise ScanImageInvalid("image_too_large", f"사진이 너무 큽니다({limit // (1024 * 1024)}MB까지)")
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            raise ScanImageInvalid("image_too_large", f"사진이 너무 큽니다({limit // (1024 * 1024)}MB까지)")
        chunks.append(chunk)
    return b"".join(chunks)


@router.post(
    "/scans",
    openapi_extra={"requestBody": {"content": {t: {"schema": {"type": "string", "format": "binary"}} for t in SCAN_MEDIA_TYPES}}},
)
async def scan_card(
    request: Request,
    user: str = Depends(current_owner),
    service: ScanService = Depends(scan_service),
) -> ScanOut:
    """명함 사진(본문에 JPEG·PNG·WebP 바이트 그대로, Content-Type으로 종류를 알림)을 읽는다.

    같은 사진을 1시간 안에 다시 보내면 이전 결과를 돌려준다. 응답이 끊기면 같은 사진을 그대로 다시 보내면 된다.
    """
    if not service.available:
        raise ScanUnavailable()
    media_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    image = await _read_limited(request, MAX_SCAN_IMAGE_BYTES)
    # AI 응답을 기다리는 몇 초 동안 이벤트 루프를 막지 않게 별도 스레드에서 돌린다
    result = await run_in_threadpool(service.scan, user, image, media_type)
    f = result.reading.fields
    return ScanOut(
        scan_id=result.scan_id,
        card=ScanFieldsOut(
            name=f.name,
            company=f.company,
            department=f.department,
            title=f.title,
            phones=list(f.phones),
            email=f.email,
            address=f.address,
            website=f.website,
        ),
        handwriting=result.reading.handwriting,
        other=result.reading.other,
        reused=result.reused,
    )


def install_error_handlers(app: FastAPI) -> None:
    """명함 규칙 오류를 공통 오류 형식으로 바꾸는 처리기를 등록한다."""

    @app.exception_handler(CardPhotoRejected)
    def _photo_rejected(_: Request, exc: CardPhotoRejected) -> JSONResponse:
        return error_response(413 if exc.code == "photo_too_large" else 415, exc.code, exc.message)

    @app.exception_handler(CardPhotoNotFound)
    def _photo_missing(_: Request, __: CardPhotoNotFound) -> JSONResponse:
        return error_response(404, "photo_not_found", "사진이 없습니다")

    @app.exception_handler(ScanUnavailable)
    def _scan_unavailable(_: Request, __: ScanUnavailable) -> JSONResponse:
        return error_response(503, "scan_unavailable", "지금은 명함 인식을 쓸 수 없습니다. 직접 입력해 주세요")

    @app.exception_handler(ScanImageInvalid)
    def _scan_image(_: Request, exc: ScanImageInvalid) -> JSONResponse:
        return error_response(413 if exc.code == "image_too_large" else 422, exc.code, exc.message)

    @app.exception_handler(ScanInProgress)
    def _scan_in_progress(_: Request, __: ScanInProgress) -> JSONResponse:
        return error_response(
            409, "scan_in_progress", "같은 사진을 읽는 중입니다. 잠시 뒤 다시 보내 주세요", headers={"Retry-After": "3"}
        )

    @app.exception_handler(ScanFailed)
    def _scan_failed(_: Request, exc: ScanFailed) -> JSONResponse:
        if exc.status == ScanStatus.REFUSED:
            return error_response(422, "scan_refused", "이 사진은 읽을 수 없습니다. 직접 입력해 주세요")
        if exc.status == ScanStatus.TRUNCATED:
            return error_response(422, "scan_truncated", "명함 내용이 너무 많아 다 읽지 못했습니다. 직접 입력해 주세요")
        return error_response(502, "scan_failed", "명함을 읽지 못했습니다. 다시 시도하거나 직접 입력해 주세요")

    @app.exception_handler(MergeNotAllowed)
    def _merge_not_allowed(_: Request, exc: MergeNotAllowed) -> JSONResponse:
        return error_response(422, "invalid_merge", exc.message, [{"field": exc.field, "message": exc.message}])

    @app.exception_handler(MergeNotFound)
    def _merge_not_found(_: Request, __: MergeNotFound) -> JSONResponse:
        return error_response(404, "merge_not_found", "합친 기록을 찾을 수 없습니다")

    @app.exception_handler(MergeNotUndoable)
    def _merge_not_undoable(_: Request, exc: MergeNotUndoable) -> JSONResponse:
        messages = {
            "already_undone": ("merge_already_undone", "이미 되돌린 합치기입니다"),
            "expired": ("merge_undo_expired", "되돌릴 수 있는 기간(30일)이 지났습니다"),
        }
        code, message = messages.get(exc.reason, ("merge_not_undoable", "되돌릴 수 없는 합치기입니다"))
        return error_response(409, code, message)

    @app.exception_handler(ResultGone)
    def _result_gone(_: Request, __: ResultGone) -> JSONResponse:
        return error_response(410, "request_result_gone", "이 요청으로 만든 결과는 이미 지워졌습니다")

    @app.exception_handler(CardValidationError)
    def _invalid(_: Request, exc: CardValidationError) -> JSONResponse:
        fields = [{"field": e.field, "message": e.message} for e in exc.errors]
        return error_response(422, "invalid_card", str(exc), fields)

    @app.exception_handler(CardNotFound)
    def _not_found(_: Request, __: CardNotFound) -> JSONResponse:
        return error_response(404, "card_not_found", "명함을 찾을 수 없습니다")

    @app.exception_handler(CardChangedConcurrently)
    def _changed(_: Request, __: CardChangedConcurrently) -> JSONResponse:
        return error_response(409, "card_changed", "다른 곳에서 먼저 고쳤습니다. 다시 불러온 뒤 고쳐 주세요")

    @app.exception_handler(NoteNotFound)
    def _note_not_found(_: Request, __: NoteNotFound) -> JSONResponse:
        return error_response(404, "note_not_found", "메모를 찾을 수 없습니다")

    @app.exception_handler(NoteChangedConcurrently)
    def _note_changed(_: Request, __: NoteChangedConcurrently) -> JSONResponse:
        return error_response(409, "note_changed", "다른 곳에서 이 메모를 먼저 고쳤습니다. 다시 불러온 뒤 고쳐 주세요")

    @app.exception_handler(IdempotencyConflict)
    def _conflict(_: Request, __: IdempotencyConflict) -> JSONResponse:
        return error_response(409, "idempotency_conflict", "같은 요청 번호로 다른 내용이 왔습니다")
