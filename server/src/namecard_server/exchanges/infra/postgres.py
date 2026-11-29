"""PostgreSQL 명함 교환 저장소: 내 전자명함(my_cards)과 교환 요청(exchange_requests)."""

from dataclasses import asdict
from datetime import datetime
from typing import Any

from psycopg.types.json import Jsonb

from namecard_server.exchanges.domain import CardContent, Channel, ExchangeRequest, MyCard, Status
from namecard_server.shared.db import PostgresDatabase

_CARD_COLUMNS = (
    "user_id, name, company, department, title, phones, email, address, website, career, interests, "
    "public_fields, link_token, version, created_at, updated_at, photo_id"
)
_REQUEST_COLUMNS = (
    "id, owner_id, requester_id, requester_card, channel, status, created_at, expires_at, decided_at, "
    "owner_card_id, requester_card_id"
)

# 요청한 사람이 계정 삭제를 요청했으면(유예 기간) 그 요청은 보이지 않고 승인할 수도 없다
_REQUESTER_ACTIVE = (
    " AND EXISTS (SELECT 1 FROM users u WHERE u.id = exchange_requests.requester_id AND u.deletion_requested_at IS NULL)"
)


def _content(data: dict[str, Any]) -> CardContent:
    return CardContent(
        name=data.get("name", ""),
        company=data.get("company", ""),
        department=data.get("department", ""),
        title=data.get("title", ""),
        phones=tuple(data.get("phones") or ()),
        email=data.get("email", ""),
        address=data.get("address", ""),
        website=data.get("website", ""),
        career=data.get("career", ""),
        interests=data.get("interests", ""),
    )


