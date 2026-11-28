"""회의 녹음 요약 테스트: 올리기 → 글로 바꾸기 → 녹음 파일 지우기 → 요약, 실패와 다시 하기, 분 한도,
회의·계정 삭제 연동, 서버 재시작 복구, 남은 파일 정리, 주소와 오류 형식. 실제 모델 대신 가짜 부품을 쓴다.
메모리와 PostgreSQL 저장소를 같은 시험으로 돌린다.
"""

import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from test_repository_contract import U1, U2, _empty_pg_store, pg_database  # noqa: F401

from namecard_server.cards.application import CardService
from namecard_server.cards.infra.memory import InMemoryCardRepository, InMemoryProcessedRequests
from namecard_server.main import create_app
from namecard_server.meetings.application import MeetingService
from namecard_server.meetings.domain import MeetingDraft
from namecard_server.meetings.infra.memory import InMemoryMeetingRepository, InMemoryMeetingRequests
from namecard_server.meetings.infra.postgres import PostgresMeetingRepository, PostgresMeetingRequests
from namecard_server.recordings.application import (
    INTERRUPTED,
    NO_SPEECH,
    SUMMARY_BUDGET,
    SUMMARY_FAILED,
    SUMMARY_LIMIT,
    TRANSCRIBE_FAILED,
    RecordingService,
)
from namecard_server.recordings.domain import (
    NothingToSummarize,
    RecordingInProgress,
    RecordingInvalid,
    RecordingMeetingNotFound,
    RecordingNotFound,
    RecordingStatus,
    RecordingUnavailable,
    Transcript,
    billed_minutes,
    split_for_summary,
)
from namecard_server.recordings.infra.files import LocalAudioStore
from namecard_server.recordings.infra.jobs import ThreadJobRunner
from namecard_server.recordings.infra.memory import InMemoryRecordingRepository, InlineJobRunner
from namecard_server.recordings.infra.postgres import PostgresRecordingRepository
from namecard_server.recordings.infra.settings import RecordingSettings
from namecard_server.shared.config import Settings
from namecard_server.shared.db import PostgresDatabase
from namecard_server.usage.application import UsageService
from namecard_server.usage.domain import Limits, LimitExceeded, UsageKind
from namecard_server.usage.infra.memory import InMemoryUsageRepository
from namecard_server.usage.infra.postgres import PostgresUsageRepository

T0 = datetime(2026, 12, 1, 5, 0, tzinfo=UTC)
SUMMARY_CHUNK_CHARS = 6000
M4A = "audio/mp4"


# --- 가짜 부품 ---


@dataclass
class FakeSpeech:
    text: str = "오늘 회의를 시작하겠습니다.\n다음 주 화요일까지 견적서를 보내기로 했습니다."
    duration: float = 95.0
    fail: bool = False
    seen: list[bytes] = field(default_factory=list)

    def transcribe(self, audio: Path) -> Transcript:
        self.seen.append(audio.read_bytes())
        if self.fail:
            raise RuntimeError("모델 오류")
        return Transcript(self.text, self.duration)


@dataclass
class FakeSummarizer:
    chunk_chars: int = SUMMARY_CHUNK_CHARS
    fail: bool = False
    cost: int = 0  # 호출 한 번의 최대 비용(마이크로달러)
    calls: list[tuple[str, str]] = field(default_factory=list)

    def max_cost_micro_usd(self, chars: int) -> int:
        return self.cost

    def summarize(self, transcript: str, title: str) -> str:
        self.calls.append(("summarize", transcript))
        if self.fail:
            raise RuntimeError("요약 실패")
        return f"## 핵심 결정\n- {title}: {len(transcript)}자"

    def merge(self, notes: list[str], title: str) -> str:
        self.calls.append(("merge", "\n".join(notes)))
        if self.fail:
            raise RuntimeError("요약 실패")
        return f"합친 요약 {len(notes)}개"


class HeldRunner:
    """맡긴 작업을 모아 두었다가 시험이 원할 때 돌린다."""

    def __init__(self) -> None:
        self.jobs: list[Callable[[], None]] = []

    def submit(self, job: Callable[[], None]) -> None:
        self.jobs.append(job)

    def run_all(self) -> None:
        while self.jobs:
            self.jobs.pop(0)()


