"""명함 등록·조회·수정·삭제와 메모 추가·수정·삭제 흐름."""

import uuid
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

from namecard_server.cards.domain import (
    MAX_NOTES,
    Card,
    CardChangedConcurrently,
    CardFields,
    CardNotFound,
    CardRegistration,
    CardRepository,
    IdempotencyConflict,
    Note,
    NoteAddition,
    NoteAddResult,
    NoteChangedConcurrently,
    NoteDraft,
    NoteNotFound,
    ProcessedRequest,
    ProcessedRequests,
    checked,
    checked_note_drafts,
    checked_note_text,
    too_many_notes,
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

    def register(
        self,
        owner_id: str,
        fields: CardFields,
        idempotency_key: str | None = None,
        notes: tuple[NoteDraft, ...] = (),
    ) -> Card:
        """명함을 등록한다. notes는 처음부터 붙일 메모들(예: 촬영 인식으로 읽은 펜 글씨, 직접 입력한 메모)."""
        cleaned = checked(fields)
        drafts = checked_note_drafts(tuple(notes))
        now = self._clock()
        card_id = self._new_id()
        card = Card(
            id=card_id,
            owner_id=owner_id,
            fields=cleaned,
            created_at=now,
            updated_at=now,
            # 처음 메모들은 보낸 순서를 지키도록 1마이크로초씩 다른 시각을 준다(메모는 만든 시각 순으로 읽는다)
            notes=tuple(
                self._new_note(owner_id, card_id, d, now + timedelta(microseconds=i)) for i, d in enumerate(drafts)
            ),
        )
        request = CardRegistration(cleaned, drafts)
        # 명함 저장과 처리 기록을 한 트랜잭션으로 묶는다. PostgreSQL에서는 둘 중 하나가 실패하면 둘 다 남지 않는다.
        # 메모리 저장소는 트랜잭션이 없어 기록 저장이 실패하면 명함이 남는다. 다만 명함을 먼저 저장하므로
        # 기록이 있으면 명함도 반드시 있다.
        with self._transaction():
            self._cards.add(card)
            if idempotency_key:
                earlier = self._processed.save_if_absent(owner_id, idempotency_key, ProcessedRequest(request, card))
                if earlier is not None:
                    # 같은 번호의 요청이 먼저 처리됐다. 방금 만든 명함은 지우고 처음 결과를 돌려준다.
                    self._cards.delete(card.id, owner_id=owner_id)
                    return self._replayed(earlier, request)
        return card

    def list_mine(self, owner_id: str) -> list[Card]:
        return self._cards.list_by_owner(owner_id)

    def get(self, owner_id: str, card_id: str) -> Card:
        card = self._cards.get(card_id, owner_id=owner_id)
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
        self._cards.delete(card_id, owner_id=owner_id)

    # --- 메모 ---

    def add_note(self, owner_id: str, card_id: str, draft: NoteDraft, idempotency_key: str | None = None) -> Note:
        request = NoteAddition(card_id, NoteDraft(checked_note_text(draft.text), draft.source))
        if idempotency_key:
            # 다시 보낸 요청이면 개수 상한이나 명함 상태와 상관없이 처음 결과를 돌려준다
            earlier = self._processed.find(owner_id, idempotency_key)
            if earlier is not None:
                return self._replayed(earlier, request)
        self.get(owner_id, card_id)  # 내 명함인지 확인
        note = self._new_note(owner_id, card_id, request.note, self._clock())
        with self._transaction():
            result = self._cards.add_note_if_room(note, MAX_NOTES)
            if result != NoteAddResult.ADDED:
                # 같은 번호의 요청이 동시에 와서 앞 요청이 먼저 끝났을 수 있다(예: 앞 요청이 50번째 메모를 붙임).
                # 그러면 거절하지 않고 앞 요청의 결과를 돌려준다.
                if idempotency_key:
                    earlier = self._processed.find(owner_id, idempotency_key)
                    if earlier is not None:
                        return self._replayed(earlier, request)
                if result == NoteAddResult.CARD_MISSING:
                    raise CardNotFound()
                raise too_many_notes()
            if idempotency_key:
                earlier = self._processed.save_if_absent(owner_id, idempotency_key, ProcessedRequest(request, note))
                if earlier is not None:
                    self._cards.delete_note(note.id, owner_id=owner_id)
                    return self._replayed(earlier, request)
        return note

    def update_note(self, owner_id: str, card_id: str, note_id: str, text: str, expected_version: int) -> Note:
        note = self._my_note(owner_id, card_id, note_id)
        if note.version != expected_version:
            raise NoteChangedConcurrently()
        updated = replace(note, text=checked_note_text(text), updated_at=self._clock(), version=note.version + 1)
        if not self._cards.update_note_if_version(updated, expected_version=note.version):
            self._my_note(owner_id, card_id, note_id)  # 지워졌으면 NoteNotFound
            raise NoteChangedConcurrently()
        return updated

    def delete_note(self, owner_id: str, card_id: str, note_id: str) -> None:
        self._my_note(owner_id, card_id, note_id)
        self._cards.delete_note(note_id, owner_id=owner_id)

    def _my_note(self, owner_id: str, card_id: str, note_id: str) -> Note:
        self.get(owner_id, card_id)  # 명함이 없거나 남의 것이면 CardNotFound
        note = self._cards.get_note(note_id, owner_id=owner_id)
        if note is None or note.card_id != card_id or note.owner_id != owner_id:
            raise NoteNotFound()
        return note

    def _new_note(self, owner_id: str, card_id: str, draft: NoteDraft, now: datetime) -> Note:
        return Note(
            id=self._new_id(),
            card_id=card_id,
            owner_id=owner_id,
            text=draft.text,
            source=draft.source,
            created_at=now,
            updated_at=now,
        )

    @staticmethod
    def _replayed(earlier: ProcessedRequest, request: CardRegistration | NoteAddition) -> Any:
        """같은 번호로 다시 온 요청. 내용이 같으면 처음 결과, 다르면(종류가 달라도) 거절."""
        if earlier.request != request:
            raise IdempotencyConflict()
        return earlier.response
