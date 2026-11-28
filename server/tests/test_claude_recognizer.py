"""Claude 인식기: 요청 모양(요금 줄이기 설정), 응답 해석, 오류 처리, 사진 줄이기. 네트워크를 쓰지 않는다."""

import io
import json
from types import SimpleNamespace

import anthropic
import httpx2 as httpx
import pytest
from PIL import Image

from namecard_server.cards.domain import ScanImageInvalid, ScanStatus
from namecard_server.cards.infra.claude import PRICES, SCHEMA, ClaudeCardRecognizer, shrink_image


class FakeMessages:
    def __init__(self, result=None, error: Exception | None = None):
        self.result = result
        self.error = error
        self.sent: dict | None = None

    def create(self, **params):
        self.sent = params
        if self.error is not None:
            raise self.error
        return self.result


def recognizer(result=None, error=None) -> tuple[ClaudeCardRecognizer, FakeMessages]:
    messages = FakeMessages(result, error)
    return ClaudeCardRecognizer("test-key", client=SimpleNamespace(messages=messages)), messages


def response(payload: dict | str, stop_reason: str = "end_turn", **usage):
    text = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
    u = {"input_tokens": 859, "output_tokens": 173, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 686}
    u.update(usage)
    return SimpleNamespace(
        stop_reason=stop_reason,
        content=[SimpleNamespace(type="text", text=text)],
        usage=SimpleNamespace(**u),
    )


FULL = {"n": "김민수", "c": "한빛물산", "d": "구매팀", "t": "과장", "p": ["M. 010-2345-6789"], "e": "minsu@hanbit.co.kr",
        "a": "서울 강남구", "w": "", "h": "11/20 코엑스", "x": ""}


def test_request_uses_cost_saving_settings():
    rec, messages = recognizer(response(FULL))
    rec.recognize(b"jpeg", "image/jpeg")
    sent = messages.sent
    assert sent["model"] == "claude-haiku-5-5"
    assert sent["thinking"] == {"type": "disabled"}
    assert sent["output_config"]["effort"] == "low"
    assert sent["output_config"]["format"] == {"type": "json_schema", "schema": SCHEMA}
    assert sent["max_tokens"] <= 1000
    # 고정 지시문에 캐시 표시. 매번 바뀌는 사진은 그 뒤(사용자 메시지)에 있다
    assert sent["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert sent["messages"][-1]["role"] == "user"
    assert sent["messages"][0]["content"][0]["type"] == "image"
    # 하이쿠 5.5에서 400이 나는 값은 보내지 않는다
    assert not {"temperature", "top_p", "top_k"} & set(sent)


def test_parses_short_keys_into_reading():
    rec, _ = recognizer(response(FULL))
    outcome = rec.recognize(b"jpeg", "image/jpeg")
    assert outcome.status == ScanStatus.DONE
    assert outcome.reading.fields.name == "김민수"
    assert outcome.reading.fields.phones == ("010-2345-6789",)
    assert outcome.reading.handwriting == "11/20 코엑스"
    assert (outcome.usage.input_tokens, outcome.usage.cache_read_tokens, outcome.usage.output_tokens) == (859, 686, 173)


@pytest.mark.parametrize(
    ("stop", "text", "status", "code"),
    [
        ("refusal", "", ScanStatus.REFUSED, "refusal"),
        ("max_tokens", '{"n": "김', ScanStatus.TRUNCATED, "max_tokens"),
        ("end_turn", "not json", ScanStatus.FAILED, "bad_output"),
        ("end_turn", "[1, 2]", ScanStatus.FAILED, "bad_output"),
    ],
)
def test_bad_responses_keep_usage(stop, text, status, code):
    rec, _ = recognizer(response(text, stop_reason=stop))
    outcome = rec.recognize(b"jpeg", "image/jpeg")
    assert (outcome.status, outcome.error_code) == (status, code)
    assert outcome.usage is not None  # 요금은 났으므로 기록한다
    assert not outcome.refund_count


def _request() -> httpx.Request:
    return httpx.Request("POST", "https://api.anthropic.com/v1/messages")


def test_connection_error_means_unknown_cost_and_refund():
    # 응답을 읽다가 끊겨도 이 오류가 난다. 요청이 닿았을 수 있으므로 요금이 났을 수 있다고 본다
    rec, _ = recognizer(error=anthropic.APIConnectionError(request=_request()))
    outcome = rec.recognize(b"jpeg", "image/jpeg")
    assert (outcome.status, outcome.error_code, outcome.may_be_billed, outcome.refund_count, outcome.usage) == (
        ScanStatus.FAILED, "connection", True, True, None
    )


def test_timeout_means_unknown_cost_and_refund():
    rec, _ = recognizer(error=anthropic.APITimeoutError(request=_request()))
    outcome = rec.recognize(b"jpeg", "image/jpeg")
    assert (outcome.error_code, outcome.may_be_billed, outcome.refund_count, outcome.usage) == (
        "timeout", True, True, None
    )


def test_api_status_error_means_no_cost():
    error = anthropic.InternalServerError(
        "overloaded", response=httpx.Response(529, request=_request()), body=None
    )
    rec, _ = recognizer(error=error)
    outcome = rec.recognize(b"jpeg", "image/jpeg")
    assert (outcome.error_code, outcome.may_be_billed, outcome.refund_count) == ("api_529", False, True)


def test_sdk_retries_are_off():
    # 예산 예약 한 번에 실제 호출도 한 번. SDK가 몰래 다시 보내 요금이 두 번 나지 않게 한다
    assert ClaudeCardRecognizer("test-key")._client.max_retries == 0


def test_max_cost_covers_measured_cost():
    rec, _ = recognizer()
    # 실측 한 장은 약 180마이크로달러. 예약하는 최대 비용은 그보다 넉넉해야 한다
    assert 180 < rec.max_cost_micro_usd() < 2000


def test_unknown_model_is_rejected():
    with pytest.raises(ValueError):
        ClaudeCardRecognizer("k", model="claude-unknown", client=SimpleNamespace(messages=None))
    assert "claude-haiku-5-5" in PRICES


def _png(width: int, height: int) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (width, height), (240, 240, 240)).save(out, format="PNG")
    return out.getvalue()


def test_shrink_large_photo_to_jpeg_within_edge():
    data, media = shrink_image(_png(3000, 1800), "image/png", 1024)
    assert media == "image/jpeg"
    with Image.open(io.BytesIO(data)) as small:
        assert max(small.size) == 1024
        assert small.size == (1024, 614)


def test_small_jpeg_is_sent_as_is():
    out = io.BytesIO()
    Image.new("RGB", (800, 450)).save(out, format="JPEG")
    original = out.getvalue()
    assert shrink_image(original, "image/jpeg", 1024) == (original, "image/jpeg")


def test_unreadable_photo_is_invalid():
    with pytest.raises(ScanImageInvalid):
        shrink_image(b"\xff\xd8 not really a jpeg", "image/jpeg", 1024)
