"""계정 PostgreSQL 저장소. 표: users, login_identities, login_sessions (0003), login_nonces (0007), deleted_accounts (0012)."""

from datetime import datetime
from typing import Any
from uuid import UUID

from namecard_server.accounts.domain import DeletedAccount, LoginIdentity, LoginSession, User
from namecard_server.shared.db import PostgresDatabase


def _user(row: dict[str, Any]) -> User:
    return User(
        id=row["id"],
        display_name=row["display_name"],
        created_at=row["created_at"],
        deletion_requested_at=row["deletion_requested_at"],
    )


def _identity(row: dict[str, Any]) -> LoginIdentity:
    return LoginIdentity(
        id=row["id"],
        user_id=row["user_id"],
        provider=row["provider"],
        subject=row["subject"],
        email=row["email"],
        created_at=row["created_at"],
        last_login_at=row["last_login_at"],
    )


class _IdentityTaken(Exception):
    """같은 로그인 신원을 다른 요청이 먼저 저장했다. 이번에 넣은 사용자 줄을 되돌리기 위한 내부 신호."""


class PostgresAccountRepository:
    def __init__(self, db: PostgresDatabase):
        self._db = db

    def find_user_by_identity(self, provider: str, subject: str) -> User | None:
        with self._db.connection() as conn:
            row = conn.execute(
                "SELECT u.* FROM login_identities i JOIN users u ON u.id = i.user_id"
                " WHERE i.provider = %s AND i.subject = %s",
                (provider, subject),
            ).fetchone()
        return _user(row) if row else None

    def get_or_create(self, user: User, identity: LoginIdentity) -> tuple[User, bool]:
        with self._db.connection() as conn:
            try:
                # 저장점 안에서 사용자와 로그인 수단을 함께 넣는다. 다른 요청이 같은 신원을 먼저 넣었으면
                # ON CONFLICT가 그 요청의 커밋을 기다린 뒤 아무것도 넣지 않으므로, 저장점을 되돌려 사용자 줄도 지운다.
                with conn.transaction():
                    conn.execute(
                        "INSERT INTO users (id, display_name, created_at) VALUES (%s, %s, %s)",
                        (user.id, user.display_name, user.created_at),
                    )
                    inserted = conn.execute(
                        "INSERT INTO login_identities"
                        " (id, user_id, provider, subject, email, created_at, last_login_at)"
                        " VALUES (%s, %s, %s, %s, %s, %s, %s)"
                        " ON CONFLICT (provider, subject) DO NOTHING RETURNING id",
                        (
                            identity.id,
                            identity.user_id,
                            identity.provider,
                            identity.subject,
                            identity.email,
                            identity.created_at,
                            identity.last_login_at,
                        ),
                    ).fetchone()
                    if inserted is None:
                        raise _IdentityTaken()
                return user, True
            except _IdentityTaken:
                pass
        existing = self.find_user_by_identity(identity.provider, identity.subject)
        if existing is None:  # 먼저 넣은 쪽이 바로 지운 아주 드문 경우
            raise RuntimeError("로그인 신원을 저장하지 못했습니다. 다시 시도하세요")
        return existing, False

    def record_login(self, provider: str, subject: str, at: datetime, email: str | None) -> None:
        with self._db.connection() as conn:
            conn.execute(
                "UPDATE login_identities SET last_login_at = %s, email = %s"
                " WHERE provider = %s AND subject = %s AND last_login_at <= %s",  # 늦게 끝난 옛 요청이 덮어쓰지 않게
                (at, email, provider, subject, at),
            )

    def ensure_user(self, user: User) -> None:
        with self._db.connection() as conn:
            conn.execute(
                "INSERT INTO users (id, display_name, created_at) VALUES (%s, %s, %s) ON CONFLICT (id) DO NOTHING",
                (user.id, user.display_name, user.created_at),
            )

    def get_user(self, user_id: UUID) -> User | None:
        with self._db.connection() as conn:
            row = conn.execute("SELECT * FROM users WHERE id = %s", (user_id,)).fetchone()
        return _user(row) if row else None

    def identities_of(self, user_id: UUID) -> list[LoginIdentity]:
        with self._db.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM login_identities WHERE user_id = %s ORDER BY created_at, id", (user_id,)
            ).fetchall()
        return [_identity(r) for r in rows]

    def lock_user(self, user_id: UUID) -> User | None:
        with self._db.connection() as conn:
            # FOR NO KEY UPDATE: 같은 계정의 삭제 요청끼리는 막지만, 외래 키 확인 잠금(KEY SHARE)과는 겹치지 않는다.
            # FOR UPDATE로 잡으면, 명함을 잠근 채 합친 기록을 넣으려는(사용자 줄에 KEY SHARE가 필요한) 합치기와
            # 명함 잠금을 기다리는 삭제가 서로를 기다려 교착이 된다
            row = conn.execute("SELECT * FROM users WHERE id = %s FOR NO KEY UPDATE", (user_id,)).fetchone()
        return _user(row) if row else None

    def request_deletion(self, user_id: UUID, at: datetime) -> None:
        with self._db.connection() as conn:
            conn.execute(
                "UPDATE users SET deletion_requested_at = COALESCE(deletion_requested_at, %s) WHERE id = %s",
                (at, user_id),
            )

    def cancel_deletion(self, user_id: UUID) -> None:
        with self._db.connection() as conn:
            conn.execute("UPDATE users SET deletion_requested_at = NULL WHERE id = %s", (user_id,))

    def users_due_for_deletion(self, requested_before: datetime, limit: int) -> list[UUID]:
        with self._db.connection() as conn:
            rows = conn.execute(
                "SELECT id FROM users WHERE deletion_requested_at IS NOT NULL AND deletion_requested_at <= %s "
                "ORDER BY deletion_requested_at LIMIT %s",
                (requested_before, limit),
            ).fetchall()
        return [r["id"] for r in rows]

    def archive_deleted(self, records: list[DeletedAccount]) -> None:
        with self._db.connection() as conn:
            for r in records:
                conn.execute(
                    "INSERT INTO deleted_accounts (user_id, identity_fingerprint, created_at, deletion_requested_at, "
                    "deleted_at, scan_month, scan_month_count) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                    (r.user_id, r.identity_fingerprint, r.created_at, r.deletion_requested_at, r.deleted_at,
                     r.scan_month, r.scan_month_count),
                )

    def latest_archived(self, fingerprint: bytes) -> DeletedAccount | None:
        with self._db.connection() as conn:
            row = conn.execute(
                "SELECT * FROM deleted_accounts WHERE identity_fingerprint = %s ORDER BY deleted_at DESC LIMIT 1",
                (fingerprint,),
            ).fetchone()
        if row is None:
            return None
        return DeletedAccount(
            user_id=row["user_id"],
            identity_fingerprint=bytes(row["identity_fingerprint"]),
            created_at=row["created_at"],
            deletion_requested_at=row["deletion_requested_at"],
            deleted_at=row["deleted_at"],
            scan_month=row["scan_month"],
            scan_month_count=row["scan_month_count"],
        )

    def purge_archived(self, deleted_before: datetime) -> int:
        with self._db.connection() as conn:
            return conn.execute("DELETE FROM deleted_accounts WHERE deleted_at < %s", (deleted_before,)).rowcount

    def delete_user(self, user_id: UUID) -> None:
        # 로그인 수단과 로그인 기록은 외래 키 연쇄 삭제로 함께 지워진다. 다른 모듈의 기록은 삭제 절차가 먼저 지운다
        # (남아 있어도 연쇄 삭제가 지운다. 외래 키가 없는 처리한 요청 기록만 따로 지워야 한다)
        with self._db.connection() as conn:
            conn.execute("DELETE FROM users WHERE id = %s", (user_id,))


