"""앱 조립. uvicorn은 여기의 app을 띄운다."""

from fastapi import FastAPI

from namecard_server import __version__
from namecard_server.api.health import router as health_router
from namecard_server.config import Settings


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    app = FastAPI(title="명함 앱 서버", version=__version__)
    app.state.settings = settings
    app.include_router(health_router)
    return app


app = create_app()
