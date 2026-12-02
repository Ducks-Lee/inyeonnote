"""명함 교환 테스트: 내 전자명함과 공개 칸, 웹 명함 주소 값, 교환 요청·승인·거절·기한, 같은 두 사람 요청 합치기,
요청 횟수 제한, 계정 삭제, 공개하지 않은 칸이 어떤 응답에도 나가지 않는지. 메모리와 PostgreSQL 저장소를 같은 시험으로 돌린다."""

import io
import re
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta

import pytest
from PIL import Image
from fastapi.testclient import TestClient
from test_repository_contract import U1, U2, U3, _empty_pg_store, pg_database  # noqa: F401

from namecard_server.cards.application import CardService
from namecard_server.cards.domain import CardValidationError
from namecard_server.cards.infra.memory import InMemoryCardRepository, InMemoryProcessedRequests
from namecard_server.exchanges import api as exchange_api
from namecard_server.exchanges.application import ExchangeService
from namecard_server.exchanges.domain import (
    DEFAULT_PUBLIC,
    MAX_PHOTO_UPLOAD_BYTES,
    MAX_REQUESTS_PER_WINDOW,
    PHOTO_EDGE,
    CardContent,
    Channel,
    ExchangeChanged,
    ExchangeClosed,
    ExchangeNotFound,
    ExchangeValidationError,
    LinkNotFound,
    MyCardChanged,
    MyCardRequired,
    PhotoNotFound,
    PhotoRejected,
    SelfExchange,
    Status,
    TooManyRequests,
    check_photo_upload,
    checked_public_fields,
    only_public,
    sniff_photo_type,
    to_vcard,
)
from namecard_server.exchanges.infra.memory import InMemoryExchangeRepository
from namecard_server.exchanges.infra.photo import PillowPhotoProcessor
from namecard_server.exchanges.infra.postgres import PostgresExchangeRepository
from namecard_server.main import create_app
from namecard_server.meetings.application import MeetingService
from namecard_server.meetings.infra.memory import InMemoryMeetingRepository, InMemoryMeetingRequests
from namecard_server.meetings.infra.postgres import PostgresMeetingRepository, PostgresMeetingRequests
from namecard_server.relations.application import RelationService
from namecard_server.relations.domain import Channel as LogChannel
from namecard_server.relations.domain import Source as LogSource
from namecard_server.relations.infra.memory import InMemoryRelationRepository
from namecard_server.relations.infra.postgres import PostgresRelationRepository
from namecard_server.shared.config import Settings

T0 = datetime(2026, 12, 1, 5, 0, tzinfo=UTC)

# 공개하지 않을 값. 어떤 응답에도 나오면 안 된다(실제 번호처럼 보이지 않게 가운데 자리를 0으로 시작)
SECRET_PHONE = "010-0987-6543"
SECRET_EMAIL = "hidden-a@example.com"
SECRET_ADDRESS = "비공개시 비공개로 1"
SECRET_CAREER = "비공개 경력 문장"

A_CARD = CardContent(
    name="김교환",
    company="가나다상사",
    department="영업부",
    title="과장",
    phones=(SECRET_PHONE,),
    email=SECRET_EMAIL,
    address=SECRET_ADDRESS,
    website="https://example.com/a",
    career=SECRET_CAREER,
    interests="등산",
)
B_CARD = CardContent(
    name="이요청",
    company="라마바전자",
    title="대리",
    phones=("010-0234-5678",),
    email="b@example.com",
    career="반도체 영업 5년",
)


@dataclass
class Clock:
    now: datetime = T0

    def __call__(self) -> datetime:
        return self.now


@dataclass
class World:
    ex: ExchangeService
    cards: CardService
    relations: RelationService
    clock: Clock


@pytest.fixture(params=["memory", "postgres"])
def w(request: pytest.FixtureRequest) -> World:
    clock = Clock()
    if request.param == "memory":
        cards = CardService(InMemoryCardRepository(), InMemoryProcessedRequests(), clock=clock)
        meetings = MeetingService(InMemoryMeetingRepository(), InMemoryMeetingRequests(), cards, clock=clock)
        relations = RelationService(InMemoryRelationRepository(), cards, meetings, clock=clock)
        repo = InMemoryExchangeRepository()
        tx: Callable = nullcontext
    else:
        db = request.getfixturevalue("pg_database")
        store = _empty_pg_store(db)
        with db.connection() as conn:
            conn.execute("TRUNCATE my_cards, my_card_photos, exchange_requests")
        cards = CardService(store.cards, store.processed, clock=clock, transaction=db.transaction)
        meetings = MeetingService(
            PostgresMeetingRepository(db), PostgresMeetingRequests(db), cards, clock=clock, transaction=db.transaction
        )
        relations = RelationService(PostgresRelationRepository(db), cards, meetings, clock=clock, transaction=db.transaction)
        repo = PostgresExchangeRepository(db)
        tx = db.transaction
    cards.attach_links(meetings)
    cards.attach_links(relations, "relations")
    ex = ExchangeService(repo, cards, relations, clock=clock, transaction=tx, photos=PillowPhotoProcessor())
    return World(ex, cards, relations, clock)


def _both_cards(w: World) -> tuple[str, str]:
    a = w.ex.save_my_card(U1, A_CARD)
    w.ex.save_my_card(U2, B_CARD, list(DEFAULT_PUBLIC) + ["phones", "career"])
    return a.link_token, U2


# --- 도메인 규칙 ---


def test_only_public_blanks_everything_else():
    shown = only_public(A_CARD, ("name", "title"))
    assert shown == CardContent(name="김교환", title="과장")


