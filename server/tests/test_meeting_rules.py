"""회의 기록 입력 규칙 테스트(도메인만, 저장소 없이)."""

from datetime import UTC, datetime, timedelta, timezone

import pytest

from namecard_server.meetings.domain import MeetingChanges, MeetingDraft, MeetingValidationError, checked, is_time_zone

KST = timezone(timedelta(hours=9))
START = datetime(2026, 12, 1, 14, 0, tzinfo=KST)


def draft(**kw) -> MeetingDraft:
    base = dict(title="단가 협의", starts_at=START, ends_at=START + timedelta(hours=1), time_zone="Asia/Seoul")
    return MeetingDraft(**{**base, **kw})


def fields_of(exc: pytest.ExceptionInfo[MeetingValidationError]) -> list[str]:
    return [e.field for e in exc.value.errors]


def test_cleans_title_times_and_attendees():
    result = checked(draft(title="  단가 협의 ", attendee_ids=("c2", "c1", "c2")))
    assert result.title == "단가 협의"
    assert result.starts_at == datetime(2026, 12, 1, 5, 0, tzinfo=UTC)  # UTC로 바꿔 저장한다
    assert result.starts_at.tzinfo == UTC
    assert result.attendee_ids == ("c1", "c2")  # 중복을 빼고 정렬


def test_collects_all_errors():
    with pytest.raises(MeetingValidationError) as exc:
        checked(draft(title=" ", ends_at=START - timedelta(minutes=1), time_zone="Mars/Base"))
    assert fields_of(exc) == ["title", "ends_at", "time_zone"]


def test_rejects_naive_times_and_long_meetings():
    with pytest.raises(MeetingValidationError) as exc:
        checked(draft(starts_at=datetime(2026, 12, 1, 14, 0), ends_at=datetime(2026, 12, 1, 15, 0)))
    assert fields_of(exc) == ["starts_at"]
    with pytest.raises(MeetingValidationError) as exc:
        checked(draft(ends_at=START + timedelta(days=7, seconds=1)))
    assert fields_of(exc) == ["ends_at"]
    assert checked(draft(ends_at=START)).ends_at == checked(draft(ends_at=START)).starts_at  # 시작과 같아도 된다


def test_length_limits():
    with pytest.raises(MeetingValidationError) as exc:
        checked(draft(title="가" * 201, body="a" * 20001, summary="a" * 5001, attendee_ids=tuple(f"c{i}" for i in range(51))))
    assert fields_of(exc) == ["title", "body", "summary", "attendee_ids"]


@pytest.mark.parametrize("name", ["Asia/Seoul", "UTC", "America/New_York"])
def test_time_zone_names(name):
    assert is_time_zone(name)


@pytest.mark.parametrize("name", ["", "Asia/Nowhere", "../etc/passwd", "/etc/localtime", "a" * 65, "Asia\\Seoul"])
def test_bad_time_zone_names(name):
    assert not is_time_zone(name)


def test_changes_keep_unsent_fields():
    base = checked(draft(body="본문", attendee_ids=("c1",)))
    changed = MeetingChanges(title="새 제목", attendee_ids=()).applied_to(base)
    assert (changed.title, changed.body, changed.attendee_ids) == ("새 제목", "본문", ())
