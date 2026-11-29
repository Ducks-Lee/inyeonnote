"""계정 주소: 일회용 번호 발급, 구글로 로그인, 로그아웃, 내 정보, 계정 삭제. 그리고 다른 모듈이 쓰는 "요청한 사용자" 확인 의존성.

앱은 먼저 POST /auth/nonce로 일회용 번호를 받아 구글 로그인 요청에 싣고, 받은 구글 확인증을 POST /auth/google로 보낸다.
앱은 로그인 응답의 access_token을 이후 요청마다 Authorization: Bearer <토큰> 헤더로 보낸다.
계정 삭제(DELETE /me)는 바로 지우지 않고 30일 뒤에 지운다. 그 사이 로그인하면 403(지워질 시각 포함)을 받고,
restore=true로 다시 로그인하면 되살아난다.
"""

import html
from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, Header, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse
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
from namecard_server.shared.rate_limit import enforce_user_limits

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
        user = service.authenticate(_token(credentials))
    else:
        name = x_dev_user or DEV_DEFAULT_USER
        if len(name) > DEV_USER_NAME_MAX:
            raise RequestValidationError(
                [{"type": "string_too_long", "loc": ("header", "x-dev-user"), "msg": "too long", "input": None}]
            )
        user = service.dev_user(name)
    # 확인된 사용자 번호로 쓰기 횟수를 센다(기기가 여러 대여도 한 사람). 넘으면 429
    enforce_user_limits(request, str(user))
    return user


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


# ---- 웹 계정 삭제 페이지 ----
# 플레이 정책상 앱을 지운 사람도 웹에서 계정 삭제를 요청할 수 있어야 한다. 앱과 같은 규칙으로 받는다.
# GET /account/delete(안내와 구글 로그인 버튼), GET /account/delete.js(페이지 스크립트, CSP를 좁게 두려고 분리),
# POST /account/delete(구글 확인증으로 본인 확인 뒤 삭제 요청. 가입한 계정이 없으면 새로 만들지 않는다).
# 웹 client ID 설정(NAMECARD_GOOGLE_WEB_CLIENT_ID)이 없으면 버튼 없이 앱에서 지우는 방법만 안내한다.

web_router = APIRouter(tags=["accounts-web"], responses=ERROR_RESPONSES)

_GSI = "https://accounts.google.com"
_HEADERS = {
    "Cache-Control": "no-store, max-age=0",
    "X-Content-Type-Options": "nosniff",
    # 구글 로그인 버튼은 요청한 페이지의 출처를 확인하므로 출처만 보내는 기본값을 쓴다
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Content-Security-Policy": (
        f"default-src 'none'; script-src 'self' {_GSI}/gsi/client; connect-src 'self' {_GSI}/gsi/; "
        f"frame-src {_GSI}/gsi/; style-src 'unsafe-inline' {_GSI}/gsi/style; "
        "frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
    ),
}

_PAGE = """<!doctype html>
<html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>명함 앱 계정 삭제</title>
<style>
body{{font-family:system-ui,sans-serif;margin:0;background:#f4f4f6;color:#1d1d1f}}
main{{max-width:32rem;margin:2rem auto;background:#fff;border-radius:1rem;padding:1.5rem;box-shadow:0 1px 4px #0002}}
h1{{margin:0 0 1rem;font-size:1.5rem}} h2{{font-size:1.05rem;margin:1.4rem 0 .4rem}}
li{{margin:.25rem 0}} #result{{margin-top:1rem;font-weight:600}} .err{{color:#b00020}}
</style></head><body><main>
<h1>명함 앱 계정 삭제</h1>
<p>계정을 지우면 서버에 있는 내 기록을 모두 지웁니다.</p>
<h2>지우는 것</h2>
<ul>
<li>명함, 메모, 명함 사진, 합친 기록</li>
<li>회의 기록과 녹음에서 만든 글과 요약</li>
<li>내 전자명함, 교환 기록, 연락 기록, 관계 분류</li>
<li>사용량과 로그인 기록</li>
</ul>
<h2>언제 지워지나요</h2>
<ul>
<li>요청하면 바로 모든 기기에서 로그아웃되고, {grace} 뒤에 완전히 지웁니다.</li>
<li>{grace} 안에 앱에서 같은 구글 계정으로 로그인하고 되살리기를 고르면 그대로 돌아옵니다.</li>
<li>같은 달에 다시 가입해 무료 한도를 다시 받는 것을 막으려고, 사용자 번호, 가입일, 삭제 요청일, 삭제일, 구글 계정을 알아볼 수 없게 바꾼 값, 그달 인식 횟수만 {retention} 동안 남깁니다.</li>
<li>폰 캘린더에 쓴 일정, 폰 연락처에 저장한 명함, 내보낸 파일은 서버 밖에 있어 지워지지 않습니다.</li>
<li>명함 교환으로 상대 명함 목록에 저장된 내 명함 글자(이름, 연락처 등)는 종이 명함처럼 상대의 기록이라 지워지지 않습니다. 상대가 받은 내 사진은 지워집니다.</li>
</ul>
<h2>앱에서 지우기</h2>
<p>앱의 [계정] 화면에서 [계정 삭제]를 누릅니다.</p>
<h2>여기서 지우기</h2>
{action}
<p id="result" role="status"></p>
</main>{script}</body></html>"""

_NO_BUTTON = "<p>지금은 웹에서 본인 확인을 할 수 없습니다. 앱에서 지워 주세요.</p>"


def _web_client_id(request: Request) -> str:
    return getattr(request.app.state, "account_web_client_id", "") or ""


def _period(days: int) -> str:
    """안내 문구용 기간. 365일 단위는 "1년"처럼 쓴다."""
    return f"{days // 365}년" if days % 365 == 0 else f"{days}일"


