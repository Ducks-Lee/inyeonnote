"""회의 기록 모듈의 공개 창구. 다른 모듈과 main.py는 여기에 내보낸 것만 쓴다.

모듈 안의 계층: api.py(표현) → application.py(응용) → domain.py(도메인), infra/(인프라) → domain.py
참석자 명함 확인은 명함 모듈의 공개 창구(CardService)로 한다.
"""

from namecard_server.cards import CardService
from namecard_server.meetings.api import install_error_handlers, router
from namecard_server.meetings.application import MeetingService
from namecard_server.meetings.infra.memory import InMemoryMeetingRepository, InMemoryMeetingRequests
from namecard_server.meetings.infra.postgres import PostgresMeetingRepository, PostgresMeetingRequests
from namecard_server.shared.db import PostgresDatabase

__all__ = ["MeetingService", "create_meeting_service", "install_error_handlers", "router"]


def create_meeting_service(db: PostgresDatabase | None, cards: CardService) -> MeetingService:
    """회의 기록 서비스를 조립한다. db가 있으면 PostgreSQL 저장소, 없으면 메모리 저장소."""
    if db is None:
        return MeetingService(InMemoryMeetingRepository(), InMemoryMeetingRequests(), cards)
    return MeetingService(
        PostgresMeetingRepository(db), PostgresMeetingRequests(db), cards, transaction=db.transaction
    )
