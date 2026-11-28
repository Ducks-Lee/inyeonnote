"""명함 등록·조회·수정·삭제, 메모 추가·수정·삭제, 같은 사람 명함 합치기, 촬영 인식 흐름."""

import hashlib
import logging
import uuid
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

from namecard_server.cards.domain import (
    CARD_PHOTO_LINK_TAG,
    MAX_NOTES,
    Card,
    CardPhoto,
    CardPhotoNotFound,
    CardPhotoProcessor,
    CardPhotoStore,
    CardChangedConcurrently,
    CardLinks,
    CardFields,
    CardNotFound,
    CardRegistration,
    CardRepository,
    PROCESSED_REQUEST_TTL,
    ForgottenRequest,
    IdempotencyConflict,
    MergeCandidate,
    MergeNotAllowed,
    MergeNotFound,
    MergeNotUndoable,
    MergeRecord,
    MergeRequest,
    MergeResult,
    MergeStatus,
    Note,
    NoteAddition,
    NoteAddResult,
    NoteChangedConcurrently,
    NoteDraft,
    NoteNotFound,
    ProcessedRequest,
    ProcessedRequests,
    ResultGone,
    UndoRequest,
    UndoResult,
    UndoStatus,
    SCAN_REUSE_WINDOW,
    SCAN_STALE_AFTER,
    RecognitionOutcome,
    Recognizer,
    ScanFailed,
    ScanInProgress,
    ScanRecord,
    ScanRepository,
    ScanResult,
    ScanStatus,
    ScanUnavailable,
    check_scan_image,
    cost_micro_usd,
    checked,
    checked_note_drafts,
    checked_note_text,
    find_merge_candidates,
    plan_merge,
    too_many_notes,
)
from namecard_server.usage import UsageKind, UsageService


logger = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(UTC)


def _new_id() -> str:
    return uuid.uuid4().hex


class _ReplayInstead(Exception):
    """트랜잭션 안에서 같은 번호의 앞 기록을 발견했다. 트랜잭션을 되돌린 뒤 앞 결과를 돌려주려고 쓴다."""

    def __init__(self, earlier: ProcessedRequest | ForgottenRequest):
        super().__init__()
        self.earlier = earlier


def _is_canonical_uuid(value: str) -> bool:
    """표준 모양(소문자 32자리와 하이픈 4개)인지. urn:uuid:, 중괄호, 하이픈 없는 모양은 받지 않는다.
    합친 기록 번호는 서버가 표준 모양으로만 내준다."""
    try:
        return str(uuid.UUID(value)) == value
    except ValueError:
        return False


class _AllLinks:
    """여러 모듈의 연결 창구를 하나처럼 다룬다. 옮긴 기록에는 모듈 이름(tag)을 붙여 되돌릴 때 나눠 보낸다."""

    def __init__(self) -> None:
        self._parts: list[tuple[str | None, CardLinks]] = []

    def add(self, links: CardLinks, tag: str | None) -> None:
        if any(t == tag for t, _ in self._parts):
            raise ValueError(f"같은 이름의 연결을 두 번 붙였습니다: {tag}")
        self._parts.append((tag, links))

    def move_card_links(self, owner_id: str, source_card_id: str, target_card_id: str) -> list[dict[str, Any]]:
        moved: list[dict[str, Any]] = []
        for tag, links in self._parts:
            for item in links.move_card_links(owner_id, source_card_id, target_card_id):
                moved.append(item if tag is None else {**item, "module": tag})
        return moved

    def move_card_links_back(
        self, owner_id: str, source_card_id: str, target_card_id: str, moved: list[dict[str, Any]]
    ) -> None:
        for tag, links in self._parts:
            mine = [m for m in moved if m.get("module") == tag]
            links.move_card_links_back(owner_id, source_card_id, target_card_id, mine)

    def forget_card_links(self, owner_id: str, card_id: str) -> None:
        for _, links in self._parts:
            links.forget_card_links(owner_id, card_id)

    def forget_owner_links(self, owner_id: str) -> None:
        for _, links in self._parts:
            links.forget_owner_links(owner_id)


