"""명함 모델, 저장 전 검증 규칙, 저장소 인터페이스."""

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any, Protocol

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
    MERGED = "merged"  # 명함을 합칠 때 고르지 않은 예전 값을 남긴 "예전 정보" 메모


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

    errors.extend(phone_errors(fields.phones))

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


class CardLinks(Protocol):
    """다른 모듈이 명함에 붙여 둔 연결(예: 회의 참석자)을 다루는 창구. 명함 모듈은 이 약속만 알고 상대 모듈은 모른다.
    조립(main.py)에서 상대 모듈이 이 약속을 구현한 객체를 넘긴다. 모두 명함 모듈의 트랜잭션 안에서 불린다."""

    def move_card_links(self, owner_id: str, source_card_id: str, target_card_id: str) -> list[dict[str, Any]]:
        """합칠 때: 지울 명함의 연결을 남길 명함으로 옮긴다. 되돌릴 때 쓸 기록(JSON으로 저장할 수 있는 값)을 돌려준다."""
        ...

    def move_card_links_back(
        self, owner_id: str, source_card_id: str, target_card_id: str, moved: list[dict[str, Any]]
    ) -> None:
        """되돌릴 때(또는 합치기가 끝내 거절됐을 때): move_card_links가 옮긴 연결을 되살린 명함으로 돌려보낸다."""
        ...

    def forget_card_links(self, owner_id: str, card_id: str) -> None:
        """명함을 지울 때: 그 명함의 연결을 지운다."""
        ...

    def forget_owner_links(self, owner_id: str) -> None:
        """계정을 지울 때: 그 사용자가 그 모듈에 남긴 기록을 모두 지운다(예: 회의와 참석자 줄, 회의 저장 기록).
        명함 모듈이 그 사용자의 명함을 모두 잠근 뒤, 명함을 지우기 전에 부른다."""
        ...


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
        """저장된 메모의 주인이 note.owner_id이고, 아직 note.card_id 명함에 붙어 있고, 판 번호가 expected_version일 때만
        덮어쓴다. 저장했으면 True. 명함 번호를 함께 보는 이유: 그사이 합치기가 메모를 다른 명함으로 옮겼을 수 있다."""
        ...

    def delete_note(self, note_id: str, *, owner_id: str, card_id: str) -> bool:
        """주인이 owner_id이고 card_id 명함에 붙은 메모를 지운다. 지웠으면 True."""
        ...

    def lock_cards(self, owner_id: str, card_ids: tuple[str, ...]) -> set[str]:
        """명함들을 번호 순서로 잠근다(트랜잭션이 끝날 때까지). 실제로 있는(잠근) 명함 번호를 돌려준다.
        메모리 저장소는 잠글 것이 없어 있는 명함 번호만 돌려준다.
        합치기에서 다른 모듈의 연결을 옮기기 전에 불러, 잠금 순서를 "명함 먼저"로 맞춘다."""
        ...

    def hold_cards(self, owner_id: str, card_ids: tuple[str, ...]) -> set[str]:
        """다른 모듈이 명함을 가리키는 줄을 바꾸기 전에 그 명함들을 번호 순서로 가볍게 잠근다(지우기·합치기만 막는다).
        실제로 있는 명함 번호를 돌려준다. 메모리 저장소는 있는 명함 번호만 돌려준다."""
        ...

    # --- 합치기 ---
    def merge_if_current(self, plan: "MergePlan", max_notes: int) -> "MergeOutcome":
        """두 명함을 번호 순서로 잠근 뒤 plan대로 합친다. 확인 순서: 둘 다 있고 주인의 명함인지 → 판 번호 →
        합친 뒤 메모 개수. 통과하면 남긴 명함 칸 바꾸기, 메모 옮기기(판 번호 +1), 예전 정보 메모, 합친 기록,
        지운 명함 삭제를 한 번에 한다. 호출하는 쪽이 트랜잭션으로 감싼다."""
        ...

    def undo_merge_if_allowed(self, owner_id: str, merge_id: str, now: datetime) -> "UndoOutcome":
        """남긴 명함을 먼저 잠그고 합친 기록을 잠근 뒤 되돌린다. 기한은 잠근 뒤의 시각으로 판정한다.
        PostgreSQL은 now 대신 데이터베이스의 실제 시각(clock_timestamp())을 쓴다."""
        ...

    def undoable_merges(self, owner_id: str, target_card_id: str, now: datetime) -> list["MergeRecord"]:
        """남긴 명함의 아직 되돌릴 수 있는 합친 기록(최근 것부터)."""
        ...

    def delete_expired_merges(self, now: datetime) -> int:
        """되돌리기 기한이 지난 합친 기록을 지운다. 지운 개수."""
        ...

    def lock_owner_cards(self, owner_id: str) -> None:
        """계정 삭제용. 그 사용자의 명함을 모두 번호 순서로 잠근다(다른 작업과 같은 잠금 순서: 명함 → 회의 → 참석자)."""
        ...

    def erase_owner(self, owner_id: str) -> None:
        """계정 삭제용. 그 사용자의 명함, 메모, 합친 기록을 모두 지운다. 계정 삭제 트랜잭션 안에서 부른다."""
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

    request: "CardRegistration | NoteAddition | MergeRequest | UndoRequest | OtherModuleRequest"
    response: "Card | Note | MergeResult | UndoResult | None"


