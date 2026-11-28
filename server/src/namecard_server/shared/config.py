"""설정. 환경 변수(또는 .env 파일)에서 읽는다. 비밀값은 코드에 넣지 않는다."""

import re
from typing import Literal

from pydantic import Field, field_validator

from pydantic_settings import BaseSettings, SettingsConfigDict

from namecard_server.shared.db import is_local_database, is_readable_database_url

Environment = Literal["local", "dev", "test", "production"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="NAMECARD_", env_file=".env", extra="ignore")

    # 실행 환경 이름(NAMECARD_ENVIRONMENT): local, dev, test, production 중 하나. 그 밖의 값이면 서버가 켜지지 않는다.
    # "dev"일 때만 로그인 토큰 없이 시험 사용자(X-Dev-User)로 동작한다(accounts/api.py). 기본값은 dev가 아니다.
    environment: Environment = "local"

    # PostgreSQL 접속 주소(NAMECARD_DATABASE_URL). 없으면 메모리 저장소를 쓴다(서버를 끄면 내용이 사라짐).
    # production에서는 반드시 있어야 한다.
    database_url: str | None = None

    # 삭제 계정 보관 표에 남기는 구글 계정 지문의 비밀 키(NAMECARD_ACCOUNT_FINGERPRINT_KEY). 32자 이상 무작위 문자열.
    # production에서는 반드시 있어야 한다. 그 밖의 환경에서 없으면 개발용 고정 키를 쓴다. 바꾸면 전에 만든 지문과
    # 맞지 않게 되어, 바꾸기 전에 지운 계정의 사용 횟수를 이어받지 못한다
    account_fingerprint_key: str | None = None

    # 앱 링크(웹 명함 주소를 누르면 앱이 바로 열림) 확인 파일 /.well-known/assetlinks.json에 넣을 값.
    # NAMECARD_ANDROID_PACKAGE: 앱 패키지 이름(예: dev.namecard.app)
    # NAMECARD_ANDROID_CERT_SHA256: 앱 서명 인증서 SHA-256 지문. 여러 개면 쉼표로 나눈다(예: 업로드 키와 Play 앱 서명 키)
    # 둘 중 하나라도 비면 확인 파일은 404이고, 폰은 웹 명함 주소를 브라우저로 연다
    android_package: str = ""
    android_cert_sha256: str = ""

    # 요청 횟수 제한(NAMECARD_RATE_LIMIT_ENABLED). 기본 켬. 부하 시험처럼 일부러 많이 보낼 때만 끈다(shared/rate_limit.py)
    rate_limit_enabled: bool = True

    # 믿을 프록시 수(NAMECARD_TRUSTED_PROXY_HOPS). 접속 주소를 X-Forwarded-For 끝에서 이만큼 떨어진 값으로 읽는다.
    # 0이면 소켓 주소를 쓴다(로컬). Cloud Run은 1. 잘못 넣으면 모든 사용자가 한 주소로 보이거나 주소를 위조할 수 있다
    trusted_proxy_hops: int = Field(default=0, ge=0, le=5)

    def android_cert_list(self) -> list[str]:
        return [v.strip().upper() for v in self.android_cert_sha256.split(",") if v.strip()]

    @field_validator("database_url", "account_fingerprint_key")
    @classmethod
    def _blank_is_none(cls, value: str | None) -> str | None:
        # 공백뿐인 값은 "없음"으로 본다. 그대로 두면 드라이버 기본값으로 엉뚱한 DB에 접속할 수 있다
        return value if value and value.strip() else None


_CERT_FINGERPRINT = re.compile(r"[0-9A-F]{2}(:[0-9A-F]{2}){31}")


def is_cert_fingerprint(value: str) -> bool:
    """앱 서명 인증서 SHA-256 지문 형식인지(예: 14:6D:E9:...). 대문자로 바꾼 값을 넘긴다."""
    return _CERT_FINGERPRINT.fullmatch(value) is not None


class StartupConfigError(RuntimeError):
    """설정이 위험하거나 모자라서 서버를 켜지 않는다."""


def startup_problems(settings: Settings, *, google_client_ids: list[str]) -> list[str]:
    """서버를 켜면 안 되는 설정 문제 목록. 문구에 접속 주소나 비밀값을 넣지 않는다."""
    problems = []
    if settings.database_url and not is_readable_database_url(settings.database_url):
        problems.append("NAMECARD_DATABASE_URL을 읽을 수 없습니다. 형식을 확인하세요")
    bad_certs = [c for c in settings.android_cert_list() if not is_cert_fingerprint(c)]
    if bad_certs:
        problems.append(
            f"NAMECARD_ANDROID_CERT_SHA256의 지문 {len(bad_certs)}개가 형식에 맞지 않습니다(두 자리 16진수 32개를 콜론으로 이음)"
        )
    if settings.environment == "production":
        # 운영에서 주소를 빠뜨리면 메모리 저장소로 조용히 켜져, 다시 켤 때 모든 데이터가 사라진다
        if not settings.database_url:
            problems.append("운영 환경(production)에는 NAMECARD_DATABASE_URL이 필요합니다")
        if not google_client_ids:
            problems.append("운영 환경(production)에는 NAMECARD_GOOGLE_CLIENT_IDS가 필요합니다")
        if not settings.account_fingerprint_key or len(settings.account_fingerprint_key) < 32:
            problems.append("운영 환경(production)에는 32자 이상의 NAMECARD_ACCOUNT_FINGERPRINT_KEY가 필요합니다")
    if settings.environment == "dev" and settings.database_url and not is_local_database(settings.database_url):
        # dev는 로그인 없이 시험 사용자로 들어오는 길을 연다. 그 설정이 클라우드에 남아도 실제 데이터에 닿지 않게 한다
        problems.append(
            "개발 환경(dev)은 로그인 없는 시험 사용자를 받기 때문에 이 PC의 DB(localhost)에만 연결할 수 있습니다. "
            "운영 서버라면 NAMECARD_ENVIRONMENT=production으로 두세요"
        )
    return problems


def check_startup(settings: Settings, *, google_client_ids: list[str]) -> None:
    problems = startup_problems(settings, google_client_ids=google_client_ids)
    if problems:
        raise StartupConfigError("서버를 켜지 않습니다. " + " / ".join(problems))
