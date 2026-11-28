"""앱 조립. uvicorn은 여기의 app을 띄운다."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from starlette.concurrency import run_in_threadpool

from namecard_server import __version__
from namecard_server.api.cards import router as cards_router
from namecard_server.api.errors import install_error_handlers
from namecard_server.api.health import router as health_router
from namecard_server.application.cards import CardService
from namecard_server.config import Settings
from namecard_server.infra.memory import InMemoryCardRepository, InMemoryProcessedRequests
from namecard_server.infra.postgres import (
    PostgresCardRepository,
    PostgresDatabase,
    PostgresProcessedRequests,
    describe_database,
)

logger = logging.getLogger("uvicorn.error")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()

    # 저장소 조립: 접속 주소가 있으면 PostgreSQL, 없으면 메모리
    db: PostgresDatabase | None = None
    if settings.database_url:
        db = PostgresDatabase(settings.database_url)
        service = CardService(PostgresCardRepository(db), PostgresProcessedRequests(db), transaction=db.transaction)
        storage = f"PostgreSQL {describe_database(settings.database_url)}"
    else:
        service = CardService(InMemoryCardRepository(), InMemoryProcessedRequests())
        storage = "메모리(서버를 끄면 내용이 사라짐)"

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        logger.info("저장소: %s", storage)
        if db is not None:
            await run_in_threadpool(db.open)  # 접속을 기다리는 동안 이벤트 루프를 막지 않게
        try:
            yield
        finally:
            if db is not None:
                await run_in_threadpool(db.close)

    app = FastAPI(title="명함 앱 서버", version=__version__, lifespan=lifespan)
    app.state.settings = settings
    app.state.card_service = service
    install_error_handlers(app)
    app.include_router(health_router)
    app.include_router(cards_router)
    return app


app = create_app()