def test_public_field_names_are_checked_and_ordered():
    assert checked_public_fields(["email", "name"]) == ("name", "email")
    with pytest.raises(ExchangeValidationError):
        checked_public_fields(["name", "memo"])


def test_vcard_escapes_and_skips_empty():
    text = to_vcard(CardContent(name="홍;길,동", phones=("010-0234-5678",), career="첫줄\n둘째줄"))
    assert "FN:홍\\;길\\,동\r\n" in text
    assert "TEL;TYPE=CELL:010-0234-5678" in text
    assert "NOTE:주요 경력: 첫줄\\n둘째줄" in text
    assert "EMAIL" not in text and "ORG" not in text
    assert text.startswith("BEGIN:VCARD\r\n") and text.endswith("END:VCARD\r\n")


# --- 내 전자명함 ---


def test_new_card_publishes_only_name_company_title(w: World):
    saved = w.ex.save_my_card(U1, A_CARD)
    assert saved.public_fields == DEFAULT_PUBLIC
    assert saved.public_content == CardContent(name="김교환", company="가나다상사", title="과장")
    assert len(saved.link_token) >= 32 and re.fullmatch(r"[A-Za-z0-9_-]+", saved.link_token)
    # 고칠 때 공개 칸을 안 보내면 그대로 둔다
    again = w.ex.save_my_card(U1, replace(A_CARD, title="부장"))
    assert again.public_fields == DEFAULT_PUBLIC and again.version == 2
    assert again.link_token == saved.link_token
    assert w.ex.my_card(U1) == again


def test_card_rules_follow_card_module(w: World):
    with pytest.raises(CardValidationError):
        w.ex.save_my_card(U1, CardContent(name="김", email="메일 아님"))
    with pytest.raises(ExchangeValidationError):
        w.ex.save_my_card(U1, CardContent(name="김", career="가" * 1001))
    # 공개 내용에 이름이나 회사가 하나는 있어야 받는 사람 명함 목록에 저장할 수 있다
    with pytest.raises(ExchangeValidationError):
        w.ex.save_my_card(U1, CardContent(name="김", company="회사"), ["title"])


def test_stale_version_is_rejected(w: World):
    w.ex.save_my_card(U1, A_CARD)
    w.ex.save_my_card(U1, A_CARD, expected_version=1)
    with pytest.raises(MyCardChanged):
        w.ex.save_my_card(U1, A_CARD, expected_version=1)


def test_renew_link_closes_old_link_at_once(w: World):
    old = w.ex.save_my_card(U1, A_CARD).link_token
    new = w.ex.renew_link(U1).link_token
    assert new != old
    with pytest.raises(LinkNotFound):
        w.ex.card_by_link(old)
    assert w.ex.card_by_link(new).user_id == U1
    with pytest.raises(MyCardRequired):
        w.ex.renew_link(U3)


# --- 교환 ---


def test_exchange_puts_public_cards_in_both_lists_and_logs(w: World):
    token, _ = _both_cards(w)
    req = w.ex.request_exchange(U2, token, Channel.QR)
    assert req.status == Status.PENDING and req.expires_at == T0 + timedelta(days=7)
    incoming = w.ex.incoming(U1)
    assert [r.id for r in incoming] == [req.id]
    assert incoming[0].requester_card == CardContent(
        name="이요청", company="라마바전자", title="대리", phones=("010-0234-5678",), career="반도체 영업 5년"
    )
    assert w.ex.incoming(U2) == []

    result = w.ex.approve(U1, req.id)
    assert result.request.status == Status.APPROVED
    a_list = w.cards.list_mine(U1)
    b_list = w.cards.list_mine(U2)
    assert [c.fields.name for c in a_list] == ["이요청"]
    assert [c.fields.name for c in b_list] == ["김교환"]
    got_a = b_list[0]
    # B가 받은 A의 명함에는 공개한 칸만 있다
    assert got_a.fields.phones == () and got_a.fields.email == "" and got_a.fields.address == ""
    assert got_a.fields.company == "가나다상사" and got_a.fields.title == "과장"
    assert got_a.notes == ()  # 경력·관심사를 공개하지 않았으니 메모도 없다
    # A가 받은 B 명함에는 공개한 경력이 메모로 붙는다
    assert [n.text for n in a_list[0].notes] == ["명함 교환으로 받은 정보\n주요 경력: 반도체 영업 5년"]
    # 양쪽 연락 기록에 수단 "교환"
    for owner, card_id in ((U1, a_list[0].id), (U2, got_a.id)):
        logs = w.relations.card_view(owner, card_id).recent_logs
        assert [(lg.channel, lg.source) for lg in logs] == [(LogChannel.EXCHANGE, LogSource.EXCHANGE)]
    assert w.ex.incoming(U1) == []
    # 같은 요청을 다시 승인해도 명함이 또 생기지 않는다
    again = w.ex.approve(U1, req.id)
    assert again.card_id == result.card_id and len(w.cards.list_mine(U1)) == 1


def test_duplicate_requests_collapse_into_one(w: World):
    token, _ = _both_cards(w)
    first = w.ex.request_exchange(U2, token, Channel.QR)
    w.clock.now = T0 + timedelta(days=3)
    w.ex.save_my_card(U2, replace(B_CARD, title="과장"))
    second = w.ex.request_exchange(U2, token, Channel.NFC)
    assert second.id == first.id
    assert second.expires_at == w.clock.now + timedelta(days=7)
    incoming = w.ex.incoming(U1)
    assert len(incoming) == 1 and incoming[0].requester_card.title == "과장" and incoming[0].channel == Channel.NFC


