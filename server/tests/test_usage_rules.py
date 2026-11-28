"""사용량 규칙: 한국 시간으로 날과 달 나누기, 다시 쓸 수 있는 날."""

from datetime import UTC, date, datetime

from namecard_server.usage.domain import LimitScope, Period, next_month_start, period_of, retry_day


def test_day_is_korean_time():
    # UTC 11월 30일 15:00 = 한국 12월 1일 00:00
    assert period_of(datetime(2026, 11, 30, 14, 59, tzinfo=UTC)) == Period(date(2026, 11, 30), date(2026, 11, 1))
    assert period_of(datetime(2026, 11, 30, 15, 0, tzinfo=UTC)) == Period(date(2026, 12, 1), date(2026, 12, 1))


def test_next_month_start_wraps_year():
    assert next_month_start(date(2026, 12, 1)) == date(2027, 1, 1)
    assert next_month_start(date(2027, 1, 1)) == date(2027, 2, 1)


def test_retry_day():
    period = Period(date(2026, 11, 28), date(2026, 11, 1))
    assert retry_day(LimitScope.DAY, period) == date(2026, 11, 29)
    assert retry_day(LimitScope.MONTH, period) == date(2026, 12, 1)
