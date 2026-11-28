"""구글 ID 토큰 검증기. 구글 공식 라이브러리(google-auth)로 서명, 발급자, 대상(client ID), 만료를 확인한다.

구글 공개키 처리:
- 응답의 Cache-Control max-age 동안 메모리에 두고 다시 받지 않는다.
- 새로 받기에 실패하면 일정 시간(_RETRY_AFTER) 다시 시도하지 않고, 가지고 있던 키(만료됐어도)를 계속 쓴다.
  가진 키가 아예 없으면 LoginUnavailable(503)로 알린다. 사용자 잘못이 아니기 때문이다.
- 응답 내용이 올바른 인증서 목록일 때만 캐시를 바꾼다. 새 응답을 받기 전에는 기존 키를 지우지 않는다.
- 모르는 키 번호로 서명된 토큰이 오면 구글이 키를 바꿨을 수 있으므로 새로 받는다. 단 최소 간격을 둔다
  (가짜 토큰으로 구글 요청을 늘리는 공격을 막기 위해).
- 한 번에 한 요청만 구글에 받으러 간다. 그동안 다른 요청은 가진 키로 검증한다.
"""

import base64
import json
import re
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

import google.auth.exceptions
import google.auth.transport
import google.auth.transport.requests
from google.oauth2 import id_token as google_id_token

from namecard_server.accounts.domain import GOOGLE, InvalidCredential, LoginUnavailable, VerifiedIdentity

GOOGLE_CERTS_URL = "https://www.googleapis.com/oauth2/v1/certs"
_MAX_AGE = re.compile(r"max-age=(\d+)")
_DEFAULT_TTL = 300.0  # Cache-Control이 없을 때 5분
_MAX_TTL = 24 * 3600.0
_MIN_REFRESH_INTERVAL = 60.0  # 모르는 키 번호 때문에 새로 받는 최소 간격(초)
_RETRY_AFTER = 30.0  # 받기에 실패한 뒤 다시 시도하기까지(초)
_ALGORITHM = "RS256"  # 구글 ID 토큰의 서명 방식


@dataclass(frozen=True)
class _CachedResponse:
    status: int
    headers: dict[str, str]
    data: bytes


class CertsUnavailable(Exception):
    pass


