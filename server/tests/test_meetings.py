"""회의 기록 테스트: 서비스와 저장소(메모리, PostgreSQL 같은 테스트), 명함 합치기·삭제와의 연동, 주소."""

from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from namecard_server.cards.application import CardService
from namecard_server.cards.domain import (
    CardFields,
    CardNotFound,
    IdempotencyConflict as CardIdempotencyConflict,
    MergeRequest,
)
from namecard_server.cards.infra.memory import InMemoryCardRepository, InMemoryProcessedRequests
from namecard_server.main import create_app
from namecard_server.meetings.application import MeetingService
from namecard_server.meetings.domain import (
    AttendeeNotFound,
    IdempotencyConflict,
    MeetingChangedConcurrently,
    MeetingChanges,
    MeetingDraft,
    MeetingNotFound,
    ResultGone,
)
from namecard_server.meetings.infra.memory import InMemoryMeetingRepository, InMemoryMeetingRequests
from namecard_server.meetings.infra.postgres import PostgresMeetingRepository, PostgresMeetingRequests
from namecard_server.shared.config import Settings
from namecard_server.shared.db import PostgresDatabase

# PostgreSQL 시험 DB 준비(표 비우기, 시험 사용자)는 명함 계약 테스트의 것을 같이 쓴다
from test_repository_contract import U1, U2, _empty_pg_store, pg_database  # noqa: F401

T0 = datetime(2026, 12, 1, 5, 0, tzinfo=UTC)


@dataclass
class Services:
    cards: CardService
    meetings: MeetingService
    db: PostgresDatabase | None


@pytest.fixture(params=["memory", "postgres"])
def svc(request: pytest.FixtureRequest) -> Services:
    ticks = iter(range(1_000_000))
    clock: Callable[[], datetime] = lambda: T0 + timedelta(seconds=next(ticks))  # noqa: E731  부를 때마다 1초씩
    if request.param == "memory":
        cards = CardService(InMemoryCardRepository(), InMemoryProcessedRequests(), clock=clock)
        meetings = MeetingService(InMemoryMeetingRepository(), InMemoryMeetingRequests(), cards, clock=clock)
        db = None
    else:
        db = request.getfixturevalue("pg_database")
        store = _empty_pg_store(db)
        cards = CardService(store.cards, store.processed, clock=clock, transaction=db.transaction)
        meetings = MeetingService(
            PostgresMeetingRepository(db), PostgresMeetingRequests(db), cards, clock=clock, transaction=db.transaction
        )
    cards.attach_links(meetings)
    return Services(cards, meetings, db)


def card(s: Services, name: str, owner: str = U1, **fields: Any) -> str:
    return s.cards.register(owner, CardFields(name=name, **fields)).id


def draft(*attendees: str, title: str = "단가 협의", hours: int = 0) -> MeetingDraft:
    start = T0 + timedelta(hours=hours)
    return MeetingDraft(title, start, start + timedelta(hours=1), "Asia/Seoul", attendee_ids=attendees)


def test_create_get_list(svc: Services):
    a, b = card(svc, "김민수"), card(svc, "이영희")
    first = svc.meetings.create(U1, draft(a, b, title="첫 회의"))
    later = svc.meetings.create(U1, draft(a, title="둘째 회의", hours=24))
    assert svc.meetings.get(U1, first.id) == first
    assert first.attendee_ids == tuple(sorted((a, b)))
    assert [m.id for m in svc.meetings.list_mine(U1)] == [later.id, first.id]  # 최근 회의부터
    assert [m.id for m in svc.meetings.list_mine(U1, b)] == [first.id]
    assert svc.meetings.latest_with_card(U1, a).id == later.id
    assert svc.meetings.latest_with_card(U1, "없음") is None


def test_other_owner_cannot_see_or_use(svc: Services):
    mine, theirs = card(svc, "김민수"), card(svc, "남의 명함", owner=U2)
    m = svc.meetings.create(U1, draft(mine))
    with pytest.raises(MeetingNotFound):
        svc.meetings.get(U2, m.id)
    with pytest.raises(AttendeeNotFound):
        svc.meetings.create(U1, draft(mine, theirs))
    assert svc.meetings.list_mine(U2) == []


def test_bad_meeting_id_is_not_found(svc: Services):
    with pytest.raises(MeetingNotFound):
        svc.meetings.get(U1, "not-a-uuid")


