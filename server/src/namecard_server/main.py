"""앱 조립. uvicorn은 여기의 app을 띄운다."""

from fastapi import FastAPI

from namecard_server import __version__
from namecard_server.api.cards import router as cards_router
from namecard_server.api.errors import install_error_handlers
from namecard_server.api.health import router as health_router
from namecard_server.application.cards import CardService
from namecard_server.config import Settings
from namecard_server.infra.memory import InMemoryCardRepository, InMemoryProcessedRequests


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    app = FastAPI(title="명함 앱 서버", version=__version__)
    app.state.settings = settings
    # 저장소 조립. 지금은 메모리 저장소이고, PostgreSQL 저장소가 생기면 여기서 바꾼다.
    app.state.card_service = CardService(InMemoryCardRepository(), InMemoryProcessedRequests())
    install_error_handlers(app)
    app.include_router(health_router)
    app.include_router(cards_router)
    return app


app = create_app()
