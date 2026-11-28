"""촬영 인식 기록 저장소(card_scans, 0011_card_scans.sql). 메모리와 PostgreSQL 두 가지.

사진 원본은 저장하지 않는다. 같은 사진을 알아보기 위한 해시(SHA-256)와, 재사용 기간 동안 돌려줄 인식 결과만 둔다.
"""

import threading
from dataclasses import replace
from datetime import datetime
from typing import Any

from psycopg.types.json import Jsonb

from namecard_server.cards.domain import CardFields, ScanReading, ScanRecord, ScanStatus, TokenUsage
from namecard_server.shared.db import PostgresDatabase


class InMemoryScanRepository:
    def __init__(self) -> None:
        self._records: dict[str, ScanRecord] = {}
        self._lock = threading.Lock()

    def find_reusable(self, owner_id: str, image_sha256: str, since: datetime) -> ScanRecord | None:
        with self._lock:
            found = [
                r
                for r in self._records.values()
                if r.owner_id == owner_id
                and r.image_sha256 == image_sha256
                and r.status == ScanStatus.DONE
                and r.reading is not None
                and r.created_at >= since
            ]
        return max(found, key=lambda r: r.created_at, default=None)

    def start(self, record: ScanRecord, stale_before: datetime) -> bool:
        with self._lock:
            for r in list(self._records.values()):
                if r.owner_id == record.owner_id and r.image_sha256 == record.image_sha256 and r.status == ScanStatus.PENDING:
                    if r.created_at >= stale_before:
                        return False
                    self._records[r.id] = replace(
                        r, status=ScanStatus.FAILED, error_code="abandoned", finished_at=record.created_at
                    )
            self._records[record.id] = record
            return True

    def finish(self, record: ScanRecord) -> None:
        with self._lock:
            # 처리 중에 계정이 지워졌으면 기록이 없다. 되살리지 않는다(PostgreSQL의 UPDATE도 바꿀 줄이 없어 아무것도 안 한다)
            if record.id in self._records:
                self._records[record.id] = record

    def forget_readings(self, before: datetime) -> int:
        with self._lock:
            old = [r for r in self._records.values() if r.reading is not None and r.created_at < before]
            for r in old:
                self._records[r.id] = replace(r, reading=None)
            return len(old)

    def erase_owner(self, owner_id: str) -> None:
        with self._lock:
            for scan_id in [r.id for r in self._records.values() if r.owner_id == owner_id]:
                del self._records[scan_id]

    def get(self, scan_id: str) -> ScanRecord | None:
        """테스트용."""
        with self._lock:
            return self._records.get(scan_id)


_COLUMNS = (
    "id, owner_id, image_sha256, model, status, input_tokens, output_tokens, cache_write_tokens, cache_read_tokens, "
    "cost_micro_usd, error_code, reading, created_at, finished_at"
)


def _reading_json(reading: ScanReading | None) -> Jsonb | None:
    if reading is None:
        return None
    f = reading.fields
    return Jsonb(
        {
            "name": f.name,
            "company": f.company,
            "department": f.department,
            "title": f.title,
            "phones": list(f.phones),
            "email": f.email,
            "address": f.address,
            "website": f.website,
            "handwriting": reading.handwriting,
            "other": reading.other,
        }
    )


def _reading_of(data: dict[str, Any] | None) -> ScanReading | None:
    if data is None:
        return None
    fields = CardFields(
        **{k: data.get(k, "") for k in ("name", "company", "department", "title", "email", "address", "website")},
        phones=tuple(data.get("phones", [])),
    )
    return ScanReading(fields, data.get("handwriting", ""), data.get("other", ""))


def _record_of(row: dict[str, Any]) -> ScanRecord:
    usage = None
    if row["input_tokens"] is not None:
        usage = TokenUsage(
            row["input_tokens"], row["output_tokens"] or 0, row["cache_write_tokens"] or 0, row["cache_read_tokens"] or 0
        )
    return ScanRecord(
        id=str(row["id"]),
        owner_id=str(row["owner_id"]),
        image_sha256=row["image_sha256"],
        model=row["model"],
        created_at=row["created_at"],
        status=ScanStatus(row["status"]),
        usage=usage,
        cost_micro_usd=row["cost_micro_usd"],
        error_code=row["error_code"],
        reading=_reading_of(row["reading"]),
        finished_at=row["finished_at"],
    )


class PostgresScanRepository:
    def __init__(self, db: PostgresDatabase):
        self._db = db

    def find_reusable(self, owner_id: str, image_sha256: str, since: datetime) -> ScanRecord | None:
        with self._db.connection() as conn:
            row = conn.execute(
                f"SELECT {_COLUMNS} FROM card_scans WHERE owner_id = %s AND image_sha256 = %s AND status = 'done' "
                "AND reading IS NOT NULL AND created_at >= %s ORDER BY created_at DESC LIMIT 1",
                (owner_id, image_sha256, since),
            ).fetchone()
        return _record_of(row) if row else None

    def start(self, record: ScanRecord, stale_before: datetime) -> bool:
        with self._db.connection() as conn, conn.transaction():
            # 서버가 도중에 멈춰 남은 오래된 처리 중 기록은 실패로 닫는다
            conn.execute(
                "UPDATE card_scans SET status = 'failed', error_code = 'abandoned', finished_at = %s "
                "WHERE owner_id = %s AND image_sha256 = %s AND status = 'pending' AND created_at < %s",
                (record.created_at, record.owner_id, record.image_sha256, stale_before),
            )
            # 같은 사진이 처리 중이면 고유 색인(처리 중인 것만)에 걸려 넣지 않는다
            row = conn.execute(
                "INSERT INTO card_scans (id, owner_id, image_sha256, model, status, created_at) "
                "VALUES (%s, %s, %s, %s, 'pending', %s) "
                "ON CONFLICT (owner_id, image_sha256) WHERE status = 'pending' DO NOTHING RETURNING id",
                (record.id, record.owner_id, record.image_sha256, record.model, record.created_at),
            ).fetchone()
        return row is not None

    def finish(self, record: ScanRecord) -> None:
        u = record.usage
        with self._db.connection() as conn:
            conn.execute(
                "UPDATE card_scans SET status = %s, input_tokens = %s, output_tokens = %s, cache_write_tokens = %s, "
                "cache_read_tokens = %s, cost_micro_usd = %s, error_code = %s, reading = %s, finished_at = %s "
                "WHERE id = %s",
                (
                    record.status.value,
                    u.input_tokens if u else None,
                    u.output_tokens if u else None,
                    u.cache_write_tokens if u else None,
                    u.cache_read_tokens if u else None,
                    record.cost_micro_usd,
                    record.error_code,
                    _reading_json(record.reading),
                    record.finished_at,
                    record.id,
                ),
            )

    def forget_readings(self, before: datetime) -> int:
        with self._db.connection() as conn:
            return conn.execute(
                "UPDATE card_scans SET reading = NULL WHERE reading IS NOT NULL AND created_at < %s", (before,)
            ).rowcount

    def erase_owner(self, owner_id: str) -> None:
        with self._db.connection() as conn:
            conn.execute("DELETE FROM card_scans WHERE owner_id = %s", (owner_id,))

    def get(self, scan_id: str) -> ScanRecord | None:
        """테스트용."""
        with self._db.connection() as conn:
            row = conn.execute(f"SELECT {_COLUMNS} FROM card_scans WHERE id = %s", (scan_id,)).fetchone()
        return _record_of(row) if row else None
