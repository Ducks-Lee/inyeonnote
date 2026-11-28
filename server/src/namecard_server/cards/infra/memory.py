"""메모리 저장소. 개발과 테스트용이며 서버를 끄면 내용이 사라진다."""

import threading

from namecard_server.cards.domain import Card, ProcessedRequest


class InMemoryCardRepository:
    def __init__(self) -> None:
        self._cards: dict[str, Card] = {}
        self._lock = threading.Lock()

    def add(self, card: Card) -> None:
        with self._lock:
            self._cards[card.id] = card

    def get(self, card_id: str) -> Card | None:
        with self._lock:
            return self._cards.get(card_id)

    def list_by_owner(self, owner_id: str) -> list[Card]:
        with self._lock:
            cards = [c for c in self._cards.values() if c.owner_id == owner_id]
        # 최근 등록 순. 등록 시각이 같으면 id 순(PostgreSQL 저장소와 같은 기준)
        cards.sort(key=lambda c: c.id)
        return sorted(cards, key=lambda c: c.created_at, reverse=True)

    def update_if_version(self, card: Card, expected_version: int) -> bool:
        with self._lock:
            current = self._cards.get(card.id)
            if current is None or current.version != expected_version:
                return False
            self._cards[card.id] = card
            return True

    def delete(self, card_id: str) -> None:
        with self._lock:
            self._cards.pop(card_id, None)


class InMemoryProcessedRequests:
    def __init__(self) -> None:
        self._items: dict[tuple[str, str], ProcessedRequest] = {}
        self._lock = threading.Lock()

    def save_if_absent(self, owner_id: str, key: str, request: ProcessedRequest) -> ProcessedRequest | None:
        with self._lock:
            earlier = self._items.get((owner_id, key))
            if earlier is None:
                self._items[(owner_id, key)] = request
            return earlier