@dataclass
class Env:
    service: RecordingService
    meetings: MeetingService
    cards: CardService
    usage: UsageService
    speech: FakeSpeech
    summarizer: FakeSummarizer
    store: LocalAudioStore
    store_dir: Path
    runner: Any
    now: list[datetime]

    def meeting(self, owner: str = U1, title: str = "견적 회의") -> str:
        start = T0 + timedelta(days=1)
        return self.meetings.create(owner, MeetingDraft(title, start, start + timedelta(hours=1), "Asia/Seoul")).id

    def files(self) -> list[str]:
        return sorted(p.name for p in self.store_dir.iterdir()) if self.store_dir.is_dir() else []


def build(
    db: PostgresDatabase | None,
    tmp_path: Path,
    *,
    runner: Any = None,
    speech: FakeSpeech | None = None,
    summarizer: FakeSummarizer | None = None,
    no_summarizer: bool = False,
    limits: Limits = Limits(240, 600),
    summary_limits: Limits = Limits(20, 200),
    budget_micro_usd: int = 0,
) -> Env:
    now = [T0]
    clock = lambda: now[0]  # noqa: E731
    if db is None:
        tx: Any = None
        cards = CardService(InMemoryCardRepository(), InMemoryProcessedRequests(), clock=clock)
        meetings = MeetingService(InMemoryMeetingRepository(), InMemoryMeetingRequests(), cards, clock=clock)
        usage_repo: Any = InMemoryUsageRepository()
        repo: Any = InMemoryRecordingRepository()
    else:
        store_pg = _empty_pg_store(db)
        with db.connection() as conn:
            conn.execute("TRUNCATE usage_counters, daily_budget")
        tx = db.transaction
        cards = CardService(store_pg.cards, store_pg.processed, clock=clock, transaction=tx)
        meetings = MeetingService(
            PostgresMeetingRepository(db), PostgresMeetingRequests(db), cards, clock=clock, transaction=tx
        )
        usage_repo = PostgresUsageRepository(db)
        repo = PostgresRecordingRepository(db)
    usage_kwargs = {"clock": clock} if tx is None else {"clock": clock, "transaction": tx}
    usage = UsageService(
        usage_repo, {UsageKind.SPEECH: limits, UsageKind.SUMMARY: summary_limits}, budget_micro_usd, **usage_kwargs
    )
    speech = speech or FakeSpeech()
    summarizer = summarizer or FakeSummarizer()
    store_dir = tmp_path / "recordings"
    store = LocalAudioStore(store_dir)
    runner = runner if runner is not None else InlineJobRunner()
    service = RecordingService(
        repo, store, meetings, usage, runner, speech, None if no_summarizer else summarizer, clock=clock
    )
    meetings.add_delete_listener(service.forget_meeting)
    return Env(service, meetings, cards, usage, speech, summarizer, store, store_dir, runner, now)


@pytest.fixture(params=["memory", "postgres"])
def env_factory(request: pytest.FixtureRequest, tmp_path: Path) -> Callable[..., Env]:
    db = request.getfixturevalue("pg_database") if request.param == "postgres" else None
    return lambda **kw: build(db, tmp_path, **kw)


@pytest.fixture
def env(env_factory: Callable[..., Env]) -> Env:
    return env_factory()


# --- 도메인 규칙 ---


def test_billed_minutes_rounds_up():
    assert billed_minutes(1) == 1
    assert billed_minutes(60) == 1
    assert billed_minutes(61) == 2
    assert billed_minutes(3 * 60 * 60) == 180


def test_split_for_summary_keeps_lines_and_limit():
    assert split_for_summary("", 10) == []
    assert split_for_summary("짧은 글", 10) == ["짧은 글"]
    text = "\n".join(f"{i}번째 줄입니다" for i in range(100))
    parts = split_for_summary(text, 50)
    assert all(len(p) <= 50 for p in parts)
    assert "\n".join(parts).split("\n") == text.split("\n")  # 잃거나 겹치는 줄이 없다
    long_line = "가" * 120
    assert split_for_summary(long_line, 50) == ["가" * 50, "가" * 50, "가" * 20]


# --- 흐름 ---


def test_upload_transcribes_deletes_file_and_summarizes(env: Env):
    meeting_id = env.meeting()
    started = env.service.upload(U1, meeting_id, 95, b"audio-bytes", M4A)
    assert started.status == RecordingStatus.TRANSCRIBING
    done = env.service.get_for_meeting(U1, meeting_id)
    assert done.status == RecordingStatus.DONE
    assert done.transcript == env.speech.text
    assert done.summary.startswith("## 핵심 결정\n- 견적 회의:")
    assert done.duration_seconds == 95
    assert env.speech.seen == [b"audio-bytes"]
    assert env.files() == []  # 글로 바꾼 뒤 녹음 파일은 지웠다
    # 녹음 분량 2분(95초)을 썼다
    with pytest.raises(LimitExceeded):
        env.usage.reserve(U1, UsageKind.SPEECH, 0, amount=599)
    env.usage.reserve(U1, UsageKind.SPEECH, 0, amount=238)