def _deletion_days(request: Request) -> tuple[int, int]:
    """(삭제 유예 일수, 삭제 계정 기록 보관 일수). 설정을 바꾸면 안내 문구도 따라간다."""
    return getattr(request.app.state, "account_deletion_days", (30, 365))


@web_router.get("/account/delete", response_class=HTMLResponse, include_in_schema=False)
def deletion_page(request: Request) -> HTMLResponse:
    client_id = _web_client_id(request)
    grace_days, retention_days = _deletion_days(request)
    periods = {"grace": _period(grace_days), "retention": _period(retention_days)}
    if not client_id:
        return HTMLResponse(_PAGE.format(action=_NO_BUTTON, script="", **periods), headers=_HEADERS)
    action = (
        "<p>삭제할 계정의 구글 계정으로 로그인하면 한 번 더 물은 뒤 삭제를 요청합니다.</p>"
        f'<div id="signin" data-client-id="{html.escape(client_id, quote=True)}" '
        f'data-grace="{html.escape(periods["grace"], quote=True)}"></div>'
    )
    script = f'<script src="{_GSI}/gsi/client" async></script><script src="/account/delete.js" defer></script>'
    return HTMLResponse(_PAGE.format(action=action, script=script, **periods), headers=_HEADERS)


# 버튼을 그리기 전에 일회용 번호를 받아 구글 로그인 요청에 싣는다(앱 로그인과 같은 재사용 방지)
_SCRIPT = """(function () {
  var box = document.getElementById('signin');
  var out = document.getElementById('result');
  function show(text, bad) { out.textContent = text; out.className = bad ? 'err' : ''; }
  // 일회용 번호는 10분 유효하다. 브라우저 시계는 틀릴 수 있어 받은 때부터 9분 뒤에 새로 받는다
  var REFRESH_MS = 9 * 60 * 1000, waited = 0, refresh = null, failures = 0;
  function start() {
    if (!window.google || !google.accounts || !google.accounts.id) {
      // 광고 차단이나 네트워크 정책으로 구글 로그인 스크립트가 막히면 10초 뒤 안내한다
      waited += 200;
      if (waited >= 10000) { show('구글 로그인을 불러오지 못했습니다. 다른 브라우저로 열거나 앱에서 지워 주세요.', true); return; }
      setTimeout(start, 200);
      return;
    }
    fetch('/auth/nonce', { method: 'POST' }).then(function (r) {
      if (!r.ok) throw new Error('nonce');
      return r.json();
    }).then(function (n) {
      failures = 0;
      google.accounts.id.initialize({ client_id: box.dataset.clientId, nonce: n.nonce, callback: send });
      box.textContent = '';
      google.accounts.id.renderButton(box, { text: 'continue_with', locale: 'ko' });
      if (out.className === 'err') show('');
      // 페이지를 오래 열어 둔 경우를 위해 만료 전에 새 번호로 버튼을 다시 그린다
      clearTimeout(refresh);
      refresh = setTimeout(start, REFRESH_MS);
    }).catch(function () {
      // 실패하면 만료될 번호가 실린 버튼을 지우고, 간격을 늘려 가며(5초부터 1분까지) 다시 받는다
      box.textContent = '';
      show('지금은 본인 확인을 시작할 수 없습니다. 잠시 뒤 다시 시도합니다.', true);
      failures += 1;
      clearTimeout(refresh);
      refresh = setTimeout(start, Math.min(5000 * Math.pow(2, failures - 1), 60000));
    });
  }
  function send(resp) {
    clearTimeout(refresh);
    if (!window.confirm('이 구글 계정의 명함 앱 계정을 삭제할까요? ' + box.dataset.grace + ' 뒤에 완전히 지워집니다.')) {
      show('삭제하지 않았습니다. 다시 하려면 페이지를 새로 여세요.');
      return;
    }
    show('요청하는 중입니다');
    fetch('/account/delete', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ id_token: resp.credential })
    }).then(function (r) { return r.json().then(function (b) { return { ok: r.ok, body: b }; }); })
      .then(function (x) {
        if (!x.ok) { show('본인 확인에 실패했습니다. 페이지를 새로 열어 다시 해 주세요.', true); return; }
        if (x.body.result === 'no_account') { show('이 구글 계정으로 가입한 명함 앱 계정이 없습니다.'); return; }
        show('삭제를 요청했습니다. ' + new Date(x.body.delete_after).toLocaleDateString('ko-KR') + '에 완전히 지워집니다.');
      }).catch(function () { show('서버에 연결하지 못했습니다. 잠시 뒤 다시 해 주세요.', true); });
  }
  start();
})();
"""


@web_router.get("/account/delete.js", include_in_schema=False)
def deletion_script() -> Response:
    return Response(_SCRIPT, media_type="text/javascript; charset=utf-8", headers=_HEADERS)


class WebDeletionIn(BaseModel):
    id_token: str = Field(min_length=1, max_length=8192)


class WebDeletionOut(BaseModel):
    result: str  # requested: 삭제를 요청함, no_account: 이 구글 계정으로 가입한 계정이 없음
    delete_after: datetime | None = None


@web_router.post("/account/delete", response_model=WebDeletionOut)
def request_deletion(
    body: WebDeletionIn, response: Response, service: AccountService = Depends(account_service)
) -> WebDeletionOut:
    """웹 계정 삭제 요청. 구글 확인증(일회용 번호 포함)으로 본인을 확인한다. 실패하면 401, 로그인 설정이 없으면 503."""
    response.headers["Cache-Control"] = "no-store"
    delete_after = service.request_deletion_with_google(body.id_token)
    if delete_after is None:
        return WebDeletionOut(result="no_account")
    return WebDeletionOut(result="requested", delete_after=delete_after)
