"""메모리 저장소. 개발과 테스트용이며 서버를 끄면 내용이 사라진다.

PostgreSQL에서는 명함을 지우면 외래 키로 연결·기록·설정이 함께 지워진다. 메모리에서는 명함 모듈이
forget_card를 불러 같은 결과를 낸다.
"""

import threading
from dataclasses import replace
from datetime import date

from namecard_server.relations.domain import (
    Channel,
    ContactLog,
    Group,
    MovedRelations,
    PersonSetting,
    Preferences,
    with_card,
)


class InMemoryRelationRepository:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._prefs: dict[str, Preferences] = {}
        self._groups: dict[str, Group] = {}
        self._links: set[tuple[str, str, str]] = set()  # (주인, 명함, 분류)
        self._logs: dict[str, ContactLog] = {}
        self._settings: dict[tuple[str, str], PersonSetting] = {}

    # --- 기본 설정 ---

    def get_preferences(self, owner_id: str) -> Preferences | None:
        with self._lock:
            return self._prefs.get(owner_id)

    def put_preferences(self, owner_id: str, prefs: Preferences) -> None:
        with self._lock:
            self._prefs[owner_id] = prefs

    def lock_preferences(self, owner_id: str) -> Preferences:
        with self._lock:
            return self._prefs.setdefault(owner_id, Preferences())

    # --- 분류 ---

    def list_groups(self, owner_id: str) -> list[Group]:
        with self._lock:
            return [g for g in self._groups.values() if g.owner_id == owner_id]

    def add_group(self, group: Group) -> None:
        with self._lock:
            self._groups[group.id] = group

    def update_group(self, group: Group) -> bool:
        with self._lock:
            old = self._groups.get(group.id)
            if old is None or old.owner_id != group.owner_id:
                return False
            self._groups[group.id] = group
            return True

    def delete_group(self, owner_id: str, group_id: str) -> bool:
        with self._lock:
            group = self._groups.get(group_id)
            if group is None or group.owner_id != owner_id:
                return False
            gone = {group_id} | {g.id for g in self._groups.values() if g.parent_id == group_id}
            for gid in gone:
                self._groups.pop(gid, None)
            self._links = {link for link in self._links if link[2] not in gone}
            return True

    def group_card_counts(self, owner_id: str) -> dict[str, int]:
        with self._lock:
            counts: dict[str, int] = {}
            for owner, _card, gid in self._links:
                if owner == owner_id:
                    counts[gid] = counts.get(gid, 0) + 1
            return counts

    def card_groups(self, owner_id: str, card_id: str | None = None) -> dict[str, list[str]]:
        with self._lock:
            out: dict[str, list[str]] = {}
            for owner, card, gid in sorted(self._links):
                if owner == owner_id and (card_id is None or card == card_id):
                    out.setdefault(card, []).append(gid)
            return out

    def set_card_groups(self, owner_id: str, card_id: str, group_ids: list[str]) -> None:
        with self._lock:
            self._links = {link for link in self._links if not (link[0] == owner_id and link[1] == card_id)}
            self._links |= {(owner_id, card_id, gid) for gid in group_ids}

    # --- 연락 기록 ---

    def add_logs(self, logs: list[ContactLog]) -> list[ContactLog]:
        with self._lock:
            out = []
            for log in logs:
                existing = self._logs.get(log.id)
                if existing is None:
                    self._logs[log.id] = log
                    out.append(log)
                elif existing.owner_id == log.owner_id:
                    out.append(existing)
                # 남의 번호와 겹치면(사실상 없음) 조용히 건너뛴다. 남의 기록을 돌려주지 않는다
            return out

    def delete_log(self, owner_id: str, log_id: str) -> bool:
        with self._lock:
            log = self._logs.get(log_id)
            if log is None or log.owner_id != owner_id:
                return False
            del self._logs[log_id]
            return True

    def logs_for_card(self, owner_id: str, card_id: str) -> list[ContactLog]:
        with self._lock:
            found = [x for x in self._logs.values() if x.owner_id == owner_id and x.card_id == card_id]
        return sorted(found, key=lambda x: (x.contacted_on, x.created_at, x.id), reverse=True)

    def last_contacts(self, owner_id: str) -> dict[str, date]:
        with self._lock:
            out: dict[str, date] = {}
            for x in self._logs.values():
                if x.owner_id != owner_id or x.channel == Channel.NOTICE:
                    continue
                if x.card_id not in out or x.contacted_on > out[x.card_id]:
                    out[x.card_id] = x.contacted_on
            return out

    # --- 사람별 설정 ---

    def get_setting(self, owner_id: str, card_id: str) -> PersonSetting | None:
        with self._lock:
            return self._settings.get((owner_id, card_id))

    def put_setting(self, owner_id: str, setting: PersonSetting) -> None:
        with self._lock:
            if setting.is_default:
                self._settings.pop((owner_id, setting.card_id), None)
            else:
                self._settings[(owner_id, setting.card_id)] = setting

    def settings(self, owner_id: str) -> dict[str, PersonSetting]:
        with self._lock:
            return {card: s for (owner, card), s in self._settings.items() if owner == owner_id}

    # --- 명함 합치기·삭제, 계정 삭제 ---

    def move_card(self, owner_id: str, source_card_id: str, target_card_id: str) -> MovedRelations:
        with self._lock:
            log_ids = []
            for log in list(self._logs.values()):
                if log.owner_id == owner_id and log.card_id == source_card_id:
                    self._logs[log.id] = replace(log, card_id=target_card_id)
                    log_ids.append(log.id)
            source_groups = sorted(g for o, c, g in self._links if o == owner_id and c == source_card_id)
            target_groups = {g for o, c, g in self._links if o == owner_id and c == target_card_id}
            added = [g for g in source_groups if g not in target_groups]
            self._links |= {(owner_id, target_card_id, g) for g in added}
            source_setting = self._settings.get((owner_id, source_card_id))
            moved_setting = source_setting is not None and (owner_id, target_card_id) not in self._settings
            if moved_setting and source_setting is not None:
                self._settings[(owner_id, target_card_id)] = with_card(source_setting, target_card_id)
            # 지울 명함의 연결과 설정은 비운다(PostgreSQL은 명함을 지울 때 외래 키로 지워진다). 되돌리면 기록으로 되살린다
            self._links = {link for link in self._links if not (link[0] == owner_id and link[1] == source_card_id)}
            self._settings.pop((owner_id, source_card_id), None)
            return MovedRelations(tuple(sorted(log_ids)), tuple(source_groups), tuple(added), source_setting, moved_setting)

    def move_card_back(self, owner_id: str, source_card_id: str, target_card_id: str, moved: MovedRelations) -> None:
        with self._lock:
            for log_id in moved.log_ids:
                log = self._logs.get(log_id)
                if log is not None and log.owner_id == owner_id and log.card_id == target_card_id:
                    self._logs[log_id] = replace(log, card_id=source_card_id)
            existing = {g.id for g in self._groups.values() if g.owner_id == owner_id}
            self._links -= {(owner_id, target_card_id, g) for g in moved.added_groups}
            self._links |= {(owner_id, source_card_id, g) for g in moved.source_groups if g in existing}
            current = self._settings.get((owner_id, target_card_id))
            if moved.setting_moved and moved.source_setting is not None and current is not None:
                # 합친 뒤 남길 명함에서 설정을 바꿨으면 그 설정은 사용자 것이므로 남긴다
                if with_card(current, "") == with_card(moved.source_setting, ""):
                    self._settings.pop((owner_id, target_card_id), None)
            if moved.source_setting is not None:
                self._settings[(owner_id, source_card_id)] = with_card(moved.source_setting, source_card_id)

    def forget_card(self, owner_id: str, card_id: str) -> None:
        with self._lock:
            self._links = {link for link in self._links if not (link[0] == owner_id and link[1] == card_id)}
            self._logs = {k: v for k, v in self._logs.items() if not (v.owner_id == owner_id and v.card_id == card_id)}
            self._settings.pop((owner_id, card_id), None)

    def erase_owner(self, owner_id: str) -> None:
        with self._lock:
            self._prefs.pop(owner_id, None)
            self._groups = {k: g for k, g in self._groups.items() if g.owner_id != owner_id}
            self._links = {link for link in self._links if link[0] != owner_id}
            self._logs = {k: v for k, v in self._logs.items() if v.owner_id != owner_id}
            self._settings = {k: v for k, v in self._settings.items() if k[0] != owner_id}
