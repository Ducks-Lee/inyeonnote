"""계정 저장소 계약 테스트: 메모리와 PostgreSQL이 같은 동작을 하는지 같은 테스트로 확인한다.

PostgreSQL은 시험용 데이터베이스(namecard_test)를 쓰고, 테스트마다 계정 표만 비운다.
접속 주소는 NAMECARD_TEST_DATABASE_URL, 없으면 NAMECARD_DATABASE_URL의 데이터베이스 이름만 namecard_test로 바꿔 쓴다.
"""

import os
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

import psycopg
import pytest

from namecard_server.accounts.application import AccountService
from namecard_server.accounts.domain import (
    GOOGLE,
    InvalidCredential,
    LoginIdentity,
    LoginSession,
    User,
    VerifiedIdentity,
    hash_nonce,
    hash_token,
)
from namecard_server.accounts.infra.memory import (
    InMemoryAccountRepository,
    InMemoryNonceRepository,
    InMemorySessionRepository,
)
from namecard_server.accounts.infra.postgres import (
    PostgresAccountRepository,
    PostgresNonceRepository,
    PostgresSessionRepository,
)
from namecard_server.shared.config import Settings
from namecard_server.shared.db import PostgresDatabase
from namecard_server.shared.migrate import apply_migrations

T0 = datetime(2026, 11, 28, 9, 0, tzinfo=UTC)


def _test_database_url() -> str | None:
    url = os.environ.get("NAMECARD_TEST_DATABASE_URL")
    if not url:
        base = Settings().database_url
        if not base:
            return None
        url = urlunsplit(urlsplit(base)._replace(path="/namecard_test"))
    if not urlsplit(url).path.endswith("_test"):
        raise RuntimeError("시험용 데이터베이스 이름은 _test로 끝나야 합니다")
    return url


@pytest.fixture(scope="module")
def pg_db() -> Iterator[PostgresDatabase]:
    url = _test_database_url()
    if url is None:
        pytest.skip("PostgreSQL 접속 주소가 없습니다")
    try:
        with psycopg.connect(url) as conn:
            actual = conn.execute("SELECT current_database()").fetchone()[0]
    except psycopg.OperationalError as e:
        pytest.skip(f"시험용 PostgreSQL에 접속할 수 없습니다: {type(e).__name__}")
    if not actual.endswith("_test"):  # 주소 뒤쪽 설정이 이름을 바꿨을 수 있어 실제 이름을 다시 본다
        raise RuntimeError(f"시험용이 아닌 데이터베이스({actual})에 접속했습니다. 표를 비우지 않고 멈춥니다")
    apply_migrations(url)
    db = PostgresDatabase(url, min_size=1, max_size=20)
    db.open()
    yield db
    db.close()


@dataclass
class Store:
    accounts: Any
    sessions: Any
    nonces: Any
    transaction: Callable[[], Any]
    db: PostgresDatabase | None = None


@pytest.fixture(params=["memory", "postgres"])
def store(request: pytest.FixtureRequest) -> Store:
    if request.param == "memory":
        return Store(InMemoryAccountRepository(), InMemorySessionRepository(), InMemoryNonceRepository(), nullcontext)
    db = request.getfixturevalue("pg_db")
    with db.connection() as conn:
        conn.execute("TRUNCATE users CASCADE")  # login_identities, login_sessions도 함께 비운다
        conn.execute("TRUNCATE login_nonces")
    return Store(
        PostgresAccountRepository(db), PostgresSessionRepository(db), PostgresNonceRepository(db), db.transaction, db
    )


def _user_and_identity(subject: str = "sub-1", email: str | None = "a@example.com") -> tuple[User, LoginIdentity]:
    user = User(id=uuid4(), display_name="홍길동", created_at=T0)
    identity = LoginIdentity(uuid4(), user.id, GOOGLE, subject, email, T0, T0)
    return user, identity


def test_get_or_create_then_find(store: Store):
    user, identity = _user_and_identity()
    saved, created = store.accounts.get_or_create(user, identity)
    assert created is True and saved == user
    assert store.accounts.find_user_by_identity(GOOGLE, "sub-1") == user
    assert store.accounts.get_user(user.id) == user
    assert store.accounts.find_user_by_identity(GOOGLE, "other") is None


def test_get_or_create_keeps_first_user(store: Store):
    first, first_identity = _user_and_identity()
    second, second_identity = _user_and_identity()
    store.accounts.get_or_create(first, first_identity)
    saved, created = store.accounts.get_or_create(second, second_identity)
    assert created is False and saved.id == first.id
    assert store.accounts.get_user(second.id) is None  # 나중 사용자 줄은 남지 않는다


def test_record_login_updates_time_and_email(store: Store):
    user, identity = _user_and_identity()
    store.accounts.get_or_create(user, identity)
    later = T0 + timedelta(hours=1)
    store.accounts.record_login(GOOGLE, "sub-1", later, "new@example.com")
    [found] = store.accounts.identities_of(user.id)
    assert found.last_login_at == later and found.email == "new@example.com"


def test_sessions_add_find_revoke(store: Store):
    user, identity = _user_and_identity()
    store.accounts.get_or_create(user, identity)
    token_hash = hash_token("ncs_example-token-value-1234567890")
    session = LoginSession(token_hash, user.id, T0, T0 + timedelta(days=30))
    store.sessions.add(session)
    assert store.sessions.find(token_hash) == session
    store.sessions.revoke(token_hash, T0 + timedelta(minutes=1))
    assert store.sessions.find(token_hash).revoked_at == T0 + timedelta(minutes=1)
    store.sessions.revoke(token_hash, T0 + timedelta(minutes=2))  # 이미 폐기됐으면 그대로
    assert store.sessions.find(token_hash).revoked_at == T0 + timedelta(minutes=1)
    assert store.sessions.find(hash_token("ncs_unknown-token-value-000000000")) is None


