"""계정 삭제: 모든 모듈의 기록이 함께 지워지고, 다른 사용자의 기록은 남는지.
유예 기간(30일) 뒤 완전 삭제, 되살리기, 삭제 계정 보관 기록(1년), 같은 달 재가입 때 사용 횟수 이어받기도 본다.

저장소는 메모리와 PostgreSQL(시험 DB) 두 가지로 같은 테스트를 돌린다. 모듈 조립은 main.py와 같은 순서로 한다.
"""

import io
import threading
import time
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import psycopg
import pytest
from PIL import Image

from namecard_server.accounts.application import AccountService
from namecard_server.accounts.domain import GOOGLE, AccountDeletionPending, Unauthenticated, VerifiedIdentity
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
from namecard_server.cards.infra.photos import InMemoryCardPhotoStore, PillowCardPhotoProcessor, PostgresCardPhotoStore
from namecard_server.cards.infra.scan_store import InMemoryScanRepository, PostgresScanRepository
from namecard_server.meetings.application import MeetingService
from namecard_server.meetings.domain import MeetingDraft
from namecard_server.meetings.infra.memory import InMemoryMeetingRepository, InMemoryMeetingRequests
from namecard_server.meetings.infra.postgres import PostgresMeetingRepository, PostgresMeetingRequests
from namecard_server.exchanges.application import ExchangeService
from namecard_server.exchanges.domain import CardContent
from namecard_server.exchanges.domain import Channel as ExchangeChannel
from namecard_server.exchanges.infra.memory import InMemoryExchangeRepository
from namecard_server.exchanges.infra.photo import PillowPhotoProcessor
from namecard_server.exchanges.infra.postgres import PostgresExchangeRepository
from namecard_server.recordings.application import RecordingService
from namecard_server.recordings.infra.files import LocalAudioStore
from namecard_server.recordings.infra.memory import InMemoryRecordingRepository, InlineJobRunner
from namecard_server.recordings.infra.postgres import PostgresRecordingRepository
from namecard_server.relations.application import LogEntry, RelationService
from namecard_server.relations.domain import Channel, Source
from namecard_server.relations.infra.memory import InMemoryRelationRepository
from namecard_server.relations.infra.postgres import PostgresRelationRepository
from namecard_server.shared.db import PostgresDatabase
from namecard_server.usage.application import UsageService
from namecard_server.usage.domain import Limits, UsageKind
from namecard_server.usage.infra.memory import InMemoryUsageRepository
from namecard_server.usage.infra.postgres import PostgresUsageRepository

from test_repository_contract import _empty_pg_store, _test_database_url, pg_database  # noqa: F401
from test_recordings import FakeSpeech, FakeSummarizer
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
    usage: UsageService
    shift: list[timedelta]  # 시계를 앞으로 돌리는 양. shift[0] += timedelta(days=30) 식으로 쓴다
    relations: RelationService
    exchanges: ExchangeService
    recordings: RecordingService
    recording_dir: Path

    def login(self, sub: str) -> tuple[str, str]:
        """가입하고 (사용자 번호, 로그인 토큰)을 돌려준다."""
        nonce = self.accounts.issue_nonce().nonce
        result = self.accounts.login_with_google(f"{sub}|{nonce}")
        return str(result.user.id), result.token

    def restore(self, sub: str) -> tuple[str, str]:
        nonce = self.accounts.issue_nonce().nonce
        result = self.accounts.login_with_google(f"{sub}|{nonce}", restore=True)
        return str(result.user.id), result.token


@pytest.fixture(params=["memory", "postgres"])
def stack(request: pytest.FixtureRequest, tmp_path: Path) -> Stack:
    return _build(request.getfixturevalue("pg_database") if request.param == "postgres" else None, tmp_path)