def test_state_while_processing_and_file_kept_until_transcribed(env_factory: Callable[..., Env]):
    env = env_factory(runner=HeldRunner())
    meeting_id = env.meeting()
    env.service.upload(U1, meeting_id, 30, b"abc", M4A)
    assert env.service.get_for_meeting(U1, meeting_id).status == RecordingStatus.TRANSCRIBING
    assert len(env.files()) == 1
    # 처리 중에는 다시 올릴 수 없다(분량도 잡지 않는다)
    with pytest.raises(RecordingInProgress):
        env.service.upload(U1, meeting_id, 30, b"abc", M4A)
    assert env.files() and len(env.files()) == 1
    env.runner.run_all()
    assert env.service.get_for_meeting(U1, meeting_id).status == RecordingStatus.DONE
    assert env.files() == []
    # 끝난 뒤에는 새 녹음으로 바꿀 수 있다
    env.speech.text = "새 녹음"
    env.service.upload(U1, meeting_id, 30, b"new", M4A)
    env.runner.run_all()
    again = env.service.get_for_meeting(U1, meeting_id)
    assert again.transcript == "새 녹음" and again.status == RecordingStatus.DONE


def test_transcription_failure_refunds_minutes_and_deletes_file(env_factory: Callable[..., Env]):
    env = env_factory(speech=FakeSpeech(fail=True), limits=Limits(240, 3))
    meeting_id = env.meeting()
    env.service.upload(U1, meeting_id, 170, b"abc", M4A)  # 3분
    failed = env.service.get_for_meeting(U1, meeting_id)
    assert failed.status == RecordingStatus.FAILED and failed.error == TRANSCRIBE_FAILED
    assert env.files() == []
    env.usage.reserve(U1, UsageKind.SPEECH, 0, amount=3)  # 돌려받았다


def test_no_speech_is_failure_without_summary(env_factory: Callable[..., Env]):
    env = env_factory(speech=FakeSpeech(text="  "))
    meeting_id = env.meeting()
    env.service.upload(U1, meeting_id, 10, b"abc", M4A)
    r = env.service.get_for_meeting(U1, meeting_id)
    assert r.status == RecordingStatus.FAILED and r.error == NO_SPEECH
    assert env.summarizer.calls == []


def test_summary_failure_keeps_transcript_and_retry_works(env_factory: Callable[..., Env]):
    env = env_factory(summarizer=FakeSummarizer(fail=True))
    meeting_id = env.meeting()
    env.service.upload(U1, meeting_id, 60, b"abc", M4A)
    failed = env.service.get_for_meeting(U1, meeting_id)
    assert failed.status == RecordingStatus.FAILED and failed.error == SUMMARY_FAILED
    assert failed.transcript == env.speech.text
    env.summarizer.fail = False
    env.service.retry_summary(U1, meeting_id)
    done = env.service.get_for_meeting(U1, meeting_id)
    assert done.status == RecordingStatus.DONE and done.error == "" and done.summary
    # 끝난 기록은 다시 요약할 수 없다
    with pytest.raises(NothingToSummarize):
        env.service.retry_summary(U1, meeting_id)


def test_retry_summary_needs_transcript(env_factory: Callable[..., Env]):
    env = env_factory(speech=FakeSpeech(fail=True))
    meeting_id = env.meeting()
    with pytest.raises(RecordingNotFound):
        env.service.retry_summary(U1, meeting_id)
    env.service.upload(U1, meeting_id, 60, b"abc", M4A)
    with pytest.raises(NothingToSummarize):  # 글로 바꾸기부터 실패해 글이 없다
        env.service.retry_summary(U1, meeting_id)


def test_without_summarizer_only_transcript_is_kept(env_factory: Callable[..., Env]):
    env = env_factory(no_summarizer=True)
    meeting_id = env.meeting()
    env.service.upload(U1, meeting_id, 60, b"abc", M4A)
    r = env.service.get_for_meeting(U1, meeting_id)
    assert r.status == RecordingStatus.DONE and r.transcript and r.summary == ""
    with pytest.raises(RecordingUnavailable):
        env.service.retry_summary(U1, meeting_id)