class _PhotoLinks:
    """명함 사진을 합치기·되돌리기·명함 지우기·계정 삭제에 맞춰 다룬다(다른 모듈의 연결과 같은 약속으로 붙인다).

    합칠 때: 남길 명함에 사진이 없고 지울 명함에 있으면 지울 명함의 사진을 옮긴다(되돌리면 돌려보낸다).
    남길 명함에 사진이 있으면 남길 명함의 사진을 그대로 쓰고, 지울 명함의 사진은 되돌리기 기한까지 그 번호에 남겨 둔다.
    되돌리면 같은 번호로 명함이 되살아나 사진도 다시 보인다."""

    def __init__(self, photos: CardPhotoStore):
        self._photos = photos

    def move_card_links(self, owner_id: str, source_card_id: str, target_card_id: str) -> list[dict[str, Any]]:
        moving = self._photos.photo_id_of(owner_id, source_card_id)
        if moving is None or self._photos.photo_id_of(owner_id, target_card_id) is not None:
            return []
        if not self._photos.move(owner_id, source_card_id, target_card_id, moving):
            return []
        return [{"photo_id": moving}]

    def move_card_links_back(
        self, owner_id: str, source_card_id: str, target_card_id: str, moved: list[dict[str, Any]]
    ) -> None:
        for item in moved:
            photo_id = item.get("photo_id")
            # 합친 뒤 남긴 명함의 사진을 바꿨으면 옮긴 사진은 이미 없다. 바뀐 사진은 남긴 명함에 그대로 둔다
            if isinstance(photo_id, str):
                self._photos.move(owner_id, target_card_id, source_card_id, photo_id)

    def forget_card_links(self, owner_id: str, card_id: str) -> None:
        self._photos.delete(owner_id, card_id)

    def forget_owner_links(self, owner_id: str) -> None:
        self._photos.erase_owner(owner_id)


