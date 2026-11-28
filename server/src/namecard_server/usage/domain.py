"""사용량 한도 규칙: 사용자별 하루·한 달 횟수, 운영 전체 하루 예산. 저장소 인터페이스.

돈은 정수 마이크로달러(100만분의 1달러)로 다룬다. 더할 때 오차가 없다.
하루와 한 달은 한국 시간으로 나눈다(docs/database.md 4절 5번). 한국은 서머타임이 없어 UTC+9로 고정한다.
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from enum import StrEnum
from typing import Protocol

KOREA = timezone(timedelta(hours=9))


class UsageKind(StrEnum):
    """한도를 세는 기능. 표의 CHECK와 같은 값이다."""

    SCAN = "scan"  # 명함 촬영 인식
    SUMMARY = "summary"  # 회의 요약(4단계)
    SPEECH = "speech"  # 음성을 글로 바꾸기(4단계). 한 번이 아니라 녹음 분(分)으로 센다


class LimitScope(StrEnum):
    DAY = "day"
    MONTH = "month"


@dataclass(frozen=True)
class Limits:
    """사용자 한 명의 한도. 0이면 처음부터 거절한다."""

    per_day: int
    per_month: int


@dataclass(frozen=True)
class Period:
    """한도를 세는 날과 달(한국 시간)."""

    day: date
    month_start: date


@dataclass(frozen=True)
class Reservation:
    """호출 전에 잡아 둔 사용량. 호출이 끝나면 settle로 실제 비용을 정산한다."""

    user_id: str
    kind: UsageKind
    period: Period
    reserved_micro_usd: int
    amount: int = 1  # 잡아 둔 횟수(녹음은 분)


class LimitExceeded(Exception):
    """사용자 한도를 다 썼다. retry_on: 다시 쓸 수 있는 날(한국 시간)."""

    def __init__(self, kind: UsageKind, scope: LimitScope, retry_on: date):
        super().__init__(f"{kind.value} {scope.value} 한도 초과")
        self.kind = kind
        self.scope = scope
        self.retry_on = retry_on


class BudgetExhausted(Exception):
    """운영 전체 하루 예산이 바닥났다. 한국 시간 다음 날 다시 쓸 수 있다."""

    def __init__(self, retry_on: date):
        super().__init__("운영 하루 예산 초과")
        self.retry_on = retry_on


def period_of(now: datetime) -> Period:
    """now(시간대가 있는 시각)가 속한 한국 시간의 날과 달."""
    day = now.astimezone(KOREA).date()
    return Period(day=day, month_start=day.replace(day=1))


def next_month_start(month_start: date) -> date:
    if month_start.month == 12:
        return date(month_start.year + 1, 1, 1)
    return date(month_start.year, month_start.month + 1, 1)


def retry_day(scope: LimitScope, period: Period) -> date:
    """한도에 걸렸을 때 다시 쓸 수 있는 날."""
    if scope == LimitScope.DAY:
        return period.day + timedelta(days=1)
    return next_month_start(period.month_start)


class UsageRepository(Protocol):
    def try_count(
        self, user_id: str, kind: UsageKind, period: Period, limits: Limits, amount: int = 1
    ) -> LimitScope | None:
        """하루 줄과 한 달 줄을 올린 뒤에도 한도 이하일 때만 amount씩 올린다. 둘 다 올렸으면 None.

        하나라도 한도에 걸리면 아무것도 올리지 않고 걸린 쪽(하루가 먼저)을 돌려준다.
        """
        ...

    def uncount(self, user_id: str, kind: UsageKind, period: Period, amount: int = 1) -> None:
        """try_count로 올린 amount를 되돌린다(0 밑으로는 내리지 않는다)."""
        ...

    def try_reserve(self, day: date, amount_micro_usd: int, cap_micro_usd: int) -> bool:
        """확정 금액 + 예약액 + amount가 cap 이하일 때만 예약액을 올린다."""
        ...

    def settle(self, day: date, reserved_micro_usd: int, actual_micro_usd: int) -> None:
        """예약액에서 reserved를 빼고 확정 금액에 actual을 더한다."""
        ...

    def erase_user(self, user_id: str) -> None:
        """계정 삭제용. 그 사용자의 사용 횟수 줄을 모두 지운다. 운영 예산은 사용자와 이어지지 않아 그대로 둔다."""
        ...

    def month_count(self, user_id: str, kind: UsageKind, month_start: date) -> int:
        """그 달 사용 횟수. 줄이 없으면 0."""
        ...

    def raise_month_count(self, user_id: str, kind: UsageKind, month_start: date, count: int) -> None:
        """그 달 사용 횟수를 count 이상으로 올린다(이미 더 크면 그대로 둔다)."""
        ...
