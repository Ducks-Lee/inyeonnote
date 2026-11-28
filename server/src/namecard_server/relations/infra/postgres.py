"""PostgreSQL 인맥 관리 저장소: 관계 분류, 명함과 분류의 연결, 연락 기록, 사람별·기본 설정."""

from datetime import date
from typing import Any

from psycopg.errors import ForeignKeyViolation, UniqueViolation

from namecard_server.relations.domain import (
    Channel,
    ContactLog,
    FieldError,
    Group,
    GroupNotFound,
    MovedRelations,
    Notify,
    PersonSetting,
    Preferences,
    RelationCardNotFound,
    RelationValidationError,
    Source,
)
from namecard_server.shared.db import PostgresDatabase

_GROUP_COLUMNS = "id, owner_id, parent_id, name, sort_order, interval_days, notify, created_at"


def _group(row: dict[str, Any]) -> Group:
    return Group(
        id=str(row["id"]),
        owner_id=str(row["owner_id"]),
        parent_id=str(row["parent_id"]) if row["parent_id"] is not None else None,
        name=row["name"],
        sort_order=row["sort_order"],
        interval_days=row["interval_days"],
        notify=Notify(row["notify"]),
        created_at=row["created_at"],
    )


def _log(row: dict[str, Any]) -> ContactLog:
    return ContactLog(
        id=str(row["id"]),
        owner_id=str(row["owner_id"]),
        card_id=row["card_id"],
        contacted_on=row["contacted_on"],
        channel=Channel(row["channel"]),
        source=Source(row["source"]),
        created_at=row["created_at"],
    )


def _setting(row: dict[str, Any]) -> PersonSetting:
    return PersonSetting(row["card_id"], row["interval_days"], Notify(row["notify"]), row["snooze_until"])


def _prefs(row: dict[str, Any]) -> Preferences:
    return Preferences(row["enabled"], row["default_interval_days"], row["enabled_on"], row["defaults_created"])


def _duplicate_name() -> RelationValidationError:
    return RelationValidationError([FieldError("name", "같은 이름의 분류가 이미 있습니다")])


