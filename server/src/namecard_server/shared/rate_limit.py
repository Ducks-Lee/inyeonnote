"""요청 횟수 제한(서버 한 대 기준, 메모리).

목적은 고장 난 앱이나 악의적인 반복 요청이 서버와 DB를 붙잡지 못하게 하는 것이다. 기능별 한도(명함 인식 하루·한 달,
녹음 분량, 교환 요청 1시간)는 각 모듈이 따로 지키고, 여기서는 그 밖의 넓은 상한만 둔다.

두 단계로 센다.
1. 로그인 확인 전(RateLimitMiddleware, 모든 요청 앞): 접속 주소로만 센다. 헤더 값은 위조할 수 있어 쓰지 않는다.
   - 로그인 전 주소(일회용 번호 발급, 구글 로그인, 웹 계정 삭제): 접속 주소마다 1분에 30번
   - 모든 쓰기 요청(POST, PUT, PATCH, DELETE): 접속 주소마다 1분에 600번(틀린 토큰을 바꿔 가며 보내는 요청도 여기서 막힘)
2. 로그인 확인 뒤(enforce_user_limits, 로그인 확인 의존성이 부름): 확인된 사용자 번호로 센다. 기기가 여러 대여도 한 사람이다.
   - 쓰기 요청: 사용자마다 1분에 120번
   - 사진 올리기(주소가 /photo로 끝나는 PUT): 사용자마다 10분에 30번

규칙이 여러 개면 모두 먼저 검사하고, 하나도 막지 않을 때만 함께 센다(막은 요청은 어느 규칙에도 세지 않는다).
넘으면 429와 공통 오류 형식(too_many_requests), Retry-After(초)를 돌려준다.

접속 주소: 프록시 뒤(Cloud Run)에서는 소켓 주소가 앞단 주소다. NAMECARD_TRUSTED_PROXY_HOPS에 믿을 프록시 수를 넣으면
X-Forwarded-For의 끝에서 그만큼 떨어진 값을 쓴다(Cloud Run은 1). 맨 왼쪽 값은 사용자가 마음대로 넣을 수 있어 쓰지 않는다.
서버를 여러 대 띄우면 한 대마다 따로 센다. 그래서 실제 상한은 대수만큼 늘어난다(배포 때 대수 상한과 함께 정한다).
"""

import json
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

from fastapi import Request
from starlette.types import ASGIApp, Receive, Scope, Send

WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
PRE_LOGIN_PATHS = frozenset({"/auth/nonce", "/auth/google", "/account/delete"})
OVERFLOW_KEY = "__overflow__"
TOO_MANY_MESSAGE = "요청이 너무 많습니다. 잠시 뒤 다시 해 주세요"


@dataclass(frozen=True)
class Rule:
    name: str
    limit: int
    window_seconds: float


PRE_LOGIN = Rule("pre_login", 30, 60)
WRITES_PER_ADDRESS = Rule("writes_per_address", 600, 60)
WRITES = Rule("writes", 120, 60)
PHOTO_UPLOADS = Rule("photo_uploads", 30, 600)
_LONGEST_WINDOW = max(r.window_seconds for r in (PRE_LOGIN, WRITES_PER_ADDRESS, WRITES, PHOTO_UPLOADS))


class TooManyRequests(Exception):
    def __init__(self, retry_after: float):
        super().__init__(TOO_MANY_MESSAGE)
        self.retry_after = retry_after


def address_rules(method: str, path: str) -> list[Rule]:
    """로그인 확인 전, 접속 주소로 셀 규칙. 순수 함수라 따로 시험한다."""
    if method not in WRITE_METHODS:
        return []
    if method == "POST" and path in PRE_LOGIN_PATHS:
        return [PRE_LOGIN, WRITES_PER_ADDRESS]
    return [WRITES_PER_ADDRESS]


def user_rules(method: str, path: str) -> list[Rule]:
    """로그인 확인 뒤, 사용자 번호로 셀 규칙."""
    if method not in WRITE_METHODS:
        return []
    if method == "PUT" and path.endswith("/photo"):
        return [WRITES, PHOTO_UPLOADS]
    return [WRITES]


