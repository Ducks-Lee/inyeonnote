"""명함 촬영 인식 설정. 환경 변수(또는 .env)에서 읽는다.

- NAMECARD_ANTHROPIC_API_KEY: Claude API 키. 비어 있으면 인식 기능만 꺼지고(503 scan_unavailable) 서버는 켜진다.
  값은 로그, 오류 문구, 응답에 넣지 않는다(SecretStr이라 출력해도 가려진다).
- NAMECARD_SCAN_MODEL: 인식에 쓸 모델. 기본 claude-haiku-5-5(가장 싼 모델). 값을 아는 모델만 받는다(비용 계산 때문).
- NAMECARD_SCAN_MAX_IMAGE_EDGE: AI에 보내기 전 사진의 긴 변 상한(픽셀). 사진 요금은 넓이에 비례한다.
- NAMECARD_SCAN_TIMEOUT_SECONDS: AI 응답을 기다리는 최대 시간(초).
"""

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class RecognitionSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="NAMECARD_", env_file=".env", extra="ignore")

    anthropic_api_key: SecretStr = SecretStr("")
    scan_model: str = "claude-haiku-5-5"
    scan_max_image_edge: int = Field(default=1024, ge=320, le=4000)
    scan_timeout_seconds: float = Field(default=30.0, gt=0, le=120)

    def api_key(self) -> str | None:
        value = self.anthropic_api_key.get_secret_value().strip()
        return value or None