def _build(pg: PostgresDatabase | None, tmp_path: Path) -> Stack:
    ticks = iter(range(1_000_000))
    shift = [timedelta(0)]
    clock: Callable[[], datetime] = lambda: T0 + shift[0] + timedelta(seconds=next(ticks))  # noqa: E731
    limits = {UsageKind.SCAN: Limits(30, 300), UsageKind.SPEECH: Limits(240, 600)}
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
            conn.execute(
                "TRUNCATE usage_counters, daily_budget, login_sessions, login_identities, login_nonces, deleted_accounts, "
                "my_cards, my_card_photos, exchange_requests, card_photos"
            )
            # 앞 시험이 남긴 삭제 요청 계정이 정리 작업 개수를 흐리지 않게 지운다(시험 DB의 사용자 줄은 시험 사이에 남는다)
            conn.execute("DELETE FROM users WHERE deletion_requested_at IS NOT NULL")
        card_repo, processed = store.cards, store.processed
        meeting_repo, meeting_requests = PostgresMeetingRepository(db), PostgresMeetingRequests(db)
        usage_repo, scan_repo = PostgresUsageRepository(db), PostgresScanRepository(db)
        account_repos = (PostgresAccountRepository(db), PostgresSessionRepository(db), PostgresNonceRepository(db))
    card_photos = InMemoryCardPhotoStore(card_repo) if db is None else PostgresCardPhotoStore(db)
    cards = CardService(
        card_repo, processed, clock=clock, transaction=tx, photos=card_photos, photo_processor=PillowCardPhotoProcessor()
    )
    meetings = MeetingService(meeting_repo, meeting_requests, cards, clock=clock, transaction=tx)
    cards.attach_links(meetings)
    relation_repo = InMemoryRelationRepository() if db is None else PostgresRelationRepository(db)
    relations = RelationService(relation_repo, cards, meetings, clock=clock, transaction=tx)
    cards.attach_links(relations, "relations")
    exchange_repo = InMemoryExchangeRepository() if db is None else PostgresExchangeRepository(db)
    exchanges = ExchangeService(exchange_repo, cards, relations, clock=clock, transaction=tx, photos=PillowPhotoProcessor())
    usage = UsageService(usage_repo, limits, 10_000_000, clock=clock, transaction=tx)
    recognizer = FakeRecognizer()
    scans = ScanService(recognizer, scan_repo, usage, clock=clock)
    recording_repo = InMemoryRecordingRepository() if db is None else PostgresRecordingRepository(db)
    recording_dir = tmp_path / "recordings"
    recordings = RecordingService(
        recording_repo, LocalAudioStore(recording_dir), meetings, usage, InlineJobRunner(),
        FakeSpeech(), FakeSummarizer(), clock=clock,
    )
    meetings.add_delete_listener(recordings.forget_meeting)
    accounts = AccountService(
        FakeVerifier(),
        *account_repos,
        transaction=tx,
        clock=clock,
        data_erasers=[scans.erase_owner, recordings.erase_owner, exchanges.erase_owner, cards.erase_owner, usage.erase_owner],
        usage_snapshot=usage.month_snapshot,
        usage_carry_over=usage.carry_over_month,
    )
    return Stack(
        accounts, cards, meetings, scans, usage_repo, db, recognizer, scan_repo, usage, shift, relations,
        exchanges, recordings, recording_dir,
    )


def _fill(s: Stack, owner: str, tag: str) -> None:
    """한 사용자의 기록을 모든 모듈에 남긴다: 명함·메모·합친 기록·처리한 요청·회의·참석자·인식 기록·사용량."""
    a = s.cards.register(owner, CardFields(name="김민수", company="가"), f"{tag}-reg-a", (NoteDraft("첫 메모"),))
    b = s.cards.register(owner, CardFields(name="김민수", company="나"), f"{tag}-reg-b")
    c = s.cards.register(owner, CardFields(name="이영희"))
    s.cards.add_note(owner, c.id, NoteDraft("메모"), f"{tag}-note")
    start = T0 + timedelta(days=1)
    meeting = s.meetings.create(owner, MeetingDraft("회의", start, start + timedelta(hours=1), "Asia/Seoul", attendee_ids=(b.id, c.id)), f"{tag}-meet")
    # 회의 녹음(글과 요약)
    s.recordings.upload(owner, meeting.id, 60, b"audio", "audio/mp4")
    a, b = s.cards.get(owner, a.id), s.cards.get(owner, b.id)
    s.cards.merge(owner, MergeRequest(a.id, a.version, b.id, b.version), f"{tag}-merge")
    s.scans.scan(owner, JPEG + tag.encode(), "image/jpeg")
    # 인맥 관리: 기본 분류·기본 설정, 명함에 분류 붙이기, 연락 기록, 사람별 설정
    view = s.relations.groups(owner)
    s.relations.set_card_groups(owner, c.id, [view.groups[0].id])
    s.relations.add_logs(owner, [LogEntry(str(uuid4()), c.id, T0.date(), Channel.CALL, Source.BUTTON)])
    s.relations.update_setting(owner, c.id, interval_days=30)
    # 명함 교환: 내 전자명함
    s.exchanges.save_my_card(owner, CardContent(name=f"교환-{tag}", company="가"))
    s.exchanges.set_photo(owner, _photo_png())  # 내 전자명함 사진(따로 저장하는 표)
    s.cards.set_photo(owner, c.id, _photo_png())  # 사용자가 직접 붙인 명함 사진


