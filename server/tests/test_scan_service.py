"""촬영 인식 흐름과 사용량 한도. 가짜 인식기로 돌린다(실제 Claude API를 부르지 않음).

저장소는 메모리와 PostgreSQL(시험 DB) 두 가지로 같은 테스트를 돌린다.
"""

import os
import threading
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest

from namecard_server.cards.application import ScanService
from namecard_server.cards.domain import (
    CardFields,
    ModelPrice,
    RecognitionOutcome,
    ScanFailed,
    ScanImageInvalid,
    ScanInProgress,
    ScanReading,
    ScanRecord,
    ScanStatus,
    ScanUnavailable,
    TokenUsage,
)
from namecard_server.cards.infra.scan_store import InMemoryScanRepository, PostgresScanRepository
from namecard_server.shared.config import Settings
from namecard_server.shared.db import PostgresDatabase
from namecard_server.shared.migrate import apply_migrations
from namecard_server.usage.application import UsageService
from namecard_server.usage.domain import BudgetExhausted, LimitExceeded, LimitScope, Limits, UsageKind
from namecard_server.usage.infra.memory import InMemoryUsageRepository
from namecard_server.usage.infra.postgres import PostgresUsageRepository

U1 = "00000000-0000-4000-8000-000000000001"
U2 = "00000000-0000-4000-8000-000000000002"
T0 = datetime(2026, 11, 28, 3, 0, tzinfo=UTC)  # 한국 시간 11월 28일 12:00
JPEG = b"\xff\xd8\xff\xe0 fake jpeg A"
READING = ScanReading(CardFields(name="김민수", company="한빛물산", phones=("010-0345-6789",)), "11/20 코엑스", "")
USAGE = TokenUsage(input_tokens=859, cache_read_tokens=686, output_tokens=173)  # 180마이크로달러


@dataclass
class FakeRecognizer:
    outcome: RecognitionOutcome = field(default_factory=lambda: RecognitionOutcome(ScanStatus.DONE, READING, USAGE))
    model: str = "claude-haiku-5-5"
    price: ModelPrice = field(default_factory=lambda: ModelPrice(0.10, 0.50))
    calls: int = 0
    gate: threading.Event | None = None  # 주면 recognize가 이것을 기다린다(동시 요청 시험)

    def max_cost_micro_usd(self) -> int:
        return 800

    def prepare(self, image: bytes, media_type: str) -> tuple[bytes, str]:
        if image.startswith(b"broken"):
            raise ScanImageInvalid("unsupported_image", "사진을 읽을 수 없습니다")
        return image, media_type

    def recognize(self, image: bytes, media_type: str) -> RecognitionOutcome:
        self.calls += 1
        if self.gate is not None:
            self.gate.wait(5)
        return self.outcome


class Clock:
    def __init__(self, now: datetime = T0):
        self.now = now

    def __call__(self) -> datetime:
        return self.now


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
    if not actual.endswith("_test"):
        raise RuntimeError(f"시험용이 아닌 데이터베이스({actual})에 접속했습니다")
    apply_migrations(url)
    db = PostgresDatabase(url, min_size=1, max_size=10)
    db.open()
    yield db
    db.close()


@dataclass
class Store:
    usage_repo: Any
    scans: Any
    transaction: Any

    def usage(self, clock: Clock, per_day: int = 3, per_month: int = 10, budget: int = 10_000) -> UsageService:
        return UsageService(
            self.usage_repo, {UsageKind.SCAN: Limits(per_day, per_month)}, budget, clock=clock,
            transaction=self.transaction,
        )


@pytest.fixture(params=["memory", "postgres"])
def store(request: pytest.FixtureRequest) -> Store:
    if request.param == "memory":
        return Store(InMemoryUsageRepository(), InMemoryScanRepository(), nullcontext)
    db: PostgresDatabase = request.getfixturevalue("pg_db")
    with db.connection() as conn:
        conn.execute("TRUNCATE card_scans, usage_counters, daily_budget")
        for user_id in (U1, U2):
            conn.execute("INSERT INTO users (id, display_name) VALUES (%s, '시험') ON CONFLICT (id) DO NOTHING", (user_id,))
    return Store(PostgresUsageRepository(db), PostgresScanRepository(db), db.transaction)


