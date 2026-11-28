"""상태 확인 주소. 서버가 살아 있는지와 버전을 알려 준다."""

from fastapi import APIRouter
from pydantic import BaseModel

from namecard_server import __version__

router = APIRouter()


class HealthResponse(BaseModel):
    status: str
    version: str


@router.get("/health")
def health() -> HealthResponse:
    return HealthResponse(status="ok", version=__version__)
