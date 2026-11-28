"""회의 녹음 규칙: 처리 상태, 녹음 길이와 한도 계산, 요약할 글 나누기, 바꿔 끼우는 부품의 약속.

녹음을 글로 바꾸는 부품(음성 인식)과 글을 요약하는 부품은 약속(Protocol)만 정한다. 지금은 이 컴퓨터의
로컬 모델(faster-whisper, Ollama)을 붙이고, 운영 때는 외부 음성 인식 서비스와 Claude로 바꿔 끼운다(결정 기록 009).
"""

import math
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from pathlib import Path
from typing import Protocol

# 녹음 최대 길이 3시간(결정 기록 009)
MAX_DURATION_SECONDS = 3 * 60 * 60
# 회의 기록의 요약 칸 최대 길이(meetings 표의 summary)와 맞춘다
MAX_SUMMARY_CHARS = 5000
# 전체 글 최대 길이. 3시간 한국어 회의도 넉넉히 들어간다
MAX_TRANSCRIPT_CHARS = 400_000
# 실패 이유 최대 길이
MAX_ERROR_CHARS = 500
# 받는 녹음 형식(앱은 AAC .m4a로 보낸다. wav는 수동 확인 스크립트용)
AUDIO_TYPES = {
    "audio/mp4": ".m4a",
    "audio/m4a": ".m4a",
    "audio/x-m4a": ".m4a",
    "audio/aac": ".aac",
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
}


class RecordingStatus(StrEnum):
    """처리 상태. 표의 CHECK와 같은 값. "올리는 중"은 앱만 아는 상태라 여기에 없다."""

    TRANSCRIBING = "transcribing"  # 글로 바꾸는 중
    SUMMARIZING = "summarizing"  # 요약 중
    DONE = "done"  # 완료
    FAILED = "failed"  # 실패(error에 이유)

    @property
    def in_progress(self) -> bool:
        return self in (RecordingStatus.TRANSCRIBING, RecordingStatus.SUMMARIZING)


@dataclass(frozen=True)
class Recording:
    """회의 하나에 붙은 녹음 처리 기록. 녹음 파일은 글로 바꾸면 바로 지우고, 글과 요약만 남는다."""

    id: str
    owner_id: str
    meeting_id: str
    status: RecordingStatus
    duration_seconds: int
    transcript: str
    summary: str
    error: str
    created_at: datetime
    updated_at: datetime
    # 앱이 녹음 한 건마다 만든 번호. 같은 녹음을 다시 보내면(응답을 못 받은 경우) 처음 결과를 그대로 돌려준다
    upload_key: str | None = None
    # 올릴 때 잡은 녹음 분량(분)과 그 날짜(한국 시간). 서버가 다시 켜져 처리가 끊기면 이 값으로 돌려준다
    billed_minutes: int = 0
    billed_on: date | None = None


@dataclass(frozen=True)
class Interrupted:
    """서버가 다시 켜질 때 실패로 바꾼 기록. was_transcribing이면 녹음 분량을 아직 확정하지 않았다."""

    recording_id: str
    owner_id: str
    was_transcribing: bool
    billed_minutes: int
    billed_on: date | None


@dataclass(frozen=True)
class Transcript:
    text: str
    duration_seconds: float


def billed_minutes(duration_seconds: int) -> int:
    """한도에서 뺄 분. 1분 미만도 1분으로 센다."""
    return max(1, math.ceil(duration_seconds / 60))


def clip(text: str, limit: int) -> str:
    text = text.strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def split_for_summary(text: str, max_chars: int) -> list[str]:
    """긴 글을 요약 모델이 한 번에 읽을 수 있는 조각으로 나눈다. 줄(말 덩어리) 경계에서 자른다."""
    text = text.strip()
    if len(text) <= max_chars:
        return [text] if text else []
    parts: list[str] = []
    current: list[str] = []
    size = 0
    for line in text.splitlines():
        # 한 줄이 조각보다 길면 그 줄을 글자 수로 자른다
        while len(line) > max_chars:
            if current:
                parts.append("\n".join(current))
                current, size = [], 0
            parts.append(line[:max_chars])
            line = line[max_chars:]
        if current and size + len(line) + 1 > max_chars:
            parts.append("\n".join(current))
            current, size = [], 0
        current.append(line)
        size += len(line) + 1
    if current:
        parts.append("\n".join(current))
    return [p for p in (p.strip() for p in parts) if p]


# --- 오류 ---


class RecordingUnavailable(Exception):
    """음성 인식 부품이 없다(설정에서 꺼짐). 녹음 주소는 503."""


class RecordingMeetingNotFound(Exception):
    """회의가 없거나 남의 회의."""


class RecordingNotFound(Exception):
    """그 회의에 녹음 기록이 없다."""