def service(store: Store, recognizer: FakeRecognizer | None, clock: Clock, **limits: int) -> ScanService:
    return ScanService(recognizer, store.scans, store.usage(clock, **limits), clock=clock)


# --- 촬영 인식 흐름 ---


def test_scan_returns_reading_and_records_cost(store):
    clock = Clock()
    rec = FakeRecognizer()
    result = service(store, rec, clock).scan(U1, JPEG, "image/jpeg")
    assert result.reading == READING
    assert result.reused is False
    saved = store.scans.get(result.scan_id)
    assert saved.status == ScanStatus.DONE
    assert saved.usage == USAGE
    assert saved.cost_micro_usd == 180
    assert saved.reading == READING
    assert saved.finished_at == T0


def test_same_photo_again_reuses_result_without_calling_ai_or_counting(store):
    clock = Clock()
    rec = FakeRecognizer()
    svc = service(store, rec, clock, per_day=1)
    first = svc.scan(U1, JPEG, "image/jpeg")
    clock.now = T0 + timedelta(minutes=30)
    again = svc.scan(U1, JPEG, "image/jpeg")  # 하루 한도가 1인데도 통과: 다시 보낸 것은 세지 않는다
    assert (again.scan_id, again.reading, again.reused) == (first.scan_id, READING, True)
    assert rec.calls == 1


def test_reuse_window_ends_after_an_hour(store):
    clock = Clock()
    rec = FakeRecognizer()
    svc = service(store, rec, clock)
    svc.scan(U1, JPEG, "image/jpeg")
    clock.now = T0 + timedelta(hours=1, seconds=1)
    assert svc.scan(U1, JPEG, "image/jpeg").reused is False
    assert rec.calls == 2


def test_other_users_same_photo_is_not_reused(store):
    clock = Clock()
    rec = FakeRecognizer()
    svc = service(store, rec, clock)
    svc.scan(U1, JPEG, "image/jpeg")
    assert svc.scan(U2, JPEG, "image/jpeg").reused is False
    assert rec.calls == 2


def test_daily_limit_blocks_before_calling_ai(store):
    clock = Clock()
    rec = FakeRecognizer()
    svc = service(store, rec, clock, per_day=2)
    svc.scan(U1, JPEG + b"1", "image/jpeg")
    svc.scan(U1, JPEG + b"2", "image/jpeg")
    with pytest.raises(LimitExceeded) as caught:
        svc.scan(U1, JPEG + b"3", "image/jpeg")
    assert caught.value.scope == LimitScope.DAY
    assert caught.value.retry_on == date(2026, 11, 29)
    assert rec.calls == 2
    clock.now = T0 + timedelta(days=1)  # 다음 날(한국 시간)에는 다시 된다
    svc.scan(U1, JPEG + b"3", "image/jpeg")
    assert rec.calls == 3


def test_monthly_limit(store):
    clock = Clock()
    svc = service(store, FakeRecognizer(), clock, per_day=5, per_month=2)
    svc.scan(U1, JPEG + b"1", "image/jpeg")
    clock.now = T0 + timedelta(days=1)
    svc.scan(U1, JPEG + b"2", "image/jpeg")
    clock.now = T0 + timedelta(days=2)
    with pytest.raises(LimitExceeded) as caught:
        svc.scan(U1, JPEG + b"3", "image/jpeg")
    assert caught.value.scope == LimitScope.MONTH
    assert caught.value.retry_on == date(2026, 12, 1)


def test_budget_exhausted_blocks_and_does_not_use_user_count(store):
    clock = Clock()
    rec = FakeRecognizer()
    # 예약은 최대 비용 800. 첫 호출 뒤 실제 180만 남아 예산 1000에서 두 번째 예약(180+800=980)은 통과,
    # 세 번째(360+800)는 넘는다
    svc = service(store, rec, clock, per_day=5, budget=1000)
    svc.scan(U1, JPEG + b"1", "image/jpeg")
    svc.scan(U1, JPEG + b"2", "image/jpeg")
    with pytest.raises(BudgetExhausted):
        svc.scan(U1, JPEG + b"3", "image/jpeg")
    assert rec.calls == 2
    clock.now = T0 + timedelta(days=1)  # 다음 날 예산은 새로 시작한다
    svc.scan(U1, JPEG + b"3", "image/jpeg")


