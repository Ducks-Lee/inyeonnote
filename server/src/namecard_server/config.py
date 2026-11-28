"""설정. 환경 변수(또는 .env 파일)에서 읽는다. 비밀값은 코드에 넣지 않는다."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="NAMECARD_", env_file=".env", extra="ignore")

    # 실행 환경 이름: local, test, production
    environment: str = "local"
