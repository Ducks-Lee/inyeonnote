"""계정 도메인: 사용자, 로그인 수단, 서버 로그인 기록과 규칙. 다른 계층을 가져다 쓰지 않는다.

로그인 흐름: 앱이 서버에서 일회용 번호(nonce)를 받아 구글 로그인 요청에 싣는다 → 앱이 구글 신원 증명(ID 토큰)을 보낸다 → 검증기가 확인하고 구글 사용자 번호(sub)를 준다
→ 확인증 속 일회용 번호가 서버가 내준 것이고 아직 안 쓰였는지 보고 사용 처리한다(같은 확인증 재사용 막기)
→ 로그인 수단 표에서 사용자를 찾는다(없으면 가입) → 서버 로그인 토큰을 발급한다.
이후 요청은 이 토큰으로 사용자를 확인한다. 서버에는 토큰 원문이 아니라 해시만 남긴다.
"""

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Protocol
from uuid import UUID, uuid5

GOOGLE = "google"
PROVIDERS = frozenset({GOOGLE})  # 로그인 수단 표의 provider 허용 목록과 같다

# 서버 로그인 토큰의 앞머리. 로그나 코드에 토큰이 잘못 섞였을 때 알아보기 쉽게 한다.
TOKEN_PREFIX = "ncs_"
_TOKEN_BYTES = 32  # 256비트 무작위
MAX_DISPLAY_NAME = 100
MAX_EMAIL = 320
MAX_SUBJECT = 255

# 일회용 번호: 서버가 내주고 구글 로그인 한 번에만 쓴다. 구글 확인증(약 1시간 유효)을 훔쳐 다시 보내도
# 그 안의 번호는 이미 쓰였으므로 막힌다. 앱은 번호를 받자마자 구글 로그인을 하므로 10분이면 충분하다.
NONCE_TTL = timedelta(minutes=10)

# 계정 삭제: 요청하면 바로 지우지 않고 이 기간 동안 두었다가 지운다. 그 사이 같은 계정으로 로그인하면 되살릴 수 있다
DELETION_GRACE = timedelta(days=30)
# 완전히 지운 계정의 최소 기록(삭제 계정 보관 표)을 두는 기간. 지난 뒤에는 그 기록도 지운다
DELETED_ARCHIVE_RETENTION = timedelta(days=365)
_NONCE_BYTES = 32  # 256비트 무작위
_NONCE_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_")


class InvalidCredential(Exception):
    """구글 신원 증명이 올바르지 않다(서명, 발급자, 대상, 만료 중 하나가 맞지 않음)."""


class LoginUnavailable(Exception):
    """지금 로그인을 받을 수 없다: 구글 로그인 설정(client ID)이 없거나, 구글 공개키를 받지 못했다."""


class Unauthenticated(Exception):
    """서버 로그인 토큰이 없거나, 틀리거나, 만료되었거나, 로그아웃되었다."""


class AccountDeletionPending(Exception):
    """계정 삭제를 요청한 사용자다. 되살리기를 고르지 않으면 로그인을 막는다. delete_after: 완전히 지워질 시각."""

    def __init__(self, delete_after: datetime):
        super().__init__("계정 삭제가 진행 중입니다")
        self.delete_after = delete_after


@dataclass(frozen=True)
class VerifiedIdentity:
    """검증기가 확인해 준 외부 로그인 신원."""

    provider: str
    subject: str  # 그 서비스가 준 사용자 고유 번호. 바뀌지 않는다
    email: str | None  # 서비스가 확인한 이메일만. 보여 주기용이고 로그인 판단에는 쓰지 않는다
    display_name: str
    nonce: str | None = None  # 구글 확인증에 실린 일회용 번호. 없으면 로그인을 받지 않는다


@dataclass(frozen=True)
class User:
    id: UUID
    display_name: str
    created_at: datetime
    deletion_requested_at: datetime | None = None


@dataclass(frozen=True)
class LoginIdentity:
    id: UUID
    user_id: UUID
    provider: str
    subject: str
    email: str | None
    created_at: datetime
    last_login_at: datetime


