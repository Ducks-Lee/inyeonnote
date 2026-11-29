"""명함 교환 흐름: 내 전자명함 만들기·고치기, 웹 명함 주소 바꾸기, 웹 명함 보기, 교환 요청, 받은 요청 승인·거절.

승인하면 한 트랜잭션 안에서 양쪽 명함 목록에 서로의 명함을 저장하고(명함 모듈 창구), 인맥 관리 연락 기록에
수단 "교환"을 남긴다(인맥 관리 모듈 창구)."""

import secrets
import uuid
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime

from namecard_server.cards import CardFields, NoteDraft
from namecard_server.exchanges.domain import (
    CARD_FIELDS,
    DEFAULT_PUBLIC,
    KEEP_DECIDED_FOR,
    LINK_TOKEN_BYTES,
    RECENT_EXCHANGE_WINDOW,
    REQUEST_LIMIT_WINDOW,
    REQUEST_TTL,
    CardBook,
    CardContent,
    Channel,
    ContactRecorder,
    ExchangeChanged,
    ExchangeClosed,
    ExchangeNotFound,
    ExchangeRepository,
    ExchangeRequest,
    ExchangeValidationError,
    LinkNotFound,
    MyCard,
    MyCardChanged,
    MyCardRequired,
    PhotoNotFound,
    PhotoProcessor,
    SelfExchange,
    Status,
    TooManyRequests,
    check_photo_upload,
    checked_public_fields,
    extra_errors,
    only_public,
    public_errors,
    received_note,
    request_limit_reached,
)


def _now() -> datetime:
    return datetime.now(UTC)


def _new_id() -> str:
    return str(uuid.uuid4())


def _new_token() -> str:
    return secrets.token_urlsafe(LINK_TOKEN_BYTES)


def _is_uuid(value: str) -> bool:
    try:
        return str(uuid.UUID(value)) == value
    except ValueError:
        return False


def _card_fields(content: CardContent) -> CardFields:
    return CardFields(**{name: getattr(content, name) for name in CARD_FIELDS})


@dataclass(frozen=True)
class ApproveResult:
    request: ExchangeRequest
    card_id: str  # 승인한 사람의 명함 목록에 생긴 상대 명함


