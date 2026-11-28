"""인맥 관리 테스트: 관계 분류, 명함에 분류 붙이기, 연락 기록, 알림 설정, 명함 화면 숫자, 폰 계산 자료,
명함 합치기·되돌리기·삭제와 계정 삭제 연동, 주소. 메모리와 PostgreSQL 저장소를 같은 시험으로 돌린다."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from test_repository_contract import U1, U2, _empty_pg_store, pg_database  # noqa: F401

from namecard_server.cards.application import CardService
from namecard_server.cards.domain import CardFields, MergeRequest
from namecard_server.cards.infra.memory import (
    InMemoryCardRepository,
    InMemoryProcessedRequests,
)
from namecard_server.main import create_app
from namecard_server.meetings.application import MeetingService
from namecard_server.meetings.domain import MeetingDraft
from namecard_server.meetings.infra.memory import (
    InMemoryMeetingRepository,
    InMemoryMeetingRequests,
)
from namecard_server.meetings.infra.postgres import (
    PostgresMeetingRepository,
    PostgresMeetingRequests,
)
from namecard_server.relations.application import LogEntry, RelationService
from namecard_server.relations.domain import (
    Channel,
    ContactLog,
    ContactLogNotFound,
    GroupNotFound,
    Notify,
    PersonSetting,
    RelationCardNotFound,
    RelationValidationError,
    Source,
    card_stats,
)
from namecard_server.relations.infra.memory import InMemoryRelationRepository
from namecard_server.relations.infra.postgres import PostgresRelationRepository
from namecard_server.shared.config import Settings
from namecard_server.shared.db import PostgresDatabase

# 한국 시간 2026-12-01 14:00
T0 = datetime(2026, 12, 1, 5, 0, tzinfo=UTC)
TODAY = date(2026, 12, 1)


@dataclass
class Services:
    cards: CardService
    meetings: MeetingService
    relations: RelationService
    db: PostgresDatabase | None


@pytest.fixture(params=["memory", "postgres"])
def svc(request: pytest.FixtureRequest) -> Services:
    ticks = iter(range(1_000_000))
    clock: Callable[[], datetime] = lambda: T0 + timedelta(seconds=next(ticks))  # noqa: E731
    if request.param == "memory":
        cards = CardService(InMemoryCardRepository(), InMemoryProcessedRequests(), clock=clock)
        meetings = MeetingService(InMemoryMeetingRepository(), InMemoryMeetingRequests(), cards, clock=clock)
        relations = RelationService(InMemoryRelationRepository(), cards, meetings, clock=clock)
        db = None
    else:
        db = request.getfixturevalue("pg_database")
        store = _empty_pg_store(db)
        cards = CardService(store.cards, store.processed, clock=clock, transaction=db.transaction)
        meetings = MeetingService(
            PostgresMeetingRepository(db), PostgresMeetingRequests(db), cards, clock=clock, transaction=db.transaction
        )
        relations = RelationService(
            PostgresRelationRepository(db), cards, meetings, clock=clock, transaction=db.transaction
        )
    cards.attach_links(meetings)
    cards.attach_links(relations, "relations")
    return Services(cards, meetings, relations, db)


def card(s: Services, name: str, owner: str = U1, **fields: Any) -> str:
    return s.cards.register(owner, CardFields(name=name, **fields)).id


def log(card_id: str, on: date, channel: Channel = Channel.CALL, source: Source | None = None) -> LogEntry:
    if source is None:
        source = Source.NOTICE if channel == Channel.NOTICE else Source.MANUAL
    return LogEntry(str(uuid4()), card_id, on, channel, source)


def meeting(s: Services, on_days: int, *attendees: str, owner: str = U1) -> None:
    start = T0 + timedelta(days=on_days)
    s.meetings.create(owner, MeetingDraft("회의", start, start + timedelta(hours=1), "Asia/Seoul", attendee_ids=attendees))


def group_id(s: Services, name: str, parent: str | None = None, owner: str = U1) -> str:
    groups = s.relations.groups(owner).groups
    parent_id = None if parent is None else next(g.id for g in groups if g.name == parent and g.parent_id is None)
    return next(g.id for g in groups if g.name == name and g.parent_id == parent_id)


# --- 분류 ---


def test_default_groups_are_created_once(svc: Services):
    view = svc.relations.groups(U1)
    tops = [g.name for g in view.groups if g.parent_id is None]
    assert tops == ["동창", "거래처", "친인척", "파트너"]
    alumni = group_id(svc, "동창")
    assert [g.name for g in view.groups if g.parent_id == alumni] == ["초등", "중등", "고등", "대학", "대학원"]
    assert len(view.groups) == 4 + 5 + 3 + 4 + 2
    # 지운 기본 분류는 다시 열어도 되살아나지 않는다
    svc.relations.delete_group(U1, alumni)
    again = svc.relations.groups(U1)
    assert "동창" not in [g.name for g in again.groups]
    assert len(again.groups) == 18 - 6
    # 다른 사용자는 따로 받는다
    assert len(svc.relations.groups(U2).groups) == 18


def test_add_rename_and_two_level_limit(svc: Services):
    club = svc.relations.add_group(U1, "  등산   모임 ")
    assert club.name == "등산 모임" and club.parent_id is None
    sub = svc.relations.add_group(U1, "주말반", club.id)
    with pytest.raises(RelationValidationError):
        svc.relations.add_group(U1, "더 아래", sub.id)  # 세 단계는 안 된다
    with pytest.raises(RelationValidationError):
        svc.relations.add_group(U1, "등산 모임")  # 큰 분류끼리 같은 이름
    with pytest.raises(RelationValidationError):
        svc.relations.add_group(U1, "주말반", club.id)  # 같은 큰 분류 안 같은 이름
    # 다른 큰 분류 아래라면 같은 이름이 된다
    svc.relations.add_group(U1, "회사", group_id(svc, "거래처"))
    with pytest.raises(RelationValidationError):
        svc.relations.update_group(U1, sub.id, name="")
    renamed = svc.relations.update_group(U1, sub.id, name="평일반", interval_days=30, notify=Notify.ON)
    assert (renamed.name, renamed.interval_days, renamed.notify) == ("평일반", 30, Notify.ON)
    cleared = svc.relations.update_group(U1, sub.id, interval_days=None)
    assert cleared.interval_days is None and cleared.notify == Notify.ON
    with pytest.raises(RelationValidationError):
        svc.relations.update_group(U1, sub.id, interval_days=0)
    # 남의 분류는 없는 것과 같다
    with pytest.raises(GroupNotFound):
        svc.relations.update_group(U2, sub.id, name="남의 것")
    with pytest.raises(GroupNotFound):
        svc.relations.add_group(U2, "남의 아래", club.id)


def test_delete_parent_removes_children_and_card_links(svc: Services):
    a, b = card(svc, "김민수"), card(svc, "이영희")
    trade, buy = group_id(svc, "거래처"), group_id(svc, "구매", "거래처")
    family = group_id(svc, "친인척")
    svc.relations.set_card_groups(U1, a, [buy, family])
    svc.relations.set_card_groups(U1, b, [trade])
    counts = svc.relations.groups(U1).card_counts
    assert counts[buy] == 1 and counts[trade] == 1 and counts[family] == 1
    svc.relations.delete_group(U1, trade)
    ids = {g.id for g in svc.relations.groups(U1).groups}
    assert trade not in ids and buy not in ids
    assert svc.relations.card_view(U1, a).group_ids == [family]
    assert svc.relations.card_view(U1, b).group_ids == []
    # 명함은 남는다
    assert len(svc.cards.list_mine(U1)) == 2
    with pytest.raises(GroupNotFound):
        svc.relations.delete_group(U1, trade)


def test_set_card_groups_checks_owner_and_card(svc: Services):
    a = card(svc, "김민수")
    mine = group_id(svc, "동창")
    other = group_id(svc, "동창", owner=U2)
    with pytest.raises(GroupNotFound):
        svc.relations.set_card_groups(U1, a, [other])
    with pytest.raises(RelationCardNotFound):
        svc.relations.set_card_groups(U2, a, [other])  # 남의 명함
    assert svc.relations.set_card_groups(U1, a, [mine, mine]) == [mine]
    assert svc.relations.set_card_groups(U1, a, []) == []


# --- 연락 기록과 숫자 ---


def test_logs_are_idempotent_and_cancelable(svc: Services):
    a = card(svc, "김민수")
    entry = log(a, TODAY, Channel.CALL, Source.BUTTON)
    first = svc.relations.add_logs(U1, [entry])
    again = svc.relations.add_logs(U1, [entry])
    assert [x.id for x in first] == [x.id for x in again] == [entry.id]
    assert len(svc.relations.card_view(U1, a).recent_logs) == 1
    svc.relations.delete_log(U1, entry.id)
    assert svc.relations.card_view(U1, a).recent_logs == []
    with pytest.raises(ContactLogNotFound):
        svc.relations.delete_log(U1, entry.id)


def test_log_validation(svc: Services):
    a = card(svc, "김민수")
    with pytest.raises(RelationValidationError):
        svc.relations.add_logs(U1, [log(a, TODAY + timedelta(days=2))])  # 앞으로의 날짜
    with pytest.raises(RelationValidationError):
        svc.relations.add_logs(U1, [log(a, TODAY, Channel.NOTICE, Source.MANUAL)])  # 공지는 공지 기록으로만
    with pytest.raises(RelationValidationError):
        svc.relations.add_logs(U1, [LogEntry("not-uuid", a, TODAY, Channel.CALL, Source.MANUAL)])
    with pytest.raises(RelationCardNotFound):
        svc.relations.add_logs(U2, [log(a, TODAY)])  # 남의 명함
    # 내일 날짜 하루는 받는다(폰과 서버 날짜 차이)
    svc.relations.add_logs(U1, [log(a, TODAY + timedelta(days=1))])


def test_card_view_stats_count_past_meetings_and_skip_notices(svc: Services):
    a, b = card(svc, "김민수"), card(svc, "이영희")
    svc.relations.add_logs(
        U1,
        [
            log(a, TODAY - timedelta(days=10), Channel.CALL),
            log(a, TODAY - timedelta(days=100), Channel.SMS),
            log(a, TODAY - timedelta(days=400), Channel.EMAIL),
            log(a, TODAY - timedelta(days=1), Channel.NOTICE),
        ],
    )
    meeting(svc, -20, a, b)
    meeting(svc, 5, a)  # 앞으로의 회의는 날짜가 지나야 센다
    view = svc.relations.card_view(U1, a)
    s = view.stats
    assert s.last_contact_on == TODAY - timedelta(days=10)  # 공지(어제)는 빼고
    assert s.meeting_count == 1
    assert s.contacts_3m == {"call": 1, "meeting": 1}
    assert s.contacts_12m == {"call": 1, "sms": 1, "meeting": 1}
    assert s.notice_count == 1
    assert len(view.recent_logs) == 4
    assert svc.relations.card_view(U1, b).stats.last_contact_on == TODAY - timedelta(days=20)


def test_card_stats_pure():
    logs = [ContactLog("1", U1, "c", TODAY, Channel.NOTICE, Source.NOTICE, T0)]
    stats = card_stats(logs, [], TODAY)
    assert stats.last_contact_on is None and stats.notice_count == 1 and stats.contacts_12m == {}


# --- 알림 설정과 계산 자료 ---


def test_preferences_enable_records_date(svc: Services):
    prefs = svc.relations.preferences(U1)
    assert (prefs.enabled, prefs.default_interval_days, prefs.enabled_on) == (False, 90, None)
    on = svc.relations.update_preferences(U1, enabled=True, default_interval_days=60)
    assert (on.enabled, on.default_interval_days, on.enabled_on) == (True, 60, TODAY)
    off = svc.relations.update_preferences(U1, enabled=False)
    assert off.enabled is False and off.default_interval_days == 60
    with pytest.raises(RelationValidationError):
        svc.relations.update_preferences(U1, default_interval_days=0)


def test_person_setting_set_and_clear(svc: Services):
    a = card(svc, "김민수")
    s = svc.relations.update_setting(U1, a, interval_days=30, notify=Notify.OFF, snooze_until=TODAY + timedelta(days=7))
    assert s == PersonSetting(a, 30, Notify.OFF, TODAY + timedelta(days=7))
    s = svc.relations.update_setting(U1, a, notify=Notify.ON)
    assert s.interval_days == 30 and s.notify == Notify.ON
    cleared = svc.relations.update_setting(U1, a, interval_days=None, notify=Notify.FOLLOW, snooze_until=None)
    assert cleared.is_default
    assert svc.relations.digest(U1).cards[0].setting.is_default
    with pytest.raises(RelationCardNotFound):
        svc.relations.update_setting(U2, a, notify=Notify.ON)
    if svc.db is not None:
        with svc.db.connection() as conn:
            assert conn.execute("SELECT count(*) AS n FROM relation_settings").fetchone()["n"] == 0


def test_digest_gives_last_contact_from_logs_and_meetings(svc: Services):
    a, b, c = card(svc, "김민수", company="가나"), card(svc, "이영희"), card(svc, "박철수")
    svc.relations.add_logs(U1, [log(a, TODAY - timedelta(days=50)), log(b, TODAY - timedelta(days=3), Channel.NOTICE)])
    meeting(svc, -30, a)
    meeting(svc, 10, b)
    family = group_id(svc, "친인척")
    svc.relations.set_card_groups(U1, c, [family])
    d = svc.relations.digest(U1)
    assert d.today == TODAY and len(d.groups) == 18
    by_id = {x.card_id: x for x in d.cards}
    assert by_id[a].last_contact_on == TODAY - timedelta(days=30) and by_id[a].company == "가나"
    assert by_id[b].last_contact_on is None  # 공지와 앞으로의 회의는 빼고
    assert by_id[c].group_ids == [family] and by_id[c].created_on == TODAY
    assert [x.card_id for x in svc.relations.digest(U2).cards] == []


# --- 명함 합치기·되돌리기·삭제, 계정 삭제 ---


def _merge(s: Services, keep: str, drop: str, key: str):
    first, second = s.cards.get(U1, keep), s.cards.get(U1, drop)
    return s.cards.merge(U1, MergeRequest(first.id, first.version, second.id, second.version), key)


def test_merge_moves_logs_groups_settings_and_undo_restores(svc: Services):
    a, b = card(svc, "김민수", company="가"), card(svc, "김민수", company="나")
    g1, g2, g3 = group_id(svc, "동창"), group_id(svc, "거래처"), group_id(svc, "친인척")
    svc.relations.set_card_groups(U1, a, [g1, g2])
    svc.relations.set_card_groups(U1, b, [g2, g3])
    svc.relations.add_logs(U1, [log(a, TODAY - timedelta(days=40)), log(b, TODAY - timedelta(days=5))])
    svc.relations.update_setting(U1, b, interval_days=14)
    meeting(svc, -2, b)

    result = _merge(svc, a, b, "merge-1")
    view = svc.relations.card_view(U1, a)
    assert sorted(view.group_ids) == sorted([g1, g2, g3])
    assert len(view.recent_logs) == 2 and view.stats.last_contact_on == TODAY - timedelta(days=2)
    assert view.setting.interval_days == 14  # 남길 명함에 설정이 없어 옮겨 왔다

    svc.cards.undo_merge(U1, result.merge_id, "undo-1")
    a_view, b_view = svc.relations.card_view(U1, a), svc.relations.card_view(U1, b)
    assert sorted(a_view.group_ids) == sorted([g1, g2])
    assert sorted(b_view.group_ids) == sorted([g2, g3])
    assert [x.contacted_on for x in a_view.recent_logs] == [TODAY - timedelta(days=40)]
    assert [x.contacted_on for x in b_view.recent_logs] == [TODAY - timedelta(days=5)]
    assert a_view.setting.is_default and b_view.setting.interval_days == 14


def test_merge_keeps_target_setting(svc: Services):
    a, b = card(svc, "김민수", company="가"), card(svc, "김민수", company="나")
    svc.relations.update_setting(U1, a, notify=Notify.OFF)
    svc.relations.update_setting(U1, b, interval_days=14)
    result = _merge(svc, a, b, "merge-2")
    assert svc.relations.card_view(U1, a).setting == PersonSetting(a, None, Notify.OFF, None)
    svc.cards.undo_merge(U1, result.merge_id, "undo-2")
    assert svc.relations.card_view(U1, a).setting.notify == Notify.OFF
    assert svc.relations.card_view(U1, b).setting.interval_days == 14


def test_undo_keeps_setting_changed_after_merge(svc: Services):
    a, b = card(svc, "김민수", company="가"), card(svc, "김민수", company="나")
    svc.relations.update_setting(U1, b, interval_days=14)
    result = _merge(svc, a, b, "merge-3")
    svc.relations.update_setting(U1, a, interval_days=30)  # 합친 뒤 사용자가 바꿈
    svc.cards.undo_merge(U1, result.merge_id, "undo-3")
    assert svc.relations.card_view(U1, a).setting.interval_days == 30
    assert svc.relations.card_view(U1, b).setting.interval_days == 14


def test_card_over_group_limit_after_merge_can_still_be_reduced(svc: Services):
    a, b = card(svc, "김민수", company="가"), card(svc, "김민수", company="나")
    ids = [svc.relations.add_group(U1, f"분류{i}").id for i in range(40)]
    svc.relations.set_card_groups(U1, a, ids[:25])
    svc.relations.set_card_groups(U1, b, ids[15:40])
    _merge(svc, a, b, "merge-4")
    merged = svc.relations.card_view(U1, a).group_ids
    assert len(merged) == 40
    with pytest.raises(RelationValidationError):
        svc.relations.set_card_groups(U1, b2 := card(svc, "이영희"), ids[:31])
    assert svc.relations.card_view(U1, b2).group_ids == []
    assert len(svc.relations.set_card_groups(U1, a, merged[:35])) == 35


def test_deleting_card_removes_its_relations(svc: Services):
    a, b = card(svc, "김민수"), card(svc, "이영희")
    g = group_id(svc, "동창")
    for c in (a, b):
        svc.relations.set_card_groups(U1, c, [g])
        svc.relations.add_logs(U1, [log(c, TODAY)])
        svc.relations.update_setting(U1, c, interval_days=10)
    svc.cards.delete(U1, a)
    assert svc.relations.groups(U1).card_counts[g] == 1
    assert [x.card_id for x in svc.relations.digest(U1).cards] == [b]
    if svc.db is not None:
        with svc.db.connection() as conn:
            for table in ("card_relations", "contact_logs", "relation_settings"):
                n = conn.execute(f"SELECT count(*) AS n FROM {table} WHERE card_id = %s", (a,)).fetchone()["n"]
                assert n == 0, table


def test_erasing_owner_removes_relations_only_for_that_user(svc: Services):
    a, b = card(svc, "김민수"), card(svc, "이영희", owner=U2)
    svc.relations.set_card_groups(U1, a, [group_id(svc, "동창")])
    svc.relations.set_card_groups(U2, b, [group_id(svc, "동창", owner=U2)])
    svc.relations.add_logs(U1, [log(a, TODAY)])
    svc.relations.add_logs(U2, [log(b, TODAY)])
    svc.cards.erase_owner(U1)
    assert svc.relations.digest(U2).cards[0].last_contact_on == TODAY
    if svc.db is not None:
        with svc.db.connection() as conn:
            for table, col in (
                ("relation_groups", "owner_id"),
                ("relation_preferences", "user_id"),
                ("card_relations", "owner_id"),
                ("contact_logs", "owner_id"),
            ):
                n = conn.execute(f"SELECT count(*) AS n FROM {table} WHERE {col} = %s", (U1,)).fetchone()["n"]
                assert n == 0, table
    else:
        # 다시 열면 기본 분류를 새로 받는다(지운 기록이 남지 않았다)
        assert len(svc.relations.groups(U1).groups) == 18


# --- 주소 ---


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app(Settings(environment="dev", database_url=None)))


H = {"X-Dev-User": U1}


def test_api_flow(client: TestClient):
    card_id = client.post("/cards", json={"name": "홍길동"}, headers=H).json()["id"]
    groups = client.get("/relations/groups", headers=H).json()
    assert groups["preferences"] == {"enabled": False, "default_interval_days": 90, "enabled_on": None}
    top = next(g for g in groups["groups"] if g["name"] == "거래처")

    created = client.post("/relations/groups", json={"name": "도매", "parent_id": top["id"]}, headers=H)
    assert created.status_code == 201
    sub = created.json()
    assert client.post("/relations/groups", json={"name": "더", "parent_id": sub["id"]}, headers=H).status_code == 422

    patched = client.patch(f"/relations/groups/{sub['id']}", json={"interval_days": 30, "notify": "on"}, headers=H)
    assert patched.json()["interval_days"] == 30
    cleared = client.patch(f"/relations/groups/{sub['id']}", json={"interval_days": None}, headers=H)
    assert cleared.json()["interval_days"] is None and cleared.json()["notify"] == "on"
    assert client.patch(f"/relations/groups/{sub['id']}", json={"name": None}, headers=H).status_code == 422

    assert client.put(f"/relations/cards/{card_id}/groups", json={"group_ids": [sub["id"]]}, headers=H).json() == [
        sub["id"]
    ]
    log_id = str(uuid4())
    entry = {"id": log_id, "card_id": card_id, "contacted_on": "2026-11-20", "channel": "call", "source": "button"}
    assert client.post("/relations/contacts", json={"entries": [entry]}, headers=H).status_code == 201
    view = client.get(f"/relations/cards/{card_id}", headers=H).json()
    assert view["group_ids"] == [sub["id"]] and view["stats"]["last_contact_on"] == "2026-11-20"

    setting = client.patch(f"/relations/cards/{card_id}/setting", json={"notify": "off", "snooze_until": "2026-12-31"}, headers=H)
    assert setting.json() == {"interval_days": None, "notify": "off", "snooze_until": "2026-12-31"}
    prefs = client.patch("/relations/preferences", json={"enabled": True}, headers=H).json()
    assert prefs["enabled"] is True and prefs["enabled_on"] is not None

    digest = client.get("/relations/digest", headers=H).json()
    assert digest["cards"][0]["card_id"] == card_id and digest["cards"][0]["setting"]["notify"] == "off"

    assert client.delete(f"/relations/contacts/{log_id}", headers=H).status_code == 204
    assert client.delete(f"/relations/contacts/{log_id}", headers=H).status_code == 404
    assert client.delete(f"/relations/groups/{top['id']}", headers=H).status_code == 204
    assert client.get(f"/relations/cards/{card_id}", headers=H).json()["group_ids"] == []
    assert client.get("/relations/cards/nope", headers=H).status_code == 404
    other = {"X-Dev-User": U2}
    assert client.put(f"/relations/cards/{card_id}/groups", json={"group_ids": []}, headers=other).status_code == 404
