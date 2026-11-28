"""설정. 환경 변수(또는 .env 파일)에서 읽는다. 비밀값은 코드에 넣지 않는다."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="NAMECARD_", env_file=".env", extra="ignore")

    # 실행 환경 이름: local, dev, test, production
    # "dev"일 때만 로그인 토큰 없이 시험 사용자(X-Dev-User)로 동작한다(accounts/api.py). 기본값은 dev가 아니다.
    environment: str = "local"

    # PostgreSQL 접속 주소(NAMECARD_DATABASE_URL). 없으면 메모리 저장소를 쓴다(서버를 끄면 내용이 사라짐).
    database_url: str | None = None
