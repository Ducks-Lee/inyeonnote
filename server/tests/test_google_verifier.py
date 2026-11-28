"""구글 ID 토큰 검증기 테스트. 시험용 RSA 키로 서명한 토큰과 가짜 HTTP 응답으로, 실제 google-auth 검증을 거친다.

인터넷에 접속하지 않는다. 공개키 캐시(max-age)와 키 교체 시 다시 받기도 확인한다.
"""

import base64
import datetime as dt
import json
import time
from typing import Any

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from google.auth import crypt
from google.auth import jwt as google_jwt

from namecard_server.accounts.domain import GOOGLE, InvalidCredential, LoginUnavailable
from namecard_server.accounts.infra.google import GOOGLE_CERTS_URL, CachingCertsRequest, GoogleIdTokenVerifier

CLIENT_ID = "test-client.apps.googleusercontent.com"


def _key_and_cert() -> tuple[bytes, bytes]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "test")])
    now = dt.datetime.now(dt.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(1)
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=1))
        .sign(key, hashes.SHA256())
    )
    pem_key = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    return pem_key, cert.public_bytes(serialization.Encoding.PEM)


KEY_A, CERT_A = _key_and_cert()
KEY_B, CERT_B = _key_and_cert()


def _token(key: bytes = KEY_A, kid: str = "a", **overrides: Any) -> str:
    now = int(time.time())
    claims = {
        "iss": "https://accounts.google.com",
        "aud": CLIENT_ID,
        "sub": "1234567890",
        "email": "user@example.com",
        "email_verified": True,
        "name": "홍길동",
        "iat": now,
        "exp": now + 3600,
        **overrides,
    }
    signer = crypt.RSASigner.from_string(key, key_id=kid)
    header = {} if kid else {"kid": None}
    return google_jwt.encode(signer, claims, header=header).decode()


class _Response:
    def __init__(self, data: dict, status: int = 200, max_age: int | None = 3600):
        self.status = status
        self.headers = {"cache-control": f"public, max-age={max_age}"} if max_age is not None else {}
        self.data = json.dumps(data).encode()


class FakeTransport:
    """구글 공개키 주소에 대한 가짜 응답. 받은 횟수를 센다."""

    def __init__(self, certs: dict[str, bytes], max_age: int | None = 3600, status: int = 200):
        self.certs = certs
        self.max_age = max_age
        self.status = status
        self.calls = 0

    def __call__(self, url: str, method: str = "GET", **kwargs: Any) -> _Response:
        assert url == GOOGLE_CERTS_URL
        self.calls += 1
        return _Response({k: v.decode() for k, v in self.certs.items()}, self.status, self.max_age)


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def _verifier(transport: FakeTransport, clock: Clock | None = None) -> GoogleIdTokenVerifier:
    return GoogleIdTokenVerifier([CLIENT_ID, "other-client"], CachingCertsRequest(transport, clock or Clock()))


def test_valid_token_gives_identity():
    identity = _verifier(FakeTransport({"a": CERT_A})).verify(_token())
    assert (identity.provider, identity.subject, identity.email, identity.display_name) == (
        GOOGLE, "1234567890", "user@example.com", "홍길동")


def test_nonce_claim_is_passed_through():
    verifier = _verifier(FakeTransport({"a": CERT_A}))
    assert verifier.verify(_token(nonce="server-issued-nonce")).nonce == "server-issued-nonce"
    assert verifier.verify(_token()).nonce is None
    assert verifier.verify(_token(nonce=123)).nonce is None  # 문자열이 아니면 없는 것으로 본다


def test_any_configured_client_id_is_accepted():
    _verifier(FakeTransport({"a": CERT_A})).verify(_token(aud="other-client"))


def test_unverified_email_is_dropped():
    identity = _verifier(FakeTransport({"a": CERT_A})).verify(_token(email_verified=False))
    assert identity.email is None


@pytest.mark.parametrize(
    "overrides",
    [
        {"aud": "someone-else"},  # 다른 앱용 토큰
        {"iss": "https://evil.example.com"},  # 구글이 발급하지 않음
        {"exp": int(time.time()) - 3600, "iat": int(time.time()) - 7200},  # 만료
        {"sub": ""},  # 사용자 번호 없음
    ],
)
def test_wrong_claims_are_rejected(overrides: dict):
    with pytest.raises(InvalidCredential):
        _verifier(FakeTransport({"a": CERT_A})).verify(_token(**overrides))


def test_signature_from_other_key_is_rejected():
    # 키 번호는 a인데 다른 키(B)로 서명한 위조 토큰
    with pytest.raises(InvalidCredential):
        _verifier(FakeTransport({"a": CERT_A})).verify(_token(key=KEY_B, kid="a"))