def test_hiding_a_field_also_hides_it_in_pending_requests(w: World):
    """요청을 보낸 뒤 칸을 비공개로 돌리면, 상대가 승인해도 그 칸은 저장되지 않는다. 다른 칸은 요청 때 내용 그대로다."""
    token, _ = _both_cards(w)
    req = w.ex.request_exchange(U2, token, Channel.QR)
    # 전화번호 공개를 끄면서 직함도 고쳤다
    w.ex.save_my_card(U2, replace(B_CARD, title="과장"), list(DEFAULT_PUBLIC) + ["career"])
    pending = w.ex.incoming(U1)[0]
    assert pending.requester_card.phones == ()
    assert pending.requester_card.title == "대리"  # 상대가 본 적 없는 새 내용은 넣지 않는다
    assert pending.requester_card.career == "반도체 영업 5년"
    assert pending.expires_at == req.expires_at  # 상대 화면의 승인이 막히지 않게 기한은 그대로
    w.ex.approve(U1, req.id, seen_expires_at=req.expires_at)
    assert w.cards.list_mine(U1)[0].fields.phones == ()


def test_hiding_reaches_request_kept_alive_past_thirty_days(w: World):
    """다시 요청해 기한만 늘어난 요청은 만든 날짜가 30일보다 오래돼도 숨긴 칸이 빠진다."""
    token, _ = _both_cards(w)
    for day in range(0, 36, 6):  # 6일마다 다시 요청해 승인 기다림 상태로 둔다
        w.clock.now = T0 + timedelta(days=day)
        w.ex.request_exchange(U2, token, Channel.QR)
    w.clock.now = T0 + timedelta(days=31)  # 처음 만든 지 30일이 넘었다. 30일째 다시 요청해 기한은 남아 있다
    w.ex.save_my_card(U2, B_CARD, list(DEFAULT_PUBLIC) + ["career"])
    assert w.ex.incoming(U1)[0].requester_card.phones == ()


def test_request_left_without_name_or_company_is_closed(w: World):
    """요청에 이름만 담겼는데 이름 공개를 끄면(회사는 새로 공개) 저장할 수 없는 요청이 되므로 기한을 끝낸다."""
    token, _ = _both_cards(w)
    w.ex.save_my_card(U2, B_CARD, ["name"])
    req = w.ex.request_exchange(U2, token, Channel.QR)
    w.ex.save_my_card(U2, B_CARD, ["company"])
    assert w.ex.incoming(U1) == []
    with pytest.raises(ExchangeClosed):
        w.ex.approve(U1, req.id)


def test_publishing_more_fields_does_not_change_pending_requests(w: World):
    token, _ = _both_cards(w)
    w.ex.request_exchange(U2, token, Channel.QR)
    w.ex.save_my_card(U2, B_CARD, list(DEFAULT_PUBLIC) + ["phones", "career", "email"])
    assert w.ex.incoming(U1)[0].requester_card.email == ""


def test_mutual_requests_complete_exchange_at_once(w: World):
    """B가 A에게 요청해 둔 상태에서 A가 B의 웹 명함으로 요청하면, 새 요청 없이 B의 요청이 승인된다."""
    a_token, _ = _both_cards(w)
    b_token = w.ex.my_card(U2).link_token
    b_req = w.ex.request_exchange(U2, a_token, Channel.QR)
    w.clock.now = T0 + timedelta(days=1)
    w.ex.save_my_card(U2, replace(B_CARD, title="차장"))  # 그사이 B가 공개 명함을 고쳤다
    done = w.ex.request_exchange(U1, b_token, Channel.LINK)
    assert done.id == b_req.id and done.status == Status.APPROVED and done.owner_id == U1
    assert done.decided_at == w.clock.now and done.owner_card_id is not None
    a_list, b_list = w.cards.list_mine(U1), w.cards.list_mine(U2)
    assert [(c.fields.name, c.fields.title) for c in a_list] == [("이요청", "차장")]  # 최신 공개 명함
    assert [c.fields.name for c in b_list] == ["김교환"] and b_list[0].fields.phones == ()
    assert a_list[0].id == done.owner_card_id
    for owner, card_id in ((U1, a_list[0].id), (U2, b_list[0].id)):
        logs = w.relations.card_view(owner, card_id).recent_logs
        assert [lg.channel for lg in logs] == [LogChannel.EXCHANGE]
    assert w.ex.incoming(U1) == [] and w.ex.incoming(U2) == []
    assert [r.status for r in w.ex.outgoing(U2)] == [Status.APPROVED]
    assert w.ex.outgoing(U1) == []
    # 응답을 못 받은 앱이 곧바로 다시 보내도 새 요청을 만들지 않고 같은 결과를 돌려준다(명함이 두 벌 생기지 않게)
    w.clock.now += timedelta(minutes=5)
    retry = w.ex.request_exchange(U1, b_token, Channel.LINK)
    assert retry.id == done.id and retry.status == Status.APPROVED
    assert len(w.cards.list_mine(U1)) == 1 and w.ex.incoming(U2) == []
    # 10분이 지나면 다시 교환을 요청할 수 있다(B에게 가는 새 요청)
    w.clock.now += timedelta(minutes=6)
    again = w.ex.request_exchange(U1, b_token, Channel.QR)
    assert again.status == Status.PENDING and again.owner_id == U2


def test_request_with_link_renewed_before_lock_is_not_found(w: World):
    """주소를 찾은 뒤 잠그기 전에 주인이 [링크 새로 만들기]를 누르면, 막힌 주소로는 교환하지 않는다."""
    a_token, _ = _both_cards(w)
    old = w.ex.card_by_link(a_token)
    w.ex.renew_link(U1)
    w.ex.card_by_link = lambda _token: old  # 잠그기 전에 읽은 주소(이미 바뀜)
    with pytest.raises(LinkNotFound):
        w.ex.request_exchange(U2, a_token, Channel.QR)
    assert w.ex.incoming(U1) == []