@dataclass(frozen=True)
class OtherModuleRequest:
    """같은 요청 고유 번호로 다른 모듈(예: 회의 기록)이 먼저 남긴 처리 기록. 명함 요청과 같을 수 없어 409가 된다.
    처리한 요청 표는 여러 모듈이 같이 쓰고, 기본 키에 요청 종류가 없다."""

    kind: str


@dataclass(frozen=True)
class ForgottenRequest:
    """결과(명함이나 메모)를 그사이 지워서 요청·응답 사본을 비운 처리 기록. 번호만 남는다.
    같은 번호로 다시 오면 사본을 돌려주지 않고 "이미 지운 결과"(ResultGone)로 답한다."""


# 처리한 요청 기록을 두는 기간. 앱이 응답을 못 받아 다시 보내는 것은 보통 몇 분 안이다
PROCESSED_REQUEST_TTL = timedelta(hours=24)


def processed_card_ids(record: ProcessedRequest) -> tuple[str, ...]:
    """이 기록의 응답 사본에 내용이 담긴 명함 번호. 그 명함을 지우면 기록의 사본을 비운다."""
    res = record.response
    if isinstance(res, Card):
        return (res.id,)
    if isinstance(res, Note):
        return (res.card_id,)
    if isinstance(res, MergeResult):
        return (res.card.id,)
    if isinstance(res, UndoResult):
        return (res.target.id, res.restored.id)
    return ()


def processed_note_ids(record: ProcessedRequest) -> tuple[str, ...]:
    """이 기록의 응답 사본에 내용이 담긴 메모 번호. 그 메모를 지우면 기록의 사본을 비운다."""
    res = record.response
    if isinstance(res, Note):
        return (res.id,)
    if isinstance(res, Card):
        return tuple(n.id for n in res.notes)
    if isinstance(res, MergeResult):
        return tuple(n.id for n in res.card.notes)
    if isinstance(res, UndoResult):
        return tuple(n.id for n in (*res.target.notes, *res.restored.notes))
    return ()


class IdempotencyConflict(Exception):
    """같은 요청 고유 번호로 내용이 다른 요청이 왔다."""


class ResultGone(Exception):
    """같은 요청 고유 번호로 처리했던 결과를 그사이 지웠다. 410."""


class ProcessedRequests(Protocol):
    def find(self, owner_id: str, key: str) -> ProcessedRequest | ForgottenRequest | None: ...
    def save_if_absent(
        self, owner_id: str, key: str, request: ProcessedRequest
    ) -> ProcessedRequest | ForgottenRequest | None:
        """처음 보는 번호면 저장하고 None. 이미 있으면 저장하지 않고 기존 기록을 돌려준다.
        확인과 저장을 한 번에 해야 동시에 온 같은 요청이 둘 다 통과하지 않는다."""
        ...

    def forget_card(self, owner_id: str, card_id: str) -> None:
        """card_id 명함의 내용이 담긴 기록들의 사본을 비운다(번호는 남긴다). 명함을 지우는 트랜잭션 안에서 부른다."""
        ...

    def forget_note(self, owner_id: str, note_id: str) -> None:
        """note_id 메모의 내용이 담긴 기록들(그 메모를 추가한 기록, 처음 메모로 넣어 등록한 기록 등)의 사본을 비운다.
        메모를 지우는 트랜잭션 안에서 부른다."""
        ...

    def delete_older_than(self, cutoff: datetime) -> int:
        """cutoff보다 먼저 만든 기록을 지운다. 지운 개수."""
        ...

    def erase_owner(self, owner_id: str) -> None:
        """계정 삭제용. 그 사용자의 처리한 요청 기록을 모두 지운다(번호까지)."""
        ...


# --- 같은 사람 명함 합치기 ---
#
# 합치는 방식: 먼저 저장한 명함(예전 명함)을 남기고, 나중에 저장한 명함의 메모를 옮긴 뒤 지운다.
# 칸 값은 칸마다 어느 명함의 값을 쓸지 고른다. 고르지 않은 값은 "예전 정보" 메모로 남긴다.
# 지운 명함의 사본은 되돌리기 기한(MERGE_UNDO_DAYS)까지만 둔다.

MERGE_UNDO_DAYS = 30
MAX_MERGE_CANDIDATES = 5

# 칸 이름과 "예전 정보" 메모에 적을 이름. 전화번호는 따로 다룬다
_MERGE_TEXT_FIELDS = {
    "name": "이름",
    "company": "회사",
    "department": "부서",
    "title": "직함",
    "email": "이메일",
    "address": "주소",
    "website": "홈페이지",
}
MERGE_TEXT_FIELDS = tuple(_MERGE_TEXT_FIELDS)

