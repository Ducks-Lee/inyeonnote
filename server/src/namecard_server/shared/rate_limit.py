"""요청 횟수 제한(서버 한 대 기준, 메모리). 모든 요청 앞에서 도는 ASGI 미들웨어다.

목적은 고장 난 앱이나 악의적인 반복 요청이 서버와 DB를 붙잡지 못하게 하는 것이다. 기능별 한도(명함 인식 하루·한 달,
녹음 분량, 교환 요청 1시간)는 각 모듈이 따로 지키고, 여기서는 그 밖의 넓은 상한만 둔다.

- 로그인 전 주소(일회용 번호 발급, 구글 로그인, 웹 계정 삭제): 접속 주소마다 1분에 30번
- 쓰기 요청(POST, PUT, PATCH, DELETE): 사용자마다 1분에 120번
- 사진 올리기(주소가 /photo로 끝나는 PUT): 사용자마다 10분에 30번

사용자는 로그인 토큰(해시 값)으로, 토큰이 없으면 개발용 시험 사용자 이름이나 접속 주소로 구분한다.
넘으면 429와 공통 오류 형식, Retry-After(초)를 돌려준다.
서버를 여러 대 띄우면 한 대마다 따로 센다. 그래서 실제 상한은 대수만큼 늘어난다(배포 때 대수 상한과 함께 정한다).
Cloud Run 뒤에서는 접속 주소가 앞단 주소로 보이지 않도록 uvicorn을 --proxy-headers로 띄운다.
"""

import hashlib
import json
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

from starlette.types import ASGIApp, Receive, Scope, Send

WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
PRE_LOGIN_PATHS = frozenset({"/auth/nonce", "/auth/google", "/account/delete"})


@dataclass(frozen=True)
class Rule:
    name: str
    limit: int
    window_seconds: float


PRE_LOGIN = Rule("pre_login", 30, 60)
WRITES = Rule("writes", 120, 60)
PHOTO_UPLOADS = Rule("photo_uploads", 30, 600)


def rules_for(method: str, path: str) -> list[Rule]:
    """이 요청에 적용할 규칙. 순수 함수라 따로 시험한다."""
    if method == "POST" and path in PRE_LOGIN_PATHS:
        return [PRE_LOGIN]
    if method not in WRITE_METHODS:
        return []
    rules = [WRITES]
    if method == "PUT" and path.endswith("/photo"):
        rules.append(PHOTO_UPLOADS)
    return rules


class SlidingWindowCounter:
    """키마다 최근 요청 시각을 들고 있다가 창 안의 개수가 상한에 닿으면 막는다."""

    def __init__(self, clock: Callable[[], float] = time.monotonic, max_keys: int = 50_000):
        self._clock = clock
        self._max_keys = max_keys
        self._hits: dict[tuple[str, str], deque[float]] = {}
        self._lock = threading.Lock()

    def hit(self, rule: Rule, key: str) -> float:
        """한 번 센다. 허용하면 0, 막으면 다시 해도 되는 때까지 남은 초를 돌려준다(막은 요청은 세지 않는다)."""
        now = self._clock()
        with self._lock:
            if len(self._hits) > self._max_keys:  # 기록이 너무 커지면 비운다(메모리 상한)
                self._hits.clear()
            hits = self._hits.setdefault((rule.name, key), deque())
            while hits and now - hits[0] >= rule.window_seconds:
                hits.popleft()
            if len(hits) >= rule.limit:
                return max(rule.window_seconds - (now - hits[0]), 1.0)
            hits.append(now)
            return 0.0


def _header(scope: Scope, name: bytes) -> str | None:
    for k, v in scope.get("headers", []):
        if k == name:
            return v.decode("latin-1")
    return None


def requester_key(scope: Scope) -> str:
    """요청한 사람을 구분하는 값. 토큰 원문은 들고 있지 않도록 해시로 바꾼다."""
    auth = _header(scope, b"authorization")
    if auth:
        return "t:" + hashlib.sha256(auth.encode("utf-8", "replace")).hexdigest()[:32]
    dev = _header(scope, b"x-dev-user")
    if dev:
        return "d:" + dev[:64]
    client = scope.get("client")
    return "ip:" + (client[0] if client else "unknown")


def client_key(scope: Scope) -> str:
    client = scope.get("client")
    return "ip:" + (client[0] if client else "unknown")


class RateLimitMiddleware:
    def __init__(self, app: ASGIApp, counter: SlidingWindowCounter | None = None, enabled: bool = True):
        self.app = app
        self.counter = counter or SlidingWindowCounter()
        self.enabled = enabled

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not self.enabled:
            await self.app(scope, receive, send)
            return
        method, path = scope["method"], scope["path"]
        for rule in rules_for(method, path):
            key = client_key(scope) if rule is PRE_LOGIN else requester_key(scope)
            wait = self.counter.hit(rule, key)
            if wait:
                await _too_many(send, wait)
                return
        await self.app(scope, receive, send)


async def _too_many(send: Send, wait: float) -> None:
    body = json.dumps(
        {"error": {"code": "too_many_requests", "message": "요청이 너무 많습니다. 잠시 뒤 다시 해 주세요", "fields": []}},
        ensure_ascii=False,
    ).encode("utf-8")
    await send({
        "type": "http.response.start",
        "status": 429,
        "headers": [
            (b"content-type", b"application/json"),
            (b"retry-after", str(int(wait + 0.999)).encode()),
            (b"content-length", str(len(body)).encode()),
        ],
    })
    await send({"type": "http.response.body", "body": body})
