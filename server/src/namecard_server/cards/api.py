"""명함 주소: 등록, 목록, 조회, 수정, 삭제."""

from datetime import datetime

from fastapi import APIRouter, Depends, FastAPI, Header, Request, Response, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, model_validator

from namecard_server.cards.application import CardService
from namecard_server.cards.domain import (
    Card,
    CardChangedConcurrently,
    CardFields,
    CardNotFound,
    CardValidationError,
    IdempotencyConflict,
)
from namecard_server.shared.auth import current_user
from namecard_server.shared.errors import ERROR_RESPONSES, error_response

router = APIRouter(prefix="/cards", tags=["cards"], responses=ERROR_RESPONSES)


def card_service(request: Request) -> CardService:
    # main.py가 조립해 둔 것을 쓴다
    return request.app.state.card_service


class CardIn(BaseModel):
    name: str = ""
    company: str = ""
    department: str = ""
    title: str = ""
    phones: list[str] = Field(default_factory=list)
    email: str = ""
    address: str = ""
    website: str = ""
    memo: str = ""

    def to_fields(self) -> CardFields:
        return CardFields(**{**self.model_dump(), "phones": tuple(self.phones)})


class CardPatch(BaseModel):
    """보낸 항목만 바꾼다. 값을 지우려면 빈 문자열(전화번호는 빈 목록)을 보낸다. null은 거절한다.

    version은 필수다. 마지막으로 받은 명함의 판 번호를 그대로 보낸다. 그사이 다른 곳에서 고쳤으면 409로 거절한다.
    """

    version: int = Field(ge=1, strict=True)
    name: str | None = None
    company: str | None = None
    department: str | None = None
    title: str | None = None
    phones: list[str] | None = None
    email: str | None = None
    address: str | None = None
    website: str | None = None
    memo: str | None = None

    @model_validator(mode="after")
    def _no_null(self) -> "CardPatch":
        nulls = [name for name in self.model_fields_set if getattr(self, name) is None]
        if nulls:
            raise ValueError(f"null은 보낼 수 없습니다. 지우려면 빈 값을 보내세요: {', '.join(sorted(nulls))}")
        return self


class CardOut(BaseModel):
    id: str
    name: str
    company: str
    department: str
    title: str
    phones: list[str]
    email: str
    address: str
    website: str
    memo: str
    created_at: datetime
    updated_at: datetime
    version: int

    @classmethod
    def of(cls, card: Card) -> "CardOut":
        f = card.fields
        return cls(
            id=card.id,
            name=f.name,
            company=f.company,
            department=f.department,
            title=f.title,
            phones=list(f.phones),
            email=f.email,
            address=f.address,
            website=f.website,
            memo=f.memo,
            created_at=card.created_at,
            updated_at=card.updated_at,
            version=card.version,
        )


@router.post("", status_code=status.HTTP_201_CREATED)
def register_card(
    body: CardIn,
    user: str = Depends(current_user),
    service: CardService = Depends(card_service),
    idempotency_key: str | None = Header(default=None, max_length=200),
) -> CardOut:
    return CardOut.of(service.register(user, body.to_fields(), idempotency_key))


@router.get("")
def list_cards(user: str = Depends(current_user), service: CardService = Depends(card_service)) -> list[CardOut]:
    return [CardOut.of(c) for c in service.list_mine(user)]


@router.get("/{card_id}")
def get_card(card_id: str, user: str = Depends(current_user), service: CardService = Depends(card_service)) -> CardOut:
    return CardOut.of(service.get(user, card_id))


@router.patch("/{card_id}")
def update_card(
    card_id: str,
    body: CardPatch,
    user: str = Depends(current_user),
    service: CardService = Depends(card_service),
) -> CardOut:
    changes = body.model_dump(exclude_unset=True, exclude={"version"})
    return CardOut.of(service.update(user, card_id, changes, expected_version=body.version))


@router.delete("/{card_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_card(card_id: str, user: str = Depends(current_user), service: CardService = Depends(card_service)) -> Response:
    service.delete(user, card_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def install_error_handlers(app: FastAPI) -> None:
    """명함 규칙 오류를 공통 오류 형식으로 바꾸는 처리기를 등록한다."""

    @app.exception_handler(CardValidationError)
    def _invalid(_: Request, exc: CardValidationError) -> JSONResponse:
        fields = [{"field": e.field, "message": e.message} for e in exc.errors]
        return error_response(422, "invalid_card", str(exc), fields)

    @app.exception_handler(CardNotFound)
    def _not_found(_: Request, __: CardNotFound) -> JSONResponse:
        return error_response(404, "card_not_found", "명함을 찾을 수 없습니다")

    @app.exception_handler(CardChangedConcurrently)
    def _changed(_: Request, __: CardChangedConcurrently) -> JSONResponse:
        return error_response(409, "card_changed", "다른 곳에서 먼저 고쳤습니다. 다시 불러온 뒤 고쳐 주세요")

    @app.exception_handler(IdempotencyConflict)
    def _conflict(_: Request, __: IdempotencyConflict) -> JSONResponse:
        return error_response(409, "idempotency_conflict", "같은 요청 번호로 다른 내용이 왔습니다")
