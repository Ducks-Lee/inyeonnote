"""사용량 오류를 공통 오류 형식으로 바꾼다. 사용량 모듈은 아직 자기 주소가 없다(다른 모듈이 부른다)."""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from namecard_server.shared.errors import error_response
from namecard_server.usage.domain import BudgetExhausted, LimitExceeded, LimitScope


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(LimitExceeded)
    def _limit(_: Request, exc: LimitExceeded) -> JSONResponse:
        scope = "오늘" if exc.scope == LimitScope.DAY else "이번 달"
        message = f"{scope} 쓸 수 있는 횟수를 다 썼습니다. {exc.retry_on.month}월 {exc.retry_on.day}일부터 다시 쓸 수 있습니다"
        return error_response(
            429,
            "usage_limit_exceeded",
            message,
            [{"field": "scope", "message": exc.scope.value}, {"field": "retry_on", "message": exc.retry_on.isoformat()}],
        )

    @app.exception_handler(BudgetExhausted)
    def _budget(_: Request, exc: BudgetExhausted) -> JSONResponse:
        return error_response(
            503,
            "service_budget_exhausted",
            "지금은 인식 기능을 쓸 수 없습니다. 내일 다시 써 주세요",
            [{"field": "retry_on", "message": exc.retry_on.isoformat()}],
        )
