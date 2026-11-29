"""명함 교환의 규칙: 내 전자명함, 공개할 칸, 웹 명함 주소 값, 교환 요청의 상태와 기한. 다른 모듈을 모른다."""

import base64
from dataclasses import dataclass, fields, replace
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any, Protocol

# 내 전자명함의 칸. 순서는 화면과 웹 명함에 보이는 순서다
CARD_FIELDS = ("name", "company", "department", "title", "phones", "email", "address", "website")
EXTRA_FIELDS = ("career", "interests")
ALL_FIELDS = CARD_FIELDS + EXTRA_FIELDS
PHOTO = "photo"  # 공개 칸 목록에서 사진을 가리키는 이름. 사진은 명함 칸이 아니라 따로 저장한다
PUBLIC_CHOICES = ALL_FIELDS + (PHOTO,)  # 공개/비공개를 고를 수 있는 것
# 처음 만들 때 공개하는 것. 나머지는 사용자가 켠다.
# 사진은 사용자가 직접 올려야 생기므로(올리는 것 자체가 보이려는 선택) 이름·회사·직함처럼 기본 공개다
DEFAULT_PUBLIC = ("name", "company", "title", PHOTO)

MAX_CAREER = 1000
MAX_INTERESTS = 500

LINK_TOKEN_BYTES = 24  # 웹 명함 주소 값. 192비트 난수(base64url 32자)
REQUEST_TTL = timedelta(days=7)  # 교환 요청은 7일 안에 승인해야 한다
REQUEST_LIMIT_WINDOW = timedelta(hours=1)
MAX_REQUESTS_PER_WINDOW = 30  # 한 사람이 한 시간에 보낼 수 있는 교환 요청 수(무작정 뿌리기 방지)
# 같은 두 사람이 이 시간 안에 교환을 마쳤으면 다시 요청해도 새 요청을 만들지 않고 그 결과를 돌려준다
# (응답을 못 받은 앱이 다시 보내 명함이 두 벌 생기는 일을 막는다)
RECENT_EXCHANGE_WINDOW = timedelta(minutes=10)
KEEP_DECIDED_FOR = timedelta(days=30)  # 끝났거나 기한이 지난 요청을 지우기까지 남겨 두는 기간

# 내 전자명함 사진: 앱이 정사각형 JPEG(긴 변 512px, 200KB 안팎)로 줄여 올리고, 서버가 다시 한 번 정리해 저장한다
MAX_PHOTO_UPLOAD_BYTES = 1024 * 1024  # 올릴 수 있는 크기(앱이 줄이지 못한 경우까지 받아 준다)
PHOTO_TYPES = ("image/jpeg", "image/png", "image/webp")  # 받는 종류(실제 내용으로 확인한다)
PHOTO_EDGE = 512  # 저장하는 사진의 한 변(정사각형)
MAX_PHOTO_PIXELS = 25_000_000  # 이보다 픽셀이 많은 그림은 풀기 전에 거절한다(압축 폭탄 방지)


class Channel(StrEnum):
    """교환 요청이 어떻게 시작됐는지."""

    QR = "qr"
    LINK = "link"
    NFC = "nfc"


class Status(StrEnum):
    PENDING = "pending"  # 받은 사람의 승인을 기다림
    APPROVED = "approved"  # 승인됨. 양쪽 명함 목록에 서로의 명함이 들어감
    REJECTED = "rejected"  # 받은 사람이 거절함
    EXPIRED = "expired"  # 7일 안에 승인하지 않음(저장된 값은 pending, 읽을 때 계산)


@dataclass(frozen=True)
class FieldError:
    field: str
    message: str


class ExchangeValidationError(Exception):
    def __init__(self, errors: list[FieldError]):
        super().__init__("입력값을 확인해 주세요")
        self.errors = errors


class MyCardRequired(Exception):
    """교환하려면 내 전자명함이 먼저 있어야 한다."""


class MyCardChanged(Exception):
    """다른 폰에서 내 전자명함을 먼저 고쳤다. 다시 불러와서 고쳐야 한다."""


class LinkNotFound(Exception):
    """웹 명함 주소 값이 없거나 바뀌었다. 있는지 없는지 구분하지 않고 같은 답을 준다."""


class ExchangeNotFound(Exception):
    pass


class SelfExchange(Exception):
    pass


class TooManyRequests(Exception):
    pass


class ExchangeChanged(Exception):
    """승인 화면을 연 뒤 요청한 사람이 다시 요청해 내용이 바뀌었다. 목록을 다시 불러와 보고 승인해야 한다."""