def test_long_transcript_is_summarized_in_parts_then_merged(env_factory: Callable[..., Env]):
    line = "가" * 99
    env = env_factory(speech=FakeSpeech(text="\n".join([line] * (SUMMARY_CHUNK_CHARS // 100 * 3))))
    meeting_id = env.meeting()
    env.service.upload(U1, meeting_id, 600, b"abc", M4A)
    kinds = [k for k, _ in env.summarizer.calls]
    assert kinds.count("summarize") == 3 and kinds[-1] == "merge"
    assert env.service.get_for_meeting(U1, meeting_id).summary == "합친 요약 3개"


def test_minute_limit_blocks_upload_and_keeps_no_file(env_factory: Callable[..., Env]):
    env = env_factory(limits=Limits(240, 5))
    meeting_id = env.meeting()
    with pytest.raises(LimitExceeded):
        env.service.upload(U1, meeting_id, 6 * 60, b"abc", M4A)
    assert env.files() == []
    with pytest.raises(RecordingNotFound):
        env.service.get_for_meeting(U1, meeting_id)


def test_input_checks(env: Env):
    meeting_id = env.meeting()
    with pytest.raises(RecordingInvalid) as e:
        env.service.upload(U1, meeting_id, 10, b"abc", "video/mp4")
    assert e.value.code == "unsupported_audio"
    with pytest.raises(RecordingInvalid) as e:
        env.service.upload(U1, meeting_id, 10, b"", M4A)
    assert e.value.code == "empty_audio"
    with pytest.raises(RecordingInvalid) as e:
        env.service.upload(U1, meeting_id, 3 * 60 * 60 + 1, b"abc", M4A)
    assert e.value.code == "invalid_duration"


def test_other_users_meeting_is_not_found(env: Env):
    meeting_id = env.meeting(U1)
    env.service.upload(U1, meeting_id, 10, b"abc", M4A)
    for call in (
        lambda: env.service.upload(U2, meeting_id, 10, b"abc", M4A),
        lambda: env.service.get_for_meeting(U2, meeting_id),
        lambda: env.service.retry_summary(U2, meeting_id),
        lambda: env.service.delete_for_meeting(U2, meeting_id),
        lambda: env.service.get_for_meeting(U1, "not-a-uuid"),
    ):
        with pytest.raises(RecordingMeetingNotFound):
            call()
    assert env.service.get_for_meeting(U1, meeting_id).status == RecordingStatus.DONE


def test_unavailable_without_speech(tmp_path: Path):
    env = build(None, tmp_path)
    service = RecordingService(
        InMemoryRecordingRepository(), env.store, env.meetings, env.usage, InlineJobRunner(), None, None
    )
    assert not service.available
    with pytest.raises(RecordingUnavailable):
        service.upload(U1, env.meeting(), 10, b"abc", M4A)


# --- 지우기 연동 ---


def test_delete_recording_keeps_meeting(env: Env):
    meeting_id = env.meeting()
    env.service.upload(U1, meeting_id, 10, b"abc", M4A)
    env.service.delete_for_meeting(U1, meeting_id)
    with pytest.raises(RecordingNotFound):
        env.service.get_for_meeting(U1, meeting_id)
    assert env.meetings.get(U1, meeting_id).title == "견적 회의"
    with pytest.raises(RecordingNotFound):
        env.service.delete_for_meeting(U1, meeting_id)


def test_deleting_meeting_deletes_recording_and_pending_file(env_factory: Callable[..., Env]):
    env = env_factory(runner=HeldRunner())
    meeting_id = env.meeting()
    env.service.upload(U1, meeting_id, 10, b"abc", M4A)
    assert len(env.files()) == 1
    env.meetings.delete(U1, meeting_id)
    assert env.service._repo.get_for_meeting(U1, meeting_id) is None  # noqa: SLF001
    assert env.files() == []  # 처리를 기다리지 않고 회의를 지울 때 바로 지운다(PostgreSQL 연쇄 삭제보다 먼저)
    # 지운 뒤에 뒤에서 하던 작업이 돌아도 기록이 되살아나지 않고 파일도 남지 않는다
    env.runner.run_all()
    assert env.service._repo.get_for_meeting(U1, meeting_id) is None  # noqa: SLF001
    assert env.files() == []
    assert env.speech.seen == []


def test_deleting_meeting_during_transcription_saves_nothing(env_factory: Callable[..., Env]):
    env = env_factory()
    meeting_id = env.meeting()

    def delete_mid_way(audio: Path) -> Transcript:
        env.meetings.delete(U1, meeting_id)
        return Transcript("글", 10)

    env.speech.transcribe = delete_mid_way  # type: ignore[method-assign]
    env.service.upload(U1, meeting_id, 10, b"abc", M4A)
    assert env.service._repo.get_for_meeting(U1, meeting_id) is None  # noqa: SLF001
    assert env.files() == []
    assert env.summarizer.calls == []


def test_erase_owner_removes_records_and_files(env_factory: Callable[..., Env]):
    env = env_factory(runner=HeldRunner())
    mine, theirs = env.meeting(U1), env.meeting(U2)
    env.service.upload(U1, mine, 10, b"abc", M4A)
    env.service.upload(U2, theirs, 10, b"abc", M4A)
    env.service.erase_owner(U1)
    assert env.service._repo.get_for_meeting(U1, mine) is None  # noqa: SLF001
    assert len(env.files()) == 1  # 다른 사용자 파일은 남는다
    env.runner.run_all()
    assert env.service.get_for_meeting(U2, theirs).status == RecordingStatus.DONE


# --- 서버 재시작, 정리 ---


def test_recover_interrupted_marks_failed_and_deletes_files(env_factory: Callable[..., Env]):
    env = env_factory(runner=HeldRunner())
    meeting_id = env.meeting()
    env.service.upload(U1, meeting_id, 10, b"abc", M4A)
    assert env.service.recover_interrupted() == 1
    r = env.service.get_for_meeting(U1, meeting_id)
    assert r.status == RecordingStatus.FAILED and r.error == INTERRUPTED
    assert env.files() == []
    assert env.service.recover_interrupted() == 0


def test_purge_leftover_files_skips_in_progress(env_factory: Callable[..., Env]):
    env = env_factory(runner=HeldRunner())
    busy = env.meeting()
    env.service.upload(U1, busy, 10, b"abc", M4A)
    orphan = "00000000-0000-4000-8000-0000000000aa"
    env.store.save(orphan, b"old", ".m4a")
    env.store_dir.joinpath("메모.txt").write_text("남김", encoding="utf-8")  # 녹음 파일이 아니면 건드리지 않는다
    env.now[0] = T0 + timedelta(days=30)  # 파일 시각보다 한참 뒤
    assert env.service.purge_leftover_files() == 1
    assert f"{orphan}.m4a" not in env.files()
    assert len(env.files()) == 2  # 처리 중인 녹음과 메모.txt


def test_local_store_ignores_bad_ids(tmp_path: Path):
    store = LocalAudioStore(tmp_path / "x")
    with pytest.raises(ValueError):
        store.save("../../evil", b"x", ".m4a")
    assert store.path("../../evil") is None
    store.delete("*")  # 예외 없이 아무것도 하지 않는다
    assert store.older_than(T0) == []


def test_thread_runner_runs_jobs_in_order():
    runner = ThreadJobRunner()
    done: list[int] = []
    finished = threading.Event()
    runner.submit(lambda: (_ for _ in ()).throw(RuntimeError("실패해도 다음 작업은 돈다")))
    for i in range(3):
        runner.submit(lambda i=i: done.append(i))
    runner.submit(finished.set)
    assert finished.wait(5)
    assert done == [0, 1, 2]


# --- 주소 ---


def _client(tmp_path: Path, **kw: Any) -> TestClient:
    return TestClient(
        create_app(
            Settings(environment="dev", database_url=None),
            recording_settings=RecordingSettings(recording_dir=str(tmp_path / "rec"), recording_max_mb=1),
            speech=kw.get("speech", FakeSpeech()),
            summarizer=kw.get("summarizer", FakeSummarizer()),
            job_runner=InlineJobRunner(),
        )
    )


H = {"X-Dev-User": U1}


def _make_meeting(client: TestClient, headers: dict[str, str] = H) -> str:
    body = {"title": "주간 회의", "starts_at": "2026-12-02T10:00:00+09:00", "ends_at": "2026-12-02T11:00:00+09:00",
            "time_zone": "Asia/Seoul"}
    response = client.post("/meetings", json=body, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def test_api_flow(tmp_path: Path):
    client = _client(tmp_path)
    meeting_id = _make_meeting(client)
    url = f"/meetings/{meeting_id}/recording"
    assert client.get(url, headers=H).json()["error"]["code"] == "recording_not_found"
    r = client.post(url, params={"duration_seconds": 95}, content=b"audio", headers={**H, "Content-Type": M4A})
    assert r.status_code == 202 and r.json()["status"] == "transcribing"
    got = client.get(url, headers=H).json()
    assert got["status"] == "done" and got["summary"] and got["transcript"] and got["can_retry_summary"] is False
    assert client.post(f"{url}/summary", headers=H).json()["error"]["code"] == "nothing_to_summarize"
    # 남의 회의는 404
    assert client.get(url, headers={"X-Dev-User": U2}).json()["error"]["code"] == "meeting_not_found"
    assert client.delete(url, headers=H).status_code == 204
    assert client.get(url, headers=H).status_code == 404
    # 회의를 지우면 녹음 기록도 사라진다
    client.post(url, params={"duration_seconds": 5}, content=b"audio", headers={**H, "Content-Type": M4A})
    version = client.get(f"/meetings/{meeting_id}", headers=H).json()["version"]
    client.delete(f"/meetings/{meeting_id}", headers={**H, "If-Match": str(version)})
    assert client.get(url, headers=H).json()["error"]["code"] == "meeting_not_found"


def test_api_errors(tmp_path: Path):
    client = _client(tmp_path, summarizer=FakeSummarizer(fail=True))
    meeting_id = _make_meeting(client)
    url = f"/meetings/{meeting_id}/recording"
    cases = [
        ({"duration_seconds": 10}, b"x", "video/mp4", 415, "unsupported_audio"),
        ({"duration_seconds": 10}, b"x" * (1024 * 1024 + 1), M4A, 413, "audio_too_large"),
        ({"duration_seconds": 0}, b"x", M4A, 422, "invalid_request"),
        ({}, b"x", M4A, 422, "invalid_request"),
    ]
    for params, body, media, status, code in cases:
        r = client.post(url, params=params, content=body, headers={**H, "Content-Type": media})
        assert (r.status_code, r.json()["error"]["code"]) == (status, code)
    client.post(url, params={"duration_seconds": 10}, content=b"x", headers={**H, "Content-Type": M4A})
    failed = client.get(url, headers=H).json()
    assert failed["status"] == "failed" and failed["can_retry_summary"] is True
    assert client.post(f"{url}/summary", headers=H).status_code == 202


def test_api_unavailable_and_limit(tmp_path: Path):
    off = TestClient(create_app(Settings(environment="dev", database_url=None)))
    meeting_id = _make_meeting(off)
    r = off.post(f"/meetings/{meeting_id}/recording", params={"duration_seconds": 10}, content=b"x",
                 headers={**H, "Content-Type": M4A})
    assert (r.status_code, r.json()["error"]["code"]) == (503, "recording_unavailable")
    client = _client(tmp_path)
    meeting_id = _make_meeting(client)
    r = client.post(f"/meetings/{meeting_id}/recording", params={"duration_seconds": 3 * 60 * 60}, content=b"x",
                    headers={**H, "Content-Type": M4A})
    assert r.status_code == 202  # 하루 240분 안
    other = _make_meeting(client)
    r = client.post(f"/meetings/{other}/recording", params={"duration_seconds": 3 * 60 * 60}, content=b"x",
                    headers={**H, "Content-Type": M4A})
    assert (r.status_code, r.json()["error"]["code"]) == (429, "usage_limit_exceeded")


# --- Claude 요약기(실제 API는 부르지 않는다) ---


class _Block:
    def __init__(self, text: str):
        self.type = "text"
        self.text = text


class _Usage:
    input_tokens = 1200
    output_tokens = 300


class _Response:
    def __init__(self, text: str, stop_reason: str = "end_turn"):
        self.content = [_Block(text)] if text else []
        self.stop_reason = stop_reason
        self.usage = _Usage()


class FakeClaudeClient:
    def __init__(self, response: Any = None, error: Exception | None = None):
        self.calls: list[dict] = []
        self._response = response or _Response("## 핵심 결정\n- 출시일 1월 20일")
        self._error = error
        self.messages = self

    def create(self, **params: Any) -> Any:
        self.calls.append(params)
        if self._error is not None:
            raise self._error
        return self._response


def test_claude_summarizer_request_shape_and_answer():
    from namecard_server.recordings.infra.claude import ClaudeSummarizer

    client = FakeClaudeClient()
    summarizer = ClaudeSummarizer("키", client=client)  # type: ignore[arg-type]
    assert summarizer.summarize("오늘 회의 내용", "출시 회의") == "## 핵심 결정\n- 출시일 1월 20일"
    params = client.calls[0]
    assert params["model"] == "claude-haiku-5-5"
    assert params["thinking"] == {"type": "disabled"}
    assert params["output_config"] == {"effort": "low"}
    assert "temperature" not in params  # 하이쿠 5.5는 샘플링 값을 받지 않는다
    assert params["messages"][-1]["role"] == "user"  # 미리 채운 답이 없다
    assert "오늘 회의 내용" in params["messages"][0]["content"] and "출시 회의" in params["messages"][0]["content"]
    summarizer.merge(["앞부분 요약", "뒷부분 요약"], "출시 회의")
    assert "앞부분 요약" in client.calls[1]["messages"][0]["content"]
    # 한 번에 넣는 글은 10만 토큰(한국어 1글자 약 1.447토큰)보다 넉넉히 작다
    assert summarizer.chunk_chars * 1.447 < 100_000


@pytest.mark.parametrize("stop_reason, text", [("refusal", "거절"), ("max_tokens", "잘린 답"), ("end_turn", "")])
def test_claude_summarizer_rejects_bad_answers(stop_reason: str, text: str):
    from namecard_server.recordings.infra.claude import ClaudeSummarizer, SummaryRefused

    summarizer = ClaudeSummarizer("키", client=FakeClaudeClient(_Response(text, stop_reason)))  # type: ignore[arg-type]
    with pytest.raises(SummaryRefused):
        summarizer.summarize("글", "회의")


def test_claude_summarizer_failure_becomes_retryable_summary_failure(env_factory: Callable[..., Env]):
    """API 오류는 요약 실패로 저장되고, 전체 글은 남아 [요약 다시 하기]를 쓸 수 있다."""
    import anthropic
    import httpx2

    from namecard_server.recordings.infra.claude import ClaudeSummarizer

    error = anthropic.APIConnectionError(request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages"))
    env = env_factory(
        summarizer=ClaudeSummarizer("키", client=FakeClaudeClient(error=error)),  # type: ignore[arg-type]
        budget_micro_usd=1_000_000,
    )
    meeting_id = env.meeting()
    env.service.upload(U1, meeting_id, 60, b"abc", M4A)
    r = env.service.get_for_meeting(U1, meeting_id)
    assert r.status == RecordingStatus.FAILED and r.error == SUMMARY_FAILED and r.transcript


def test_claude_summarizer_rejects_unknown_model():
    from namecard_server.recordings.infra.claude import ClaudeSummarizer

    with pytest.raises(ValueError):
        ClaudeSummarizer("키", model="모르는-모델", client=FakeClaudeClient())  # type: ignore[arg-type]


def test_summary_provider_choice(tmp_path: Path):
    from namecard_server.recordings import create_recording_service
    from namecard_server.recordings.infra.claude import ClaudeSummarizer
    from namecard_server.recordings.infra.ollama import OllamaSummarizer

    env = build(None, tmp_path)

    def summarizer_of(production: bool, **kw: Any) -> Any:
        settings = RecordingSettings(recording_dir=str(tmp_path / "r"), **kw)
        service = create_recording_service(
            None, env.meetings, env.usage, settings, speech=FakeSpeech(), runner=InlineJobRunner(), production=production
        )
        return service._summarizer  # noqa: SLF001

    assert isinstance(summarizer_of(False), OllamaSummarizer)  # 개발 기본
    assert isinstance(summarizer_of(True, anthropic_api_key="키"), ClaudeSummarizer)  # 운영 기본
    assert summarizer_of(True, anthropic_api_key="") is None  # 키가 없으면 요약만 꺼진다(.env의 실제 키와 상관없이)
    assert isinstance(summarizer_of(False, summary_provider="claude", anthropic_api_key="키"), ClaudeSummarizer)
    assert summarizer_of(False, summary_provider="none") is None


# --- 같은 녹음 다시 보내기, 요약 횟수와 예산, 재시작 때 분량 돌려주기 ---

KEY = "00000000-0000-4000-8000-0000000000k1".replace("k1", "b1")


def test_same_upload_key_returns_first_record_without_charging_again(env_factory: Callable[..., Env]):
    env = env_factory(runner=HeldRunner(), limits=Limits(240, 2))
    meeting_id = env.meeting()
    first = env.service.upload(U1, meeting_id, 60, b"abc", M4A, upload_key=KEY)  # 1분
    # 앱이 응답을 못 받아 같은 녹음을 다시 보냄: 처리 중이어도 409가 아니라 처음 기록
    again = env.service.upload(U1, meeting_id, 60, b"abc", M4A, upload_key=KEY)
    assert again.id == first.id
    assert len(env.files()) == 1
    env.runner.run_all()
    # 처리가 끝난 뒤 다시 보내도 결과를 덮어쓰지 않는다
    done = env.service.upload(U1, meeting_id, 60, b"abc", M4A, upload_key=KEY)
    assert done.id == first.id and done.status == RecordingStatus.DONE
    assert env.speech.seen == [b"abc"]
    env.usage.reserve(U1, UsageKind.SPEECH, 0, amount=1)  # 1분만 썼다(두 번 차감하지 않음)
    with pytest.raises(RecordingInvalid) as e:
        env.service.upload(U1, meeting_id, 60, b"abc", M4A, upload_key="not-uuid")
    assert e.value.code == "invalid_upload_key"


def test_summary_count_limit(env_factory: Callable[..., Env]):
    env = env_factory(summary_limits=Limits(1, 10))
    first, second = env.meeting(), env.meeting(title="두 번째")
    env.service.upload(U1, first, 60, b"abc", M4A)
    assert env.service.get_for_meeting(U1, first).status == RecordingStatus.DONE
    env.service.upload(U1, second, 60, b"abc", M4A)
    r = env.service.get_for_meeting(U1, second)
    assert r.status == RecordingStatus.FAILED and r.error == SUMMARY_LIMIT and r.transcript
    with pytest.raises(LimitExceeded):  # [요약 다시 하기]도 한도 안에서만
        env.service.retry_summary(U1, second)
    assert env.service.get_for_meeting(U1, second).status == RecordingStatus.FAILED


def test_paid_summary_uses_daily_budget(env_factory: Callable[..., Env]):
    env = env_factory(summarizer=FakeSummarizer(cost=600), budget_micro_usd=1000)
    first, second = env.meeting(), env.meeting(title="두 번째")
    env.service.upload(U1, first, 60, b"abc", M4A)
    assert env.service.get_for_meeting(U1, first).status == RecordingStatus.DONE
    env.service.upload(U1, second, 60, b"abc", M4A)  # 남은 예산 400 < 600
    r = env.service.get_for_meeting(U1, second)
    assert r.status == RecordingStatus.FAILED and r.error == SUMMARY_BUDGET
    assert len(env.summarizer.calls) == 1  # 예산이 모자라면 부르지 않는다


def test_free_summary_with_zero_budget(env_factory: Callable[..., Env]):
    env = env_factory(budget_micro_usd=0)  # 로컬 모델(비용 0)은 예산이 0이어도 된다
    meeting_id = env.meeting()
    env.service.upload(U1, meeting_id, 60, b"abc", M4A)
    assert env.service.get_for_meeting(U1, meeting_id).status == RecordingStatus.DONE


def test_recover_interrupted_refunds_minutes(env_factory: Callable[..., Env]):
    env = env_factory(runner=HeldRunner(), limits=Limits(240, 2))
    meeting_id = env.meeting()
    env.service.upload(U1, meeting_id, 120, b"abc", M4A)  # 2분
    with pytest.raises(LimitExceeded):
        env.usage.reserve(U1, UsageKind.SPEECH, 0, amount=1)
    assert env.service.recover_interrupted() == 1
    env.usage.reserve(U1, UsageKind.SPEECH, 0, amount=2)  # 끊긴 녹음의 분량을 돌려받았다


def test_claude_max_cost():
    from namecard_server.recordings.infra.claude import ClaudeSummarizer

    summarizer = ClaudeSummarizer("키", client=object())  # type: ignore[arg-type]
    # 6만 자: 입력 (90,000 + 1,500)토큰 x 0.10 + 출력 4,000토큰 x 0.50 = 11,150마이크로달러(약 1.1센트)
    assert summarizer.max_cost_micro_usd(60_000) == 11_150


def test_whisper_drops_made_up_words_on_near_silence():
    from namecard_server.recordings.infra.whisper import is_real_speech

    assert is_real_speech(0.1, -0.3)  # 보통 말
    assert is_real_speech(0.8, -0.5)  # 조용해도 확신이 높으면 남김
    assert is_real_speech(0.3, -1.5)  # 알아듣기 어려워도 말일 가능성이 높으면 남김
    assert not is_real_speech(0.9, -1.4)  # 거의 무음에서 지어낸 말


def test_tidy_summary_drops_no_deadline_marks():
    from namecard_server.recordings.domain import tidy_summary

    before = [
        "## 할 일",
        "- 정부: 국회와 소통 강화 (기한 없음)",
        "- 외교부: 협의 (기한: 명시되지 않음)",
        "- 김 과장: 견적 보내기 (이번 주 금요일)",
        "- 박 과장: 정리 (기한 명시 없음).",
    ]
    after = ["## 할 일", "- 정부: 국회와 소통 강화", "- 외교부: 협의", "- 김 과장: 견적 보내기 (이번 주 금요일)", "- 박 과장: 정리"]
    assert tidy_summary(chr(10).join(before)) == chr(10).join(after)
