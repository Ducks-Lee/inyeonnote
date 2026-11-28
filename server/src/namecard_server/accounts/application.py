"""계정 유스케이스: 구글로 로그인, 토큰으로 사용자 확인, 로그아웃, 내 정보."""

from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from namecard_server.accounts.domain import (
    AccountDeletionPending,
    AccountRepository,
    IdTokenVerifier,
    LoginIdentity,
    LoginSession,
    LoginUnavailable,
    SessionRepository,
    Unauthenticated,
    User,
    clean_identity,
    hash_token,
    looks_like_token,
    new_token,
)


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class LoginResult:
    # 원문은 이 응답에서 한 번만 돌려주고 서버에는 남기지 않는다. 객체를 출력해도 보이지 않게 repr에서 뺀다
    token: str = field(repr=False)
    expires_at: datetime = field()
    user: User = field()
    created: bool = field()  # 이번에 가입했는지


@dataclass(frozen=True)
class Profile:
    user: User
    identities: list[LoginIdentity]


class AccountService:
    def __init__(
        self,
        verifier: IdTokenVerifier | None,
        accounts: AccountRepository,
        sessions: SessionRepository,
        *,
        session_ttl: timedelta = timedelta(days=30),
        transaction: Callable[[], AbstractContextManager[object]] = nullcontext,
        clock: Callable[[], datetime] = _now,
        token_factory: Callable[[], str] = new_token,
    ):
        # verifier가 None이면 구글 로그인 설정이 없는 것이다. 로그인은 막고 이미 받은 토큰 확인은 계속한다.
        self._verifier = verifier
        self._accounts = accounts
        self._sessions = sessions
        self._ttl = session_ttl
        self._transaction = transaction
        self._clock = clock
        self._new_token = token_factory

    def login_with_google(self, id_token: str) -> LoginResult:
        if self._verifier is None:
            raise LoginUnavailable()
        identity = clean_identity(self._verifier.verify(id_token))  # 외부 호출은 트랜잭션 밖에서
        now = self._clock()
        token = self._new_token()
        with self._transaction():
            user = self._accounts.find_user_by_identity(identity.provider, identity.subject)
            created = False
            if user is None:
                new_user = User(id=uuid4(), display_name=identity.display_name, created_at=now)
                new_identity = LoginIdentity(
                    id=uuid4(),
                    user_id=new_user.id,
                    provider=identity.provider,
                    subject=identity.subject,
                    email=identity.email,
                    created_at=now,
                    last_login_at=now,
                )
                user, created = self._accounts.get_or_create(new_user, new_identity)
            if user.deletion_requested_at is not None:
                raise AccountDeletionPending()
            if not created:
                self._accounts.record_login(identity.provider, identity.subject, now, identity.email)
            expires_at = now + self._ttl
            self._sessions.add(LoginSession(hash_token(token), user.id, now, expires_at))
        return LoginResult(token=token, expires_at=expires_at, user=user, created=created)

    def authenticate(self, token: str) -> UUID:
        """요청의 서버 로그인 토큰으로 사용자 번호를 찾는다. 안 되면 Unauthenticated."""
        if not looks_like_token(token):
            raise Unauthenticated()
        session = self._sessions.find(hash_token(token))
        if session is None or not session.is_active(self._clock()):
            raise Unauthenticated()
        user = self._accounts.get_user(session.user_id)
        if user is None or user.deletion_requested_at is not None:
            raise Unauthenticated()
        return user.id

    def logout(self, token: str) -> None:
        """이 토큰만 폐기한다. 이미 폐기되었거나 없는 토큰이어도 오류를 내지 않는다."""
        if looks_like_token(token):
            self._sessions.revoke(hash_token(token), self._clock())

    def profile(self, user_id: UUID) -> Profile:
        user = self._accounts.get_user(user_id)
        if user is None:
            raise Unauthenticated()
        return Profile(user=user, identities=self._accounts.identities_of(user_id))
