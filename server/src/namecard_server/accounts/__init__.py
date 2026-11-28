"""계정 모듈의 공개 창구. 다른 모듈과 main.py는 여기에 내보낸 것만 쓴다.

모듈 안의 계층: api.py(표현) → application.py(응용) → domain.py(도메인), infra/(인프라) → domain.py
다른 모듈의 보호된 주소는 current_account_id 의존성으로 요청한 사용자 번호를 얻는다.
"""

from collections.abc import Sequence
from datetime import timedelta

from namecard_server.accounts.api import current_account_id, install_error_handlers, router, web_router
from namecard_server.accounts.application import (
    DEV_FINGERPRINT_KEY,
    AccountService,
    UsageCarryOver,
    UsageSnapshot,
    UserDataEraser,
)
from namecard_server.accounts.infra.google import GoogleIdTokenVerifier
from namecard_server.accounts.infra.memory import (
    InMemoryAccountRepository,
    InMemoryNonceRepository,
    InMemorySessionRepository,
)
from namecard_server.accounts.infra.postgres import (
    PostgresAccountRepository,
    PostgresNonceRepository,
    PostgresSessionRepository,
)
from namecard_server.accounts.infra.settings import AccountSettings
from namecard_server.shared.db import PostgresDatabase

__all__ = [
    "AccountService",
    "AccountSettings",
    "UsageCarryOver",
    "UsageSnapshot",
    "UserDataEraser",
    "create_account_service",
    "current_account_id",
    "install_error_handlers",
    "router",
    "web_router",
]


def create_account_service(
    db: PostgresDatabase | None,
    settings: AccountSettings | None = None,
    *,
    dev_login: bool = False,
    data_erasers: Sequence[UserDataEraser] = (),
    fingerprint_key: str | None = None,
    usage_snapshot: UsageSnapshot | None = None,
    usage_carry_over: UsageCarryOver | None = None,
) -> AccountService:
    """계정 서비스를 조립한다. db가 있으면 PostgreSQL 저장소, 없으면 메모리 저장소.

    구글 client ID 설정이 없으면 검증기 없이 만든다(구글 로그인 주소는 503).
    dev_login은 개발 환경에서만 True로 준다. 그때만 X-Dev-User 시험 사용자를 받는다.
    data_erasers는 계정을 지울 때 부를 모듈별 기록 삭제 함수다(main.py가 다른 모듈의 공개 창구에서 모아 넘긴다).
    fingerprint_key가 없으면 개발용 고정 키를 쓴다(운영에서는 설정 검사가 서버를 켜지 않는다).
    usage_snapshot, usage_carry_over는 사용량 모듈과 잇는 함수다(지운 달 사용 횟수 남기기와 이어받기).
    """
    settings = settings or AccountSettings()
    client_ids = settings.client_id_list()
    verifier = GoogleIdTokenVerifier(client_ids) if client_ids else None
    ttl = timedelta(days=settings.session_ttl_days)
    common = {
        "session_ttl": ttl,
        "dev_login": dev_login,
        "data_erasers": data_erasers,
        "deletion_grace": timedelta(days=settings.account_deletion_grace_days),
        "archive_retention": timedelta(days=settings.deleted_account_retention_days),
        "fingerprint_key": fingerprint_key.encode("utf-8") if fingerprint_key else DEV_FINGERPRINT_KEY,
        "usage_snapshot": usage_snapshot,
        "usage_carry_over": usage_carry_over,
    }
    if db is None:
        return AccountService(
            verifier,
            InMemoryAccountRepository(),
            InMemorySessionRepository(),
            InMemoryNonceRepository(),
            **common,
        )
    return AccountService(
        verifier,
        PostgresAccountRepository(db),
        PostgresSessionRepository(db),
        PostgresNonceRepository(db),
        transaction=db.transaction,
        **common,
    )