def test_idempotent_create(svc: Services):
    a = card(svc, "김민수")
    m = svc.meetings.create(U1, draft(a), "k1")
    assert svc.meetings.create(U1, draft(a), "k1") == m
    assert len(svc.meetings.list_mine(U1)) == 1
    with pytest.raises(IdempotencyConflict):
        svc.meetings.create(U1, draft(a, title="다른 내용"), "k1")
    svc.meetings.delete(U1, m.id)
    with pytest.raises(ResultGone):
        svc.meetings.create(U1, draft(a), "k1")


def test_update_with_version(svc: Services):
    a, b = card(svc, "김민수"), card(svc, "이영희")
    m = svc.meetings.create(U1, draft(a))
    updated = svc.meetings.update(U1, m.id, MeetingChanges(summary="다음 주 견적", attendee_ids=(b,)), m.version)
    assert (updated.summary, updated.attendee_ids, updated.version) == ("다음 주 견적", (b,), 2)
    assert svc.meetings.get(U1, m.id) == updated
    assert svc.meetings.list_mine(U1, a) == []
    with pytest.raises(MeetingChangedConcurrently):
        svc.meetings.update(U1, m.id, MeetingChanges(title="늦은 수정"), m.version)


def test_deleting_card_keeps_meeting(svc: Services):
    a, b = card(svc, "김민수"), card(svc, "이영희")
    m = svc.meetings.create(U1, draft(a, b))
    svc.cards.delete(U1, a)
    assert svc.meetings.get(U1, m.id).attendee_ids == (b,)


def test_merge_moves_attendance_and_undo_restores(svc: Services):
    old = card(svc, "김민수", company="가")
    new = card(svc, "김민수", company="나")
    other = card(svc, "이영희")
    only_new = svc.meetings.create(U1, draft(new, other, title="새 명함만"))
    both = svc.meetings.create(U1, draft(old, new, title="둘 다"))
    o, n = svc.cards.get(U1, old), svc.cards.get(U1, new)
    result = svc.cards.merge(U1, MergeRequest(o.id, o.version, n.id, n.version), "merge-1")
    assert result.card.id == old  # 먼저 저장한 명함을 남긴다
    assert svc.meetings.get(U1, only_new.id).attendee_ids == tuple(sorted((old, other)))
    assert svc.meetings.get(U1, both.id).attendee_ids == (old,)

    svc.cards.undo_merge(U1, result.merge_id, "undo-1")
    assert svc.meetings.get(U1, only_new.id).attendee_ids == tuple(sorted((new, other)))
    assert svc.meetings.get(U1, both.id).attendee_ids == tuple(sorted((old, new)))


def test_undo_skips_deleted_meeting_and_removed_attendee(svc: Services):
    old, new = card(svc, "김민수"), card(svc, "김민수")
    gone = svc.meetings.create(U1, draft(new, title="지울 회의"))
    edited = svc.meetings.create(U1, draft(new, title="참석자 뺄 회의"))
    o, n = svc.cards.get(U1, old), svc.cards.get(U1, new)
    result = svc.cards.merge(U1, MergeRequest(o.id, o.version, n.id, n.version), "merge-2")
    svc.meetings.delete(U1, gone.id)
    e = svc.meetings.get(U1, edited.id)
    svc.meetings.update(U1, e.id, MeetingChanges(attendee_ids=()), e.version)
    svc.cards.undo_merge(U1, result.merge_id, "undo-2")
    assert svc.meetings.get(U1, edited.id).attendee_ids == ()
    with pytest.raises(MeetingNotFound):
        svc.meetings.get(U1, gone.id)


def test_failed_merge_leaves_attendance(svc: Services):
    old, new = card(svc, "김민수"), card(svc, "김민수")
    m = svc.meetings.create(U1, draft(new))
    o, n = svc.cards.get(U1, old), svc.cards.get(U1, new)
    with pytest.raises(Exception):
        svc.cards.merge(U1, MergeRequest(o.id, o.version + 5, n.id, n.version), "merge-3")  # 판 번호가 다름
    assert svc.meetings.get(U1, m.id).attendee_ids == (new,)


