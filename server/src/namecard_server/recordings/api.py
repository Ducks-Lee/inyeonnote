"""회의 녹음 주소: 올리기, 처리 상태와 결과 보기, 요약 다시 하기, 지우기.

주소는 회의 아래에 둔다(/meetings/{회의 번호}/recording). 회의 하나에 녹음 기록 하나.
앱은 녹음 파일을 저장소로 직접 올린다: POST .../recording/upload(주소 받기) → 받은 주소로 PUT → POST .../recording/complete.
개발용 저장소(local)를 쓰면 그 PUT 주소도 이 서버의 PUT /recording-uploads다(upload_router).
"""

from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from namecard_server.accounts import current_account_id
from namecard_server.recordings.application import RecordingService
from namecard_server.recordings.domain import (
    AUDIO_TYPES,
    MAX_DURATION_SECONDS,
    NothingToSummarize,
    Recording,
    RecordingInProgress,
    RecordingInvalid,
    RecordingMeetingNotFound,
    RecordingNotFound,
    RecordingUnavailable,
    UploadTarget,
)
from namecard_server.shared.errors import ERROR_RESPONSES, error_response

router = APIRouter(prefix="/meetings", tags=["회의 녹음"], responses=ERROR_RESPONSES)
# 개발용 저장소의 올리기 주소. 로그인 대신 서명한 올리기 표(X-Upload-Token 머리글)로 확인한다
upload_router = APIRouter(tags=["회의 녹음"], responses=ERROR_RESPONSES)
# 예전 방식(녹음을 서버로 바로 올리기). 개발·시험에서만 등록한다(main.py). 운영에서는 이 POST가 없어 405다
direct_upload_router = APIRouter(prefix="/meetings", tags=["회의 녹음"], responses=ERROR_RESPONSES)


def recording_service(request: Request) -> RecordingService:
    return request.app.state.recording_service


def max_upload_bytes(request: Request) -> int:
    return request.app.state.recording_max_bytes


def current_owner(account_id: UUID = Depends(current_account_id)) -> str:
    return str(account_id)


class RecordingOut(BaseModel):
    """status: transcribing(글로 바꾸는 중), summarizing(요약 중), done(완료), failed(실패. error에 이유).

    can_retry_summary: 요약만 실패해서 [요약 다시 하기]를 쓸 수 있는지.
    """

    id: str
    meeting_id: str
    status: str
    duration_seconds: int
    transcript: str
    summary: str
    error: str
    can_retry_summary: bool
    created_at: datetime
    updated_at: datetime


def _out(r: Recording) -> RecordingOut:
    return RecordingOut(
        id=r.id,
        meeting_id=r.meeting_id,
        status=r.status.value,
        duration_seconds=r.duration_seconds,
        transcript=r.transcript,
        summary=r.summary,
        error=r.error,
        can_retry_summary=r.status.value == "failed" and bool(r.transcript),
        created_at=r.created_at,
        updated_at=r.updated_at,
    )


async def _read_limited(request: Request, limit: int) -> bytes:
    message = f"녹음 파일이 너무 큽니다({limit // (1024 * 1024)}MB까지)"
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > limit:
        raise RecordingInvalid("audio_too_large", message)
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            raise RecordingInvalid("audio_too_large", message)
        chunks.append(chunk)
    return b"".join(chunks)


