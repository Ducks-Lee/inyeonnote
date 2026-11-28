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
    CardChangedConcurrently,
    CardFields,
    CardNotFound,
    CardRegistration,
    CardValidationError,
    ForgottenRequest,
    IdempotencyConflict,
    MergeNotAllowed,
    MergeNotFound,
    MergeNotUndoable,
    MergeRequest,
    MergeSide,
    Note,
    NoteAddition,
    NoteAddResult,
    NoteChangedConcurrently,
    NoteDraft,
    NoteNotFound,
    NoteSource,
    ProcessedRequest,
    ResultGone,
    UndoRequest,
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
        conn.execute(
            "TRUNCATE cards, card_notes, card_merges, processed_requests, meetings, meeting_attendees, meeting_recordings, card_scans, "
            "card_relations, contact_logs, relation_settings, relation_groups, relation_preferences, card_photos"
        )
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
        phones=("010-0234-5678", "+82 2 055 0000"),
        email="hong@example.com",
        notes=(
            make_note("n1", text="판교 세미나에서 만남", source=NoteSource.HANDWRITING),
            make_note("n2", at=T0 + timedelta(minutes=5), text="다음 주 연락"),
        ),
    )
    store.cards.add(card)
    got = store.cards.get("c1", owner_id=U1)
    assert got == card
    assert got.fields.phones == ("010-0234-5678", "+82 2 055 0000")  # 순서 유지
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
    assert store.cards.delete_note("n1", owner_id=U1, card_id="c1") is True
    assert store.cards.get_note("n1", owner_id=U1) is None
    assert store.cards.delete_note("n1", owner_id=U1, card_id="c1") is False  # 없는 메모는 지운 것이 없다
    store.cards.delete("c1", owner_id=U1)
    assert store.cards.get_note("n2", owner_id=U1) is None


def test_other_owner_cannot_read_update_or_delete_note(store):
    note = make_note("n1")
    store.cards.add(make_card("c1", notes=(note,)))
    assert store.cards.get_note("n1", owner_id=U2) is None
    hijacked = replace(note, owner_id=U2, text="가로챔", version=2)
    assert store.cards.update_note_if_version(hijacked, expected_version=1) is False
    assert store.cards.delete_note("n1", owner_id=U2, card_id="c1") is False
    assert store.cards.get_note("n1", owner_id=U1) == note


def test_note_write_requires_matching_card(store):
    # 메모를 읽은 뒤 합치기로 다른 명함으로 옮겨졌으면, 예전 명함 번호로 보낸 수정과 삭제는 통하지 않는다
    note = make_note("n1")
    store.cards.add(make_card("c1", notes=(note,)))
    store.cards.add(make_card("c2"))
    moved = replace(note, card_id="c2", text="고침", version=2)
    assert store.cards.update_note_if_version(moved, expected_version=1) is False
    assert store.cards.delete_note("n1", owner_id=U1, card_id="c2") is False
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
        CardRegistration(CardFields(name="홍길동", phones=("010-0234-5678",)), (NoteDraft("펜", NoteSource.HANDWRITING),)),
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
        created = client.post("/cards", json={"name": "홍길동", "phones": ["010-0234-5678"]}, headers=headers)
        assert created.status_code == 201
        card_id = created.json()["id"]
    with TestClient(create_app(settings)) as client:
        got = client.get(f"/cards/{card_id}", headers=headers)
        assert got.status_code == 200
        assert got.json()["phones"] == ["010-0234-5678"]
        assert client.get(f"/cards/{card_id}", headers={"X-Dev-User": U2}).status_code == 404


def test_dev_user_header_creates_no_user_outside_dev(pg_database):
    """개발 환경이 아니면 X-Dev-User를 보내도 401이고, users 표에 시험 사용자가 생기지 않는다."""
    _empty_pg_store(pg_database)
    with pg_database.connection() as conn:
        before = conn.execute("SELECT count(*) AS n FROM users").fetchone()["n"]
    settings = Settings(environment="production", database_url=_test_database_url(), account_fingerprint_key="k" * 32)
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


# --- 같은 사람 명함 합치기 (서비스 + 저장소, 메모리와 PostgreSQL 둘 다) ---


def _ticking_clock() -> Callable[[], datetime]:
    """부를 때마다 1밀리초씩 흐르는 시계. 먼저 등록한 명함의 저장 시각이 확실히 앞서게 한다(남길 명함이 정해진다)."""
    now = [datetime.now(UTC)]

    def clock() -> datetime:
        now[0] += timedelta(milliseconds=1)
        return now[0]

    return clock