class CardService:
    def __init__(
        self,
        cards: CardRepository,
        processed: ProcessedRequests,
        clock: Callable[[], datetime] = _now,
        new_id: Callable[[], str] = _new_id,
        transaction: Callable[[], AbstractContextManager[object]] = nullcontext,
        links: CardLinks | None = None,
        photos: CardPhotoStore | None = None,
        photo_processor: CardPhotoProcessor | None = None,
    ):
        # transaction: 이 안에서 한 저장소 작업을 한 트랜잭션으로 묶는다. 메모리 저장소는 묶을 것이 없어 기본값을 쓴다.
        self._cards = cards
        self._processed = processed
        self._clock = clock
        self._new_id = new_id
        self._transaction = transaction
        # 다른 모듈이 명함에 붙인 연결(회의 참석자, 인맥 관리 기록). 조립에서 넘긴다. 없으면 다룰 연결이 없다
        self._links: CardLinks | None = links
        self._photos = photos
        self._photo_processor = photo_processor
        if photos is not None:
            self.attach_links(_PhotoLinks(photos), CARD_PHOTO_LINK_TAG)

    # --- 명함 사진 ---

    def _photo_store(self) -> CardPhotoStore:
        if self._photos is None:
            raise RuntimeError("명함 사진 저장소가 연결되지 않았습니다")
        return self._photos

    def photo_ids(self, owner_id: str) -> dict[str, str]:
        """내 명함 번호 → 사진 번호. 사진이 있는 명함만 들어 있다."""
        return {} if self._photos is None else self._photos.photo_ids(owner_id)

    def photo_id(self, owner_id: str, card_id: str) -> str | None:
        if self._photos is None:
            return None
        return self._photos.live_photo_id(owner_id, card_id)

    def photo(self, owner_id: str, card_id: str) -> CardPhoto:
        """내 명함의 사진. 명함이 없거나 남의 것이면 CardNotFound, 사진이 없으면 CardPhotoNotFound."""
        self.get(owner_id, card_id)
        photo = self._photo_store().get(owner_id, card_id)
        if photo is None:
            raise CardPhotoNotFound()
        return photo

    def set_photo(self, owner_id: str, card_id: str, data: bytes) -> str:
        """사용자가 고른 사진을 명함에 붙이거나 바꾼다. 실제 내용으로 종류와 크기를 확인하고 정사각형 JPEG로 다시 만들어
        메타데이터를 지운다. 교환으로 받은 사진을 바꾼 것이면 이제 사용자가 붙인 사진이 된다. 새 사진 번호를 돌려준다."""
        store = self._photo_store()
        if self._photo_processor is None:
            raise RuntimeError("명함 사진 처리 부품이 연결되지 않았습니다")
        self.get(owner_id, card_id)  # 그림을 다시 만드는 일을 하기 전에 먼저 거른다
        jpeg = self._photo_processor.normalize(data)
        photo_id = uuid.uuid4().hex
        with self._transaction():
            if card_id not in self._cards.lock_cards(owner_id, (card_id,)):
                raise CardNotFound()
            store.put(CardPhoto(card_id, owner_id, photo_id, jpeg))
        return photo_id

    def remove_photo(self, owner_id: str, card_id: str) -> None:
        store = self._photo_store()
        with self._transaction():
            if card_id not in self._cards.lock_cards(owner_id, (card_id,)):
                raise CardNotFound()
            store.delete(owner_id, card_id)

    def attach_received_photo(self, owner_id: str, card_id: str, jpeg: bytes, source_user_id: str) -> None:
        """교환으로 받은 명함에 상대가 공개한 사진의 복사본을 붙인다. 교환 모듈이 승인 트랜잭션 안에서 부른다.
        jpeg는 교환 모듈이 이미 정사각형 JPEG로 다시 만들어 둔 것이다. source_user_id는 보낸 사람이다."""
        if self._photos is None:
            return
        self._photos.put(CardPhoto(card_id, owner_id, uuid.uuid4().hex, jpeg, source_user_id=source_user_id))

    def forget_photos_from(self, source_user_id: str) -> int:
        """그 사람에게서 교환으로 받은 사진 복사본을 모든 사용자의 명함에서 지운다. 보낸 사람이 사진을 지우거나 바꾸거나
        비공개로 돌리거나 계정을 지울 때 교환 모듈이 부른다. 사용자가 직접 붙인 사진은 지우지 않는다."""
        return 0 if self._photos is None else self._photos.forget_from(source_user_id)

    def attach_links(self, links: CardLinks, tag: str | None = None) -> None:
        """다른 모듈의 연결 창구를 붙인다. 회의 기록 모듈이 명함 서비스를 쓰므로 조립 순서상 나중에 붙인다.
        여러 모듈을 붙일 수 있다. tag는 합친 기록에 남는 옮긴 연결이 어느 모듈 것인지 가르는 이름이다.
        처음부터 있던 회의 기록은 tag 없이 붙인다(이미 저장된 합친 기록에 이름이 없기 때문이다)."""
        if self._links is None:
            self._links = _AllLinks()
        elif not isinstance(self._links, _AllLinks):
            first = self._links
            self._links = _AllLinks()
            self._links.add(first, None)
        self._links.add(links, tag)

    def erase_owner(self, owner_id: str) -> None:
        """계정 삭제용. 그 사용자의 명함, 메모, 합친 기록, 처리한 요청 기록을 지운다.
        계정 모듈이 계정 삭제 트랜잭션 안에서 부른다. 다른 모듈의 연결(회의)은 명함을 잠근 뒤, 명함을 지우기 전에 지운다."""
        with self._transaction():
            self._cards.lock_owner_cards(owner_id)
            if self._links is not None:
                self._links.forget_owner_links(owner_id)
            self._cards.erase_owner(owner_id)
            self._processed.erase_owner(owner_id)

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

    def check_fields(self, fields: CardFields) -> CardFields:
        """명함 칸을 정리하고 검증만 한다(저장하지 않음). 다른 모듈이 명함과 같은 규칙을 쓸 때 부른다.
        문제가 있으면 CardValidationError(명함 오류 처리기가 422로 답한다)."""
        return checked(fields)

    def hold_cards(self, owner_id: str, card_ids: tuple[str, ...]) -> set[str]:
        """다른 모듈이 명함을 가리키는 줄을 바꾸기 전에 부른다(그 모듈의 트랜잭션 안에서).
        잠금 순서를 합치기와 같은 "명함 먼저"로 맞춰 교착을 막고, 실제로 있는 내 명함 번호를 돌려준다."""
        return self._cards.hold_cards(owner_id, card_ids)

    def list_mine(self, owner_id: str) -> list[Card]:
        return self._cards.list_by_owner(owner_id)

    def get(self, owner_id: str, card_id: str) -> Card:
        card = self._cards.get(card_id, owner_id=owner_id)
        if card is None or card.owner_id != owner_id:
            raise CardNotFound()
        return card

    def update(
        self,
        owner_id: str,
        card_id: str,
        changes: dict[str, Any],
        expected_version: int,
    ) -> Card:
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
        # 명함을 지우면 그 명함 내용이 담긴 처리 기록의 사본도 같은 트랜잭션에서 비운다
        with self._transaction():
            self.get(owner_id, card_id)
            self._cards.lock_cards(owner_id, (card_id,))  # 잠금 순서: 명함 먼저, 다른 모듈의 연결 나중
            if self._links is not None:
                self._links.forget_card_links(owner_id, card_id)
            self._cards.delete(card_id, owner_id=owner_id)
            self._processed.forget_card(owner_id, card_id)

    # --- 메모 ---

    def add_note(
        self,
        owner_id: str,
        card_id: str,
        draft: NoteDraft,
        idempotency_key: str | None = None,
    ) -> Note:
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
                    self._cards.delete_note(note.id, owner_id=owner_id, card_id=card_id)
                    return self._replayed(earlier, request)
        return note

    def update_note(
        self,
        owner_id: str,
        card_id: str,
        note_id: str,
        text: str,
        expected_version: int,
    ) -> Note:
        note = self._my_note(owner_id, card_id, note_id)
        if note.version != expected_version:
            raise NoteChangedConcurrently()
        updated = replace(
            note,
            text=checked_note_text(text),
            updated_at=self._clock(),
            version=note.version + 1,
        )
        if not self._cards.update_note_if_version(updated, expected_version=note.version):
            self._my_note(owner_id, card_id, note_id)  # 지워졌으면 NoteNotFound
            raise NoteChangedConcurrently()
        return updated

    def delete_note(self, owner_id: str, card_id: str, note_id: str) -> None:
        with self._transaction():
            self._my_note(owner_id, card_id, note_id)
            # 읽은 뒤 합치기로 메모가 다른 명함으로 옮겨졌으면 지우지 않는다
            if not self._cards.delete_note(note_id, owner_id=owner_id, card_id=card_id):
                raise NoteNotFound()
            self._processed.forget_note(owner_id, note_id)

    # --- 같은 사람 명함 합치기 ---

    def merge_candidates(self, owner_id: str, card_id: str) -> list[MergeCandidate]:
        """card_id 명함과 같은 사람으로 보이는 내 명함들. 새 명함을 저장한 직후나 요청할 때 부른다."""
        card = self.get(owner_id, card_id)
        return find_merge_candidates(card, self._cards.list_by_owner(owner_id))

    def merge(self, owner_id: str, request: MergeRequest, idempotency_key: str) -> MergeResult:
        """두 명함을 합친다. 먼저 저장한 명함을 남기고 다른 명함의 메모를 옮긴 뒤 지운다."""
        if request.first_id == request.second_id:
            raise MergeNotAllowed("second_id", "같은 명함끼리는 합칠 수 없습니다")
        # 1. 요청 고유 번호를 먼저 본다. 다시 보낸 요청이면 명함 상태와 상관없이 처음 결과를 돌려준다
        earlier = self._processed.find(owner_id, idempotency_key)
        if earlier is not None:
            return self._replayed(earlier, request)
        try:
            first = self.get(owner_id, request.first_id)
            second = self.get(owner_id, request.second_id)
            if first.version != request.first_version or second.version != request.second_version:
                raise CardChangedConcurrently()
        except (CardNotFound, CardChangedConcurrently):
            # 처음 확인한 뒤 같은 번호의 요청이 먼저 합치기를 끝냈을 수 있다(지운 명함이 없어 404가 된다)
            earlier = self._processed.find(owner_id, idempotency_key)
            if earlier is not None:
                return self._replayed(earlier, request)
            raise
        plan = plan_merge(
            first,
            second,
            request,
            merge_id=str(uuid.uuid4()),
            past_info_note_id=self._new_id(),
            now=self._clock(),
        )
        try:
            with self._transaction():
                moved: list[dict[str, Any]] = []
                if self._links is not None:
                    # 지울 명함에 붙은 다른 모듈의 연결(회의 참석자)을 먼저 옮긴다. 명함을 지우면 연결도 함께 지워지기 때문이다.
                    # 잠금 순서를 "명함 먼저"로 맞추려고 두 명함을 먼저 잠근다
                    locked = self._cards.lock_cards(owner_id, (plan.target_id, plan.source_id))
                    # 그사이 한쪽이 지워졌으면 옮기지 않는다. 아래 merge_if_current가 "명함 없음"으로 판정한다
                    if locked == {plan.target_id, plan.source_id}:
                        moved = self._links.move_card_links(owner_id, plan.source_id, plan.target_id)
                        plan = replace(plan, moved_links=tuple(moved))
                # 2. 두 명함을 번호 순서로 잠그고 3. 존재와 주인, 판 번호, 합친 뒤 메모 개수를 확인한 뒤 합친다
                outcome = self._cards.merge_if_current(plan, MAX_NOTES)
                if outcome.status != MergeStatus.MERGED and self._links is not None:
                    # 합치지 않았으니 옮긴 연결을 돌려놓는다(트랜잭션이 없는 메모리 저장소도 원래대로 돌아가게)
                    self._links.move_card_links_back(owner_id, plan.source_id, plan.target_id, moved)
                if outcome.status != MergeStatus.MERGED:
                    # 같은 번호의 요청이 동시에 와서 앞 요청이 먼저 합쳤을 수 있다. 그러면 앞 결과를 돌려준다
                    earlier = self._processed.find(owner_id, idempotency_key)
                    if earlier is not None:
                        return self._replayed(earlier, request)
                    if outcome.status == MergeStatus.CARD_MISSING:
                        raise CardNotFound()
                    if outcome.status == MergeStatus.CARD_CHANGED:
                        raise CardChangedConcurrently()
                    raise too_many_notes()
                merged = self.get(owner_id, plan.target_id)
                result = MergeResult(card=merged, merge_id=plan.merge_id, undo_until=plan.undo_until)
                # 지운 명함 내용이 담긴 처리 기록의 사본을 비운다. 되돌리기용 사본은 합친 기록에 기한까지 둔다
                self._processed.forget_card(owner_id, plan.source_id)
                saved = self._processed.save_if_absent(owner_id, idempotency_key, ProcessedRequest(request, result))
                if saved is not None:
                    # 같은 번호로 다른 요청이 먼저 저장했다. 예외로 트랜잭션을 되돌려 이 합치기를 없던 일로 한다.
                    # 한계: 메모리 저장소(개발·시험용)는 트랜잭션이 없어 되돌리지 못한다. 같은 번호로 서로 다른
                    # 합치기가 동시에 오면 거절된 쪽의 합치기도 남는다. PostgreSQL에서는 생기지 않는다.
                    raise _ReplayInstead(saved)
        except _ReplayInstead as replay:
            return self._replayed(replay.earlier, request)
        return result

    def undo_merge(self, owner_id: str, merge_id: str, idempotency_key: str) -> UndoResult:
        """합치기를 되돌린다. 기한(30일) 안이고 아직 되돌리지 않았을 때만 된다."""
        request = UndoRequest(merge_id)
        earlier = self._processed.find(owner_id, idempotency_key)
        if earlier is not None:
            return self._replayed(earlier, request)
        if not _is_canonical_uuid(merge_id):
            raise MergeNotFound()
        try:
            with self._transaction():
                outcome = self._cards.undo_merge_if_allowed(owner_id, merge_id, self._clock())
                if outcome.status != UndoStatus.UNDONE:
                    earlier = self._processed.find(owner_id, idempotency_key)
                    if earlier is not None:
                        return self._replayed(earlier, request)
                    if outcome.status == UndoStatus.MISSING:
                        raise MergeNotFound()
                    raise MergeNotUndoable(outcome.status.value)
                if outcome.target_card_id is None or outcome.source_card_id is None:
                    raise RuntimeError("되돌린 결과에 명함 번호가 없습니다")
                if self._links is not None:
                    # 합칠 때 옮긴 다른 모듈의 연결(회의 참석자)을 되살린 명함으로 돌려보낸다
                    self._links.move_card_links_back(
                        owner_id, outcome.source_card_id, outcome.target_card_id, list(outcome.moved_links)
                    )
                result = UndoResult(
                    target=self.get(owner_id, outcome.target_card_id),
                    restored=self.get(owner_id, outcome.source_card_id),
                    target_fields_restored=outcome.target_fields_restored,
                )
                saved = self._processed.save_if_absent(owner_id, idempotency_key, ProcessedRequest(request, result))
                if saved is not None:
                    raise _ReplayInstead(saved)  # 위 합치기와 같은 이유. 메모리 저장소에서는 되돌려지지 않는다
        except _ReplayInstead as replay:
            return self._replayed(replay.earlier, request)
        return result

    def undoable_merges(self, owner_id: str, card_id: str) -> list[MergeRecord]:
        """card_id 명함을 남긴 쪽으로 한 합치기 중 아직 되돌릴 수 있는 것. 최근 것부터."""
        self.get(owner_id, card_id)
        return self._cards.undoable_merges(owner_id, card_id, self._clock())

    def purge_expired_merges(self) -> int:
        """되돌리기 기한이 지난 합친 기록(지운 명함의 사본 포함)을 지운다. 지운 개수. 서버가 1시간마다 부른다(main.py).
        이어서 되살릴 수 없게 된 지운 명함의 사진도 지운다."""
        removed = self._cards.delete_expired_merges(self._clock())
        if self._photos is not None:
            self._photos.purge_orphans()
        return removed

    def purge_old_requests(self) -> int:
        """24시간이 지난 처리 기록을 지운다. 지운 개수. 서버가 1시간마다 부른다(main.py)."""
        return self._processed.delete_older_than(self._clock() - PROCESSED_REQUEST_TTL)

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
    def _replayed(
        earlier: ProcessedRequest | ForgottenRequest,
        request: CardRegistration | NoteAddition | MergeRequest | UndoRequest,
    ) -> Any:
        """같은 번호로 다시 온 요청. 내용이 같으면 처음 결과, 다르면(종류가 달라도) 거절.
        처음 결과를 그사이 지워 사본을 비운 기록이면 "이미 지운 결과"(ResultGone)."""
        if isinstance(earlier, ForgottenRequest):
            raise ResultGone()
        if earlier.request != request:
            raise IdempotencyConflict()
        return earlier.response


