"""명함 모듈의 공개 창구. 다른 모듈과 main.py는 여기에 내보낸 것만 쓴다.

모듈 안의 계층: api.py(표현) → application.py(응용) → domain.py(도메인), infra/(인프라) → domain.py
"""

from namecard_server.cards.api import install_error_handlers, router
from namecard_server.cards.application import CardService
from namecard_server.cards.infra.memory import InMemoryCardRepository, InMemoryProcessedRequests
from namecard_server.cards.infra.postgres import PostgresCardRepository, PostgresProcessedRequests
from namecard_server.shared.db import PostgresDatabase

__all__ = ["CardService", "create_card_service", "install_error_handlers", "router"]


def create_card_service(db: PostgresDatabase | None) -> CardService:
    """명함 서비스를 조립한다. db가 있으면 PostgreSQL 저장소, 없으면 메모리 저장소."""
    if db is None:
        return CardService(InMemoryCardRepository(), InMemoryProcessedRequests())
    return CardService(PostgresCardRepository(db), PostgresProcessedRequests(db), transaction=db.transaction)