def test_mutual_request_also_closes_leftover_same_direction_request(w: World):
    """이전 판에서 양쪽 방향 요청이 함께 남아 있었으면, 서로 요청으로 교환할 때 둘 다 닫는다."""
    from namecard_server.exchanges.domain import ExchangeRequest

    a_token, _ = _both_cards(w)
    b_token = w.ex.my_card(U2).link_token
    a_to_b = w.ex.request_exchange(U1, b_token, Channel.QR)  # A가 B에게(B가 받음)
    leftover = ExchangeRequest(
        id="00000000-0000-4000-8000-0000000000e1", owner_id=U1, requester_id=U2,
        requester_card=w.ex.my_card(U2).public_content, channel=Channel.QR, status=Status.PENDING,
        created_at=T0, expires_at=T0 + timedelta(days=7),
    )
    w.ex._exchanges.add_request(leftover)  # noqa: SLF001  B가 A에게(A가 받음). 지금 판에서는 생기지 않는 상태
    done = w.ex.request_exchange(U2, a_token, Channel.QR)
    assert done.id == a_to_b.id and done.status == Status.APPROVED
    assert w.ex.incoming(U1) == [] and w.ex.incoming(U2) == []
    assert len(w.cards.list_mine(U1)) == 1 and len(w.cards.list_mine(U2)) == 1
    closed = w.ex.approve(U1, leftover.id)  # 이미 같은 교환으로 닫혀 명함이 더 생기지 않는다
    assert closed.card_id == w.cards.list_mine(U1)[0].id and len(w.cards.list_mine(U1)) == 1


def test_expired_reverse_request_is_not_approved(w: World):
    a_token, _ = _both_cards(w)
    b_token = w.ex.my_card(U2).link_token
    w.ex.request_exchange(U2, a_token, Channel.QR)
    w.clock.now = T0 + timedelta(days=8)
    req = w.ex.request_exchange(U1, b_token, Channel.QR)
    assert req.status == Status.PENDING and req.owner_id == U2
    assert w.cards.list_mine(U1) == [] and w.cards.list_mine(U2) == []


def test_reject_and_closed_requests(w: World):
    token, _ = _both_cards(w)
    req = w.ex.request_exchange(U2, token, Channel.LINK)
    assert w.ex.reject(U1, req.id).status == Status.REJECTED
    assert w.ex.reject(U1, req.id).status == Status.REJECTED  # 다시 눌러도 같다
    with pytest.raises(ExchangeClosed):
        w.ex.approve(U1, req.id)
    assert w.cards.list_mine(U1) == [] and w.cards.list_mine(U2) == []
    # 거절된 뒤에는 새 요청을 보낼 수 있다
    new = w.ex.request_exchange(U2, token, Channel.QR)
    assert new.id != req.id and len(w.ex.incoming(U1)) == 1


def test_request_expires_after_seven_days(w: World):
    token, _ = _both_cards(w)
    req = w.ex.request_exchange(U2, token, Channel.QR)
    w.clock.now = T0 + timedelta(days=7)
    assert w.ex.incoming(U1) == []
    with pytest.raises(ExchangeClosed) as e:
        w.ex.approve(U1, req.id)
    assert e.value.status == Status.EXPIRED
    # 기한이 지난 요청 대신 새 요청을 받는다(같은 두 사람 사이 하나만)
    again = w.ex.request_exchange(U2, token, Channel.QR)
    assert again.id == req.id and again.status_at(w.clock.now) == Status.PENDING
    assert w.ex.approve(U1, again.id).request.status == Status.APPROVED


def test_only_owner_can_decide(w: World):
    token, _ = _both_cards(w)
    req = w.ex.request_exchange(U2, token, Channel.QR)
    for who in (U2, U3):
        with pytest.raises(ExchangeNotFound):
            w.ex.approve(who, req.id)
        with pytest.raises(ExchangeNotFound):
            w.ex.reject(who, req.id)
    with pytest.raises(ExchangeNotFound):
        w.ex.approve(U1, "not-a-uuid")


def test_request_needs_own_card_and_other_person(w: World):
    token = w.ex.save_my_card(U1, A_CARD).link_token
    with pytest.raises(MyCardRequired):
        w.ex.request_exchange(U2, token, Channel.QR)
    with pytest.raises(SelfExchange):
        w.ex.request_exchange(U1, token, Channel.QR)
    with pytest.raises(LinkNotFound):
        w.ex.request_exchange(U2, "x" * 32, Channel.QR)


def test_request_rate_limit(w: World):
    token, _ = _both_cards(w)
    first = w.ex.request_exchange(U2, token, Channel.QR)
    # 한 시간 안에 보낸 요청 수를 채운다(다른 사람에게 보낸 끝난 요청으로 저장소에 직접 넣는다)
    for i in range(MAX_REQUESTS_PER_WINDOW - 1):
        w.ex._exchanges.add_request(
            replace(first, id=f"00000000-0000-4000-9000-{i:012d}", status=Status.REJECTED, decided_at=T0, owner_id=U3)
        )
    w.ex.reject(U1, first.id)
    with pytest.raises(TooManyRequests):
        w.ex.request_exchange(U2, token, Channel.QR)
    w.clock.now = T0 + timedelta(hours=1, seconds=1)
    assert w.ex.request_exchange(U2, token, Channel.QR).status == Status.PENDING


