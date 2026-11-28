"""운영용 녹음 저장소: Google Cloud Storage. 앱은 서버가 준 서명 주소(V4, PUT)로 녹음 파일을 직접 올린다.

- 서명 주소에는 형식(Content-Type)과 크기 범위(x-goog-content-length-range)를 함께 서명해, 다른 형식이나 큰 파일은
  저장소가 받지 않게 한다. 완료 알림 때 서버가 크기와 앞부분을 한 번 더 확인한다.
- Cloud Run에는 비밀 키 파일이 없다. 서명은 서버의 서비스 계정으로 IAM signBlob을 불러서 한다
  (signer_email에 서비스 계정 주소. 그 계정에 자기 자신에 대한 "서비스 계정 토큰 생성자" 권한이 있어야 한다).
- 서명 주소는 로그에 남기지 않는다.
- 남은 파일은 서버 정리 작업이 지우고, 저장소 수명 주기 규칙(recordings/ 폴더, 2일 뒤 삭제)으로 한 번 더 막는다.

google-cloud-storage는 이 저장소를 쓸 때만 불러온다(개발과 시험에는 필요 없다).
"""

import logging
from datetime import datetime
from pathlib import Path
from typing import Any

from namecard_server.recordings.domain import (
    UPLOAD_PREFIX,
    UploadedFile,
    UploadTarget,
    is_upload_object_name,
    upload_meeting_prefix,
)

logger = logging.getLogger("uvicorn.error")


class GcsUploadStore:
    def __init__(self, bucket: str, *, signer_email: str = "", client: Any = None):
        if client is None:
            from google.cloud import storage  # type: ignore[import-untyped,import-not-found,unused-ignore]

            client = storage.Client()
        self._client = client
        self._bucket_name = bucket
        self._bucket = client.bucket(bucket)
        self._signer_email = signer_email

    def target(self, name: str, media_type: str, max_bytes: int, expires_at: datetime) -> UploadTarget:
        self._check(name)
        headers = {"Content-Type": media_type, "x-goog-content-length-range": f"0,{max_bytes}"}
        kwargs: dict[str, Any] = {"version": "v4", "expiration": expires_at, "method": "PUT", "headers": headers}
        if self._signer_email:
            kwargs.update(service_account_email=self._signer_email, access_token=self._access_token())
        url = self._bucket.blob(name).generate_signed_url(**kwargs)
        return UploadTarget(url, "PUT", headers, expires_at)

    def stat(self, name: str) -> UploadedFile | None:
        self._check(name)
        blob = self._bucket.get_blob(name)
        if blob is None:
            return None
        return UploadedFile(int(blob.size or 0), str(blob.generation))

    def head(self, name: str, n: int, version: str) -> bytes:
        self._check(name)
        try:
            return bytes(self._blob(name, version).download_as_bytes(start=0, end=n - 1))
        except Exception as e:
            if _is_not_found(e):  # 그 판이 없다(지워졌거나 다시 올라옴)
                return b""
            raise

    def fetch(self, name: str, dest: Path, version: str) -> None:
        self._check(name)
        try:
            self._blob(name, version).download_to_filename(str(dest))
        except Exception as e:
            if _is_not_found(e):
                raise FileNotFoundError(name) from None
            raise

    def delete(self, name: str) -> None:
        if not is_upload_object_name(name):
            return
        try:
            self._bucket.blob(name).delete()
        except Exception as e:  # 없는 파일(NotFound) 포함. 남은 파일은 정리 작업과 수명 주기 규칙이 지운다
            if not _is_not_found(e):
                logger.warning("저장소의 녹음 파일을 지우지 못했습니다(다음 정리 때 다시 함): %s", type(e).__name__)

    def older_than(self, cutoff: datetime) -> list[str]:
        found = []
        for blob in self._client.list_blobs(self._bucket_name, prefix=UPLOAD_PREFIX):
            created = getattr(blob, "time_created", None)
            if is_upload_object_name(blob.name) and created is not None and created < cutoff:
                found.append(blob.name)
        return sorted(found)

    def delete_owner(self, owner_id: str) -> None:
        if not owner_id or "/" in owner_id:
            return
        for blob in self._client.list_blobs(self._bucket_name, prefix=f"{UPLOAD_PREFIX}{owner_id}/"):
            self.delete(blob.name)

    def delete_meeting(self, owner_id: str, meeting_id: str) -> None:
        try:
            prefix = upload_meeting_prefix(owner_id, meeting_id)
        except ValueError:
            return
        for blob in self._client.list_blobs(self._bucket_name, prefix=prefix):
            self.delete(blob.name)

    def _blob(self, name: str, version: str) -> Any:
        """그 판(generation)만 가리키는 파일. 같은 이름으로 다시 올라온 다른 내용은 읽지 않는다."""
        return self._bucket.blob(name, generation=int(version))

    @staticmethod
    def _check(name: str) -> None:
        if not is_upload_object_name(name):
            raise ValueError("녹음 파일 이름 모양이 아닙니다")

    def _access_token(self) -> str:
        """IAM signBlob에 쓸 서버 서비스 계정의 접근 토큰."""
        import google.auth.transport.requests

        credentials = self._client._credentials
        if not credentials.valid:
            credentials.refresh(google.auth.transport.requests.Request())
        return str(credentials.token)


def _is_not_found(e: Exception) -> bool:
    """google-cloud-storage의 "없음" 오류(404)인지. 라이브러리를 시험 때 불러오지 않으려고 이름과 코드로 본다."""
    return type(e).__name__ == "NotFound" or getattr(e, "code", None) == 404