def test_budget_failure_rolls_back_user_count(store):
    clock = Clock()
    usage = store.usage(clock, per_day=1, budget=100)  # 최대 비용 800 > 예산 100
    with pytest.raises(BudgetExhausted):
        usage.reserve(U1, UsageKind.SCAN, 800)
    # 하루 한도 1을 쓰지 않았으므로 예산이 맞는 작은 호출은 통과한다
    usage.reserve(U1, UsageKind.SCAN, 50)


def test_refused_is_recorded_and_raised(store):
    clock = Clock()
    rec = FakeRecognizer(RecognitionOutcome(ScanStatus.REFUSED, usage=TokenUsage(500, 10), error_code="refusal"))
    svc = service(store, rec, clock)
    with pytest.raises(ScanFailed) as caught:
        svc.scan(U1, JPEG, "image/jpeg")
    assert caught.value.status == ScanStatus.REFUSED


def test_connection_failure_refunds_user_count_but_charges_budget_at_max(store):
    clock = Clock()
    rec = FakeRecognizer(RecognitionOutcome(ScanStatus.FAILED, error_code="connection", refund_count=True))
    scan_id = "00000000-0000-4000-8000-0000000000cc"
    svc = ScanService(rec, store.scans, store.usage(clock, per_day=1), clock=clock, new_id=lambda: scan_id)
    with pytest.raises(ScanFailed):
        svc.scan(U1, JPEG, "image/jpeg")
    # 요청이 닿았는지 모르므로 운영 예산은 최대 비용으로 정산한다
    assert store.scans.get(scan_id).cost_micro_usd == 800
    rec.outcome = RecognitionOutcome(ScanStatus.DONE, READING, USAGE)
    svc = service(store, rec, clock, per_day=1)
    assert svc.scan(U1, JPEG, "image/jpeg").reading == READING  # 한도 1을 돌려받아 다시 된다


def test_api_error_response_costs_nothing_and_refunds(store):
    clock = Clock()
    rec = FakeRecognizer(
        RecognitionOutcome(ScanStatus.FAILED, error_code="api_529", may_be_billed=False, refund_count=True)
    )
    scan_id = "00000000-0000-4000-8000-0000000000dd"
    svc = ScanService(rec, store.scans, store.usage(clock, per_day=1), clock=clock, new_id=lambda: scan_id)
    with pytest.raises(ScanFailed):
        svc.scan(U1, JPEG, "image/jpeg")
    assert store.scans.get(scan_id).cost_micro_usd == 0


class _MissFirstLookup:
    """첫 번째 재사용 찾기만 놓치는 저장소. 찾아본 뒤 기록을 시작하기 전에 다른 요청이 끝난 상황을 만든다."""

    def __init__(self, inner):
        self._inner = inner
        self._missed = False

    def find_reusable(self, *args, **kwargs):
        if not self._missed:
            self._missed = True
            return None
        return self._inner.find_reusable(*args, **kwargs)

    def __getattr__(self, name):
        return getattr(self._inner, name)


def test_result_finished_just_before_start_is_reused(store):
    clock = Clock()
    rec = FakeRecognizer()
    first = service(store, rec, clock, per_day=1).scan(U1, JPEG, "image/jpeg")
    racing = ScanService(rec, _MissFirstLookup(store.scans), store.usage(clock, per_day=1), clock=clock)
    again = racing.scan(U1, JPEG, "image/jpeg")  # 하루 한도 1인데도 통과: 한도를 쓰지 않는다
    assert (again.scan_id, again.reused) == (first.scan_id, True)
    assert rec.calls == 1


class _BrokenSettle:
    def __init__(self, inner):
        self._inner = inner

    def reserve(self, *args, **kwargs):
        return self._inner.reserve(*args, **kwargs)

    def settle(self, *args, **kwargs):
        raise RuntimeError("DB 끊김")


