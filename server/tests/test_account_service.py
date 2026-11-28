"""계정 유스케이스 테스트: 가짜 검증기와 메모리 저장소로 로그인, 토큰 확인, 로그아웃 규칙을 본다."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest

from namecard_server.accounts.application import AccountService
from namecard_server.accounts.domain import (
    GOOGLE,
    AccountDeletionPending,
    InvalidCredential,
    LoginUnavailable,
    Unauthenticated,
    VerifiedIdentity,
    hash_token,
    new_token,
)
from namecard_server.accounts.infra.memory import InMemoryAccountRepository, InMemorySessionRepository

T0 = datetime(2026, 11, 28, 9, 0, tzinfo=UTC)


class FakeVerifier:
    """'good:<sub>:<email>:<verified>' 모양만 통과시키는 가짜 검증기."""

    def verify(self, id_token: str) -> VerifiedIdentity:
        parts = id_token.split(":")
        if parts[0] != "good":
            raise InvalidCredential("가짜 검증 실패")
        return VerifiedIdentity(GOOGLE, parts[1], parts[2] or None, f"사용자 {parts[1]}")


class Clock:
    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def repos() -> tuple[InMemoryAccountRepository, InMemorySessionRepository]:
    return InMemoryAccountRepository(), InMemorySessionRepository()


@pytest.fixture
def service(clock: Clock, repos) -> AccountService:
    return AccountService(FakeVerifier(), *repos, session_ttl=timedelta(days=30), clock=clock)


def test_first_login_creates_user_and_second_login_reuses_it(service: AccountService):
    first = service.login_with_google("good:sub-1:a@example.com")
    second = service.login_with_google("good:sub-1:a@example.com")
    assert first.created is True and second.created is False
    assert first.user.id == second.user.id
    assert isinstance(first.user.id, UUID)
    assert first.token != second.token  # 로그인마다 새 토큰


def test_different_google_accounts_are_different_users(service: AccountService):
    a = service.login_with_google("good:sub-1:")
    b = service.login_with_google("good:sub-2:")
    assert a.user.id != b.user.id


def test_token_authenticates_until_expiry(service: AccountService, clock: Clock):
    result = service.login_with_google("good:sub-1:")
    assert result.expires_at == T0 + timedelta(days=30)
    assert service.authenticate(result.token) == result.user.id
    clock.now = result.expires_at - timedelta(seconds=1)
    assert service.authenticate(result.token) == result.user.id
    clock.now = result.expires_at
    with pytest.raises(Unauthenticated):
        service.authenticate(result.token)


def test_logout_revokes_only_that_token(service: AccountService):
    a = service.login_with_google("good:sub-1:")
    b = service.login_with_google("good:sub-1:")
    service.logout(a.token)
    with pytest.raises(Unauthenticated):
        service.authenticate(a.token)
    assert service.authenticate(b.token) == b.user.id
    service.logout(a.token)  # 두 번 해도 오류 없음


@pytest.mark.parametrize("token", ["", "ncs_short", "not-a-token-at-all-but-long-enough", new_token()])
def test_unknown_or_malformed_tokens_are_rejected(service: AccountService, token: str):
    with pytest.raises(Unauthenticated):
        service.authenticate(token)


def test_invalid_google_credential(service: AccountService):
    with pytest.raises(InvalidCredential):
        service.login_with_google("bad")


def test_login_unavailable_without_verifier(repos, clock: Clock):
    service = AccountService(None, *repos, clock=clock)
    with pytest.raises(LoginUnavailable):
        service.login_with_google("good:sub-1:")


def test_existing_token_still_works_without_verifier(repos, clock: Clock):
    with_login = AccountService(FakeVerifier(), *repos, clock=clock)
    token = with_login.login_with_google("good:sub-1:").token
    without_login = AccountService(None, *repos, clock=clock)
    without_login.authenticate(token)


def test_server_keeps_only_token_hash(service: AccountService, repos):
    accounts, sessions = repos
    result = service.login_with_google("good:sub-1:")
    stored = sessions.find(hash_token(result.token))
    assert stored is not None and stored.token_hash == hash_token(result.token)
    assert result.token.encode() not in repr(sessions._sessions).encode()  # 원문은 어디에도 없다
    assert result.token.startswith("ncs_") and len(result.token) >= 40


def test_email_is_updated_on_login_and_not_used_for_identity(service: AccountService):
    first = service.login_with_google("good:sub-1:old@example.com")
    service.login_with_google("good:sub-1:new@example.com")
    profile = service.profile(first.user.id)
    assert [i.email for i in profile.identities] == ["new@example.com"]
    # 같은 이메일이라도 구글 사용자 번호가 다르면 다른 사용자다
    other = service.login_with_google("good:sub-2:new@example.com")
    assert other.user.id != first.user.id


def test_deletion_pending_blocks_login_and_existing_tokens(service: AccountService, repos):
    accounts, _ = repos
    result = service.login_with_google("good:sub-1:")
    accounts.request_deletion(result.user.id, T0)
    with pytest.raises(AccountDeletionPending):
        service.login_with_google("good:sub-1:")
    with pytest.raises(Unauthenticated):
        service.authenticate(result.token)


def test_unsupported_provider_or_long_subject_rejected(repos, clock: Clock):
    class Weird:
        def __init__(self, identity: VerifiedIdentity):
            self.identity = identity

        def verify(self, id_token: str) -> VerifiedIdentity:
            return self.identity

    for identity in [VerifiedIdentity("kakao", "x", None, ""), VerifiedIdentity(GOOGLE, "x" * 256, None, "")]:
        with pytest.raises(InvalidCredential):
            AccountService(Weird(identity), *repos, clock=clock).login_with_google("t")


def test_display_name_is_trimmed_to_limit(repos, clock: Clock):
    class LongName:
        def verify(self, id_token: str) -> VerifiedIdentity:
            return VerifiedIdentity(GOOGLE, "s", None, "  " + "가" * 150 + "  ")

    result = AccountService(LongName(), *repos, clock=clock).login_with_google("t")
    assert result.user.display_name == "가" * 100
