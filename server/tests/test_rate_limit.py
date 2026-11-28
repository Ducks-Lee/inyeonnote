"""요청 횟수 제한 시험. 규칙 고르기와 세기는 단독으로, 두 단계 제한은 작은 앱과 실제 서버 조립으로 확인한다."""

from fastapi import Depends, FastAPI, Request
from fastapi.testclient import TestClient

from namecard_server.main import create_app
from namecard_server.shared.config import Settings
from namecard_server.shared.errors import install_error_handlers
from namecard_server.shared.rate_limit import (
    OVERFLOW_KEY,
    PHOTO_UPLOADS,
    PRE_LOGIN,
    WRITES,
    WRITES_PER_ADDRESS,
    RateLimiter,
    RateLimitMiddleware,
    Rule,
    SlidingWindowCounter,
    address_rules,
    client_address,
    enforce_user_limits,
    user_rules,
)


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_rules_for_each_kind_of_request():
    assert address_rules("POST", "/auth/nonce") == [PRE_LOGIN, WRITES_PER_ADDRESS]
    assert address_rules("POST", "/cards") == [WRITES_PER_ADDRESS]
    assert address_rules("GET", "/cards") == []
    assert user_rules("GET", "/cards") == []
    assert user_rules("POST", "/cards") == [WRITES]
    assert user_rules("DELETE", "/cards/1/photo") == [WRITES]
    assert user_rules("PUT", "/cards/1/photo") == [WRITES, PHOTO_UPLOADS]
    assert user_rules("PUT", "/me/card/photo") == [WRITES, PHOTO_UPLOADS]


def test_counter_blocks_at_limit_and_recovers_after_window():
    clock = FakeClock()
    counter = SlidingWindowCounter(clock)
    rule = Rule("t", 3, 60)
    assert [counter.hit(rule, "a") for _ in range(3)] == [0.0, 0.0, 0.0]
    assert 59 <= counter.hit(rule, "a") <= 60
    assert counter.hit(rule, "b") == 0.0  # 다른 사람은 따로 센다
    clock.now += 60
    assert counter.hit(rule, "a") == 0.0


def test_blocked_request_is_counted_in_no_rule():
    """사진 한도에 막힌 요청이 일반 쓰기 한도를 깎지 않는다."""
    counter = SlidingWindowCounter(FakeClock())
    small = Rule("small", 1, 60)
    big = Rule("big", 3, 60)
    assert counter.hit_all([(big, "u"), (small, "u")]) == 0.0
    for _ in range(5):
        assert counter.hit_all([(big, "u"), (small, "u")]) > 0
    # big에는 처음 한 번만 세어져 두 번 더 쓸 수 있다
    assert counter.hit(big, "u") == 0.0
    assert counter.hit(big, "u") == 0.0
    assert counter.hit(big, "u") > 0


def test_full_counter_keeps_existing_keys_and_pools_new_ones():
    clock = FakeClock()
    counter = SlidingWindowCounter(clock, max_keys=3)
    rule = Rule("t", 2, 60)
    counter.hit(rule, "victim")
    counter.hit(rule, "victim")
    for i in range(10):  # 새 키를 마구 만들어도
        counter.hit(rule, f"attacker-{i}")
    assert counter.hit(rule, "victim") > 0  # 이미 세던 키의 기록은 남는다
    assert len(counter) <= 3 + 1  # 상한 + 규칙마다 공용 칸 하나
    assert ("t", OVERFLOW_KEY) in counter._hits  # noqa: SLF001
    assert counter.hit(rule, "attacker-99") > 0  # 넘친 새 키는 공용 칸에서 함께 막힌다
    clock.now += 600  # 창이 다 지나면 오래된 키를 치우고 새 키를 따로 받는다
    assert counter.hit(rule, "newcomer") == 0.0
    assert counter.hit(rule, "newcomer") == 0.0
    assert ("t", "newcomer") in counter._hits  # noqa: SLF001


