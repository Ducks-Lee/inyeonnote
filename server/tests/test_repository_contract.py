"""저장소 계약 테스트: 메모리 저장소와 PostgreSQL 저장소가 같은 동작을 하는지 같은 테스트로 확인한다.

PostgreSQL은 시험용 데이터베이스(namecard_test)를 쓰고, 테스트마다 표를 비운다.
접속 주소는 NAMECARD_TEST_DATABASE_URL, 없으면 NAMECARD_DATABASE_URL의 데이터베이스 이름만 namecard_test로 바꿔 쓴다.
접속할 수 없으면 PostgreSQL 쪽은 건너뛴다.
"""

import os
import threading
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest
from fastapi.testclient import TestClient

from namecard_server.accounts import AccountSettings
from namecard_server.cards.application import CardService
from namecard_server.shared.config import Settings
from namecard_server.cards.domain import (
    Card,
    CardFields,
    CardRegistration,
    IdempotencyConflict,
    Note,
    NoteAddition,
    NoteAddResult,
    NoteDraft,
    NoteSource,
    ProcessedRequest,
)
from namecard_server.cards.infra.memory import InMemoryCardRepository, InMemoryProcessedRequests
from namecard_server.shared.migrate import apply_migrations
from namecard_server.main import create_app
from namecard_server.cards.infra.postgres import PostgresCardRepository, PostgresProcessedRequests
from namecard_server.shared.db import PostgresDatabase

T0 = datetime(2026, 11, 28, 9, 0, tzinfo=UTC)
# 명함 주인은 사용자 번호(uuid)다. PostgreSQL에서는 users 표에 있어야 한다(외래 키)
U1 = "00000000-0000-4000-8000-000000000001"
U2 = "00000000-0000-4000-8000-000000000002"
U3 = "00000000-0000-4000-8000-000000000003"


def _test_database_url() -> str | None:
    url = os.environ.get("NAMECARD_TEST_DATABASE_URL")
    if not url:
        base = Settings().database_url
        if not base:
            return None
        url = urlunsplit(urlsplit(base)._replace(path="/namecard_test"))
    # 실수로 실제 데이터베이스를 비우지 않도록 이름을 확인한다
    if not urlsplit(url).path.endswith("_test"):
        raise RuntimeError("시험용 데이터베이스 이름은 _test로 끝나야 합니다")
    return url


@pytest.fixture(scope="session")
def pg_database() -> Iterator[PostgresDatabase]:
    url = _test_database_url()
    if url is None:
        pytest.skip("PostgreSQL 접속 주소가 없습니다")
    try:
        with psycopg.connect(url) as conn:
            actual = conn.execute("SELECT current_database()").fetchone()[0]
    except psycopg.OperationalError as e:
        pytest.skip(f"시험용 PostgreSQL에 접속할 수 없습니다: {type(e).__name__}")
    # 주소 뒤쪽 설정(예: ?dbname=...)이 경로를 덮어쓸 수 있으므로 실제로 접속한 이름을 다시 확인한다
    if not actual.endswith("_test"):
        raise RuntimeError(f"시험용이 아닌 데이터베이스({actual})에 접속했습니다. 표를 비우지 않고 멈춥니다")
    apply_migrations(url)
    db = PostgresDatabase(url, min_size=1, max_size=20)
    db.open()
    yield db
    db.close()


@dataclass
class Store:
    cards: Any
    processed: Any
    transaction: Callable[[], Any]

    def service(self, **kwargs: Any) -> CardService:
        return CardService(self.cards, self.processed, transaction=self.transaction, **kwargs)


@pytest.fixture(params=["memory", "postgres"])
def store(request: pytest.FixtureRequest) -> Store:
    if request.param == "memory":
        return Store(InMemoryCardRepository(), InMemoryProcessedRequests(), nullcontext)
    return _empty_pg_store(request.getfixturevalue("pg_database"))


