"""명함 모델, 저장 전 검증 규칙, 저장소 인터페이스."""

import re
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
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
}
MAX_PHONES = 10
MAX_PHONE_LENGTH = 30
MAX_NOTE_LENGTH = 2000  # 메모 하나의 글자 수 상한
MAX_NOTES = 50  # 명함 하나에 붙일 수 있는 메모 개수 상한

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


class NoteSource(StrEnum):
    """메모가 어디서 왔는지."""

    HANDWRITING = "handwriting"  # 명함에 펜으로 적은 글씨(촬영 인식으로 읽음)
    TYPED = "typed"  # 사용자가 직접 입력


@dataclass(frozen=True)
class NoteDraft:
    """새로 붙일 메모의 내용."""

    text: str
    source: NoteSource = NoteSource.TYPED


@dataclass(frozen=True)
class Note:
    """명함에 붙은 메모 하나. 메모는 자기 판 번호를 따로 가진다.

    메모를 추가하거나 고쳐도 명함의 판 번호는 오르지 않는다. 명함 항목 수정과 메모 작성이 서로 충돌하지 않게 하기 위해서다.
    메모는 개인 기록이므로 명함을 교환으로 내보낼 때 함께 보내지 않는다.
    """

    id: str
    card_id: str
    owner_id: str
    text: str
    source: NoteSource
    created_at: datetime
    updated_at: datetime
    version: int = 1


@dataclass(frozen=True)
class Card:
    id: str
    owner_id: str
    fields: CardFields
    created_at: datetime
    updated_at: datetime
    version: int = 1  # 명함 항목을 고칠 때마다 1씩 오른다. 동시에 고친 요청을 알아채는 데 쓴다
    notes: tuple[Note, ...] = ()  # 만든 순서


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


class NoteNotFound(Exception):
    """없는 메모이거나 다른 명함·다른 사용자의 메모."""


class NoteChangedConcurrently(Exception):
    """읽은 뒤 저장하기 전에 다른 요청이 같은 메모를 먼저 고쳤다."""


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


def _note_text_errors(text: str, field: str) -> list[FieldError]:
    if not text:
        return [FieldError(field, "메모 내용이 비어 있습니다")]
    errors = []
    if len(text) > MAX_NOTE_LENGTH:
        errors.append(FieldError(field, f"{MAX_NOTE_LENGTH}자를 넘을 수 없습니다"))
    if "\x00" in text:
        errors.append(FieldError(field, "쓸 수 없는 문자가 들어 있습니다"))
    return errors


def checked_note_text(text: str, field: str = "text") -> str:
    """메모 내용 하나를 정리하고 검증한다. 문제가 있으면 CardValidationError."""
    cleaned = text.strip()
    errors = _note_text_errors(cleaned, field)
    if errors:
        raise CardValidationError(errors)
    return cleaned


def checked_note_drafts(drafts: tuple[NoteDraft, ...]) -> tuple[NoteDraft, ...]:
    """명함 등록과 함께 오는 메모들을 정리하고 검증한다. 오류 칸 이름은 notes[0] 형태."""
    cleaned = tuple(NoteDraft(d.text.strip(), d.source) for d in drafts)
    errors: list[FieldError] = []
    if len(cleaned) > MAX_NOTES:
        errors.append(FieldError("notes", f"메모는 {MAX_NOTES}개까지입니다"))
    for i, draft in enumerate(cleaned):
        errors += _note_text_errors(draft.text, f"notes[{i}]")
    if errors:
        raise CardValidationError(errors)
    return cleaned


def too_many_notes() -> CardValidationError:
    return CardValidationError([FieldError("notes", f"메모는 {MAX_NOTES}개까지입니다")])


class NoteAddResult(StrEnum):
    ADDED = "added"
    FULL = "full"  # 메모 개수 상한에 닿음
    CARD_MISSING = "card_missing"  # 그사이 명함이 지워짐


class CardRepository(Protocol):
    """명함과 그 메모들의 저장소. 메모는 명함에 딸린 것이라 같은 저장소가 다룬다."""

    def add(self, card: Card) -> None:
        """명함과 card.notes를 함께 저장한다."""
        ...
    def get(self, card_id: str, *, owner_id: str) -> Card | None:
        """주인이 owner_id인 명함을 메모까지 채워 돌려준다. 남의 명함이면 None."""
        ...
    def list_by_owner(self, owner_id: str) -> list[Card]: ...
    def update_if_version(self, card: Card, expected_version: int) -> bool:
        """저장된 명함의 주인이 card.owner_id이고 판 번호가 expected_version일 때만 명함 항목을 덮어쓴다.
        메모는 건드리지 않는다. 저장했으면 True."""
        ...
    def delete(self, card_id: str, *, owner_id: str) -> None:
        """주인이 owner_id인 명함과 그 메모를 함께 지운다. 남의 명함이면 아무것도 하지 않는다."""
        ...
    def add_note_if_room(self, note: Note, max_notes: int) -> NoteAddResult:
        """명함이 있고 메모가 max_notes개 미만일 때만 붙인다. 개수 확인과 저장을 한 번에 해야 동시에 온 추가가 상한을 넘지 않는다."""
        ...
    def get_note(self, note_id: str, *, owner_id: str) -> Note | None:
        """주인이 owner_id인 메모. 남의 메모면 None."""
        ...
    def update_note_if_version(self, note: Note, expected_version: int) -> bool:
        """저장된 메모의 주인이 note.owner_id이고 판 번호가 expected_version일 때만 덮어쓴다. 저장했으면 True."""
        ...
    def delete_note(self, note_id: str, *, owner_id: str) -> None:
        """주인이 owner_id인 메모를 지운다. 남의 메모면 아무것도 하지 않는다."""
        ...


@dataclass(frozen=True)
class CardRegistration:
    """명함 등록 요청 내용(정리한 값)."""

    fields: CardFields
    notes: tuple[NoteDraft, ...] = ()


@dataclass(frozen=True)
class NoteAddition:
    """메모 추가 요청 내용(정리한 값)."""

    card_id: str
    note: NoteDraft


@dataclass(frozen=True)
class ProcessedRequest:
    """처리한 요청. 같은 요청 고유 번호로 다시 오면 처음 돌려준 결과를 그대로 돌려준다.

    request: 요청 내용. 같은 번호로 다른 내용(다른 종류 포함)이 오면 거절하는 데 쓴다.
    response: 처음 돌려준 결과. 명함 등록이면 Card, 메모 추가면 Note.
    """

    request: CardRegistration | NoteAddition
    response: Card | Note


class IdempotencyConflict(Exception):
    """같은 요청 고유 번호로 내용이 다른 요청이 왔다."""


class ProcessedRequests(Protocol):
    def find(self, owner_id: str, key: str) -> ProcessedRequest | None: ...
    def save_if_absent(self, owner_id: str, key: str, request: ProcessedRequest) -> ProcessedRequest | None:
        """처음 보는 번호면 저장하고 None. 이미 있으면 저장하지 않고 기존 기록을 돌려준다.
        확인과 저장을 한 번에 해야 동시에 온 같은 요청이 둘 다 통과하지 않는다."""
        ...