class ScanService:
    """명함 촬영 인식 흐름. 결과는 명함으로 저장하지 않고 돌려주기만 한다(저장은 사용자가 확인한 뒤 명함 등록으로).

    요금을 아끼는 순서:
    1. 같은 사진(같은 바이트)을 재사용 기간 안에 다시 보내면 저장해 둔 결과를 돌려준다. AI도 한도도 쓰지 않는다.
       응답이 끊겨 앱이 같은 사진을 다시 보내는 경우가 여기에 들어간다. 그래서 요청 고유 번호가 필요 없다.
    2. 같은 사진이 처리 중이면 AI를 또 부르지 않고 "처리 중"으로 답한다.
    3. 사진을 줄인 뒤(읽을 수 없는 사진이면 한도를 쓰기 전에 거절), 사용자 한도와 운영 예산을 잡는다. 걸리면 AI를 부르지 않는다.
    4. 끝나면 실제 비용으로 정산한다. 사용자 탓이 아닌 실패(연결 끊김, 시간 초과, AI 서비스 오류)는 사용자 한도 1회를
       돌려준다. 그중 요금이 났는지 모르는 실패는 운영 예산을 최대 비용으로 정산한다.
    """

    def __init__(
        self,
        recognizer: Recognizer | None,
        scans: ScanRepository,
        usage: UsageService,
        *,
        clock: Callable[[], datetime] = _now,
        new_id: Callable[[], str] = lambda: str(uuid.uuid4()),
    ):
        self._recognizer = recognizer
        self._scans = scans
        self._usage = usage
        self._clock = clock
        self._new_id = new_id

    @property
    def available(self) -> bool:
        return self._recognizer is not None

    def scan(self, owner_id: str, image: bytes, media_type: str) -> ScanResult:
        recognizer = self._recognizer
        if recognizer is None:
            raise ScanUnavailable()
        check_scan_image(image, media_type)
        digest = hashlib.sha256(image).hexdigest()
        now = self._clock()

        earlier = self._scans.find_reusable(owner_id, digest, since=now - SCAN_REUSE_WINDOW)
        if earlier is not None and earlier.reading is not None:
            return ScanResult(earlier.id, earlier.reading, reused=True)

        prepared, prepared_type = recognizer.prepare(image, media_type)
        record = ScanRecord(self._new_id(), owner_id, digest, recognizer.model, created_at=now)
        if not self._scans.start(record, stale_before=now - SCAN_STALE_AFTER):
            raise ScanInProgress()
        # 처음 찾아본 뒤 기록을 시작하기 전 사이에 같은 사진의 다른 요청이 끝났을 수 있다(처리 중 고유 색인은
        # 끝난 기록을 막지 못한다). 시작한 뒤 한 번 더 찾아, 있으면 AI를 부르지 않고 그 결과를 돌려준다
        earlier = self._scans.find_reusable(owner_id, digest, since=now - SCAN_REUSE_WINDOW)
        if earlier is not None and earlier.reading is not None:
            self._scans.finish(replace(record, status=ScanStatus.FAILED, error_code="reused", finished_at=self._clock()))
            return ScanResult(earlier.id, earlier.reading, reused=True)
        try:
            reservation = self._usage.reserve(owner_id, UsageKind.SCAN, recognizer.max_cost_micro_usd())
        except Exception:
            # 한도·예산에 걸렸다. AI는 부르지 않았으므로 비용 없이 실패로 닫는다
            self._scans.finish(replace(record, status=ScanStatus.FAILED, error_code="limit", finished_at=self._clock()))
            raise

        outcome = self._recognize(recognizer, prepared, prepared_type)
        if outcome.usage is not None:
            cost = cost_micro_usd(outcome.usage, recognizer.price)
        elif outcome.may_be_billed:
            cost = recognizer.max_cost_micro_usd()  # 요금이 났는지 모르면 최대 비용으로 정산한다
        else:
            cost = 0
        try:
            self._usage.settle(reservation, cost, refund_count=outcome.refund_count)
        finally:
            # 정산이 실패해도(DB 오류 등) 처리 중 기록이 2분 동안 같은 사진을 막지 않게 기록은 닫는다
            self._scans.finish(
                replace(
                    record,
                    status=outcome.status,
                    usage=outcome.usage,
                    cost_micro_usd=cost,
                    error_code=outcome.error_code,
                    reading=outcome.reading,
                    finished_at=self._clock(),
                )
            )
        if outcome.status != ScanStatus.DONE or outcome.reading is None:
            raise ScanFailed(outcome.status, outcome.error_code)
        return ScanResult(record.id, outcome.reading, reused=False)

    def erase_owner(self, owner_id: str) -> None:
        """계정 삭제용. 그 사용자의 인식 기록을 지운다. 계정 삭제 트랜잭션 안에서 부른다."""
        self._scans.erase_owner(owner_id)

    def purge_old_readings(self) -> int:
        """재사용 기간이 지난 인식 결과(이름·연락처·손글씨)를 비운다. 비용과 상태 기록은 남긴다. 비운 개수.
        서버가 켜져 있는 동안 main.py가 10분마다 부른다."""
        return self._scans.forget_readings(self._clock() - SCAN_REUSE_WINDOW)

    @staticmethod
    def _recognize(recognizer: Recognizer, image: bytes, media_type: str) -> RecognitionOutcome:
        try:
            return recognizer.recognize(image, media_type)
        except Exception:
            # 인식기는 예외를 내지 않기로 했지만, 예상하지 못한 오류에도 예약과 기록이 남지 않게 실패로 바꾼다.
            # 요금이 났는지 모르므로 운영 예산은 최대 비용으로, 사용자 한도는 돌려준다
            logger.exception("명함 인식: 예상하지 못한 오류")
            return RecognitionOutcome(ScanStatus.FAILED, error_code="unexpected", refund_count=True)