def test_undo_does_not_bring_back_source_when_kept_card_was_removed(svc: Services):
    old, new, other = card(svc, "김민수"), card(svc, "김민수"), card(svc, "이영희")
    both = svc.meetings.create(U1, draft(old, new, other, title="둘 다"))
    o, n = svc.cards.get(U1, old), svc.cards.get(U1, new)
    result = svc.cards.merge(U1, MergeRequest(o.id, o.version, n.id, n.version), "merge-4")
    b = svc.meetings.get(U1, both.id)
    svc.meetings.update(U1, b.id, MeetingChanges(attendee_ids=(other,)), b.version)  # 김민수를 참석자에서 뺐다
    svc.cards.undo_merge(U1, result.merge_id, "undo-4")
    assert svc.meetings.get(U1, both.id).attendee_ids == (other,)  # 되살린 명함을 몰래 다시 넣지 않는다


def test_attendee_changes_from_cards_bump_meeting_version(svc: Services):
    old, new, other = card(svc, "김민수"), card(svc, "김민수"), card(svc, "이영희")
    m = svc.meetings.create(U1, draft(new, other))
    untouched = svc.meetings.create(U1, draft(other, title="상관없는 회의"))
    o, n = svc.cards.get(U1, old), svc.cards.get(U1, new)
    result = svc.cards.merge(U1, MergeRequest(o.id, o.version, n.id, n.version), "merge-5")
    merged = svc.meetings.get(U1, m.id)
    assert merged.version == m.version + 1
    assert merged.updated_at > m.updated_at
    assert svc.meetings.get(U1, untouched.id).version == untouched.version
    # 합치기 전 판으로 고치면 바뀐 참석자를 덮어쓰지 않도록 거절한다
    with pytest.raises(MeetingChangedConcurrently):
        svc.meetings.update(U1, m.id, MeetingChanges(attendee_ids=(new, other)), m.version)

    svc.cards.undo_merge(U1, result.merge_id, "undo-5")
    undone = svc.meetings.get(U1, m.id)
    assert undone.version == merged.version + 1
    svc.cards.delete(U1, other)
    assert svc.meetings.get(U1, m.id).version == undone.version + 1


def test_undo_skips_restore_that_would_exceed_attendee_limit(svc: Services):
    old, new = card(svc, "김민수"), card(svc, "김민수")
    others = [card(svc, f"참석자{i}") for i in range(48)]
    full = svc.meetings.create(U1, draft(old, new, *others))  # 50명
    o, n = svc.cards.get(U1, old), svc.cards.get(U1, new)
    result = svc.cards.merge(U1, MergeRequest(o.id, o.version, n.id, n.version), "merge-7")
    extra = card(svc, "빈자리 채운 사람")
    f = svc.meetings.get(U1, full.id)
    svc.meetings.update(U1, f.id, MeetingChanges(attendee_ids=(*f.attendee_ids, extra)), f.version)  # 다시 50명
    svc.cards.undo_merge(U1, result.merge_id, "undo-7")
    after = svc.meetings.get(U1, full.id)
    assert len(after.attendee_ids) == 50 and new not in after.attendee_ids
    svc.meetings.update(U1, after.id, MeetingChanges(title="여전히 고칠 수 있다"), after.version)


def test_delete_meeting_and_create_with_missing_card(svc: Services):
    a = card(svc, "김민수")
    with pytest.raises(AttendeeNotFound):
        svc.meetings.create(U1, draft(a, "00000000-0000-0000-0000-000000000000"))
    assert svc.meetings.list_mine(U1) == []
    m = svc.meetings.create(U1, draft(a))
    svc.meetings.delete(U1, m.id)
    with pytest.raises(MeetingNotFound):
        svc.meetings.get(U1, m.id)


def test_hold_cards_returns_only_my_existing_cards(svc: Services):
    mine, theirs = card(svc, "김민수"), card(svc, "남의 명함", owner=U2)
    missing = "00000000-0000-0000-0000-000000000000"
    with svc.db.transaction() if svc.db else nullcontext():
        assert svc.cards.hold_cards(U1, (mine, theirs, missing)) == {mine}


