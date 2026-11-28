"""오류 응답 형식. 모든 오류는 {"error": {"code", "message", "fields"}} 모양으로 돌려준다.

여기서는 모든 모듈에 공통인 오류(요청 형식 오류, 없는 주소, 로그인 필요)만 처리한다.
각 모듈의 규칙 오류는 그 모듈이 error_response로 처리기를 등록한다.
"""

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException  # 없는 주소(404), 허용 안 된 방식(405)도 여기로 온다

from namecard_server.shared.rate_limit import TooManyRequests, retry_after_header, too_many_body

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
    for code, desc in [(401, "로그인 필요"), (404, "찾을 수 없음"), (409, "충돌"), (422, "입력 오류")]
}


def error_response(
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
    """모든 모듈에 공통인 오류 처리기를 등록한다."""

    @app.exception_handler(RequestValidationError)
    def _bad_request(_: Request, exc: RequestValidationError) -> JSONResponse:
        fields = [{"field": ".".join(str(p) for p in e["loc"][1:]), "message": e["msg"]} for e in exc.errors()]
        return error_response(422, "invalid_request", "요청 형식이 올바르지 않습니다", fields)

    @app.exception_handler(TooManyRequests)
    def _too_many(_: Request, exc: TooManyRequests) -> JSONResponse:
        headers = {"Retry-After": retry_after_header(exc.retry_after)}
        return JSONResponse(status_code=429, content=too_many_body(), headers=headers)

    @app.exception_handler(HTTPException)
    def _http(_: Request, exc: HTTPException) -> JSONResponse:
        code = {401: "unauthorized", 404: "not_found", 405: "method_not_allowed"}.get(exc.status_code, "error")
        return error_response(exc.status_code, code, str(exc.detail), headers=exc.headers)
