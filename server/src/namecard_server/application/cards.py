"""명함 등록·조회·수정·삭제 흐름."""

import uuid
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from namecard_server.domain.cards import (
    Card,
    CardChangedConcurrently,
    CardFields,
    CardNotFound,
    CardRepository,
    IdempotencyConflict,
    ProcessedRequest,
    ProcessedRequests,
    checked,
)


def _now() -> datetime:
    return datetime.now(UTC)


def _new_id() -> str:
    return uuid.uuid4().hex


class CardService:
    def __init__(
        self,
        cards: CardRepository,
        processed: ProcessedRequests,
        clock: Callable[[], datetime] = _now,
        new_id: Callable[[], str] = _new_id,
        transaction: Callable[[], AbstractContextManager[object]] = nullcontext,
    ):
        # transaction: 이 안에서 한 저장소 작업을 한 트랜잭션으로 묶는다. 메모리 저장소는 묶을 것이 없어 기본값을 쓴다.
        self._cards = cards
        self._processed = processed
        self._clock = clock
        self._new_id = new_id
        self._transaction = transaction

    def register(self, owner_id: str, fields: CardFields, idempotency_key: str | None = None) -> Card:
        cleaned = checked(fields)
        now = self._clock()
        card = Card(id=self._new_id(), owner_id=owner_id, fields=cleaned, created_at=now, updated_at=now)
        # 명함 저장과 처리 기록을 한 트랜잭션으로 묶는다. PostgreSQL에서는 둘 중 하나가 실패하면 둘 다 남지 않는다.
        # 메모리 저장소는 트랜잭션이 없어 기록 저장이 실패하면 명함이 남는다. 다만 명함을 먼저 저장하므로
        # 기록이 있으면 명함도 반드시 있다.
        with self._transaction():
            self._cards.add(card)
            if idempotency_key:
                earlier = self._processed.save_if_absent(owner_id, idempotency_key, ProcessedRequest(cleaned, card))
                if earlier is not None:
                    # 같은 번호의 요청이 먼저 처리됐다. 방금 만든 명함은 지우고 처음 결과를 돌려준다.
                    self._cards.delete(card.id)
                    if earlier.fields != cleaned:
                        raise IdempotencyConflict()
                    return earlier.card
        return card

    def list_mine(self, owner_id: str) -> list[Card]:
        return self._cards.list_by_owner(owner_id)

    def get(self, owner_id: str, card_id: str) -> Card:
        card = self._cards.get(card_id)
        if card is None or card.owner_id != owner_id:
            raise CardNotFound()
        return card

    def update(self, owner_id: str, card_id: str, changes: dict[str, Any], expected_version: int) -> Card:
        """changes에 들어 있는 항목만 바꾼다.

        expected_version: 요청한 쪽이 마지막으로 본 판 번호. 지금 판 번호와 다르면 그사이 다른 곳에서 고친 것이므로
        덮어쓰지 않고 거절한다.
        """
        card = self.get(owner_id, card_id)
        if card.version != expected_version:
            raise CardChangedConcurrently()
        if "phones" in changes:
            changes = {**changes, "phones": tuple(changes["phones"])}
        cleaned = checked(replace(card.fields, **changes))
        updated = replace(card, fields=cleaned, updated_at=self._clock(), version=card.version + 1)
        if not self._cards.update_if_version(updated, expected_version=card.version):
            # 읽은 뒤 다른 요청이 먼저 고쳤거나 지웠다
            self.get(owner_id, card_id)  # 지워졌으면 CardNotFound
            raise CardChangedConcurrently()
        return updated

    def delete(self, owner_id: str, card_id: str) -> None:
        self.get(owner_id, card_id)
        self._cards.delete(card_id)
