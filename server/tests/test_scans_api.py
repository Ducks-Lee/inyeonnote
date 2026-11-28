"""촬영 인식 주소 테스트. 가짜 인식기로 돌린다(실제 Claude API를 부르지 않음)."""

from dataclasses import dataclass, field

import pytest
from fastapi.testclient import TestClient

from namecard_server.cards import RecognitionSettings
from namecard_server.cards.domain import (
    MAX_SCAN_IMAGE_BYTES,
    CardFields,
    ModelPrice,
    RecognitionOutcome,
    ScanReading,
    ScanStatus,
    TokenUsage,
)
from namecard_server.main import create_app
from namecard_server.shared.config import Settings
from namecard_server.usage import UsageSettings

JPEG = b"\xff\xd8\xff\xe0 fake"
READING = ScanReading(
    CardFields(name="김민수", company="한빛물산", phones=("010-0345-6789",), email="minsu@hanbit.co.kr"),
    "11/20 코엑스\n견적 요청",
    "F. 02-055-1235",
)


@dataclass
class FakeRecognizer:
    outcome: RecognitionOutcome = field(
        default_factory=lambda: RecognitionOutcome(ScanStatus.DONE, READING, TokenUsage(859, 173, 0, 686))
    )
    model: str = "claude-haiku-5-5"
    price: ModelPrice = field(default_factory=lambda: ModelPrice(0.10, 0.50))
    calls: int = 0

    def max_cost_micro_usd(self) -> int:
        return 800

    def prepare(self, image: bytes, media_type: str) -> tuple[bytes, str]:
        return image, media_type

    def recognize(self, image: bytes, media_type: str) -> RecognitionOutcome:
        self.calls += 1
        return self.outcome


def make_client(recognizer=None, **usage) -> TestClient:
    return TestClient(
        create_app(
            Settings(environment="dev", database_url=None),
            usage_settings=UsageSettings(**usage),
            recognition_settings=RecognitionSettings(anthropic_api_key=""),
            recognizer=recognizer,
        )
    )


def post(client: TestClient, body: bytes = JPEG, content_type: str = "image/jpeg", **headers: str):
    return client.post("/cards/scans", content=body, headers={"Content-Type": content_type, **headers})


def test_scan_returns_reading_not_saved_as_card():
    rec = FakeRecognizer()
    client = make_client(rec)
    response = post(client)
    assert response.status_code == 200
    body = response.json()
    assert body["card"] == {
        "name": "김민수",
        "company": "한빛물산",
        "department": "",
        "title": "",
        "phones": ["010-0345-6789"],
        "email": "minsu@hanbit.co.kr",
        "address": "",
        "website": "",
    }
    assert body["handwriting"] == "11/20 코엑스\n견적 요청"
    assert body["other"] == "F. 02-055-1235"
    assert body["reused"] is False
    assert client.get("/cards").json() == []  # 명함으로 저장하지 않는다

    again = post(client)
    assert again.json()["reused"] is True
    assert again.json()["scan_id"] == body["scan_id"]
    assert rec.calls == 1


def test_no_api_key_means_scan_unavailable_but_server_runs():
    client = make_client(None)
    response = post(client)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "scan_unavailable"
    assert client.get("/health").status_code == 200


def test_image_checks():
    client = make_client(FakeRecognizer())
    assert post(client, b"", "image/jpeg").json()["error"]["code"] == "empty_image"
    gif = post(client, b"GIF89a", "image/gif")
    assert (gif.status_code, gif.json()["error"]["code"]) == (422, "unsupported_image")
    big = post(client, b"x" * (MAX_SCAN_IMAGE_BYTES + 1))
    assert (big.status_code, big.json()["error"]["code"]) == (413, "image_too_large")


def test_daily_limit_error_shape():
    client = make_client(FakeRecognizer(), scan_daily_limit=1)
    assert post(client, JPEG + b"1").status_code == 200
    response = post(client, JPEG + b"2")
    assert response.status_code == 429
    error = response.json()["error"]
    assert error["code"] == "usage_limit_exceeded"
    assert {f["field"]: f["message"] for f in error["fields"]}["scope"] == "day"


def test_budget_error_shape():
    client = make_client(FakeRecognizer(), daily_budget_usd=0)
    response = post(client)
    assert (response.status_code, response.json()["error"]["code"]) == (503, "service_budget_exhausted")


@pytest.mark.parametrize(
    ("status", "http", "code"),
    [
        (ScanStatus.REFUSED, 422, "scan_refused"),
        (ScanStatus.TRUNCATED, 422, "scan_truncated"),
        (ScanStatus.FAILED, 502, "scan_failed"),
    ],
)
def test_failures(status, http, code):
    client = make_client(FakeRecognizer(RecognitionOutcome(status, usage=TokenUsage(500, 10), error_code="x")))
    response = post(client)
    assert (response.status_code, response.json()["error"]["code"]) == (http, code)


def test_server_start_runs_result_purge_and_stops_cleanly():
    with make_client(FakeRecognizer()) as client:  # 수명 주기(시작·종료)를 돈다. 비우기 작업이 시작되고 종료 때 취소된다
        assert post(client).status_code == 200
        assert client.get("/health").status_code == 200


def test_requires_login_outside_dev():
    client = TestClient(
        create_app(
            Settings(environment="local", database_url=None),
            recognition_settings=RecognitionSettings(anthropic_api_key=""),
            recognizer=FakeRecognizer(),
        )
    )
    assert post(client).status_code == 401
