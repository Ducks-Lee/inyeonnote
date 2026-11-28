"""접속 기록에서 웹 명함 주소 값을 가리는지 시험한다."""

import logging

from namecard_server.shared.log_privacy import MaskSecretPaths, install_access_log_masking, mask_path


def test_mask_path_hides_web_card_value():
    assert mask_path("/c/h-0FSf9Qr4OGKawKSMWdKDDrjpAcFAbm") == "/c/***"
    assert mask_path("/c/abc_DEF-123/photo") == "/c/***/photo"
    assert mask_path("/c/abc.vcf?x=1") == "/c/***?x=1"
    assert mask_path("/cards/123/photo") == "/cards/123/photo"
    assert mask_path("/me/card") == "/me/card"
    # 서버를 /c 아래에 띄운 경우에도 값이 남지 않는다
    assert "secret" not in mask_path("/c/c/secret/photo")


def test_filter_masks_uvicorn_access_record():
    # uvicorn 접속 기록은 (주소, 방법, 경로, HTTP 판, 상태) 인자로 남긴다
    record = logging.LogRecord(
        "uvicorn.access", logging.INFO, __file__, 1, '%s - "%s %s HTTP/%s" %d',
        ("127.0.0.1:5000", "GET", "/c/secret-token/photo", "1.1", 200), None,
    )
    assert MaskSecretPaths().filter(record)
    assert record.getMessage() == '127.0.0.1:5000 - "GET /c/***/photo HTTP/1.1" 200'


def test_install_is_idempotent():
    install_access_log_masking()
    install_access_log_masking()
    access = logging.getLogger("uvicorn.access")
    assert sum(isinstance(f, MaskSecretPaths) for f in access.filters) == 1