class ExchangeService:
    def __init__(
        self,
        exchanges: ExchangeRepository,
        cards: CardBook,
        contacts: ContactRecorder,
        clock: Callable[[], datetime] = _now,
        new_id: Callable[[], str] = _new_id,
        new_token: Callable[[], str] = _new_token,
        transaction: Callable[[], AbstractContextManager[object]] = nullcontext,
        photos: PhotoProcessor | None = None,
    ):
        self._exchanges = exchanges
        self._cards = cards
        self._contacts = contacts
        self._clock = clock
        self._new_id = new_id
        self._new_token = new_token
        self._transaction = transaction
        self._photos = photos

    def now(self) -> datetime:
        return self._clock()

    # --- 내 전자명함 ---

    def my_card(self, user_id: str) -> MyCard | None:
        return self._exchanges.get_my_card(user_id)

    def save_my_card(
        self,
        user_id: str,
        content: CardContent,
        public_fields: list[str] | None = None,
        expected_version: int | None = None,
    ) -> MyCard:
        """내 전자명함을 처음 만들거나 고친다. public_fields가 None이면 처음에는 기본값, 고칠 때는 그대로 둔다.
        expected_version이 지금 판 번호와 다르면 다른 폰에서 먼저 고친 것이라 MyCardChanged."""
        card_part = self._cards.check_fields(_card_fields(content))
        cleaned = CardContent(
            **asdict(card_part),
            career=content.career.strip(),
            interests=content.interests.strip(),
        )
        errors = extra_errors(cleaned)
        if errors:
            raise ExchangeValidationError(errors)
        now = self._clock()
        with self._transaction():
            current = self._exchanges.lock_my_card(user_id)
            if current is not None and expected_version is not None and expected_version != current.version:
                raise MyCardChanged()
            if public_fields is not None:
                public = checked_public_fields(public_fields)
            elif current is not None:
                public = current.public_fields
            else:
                public = DEFAULT_PUBLIC
            errors = public_errors(cleaned, public)
            if errors:
                raise ExchangeValidationError(errors)
            if current is None:
                saved = MyCard(user_id, cleaned, public, self._new_token(), now, now)
            else:
                saved = replace(current, content=cleaned, public_fields=public, updated_at=now, version=current.version + 1)
            self._exchanges.put_my_card(saved)
            if current is not None and set(current.public_fields) - set(public):
                self._hide_in_pending_requests(user_id, public, now)
            if current is not None and current.photo_is_public and not saved.photo_is_public:
                # 사진을 비공개로 돌렸다. 이 사람에게서 교환으로 받은 사진 복사본을 모두 지운다
                self._cards.forget_photos_from(user_id)
            return saved

    def _hide_in_pending_requests(self, user_id: str, public: tuple[str, ...], now: datetime) -> None:
        """트랜잭션 안, 내 전자명함 줄을 잠근 채로 부른다. 공개를 끈 칸을 내가 보낸 승인 전 요청에서도 비운다.

        요청에 담긴 나머지 내용은 그대로 둔다. 상대가 화면에서 본 것보다 새 내용이 저장되는 일 없이, 숨긴 칸만 빠진다.
        비우고 나니 이름도 회사도 없으면(받는 사람 명함 목록에 저장할 수 없다) 그 요청은 기한을 바로 끝낸다.
        보낸 사람이 지금 공개 칸으로 다시 요청하면 된다.

        잠금 순서는 승인과 같다(내 전자명함 줄 → 요청 줄). 요청 줄을 잠그고 읽고, 내용과 기한만 바꾼다.
        그래서 승인이나 거절과 엇갈려도 숨긴 칸이 저장되거나 거절이 되돌려지지 않는다.
        """
        for request in self._exchanges.lock_pending_from(user_id, now):
            narrowed = only_public(request.requester_card, public)
            if narrowed == request.requester_card:
                continue
            expires_at = now if not (narrowed.name or narrowed.company) else request.expires_at
            self._exchanges.update_pending_request(request.id, narrowed, expires_at)

    def renew_link(self, user_id: str) -> MyCard:
        """[링크 새로 만들기]: 웹 명함 주소 값을 바꾼다. 이전 주소와 QR은 바로 열리지 않는다."""
        with self._transaction():
            current = self._exchanges.lock_my_card(user_id)
            if current is None:
                raise MyCardRequired()
            saved = replace(current, link_token=self._new_token(), updated_at=self._clock(), version=current.version + 1)
            self._exchanges.put_my_card(saved)
            return saved

    # --- 내 전자명함 사진 ---

    def set_photo(self, user_id: str, data: bytes) -> MyCard:
        """사진을 올리거나 바꾼다. 실제 내용으로 종류(JPEG·PNG·WebP)와 크기를 확인하고, 정사각형 JPEG로 다시 만들어
        메타데이터(위치 등)를 지운 뒤 저장한다. 내 전자명함이 먼저 있어야 한다."""
        if self._photos is None:
            raise RuntimeError("사진 처리 부품이 연결되지 않았습니다")
        kind = check_photo_upload(data)
        if self._exchanges.get_my_card(user_id) is None:  # 그림을 다시 만드는 일을 하기 전에 먼저 거른다
            raise MyCardRequired()
        jpeg = self._photos.normalize(data, kind)
        with self._transaction():
            current = self._exchanges.lock_my_card(user_id)
            if current is None:
                raise MyCardRequired()
            # 판 번호(version)는 올리지 않는다. 사진은 명함 칸과 따로 바뀌어, 다른 폰에서 칸을 고치던 내용을 막지 않게 한다
            saved = replace(current, photo_id=self._new_id(), updated_at=self._clock())
            self._exchanges.put_my_card(saved)
            self._exchanges.put_photo(user_id, saved.photo_id, jpeg)
            if current.has_photo:
                # 사진을 바꿨다. 예전 사진의 복사본은 지우고 새 사진으로 바꿔 주지는 않는다(다시 교환하면 새로 받는다)
                self._cards.forget_photos_from(user_id)
            return saved

    def remove_photo(self, user_id: str) -> MyCard:
        with self._transaction():
            current = self._exchanges.lock_my_card(user_id)
            if current is None:
                raise MyCardRequired()
            if not current.has_photo:
                return current
            saved = replace(current, photo_id=None, updated_at=self._clock())
            self._exchanges.put_my_card(saved)
            self._exchanges.delete_photo(user_id)
            self._cards.forget_photos_from(user_id)  # 사진을 지웠다. 이 사람에게서 받은 복사본도 지운다
            return saved

    def my_photo(self, user_id: str) -> bytes:
        """내 사진(공개 여부와 상관없이 나에게는 보인다)."""
        return self._public_or_own_photo(self._exchanges.get_my_card(user_id), own=True)

    def photo_by_link(self, token: str) -> bytes:
        """웹 명함 주소로 그 사람의 사진. 공개하지 않았거나 없으면 PhotoNotFound."""
        return self._public_or_own_photo(self.card_by_link(token), own=False)

    def requester_photo(self, owner_id: str, request_id: str) -> bytes:
        """받은 교환 요청(승인 기다림)의 요청한 사람 사진. 그 사람이 지금 사진을 공개하고 있을 때만 준다."""
        if not _is_uuid(request_id):
            raise PhotoNotFound()
        with self._transaction():
            request = self._exchanges.lock_request(owner_id, request_id)
        if request is None or request.status_at(self._clock()) != Status.PENDING:
            raise PhotoNotFound()
        return self._public_or_own_photo(self._exchanges.get_my_card(request.requester_id), own=False)

    def shows_requester_photo(self, request: ExchangeRequest) -> bool:
        card = self._exchanges.get_my_card(request.requester_id)
        return card is not None and card.photo_is_public

    def _public_or_own_photo(self, card: MyCard | None, own: bool) -> bytes:
        if card is None or not (card.has_photo if own else card.photo_is_public):
            raise PhotoNotFound()
        jpeg = self._exchanges.get_photo(card.user_id, card.photo_id)
        if jpeg is None:
            raise PhotoNotFound()
        return jpeg

    # --- 웹 명함 보기 ---

    def card_by_link(self, token: str) -> MyCard:
        """웹 명함 주소 값으로 그 사람의 전자명함을 찾는다. 공개 내용은 MyCard.public_content만 쓴다."""
        card = self._exchanges.my_card_by_token(token) if token else None
        if card is None:
            raise LinkNotFound()
        return card

    # --- 교환 요청 ---

    def request_exchange(self, requester_id: str, token: str, channel: Channel) -> ExchangeRequest:
        """B(requester)가 A의 웹 명함 주소로 교환을 요청한다. B의 공개 명함을 함께 보낸다.
        두 사람 사이에 승인 기다리는 요청이 있으면 새로 만들지 않고 그 요청의 내용과 기한을 새로 한다.
        A가 이미 B에게 보낸 요청이 승인을 기다리고 있으면(서로 요청), 새 요청을 만들지 않고 그 요청을 B가 승인한 것으로
        처리한다. 이때 돌려주는 요청은 B가 받은 쪽(owner)이고 상태가 승인이다.
        두 사람이 RECENT_EXCHANGE_WINDOW 안에 교환을 마쳤으면 새 요청 없이 그 승인된 요청을 돌려준다."""
        owner = self.card_by_link(token)
        if owner.user_id == requester_id:
            raise SelfExchange()
        if self._exchanges.get_my_card(requester_id) is None:
            raise MyCardRequired()
        with self._transaction():
            # 같은 두 사람의 요청이 동시에 와도(같은 방향이든 서로 반대 방향이든) 하나만 남게,
            # 두 사람의 전자명함 줄을 늘 같은 순서로 잠근다
            locked = {uid: self._exchanges.lock_my_card(uid) for uid in sorted((owner.user_id, requester_id))}
            # 시각은 잠근 뒤에 읽는다. 기다리는 동안 다른 작업이 요청의 기한을 지금으로 바꿔 끝냈으면 끝난 것으로 본다
            now = self._clock()
            mine, them = locked[requester_id], locked[owner.user_id]
            if mine is None:
                raise MyCardRequired()
            # 잠그기 전에 주인이 [링크 새로 만들기]를 눌렀으면 이 주소는 이미 막혔다
            if them is None or them.link_token != token:
                raise LinkNotFound()
            recent = self._exchanges.approved_between(requester_id, owner.user_id, now - RECENT_EXCHANGE_WINDOW)
            if recent is not None:
                return recent
            earlier = self._exchanges.pending_between(owner.user_id, requester_id)
            reverse = self._exchanges.pending_between(requester_id, owner.user_id)
            if reverse is not None and reverse.status_at(now) == Status.PENDING:
                # 상대의 공개 명함은 잠근 뒤 읽은 최신 내용(지금 웹 명함에 보이는 것)으로 저장한다
                done = self._complete(replace(reverse, requester_card=them.public_content), mine, now).request
                if earlier is not None:
                    # 반대 방향 요청도 남아 있었으면(이전 판에서 생긴 경우) 같은 교환으로 닫는다. 나중에 승인해 두 벌이 생기지 않게
                    self._exchanges.replace_request(
                        replace(
                            earlier,
                            status=Status.APPROVED,
                            decided_at=now,
                            owner_card_id=done.requester_card_id,
                            requester_card_id=done.owner_card_id,
                        )
                    )
                return done
            if earlier is not None and earlier.status_at(now) == Status.PENDING:
                refreshed = replace(earlier, requester_card=mine.public_content, channel=channel, expires_at=now + REQUEST_TTL)
                self._exchanges.replace_request(refreshed)
                return refreshed
            if request_limit_reached(self._exchanges.count_requests_since(requester_id, now - REQUEST_LIMIT_WINDOW)):
                raise TooManyRequests()
            request = ExchangeRequest(
                id=self._new_id(),
                owner_id=owner.user_id,
                requester_id=requester_id,
                requester_card=mine.public_content,
                channel=channel,
                status=Status.PENDING,
                created_at=now,
                expires_at=now + REQUEST_TTL,
            )
            if earlier is not None:  # 기한이 지난 요청은 새 요청으로 바꾼다
                self._exchanges.replace_request(replace(request, id=earlier.id))
                return replace(request, id=earlier.id)
            self._exchanges.add_request(request)
            return request

    def incoming(self, owner_id: str) -> list[ExchangeRequest]:
        return self._exchanges.incoming(owner_id, self._clock())

    def outgoing(self, requester_id: str) -> list[ExchangeRequest]:
        return self._exchanges.outgoing(requester_id, self._clock() - KEEP_DECIDED_FOR)

    def approve(self, owner_id: str, request_id: str, seen_expires_at: datetime | None = None) -> ApproveResult:
        """A가 받은 요청을 승인한다. 양쪽 명함 목록에 서로의 공개 명함을 저장하고 연락 기록 "교환"을 남긴다.
        이미 승인한 요청을 다시 승인하면 처음 결과를 돌려준다(명함이 두 장 생기지 않는다).
        seen_expires_at: A가 화면에서 본 요청의 기한. 요청한 사람이 다시 요청하면 기한이 바뀌므로, 다르면 A가 본 내용과
        저장될 내용이 다를 수 있어 ExchangeChanged."""
        if not _is_uuid(request_id):
            raise ExchangeNotFound()
        with self._transaction():  # 요청한 사람이 누구인지 먼저 읽는다(잠금은 이 짧은 트랜잭션이 끝나면 풀린다)
            peek = self._exchanges.lock_request(owner_id, request_id)
        if peek is None:
            raise ExchangeNotFound()
        with self._transaction():
            # 교환 요청(request_exchange)과 같은 잠금 순서: 두 사람의 전자명함 줄(번호 순서) → 요청 줄.
            # 사진을 복사하는 동안 상대가 사진을 바꾸거나 지워, 지워야 할 예전 사진의 복사본이 남는 일을 막는다
            locked = {uid: self._exchanges.lock_my_card(uid) for uid in sorted((owner_id, peek.requester_id))}
            request = self._exchanges.lock_request(owner_id, request_id)
            if request is None or request.requester_id != peek.requester_id:
                raise ExchangeNotFound()
            # 시각은 잠근 뒤에 읽는다. 공개 칸 변경이 요청의 기한을 지금으로 바꿔 끝냈으면 422가 아니라 409(기한 지남)다
            now = self._clock()
            status = request.status_at(now)
            if status == Status.APPROVED and request.owner_card_id is not None:
                return ApproveResult(request, request.owner_card_id)
            if status != Status.PENDING:
                raise ExchangeClosed(status)
            if seen_expires_at is not None and seen_expires_at != request.expires_at:
                raise ExchangeChanged()
            owner = locked[owner_id]
            if owner is None:  # 승인하기 전에 내 전자명함을 지울 수는 없지만, 계정 삭제 중일 수 있다
                raise ExchangeNotFound()
            return self._complete(request, owner, now)

    def _complete(self, request: ExchangeRequest, owner: MyCard, now: datetime) -> ApproveResult:
        """트랜잭션 안에서 부른다. 양쪽 명함 목록에 서로의 공개 명함을 저장하고 연락 기록 "교환"을 남긴 뒤 승인으로 바꾼다."""
        owner_id = owner.user_id
        for_owner = self._save_received(owner_id, request.requester_card)
        for_requester = self._save_received(request.requester_id, owner.public_content)
        # 상대가 지금 공개하고 있는 사진의 복사본을 받은 명함에 붙인다. 보낸 사람을 함께 남겨, 그 사람이 사진을 지우거나
        # 바꾸거나 비공개로 돌리거나 계정을 지우면 복사본도 지운다
        self._copy_public_photo(self._exchanges.get_my_card(request.requester_id), owner_id, for_owner)
        self._copy_public_photo(owner, request.requester_id, for_requester)
        self._contacts.record_exchange(owner_id, for_owner)
        self._contacts.record_exchange(request.requester_id, for_requester)
        done = replace(
            request,
            status=Status.APPROVED,
            decided_at=now,
            owner_card_id=for_owner,
            requester_card_id=for_requester,
        )
        self._exchanges.replace_request(done)
        return ApproveResult(done, for_owner)

    def reject(self, owner_id: str, request_id: str) -> ExchangeRequest:
        if not _is_uuid(request_id):
            raise ExchangeNotFound()
        now = self._clock()
        with self._transaction():
            request = self._exchanges.lock_request(owner_id, request_id)
            if request is None:
                raise ExchangeNotFound()
            status = request.status_at(now)
            if status == Status.REJECTED:
                return request
            if status != Status.PENDING:
                raise ExchangeClosed(status)
            done = replace(request, status=Status.REJECTED, decided_at=now)
            self._exchanges.replace_request(done)
            return done

    # --- 계정 삭제와 정리 ---

    def erase_owner(self, owner_id: str) -> None:
        """계정 삭제용. 내 전자명함과 내가 보내거나 받은 교환 요청을 지운다.
        다른 사람들이 나에게서 교환으로 받은 내 사진 복사본도 지운다."""
        with self._transaction():
            # 잠금 순서를 승인·사진 바꾸기와 맞춘다: 내 전자명함 줄 → (받은 사진 복사본, 요청 줄)
            self._exchanges.lock_my_card(owner_id)
            self._cards.forget_photos_from(owner_id)
            self._exchanges.erase_user(owner_id)

    def purge_old_requests(self) -> int:
        """기한이 지나고 30일이 더 지난 요청(승인·거절된 것 포함)을 지운다."""
        return self._exchanges.purge_requests_before(self._clock() - KEEP_DECIDED_FOR)

    def _copy_public_photo(self, sender: MyCard | None, receiver_id: str, card_id: str) -> None:
        if sender is None or not sender.photo_is_public:
            return
        jpeg = self._exchanges.get_photo(sender.user_id, sender.photo_id)  # 공개 여부를 본 명함과 같은 사진일 때만
        if jpeg is not None:
            self._cards.attach_received_photo(receiver_id, card_id, jpeg, sender.user_id)

    def _save_received(self, owner_id: str, content: CardContent) -> str:
        note = received_note(content)
        notes = (NoteDraft(note),) if note else ()
        return self._cards.register(owner_id, _card_fields(content), notes=notes).id