def test_erase_owner_removes_card_and_requests(w: World):
    token, _ = _both_cards(w)
    w.ex.request_exchange(U2, token, Channel.QR)
    w.ex.erase_owner(U2)
    assert w.ex.my_card(U2) is None and w.ex.incoming(U1) == []
    w.ex.erase_owner(U1)
    with pytest.raises(LinkNotFound):
        w.ex.card_by_link(token)


def test_approve_checks_what_owner_saw(w: World):
    token, _ = _both_cards(w)
    seen = w.ex.request_exchange(U2, token, Channel.QR)
    w.clock.now = T0 + timedelta(hours=1)
    w.ex.save_my_card(U2, replace(B_CARD, title="과장"))
    w.ex.request_exchange(U2, token, Channel.QR)  # A가 보던 사이 다시 요청해 내용이 바뀜
    with pytest.raises(ExchangeChanged):
        w.ex.approve(U1, seen.id, seen.expires_at)
    fresh = w.ex.incoming(U1)[0]
    assert fresh.requester_card.title == "과장"
    assert w.ex.approve(U1, fresh.id, fresh.expires_at).request.status == Status.APPROVED


def test_pending_deletion_hides_web_card_and_requests(w: World):
    if isinstance(w.ex._exchanges, InMemoryExchangeRepository):
        return  # 메모리 저장소에는 사용자 표가 없다. 삭제 대기 계정은 계정 모듈이 로그인부터 막는다
    db = w.ex._exchanges._db
    token, _ = _both_cards(w)
    w.ex.request_exchange(U2, token, Channel.QR)
    b_token = w.ex.my_card(U2).link_token
    try:
        with db.connection() as conn:
            conn.execute("UPDATE users SET deletion_requested_at = now() WHERE id = %s", (U2,))
        with pytest.raises(LinkNotFound):
            w.ex.card_by_link(b_token)
        assert w.ex.incoming(U1) == []
    finally:
        with db.connection() as conn:
            conn.execute("UPDATE users SET deletion_requested_at = NULL WHERE id = %s", (U2,))
    assert len(w.ex.incoming(U1)) == 1


def test_purge_old_requests(w: World):
    token, _ = _both_cards(w)
    w.ex.request_exchange(U2, token, Channel.QR)
    w.clock.now = T0 + timedelta(days=36)
    assert w.ex.purge_old_requests() == 0
    w.clock.now = T0 + timedelta(days=38)
    assert w.ex.purge_old_requests() == 1


# --- 주소(메모리 저장소, 개발 로그인) ---


@pytest.fixture
def client() -> TestClient:
    exchange_api.web_limiter = exchange_api._WebLimiter()
    return TestClient(create_app(Settings(environment="dev", database_url=None)))


HA = {"X-Dev-User": U1}
HB = {"X-Dev-User": U2}
SECRETS = (SECRET_PHONE, SECRET_EMAIL, SECRET_ADDRESS, SECRET_CAREER)


def _put(client: TestClient, h: dict, card: CardContent, public: list[str] | None = None) -> dict:
    body = {**card.__dict__, "phones": list(card.phones)}
    if public is not None:
        body["public_fields"] = public
    res = client.put("/me/card", json=body, headers=h)
    assert res.status_code == 200, res.text
    return res.json()


def _no_secret(text: str) -> None:
    for s in SECRETS:
        assert s not in text


def test_api_full_exchange_never_leaks_private_fields(client: TestClient):
    assert client.get("/me/card", headers=HA).status_code == 404
    mine = _put(client, HA, A_CARD)
    assert mine["card"]["email"] == SECRET_EMAIL  # 나에게는 전체가 보인다
    _no_secret(str(mine["public_card"]))
    token = mine["link_token"]
    assert mine["web_path"] == f"/c/{token}"
    _put(client, HB, B_CARD, ["name", "company", "title", "career"])

    pv = client.post("/exchanges/preview", json={"token": token}, headers=HB)
    assert pv.status_code == 200 and pv.json()["is_me"] is False
    assert pv.json()["card"]["name"] == "김교환"
    _no_secret(pv.text)

    created = client.post("/exchanges", json={"token": token, "channel": "qr"}, headers=HB)
    assert created.status_code == 201, created.text
    _no_secret(created.text)
    inc = client.get("/exchanges/incoming", headers=HA)
    assert inc.json()["count"] == 1
    assert "010-0234-5678" not in inc.text  # B가 공개하지 않은 번호도 A에게 가지 않는다
    rid = inc.json()["requests"][0]["id"]
    out = client.get("/exchanges/outgoing", headers=HB)
    assert [(r["status"], r["card_id"]) for r in out.json()] == [("pending", None)]

    seen = inc.json()["requests"][0]["expires_at"]
    ok = client.post(f"/exchanges/{rid}/approve", json={"expires_at": seen}, headers=HA)
    assert ok.status_code == 200 and ok.json()["request"]["status"] == "approved"
    b_cards = client.get("/cards", headers=HB)
    assert b_cards.status_code == 200
    _no_secret(b_cards.text)
    assert "김교환" in b_cards.text
    assert client.post(f"/exchanges/{rid}/reject", headers=HA).status_code == 409
    # 보낸 요청 목록에서도 승인된 요청은 내 목록에 생긴 상대 명함을 알려 준다(NFC로 먼저 누른 쪽이 확인)
    out = client.get("/exchanges/outgoing", headers=HB).json()
    assert [r["status"] for r in out] == ["approved"]
    assert out[0]["card_id"] == b_cards.json()[0]["id"]


