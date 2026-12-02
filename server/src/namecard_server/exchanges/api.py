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
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from namecard_server.accounts import current_account_id
from namecard_server.exchanges.application import ExchangeService
from namecard_server.exchanges.domain import (
    MAX_CAREER,
    MAX_INTERESTS,
    MAX_PHOTO_UPLOAD_BYTES,
    PHOTO_TYPES,
    PUBLIC_CHOICES,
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
    PhotoNotFound,
    PhotoRejected,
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
FieldName = Literal[
    "name", "company", "department", "title", "phones", "email", "address", "website", "career", "interests", "photo"
]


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
    public_fields: list[FieldName] | None = Field(None, max_length=len(PUBLIC_CHOICES))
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
    # 사진 번호. 사진을 올릴 때마다 바뀐다(앱이 받아 둔 그림을 새로 받을지 정할 때 쓴다). 사진이 없으면 null.
    # 공개 여부는 public_fields에 "photo"가 있는지로 안다
    photo_id: str | None = None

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
            photo_id=m.photo_id,
        )


class PreviewOut(BaseModel):
    card: CardContentOut  # 공개한 칸만
    is_me: bool
    has_photo: bool = False  # 공개한 사진이 있으면 true. 그림은 POST /exchanges/preview/photo


class RequestOut(BaseModel):
    id: str
    status: str
    channel: str
    created_at: datetime
    expires_at: datetime
    decided_at: datetime | None
    # 교환을 마쳤을 때 내 명함 목록에 생긴 상대 명함. 요청을 보낼 때는 서로 요청으로 바로 교환된 경우,
    # 보낸 요청 목록에서는 승인된 요청. 그 밖에는 null(NFC로 맞댄 뒤 먼저 누른 쪽이 상대가 누를 때까지 확인하는 데 쓴다)
    card_id: str | None = None


class IncomingOut(BaseModel):
    id: str
    requester_card: CardContentOut  # 요청한 사람이 보낸 공개 명함
    has_photo: bool = False  # 요청한 사람이 지금 사진을 공개하고 있으면 true. 그림은 GET /exchanges/{id}/photo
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


# --- 내 전자명함 사진 ---

_PRIVATE_IMAGE_HEADERS = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}
_PHOTO_BODY = {"requestBody": {"content": {t: {"schema": {"type": "string", "format": "binary"}} for t in PHOTO_TYPES}}}


def _jpeg(data: bytes) -> Response:
    return Response(data, media_type="image/jpeg", headers=_PRIVATE_IMAGE_HEADERS)


async def _read_photo(request: Request) -> bytes:
    """본문을 MAX_PHOTO_UPLOAD_BYTES까지만 읽는다. 넘으면 다 읽기 전에 거절한다."""
    too_large = PhotoRejected("photo_too_large", f"사진이 너무 큽니다({MAX_PHOTO_UPLOAD_BYTES // 1024}KB까지)")
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_PHOTO_UPLOAD_BYTES:
        raise too_large
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_PHOTO_UPLOAD_BYTES:
            raise too_large
        chunks.append(chunk)
    return b"".join(chunks)


@router.get("/me/card/photo", response_class=Response, responses={200: {"content": {"image/jpeg": {}}}})
def get_my_photo(owner: str = Depends(current_owner), service: ExchangeService = Depends(exchange_service)) -> Response:
    """내 사진(공개 여부와 상관없이 나에게는 보인다)."""
    return _jpeg(service.my_photo(owner))


@router.put("/me/card/photo", response_model=MyCardOut, openapi_extra=_PHOTO_BODY)
async def put_my_photo(
    request: Request, owner: str = Depends(current_owner), service: ExchangeService = Depends(exchange_service)
) -> MyCardOut:
    """사진(본문에 JPEG·PNG·WebP 바이트 그대로)을 올리거나 바꾼다. 종류는 실제 내용으로 확인한다.
    서버가 정사각형 512px JPEG로 다시 만들어 위치 같은 메타데이터를 지운 뒤 저장한다."""
    data = await _read_photo(request)
    return MyCardOut.of(await run_in_threadpool(service.set_photo, owner, data))


@router.delete("/me/card/photo", response_model=MyCardOut)
def delete_my_photo(owner: str = Depends(current_owner), service: ExchangeService = Depends(exchange_service)) -> MyCardOut:
    return MyCardOut.of(service.remove_photo(owner))


# --- 교환 ---


@router.post("/exchanges/preview", response_model=PreviewOut)
def preview(
    body: TokenIn, owner: str = Depends(current_owner), service: ExchangeService = Depends(exchange_service)
) -> PreviewOut:
    card = service.card_by_link(body.token)
    return PreviewOut(card=CardContentOut.of(card.public_content), is_me=card.user_id == owner, has_photo=card.photo_is_public)