class CachingCertsRequest:
    """google-auth의 HTTP 요청 객체 자리에 끼워 공개키 응답을 캐시한다.

    google-auth의 verify_oauth2_token은 부를 때마다 공개키를 받으므로, 여기서 캐시한 응답을 돌려준다.
    """

    def __init__(
        self,
        inner: google.auth.transport.Request | None = None,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._inner = inner or google.auth.transport.requests.Request()
        self._clock = clock
        self._state_lock = threading.Lock()
        self._fetch_lock = threading.Lock()  # 구글에 받으러 가는 요청은 한 번에 하나
        self._cached: _CachedResponse | None = None
        self._kids: frozenset[str] = frozenset()
        self._expires = float("-inf")
        self._last_attempt = float("-inf")
        self._retry_at = float("-inf")
        self._force_refresh = False

    def __call__(self, url: str, method: str = "GET", **kwargs: Any) -> Any:
        if url != GOOGLE_CERTS_URL or method != "GET":
            return self._inner(url, method=method, **kwargs)
        cached = self._usable_or_fetch()
        if cached is None:
            raise CertsUnavailable()
        return cached

    def known_kids(self) -> frozenset[str]:
        with self._state_lock:
            return self._kids

    def refresh_if_allowed(self) -> bool:
        """다음 검증 때 새로 받게 표시한다. 최근에 받으러 갔으면 표시하지 않고 False. 기존 키는 지우지 않는다."""
        with self._state_lock:
            if self._clock() - self._last_attempt < _MIN_REFRESH_INTERVAL:
                return False
            self._force_refresh = True
            return True

    def _needs_fetch(self, now: float) -> bool:
        fresh = self._cached is not None and now < self._expires and not self._force_refresh
        return not fresh and now >= self._retry_at

    def _usable_or_fetch(self) -> _CachedResponse | None:
        with self._state_lock:
            if not self._needs_fetch(self._clock()):
                return self._cached
            have_old = self._cached is not None
        # 다른 요청이 받으러 가 있으면: 가진 키가 있으면 그것을 쓰고, 없으면 그 요청이 끝나길 기다린다
        if not self._fetch_lock.acquire(blocking=not have_old):
            return self._cached
        try:
            with self._state_lock:
                now = self._clock()
                if not self._needs_fetch(now):  # 기다리는 동안 다른 요청이 받아 왔다
                    return self._cached
                self._last_attempt = now  # 실패해도 시도한 시각은 남긴다
                self._force_refresh = False
            fetched = self._fetch()
            with self._state_lock:
                if fetched is None:
                    self._retry_at = self._clock() + _RETRY_AFTER
                else:
                    self._cached, self._kids, ttl = fetched
                    self._expires = self._clock() + ttl
                return self._cached
        finally:
            self._fetch_lock.release()

    def _fetch(self) -> tuple[_CachedResponse, frozenset[str], float] | None:
        try:
            response = self._inner(GOOGLE_CERTS_URL, method="GET", timeout=10)
        except Exception:  # 네트워크 오류, 시간 초과
            return None
        if response.status != 200:
            return None
        kids = _valid_certs(response.data)
        if kids is None:  # 내용이 인증서 목록이 아니면 캐시에 넣지 않는다
            return None
        cached = _CachedResponse(200, dict(response.headers), response.data)
        return cached, kids, _ttl_from(response.headers)


def _valid_certs(data: bytes) -> frozenset[str] | None:
    try:
        certs = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    if not isinstance(certs, dict) or not certs:
        return None
    if not all(isinstance(k, str) and isinstance(v, str) and "BEGIN CERTIFICATE" in v for k, v in certs.items()):
        return None
    return frozenset(certs)


def _ttl_from(headers: Any) -> float:
    value = ""
    for key in ("cache-control", "Cache-Control"):
        if key in headers:
            value = headers[key]
            break
    match = _MAX_AGE.search(value or "")
    return min(float(match.group(1)), _MAX_TTL) if match else _DEFAULT_TTL


def _unverified_header(token: str) -> dict[str, Any]:
    """서명 확인 전에 토큰 머리 부분만 읽는다. 키 번호와 서명 방식을 미리 보기 위해서다."""
    try:
        head = token.split(".", 1)[0]
        header = json.loads(base64.urlsafe_b64decode(head + "=" * (-len(head) % 4)))
    except (ValueError, UnicodeDecodeError):
        raise InvalidCredential("구글 신원 증명 모양이 아닙니다") from None
    if not isinstance(header, dict):
        raise InvalidCredential("구글 신원 증명 모양이 아닙니다")
    return header


class _UnknownKey(Exception):
    pass


class GoogleIdTokenVerifier:
    def __init__(
        self,
        client_ids: Sequence[str],
        request: CachingCertsRequest | None = None,
        clock_skew_seconds: int = 10,
    ):
        if not client_ids:
            raise ValueError("구글 client ID가 하나 이상 있어야 합니다")
        self._client_ids = list(client_ids)
        self._request = request or CachingCertsRequest()
        self._skew = clock_skew_seconds

    def verify(self, id_token: str) -> VerifiedIdentity:
        header = _unverified_header(id_token)
        if header.get("alg") != _ALGORITHM or not isinstance(header.get("kid"), str):
            raise InvalidCredential("구글 신원 증명의 서명 방식이 올바르지 않습니다")
        try:
            claims = self._decode(id_token, header["kid"])
        except _UnknownKey:
            # 구글이 키를 바꿨을 수 있다. 새로 받을 수 있으면 받고, 아니어도 지금 가진 키로 한 번 더 본다
            # (다른 요청이 방금 새 키를 받아 왔을 수 있다).
            self._request.refresh_if_allowed()
            try:
                claims = self._decode(id_token, header["kid"])
            except _UnknownKey:
                raise InvalidCredential("구글 신원 증명을 확인하지 못했습니다") from None
        return _identity_from(claims)

    def _decode(self, id_token: str, kid: str) -> dict[str, Any]:
        # except 블록 밖에서 다시 던진다. 라이브러리 예외 문구에 토큰 원문이 들어 있는 경우가 있어
        # 예외 연결(__context__)로도 남지 않게 하기 위해서다.
        outcome: type[Exception] | None = None
        try:
            return google_id_token.verify_oauth2_token(
                id_token, self._request, audience=self._client_ids, clock_skew_in_seconds=self._skew
            )
        except CertsUnavailable:
            outcome = LoginUnavailable
        except (google.auth.exceptions.GoogleAuthError, ValueError, TypeError, KeyError):
            outcome = _UnknownKey if kid not in self._request.known_kids() else InvalidCredential
        if outcome is LoginUnavailable:
            raise LoginUnavailable()
        if outcome is _UnknownKey:
            raise _UnknownKey()
        raise InvalidCredential("구글 신원 증명이 올바르지 않습니다")


def _identity_from(claims: dict[str, Any]) -> VerifiedIdentity:
    subject = claims.get("sub")
    if not isinstance(subject, str) or not subject:
        raise InvalidCredential("구글 신원 증명에 사용자 번호가 없습니다")
    # 구글이 확인한 이메일만 받는다. 보여 주기용이고 로그인 판단에는 쓰지 않는다
    email = claims.get("email") if claims.get("email_verified") is True else None
    name = claims.get("name")
    return VerifiedIdentity(
        provider=GOOGLE,
        subject=subject,
        email=email if isinstance(email, str) else None,
        display_name=name if isinstance(name, str) else "",
        nonce=nonce if isinstance(nonce := claims.get("nonce"), str) else None,
    )
