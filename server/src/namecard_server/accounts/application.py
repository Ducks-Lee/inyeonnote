"""계정 유스케이스: 일회용 번호 발급, 구글로 로그인, 토큰으로 사용자 확인, 로그아웃, 내 정보, 계정 삭제(유예 기간 뒤)."""

import logging
from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from uuid import UUID, uuid4

from namecard_server.accounts.domain import (
    DELETED_ARCHIVE_RETENTION,
    DELETION_GRACE,
    AccountDeletionPending,
    AccountRepository,
    DeletedAccount,
    IdTokenVerifier,
    InvalidCredential,
    LoginIdentity,
    LoginSession,
    LoginUnavailable,
    NONCE_TTL,
    NonceRepository,
    SessionRepository,
    Unauthenticated,
    VerifiedIdentity,
    User,
    clean_identity,
    dev_user_id,
    identity_fingerprint,
    hash_nonce,
    hash_token,
    looks_like_nonce,
    looks_like_token,
    new_nonce,
    new_token,
)


logger = logging.getLogger(__name__)

# 개발·시험용 지문 키. 운영에서는 서버 설정(NAMECARD_ACCOUNT_FINGERPRINT_KEY)이 없으면 서버가 켜지지 않는다
DEV_FINGERPRINT_KEY = b"namecard-dev-fingerprint-key-not-for-production"

# 한 번의 정리에서 완전히 지울 계정 수 상한. 남은 계정은 다음 주기에 지운다
PURGE_BATCH = 100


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