class SlidingWindowCounter:
    """키마다 최근 요청 시각을 들고 있다가 창 안의 개수가 상한에 닿으면 막는다.

    키가 max_keys를 넘으면 먼저 창이 다 지난 키를 지운다. 그래도 넘치면 새 키는 공용 칸 하나에 몰아서 센다.
    이미 세고 있는 키의 기록은 지우지 않는다(키를 마구 만들어 남의 기록을 지우는 것을 막는다).
    """

    def __init__(self, clock: Callable[[], float] = time.monotonic, max_keys: int = 50_000):
        self._clock = clock
        self._max_keys = max_keys
        self._hits: dict[tuple[str, str], deque[float]] = {}
        self._lock = threading.Lock()

    def __len__(self) -> int:
        return len(self._hits)

    def _sweep(self, now: float) -> None:
        stale = [k for k, hits in self._hits.items() if not hits or now - hits[-1] >= _LONGEST_WINDOW]
        for k in stale:
            del self._hits[k]

    def _slot(self, rule: Rule, key: str, now: float) -> deque[float]:
        slot = (rule.name, key)
        hits = self._hits.get(slot)
        if hits is None:
            if len(self._hits) >= self._max_keys:
                self._sweep(now)
            if len(self._hits) >= self._max_keys:
                slot = (rule.name, OVERFLOW_KEY)
            hits = self._hits.setdefault(slot, deque())
        while hits and now - hits[0] >= rule.window_seconds:
            hits.popleft()
        return hits

    def hit_all(self, checks: list[tuple[Rule, str]]) -> float:
        """규칙을 모두 검사해 하나도 막지 않으면 모두에 한 번씩 센다. 허용하면 0, 막으면 다시 해도 되는 때까지 남은 초."""
        if not checks:
            return 0.0
        now = self._clock()
        with self._lock:
            slots = [(rule, self._slot(rule, key, now)) for rule, key in checks]
            waits = [
                max(rule.window_seconds - (now - hits[0]), 1.0) for rule, hits in slots if len(hits) >= rule.limit
            ]
            if waits:
                return max(waits)
            for _, hits in slots:
                hits.append(now)
            return 0.0

    def hit(self, rule: Rule, key: str) -> float:
        return self.hit_all([(rule, key)])


def client_address(headers: list[tuple[bytes, bytes]], peer: str | None, trusted_hops: int) -> str:
    """요청한 사람의 접속 주소. 믿을 프록시가 있으면 X-Forwarded-For의 끝에서 그만큼 떨어진 값을 쓴다."""
    if trusted_hops > 0:
        forwarded = ",".join(v.decode("latin-1") for k, v in headers if k == b"x-forwarded-for")
        hops = [h.strip() for h in forwarded.split(",") if h.strip()]
        if len(hops) >= trusted_hops:
            return hops[-trusted_hops]
    return peer or "unknown"


class RateLimiter:
    """서버 한 대의 제한 상태. app.state.rate_limiter에 둔다."""

    def __init__(self, enabled: bool = True, trusted_proxy_hops: int = 0, counter: SlidingWindowCounter | None = None):
        self.enabled = enabled
        self.trusted_proxy_hops = trusted_proxy_hops
        self.counter = counter or SlidingWindowCounter()

    def address_of(self, request: Request) -> str:
        peer = request.client.host if request.client else None
        return client_address(request.scope.get("headers", []), peer, self.trusted_proxy_hops)


def enforce_user_limits(request: Request, user_id: str) -> None:
    """로그인 확인이 끝난 요청을 사용자 번호로 센다. 넘으면 TooManyRequests(429). 제한기가 없으면(시험용 작은 앱) 넘어간다."""
    limiter: RateLimiter | None = getattr(request.app.state, "rate_limiter", None)
    if limiter is None or not limiter.enabled:
        return
    rules = user_rules(request.method, request.url.path)
    wait = limiter.counter.hit_all([(rule, user_id) for rule in rules])
    if wait:
        raise TooManyRequests(wait)


class RateLimitMiddleware:
    """로그인 확인 전 단계. 접속 주소로만 센다."""

    def __init__(self, app: ASGIApp, limiter: RateLimiter):
        self.app = app
        self.limiter = limiter

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not self.limiter.enabled:
            await self.app(scope, receive, send)
            return
        rules = address_rules(scope["method"], scope["path"])
        if rules:
            client = scope.get("client")
            peer = client[0] if client else None
            address = client_address(scope.get("headers", []), peer, self.limiter.trusted_proxy_hops)
            wait = self.limiter.counter.hit_all([(rule, address) for rule in rules])
            if wait:
                await _too_many(send, wait)
                return
        await self.app(scope, receive, send)


def too_many_body() -> dict:
    return {"error": {"code": "too_many_requests", "message": TOO_MANY_MESSAGE, "fields": []}}


def retry_after_header(wait: float) -> str:
    return str(int(wait + 0.999))


async def _too_many(send: Send, wait: float) -> None:
    body = json.dumps(too_many_body(), ensure_ascii=False).encode("utf-8")
    await send({
        "type": "http.response.start",
        "status": 429,
        "headers": [
            (b"content-type", b"application/json"),
            (b"retry-after", retry_after_header(wait).encode()),
            (b"content-length", str(len(body)).encode()),
        ],
    })
    await send({"type": "http.response.body", "body": body})