def test_merge_when_kept_card_vanishes_is_not_found_not_crash(svc: Services, monkeypatch: pytest.MonkeyPatch):
    old, new = card(svc, "김민수"), card(svc, "김민수")
    m = svc.meetings.create(U1, draft(new))
    repo = svc.cards._cards  # 시험용: 잠그는 순간 남길 명함이 지워진 상황을 흉내 낸다
    real_lock = repo.lock_cards
    fired = []

    def lock_after_delete(owner_id: str, card_ids: tuple[str, ...]) -> set[str]:
        if not fired:
            fired.append(True)
            svc.cards.delete(U1, old)
        return real_lock(owner_id, card_ids)

    monkeypatch.setattr(repo, "lock_cards", lock_after_delete)
    o, n = svc.cards.get(U1, old), svc.cards.get(U1, new)
    with pytest.raises(CardNotFound):
        svc.cards.merge(U1, MergeRequest(o.id, o.version, n.id, n.version), "merge-6")
    assert svc.meetings.get(U1, m.id).attendee_ids == (new,)


def test_same_key_across_modules_is_conflict(pg_database: PostgresDatabase):
    """PostgreSQL에서는 처리한 요청 표를 모듈들이 같이 쓴다. 같은 번호로 다른 모듈의 요청이 오면 409.
    (메모리 저장소는 모듈마다 기록을 따로 두어 이 경우가 생기지 않는다)"""
    store = _empty_pg_store(pg_database)
    cards = CardService(store.cards, store.processed, transaction=pg_database.transaction)
    meetings = MeetingService(
        PostgresMeetingRepository(pg_database), PostgresMeetingRequests(pg_database), cards,
        transaction=pg_database.transaction,
    )
    a = cards.register(U1, CardFields(name="김민수")).id
    cards.register(U1, CardFields(name="등록"), "shared-key")
    with pytest.raises(IdempotencyConflict):
        meetings.create(U1, draft(a), "shared-key")
    meetings.create(U1, draft(a), "meeting-key")
    with pytest.raises(CardIdempotencyConflict):
        cards.register(U1, CardFields(name="등록"), "meeting-key")


# --- 주소 ---


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app(Settings(environment="dev", database_url=None)))


def test_api_flow(client: TestClient):
    a = client.post("/cards", json={"name": "김민수"}).json()["id"]
    body = {
        "title": "단가 협의",
        "starts_at": "2026-12-01T14:00:00+09:00",
        "ends_at": "2026-12-01T15:00:00+09:00",
        "time_zone": "Asia/Seoul",
        "body": "견적 요청",
        "attendee_ids": [a],
    }
    created = client.post("/meetings", json=body, headers={"Idempotency-Key": "k1"})
    assert created.status_code == 201
    m = created.json()
    assert m["starts_at"].startswith("2026-12-01T05:00:00")
    assert client.post("/meetings", json=body, headers={"Idempotency-Key": "k1"}).json()["id"] == m["id"]
    assert [x["id"] for x in client.get("/meetings", params={"card_id": a}).json()] == [m["id"]]

    patched = client.patch(f"/meetings/{m['id']}", json={"version": 1, "summary": "다음 주 견적"})
    assert patched.status_code == 200 and patched.json()["summary"] == "다음 주 견적"
    stale = client.patch(f"/meetings/{m['id']}", json={"version": 1, "summary": "늦음"})
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "meeting_changed"

    assert client.delete(f"/meetings/{m['id']}").status_code == 204
    assert client.get(f"/meetings/{m['id']}").status_code == 404
    gone = client.post("/meetings", json=body, headers={"Idempotency-Key": "k1"})
    assert gone.status_code == 410


def test_api_errors(client: TestClient):
    base = {"title": "회의", "starts_at": "2026-12-01T14:00:00+09:00", "ends_at": "2026-12-01T15:00:00+09:00",
            "time_zone": "Asia/Seoul"}
    naive = client.post("/meetings", json={**base, "starts_at": "2026-12-01T14:00:00"})
    assert naive.status_code == 422 and naive.json()["error"]["code"] == "invalid_request"
    bad_tz = client.post("/meetings", json={**base, "time_zone": "Mars/Base"})
    assert bad_tz.json()["error"]["code"] == "invalid_meeting"
    missing = client.post("/meetings", json={**base, "attendee_ids": ["nothere"]})
    assert missing.status_code == 422 and missing.json()["error"]["code"] == "attendee_not_found"
    bad_id = client.post("/meetings", json={**base, "attendee_ids": ["a b"]})
    assert bad_id.json()["error"]["code"] == "invalid_request"
    nulls = client.post("/meetings", json=base).json()
    assert client.patch(f"/meetings/{nulls['id']}", json={"version": 1, "title": None}).status_code == 422
    assert client.get("/meetings/not-a-uuid").status_code == 404