class PhotoRejected(Exception):
    """사진이 너무 크거나, JPEG·PNG·WebP가 아니거나, 읽을 수 없다. code: photo_too_large / unsupported_photo."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class PhotoNotFound(Exception):
    """사진이 없거나 공개하지 않았다. 둘을 구분하지 않고 같은 답을 준다."""


class ExchangeClosed(Exception):
    """이미 거절됐거나 기한이 지난 요청을 승인하려 함."""

    def __init__(self, status: "Status"):
        super().__init__(status.value)
        self.status = status


@dataclass(frozen=True)
class CardContent:
    """내 전자명함의 내용. 명함 칸(이름부터 홈페이지까지)과 주요 경력, 관심사."""

    name: str = ""
    company: str = ""
    department: str = ""
    title: str = ""
    phones: tuple[str, ...] = ()
    email: str = ""
    address: str = ""
    website: str = ""
    career: str = ""
    interests: str = ""


def only_public(content: CardContent, public: tuple[str, ...]) -> CardContent:
    """공개하지 않은 칸을 비운 사본. 웹 명함, 미리보기, 교환으로 보내는 내용은 모두 이것만 쓴다."""
    blank = {f.name: () if f.name == "phones" else "" for f in fields(CardContent) if f.name not in public}
    return replace(content, **blank)


def checked_public_fields(names: list[str] | tuple[str, ...]) -> tuple[str, ...]:
    """공개할 칸 이름(사진 포함)을 확인하고 정해진 순서로 정리한다."""
    unknown = sorted(set(names) - set(PUBLIC_CHOICES))
    if unknown:
        raise ExchangeValidationError([FieldError("public_fields", f"모르는 칸입니다: {', '.join(unknown)}")])
    return tuple(n for n in PUBLIC_CHOICES if n in names)


def extra_errors(content: CardContent) -> list[FieldError]:
    """주요 경력, 관심사의 검증. 나머지 칸은 명함과 같은 규칙으로 명함 모듈이 검증한다."""
    errors = []
    for name, limit in (("career", MAX_CAREER), ("interests", MAX_INTERESTS)):
        value = getattr(content, name)
        if len(value) > limit:
            errors.append(FieldError(name, f"{limit}자를 넘을 수 없습니다"))
        if "\x00" in value:
            errors.append(FieldError(name, "쓸 수 없는 문자가 들어 있습니다"))
    return errors


def public_errors(content: CardContent, public: tuple[str, ...]) -> list[FieldError]:
    """받는 사람 명함 목록에 저장될 수 있게, 공개 내용에 이름이나 회사 중 하나는 있어야 한다."""
    shown = only_public(content, public)
    if not shown.name and not shown.company:
        return [FieldError("public_fields", "이름이나 회사 중 하나는 값을 넣고 공개해야 합니다")]
    return []


@dataclass(frozen=True)
class MyCard:
    user_id: str
    content: CardContent
    public_fields: tuple[str, ...]
    link_token: str
    created_at: datetime
    updated_at: datetime
    version: int = 1
    photo_id: str | None = None  # 사진이 있으면 올릴 때마다 바뀌는 번호, 없으면 None

    @property
    def public_content(self) -> CardContent:
        return only_public(self.content, self.public_fields)

    @property
    def has_photo(self) -> bool:
        return self.photo_id is not None

    @property
    def photo_is_public(self) -> bool:
        """다른 사람(웹 명함, 미리보기, 받은 요청, 연락처 파일)에게 사진을 보여도 되는지."""
        return self.has_photo and PHOTO in self.public_fields


# 실제 내용으로 그림 종류를 알아낸다. 올린 사람이 알려 준 종류(Content-Type)는 믿지 않는다
def sniff_photo_type(data: bytes) -> str | None:
    if data[:3] == b"\xff\xd8\xff":
        return "JPEG"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "PNG"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "WEBP"
    return None


def check_photo_upload(data: bytes) -> str:
    """올린 사진의 크기와 종류를 확인하고 종류 이름을 돌려준다. 맞지 않으면 PhotoRejected."""
    if len(data) > MAX_PHOTO_UPLOAD_BYTES:
        raise PhotoRejected("photo_too_large", f"사진이 너무 큽니다({MAX_PHOTO_UPLOAD_BYTES // 1024}KB까지)")
    kind = sniff_photo_type(data)
    if kind is None:
        raise PhotoRejected("unsupported_photo", "JPEG, PNG, WebP 사진만 올릴 수 있습니다")
    return kind


def received_note(content: CardContent) -> str | None:
    """교환으로 받은 명함에 붙일 메모. 명함 칸에 없는 주요 경력과 관심사를 남긴다. 둘 다 없으면 None."""
    lines = []
    if content.career:
        lines.append(f"주요 경력: {content.career}")
    if content.interests:
        lines.append(f"관심사: {content.interests}")
    return "명함 교환으로 받은 정보\n" + "\n".join(lines) if lines else None


@dataclass(frozen=True)
class ExchangeRequest:
    """B(requester)가 A(owner)의 웹 명함을 보고 보낸 교환 요청. A가 승인하면 끝난다."""

    id: str
    owner_id: str  # 웹 명함 주인. 승인하는 사람
    requester_id: str  # 요청한 사람. 요청이 곧 이 사람의 승인이다
    requester_card: CardContent  # 요청할 때의 B 공개 명함
    channel: Channel
    status: Status
    created_at: datetime
    expires_at: datetime
    decided_at: datetime | None = None
    owner_card_id: str | None = None  # 승인 뒤 A의 명함 목록에 생긴 B의 명함
    requester_card_id: str | None = None  # 승인 뒤 B의 명함 목록에 생긴 A의 명함

    def status_at(self, now: datetime) -> Status:
        if self.status == Status.PENDING and now >= self.expires_at:
            return Status.EXPIRED
        return self.status


def request_limit_reached(recent_count: int) -> bool:
    return recent_count >= MAX_REQUESTS_PER_WINDOW


# --- 웹 명함에서 내려받는 연락처 파일(vCard 3.0) ---


def _vcard_text(value: str) -> str:
    return (
        value.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r\n", "\n").replace("\r", "\n")
        .replace("\n", "\\n")
    )


def _folded(line: str) -> list[str]:
    """vCard 규칙대로 긴 줄을 75자마다 접는다. 이어지는 줄은 공백 하나로 시작한다(사진처럼 ASCII만 있는 줄에 쓴다)."""
    return [line[:75]] + [" " + line[i : i + 74] for i in range(75, len(line), 74)]


def to_vcard(content: CardContent, photo_jpeg: bytes | None = None) -> str:
    """공개 내용만 넣은 사본을 받는다. 빈 칸은 쓰지 않는다. photo_jpeg는 공개한 사진일 때만 넘긴다."""
    c = content
    display = c.name or c.company
    lines = ["BEGIN:VCARD", "VERSION:3.0", f"FN:{_vcard_text(display)}", f"N:{_vcard_text(c.name)};;;;"]
    if c.company or c.department:
        lines.append(f"ORG:{_vcard_text(c.company)};{_vcard_text(c.department)}")
    if c.title:
        lines.append(f"TITLE:{_vcard_text(c.title)}")
    lines += [f"TEL;TYPE=CELL:{_vcard_text(p)}" for p in c.phones]
    if c.email:
        lines.append(f"EMAIL:{_vcard_text(c.email)}")
    if c.address:
        lines.append(f"ADR:;;{_vcard_text(c.address)};;;;")
    if c.website:
        lines.append(f"URL:{_vcard_text(c.website)}")
    note = [f"주요 경력: {c.career}"] * bool(c.career) + [f"관심사: {c.interests}"] * bool(c.interests)
    if note:
        lines.append(f"NOTE:{_vcard_text(chr(10).join(note))}")
    if photo_jpeg:
        lines += _folded("PHOTO;ENCODING=b;TYPE=JPEG:" + base64.b64encode(photo_jpeg).decode("ascii"))
    lines.append("END:VCARD")
    return "\r\n".join(lines) + "\r\n"


# --- 다른 모듈과 저장소 약속 ---


class CardBook(Protocol):
    """명함 모듈 창구 중 교환이 쓰는 것."""

    def check_fields(self, fields: Any) -> Any:
        """명함 칸(이름부터 홈페이지까지)을 명함과 같은 규칙으로 정리·검증한 값. 문제가 있으면 명함 모듈의 오류."""
        ...

    def register(self, owner_id: str, fields: Any, idempotency_key: str | None = None, notes: tuple = ()) -> Any:
        """명함을 저장하고 저장된 명함(id를 가짐)을 돌려준다."""
        ...

    def attach_received_photo(self, owner_id: str, card_id: str, jpeg: bytes, source_user_id: str) -> None:
        """교환으로 받은 명함에 보낸 사람이 공개한 사진의 복사본을 붙인다(보낸 사람을 함께 남긴다)."""
        ...

    def forget_photos_from(self, source_user_id: str) -> int:
        """그 사람에게서 교환으로 받은 사진 복사본을 모든 사용자의 명함에서 지운다."""
        ...


class ContactRecorder(Protocol):
    """인맥 관리 모듈 창구 중 교환이 쓰는 것."""

    def record_exchange(self, owner_id: str, card_id: str) -> Any: ...


class PhotoProcessor(Protocol):
    """올린 사진을 저장할 모양으로 바꾸는 부품(인프라)."""

    def normalize(self, data: bytes, kind: str) -> bytes:
        """방향 정보를 반영해 세우고, 가운데를 정사각형으로 잘라 PHOTO_EDGE 이하 JPEG로 다시 만든다.
        다시 만들면서 위치(GPS) 같은 메타데이터가 모두 빠진다. 읽을 수 없거나 실제 종류가 kind와 다르면 PhotoRejected."""
        ...


class ExchangeRepository(Protocol):
    """모두 바깥 트랜잭션 안에서 불릴 수 있다."""

    def get_my_card(self, user_id: str) -> MyCard | None: ...

    def lock_my_card(self, user_id: str) -> MyCard | None:
        """내 전자명함 줄을 잠그고 읽는다(동시에 고치는 요청이 차례로 처리되게)."""
        ...

    def put_my_card(self, card: MyCard) -> None: ...

    def my_card_by_token(self, token: str) -> MyCard | None: ...

    def get_photo(self, user_id: str, photo_id: str | None = None) -> bytes | None:
        """저장된 사진(JPEG). 없으면 None. photo_id를 주면 그 번호의 사진일 때만 준다
        (공개 여부를 확인한 뒤 그사이 새 사진으로 바뀌었으면 내보내지 않게)."""
        ...

    def put_photo(self, user_id: str, photo_id: str, jpeg: bytes) -> None:
        """사진을 저장하고 내 전자명함의 사진 번호를 바꾼다. 내 전자명함 줄을 잠근 트랜잭션 안에서 부른다."""
        ...

    def delete_photo(self, user_id: str) -> None:
        """사진을 지우고 내 전자명함의 사진 번호를 비운다."""
        ...

    def count_requests_since(self, requester_id: str, since: datetime) -> int: ...

    def pending_between(self, owner_id: str, requester_id: str) -> ExchangeRequest | None:
        """두 사람 사이의 승인 기다리는 요청(기한이 지난 것 포함)."""
        ...

    def approved_between(self, user_a: str, user_b: str, since: datetime) -> ExchangeRequest | None:
        """두 사람 사이(방향 상관없이)에서 since 뒤에 승인된 요청 중 가장 최근 것."""
        ...

    def add_request(self, request: ExchangeRequest) -> None: ...

    def replace_request(self, request: ExchangeRequest) -> None: ...

    def lock_request(self, owner_id: str, request_id: str) -> ExchangeRequest | None:
        """받은 사람의 요청 줄을 잠그고 읽는다. 다른 사람의 요청이면 None."""
        ...

    def incoming(self, owner_id: str, now: datetime) -> list[ExchangeRequest]:
        """기한이 지나지 않은 승인 기다리는 받은 요청, 최근 것 먼저."""
        ...

    def outgoing(self, requester_id: str, since: datetime) -> list[ExchangeRequest]:
        """since 뒤에 보낸 요청, 최근 것 먼저."""
        ...

    def lock_pending_from(self, requester_id: str, now: datetime) -> list[ExchangeRequest]:
        """내가 보낸, 기한이 지나지 않은 승인 기다리는 요청을 잠그고 읽는다. 만든 날짜와 상관없다
        (다시 요청하면 기한만 늘어나 만든 날짜가 오래된 요청도 있다)."""
        ...

    def update_pending_request(self, request_id: str, requester_card: CardContent, expires_at: datetime) -> None:
        """승인 기다리는 요청의 담긴 내용과 기한만 바꾼다. 그사이 승인되거나 거절됐으면 바꾸지 않는다."""
        ...

    def erase_user(self, user_id: str) -> None:
        """내 전자명함(사진 포함)과 내가 보내거나 받은 요청을 모두 지운다."""
        ...

    def purge_requests_before(self, before: datetime) -> int:
        """기한(expires_at)이 before보다 앞선 요청을 지운다. 지운 개수."""
        ...
