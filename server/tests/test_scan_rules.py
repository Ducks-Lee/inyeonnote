"""촬영 인식 규칙: AI 응답 다듬기, 비용 계산, 사진 확인."""

import pytest

from namecard_server.cards.domain import (
    MAX_SCAN_IMAGE_BYTES,
    ModelPrice,
    ScanImageInvalid,
    TokenUsage,
    check_scan_image,
    clean_reading,
    cost_micro_usd,
)

HAIKU = ModelPrice(0.10, 0.50, cache_read_multiplier=0.1)


def test_clean_reading_trims_and_maps_fields():
    reading = clean_reading(
        {
            "name": " 김민수 ",
            "company": "한빛물산",
            "department": "구매팀",
            "title": "과장",
            "phones": ["M. 010.2345.6789", "T: 02-555-1234"],
            "email": "minsu@hanbit.co.kr",
            "address": "서울 강남구",
            "website": "www.hanbit.co.kr",
            "handwriting": "11/20 코엑스\n견적 요청 ",
            "other": "F. 02-555-1235",
        }
    )
    f = reading.fields
    assert (f.name, f.company, f.department, f.title) == ("김민수", "한빛물산", "구매팀", "과장")
    assert f.phones == ("010-2345-6789", "02-555-1234")
    assert reading.handwriting == "11/20 코엑스\n견적 요청"
    assert reading.other == "F. 02-555-1235"


def test_phone_extension_is_cut_and_kept_in_other():
    reading = clean_reading({"phones": ["031-123-4567 (내선 210)"]})
    assert reading.fields.phones == ("031-123-4567",)
    assert reading.other == "031-123-4567 (내선 210)"


def test_bad_phone_and_email_move_to_other():
    reading = clean_reading({"phones": ["카카오톡 minsu", "12"], "email": "minsu at hanbit"})
    assert reading.fields.phones == ()
    assert reading.fields.email == ""
    assert reading.other.splitlines() == ["카카오톡 minsu", "12", "minsu at hanbit"]


def test_duplicate_phones_once_and_at_most_ten():
    phones = ["010-1111-2222", "+82 10 1111 2222"] + [f"02-555-{1000 + i}" for i in range(12)]
    reading = clean_reading({"phones": phones})
    assert reading.fields.phones[0] == "010-1111-2222"
    assert len(reading.fields.phones) == 10
    assert len(reading.other.splitlines()) == 3  # 10개를 넘은 번호


def test_wrong_types_and_long_values_are_safe():
    reading = clean_reading({"name": 3, "phones": "010-1234-5678", "company": "가" * 500, "handwriting": "\x00메모"})
    assert reading.fields.name == ""
    assert reading.fields.phones == ()
    assert len(reading.fields.company) == 100
    assert reading.handwriting == "메모"


def test_cost_rounds_up_to_micro_usd():
    # 실측 한 장(긴 변 1024): 입력 859, 캐시 읽기 686, 출력 173
    usage = TokenUsage(input_tokens=859, cache_read_tokens=686, output_tokens=173)
    assert cost_micro_usd(usage, HAIKU) == 180  # 85.9 + 6.86 + 86.5 = 179.26 → 180
    assert cost_micro_usd(TokenUsage(cache_write_tokens=686), HAIKU) == 86  # 686 × 0.1 × 1.25 = 85.75
    assert cost_micro_usd(TokenUsage(), HAIKU) == 0


def test_check_scan_image():
    check_scan_image(b"\xff\xd8jpeg", "image/jpeg")
    with pytest.raises(ScanImageInvalid) as empty:
        check_scan_image(b"", "image/jpeg")
    assert empty.value.code == "empty_image"
    with pytest.raises(ScanImageInvalid) as big:
        check_scan_image(b"x" * (MAX_SCAN_IMAGE_BYTES + 1), "image/jpeg")
    assert big.value.code == "image_too_large"
    with pytest.raises(ScanImageInvalid) as kind:
        check_scan_image(b"GIF89a", "image/gif")
    assert kind.value.code == "unsupported_image"
