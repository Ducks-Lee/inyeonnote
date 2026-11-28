"""명함 교환 주소.

- 로그인 필요: 내 전자명함(/me/card), 교환 요청(/exchanges).
- 로그인 없이 열림: 웹 명함(/c/{주소 값})과 연락처 파일(/c/{주소 값}.vcf). 앱이 없어도 열린다.
  공개한 칸만 보이고, 검색 엔진 수집·캐시·참조 주소 전달을 막는 머리글을 붙인다.

웹 명함 주소 값은 비밀번호처럼 다룬다. 앱 안에서 주소 값을 보내는 미리보기와 교환 요청은 경로가 아니라 본문에 싣는다
(경로는 접속 기록에 남기 때문이다).
"""

import html
import threading
import time
from collections import deque
from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, Path, Request, Response, status
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from namecard_server.accounts import current_account_id
from namecard_server.exchanges.application import ExchangeService
from namecard_server.exchanges.domain import (
    ALL_FIELDS,
    MAX_CAREER,
    MAX_INTERESTS,
    CardContent,
    Channel,
    ExchangeChanged,
    ExchangeClosed,
    ExchangeNotFound,
    ExchangeRequest,
    ExchangeValidationError,
    LinkNotFound,
    MyCard,
    MyCardChanged,
    MyCardRequired,
    SelfExchange,
    Status,
    TooManyRequests,
    to_vcard,
)
from namecard_server.shared.errors import ERROR_RESPONSES, error_response

router = APIRouter(tags=["exchanges"], responses=ERROR_RESPONSES)
web_router = APIRouter(tags=["web-card"], include_in_schema=False)

_STRICT = ConfigDict(extra="forbid")
_TOKEN = r"^[A-Za-z0-9_-]{32,64}$"
FieldName = Literal["name", "company", "department", "title", "phones", "email", "address", "website", "career", "interests"]


def exchange_service(request: Request) -> ExchangeService:
    return request.app.state.exchange_service


def current_owner(account_id: UUID = Depends(current_account_id)) -> str:
    return str(account_id)


# --- 웹 명함 열기 횟수 제한(서버 한 대 기준, 메모리) ---


class _WebLimiter:
    """같은 접속 주소에서 1분에 열 수 있는 웹 명함 횟수. 주소 값을 마구 넣어 보는 시도를 늦춘다."""

    def __init__(self, per_minute: int = 60, max_clients: int = 10_000):
        self._per_minute = per_minute
        self._max_clients = max_clients
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, client: str) -> bool:
        now = time.monotonic()
        with self._lock:
            if len(self._hits) > self._max_clients:  # 기록이 너무 커지면 비운다
                self._hits.clear()
            hits = self._hits.setdefault(client, deque())
            while hits and now - hits[0] > 60:
                hits.popleft()
            if len(hits) >= self._per_minute:
                return False
            hits.append(now)
            return True


web_limiter = _WebLimiter()


# --- 들어오는 값 ---


class CardContentIn(BaseModel):
    model_config = _STRICT
    name: str = Field("", max_length=200)
    company: str = Field("", max_length=200)
    department: str = Field("", max_length=200)
    title: str = Field("", max_length=200)
    phones: list[str] = Field(default_factory=list, max_length=10)
    email: str = Field("", max_length=320)
    address: str = Field("", max_length=500)
    website: str = Field("", max_length=500)
    career: str = Field("", max_length=MAX_CAREER * 2)  # 앞뒤 공백을 지운 뒤 도메인이 정확히 검사한다
    interests: str = Field("", max_length=MAX_INTERESTS * 2)

    def to_domain(self) -> CardContent:
        return CardContent(**{**self.model_dump(), "phones": tuple(self.phones)})


class MyCardIn(CardContentIn):
    public_fields: list[FieldName] | None = Field(None, max_length=len(ALL_FIELDS))
    expected_version: int | None = Field(None, ge=1)


class TokenIn(BaseModel):
    model_config = _STRICT
    token: str = Field(pattern=_TOKEN)


class ApproveIn(BaseModel):
    model_config = _STRICT
    expires_at: datetime | None = None  # 화면에서 본 요청의 기한. 보내면 그사이 내용이 바뀌었는지 확인한다


class ExchangeIn(TokenIn):
    channel: Literal["qr", "link", "nfc"] = "qr"


