"""명함 모델, 저장 전 검증 규칙, 저장소 인터페이스."""

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

# 항목별 길이 상한(글자 수)
MAX_LENGTH = {
    "name": 100,
    "company": 100,
    "department": 100,
    "title": 100,
    "email": 254,
    "address": 300,
    "website": 300,
    "memo": 2000,
}
MAX_PHONES = 10
MAX_PHONE_LENGTH = 30

# 전화번호: 숫자와 + - ( ) 공백만. 숫자는 7–20개
_PHONE_CHARS = re.compile(r"^\+?[0-9\-() ]+$")
# 이메일: 모양만 본다. 실제로 있는 주소인지는 확인하지 않는다
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@dataclass(frozen=True)
class CardFields:
    """사용자가 입력하거나 고치는 명함 내용."""

    name: str = ""
    company: str = ""
    department: str = ""
    title: str = ""
    phones: tuple[str, ...] = ()
    email: str = ""
    address: str = ""
    website: str = ""
    memo: str = ""  # 펜으로 적은 메모(언제 어디서 만났는지 등)


@dataclass(frozen=True)
class Card:
    id: str
    owner_id: str
    fields: CardFields
    created_at: datetime
    updated_at: datetime
    version: int = 1  # 고칠 때마다 1씩 오른다. 동시에 고친 요청을 알아채는 데 쓴다


@dataclass(frozen=True)
class FieldError:
    field: str
    message: str


class CardValidationError(Exception):
    def __init__(self, errors: list[FieldError]):
        super().__init__("명함 내용이 올바르지 않습니다")
        self.errors = errors


class CardNotFound(Exception):
    """없는 명함이거나 다른 사용자의 명함. 둘을 구분해 알려 주지 않는다."""


class CardChangedConcurrently(Exception):
    """읽은 뒤 저장하기 전에 다른 요청이 같은 명함을 먼저 고쳤다."""


def normalize(fields: CardFields) -> CardFields:
    """앞뒤 공백을 지우고 빈 전화번호를 뺀다."""
    return CardFields(
        name=fields.name.strip(),
        company=fields.company.strip(),
        department=fields.department.strip(),
        title=fields.title.strip(),
        phones=tuple(p.strip() for p in fields.phones if p.strip()),
        email=fields.email.strip(),
        address=fields.address.strip(),
        website=fields.website.strip(),
        memo=fields.memo.strip(),
    )


def validate(fields: CardFields) -> list[FieldError]:
    """저장 전 검증. 정리(normalize)한 값을 넣는다. 문제가 없으면 빈 목록."""
    errors: list[FieldError] = []

    if not fields.name and not fields.company:
        errors.append(FieldError("name", "이름과 회사 중 하나는 있어야 합니다"))

    for name, limit in MAX_LENGTH.items():
        if len(getattr(fields, name)) > limit:
            errors.append(FieldError(name, f"{limit}자를 넘을 수 없습니다"))

    # NUL 문자는 데이터베이스에 저장할 수 없고 정상 입력에도 나오지 않는다
    for name in MAX_LENGTH:
        if "\x00" in getattr(fields, name):
            errors.append(FieldError(name, "쓸 수 없는 문자가 들어 있습니다"))

    if len(fields.phones) > MAX_PHONES:
        errors.append(FieldError("phones", f"전화번호는 {MAX_PHONES}개까지입니다"))
    for i, phone in enumerate(fields.phones):
        digits = sum(ch.isdigit() for ch in phone)
        if len(phone) > MAX_PHONE_LENGTH or not _PHONE_CHARS.match(phone) or not 7 <= digits <= 20:
            errors.append(FieldError(f"phones[{i}]", "전화번호 모양이 아닙니다"))

    if fields.email and not _EMAIL.match(fields.email):
        errors.append(FieldError("email", "이메일 모양이 아닙니다"))

    return errors


def checked(fields: CardFields) -> CardFields:
    """정리한 뒤 검증한다. 문제가 있으면 CardValidationError."""
    cleaned = normalize(fields)
    errors = validate(cleaned)
    if errors:
        raise CardValidationError(errors)
    return cleaned


class CardRepository(Protocol):
    def add(self, card: Card) -> None: ...
    def get(self, card_id: str) -> Card | None: ...
    def list_by_owner(self, owner_id: str) -> list[Card]: ...
    def update_if_version(self, card: Card, expected_version: int) -> bool:
        """저장된 명함이 있고 판 번호가 expected_version일 때만 덮어쓴다. 저장했으면 True."""
        ...
    def delete(self, card_id: str) -> None: ...


@dataclass(frozen=True)
class ProcessedRequest:
    """처리한 등록 요청. 같은 요청 고유 번호로 다시 오면 처음 돌려준 명함을 그대로 돌려준다."""

    fields: CardFields  # 요청 내용. 같은 번호로 다른 내용이 오면 거절하는 데 쓴다
    card: Card  # 처음 돌려준 명함


class IdempotencyConflict(Exception):
    """같은 요청 고유 번호로 내용이 다른 요청이 왔다."""


class ProcessedRequests(Protocol):
    def save_if_absent(self, owner_id: str, key: str, request: ProcessedRequest) -> ProcessedRequest | None:
        """처음 보는 번호면 저장하고 None. 이미 있으면 저장하지 않고 기존 기록을 돌려준다.
        확인과 저장을 한 번에 해야 동시에 온 같은 요청이 둘 다 통과하지 않는다."""
        ...
