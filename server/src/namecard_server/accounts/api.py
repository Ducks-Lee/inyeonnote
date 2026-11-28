"""계정 주소: 구글로 로그인, 로그아웃, 내 정보. 그리고 다른 모듈이 쓰는 "요청한 사용자" 확인 의존성.

앱은 로그인 응답의 access_token을 이후 요청마다 Authorization: Bearer <토큰> 헤더로 보낸다.
"""

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, Request, Response, status
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from namecard_server.accounts.application import AccountService
from namecard_server.accounts.domain import (
    AccountDeletionPending,
    InvalidCredential,
    LoginUnavailable,
    Unauthenticated,
)
from namecard_server.shared.errors import ERROR_RESPONSES, ErrorOut, error_response

router = APIRouter(tags=["accounts"], responses=ERROR_RESPONSES)
_bearer = HTTPBearer(auto_error=False)  # 헤더가 없을 때 직접 공통 오류 형식으로 401을 낸다
_WWW_AUTHENTICATE = {"WWW-Authenticate": "Bearer"}


def account_service(request: Request) -> AccountService:
    # main.py가 조립해 둔 것을 쓴다
    return request.app.state.account_service


def _token(credentials: HTTPAuthorizationCredentials | None) -> str:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise Unauthenticated()
    return credentials.credentials


def current_account_id(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    service: AccountService = Depends(account_service),
) -> UUID:
    """보호된 주소에서 요청한 사용자 번호를 얻는다. 토큰이 없거나 틀리면 401."""
    return service.authenticate(_token(credentials))


class GoogleLoginIn(BaseModel):
    # 앱이 Credential Manager로 받은 구글 ID 토큰. 보통 1~2KB
    id_token: str = Field(min_length=1, max_length=4096, repr=False)


class UserOut(BaseModel):
    id: UUID
    display_name: str


class LoginOut(BaseModel):
    access_token: str = Field(repr=False)
    token_type: str = "bearer"
    expires_at: datetime
    user: UserOut
    created: bool  # 이번 로그인으로 가입했는지


class IdentityOut(BaseModel):
    provider: str
    email: str | None


class MeOut(BaseModel):
    id: UUID
    display_name: str
    created_at: datetime
    identities: list[IdentityOut]


@router.post(
    "/auth/google",
    response_model=LoginOut,
    responses={403: {"model": ErrorOut, "description": "계정 삭제 진행 중"},
               503: {"model": ErrorOut, "description": "지금은 로그인할 수 없음"}},
)
def login_with_google(
    body: GoogleLoginIn, response: Response, service: AccountService = Depends(account_service)
) -> LoginOut:
    result = service.login_with_google(body.id_token)
    response.headers["Cache-Control"] = "no-store"  # 토큰이 든 응답을 중간 캐시나 기기에 남기지 않는다
    return LoginOut(
        access_token=result.token,
        expires_at=result.expires_at,
        user=UserOut(id=result.user.id, display_name=result.user.display_name),
        created=result.created,
    )


@router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    service: AccountService = Depends(account_service),
) -> Response:
    token = _token(credentials)
    service.authenticate(token)  # 유효한 토큰만 로그아웃을 받는다(틀린 토큰은 401)
    service.logout(token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me", response_model=MeOut)
def me(user_id: UUID = Depends(current_account_id), service: AccountService = Depends(account_service)) -> MeOut:
    profile = service.profile(user_id)
    return MeOut(
        id=profile.user.id,
        display_name=profile.user.display_name,
        created_at=profile.user.created_at,
        identities=[IdentityOut(provider=i.provider, email=i.email) for i in profile.identities],
    )


def install_error_handlers(app: FastAPI) -> None:
    """계정 규칙 오류를 공통 오류 형식으로 바꾼다. 오류 문구에 토큰을 넣지 않는다."""

    @app.exception_handler(Unauthenticated)
    def _unauthenticated(_: Request, __: Unauthenticated) -> JSONResponse:
        return error_response(401, "unauthorized", "로그인이 필요합니다", headers=_WWW_AUTHENTICATE)

    @app.exception_handler(InvalidCredential)
    def _invalid(_: Request, __: InvalidCredential) -> JSONResponse:
        return error_response(401, "invalid_credential", "구글 로그인 정보를 확인하지 못했습니다. 다시 로그인해 주세요")

    @app.exception_handler(LoginUnavailable)
    def _unavailable(_: Request, __: LoginUnavailable) -> JSONResponse:
        return error_response(503, "login_unavailable", "지금은 로그인할 수 없습니다. 잠시 뒤 다시 시도해 주세요")

    @app.exception_handler(AccountDeletionPending)
    def _deletion(_: Request, __: AccountDeletionPending) -> JSONResponse:
        return error_response(403, "account_deletion_pending", "계정 삭제가 진행 중입니다")
