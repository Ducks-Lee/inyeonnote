"""명함 PostgreSQL 저장소. 연결과 트랜잭션은 shared/db.py의 PostgresDatabase를 쓴다."""

from datetime import datetime
from typing import Any

from psycopg import Connection
from psycopg.types.json import Jsonb

from namecard_server.cards.domain import (
    Card,
    CardFields,
    CardRegistration,
    ForgottenRequest,
    MergeOutcome,
    MergePlan,
    MergeRecord,
    MergeRequest,
    MergeResult,
    MergeSide,
    MergeStatus,
    Note,
    NoteAddition,
    NoteAddResult,
    NoteDraft,
    NoteSource,
    OtherModuleRequest,
    ProcessedRequest,
    UndoOutcome,
    UndoRequest,
    UndoResult,
    UndoStatus,
    merge_undo_state,
    notes_after_merge,
    processed_card_ids,
    processed_note_ids,
)
from namecard_server.shared import processed_requests as processed_window
from namecard_server.shared.db import PostgresDatabase

_FIELD_NAMES = (
    "name",
    "company",
    "department",
    "title",
    "phones",
    "email",
    "address",
    "website",
)
_CARD_COLUMNS = "id, owner_id, " + ", ".join(_FIELD_NAMES) + ", created_at, updated_at, version"
_NOTE_COLUMNS = "id, card_id, owner_id, text, source, created_at, updated_at, version"
_MERGE_COLUMNS = (
    "id, owner_id, target_card_id, source_card_id, source_snapshot, target_before, target_version_after, "
    "moved_note_ids, past_info_note_id, created_at, undo_until, undone_at, moved_links"
)

# 명함과 메모를 한 문장으로 함께 읽는다. 한 문장이라 같은 시점의 내용을 읽는다
# (두 문장으로 나눠 읽으면 그 사이 끝난 합치기 때문에 합치기 전 명함과 합친 뒤 메모가 섞일 수 있다).
_JOINED_COLUMNS = (
    ", ".join(f"c.{c}" for c in _CARD_COLUMNS.split(", "))
    + ", "
    + ", ".join(f"n.{c} AS n_{c}" for c in _NOTE_COLUMNS.split(", "))
)
_JOINED_FROM = "FROM cards c LEFT JOIN card_notes n ON n.card_id = c.id AND n.owner_id = c.owner_id"

# 처리한 요청의 종류. 저장한 JSON을 어떤 모양으로 되살릴지 정한다
_KIND_REGISTER_CARD = "register_card"
_KIND_ADD_NOTE = "add_note"
_KIND_MERGE_CARDS = "merge_cards"
_KIND_UNDO_MERGE = "undo_merge"


def _card_from_row(row: dict[str, Any], notes: tuple[Note, ...] = ()) -> Card:
    fields = CardFields(
        **{name: row[name] for name in _FIELD_NAMES if name != "phones"},
        phones=tuple(row["phones"]),
    )
    return Card(
        id=row["id"],
        owner_id=str(row["owner_id"]),  # 표는 uuid, 명함 모듈은 사용자 번호를 글자로 다룬다
        fields=fields,
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        version=row["version"],
        notes=notes,
    )


def _note_from_row(row: dict[str, Any]) -> Note:
    return Note(**{**row, "owner_id": str(row["owner_id"]), "source": NoteSource(row["source"])})


def _cards_from_joined(rows: list[dict[str, Any]]) -> list[Card]:
    """명함 순서, 메모 순서로 정렬된 줄들을 명함 목록으로 묶는다."""
    cards: dict[str, dict[str, Any]] = {}
    notes: dict[str, list[Note]] = {}
    for row in rows:
        if row["id"] not in cards:
            cards[row["id"]] = row
            notes[row["id"]] = []
        if row["n_id"] is not None:
            notes[row["id"]].append(_note_from_row({c: row[f"n_{c}"] for c in _NOTE_COLUMNS.split(", ")}))
    return [_card_from_row(row, tuple(notes[card_id])) for card_id, row in cards.items()]


def _card_params(card: Card) -> dict[str, Any]:
    f = card.fields
    return {
        **{name: getattr(f, name) for name in _FIELD_NAMES if name != "phones"},
        "phones": list(f.phones),
        "id": card.id,
        "owner_id": card.owner_id,
        "created_at": card.created_at,
        "updated_at": card.updated_at,
        "version": card.version,
    }