@pytest.mark.parametrize("garbage", ["", "abc", "a.b.c", "x" * 3000])
def test_garbage_is_rejected(garbage: str):
    with pytest.raises(InvalidCredential):
        _verifier(FakeTransport({"a": CERT_A})).verify(garbage)


def test_certs_are_cached_for_max_age():
    transport, clock = FakeTransport({"a": CERT_A}, max_age=100), Clock()
    verifier = _verifier(transport, clock)
    verifier.verify(_token())
    verifier.verify(_token())
    assert transport.calls == 1
    clock.now += 101
    verifier.verify(_token())
    assert transport.calls == 2


def test_unknown_key_triggers_one_refresh_after_rotation():
    transport, clock = FakeTransport({"a": CERT_A}), Clock()
    verifier = _verifier(transport, clock)
    verifier.verify(_token())
    clock.now += 61
    transport.certs = {"a": CERT_A, "b": CERT_B}  # 구글이 새 키를 추가함
    verifier.verify(_token(key=KEY_B, kid="b"))
    assert transport.calls == 2


def test_unknown_key_refresh_is_rate_limited():
    transport, clock = FakeTransport({"a": CERT_A}), Clock()
    verifier = _verifier(transport, clock)
    for _ in range(5):  # 모르는 키 번호 토큰을 연달아 보내도 구글 요청은 늘지 않는다
        with pytest.raises(InvalidCredential):
            verifier.verify(_token(key=KEY_B, kid="zzz"))
    assert transport.calls == 1


def test_certs_fetch_failure_without_keys_is_login_unavailable_with_backoff():
    transport, clock = FakeTransport({"a": CERT_A}, status=500), Clock()
    verifier = _verifier(transport, clock)
    for _ in range(3):  # 사용자 잘못이 아니므로 401이 아니라 503, 그리고 구글에 계속 묻지 않는다
        with pytest.raises(LoginUnavailable):
            verifier.verify(_token())
    assert transport.calls == 1
    transport.status = 200
    clock.now += 31
    verifier.verify(_token())  # 실패 응답은 캐시하지 않았고, 기다린 뒤 다시 받는다
    assert transport.calls == 2


def test_network_error_is_also_backed_off():
    class Broken(FakeTransport):
        def __call__(self, url: str, method: str = "GET", **kwargs: Any) -> _Response:
            self.calls += 1
            raise TimeoutError("시간 초과")

    transport = Broken({})
    verifier = _verifier(transport)
    for _ in range(3):
        with pytest.raises(LoginUnavailable):
            verifier.verify(_token())
    assert transport.calls == 1


def test_stale_keys_are_used_when_refetch_fails():
    transport, clock = FakeTransport({"a": CERT_A}, max_age=100), Clock()
    verifier = _verifier(transport, clock)
    verifier.verify(_token())
    transport.status = 500
    clock.now += 101  # 캐시는 만료됐지만 받기에 실패하면 가진 키로 계속 검증한다
    verifier.verify(_token())
    verifier.verify(_token())
    assert transport.calls == 2


def test_broken_certs_content_is_not_cached():
    class Garbage(FakeTransport):
        def __call__(self, url: str, method: str = "GET", **kwargs: Any) -> _Response:
            self.calls += 1
            response = _Response({})
            response.data = b"<html>not json</html>"
            return response

    with pytest.raises(LoginUnavailable):
        _verifier(Garbage({})).verify(_token())


def test_wrong_algorithm_or_missing_kid_rejected_without_fetch():
    transport = FakeTransport({"a": CERT_A})
    verifier = _verifier(transport)
    header = base64.urlsafe_b64encode(json.dumps({"alg": "none", "kid": "a"}).encode()).decode().rstrip("=")
    for token in [f"{header}.e30.", _token(kid=None)]:
        with pytest.raises(InvalidCredential):
            verifier.verify(token)
    assert transport.calls == 0


def test_retries_with_current_keys_when_refresh_is_rate_limited():
    # 모르는 키를 만난 사이 다른 요청이 새 키를 받아 왔다면, 이쪽은 간격 제한에 걸려도 새 키로 다시 검증해 성공한다
    transport, clock = FakeTransport({"a": CERT_A}), Clock()
    verifier = _verifier(transport, clock)
    verifier.verify(_token())
    request = verifier._request

    def other_request_refreshed_meanwhile() -> bool:
        transport.certs = {"a": CERT_A, "b": CERT_B}
        request._force_refresh = True
        request._last_attempt = float("-inf")
        request._usable_or_fetch()  # 다른 요청이 받아 옴
        return False  # 이쪽은 간격 제한에 걸림

    request.refresh_if_allowed = other_request_refreshed_meanwhile
    identity = verifier.verify(_token(key=KEY_B, kid="b"))
    assert identity.subject == "1234567890"
