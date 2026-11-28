"""명함 주소 테스트."""

import pytest
from fastapi.testclient import TestClient

from namecard_server.shared.config import Settings
from namecard_server.main import create_app


@pytest.fixture
def client():
    return TestClient(create_app(Settings(environment="dev", database_url=None)))


def test_register_list_get_update_delete(client):
    created = client.post(
        "/cards", json={"name": "홍길동", "phones": ["010-0234-5678"], "notes": [{"text": "판교 세미나"}]}
    )
    assert created.status_code == 201
    card = created.json()
    assert card["name"] == "홍길동"
    assert [(n["text"], n["source"]) for n in card["notes"]] == [("판교 세미나", "typed")]
    assert "memo" not in card

    assert [c["id"] for c in client.get("/cards").json()] == [card["id"]]
    assert client.get(f"/cards/{card['id']}").json()["phones"] == ["010-0234-5678"]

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


# production은 DB 주소가 있어야 켜지므로 PostgreSQL 계약 테스트(test_dev_user_header_creates_no_user_outside_dev)에서 본다
@pytest.mark.parametrize("environment", ["local", "test"])
def test_protected_routes_need_login_outside_dev(environment):
    client = TestClient(create_app(Settings(environment=environment, database_url=None)))
    routes = [("get", "/cards"), ("post", "/cards"), ("get", "/cards/x"), ("delete", "/cards/x"),
              ("post", "/cards/x/notes"), ("delete", "/cards/x/notes/y")]
    for method, path in routes:
        response = client.request(
            method.upper(), path, json={"name": "a", "text": "a"} if method == "post" else None,
            headers={"X-Dev-User": "someone"},  # 개발 환경이 아니면 이 헤더는 무시된다
        )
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


# --- 메모 주소 ---


def test_note_routes(client):
    card = client.post("/cards", json={"name": "홍길동", "notes": [{"text": "펜 글씨", "source": "handwriting"}]}).json()
    base = f"/cards/{card['id']}/notes"

    added = client.post(base, json={"text": "직접 덧붙인 메모"})
    assert added.status_code == 201
    note = added.json()
    assert note["source"] == "typed" and note["version"] == 1

    got = client.get(f"/cards/{card['id']}").json()
    assert [n["text"] for n in got["notes"]] == ["펜 글씨", "직접 덧붙인 메모"]
    assert got["version"] == card["version"]  # 메모 추가는 명함 판 번호를 올리지 않는다

    patched = client.patch(f"{base}/{note['id']}", json={"text": "고친 메모", "version": 1})
    assert patched.status_code == 200
    assert patched.json()["version"] == 2

    stale = client.patch(f"{base}/{note['id']}", json={"text": "뒤늦게", "version": 1})
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "note_changed"

    assert client.delete(f"{base}/{note['id']}").status_code == 204
    missing = client.delete(f"{base}/{note['id']}")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "note_not_found"


def test_note_validation_and_limits(client):
    card = client.post("/cards", json={"name": "홍길동"}).json()
    base = f"/cards/{card['id']}/notes"
    empty = client.post(base, json={"text": "  "})
    assert empty.status_code == 422
    assert [f["field"] for f in empty.json()["error"]["fields"]] == ["text"]
    assert client.post(base, json={"text": "a", "source": "unknown"}).json()["error"]["code"] == "invalid_request"
    assert client.patch(f"{base}/x", json={"text": "a"}).status_code == 422  # 판 번호 없음

    bad_register = client.post("/cards", json={"name": "a", "notes": [{"text": "ok"}, {"text": ""}]})
    assert [f["field"] for f in bad_register.json()["error"]["fields"]] == ["notes[1]"]


def test_note_idempotency_key(client):
    card = client.post("/cards", json={"name": "홍길동"}).json()
    base = f"/cards/{card['id']}/notes"
    headers = {"Idempotency-Key": "note-1"}
    first = client.post(base, json={"text": "메모"}, headers=headers)
    again = client.post(base, json={"text": "메모"}, headers=headers)
    assert again.status_code == 201
    assert again.json() == first.json()
    assert len(client.get(f"/cards/{card['id']}").json()["notes"]) == 1
    assert client.post(base, json={"text": "다른 메모"}, headers=headers).status_code == 409


def test_notes_of_other_users_card_are_hidden(client):
    card = client.post("/cards", json={"name": "홍길동", "notes": [{"text": "메모"}]}).json()
    note_id = card["notes"][0]["id"]
    other = {"X-Dev-User": "someone-else"}
    base = f"/cards/{card['id']}/notes"
    assert client.post(base, json={"text": "x"}, headers=other).status_code == 404
    assert client.patch(f"{base}/{note_id}", json={"text": "x", "version": 1}, headers=other).status_code == 404
    assert client.delete(f"{base}/{note_id}", headers=other).status_code == 404


