"""서버 시작 설정 검사: 위험하거나 모자란 설정이면 서버를 켜지 않는다."""

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from namecard_server.accounts import AccountSettings
from namecard_server.main import create_app
from namecard_server.shared.config import Settings, StartupConfigError, startup_problems
from namecard_server.shared.db import is_local_database

LOCAL_DB = "postgresql://app:secret-pw@localhost:5432/namecard"
REMOTE_DB = "postgresql://app:secret-pw@db.example.com:5432/namecard"
CLIENT = AccountSettings(google_client_ids="test-client.apps.googleusercontent.com")
NO_CLIENT = AccountSettings(google_client_ids="")
KEY = "k" * 32  # 시험용 지문 키(32자)


@pytest.mark.parametrize("value", ["prod", "Dev", "DEV", "staging", ""])
def test_unknown_environment_is_rejected(value):
    with pytest.raises(ValidationError):
        Settings(environment=value)


def test_default_environment_is_local(monkeypatch):
    monkeypatch.delenv("NAMECARD_ENVIRONMENT", raising=False)
    assert Settings(_env_file=None).environment == "local"


@pytest.mark.parametrize("blank", ["", "   ", "	"])
def test_blank_database_url_counts_as_missing(blank):
    settings = Settings(environment="production", database_url=blank)
    assert settings.database_url is None
    assert startup_problems(settings, google_client_ids=["c"]) != []


def test_unreadable_database_url_is_rejected_without_echo():
    bad = "postgresql://app:secret-pw@[::1:5432/namecard"  # IPv6 닫는 괄호 빠짐
    problems = startup_problems(Settings(environment="local", database_url=bad), google_client_ids=[])
    assert len(problems) == 1
    assert "secret-pw" not in problems[0]


@pytest.mark.parametrize("db, ids, expected", [
    (None, ["c"], ["NAMECARD_DATABASE_URL"]),
    (LOCAL_DB, [], ["NAMECARD_GOOGLE_CLIENT_IDS"]),
    (None, [], ["NAMECARD_DATABASE_URL", "NAMECARD_GOOGLE_CLIENT_IDS"]),
    (REMOTE_DB, ["c"], []),
])
def test_production_requires_database_and_client_ids(db, ids, expected):
    settings = Settings(environment="production", database_url=db, account_fingerprint_key=KEY)
    problems = startup_problems(settings, google_client_ids=ids)
    assert len(problems) == len(expected)
    for name, problem in zip(expected, problems):
        assert name in problem


@pytest.mark.parametrize("key", [None, "", "short-key"])
def test_production_requires_fingerprint_key(key):
    settings = Settings(environment="production", database_url=REMOTE_DB, account_fingerprint_key=key)
    problems = startup_problems(settings, google_client_ids=["c"])
    assert len(problems) == 1 and "NAMECARD_ACCOUNT_FINGERPRINT_KEY" in problems[0]
    # 문구에 키 값을 넣지 않는다
    if key:
        assert key not in problems[0]


def test_fingerprint_key_not_required_outside_production():
    assert startup_problems(Settings(environment="local", database_url=None), google_client_ids=[]) == []


@pytest.fixture(autouse=True)
def _no_pg_host_env(monkeypatch):
    # 개발 PC에 PGHOST·PGHOSTADDR가 설정돼 있어도 결과가 흔들리지 않게 한다
    for name in ("PGHOST", "PGHOSTADDR", "PGSERVICE"):
        monkeypatch.delenv(name, raising=False)


@pytest.mark.parametrize("db, ok", [
    (None, True),  # 메모리 저장소는 dev에서 허용
    (LOCAL_DB, True),
    ("postgresql://app@127.0.0.1/namecard", True),
    ("postgresql://app@[::1]:5432/namecard", True),
    ("host=localhost dbname=namecard", True),
    (REMOTE_DB, False),
    ("host=10.0.0.5 dbname=namecard", False),
    ("postgresql://app@localhost,db.example.com/namecard", False),
    ("host=localhost hostaddr=10.0.0.5 dbname=namecard", False),
    ("host=LOCALHOST dbname=namecard", True),
    ("host=localhost hostaddr=127.0.0.1 dbname=namecard", True),
    ("host=db.example.com hostaddr='' dbname=namecard", False),  # 빈 hostaddr는 해석이 갈려 거부
    ("host=localhost hostaddr=localhost dbname=namecard", False),  # hostaddr는 숫자 주소만
    ("service=mydb", False),
    ("postgresql://app@localhost/namecard?host=db.example.com", False),
])
def test_dev_only_with_local_database(db, ok):
    problems = startup_problems(Settings(environment="dev", database_url=db), google_client_ids=[])
    assert (problems == []) is ok


def test_non_dev_environments_do_not_care_about_db_host():
    for env in ("local", "test"):
        assert startup_problems(Settings(environment=env, database_url=REMOTE_DB), google_client_ids=[]) == []


def test_problem_text_has_no_secret():
    settings = Settings(environment="dev", database_url=REMOTE_DB)
    with pytest.raises(StartupConfigError) as e:
        create_app(settings, NO_CLIENT)
    assert "secret-pw" not in str(e.value)
    assert "db.example.com" not in str(e.value)


def test_unreadable_url_is_not_local():
    assert is_local_database("not a url ===") is False


def test_pgservice_is_rejected(monkeypatch):
    monkeypatch.setenv("PGSERVICE", "mydb")
    assert is_local_database(LOCAL_DB) is False


def test_pghostaddr_overrides_host(monkeypatch):
    monkeypatch.setenv("PGHOSTADDR", "10.0.0.5")
    assert is_local_database(LOCAL_DB) is False


def test_empty_host_uses_pghost(monkeypatch):
    monkeypatch.delenv("PGHOSTADDR", raising=False)
    monkeypatch.setenv("PGHOST", "db.example.com")
    assert is_local_database("dbname=namecard") is False
    monkeypatch.delenv("PGHOST")
    assert is_local_database("dbname=namecard") is True


def test_create_app_refuses_production_without_database():
    with pytest.raises(StartupConfigError):
        create_app(Settings(environment="production", database_url=None), CLIENT)


def test_create_app_refuses_dev_with_remote_database():
    with pytest.raises(StartupConfigError):
        create_app(Settings(environment="dev", database_url=REMOTE_DB), NO_CLIENT)


def test_api_docs_off_in_production():
    # DB 연결은 lifespan에서 열리므로, with 없이 만든 클라이언트는 DB에 접속하지 않는다
    settings = Settings(environment="production", database_url=LOCAL_DB, account_fingerprint_key=KEY)
    client = TestClient(create_app(settings, CLIENT))
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404


def test_api_docs_on_outside_production():
    client = TestClient(create_app(Settings(environment="local", database_url=None), NO_CLIENT))
    assert client.get("/docs").status_code == 200
    assert client.get("/openapi.json").status_code == 200
