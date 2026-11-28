"""접속 기록(uvicorn access log)에서 주소 속 비밀 값을 가리는 부품(인프라 계층의 공용 설정).

웹 명함 주소(/c/{주소 값})는 그 값만 알면 누구나 명함을 열 수 있는 열쇠다. 접속 기록에 그대로 남으면
기록을 볼 수 있는 사람이 명함을 열 수 있다. 그래서 기록에 쓰기 전에 값을 가린다.
클라우드 앞단(Cloud Run 요청 기록)이 남기는 주소는 여기서 막을 수 없다. 배포 때 그쪽 기록의 열람 권한이나
제외 규칙으로 막는다(docs/flows.md 5절).
"""

import logging
import re

# 바로 앞이 "/c/"인 칸을 모두 가린다. 서버를 /c 아래에 띄워 주소가 /c/c/{값}이 되어도 값이 가려진다
_SECRET_PATHS = re.compile(r"(?<=/c/)[^/?#\s\"]+")
_MASK = "***"


def mask_path(path: str) -> str:
    """주소 속 웹 명함 값을 ***로 바꾼다. 예: /c/abc/photo → /c/***/photo"""
    return _SECRET_PATHS.sub(_MASK, path)


class MaskSecretPaths(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(mask_path(a) if isinstance(a, str) else a for a in record.args)
        if isinstance(record.msg, str):
            record.msg = mask_path(record.msg)
        return True


def install_access_log_masking() -> None:
    """uvicorn 접속 기록에 가리기 필터를 붙인다. 여러 번 불러도 한 번만 붙는다."""
    access = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, MaskSecretPaths) for f in access.filters):
        access.addFilter(MaskSecretPaths())