# 여러 사람이 함께 쓰는 이메일의 @ 앞부분. 이것만 같으면 후보로 보이지 않는다(추천용 어림 규칙)
SHARED_EMAIL_LOCAL_PARTS = frozenset({"info", "contact", "sales", "support", "help", "admin", "office"})


class MergeSide(StrEnum):
    """칸 값을 어느 명함에서 가져올지. 요청에서 앞에 적은 명함(first)과 뒤에 적은 명함(second)."""

    FIRST = "first"
    SECOND = "second"


@dataclass(frozen=True)
class MergeRequest:
    """합치기 요청 내용(정리한 값). 처리한 요청 기록에도 이 모양으로 남긴다.

    choices: (칸 이름, 어느 명함) 목록. 적지 않은 칸은 나중에 저장한 명함의 값(비어 있으면 먼저 저장한 명함의 값).
    phones: 남길 전화번호. None이면 두 명함의 번호를 합쳐 중복을 뺀다(10개를 넘으면 골라야 한다).
    """

    first_id: str
    first_version: int
    second_id: str
    second_version: int
    choices: tuple[tuple[str, MergeSide], ...] = ()
    phones: tuple[str, ...] | None = None


@dataclass(frozen=True)
class UndoRequest:
    merge_id: str


@dataclass(frozen=True)
class MergePlan:
    """잠그기 전에 읽은 두 명함으로 만든 합치기 계획. 저장소는 잠근 뒤 판 번호가 그대로일 때만 계획을 쓴다.
    판 번호가 같으면 칸 값도 같으므로(칸을 고치면 판 번호가 오른다) 계획의 칸 값을 그대로 써도 된다."""

    merge_id: str
    owner_id: str
    target_id: str  # 남길 명함(먼저 저장한 명함)
    target_version: int
    source_id: str  # 지울 명함
    source_version: int
    fields: CardFields  # 합친 칸 값(검사를 마친 값)
    past_info_note: Note | None  # 고르지 않은 예전 값. 남길 명함에 붙인다
    now: datetime
    undo_until: datetime
    # 다른 모듈의 연결(지금은 회의 참석자)을 옮긴 기록. 합친 기록에 남겨 되돌릴 때 쓴다
    moved_links: tuple[dict[str, Any], ...] = ()


@dataclass(frozen=True)
class MergeRecord:
    """합친 기록. source_snapshot과 target_before는 되돌리면 비운다. 기한이 지나면 기록째 지운다."""

    id: str
    owner_id: str
    target_card_id: str
    source_card_id: str
    source_snapshot: Card | None  # 지운 명함(메모 없이)
    target_before: CardFields | None
    target_version_after: int
    moved_note_ids: tuple[str, ...]
    past_info_note_id: str | None
    created_at: datetime
    undo_until: datetime
    undone_at: datetime | None = None
    moved_links: tuple[dict[str, Any], ...] = ()  # 다른 모듈의 연결을 옮긴 기록(CardLinks가 만든 값)


class MergeStatus(StrEnum):
    MERGED = "merged"
    CARD_MISSING = "card_missing"  # 한쪽이 없거나 남의 명함(그사이 지워지거나 합쳐진 경우 포함)
    CARD_CHANGED = "card_changed"  # 판 번호가 다름
    TOO_MANY_NOTES = "too_many_notes"


@dataclass(frozen=True)
class MergeOutcome:
    status: MergeStatus
    record: MergeRecord | None = None


@dataclass(frozen=True)
class MergeResult:
    """합치기 결과. 처리한 요청 기록의 응답 사본에도 이 모양으로 남긴다. 지운 명함의 내용은 넣지 않는다."""

    card: Card  # 합친 명함(메모 포함)
    merge_id: str
    undo_until: datetime


class UndoStatus(StrEnum):
    UNDONE = "undone"
    MISSING = "missing"  # 기록이 없거나 남의 기록(남긴 명함을 지워 기록도 지워진 경우 포함)
    ALREADY_UNDONE = "already_undone"
    EXPIRED = "expired"
    ID_TAKEN = "id_taken"  # 되살릴 번호의 명함이 이미 있음(정상적으로는 생기지 않는다)


@dataclass(frozen=True)
class UndoOutcome:
    status: UndoStatus
    target_card_id: str | None = None
    source_card_id: str | None = None
    target_fields_restored: bool = False
    moved_links: tuple[dict[str, Any], ...] = ()  # 되살린 명함으로 돌려보낼 다른 모듈의 연결


@dataclass(frozen=True)
class UndoResult:
    target: Card  # 남겼던 명함(메모 포함)
    restored: Card  # 되살린 명함(메모 포함)
    target_fields_restored: bool  # 합친 뒤 남긴 명함을 고친 적이 없어 칸을 합치기 전 값으로 되돌렸는지


class MergeNotAllowed(Exception):
    """합칠 수 없는 요청(예: 같은 명함끼리). 422."""

    def __init__(self, field: str, message: str):
        super().__init__(message)
        self.field = field
        self.message = message


class MergeNotFound(Exception):
    """없는 합친 기록이거나 남의 기록."""