@dataclass(frozen=True)
class LoginSession:
    """서버 로그인 기록. token_hash는 토큰 원문의 SHA-256 값이다."""

    token_hash: bytes
    user_id: UUID
    created_at: datetime
    expires_at: datetime
    revoked_at: datetime | None = None

    def is_active(self, now: datetime) -> bool:
        return self.revoked_at is None and now < self.expires_at


@dataclass(frozen=True)
class DeletedAccount:
    """완전히 지운 계정의 최소 기록(삭제 계정 보관 표의 한 줄). 이름, 이메일, 명함은 담지 않는다.

    쓰임은 하나뿐이다: 같은 구글 계정으로 다시 가입하면, 지운 달과 같은 달이면 그 달 촬영 인식 사용 횟수를 이어받아
    가입과 탈퇴를 반복해 무료 한도를 다시 받지 못하게 한다. 이 기록으로 계정이나 데이터를 되살리지는 않는다.
    """

    user_id: UUID
    identity_fingerprint: bytes | None  # 구글 사용자 번호(sub)의 HMAC-SHA256 지문. 원문은 두지 않는다
    created_at: datetime  # 가입한 때
    deletion_requested_at: datetime
    deleted_at: datetime
    scan_month: date | None  # 지운 달의 1일(한국 시간)
    scan_month_count: int  # 그 달 촬영 인식 사용 횟수


def identity_fingerprint(key: bytes, provider: str, subject: str) -> bytes:
    """로그인 수단의 지문. 서버 비밀 키로 HMAC-SHA256을 만든다. 키 없이는 원래 번호를 맞혀 볼 수 없다."""
    return hmac.new(key, f"{provider}:{subject}".encode("utf-8"), hashlib.sha256).digest()


def new_token() -> str:
    return TOKEN_PREFIX + secrets.token_urlsafe(_TOKEN_BYTES)


def hash_token(token: str) -> bytes:
    """토큰은 256비트 무작위 값이라 맞혀 볼 수 없다. 그래서 느린 비밀번호용 해시가 아니라 SHA-256으로 충분하다."""
    return hashlib.sha256(token.encode("utf-8")).digest()


def looks_like_token(token: str) -> bool:
    return token.startswith(TOKEN_PREFIX) and 20 <= len(token) <= 200


def new_nonce() -> str:
    return secrets.token_urlsafe(_NONCE_BYTES)


def hash_nonce(nonce: str) -> bytes:
    """서버에는 일회용 번호 원문 대신 해시만 둔다. 256비트 무작위 값이라 SHA-256으로 충분하다."""
    return hashlib.sha256(nonce.encode("utf-8")).digest()


def looks_like_nonce(nonce: str | None) -> bool:
    return nonce is not None and 20 <= len(nonce) <= 200 and set(nonce) <= _NONCE_CHARS


def clean_identity(identity: VerifiedIdentity) -> VerifiedIdentity:
    """저장 전 정리: 허용한 서비스인지, 값 길이가 표 제약 안인지."""
    if identity.provider not in PROVIDERS:
        raise InvalidCredential(f"허용하지 않은 로그인 수단: {identity.provider}")
    if not identity.subject or len(identity.subject) > MAX_SUBJECT:
        raise InvalidCredential("로그인 신원에 사용자 번호가 없거나 너무 깁니다")
    email = identity.email if identity.email and len(identity.email) <= MAX_EMAIL else None
    return VerifiedIdentity(
        provider=identity.provider,
        subject=identity.subject,
        email=email,
        display_name=identity.display_name.strip()[:MAX_DISPLAY_NAME],
        nonce=identity.nonce,
    )


# 개발용 시험 사용자 번호를 이름에서 정해진 값으로 만든다(같은 이름이면 서버를 다시 켜도 같은 사용자).
# 실제 사용자 번호는 무작위(uuid4)라 이 이름 공간(uuid5)과 겹치지 않는다.
DEV_USER_NAMESPACE = UUID("6f0f8e7c-2d1b-4c55-9a43-5e3b0c1d2a71")
DEV_USER_NAME_MAX = 100