# --- 나가는 값 ---


class CardContentOut(BaseModel):
    name: str
    company: str
    department: str
    title: str
    phones: list[str]
    email: str
    address: str
    website: str
    career: str
    interests: str

    @classmethod
    def of(cls, c: CardContent) -> "CardContentOut":
        return cls(**{**c.__dict__, "phones": list(c.phones)})


class MyCardOut(BaseModel):
    card: CardContentOut  # 내 전자명함 전체(나만 봄)
    public_fields: list[str]
    public_card: CardContentOut  # 다른 사람에게 보이는 내용
    link_token: str  # 웹 명함 주소 값. 앱은 자기 서버 주소 뒤에 /c/{값}을 붙여 QR과 공유 주소를 만든다
    web_path: str
    version: int
    updated_at: datetime

    @classmethod
    def of(cls, m: MyCard) -> "MyCardOut":
        return cls(
            card=CardContentOut.of(m.content),
            public_fields=list(m.public_fields),
            public_card=CardContentOut.of(m.public_content),
            link_token=m.link_token,
            web_path=f"/c/{m.link_token}",
            version=m.version,
            updated_at=m.updated_at,
        )


class PreviewOut(BaseModel):
    card: CardContentOut  # 공개한 칸만
    is_me: bool


class RequestOut(BaseModel):
    id: str
    status: str
    channel: str
    created_at: datetime
    expires_at: datetime
    decided_at: datetime | None
    # 상대가 먼저 나에게 보낸 요청이 있어 바로 교환됐을 때(서로 요청), 내 명함 목록에 생긴 상대 명함. 그 밖에는 null
    card_id: str | None = None


class IncomingOut(BaseModel):
    id: str
    requester_card: CardContentOut  # 요청한 사람이 보낸 공개 명함
    channel: str
    created_at: datetime
    expires_at: datetime


class IncomingListOut(BaseModel):
    count: int
    requests: list[IncomingOut]


class ApproveOut(BaseModel):
    request: RequestOut
    card_id: str  # 내 명함 목록에 생긴 상대 명함


def _request_out(r: ExchangeRequest, now: datetime) -> RequestOut:
    return RequestOut(
        id=r.id,
        status=r.status_at(now).value,
        channel=r.channel.value,
        created_at=r.created_at,
        expires_at=r.expires_at,
        decided_at=r.decided_at,
    )


# --- 내 전자명함 ---


@router.get("/me/card", response_model=MyCardOut)
def get_my_card(owner: str = Depends(current_owner), service: ExchangeService = Depends(exchange_service)):
    card = service.my_card(owner)
    if card is None:
        return error_response(404, "my_card_not_found", "아직 내 전자명함이 없습니다")
    return MyCardOut.of(card)


@router.put("/me/card", response_model=MyCardOut)
def put_my_card(
    body: MyCardIn, owner: str = Depends(current_owner), service: ExchangeService = Depends(exchange_service)
) -> MyCardOut:
    public = list(body.public_fields) if body.public_fields is not None else None
    content = CardContentIn.model_validate(body.model_dump(exclude={"public_fields", "expected_version"}))
    saved = service.save_my_card(owner, content.to_domain(), public, body.expected_version)
    return MyCardOut.of(saved)


@router.post("/me/card/link", response_model=MyCardOut)
def renew_link(owner: str = Depends(current_owner), service: ExchangeService = Depends(exchange_service)) -> MyCardOut:
    return MyCardOut.of(service.renew_link(owner))


# --- 교환 ---


@router.post("/exchanges/preview", response_model=PreviewOut)
def preview(
    body: TokenIn, owner: str = Depends(current_owner), service: ExchangeService = Depends(exchange_service)
) -> PreviewOut:
    card = service.card_by_link(body.token)
    return PreviewOut(card=CardContentOut.of(card.public_content), is_me=card.user_id == owner)


@router.post("/exchanges", response_model=RequestOut, status_code=status.HTTP_201_CREATED)
def request_exchange(
    body: ExchangeIn, owner: str = Depends(current_owner), service: ExchangeService = Depends(exchange_service)
) -> RequestOut:
    r = service.request_exchange(owner, body.token, Channel(body.channel))
    out = _request_out(r, service.now())
    if r.status == Status.APPROVED:  # 서로 요청이거나 방금 교환을 마친 사이: 내 목록에 생긴 상대 명함을 알려 준다
        out.card_id = r.owner_card_id if r.owner_id == owner else r.requester_card_id
    return out