# 사용량 모듈과 잇는 함수. 계정 모듈은 사용량 모듈을 직접 부르지 않고 main.py가 넘겨준 함수만 쓴다.
# 지운 달 사용 횟수 읽기: 사용자 번호 → (이번 달 1일, 이번 달 촬영 인식 횟수)
UsageSnapshot = Callable[[str], tuple[date, int]]
# 같은 달 다시 가입할 때 이어받기: (새 사용자 번호, 지운 달 1일, 그 달 횟수). 이번 달이 아니면 사용량 모듈이 무시한다
UsageCarryOver = Callable[[str, date, int], None]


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
        deletion_grace: timedelta = DELETION_GRACE,
        archive_retention: timedelta = DELETED_ARCHIVE_RETENTION,
        fingerprint_key: bytes = DEV_FINGERPRINT_KEY,
        usage_snapshot: UsageSnapshot | None = None,
        usage_carry_over: UsageCarryOver | None = None,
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
        self._grace = deletion_grace
        self._archive_retention = archive_retention
        self._fingerprint_key = fingerprint_key
        self._usage_snapshot = usage_snapshot
        self._usage_carry_over = usage_carry_over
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

    def delete_after(self, user: User) -> datetime | None:
        """삭제를 요청한 사용자가 완전히 지워질 시각. 요청하지 않았으면 None."""
        if user.deletion_requested_at is None:
            return None
        return user.deletion_requested_at + self._grace

    def login_with_google(self, id_token: str, *, restore: bool = False) -> LoginResult:
        """구글로 로그인한다(처음이면 가입). 삭제를 요청한 계정이면 restore=True일 때만 되살려 로그인시키고,
        아니면 AccountDeletionPending(지워질 시각)을 낸다. 되살리기도 같은 구글 확인증 검증을 거친다."""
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
            user, created = self._find_or_create_locked(identity, now)
            if user.deletion_requested_at is not None:
                if not restore:
                    raise AccountDeletionPending(user.deletion_requested_at + self._grace)
                self._accounts.cancel_deletion(user.id)
                user = User(id=user.id, display_name=user.display_name, created_at=user.created_at)
            if created:
                self._carry_over_usage(user.id, identity.provider, identity.subject)
            else:
                self._accounts.record_login(identity.provider, identity.subject, now, identity.email)
            expires_at = now + self._ttl
            self._sessions.add(LoginSession(hash_token(token), user.id, now, expires_at))
        return LoginResult(token=token, expires_at=expires_at, user=user, created=created)

    def _find_or_create_locked(self, identity: VerifiedIdentity, now: datetime) -> tuple[User, bool]:
        """구글 계정의 사용자를 찾아 사용자 줄을 잠근 채 돌려준다(없으면 가입). (사용자, 이번에 가입했는지).

        잠근 뒤의 값으로 삭제 요청 여부를 본다. 잠그지 않으면 삭제 요청과 겹친 로그인이 "정상"을 읽고, 삭제 요청이
        토큰을 모두 지운 뒤에 새 토큰을 넣을 수 있다. 정리 작업이 지우는 중이었다면 잠금을 기다린 뒤 "없음"을 보므로
        새로 가입하는 경로로 다시 간다.
        """
        for _ in range(2):
            found = self._accounts.find_user_by_identity(identity.provider, identity.subject)
            if found is None:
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
                if created:
                    return user, True
                found = user
            locked = self._accounts.lock_user(found.id)
            if locked is not None:
                return locked, False
        raise LoginUnavailable()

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

    def _carry_over_usage(self, user_id: UUID, provider: str, subject: str) -> None:
        """새로 가입한 사용자가 전에 지운 계정과 같은 구글 계정이면, 지운 달의 촬영 인식 횟수를 이어받는다."""
        if self._usage_carry_over is None:
            return
        archived = self._accounts.latest_archived(identity_fingerprint(self._fingerprint_key, provider, subject))
        if archived is not None and archived.scan_month is not None and archived.scan_month_count > 0:
            self._usage_carry_over(str(user_id), archived.scan_month, archived.scan_month_count)

    def request_deletion_with_google(self, id_token: str) -> datetime | None:
        """웹 계정 삭제 페이지용. 구글 확인증으로 본인을 확인하고 그 계정의 삭제를 요청한다.

        앱의 [계정 삭제]와 같은 규칙이다(30일 뒤 삭제, 그 안에 로그인해 되살리기). 이 구글 계정으로 가입한 계정이
        없으면 새로 가입시키지 않고 None을 돌려준다. 이미 삭제를 요청한 계정이면 처음 요청한 때 기준의 시각을 돌려준다.
        """
        if self._verifier is None:
            raise LoginUnavailable()
        identity = clean_identity(self._verifier.verify(id_token))  # 외부 호출은 트랜잭션 밖에서
        if not looks_like_nonce(identity.nonce):
            raise InvalidCredential("구글 신원 증명에 일회용 번호가 없습니다")
        assert identity.nonce is not None
        now = self._clock()
        with self._transaction():
            if not self._nonces.consume(hash_nonce(identity.nonce), now):
                raise InvalidCredential("일회용 번호가 없거나, 이미 쓰였거나, 기한이 지났습니다")
            found = self._accounts.find_user_by_identity(identity.provider, identity.subject)
            if found is None:
                return None
            user = self._accounts.lock_user(found.id)
            if user is None:  # 정리 작업이 방금 지웠다
                return None
            self._accounts.request_deletion(user.id, now)
            self._sessions.delete_for_user(user.id)
            requested = user.deletion_requested_at or now
        return requested + self._grace

    def request_deletion(self, user_id: UUID) -> datetime:
        """계정 삭제 요청. 바로 지우지 않고 요청 시각을 적은 뒤 그 사용자의 모든 로그인을 끊는다. 지워질 시각을 돌려준다.

        유예 기간 동안 그 계정의 기록은 어떤 요청으로도 읽거나 바꿀 수 없다(토큰이 모두 끊기고, 새 로그인은 막힌다).
        같은 구글 계정으로 다시 로그인해 되살리기를 고르면 그대로 돌아온다. 이미 요청한 계정이면 처음 요청 시각을 쓴다.
        """
        now = self._clock()
        with self._transaction():
            user = self._accounts.lock_user(user_id)
            if user is None:
                raise Unauthenticated()
            self._accounts.request_deletion(user_id, now)
            self._sessions.delete_for_user(user_id)
            requested = user.deletion_requested_at or now
        return requested + self._grace

    def delete_account(self, user_id: UUID) -> None:
        """계정을 바로, 되돌릴 수 없게 지운다. 유예 기간이 끝난 계정을 정리 작업이 지울 때 쓴다.

        모든 모듈의 기록, 로그인 수단, 로그인 기록을 한 트랜잭션에서 지우고, 삭제 계정 보관 표에 최소 기록만 남긴다.
        이미 지워졌으면 Unauthenticated. 데이터베이스 밖에 있는 것(폰 캘린더에 쓴 일정, 내보낸 파일)은 지울 수 없다.
        """
        with self._transaction():
            # 사용자 줄을 먼저 잠근다. 같은 계정의 삭제가 동시에 오면 뒤 요청은 앞 요청이 끝난 뒤 "없음"을 본다
            user = self._accounts.lock_user(user_id)
            if user is None:
                raise Unauthenticated()
            self._erase(user)

    def _erase(self, user: User) -> None:
        """잠근 사용자를 지운다. 트랜잭션 안에서 부른다."""
        now = self._clock()
        owner = str(user.id)
        scan_month, scan_count = self._usage_snapshot(owner) if self._usage_snapshot else (None, 0)
        identities = self._accounts.identities_of(user.id)
        fingerprints: list[bytes | None] = [
            identity_fingerprint(self._fingerprint_key, i.provider, i.subject) for i in identities
        ] or [None]
        for erase in self._erasers:
            erase(owner)
        # 보관 기록은 각 모듈을 지운 뒤에 넣는다. 사용 횟수는 지우기 전에 읽어 두었다
        self._accounts.archive_deleted([
            DeletedAccount(
                user_id=user.id,
                identity_fingerprint=fp,
                created_at=user.created_at,
                deletion_requested_at=user.deletion_requested_at or now,
                deleted_at=now,
                scan_month=scan_month,
                scan_month_count=scan_count,
            )
            for fp in fingerprints
        ])
        self._sessions.delete_for_user(user.id)
        self._accounts.delete_user(user.id)

    def purge_due_deletions(self) -> int:
        """유예 기간이 끝난 계정을 완전히 지우고 개수를 돌려준다. 한 계정이 실패해도 다음 계정은 계속한다."""
        cutoff = self._clock() - self._grace
        erased = 0
        seen: set[UUID] = set()
        while True:
            # 이번 정리에서 이미 다룬 계정(실패 포함)은 빼고 다음 계정을 가져온다. 실패한 계정이 앞을 막아
            # 뒤 계정이 밀리지 않게 하고, 같은 계정을 한 번의 정리에서 두 번 다루지 않는다
            batch = [
                u for u in self._accounts.users_due_for_deletion(cutoff, PURGE_BATCH + len(seen)) if u not in seen
            ]
            if not batch:
                return erased
            seen.update(batch)
            erased += self._purge_batch(batch, cutoff)

    def _purge_batch(self, batch: list[UUID], cutoff: datetime) -> int:
        erased = 0
        for user_id in batch:
            try:
                with self._transaction():
                    user = self._accounts.lock_user(user_id)
                    # 잠그는 사이 되살렸거나 이미 지웠으면 건너뛴다
                    if user is None or user.deletion_requested_at is None or user.deletion_requested_at > cutoff:
                        continue
                    self._erase(user)
                erased += 1
            except Exception:
                logger.exception("계정 완전 삭제 실패(다음 주기에 다시 함)")
        return erased

    def purge_old_archives(self) -> int:
        """보관 기간(1년)이 지난 삭제 계정 기록을 지운다."""
        return self._accounts.purge_archived(self._clock() - self._archive_retention)
