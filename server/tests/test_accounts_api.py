"""계정 주소 테스트. main.py를 거치지 않고 FastAPI 앱을 직접 만들어 계정 라우터만 붙인다."""

import logging
from datetime import timedelta

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from uuid import UUID

from namecard_server.accounts import AccountService, current_account_id, install_error_handlers, router
from namecard_server.accounts.domain import GOOGLE, InvalidCredential, Unauthenticated, VerifiedIdentity
from namecard_server.accounts.infra.memory import (
    InMemoryAccountRepository,
    InMemoryNonceRepository,
    InMemorySessionRepository,
)
from namecard_server.shared.errors import install_error_handlers as install_common_error_handlers


class FakeVerifier:
    """'good:<sub>|<nonce>' 모양만 통과시키는 가짜 검증기. nonce는 구글 확인증에 실린 일회용 번호 자리다."""

    def verify(self, id_token: str) -> VerifiedIdentity:
        if not id_token.startswith("good:"):
            raise InvalidCredential("가짜 검증 실패")
        sub, _, nonce = id_token.removeprefix("good:").partition("|")
        return VerifiedIdentity(GOOGLE, sub, "a@example.com", "홍길동", nonce or None)


def _app(verifier=FakeVerifier()) -> FastAPI:
    app = FastAPI()
    app.state.account_service = AccountService(
        verifier,
        InMemoryAccountRepository(),
        InMemorySessionRepository(),
        InMemoryNonceRepository(),
        session_ttl=timedelta(days=30),
    )
    install_common_error_handlers(app)
    install_error_handlers(app)
    app.include_router(router)

    @app.get("/protected")  # 다른 모듈이 current_account_id를 쓰는 모습
    def protected(user_id: UUID = Depends(current_account_id)) -> dict:
        return {"user_id": str(user_id)}

    return app


@pytest.fixture
def client() -> TestClient:
    return TestClient(_app())


def _nonce(client: TestClient) -> str:
    response = client.post("/auth/nonce")
    assert response.status_code == 200, response.text
    return response.json()["nonce"]


def _id_token(client: TestClient, sub: str = "sub-1") -> str:
    return f"good:{sub}|{_nonce(client)}"


def _login(client: TestClient, sub: str = "sub-1") -> dict:
    response = client.post("/auth/google", json={"id_token": _id_token(client, sub)})
    assert response.status_code == 200, response.text
    return response.json()


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def test_login_returns_bearer_token_and_user(client: TestClient):
    body = _login(client)
    assert body["token_type"] == "bearer"
    assert body["access_token"].startswith("ncs_")
    assert body["created"] is True
    assert body["user"]["display_name"] == "홍길동"
    assert _login(client)["created"] is False


def test_login_response_is_not_cached_and_token_hidden_in_repr(client: TestClient):
    response = client.post("/auth/google", json={"id_token": _id_token(client)})
    assert response.headers["Cache-Control"] == "no-store"
    token = response.json()["access_token"]
    from namecard_server.accounts.api import GoogleLoginIn, LoginOut
    assert token not in repr(LoginOut.model_validate(response.json()))
    assert "secret-id-token" not in repr(GoogleLoginIn(id_token="secret-id-token"))


def test_me_with_token(client: TestClient):
    body = _login(client)
    me = client.get("/me", headers=_auth(body["access_token"]))
    assert me.status_code == 200
    assert me.json()["id"] == body["user"]["id"]
    assert me.json()["identities"] == [{"provider": "google", "email": "a@example.com"}]


def test_other_module_dependency_gets_user_id(client: TestClient):
    body = _login(client)
    response = client.get("/protected", headers=_auth(body["access_token"]))
    assert response.json() == {"user_id": body["user"]["id"]}


@pytest.mark.parametrize(
    "headers",
    [{}, {"Authorization": "Bearer ncs_wrong-token-value-000000000000"}, {"Authorization": "Basic abc"}, {"Authorization": "Bearer"}],
)
def test_missing_or_bad_token_is_401_in_common_format(client: TestClient, headers: dict):
    response = client.get("/me", headers=headers)
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert response.json()["error"]["code"] == "unauthorized"