def test_client_address_uses_trusted_hop_from_the_right():
    headers = [(b"x-forwarded-for", b"1.1.1.1, 9.9.9.9")]  # 맨 왼쪽은 사용자가 넣은 값, 맨 오른쪽은 Cloud Run이 붙인 값
    assert client_address(headers, "10.0.0.1", 0) == "10.0.0.1"
    assert client_address(headers, "10.0.0.1", 1) == "9.9.9.9"
    assert client_address(headers, "10.0.0.1", 2) == "1.1.1.1"
    assert client_address([], "10.0.0.1", 1) == "10.0.0.1"  # 헤더가 없으면 소켓 주소


def _small_app(limiter: RateLimiter) -> TestClient:
    app = FastAPI()
    app.state.rate_limiter = limiter
    app.add_middleware(RateLimitMiddleware, limiter=limiter)
    install_error_handlers(app)

    def who(request: Request) -> str:
        user = request.headers.get("x-user", "anon")
        enforce_user_limits(request, user)
        return user

    @app.post("/auth/nonce")
    def nonce() -> dict:
        return {"ok": True}

    @app.post("/cards")
    def create(user: str = Depends(who)) -> dict:
        return {"user": user}

    @app.get("/cards")
    def read(user: str = Depends(who)) -> dict:
        return {"user": user}

    return TestClient(app)


def test_user_limit_returns_429_in_common_format_with_retry_after():
    client = _small_app(RateLimiter(counter=SlidingWindowCounter(FakeClock())))
    for _ in range(WRITES.limit):
        assert client.post("/cards", headers={"x-user": "a"}).status_code == 200
    blocked = client.post("/cards", headers={"x-user": "a"})
    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "too_many_requests"
    assert int(blocked.headers["retry-after"]) >= 1
    assert client.get("/cards", headers={"x-user": "a"}).status_code == 200  # 읽기는 막지 않는다
    assert client.post("/cards", headers={"x-user": "b"}).status_code == 200  # 다른 사용자는 따로


def test_pre_login_limit_ignores_headers_and_follows_forwarded_address():
    client = _small_app(RateLimiter(trusted_proxy_hops=1, counter=SlidingWindowCounter(FakeClock())))
    real = {"X-Forwarded-For": "spoofed, 203.0.113.5"}
    for _ in range(PRE_LOGIN.limit):
        assert client.post("/auth/nonce", headers=real).status_code == 200
    # 맨 왼쪽 값이나 토큰을 바꿔도 같은 실제 주소면 막힌다
    again = {"X-Forwarded-For": "other, 203.0.113.5", "Authorization": "Bearer x"}
    assert client.post("/auth/nonce", headers=again).status_code == 429
    # 다른 실제 주소는 따로 센다
    assert client.post("/auth/nonce", headers={"X-Forwarded-For": "203.0.113.6"}).status_code == 200


def test_disabled_limiter_lets_everything_through():
    client = _small_app(RateLimiter(enabled=False, counter=SlidingWindowCounter(FakeClock())))
    for _ in range(PRE_LOGIN.limit + 5):
        assert client.post("/auth/nonce").status_code == 200


def test_real_app_counts_by_user_not_by_token_or_header():
    """실제 서버 조립: 틀린 토큰을 바꿔 보내도 사용자 한도를 비켜 가지 못하고(401), 확인된 사용자는 번호로 센다."""
    client = TestClient(create_app(Settings(environment="dev", database_url=None)))
    for i in range(3):
        assert client.post("/cards", json={"name": "x"}, headers={"Authorization": f"Bearer fake-{i}"}).status_code == 401
    limiter = client.app.state.rate_limiter
    for _ in range(WRITES.limit):
        assert client.post("/meetings/none/recording/complete", headers={"X-Dev-User": "same"}, json={}).status_code != 429
    assert client.post("/cards", json={"name": "x"}, headers={"X-Dev-User": "same"}).status_code == 429
    assert client.post("/cards", json={"name": "x"}, headers={"X-Dev-User": "other"}).status_code == 201
    assert limiter.enabled