def dev_user_id(name: str) -> UUID:
    return uuid5(DEV_USER_NAMESPACE, name)


class IdTokenVerifier(Protocol):
    def verify(self, id_token: str) -> VerifiedIdentity:
        """올바르면 신원을, 아니면 InvalidCredential을 던진다."""
        ...


class AccountRepository(Protocol):
    def find_user_by_identity(self, provider: str, subject: str) -> User | None: ...

    def get_or_create(self, user: User, identity: LoginIdentity) -> tuple[User, bool]:
        """(provider, subject)가 없으면 user와 identity를 함께 저장하고 (user, True).
        이미 있으면 아무것도 저장하지 않고 (기존 사용자, False). 동시에 와도 사용자는 하나만 생긴다."""
        ...

    def record_login(self, provider: str, subject: str, at: datetime, email: str | None) -> None:
        """마지막 로그인 시각과 이메일(보여 주기용)을 갱신한다. 저장된 시각보다 이른 시각이면 무시한다."""
        ...

    def get_user(self, user_id: UUID) -> User | None: ...

    def ensure_user(self, user: User) -> None:
        """같은 번호의 사용자가 없으면 저장한다. 있으면 아무것도 하지 않는다(개발용 시험 사용자 전용)."""
        ...

    def identities_of(self, user_id: UUID) -> list[LoginIdentity]: ...

    def lock_user(self, user_id: UUID) -> User | None:
        """계정 삭제용. 사용자 줄을 트랜잭션이 끝날 때까지 잠그고 돌려준다. 없으면 None.
        같은 계정의 삭제 요청이 동시에 와도 하나씩 처리된다."""
        ...

    def request_deletion(self, user_id: UUID, at: datetime) -> None:
        """삭제 요청 시각을 적는다. 이미 적혀 있으면 그대로 둔다(처음 요청한 때부터 유예 기간을 센다)."""
        ...

    def cancel_deletion(self, user_id: UUID) -> None:
        """되살리기. 삭제 요청 시각을 지운다."""
        ...

    def users_due_for_deletion(self, requested_before: datetime, limit: int) -> list[UUID]:
        """삭제 요청 시각이 requested_before 이하인 사용자. 오래된 요청부터 최대 limit명."""
        ...

    def archive_deleted(self, records: list[DeletedAccount]) -> None:
        """완전히 지운 계정의 최소 기록을 보관 표에 넣는다."""
        ...

    def latest_archived(self, fingerprint: bytes) -> DeletedAccount | None:
        """그 지문으로 가장 최근에 지운 계정의 기록. 없으면 None."""
        ...

    def purge_archived(self, deleted_before: datetime) -> int:
        """deleted_before 전에 지운 계정의 보관 기록을 지우고 개수를 돌려준다."""
        ...

    def delete_user(self, user_id: UUID) -> None:
        """사용자와 로그인 수단을 지운다. 없으면 아무것도 하지 않는다."""
        ...


class NonceRepository(Protocol):
    def add(self, nonce_hash: bytes, created_at: datetime, expires_at: datetime) -> None: ...

    def consume(self, nonce_hash: bytes, now: datetime) -> bool:
        """내준 적 있고, 아직 안 쓰였고, 기한(now 기준)이 남은 번호면 사용 처리하고 True. 아니면 False.
        같은 번호가 동시에 와도 하나만 True를 받는다."""
        ...

    def purge_expired(self, now: datetime) -> int:
        """기한이 지난 번호를 지우고 지운 개수를 돌려준다. 기한이 지난 번호는 어차피 받지 않으므로 지워도 된다."""
        ...


class SessionRepository(Protocol):
    def add(self, session: LoginSession) -> None: ...

    def find(self, token_hash: bytes) -> LoginSession | None: ...

    def revoke(self, token_hash: bytes, at: datetime) -> None:
        """이미 폐기되었거나 없으면 아무것도 하지 않는다."""
        ...

    def delete_for_user(self, user_id: UUID) -> None:
        """계정 삭제용. 그 사용자의 로그인 기록을 모두 지운다. 지운 뒤 그 토큰들은 쓸 수 없다."""
        ...