def _two_cards(service: CardService, old_notes: int = 1, new_notes: int = 1) -> tuple[Card, Card]:
    """먼저 저장한 명함(old)과 나중에 저장한 명함(new). 메모는 각각 old_notes, new_notes개."""
    old = service.register(
        U1, CardFields(name="홍길동", company="옛회사", phones=("010-0234-5678",)),
        idempotency_key="reg-old", notes=tuple(NoteDraft(f"옛 메모{i}") for i in range(old_notes)),
    )
    new = service.register(
        U1, CardFields(name="홍길동", company="새회사", phones=("010-0234-5678", "02-011-2222")),
        idempotency_key="reg-new", notes=tuple(NoteDraft(f"새 메모{i}") for i in range(new_notes)),
    )
    return old, new


def _merge_request(a: Card, b: Card, **kwargs: Any) -> MergeRequest:
    return MergeRequest(a.id, a.version, b.id, b.version, **kwargs)


def test_merge_moves_notes_and_deletes_newer_card(store):
    service = store.service(clock=_ticking_clock())
    old, new = _two_cards(service)
    result = service.merge(U1, _merge_request(new, old), "m1")
    merged = result.card
    assert merged.id == old.id and merged.version == 2
    assert merged.fields.company == "새회사"
    assert merged.fields.phones == ("010-0234-5678", "02-011-2222")
    texts = [n.text for n in merged.notes]
    assert "옛 메모0" in texts and "새 메모0" in texts
    past = [n for n in merged.notes if n.source == NoteSource.MERGED]
    assert len(past) == 1 and "회사: 옛회사" in past[0].text
    moved = next(n for n in merged.notes if n.text == "새 메모0")
    assert moved.version == 2  # 옮긴 메모는 판 번호가 오른다
    assert store.cards.get(new.id, owner_id=U1) is None
    assert service.get(U1, old.id) == merged
    assert [m.id for m in service.undoable_merges(U1, old.id)] == [result.merge_id]


def test_merge_rejects_same_stale_missing_and_others_cards(store):
    service = store.service(clock=_ticking_clock())
    old, new = _two_cards(service)
    with pytest.raises(MergeNotAllowed):
        service.merge(U1, _merge_request(old, old), "m0")
    with pytest.raises(CardChangedConcurrently):
        service.merge(U1, MergeRequest(old.id, 9, new.id, new.version), "m1")
    with pytest.raises(CardNotFound):
        service.merge(U2, _merge_request(old, new), "m2")
    with pytest.raises(CardNotFound):
        service.merge(U1, MergeRequest(old.id, 1, "없음", 1), "m3")
    assert len(service.list_mine(U1)) == 2


def test_merge_respects_note_limit(store):
    service = store.service(clock=_ticking_clock())
    old, new = _two_cards(service, old_notes=30, new_notes=20)  # 30 + 20 + 예전 정보 메모 1 = 51
    with pytest.raises(CardValidationError):
        service.merge(U1, _merge_request(old, new), "m1")
    assert len(service.list_mine(U1)) == 2
    service.delete_note(U1, new.id, new.notes[0].id)  # 30 + 19 + 1 = 50이면 된다
    new = service.get(U1, new.id)
    assert len(service.merge(U1, _merge_request(old, new), "m2").card.notes) == 50


def test_merge_replay_returns_first_result(store):
    service = store.service(clock=_ticking_clock())
    old, new = _two_cards(service)
    request = _merge_request(old, new)
    first = service.merge(U1, request, "m1")
    assert service.merge(U1, request, "m1") == first
    with pytest.raises(IdempotencyConflict):
        service.merge(U1, _merge_request(old, new, choices=(("company", MergeSide.FIRST),)), "m1")


def test_merge_forgets_records_of_deleted_card(store):
    service = store.service(clock=_ticking_clock())
    old, new = _two_cards(service)
    service.merge(U1, _merge_request(old, new), "m1")
    with pytest.raises(ResultGone):  # 지운 명함의 등록 기록은 사본을 비웠다
        service.register(U1, CardFields(name="홍길동", company="새회사", phones=("010-0234-5678", "02-011-2222")),
                         idempotency_key="reg-new", notes=(NoteDraft("새 메모0"),))
    assert isinstance(store.processed.find(U1, "reg-new"), ForgottenRequest)
    assert isinstance(store.processed.find(U1, "reg-old"), ProcessedRequest)