@router.post("/exchanges/preview/photo", response_class=Response, responses={200: {"content": {"image/jpeg": {}}}})
def preview_photo(body: TokenIn, _: str = Depends(current_owner), service: ExchangeService = Depends(exchange_service)) -> Response:
    """상대 웹 명함의 사진(공개한 경우만). 주소 값을 경로에 싣지 않으려고 POST 본문으로 받는다."""
    return _jpeg(service.photo_by_link(body.token))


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
                has_photo=service.shows_requester_photo(r),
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
    found = []
    for r in service.outgoing(owner):
        out = _request_out(r, now)
        if out.status == Status.APPROVED.value:  # 내가 보낸 요청이므로 내 목록에 생긴 명함은 요청한 사람 쪽 명함이다
            out.card_id = r.requester_card_id
        found.append(out)
    return found


@router.get("/exchanges/{request_id}/photo", response_class=Response, responses={200: {"content": {"image/jpeg": {}}}})
def requester_photo(
    request_id: str = Path(max_length=64),
    owner: str = Depends(current_owner),
    service: ExchangeService = Depends(exchange_service),
) -> Response:
    """받은 교환 요청(승인 기다림)의 요청한 사람 사진. 그 사람이 지금 사진을 공개하고 있을 때만 준다."""
    return _jpeg(service.requester_photo(owner, request_id))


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
    "Content-Security-Policy": (
        "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'"
    ),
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
img.photo{{display:block;width:6rem;height:6rem;border-radius:50%;object-fit:cover;margin:0 0 1rem}}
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
    limiter = getattr(request.app.state, "rate_limiter", None)
    if limiter is not None:
        client = limiter.address_of(request)  # 프록시 뒤에서도 실제 접속 주소로 센다
    else:
        client = request.client.host if request.client else "unknown"
    return not web_limiter.allow(client)


def _web_card(token: str, service: ExchangeService) -> MyCard | None:
    try:
        return service.card_by_link(token)
    except LinkNotFound:
        return None


def _public_photo(card: MyCard, service: ExchangeService) -> bytes | None:
    if not card.photo_is_public:
        return None
    try:
        return service.photo_by_link(card.link_token)
    except (LinkNotFound, PhotoNotFound):
        return None


@web_router.get("/c/{token}/photo")
def web_photo(request: Request, token: str = Path(pattern=_TOKEN), service: ExchangeService = Depends(exchange_service)):
    """웹 명함의 사진. 공개한 경우만 열리고, 웹 명함과 같은 머리글(수집·캐시·참조 주소 전달 막기)을 붙인다.
    링크를 새로 만들면 이전 주소의 사진도 바로 열리지 않는다."""
    if _limited(request):
        return Response("too many requests", status_code=429, headers={**_WEB_HEADERS, "Retry-After": "60"})
    try:
        data = service.photo_by_link(token)
    except (LinkNotFound, PhotoNotFound):
        return Response("not found", status_code=404, media_type="text/plain", headers=_WEB_HEADERS)
    return Response(data, media_type="image/jpeg", headers=_WEB_HEADERS)


@web_router.get("/c/{token}.vcf")
def web_vcard(request: Request, token: str = Path(pattern=_TOKEN), service: ExchangeService = Depends(exchange_service)):
    if _limited(request):
        return Response("too many requests", status_code=429, headers={**_WEB_HEADERS, "Retry-After": "60"})
    found = _web_card(token, service)
    if found is None:
        return _not_found_page()
    return Response(
        to_vcard(found.public_content, _public_photo(found, service)),
        media_type="text/vcard; charset=utf-8",
        headers={**_WEB_HEADERS, "Content-Disposition": 'attachment; filename="card.vcf"'},
    )


@web_router.get("/c/{token}", response_class=HTMLResponse)
def web_card(request: Request, token: str = Path(pattern=_TOKEN), service: ExchangeService = Depends(exchange_service)):
    if _limited(request):
        return _page("잠시 뒤 다시 열어 주세요", "<h1>잠시 뒤 다시 열어 주세요</h1>", 429)
    found = _web_card(token, service)
    if found is None:
        return _not_found_page()
    card = found.public_content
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
        (f'<img class="photo" src="{e(token)}/photo" alt="">' if found.photo_is_public else "")
        + f"<h1>{head}</h1>"
        + (f'<p class="sub">{sub}</p>' if sub else "")
        + (f"<dl>{''.join(rows)}</dl>" if rows else "")
        + f'<a class="btn" href="{e(token)}.vcf">연락처에 저장</a>'
        + '<p class="note">인연노트 앱이 있으면 앱에서 QR을 읽어 명함을 교환할 수 있습니다.</p>'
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

    @app.exception_handler(PhotoRejected)
    def _photo_rejected(_: Request, exc: PhotoRejected) -> JSONResponse:
        return error_response(413 if exc.code == "photo_too_large" else 415, exc.code, exc.message)

    @app.exception_handler(PhotoNotFound)
    def _photo_missing(_: Request, __: PhotoNotFound) -> JSONResponse:
        return error_response(404, "photo_not_found", "사진이 없습니다")

    @app.exception_handler(ExchangeClosed)
    def _closed(_: Request, exc: ExchangeClosed) -> JSONResponse:
        message = "기한(7일)이 지난 요청입니다" if exc.status.value == "expired" else "이미 처리한 요청입니다"
        return error_response(409, f"exchange_{exc.status.value}", message)