@router.get("/exchanges/incoming", response_model=IncomingListOut)
def incoming(owner: str = Depends(current_owner), service: ExchangeService = Depends(exchange_service)) -> IncomingListOut:
    found = service.incoming(owner)
    return IncomingListOut(
        count=len(found),
        requests=[
            IncomingOut(
                id=r.id,
                requester_card=CardContentOut.of(r.requester_card),
                channel=r.channel.value,
                created_at=r.created_at,
                expires_at=r.expires_at,
            )
            for r in found
        ],
    )


@router.get("/exchanges/outgoing", response_model=list[RequestOut])
def outgoing(owner: str = Depends(current_owner), service: ExchangeService = Depends(exchange_service)) -> list[RequestOut]:
    now = service.now()
    return [_request_out(r, now) for r in service.outgoing(owner)]


@router.post("/exchanges/{request_id}/approve", response_model=ApproveOut)
def approve(
    body: ApproveIn | None = None,
    request_id: str = Path(max_length=64),
    owner: str = Depends(current_owner),
    service: ExchangeService = Depends(exchange_service),
) -> ApproveOut:
    result = service.approve(owner, request_id, body.expires_at if body else None)
    return ApproveOut(request=_request_out(result.request, service.now()), card_id=result.card_id)


@router.post("/exchanges/{request_id}/reject", response_model=RequestOut)
def reject(
    request_id: str = Path(max_length=64),
    owner: str = Depends(current_owner),
    service: ExchangeService = Depends(exchange_service),
) -> RequestOut:
    return _request_out(service.reject(owner, request_id), service.now())


# --- 웹 명함(로그인 없이) ---

_WEB_HEADERS = {
    "Cache-Control": "no-store, max-age=0",
    "Pragma": "no-cache",
    "X-Robots-Tag": "noindex, nofollow, noarchive",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'",
}

_LABELS = {
    "department": "부서",
    "phones": "전화",
    "email": "이메일",
    "address": "주소",
    "website": "홈페이지",
    "career": "주요 경력",
    "interests": "관심사",
}

_PAGE = """<!doctype html>
<html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow, noarchive">
<meta name="referrer" content="no-referrer">
<title>{title}</title>
<style>
body{{font-family:system-ui,sans-serif;margin:0;background:#f4f4f6;color:#1d1d1f}}
main{{max-width:28rem;margin:2rem auto;background:#fff;border-radius:1rem;padding:1.5rem;box-shadow:0 1px 4px #0002}}
h1{{margin:0;font-size:1.6rem}} .sub{{color:#555;margin:.3rem 0 1rem}}
dl{{margin:0}} dt{{color:#777;font-size:.85rem;margin-top:.8rem}} dd{{margin:.1rem 0 0;white-space:pre-wrap;word-break:break-word}}
a.btn{{display:block;text-align:center;margin-top:1.5rem;padding:.8rem;border-radius:.6rem;background:#2457d6;color:#fff;text-decoration:none}}
p.note{{color:#888;font-size:.8rem;text-align:center;margin-top:1rem}}
</style></head><body><main>
{body}
</main></body></html>"""


def _page(title: str, body: str, status_code: int = 200) -> HTMLResponse:
    return HTMLResponse(_PAGE.format(title=html.escape(title), body=body), status_code=status_code, headers=_WEB_HEADERS)


def _not_found_page() -> HTMLResponse:
    return _page("명함을 찾을 수 없습니다", "<h1>명함을 찾을 수 없습니다</h1><p class=\"sub\">주소가 바뀌었거나 없는 명함입니다.</p>", 404)


def _limited(request: Request) -> bool:
    client = request.client.host if request.client else "unknown"
    return not web_limiter.allow(client)


def _web_card(token: str, service: ExchangeService) -> CardContent | None:
    try:
        return service.card_by_link(token).public_content
    except LinkNotFound:
        return None