class PostgresRelationRepository:
    def __init__(self, db: PostgresDatabase):
        self._db = db

    # --- 기본 설정 ---

    def get_preferences(self, owner_id: str) -> Preferences | None:
        with self._db.connection() as conn:
            row = conn.execute("SELECT * FROM relation_preferences WHERE user_id = %s", (owner_id,)).fetchone()
        return _prefs(row) if row else None

    def put_preferences(self, owner_id: str, prefs: Preferences) -> None:
        with self._db.connection() as conn:
            conn.execute(
                "INSERT INTO relation_preferences (user_id, enabled, default_interval_days, enabled_on, defaults_created) "
                "VALUES (%s, %s, %s, %s, %s) ON CONFLICT (user_id) DO UPDATE SET enabled = EXCLUDED.enabled, "
                "default_interval_days = EXCLUDED.default_interval_days, enabled_on = EXCLUDED.enabled_on, "
                "defaults_created = EXCLUDED.defaults_created",
                (owner_id, prefs.enabled, prefs.default_interval_days, prefs.enabled_on, prefs.defaults_created),
            )

    def lock_preferences(self, owner_id: str) -> Preferences:
        with self._db.connection() as conn:
            conn.execute(
                "INSERT INTO relation_preferences (user_id) VALUES (%s) ON CONFLICT (user_id) DO NOTHING", (owner_id,)
            )
            row = conn.execute(
                "SELECT * FROM relation_preferences WHERE user_id = %s FOR UPDATE", (owner_id,)
            ).fetchone()
        return _prefs(row)

    # --- 분류 ---

    def list_groups(self, owner_id: str) -> list[Group]:
        with self._db.connection() as conn:
            rows = conn.execute(
                f"SELECT {_GROUP_COLUMNS} FROM relation_groups WHERE owner_id = %s", (owner_id,)
            ).fetchall()
        return [_group(r) for r in rows]

    def add_group(self, group: Group) -> None:
        with self._db.connection() as conn:
            try:
                with conn.transaction():
                    conn.execute(
                        f"INSERT INTO relation_groups ({_GROUP_COLUMNS}) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                        (
                            group.id,
                            group.owner_id,
                            group.parent_id,
                            group.name,
                            group.sort_order,
                            group.interval_days,
                            group.notify.value,
                            group.created_at,
                        ),
                    )
            except UniqueViolation as e:
                raise _duplicate_name() from e
            except ForeignKeyViolation as e:
                raise GroupNotFound(group.parent_id or "") from e

    def update_group(self, group: Group) -> bool:
        with self._db.connection() as conn:
            try:
                with conn.transaction():
                    row = conn.execute(
                        "UPDATE relation_groups SET name = %s, interval_days = %s, notify = %s "
                        "WHERE id = %s AND owner_id = %s RETURNING 1",
                        (group.name, group.interval_days, group.notify.value, group.id, group.owner_id),
                    ).fetchone()
            except UniqueViolation as e:
                raise _duplicate_name() from e
        return row is not None

    def delete_group(self, owner_id: str, group_id: str) -> bool:
        with self._db.connection() as conn:
            row = conn.execute(
                "DELETE FROM relation_groups WHERE id = %s AND owner_id = %s RETURNING 1", (group_id, owner_id)
            ).fetchone()
        return row is not None

    def group_card_counts(self, owner_id: str) -> dict[str, int]:
        with self._db.connection() as conn:
            rows = conn.execute(
                "SELECT group_id, count(*) AS n FROM card_relations WHERE owner_id = %s GROUP BY group_id", (owner_id,)
            ).fetchall()
        return {str(r["group_id"]): r["n"] for r in rows}

    def card_groups(self, owner_id: str, card_id: str | None = None) -> dict[str, list[str]]:
        with self._db.connection() as conn:
            if card_id is None:
                rows = conn.execute(
                    "SELECT card_id, group_id FROM card_relations WHERE owner_id = %s ORDER BY card_id, group_id",
                    (owner_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT card_id, group_id FROM card_relations WHERE owner_id = %s AND card_id = %s "
                    "ORDER BY group_id",
                    (owner_id, card_id),
                ).fetchall()
        out: dict[str, list[str]] = {}
        for r in rows:
            out.setdefault(r["card_id"], []).append(str(r["group_id"]))
        return out

    def set_card_groups(self, owner_id: str, card_id: str, group_ids: list[str]) -> None:
        with self._db.connection() as conn:
            try:
                with conn.transaction():
                    conn.execute(
                        "DELETE FROM card_relations WHERE owner_id = %s AND card_id = %s", (owner_id, card_id)
                    )
                    for gid in group_ids:
                        conn.execute(
                            "INSERT INTO card_relations (owner_id, card_id, group_id) VALUES (%s, %s, %s)",
                            (owner_id, card_id, gid),
                        )
            except ForeignKeyViolation as e:
                # 확인한 뒤 그사이 분류가 지워졌다(명함은 잠가 두었으므로 분류 쪽이다)
                raise GroupNotFound(",".join(group_ids)) from e

    # --- 연락 기록 ---

    def add_logs(self, logs: list[ContactLog]) -> list[ContactLog]:
        out = []
        with self._db.connection() as conn:
            try:
                with conn.transaction():
                    for log in logs:
                        conn.execute(
                            "INSERT INTO contact_logs (id, owner_id, card_id, contacted_on, channel, source, created_at) "
                            "VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT (id) DO NOTHING",
                            (
                                log.id,
                                log.owner_id,
                                log.card_id,
                                log.contacted_on,
                                log.channel.value,
                                log.source.value,
                                log.created_at,
                            ),
                        )
                        row = conn.execute(
                            "SELECT * FROM contact_logs WHERE id = %s AND owner_id = %s", (log.id, log.owner_id)
                        ).fetchone()
                        if row is not None:
                            out.append(_log(row))
            except ForeignKeyViolation as e:
                raise RelationCardNotFound("") from e
        return out

    def delete_log(self, owner_id: str, log_id: str) -> bool:
        with self._db.connection() as conn:
            row = conn.execute(
                "DELETE FROM contact_logs WHERE id = %s AND owner_id = %s RETURNING 1", (log_id, owner_id)
            ).fetchone()
        return row is not None

    def logs_for_card(self, owner_id: str, card_id: str) -> list[ContactLog]:
        with self._db.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM contact_logs WHERE owner_id = %s AND card_id = %s "
                "ORDER BY contacted_on DESC, created_at DESC, id DESC",
                (owner_id, card_id),
            ).fetchall()
        return [_log(r) for r in rows]

    def last_contacts(self, owner_id: str) -> dict[str, date]:
        with self._db.connection() as conn:
            rows = conn.execute(
                "SELECT card_id, max(contacted_on) AS last FROM contact_logs "
                "WHERE owner_id = %s AND channel <> 'notice' GROUP BY card_id",
                (owner_id,),
            ).fetchall()
        return {r["card_id"]: r["last"] for r in rows}

    # --- 사람별 설정 ---

    def get_setting(self, owner_id: str, card_id: str) -> PersonSetting | None:
        with self._db.connection() as conn:
            row = conn.execute(
                "SELECT * FROM relation_settings WHERE owner_id = %s AND card_id = %s", (owner_id, card_id)
            ).fetchone()
        return _setting(row) if row else None

    def put_setting(self, owner_id: str, setting: PersonSetting) -> None:
        with self._db.connection() as conn:
            if setting.is_default:
                conn.execute(
                    "DELETE FROM relation_settings WHERE owner_id = %s AND card_id = %s", (owner_id, setting.card_id)
                )
                return
            conn.execute(
                "INSERT INTO relation_settings (owner_id, card_id, interval_days, notify, snooze_until) "
                "VALUES (%s, %s, %s, %s, %s) ON CONFLICT (owner_id, card_id) DO UPDATE SET "
                "interval_days = EXCLUDED.interval_days, notify = EXCLUDED.notify, snooze_until = EXCLUDED.snooze_until",
                (owner_id, setting.card_id, setting.interval_days, setting.notify.value, setting.snooze_until),
            )

    def settings(self, owner_id: str) -> dict[str, PersonSetting]:
        with self._db.connection() as conn:
            rows = conn.execute("SELECT * FROM relation_settings WHERE owner_id = %s", (owner_id,)).fetchall()
        return {r["card_id"]: _setting(r) for r in rows}

    # --- 명함 합치기·삭제, 계정 삭제(명함 모듈이 명함을 잠근 트랜잭션 안에서 불린다) ---

    def move_card(self, owner_id: str, source_card_id: str, target_card_id: str) -> MovedRelations:
        with self._db.connection() as conn:
            log_rows = conn.execute(
                "UPDATE contact_logs SET card_id = %s WHERE owner_id = %s AND card_id = %s RETURNING id",
                (target_card_id, owner_id, source_card_id),
            ).fetchall()
            source_groups = [
                str(r["group_id"])
                for r in conn.execute(
                    "SELECT group_id FROM card_relations WHERE owner_id = %s AND card_id = %s ORDER BY group_id",
                    (owner_id, source_card_id),
                ).fetchall()
            ]
            added = [
                str(r["group_id"])
                for r in conn.execute(
                    "INSERT INTO card_relations (owner_id, card_id, group_id) "
                    "SELECT owner_id, %s, group_id FROM card_relations WHERE owner_id = %s AND card_id = %s "
                    "ON CONFLICT DO NOTHING RETURNING group_id",
                    (target_card_id, owner_id, source_card_id),
                ).fetchall()
            ]
            row = conn.execute(
                "SELECT * FROM relation_settings WHERE owner_id = %s AND card_id = %s", (owner_id, source_card_id)
            ).fetchone()
            source_setting = _setting(row) if row else None
            setting_moved = False
            if source_setting is not None:
                moved_row = conn.execute(
                    "INSERT INTO relation_settings (owner_id, card_id, interval_days, notify, snooze_until) "
                    "VALUES (%s, %s, %s, %s, %s) ON CONFLICT (owner_id, card_id) DO NOTHING RETURNING 1",
                    (
                        owner_id,
                        target_card_id,
                        source_setting.interval_days,
                        source_setting.notify.value,
                        source_setting.snooze_until,
                    ),
                ).fetchone()
                setting_moved = moved_row is not None
        return MovedRelations(
            tuple(sorted(str(r["id"]) for r in log_rows)),
            tuple(source_groups),
            tuple(sorted(added)),
            source_setting,
            setting_moved,
        )

    def move_card_back(self, owner_id: str, source_card_id: str, target_card_id: str, moved: MovedRelations) -> None:
        with self._db.connection() as conn:
            if moved.log_ids:
                conn.execute(
                    "UPDATE contact_logs SET card_id = %s WHERE owner_id = %s AND card_id = %s AND id = ANY(%s::uuid[])",
                    (source_card_id, owner_id, target_card_id, list(moved.log_ids)),
                )
            if moved.added_groups:
                conn.execute(
                    "DELETE FROM card_relations WHERE owner_id = %s AND card_id = %s AND group_id = ANY(%s::uuid[])",
                    (owner_id, target_card_id, list(moved.added_groups)),
                )
            if moved.source_groups:
                # 그사이 지운 분류는 되살리지 않는다
                conn.execute(
                    "INSERT INTO card_relations (owner_id, card_id, group_id) "
                    "SELECT owner_id, %s, id FROM relation_groups WHERE owner_id = %s AND id = ANY(%s::uuid[]) "
                    "ON CONFLICT DO NOTHING",
                    (source_card_id, owner_id, list(moved.source_groups)),
                )
            s = moved.source_setting
            if moved.setting_moved and s is not None:
                # 합친 뒤 남길 명함에서 설정을 바꿨으면 그 설정은 사용자 것이므로 남긴다
                conn.execute(
                    "DELETE FROM relation_settings WHERE owner_id = %s AND card_id = %s "
                    "AND interval_days IS NOT DISTINCT FROM %s AND notify = %s "
                    "AND snooze_until IS NOT DISTINCT FROM %s",
                    (owner_id, target_card_id, s.interval_days, s.notify.value, s.snooze_until),
                )
            if s is not None:
                conn.execute(
                    "INSERT INTO relation_settings (owner_id, card_id, interval_days, notify, snooze_until) "
                    "VALUES (%s, %s, %s, %s, %s) ON CONFLICT (owner_id, card_id) DO UPDATE SET "
                    "interval_days = EXCLUDED.interval_days, notify = EXCLUDED.notify, "
                    "snooze_until = EXCLUDED.snooze_until",
                    (owner_id, source_card_id, s.interval_days, s.notify.value, s.snooze_until),
                )

    def forget_card(self, owner_id: str, card_id: str) -> None:
        # 명함을 지우면 외래 키(ON DELETE CASCADE)로 함께 지워진다. 순서를 분명히 하려고 먼저 지운다
        with self._db.connection() as conn:
            conn.execute("DELETE FROM card_relations WHERE owner_id = %s AND card_id = %s", (owner_id, card_id))
            conn.execute("DELETE FROM contact_logs WHERE owner_id = %s AND card_id = %s", (owner_id, card_id))
            conn.execute("DELETE FROM relation_settings WHERE owner_id = %s AND card_id = %s", (owner_id, card_id))

    def erase_owner(self, owner_id: str) -> None:
        with self._db.connection() as conn:
            conn.execute("DELETE FROM card_relations WHERE owner_id = %s", (owner_id,))
            conn.execute("DELETE FROM contact_logs WHERE owner_id = %s", (owner_id,))
            conn.execute("DELETE FROM relation_settings WHERE owner_id = %s", (owner_id,))
            conn.execute("DELETE FROM relation_groups WHERE owner_id = %s", (owner_id,))
            conn.execute("DELETE FROM relation_preferences WHERE user_id = %s", (owner_id,))