def _empty_pg_store(db: PostgresDatabase) -> Store:
    with db.connection() as conn:
        conn.execute("TRUNCATE cards, card_notes, processed_requests")
        for user_id in (U1, U2, U3):
            conn.execute(
                "INSERT INTO users (id, display_name) VALUES (%s, '시험') ON CONFLICT (id) DO NOTHING", (user_id,)
            )
    return Store(PostgresCardRepository(db), PostgresProcessedRequests(db), db.transaction)


def make_card(card_id: str, owner: str = U1, at: datetime = T0, notes: tuple[Note, ...] = (), **fields: Any) -> Card:
    return Card(
        id=card_id,
        owner_id=owner,
        fields=CardFields(**{"name": "홍길동", **fields}),
        created_at=at,
        updated_at=at,
        notes=notes,
    )


def make_note(note_id: str, card_id: str = "c1", owner: str = U1, at: datetime = T0, text: str = "메모",
              source: NoteSource = NoteSource.TYPED) -> Note:
    return Note(id=note_id, card_id=card_id, owner_id=owner, text=text, source=source, created_at=at, updated_at=at)


def registration(name: str, *notes: str) -> CardRegistration:
    return CardRegistration(CardFields(name=name), tuple(NoteDraft(n) for n in notes))


# --- 명함 저장소 ---


def test_add_then_get_returns_same_card(store):
    card = make_card(
        "c1",
        company="한빛상사",
        phones=("010-1234-5678", "+82 2 555 0000"),
        email="hong@example.com",
        notes=(
            make_note("n1", text="판교 세미나에서 만남", source=NoteSource.HANDWRITING),
            make_note("n2", at=T0 + timedelta(minutes=5), text="다음 주 연락"),
        ),
    )
    store.cards.add(card)
    got = store.cards.get("c1", owner_id=U1)
    assert got == card
    assert got.fields.phones == ("010-1234-5678", "+82 2 555 0000")  # 순서 유지
    assert got.created_at.utcoffset() == timedelta(0)


def test_empty_phones_round_trip(store):
    store.cards.add(make_card("c1", phones=()))
    assert store.cards.get("c1", owner_id=U1).fields.phones == ()


def test_get_missing_returns_none(store):
    assert store.cards.get("없는-번호", owner_id=U1) is None


def test_list_by_owner_is_per_user_newest_first(store):
    store.cards.add(make_card("old", at=T0))
    store.cards.add(make_card("new", at=T0 + timedelta(minutes=1)))
    store.cards.add(make_card("other", owner=U2, at=T0 + timedelta(minutes=2)))
    assert [c.id for c in store.cards.list_by_owner(U1)] == ["new", "old"]
    assert [c.id for c in store.cards.list_by_owner(U2)] == ["other"]
    assert store.cards.list_by_owner(U3) == []


def test_same_created_at_is_ordered_by_id(store):
    for card_id in ("b", "a", "c"):
        store.cards.add(make_card(card_id, at=T0))
    assert [c.id for c in store.cards.list_by_owner(U1)] == ["a", "b", "c"]


def test_update_only_when_version_matches(store):
    card = make_card("c1")
    store.cards.add(card)
    edited = replace(card, fields=replace(card.fields, title="팀장"), updated_at=T0 + timedelta(hours=1), version=2)
    assert store.cards.update_if_version(edited, expected_version=1) is True
    assert store.cards.get("c1", owner_id=U1) == edited
    # 이미 판 번호가 2로 올랐으므로 1을 기대한 수정은 거절된다
    stale = replace(card, fields=replace(card.fields, title="과장"), version=2)
    assert store.cards.update_if_version(stale, expected_version=1) is False
    assert store.cards.get("c1", owner_id=U1).fields.title == "팀장"


def test_update_missing_card_returns_false_and_does_not_create(store):
    assert store.cards.update_if_version(replace(make_card("c1"), version=2), expected_version=1) is False
    assert store.cards.get("c1", owner_id=U1) is None


def test_delete(store):
    store.cards.add(make_card("c1"))
    store.cards.delete("c1", owner_id=U1)
    assert store.cards.get("c1", owner_id=U1) is None
    store.cards.delete("c1", owner_id=U1)  # 없는 명함을 지워도 오류가 아니다