class _Verifier:
    """확인증 문자열을 그대로 일회용 번호로 돌려주는 가짜 검증기."""

    def verify(self, id_token: str) -> VerifiedIdentity:
        return VerifiedIdentity(GOOGLE, "same-sub", None, "동시 사용자", id_token)


def test_concurrent_first_logins_create_one_user(store: Store):
    service = AccountService(_Verifier(), store.accounts, store.sessions, store.nonces, transaction=store.transaction)
    nonces = [service.issue_nonce().nonce for _ in range(8)]
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(service.login_with_google, nonces))
    assert len({r.user.id for r in results}) == 1
    assert sum(r.created for r in results) == 1
    for r in results:  # 모두 각자의 유효한 토큰을 받는다
        assert service.authenticate(r.token) == results[0].user.id
    if store.db is not None:
        with store.db.connection() as conn:
            assert conn.execute("SELECT count(*) AS n FROM users").fetchone()["n"] == 1


def test_postgres_stores_no_raw_token_and_cascades(pg_db: PostgresDatabase):
    with pg_db.connection() as conn:
        conn.execute("TRUNCATE users CASCADE")
    accounts, sessions = PostgresAccountRepository(pg_db), PostgresSessionRepository(pg_db)
    service = AccountService(_Verifier(), accounts, sessions, PostgresNonceRepository(pg_db), transaction=pg_db.transaction)
    result = service.login_with_google(service.issue_nonce().nonce)
    with pg_db.connection() as conn:
        dump = conn.execute(
            "SELECT string_agg(t::text, '|') AS s FROM (SELECT * FROM login_sessions) t"
        ).fetchone()["s"]
        assert result.token not in dump
        assert result.token.removeprefix("ncs_") not in dump
        conn.execute("DELETE FROM users WHERE id = %s", (result.user.id,))
        left = conn.execute(
            "SELECT (SELECT count(*) FROM login_identities) + (SELECT count(*) FROM login_sessions) AS n"
        ).fetchone()["n"]
    assert left == 0


# --- 일회용 번호(nonce) ---

NONCE = hash_nonce("example-nonce-value-0123456789abcdef")


def test_nonce_is_consumed_only_once(store: Store):
    store.nonces.add(NONCE, T0, T0 + timedelta(minutes=10))
    assert store.nonces.consume(NONCE, T0 + timedelta(minutes=1)) is True
    assert store.nonces.consume(NONCE, T0 + timedelta(minutes=2)) is False


def test_unknown_or_expired_nonce_is_not_consumed(store: Store):
    assert store.nonces.consume(NONCE, T0) is False
    store.nonces.add(NONCE, T0, T0 + timedelta(minutes=10))
    assert store.nonces.consume(NONCE, T0 + timedelta(minutes=10)) is False  # 기한 시각부터는 안 된다


def test_purge_deletes_only_expired_nonces(store: Store):
    other = hash_nonce("other-nonce-value-0123456789abcdef")
    store.nonces.add(NONCE, T0, T0 + timedelta(minutes=10))
    store.nonces.add(other, T0, T0 + timedelta(minutes=20))
    assert store.nonces.purge_expired(T0 + timedelta(minutes=10)) == 1
    assert store.nonces.consume(NONCE, T0) is False
    assert store.nonces.consume(other, T0 + timedelta(minutes=11)) is True


def test_concurrent_consume_of_same_nonce_succeeds_once(store: Store):
    store.nonces.add(NONCE, T0, T0 + timedelta(minutes=10))
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: store.nonces.consume(NONCE, T0 + timedelta(minutes=1)), range(8)))
    assert results.count(True) == 1


def test_concurrent_logins_with_same_id_token_only_one_succeeds(store: Store):
    service = AccountService(_Verifier(), store.accounts, store.sessions, store.nonces, transaction=store.transaction)
    nonce = service.issue_nonce().nonce

    def attempt(_: int) -> str:
        try:
            service.login_with_google(nonce)
            return "ok"
        except InvalidCredential:
            return "rejected"

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(attempt, range(8)))
    assert results.count("ok") == 1


def test_postgres_failed_login_does_not_use_up_nonce(pg_db: PostgresDatabase):
    """번호 사용 처리는 로그인과 같은 트랜잭션이다. 뒤에서 실패하면(계정 삭제 진행 중 등) 번호도 되돌아간다."""
    with pg_db.connection() as conn:
        conn.execute("TRUNCATE users CASCADE")
        conn.execute("TRUNCATE login_nonces")
    nonces = PostgresNonceRepository(pg_db)
    nonces.add(NONCE, T0, T0 + timedelta(minutes=10))
    with pytest.raises(RuntimeError):
        with pg_db.transaction():
            assert nonces.consume(NONCE, T0 + timedelta(minutes=1)) is True
            raise RuntimeError("뒤 단계 실패")
    assert nonces.consume(NONCE, T0 + timedelta(minutes=1)) is True


def test_postgres_stores_no_raw_nonce(pg_db: PostgresDatabase):
    with pg_db.connection() as conn:
        conn.execute("TRUNCATE login_nonces")
    service = AccountService(
        _Verifier(),
        PostgresAccountRepository(pg_db),
        PostgresSessionRepository(pg_db),
        PostgresNonceRepository(pg_db),
        transaction=pg_db.transaction,
    )
    nonce = service.issue_nonce().nonce
    with pg_db.connection() as conn:
        dump = conn.execute("SELECT string_agg(t::text, '|') AS s FROM (SELECT * FROM login_nonces) t").fetchone()["s"]
    assert nonce not in dump
