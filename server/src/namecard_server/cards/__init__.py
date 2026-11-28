"""명함 모듈의 공개 창구. 다른 모듈과 main.py는 여기에 내보낸 것만 쓴다.

모듈 안의 계층: api.py(표현) → application.py(응용) → domain.py(도메인), infra/(인프라) → domain.py
"""

from namecard_server.cards.api import install_error_handlers, router
from namecard_server.cards.application import CardService, ScanService
from namecard_server.cards.domain import CardFields, NoteDraft, Recognizer
from namecard_server.cards.infra.claude import ClaudeCardRecognizer
from namecard_server.cards.infra.memory import InMemoryCardRepository, InMemoryProcessedRequests
from namecard_server.cards.infra.photos import InMemoryCardPhotoStore, PillowCardPhotoProcessor, PostgresCardPhotoStore
from namecard_server.cards.infra.postgres import PostgresCardRepository, PostgresProcessedRequests
from namecard_server.cards.infra.scan_store import InMemoryScanRepository, PostgresScanRepository
from namecard_server.cards.infra.settings import RecognitionSettings
from namecard_server.shared.db import PostgresDatabase
from namecard_server.usage import UsageService

__all__ = [
    "CardFields",
    "CardService",
    "NoteDraft",
    "RecognitionSettings",
    "ScanService",
    "create_card_service",
    "create_scan_service",
    "install_error_handlers",
    "router",
]


def create_card_service(db: PostgresDatabase | None) -> CardService:
    """명함 서비스를 조립한다. db가 있으면 PostgreSQL 저장소, 없으면 메모리 저장소."""
    if db is None:
        cards = InMemoryCardRepository()
        return CardService(
            cards,
            InMemoryProcessedRequests(),
            photos=InMemoryCardPhotoStore(cards),
            photo_processor=PillowCardPhotoProcessor(),
        )
    return CardService(
        PostgresCardRepository(db),
        PostgresProcessedRequests(db),
        transaction=db.transaction,
        photos=PostgresCardPhotoStore(db),
        photo_processor=PillowCardPhotoProcessor(),
    )


def create_scan_service(
    db: PostgresDatabase | None,
    usage: UsageService,
    settings: RecognitionSettings | None = None,
    *,
    recognizer: Recognizer | None = None,
) -> ScanService:
    """촬영 인식 서비스를 조립한다. API 키가 없으면 인식기 없이 만든다(인식 주소는 503).

    recognizer를 주면 그것을 쓴다(테스트용 가짜 인식기).
    """
    if recognizer is None:
        settings = settings or RecognitionSettings()
        key = settings.api_key()
        if key is not None:
            recognizer = ClaudeCardRecognizer(
                key,
                model=settings.scan_model,
                max_image_edge=settings.scan_max_image_edge,
                timeout_seconds=settings.scan_timeout_seconds,
            )
    scans = InMemoryScanRepository() if db is None else PostgresScanRepository(db)
    return ScanService(recognizer, scans, usage)
