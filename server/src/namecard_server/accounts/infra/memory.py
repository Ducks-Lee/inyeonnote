"""메모리 저장소. 시험과 데이터베이스 없는 개발용. 서버를 끄면 사라진다."""

import threading
from dataclasses import replace
from datetime import datetime
from uuid import UUID

from namecard_server.accounts.domain import DeletedAccount, LoginIdentity, LoginSession, User


class InMemoryAccountRepository:
    def __init__(self) -> None:
        self._users: dict[UUID, User] = {}
        self._identities: dict[tuple[str, str], LoginIdentity] = {}
        self.archived: list[DeletedAccount] = []
        self._lock = threading.Lock()

    def find_user_by_identity(self, provider: str, subject: str) -> User | None:
        with self._lock:
            identity = self._identities.get((provider, subject))
            return self._users.get(identity.user_id) if identity else None

    def get_or_create(self, user: User, identity: LoginIdentity) -> tuple[User, bool]:
        with self._lock:
            existing = self._identities.get((identity.provider, identity.subject))
            if existing is not None:
                return self._users[existing.user_id], False
            self._users[user.id] = user
            self._identities[(identity.provider, identity.subject)] = identity
            return user, True

    def record_login(self, provider: str, subject: str, at: datetime, email: str | None) -> None:
        with self._lock:
            identity = self._identities.get((provider, subject))
            if identity is not None and identity.last_login_at <= at:  # 늦게 끝난 옛 요청이 덮어쓰지 않게
                self._identities[(provider, subject)] = replace(identity, last_login_at=at, email=email)

    def ensure_user(self, user: User) -> None:
        with self._lock:
            self._users.setdefault(user.id, user)

    def get_user(self, user_id: UUID) -> User | None:
        with self._lock:
            return self._users.get(user_id)

    def identities_of(self, user_id: UUID) -> list[LoginIdentity]:
        with self._lock:
            found = [i for i in self._identities.values() if i.user_id == user_id]
        return sorted(found, key=lambda i: (i.created_at, str(i.id)))

    def lock_user(self, user_id: UUID) -> User | None:
        # 메모리 저장소는 트랜잭션이 없다. 삭제 중 동시 요청은 각 저장소의 잠금으로만 막는다
        return self.get_user(user_id)

    def delete_user(self, user_id: UUID) -> None:
        with self._lock:
            self._users.pop(user_id, None)
            for key in [k for k, i in self._identities.items() if i.user_id == user_id]:
                del self._identities[key]

    def request_deletion(self, user_id: UUID, at: datetime) -> None:
        with self._lock:
            user = self._users.get(user_id)
            if user is not None and user.deletion_requested_at is None:
                self._users[user_id] = replace(user, deletion_requested_at=at)

    def cancel_deletion(self, user_id: UUID) -> None:
        with self._lock:
            user = self._users.get(user_id)
            if user is not None:
                self._users[user_id] = replace(user, deletion_requested_at=None)

    def users_due_for_deletion(self, requested_before: datetime, limit: int) -> list[UUID]:
        with self._lock:
            due = [u for u in self._users.values()
                   if u.deletion_requested_at is not None and u.deletion_requested_at <= requested_before]
        due.sort(key=lambda u: u.deletion_requested_at or requested_before)
        return [u.id for u in due[:limit]]

    def archive_deleted(self, records: list[DeletedAccount]) -> None:
        with self._lock:
            self.archived.extend(records)

    def latest_archived(self, fingerprint: bytes) -> DeletedAccount | None:
        with self._lock:
            found = [r for r in self.archived if r.identity_fingerprint == fingerprint]
        return max(found, key=lambda r: r.deleted_at, default=None)

    def purge_archived(self, deleted_before: datetime) -> int:
        with self._lock:
            before = len(self.archived)
            self.archived = [r for r in self.archived if r.deleted_at >= deleted_before]
            return before - len(self.archived)


class InMemorySessionRepository:
    def __init__(self) -> None:
        self._sessions: dict[bytes, LoginSession] = {}
        self._lock = threading.Lock()

    def add(self, session: LoginSession) -> None:
        with self._lock:
            self._sessions[session.token_hash] = session

    def find(self, token_hash: bytes) -> LoginSession | None:
        with self._lock:
            return self._sessions.get(token_hash)

    def revoke(self, token_hash: bytes, at: datetime) -> None:
        with self._lock:
            session = self._sessions.get(token_hash)
            if session is not None and session.revoked_at is None:
                self._sessions[token_hash] = replace(session, revoked_at=at)

    def delete_for_user(self, user_id: UUID) -> None:
        with self._lock:
            for token_hash in [h for h, s in self._sessions.items() if s.user_id == user_id]:
                del self._sessions[token_hash]


class InMemoryNonceRepository:
    def __init__(self) -> None:
        # 번호 해시 → (기한, 사용 여부)
        self._nonces: dict[bytes, tuple[datetime, bool]] = {}
        self._lock = threading.Lock()

    def add(self, nonce_hash: bytes, created_at: datetime, expires_at: datetime) -> None:
        with self._lock:
            self._nonces[nonce_hash] = (expires_at, False)

    def consume(self, nonce_hash: bytes, now: datetime) -> bool:
        with self._lock:
            found = self._nonces.get(nonce_hash)
            if found is None or found[1] or found[0] <= now:
                return False
            self._nonces[nonce_hash] = (found[0], True)
            return True

    def purge_expired(self, now: datetime) -> int:
        with self._lock:
            expired = [h for h, (expires_at, _) in self._nonces.items() if expires_at <= now]
            for h in expired:
                del self._nonces[h]
            return len(expired)