class RecordingInProgress(Exception):
    """그 회의의 녹음을 아직 처리하는 중이다. 끝난 뒤 다시 올릴 수 있다."""


class NothingToSummarize(Exception):
    """요약을 다시 할 수 없는 상태(글이 없거나, 요약 중이거나, 이미 끝남)."""


class RecordingInvalid(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


# --- 바꿔 끼우는 부품의 약속 ---


class SpeechToText(Protocol):
    def transcribe(self, audio: Path) -> Transcript:
        """녹음 파일을 한국어 글로 바꾼다. 실패하면 예외."""
        ...


class Summarizer(Protocol):
    # 한 번에 넣을 수 있는 글 길이(글자). 더 긴 회의는 이 길이로 나눠 요약한 뒤 합친다
    chunk_chars: int

    def summarize(self, transcript: str, title: str) -> str:
        """회의 글(또는 그 한 조각)을 정해진 형식(핵심 결정, 할 일, 다음 일정)으로 요약한다."""
        ...

    def merge(self, notes: list[str], title: str) -> str:
        """조각별 요약을 하나의 요약으로 합친다."""
        ...

    def max_cost_micro_usd(self, chars: int) -> int:
        """글 chars자를 넣는 호출 한 번의 최대 비용(마이크로달러). 로컬 모델은 0. 운영 전체 하루 예산을 잡는 데 쓴다."""
        ...


class AudioStore(Protocol):
    """녹음 파일 임시 보관. 지금은 서버 디스크, 운영 때는 저장소(앱이 직접 올림)로 바꾼다."""

    def save(self, recording_id: str, data: bytes, suffix: str) -> None: ...

    def path(self, recording_id: str) -> Path | None: ...

    def delete(self, recording_id: str) -> None:
        """없거나 지우지 못해도 예외를 내지 않는다(남은 파일은 정리 작업이 지운다)."""
        ...

    def older_than(self, cutoff: datetime) -> list[str]:
        """cutoff보다 먼저 저장한 파일의 녹음 번호들."""
        ...


class MeetingDirectory(Protocol):
    def title_of(self, owner_id: str, meeting_id: str) -> str | None:
        """내 회의면 제목, 없거나 남의 회의면 None."""
        ...


class JobRunner(Protocol):
    """오래 걸리는 처리(글로 바꾸기, 요약)를 요청과 떼어 뒤에서 돌린다."""

    def submit(self, job: Callable[[], None]) -> None: ...


class RecordingRepository(Protocol):
    def try_start(self, recording: Recording) -> bool:
        """그 회의의 녹음 기록을 새로 만든다(이전 기록이 있으면 바꾼다). 이전 기록이 처리 중이면 아무것도 하지 않고 False.

        회의가 그사이 지워졌으면 RecordingMeetingNotFound.
        """
        ...

    def get(self, recording_id: str) -> Recording | None: ...

    def get_for_meeting(self, owner_id: str, meeting_id: str) -> Recording | None: ...

    def update(
        self,
        recording_id: str,
        status: RecordingStatus,
        now: datetime,
        *,
        transcript: str | None = None,
        summary: str | None = None,
        error: str = "",
        duration_seconds: int | None = None,
    ) -> bool:
        """상태를 바꾼다. 그 기록이 지워졌거나 다른 녹음으로 바뀌었으면 False."""
        ...

    def restart_summary(self, owner_id: str, meeting_id: str, now: datetime) -> Recording | None:
        """요약에 실패했고 글이 있는 기록만 "요약 중"으로 바꾼다. 바꿨으면 바꾼 기록."""
        ...

    def delete_for_meeting(self, owner_id: str, meeting_id: str) -> Recording | None: ...

    def in_progress_ids(self) -> set[str]: ...

    def mark_interrupted(self, now: datetime, error: str) -> list[Interrupted]:
        """처리 중이던 기록을 모두 실패로 바꾸고 바꾼 기록들을 돌려준다(서버를 다시 켰을 때)."""
        ...

    def ids_for_owner(self, owner_id: str) -> list[str]: ...

    def erase_owner(self, owner_id: str) -> None: ...


# 기한을 말하지 않았다는 괄호. 지시문으로 막아도 요약 모델(EXAONE, Haiku 모두)이 자주 붙여서 저장 전에 지운다
_NO_DEADLINE = re.compile(r"\s*\(\s*기한\s*[:：]?\s*(?:명시\s*)?(?:없음|명시되지\s*않음|미정|미지정)\s*\)\.?")


def tidy_summary(summary: str) -> str:
    """요약에서 "(기한 없음)" 같은 군더더기 괄호를 뗀다. 기한을 말한 괄호(예: "(이번 주 금요일)")는 그대로 둔다."""
    return _NO_DEADLINE.sub("", summary).strip()
