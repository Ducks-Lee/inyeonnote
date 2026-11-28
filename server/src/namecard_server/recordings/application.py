"""회의 녹음 흐름: 올리기 → (뒤에서) 글로 바꾸기 → 녹음 파일 지우기 → 요약 → 저장.

올리는 요청은 파일을 맡기고 바로 돌아온다. 글로 바꾸기와 요약은 오래 걸려서 작업 실행기가 뒤에서 차례로 한다.
앱은 녹음 상태를 다시 물어 진행을 본다.
"""

import logging
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from namecard_server.recordings.domain import (
    tidy_summary,
    AUDIO_TYPES,
    MAX_DURATION_SECONDS,
    MAX_ERROR_CHARS,
    MAX_SUMMARY_CHARS,
    MAX_TRANSCRIPT_CHARS,
    AudioStore,
    JobRunner,
    MeetingDirectory,
    NothingToSummarize,
    Recording,
    RecordingInProgress,
    RecordingInvalid,
    RecordingMeetingNotFound,
    RecordingNotFound,
    RecordingRepository,
    RecordingStatus,
    RecordingUnavailable,
    SpeechToText,
    Summarizer,
    billed_minutes,
    clip,
    split_for_summary,
)
from namecard_server.usage import BudgetExhausted, LimitExceeded, Reservation, UsageKind, UsageService

logger = logging.getLogger("uvicorn.error")

# 처리하다 남은 녹음 파일을 지우는 기준
LEFTOVER_FILE_AGE = timedelta(hours=6)

INTERRUPTED = "서버가 다시 켜져 처리가 끊겼습니다. 녹음을 다시 올리거나 요약을 다시 해 주세요"
TRANSCRIBE_FAILED = "녹음을 글로 바꾸지 못했습니다. 다시 올려 주세요"
NO_SPEECH = "녹음에서 말소리를 찾지 못했습니다"
SUMMARY_FAILED = "요약하지 못했습니다. [요약 다시 하기]를 눌러 주세요. 전체 글은 그대로 볼 수 있습니다"
SUMMARY_LIMIT = "요약 횟수 한도를 다 써서 요약하지 못했습니다. 전체 글은 그대로 볼 수 있고, 한도가 풀리면 [요약 다시 하기]를 눌러 주세요"
SUMMARY_BUDGET = "오늘 서비스 전체 요약 예산을 다 써서 요약하지 못했습니다. 내일 [요약 다시 하기]를 눌러 주세요"


def _now() -> datetime:
    return datetime.now(UTC)


def _new_id() -> str:
    return str(uuid.uuid4())


def _is_canonical_uuid(value: str) -> bool:
    try:
        return str(uuid.UUID(value)) == value
    except ValueError:
        return False