def _note_params(note: Note) -> dict[str, Any]:
    return {
        "id": note.id,
        "card_id": note.card_id,
        "owner_id": note.owner_id,
        "text": note.text,
        "source": note.source.value,
        "created_at": note.created_at,
        "updated_at": note.updated_at,
        "version": note.version,
    }


def _insert_note(conn: Connection, note: Note) -> None:
    placeholders = ", ".join(f"%({c})s" for c in _NOTE_COLUMNS.split(", "))
    conn.execute(
        f"INSERT INTO card_notes ({_NOTE_COLUMNS}) VALUES ({placeholders})",
        _note_params(note),
    )


def _set_fields(conn: Connection, card_id: str, owner_id: str, fields: CardFields, now: datetime) -> None:
    """명함 칸을 덮어쓰고 판 번호를 1 올린다. 호출하는 쪽이 이미 명함 줄을 잠갔다."""
    sets = ", ".join(f"{name} = %({name})s" for name in _FIELD_NAMES)
    params = {name: getattr(fields, name) for name in _FIELD_NAMES if name != "phones"}
    conn.execute(
        f"UPDATE cards SET {sets}, updated_at = %(now)s, version = version + 1 "
        "WHERE id = %(id)s AND owner_id = %(owner_id)s",
        {
            **params,
            "phones": list(fields.phones),
            "now": now,
            "id": card_id,
            "owner_id": owner_id,
        },
    )


# --- 처리한 요청 기록과 합친 기록의 JSON 사본 ---


def _fields_to_json(fields: CardFields) -> dict[str, Any]:
    return {name: list(fields.phones) if name == "phones" else getattr(fields, name) for name in _FIELD_NAMES}


def _fields_from_json(data: dict[str, Any]) -> CardFields:
    return CardFields(**{**data, "phones": tuple(data["phones"])})


def _draft_to_json(draft: NoteDraft) -> dict[str, Any]:
    return {"text": draft.text, "source": draft.source.value}


def _draft_from_json(data: dict[str, Any]) -> NoteDraft:
    return NoteDraft(data["text"], NoteSource(data["source"]))


def _note_to_json(note: Note) -> dict[str, Any]:
    return {
        **_note_params(note),
        "created_at": note.created_at.isoformat(),
        "updated_at": note.updated_at.isoformat(),
    }


def _note_from_json(data: dict[str, Any]) -> Note:
    return Note(
        **{
            **data,
            "source": NoteSource(data["source"]),
            "created_at": datetime.fromisoformat(data["created_at"]),
            "updated_at": datetime.fromisoformat(data["updated_at"]),
        }
    )


def _card_to_json(card: Card) -> dict[str, Any]:
    return {
        "id": card.id,
        "owner_id": card.owner_id,
        "fields": _fields_to_json(card.fields),
        "created_at": card.created_at.isoformat(),
        "updated_at": card.updated_at.isoformat(),
        "version": card.version,
        "notes": [_note_to_json(n) for n in card.notes],
    }


def _card_from_json(data: dict[str, Any]) -> Card:
    return Card(
        id=data["id"],
        owner_id=data["owner_id"],
        fields=_fields_from_json(data["fields"]),
        created_at=datetime.fromisoformat(data["created_at"]),
        updated_at=datetime.fromisoformat(data["updated_at"]),
        version=data["version"],
        notes=tuple(_note_from_json(n) for n in data.get("notes", [])),
    )


def _merge_from_row(row: dict[str, Any]) -> MergeRecord:
    snapshot, before = row["source_snapshot"], row["target_before"]
    return MergeRecord(
        id=str(row["id"]),
        owner_id=str(row["owner_id"]),
        target_card_id=row["target_card_id"],
        source_card_id=row["source_card_id"],
        source_snapshot=_card_from_json(snapshot) if snapshot is not None else None,
        target_before=_fields_from_json(before) if before is not None else None,
        target_version_after=row["target_version_after"],
        moved_note_ids=tuple(row["moved_note_ids"]),
        past_info_note_id=row["past_info_note_id"],
        created_at=row["created_at"],
        undo_until=row["undo_until"],
        undone_at=row["undone_at"],
        moved_links=tuple(row["moved_links"] or ()),
    )