def test_logout_revokes_token(client: TestClient):
    token = _login(client)["access_token"]
    assert client.post("/auth/logout", headers=_auth(token)).status_code == 204
    assert client.get("/me", headers=_auth(token)).status_code == 401
    assert client.post("/auth/logout", headers=_auth(token)).status_code == 401


def test_invalid_google_token_is_401(client: TestClient):
    response = client.post("/auth/google", json={"id_token": "forged"})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_credential"


def test_nonce_endpoint_needs_no_token_and_is_not_cached(client: TestClient):
    response = client.post("/auth/nonce")
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    body = response.json()
    assert len(body["nonce"]) >= 40 and body["expires_at"]


def test_replayed_id_token_is_401(client: TestClient):
    token = _id_token(client)
    assert client.post("/auth/google", json={"id_token": token}).status_code == 200
    again = client.post("/auth/google", json={"id_token": token})
    assert again.status_code == 401
    assert again.json()["error"]["code"] == "invalid_credential"


def test_id_token_without_nonce_is_401(client: TestClient):
    assert client.post("/auth/google", json={"id_token": "good:sub-1"}).status_code == 401


def test_nonce_without_google_settings_is_503():
    response = TestClient(_app(verifier=None)).post("/auth/nonce")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "login_unavailable"


def test_login_without_google_settings_is_503():
    response = TestClient(_app(verifier=None)).post("/auth/google", json={"id_token": "good:x"})
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "login_unavailable"
    assert "설정" not in response.json()["error"]["message"]  # 서버 설정 상태를 드러내지 않는다


@pytest.mark.parametrize("body", [{}, {"id_token": ""}, {"id_token": "x" * 4097}, {"id_token": 123}])
def test_bad_login_body_is_422(client: TestClient, body: dict):
    assert client.post("/auth/google", json=body).status_code == 422


def test_tokens_are_not_logged_or_echoed(client: TestClient, caplog: pytest.LogCaptureFixture):
    caplog.set_level(logging.DEBUG)
    token = _login(client)["access_token"]
    bad = client.get("/me", headers=_auth(token + "x"))
    client.post("/auth/google", json={"id_token": "forged-secret-id-token"})
    assert token not in caplog.text
    assert "forged-secret-id-token" not in caplog.text
    assert token not in bad.text


# --- 개발용 시험 사용자(X-Dev-User) ---


def _dev_app(dev_login: bool) -> tuple[FastAPI, InMemoryAccountRepository]:
    accounts = InMemoryAccountRepository()
    app = _app()
    app.state.account_service = AccountService(
        FakeVerifier(),
        accounts,
        InMemorySessionRepository(),
        InMemoryNonceRepository(),
        session_ttl=timedelta(days=30),
        dev_login=dev_login,
    )
    return app, accounts


def test_dev_user_header_creates_test_user_in_dev():
    app, accounts = _dev_app(dev_login=True)
    client = TestClient(app)
    first = client.get("/protected", headers={"X-Dev-User": "alice"}).json()["user_id"]
    again = client.get("/protected", headers={"X-Dev-User": "alice"}).json()["user_id"]
    other = client.get("/protected", headers={"X-Dev-User": "bob"}).json()["user_id"]
    default = client.get("/protected").json()["user_id"]  # 헤더가 없으면 dev-user
    assert first == again != other != default
    assert accounts.get_user(UUID(first)).display_name == "alice"


def test_bearer_token_wins_over_dev_user_header():
    client = TestClient(_dev_app(dev_login=True)[0])
    body = _login(client)
    got = client.get("/protected", headers={**_auth(body["access_token"]), "X-Dev-User": "alice"})
    assert got.json()["user_id"] == body["user"]["id"]
    # 틀린 토큰이면 시험 사용자로 넘어가지 않고 401
    bad = client.get("/protected", headers={**_auth("ncs_wrong"), "X-Dev-User": "alice"})
    assert bad.status_code == 401


