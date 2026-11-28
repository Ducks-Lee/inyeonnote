"""앱 링크 확인 파일(/.well-known/assetlinks.json) 테스트."""

import pytest
from fastapi.testclient import TestClient

from namecard_server.main import create_app
from namecard_server.shared.config import Settings, StartupConfigError

CERT = ":".join(["AB"] * 32)
CERT2 = ":".join(["0f"] * 32)


def _client(**kw: str) -> TestClient:
    return TestClient(create_app(Settings(environment="dev", database_url=None, **kw)))


def test_assetlinks_lists_package_and_certificates():
    res = _client(android_package="dev.namecard.app", android_cert_sha256=f" {CERT} ,{CERT2}").get(
        "/.well-known/assetlinks.json"
    )
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("application/json")
    assert res.json() == [
        {
            "relation": ["delegate_permission/common.handle_all_urls"],
            "target": {
                "namespace": "android_app",
                "package_name": "dev.namecard.app",
                "sha256_cert_fingerprints": [CERT, CERT2.upper()],
            },
        }
    ]


@pytest.mark.parametrize("kw", [{}, {"android_package": "dev.namecard.app"}, {"android_cert_sha256": CERT}])
def test_assetlinks_is_404_without_settings(kw: dict):
    assert _client(**kw).get("/.well-known/assetlinks.json").status_code == 404


def test_malformed_certificate_stops_startup():
    with pytest.raises(StartupConfigError, match="NAMECARD_ANDROID_CERT_SHA256"):
        _client(android_package="dev.namecard.app", android_cert_sha256="AB:CD")
