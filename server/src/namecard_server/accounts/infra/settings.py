"""계정 모듈 설정. 환경 변수(또는 .env)에서 읽는다.

- NAMECARD_GOOGLE_CLIENT_IDS: 구글 로그인 client ID. 여러 개면 쉼표로 구분한다.
  비어 있으면 구글 로그인 주소는 503(로그인 설정 없음)을 돌려준다. 이미 발급한 토큰 확인은 계속 된다.
- NAMECARD_GOOGLE_WEB_CLIENT_ID: 웹 계정 삭제 페이지(/account/delete)의 구글 로그인 버튼에 쓰는 웹 client ID.
  NAMECARD_GOOGLE_CLIENT_IDS에도 들어 있어야 확인증이 통과한다. 비어 있으면 페이지는 앱에서 지우는 방법만 안내한다.
  구글 클라우드 콘솔에서 이 client ID의 "승인된 자바스크립트 원본"에 서버 주소를 넣어야 버튼이 동작한다.
- NAMECARD_SESSION_TTL_DAYS: 서버 로그인 토큰 유효 기간(일). 기본 30일.
- NAMECARD_ACCOUNT_DELETION_GRACE_DAYS: 계정 삭제를 요청한 뒤 완전히 지우기까지 기다리는 기간(일). 기본 30일.
- NAMECARD_DELETED_ACCOUNT_RETENTION_DAYS: 완전히 지운 계정의 최소 기록을 두는 기간(일). 기본 365일.
"""

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class AccountSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="NAMECARD_", env_file=".env", extra="ignore")

    google_client_ids: str = ""
    google_web_client_id: str = ""
    session_ttl_days: int = Field(default=30, ge=1, le=365)
    account_deletion_grace_days: int = Field(default=30, ge=1, le=365)
    deleted_account_retention_days: int = Field(default=365, ge=1, le=3650)

    def client_id_list(self) -> list[str]:
        return [c.strip() for c in self.google_client_ids.split(",") if c.strip()]
