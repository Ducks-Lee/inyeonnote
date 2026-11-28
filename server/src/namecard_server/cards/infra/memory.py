"""메모리 저장소. 개발과 테스트용이며 서버를 끄면 내용이 사라진다."""

import threading
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime

from namecard_server.cards.domain import (
    Card,
    ForgottenRequest,
    MergeOutcome,
    MergePlan,
    MergeRecord,
    MergeStatus,
    Note,
    NoteAddResult,
    ProcessedRequest,
    UndoOutcome,
    UndoStatus,
    merge_undo_state,
    notes_after_merge,
    processed_card_ids,
    processed_note_ids,
)


class InMemoryCardRepository:
    def __init__(self) -> None:
        self._cards: dict[str, Card] = {}  # 메모를 뺀 명함
        self._notes: dict[str, Note] = {}
        self._merges: dict[str, MergeRecord] = {}
        self._lock = threading.Lock()

    def _with_notes(self, card: Card) -> Card:
        notes = sorted(
            (n for n in self._notes.values() if n.card_id == card.id),
            key=lambda n: (n.created_at, n.id),
        )
        return replace(card, notes=tuple(notes))

    def _delete_card_locked(self, card_id: str) -> None:
        del self._cards[card_id]
        for note_id in [n.id for n in self._notes.values() if n.card_id == card_id]:
            del self._notes[note_id]
        # 남긴 명함을 지우면 그 명함의 합친 기록도 지운다(PostgreSQL의 연쇄 삭제와 같게)
        for merge_id in [m.id for m in self._merges.values() if m.target_card_id == card_id]:
            del self._merges[merge_id]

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
            self._delete_card_locked(card_id)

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
            if (
                current is None
                or current.owner_id != note.owner_id
                or current.card_id != note.card_id
                or current.version != expected_version
            ):
                return False
            self._notes[note.id] = note
            return True

    def delete_note(self, note_id: str, *, owner_id: str, card_id: str) -> bool:
        with self._lock:
            note = self._notes.get(note_id)
            if note is None or note.owner_id != owner_id or note.card_id != card_id:
                return False
            del self._notes[note_id]
            return True

    # --- 합치기 ---

    def lock_cards(self, owner_id: str, card_ids: tuple[str, ...]) -> set[str]:
        # 메모리 저장소는 함수마다 자기 잠금으로 묶는다. 있는 명함 번호만 돌려준다
        with self._lock:
            return {i for i in card_ids if i in self._cards and self._cards[i].owner_id == owner_id}

    def hold_cards(self, owner_id: str, card_ids: tuple[str, ...]) -> set[str]:
        return self.lock_cards(owner_id, card_ids)

    def merge_if_current(self, plan: MergePlan, max_notes: int) -> MergeOutcome:
        with self._lock:
            target = self._cards.get(plan.target_id)
            source = self._cards.get(plan.source_id)
            if target is None or source is None or target.owner_id != plan.owner_id or source.owner_id != plan.owner_id:
                return MergeOutcome(MergeStatus.CARD_MISSING)
            if target.version != plan.target_version or source.version != plan.source_version:
                return MergeOutcome(MergeStatus.CARD_CHANGED)
            target_notes = sum(1 for n in self._notes.values() if n.card_id == target.id)
            source_ids = [n.id for n in self._notes.values() if n.card_id == source.id]
            if notes_after_merge(target_notes, len(source_ids), plan) > max_notes:
                return MergeOutcome(MergeStatus.TOO_MANY_NOTES)

            self._cards[target.id] = replace(
                target,
                fields=plan.fields,
                updated_at=plan.now,
                version=target.version + 1,
            )
            for note_id in source_ids:
                note = self._notes[note_id]
                self._notes[note_id] = replace(note, card_id=target.id, version=note.version + 1)
            if plan.past_info_note is not None:
                self._notes[plan.past_info_note.id] = plan.past_info_note
            record = MergeRecord(
                id=plan.merge_id,
                owner_id=plan.owner_id,
                target_card_id=target.id,
                source_card_id=source.id,
                source_snapshot=source,
                target_before=target.fields,
                target_version_after=target.version + 1,
                moved_note_ids=tuple(source_ids),
                past_info_note_id=plan.past_info_note.id if plan.past_info_note else None,
                created_at=plan.now,
                undo_until=plan.undo_until,
                moved_links=plan.moved_links,
            )
            # 지운 명함을 남긴 쪽으로 삼았던 예전 합친 기록도 함께 지운다(그 합치기는 되돌릴 수 없게 된다)
            self._delete_card_locked(source.id)
            self._merges[record.id] = record
            return MergeOutcome(MergeStatus.MERGED, record)

    def undo_merge_if_allowed(self, owner_id: str, merge_id: str, now: datetime) -> UndoOutcome:
        with self._lock:
            record = self._merges.get(merge_id)
            if record is None or record.owner_id != owner_id:
                return UndoOutcome(UndoStatus.MISSING)
            target = self._cards[record.target_card_id]  # 남긴 명함이 지워지면 기록도 지워진다
            blocked = merge_undo_state(record, now)
            if blocked is not None:
                return UndoOutcome(blocked)
            snapshot = record.source_snapshot
            if snapshot is None or snapshot.id in self._cards:
                return UndoOutcome(UndoStatus.ID_TAKEN)

            # 판 번호를 사본보다 1 크게: 합치기 전에 열어 둔 수정 화면이 409를 받게 한다
            self._cards[snapshot.id] = replace(snapshot, updated_at=now, version=snapshot.version + 1)
            for note_id in record.moved_note_ids:
                note = self._notes.get(note_id)
                if note is not None and note.card_id == target.id:  # 그사이 지운 메모는 되살리지 않는다
                    self._notes[note_id] = replace(note, card_id=snapshot.id, version=note.version + 1)
            restored = target.version == record.target_version_after
            if restored and record.target_before is not None:
                self._cards[target.id] = replace(
                    target,
                    fields=record.target_before,
                    updated_at=now,
                    version=target.version + 1,
                )
            past = self._notes.get(record.past_info_note_id or "")
            if past is not None and past.card_id == target.id and past.version == 1:
                del self._notes[past.id]  # 고친 적 없는 예전 정보 메모만 지운다
            self._merges[merge_id] = replace(record, undone_at=now, source_snapshot=None, target_before=None)
            return UndoOutcome(UndoStatus.UNDONE, target.id, snapshot.id, restored, record.moved_links)

    def undoable_merges(self, owner_id: str, target_card_id: str, now: datetime) -> list[MergeRecord]:
        with self._lock:
            records = [
                m
                for m in self._merges.values()
                if m.owner_id == owner_id and m.target_card_id == target_card_id and merge_undo_state(m, now) is None
            ]
        return sorted(records, key=lambda m: (m.created_at, m.id), reverse=True)

    def delete_expired_merges(self, now: datetime) -> int:
        with self._lock:
            expired = [m.id for m in self._merges.values() if m.undo_until < now]
            for merge_id in expired:
                del self._merges[merge_id]
            return len(expired)

    def revivable_card_ids(self) -> set[str]:
        """되돌리지 않은 합친 기록의 지운 명함 번호(되돌리면 되살아날 명함). 메모리 사진 저장소의 정리가 쓴다."""
        with self._lock:
            return {m.source_card_id for m in self._merges.values() if m.undone_at is None}

    def lock_owner_cards(self, owner_id: str) -> None:
        pass  # 메모리 저장소는 트랜잭션이 없다. 각 작업이 저장소 잠금으로만 겹치지 않는다

    def erase_owner(self, owner_id: str) -> None:
        with self._lock:
            for card_id in [c.id for c in self._cards.values() if c.owner_id == owner_id]:
                del self._cards[card_id]
            for note_id in [n.id for n in self._notes.values() if n.owner_id == owner_id]:
                del self._notes[note_id]
            for merge_id in [m.id for m in self._merges.values() if m.owner_id == owner_id]:
                del self._merges[merge_id]


