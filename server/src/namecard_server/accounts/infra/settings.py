"""계정 모듈 설정. 환경 변수(또는 .env)에서 읽는다.

- NAMECARD_GOOGLE_CLIENT_IDS: 구글 로그인 client ID. 여러 개면 쉼표로 구분한다.
  비어 있으면 구글 로그인 주소는 503(로그인 설정 없음)을 돌려준다. 이미 발급한 토큰 확인은 계속 된다.
- NAMECARD_SESSION_TTL_DAYS: 서버 로그인 토큰 유효 기간(일). 기본 30일.
"""

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class AccountSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="NAMECARD_", env_file=".env", extra="ignore")

    google_client_ids: str = ""
    session_ttl_days: int = Field(default=30, ge=1, le=365)

    def client_id_list(self) -> list[str]:
        return [c.strip() for c in self.google_client_ids.split(",") if c.strip()]