def _merge_request_to_json(req: MergeRequest) -> dict[str, Any]:
    return {
        "first_id": req.first_id,
        "first_version": req.first_version,
        "second_id": req.second_id,
        "second_version": req.second_version,
        "choices": [[name, side.value] for name, side in req.choices],
        "phones": list(req.phones) if req.phones is not None else None,
    }


def _merge_request_from_json(data: dict[str, Any]) -> MergeRequest:
    return MergeRequest(
        first_id=data["first_id"],
        first_version=data["first_version"],
        second_id=data["second_id"],
        second_version=data["second_version"],
        choices=tuple((name, MergeSide(side)) for name, side in data["choices"]),
        phones=tuple(data["phones"]) if data["phones"] is not None else None,
    )


def _processed_to_row(
    request: ProcessedRequest,
) -> tuple[str, dict[str, Any], dict[str, Any]]:
    req, res = request.request, request.response
    if isinstance(req, CardRegistration) and isinstance(res, Card):
        body = {
            "fields": _fields_to_json(req.fields),
            "notes": [_draft_to_json(d) for d in req.notes],
        }
        return _KIND_REGISTER_CARD, body, _card_to_json(res)
    if isinstance(req, NoteAddition) and isinstance(res, Note):
        return (
            _KIND_ADD_NOTE,
            {"card_id": req.card_id, "note": _draft_to_json(req.note)},
            _note_to_json(res),
        )
    if isinstance(req, MergeRequest) and isinstance(res, MergeResult):
        # 응답 사본에는 합친 명함과 기록 번호만 넣는다. 지운 명함의 내용은 넣지 않는다
        response = {
            "card": _card_to_json(res.card),
            "merge_id": res.merge_id,
            "undo_until": res.undo_until.isoformat(),
        }
        return _KIND_MERGE_CARDS, _merge_request_to_json(req), response
    if isinstance(req, UndoRequest) and isinstance(res, UndoResult):
        response = {
            "target": _card_to_json(res.target),
            "restored": _card_to_json(res.restored),
            "target_fields_restored": res.target_fields_restored,
        }
        return _KIND_UNDO_MERGE, {"merge_id": req.merge_id}, response
    raise TypeError(f"저장할 수 없는 요청 종류: {type(req).__name__}")


def _processed_from_row(row: dict[str, Any]) -> ProcessedRequest | ForgottenRequest:
    req, res = row["request"], row["response"]
    if req is None or res is None:
        return ForgottenRequest()
    if row["kind"] == _KIND_REGISTER_CARD:
        registration = CardRegistration(
            _fields_from_json(req["fields"]),
            tuple(_draft_from_json(d) for d in req.get("notes", [])),
        )
        return ProcessedRequest(registration, _card_from_json(res))
    if row["kind"] == _KIND_ADD_NOTE:
        return ProcessedRequest(
            NoteAddition(req["card_id"], _draft_from_json(req["note"])),
            _note_from_json(res),
        )
    if row["kind"] == _KIND_MERGE_CARDS:
        result = MergeResult(
            _card_from_json(res["card"]),
            res["merge_id"],
            datetime.fromisoformat(res["undo_until"]),
        )
        return ProcessedRequest(_merge_request_from_json(req), result)
    if row["kind"] == _KIND_UNDO_MERGE:
        result = UndoResult(
            _card_from_json(res["target"]),
            _card_from_json(res["restored"]),
            res["target_fields_restored"],
        )
        return ProcessedRequest(UndoRequest(req["merge_id"]), result)
    # 다른 모듈(예: 회의 기록)이 같은 번호로 남긴 기록. 명함 요청과 같을 수 없으므로 "다른 요청"(409)이 된다
    return ProcessedRequest(OtherModuleRequest(row["kind"]), None)