@direct_upload_router.post(
    "/{meeting_id}/recording",
    status_code=202,
    openapi_extra={"requestBody": {"content": {t: {"schema": {"type": "string", "format": "binary"}} for t in AUDIO_TYPES}}},
)
async def upload_recording(
    meeting_id: str,
    request: Request,
    duration_seconds: int = Query(ge=1, le=MAX_DURATION_SECONDS),
    upload_key: str | None = Query(default=None, max_length=36),
    user: str = Depends(current_owner),
    service: RecordingService = Depends(recording_service),
    limit: int = Depends(max_upload_bytes),
) -> RecordingOut:
    """녹음 파일(본문에 바이트 그대로, Content-Type은 audio/mp4 등)을 올린다. 글로 바꾸기와 요약은 뒤에서 한다.

    duration_seconds는 앱이 잰 녹음 길이(초). 이 길이로 이번 달 녹음 분량을 잡는다.
    이전 녹음 기록이 있으면 새 녹음으로 바뀐다(처리 중이면 409).
    upload_key는 앱이 녹음 한 건마다 만든 번호(uuid). 같은 번호로 다시 보내면 처음 기록을 그대로 돌려준다.

    예전 방식(서버로 바로 올리기)이라 개발·시험에서만 등록한다. 운영(production)에서는 이 POST가 없어 405다.
    Cloud Run의 요청 크기 한도(32MiB) 때문에 긴 녹음이 실패하므로, 앱은 저장소로 직접 올리는 방식만 쓴다.
    """
    if not service.available:
        raise RecordingUnavailable()
    media_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    audio = await _read_limited(request, limit)
    recording = await run_in_threadpool(
        service.upload, user, meeting_id, duration_seconds, audio, media_type, upload_key
    )
    return _out(recording)


class PrepareIn(BaseModel):
    """올리기 준비. size_bytes는 녹음 파일 크기(바이트), media_type은 파일 형식(앱은 audio/mp4)."""

    duration_seconds: int = Field(ge=1, le=MAX_DURATION_SECONDS)
    size_bytes: int = Field(ge=1)
    media_type: str = Field(max_length=40)
    upload_key: str = Field(max_length=36)


class UploadOut(BaseModel):
    """파일을 보낼 곳. 앱은 headers를 그대로 붙여 method로 보낸다. 로그인 토큰은 붙이지 않는다. 주소는 기록에 남기지 않는다."""

    url: str
    method: str
    headers: dict[str, str]
    expires_at: datetime


class PrepareOut(BaseModel):
    """upload가 있으면 파일을 보낸 뒤 완료를 알린다. recording이 있으면 같은 녹음을 이미 받았으니 보낼 필요가 없다."""

    upload: UploadOut | None = None
    recording: RecordingOut | None = None


class CompleteIn(BaseModel):
    duration_seconds: int = Field(ge=1, le=MAX_DURATION_SECONDS)
    media_type: str = Field(max_length=40)
    upload_key: str = Field(max_length=36)


def _upload_out(request: Request, target: UploadTarget) -> UploadOut:
    url = target.url
    if url.startswith("/"):  # 개발용 저장소: 요청이 온 서버 주소를 앞에 붙인다
        url = str(request.base_url).rstrip("/") + url
    return UploadOut(url=url, method=target.method, headers=target.headers, expires_at=target.expires_at)


@router.post("/{meeting_id}/recording/upload")
def prepare_upload(
    meeting_id: str,
    body: PrepareIn,
    request: Request,
    user: str = Depends(current_owner),
    service: RecordingService = Depends(recording_service),
) -> PrepareOut:
    """녹음 파일을 저장소로 직접 올릴 주소를 받는다(30분 동안 쓸 수 있다). 형식, 크기, 길이, 녹음 분량 한도를 먼저 확인한다.

    upload_key는 앱이 녹음 한 건마다 만든 번호(uuid). 이 번호로 이미 받은 녹음이면 주소 대신 그 기록을 준다.
    """
    result = service.prepare_upload(
        user, meeting_id, body.duration_seconds, body.size_bytes, body.media_type.lower(), body.upload_key
    )
    if isinstance(result, Recording):
        return PrepareOut(recording=_out(result))
    return PrepareOut(upload=_upload_out(request, result))


@router.post("/{meeting_id}/recording/complete", status_code=202)
def complete_upload(
    meeting_id: str,
    body: CompleteIn,
    user: str = Depends(current_owner),
    service: RecordingService = Depends(recording_service),
) -> RecordingOut:
    """저장소에 다 올렸다고 알린다. 서버가 파일 크기와 형식을 확인한 뒤 글로 바꾸기와 요약을 뒤에서 한다.

    파일이 없으면 409(upload_missing). 같은 upload_key로 다시 알리면 처음 기록을 그대로 준다.
    """
    return _out(service.complete_upload(user, meeting_id, body.duration_seconds, body.media_type.lower(), body.upload_key))