def test_undo_restores_cards_and_notes(store):
    service = store.service(clock=_ticking_clock())
    old, new = _two_cards(service)
    merged = service.merge(U1, _merge_request(old, new), "m1")
    undone = service.undo_merge(U1, merged.merge_id, "u1")
    assert undone.target_fields_restored is True
    assert undone.target.fields == old.fields and undone.target.version == 3
    assert [n.text for n in undone.target.notes] == ["옛 메모0"]  # 예전 정보 메모는 지웠다
    assert undone.restored.id == new.id and undone.restored.fields == new.fields
    assert undone.restored.version == new.version + 1  # 합치기 전에 열어 둔 화면의 수정은 409가 된다
    assert [(n.text, n.version) for n in undone.restored.notes] == [("새 메모0", 3)]
    assert service.undo_merge(U1, merged.merge_id, "u1") == undone  # 다시 보낸 요청
    with pytest.raises(MergeNotUndoable) as e:
        service.undo_merge(U1, merged.merge_id, "u2")
    assert e.value.reason == "already_undone"
    assert service.undoable_merges(U1, old.id) == []
    with pytest.raises(CardChangedConcurrently):
        service.update(U1, new.id, {"title": "팀장"}, expected_version=new.version)


def test_undo_keeps_target_fields_edited_after_merge(store):
    service = store.service(clock=_ticking_clock())
    old, new = _two_cards(service)
    merged = service.merge(U1, _merge_request(old, new), "m1")
    service.update(U1, old.id, {"title": "팀장"}, expected_version=merged.card.version)
    past = next(n for n in merged.card.notes if n.source == NoteSource.MERGED)
    service.update_note(U1, old.id, past.id, "예전 정보 고침", expected_version=1)
    deleted = next(n for n in merged.card.notes if n.text == "새 메모0")
    service.delete_note(U1, old.id, deleted.id)
    undone = service.undo_merge(U1, merged.merge_id, "u1")
    assert undone.target_fields_restored is False
    assert undone.target.fields.title == "팀장" and undone.target.fields.company == "새회사"
    assert [n.text for n in undone.target.notes] == ["옛 메모0", "예전 정보 고침"]  # 고친 예전 정보 메모는 남긴다
    assert undone.restored.notes == ()  # 그사이 지운 메모는 되살리지 않는다


def test_undo_by_other_user_or_unknown_id_is_not_found(store):
    service = store.service(clock=_ticking_clock())
    old, new = _two_cards(service)
    merged = service.merge(U1, _merge_request(old, new), "m1")
    with pytest.raises(MergeNotFound):
        service.undo_merge(U2, merged.merge_id, "u1")
    with pytest.raises(MergeNotFound):
        service.undo_merge(U1, "00000000-0000-4000-8000-0000000000ff", "u2")
    with pytest.raises(MergeNotFound):
        service.undo_merge(U1, "uuid가 아님", "u3")
    # 표준 모양이 아닌 번호(데이터베이스가 읽지 못하는 urn 모양, 대문자 등)도 없는 기록으로 본다
    for i, other_form in enumerate([f"urn:uuid:{merged.merge_id}", merged.merge_id.upper(), "{" + merged.merge_id + "}"]):
        with pytest.raises(MergeNotFound):
            service.undo_merge(U1, other_form, f"u-form-{i}")
    with pytest.raises(CardNotFound):
        service.undoable_merges(U2, old.id)


def test_undo_after_deadline_is_refused(store):
    # PostgreSQL은 데이터베이스의 실제 시각으로 기한을 본다. 그래서 31일 전 시각으로 합친다
    now = [datetime.now(UTC) - timedelta(days=31)]

    def clock() -> datetime:  # 부를 때마다 조금씩 흐른다(두 명함의 저장 시각이 같지 않게)
        now[0] += timedelta(milliseconds=1)
        return now[0]

    service = store.service(clock=clock)
    old, new = _two_cards(service)
    merged = service.merge(U1, _merge_request(old, new), "m1")
    now[0] = datetime.now(UTC)
    with pytest.raises(MergeNotUndoable) as e:
        service.undo_merge(U1, merged.merge_id, "u1")
    assert e.value.reason == "expired"
    assert service.undoable_merges(U1, old.id) == []
    assert service.purge_expired_merges() == 1
    with pytest.raises(MergeNotFound):
        service.undo_merge(U1, merged.merge_id, "u2")


def test_purge_keeps_merges_within_deadline(store):
    service = store.service(clock=_ticking_clock())
    old, new = _two_cards(service)
    merged = service.merge(U1, _merge_request(old, new), "m1")
    assert service.purge_expired_merges() == 0
    assert service.undo_merge(U1, merged.merge_id, "u1").restored.id == new.id


