"""메모리 사용량 저장소. 데이터베이스 없이 서버를 켤 때와 테스트에 쓴다. 잠금으로 동시 요청을 막는다."""

import threading
from datetime import date

from namecard_server.usage.domain import LimitScope, Limits, Period, UsageKind


class InMemoryUsageRepository:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        # (사용자, 기능, "day" 또는 "month", 시작일) → 횟수
        self.counts: dict[tuple[str, str, str, date], int] = {}
        # 날 → [예약액, 확정 금액]
        self.budget: dict[date, list[int]] = {}

    def try_count(
        self, user_id: str, kind: UsageKind, period: Period, limits: Limits, amount: int = 1
    ) -> LimitScope | None:
        day_key = (user_id, kind.value, LimitScope.DAY.value, period.day)
        month_key = (user_id, kind.value, LimitScope.MONTH.value, period.month_start)
        with self._lock:
            if self.counts.get(day_key, 0) + amount > limits.per_day:
                return LimitScope.DAY
            if self.counts.get(month_key, 0) + amount > limits.per_month:
                return LimitScope.MONTH
            self.counts[day_key] = self.counts.get(day_key, 0) + amount
            self.counts[month_key] = self.counts.get(month_key, 0) + amount
            return None

    def uncount(self, user_id: str, kind: UsageKind, period: Period, amount: int = 1) -> None:
        with self._lock:
            for key in (
                (user_id, kind.value, LimitScope.DAY.value, period.day),
                (user_id, kind.value, LimitScope.MONTH.value, period.month_start),
            ):
                self.counts[key] = max(0, self.counts.get(key, 0) - amount)

    def try_reserve(self, day: date, amount_micro_usd: int, cap_micro_usd: int) -> bool:
        with self._lock:
            reserved, spent = self.budget.get(day, [0, 0])
            if spent + reserved + amount_micro_usd > cap_micro_usd:
                return False
            self.budget[day] = [reserved + amount_micro_usd, spent]
            return True

    def settle(self, day: date, reserved_micro_usd: int, actual_micro_usd: int) -> None:
        with self._lock:
            reserved, spent = self.budget.get(day, [0, 0])
            self.budget[day] = [max(0, reserved - reserved_micro_usd), spent + actual_micro_usd]

    def month_count(self, user_id: str, kind: UsageKind, month_start: date) -> int:
        with self._lock:
            return self.counts.get((user_id, kind.value, LimitScope.MONTH.value, month_start), 0)

    def raise_month_count(self, user_id: str, kind: UsageKind, month_start: date, count: int) -> None:
        key = (user_id, kind.value, LimitScope.MONTH.value, month_start)
        with self._lock:
            self.counts[key] = max(self.counts.get(key, 0), count)

    def erase_user(self, user_id: str) -> None:
        with self._lock:
            for key in [k for k in self.counts if k[0] == user_id]:
                del self.counts[key]
