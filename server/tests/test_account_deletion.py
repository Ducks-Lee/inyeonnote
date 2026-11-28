"""계정 삭제: 모든 모듈의 기록이 함께 지워지고, 다른 사용자의 기록은 남는지.

저장소는 메모리와 PostgreSQL(시험 DB) 두 가지로 같은 테스트를 돌린다. 모듈 조립은 main.py와 같은 순서로 한다.
"""

import threading
import time
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import psycopg
import pytest

from namecard_server.accounts.application import AccountService
from namecard_server.accounts.domain import GOOGLE, Unauthenticated, VerifiedIdentity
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
from namecard_server.cards.application import CardService, ScanService
from namecard_server.cards.domain import CardFields, CardNotFound, MergeRequest, NoteDraft
from namecard_server.cards.infra.memory import InMemoryCardRepository, InMemoryProcessedRequests
from namecard_server.cards.infra.scan_store import InMemoryScanRepository, PostgresScanRepository
from namecard_server.meetings.application import MeetingService
from namecard_server.meetings.domain import MeetingDraft
from namecard_server.meetings.infra.memory import InMemoryMeetingRepository, InMemoryMeetingRequests
from namecard_server.meetings.infra.postgres import PostgresMeetingRepository, PostgresMeetingRequests
from namecard_server.shared.db import PostgresDatabase
from namecard_server.usage.application import UsageService
from namecard_server.usage.domain import Limits, UsageKind
from namecard_server.usage.infra.memory import InMemoryUsageRepository
from namecard_server.usage.infra.postgres import PostgresUsageRepository

from test_repository_contract import _empty_pg_store, _test_database_url, pg_database  # noqa: F401
from test_scan_service import JPEG, FakeRecognizer

T0 = datetime(2026, 12, 1, 5, 0, tzinfo=UTC)


class FakeVerifier:
    """'<sub>|<nonce>' 모양을 그대로 신원으로 돌려주는 가짜 검증기."""

    def verify(self, id_token: str) -> VerifiedIdentity:
        sub, _, nonce = id_token.partition("|")
        return VerifiedIdentity(GOOGLE, sub, f"{sub}@example.com", sub, nonce)


@dataclass
class Stack:
    accounts: AccountService
    cards: CardService
    meetings: MeetingService
    scans: ScanService
    usage_repo: Any
    db: PostgresDatabase | None
    recognizer: FakeRecognizer
    scan_repo: Any

    def login(self, sub: str) -> tuple[str, str]:
        """가입하고 (사용자 번호, 로그인 토큰)을 돌려준다."""
        nonce = self.accounts.issue_nonce().nonce
        result = self.accounts.login_with_google(f"{sub}|{nonce}")
        return str(result.user.id), result.token


@pytest.fixture(params=["memory", "postgres"])
def stack(request: pytest.FixtureRequest) -> Stack:
    return _build(request.getfixturevalue("pg_database") if request.param == "postgres" else None)


def _build(pg: PostgresDatabase | None) -> Stack:
    ticks = iter(range(1_000_000))
    clock: Callable[[], datetime] = lambda: T0 + timedelta(seconds=next(ticks))  # noqa: E731
    limits = {UsageKind.SCAN: Limits(30, 300)}
    if pg is None:
        db = None
        tx: Callable[[], Any] = nullcontext
        card_repo, processed = InMemoryCardRepository(), InMemoryProcessedRequests()
        meeting_repo, meeting_requests = InMemoryMeetingRepository(), InMemoryMeetingRequests()
        usage_repo, scan_repo = InMemoryUsageRepository(), InMemoryScanRepository()
        account_repos = (InMemoryAccountRepository(), InMemorySessionRepository(), InMemoryNonceRepository())
    else:
        db = pg
        tx = db.transaction
        store = _empty_pg_store(db)
        with db.connection() as conn:
            conn.execute("TRUNCATE usage_counters, daily_budget, login_sessions, login_identities, login_nonces")
        card_repo, processed = store.cards, store.processed
        meeting_repo, meeting_requests = PostgresMeetingRepository(db), PostgresMeetingRequests(db)
        usage_repo, scan_repo = PostgresUsageRepository(db), PostgresScanRepository(db)
        account_repos = (PostgresAccountRepository(db), PostgresSessionRepository(db), PostgresNonceRepository(db))
    cards = CardService(card_repo, processed, clock=clock, transaction=tx)
    meetings = MeetingService(meeting_repo, meeting_requests, cards, clock=clock, transaction=tx)
    cards.attach_links(meetings)
    usage = UsageService(usage_repo, limits, 10_000_000, clock=clock, transaction=tx)
    recognizer = FakeRecognizer()
    scans = ScanService(recognizer, scan_repo, usage, clock=clock)
    accounts = AccountService(
        FakeVerifier(),
        *account_repos,
        transaction=tx,
        clock=clock,
        data_erasers=[scans.erase_owner, cards.erase_owner, usage.erase_owner],
    )
    return Stack(accounts, cards, meetings, scans, usage_repo, db, recognizer, scan_repo)


