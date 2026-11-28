"""계정 유스케이스: 일회용 번호 발급, 구글로 로그인, 토큰으로 사용자 확인, 로그아웃, 내 정보, 계정 삭제."""

from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from namecard_server.accounts.domain import (
    AccountDeletionPending,
    AccountRepository,
    IdTokenVerifier,
    InvalidCredential,
    LoginIdentity,
    LoginSession,
    LoginUnavailable,
    NONCE_TTL,
    NonceRepository,
    SessionRepository,
    Unauthenticated,
    User,
    clean_identity,
    dev_user_id,
    hash_nonce,
    hash_token,
    looks_like_nonce,
    looks_like_token,
    new_nonce,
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
class IssuedNonce:
    nonce: str
    expires_at: datetime


# 계정 삭제 때 한 모듈이 그 사용자의 기록을 지우는 함수. 인자는 사용자 번호(문자열). main.py가 모듈마다 하나씩 넘긴다
UserDataEraser = Callable[[str], None]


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
        nonces: NonceRepository,
        *,
        session_ttl: timedelta = timedelta(days=30),
        transaction: Callable[[], AbstractContextManager[object]] = nullcontext,
        clock: Callable[[], datetime] = _now,
        token_factory: Callable[[], str] = new_token,
        dev_login: bool = False,
        data_erasers: Sequence[UserDataEraser] = (),
    ):
        # verifier가 None이면 구글 로그인 설정이 없는 것이다. 로그인은 막고 이미 받은 토큰 확인은 계속한다.
        self._verifier = verifier
        self._accounts = accounts
        self._sessions = sessions
        self._nonces = nonces
        self._ttl = session_ttl
        self._transaction = transaction
        self._clock = clock
        self._new_token = token_factory
        self._erasers = tuple(data_erasers)
        # 개발 환경에서만 켠다(main.py가 설정의 environment == "dev"일 때만 True로 조립한다)
        self.dev_login_enabled = dev_login

    def issue_nonce(self) -> IssuedNonce:
        """구글 로그인 한 번에 쓸 일회용 번호를 내준다. 로그인 설정이 없으면 내주지 않는다(쓸 데가 없다)."""
        if self._verifier is None:
            raise LoginUnavailable()
        now = self._clock()
        nonce = new_nonce()
        expires_at = now + NONCE_TTL
        # 로그인 없이 부를 수 있는 주소라 표가 계속 커지지 않게, 내줄 때마다 기한 지난 번호를 지운다(기한 색인을 쓴다)
        self._nonces.purge_expired(now)
        self._nonces.add(hash_nonce(nonce), now, expires_at)
        return IssuedNonce(nonce=nonce, expires_at=expires_at)

    def login_with_google(self, id_token: str) -> LoginResult:
        if self._verifier is None:
            raise LoginUnavailable()
        identity = clean_identity(self._verifier.verify(id_token))  # 외부 호출은 트랜잭션 밖에서
        if not looks_like_nonce(identity.nonce):
            raise InvalidCredential("구글 신원 증명에 일회용 번호가 없습니다")
        assert identity.nonce is not None
        now = self._clock()
        token = self._new_token()
        with self._transaction():
            # 번호 사용 처리를 가입·토큰 발급과 같은 트랜잭션에 묶는다. 뒤에서 실패하면 번호도 쓰이지 않은 채로 돌아간다
            if not self._nonces.consume(hash_nonce(identity.nonce), now):
                raise InvalidCredential("일회용 번호가 없거나, 이미 쓰였거나, 기한이 지났습니다")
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

    def dev_user(self, name: str) -> UUID:
        """개발용 시험 사용자. 구글 로그인 없이 앱을 시험하기 위한 것으로, 개발 환경에서만 동작한다.

        이름마다 정해진 번호의 사용자를 (없으면) 만들어 그 번호를 돌려준다. 개발 환경이 아니면 Unauthenticated.
        """
        if not self.dev_login_enabled:
            raise Unauthenticated()
        user_id = dev_user_id(name)
        self._accounts.ensure_user(User(id=user_id, display_name=name, created_at=self._clock()))
        user = self._accounts.get_user(user_id)
        # 토큰 확인과 같은 규칙: 삭제를 요청한(또는 그사이 지워진) 사용자는 통과시키지 않는다
        if user is None or user.deletion_requested_at is not None:
            raise Unauthenticated()
        return user.id

    def logout(self, token: str) -> None:
        """이 토큰만 폐기한다. 이미 폐기되었거나 없는 토큰이어도 오류를 내지 않는다."""
        if looks_like_token(token):
            self._sessions.revoke(hash_token(token), self._clock())

    def purge_expired_nonces(self) -> int:
        """기한이 지난 일회용 번호를 지운다. 번호를 내줄 때마다 저절로 불리며, 정기 작업으로도 부를 수 있다."""
        return self._nonces.purge_expired(self._clock())

    def profile(self, user_id: UUID) -> Profile:
        user = self._accounts.get_user(user_id)
        if user is None:
            raise Unauthenticated()
        return Profile(user=user, identities=self._accounts.identities_of(user_id))

    def delete_account(self, user_id: UUID) -> None:
        """계정을 바로, 되돌릴 수 없게 지운다. 모든 모듈의 기록, 로그인 수단, 로그인 기록을 한 트랜잭션에서 지운다.

        지운 뒤에는 그 사용자의 어떤 토큰도 쓸 수 없다(401). 이미 지워졌으면 Unauthenticated.
        데이터베이스 밖에 있는 것(폰 캘린더에 쓴 일정, 내보낸 파일)은 여기서 지울 수 없다.
        """
        with self._transaction():
            # 사용자 줄을 먼저 잠근다. 같은 계정의 삭제 요청이 동시에 오면 뒤 요청은 앞 요청이 끝난 뒤 "없음"을 본다
            if self._accounts.lock_user(user_id) is None:
                raise Unauthenticated()
            owner = str(user_id)
            for erase in self._erasers:
                erase(owner)
            self._sessions.delete_for_user(user_id)
            self._accounts.delete_user(user_id)