class InMemoryProcessedRequests:
    def __init__(self, clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        # 기록과 만든 시각. 결과를 지운 기록은 ForgottenRequest로 바꿔 번호만 남긴다
        self._items: dict[tuple[str, str], tuple[ProcessedRequest | ForgottenRequest, datetime]] = {}
        self._clock = clock
        self._lock = threading.Lock()

    def find(self, owner_id: str, key: str) -> ProcessedRequest | ForgottenRequest | None:
        with self._lock:
            item = self._items.get((owner_id, key))
            return item[0] if item else None

    def save_if_absent(
        self, owner_id: str, key: str, request: ProcessedRequest
    ) -> ProcessedRequest | ForgottenRequest | None:
        with self._lock:
            item = self._items.get((owner_id, key))
            if item is None:
                self._items[(owner_id, key)] = (request, self._clock())
                return None
            return item[0]

    def _forget_where(self, owner_id: str, matches: Callable[[ProcessedRequest], bool]) -> None:
        with self._lock:
            for (owner, key), (record, at) in list(self._items.items()):
                if owner == owner_id and isinstance(record, ProcessedRequest) and matches(record):
                    self._items[(owner, key)] = (ForgottenRequest(), at)

    def forget_card(self, owner_id: str, card_id: str) -> None:
        self._forget_where(owner_id, lambda r: card_id in processed_card_ids(r))

    def forget_note(self, owner_id: str, note_id: str) -> None:
        self._forget_where(owner_id, lambda r: note_id in processed_note_ids(r))

    def delete_older_than(self, cutoff: datetime) -> int:
        with self._lock:
            old = [k for k, (_, at) in self._items.items() if at < cutoff]
            for k in old:
                del self._items[k]
            return len(old)

    def erase_owner(self, owner_id: str) -> None:
        with self._lock:
            for k in [k for k in self._items if k[0] == owner_id]:
                del self._items[k]