class PostgresCardRepository:
    def __init__(self, db: PostgresDatabase):
        self._db = db

    def add(self, card: Card) -> None:
        columns = _CARD_COLUMNS.split(", ")
        placeholders = ", ".join(f"%({c})s" for c in columns)
        with self._db.connection() as conn:
            conn.execute(
                f"INSERT INTO cards ({_CARD_COLUMNS}) VALUES ({placeholders})",
                _card_params(card),
            )
            for note in card.notes:
                _insert_note(conn, note)

    def get(self, card_id: str, *, owner_id: str) -> Card | None:
        with self._db.connection() as conn:
            rows = conn.execute(
                f"SELECT {_JOINED_COLUMNS} {_JOINED_FROM} WHERE c.id = %s AND c.owner_id = %s "
                "ORDER BY n.created_at, n.id",
                (card_id, owner_id),
            ).fetchall()
        cards = _cards_from_joined(rows)
        return cards[0] if cards else None

    def list_by_owner(self, owner_id: str) -> list[Card]:
        with self._db.connection() as conn:
            rows = conn.execute(
                f"SELECT {_JOINED_COLUMNS} {_JOINED_FROM} WHERE c.owner_id = %s "
                "ORDER BY c.created_at DESC, c.id, n.created_at, n.id",
                (owner_id,),
            ).fetchall()
        return _cards_from_joined(rows)

    def update_if_version(self, card: Card, expected_version: int) -> bool:
        # 판 번호 확인과 덮어쓰기를 한 문장으로 한다. 동시에 온 수정은 하나만 통과한다.
        sets = ", ".join(f"{name} = %({name})s" for name in _FIELD_NAMES)
        with self._db.connection() as conn:
            cur = conn.execute(
                f"UPDATE cards SET {sets}, updated_at = %(updated_at)s, version = %(version)s "
                "WHERE id = %(id)s AND owner_id = %(owner_id)s AND version = %(expected_version)s",
                {**_card_params(card), "expected_version": expected_version},
            )
            return cur.rowcount == 1

    def delete(self, card_id: str, *, owner_id: str) -> None:
        # 메모와 그 명함을 남긴 쪽으로 삼은 합친 기록은 외래 키의 ON DELETE CASCADE로 함께 지워진다.
        # 주인 조건은 서비스의 확인과 겹치는 이중 방어다.
        with self._db.connection() as conn:
            conn.execute("DELETE FROM cards WHERE id = %s AND owner_id = %s", (card_id, owner_id))

    def add_note_if_room(self, note: Note, max_notes: int) -> NoteAddResult:
        with self._db.connection() as conn:
            # 명함 줄을 잠가 같은 명함에 동시에 온 메모 추가를 한 줄로 세운다. 그래야 개수 상한을 넘지 않는다.
            locked = conn.execute(
                "SELECT 1 FROM cards WHERE id = %s AND owner_id = %s FOR UPDATE",
                (note.card_id, note.owner_id),
            ).fetchone()
            if locked is None:
                return NoteAddResult.CARD_MISSING
            count = conn.execute(
                "SELECT count(*) AS n FROM card_notes WHERE card_id = %s",
                (note.card_id,),
            ).fetchone()
            if count["n"] >= max_notes:
                return NoteAddResult.FULL
            _insert_note(conn, note)
            return NoteAddResult.ADDED

    def get_note(self, note_id: str, *, owner_id: str) -> Note | None:
        with self._db.connection() as conn:
            row = conn.execute(
                f"SELECT {_NOTE_COLUMNS} FROM card_notes WHERE id = %s AND owner_id = %s",
                (note_id, owner_id),
            ).fetchone()
        return _note_from_row(row) if row else None

    def update_note_if_version(self, note: Note, expected_version: int) -> bool:
        # 명함 번호도 조건에 넣는다. 읽은 뒤 합치기가 메모를 다른 명함으로 옮겼으면 고치지 않는다
        with self._db.connection() as conn:
            cur = conn.execute(
                "UPDATE card_notes SET text = %(text)s, updated_at = %(updated_at)s, version = %(version)s "
                "WHERE id = %(id)s AND owner_id = %(owner_id)s AND card_id = %(card_id)s "
                "AND version = %(expected_version)s",
                {**_note_params(note), "expected_version": expected_version},
            )
            return cur.rowcount == 1

    def delete_note(self, note_id: str, *, owner_id: str, card_id: str) -> bool:
        with self._db.connection() as conn:
            cur = conn.execute(
                "DELETE FROM card_notes WHERE id = %s AND owner_id = %s AND card_id = %s",
                (note_id, owner_id, card_id),
            )
            return cur.rowcount == 1

    # --- 합치기 ---

    def lock_cards(self, owner_id: str, card_ids: tuple[str, ...]) -> set[str]:
        locked: set[str] = set()
        with self._db.connection() as conn:
            for card_id in sorted(set(card_ids)):  # 번호 순서로 하나씩: merge_if_current와 같은 순서
                row = conn.execute(
                    "SELECT 1 FROM cards WHERE id = %s AND owner_id = %s FOR UPDATE", (card_id, owner_id)
                ).fetchone()
                if row is not None:
                    locked.add(card_id)
        return locked

    def hold_cards(self, owner_id: str, card_ids: tuple[str, ...]) -> set[str]:
        held: set[str] = set()
        with self._db.connection() as conn:
            for card_id in sorted(set(card_ids)):  # lock_cards와 같은 번호 순서
                row = conn.execute(
                    "SELECT 1 FROM cards WHERE id = %s AND owner_id = %s FOR KEY SHARE", (card_id, owner_id)
                ).fetchone()
                if row is not None:
                    held.add(card_id)
        return held

    def merge_if_current(self, plan: MergePlan, max_notes: int) -> MergeOutcome:
        with self._db.connection() as conn:
            # 두 명함을 번호 순서로 하나씩 잠근다. 두 요청이 같은 두 장을 반대 방향으로 합쳐도 서로 기다리다 멈추지 않는다
            locked: dict[str, dict[str, Any]] = {}
            for card_id in sorted((plan.target_id, plan.source_id)):
                row = conn.execute(
                    f"SELECT {_CARD_COLUMNS} FROM cards WHERE id = %s AND owner_id = %s FOR UPDATE",
                    (card_id, plan.owner_id),
                ).fetchone()
                if row is None:
                    return MergeOutcome(MergeStatus.CARD_MISSING)
                locked[card_id] = row
            target, source = locked[plan.target_id], locked[plan.source_id]
            if target["version"] != plan.target_version or source["version"] != plan.source_version:
                return MergeOutcome(MergeStatus.CARD_CHANGED)
            counts = {
                r["card_id"]: r["n"]
                for r in conn.execute(
                    "SELECT card_id, count(*) AS n FROM card_notes WHERE owner_id = %s AND card_id = ANY(%s) "
                    "GROUP BY card_id",
                    (plan.owner_id, [plan.target_id, plan.source_id]),
                ).fetchall()
            }
            if notes_after_merge(counts.get(plan.target_id, 0), counts.get(plan.source_id, 0), plan) > max_notes:
                return MergeOutcome(MergeStatus.TOO_MANY_NOTES)

            _set_fields(conn, plan.target_id, plan.owner_id, plan.fields, plan.now)
            # 옮기는 메모의 판 번호를 올려, 예전 화면에서 보낸 메모 수정이 409를 받게 한다
            moved = conn.execute(
                "UPDATE card_notes SET card_id = %s, version = version + 1 "
                "WHERE owner_id = %s AND card_id = %s RETURNING id",
                (plan.target_id, plan.owner_id, plan.source_id),
            ).fetchall()
            if plan.past_info_note is not None:
                _insert_note(conn, plan.past_info_note)
            source_card = _card_from_row(source)
            record = MergeRecord(
                id=plan.merge_id,
                owner_id=plan.owner_id,
                target_card_id=plan.target_id,
                source_card_id=plan.source_id,
                source_snapshot=source_card,
                target_before=_card_from_row(target).fields,
                target_version_after=target["version"] + 1,
                moved_note_ids=tuple(sorted(r["id"] for r in moved)),
                past_info_note_id=plan.past_info_note.id if plan.past_info_note else None,
                created_at=plan.now,
                undo_until=plan.undo_until,
                moved_links=plan.moved_links,
            )
            conn.execute(
                f"INSERT INTO card_merges ({_MERGE_COLUMNS}) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NULL, %s)",
                (
                    record.id,
                    record.owner_id,
                    record.target_card_id,
                    record.source_card_id,
                    Jsonb(_card_to_json(source_card)),
                    Jsonb(_fields_to_json(record.target_before)),
                    record.target_version_after,
                    list(record.moved_note_ids),
                    record.past_info_note_id,
                    record.created_at,
                    record.undo_until,
                    Jsonb(list(record.moved_links)),
                ),
            )
            # 지운 명함을 남긴 쪽으로 삼았던 예전 합친 기록은 연쇄로 지워진다(그 합치기는 되돌릴 수 없게 된다)
            conn.execute(
                "DELETE FROM cards WHERE id = %s AND owner_id = %s",
                (plan.source_id, plan.owner_id),
            )
            return MergeOutcome(MergeStatus.MERGED, record)

    def undo_merge_if_allowed(self, owner_id: str, merge_id: str, now: datetime) -> UndoOutcome:
        # now는 쓰지 않는다. 기한은 잠근 뒤 데이터베이스의 실제 시각(clock_timestamp())으로 판정한다
        with self._db.connection() as conn:
            found = conn.execute(
                "SELECT target_card_id FROM card_merges WHERE id = %s AND owner_id = %s",
                (merge_id, owner_id),
            ).fetchone()
            if found is None:
                return UndoOutcome(UndoStatus.MISSING)
            # 잠금 순서: 명함 먼저, 합친 기록 나중(명함 삭제도 명함을 먼저 잠그고 기록을 연쇄로 지운다)
            target = conn.execute(
                f"SELECT {_CARD_COLUMNS} FROM cards WHERE id = %s AND owner_id = %s FOR UPDATE",
                (found["target_card_id"], owner_id),
            ).fetchone()
            row = conn.execute(
                f"SELECT {_MERGE_COLUMNS} FROM card_merges WHERE id = %s AND owner_id = %s FOR UPDATE",
                (merge_id, owner_id),
            ).fetchone()
            if target is None or row is None or row["target_card_id"] != target["id"]:
                return UndoOutcome(UndoStatus.MISSING)
            record = _merge_from_row(row)
            db_now = conn.execute("SELECT clock_timestamp() AS now").fetchone()["now"]
            blocked = merge_undo_state(record, db_now)
            if blocked is not None:
                return UndoOutcome(blocked)
            snapshot = record.source_snapshot
            if snapshot is None:
                return UndoOutcome(UndoStatus.ALREADY_UNDONE)
            # 판 번호를 사본보다 1 크게: 합치기 전에 열어 둔 수정 화면이 409를 받게 한다
            revived = Card(
                id=snapshot.id,
                owner_id=owner_id,
                fields=snapshot.fields,
                created_at=snapshot.created_at,
                updated_at=db_now,
                version=snapshot.version + 1,
            )
            columns = _CARD_COLUMNS.split(", ")
            placeholders = ", ".join(f"%({c})s" for c in columns)
            inserted = conn.execute(
                f"INSERT INTO cards ({_CARD_COLUMNS}) VALUES ({placeholders}) ON CONFLICT (id) DO NOTHING RETURNING 1",
                _card_params(revived),
            ).fetchone()
            if inserted is None:
                return UndoOutcome(UndoStatus.ID_TAKEN)
            # 옮긴 메모 중 아직 남긴 명함에 붙어 있는 것만 돌려보낸다. 그사이 지운 메모는 되살리지 않는다
            conn.execute(
                "UPDATE card_notes SET card_id = %s, version = version + 1 "
                "WHERE owner_id = %s AND card_id = %s AND id = ANY(%s)",
                (snapshot.id, owner_id, target["id"], list(record.moved_note_ids)),
            )
            restored = target["version"] == record.target_version_after and record.target_before is not None
            if restored:
                _set_fields(conn, target["id"], owner_id, record.target_before, db_now)
            if record.past_info_note_id:
                # 고친 적 없는(판 번호 1) 예전 정보 메모만 지운다
                conn.execute(
                    "DELETE FROM card_notes WHERE id = %s AND owner_id = %s AND card_id = %s AND version = 1",
                    (record.past_info_note_id, owner_id, target["id"]),
                )
            conn.execute(
                "UPDATE card_merges SET undone_at = %s, source_snapshot = NULL, target_before = NULL WHERE id = %s",
                (db_now, merge_id),
            )
            return UndoOutcome(UndoStatus.UNDONE, target["id"], snapshot.id, restored, record.moved_links)

    def undoable_merges(self, owner_id: str, target_card_id: str, now: datetime) -> list[MergeRecord]:
        with self._db.connection() as conn:
            rows = conn.execute(
                f"SELECT {_MERGE_COLUMNS} FROM card_merges WHERE owner_id = %s AND target_card_id = %s "
                "AND undone_at IS NULL AND undo_until >= %s ORDER BY created_at DESC, id DESC",
                (owner_id, target_card_id, now),
            ).fetchall()
        return [_merge_from_row(r) for r in rows]

    def delete_expired_merges(self, now: datetime) -> int:
        with self._db.connection() as conn:
            return conn.execute("DELETE FROM card_merges WHERE undo_until < %s", (now,)).rowcount

    def lock_owner_cards(self, owner_id: str) -> None:
        with self._db.connection() as conn:
            conn.execute("SELECT 1 FROM cards WHERE owner_id = %s ORDER BY id FOR UPDATE", (owner_id,))

    def erase_owner(self, owner_id: str) -> None:
        # 메모, 합친 기록, 명함 순서로 지운다(외래 키 연쇄 삭제로도 지워지지만 무엇을 지우는지 드러나게 적는다)
        with self._db.connection() as conn:
            conn.execute("DELETE FROM card_notes WHERE owner_id = %s", (owner_id,))
            conn.execute("DELETE FROM card_merges WHERE owner_id = %s", (owner_id,))
            conn.execute("DELETE FROM cards WHERE owner_id = %s", (owner_id,))