def test_other_owner_cannot_read_update_or_delete_card(store):
    # 서비스의 주인 확인이 빠진 경로가 생겨도 저장소에서 한 번 더 막는다
    card = make_card("c1", notes=(make_note("n1"),))
    store.cards.add(card)
    assert store.cards.get("c1", owner_id=U2) is None
    hijacked = replace(card, owner_id=U2, fields=replace(card.fields, title="가로챔"), version=2)
    assert store.cards.update_if_version(hijacked, expected_version=1) is False
    store.cards.delete("c1", owner_id=U2)
    assert store.cards.get("c1", owner_id=U1) == card


# --- 메모 ---


def test_list_by_owner_includes_notes_in_order(store):
    store.cards.add(make_card("c1", notes=(make_note("b", at=T0), make_note("a", at=T0), make_note("z", at=T0 - timedelta(1)))))
    store.cards.add(make_card("c2", at=T0 + timedelta(minutes=1)))
    cards = {c.id: c for c in store.cards.list_by_owner(U1)}
    assert [n.id for n in cards["c1"].notes] == ["z", "a", "b"]  # 만든 순서, 같으면 id 순
    assert cards["c2"].notes == ()


def test_add_note_if_room(store):
    store.cards.add(make_card("c1"))
    assert store.cards.add_note_if_room(make_note("n1"), max_notes=2) == NoteAddResult.ADDED
    assert store.cards.add_note_if_room(make_note("n2"), max_notes=2) == NoteAddResult.ADDED
    assert store.cards.add_note_if_room(make_note("n3"), max_notes=2) == NoteAddResult.FULL
    assert store.cards.add_note_if_room(make_note("n4", card_id="없음"), max_notes=2) == NoteAddResult.CARD_MISSING
    # 다른 사용자의 명함에는 붙지 않는다
    assert store.cards.add_note_if_room(make_note("n5", owner=U2), max_notes=9) == NoteAddResult.CARD_MISSING
    assert [n.id for n in store.cards.get("c1", owner_id=U1).notes] == ["n1", "n2"]


def test_update_note_only_when_version_matches(store):
    store.cards.add(make_card("c1", notes=(make_note("n1"),)))
    edited = replace(make_note("n1"), text="고침", updated_at=T0 + timedelta(hours=1), version=2)
    assert store.cards.update_note_if_version(edited, expected_version=1) is True
    assert store.cards.get_note("n1", owner_id=U1) == edited
    assert store.cards.update_note_if_version(replace(edited, text="뒤늦게"), expected_version=1) is False
    assert store.cards.get_note("n1", owner_id=U1).text == "고침"
    assert store.cards.update_note_if_version(replace(make_note("없음"), version=2), expected_version=1) is False


def test_card_update_keeps_notes(store):
    card = make_card("c1", notes=(make_note("n1"),))
    store.cards.add(card)
    edited = replace(card, fields=replace(card.fields, title="팀장"), version=2, notes=())
    assert store.cards.update_if_version(edited, expected_version=1) is True
    assert [n.id for n in store.cards.get("c1", owner_id=U1).notes] == ["n1"]


def test_delete_note_and_card_cascade(store):
    store.cards.add(make_card("c1", notes=(make_note("n1"), make_note("n2"))))
    store.cards.delete_note("n1", owner_id=U1)
    assert store.cards.get_note("n1", owner_id=U1) is None
    store.cards.delete_note("n1", owner_id=U1)  # 없는 메모를 지워도 오류가 아니다
    store.cards.delete("c1", owner_id=U1)
    assert store.cards.get_note("n2", owner_id=U1) is None


def test_other_owner_cannot_read_update_or_delete_note(store):
    note = make_note("n1")
    store.cards.add(make_card("c1", notes=(note,)))
    assert store.cards.get_note("n1", owner_id=U2) is None
    hijacked = replace(note, owner_id=U2, text="가로챔", version=2)
    assert store.cards.update_note_if_version(hijacked, expected_version=1) is False
    store.cards.delete_note("n1", owner_id=U2)
    assert store.cards.get_note("n1", owner_id=U1) == note