def test_api_mutual_request_says_exchange_done(client: TestClient):
    a_token = _put(client, HA, A_CARD)["link_token"]
    b_token = _put(client, HB, B_CARD)["link_token"]
    first = client.post("/exchanges", json={"token": a_token, "channel": "qr"}, headers=HB)
    assert first.status_code == 201 and first.json()["card_id"] is None
    done = client.post("/exchanges", json={"token": b_token, "channel": "link"}, headers=HA)
    assert done.status_code == 201, done.text
    body = done.json()
    assert body["status"] == "approved" and body["id"] == first.json()["id"] and body["card_id"]
    _no_secret(done.text)
    a_cards = client.get("/cards", headers=HA).json()
    assert [c["id"] for c in a_cards] == [body["card_id"]]
    assert client.get("/exchanges/incoming", headers=HA).json()["count"] == 0
    # 먼저 요청한 B도 보낸 요청 목록으로 교환이 끝났음과 자기 목록에 생긴 명함을 안다
    out = client.get("/exchanges/outgoing", headers=HB).json()
    assert [(r["id"], r["status"]) for r in out] == [(first.json()["id"], "approved")]
    assert out[0]["card_id"] == client.get("/cards", headers=HB).json()[0]["id"]


def test_api_errors(client: TestClient):
    assert client.get("/me/card", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.post("/exchanges", json={"token": "short"}, headers=HB).status_code == 422
    assert client.post("/exchanges", json={"token": "a" * 40}, headers=HB).status_code == 404
    token = _put(client, HA, A_CARD)["link_token"]
    assert client.post("/exchanges", json={"token": token}, headers=HB).json()["error"]["code"] == "my_card_required"
    assert client.post("/exchanges", json={"token": token}, headers=HA).json()["error"]["code"] == "self_exchange"
    bad = client.put("/me/card", json={"name": "김", "public_fields": ["memo"]}, headers=HA)
    assert bad.status_code == 422
    assert client.post("/exchanges/00000000-0000-4000-8000-0000000000ff/approve", headers=HA).status_code == 404


def test_web_card_page_shows_public_only_with_safe_headers(client: TestClient):
    mine = _put(client, HA, A_CARD, ["name", "company", "title", "website"])
    token = mine["link_token"]
    page = client.get(f"/c/{token}")
    assert page.status_code == 200 and page.headers["content-type"].startswith("text/html")
    assert "김교환" in page.text and "https://example.com/a" in page.text
    _no_secret(page.text)
    assert "noindex" in page.headers["x-robots-tag"]
    assert "no-store" in page.headers["cache-control"]
    assert page.headers["referrer-policy"] == "no-referrer"
    assert '<meta name="robots" content="noindex' in page.text
    card = client.get(f"/c/{token}.vcf")
    assert card.status_code == 200 and card.headers["content-type"].startswith("text/vcard")
    assert "FN:김교환" in card.text and "URL:https://example.com/a" in card.text
    _no_secret(card.text)
    # 링크를 새로 만들면 이전 주소는 바로 열리지 않는다
    new = client.post("/me/card/link", headers=HA).json()["link_token"]
    assert client.get(f"/c/{token}").status_code == 404
    assert client.get(f"/c/{token}.vcf").status_code == 404
    assert client.get(f"/c/{new}").status_code == 200
    assert client.get("/c/not-a-token").status_code in (404, 422)


def test_web_card_escapes_html(client: TestClient):
    token = _put(client, HA, CardContent(name="<script>alert(1)</script>", company="회사"))["link_token"]
    page = client.get(f"/c/{token}")
    assert "<script>" not in page.text and "&lt;script&gt;" in page.text


def test_web_card_rate_limit(client: TestClient):
    exchange_api.web_limiter = exchange_api._WebLimiter(per_minute=3)
    for _ in range(3):
        assert client.get(f"/c/{'a' * 40}").status_code == 404
    assert client.get(f"/c/{'a' * 40}").status_code == 429


# --- 내 전자명함 사진 ---

SECRET_MAKE = "SecretCameraMaker"  # 원본 사진의 메타데이터. 저장된 사진에 남으면 안 된다


def _image(fmt: str = "JPEG", size: tuple[int, int] = (800, 600), mode: str = "RGB", exif: bool = False) -> bytes:
    picture = Image.new(mode, size, (200, 30, 30, 128) if mode == "RGBA" else (200, 30, 30))
    buf = io.BytesIO()
    if exif:
        data = Image.Exif()
        data[0x010F] = SECRET_MAKE  # 기기 제조사
        data[0x0112] = 6  # 방향: 90도 돌려 찍음
        data.get_ifd(0x8825)[1] = "N"  # 위치(GPS) 정보
        picture.save(buf, format=fmt, exif=data)
    else:
        picture.save(buf, format=fmt)
    return buf.getvalue()


def _opened(jpeg: bytes) -> Image.Image:
    picture = Image.open(io.BytesIO(jpeg))
    picture.load()
    return picture


def test_photo_type_comes_from_content_not_from_name():
    assert sniff_photo_type(_image("JPEG")) == "JPEG"
    assert sniff_photo_type(_image("PNG")) == "PNG"
    assert sniff_photo_type(_image("WEBP")) == "WEBP"
    assert sniff_photo_type(_image("GIF")) is None
    assert sniff_photo_type(b"<svg></svg>") is None
    with pytest.raises(PhotoRejected) as e:
        check_photo_upload(b"\xff\xd8\xff" + b"0" * MAX_PHOTO_UPLOAD_BYTES)
    assert e.value.code == "photo_too_large"
    with pytest.raises(PhotoRejected) as e:
        check_photo_upload(_image("GIF"))
    assert e.value.code == "unsupported_photo"


def test_vcard_photo_is_folded_base64():
    text = to_vcard(CardContent(name="홍길동"), b"\xff\xd8\xff" + bytes(200))
    lines = text.split("\r\n")
    start = next(i for i, line in enumerate(lines) if line.startswith("PHOTO;ENCODING=b;TYPE=JPEG:"))
    assert len(lines[start]) == 75 and lines[start + 1].startswith(" ")
    assert all(len(line) <= 75 for line in lines)
    assert "PHOTO" not in to_vcard(CardContent(name="홍길동"))


def test_photo_is_squared_shrunk_and_stripped_of_metadata(w: World):
    w.ex.save_my_card(U1, A_CARD)
    saved = w.ex.set_photo(U1, _image("JPEG", (1600, 1200), exif=True))
    assert saved.has_photo and saved.version == 1  # 사진은 판 번호를 올리지 않는다
    jpeg = w.ex.my_photo(U1)
    picture = _opened(jpeg)
    assert picture.format == "JPEG" and picture.size == (PHOTO_EDGE, PHOTO_EDGE)
    assert len(jpeg) <= 200 * 1024
    assert SECRET_MAKE.encode() not in jpeg
    assert dict(picture.getexif()) == {}
    # 투명한 PNG 로고와 작은 WebP도 받는다(작은 그림은 키우지 않는다)
    w.ex.set_photo(U1, _image("PNG", (300, 200), mode="RGBA"))
    assert _opened(w.ex.my_photo(U1)).size == (200, 200)
    w.ex.set_photo(U1, _image("WEBP", (100, 100)))
    assert _opened(w.ex.my_photo(U1)).size == (100, 100)


def test_photo_rejects_fakes_and_needs_my_card(w: World):
    with pytest.raises(MyCardRequired):
        w.ex.set_photo(U1, _image())
    w.ex.save_my_card(U1, A_CARD)
    with pytest.raises(PhotoRejected):  # JPEG 머리만 붙인 가짜
        w.ex.set_photo(U1, b"\xff\xd8\xff" + b"not really a jpeg" * 10)
    with pytest.raises(PhotoRejected):  # 실제 내용은 PNG인데 앞에 JPEG 머리를 붙임
        w.ex.set_photo(U1, b"\xff\xd8\xff" + _image("PNG"))
    with pytest.raises(PhotoRejected):
        w.ex.set_photo(U1, _image("GIF"))
    assert not w.ex.my_card(U1).has_photo
    with pytest.raises(PhotoNotFound):
        w.ex.my_photo(U1)


def test_photo_follows_public_choice_link_reset_and_deletion(w: World):
    token = w.ex.save_my_card(U1, A_CARD).link_token
    w.ex.set_photo(U1, _image())
    assert w.ex.card_by_link(token).photo_is_public  # 기본 공개
    assert w.ex.photo_by_link(token)[:3] == b"\xff\xd8\xff"
    # 비공개로 바꾸면 다른 사람에게는 안 보이고 나에게는 보인다
    w.ex.save_my_card(U1, A_CARD, ["name", "company", "title"])
    with pytest.raises(PhotoNotFound):
        w.ex.photo_by_link(token)
    assert w.ex.my_photo(U1)
    # 다시 공개한 뒤 링크를 새로 만들면 이전 주소로는 사진도 열리지 않는다
    w.ex.save_my_card(U1, A_CARD, list(DEFAULT_PUBLIC))
    new = w.ex.renew_link(U1).link_token
    with pytest.raises(LinkNotFound):
        w.ex.photo_by_link(token)
    assert w.ex.photo_by_link(new)
    # 칸을 고쳐도 사진은 남는다
    w.ex.save_my_card(U1, replace(A_CARD, title="부장"))
    assert w.ex.my_card(U1).has_photo
    # 지우기
    removed = w.ex.remove_photo(U1)
    assert not removed.has_photo and not w.ex.my_card(U1).has_photo
    with pytest.raises(PhotoNotFound):
        w.ex.photo_by_link(new)
    assert w.ex.remove_photo(U1) == removed  # 두 번 지워도 된다
    # 계정 삭제(전자명함 지우기) 때 사진도 지워진다
    w.ex.set_photo(U1, _image())
    w.ex.erase_owner(U1)
    assert w.ex._exchanges.get_photo(U1) is None  # noqa: SLF001
    if not isinstance(w.ex._exchanges, InMemoryExchangeRepository):
        with w.ex._exchanges._db.connection() as conn:  # noqa: SLF001
            assert conn.execute("SELECT count(*) AS n FROM my_card_photos").fetchone()["n"] == 0


def test_requester_photo_only_for_pending_request_and_when_public(w: World):
    token, _ = _both_cards(w)
    w.ex.set_photo(U2, _image())
    r = w.ex.request_exchange(U2, token, Channel.QR)
    assert w.ex.shows_requester_photo(r)
    assert w.ex.requester_photo(U1, r.id)
    with pytest.raises(PhotoNotFound):  # 받은 사람만 볼 수 있다
        w.ex.requester_photo(U3, r.id)
    w.ex.save_my_card(U2, B_CARD, ["name", "company", "title"])  # 요청한 사람이 사진을 비공개로 바꿈
    assert not w.ex.shows_requester_photo(r)
    with pytest.raises(PhotoNotFound):
        w.ex.requester_photo(U1, r.id)
    w.ex.save_my_card(U2, B_CARD, list(DEFAULT_PUBLIC))
    w.ex.approve(U1, r.id)
    with pytest.raises(PhotoNotFound):  # 끝난 요청으로는 볼 수 없다
        w.ex.requester_photo(U1, r.id)
    with pytest.raises(PhotoNotFound):
        w.ex.requester_photo(U1, "not-a-uuid")


def _put_photo(client: TestClient, h: dict, data: bytes) -> dict:
    res = client.put("/me/card/photo", content=data, headers={**h, "Content-Type": "image/jpeg"})
    assert res.status_code == 200, res.text
    return res.json()


PRIVATE = ["name", "company", "title"]  # 사진을 뺀 공개 칸


def test_api_private_photo_never_leaks(client: TestClient):
    token = _put(client, HA, A_CARD, PRIVATE)["link_token"]
    mine = _put_photo(client, HA, _image(exif=True))
    assert mine["photo_id"] and "photo" not in mine["public_fields"]
    own = client.get("/me/card/photo", headers=HA)
    assert own.status_code == 200 and own.headers["content-type"] == "image/jpeg"
    assert "no-store" in own.headers["cache-control"]
    assert SECRET_MAKE.encode() not in own.content
    _put(client, HB, B_CARD, PRIVATE)
    _put_photo(client, HB, _image())

    # 웹 명함, 연락처 파일, 사진 주소
    page = client.get(f"/c/{token}")
    assert "<img" not in page.text and "/photo" not in page.text
    assert "PHOTO" not in client.get(f"/c/{token}.vcf").text
    assert client.get(f"/c/{token}/photo").status_code == 404
    # 앱 미리보기
    pv = client.post("/exchanges/preview", json={"token": token}, headers=HB)
    assert pv.json()["has_photo"] is False
    assert client.post("/exchanges/preview/photo", json={"token": token}, headers=HB).status_code == 404
    # 받은 교환 요청(B의 사진도 비공개)
    created = client.post("/exchanges", json={"token": token, "channel": "qr"}, headers=HB)
    assert "photo" not in created.text
    inc = client.get("/exchanges/incoming", headers=HA).json()["requests"][0]
    assert inc["has_photo"] is False
    assert client.get(f"/exchanges/{inc['id']}/photo", headers=HA).status_code == 404
    # 남의 사진은 내 주소로 볼 수 없다
    assert client.get("/me/card/photo", headers={"X-Dev-User": U3}).status_code == 404


def test_api_public_photo_shows_everywhere_with_web_protections(client: TestClient):
    token = _put(client, HA, A_CARD)["link_token"]
    assert "photo" in client.get("/me/card", headers=HA).json()["public_fields"]  # 기본 공개
    _put_photo(client, HA, _image())
    _put(client, HB, B_CARD)
    _put_photo(client, HB, _image("PNG"))

    page = client.get(f"/c/{token}")
    assert f'<img class="photo" src="{token}/photo"' in page.text
    assert "img-src 'self'" in page.headers["content-security-policy"]
    photo = client.get(f"/c/{token}/photo")
    assert photo.status_code == 200 and photo.headers["content-type"] == "image/jpeg"
    assert "noindex" in photo.headers["x-robots-tag"]
    assert "no-store" in photo.headers["cache-control"]
    assert photo.headers["referrer-policy"] == "no-referrer"
    assert photo.headers["x-content-type-options"] == "nosniff"
    assert "PHOTO;ENCODING=b;TYPE=JPEG:" in client.get(f"/c/{token}.vcf").text

    assert client.post("/exchanges/preview", json={"token": token}, headers=HB).json()["has_photo"] is True
    assert client.post("/exchanges/preview/photo", json={"token": token}, headers=HB).content == photo.content
    client.post("/exchanges", json={"token": token, "channel": "qr"}, headers=HB)
    inc = client.get("/exchanges/incoming", headers=HA).json()["requests"][0]
    assert inc["has_photo"] is True
    assert client.get(f"/exchanges/{inc['id']}/photo", headers=HA).status_code == 200
    assert client.get(f"/exchanges/{inc['id']}/photo", headers={"X-Dev-User": U3}).status_code == 404

    # 링크를 새로 만들면 이전 주소의 사진도 바로 막힌다
    client.post("/me/card/link", headers=HA)
    assert client.get(f"/c/{token}/photo").status_code == 404
    # 지우면 어디에도 없다
    assert client.delete("/me/card/photo", headers=HA).json()["photo_id"] is None
    assert client.get("/me/card/photo", headers=HA).status_code == 404


def test_api_photo_upload_errors(client: TestClient):
    assert client.put("/me/card/photo", content=_image(), headers=HA).json()["error"]["code"] == "my_card_required"
    _put(client, HA, A_CARD)
    big = client.put("/me/card/photo", content=b"\xff\xd8\xff" + bytes(MAX_PHOTO_UPLOAD_BYTES), headers=HA)
    assert big.status_code == 413 and big.json()["error"]["code"] == "photo_too_large"
    gif = client.put("/me/card/photo", content=_image("GIF"), headers=HA)
    assert gif.status_code == 415 and gif.json()["error"]["code"] == "unsupported_photo"
    fake = client.put("/me/card/photo", content=b"\xff\xd8\xff" + b"x" * 100, headers=HA)
    assert fake.status_code == 415
    assert client.put("/me/card/photo", content=_image(), headers={"Authorization": "Bearer wrong"}).status_code == 401


def test_photo_is_given_only_when_number_matches_checked_card(w: World):
    """공개 여부를 확인한 명함 줄과 다른(그사이 새로 올린) 사진은 내보내지 않는다."""
    w.ex.save_my_card(U1, A_CARD)
    first = w.ex.set_photo(U1, _image())
    repo = w.ex._exchanges  # noqa: SLF001
    assert repo.get_photo(U1, first.photo_id) is not None
    second = w.ex.set_photo(U1, _image("PNG"))
    assert repo.get_photo(U1, first.photo_id) is None
    assert repo.get_photo(U1, second.photo_id) is not None
    with pytest.raises(PhotoNotFound):  # 예전 명함 줄을 들고 있던 요청은 새 사진을 받지 못한다
        w.ex._public_or_own_photo(first, own=False)  # noqa: SLF001
