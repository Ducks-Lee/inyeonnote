"""명함 PostgreSQL 저장소. 연결과 트랜잭션은 shared/db.py의 PostgresDatabase를 쓴다."""

from collections import defaultdict
from datetime import datetime
from typing import Any

from psycopg import Connection
from psycopg.types.json import Jsonb

from namecard_server.cards.domain import (
    Card,
    CardFields,
    CardRegistration,
    Note,
    NoteAddition,
    NoteAddResult,
    NoteDraft,
    NoteSource,
    ProcessedRequest,
)
from namecard_server.shared.db import PostgresDatabase

_FIELD_NAMES = ("name", "company", "department", "title", "phones", "email", "address", "website")
_CARD_COLUMNS = "id, owner_id, " + ", ".join(_FIELD_NAMES) + ", created_at, updated_at, version"
_NOTE_COLUMNS = "id, card_id, owner_id, text, source, created_at, updated_at, version"

# 처리한 요청의 종류. 저장한 JSON을 어떤 모양으로 되살릴지 정한다
_KIND_REGISTER_CARD = "register_card"
_KIND_ADD_NOTE = "add_note"


def _card_from_row(row: dict[str, Any], notes: tuple[Note, ...] = ()) -> Card:
    fields = CardFields(**{name: row[name] for name in _FIELD_NAMES if name != "phones"}, phones=tuple(row["phones"]))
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
    conn.execute(f"INSERT INTO card_notes ({_NOTE_COLUMNS}) VALUES ({placeholders})", _note_params(note))


# --- 처리한 요청 기록의 JSON 사본 ---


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


def _processed_to_row(request: ProcessedRequest) -> tuple[str, dict[str, Any], dict[str, Any]]:
    req, res = request.request, request.response
    if isinstance(req, CardRegistration) and isinstance(res, Card):
        body = {"fields": _fields_to_json(req.fields), "notes": [_draft_to_json(d) for d in req.notes]}
        return _KIND_REGISTER_CARD, body, _card_to_json(res)
    if isinstance(req, NoteAddition) and isinstance(res, Note):
        return _KIND_ADD_NOTE, {"card_id": req.card_id, "note": _draft_to_json(req.note)}, _note_to_json(res)
    raise TypeError(f"저장할 수 없는 요청 종류: {type(req).__name__}")


def _processed_from_row(row: dict[str, Any]) -> ProcessedRequest:
    req, res = row["request"], row["response"]
    if row["kind"] == _KIND_REGISTER_CARD:
        registration = CardRegistration(
            _fields_from_json(req["fields"]), tuple(_draft_from_json(d) for d in req.get("notes", []))
        )
        return ProcessedRequest(registration, _card_from_json(res))
    if row["kind"] == _KIND_ADD_NOTE:
        return ProcessedRequest(NoteAddition(req["card_id"], _draft_from_json(req["note"])), _note_from_json(res))
    raise ValueError(f"알 수 없는 요청 종류: {row['kind']}")


