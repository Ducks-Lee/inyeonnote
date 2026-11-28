"""회의 녹음 규칙: 처리 상태, 녹음 길이와 한도 계산, 요약할 글 나누기, 바꿔 끼우는 부품의 약속.

녹음을 글로 바꾸는 부품(음성 인식)과 글을 요약하는 부품은 약속(Protocol)만 정한다. 지금은 이 컴퓨터의
로컬 모델(faster-whisper, Ollama)을 붙이고, 운영 때는 외부 음성 인식 서비스와 Claude로 바꿔 끼운다(결정 기록 009).
"""

import math
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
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


# 저장소로 바로 올리는 주소의 유효 시간. 43MB(3시간 녹음)를 느린 이동 통신으로 올려도 넉넉하게 잡는다
UPLOAD_URL_LIFETIME = timedelta(minutes=30)
# 올리고 완료를 알리지 않은 파일을 지우는 기준. 앱은 인터넷이 끊기면 나중에 이어서 올리므로 하루를 둔다
UPLOAD_LEFTOVER_AGE = timedelta(hours=24)
# 저장소 안에서 녹음 파일을 두는 폴더(이름 앞부분). 운영 저장소의 수명 주기 규칙도 이 폴더에 건다
UPLOAD_PREFIX = "recordings/"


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


def _is_uuid(value: str) -> bool:
    try:
        return str(uuid.UUID(value)) == value
    except ValueError:
        return False


def upload_object_name(owner_id: str, meeting_id: str, upload_key: str) -> str:
    """저장소에 올릴 녹음 파일 이름. 로그인한 사용자, 회의, 녹음 번호로 정해서, 서버가 따로 기록하지 않아도
    완료 알림을 받을 때 같은 이름을 다시 만들 수 있고 남의 회의 파일 이름은 만들 수 없다."""
    if not (_is_uuid(owner_id) and _is_uuid(meeting_id) and _is_uuid(upload_key)):
        raise ValueError("파일 이름에 쓸 번호 모양이 아닙니다")
    return f"{UPLOAD_PREFIX}{owner_id}/{meeting_id}/{upload_key}"


def upload_meeting_prefix(owner_id: str, meeting_id: str) -> str:
    """한 회의의 녹음 파일들이 놓이는 폴더 이름(끝에 /)."""
    if not (_is_uuid(owner_id) and _is_uuid(meeting_id)):
        raise ValueError("파일 이름에 쓸 번호 모양이 아닙니다")
    return f"{UPLOAD_PREFIX}{owner_id}/{meeting_id}/"


def parse_upload_object_name(name: str) -> tuple[str, str, str] | None:
    """upload_object_name의 반대: (사용자, 회의, 녹음 번호). 모양이 다르면 None."""
    if not is_upload_object_name(name):
        return None
    owner_id, meeting_id, upload_key = name[len(UPLOAD_PREFIX):].split("/")
    return owner_id, meeting_id, upload_key


def is_upload_object_name(name: str) -> bool:
    """upload_object_name이 만든 모양인지(저장소 정리 때 다른 파일을 건드리지 않으려고 확인)."""
    if not name.startswith(UPLOAD_PREFIX):
        return False
    parts = name[len(UPLOAD_PREFIX):].split("/")
    return len(parts) == 3 and all(_is_uuid(p) for p in parts)


def looks_like_audio(head: bytes, media_type: str) -> bool:
    """파일 앞부분이 말한 형식과 맞는지. m4a는 4번째 바이트부터 "ftyp", wav는 "RIFF....WAVE",
    aac(ADTS)는 첫 12비트가 모두 1이다. 확장자만 바꾼 다른 파일을 글로 바꾸기 전에 거른다."""
    suffix = AUDIO_TYPES.get(media_type)
    if suffix == ".m4a":
        return len(head) >= 8 and head[4:8] == b"ftyp"
    if suffix == ".wav":
        return len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WAVE"
    if suffix == ".aac":
        return len(head) >= 2 and head[0] == 0xFF and (head[1] & 0xF0) == 0xF0
    return False


@dataclass(frozen=True)
class UploadedFile:
    """저장소에 올라온 파일. version은 그 내용의 판 번호(Cloud Storage는 generation)다.
    같은 주소로 다시 올리면 판이 바뀌므로, 완료 알림 때 확인한 판만 처리해 확인을 건너뛴 파일이 들어오지 않게 한다."""

    size: int
    version: str


@dataclass(frozen=True)
class UploadTarget:
    """앱이 녹음 파일을 직접 보낼 곳. 앱은 headers를 그대로 붙여 method(PUT)로 보낸다. 로그인 토큰은 붙이지 않는다."""

    url: str
    method: str
    headers: dict[str, str]
    expires_at: datetime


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

    def save_with(self, recording_id: str, suffix: str, write: Callable[[Path], None]) -> None:
        """write가 넘겨받은 임시 경로에 파일을 쓰면, 다 쓴 뒤 녹음 파일로 둔다(저장소에서 내려받을 때. 메모리에 다 올리지 않는다)."""
        ...

    def path(self, recording_id: str) -> Path | None: ...

    def delete(self, recording_id: str) -> None:
        """없거나 지우지 못해도 예외를 내지 않는다(남은 파일은 정리 작업이 지운다)."""
        ...

    def older_than(self, cutoff: datetime) -> list[str]:
        """cutoff보다 먼저 저장한 파일의 녹음 번호들."""
        ...


class UploadStore(Protocol):
    """앱이 녹음 파일을 직접 올리는 저장소. 운영은 Cloud Storage(서명된 주소), 개발은 이 서버의 디스크.

    이름은 upload_object_name이 만든 것만 쓴다. 지우기는 없거나 실패해도 예외를 내지 않는다(정리 작업이 다시 지운다).
    """

    def target(self, name: str, media_type: str, max_bytes: int, expires_at: datetime) -> UploadTarget:
        """그 이름으로 한 번 올릴 수 있는 주소. expires_at이 지나면 쓸 수 없다."""
        ...

    def stat(self, name: str) -> UploadedFile | None:
        """올라온 파일의 크기와 판. 없으면 None."""
        ...

    def head(self, name: str, n: int, version: str) -> bytes:
        """그 판의 앞 n바이트(형식 확인용). 없거나 판이 바뀌었으면 빈 값."""
        ...

    def fetch(self, name: str, dest: Path, version: str) -> None:
        """그 판을 이 서버의 dest로 내려받는다(글로 바꾸기용). 없거나 판이 바뀌었으면 FileNotFoundError."""
        ...

    def delete(self, name: str) -> None: ...

    def older_than(self, cutoff: datetime) -> list[str]:
        """cutoff보다 먼저 올라온 녹음 파일 이름들."""
        ...

    def delete_owner(self, owner_id: str) -> None:
        """계정 삭제: 그 사용자가 올리고 남은 녹음 파일을 모두 지운다."""
        ...

    def delete_meeting(self, owner_id: str, meeting_id: str) -> None:
        """회의 삭제: 그 회의에 올라온 녹음 파일을 모두 지운다(완료를 알리기 전의 파일과 예전 녹음 번호의 파일 포함)."""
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
