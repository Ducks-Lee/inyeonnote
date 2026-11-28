"""사용량 모듈의 공개 창구. 다른 모듈과 main.py는 여기에 내보낸 것만 쓴다.

유료 AI를 부르는 모듈(명함 촬영 인식 등)은 부르기 전에 reserve로 사용자 한도와 운영 예산을 잡고,
끝나면 settle로 실제 비용을 정산한다.

모듈 안의 계층: api.py(표현) → application.py(응용) → domain.py(도메인), infra/(인프라) → domain.py
"""

from namecard_server.shared.db import PostgresDatabase
from namecard_server.usage.api import install_error_handlers
from namecard_server.usage.application import UsageService
from namecard_server.usage.domain import BudgetExhausted, LimitExceeded, Limits, Reservation, UsageKind
from namecard_server.usage.infra.memory import InMemoryUsageRepository
from namecard_server.usage.infra.postgres import PostgresUsageRepository
from namecard_server.usage.infra.settings import UsageSettings

__all__ = [
    "BudgetExhausted",
    "LimitExceeded",
    "Reservation",
    "UsageKind",
    "UsageService",
    "UsageSettings",
    "create_usage_service",
    "install_error_handlers",
]


def create_usage_service(db: PostgresDatabase | None, settings: UsageSettings | None = None) -> UsageService:
    """사용량 서비스를 조립한다. db가 있으면 PostgreSQL 저장소, 없으면 메모리 저장소."""
    settings = settings or UsageSettings()
    limits = {
        UsageKind.SCAN: Limits(settings.scan_daily_limit, settings.scan_monthly_limit),
        # 녹음은 분으로 센다(결정 기록 009)
        UsageKind.SPEECH: Limits(settings.speech_daily_minutes, settings.speech_monthly_minutes),
        # 회의 요약은 녹음 한 건의 요약(나눠 요약해도 한 번)을 한 번으로 센다. [요약 다시 하기]도 센다
        UsageKind.SUMMARY: Limits(settings.summary_daily_limit, settings.summary_monthly_limit),
    }
    if db is None:
        return UsageService(InMemoryUsageRepository(), limits, settings.daily_budget_micro_usd())
    return UsageService(
        PostgresUsageRepository(db), limits, settings.daily_budget_micro_usd(), transaction=db.transaction
    )