class PostgresCardRepository:
    def __init__(self, db: PostgresDatabase):
        self._db = db

    def add(self, card: Card) -> None:
        columns = _CARD_COLUMNS.split(", ")
        placeholders = ", ".join(f"%({c})s" for c in columns)
        with self._db.connection() as conn:
            conn.execute(f"INSERT INTO cards ({_CARD_COLUMNS}) VALUES ({placeholders})", _card_params(card))
            for note in card.notes:
                _insert_note(conn, note)

    def get(self, card_id: str, *, owner_id: str) -> Card | None:
        with self._db.connection() as conn:
            row = conn.execute(
                f"SELECT {_CARD_COLUMNS} FROM cards WHERE id = %s AND owner_id = %s", (card_id, owner_id)
            ).fetchone()
            if row is None:
                return None
            notes = conn.execute(
                f"SELECT {_NOTE_COLUMNS} FROM card_notes WHERE card_id = %s AND owner_id = %s ORDER BY created_at, id",
                (card_id, owner_id),
            ).fetchall()
        return _card_from_row(row, tuple(_note_from_row(n) for n in notes))

    def list_by_owner(self, owner_id: str) -> list[Card]:
        with self._db.connection() as conn:
            rows = conn.execute(
                f"SELECT {_CARD_COLUMNS} FROM cards WHERE owner_id = %s ORDER BY created_at DESC, id",
                (owner_id,),
            ).fetchall()
            note_rows = conn.execute(
                f"SELECT {_NOTE_COLUMNS} FROM card_notes WHERE owner_id = %s ORDER BY created_at, id", (owner_id,)
            ).fetchall()
        notes: dict[str, list[Note]] = defaultdict(list)
        for n in note_rows:
            notes[n["card_id"]].append(_note_from_row(n))
        return [_card_from_row(r, tuple(notes[r["id"]])) for r in rows]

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
        # 메모는 외래 키의 ON DELETE CASCADE로 함께 지워진다. 주인 조건은 서비스의 확인과 겹치는 이중 방어다.
        with self._db.connection() as conn:
            conn.execute("DELETE FROM cards WHERE id = %s AND owner_id = %s", (card_id, owner_id))

    def add_note_if_room(self, note: Note, max_notes: int) -> NoteAddResult:
        with self._db.connection() as conn:
            # 명함 줄을 잠가 같은 명함에 동시에 온 메모 추가를 한 줄로 세운다. 그래야 개수 상한을 넘지 않는다.
            locked = conn.execute(
                "SELECT 1 FROM cards WHERE id = %s AND owner_id = %s FOR UPDATE", (note.card_id, note.owner_id)
            ).fetchone()
            if locked is None:
                return NoteAddResult.CARD_MISSING
            count = conn.execute("SELECT count(*) AS n FROM card_notes WHERE card_id = %s", (note.card_id,)).fetchone()
            if count["n"] >= max_notes:
                return NoteAddResult.FULL
            _insert_note(conn, note)
            return NoteAddResult.ADDED

    def get_note(self, note_id: str, *, owner_id: str) -> Note | None:
        with self._db.connection() as conn:
            row = conn.execute(
                f"SELECT {_NOTE_COLUMNS} FROM card_notes WHERE id = %s AND owner_id = %s", (note_id, owner_id)
            ).fetchone()
        return _note_from_row(row) if row else None

    def update_note_if_version(self, note: Note, expected_version: int) -> bool:
        with self._db.connection() as conn:
            cur = conn.execute(
                "UPDATE card_notes SET text = %(text)s, updated_at = %(updated_at)s, version = %(version)s "
                "WHERE id = %(id)s AND owner_id = %(owner_id)s AND version = %(expected_version)s",
                {**_note_params(note), "expected_version": expected_version},
            )
            return cur.rowcount == 1

    def delete_note(self, note_id: str, *, owner_id: str) -> None:
        with self._db.connection() as conn:
            conn.execute("DELETE FROM card_notes WHERE id = %s AND owner_id = %s", (note_id, owner_id))


class PostgresProcessedRequests:
    def __init__(self, db: PostgresDatabase):
        self._db = db

    def find(self, owner_id: str, key: str) -> ProcessedRequest | None:
        with self._db.connection() as conn:
            row = conn.execute(
                "SELECT kind, request, response FROM processed_requests WHERE owner_id = %s AND idempotency_key = %s",
                (owner_id, key),
            ).fetchone()
        return _processed_from_row(row) if row else None

    def save_if_absent(self, owner_id: str, key: str, request: ProcessedRequest) -> ProcessedRequest | None:
        kind, body, response = _processed_to_row(request)
        with self._db.connection() as conn:
            # 같은 번호를 동시에 넣으면 나중 쪽은 앞쪽 트랜잭션이 끝날 때까지 기다린 뒤 "이미 있음"이 된다
            inserted = conn.execute(
                "INSERT INTO processed_requests (owner_id, idempotency_key, kind, request, response) "
                "VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING RETURNING 1",
                (owner_id, key, kind, Jsonb(body), Jsonb(response)),
            ).fetchone()
            if inserted:
                return None
            row = conn.execute(
                "SELECT kind, request, response FROM processed_requests WHERE owner_id = %s AND idempotency_key = %s",
                (owner_id, key),
            ).fetchone()
        return _processed_from_row(row)