def _my_card(row: dict[str, Any]) -> MyCard:
    return MyCard(
        user_id=str(row["user_id"]),
        content=_content(row),
        public_fields=tuple(row["public_fields"]),
        link_token=row["link_token"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        version=row["version"],
        photo_id=row["photo_id"],
    )


def _request(row: dict[str, Any]) -> ExchangeRequest:
    return ExchangeRequest(
        id=str(row["id"]),
        owner_id=str(row["owner_id"]),
        requester_id=str(row["requester_id"]),
        requester_card=_content(row["requester_card"]),
        channel=Channel(row["channel"]),
        status=Status(row["status"]),
        created_at=row["created_at"],
        expires_at=row["expires_at"],
        decided_at=row["decided_at"],
        owner_card_id=row["owner_card_id"],
        requester_card_id=row["requester_card_id"],
    )


def _card_json(content: CardContent) -> Jsonb:
    data = asdict(content)
    data["phones"] = list(content.phones)
    return Jsonb(data)


class PostgresExchangeRepository:
    def __init__(self, db: PostgresDatabase):
        self._db = db

    def get_my_card(self, user_id: str) -> MyCard | None:
        with self._db.connection() as conn:
            row = conn.execute(f"SELECT {_CARD_COLUMNS} FROM my_cards WHERE user_id = %s", (user_id,)).fetchone()
        return _my_card(row) if row else None

    def lock_my_card(self, user_id: str) -> MyCard | None:
        with self._db.connection() as conn:
            row = conn.execute(
                f"SELECT {_CARD_COLUMNS} FROM my_cards WHERE user_id = %s FOR UPDATE", (user_id,)
            ).fetchone()
        return _my_card(row) if row else None

    def put_my_card(self, card: MyCard) -> None:
        c = card.content
        with self._db.connection() as conn:
            conn.execute(
                f"INSERT INTO my_cards ({_CARD_COLUMNS}) VALUES "
                "(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (user_id) DO UPDATE SET name = EXCLUDED.name, company = EXCLUDED.company, "
                "department = EXCLUDED.department, title = EXCLUDED.title, phones = EXCLUDED.phones, "
                "email = EXCLUDED.email, address = EXCLUDED.address, website = EXCLUDED.website, "
                "career = EXCLUDED.career, interests = EXCLUDED.interests, public_fields = EXCLUDED.public_fields, "
                "link_token = EXCLUDED.link_token, version = EXCLUDED.version, updated_at = EXCLUDED.updated_at, "
                "photo_id = EXCLUDED.photo_id",
                (
                    card.user_id,
                    c.name,
                    c.company,
                    c.department,
                    c.title,
                    list(c.phones),
                    c.email,
                    c.address,
                    c.website,
                    c.career,
                    c.interests,
                    list(card.public_fields),
                    card.link_token,
                    card.version,
                    card.created_at,
                    card.updated_at,
                    card.photo_id,
                ),
            )

    def my_card_by_token(self, token: str) -> MyCard | None:
        with self._db.connection() as conn:
            # 계정 삭제를 요청한 사람(유예 기간)의 웹 명함은 열리지 않는다
            row = conn.execute(
                f"SELECT {_CARD_COLUMNS} FROM my_cards WHERE link_token = %s "
                "AND EXISTS (SELECT 1 FROM users u WHERE u.id = my_cards.user_id AND u.deletion_requested_at IS NULL)",
                (token,),
            ).fetchone()
        return _my_card(row) if row else None

    def get_photo(self, user_id: str, photo_id: str | None = None) -> bytes | None:
        with self._db.connection() as conn:
            row = conn.execute(
                "SELECT jpeg FROM my_card_photos WHERE user_id = %s AND (%s::text IS NULL OR photo_id = %s)",
                (user_id, photo_id, photo_id),
            ).fetchone()
        return bytes(row["jpeg"]) if row else None

    def put_photo(self, user_id: str, photo_id: str, jpeg: bytes) -> None:
        with self._db.connection() as conn:
            conn.execute(
                "INSERT INTO my_card_photos (user_id, photo_id, jpeg, updated_at) VALUES (%s, %s, %s, now()) "
                "ON CONFLICT (user_id) DO UPDATE SET photo_id = EXCLUDED.photo_id, jpeg = EXCLUDED.jpeg, "
                "updated_at = EXCLUDED.updated_at",
                (user_id, photo_id, jpeg),
            )
            conn.execute("UPDATE my_cards SET photo_id = %s WHERE user_id = %s", (photo_id, user_id))

    def delete_photo(self, user_id: str) -> None:
        with self._db.connection() as conn:
            conn.execute("DELETE FROM my_card_photos WHERE user_id = %s", (user_id,))
            conn.execute("UPDATE my_cards SET photo_id = NULL WHERE user_id = %s", (user_id,))

    def count_requests_since(self, requester_id: str, since: datetime) -> int:
        with self._db.connection() as conn:
            row = conn.execute(
                "SELECT count(*) AS n FROM exchange_requests WHERE requester_id = %s AND created_at >= %s",
                (requester_id, since),
            ).fetchone()
        return row["n"]

    def pending_between(self, owner_id: str, requester_id: str) -> ExchangeRequest | None:
        with self._db.connection() as conn:
            row = conn.execute(
                f"SELECT {_REQUEST_COLUMNS} FROM exchange_requests "
                "WHERE owner_id = %s AND requester_id = %s AND status = 'pending' FOR UPDATE",
                (owner_id, requester_id),
            ).fetchone()
        return _request(row) if row else None

    def approved_between(self, user_a: str, user_b: str, since: datetime) -> ExchangeRequest | None:
        with self._db.connection() as conn:
            row = conn.execute(
                f"SELECT {_REQUEST_COLUMNS} FROM exchange_requests "
                "WHERE ((owner_id = %s AND requester_id = %s) OR (owner_id = %s AND requester_id = %s)) "
                "AND status = 'approved' AND decided_at >= %s ORDER BY decided_at DESC LIMIT 1",
                (user_a, user_b, user_b, user_a, since),
            ).fetchone()
        return _request(row) if row else None

    def add_request(self, request: ExchangeRequest) -> None:
        with self._db.connection() as conn:
            conn.execute(
                f"INSERT INTO exchange_requests ({_REQUEST_COLUMNS}) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                self._values(request),
            )

    def replace_request(self, request: ExchangeRequest) -> None:
        with self._db.connection() as conn:
            conn.execute(
                "UPDATE exchange_requests SET requester_card = %s, channel = %s, status = %s, created_at = %s, "
                "expires_at = %s, decided_at = %s, owner_card_id = %s, requester_card_id = %s "
                "WHERE id = %s AND owner_id = %s AND requester_id = %s",
                (
                    _card_json(request.requester_card),
                    request.channel.value,
                    request.status.value,
                    request.created_at,
                    request.expires_at,
                    request.decided_at,
                    request.owner_card_id,
                    request.requester_card_id,
                    request.id,
                    request.owner_id,
                    request.requester_id,
                ),
            )

    def lock_request(self, owner_id: str, request_id: str) -> ExchangeRequest | None:
        with self._db.connection() as conn:
            row = conn.execute(
                f"SELECT {_REQUEST_COLUMNS} FROM exchange_requests WHERE id = %s AND owner_id = %s{_REQUESTER_ACTIVE} FOR UPDATE",
                (request_id, owner_id),
            ).fetchone()
        return _request(row) if row else None

    def incoming(self, owner_id: str, now: datetime) -> list[ExchangeRequest]:
        with self._db.connection() as conn:
            rows = conn.execute(
                f"SELECT {_REQUEST_COLUMNS} FROM exchange_requests "
                f"WHERE owner_id = %s AND status = 'pending' AND expires_at > %s{_REQUESTER_ACTIVE} ORDER BY created_at DESC",
                (owner_id, now),
            ).fetchall()
        return [_request(r) for r in rows]

    def outgoing(self, requester_id: str, since: datetime) -> list[ExchangeRequest]:
        with self._db.connection() as conn:
            rows = conn.execute(
                f"SELECT {_REQUEST_COLUMNS} FROM exchange_requests "
                "WHERE requester_id = %s AND created_at >= %s ORDER BY created_at DESC",
                (requester_id, since),
            ).fetchall()
        return [_request(r) for r in rows]

    def lock_pending_from(self, requester_id: str, now: datetime) -> list[ExchangeRequest]:
        with self._db.connection() as conn:
            rows = conn.execute(
                f"SELECT {_REQUEST_COLUMNS} FROM exchange_requests "
                "WHERE requester_id = %s AND status = 'pending' AND expires_at > %s ORDER BY id FOR UPDATE",
                (requester_id, now),
            ).fetchall()
        return [_request(r) for r in rows]

    def update_pending_request(self, request_id: str, requester_card: CardContent, expires_at: datetime) -> None:
        with self._db.connection() as conn:
            conn.execute(
                "UPDATE exchange_requests SET requester_card = %s, expires_at = %s WHERE id = %s AND status = 'pending'",
                (_card_json(requester_card), expires_at, request_id),
            )

    def erase_user(self, user_id: str) -> None:
        with self._db.connection() as conn:
            conn.execute("DELETE FROM exchange_requests WHERE owner_id = %s OR requester_id = %s", (user_id, user_id))
            conn.execute("DELETE FROM my_card_photos WHERE user_id = %s", (user_id,))
            conn.execute("DELETE FROM my_cards WHERE user_id = %s", (user_id,))

    def purge_requests_before(self, before: datetime) -> int:
        with self._db.connection() as conn:
            return conn.execute("DELETE FROM exchange_requests WHERE expires_at < %s", (before,)).rowcount

    @staticmethod
    def _values(r: ExchangeRequest) -> tuple:
        return (
            r.id,
            r.owner_id,
            r.requester_id,
            _card_json(r.requester_card),
            r.channel.value,
            r.status.value,
            r.created_at,
            r.expires_at,
            r.decided_at,
            r.owner_card_id,
            r.requester_card_id,
        )
