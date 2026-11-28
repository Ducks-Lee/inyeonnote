"""인맥 관리 모듈의 공개 창구. 다른 모듈과 main.py는 여기에 내보낸 것만 쓴다.

모듈 안의 계층: api.py(표현) → application.py(응용) → domain.py(도메인), infra/(인프라) → domain.py
"""

from namecard_server.cards import CardService
from namecard_server.meetings import MeetingService
from namecard_server.relations.api import install_error_handlers, router
from namecard_server.relations.application import RelationService
from namecard_server.relations.infra.memory import InMemoryRelationRepository
from namecard_server.relations.infra.postgres import PostgresRelationRepository
from namecard_server.shared.db import PostgresDatabase

__all__ = ["RelationService", "create_relation_service", "install_error_handlers", "router"]


def create_relation_service(db: PostgresDatabase | None, cards: CardService, meetings: MeetingService) -> RelationService:
    """인맥 관리 서비스를 조립한다. db가 있으면 PostgreSQL 저장소, 없으면 메모리 저장소."""
    if db is None:
        return RelationService(InMemoryRelationRepository(), cards, meetings)
    return RelationService(PostgresRelationRepository(db), cards, meetings, transaction=db.transaction)