def test_merging_kept_card_away_makes_earlier_merge_unundoable(store):
    # 앞 합치기로 남긴 명함(x)을 다음 합치기에서 지우면 앞 합치기는 되돌릴 수 없다
    service = store.service(clock=_ticking_clock())
    y = service.register(U1, CardFields(name="홍길동", company="y"))
    x = service.register(U1, CardFields(name="홍길동", company="x"))
    z = service.register(U1, CardFields(name="홍길동", company="z"))
    first = service.merge(U1, _merge_request(x, z), "m1")
    assert first.card.id == x.id
    second = service.merge(U1, _merge_request(y, first.card), "m2")
    assert second.card.id == y.id
    with pytest.raises(MergeNotFound):
        service.undo_merge(U1, first.merge_id, "u1")
    assert service.undo_merge(U1, second.merge_id, "u2").restored.id == x.id


def test_deleting_kept_card_removes_its_merge_records(store):
    service = store.service(clock=_ticking_clock())
    old, new = _two_cards(service)
    merged = service.merge(U1, _merge_request(old, new), "m1")
    service.delete(U1, old.id)
    with pytest.raises(MergeNotFound):
        service.undo_merge(U1, merged.merge_id, "u1")
    with pytest.raises(ResultGone):  # 합친 결과(남긴 명함)를 지웠으므로 합치기 요청도 "이미 지움"
        service.merge(U1, _merge_request(old, new), "m1")


def test_concurrent_merges_of_same_cards_only_one_wins(store):
    service = store.service(clock=_ticking_clock())
    old, new = _two_cards(service)
    workers = 6
    barrier = threading.Barrier(workers)

    def merge(i: int) -> str:
        # 절반은 순서를 바꿔 보낸다. 번호 순서로 잠그므로 서로 기다리다 멈추지 않는다
        request = _merge_request(old, new) if i % 2 else _merge_request(new, old)
        barrier.wait()
        try:
            service.merge(U1, request, f"m{i}")
            return "merged"
        except (CardNotFound, CardChangedConcurrently) as e:
            return type(e).__name__

    with ThreadPoolExecutor(workers) as pool:
        results = list(pool.map(merge, range(workers)))
    assert results.count("merged") == 1
    cards = service.list_mine(U1)
    assert [c.id for c in cards] == [old.id]
    assert len(cards[0].notes) == 3  # 옛 메모, 새 메모, 예전 정보 메모. 두 번 옮기거나 두 번 만들지 않았다


def test_concurrent_same_key_merge_merges_once(pg_database):
    # 메모리 저장소는 트랜잭션이 없어 앞 요청의 기록 저장 전에 뒤 요청이 확인할 수 있다. 그래서 PostgreSQL에서만 본다
    store = _empty_pg_store(pg_database)
    service = store.service(clock=_ticking_clock())
    old, new = _two_cards(service)
    workers = 4
    barrier = threading.Barrier(workers)

    def merge(_: int) -> Any:
        barrier.wait()
        return service.merge(U1, _merge_request(old, new), "same")

    with ThreadPoolExecutor(workers) as pool:
        results = list(pool.map(merge, range(workers)))
    assert all(r == results[0] for r in results)
    assert len(service.undoable_merges(U1, old.id)) == 1


def test_note_update_racing_with_merge_never_lands_on_deleted_card(store):
    for round_no in range(5):
        if round_no:
            store = _reset(store)
        service = store.service(clock=_ticking_clock())
        old, new = _two_cards(service)
        note = new.notes[0]
        barrier = threading.Barrier(2)

        def merge() -> str:
            barrier.wait()
            service.merge(U1, _merge_request(old, new), "m1")
            return "merged"

        def edit() -> str:
            barrier.wait()
            try:
                service.update_note(U1, new.id, note.id, "고침", expected_version=1)
                return "edited"
            except (CardNotFound, NoteNotFound, NoteChangedConcurrently) as e:
                return type(e).__name__

        with ThreadPoolExecutor(2) as pool:
            merged, edited = pool.submit(merge), pool.submit(edit)
            assert merged.result() == "merged"
            outcome = edited.result()
        final = store.cards.get_note(note.id, owner_id=U1)
        assert final is not None and final.card_id == old.id  # 메모는 남긴 명함에 한 번만 있다
        if outcome == "edited":
            assert (final.text, final.version) == ("고침", 3)  # 고친 뒤 옮겨졌다
        else:
            assert (final.text, final.version) == ("새 메모0", 2)  # 옮긴 뒤 예전 명함 번호로 온 수정은 거절


def _reset(store: Store) -> Store:
    if isinstance(store.cards, InMemoryCardRepository):
        return Store(InMemoryCardRepository(), InMemoryProcessedRequests(), nullcontext)
    return _empty_pg_store(store.cards._db)


