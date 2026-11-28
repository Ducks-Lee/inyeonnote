"""명함 교환 모듈의 공개 창구. 다른 모듈과 main.py는 여기에 내보낸 것만 쓴다.

모듈 안의 계층: api.py(표현) → application.py(응용) → domain.py(도메인), infra/(인프라) → domain.py
"""

from namecard_server.cards import CardService
from namecard_server.exchanges.api import install_error_handlers, router, web_router
from namecard_server.exchanges.application import ExchangeService
from namecard_server.exchanges.infra.memory import InMemoryExchangeRepository
from namecard_server.exchanges.infra.photo import PillowPhotoProcessor
from namecard_server.exchanges.infra.postgres import PostgresExchangeRepository
from namecard_server.relations import RelationService
from namecard_server.shared.db import PostgresDatabase

__all__ = ["ExchangeService", "create_exchange_service", "install_error_handlers", "router", "web_router"]


def create_exchange_service(db: PostgresDatabase | None, cards: CardService, relations: RelationService) -> ExchangeService:
    """명함 교환 서비스를 조립한다. db가 있으면 PostgreSQL 저장소, 없으면 메모리 저장소."""
    if db is None:
        repo = InMemoryExchangeRepository()
        return ExchangeService(repo, cards, relations, transaction=repo.transaction, photos=PillowPhotoProcessor())
    return ExchangeService(
        PostgresExchangeRepository(db), cards, relations, transaction=db.transaction, photos=PillowPhotoProcessor()
    )