def test_record_is_closed_even_if_settle_fails(store):
    clock = Clock()
    scan_id = "00000000-0000-4000-8000-0000000000ee"
    svc = ScanService(FakeRecognizer(), store.scans, _BrokenSettle(store.usage(clock)), clock=clock, new_id=lambda: scan_id)
    with pytest.raises(RuntimeError):
        svc.scan(U1, JPEG, "image/jpeg")
    assert store.scans.get(scan_id).status == ScanStatus.DONE  # 처리 중으로 남아 같은 사진을 막지 않는다


def test_unknown_cost_is_settled_at_max_cost(store):
    clock = Clock()
    rec = FakeRecognizer(RecognitionOutcome(ScanStatus.FAILED, error_code="timeout"))
    scan_id = "00000000-0000-4000-8000-0000000000bb"
    svc = ScanService(rec, store.scans, store.usage(clock), clock=clock, new_id=lambda: scan_id)
    with pytest.raises(ScanFailed):
        svc.scan(U1, JPEG, "image/jpeg")
    record = store.scans.get(scan_id)
    assert (record.status, record.cost_micro_usd, record.error_code) == (ScanStatus.FAILED, 800, "timeout")


def test_broken_photo_is_rejected_before_counting(store):
    clock = Clock()
    rec = FakeRecognizer()
    svc = service(store, rec, clock, per_day=1)
    with pytest.raises(ScanImageInvalid):
        svc.scan(U1, b"broken image", "image/jpeg")
    svc.scan(U1, JPEG, "image/jpeg")  # 한도 1이 그대로 남아 있다
    assert rec.calls == 1


def test_unavailable_without_recognizer(store):
    with pytest.raises(ScanUnavailable):
        service(store, None, Clock()).scan(U1, JPEG, "image/jpeg")


def test_same_photo_in_progress_is_not_sent_twice(store):
    clock = Clock()
    gate = threading.Event()
    rec = FakeRecognizer(gate=gate)
    svc = service(store, rec, clock)
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(svc.scan, U1, JPEG, "image/jpeg")
        for _ in range(100):  # 첫 요청이 AI를 부를 때까지 기다린다
            if rec.calls:
                break
            threading.Event().wait(0.02)
        with pytest.raises(ScanInProgress):
            svc.scan(U1, JPEG, "image/jpeg")
        gate.set()
        assert first.result(5).reading == READING
    assert rec.calls == 1


def test_stale_pending_record_does_not_block_forever(store):
    clock = Clock()
    store.scans.start(ScanRecord("00000000-0000-4000-8000-0000000000aa", U1, _sha(JPEG), "m", T0), T0)
    clock.now = T0 + timedelta(minutes=3)  # 처리 중 기록이 2분 넘게 남음 → 서버가 멈춘 것으로 본다
    assert service(store, FakeRecognizer(), clock).scan(U1, JPEG, "image/jpeg").reading == READING
    assert store.scans.get("00000000-0000-4000-8000-0000000000aa").status == ScanStatus.FAILED


def test_forget_readings_clears_old_results(store):
    clock = Clock()
    svc = service(store, FakeRecognizer(), clock)
    result = svc.scan(U1, JPEG, "image/jpeg")
    assert store.scans.forget_readings(T0 + timedelta(hours=2)) == 1
    assert store.scans.get(result.scan_id).reading is None
    assert store.scans.get(result.scan_id).cost_micro_usd == 180  # 비용 기록은 남는다


def test_purge_old_readings_keeps_recent_results(store):
    clock = Clock()
    svc = service(store, FakeRecognizer(), clock)
    old = svc.scan(U1, JPEG + b"old", "image/jpeg")
    clock.now = T0 + timedelta(minutes=50)
    recent = svc.scan(U1, JPEG + b"new", "image/jpeg")
    clock.now = T0 + timedelta(hours=1, minutes=1)
    assert svc.purge_old_readings() == 1
    assert store.scans.get(old.scan_id).reading is None
    assert store.scans.get(recent.scan_id).reading == READING


def _sha(data: bytes) -> str:
    import hashlib

    return hashlib.sha256(data).hexdigest()