# --- 처리한 요청 기록 정리 ---


def test_processed_forget_and_delete_older_than(store):
    record = ProcessedRequest(registration("홍길동"), make_card("c1"))
    note_record = ProcessedRequest(NoteAddition("c2", NoteDraft("메모")), make_note("n1", card_id="c2"))
    store.processed.save_if_absent(U1, "k1", record)
    store.processed.save_if_absent(U1, "k2", note_record)
    store.processed.save_if_absent(U2, "k1", record)
    store.processed.forget_card(U1, "c1")
    assert isinstance(store.processed.find(U1, "k1"), ForgottenRequest)
    assert store.processed.find(U2, "k1") == record  # 다른 사용자의 기록은 그대로
    assert store.processed.find(U1, "k2") == note_record
    store.processed.forget_note(U1, "n1")
    assert isinstance(store.processed.find(U1, "k2"), ForgottenRequest)
    # 비운 기록에 같은 번호로 저장하려 하면 비운 기록을 돌려준다(새로 저장하지 않는다)
    assert isinstance(store.processed.save_if_absent(U1, "k1", record), ForgottenRequest)
    now = datetime.now(UTC)
    assert store.processed.delete_older_than(now - timedelta(hours=1)) == 0
    assert store.processed.delete_older_than(now + timedelta(hours=1)) == 3
    assert store.processed.find(U1, "k1") is None


def test_processed_merge_and_undo_round_trip(store):
    service = store.service(clock=_ticking_clock())
    old, new = _two_cards(service)
    request = _merge_request(old, new, choices=(("company", MergeSide.FIRST),), phones=("010-0234-5678",))
    merged = service.merge(U1, request, "m1")
    saved = store.processed.find(U1, "m1")
    assert saved == ProcessedRequest(request, merged)
    undone = service.undo_merge(U1, merged.merge_id, "u1")
    assert store.processed.find(U1, "u1") == ProcessedRequest(UndoRequest(merged.merge_id), undone)


def test_deleting_note_forgets_every_response_copy_holding_it(store):
    # 메모를 지우면 그 메모가 담긴 모든 응답 사본(등록, 합치기)을 비운다
    service = store.service(clock=_ticking_clock())
    old, new = _two_cards(service)
    request = _merge_request(old, new)
    merged = service.merge(U1, request, "m1")
    secret = next(n for n in merged.card.notes if n.text == "새 메모0")
    service.delete_note(U1, old.id, secret.id)
    with pytest.raises(ResultGone):
        service.merge(U1, request, "m1")
    assert isinstance(store.processed.find(U1, "reg-new"), ForgottenRequest)


def test_deleting_restored_card_forgets_undo_response(store):
    service = store.service(clock=_ticking_clock())
    old, new = _two_cards(service)
    merged = service.merge(U1, _merge_request(old, new), "m1")
    undone = service.undo_merge(U1, merged.merge_id, "u1")
    service.delete(U1, undone.restored.id)
    with pytest.raises(ResultGone):
        service.undo_merge(U1, merged.merge_id, "u1")
    # 남긴 명함의 등록 기록에 있는 메모는 지우지 않았으므로 그대로 다시 받을 수 있다
    assert isinstance(store.processed.find(U1, "reg-old"), ProcessedRequest)


def test_note_leak_repro_from_review(store):
    # 교차검토의 재현: 처음 메모를 넣어 등록하고 그 메모를 지운 뒤 같은 번호로 다시 보내면 지운 메모가 돌아오던 문제
    service = store.service(clock=_ticking_clock())
    card = service.register(U1, CardFields(name="Hong"), idempotency_key="k1", notes=(NoteDraft("SECRET"),))
    service.delete_note(U1, card.id, card.notes[0].id)
    with pytest.raises(ResultGone):
        service.register(U1, CardFields(name="Hong"), idempotency_key="k1", notes=(NoteDraft("SECRET"),))


def test_merge_replay_when_cards_vanished_before_preflight(store):
    # 처음 확인 때는 기록이 없었는데, 명함을 읽기 전에 같은 번호의 요청이 합치기를 끝낸 상황
    service = store.service(clock=_ticking_clock())
    old, new = _two_cards(service)
    request = _merge_request(old, new)
    first = service.merge(U1, request, "m1")
    real_find = store.processed.find
    calls: list[str] = []

    def find_missing_once(owner_id: str, key: str) -> Any:
        calls.append(key)
        return None if len(calls) == 1 else real_find(owner_id, key)

    store.processed.find = find_missing_once
    try:
        assert service.merge(U1, request, "m1") == first
    finally:
        store.processed.find = real_find
    assert len(calls) == 2
