"""앱 조립. uvicorn은 여기의 app을 띄운다."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from starlette.concurrency import run_in_threadpool

from namecard_server import __version__, accounts, cards, meetings
from namecard_server.shared.config import Settings, check_startup
from namecard_server.shared.db import PostgresDatabase, describe_database
from namecard_server.shared.errors import install_error_handlers
from namecard_server.shared.health import router as health_router

logger = logging.getLogger("uvicorn.error")


def create_app(settings: Settings | None = None, account_settings: accounts.AccountSettings | None = None) -> FastAPI:
    settings = settings or Settings()
    account_settings = account_settings or accounts.AccountSettings()
    # 위험하거나 모자란 설정이면 여기서 멈춘다(uvicorn이 앱을 불러오는 단계에서 실패해 서버가 켜지지 않는다)
    check_startup(settings, google_client_ids=account_settings.client_id_list())
    production = settings.environment == "production"

    # 저장소 조립: 접속 주소가 있으면 PostgreSQL, 없으면 메모리
    db: PostgresDatabase | None = None
    if settings.database_url:
        db = PostgresDatabase(settings.database_url)
        storage = f"PostgreSQL {describe_database(settings.database_url)}"
    else:
        storage = "메모리(서버를 끄면 내용이 사라짐)"
    card_service = cards.create_card_service(db)
    meeting_service = meetings.create_meeting_service(db, card_service)
    # 명함을 합치거나 지울 때 회의 참석자 줄을 함께 다루도록, 회의 기록 창구를 명함 서비스에 붙인다
    card_service.attach_links(meeting_service)
    # 개발 환경에서만 X-Dev-User 시험 사용자를 받는다. 그 밖의 환경은 로그인 토큰만 받는다
    account_service = accounts.create_account_service(db, account_settings, dev_login=settings.environment == "dev")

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

    # 운영에서는 자동 API 문서(/docs, /redoc, /openapi.json)를 끈다. 모든 주소와 입력 모양을 공개하지 않기 위해서다
    app = FastAPI(
        title="명함 앱 서버",
        version=__version__,
        lifespan=lifespan,
        docs_url=None if production else "/docs",
        redoc_url=None if production else "/redoc",
        openapi_url=None if production else "/openapi.json",
    )
    app.state.settings = settings
    app.state.card_service = card_service
    app.state.account_service = account_service
    app.state.meeting_service = meeting_service
    install_error_handlers(app)
    cards.install_error_handlers(app)
    accounts.install_error_handlers(app)
    meetings.install_error_handlers(app)
    app.include_router(health_router)
    app.include_router(cards.router)
    app.include_router(accounts.router)
    app.include_router(meetings.router)
    return app


app = create_app()