def test_dev_user_header_is_ignored_outside_dev():
    app, accounts = _dev_app(dev_login=False)
    client = TestClient(app)
    response = client.get("/protected", headers={"X-Dev-User": "alice"})
    assert response.status_code == 401
    assert accounts._users == {}  # 시험 사용자가 만들어지지 않았다
    with pytest.raises(Unauthenticated):
        app.state.account_service.dev_user("alice")


def test_empty_bearer_header_is_401_even_in_dev():
    client = TestClient(_dev_app(dev_login=True)[0])
    for value in ("Bearer", "Bearer ", "Basic abc"):
        assert client.get("/protected", headers={"Authorization": value}).status_code == 401, value


def test_long_dev_user_header_does_not_break_token_login():
    long_name = "a" * 101
    for dev in (True, False):
        client = TestClient(_dev_app(dev_login=dev)[0])
        token = _login(client)["access_token"]
        assert client.get("/protected", headers={**_auth(token), "X-Dev-User": long_name}).status_code == 200
    # 시험 사용자 경로에서는 여전히 길이를 검사한다
    dev_client = TestClient(_dev_app(dev_login=True)[0])
    assert dev_client.get("/protected", headers={"X-Dev-User": long_name}).status_code == 422


def test_dev_user_with_deletion_requested_is_rejected():
    from dataclasses import replace as dc_replace
    from datetime import UTC, datetime

    app, accounts = _dev_app(dev_login=True)
    client = TestClient(app)
    user_id = UUID(client.get("/protected", headers={"X-Dev-User": "alice"}).json()["user_id"])
    accounts._users[user_id] = dc_replace(accounts._users[user_id], deletion_requested_at=datetime.now(UTC))
    assert client.get("/protected", headers={"X-Dev-User": "alice"}).status_code == 401


def test_delete_me_requests_deletion_and_invalidates_tokens(client: TestClient):
    first = _login(client)
    token = first["access_token"]
    other = _login(client)["access_token"]  # 같은 구글 계정의 다른 폰 로그인
    response = client.delete("/me", headers=_auth(token))
    assert response.status_code == 200
    assert "delete_after" in response.json()
    # 이 토큰도, 같은 계정의 다른 토큰도 바로 쓸 수 없다
    assert client.get("/me", headers=_auth(token)).status_code == 401
    assert client.get("/me", headers=_auth(other)).status_code == 401
    assert client.delete("/me", headers=_auth(token)).status_code == 401


def test_login_during_grace_period_is_403_with_delete_after_and_restore_brings_account_back(client: TestClient):
    first = _login(client)
    delete_after = client.delete("/me", headers=_auth(first["access_token"])).json()["delete_after"]
    pending = client.post("/auth/google", json={"id_token": _id_token(client)})
    assert pending.status_code == 403
    body = pending.json()["error"]
    assert body["code"] == "account_deletion_pending"
    assert body["delete_after"] == delete_after
    # 되살리기를 고르면 같은 계정으로 로그인된다
    restored = client.post("/auth/google", json={"id_token": _id_token(client), "restore": True})
    assert restored.status_code == 200
    assert restored.json()["user"]["id"] == first["user"]["id"]
    assert restored.json()["created"] is False
    assert client.get("/me", headers=_auth(restored.json()["access_token"])).status_code == 200


def test_delete_me_requires_login(client: TestClient):
    assert client.delete("/me").status_code == 401


def test_write_racing_account_deletion_gets_401_not_500():
    """토큰 확인을 통과한 직후 계정 삭제가 끝나 저장이 외래 키 오류로 실패하면 401. 계정이 살아 있으면 500."""
    from psycopg.errors import ForeignKeyViolation

    app = _app()

    @app.post("/write")
    def write(delete_first: bool, user_id: UUID = Depends(current_account_id)) -> dict:
        if delete_first:  # 다른 요청이 그사이 계정을 지운 상황
            app.state.account_service.delete_account(user_id)
        raise ForeignKeyViolation("사용자가 없음")

    client = TestClient(app, raise_server_exceptions=False)
    token = _login(client)["access_token"]
    assert client.post("/write?delete_first=false", headers=_auth(token)).status_code == 500
    response = client.post("/write?delete_first=true", headers=_auth(token))
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"
