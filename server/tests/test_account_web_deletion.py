"""웹 계정 삭제 페이지 테스트(GET·POST /account/delete). 계정 주소 테스트의 가짜 구글 검증기를 쓴다."""

from datetime import timedelta

from fastapi import FastAPI
from fastapi.testclient import TestClient

from namecard_server.accounts import AccountService, install_error_handlers, router, web_router
from namecard_server.accounts.infra.memory import (
    InMemoryAccountRepository,
    InMemoryNonceRepository,
    InMemorySessionRepository,
)
from namecard_server.shared.errors import install_error_handlers as install_common_error_handlers
from test_accounts_api import FakeVerifier


def _client(web_client_id: str = "web-client.apps.googleusercontent.com", verifier=FakeVerifier()) -> TestClient:
    app = FastAPI()
    app.state.account_service = AccountService(
        verifier,
        InMemoryAccountRepository(),
        InMemorySessionRepository(),
        InMemoryNonceRepository(),
        session_ttl=timedelta(days=30),
    )
    app.state.account_web_client_id = web_client_id
    install_common_error_handlers(app)
    install_error_handlers(app)
    app.include_router(router)
    app.include_router(web_router)
    return TestClient(app)


def _token(client: TestClient, sub: str = "sub-1") -> str:
    return f"good:{sub}|{client.post('/auth/nonce').json()['nonce']}"


def _login(client: TestClient, sub: str = "sub-1") -> dict:
    return client.post("/auth/google", json={"id_token": _token(client, sub)}).json()


def test_page_explains_deletion_and_shows_google_button():
    response = _client().get("/account/delete")
    assert response.status_code == 200
    page = response.text
    assert "30일 뒤에 완전히 지웁니다" in page
    assert 'data-client-id="web-client.apps.googleusercontent.com"' in page
    assert "/account/delete.js" in page
    assert "상대의 기록이라 지워지지 않습니다" in page  # 교환으로 상대에게 간 명함 글자는 남는다는 안내
    assert response.headers["cache-control"].startswith("no-store")
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]


def test_page_without_web_client_id_only_explains_app_way():
    page = _client(web_client_id="").get("/account/delete").text
    assert "앱에서 지워 주세요" in page
    assert "data-client-id" not in page
    assert "<script" not in page


def test_script_is_served_as_javascript():
    response = _client().get("/account/delete.js")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/javascript")
    assert "/auth/nonce" in response.text


def test_web_deletion_requests_deletion_and_logs_out_everywhere():
    client = _client()
    login = _login(client)
    response = client.post("/account/delete", json={"id_token": _token(client)})
    assert response.status_code == 200
    body = response.json()
    assert body["result"] == "requested"
    assert body["delete_after"]
    # 앱 로그인 토큰이 바로 끊긴다
    assert client.get("/me", headers={"Authorization": f"Bearer {login['access_token']}"}).status_code == 401
    # 앱에서 같은 구글 계정으로 로그인하면 삭제 진행 중(되살리기 안내)이 나온다
    pending = client.post("/auth/google", json={"id_token": _token(client)})
    assert pending.status_code == 403
    assert pending.json()["error"]["delete_after"] == body["delete_after"]


def test_second_web_request_keeps_first_deadline():
    client = _client()
    _login(client)
    first = client.post("/account/delete", json={"id_token": _token(client)}).json()["delete_after"]
    second = client.post("/account/delete", json={"id_token": _token(client)}).json()["delete_after"]
    assert first == second


def test_unknown_google_account_is_not_created():
    client = _client()
    response = client.post("/account/delete", json={"id_token": _token(client, "never-joined")})
    assert response.status_code == 200
    assert response.json() == {"result": "no_account", "delete_after": None}
    # 웹 삭제 요청이 가입을 만들지 않았으므로, 이후 로그인은 새 가입이다
    assert client.post("/auth/google", json={"id_token": _token(client, "never-joined")}).json()["created"] is True


def test_bad_or_replayed_token_is_401():
    client = _client()
    _login(client)
    assert client.post("/account/delete", json={"id_token": "bad"}).status_code == 401
    token = _token(client)
    assert client.post("/account/delete", json={"id_token": token}).status_code == 200
    assert client.post("/account/delete", json={"id_token": token}).status_code == 401  # 같은 일회용 번호 재사용
    assert client.post("/account/delete", json={"id_token": "good:sub-1"}).status_code == 401  # 번호 없음


def test_without_google_settings_is_503():
    client = _client(verifier=None)
    assert client.post("/account/delete", json={"id_token": "good:x|y"}).status_code == 503


def test_page_periods_follow_settings():
    client = _client()
    client.app.state.account_deletion_days = (14, 730)
    page = client.get("/account/delete").text
    assert "14일 뒤에 완전히 지웁니다" in page
    assert "2년 동안 남깁니다" in page
    assert 'data-grace="14일"' in page
    assert "30일" not in page


def test_script_gives_up_waiting_for_google_and_refreshes_nonce():
    script = _client().get("/account/delete.js").text
    assert "구글 로그인을 불러오지 못했습니다" in script  # 구글 스크립트가 막히면 안내한다
    assert "REFRESH_MS" in script and "Date.now()" not in script  # 브라우저 시계와 상관없이 만료 전에 새로 받는다
    assert "Math.pow(2, failures - 1)" in script  # 실패하면 간격을 늘려 다시 받는다
    assert "30일" not in script  # 기간은 페이지에서 받는다