def _fill(s: Stack, owner: str, tag: str) -> None:
    """한 사용자의 기록을 모든 모듈에 남긴다: 명함·메모·합친 기록·처리한 요청·회의·참석자·인식 기록·사용량."""
    a = s.cards.register(owner, CardFields(name="김민수", company="가"), f"{tag}-reg-a", (NoteDraft("첫 메모"),))
    b = s.cards.register(owner, CardFields(name="김민수", company="나"), f"{tag}-reg-b")
    c = s.cards.register(owner, CardFields(name="이영희"))
    s.cards.add_note(owner, c.id, NoteDraft("메모"), f"{tag}-note")
    start = T0 + timedelta(days=1)
    s.meetings.create(owner, MeetingDraft("회의", start, start + timedelta(hours=1), "Asia/Seoul", attendee_ids=(b.id, c.id)), f"{tag}-meet")
    a, b = s.cards.get(owner, a.id), s.cards.get(owner, b.id)
    s.cards.merge(owner, MergeRequest(a.id, a.version, b.id, b.version), f"{tag}-merge")
    s.scans.scan(owner, JPEG + tag.encode(), "image/jpeg")


def _rows_per_owner_table(db: PostgresDatabase, owner: str) -> dict[str, int]:
    """사용자 칸(owner_id 또는 user_id)이 있는 모든 표에서 그 사용자의 줄 수. 표가 새로 생겨도 저절로 검사된다."""
    with db.connection() as conn:
        cols = conn.execute(
            "SELECT table_name, column_name FROM information_schema.columns "
            "WHERE table_schema = 'public' AND column_name IN ('owner_id', 'user_id') ORDER BY table_name"
        ).fetchall()
        counts = {}
        for row in cols:
            table, column = row["table_name"], row["column_name"]
            counts[table] = conn.execute(
                f'SELECT count(*) AS n FROM "{table}" WHERE "{column}"::text = %s', (owner,)
            ).fetchone()["n"]
        counts["users"] = conn.execute("SELECT count(*) AS n FROM users WHERE id::text = %s", (owner,)).fetchone()["n"]
    return counts


def test_delete_account_erases_every_module_and_keeps_other_users(stack: Stack):
    u1, token1 = stack.login("sub-1")
    u2, token2 = stack.login("sub-2")
    _fill(stack, u1, "u1")
    _fill(stack, u2, "u2")
    if stack.db is not None:
        before = _rows_per_owner_table(stack.db, u1)
        # 시험이 모든 표를 실제로 채웠는지 먼저 확인한다(빈 표를 "지워졌다"고 보지 않게)
        assert all(n > 0 for n in before.values()), before

    stack.accounts.delete_account(UUID(u1))

    # 로그인 토큰은 바로 쓸 수 없다
    with pytest.raises(Unauthenticated):
        stack.accounts.authenticate(token1)
    # 기록이 모두 사라졌다
    assert stack.cards.list_mine(u1) == []
    assert stack.meetings.list_mine(u1) == []
    assert not any(k[0] == u1 for k in getattr(stack.usage_repo, "counts", {}))
    if stack.db is not None:
        after = _rows_per_owner_table(stack.db, u1)
        assert all(n == 0 for n in after.values()), after
    # 다른 사용자는 그대로다
    assert stack.accounts.authenticate(token2) == UUID(u2)
    assert len(stack.cards.list_mine(u2)) == 2  # 합쳐서 두 장
    assert len(stack.meetings.list_mine(u2)) == 1
    if stack.db is not None:
        others = _rows_per_owner_table(stack.db, u2)
        assert all(n > 0 for n in others.values()), others


