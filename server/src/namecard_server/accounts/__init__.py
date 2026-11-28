"""계정 모듈의 공개 창구. 다른 모듈과 main.py는 여기에 내보낸 것만 쓴다.

모듈 안의 계층: api.py(표현) → application.py(응용) → domain.py(도메인), infra/(인프라) → domain.py
다른 모듈의 보호된 주소는 current_account_id 의존성으로 요청한 사용자 번호를 얻는다.
"""

from collections.abc import Sequence
from datetime import timedelta

from namecard_server.accounts.api import current_account_id, install_error_handlers, router
from namecard_server.accounts.application import AccountService, UserDataEraser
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
    "UserDataEraser",
    "create_account_service",
    "current_account_id",
    "install_error_handlers",
    "router",
]


def create_account_service(
    db: PostgresDatabase | None,
    settings: AccountSettings | None = None,
    *,
    dev_login: bool = False,
    data_erasers: Sequence[UserDataEraser] = (),
) -> AccountService:
    """계정 서비스를 조립한다. db가 있으면 PostgreSQL 저장소, 없으면 메모리 저장소.

    구글 client ID 설정이 없으면 검증기 없이 만든다(구글 로그인 주소는 503).
    dev_login은 개발 환경에서만 True로 준다. 그때만 X-Dev-User 시험 사용자를 받는다.
    data_erasers는 계정을 지울 때 부를 모듈별 기록 삭제 함수다(main.py가 다른 모듈의 공개 창구에서 모아 넘긴다).
    """
    settings = settings or AccountSettings()
    client_ids = settings.client_id_list()
    verifier = GoogleIdTokenVerifier(client_ids) if client_ids else None
    ttl = timedelta(days=settings.session_ttl_days)
    if db is None:
        return AccountService(
            verifier,
            InMemoryAccountRepository(),
            InMemorySessionRepository(),
            InMemoryNonceRepository(),
            session_ttl=ttl,
            dev_login=dev_login,
            data_erasers=data_erasers,
        )
    return AccountService(
        verifier,
        PostgresAccountRepository(db),
        PostgresSessionRepository(db),
        PostgresNonceRepository(db),
        session_ttl=ttl,
        transaction=db.transaction,
        dev_login=dev_login,
        data_erasers=data_erasers,
    )
