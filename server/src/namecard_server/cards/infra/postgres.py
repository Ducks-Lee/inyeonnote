"""명함 PostgreSQL 저장소. 연결과 트랜잭션은 shared/db.py의 PostgresDatabase를 쓴다."""

from datetime import datetime
from typing import Any

from psycopg.types.json import Jsonb

from namecard_server.cards.domain import Card, CardFields, ProcessedRequest
from namecard_server.shared.db import PostgresDatabase

_FIELD_NAMES = ("name", "company", "department", "title", "phones", "email", "address", "website", "memo")
_CARD_COLUMNS = "id, owner_id, " + ", ".join(_FIELD_NAMES) + ", created_at, updated_at, version"


def _card_from_row(row: dict[str, Any]) -> Card:
    fields = CardFields(**{name: row[name] for name in _FIELD_NAMES if name != "phones"}, phones=tuple(row["phones"]))
    return Card(
        id=row["id"],
        owner_id=row["owner_id"],
        fields=fields,
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        version=row["version"],
    )


def _fields_to_json(fields: CardFields) -> dict[str, Any]:
    return {name: list(fields.phones) if name == "phones" else getattr(fields, name) for name in _FIELD_NAMES}


def _fields_from_json(data: dict[str, Any]) -> CardFields:
    return CardFields(**{**data, "phones": tuple(data["phones"])})


def _card_to_json(card: Card) -> dict[str, Any]:
    return {
        "id": card.id,
        "owner_id": card.owner_id,
        "fields": _fields_to_json(card.fields),
        "created_at": card.created_at.isoformat(),
        "updated_at": card.updated_at.isoformat(),
        "version": card.version,
    }


def _card_from_json(data: dict[str, Any]) -> Card:
    return Card(
        id=data["id"],
        owner_id=data["owner_id"],
        fields=_fields_from_json(data["fields"]),
        created_at=datetime.fromisoformat(data["created_at"]),
        updated_at=datetime.fromisoformat(data["updated_at"]),
        version=data["version"],
    )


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


class PostgresCardRepository:
    def __init__(self, db: PostgresDatabase):
        self._db = db

    def add(self, card: Card) -> None:
        columns = _CARD_COLUMNS.split(", ")
        placeholders = ", ".join(f"%({c})s" for c in columns)
        with self._db.connection() as conn:
            conn.execute(f"INSERT INTO cards ({_CARD_COLUMNS}) VALUES ({placeholders})", _card_params(card))

    def get(self, card_id: str) -> Card | None:
        with self._db.connection() as conn:
            row = conn.execute(f"SELECT {_CARD_COLUMNS} FROM cards WHERE id = %s", (card_id,)).fetchone()
        return _card_from_row(row) if row else None

    def list_by_owner(self, owner_id: str) -> list[Card]:
        with self._db.connection() as conn:
            rows = conn.execute(
                f"SELECT {_CARD_COLUMNS} FROM cards WHERE owner_id = %s ORDER BY created_at DESC, id",
                (owner_id,),
            ).fetchall()
        return [_card_from_row(r) for r in rows]

    def update_if_version(self, card: Card, expected_version: int) -> bool:
        # 판 번호 확인과 덮어쓰기를 한 문장으로 한다. 동시에 온 수정은 하나만 통과한다.
        sets = ", ".join(f"{name} = %({name})s" for name in _FIELD_NAMES)
        with self._db.connection() as conn:
            cur = conn.execute(
                f"UPDATE cards SET {sets}, updated_at = %(updated_at)s, version = %(version)s "
                "WHERE id = %(id)s AND version = %(expected_version)s",
                {**_card_params(card), "expected_version": expected_version},
            )
            return cur.rowcount == 1

    def delete(self, card_id: str) -> None:
        with self._db.connection() as conn:
            conn.execute("DELETE FROM cards WHERE id = %s", (card_id,))


class PostgresProcessedRequests:
    def __init__(self, db: PostgresDatabase):
        self._db = db

    def save_if_absent(self, owner_id: str, key: str, request: ProcessedRequest) -> ProcessedRequest | None:
        with self._db.connection() as conn:
            # 같은 번호를 동시에 넣으면 나중 쪽은 앞쪽 트랜잭션이 끝날 때까지 기다린 뒤 "이미 있음"이 된다
            inserted = conn.execute(
                "INSERT INTO processed_requests (owner_id, idempotency_key, request_fields, response_card) "
                "VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING RETURNING 1",
                (owner_id, key, Jsonb(_fields_to_json(request.fields)), Jsonb(_card_to_json(request.card))),
            ).fetchone()
            if inserted:
                return None
            row = conn.execute(
                "SELECT request_fields, response_card FROM processed_requests "
                "WHERE owner_id = %s AND idempotency_key = %s",
                (owner_id, key),
            ).fetchone()
        return ProcessedRequest(fields=_fields_from_json(row["request_fields"]), card=_card_from_json(row["response_card"]))
