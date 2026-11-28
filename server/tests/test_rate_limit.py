"""요청 횟수 제한 시험. 규칙 고르기와 세기는 단독으로, 미들웨어는 작은 앱에 붙여 확인한다."""

from fastapi import FastAPI
from fastapi.testclient import TestClient

from namecard_server.shared.rate_limit import (
    PHOTO_UPLOADS,
    PRE_LOGIN,
    WRITES,
    RateLimitMiddleware,
    Rule,
    SlidingWindowCounter,
    rules_for,
)


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_rules_for_each_kind_of_request():
    assert rules_for("POST", "/auth/nonce") == [PRE_LOGIN]
    assert rules_for("POST", "/account/delete") == [PRE_LOGIN]
    assert rules_for("GET", "/cards") == []
    assert rules_for("GET", "/account/delete") == []
    assert rules_for("POST", "/cards") == [WRITES]
    assert rules_for("DELETE", "/cards/1/photo") == [WRITES]
    assert rules_for("PUT", "/cards/1/photo") == [WRITES, PHOTO_UPLOADS]
    assert rules_for("PUT", "/me/card/photo") == [WRITES, PHOTO_UPLOADS]


def test_counter_blocks_at_limit_and_recovers_after_window():
    clock = FakeClock()
    counter = SlidingWindowCounter(clock)
    rule = Rule("t", 3, 60)
    assert [counter.hit(rule, "a") for _ in range(3)] == [0.0, 0.0, 0.0]
    wait = counter.hit(rule, "a")
    assert 59 <= wait <= 60
    assert counter.hit(rule, "b") == 0.0  # 다른 사람은 따로 센다
    clock.now += 60
    assert counter.hit(rule, "a") == 0.0


def test_blocked_requests_are_not_counted():
    clock = FakeClock()
    counter = SlidingWindowCounter(clock)
    rule = Rule("t", 1, 10)
    counter.hit(rule, "a")
    for _ in range(5):
        assert counter.hit(rule, "a") > 0
    clock.now += 10
    assert counter.hit(rule, "a") == 0.0


def _client(counter: SlidingWindowCounter, enabled: bool = True) -> TestClient:
    app = FastAPI()
    app.add_middleware(RateLimitMiddleware, counter=counter, enabled=enabled)

    @app.post("/auth/nonce")
    def nonce() -> dict:
        return {"ok": True}

    @app.post("/cards")
    def create() -> dict:
        return {"ok": True}

    @app.get("/cards")
    def read() -> dict:
        return {"ok": True}

    return TestClient(app)


def test_middleware_returns_429_in_common_format_with_retry_after():
    client = _client(SlidingWindowCounter(FakeClock()))
    headers = {"Authorization": "Bearer user-a"}
    for _ in range(WRITES.limit):
        assert client.post("/cards", headers=headers).status_code == 200
    blocked = client.post("/cards", headers=headers)
    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "too_many_requests"
    assert int(blocked.headers["retry-after"]) >= 1
    # 읽기는 막지 않고, 다른 사용자는 따로 센다
    assert client.get("/cards", headers=headers).status_code == 200
    assert client.post("/cards", headers={"Authorization": "Bearer user-b"}).status_code == 200


def test_pre_login_requests_are_limited_per_client_address():
    client = _client(SlidingWindowCounter(FakeClock()))
    for _ in range(PRE_LOGIN.limit):
        assert client.post("/auth/nonce").status_code == 200
    assert client.post("/auth/nonce").status_code == 429
    # 토큰을 바꿔 보내도 같은 접속 주소면 막힌다
    assert client.post("/auth/nonce", headers={"Authorization": "Bearer other"}).status_code == 429


def test_disabled_middleware_lets_everything_through():
    client = _client(SlidingWindowCounter(FakeClock()), enabled=False)
    for _ in range(PRE_LOGIN.limit + 5):
        assert client.post("/auth/nonce").status_code == 200
