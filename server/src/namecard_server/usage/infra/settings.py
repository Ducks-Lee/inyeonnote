"""사용량 한도 설정. 환경 변수(또는 .env)에서 읽는다.

- NAMECARD_SCAN_DAILY_LIMIT: 사용자 한 명의 하루 촬영 인식 횟수. 기본 30.
- NAMECARD_SCAN_MONTHLY_LIMIT: 사용자 한 명의 한 달 촬영 인식 횟수. 기본 300.
- NAMECARD_DAILY_BUDGET_USD: 운영 전체 하루 AI 예산(달러). 기본 2.0. 구글 계정을 여러 개 만들어
  사용자 한도를 피해도 요금이 끝없이 늘지 않게 막는 마지막 장치다. 0이면 유료 AI를 부르지 않는다.
"""

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class UsageSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="NAMECARD_", env_file=".env", extra="ignore")

    scan_daily_limit: int = Field(default=30, ge=0, le=10_000)
    scan_monthly_limit: int = Field(default=300, ge=0, le=100_000)
    daily_budget_usd: float = Field(default=2.0, ge=0, le=10_000)

    def daily_budget_micro_usd(self) -> int:
        return round(self.daily_budget_usd * 1_000_000)