class RecordingService:
    def __init__(
        self,
        repository: RecordingRepository,
        store: AudioStore,
        meetings: MeetingDirectory,
        usage: UsageService,
        runner: JobRunner,
        speech: SpeechToText | None,
        summarizer: Summarizer | None,
        *,
        clock: Callable[[], datetime] = _now,
        new_id: Callable[[], str] = _new_id,
    ):
        self._repo = repository
        self._store = store
        self._meetings = meetings
        self._usage = usage
        self._runner = runner
        self._speech = speech
        self._summarizer = summarizer
        self._clock = clock
        self._new_id = new_id

    @property
    def available(self) -> bool:
        return self._speech is not None

    @property
    def summarizer_name(self) -> str:
        """서버를 켤 때 기록에 남길 요약 부품 이름."""
        return "꺼짐" if self._summarizer is None else type(self._summarizer).__name__

    # --- 주소가 부르는 창구 ---

    def upload(
        self,
        owner_id: str,
        meeting_id: str,
        duration_seconds: int,
        audio: bytes,
        media_type: str,
        upload_key: str | None = None,
    ) -> Recording:
        """녹음을 맡기고 처리를 예약한다. 이전 녹음 기록(끝났거나 실패한 것)은 새 녹음으로 바뀐다.

        upload_key: 앱이 녹음 한 건마다 만든 번호. 응답을 못 받은 앱이 같은 녹음을 다시 보내면 분량을 다시 잡거나
        결과를 덮어쓰지 않고 처음 기록을 그대로 돌려준다.
        """
        if not self.available:
            raise RecordingUnavailable()
        suffix = AUDIO_TYPES.get(media_type)
        if suffix is None:
            raise RecordingInvalid("unsupported_audio", "녹음 형식을 읽을 수 없습니다(m4a, wav만 받습니다)")
        if not audio:
            raise RecordingInvalid("empty_audio", "녹음 파일이 비어 있습니다")
        if not 1 <= duration_seconds <= MAX_DURATION_SECONDS:
            raise RecordingInvalid("invalid_duration", "녹음 길이는 1초부터 3시간까지입니다")
        if upload_key is not None and not _is_canonical_uuid(upload_key):
            raise RecordingInvalid("invalid_upload_key", "녹음 번호 형식이 맞지 않습니다")
        title = self._title(owner_id, meeting_id)
        same = self._same_upload(owner_id, meeting_id, upload_key)
        if same is not None:
            return same
        # 녹음 분량을 먼저 잡는다. 한도를 넘으면 여기서 429(사용량 모듈의 처리기)
        reservation = self._usage.reserve(owner_id, UsageKind.SPEECH, 0, amount=billed_minutes(duration_seconds))
        now = self._clock()
        recording = Recording(
            id=self._new_id(),
            owner_id=owner_id,
            meeting_id=meeting_id,
            status=RecordingStatus.TRANSCRIBING,
            duration_seconds=duration_seconds,
            transcript="",
            summary="",
            error="",
            created_at=now,
            updated_at=now,
            upload_key=upload_key,
            billed_minutes=reservation.amount,
            billed_on=reservation.period.day,
        )
        try:
            self._store.save(recording.id, audio, suffix)
            started = self._repo.try_start(recording)
            # 같은 녹음이 동시에 두 번 오면 하나만 들어간다. 다른 쪽은 들어간 기록을 그대로 돌려준다
            same = None if started else self._same_upload(owner_id, meeting_id, upload_key)
            if not started and same is None:
                raise RecordingInProgress()
        except BaseException:
            self._store.delete(recording.id)
            self._usage.settle(reservation, 0, refund_count=True)
            raise
        if same is not None:
            self._store.delete(recording.id)
            self._usage.settle(reservation, 0, refund_count=True)
            return same
        self._runner.submit(lambda: self._process(recording.id, title, reservation))
        return recording

    def get_for_meeting(self, owner_id: str, meeting_id: str) -> Recording:
        self._title(owner_id, meeting_id)
        found = self._repo.get_for_meeting(owner_id, meeting_id)
        if found is None:
            raise RecordingNotFound()
        return found

    def retry_summary(self, owner_id: str, meeting_id: str) -> Recording:
        """요약만 실패했으면 남은 글로 요약을 다시 한다."""
        title = self._title(owner_id, meeting_id)
        if self._summarizer is None:
            raise RecordingUnavailable()
        # 요약 횟수를 먼저 잡는다. 한도를 넘으면 여기서 429. 비용(운영 예산)은 요약 호출마다 따로 잡는다
        counted = self._usage.reserve(owner_id, UsageKind.SUMMARY, 0)
        restarted = self._repo.restart_summary(owner_id, meeting_id, self._clock())
        if restarted is None:
            self._usage.settle(counted, 0, refund_count=True)
            if self._repo.get_for_meeting(owner_id, meeting_id) is None:
                raise RecordingNotFound()
            raise NothingToSummarize()
        self._runner.submit(lambda: self._summarize(restarted.id, owner_id, restarted.transcript, title, counted))
        return restarted

    def delete_for_meeting(self, owner_id: str, meeting_id: str) -> None:
        """녹음 기록(글, 요약)을 지운다. 처리 중이면 뒤에서 하던 작업은 결과를 저장하지 못하고 끝난다."""
        self._title(owner_id, meeting_id)
        removed = self._repo.delete_for_meeting(owner_id, meeting_id)
        if removed is None:
            raise RecordingNotFound()
        self._store.delete(removed.id)

    # --- 서버 조립(main.py)과 다른 모듈이 부르는 창구 ---

    def forget_meeting(self, owner_id: str, meeting_id: str) -> None:
        """회의 삭제: 회의 기록 모듈이 회의를 지우기 직전에 같은 트랜잭션 안에서 부른다. 녹음 기록이 없으면 아무것도 하지 않는다.

        트랜잭션이 되돌아가면 기록은 남고 녹음 파일만 지워질 수 있다. 그때는 처리 단계가 "파일 없음"으로 실패 처리한다.
        """
        removed = self._repo.delete_for_meeting(owner_id, meeting_id)
        if removed is not None:
            self._store.delete(removed.id)

    def erase_owner(self, owner_id: str) -> None:
        """계정 삭제: 그 사용자의 녹음 기록과 남은 녹음 파일을 지운다."""
        ids = self._repo.ids_for_owner(owner_id)
        self._repo.erase_owner(owner_id)
        for recording_id in ids:
            self._store.delete(recording_id)

    def recover_interrupted(self) -> int:
        """서버를 켤 때: 지난번에 처리하다 끊긴 기록을 실패로 바꾸고 남은 녹음 파일을 지운다.

        글로 바꾸는 중에 끊긴 녹음은 잡아 둔 분량을 돌려준다(사용자 탓이 아닌 실패). 요약 중에 끊긴 것은 요약 횟수
        한 번이 남는다(예약 정보가 메모리에만 있었다).
        """
        interrupted = self._repo.mark_interrupted(self._clock(), INTERRUPTED)
        for item in interrupted:
            self._store.delete(item.recording_id)
            if item.was_transcribing and item.billed_on is not None:
                self._usage.refund(item.owner_id, UsageKind.SPEECH, item.billed_on, item.billed_minutes)
        return len(interrupted)

    def purge_leftover_files(self) -> int:
        """처리 중이 아닌데 남은 오래된 녹음 파일(지우다 실패한 것 등)을 지운다. 지운 개수."""
        busy = self._repo.in_progress_ids()
        leftovers = [i for i in self._store.older_than(self._clock() - LEFTOVER_FILE_AGE) if i not in busy]
        for recording_id in leftovers:
            self._store.delete(recording_id)
        return len(leftovers)

    # --- 뒤에서 도는 처리 ---

    def _process(self, recording_id: str, title: str, reservation: Reservation) -> None:
        found = self._repo.get(recording_id)
        if found is None:  # 처리 전에 지워졌다
            self._store.delete(recording_id)
            self._usage.settle(reservation, 0, refund_count=True)
            return
        path = self._store.path(recording_id)
        try:
            if path is None:
                raise FileNotFoundError(recording_id)
            transcript = self._speech.transcribe(path)  # type: ignore[union-attr]
        except Exception:
            logger.exception("녹음을 글로 바꾸지 못했습니다(녹음 %s)", recording_id)
            self._store.delete(recording_id)
            # 사용자 탓이 아닌 실패라 잡아 둔 분량을 돌려준다
            self._usage.settle(reservation, 0, refund_count=True)
            self._repo.update(recording_id, RecordingStatus.FAILED, self._clock(), error=TRANSCRIBE_FAILED)
            return
        # 글로 바꾸면 녹음 파일은 바로 지운다(결정 기록 009)
        self._store.delete(recording_id)
        self._usage.settle(reservation, 0)
        text = clip(transcript.text, MAX_TRANSCRIPT_CHARS)
        duration = min(MAX_DURATION_SECONDS, max(0, round(transcript.duration_seconds)))
        if not text:
            self._repo.update(
                recording_id, RecordingStatus.FAILED, self._clock(), error=NO_SPEECH, duration_seconds=duration
            )
            return
        if self._summarizer is None:
            # 요약 부품이 꺼져 있으면 글만 남기고 끝낸다
            self._repo.update(
                recording_id, RecordingStatus.DONE, self._clock(), transcript=text, duration_seconds=duration
            )
            return
        if not self._repo.update(
            recording_id, RecordingStatus.SUMMARIZING, self._clock(), transcript=text, duration_seconds=duration
        ):
            return  # 그사이 지워졌거나 새 녹음으로 바뀌었다
        self._summarize(recording_id, found.owner_id, text, title)

    def _summarize(
        self, recording_id: str, owner_id: str, text: str, title: str, counted: Reservation | None = None
    ) -> None:
        """요약하고 결과를 저장한다. counted는 미리 잡아 둔 요약 횟수([요약 다시 하기]). 없으면 여기서 잡는다."""
        if counted is None:
            try:
                counted = self._usage.reserve(owner_id, UsageKind.SUMMARY, 0)
            except LimitExceeded:
                self._repo.update(recording_id, RecordingStatus.FAILED, self._clock(), error=clip(SUMMARY_LIMIT, MAX_ERROR_CHARS))
                return
        try:
            summary = self._summary_of(owner_id, text, title)
        except BudgetExhausted:
            self._usage.settle(counted, 0, refund_count=True)
            self._repo.update(recording_id, RecordingStatus.FAILED, self._clock(), error=clip(SUMMARY_BUDGET, MAX_ERROR_CHARS))
            return
        except Exception:
            logger.exception("회의 글을 요약하지 못했습니다(녹음 %s)", recording_id)
            # 사용자 탓이 아닌 실패라 요약 횟수는 돌려준다. 비용은 호출마다 이미 정산했다
            self._usage.settle(counted, 0, refund_count=True)
            self._repo.update(recording_id, RecordingStatus.FAILED, self._clock(), error=clip(SUMMARY_FAILED, MAX_ERROR_CHARS))
            return
        self._usage.settle(counted, 0)
        self._repo.update(recording_id, RecordingStatus.DONE, self._clock(), summary=clip(tidy_summary(summary), MAX_SUMMARY_CHARS))

    def _summary_of(self, owner_id: str, text: str, title: str) -> str:
        summarizer = self._summarizer
        assert summarizer is not None

        def summarize(chunk: str) -> str:
            return self._paid(owner_id, len(chunk), lambda: summarizer.summarize(chunk, title))

        def merge(notes: list[str]) -> str:
            return self._paid(owner_id, sum(len(n) for n in notes), lambda: summarizer.merge(notes, title))

        limit = summarizer.chunk_chars
        chunks = split_for_summary(text, limit)
        if len(chunks) == 1:
            return summarize(chunks[0])
        # 긴 회의는 조각마다 요약한 뒤 합친다
        notes = [summarize(chunk) for chunk in chunks]
        while len("\n\n".join(notes)) > limit and len(notes) > 1:
            # 조각 요약을 모아도 길면 몇 개씩 묶어 한 번 더 줄인다
            groups = split_for_summary("\n\n".join(notes), limit)
            notes = [merge([group]) for group in groups]
        return merge(notes)

    def _paid(self, owner_id: str, chars: int, call: Callable[[], str]) -> str:
        """요약 호출 한 번: 운영 전체 하루 예산을 최대 비용만큼 잡고 부른 뒤 정산한다(결정 기록 009 "무료 한도").

        예산이 모자라면 BudgetExhausted. 실제 토큰 수 대신 최대 비용으로 정산해 예산을 넉넉히 센다.
        요약 횟수는 녹음 한 건에 한 번만 세므로 여기서는 세지 않는다(amount=0).
        """
        assert self._summarizer is not None
        cost = self._summarizer.max_cost_micro_usd(chars)
        reservation = self._usage.reserve(owner_id, UsageKind.SUMMARY, cost, amount=0)
        try:
            return call()
        finally:
            self._usage.settle(reservation, cost)

    def _same_upload(self, owner_id: str, meeting_id: str, upload_key: str | None) -> Recording | None:
        """같은 녹음 번호로 이미 받은 기록이 있으면 그 기록."""
        if upload_key is None:
            return None
        found = self._repo.get_for_meeting(owner_id, meeting_id)
        return found if found is not None and found.upload_key == upload_key else None

    def _title(self, owner_id: str, meeting_id: str) -> str:
        if not _is_canonical_uuid(meeting_id):
            raise RecordingMeetingNotFound()
        title = self._meetings.title_of(owner_id, meeting_id)
        if title is None:
            raise RecordingMeetingNotFound()
        return title