@web_router.get("/c/{token}.vcf")
def web_vcard(request: Request, token: str = Path(pattern=_TOKEN), service: ExchangeService = Depends(exchange_service)):
    if _limited(request):
        return Response("too many requests", status_code=429, headers={**_WEB_HEADERS, "Retry-After": "60"})
    card = _web_card(token, service)
    if card is None:
        return _not_found_page()
    return Response(
        to_vcard(card),
        media_type="text/vcard; charset=utf-8",
        headers={**_WEB_HEADERS, "Content-Disposition": 'attachment; filename="card.vcf"'},
    )


@web_router.get("/c/{token}", response_class=HTMLResponse)
def web_card(request: Request, token: str = Path(pattern=_TOKEN), service: ExchangeService = Depends(exchange_service)):
    if _limited(request):
        return _page("잠시 뒤 다시 열어 주세요", "<h1>잠시 뒤 다시 열어 주세요</h1>", 429)
    card = _web_card(token, service)
    if card is None:
        return _not_found_page()
    e = html.escape
    head = e(card.name or card.company)
    sub = " · ".join(e(v) for v in (card.company if card.name else "", card.title) if v)
    rows = []
    for name in ("department", "phones", "email", "address", "website", "career", "interests"):
        value = getattr(card, name)
        if name == "phones":
            value = "\n".join(value)
        if value:
            rows.append(f"<dt>{_LABELS[name]}</dt><dd>{e(value)}</dd>")
    body = (
        f"<h1>{head}</h1>"
        + (f'<p class="sub">{sub}</p>' if sub else "")
        + (f"<dl>{''.join(rows)}</dl>" if rows else "")
        + f'<a class="btn" href="{e(token)}.vcf">연락처에 저장</a>'
        + '<p class="note">명함 앱이 있으면 앱에서 QR을 읽어 명함을 교환할 수 있습니다.</p>'
    )
    return _page(card.name or card.company, body)


def install_error_handlers(app: FastAPI) -> None:
    """명함 교환 규칙 오류를 공통 오류 형식으로 바꾸는 처리기를 등록한다."""

    @app.exception_handler(ExchangeValidationError)
    def _invalid(_: Request, exc: ExchangeValidationError) -> JSONResponse:
        fields = [{"field": e.field, "message": e.message} for e in exc.errors]
        return error_response(422, "invalid_my_card", str(exc), fields)

    @app.exception_handler(MyCardRequired)
    def _required(_: Request, __: MyCardRequired) -> JSONResponse:
        return error_response(409, "my_card_required", "먼저 내 전자명함을 만들어 주세요")

    @app.exception_handler(MyCardChanged)
    def _changed(_: Request, __: MyCardChanged) -> JSONResponse:
        return error_response(409, "my_card_changed", "다른 기기에서 먼저 고쳤습니다. 다시 불러와 주세요")

    @app.exception_handler(LinkNotFound)
    def _link(_: Request, __: LinkNotFound) -> JSONResponse:
        return error_response(404, "card_link_not_found", "명함을 찾을 수 없습니다. 주소가 바뀌었을 수 있습니다")

    @app.exception_handler(ExchangeNotFound)
    def _missing(_: Request, __: ExchangeNotFound) -> JSONResponse:
        return error_response(404, "exchange_not_found", "교환 요청을 찾을 수 없습니다")

    @app.exception_handler(SelfExchange)
    def _self(_: Request, __: SelfExchange) -> JSONResponse:
        return error_response(422, "self_exchange", "내 명함과는 교환할 수 없습니다")

    @app.exception_handler(TooManyRequests)
    def _many(_: Request, __: TooManyRequests) -> JSONResponse:
        return error_response(429, "too_many_exchanges", "교환 요청이 너무 많습니다. 잠시 뒤 다시 해 주세요", headers={"Retry-After": "3600"})

    @app.exception_handler(ExchangeChanged)
    def _changed_request(_: Request, __: ExchangeChanged) -> JSONResponse:
        return error_response(409, "exchange_changed", "상대가 요청을 다시 보내 내용이 바뀌었습니다. 목록을 다시 불러와 주세요")

    @app.exception_handler(ExchangeClosed)
    def _closed(_: Request, exc: ExchangeClosed) -> JSONResponse:
        message = "기한(7일)이 지난 요청입니다" if exc.status.value == "expired" else "이미 처리한 요청입니다"
        return error_response(409, f"exchange_{exc.status.value}", message)
