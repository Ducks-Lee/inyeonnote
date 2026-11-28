"""회의 녹음 주소: 올리기, 처리 상태와 결과 보기, 요약 다시 하기, 지우기.

주소는 회의 아래에 둔다(/meetings/{회의 번호}/recording). 회의 하나에 녹음 기록 하나.
"""

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel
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
)
from namecard_server.shared.errors import ERROR_RESPONSES, error_response

router = APIRouter(prefix="/meetings", tags=["회의 녹음"], responses=ERROR_RESPONSES)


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


@router.post(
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
    """
    if not service.available:
        raise RecordingUnavailable()
    media_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    audio = await _read_limited(request, limit)
    recording = await run_in_threadpool(
        service.upload, user, meeting_id, duration_seconds, audio, media_type, upload_key
    )
    return _out(recording)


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
        status = {"audio_too_large": 413, "unsupported_audio": 415}.get(exc.code, 422)
        return error_response(status, exc.code, exc.message)
