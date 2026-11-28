"""녹음 파일을 서버 디스크에 잠깐 두는 보관소. 파일 이름은 녹음 번호 + 확장자.

운영(Cloud Run)에서는 디스크가 메모리라 쓰지 않는다. 운영 전에 앱이 저장소(예: Cloud Storage)로 바로 올리고,
같은 약속(AudioStore)을 지키는 저장소 구현으로 바꾼다.
"""

import logging
import uuid
from datetime import UTC, datetime
from pathlib import Path

logger = logging.getLogger("uvicorn.error")


def _is_recording_id(value: str) -> bool:
    try:
        return str(uuid.UUID(value)) == value
    except ValueError:
        return False


class LocalAudioStore:
    def __init__(self, directory: Path):
        self._dir = directory

    def save(self, recording_id: str, data: bytes, suffix: str) -> None:
        if not _is_recording_id(recording_id):
            raise ValueError("녹음 번호 모양이 아닙니다")
        self._dir.mkdir(parents=True, exist_ok=True)
        target = self._dir / f"{recording_id}{suffix}"
        partial = target.with_name(target.name + ".part")
        partial.write_bytes(data)
        partial.replace(target)  # 다 쓴 뒤에 이름을 바꿔, 반쯤 쓴 파일을 읽지 않게 한다

    def path(self, recording_id: str) -> Path | None:
        if not _is_recording_id(recording_id) or not self._dir.is_dir():
            return None
        return next((p for p in self._dir.glob(f"{recording_id}.*") if not p.name.endswith(".part")), None)

    def delete(self, recording_id: str) -> None:
        if not _is_recording_id(recording_id) or not self._dir.is_dir():
            return
        for p in self._dir.glob(f"{recording_id}.*"):
            try:
                p.unlink(missing_ok=True)
            except OSError:
                logger.warning("녹음 파일을 지우지 못했습니다(다음 정리 때 다시 함): %s", p.name)

    def older_than(self, cutoff: datetime) -> list[str]:
        if not self._dir.is_dir():
            return []
        found: set[str] = set()
        for p in self._dir.iterdir():
            recording_id = p.name.split(".", 1)[0]
            if not _is_recording_id(recording_id):
                continue
            try:
                modified = datetime.fromtimestamp(p.stat().st_mtime, UTC)
            except OSError:
                continue
            if modified < cutoff:
                found.add(recording_id)
        return sorted(found)
