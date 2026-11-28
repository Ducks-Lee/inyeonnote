"""명함 사진 저장소(PostgreSQL, 메모리)와 사진을 저장할 모양으로 다시 만드는 부품."""

import threading

from namecard_server.cards.domain import (
    CARD_PHOTO_EDGE,
    MAX_CARD_PHOTO_PIXELS,
    MAX_CARD_PHOTO_UPLOAD_BYTES,
    CardPhoto,
    CardPhotoRejected,
)
from namecard_server.cards.infra.memory import InMemoryCardRepository
from namecard_server.shared.db import PostgresDatabase
from namecard_server.shared.photo import UnusablePhoto, sniff_photo_type, square_jpeg


class PillowCardPhotoProcessor:
    def normalize(self, data: bytes) -> bytes:
        if len(data) > MAX_CARD_PHOTO_UPLOAD_BYTES:
            raise CardPhotoRejected("photo_too_large", f"사진이 너무 큽니다({MAX_CARD_PHOTO_UPLOAD_BYTES // 1024}KB까지)")
        kind = sniff_photo_type(data)
        if kind is None:
            raise CardPhotoRejected("unsupported_photo", "JPEG, PNG, WebP 사진만 올릴 수 있습니다")
        try:
            return square_jpeg(data, kind, edge=CARD_PHOTO_EDGE, max_pixels=MAX_CARD_PHOTO_PIXELS)
        except UnusablePhoto as e:
            raise CardPhotoRejected(e.code, e.message) from e


# 지금 있는 명함의 사진만 보이게 명함 표와 잇는다
_LIVE = "FROM card_photos p JOIN cards c ON c.id = p.card_id AND c.owner_id = p.owner_id"


class PostgresCardPhotoStore:
    def __init__(self, db: PostgresDatabase):
        self._db = db

    def photo_ids(self, owner_id: str) -> dict[str, str]:
        with self._db.connection() as conn:
            rows = conn.execute(f"SELECT p.card_id, p.photo_id {_LIVE} WHERE p.owner_id = %s", (owner_id,)).fetchall()
        return {r["card_id"]: r["photo_id"] for r in rows}

    def get(self, owner_id: str, card_id: str) -> CardPhoto | None:
        with self._db.connection() as conn:
            row = conn.execute(
                f"SELECT p.card_id, p.owner_id, p.photo_id, p.jpeg, p.source_user_id {_LIVE} "
                "WHERE p.owner_id = %s AND p.card_id = %s",
                (owner_id, card_id),
            ).fetchone()
        if row is None:
            return None
        source = row["source_user_id"]
        return CardPhoto(
            row["card_id"], str(row["owner_id"]), row["photo_id"], bytes(row["jpeg"]), None if source is None else str(source)
        )

    def live_photo_id(self, owner_id: str, card_id: str) -> str | None:
        with self._db.connection() as conn:
            row = conn.execute(
                f"SELECT p.photo_id {_LIVE} WHERE p.owner_id = %s AND p.card_id = %s", (owner_id, card_id)
            ).fetchone()
        return None if row is None else row["photo_id"]

    def put(self, photo: CardPhoto) -> None:
        with self._db.connection() as conn:
            conn.execute(
                "INSERT INTO card_photos (card_id, owner_id, photo_id, jpeg, source_user_id) VALUES (%s, %s, %s, %s, %s) "
                "ON CONFLICT (card_id) DO UPDATE SET photo_id = EXCLUDED.photo_id, jpeg = EXCLUDED.jpeg, "
                "source_user_id = EXCLUDED.source_user_id, created_at = now() WHERE card_photos.owner_id = EXCLUDED.owner_id",
                (photo.card_id, photo.owner_id, photo.photo_id, photo.jpeg, photo.source_user_id),
            )

    def delete(self, owner_id: str, card_id: str) -> None:
        with self._db.connection() as conn:
            conn.execute("DELETE FROM card_photos WHERE owner_id = %s AND card_id = %s", (owner_id, card_id))

    def move(self, owner_id: str, from_card_id: str, to_card_id: str, photo_id: str) -> bool:
        with self._db.connection() as conn:
            return (
                conn.execute(
                    "UPDATE card_photos SET card_id = %s WHERE owner_id = %s AND card_id = %s AND photo_id = %s "
                    "AND NOT EXISTS (SELECT 1 FROM card_photos WHERE card_id = %s)",
                    (to_card_id, owner_id, from_card_id, photo_id, to_card_id),
                ).rowcount
                == 1
            )

    def photo_id_of(self, owner_id: str, card_id: str) -> str | None:
        with self._db.connection() as conn:
            row = conn.execute(
                "SELECT photo_id FROM card_photos WHERE owner_id = %s AND card_id = %s", (owner_id, card_id)
            ).fetchone()
        return None if row is None else row["photo_id"]

    def forget_from(self, source_user_id: str) -> int:
        with self._db.connection() as conn:
            return conn.execute("DELETE FROM card_photos WHERE source_user_id = %s", (source_user_id,)).rowcount

    def erase_owner(self, owner_id: str) -> None:
        with self._db.connection() as conn:
            conn.execute("DELETE FROM card_photos WHERE owner_id = %s", (owner_id,))

    def purge_orphans(self) -> int:
        with self._db.connection() as conn:
            return conn.execute(
                "DELETE FROM card_photos p WHERE NOT EXISTS (SELECT 1 FROM cards c WHERE c.id = p.card_id) "
                "AND NOT EXISTS (SELECT 1 FROM card_merges m WHERE m.owner_id = p.owner_id "
                "AND m.source_card_id = p.card_id AND m.undone_at IS NULL)"
            ).rowcount


