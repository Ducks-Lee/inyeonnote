"""메모리 저장소. 개발과 테스트용이며 서버를 끄면 내용이 사라진다."""

import threading
from dataclasses import replace

from namecard_server.cards.domain import Card, Note, NoteAddResult, ProcessedRequest


class InMemoryCardRepository:
    def __init__(self) -> None:
        self._cards: dict[str, Card] = {}  # 메모를 뺀 명함
        self._notes: dict[str, Note] = {}
        self._lock = threading.Lock()

    def _with_notes(self, card: Card) -> Card:
        notes = sorted((n for n in self._notes.values() if n.card_id == card.id), key=lambda n: (n.created_at, n.id))
        return replace(card, notes=tuple(notes))

    def add(self, card: Card) -> None:
        with self._lock:
            self._cards[card.id] = replace(card, notes=())
            for note in card.notes:
                self._notes[note.id] = note

    def get(self, card_id: str, *, owner_id: str) -> Card | None:
        with self._lock:
            card = self._cards.get(card_id)
            return self._with_notes(card) if card is not None and card.owner_id == owner_id else None

    def list_by_owner(self, owner_id: str) -> list[Card]:
        with self._lock:
            cards = [self._with_notes(c) for c in self._cards.values() if c.owner_id == owner_id]
        # 최근 등록 순. 등록 시각이 같으면 id 순(PostgreSQL 저장소와 같은 기준)
        cards.sort(key=lambda c: c.id)
        return sorted(cards, key=lambda c: c.created_at, reverse=True)

    def update_if_version(self, card: Card, expected_version: int) -> bool:
        with self._lock:
            current = self._cards.get(card.id)
            if current is None or current.owner_id != card.owner_id or current.version != expected_version:
                return False
            self._cards[card.id] = replace(card, notes=())  # 메모는 따로 저장되어 있어 건드리지 않는다
            return True

    def delete(self, card_id: str, *, owner_id: str) -> None:
        with self._lock:
            card = self._cards.get(card_id)
            if card is None or card.owner_id != owner_id:
                return
            del self._cards[card_id]
            for note_id in [n.id for n in self._notes.values() if n.card_id == card_id]:
                del self._notes[note_id]

    def add_note_if_room(self, note: Note, max_notes: int) -> NoteAddResult:
        with self._lock:
            card = self._cards.get(note.card_id)
            if card is None or card.owner_id != note.owner_id:
                return NoteAddResult.CARD_MISSING
            if sum(1 for n in self._notes.values() if n.card_id == note.card_id) >= max_notes:
                return NoteAddResult.FULL
            self._notes[note.id] = note
            return NoteAddResult.ADDED

    def get_note(self, note_id: str, *, owner_id: str) -> Note | None:
        with self._lock:
            note = self._notes.get(note_id)
        return note if note is not None and note.owner_id == owner_id else None

    def update_note_if_version(self, note: Note, expected_version: int) -> bool:
        with self._lock:
            current = self._notes.get(note.id)
            if current is None or current.owner_id != note.owner_id or current.version != expected_version:
                return False
            self._notes[note.id] = note
            return True

    def delete_note(self, note_id: str, *, owner_id: str) -> None:
        with self._lock:
            note = self._notes.get(note_id)
            if note is not None and note.owner_id == owner_id:
                del self._notes[note_id]


class InMemoryProcessedRequests:
    def __init__(self) -> None:
        self._items: dict[tuple[str, str], ProcessedRequest] = {}
        self._lock = threading.Lock()

    def find(self, owner_id: str, key: str) -> ProcessedRequest | None:
        with self._lock:
            return self._items.get((owner_id, key))

    def save_if_absent(self, owner_id: str, key: str, request: ProcessedRequest) -> ProcessedRequest | None:
        with self._lock:
            earlier = self._items.get((owner_id, key))
            if earlier is None:
                self._items[(owner_id, key)] = request
            return earlier