class PostgresSessionRepository:
    def __init__(self, db: PostgresDatabase):
        self._db = db

    def add(self, session: LoginSession) -> None:
        with self._db.connection() as conn:
            conn.execute(
                "INSERT INTO login_sessions (token_hash, user_id, created_at, expires_at) VALUES (%s, %s, %s, %s)",
                (session.token_hash, session.user_id, session.created_at, session.expires_at),
            )

    def find(self, token_hash: bytes) -> LoginSession | None:
        with self._db.connection() as conn:
            row = conn.execute("SELECT * FROM login_sessions WHERE token_hash = %s", (token_hash,)).fetchone()
        if row is None:
            return None
        return LoginSession(
            token_hash=bytes(row["token_hash"]),
            user_id=row["user_id"],
            created_at=row["created_at"],
            expires_at=row["expires_at"],
            revoked_at=row["revoked_at"],
        )

    def revoke(self, token_hash: bytes, at: datetime) -> None:
        with self._db.connection() as conn:
            conn.execute(
                "UPDATE login_sessions SET revoked_at = %s WHERE token_hash = %s AND revoked_at IS NULL",
                (at, token_hash),
            )

    def delete_for_user(self, user_id: UUID) -> None:
        with self._db.connection() as conn:
            conn.execute("DELETE FROM login_sessions WHERE user_id = %s", (user_id,))


class PostgresNonceRepository:
    def __init__(self, db: PostgresDatabase):
        self._db = db

    def add(self, nonce_hash: bytes, created_at: datetime, expires_at: datetime) -> None:
        with self._db.connection() as conn:
            conn.execute(
                "INSERT INTO login_nonces (nonce_hash, created_at, expires_at) VALUES (%s, %s, %s)",
                (nonce_hash, created_at, expires_at),
            )

    def consume(self, nonce_hash: bytes, now: datetime) -> bool:
        # 한 문장으로 확인과 사용 처리를 한다. 같은 번호로 동시에 오면 행 잠금 때문에 뒤 요청은 앞 요청이
        # 끝나기를 기다린 뒤 used_at이 채워진 것을 보고 0행이 된다.
        with self._db.connection() as conn:
            row = conn.execute(
                "UPDATE login_nonces SET used_at = %s"
                " WHERE nonce_hash = %s AND used_at IS NULL AND expires_at > %s RETURNING 1",
                (now, nonce_hash, now),
            ).fetchone()
        return row is not None

    def purge_expired(self, now: datetime) -> int:
        with self._db.connection() as conn:
            return conn.execute("DELETE FROM login_nonces WHERE expires_at <= %s", (now,)).rowcount
