"""오류 응답 형식. 모든 오류는 {"error": {"code", "message", "fields"}} 모양으로 돌려준다."""

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException  # 없는 주소(404), 허용 안 된 방식(405)도 여기로 온다

from namecard_server.domain.cards import (
    CardChangedConcurrently,
    CardNotFound,
    CardValidationError,
    IdempotencyConflict,
)


class FieldErrorOut(BaseModel):
    field: str
    message: str


class ErrorBody(BaseModel):
    code: str
    message: str
    fields: list[FieldErrorOut]


class ErrorOut(BaseModel):
    """모든 오류 응답의 모양. 자동 생성 API 문서에도 이 모양으로 적힌다."""

    error: ErrorBody


ERROR_RESPONSES: dict[int | str, dict] = {
    code: {"model": ErrorOut, "description": desc}
    for code, desc in [(401, "로그인 필요"), (404, "명함 없음"), (409, "충돌"), (422, "입력 오류")]
}


def _error(
    status_code: int,
    code: str,
    message: str,
    fields: list[dict] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"error": {"code": code, "message": message, "fields": fields or []}},
        headers=headers,
    )


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(CardValidationError)
    def _invalid(_: Request, exc: CardValidationError) -> JSONResponse:
        fields = [{"field": e.field, "message": e.message} for e in exc.errors]
        return _error(422, "invalid_card", str(exc), fields)

    @app.exception_handler(CardNotFound)
    def _not_found(_: Request, __: CardNotFound) -> JSONResponse:
        return _error(404, "card_not_found", "명함을 찾을 수 없습니다")

    @app.exception_handler(CardChangedConcurrently)
    def _changed(_: Request, __: CardChangedConcurrently) -> JSONResponse:
        return _error(409, "card_changed", "다른 곳에서 먼저 고쳤습니다. 다시 불러온 뒤 고쳐 주세요")

    @app.exception_handler(IdempotencyConflict)
    def _conflict(_: Request, __: IdempotencyConflict) -> JSONResponse:
        return _error(409, "idempotency_conflict", "같은 요청 번호로 다른 내용이 왔습니다")

    @app.exception_handler(RequestValidationError)
    def _bad_request(_: Request, exc: RequestValidationError) -> JSONResponse:
        fields = [{"field": ".".join(str(p) for p in e["loc"][1:]), "message": e["msg"]} for e in exc.errors()]
        return _error(422, "invalid_request", "요청 형식이 올바르지 않습니다", fields)

    @app.exception_handler(HTTPException)
    def _http(_: Request, exc: HTTPException) -> JSONResponse:
        code = {401: "unauthorized", 404: "not_found", 405: "method_not_allowed"}.get(exc.status_code, "error")
        return _error(exc.status_code, code, str(exc.detail), headers=exc.headers)
