from fastapi.testclient import TestClient

from namecard_server import __version__
from namecard_server.shared.config import Settings
from namecard_server.main import create_app


def test_health_returns_ok_and_version():
    client = TestClient(create_app(Settings(environment="test", database_url=None)))

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": __version__}
