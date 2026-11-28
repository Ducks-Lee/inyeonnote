"""서버가 주기적으로 하는 오래된 기록 정리."""

import logging

from fastapi.testclient import TestClient

from namecard_server import accounts, cards
from namecard_server.main import cleanup_steps, create_app, run_cleanup
from namecard_server.shared.config import Settings


def test_one_failing_step_does_not_stop_the_others(caplog):
    calls = []

    def broken() -> int:
        calls.append("broken")
        raise RuntimeError("DB 끊김")

    def ok() -> int:
        calls.append("ok")
        return 3

    with caplog.at_level(logging.INFO, logger="uvicorn.error"):
        results = run_cleanup([("망가진 정리", broken), ("정상 정리", ok)])

    assert calls == ["broken", "ok"]
    assert results == {"망가진 정리": None, "정상 정리": 3}
    assert "망가진 정리 정리 실패" in caplog.text
    assert "정상 정리 3건을 지웠습니다" in caplog.text


def test_cleanup_covers_merges_requests_nonces_and_deleted_accounts():
    steps = cleanup_steps(cards.create_card_service(None), accounts.create_account_service(None))

    results = run_cleanup(steps)

    assert len(results) == 5
    assert all(count == 0 for count in results.values())  # 빈 저장소에서는 지울 것이 없고 실패도 없다


def test_server_starts_and_stops_with_cleanup_running():
    with TestClient(create_app(Settings(environment="test", database_url=None))) as client:
        assert client.get("/health").status_code == 200