def test_concurrent_note_adds_respect_limit(store):
    store.cards.add(make_card("c1"))
    workers = 8
    barrier = threading.Barrier(workers)

    def add(i: int) -> NoteAddResult:
        barrier.wait()
        return store.cards.add_note_if_room(make_note(f"n{i}"), max_notes=3)

    with ThreadPoolExecutor(workers) as pool:
        results = list(pool.map(add, range(workers)))
    assert results.count(NoteAddResult.ADDED) == 3
    assert len(store.cards.get("c1", owner_id=U1).notes) == 3


# --- 처리한 요청 기록 ---


def test_save_if_absent_returns_earlier_record(store):
    first = ProcessedRequest(
        CardRegistration(CardFields(name="홍길동", phones=("010-1234-5678",)), (NoteDraft("펜", NoteSource.HANDWRITING),)),
        make_card("c1", notes=(make_note("n1", source=NoteSource.HANDWRITING, text="펜"),)),
    )
    assert store.processed.find(U1, "k1") is None
    assert store.processed.save_if_absent(U1, "k1", first) is None
    assert store.processed.find(U1, "k1") == first
    second = ProcessedRequest(registration("다른 사람"), make_card("c2"))
    assert store.processed.save_if_absent(U1, "k1", second) == first


def test_processed_note_addition_round_trip(store):
    record = ProcessedRequest(NoteAddition("c1", NoteDraft("메모")), make_note("n1"))
    assert store.processed.save_if_absent(U1, "n-key", record) is None
    assert store.processed.find(U1, "n-key") == record


def test_processed_requests_are_per_user(store):
    a = ProcessedRequest(registration("a"), make_card("c1"))
    b = ProcessedRequest(registration("b"), make_card("c2", owner=U2))
    assert store.processed.save_if_absent(U1, "k1", a) is None
    assert store.processed.save_if_absent(U2, "k1", b) is None
    assert store.processed.save_if_absent(U2, "k1", a) == b


# --- 응용 흐름과 함께 ---


def test_replay_returns_first_result_after_edit(store):
    service = store.service()
    first = service.register(U1, CardFields(name="홍길동"), idempotency_key="k1")
    service.update(U1, first.id, {"title": "팀장"}, expected_version=1)
    assert service.register(U1, CardFields(name="홍길동"), idempotency_key="k1") == first
    assert len(service.list_mine(U1)) == 1


def test_conflicting_replay_leaves_no_extra_card(store):
    service = store.service()
    service.register(U1, CardFields(name="홍길동"), idempotency_key="k1")
    with pytest.raises(IdempotencyConflict):
        service.register(U1, CardFields(name="다른 사람"), idempotency_key="k1")
    assert [c.fields.name for c in service.list_mine(U1)] == ["홍길동"]


def test_concurrent_same_key_creates_one_card(store):
    service = store.service()
    workers = 8
    barrier = threading.Barrier(workers)

    def send(_: int) -> str:
        barrier.wait()
        return service.register(U1, CardFields(name="홍길동"), idempotency_key="same").id

    with ThreadPoolExecutor(workers) as pool:
        ids = set(pool.map(send, range(workers)))
    assert len(ids) == 1
    assert [c.id for c in service.list_mine(U1)] == list(ids)


def test_concurrent_same_key_note_add_creates_one_note(store):
    service = store.service()
    card = service.register(U1, CardFields(name="홍길동"))
    workers = 8
    barrier = threading.Barrier(workers)

    def send(_: int) -> str:
        barrier.wait()
        return service.add_note(U1, card.id, NoteDraft("메모"), idempotency_key="same-note").id

    with ThreadPoolExecutor(workers) as pool:
        ids = set(pool.map(send, range(workers)))
    assert len(ids) == 1
    assert [n.id for n in service.get(U1, card.id).notes] == list(ids)