@upload_router.put("/recording-uploads", status_code=204, include_in_schema=False)
async def receive_local_upload(request: Request) -> Response:
    """개발용 저장소(NAMECARD_RECORDING_STORAGE=local)의 올리기 주소. 운영 저장소(gcs)에서는 404."""
    store: Any = getattr(request.app.state, "recording_local_uploads", None)
    if store is None:
        return error_response(404, "not_found", "찾을 수 없는 주소입니다")
    media_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    name, limit = store.accept(request.headers.get("x-upload-token", ""), media_type)
    data = await _read_limited(request, limit)
    if not data:
        raise RecordingInvalid("empty_audio", "녹음 파일이 비어 있습니다")
    await run_in_threadpool(store.write, name, data)
    return Response(status_code=204)


@router.get("/{meeting_id}/recording")
def get_recording(
    meeting_id: str,
    user: str = Depends(current_owner),
    service: RecordingService = Depends(recording_service),
) -> RecordingOut:
    """녹음 처리 상태와 결과(전체 글, 요약). 앱은 처리 중이면 몇 초마다 다시 묻는다."""
    return _out(service.get_for_meeting(user, meeting_id))


@router.post("/{meeting_id}/recording/summary", status_code=202)
def retry_summary(
    meeting_id: str,
    user: str = Depends(current_owner),
    service: RecordingService = Depends(recording_service),
) -> RecordingOut:
    """요약만 실패했을 때 남은 전체 글로 요약을 다시 한다."""
    return _out(service.retry_summary(user, meeting_id))


@router.delete("/{meeting_id}/recording", status_code=204)
def delete_recording(
    meeting_id: str,
    user: str = Depends(current_owner),
    service: RecordingService = Depends(recording_service),
) -> Response:
    """녹음 기록(전체 글, 요약)을 지운다. 회의에 넣은 요약은 회의 기록에 그대로 남는다."""
    service.delete_for_meeting(user, meeting_id)
    return Response(status_code=204)


def install_error_handlers(app: FastAPI) -> None:
    """회의 녹음 규칙 오류를 공통 오류 형식으로 바꾸는 처리기를 등록한다."""

    @app.exception_handler(RecordingUnavailable)
    def _unavailable(_: Request, __: RecordingUnavailable) -> JSONResponse:
        return error_response(503, "recording_unavailable", "지금은 회의 녹음 요약을 쓸 수 없습니다")

    @app.exception_handler(RecordingMeetingNotFound)
    def _meeting(_: Request, __: RecordingMeetingNotFound) -> JSONResponse:
        return error_response(404, "meeting_not_found", "회의를 찾을 수 없습니다")

    @app.exception_handler(RecordingNotFound)
    def _missing(_: Request, __: RecordingNotFound) -> JSONResponse:
        return error_response(404, "recording_not_found", "이 회의에는 녹음이 없습니다")

    @app.exception_handler(RecordingInProgress)
    def _busy(_: Request, __: RecordingInProgress) -> JSONResponse:
        return error_response(409, "recording_in_progress", "이 회의의 녹음을 아직 처리하는 중입니다")

    @app.exception_handler(NothingToSummarize)
    def _nothing(_: Request, __: NothingToSummarize) -> JSONResponse:
        return error_response(409, "nothing_to_summarize", "지금은 요약을 다시 할 수 없습니다")

    @app.exception_handler(RecordingInvalid)
    def _invalid(_: Request, exc: RecordingInvalid) -> JSONResponse:
        status = {
            "audio_too_large": 413,
            "unsupported_audio": 415,
            "upload_missing": 409,
            "upload_token_invalid": 403,
        }.get(exc.code, 422)
        return error_response(status, exc.code, exc.message)