class MergeNotUndoable(Exception):
    """이미 되돌렸거나 기한이 지났다. 409. reason: already_undone 또는 expired."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def merge_target_first(a: Card, b: Card) -> tuple[Card, Card]:
    """(남길 명함, 지울 명함). 먼저 저장한 명함을 남긴다. 저장 시각이 같으면 번호가 작은 쪽."""
    return (a, b) if (a.created_at, a.id) <= (b.created_at, b.id) else (b, a)


def phone_errors(phones: tuple[str, ...]) -> list[FieldError]:
    """전화번호 목록 검사(개수, 길이, 쓸 수 있는 글자, 숫자 개수). 명함 등록과 합칠 때 고른 번호에 함께 쓴다."""
    errors: list[FieldError] = []
    if len(phones) > MAX_PHONES:
        errors.append(FieldError("phones", f"전화번호는 {MAX_PHONES}개까지입니다"))
    for i, phone in enumerate(phones):
        digits = sum(ch.isdigit() for ch in phone)
        if len(phone) > MAX_PHONE_LENGTH or not _PHONE_CHARS.match(phone) or not 7 <= digits <= 20:
            errors.append(FieldError(f"phones[{i}]", "전화번호 모양이 아닙니다"))
    return errors


def phone_key(phone: str) -> str:
    """비교용 전화번호: 숫자만 남기고, +82로 시작하면 앞의 82를 0으로 바꾼다(+82 10 → 010)."""
    digits = "".join(ch for ch in phone if ch.isdigit())
    if phone.strip().startswith("+82") and digits.startswith("82"):
        digits = "0" + digits[2:].lstrip("0")
    return digits


def _is_mobile(key: str) -> bool:
    return key.startswith(("010", "011", "016", "017", "018", "019")) and len(key) in (
        10,
        11,
    )


def _union_phones(newer: tuple[str, ...], older: tuple[str, ...]) -> tuple[str, ...]:
    """두 명함의 번호를 합쳐 같은 번호(비교용 모양 기준)를 뺀다. 나중에 저장한 명함의 번호가 앞."""
    seen: set[str] = set()
    out: list[str] = []
    for phone in (*newer, *older):
        key = phone_key(phone)
        if key not in seen:
            seen.add(key)
            out.append(phone)
    return tuple(out)


def plan_merge(
    first: Card,
    second: Card,
    request: MergeRequest,
    *,
    merge_id: str,
    past_info_note_id: str,
    now: datetime,
) -> MergePlan:
    """칸 선택으로 합친 칸 값과 "예전 정보" 메모를 만든다. first, second는 request의 두 명함(같은 주인, 서로 다름).
    합친 칸 값은 명함 등록과 같은 검사를 한다(문제가 있으면 CardValidationError)."""
    target, source = merge_target_first(first, second)
    newer, older = source, target  # 지울 명함이 나중에 저장한 명함
    by_side = {MergeSide.FIRST: first, MergeSide.SECOND: second}
    chosen = dict(request.choices)

    values: dict[str, str] = {}
    past: list[str] = []
    for name, label in _MERGE_TEXT_FIELDS.items():
        if name in chosen:
            pick = by_side[chosen[name]]
            other = second if pick is first else first
        else:
            pick, other = (newer, older) if getattr(newer.fields, name).strip() else (older, newer)
        value = getattr(pick.fields, name).strip()
        left = getattr(other.fields, name).strip()
        values[name] = value
        if left and left != value:
            past.append(f"{label}: {left}")

    union = _union_phones(newer.fields.phones, older.fields.phones)
    if request.phones is None:
        if len([p for p in union if p.strip()]) > MAX_PHONES:
            raise CardValidationError(
                [
                    FieldError(
                        "phones",
                        f"두 명함의 전화번호가 {MAX_PHONES}개를 넘습니다. 남길 번호를 골라 주세요",
                    )
                ]
            )
        phones = union
    else:
        # 비교용 모양(숫자만)으로 맞추기 전에 보낸 값 자체를 검사한다. 예: NUL 문자가 섞인 값
        selection_errors = phone_errors(tuple(p.strip() for p in request.phones))
        if selection_errors:
            raise CardValidationError(selection_errors)
        by_key = {phone_key(p): p for p in union}
        if any(phone_key(p) not in by_key for p in request.phones):
            raise CardValidationError([FieldError("phones", "두 명함에 없는 전화번호는 고를 수 없습니다")])
        picked = list(dict.fromkeys(phone_key(p) for p in request.phones))
        phones = tuple(by_key[k] for k in picked)
        dropped = [p for p in union if phone_key(p) not in picked]
        if dropped:
            past.append("전화번호: " + ", ".join(dropped))

    fields = checked(CardFields(**values, phones=phones))
    note = None
    if past:
        # 칸 길이 상한을 모두 더해도 2000자를 넘지 않는다. 혹시 넘으면 자른다
        text = f"예전 정보 ({now:%Y-%m-%d} 명함을 합칠 때 고르지 않은 값)\n" + "\n".join(past)
        note = Note(
            id=past_info_note_id,
            card_id=target.id,
            owner_id=target.owner_id,
            text=text[:MAX_NOTE_LENGTH],
            source=NoteSource.MERGED,
            created_at=now,
            updated_at=now,
        )
    expected = {
        request.first_id: request.first_version,
        request.second_id: request.second_version,
    }
    return MergePlan(
        merge_id=merge_id,
        owner_id=target.owner_id,
        target_id=target.id,
        target_version=expected[target.id],
        source_id=source.id,
        source_version=expected[source.id],
        fields=fields,
        past_info_note=note,
        now=now,
        undo_until=now + timedelta(days=MERGE_UNDO_DAYS),
    )


def merge_undo_state(record: MergeRecord, now: datetime) -> UndoStatus | None:
    """되돌릴 수 없는 이유. 되돌릴 수 있으면 None."""
    if record.undone_at is not None:
        return UndoStatus.ALREADY_UNDONE
    if now > record.undo_until:
        return UndoStatus.EXPIRED
    return None


def notes_after_merge(target_notes: int, source_notes: int, plan: MergePlan) -> int:
    """합친 뒤 남긴 명함의 메모 개수(예전 정보 메모 포함)."""
    return target_notes + source_notes + (1 if plan.past_info_note is not None else 0)


# --- 합치기 후보 찾기 ---


class CandidateStrength(StrEnum):
    STRONG = "strong"
    MEDIUM = "medium"


@dataclass(frozen=True)
class MergeCandidate:
    card: Card
    strength: CandidateStrength
    reasons: tuple[str, ...]


def _squash(text: str) -> str:
    return "".join(text.split())


def _personal_email(email: str) -> str | None:
    email = email.strip().lower()
    if "@" not in email:
        return None
    if email.split("@", 1)[0] in SHARED_EMAIL_LOCAL_PARTS:
        return None
    return email


def find_merge_candidates(card: Card, others: list[Card]) -> list[MergeCandidate]:
    """card와 같은 사람으로 보이는 명함들. 강한 기준(휴대폰 번호, 개인 이메일)부터, 같은 강도에서는 최근에 고친
    명함부터 최대 MAX_MERGE_CANDIDATES장. 자동으로 합치지 않고 후보만 보인다. 같은 주인의 명함만 본다."""
    mobiles = {k for k in (phone_key(p) for p in card.fields.phones) if _is_mobile(k)}
    email = _personal_email(card.fields.email)
    name, company = _squash(card.fields.name), _squash(card.fields.company)

    found: list[MergeCandidate] = []
    for other in others:
        if other.id == card.id or other.owner_id != card.owner_id:
            continue
        reasons: list[str] = []
        strong = False
        if mobiles & {phone_key(p) for p in other.fields.phones}:
            reasons.append("휴대폰 번호가 같아요")
            strong = True
            other_name = _squash(other.fields.name)
            if name and other_name and name != other_name:
                reasons.append("이름은 달라요")
        if email and email == _personal_email(other.fields.email):
            reasons.append("이메일이 같아요")
            strong = True
        if name and company and name == _squash(other.fields.name) and company == _squash(other.fields.company):
            reasons.append("이름과 회사가 같아요")
        if reasons:
            strength = CandidateStrength.STRONG if strong else CandidateStrength.MEDIUM
            found.append(MergeCandidate(other, strength, tuple(reasons)))
    found.sort(key=lambda c: (c.card.updated_at, c.card.id), reverse=True)
    found.sort(key=lambda c: c.strength != CandidateStrength.STRONG)  # 안정 정렬: 강한 후보가 앞
    return found[:MAX_MERGE_CANDIDATES]


# --- 명함 촬영 인식 ---
#
# 사진을 유료 AI 모델로 읽어 칸별 값과 펜 글씨를 돌려준다. 결과는 명함으로 저장하지 않는다.
# 사용자가 확인·수정 화면에서 고친 뒤 명함 등록(펜 글씨는 handwriting 메모)으로 저장한다.

MAX_SCAN_IMAGE_BYTES = 4 * 1024 * 1024  # 올려 보낼 수 있는 사진 크기 상한. 앱은 줄여서 보내므로 보통 0.3MB 안팎
SCAN_MEDIA_TYPES = ("image/jpeg", "image/png", "image/webp")
# 같은 사진을 다시 보내면 이 시간 안에서는 저장해 둔 결과를 돌려주고 AI를 다시 부르지 않는다(요금이 두 번 나가지 않게).
# 결과에 개인 정보가 들어 있으므로 짧게 둔다. 응답이 끊겨 다시 보내는 경우를 덮으면 충분하다.
SCAN_REUSE_WINDOW = timedelta(hours=1)
# 처리 중 기록이 이보다 오래되면 서버가 도중에 멈춘 것으로 보고 실패로 바꾼다
SCAN_STALE_AFTER = timedelta(minutes=2)
MAX_SCAN_TEXT = 2000  # 펜 글씨·기타 글자의 길이 상한(메모 하나의 상한과 같다)


class ScanStatus(StrEnum):
    PENDING = "pending"  # 처리 중
    DONE = "done"  # 성공
    FAILED = "failed"  # 연결 실패, 형식에 맞지 않는 응답 등
    REFUSED = "refused"  # 모델이 응답을 거절
    TRUNCATED = "truncated"  # 응답 길이 상한에 걸림


@dataclass(frozen=True)
class ScanReading:
    """사진에서 읽은 내용. fields는 명함 칸, handwriting은 펜 글씨, other는 칸에 넣지 못한 인쇄 글자(팩스 등)."""

    fields: CardFields
    handwriting: str = ""
    other: str = ""


@dataclass(frozen=True)
class TokenUsage:
    """AI 호출 한 번의 토큰 수. 캐시 쓰기·읽기는 일반 입력과 따로 센다(값이 다르다)."""

    input_tokens: int = 0
    output_tokens: int = 0
    cache_write_tokens: int = 0
    cache_read_tokens: int = 0


@dataclass(frozen=True)
class ModelPrice:
    """모델의 백만 토큰당 값(달러). 캐시 쓰기·읽기는 입력 값에 곱하는 배수."""

    input_per_mtok: float
    output_per_mtok: float
    cache_write_multiplier: float = 1.25
    cache_read_multiplier: float = 0.1


def cost_micro_usd(usage: TokenUsage, price: ModelPrice) -> int:
    """호출 한 번의 비용(마이크로달러). 토큰 하나가 1마이크로달러보다 싸므로 합친 뒤 올림한다."""
    micro = (
        usage.input_tokens * price.input_per_mtok
        + usage.cache_write_tokens * price.input_per_mtok * price.cache_write_multiplier
        + usage.cache_read_tokens * price.input_per_mtok * price.cache_read_multiplier
        + usage.output_tokens * price.output_per_mtok
    )
    whole = int(micro)
    return whole if micro == whole else whole + 1


@dataclass(frozen=True)
class RecognitionOutcome:
    """인식기 한 번의 결과.

    비용 정산 규칙:
    - usage가 있으면 실제 사용 토큰으로 정산한다.
    - usage가 없고 may_be_billed가 True면 요금이 났는지 모른다(연결이 끊김, 응답 시간 초과 등). 최대 비용으로 정산한다.
    - usage가 없고 may_be_billed가 False면 요금이 나지 않았다(AI 서비스가 실패 응답을 보냄). 0으로 정산한다.
    refund_count가 True면 사용자 탓이 아닌 실패라 사용자 한도 1회를 돌려준다(운영 예산 정산과는 따로).
    """

    status: ScanStatus
    reading: ScanReading | None = None
    usage: TokenUsage | None = None
    error_code: str | None = None
    may_be_billed: bool = True
    refund_count: bool = False


class Recognizer(Protocol):
    """명함 사진을 읽는 AI. 인프라(infra/claude.py)가 구현한다."""

    model: str
    price: ModelPrice

    def max_cost_micro_usd(self) -> int:
        """한 번 부를 때 나올 수 있는 최대 비용. 운영 예산을 미리 잡는 데 쓴다."""
        ...

    def prepare(self, image: bytes, media_type: str) -> tuple[bytes, str]:
        """AI에 보낼 모양으로 사진을 줄인다(요금은 넓이에 비례). 읽을 수 없는 사진이면 ScanImageInvalid.

        한도와 예산을 잡기 전에 부른다. 망가진 사진 때문에 한도가 줄지 않게 하기 위해서다.
        """
        ...

    def recognize(self, image: bytes, media_type: str) -> RecognitionOutcome:
        """prepare를 거친 사진을 읽는다. 예외를 내지 않고 결과(실패 포함)를 돌려준다."""
        ...


@dataclass(frozen=True)
class ScanRecord:
    """촬영 인식 한 번의 기록(card_scans). 실패해도 남긴다. 사진 원본은 두지 않는다."""

    id: str
    owner_id: str
    image_sha256: str
    model: str
    created_at: datetime
    status: ScanStatus = ScanStatus.PENDING
    usage: TokenUsage | None = None
    cost_micro_usd: int | None = None
    error_code: str | None = None
    reading: ScanReading | None = None  # 같은 사진을 다시 보냈을 때 돌려줄 결과. 재사용 기간이 지나면 비운다
    finished_at: datetime | None = None


@dataclass(frozen=True)
class ScanResult:
    scan_id: str
    reading: ScanReading
    reused: bool  # True면 같은 사진의 이전 결과를 돌려줬다(이번에는 요금과 한도를 쓰지 않음)


class ScanUnavailable(Exception):
    """인식 기능을 쓸 수 없다(API 키 설정이 없음)."""


class ScanImageInvalid(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code  # image_too_large, unsupported_image, empty_image
        self.message = message


class ScanInProgress(Exception):
    """같은 사진의 인식이 아직 처리 중이다. 잠시 뒤 같은 사진을 다시 보내면 결과를 받는다."""


class ScanFailed(Exception):
    def __init__(self, status: ScanStatus, error_code: str | None = None):
        super().__init__(status.value)
        self.status = status
        self.error_code = error_code


class ScanRepository(Protocol):
    def find_reusable(self, owner_id: str, image_sha256: str, since: datetime) -> ScanRecord | None:
        """since 뒤에 성공한 같은 사진의 기록(결과가 남아 있는 것) 중 가장 최근 것."""
        ...

    def start(self, record: ScanRecord, stale_before: datetime) -> bool:
        """처리 중 기록을 넣는다. 같은 사진이 이미 처리 중이면 넣지 않고 False.

        stale_before보다 먼저 시작한 처리 중 기록은 서버가 멈춘 것으로 보고 실패로 바꾼 뒤 넣는다.
        """
        ...

    def finish(self, record: ScanRecord) -> None:
        """처리 결과(상태, 토큰, 비용, 결과, 끝난 시각)를 저장한다."""
        ...

    def forget_readings(self, before: datetime) -> int:
        """before보다 먼저 만든 기록의 결과를 비운다. 비운 개수. 정리 작업이 부른다(아직 부르는 곳 없음)."""
        ...

    def erase_owner(self, owner_id: str) -> None:
        """계정 삭제용. 그 사용자의 인식 기록(토큰 수, 비용 포함)을 모두 지운다."""
        ...


def check_scan_image(image: bytes, media_type: str) -> None:
    """올려 보낸 사진의 크기와 종류를 본다. 문제가 있으면 ScanImageInvalid."""
    if not image:
        raise ScanImageInvalid("empty_image", "사진이 비어 있습니다")
    if len(image) > MAX_SCAN_IMAGE_BYTES:
        raise ScanImageInvalid("image_too_large", f"사진이 너무 큽니다({MAX_SCAN_IMAGE_BYTES // (1024 * 1024)}MB까지)")
    if media_type not in SCAN_MEDIA_TYPES:
        raise ScanImageInvalid("unsupported_image", "JPEG, PNG, WebP 사진만 보낼 수 있습니다")


_PHONE_LABEL = re.compile(r"^[^0-9+]+")  # "M. 010…", "Tel 02…" 같은 앞 글자
_PHONE_DOTS = re.compile(r"[.·]")
# 앞부분의 번호만: "031-023-4567 (내선 210)"에서 "031-023-4567"
_PHONE_HEAD = re.compile(r"\+?[0-9][0-9\-() ]*[0-9]")


def _clean_text(value: object, limit: int) -> str:
    text = value.replace("\x00", "").strip() if isinstance(value, str) else ""
    return text[:limit]


def _clean_phone(raw: str) -> tuple[str, bool]:
    """앞 글자를 떼고 점을 하이픈으로 바꾼 뒤 앞부분의 번호만 남긴다. 뒤에 남은 글자(내선 등)가 있었으면 True."""
    phone = _PHONE_DOTS.sub("-", _PHONE_LABEL.sub("", raw.strip()))
    head = _PHONE_HEAD.match(phone)
    if head is None:
        return phone.strip(), False
    rest = phone[head.end():].strip(" ()")
    return head.group().strip(), bool(rest)


def clean_reading(raw: dict) -> ScanReading:
    """AI가 돌려준 값을 명함 칸 규칙에 맞게 다듬는다. 모델 출력은 믿지 않고 모양을 다시 본다.

    - 칸마다 앞뒤 공백을 지우고 길이 상한에서 자른다.
    - 전화번호는 앞의 "M.", "Tel" 같은 글자를 떼고 점을 하이픈으로 바꾼다. 뒤에 붙은 "(내선 210)" 같은 글자는 떼고,
      원래 글자 전체를 기타 글자에도 남긴다. 그래도 모양이 아니면 기타 글자로만 옮긴다.
      같은 번호는 한 번만 넣고 10개까지만 넣는다(나머지도 기타 글자로).
    - 이메일 모양이 아니면 이메일 칸을 비우고 기타 글자로 옮긴다.
    """
    other_lines: list[str] = []
    phones: list[str] = []
    seen: set[str] = set()
    raw_phones = raw.get("phones")
    for item in raw_phones if isinstance(raw_phones, list) else []:
        if not isinstance(item, str) or not item.replace("\x00", "").strip():
            continue
        item = item.replace("\x00", "").strip()
        phone, had_extra = _clean_phone(item)
        if phone_errors((phone,)) or len(phones) >= MAX_PHONES:
            other_lines.append(item[:MAX_PHONE_LENGTH * 2])
            continue
        if had_extra:
            other_lines.append(item[:MAX_PHONE_LENGTH * 2])
        key = phone_key(phone)
        if key not in seen:
            seen.add(key)
            phones.append(phone)

    email = _clean_text(raw.get("email"), MAX_LENGTH["email"])
    if email and not _EMAIL.match(email):
        other_lines.append(email)
        email = ""

    fields = CardFields(
        name=_clean_text(raw.get("name"), MAX_LENGTH["name"]),
        company=_clean_text(raw.get("company"), MAX_LENGTH["company"]),
        department=_clean_text(raw.get("department"), MAX_LENGTH["department"]),
        title=_clean_text(raw.get("title"), MAX_LENGTH["title"]),
        phones=tuple(phones),
        email=email,
        address=_clean_text(raw.get("address"), MAX_LENGTH["address"]),
        website=_clean_text(raw.get("website"), MAX_LENGTH["website"]),
    )
    other = "\n".join(line for line in [_clean_text(raw.get("other"), MAX_SCAN_TEXT), *other_lines] if line)
    return ScanReading(fields, _clean_text(raw.get("handwriting"), MAX_SCAN_TEXT), other[:MAX_SCAN_TEXT])


# --- 명함 사진 ---
# 명함 하나에 사진 한 장(얼굴이나 로고). 교환으로 받은 명함에는 상대가 공개해 둔 사진의 복사본이 들어가고,
# 사용자가 직접 고른 사진도 붙일 수 있다. 사진은 명함 칸이 아니라 따로 저장해, 사진을 바꿔도 명함 판 번호는 오르지 않는다.

CARD_PHOTO_EDGE = 512  # 저장하는 사진의 한 변(정사각형)
MAX_CARD_PHOTO_UPLOAD_BYTES = 1024 * 1024  # 올릴 수 있는 크기
MAX_CARD_PHOTO_PIXELS = 25_000_000  # 이보다 픽셀이 많은 그림은 풀기 전에 거절한다(압축 폭탄 방지)
CARD_PHOTO_TYPES = ("image/jpeg", "image/png", "image/webp")  # 받는 종류(실제 내용으로 확인한다)
CARD_PHOTO_LINK_TAG = "card_photo"  # 합친 기록의 옮긴 연결 중 사진을 가리키는 이름


class CardPhotoRejected(Exception):
    """사진이 너무 크거나, JPEG·PNG·WebP가 아니거나, 읽을 수 없다. code: photo_too_large / unsupported_photo."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class CardPhotoNotFound(Exception):
    """명함에 사진이 없다. 404."""


