"""계정 주소: 일회용 번호 발급, 구글로 로그인, 로그아웃, 내 정보, 계정 삭제. 그리고 다른 모듈이 쓰는 "요청한 사용자" 확인 의존성.

앱은 먼저 POST /auth/nonce로 일회용 번호를 받아 구글 로그인 요청에 싣고, 받은 구글 확인증을 POST /auth/google로 보낸다.
앱은 로그인 응답의 access_token을 이후 요청마다 Authorization: Bearer <토큰> 헤더로 보낸다.
계정 삭제(DELETE /me)는 바로 지우지 않고 30일 뒤에 지운다. 그 사이 로그인하면 403(지워질 시각 포함)을 받고,
restore=true로 다시 로그인하면 되살아난다.
"""

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, Header, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg.errors import ForeignKeyViolation
from pydantic import BaseModel, Field, TypeAdapter

from namecard_server.accounts.application import AccountService
from namecard_server.accounts.domain import (
    DEV_USER_NAME_MAX,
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


DEV_DEFAULT_USER = "dev-user"


def current_account_id(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    # 길이는 시험 사용자 경로 안에서만 검사한다. 여기서 검사하면 운영에서도 무시할 헤더가 422를 일으킨다
    x_dev_user: str | None = Header(default=None),
    service: AccountService = Depends(account_service),
) -> UUID:
    """보호된 주소에서 요청한 사용자 번호를 얻는다. 토큰이 없거나 틀리면 401.

    Authorization 헤더가 있으면 언제나 토큰으로만 판단한다(값이 비었거나 형식이 틀려도 401).
    Authorization 헤더가 아예 없을 때, 개발 환경에서만 시험 사용자를 쓴다(X-Dev-User 헤더의 이름, 없으면 dev-user).
    개발 환경이 아니면 X-Dev-User는 무시한다. 앱에 구글 로그인을 붙이기 전까지의 임시 경로다.
    """
    if "authorization" in request.headers or not service.dev_login_enabled:
        return service.authenticate(_token(credentials))
    name = x_dev_user or DEV_DEFAULT_USER
    if len(name) > DEV_USER_NAME_MAX:
        raise RequestValidationError(
            [{"type": "string_too_long", "loc": ("header", "x-dev-user"), "msg": "too long", "input": None}]
        )
    return service.dev_user(name)


class GoogleLoginIn(BaseModel):
    # 앱이 Credential Manager로 받은 구글 ID 토큰. 보통 1~2KB
    id_token: str = Field(min_length=1, max_length=4096, repr=False)
    # 삭제를 요청한 계정이면 되살린다. false면 그런 계정은 403(account_deletion_pending)을 받는다
    restore: bool = False


class DeletionOut(BaseModel):
    delete_after: datetime  # 이 시각이 지나면 완전히 지운다. 그 전에 같은 구글 계정으로 로그인하면 되살릴 수 있다


class NonceOut(BaseModel):
    nonce: str
    expires_at: datetime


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
    "/auth/nonce",
    response_model=NonceOut,
    responses={503: {"model": ErrorOut, "description": "지금은 로그인할 수 없음"}},
)
def issue_nonce(response: Response, service: AccountService = Depends(account_service)) -> NonceOut:
    """구글 로그인 한 번에 쓸 일회용 번호. 10분 안에 한 번만 쓸 수 있다. 로그인 전에 부르므로 토큰이 필요 없다."""
    issued = service.issue_nonce()
    response.headers["Cache-Control"] = "no-store"
    return NonceOut(nonce=issued.nonce, expires_at=issued.expires_at)


@router.post(
    "/auth/google",
    response_model=LoginOut,
    responses={403: {"model": ErrorOut, "description": "계정 삭제 진행 중(error.delete_after에 지워질 시각)"},
               503: {"model": ErrorOut, "description": "지금은 로그인할 수 없음"}},
)
def login_with_google(
    body: GoogleLoginIn, response: Response, service: AccountService = Depends(account_service)
) -> LoginOut:
    result = service.login_with_google(body.id_token, restore=body.restore)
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


@router.delete("/me", response_model=DeletionOut)
def delete_me(user_id: UUID = Depends(current_account_id), service: AccountService = Depends(account_service)) -> DeletionOut:
    """내 계정 삭제를 요청한다. 30일 뒤에 명함, 메모, 합친 기록, 회의, 명함 인식 기록, 사용량, 로그인 기록을 모두 지운다.

    요청하면 이 토큰을 포함한 모든 로그인 토큰을 바로 쓸 수 없다. 30일 안에 같은 구글 계정으로 로그인해 되살리기를
    고르면 그대로 돌아온다. 폰 캘린더에 쓴 일정과 내보낸 파일은 서버 밖이라 남는다.
    """
    return DeletionOut(delete_after=service.request_deletion(user_id))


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

    @app.exception_handler(ForeignKeyViolation)
    def _deleted_meanwhile(request: Request, _: ForeignKeyViolation) -> JSONResponse:
        # 토큰 확인을 통과한 직후 계정 삭제가 끝나면, 이 요청의 저장이 사라진 사용자를 가리켜 외래 키 오류가 난다.
        # 그때는 토큰이 이제 무효이므로 401로 답한다. 토큰이 아직 유효하면 다른 원인이라 500으로 둔다
        header = request.headers.get("authorization", "")
        scheme, _, token = header.partition(" ")
        if scheme.lower() == "bearer" and token:
            try:
                request.app.state.account_service.authenticate(token)
            except Unauthenticated:
                return error_response(401, "unauthorized", "로그인이 필요합니다", headers=_WWW_AUTHENTICATE)
        return error_response(500, "internal_error", "서버 오류가 났습니다")

    @app.exception_handler(AccountDeletionPending)
    def _deletion(_: Request, exc: AccountDeletionPending) -> JSONResponse:
        # 공통 오류 형식에 지워질 시각을 더한다. 앱은 이 시각을 보여 주고 되살릴지 묻는다
        return JSONResponse(
            status_code=403,
            content={"error": {
                "code": "account_deletion_pending",
                "message": "삭제를 요청한 계정입니다. 지워지기 전에 되살릴 수 있습니다",
                "fields": [],
                # DELETE /me 응답과 같은 형식(pydantic 날짜 직렬화)으로 쓴다
                "delete_after": TypeAdapter(datetime).dump_python(exc.delete_after, mode="json"),
            }},
        )