class PostgresProcessedRequests:
    """처리한 요청 기록의 저장과 되살리기. 사본 비우기와 오래된 기록 정리는 공통 모듈의 창구를 부른다."""

    def __init__(self, db: PostgresDatabase):
        self._db = db

    def find(self, owner_id: str, key: str) -> ProcessedRequest | ForgottenRequest | None:
        with self._db.connection() as conn:
            row = conn.execute(
                "SELECT kind, request, response FROM processed_requests WHERE owner_id = %s AND idempotency_key = %s",
                (owner_id, key),
            ).fetchone()
        return _processed_from_row(row) if row else None

    def save_if_absent(
        self, owner_id: str, key: str, request: ProcessedRequest
    ) -> ProcessedRequest | ForgottenRequest | None:
        kind, body, response = _processed_to_row(request)
        # 넣으려다 "이미 있음"이 됐는데 다시 읽기 전에 정리 작업이 그 기록을 지웠으면 비어 있다. 그때는 다시 넣는다
        for _ in range(3):
            with self._db.connection() as conn:
                # 같은 번호를 동시에 넣으면 나중 쪽은 앞쪽 트랜잭션이 끝날 때까지 기다린 뒤 "이미 있음"이 된다
                inserted = conn.execute(
                    "INSERT INTO processed_requests (owner_id, idempotency_key, kind, request, response, card_ids, note_ids) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING RETURNING 1",
                    (
                        owner_id,
                        key,
                        kind,
                        Jsonb(body),
                        Jsonb(response),
                        list(processed_card_ids(request)),
                        list(processed_note_ids(request)),
                    ),
                ).fetchone()
                if inserted:
                    return None
                row = conn.execute(
                    "SELECT kind, request, response FROM processed_requests WHERE owner_id = %s AND idempotency_key = %s",
                    (owner_id, key),
                ).fetchone()
            if row is not None:
                return _processed_from_row(row)
        raise RuntimeError("처리한 요청 기록을 넣지도 읽지도 못했습니다")

    def forget_card(self, owner_id: str, card_id: str) -> None:
        with self._db.connection() as conn:
            processed_window.forget_by_card(conn, owner_id, card_id)

    def forget_note(self, owner_id: str, note_id: str) -> None:
        with self._db.connection() as conn:
            processed_window.forget_by_note(conn, owner_id, note_id)

    def delete_older_than(self, cutoff: datetime) -> int:
        with self._db.connection() as conn:
            return processed_window.delete_older_than(conn, cutoff)

    def erase_owner(self, owner_id: str) -> None:
        with self._db.connection() as conn:
            processed_window.delete_by_owner(conn, owner_id)
