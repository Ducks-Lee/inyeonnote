"""사용량 흐름: 유료 AI를 부르기 전에 한도와 예산을 잡고, 끝나면 실제 비용으로 정산한다."""

from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from datetime import UTC, date, datetime, timedelta

from namecard_server.usage.domain import (
    BudgetExhausted,
    Limits,
    LimitExceeded,
    Period,
    Reservation,
    UsageKind,
    UsageRepository,
    period_of,
    retry_day,
)


def _now() -> datetime:
    return datetime.now(UTC)


class UsageService:
    def __init__(
        self,
        repository: UsageRepository,
        limits: dict[UsageKind, Limits],
        daily_budget_micro_usd: int,
        *,
        clock: Callable[[], datetime] = _now,
        transaction: Callable[[], AbstractContextManager[None]] = nullcontext,
    ):
        self._repo = repository
        self._limits = limits
        self._budget = daily_budget_micro_usd
        self._clock = clock
        self._transaction = transaction

    def reserve(self, user_id: str, kind: UsageKind, max_cost_micro_usd: int, amount: int = 1) -> Reservation:
        """사용자 한도 amount(보통 1회, 녹음은 분)와 운영 예산(이번 호출의 예상 최대 비용)을 함께 잡는다.

        둘 중 하나라도 걸리면 아무것도 잡지 않고 LimitExceeded나 BudgetExhausted를 낸다.
        "남았나 확인"과 "차감"을 한 문장으로 해서 동시에 온 요청이 같은 남은 양을 보고 둘 다 통과하지 않게 한다.
        """
        period = period_of(self._clock())
        limits = self._limits.get(kind, Limits(0, 0))
        with self._transaction():
            exceeded = self._repo.try_count(user_id, kind, period, limits, amount)
            if exceeded is not None:
                raise LimitExceeded(kind, exceeded, retry_day(exceeded, period))
            # 비용이 없는 호출(로컬 모델)은 운영 예산을 잡지 않는다
            if max_cost_micro_usd > 0 and not self._repo.try_reserve(period.day, max_cost_micro_usd, self._budget):
                # PostgreSQL에서는 예외로 트랜잭션 전체가 되돌아간다. 메모리 저장소를 위해 직접 되돌린다
                self._repo.uncount(user_id, kind, period, amount)
                raise BudgetExhausted(period.day + timedelta(days=1))
        return Reservation(user_id, kind, period, max_cost_micro_usd, amount)

    def check(self, user_id: str, kind: UsageKind, amount: int = 1) -> None:
        """amount를 지금 쓸 수 있는지 확인만 한다. 넘으면 LimitExceeded. 아무것도 차감하지 않는다.

        같은 트랜잭션 안에서 잡았다가 바로 되돌리므로, 중간에 서버가 꺼져도 차감이 남지 않는다.
        (예: 녹음을 저장소에 올리기 전에 한도를 먼저 알려 줄 때. 실제 차감은 올리기가 끝난 뒤 reserve로 한다)
        """
        period = period_of(self._clock())
        limits = self._limits.get(kind, Limits(0, 0))
        with self._transaction():
            exceeded = self._repo.try_count(user_id, kind, period, limits, amount)
            if exceeded is not None:
                raise LimitExceeded(kind, exceeded, retry_day(exceeded, period))
            self._repo.uncount(user_id, kind, period, amount)

    def month_snapshot(self, user_id: str, kind: UsageKind = UsageKind.SCAN) -> tuple[date, int]:
        """계정을 완전히 지울 때 남길 기록용. (이번 달 1일, 이번 달 사용 횟수)."""
        month_start = period_of(self._clock()).month_start
        return month_start, self._repo.month_count(user_id, kind, month_start)

    def carry_over_month(self, user_id: str, month_start: date, count: int, kind: UsageKind = UsageKind.SCAN) -> None:
        """지운 계정과 같은 구글 계정으로 다시 가입했을 때 지운 달의 사용 횟수를 이어받는다.

        이번 달에 지운 계정일 때만 이어받는다. 지난달 이전이면 이미 새 달의 한도라 이어받을 것이 없다.
        하루 한도는 이어받지 않는다.
        """
        if count <= 0 or month_start != period_of(self._clock()).month_start:
            return
        self._repo.raise_month_count(user_id, kind, month_start, count)

    def erase_owner(self, user_id: str) -> None:
        """계정 삭제용. 그 사용자의 사용 횟수를 지운다. 계정 모듈이 계정 삭제 트랜잭션 안에서 부른다."""
        self._repo.erase_user(user_id)

    def refund(self, user_id: str, kind: UsageKind, day: date, amount: int) -> None:
        """예약 정보를 잃은 뒤(서버가 다시 켜짐 등) 사용자 탓이 아닌 실패로 끝난 사용량을 돌려준다. day는 예약한 날."""
        if amount <= 0:
            return
        with self._transaction():
            self._repo.uncount(user_id, kind, Period(day, day.replace(day=1)), amount)

    def settle(self, reservation: Reservation, actual_micro_usd: int, *, refund_count: bool = False) -> None:
        """예약을 실제 비용으로 바꾼다. 자정을 넘겨도 예약한 날로 정산한다.

        refund_count: 사용자 탓이 아닌 실패(AI에 닿지 못했거나 닿았는지 모름)일 때 True. 잡아 둔 사용자 한도를 돌려준다.
        """
        # 잠금 순서를 reserve와 같게(사용자 횟수 → 운영 예산) 한다. 순서가 반대면 같은 사용자의 새 요청과 정산이
        # 서로의 잠금을 기다려 PostgreSQL이 한쪽을 실패시킨다(교착)
        with self._transaction():
            if refund_count:
                self._repo.uncount(reservation.user_id, reservation.kind, reservation.period, reservation.amount)
            if reservation.reserved_micro_usd > 0 or actual_micro_usd > 0:
                self._repo.settle(reservation.period.day, reservation.reserved_micro_usd, max(0, actual_micro_usd))
