"""계정 주소 테스트. main.py를 거치지 않고 FastAPI 앱을 직접 만들어 계정 라우터만 붙인다."""

import logging
from datetime import timedelta

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from uuid import UUID

from namecard_server.accounts import AccountService, current_account_id, install_error_handlers, router
from namecard_server.accounts.domain import GOOGLE, InvalidCredential, VerifiedIdentity
from namecard_server.accounts.infra.memory import InMemoryAccountRepository, InMemorySessionRepository
from namecard_server.shared.errors import install_error_handlers as install_common_error_handlers


class FakeVerifier:
    def verify(self, id_token: str) -> VerifiedIdentity:
        if not id_token.startswith("good:"):
            raise InvalidCredential("가짜 검증 실패")
        return VerifiedIdentity(GOOGLE, id_token.removeprefix("good:"), "a@example.com", "홍길동")


def _app(verifier=FakeVerifier()) -> FastAPI:
    app = FastAPI()
    app.state.account_service = AccountService(
        verifier, InMemoryAccountRepository(), InMemorySessionRepository(), session_ttl=timedelta(days=30)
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


def _login(client: TestClient, sub: str = "sub-1") -> dict:
    response = client.post("/auth/google", json={"id_token": f"good:{sub}"})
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
    response = client.post("/auth/google", json={"id_token": "good:sub-1"})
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
