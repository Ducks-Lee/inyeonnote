"""메모리 저장소. 개발과 테스트용이며 서버를 끄면 내용이 사라진다."""

import threading
from dataclasses import replace
from datetime import datetime

from namecard_server.exchanges.domain import CardContent, ExchangeRequest, MyCard, Status


class InMemoryExchangeRepository:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._cards: dict[str, MyCard] = {}
        self._requests: dict[str, ExchangeRequest] = {}
        self._photos: dict[str, tuple[str, bytes]] = {}  # 사용자 번호 → (사진 번호, JPEG)

    def transaction(self) -> threading.RLock:
        """메모리 저장소용 트랜잭션 대신: 한 흐름(예: 승인) 동안 저장소를 잠가 같은 요청을 두 번 처리하지 않게 한다."""
        return self._lock

    def get_my_card(self, user_id: str) -> MyCard | None:
        with self._lock:
            return self._cards.get(user_id)

    def lock_my_card(self, user_id: str) -> MyCard | None:
        return self.get_my_card(user_id)

    def put_my_card(self, card: MyCard) -> None:
        with self._lock:
            self._cards[card.user_id] = card

    def my_card_by_token(self, token: str) -> MyCard | None:
        with self._lock:
            return next((c for c in self._cards.values() if c.link_token == token), None)

    def get_photo(self, user_id: str, photo_id: str | None = None) -> bytes | None:
        with self._lock:
            found = self._photos.get(user_id)
        if found is None or (photo_id is not None and found[0] != photo_id):
            return None
        return found[1]

    def put_photo(self, user_id: str, photo_id: str, jpeg: bytes) -> None:
        with self._lock:
            self._photos[user_id] = (photo_id, jpeg)
            self._cards[user_id] = replace(self._cards[user_id], photo_id=photo_id)

    def delete_photo(self, user_id: str) -> None:
        with self._lock:
            self._photos.pop(user_id, None)
            if user_id in self._cards:
                self._cards[user_id] = replace(self._cards[user_id], photo_id=None)

    def count_requests_since(self, requester_id: str, since: datetime) -> int:
        with self._lock:
            return sum(1 for r in self._requests.values() if r.requester_id == requester_id and r.created_at >= since)

    def pending_between(self, owner_id: str, requester_id: str) -> ExchangeRequest | None:
        with self._lock:
            return next(
                (
                    r
                    for r in self._requests.values()
                    if r.owner_id == owner_id and r.requester_id == requester_id and r.status == Status.PENDING
                ),
                None,
            )

    def approved_between(self, user_a: str, user_b: str, since: datetime) -> ExchangeRequest | None:
        pair = {user_a, user_b}
        with self._lock:
            found = [
                r
                for r in self._requests.values()
                if {r.owner_id, r.requester_id} == pair
                and r.status == Status.APPROVED
                and r.decided_at is not None
                and r.decided_at >= since
            ]
        return max(found, key=lambda r: r.decided_at, default=None)

    def add_request(self, request: ExchangeRequest) -> None:
        with self._lock:
            self._requests[request.id] = request

    def replace_request(self, request: ExchangeRequest) -> None:
        with self._lock:
            self._requests[request.id] = request

    def lock_request(self, owner_id: str, request_id: str) -> ExchangeRequest | None:
        with self._lock:
            r = self._requests.get(request_id)
            return r if r is not None and r.owner_id == owner_id else None

    def incoming(self, owner_id: str, now: datetime) -> list[ExchangeRequest]:
        with self._lock:
            found = [
                r
                for r in self._requests.values()
                if r.owner_id == owner_id and r.status == Status.PENDING and r.expires_at > now
            ]
        return sorted(found, key=lambda r: r.created_at, reverse=True)

    def outgoing(self, requester_id: str, since: datetime) -> list[ExchangeRequest]:
        with self._lock:
            found = [r for r in self._requests.values() if r.requester_id == requester_id and r.created_at >= since]
        return sorted(found, key=lambda r: r.created_at, reverse=True)

    def lock_pending_from(self, requester_id: str, now: datetime) -> list[ExchangeRequest]:
        with self._lock:
            return [
                r
                for r in self._requests.values()
                if r.requester_id == requester_id and r.status == Status.PENDING and r.expires_at > now
            ]

    def update_pending_request(self, request_id: str, requester_card: CardContent, expires_at: datetime) -> None:
        with self._lock:
            r = self._requests.get(request_id)
            if r is not None and r.status == Status.PENDING:
                self._requests[request_id] = replace(r, requester_card=requester_card, expires_at=expires_at)

    def erase_user(self, user_id: str) -> None:
        with self._lock:
            self._cards.pop(user_id, None)
            self._photos.pop(user_id, None)
            for rid in [r.id for r in self._requests.values() if user_id in (r.owner_id, r.requester_id)]:
                del self._requests[rid]

    def purge_requests_before(self, before: datetime) -> int:
        with self._lock:
            old = [r.id for r in self._requests.values() if r.expires_at < before]
            for rid in old:
                del self._requests[rid]
            return len(old)