def _photo_png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (10, 120, 200)).save(buf, format="PNG")
    return buf.getvalue()


def _exchange(s: Stack, requester: str, owner: str) -> None:
    """requester가 owner에게 교환 요청을 보낸다. 둘 다 내 전자명함이 있어야 한다."""
    token = s.exchanges.my_card(owner).link_token
    s.exchanges.request_exchange(requester, token, ExchangeChannel.QR)


def _rows_per_owner_table(db: PostgresDatabase, owner: str) -> dict[str, int]:
    """사용자 칸(owner_id 또는 user_id)이 있는 모든 표에서 그 사용자의 줄 수. 표가 새로 생겨도 저절로 검사된다."""
    with db.connection() as conn:
        cols = conn.execute(
            "SELECT table_name, column_name FROM information_schema.columns "
            "WHERE table_schema = 'public' AND column_name IN ('owner_id', 'user_id') "
            # 삭제 계정 보관 표는 지운 뒤에 일부러 남기는 최소 기록이라 뺀다(따로 시험한다)
            "AND table_name <> 'deleted_accounts' ORDER BY table_name"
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
    u3, _ = stack.login("sub-3")
    _fill(stack, u1, "u1")
    _fill(stack, u2, "u2")
    stack.exchanges.save_my_card(u3, CardContent(name="셋째"))
    # 교환 요청: u1이 받은 요청, u1이 보낸 요청, u2가 u1과 상관없이 받은 요청
    _exchange(stack, u2, u1)
    _exchange(stack, u1, u3)  # u2에게 보내면 서로 요청이라 바로 교환된다
    _exchange(stack, u3, u2)
    # u3이 u1의 요청을 승인해 u1의 공개 사진 복사본이 u3의 명함에 들어간다(보낸 사람 u1)
    to_u3 = next(r for r in stack.exchanges.outgoing(u1) if r.owner_id == u3)
    copy_card = stack.exchanges.approve(u3, to_u3.id).card_id
    assert stack.cards.photo(u3, copy_card).source_user_id == u1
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
    assert stack.recordings._repo.ids_for_owner(u1) == []  # noqa: SLF001
    assert not any(k[0] == u1 for k in getattr(stack.usage_repo, "counts", {}))
    if stack.db is not None:
        after = _rows_per_owner_table(stack.db, u1)
        assert all(n == 0 for n in after.values()), after
    # 다른 사용자는 그대로다
    assert stack.accounts.authenticate(token2) == UUID(u2)
    assert len(stack.cards.list_mine(u2)) == 2  # 합쳐서 두 장
    assert len(stack.meetings.list_mine(u2)) == 1
    # 교환: u1의 전자명함과 u1이 보내거나 받은 요청은 사라지고, u2가 u3에게 받은 요청은 남는다
    assert stack.exchanges.my_card(u1) is None
    assert stack.exchanges._exchanges.get_photo(u1) is None  # noqa: SLF001  사진도 함께 지워졌다
    assert stack.exchanges._exchanges.get_photo(u2) is not None  # noqa: SLF001
    assert stack.exchanges.outgoing(u1) == [] and stack.exchanges.incoming(u1) == []
    assert [r.requester_id for r in stack.exchanges.incoming(u2)] == [u3]
    # 다른 사람이 u1에게서 교환으로 받은 사진 복사본도 지워진다(명함 자체는 u3의 것이라 남는다)
    assert stack.cards.photo_id(u3, copy_card) is None
    assert stack.cards.get(u3, copy_card).fields.name == "교환-u1"
    # u2가 직접 붙인 사진은 그대로다
    assert len(stack.cards.photo_ids(u2)) == 1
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


def test_delete_does_not_deadlock_with_foreign_key_check(pg_database: PostgresDatabase, tmp_path: Path):  # noqa: F811
    """합치기처럼 명함을 잠근 뒤 사용자 줄에 외래 키 확인 잠금(KEY SHARE)을 거는 작업과 계정 삭제가 겹쳐도 교착이 없다.

    다른 연결 하나로 "명함 잠금 → 사용자 줄 KEY SHARE"를 흉내 내고, 그 사이에 삭제가 사용자 줄을 잠근 뒤 명함을 기다리게 한다.
    """
    s = _build(pg_database, tmp_path)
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


# --- 유예 기간, 되살리기, 삭제 계정 보관 기록 ---


def _archived_rows(stack: Stack) -> list[dict]:
    """보관 기록을 칸 이름 → 값 사전으로. PostgreSQL은 표의 모든 칸을 읽는다."""
    if stack.db is None:
        return [vars(r) | {} for r in stack.accounts._accounts.archived]  # type: ignore[attr-defined]
    with stack.db.connection() as conn:
        return conn.execute("SELECT * FROM deleted_accounts ORDER BY id").fetchall()


def test_request_deletion_keeps_data_and_blocks_access_until_grace_ends(stack: Stack):
    u1, token = stack.login("sub-1")
    stack.cards.register(u1, CardFields(name="김민수"))
    delete_after = stack.accounts.request_deletion(UUID(u1))
    assert delete_after - T0 >= timedelta(days=30)

    # 토큰은 바로 끊기고, 새 로그인도 되살리기를 고르지 않으면 막힌다
    with pytest.raises(Unauthenticated):
        stack.accounts.authenticate(token)
    with pytest.raises(AccountDeletionPending) as pending:
        stack.login("sub-1")
    assert pending.value.delete_after == delete_after
    # 다시 요청해도 지워질 시각은 처음 요청 기준이다
    assert stack.accounts.request_deletion(UUID(u1)) == delete_after

    # 30일이 되기 전에는 정리 작업이 지우지 않는다
    stack.shift[0] = timedelta(days=29)
    assert stack.accounts.purge_due_deletions() == 0
    assert len(stack.cards.list_mine(u1)) == 1
    assert _archived_rows(stack) == []

    # 30일이 지나면 지운다
    stack.shift[0] = timedelta(days=31)
    assert stack.accounts.purge_due_deletions() == 1
    assert stack.cards.list_mine(u1) == []
    assert stack.accounts.purge_due_deletions() == 0


def test_restore_during_grace_brings_back_same_account_and_data(stack: Stack):
    u1, _ = stack.login("sub-1")
    stack.cards.register(u1, CardFields(name="김민수"))
    stack.accounts.request_deletion(UUID(u1))
    stack.shift[0] = timedelta(days=10)

    again, token = stack.restore("sub-1")

    assert again == u1
    assert stack.accounts.authenticate(token) == UUID(u1)
    assert len(stack.cards.list_mine(u1)) == 1
    # 되살린 계정은 30일이 지나도 지우지 않는다
    stack.shift[0] = timedelta(days=40)
    assert stack.accounts.purge_due_deletions() == 0
    assert len(stack.cards.list_mine(u1)) == 1


def test_restore_flag_on_normal_account_is_plain_login(stack: Stack):
    u1, _ = stack.login("sub-1")
    again, _ = stack.restore("sub-1")
    assert again == u1


def test_final_deletion_leaves_minimal_archive_without_raw_subject(stack: Stack):
    u1, _ = stack.login("sub-secret-123")
    stack.scans.scan(u1, JPEG + b"a", "image/jpeg")
    stack.accounts.request_deletion(UUID(u1))
    stack.shift[0] = timedelta(days=30, minutes=1)  # 같은 달(12월 31일)에 완전 삭제
    stack.accounts.purge_due_deletions()

    rows = _archived_rows(stack)
    assert len(rows) == 1
    row = rows[0]
    assert str(row["user_id"]) == u1
    assert row["identity_fingerprint"] is not None and len(bytes(row["identity_fingerprint"])) == 32
    assert row["deletion_requested_at"] is not None and row["deleted_at"] > row["deletion_requested_at"]
    assert row["scan_month_count"] == 1
    # 구글 사용자 번호, 이름, 이메일 원문은 어느 칸에도 없다
    for value in row.values():
        text = bytes(value).decode("latin-1") if isinstance(value, (bytes, memoryview)) else str(value)
        assert "sub-secret-123" not in text
        assert "example.com" not in text


def test_archives_older_than_one_year_are_purged(stack: Stack):
    u1, _ = stack.login("sub-1")
    stack.accounts.request_deletion(UUID(u1))
    stack.shift[0] = timedelta(days=31)
    stack.accounts.purge_due_deletions()
    assert len(_archived_rows(stack)) == 1

    stack.shift[0] = timedelta(days=31 + 364)
    assert stack.accounts.purge_old_archives() == 0
    stack.shift[0] = timedelta(days=31 + 366)
    assert stack.accounts.purge_old_archives() == 1
    assert _archived_rows(stack) == []


def test_resignup_in_same_month_inherits_monthly_scan_count(stack: Stack):
    """12월 1일에 두 번 인식하고 삭제 요청 → 12월 31일에 완전 삭제 → 같은 날 다시 가입하면 12월 횟수 2를 이어받는다."""
    u1, _ = stack.login("sub-1")
    stack.scans.scan(u1, JPEG + b"a", "image/jpeg")
    stack.scans.scan(u1, JPEG + b"b", "image/jpeg")
    stack.accounts.request_deletion(UUID(u1))
    stack.shift[0] = timedelta(days=30, minutes=1)  # 한국 시간 12월 31일 오후
    assert stack.accounts.purge_due_deletions() == 1

    again, _ = stack.login("sub-1")

    assert again != u1
    month_start, count = stack.usage.month_snapshot(again)
    assert month_start.month == 12 and count == 2


def test_resignup_in_next_month_does_not_inherit(stack: Stack):
    u1, _ = stack.login("sub-1")
    stack.scans.scan(u1, JPEG + b"a", "image/jpeg")
    stack.accounts.request_deletion(UUID(u1))
    stack.shift[0] = timedelta(days=30, minutes=1)
    stack.accounts.purge_due_deletions()
    stack.shift[0] = timedelta(days=31, minutes=1)  # 한국 시간 1월 1일

    again, _ = stack.login("sub-1")

    month_start, count = stack.usage.month_snapshot(again)
    assert month_start.month == 1 and count == 0


def test_other_google_account_does_not_inherit(stack: Stack):
    u1, _ = stack.login("sub-1")
    stack.scans.scan(u1, JPEG + b"a", "image/jpeg")
    stack.accounts.request_deletion(UUID(u1))
    stack.shift[0] = timedelta(days=30, minutes=1)
    stack.accounts.purge_due_deletions()

    other, _ = stack.login("sub-2")

    assert stack.usage.month_snapshot(other)[1] == 0


def test_purge_continues_when_one_account_fails(stack: Stack):
    u1, _ = stack.login("sub-1")
    u2, _ = stack.login("sub-2")
    stack.cards.register(u2, CardFields(name="이영희"))
    stack.accounts.request_deletion(UUID(u1))
    stack.accounts.request_deletion(UUID(u2))

    def broken(owner: str) -> None:
        if owner == u1:
            raise RuntimeError("일부러 낸 오류")

    stack.accounts._erasers = (broken, *stack.accounts._erasers)  # type: ignore[attr-defined]
    stack.shift[0] = timedelta(days=31)

    assert stack.accounts.purge_due_deletions() == 1
    assert stack.cards.list_mine(u2) == []
    # 실패한 계정은 남아 있어 다음 주기에 다시 지운다
    assert stack.accounts._accounts.get_user(UUID(u1)) is not None  # type: ignore[attr-defined]


def _wait_for_lock_waiter(conn: psycopg.Connection) -> int:
    for _ in range(500):
        waiting = conn.execute(
            "SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock' AND pid <> pg_backend_pid()"
        ).fetchone()[0]
        if waiting:
            return waiting
        time.sleep(0.01)
    return 0


def test_login_racing_deletion_request_gets_no_token(pg_database: PostgresDatabase, tmp_path: Path):  # noqa: F811
    """삭제 요청이 사용자 줄을 잠근 사이 들어온 로그인은 기다렸다가, 요청이 끝난 상태를 보고 403을 받는다.

    잠그지 않으면 로그인이 "정상"을 읽은 뒤 삭제 요청이 토큰을 모두 지운 다음에 새 토큰을 넣어, 되살린 뒤 그 토큰이 살아난다.
    """
    s = _build(pg_database, tmp_path)
    u1, _ = s.login("sub-race")
    outcome: list[object] = []

    def login() -> None:
        try:
            outcome.append(s.login("sub-race"))
        except BaseException as e:  # noqa: BLE001
            outcome.append(e)

    with psycopg.connect(_test_database_url()) as other:
        other.execute("SET lock_timeout = '5s'")
        # 삭제 요청 흉내: 사용자 줄 잠금 → 요청 시각 적기 → 토큰 모두 지우기(아직 커밋 전)
        other.execute("SELECT 1 FROM users WHERE id = %s FOR NO KEY UPDATE", (u1,))
        other.execute("UPDATE users SET deletion_requested_at = %s WHERE id = %s", (T0, u1))
        other.execute("DELETE FROM login_sessions WHERE user_id = %s", (u1,))
        worker = threading.Thread(target=login)
        worker.start()
        assert _wait_for_lock_waiter(other), "로그인이 사용자 줄 잠금을 기다리지 않았다"
        other.commit()
        worker.join(10)
    assert not worker.is_alive()
    assert len(outcome) == 1 and isinstance(outcome[0], AccountDeletionPending)
    with pg_database.connection() as conn:
        assert conn.execute("SELECT count(*) AS n FROM login_sessions WHERE user_id = %s", (u1,)).fetchone()["n"] == 0


def test_restore_racing_final_deletion_signs_up_fresh_instead_of_failing(pg_database: PostgresDatabase, tmp_path: Path):  # noqa: F811
    """정리 작업이 계정을 지우는 중에 되살리기 로그인이 겹치면, 지운 뒤를 보고 빈 새 계정으로 가입한다(500이 아니다)."""
    s = _build(pg_database, tmp_path)
    u1, _ = s.login("sub-race2")
    s.accounts.request_deletion(UUID(u1))
    outcome: list[object] = []

    def restore() -> None:
        try:
            outcome.append(s.restore("sub-race2"))
        except BaseException as e:  # noqa: BLE001
            outcome.append(e)

    with psycopg.connect(_test_database_url()) as other:
        other.execute("SET lock_timeout = '5s'")
        # 정리 작업 흉내: 사용자 줄 잠금 → 사용자와 로그인 수단 지우기(아직 커밋 전)
        other.execute("SELECT 1 FROM users WHERE id = %s FOR NO KEY UPDATE", (u1,))
        other.execute("DELETE FROM login_identities WHERE user_id = %s", (u1,))
        other.execute("DELETE FROM users WHERE id = %s", (u1,))
        worker = threading.Thread(target=restore)
        worker.start()
        assert _wait_for_lock_waiter(other), "되살리기가 사용자 줄 잠금을 기다리지 않았다"
        other.commit()
        worker.join(10)
    assert not worker.is_alive()
    assert len(outcome) == 1 and isinstance(outcome[0], tuple), outcome
    new_id, token = outcome[0]
    assert new_id != u1
    assert s.accounts.authenticate(token) == UUID(new_id)


def test_failing_accounts_do_not_block_later_ones_beyond_batch(stack: Stack, monkeypatch: pytest.MonkeyPatch):
    """한 번에 가져오는 수(묶음)보다 실패한 계정이 많아도, 뒤 계정은 같은 정리에서 지운다."""
    import namecard_server.accounts.application as app_module

    monkeypatch.setattr(app_module, "PURGE_BATCH", 1)
    u1, _ = stack.login("sub-1")
    u2, _ = stack.login("sub-2")
    stack.accounts.request_deletion(UUID(u1))  # 먼저 요청 → 묶음 맨 앞
    stack.accounts.request_deletion(UUID(u2))

    def broken(owner: str) -> None:
        if owner == u1:
            raise RuntimeError("일부러 낸 오류")

    stack.accounts._erasers = (broken, *stack.accounts._erasers)  # type: ignore[attr-defined]
    stack.shift[0] = timedelta(days=31)

    assert stack.accounts.purge_due_deletions() == 1
    assert stack.accounts._accounts.get_user(UUID(u2)) is None  # type: ignore[attr-defined]
    assert stack.accounts._accounts.get_user(UUID(u1)) is not None  # type: ignore[attr-defined]
