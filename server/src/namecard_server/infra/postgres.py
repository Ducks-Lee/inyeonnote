"""PostgreSQL 저장소.

명함 주소는 동기 함수(def)라서 FastAPI가 별도 스레드에서 돌린다. 그래서 동기 드라이버를 써도
이벤트 루프를 막지 않는다. 연결은 연결 풀에서 빌려 쓰고 돌려준다.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
from typing import Any

from psycopg import Connection, IsolationLevel
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from namecard_server.domain.cards import Card, CardFields, ProcessedRequest

_FIELD_NAMES = ("name", "company", "department", "title", "phones", "email", "address", "website", "memo")
_CARD_COLUMNS = "id, owner_id, " + ", ".join(_FIELD_NAMES) + ", created_at, updated_at, version"


def describe_database(url: str) -> str:
    """로그에 남길 접속 대상(서버와 데이터베이스 이름). 비밀번호 같은 다른 값은 넣지 않는다."""
    try:
        params = conninfo_to_dict(url)
    except Exception:
        return "(접속 주소를 읽지 못함)"
    host = params.get("host") or "localhost"
    port = params.get("port")
    target = f"{host}:{port}" if port else str(host)
    return f"{target}/{params.get('dbname', '')}"


def _configure(conn: Connection) -> None:
    # 시각은 UTC로 주고받는다. 서버 설정 시간대에 따라 돌려받는 값이 달라지지 않게 하기 위해서다.
    # 격리 수준은 READ COMMITTED로 고정한다. 같은 요청 번호가 동시에 왔을 때 나중 요청이
    # 앞 요청이 남긴 기록을 읽을 수 있어야 해서다(더 엄격한 수준이면 직렬화 오류가 난다).
    conn.isolation_level = IsolationLevel.READ_COMMITTED
    conn.execute("SET TIME ZONE 'UTC'")
    conn.commit()


class PostgresDatabase:
    """연결 풀과 트랜잭션. 저장소 두 개가 이 객체를 함께 쓴다."""

    def __init__(self, url: str, min_size: int = 1, max_size: int = 10):
        self._pool = ConnectionPool(
            url,
            min_size=min_size,
            max_size=max_size,
            open=False,
            kwargs={"row_factory": dict_row},
            configure=_configure,
        )
        # 지금 스레드가 트랜잭션 안에 있으면 그 연결. 저장소들이 같은 연결을 쓰게 한다.
        self._current: ContextVar[Connection | None] = ContextVar("namecard_pg_conn", default=None)

    def open(self) -> None:
        # 접속할 수 없으면 여기서 실패해 서버가 뜨지 않는다
        self._pool.open(wait=True, timeout=10)

    def close(self) -> None:
        self._pool.close()

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """이 안에서 부른 저장소 작업을 한 트랜잭션으로 묶는다. 예외가 나면 모두 되돌린다."""
        if self._current.get() is not None:  # 이미 트랜잭션 안이면 그대로 합류
            yield
            return
        with self._pool.connection() as conn:  # 블록이 끝나면 커밋, 예외면 되돌림
            token = self._current.set(conn)
            try:
                yield
            finally:
                self._current.reset(token)

    @contextmanager
    def connection(self) -> Iterator[Connection]:
        current = self._current.get()
        if current is not None:
            yield current
            return
        with self._pool.connection() as conn:
            yield conn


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
