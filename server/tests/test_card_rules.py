"""도메인 규칙: 명함 저장 전 검증."""

import pytest

from namecard_server.cards.domain import (
    MAX_NOTES,
    CardFields,
    CardValidationError,
    NoteDraft,
    NoteSource,
    checked,
    checked_note_drafts,
    checked_note_text,
    normalize,
    validate,
)


def fields_of(errors):
    return [e.field for e in errors]


def test_name_or_company_required():
    assert fields_of(validate(CardFields())) == ["name"]
    assert validate(CardFields(name="홍길동")) == []
    assert validate(CardFields(company="가나다상사")) == []


@pytest.mark.parametrize("phone", ["010-1234-5678", "+82 10 1234 5678", "(02) 123-4567", "0212345678"])
def test_valid_phones(phone):
    assert validate(CardFields(name="a", phones=(phone,))) == []


@pytest.mark.parametrize("phone", ["123-45", "010-1234-ABCD", "전화 010", "+" + "1" * 21])
def test_invalid_phones(phone):
    assert fields_of(validate(CardFields(name="a", phones=(phone,)))) == ["phones[0]"]


def test_too_many_phones():
    phones = tuple("010-1234-567" + str(i % 10) for i in range(11))
    assert "phones" in fields_of(validate(CardFields(name="a", phones=phones)))


@pytest.mark.parametrize("email,ok", [("a@b.co", True), ("no-at.com", False), ("a@b", False), ("a @b.com", False)])
def test_email_shape(email, ok):
    errors = validate(CardFields(name="a", email=email))
    assert (errors == []) is ok


def test_length_limits():
    errors = validate(CardFields(name="가" * 101, address="주" * 301))
    assert fields_of(errors) == ["name", "address"]


def test_normalize_trims_and_drops_empty_phones():
    cleaned = normalize(CardFields(name="  홍길동 ", phones=("  ", " 010-1234-5678 ")))
    assert cleaned.name == "홍길동"
    assert cleaned.phones == ("010-1234-5678",)


def test_checked_raises_with_all_errors():
    with pytest.raises(CardValidationError) as info:
        checked(CardFields(email="bad", phones=("12",)))
    assert fields_of(info.value.errors) == ["name", "phones[0]", "email"]


def test_whitespace_only_name_counts_as_empty():
    with pytest.raises(CardValidationError):
        checked(CardFields(name="   "))


def test_nul_character_is_rejected():
    # 데이터베이스에 저장할 수 없는 문자라서 저장 전에 거절한다
    assert fields_of(validate(CardFields(name="홍\x00길동", title="a\x00"))) == ["name", "title"]


# --- 메모 규칙 ---


def test_note_text_is_trimmed():
    assert checked_note_text("  11/28 판교 세미나  ") == "11/28 판교 세미나"


@pytest.mark.parametrize("text", ["", "   ", "메" * 2001, "a\x00b"])
def test_invalid_note_text_is_rejected(text):
    with pytest.raises(CardValidationError) as info:
        checked_note_text(text)
    assert fields_of(info.value.errors) == ["text"]


def test_note_drafts_report_position_and_count():
    drafts = (NoteDraft("좋음"), NoteDraft("  "), NoteDraft("메" * 2001, NoteSource.HANDWRITING))
    with pytest.raises(CardValidationError) as info:
        checked_note_drafts(drafts)
    assert fields_of(info.value.errors) == ["notes[1]", "notes[2]"]

    with pytest.raises(CardValidationError) as info:
        checked_note_drafts(tuple(NoteDraft(f"메모{i}") for i in range(MAX_NOTES + 1)))
    assert fields_of(info.value.errors) == ["notes"]


def test_note_drafts_keep_source():
    cleaned = checked_note_drafts((NoteDraft(" 펜 글씨 ", NoteSource.HANDWRITING),))
    assert cleaned == (NoteDraft("펜 글씨", NoteSource.HANDWRITING),)