def test_same_request_keys_after_deletion_do_not_return_old_results(stack: Stack):
    """지운 사용자가 같은 구글 계정으로 다시 가입하면 새 사용자다. 예전 요청 번호의 결과가 되살아나지 않는다."""
    u1, _ = stack.login("sub-1")
    first = stack.cards.register(u1, CardFields(name="김민수"), "same-key")
    stack.accounts.delete_account(UUID(u1))
    again, _ = stack.login("sub-1")
    assert again != u1
    with pytest.raises(CardNotFound):
        stack.cards.get(again, first.id)


def test_deleting_twice_is_unauthenticated(stack: Stack):
    u1, _ = stack.login("sub-1")
    stack.accounts.delete_account(UUID(u1))
    with pytest.raises(Unauthenticated):
        stack.accounts.delete_account(UUID(u1))


def test_scan_finishing_after_deletion_does_not_restore_record(stack: Stack):
    """AI 응답을 기다리는 사이 계정이 지워지면, 응답이 와도 인식 기록(이름·연락처)이 되살아나지 않는다."""
    u1, _ = stack.login("sub-1")
    stack.recognizer.gate = threading.Event()
    errors: list[BaseException] = []

    def run() -> None:
        try:
            stack.scans.scan(u1, JPEG, "image/jpeg")
        except BaseException as e:  # noqa: BLE001  지운 뒤의 정산 실패 등은 이 시험의 대상이 아니다
            errors.append(e)

    worker = threading.Thread(target=run)
    worker.start()
    for _ in range(500):  # AI 호출(처리 중 기록이 생긴 뒤)에 들어갈 때까지
        if stack.recognizer.calls:
            break
        time.sleep(0.01)
    assert stack.recognizer.calls == 1
    stack.accounts.delete_account(UUID(u1))
    stack.recognizer.gate.set()
    worker.join(10)
    assert not worker.is_alive()
    if stack.db is None:
        assert not [r for r in stack.scan_repo._records.values() if r.owner_id == u1]
    else:
        assert _rows_per_owner_table(stack.db, u1)["card_scans"] == 0


def test_delete_does_not_deadlock_with_foreign_key_check(pg_database: PostgresDatabase):  # noqa: F811
    """합치기처럼 명함을 잠근 뒤 사용자 줄에 외래 키 확인 잠금(KEY SHARE)을 거는 작업과 계정 삭제가 겹쳐도 교착이 없다.

    다른 연결 하나로 "명함 잠금 → 사용자 줄 KEY SHARE"를 흉내 내고, 그 사이에 삭제가 사용자 줄을 잠근 뒤 명함을 기다리게 한다.
    """
    s = _build(pg_database)
    u1, _ = s.login("sub-lock")
    card = s.cards.register(u1, CardFields(name="김민수"))
    errors: list[BaseException] = []

    def delete() -> None:
        try:
            s.accounts.delete_account(UUID(u1))
        except BaseException as e:  # noqa: BLE001
            errors.append(e)

    with psycopg.connect(_test_database_url()) as other:
        other.execute("SET lock_timeout = '5s'")
        other.execute("SELECT 1 FROM cards WHERE id = %s FOR UPDATE", (card.id,))  # 합치기의 명함 잠금
        worker = threading.Thread(target=delete)
        worker.start()
        waiting = 0
        for _ in range(500):  # 삭제가 사용자 줄을 잠그고 명함 잠금을 기다릴 때까지
            waiting = other.execute(
                "SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock' AND pid <> pg_backend_pid()"
            ).fetchone()[0]
            if waiting:
                break
            time.sleep(0.01)
        assert waiting, "삭제가 명함 잠금을 기다리지 않았다"
        # 합친 기록을 넣을 때 걸리는 외래 키 확인 잠금. 교착이면 여기서 막히거나 PostgreSQL이 한쪽을 끊는다
        other.execute("SELECT 1 FROM users WHERE id = %s FOR KEY SHARE", (u1,))
        other.commit()
        worker.join(10)
    assert not worker.is_alive()
    assert errors == []
    assert _rows_per_owner_table(pg_database, u1)["users"] == 0
