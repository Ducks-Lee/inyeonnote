"""PostgreSQL 사용량 저장소. 표: usage_counters, daily_budget (0010_usage.sql).

"한도보다 작을 때만 올리기"를 문장 하나(INSERT ... ON CONFLICT DO UPDATE ... WHERE)로 해서
동시에 온 요청이 같은 남은 양을 보고 둘 다 통과하지 않게 한다.
"""

from datetime import date

from namecard_server.shared.db import PostgresDatabase
from namecard_server.usage.domain import LimitScope, Limits, Period, UsageKind

# 줄이 없으면 amount로 만들고, 있으면 올린 뒤에도 한도 이하일 때만 amount 올린다. 올렸으면 한 줄을 돌려준다.
_COUNT = (
    "INSERT INTO usage_counters AS u (user_id, kind, period, period_start, count) "
    "SELECT %(user_id)s, %(kind)s, %(period)s, %(start)s, %(amount)s WHERE %(amount)s <= %(limit)s "
    "ON CONFLICT (user_id, kind, period, period_start) DO UPDATE SET count = u.count + %(amount)s "
    "WHERE u.count + %(amount)s <= %(limit)s RETURNING u.count"
)


class PostgresUsageRepository:
    def __init__(self, db: PostgresDatabase):
        self._db = db

    def try_count(
        self, user_id: str, kind: UsageKind, period: Period, limits: Limits, amount: int = 1
    ) -> LimitScope | None:
        # 하루 줄을 먼저 올리고, 한 달 줄이 걸리면 하루 줄을 되돌린다. 문장마다 "한도보다 작을 때만"이라 동시 요청에도
        # 한도를 넘지 않는다. (바깥 트랜잭션이 있으면 그 안에서 돈다. conn.transaction()을 쓰면 바깥 트랜잭션이
        # 아직 문장을 실행하지 않은 상태에서 따로 커밋해 버리므로 쓰지 않는다)
        with self._db.connection() as conn:
            for scope, start, limit in (
                (LimitScope.DAY, period.day, limits.per_day),
                (LimitScope.MONTH, period.month_start, limits.per_month),
            ):
                params = {
                    "user_id": user_id,
                    "kind": kind.value,
                    "period": scope.value,
                    "start": start,
                    "limit": limit,
                    "amount": amount,
                }
                if conn.execute(_COUNT, params).fetchone() is None:
                    if scope == LimitScope.MONTH:
                        conn.execute(
                            "UPDATE usage_counters SET count = GREATEST(count - %s, 0) WHERE user_id = %s "
                            "AND kind = %s AND period = 'day' AND period_start = %s",
                            (amount, user_id, kind.value, period.day),
                        )
                    return scope
        return None

    def uncount(self, user_id: str, kind: UsageKind, period: Period, amount: int = 1) -> None:
        with self._db.connection() as conn:
            conn.execute(
                "UPDATE usage_counters SET count = GREATEST(count - %s, 0) "
                "WHERE user_id = %s AND kind = %s AND count > 0 AND ((period = 'day' AND period_start = %s) "
                "OR (period = 'month' AND period_start = %s))",
                (amount, user_id, kind.value, period.day, period.month_start),
            )

    def try_reserve(self, day: date, amount_micro_usd: int, cap_micro_usd: int) -> bool:
        with self._db.connection() as conn:
            row = conn.execute(
                "INSERT INTO daily_budget AS b (day, reserved_micro_usd) "
                "SELECT %(day)s, %(amount)s WHERE %(amount)s <= %(cap)s "
                "ON CONFLICT (day) DO UPDATE SET reserved_micro_usd = b.reserved_micro_usd + %(amount)s "
                "WHERE b.spent_micro_usd + b.reserved_micro_usd + %(amount)s <= %(cap)s RETURNING b.day",
                {"day": day, "amount": amount_micro_usd, "cap": cap_micro_usd},
            ).fetchone()
            return row is not None

    def settle(self, day: date, reserved_micro_usd: int, actual_micro_usd: int) -> None:
        with self._db.connection() as conn:
            conn.execute(
                "INSERT INTO daily_budget AS b (day, spent_micro_usd) VALUES (%(day)s, %(actual)s) "
                "ON CONFLICT (day) DO UPDATE SET "
                "reserved_micro_usd = GREATEST(0, b.reserved_micro_usd - %(reserved)s), "
                "spent_micro_usd = b.spent_micro_usd + %(actual)s",
                {"day": day, "reserved": reserved_micro_usd, "actual": actual_micro_usd},
            )

    def month_count(self, user_id: str, kind: UsageKind, month_start: date) -> int:
        with self._db.connection() as conn:
            row = conn.execute(
                "SELECT count FROM usage_counters WHERE user_id = %s AND kind = %s AND period = 'month' "
                "AND period_start = %s",
                (user_id, kind.value, month_start),
            ).fetchone()
        return row["count"] if row else 0

    def raise_month_count(self, user_id: str, kind: UsageKind, month_start: date, count: int) -> None:
        with self._db.connection() as conn:
            conn.execute(
                "INSERT INTO usage_counters AS u (user_id, kind, period, period_start, count) "
                "VALUES (%s, %s, 'month', %s, %s) "
                "ON CONFLICT (user_id, kind, period, period_start) DO UPDATE SET count = GREATEST(u.count, EXCLUDED.count)",
                (user_id, kind.value, month_start, count),
            )

    def erase_user(self, user_id: str) -> None:
        with self._db.connection() as conn:
            conn.execute("DELETE FROM usage_counters WHERE user_id = %s", (user_id,))