class InMemoryCardPhotoStore:
    """개발·시험용. 명함이 있는지와 합친 기록은 같은 메모리 명함 저장소에서 본다."""

    def __init__(self, cards: InMemoryCardRepository):
        self._cards = cards
        self._photos: dict[str, CardPhoto] = {}
        self._lock = threading.Lock()

    def _live(self, photo: CardPhoto) -> bool:
        return self._cards.get(photo.card_id, owner_id=photo.owner_id) is not None

    def photo_ids(self, owner_id: str) -> dict[str, str]:
        with self._lock:
            mine = [p for p in self._photos.values() if p.owner_id == owner_id]
        return {p.card_id: p.photo_id for p in mine if self._live(p)}

    def get(self, owner_id: str, card_id: str) -> CardPhoto | None:
        with self._lock:
            photo = self._photos.get(card_id)
        if photo is None or photo.owner_id != owner_id or not self._live(photo):
            return None
        return photo

    def live_photo_id(self, owner_id: str, card_id: str) -> str | None:
        photo = self.get(owner_id, card_id)
        return None if photo is None else photo.photo_id

    def put(self, photo: CardPhoto) -> None:
        with self._lock:
            current = self._photos.get(photo.card_id)
            if current is None or current.owner_id == photo.owner_id:
                self._photos[photo.card_id] = photo

    def delete(self, owner_id: str, card_id: str) -> None:
        with self._lock:
            photo = self._photos.get(card_id)
            if photo is not None and photo.owner_id == owner_id:
                del self._photos[card_id]

    def move(self, owner_id: str, from_card_id: str, to_card_id: str, photo_id: str) -> bool:
        with self._lock:
            photo = self._photos.get(from_card_id)
            if photo is None or photo.owner_id != owner_id or photo.photo_id != photo_id or to_card_id in self._photos:
                return False
            del self._photos[from_card_id]
            self._photos[to_card_id] = CardPhoto(to_card_id, owner_id, photo.photo_id, photo.jpeg, photo.source_user_id)
            return True

    def photo_id_of(self, owner_id: str, card_id: str) -> str | None:
        with self._lock:
            photo = self._photos.get(card_id)
        return photo.photo_id if photo is not None and photo.owner_id == owner_id else None

    def forget_from(self, source_user_id: str) -> int:
        with self._lock:
            gone = [k for k, p in self._photos.items() if p.source_user_id == source_user_id]
            for key in gone:
                del self._photos[key]
            return len(gone)

    def erase_owner(self, owner_id: str) -> None:
        with self._lock:
            for key in [k for k, p in self._photos.items() if p.owner_id == owner_id]:
                del self._photos[key]

    def purge_orphans(self) -> int:
        revivable = self._cards.revivable_card_ids()
        with self._lock:
            gone = [k for k, p in self._photos.items() if p.card_id not in revivable and not self._live(p)]
            for key in gone:
                del self._photos[key]
            return len(gone)
