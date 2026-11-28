"""도메인: 같은 사람 명함 합치기의 계획(칸 선택, 전화번호, 예전 정보 메모)과 후보 찾기 규칙."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from namecard_server.cards.domain import (
    MAX_PHONES,
    MERGE_UNDO_DAYS,
    Card,
    CardFields,
    CardValidationError,
    CandidateStrength,
    MergeRecord,
    MergeRequest,
    MergeSide,
    NoteSource,
    UndoStatus,
    find_merge_candidates,
    merge_undo_state,
    phone_key,
    plan_merge,
)

T0 = datetime(2026, 11, 1, tzinfo=UTC)
NOW = datetime(2026, 11, 28, 9, 0, tzinfo=UTC)


def card(card_id: str, at: datetime = T0, version: int = 1, **fields) -> Card:
    return Card(
        id=card_id,
        owner_id="u1",
        fields=CardFields(**{"name": "홍길동", **fields}),
        created_at=at,
        updated_at=at,
        version=version,
    )


def plan(first: Card, second: Card, **kwargs):
    request = MergeRequest(first.id, first.version, second.id, second.version, **kwargs)
    return plan_merge(first, second, request, merge_id="m1", past_info_note_id="p1", now=NOW)


def test_keeps_earlier_card_and_prefers_newer_values():
    old = card("b", T0, company="옛회사", title="대리", address="서울")
    new = card("a", T0 + timedelta(days=1), version=3, company="새회사", title="")
    result = plan(new, old)  # 요청 순서와 상관없이 먼저 저장한 명함을 남긴다
    assert (result.target_id, result.target_version) == ("b", 1)
    assert (result.source_id, result.source_version) == ("a", 3)
    assert result.fields.company == "새회사"
    assert result.fields.title == "대리"  # 새 명함 칸이 비어 있으면 예전 명함 값
    assert result.fields.address == "서울"
    assert result.undo_until == NOW + timedelta(days=MERGE_UNDO_DAYS)
    note = result.past_info_note
    assert note is not None and note.card_id == "b" and note.source == NoteSource.MERGED and note.id == "p1"
    assert "회사: 옛회사" in note.text
    assert "직함" not in note.text  # 버려진 값이 빈 칸이면 적지 않는다


def test_same_created_at_keeps_smaller_id():
    result = plan(card("z"), card("a"))
    assert result.target_id == "a"


def test_choices_pick_each_field():
    first = card("a", T0, company="A사", email="a@x.com")
    second = card("b", T0 + timedelta(days=1), company="B사", email="b@x.com")
    result = plan(first, second, choices=(("company", MergeSide.FIRST), ("email", MergeSide.SECOND)))
    assert (result.fields.company, result.fields.email) == ("A사", "b@x.com")
    assert result.past_info_note is not None
    assert "회사: B사" in result.past_info_note.text
    assert "이메일: a@x.com" in result.past_info_note.text


def test_no_past_info_note_when_nothing_dropped():
    result = plan(card("a", company="같음"), card("b", T0 + timedelta(days=1), company="같음"))
    assert result.past_info_note is None


def test_phones_are_unioned_without_duplicates():
    old = card("a", phones=("010-1234-5678", "02-111-2222"))
    new = card("b", T0 + timedelta(days=1), phones=("+82 10-1234-5678", "031-333-4444"))
    result = plan(old, new)
    assert result.fields.phones == ("+82 10-1234-5678", "031-333-4444", "02-111-2222")
    assert result.past_info_note is None


def test_too_many_phones_require_choice():
    old = card("a", phones=tuple(f"02-100-{i:04d}" for i in range(6)))
    new = card("b", T0 + timedelta(days=1), phones=tuple(f"02-200-{i:04d}" for i in range(6)))
    with pytest.raises(CardValidationError) as e:
        plan(old, new)
    assert e.value.errors[0].field == "phones"
    keep = tuple(f"02-100-{i:04d}" for i in range(MAX_PHONES))[:4]
    result = plan(old, new, phones=keep)
    assert result.fields.phones == keep
    assert result.past_info_note is not None and "02-200-0000" in result.past_info_note.text


def test_chosen_phones_are_checked_like_card_phones():
    # 숫자만 보면 두 명함의 번호와 같아도, 보낸 값에 쓸 수 없는 글자가 있으면 거절한다
    old = card("a", phones=("010-1234-5678",))
    new = card("b", T0 + timedelta(days=1))
    with pytest.raises(CardValidationError) as e:
        plan(old, new, phones=("010-1234\x00-5678",))
    assert e.value.errors[0].field == "phones[0]"


def test_chosen_phones_must_come_from_the_two_cards():
    with pytest.raises(CardValidationError):
        plan(card("a", phones=("010-1111-2222",)), card("b", T0 + timedelta(days=1)), phones=("010-9999-9999",))


def test_merged_fields_are_validated():
    # 두 명함 모두 이름과 회사가 비어 있게 고르면 등록 규칙(이름이나 회사 중 하나는 필요)에 걸린다
    first = card("a", name="", company="A사")
    second = card("b", T0 + timedelta(days=1), name="", company="")
    with pytest.raises(CardValidationError):
        plan(first, second, choices=(("company", MergeSide.SECOND),))


def test_phone_key():
    assert phone_key("+82 10-1234-5678") == phone_key("010.1234.5678") == "01012345678"
    assert phone_key("+82 (0)2-123-4567") == "021234567"


def test_undo_state():
    record = MergeRecord(
        id="m1", owner_id="u1", target_card_id="a", source_card_id="b", source_snapshot=card("b"),
        target_before=CardFields(name="홍길동"), target_version_after=2, moved_note_ids=(), past_info_note_id=None,
        created_at=NOW, undo_until=NOW + timedelta(days=30),
    )
    assert merge_undo_state(record, NOW + timedelta(days=30)) is None  # 기한 당일 그 시각까지는 된다
    assert merge_undo_state(record, NOW + timedelta(days=30, seconds=1)) == UndoStatus.EXPIRED
    assert merge_undo_state(replace(record, undone_at=NOW), NOW) == UndoStatus.ALREADY_UNDONE


# --- 후보 찾기 ---


def test_candidates_by_mobile_email_and_name_company():
    me = card("me", name="홍길동", company="가나", phones=("010-1234-5678",), email="Hong@x.com")
    by_phone = card("p", T0, name="홍 길동", phones=("+82 10-1234-5678",))
    by_phone_other_name = card("q", T0, name="김철수", phones=("01012345678",))
    by_email = card("e", T0, name="", company="다른곳", email="hong@x.com ")
    by_name = card("n", T0, name="홍길동", company="가 나")
    unrelated = card("u", T0, name="이몽룡", company="가나")
    found = find_merge_candidates(me, [me, by_phone, by_phone_other_name, by_email, by_name, unrelated])
    by_id = {c.card.id: c for c in found}
    assert set(by_id) == {"p", "q", "e", "n"}
    assert by_id["p"].strength == CandidateStrength.STRONG
    assert by_id["q"].reasons == ("휴대폰 번호가 같아요", "이름은 달라요")
    assert by_id["e"].reasons == ("이메일이 같아요",)
    assert by_id["n"].strength == CandidateStrength.MEDIUM
    assert [c.strength for c in found][-1] == CandidateStrength.MEDIUM  # 강한 후보가 앞


def test_landline_and_shared_email_are_not_candidates():
    me = card("me", name="홍길동", phones=("02-123-4567",), email="info@company.com")
    other = card("o", name="김철수", phones=("02-123-4567",), email="info@company.com")
    assert find_merge_candidates(me, [other]) == []


def test_name_alone_is_not_a_candidate():
    me = card("me", name="홍길동", company="")
    assert find_merge_candidates(me, [card("o", name="홍길동", company="")]) == []


def test_other_owner_is_never_a_candidate():
    me = card("me", phones=("010-1234-5678",))
    other = replace(card("o", phones=("010-1234-5678",)), owner_id="u2")
    assert find_merge_candidates(me, [other]) == []


def test_at_most_five_newest_first():
    me = card("me", phones=("010-1234-5678",))
    others = [card(f"c{i}", T0 + timedelta(hours=i), phones=("010-1234-5678",)) for i in range(7)]
    found = find_merge_candidates(me, others)
    assert [c.card.id for c in found] == ["c6", "c5", "c4", "c3", "c2"]