def test_unknown_fields_are_rejected(client):
    # 예전 앱의 memo 칸처럼 모르는 칸이 조용히 버려지지 않게 한다
    created = client.post("/cards", json={"name": "홍길동", "memo": "판교"})
    assert created.status_code == 422
    assert created.json()["error"]["code"] == "invalid_request"
    card = client.post("/cards", json={"name": "홍길동"}).json()
    assert client.patch(f"/cards/{card['id']}", json={"memo": "판교", "version": 1}).status_code == 422
    assert client.post(f"/cards/{card['id']}/notes", json={"text": "a", "extra": 1}).status_code == 422


# --- 같은 사람 명함 합치기 ---


def _register(client, key, **fields):
    response = client.post("/cards", json=fields, headers={"Idempotency-Key": key})
    assert response.status_code == 201
    return response.json()


def test_merge_candidates_merge_and_undo(client):
    old = _register(client, "r1", name="홍길동", company="옛회사", phones=["010-0234-5678"], notes=[{"text": "옛 메모"}])
    new = _register(client, "r2", name="홍길동", company="새회사", phones=["+82 10-0234-5678"])

    candidates = client.get(f"/cards/{new['id']}/merge-candidates").json()
    assert [(c["card"]["id"], c["strength"]) for c in candidates] == [(old["id"], "strong")]
    assert "휴대폰 번호가 같아요" in candidates[0]["reasons"]

    body = {
        "first_id": old["id"], "first_version": old["version"],
        "second_id": new["id"], "second_version": new["version"],
        "choices": {"company": "first"},
    }
    merged = client.post("/cards/merges", json=body, headers={"Idempotency-Key": "m1"})
    assert merged.status_code == 200
    result = merged.json()
    assert result["card"]["id"] == old["id"] and result["card"]["company"] == "옛회사"
    assert [n["source"] for n in result["card"]["notes"]] == ["typed", "merged"]
    assert client.get(f"/cards/{new['id']}").status_code == 404
    assert client.post("/cards/merges", json=body, headers={"Idempotency-Key": "m1"}).json() == result
    # 지운 명함의 등록 요청을 다시 보내면 지운 명함 내용 대신 410
    gone = client.post("/cards", json={"name": "홍길동"}, headers={"Idempotency-Key": "r2"})
    assert gone.status_code == 410 and gone.json()["error"]["code"] == "request_result_gone"

    records = client.get(f"/cards/{old['id']}/merges").json()
    assert [(r["merge_id"], r["source_name"]) for r in records] == [(result["merge_id"], "홍길동")]

    undone = client.post(f"/cards/merges/{result['merge_id']}/undo", headers={"Idempotency-Key": "u1"})
    assert undone.status_code == 200
    assert undone.json()["restored"]["id"] == new["id"]
    assert undone.json()["target"]["company"] == "옛회사" and undone.json()["target_fields_restored"] is True
    again = client.post(f"/cards/merges/{result['merge_id']}/undo", headers={"Idempotency-Key": "u2"})
    assert again.status_code == 409 and again.json()["error"]["code"] == "merge_already_undone"


def test_merge_requires_idempotency_key_and_rejects_bad_body(client):
    a = _register(client, "r1", name="a")
    b = _register(client, "r2", name="b")
    body = {"first_id": a["id"], "first_version": 1, "second_id": b["id"], "second_version": 1}
    assert client.post("/cards/merges", json=body).status_code == 422
    unknown_field = {**body, "choices": {"notes": "first"}}
    assert client.post("/cards/merges", json=unknown_field, headers={"Idempotency-Key": "m1"}).status_code == 422
    same = {**body, "second_id": a["id"]}
    response = client.post("/cards/merges", json=same, headers={"Idempotency-Key": "m2"})
    assert response.status_code == 422 and response.json()["error"]["code"] == "invalid_merge"
    stale = {**body, "first_version": 5}
    assert client.post("/cards/merges", json=stale, headers={"Idempotency-Key": "m3"}).status_code == 409
    assert client.post("/cards/merges/xyz/undo").status_code == 422  # 요청 고유 번호 없음


def test_other_user_cannot_merge_undo_or_see_merges(client):
    a = _register(client, "r1", name="홍길동", phones=["010-0234-5678"])
    b = _register(client, "r2", name="홍길동", phones=["010-0234-5678"])
    body = {"first_id": a["id"], "first_version": 1, "second_id": b["id"], "second_version": 1}
    other = {"X-Dev-User": "someone-else"}
    assert client.post("/cards/merges", json=body, headers={**other, "Idempotency-Key": "m1"}).status_code == 404
    assert client.get(f"/cards/{a['id']}/merge-candidates", headers=other).status_code == 404
    merge_id = client.post("/cards/merges", json=body, headers={"Idempotency-Key": "m1"}).json()["merge_id"]
    response = client.post(f"/cards/merges/{merge_id}/undo", headers={**other, "Idempotency-Key": "u1"})
    assert response.status_code == 404 and response.json()["error"]["code"] == "merge_not_found"
    assert client.get(f"/cards/{a['id']}/merges", headers=other).status_code == 404
