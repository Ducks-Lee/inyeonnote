"""개발용 녹음 저장소: 앱이 이 서버의 PUT /recording-uploads 주소로 녹음 파일을 직접 올린다.

운영의 Cloud Storage 서명 주소를 흉내 낸다. 서명 값은 주소가 아니라 X-Upload-Token 머리글에 실어 보내므로
접속 기록에 남지 않는다. 표에는 파일 이름, 형식, 최대 크기, 유효 시각이 들어 있다. 로그인 토큰은 받지 않는다.
base_url이 비어 있으면 주소를 "/recording-uploads"로 주고, 주소 계층이 요청이 온 서버 주소를 앞에 붙인다.
서명 비밀 값이 비어 있으면 서버를 켤 때마다 새로 만든다(다시 켜면 그전 주소는 못 쓴다. 개발용이라 괜찮다).
"""

import base64
import hashlib
import hmac
import json
import logging
import secrets
import shutil
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from namecard_server.recordings.domain import (
    UPLOAD_PREFIX,
    RecordingInvalid,
    UploadedFile,
    UploadTarget,
    is_upload_object_name,
    upload_meeting_prefix,
)

logger = logging.getLogger("uvicorn.error")

TOKEN_HEADER = "X-Upload-Token"


def _rejected() -> RecordingInvalid:
    """서명이 맞지 않거나 유효 시각이 지난 올리기 표(403)."""
    return RecordingInvalid("upload_token_invalid", "올리기 주소가 맞지 않거나 시간이 지났습니다. 다시 올려 주세요")


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _now() -> datetime:
    return datetime.now(UTC)


class LocalUploadStore:
    def __init__(
        self,
        directory: Path,
        base_url: str = "",
        secret: str = "",
        *,
        clock: Callable[[], datetime] = _now,
    ):
        self._dir = directory
        self._base_url = base_url.rstrip("/")
        self._secret = (secret or secrets.token_urlsafe(32)).encode()
        self._clock = clock

    # --- UploadStore 약속 ---

    def target(self, name: str, media_type: str, max_bytes: int, expires_at: datetime) -> UploadTarget:
        claims = {"n": name, "t": media_type, "m": max_bytes, "e": int(expires_at.timestamp())}
        body = _b64(json.dumps(claims, separators=(",", ":")).encode())
        token = f"{body}.{self._sign(body)}"
        return UploadTarget(
            f"{self._base_url}/recording-uploads", "PUT", {"Content-Type": media_type, TOKEN_HEADER: token}, expires_at
        )

    def stat(self, name: str) -> UploadedFile | None:
        path = self._path(name)
        if path is None:
            return None
        try:
            st = path.stat()
        except OSError:
            return None
        # 판 번호: 마지막으로 바뀐 시각(나노초)과 크기. 다시 올리면 이름을 바꿔 넣으므로 시각이 바뀐다
        return UploadedFile(st.st_size, f"{st.st_mtime_ns}-{st.st_size}")

    def head(self, name: str, n: int, version: str) -> bytes:
        path = self._path(name)
        try:
            if path is None or not self._same_version(name, version):
                return b""
            with path.open("rb") as f:
                return f.read(n)
        except OSError:
            return b""

    def fetch(self, name: str, dest: Path, version: str) -> None:
        path = self._path(name)
        if path is None or not self._same_version(name, version):
            raise FileNotFoundError(name)
        shutil.copyfile(path, dest)
        if not self._same_version(name, version):  # 복사하는 사이에 다시 올라왔다
            raise FileNotFoundError(name)

    def delete(self, name: str) -> None:
        path = self._path(name)
        if path is None:
            return
        try:
            path.unlink(missing_ok=True)
        except OSError:
            logger.warning("올린 녹음 파일을 지우지 못했습니다(다음 정리 때 다시 함)")

    def older_than(self, cutoff: datetime) -> list[str]:
        if not self._dir.is_dir():
            return []
        found: list[str] = []
        for p in self._dir.rglob("*"):
            if not p.is_file() or p.name.endswith(".part"):
                continue
            name = UPLOAD_PREFIX + p.relative_to(self._dir).as_posix()
            if not is_upload_object_name(name):
                continue
            try:
                if datetime.fromtimestamp(p.stat().st_mtime, UTC) < cutoff:
                    found.append(name)
            except OSError:
                continue
        return sorted(found)

    def delete_owner(self, owner_id: str) -> None:
        if not owner_id or any(c in owner_id for c in "/\\.") or not (self._dir / owner_id).is_dir():
            return
        shutil.rmtree(self._dir / owner_id, ignore_errors=True)

    def delete_meeting(self, owner_id: str, meeting_id: str) -> None:
        try:
            folder = self._dir / upload_meeting_prefix(owner_id, meeting_id).removeprefix(UPLOAD_PREFIX)
        except ValueError:
            return
        shutil.rmtree(folder, ignore_errors=True)

    # --- 이 서버의 올리기 주소(PUT /recording-uploads)가 부르는 창구 ---

    def accept(self, token: str, media_type: str) -> tuple[str, int]:
        """올리기 표를 확인하고 (파일 이름, 최대 크기)를 돌려준다. 틀리거나 지났으면 RecordingInvalid(upload_token_invalid)."""
        body, _, signature = token.partition(".")
        if not body or not hmac.compare_digest(signature.encode(), self._sign(body).encode()):
            raise _rejected()
        try:
            claims = json.loads(_unb64(body))
            name, kind, limit, expires = str(claims["n"]), str(claims["t"]), int(claims["m"]), int(claims["e"])
        except (ValueError, KeyError, TypeError):
            raise _rejected() from None
        if expires < self._clock().timestamp() or kind != media_type or not is_upload_object_name(name):
            raise _rejected()
        return name, limit

    def write(self, name: str, data: bytes) -> None:
        path = self._path(name)
        if path is None:
            raise _rejected()
        path.parent.mkdir(parents=True, exist_ok=True)
        # 요청마다 다른 임시 이름에 다 쓴 뒤 이름을 바꾼다. 반쯤 올라온 파일을 완료로 보지 않고,
        # 같은 주소로 동시에 두 번 올려도 서로의 임시 파일을 덮지 않는다
        partial = path.with_name(f"{path.name}.{secrets.token_hex(8)}.part")
        try:
            partial.write_bytes(data)
            partial.replace(path)
        except BaseException:
            partial.unlink(missing_ok=True)
            raise

    def _same_version(self, name: str, version: str) -> bool:
        now = self.stat(name)
        return now is not None and now.version == version

    def _sign(self, body: str) -> str:
        return _b64(hmac.new(self._secret, body.encode(), hashlib.sha256).digest())

    def _path(self, name: str) -> Path | None:
        if not is_upload_object_name(name):
            return None
        return self._dir / name.removeprefix(UPLOAD_PREFIX)