def test_concurrent_updates_with_same_version_only_one_wins(store):
    card = make_card("c1")
    store.cards.add(card)
    workers = 8
    barrier = threading.Barrier(workers)

    def try_update(i: int) -> bool:
        barrier.wait()
        edited = replace(card, fields=replace(card.fields, title=f"수정{i}"), version=2)
        return store.cards.update_if_version(edited, expected_version=1)

    with ThreadPoolExecutor(workers) as pool:
        results = list(pool.map(try_update, range(workers)))
    assert results.count(True) == 1
    assert store.cards.get("c1", owner_id=U1).version == 2


# --- PostgreSQL에만 해당 ---


def test_server_with_postgres_keeps_cards_across_restart(pg_database):
    """서버 시작·종료 절차(연결 풀 열기·닫기)를 거쳐 실제 요청으로 저장하고, 새 서버에서 다시 읽는다."""
    _empty_pg_store(pg_database)
    settings = Settings(environment="dev", database_url=_test_database_url())
    headers = {"X-Dev-User": U1}
    with TestClient(create_app(settings)) as client:
        created = client.post("/cards", json={"name": "홍길동", "phones": ["010-1234-5678"]}, headers=headers)
        assert created.status_code == 201
        card_id = created.json()["id"]
    with TestClient(create_app(settings)) as client:
        got = client.get(f"/cards/{card_id}", headers=headers)
        assert got.status_code == 200
        assert got.json()["phones"] == ["010-1234-5678"]
        assert client.get(f"/cards/{card_id}", headers={"X-Dev-User": U2}).status_code == 404


def test_dev_user_header_creates_no_user_outside_dev(pg_database):
    """개발 환경이 아니면 X-Dev-User를 보내도 401이고, users 표에 시험 사용자가 생기지 않는다."""
    _empty_pg_store(pg_database)
    with pg_database.connection() as conn:
        before = conn.execute("SELECT count(*) AS n FROM users").fetchone()["n"]
    settings = Settings(environment="production", database_url=_test_database_url())
    account_settings = AccountSettings(google_client_ids="test-client.apps.googleusercontent.com")
    with TestClient(create_app(settings, account_settings)) as client:
        response = client.post("/cards", json={"name": "홍길동"}, headers={"X-Dev-User": "intruder"})
        assert response.status_code == 401
    with pg_database.connection() as conn:
        assert conn.execute("SELECT count(*) AS n FROM users").fetchone()["n"] == before


def test_deleting_user_deletes_their_cards_and_notes(pg_database):
    """사용자를 지우면 명함과 메모가 함께 지워진다(모듈 사이 연쇄 삭제)."""
    store = _empty_pg_store(pg_database)
    store.cards.add(make_card("c1", owner=U1, notes=(make_note("n1", owner=U1),)))
    store.cards.add(make_card("c2", owner=U2))
    assert len(store.cards.get("c1", owner_id=U1).notes) == 1
    with pg_database.connection() as conn:
        conn.execute("DELETE FROM users WHERE id = %s", (U1,))
        assert conn.execute("SELECT count(*) AS n FROM card_notes").fetchone()["n"] == 0
    assert [c.id for c in store.cards.list_by_owner(U2)] == ["c2"]
    assert store.cards.get("c1", owner_id=U1) is None


def test_card_owner_must_be_existing_user(pg_database):
    store = _empty_pg_store(pg_database)
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        store.cards.add(make_card("c1", owner="00000000-0000-4000-8000-0000000000ff"))


def test_failure_after_card_save_rolls_back_card(pg_database):
    """처리 기록 저장이 실패하면 명함도 남지 않는다. 메모리 저장소는 트랜잭션이 없어 해당하지 않는다."""
    store = _empty_pg_store(pg_database)

    class BrokenProcessed:
        def save_if_absent(self, owner_id, key, request):
            raise RuntimeError("기록 저장 실패")

    service = CardService(store.cards, BrokenProcessed(), transaction=store.transaction)
    with pytest.raises(RuntimeError):
        service.register(U1, CardFields(name="홍길동"), idempotency_key="k1")
    assert store.cards.list_by_owner(U1) == []