@dataclass(frozen=True)
class CardPhoto:
    """명함 사진 한 장.

    source_user_id: 교환으로 받은 복사본이면 보낸 사람의 사용자 번호. 사용자가 직접 붙인 사진이면 None.
    보낸 사람이 사진을 지우거나 바꾸거나 비공개로 돌리거나 계정을 지우면, 그 사람에게서 받은 복사본을 모두 지운다."""

    card_id: str
    owner_id: str
    photo_id: str  # 사진을 붙일 때마다 바뀌는 번호. 앱이 캐시 열쇠로 쓴다
    jpeg: bytes
    source_user_id: str | None = None


class CardPhotoProcessor(Protocol):
    """올린 사진을 저장할 모양으로 바꾸는 부품(인프라)."""

    def normalize(self, data: bytes) -> bytes:
        """크기(MAX_CARD_PHOTO_UPLOAD_BYTES)와 실제 종류(JPEG·PNG·WebP)를 확인하고, 방향을 세워 가운데 정사각형
        CARD_PHOTO_EDGE 이하 JPEG로 다시 만든다. 위치 같은 메타데이터는 모두 빠진다. 맞지 않으면 CardPhotoRejected."""
        ...


class CardPhotoStore(Protocol):
    """명함 사진 저장소. 사진 줄은 명함 번호로 찾고, 명함이 있는 동안만 보인다.

    합치기로 지운 명함의 사진은 되돌리기 기한까지 남아 있다가(되돌리면 그대로 다시 보인다) purge_orphans가 지운다."""

    def photo_ids(self, owner_id: str) -> dict[str, str]:
        """주인의 (지금 있는) 명함 번호 → 사진 번호."""
        ...

    def get(self, owner_id: str, card_id: str) -> CardPhoto | None:
        """주인의 지금 있는 명함의 사진. 없으면 None."""
        ...

    def live_photo_id(self, owner_id: str, card_id: str) -> str | None:
        """주인의 지금 있는 명함의 사진 번호(그림은 읽지 않는다). 없으면 None."""
        ...

    def put(self, photo: CardPhoto) -> None:
        """명함 사진을 넣거나 바꾼다(명함 하나에 한 장)."""
        ...

    def delete(self, owner_id: str, card_id: str) -> None: ...

    def move(self, owner_id: str, from_card_id: str, to_card_id: str, photo_id: str) -> bool:
        """from 명함의 사진이 photo_id이고 to 명함에 사진이 없을 때만 사진을 to 명함으로 옮긴다. 옮겼으면 True.
        명함이 지금 있는지는 보지 않는다(합치기 안에서 지울 명함의 사진을 옮길 때 쓴다)."""
        ...

    def photo_id_of(self, owner_id: str, card_id: str) -> str | None:
        """명함이 지금 있는지와 상관없이 그 명함 번호에 붙은 사진 번호."""
        ...

    def forget_from(self, source_user_id: str) -> int:
        """그 사람에게서 교환으로 받은 사진 복사본을 (모든 주인에게서) 지운다. 지운 개수."""
        ...

    def erase_owner(self, owner_id: str) -> None:
        """계정 삭제용. 그 사용자의 명함 사진을 모두 지운다."""
        ...

    def purge_orphans(self) -> int:
        """명함도 없고 그 명함을 되살릴 합친 기록도 없는 사진을 지운다. 지운 개수."""
        ...
