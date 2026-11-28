"""명함 주소 테스트."""

import pytest
from fastapi.testclient import TestClient

from namecard_server.shared.config import Settings
from namecard_server.main import create_app


@pytest.fixture
def client():
    return TestClient(create_app(Settings(environment="dev", database_url=None)))


def test_register_list_get_update_delete(client):
    created = client.post("/cards", json={"name": "홍길동", "phones": ["010-1234-5678"], "memo": "판교 세미나"})
    assert created.status_code == 201
    card = created.json()
    assert card["name"] == "홍길동"
    assert card["memo"] == "판교 세미나"

    assert [c["id"] for c in client.get("/cards").json()] == [card["id"]]
    assert client.get(f"/cards/{card['id']}").json()["phones"] == ["010-1234-5678"]

    patched = client.patch(f"/cards/{card['id']}", json={"title": "팀장", "version": card["version"]})
    assert patched.status_code == 200
    assert patched.json()["title"] == "팀장"
    assert patched.json()["name"] == "홍길동"

    assert client.delete(f"/cards/{card['id']}").status_code == 204
    assert client.get(f"/cards/{card['id']}").status_code == 404


def test_validation_error_shape(client):
    response = client.post("/cards", json={"email": "bad"})
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "invalid_card"
    assert [f["field"] for f in error["fields"]] == ["name", "email"]


def test_wrong_type_is_invalid_request(client):
    response = client.post("/cards", json={"name": "a", "phones": "010"})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"


def test_other_users_card_is_not_found(client):
    card = client.post("/cards", json={"name": "홍길동"}).json()
    other = {"X-Dev-User": "someone-else"}
    assert client.get(f"/cards/{card['id']}", headers=other).status_code == 404
    assert client.patch(f"/cards/{card['id']}", json={"name": "x", "version": 1}, headers=other).status_code == 404
    assert client.delete(f"/cards/{card['id']}", headers=other).status_code == 404
    assert client.get("/cards", headers=other).json() == []


def test_idempotency_key(client):
    headers = {"Idempotency-Key": "req-1"}
    first = client.post("/cards", json={"name": "홍길동"}, headers=headers)
    again = client.post("/cards", json={"name": "홍길동"}, headers=headers)
    assert again.json()["id"] == first.json()["id"]
    assert len(client.get("/cards").json()) == 1

    conflict = client.post("/cards", json={"name": "다른 사람"}, headers=headers)
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "idempotency_conflict"


@pytest.mark.parametrize("environment", ["local", "test", "production"])
def test_protected_routes_need_login_outside_dev(environment):
    client = TestClient(create_app(Settings(environment=environment, database_url=None)))
    for method, path in [("get", "/cards"), ("post", "/cards"), ("get", "/cards/x"), ("delete", "/cards/x")]:
        response = client.request(method.upper(), path, json={"name": "a"} if method == "post" else None)
        assert response.status_code == 401, (environment, method, path)
        assert response.json()["error"]["code"] == "unauthorized"


def test_default_environment_is_not_dev():
    assert Settings.model_fields["environment"].default != "dev"


def test_unknown_path_and_method_use_error_shape(client):
    missing = client.get("/nope")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"

    wrong_method = client.put("/cards")
    assert wrong_method.status_code == 405
    assert wrong_method.json()["error"]["code"] == "method_not_allowed"
    assert "allow" in {k.lower() for k in wrong_method.headers}


def test_patch_rejects_null(client):
    card = client.post("/cards", json={"name": "홍길동", "title": "팀장"}).json()
    response = client.patch(f"/cards/{card['id']}", json={"title": None, "version": 1})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"
    cleared = client.patch(f"/cards/{card['id']}", json={"title": "", "version": 1})
    assert cleared.json()["title"] == ""


def test_dev_user_header_length_limited(client):
    response = client.get("/cards", headers={"X-Dev-User": "a" * 101})
    assert response.status_code == 422


def test_openapi_documents_error_shape(client):
    spec = client.get("/openapi.json").json()
    responses = spec["paths"]["/cards"]["post"]["responses"]
    assert responses["422"]["content"]["application/json"]["schema"]["$ref"].endswith("/ErrorOut")
    assert "409" in responses


def test_patch_with_stale_version_conflicts(client):
    card = client.post("/cards", json={"name": "홍길동"}).json()
    first = client.patch(f"/cards/{card['id']}", json={"company": "먼저 고침", "version": card["version"]})
    assert first.json()["version"] == card["version"] + 1
    stale = client.patch(f"/cards/{card['id']}", json={"title": "팀장", "version": card["version"]})
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "card_changed"
    assert client.get(f"/cards/{card['id']}").json()["title"] == ""


def test_patch_requires_version(client):
    card = client.post("/cards", json={"name": "홍길동"}).json()
    for body in ({"title": "팀장"}, {"title": "팀장", "version": None}, {"title": "팀장", "version": "1"}, {"title": "팀장", "version": 0}):
        response = client.patch(f"/cards/{card['id']}", json=body)
        assert response.status_code == 422, body
        assert response.json()["error"]["code"] == "invalid_request"
